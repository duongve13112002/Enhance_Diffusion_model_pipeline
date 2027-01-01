"""Both queued services behind one interface: real stores, routes and dispatch, scripted work.

Run as a script it is the child of the kill runs: it submits jobs to both services until it is
killed, and a later child of the same root carries on.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import replace
from pathlib import Path
from typing import Any, Self

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests" / "unit")]
    from image_correction import prompt_segments

    # The child has no pytest session to bind the profile words the test doubles read on import.
    _DEV = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    prompt_segments.bind_declared_kind_keys(_DEV["correction"]["declared_kind_keys"])

from test_correction_jobs_api import api_limits, authorize, multipart  # noqa: E402
from test_correction_runtime import composed_runtime, gate_invocation, png_bytes  # noqa: E402

from image_correction.correction_jobs_api import create_correction_jobs_app  # noqa: E402
from tests.config_factories import queue_settings  # noqa: E402
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS  # noqa: E402
from tests.unit.generation_pipeline_doubles import (  # noqa: E402
    ScriptedStages,
    build_store,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_jobs_api import build_app, client_for, limits, post  # noqa: E402

KINDS = ("generation", "correction")
PATHS = {"generation": "/v1/generation/jobs", "correction": "/v1/correction/jobs"}
ACTOR = "actor-1"
WAIT_LIMIT = 30.0


async def until(check: Callable[[], Any]) -> Any:
    """Poll ``check`` (plain or async) until it is true; fail after a generous bound."""

    async with asyncio.timeout(WAIT_LIMIT):
        while True:
            found = check()
            if asyncio.iscoroutine(found):
                found = await found
            if found:
                return found
            await asyncio.sleep(0.005)


class ServiceRig:
    """One service of ``kind`` on ``root``. A second rig on the same root is its restart."""

    def __init__(
        self,
        kind: str,
        root: Path,
        *,
        slots: int = 2,
        held: bool = True,
        config_sha256: str = "c" * 64,
        busy_timeout_ms: int = 5_000,
        request_seconds: float | None = None,
        on_work: Callable[[str], None] | None = None,
        **queue: Any,
    ) -> None:
        self.kind = kind
        self.root = root
        self.ids: dict[str, str] = {}
        self.started: list[str] = []
        self.running = self.peak = 0
        self.release = asyncio.Event()
        self.work_seconds = 0.0
        self._on_work = on_work
        self._stack = AsyncExitStack()
        if not held:
            self.release.set()
        root.mkdir(parents=True, exist_ok=True)
        timeouts = {} if request_seconds is None else {"request_timeout_seconds": request_seconds}
        if kind == "generation":
            settings = pipeline_settings()
            admission = settings.admission.model_copy(
                update={
                    "max_concurrent_jobs": slots,
                    "max_concurrent_heavy_stages": slots,
                    "queue": queue_settings(**queue),
                }
            )
            settings = settings.model_copy(update={"admission": admission})
            stages = ScriptedStages(settings)
            stages.on_plan = lambda context: self._work(context.job_id)
            self.service, _, self.store = make_service(
                root,
                stages,
                settings=settings,
                store=build_store(root, busy_timeout_ms=busy_timeout_ms),
                config_sha256=config_sha256,
            )
            self.queue = self.service._queue
            self.app = build_app(self.service, limits(queue=queue_settings(**queue), **timeouts))
        else:
            self.runtime = composed_runtime(root)
            self.runtime._settings = replace(
                self.runtime._settings, config_sha256=config_sha256, max_concurrent_jobs=slots
            )
            # The profile gives the dispatcher and the runtime one number; so does the rig.
            self.runtime._planning_slots = asyncio.Semaphore(slots)
            self.store = self.runtime.store
            self.store._limits = self.store._limits.model_copy(
                update={"busy_timeout_ms": busy_timeout_ms}
            )

            async def run(invocation: Any) -> Any:
                await self._work(invocation.request.request_id)
                raise RuntimeError("scripted work ended")

            self.runtime._requirements.coordinator.run = run  # type: ignore[method-assign]
            self.app = create_correction_jobs_app(
                runtime=self.runtime,
                limits=replace(api_limits(concurrent=slots, **queue), **timeouts),
                planning_factory=lambda submission, source: gate_invocation(
                    root, submission.planning_request, source
                ),
                review_resolver=lambda _authorization_id, _actor_id: None,
                review_importer=lambda *_args: ("authorization-1", True),
                authorize_request=authorize,
            )
            self.service = self.app.state.correction_dispatcher
            self.queue = self.service._queue

    async def _work(self, job_id: str) -> None:
        self.started.append(job_id)
        if self._on_work is not None:
            self._on_work(job_id)
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await self.release.wait()
            await asyncio.sleep(self.work_seconds)
        finally:
            self.running -= 1

    async def __aenter__(self) -> Self:
        if self.kind == "generation":
            self._stack.push_async_callback(self.service.aclose)
            await self.service.start()
        else:
            await self._stack.enter_async_context(self.app.router.lifespan_context(self.app))
        self.client = await self._stack.enter_async_context(client_for(self.app))
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self._stack.aclose()

    def headers(self, actor: str) -> dict[str, str]:
        return {"x-test-actor": actor, "x-actor": actor}

    async def submit(self, name: str, actor: str = ACTOR) -> httpx.Response:
        if self.kind == "generation":
            body = {"prompt": PROMPT_TAGS, "n": 1}
            reply = await post(self.client, body, key=name, headers=self.headers(actor))
        else:
            reply = await self.client.post(
                PATHS[self.kind], files=multipart(png_bytes(), name), headers=self.headers(actor)
            )
        if reply.status_code in (200, 202):
            self.ids[name] = reply.json()["job_id"]
        return reply

    async def get(self, name: str, actor: str = ACTOR) -> dict[str, Any]:
        path = f"{PATHS[self.kind]}/{self.ids[name]}"
        reply = await self.client.get(path, headers=self.headers(actor))
        assert reply.status_code == 200, reply.text
        return reply.json()

    async def cancel(self, name: str, actor: str = ACTOR) -> httpx.Response:
        path = f"{PATHS[self.kind]}/{self.ids[name]}/cancel"
        body = {"expected_etag": (await self.get(name, actor)).get("etag", "")}
        sent = {"json": body} if self.kind == "correction" else {}
        return await self.client.post(path, headers=self.headers(actor), **sent)

    async def finished(self, name: str, actor: str = ACTOR) -> dict[str, Any]:
        async def ended() -> dict[str, Any] | None:
            body = await self.get(name, actor)
            return body if body["queue"]["phase"] == "finished" else None

        return await until(ended)

    def names_started(self) -> list[str]:
        names = {job_id: name for name, job_id in self.ids.items()}
        return [names[job_id] for job_id in self.started]


def _append(path: Path, line: str) -> None:
    """One unbuffered write per line: a killed process never loses or tears an earlier one."""

    handle = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY)
    try:
        os.write(handle, f"{line}\n".encode())
    finally:
        os.close(handle)


def lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


async def _serve_until_killed(root: Path, total: int, *, finish: bool) -> None:
    async def one(kind: str) -> None:
        work, acknowledged = root / f"{kind}.work", root / f"{kind}.accepted"
        rig = ServiceRig(
            kind, root / kind, held=False, on_work=lambda job_id: _append(work, job_id)
        )
        rig.work_seconds = 0.02
        async with rig:
            print("ready", kind, flush=True)
            for line in lines(acknowledged):
                name, job_id = line.split()
                rig.ids[name] = job_id
            for name in (f"kill-{index}" for index in range(total)):
                if name not in rig.ids:
                    reply = await rig.submit(name)
                    assert reply.status_code in (200, 202), reply.text
                    _append(acknowledged, f"{name} {rig.ids[name]}")
            for name in rig.ids:
                body = await rig.finished(name)
                if finish:
                    outcome = {"id": rig.ids[name], "state": body["state"], **body["queue"]}
                    _append(root / f"{kind}.report", json.dumps(outcome))
        if not finish:
            await asyncio.Event().wait()

    await asyncio.gather(*(one(kind) for kind in KINDS))


if __name__ == "__main__":
    from tests.fixture_cleanup import fixture_root_scope

    target = Path(sys.argv[1])
    print("starting", flush=True)
    with fixture_root_scope(ROOT, fixture_root=target):
        asyncio.run(_serve_until_killed(target, int(sys.argv[2]), finish=sys.argv[3] == "finish"))

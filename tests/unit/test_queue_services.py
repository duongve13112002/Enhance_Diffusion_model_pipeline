"""The waiting queue behind the generation and correction services (decision 1205, R-261, R-267).

Real stores, HTTP routes and dispatch; only the models are scripted.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from image_correction.config import (
    CorrectionServiceSettings,
    GenerationAdmissionSettings,
    QueueSettings,
    load_runtime_settings,
)
from image_correction.correction_jobs import correction_request_digest
from image_correction.correction_runtime import CorrectionRuntimeError, PreparedCorrection
from image_correction.job_queue import QUEUE_CONTRACT, DurableJobQueue, QueueClaim, QueuePump
from tests.config_factories import queue_settings_payload
from tests.unit.queue_service_rig import KINDS, PATHS, ROOT, ServiceRig, lines, until

pytestmark = pytest.mark.asyncio
both = pytest.mark.parametrize("kind", KINDS)
KILLS = 20


# --- admission and concurrency --------------------------------------------------------


@both
async def test_load_is_accepted_without_a_count_refusal_and_fills_every_slot(
    project_tmp: Path, kind: str
) -> None:
    """Class 1: forty jobs on three slots. None refused, three at once, each run once."""

    async with ServiceRig(kind, project_tmp, slots=3) as rig:
        names = [f"load-{index}" for index in range(40)]
        replies = await asyncio.gather(*(rig.submit(name) for name in names))
        assert [reply.status_code for reply in replies] == [202] * 40
        await until(lambda: rig.running == 3)
        waiting = [body for name in names if (body := await rig.get(name))["queue"]["position"]]
        assert sorted(body["queue"]["position"] for body in waiting) == list(range(1, 38))
        assert all(body["queue"]["contract"] == QUEUE_CONTRACT for body in waiting)
        rig.release.set()
        for name in names:
            await rig.finished(name)
        assert rig.peak == 3 and Counter(rig.started) == Counter(rig.ids.values())


@both
async def test_a_freed_slot_starts_the_next_job_without_waiting_for_the_timer(
    project_tmp: Path, kind: str
) -> None:
    async with ServiceRig(kind, project_tmp, held=False, scan_interval_seconds=3_600.0) as rig:
        for index in range(6):
            assert (await rig.submit(f"next-{index}")).status_code == 202
        for index in range(6):
            await rig.finished(f"next-{index}")
        # Ended is not enough: a job refused at its start ends too.
        assert Counter(rig.started) == Counter(rig.ids.values())


@both
async def test_tenants_take_turns(project_tmp: Path, kind: str) -> None:
    async with ServiceRig(kind, project_tmp) as rig:
        for index in range(8):
            assert (await rig.submit(f"many-{index}", "actor-many")).status_code == 202
        for index in range(2):
            assert (await rig.submit(f"few-{index}", "actor-few")).status_code == 202
        rig.release.set()
        started = {}
        for actor, count in (("many", 8), ("few", 2)):
            for index in range(count):
                body = await rig.finished(f"{actor}-{index}", f"actor-{actor}")
                started[f"{actor}-{index}"] = body["queue"]["started_at"]
        # The claim order. Two claimed jobs may reach their first stage in either order.
        order = sorted(started, key=lambda name: started[name])
        # The later tenant's two jobs do not wait behind the earlier tenant's eight.
        assert max(order.index("few-0"), order.index("few-1")) < order.index("many-5")
        assert [name for name in order if name.startswith("many")] == [
            f"many-{index}" for index in range(8)
        ]


@both
async def test_a_foreign_actor_learns_nothing_about_a_waiting_job(
    project_tmp: Path, kind: str
) -> None:
    async with ServiceRig(kind, project_tmp) as rig:
        for index in range(3):
            await rig.submit(f"own-{index}")
        path = f"{PATHS[kind]}/{rig.ids['own-2']}"
        reply = await rig.client.get(path, headers=rig.headers("actor-other"))
        # The same answer each service gives for a started job of another actor.
        assert reply.status_code == (404 if kind == "generation" else 403)
        assert "queue" not in reply.json()
        rig.release.set()


@both
async def test_uploads_overlap_up_to_the_limit_and_never_block_a_poll(
    project_tmp: Path, kind: str
) -> None:
    """Section 8: the third upload waits for a turn, is not refused, and polls stay served."""

    async with ServiceRig(kind, project_tmp, max_concurrent_uploads=2) as rig:
        await rig.submit("before")
        begun: list[int] = []
        go = asyncio.Event()
        template = _request_of(rig, "before")

        def upload(index: int) -> Any:
            body = template.read()

            async def parts() -> Any:
                begun.append(index)
                yield body[:8]
                await go.wait()
                yield body[8:]

            return rig.client.post(PATHS[kind], content=parts(), headers=dict(template.headers))

        sent = [asyncio.create_task(upload(index)) for index in range(3)]
        await until(lambda: len(begun) == 2)
        assert (await rig.get("before"))["queue"]["phase"] in {"waiting", "working"}
        await asyncio.sleep(0.05)
        assert len(begun) == 2
        go.set()
        # The same key and bytes: every upload replays the first job instead of a refusal.
        assert [reply.status_code for reply in await asyncio.gather(*sent)] == [200, 200, 200]
        assert len(begun) == 3
        rig.release.set()


def _request_of(rig: ServiceRig, name: str) -> httpx.Request:
    """The exact submit request of ``name`` with a fixed length header removed."""

    captured: list[httpx.Request] = []
    probe = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: (captured.append(request), httpx.Response(202, json={"job_id": "x"}))[1]
        ),
        base_url="http://test",
    )

    async def post(path: str, **kwargs: Any) -> httpx.Response:
        return probe.post(path, **kwargs)

    client, rig.client = rig.client, SimpleNamespace(post=post)
    known = dict(rig.ids)
    try:
        coroutine = rig.submit(name)
        with pytest.raises(StopIteration):
            coroutine.send(None)
    finally:
        rig.client, rig.ids = client, known
        probe.close()
    request = captured[0]
    request.read()
    del request.headers["content-length"]
    return request


# --- cancel and expiry through HTTP ---------------------------------------------------


@both
async def test_cancel_ends_a_waiting_job_that_then_never_runs(project_tmp: Path, kind: str) -> None:
    async with ServiceRig(kind, project_tmp) as rig:
        for index in range(4):
            await rig.submit(f"cancel-{index}")
        await until(lambda: rig.running == 2)
        reply = await rig.cancel("cancel-2")
        body = reply.json()
        assert reply.status_code == 200 and body["state"] == "cancelled"
        assert body["queue"]["phase"] == "finished" and body["queue"]["started_at"] is None
        assert body["queue"]["reason"] == "queue_cancelled"
        assert (await rig.get("cancel-3"))["queue"]["position"] == 1
        # A repeated cancel answers as it does for any ended job of the service.
        repeated = (await rig.cancel("cancel-2")).json()
        if kind == "generation":
            assert repeated == {"error": "job_already_terminal"}
        else:
            assert repeated["state"] == "cancelled"
        again = await rig.submit("cancel-2")
        assert again.status_code == 200 and again.json()["state"] == "cancelled"
        rig.release.set()
        await rig.finished("cancel-3")
        assert rig.ids["cancel-2"] not in rig.started


@both
async def test_cancel_races_the_claim_and_exactly_one_side_wins(
    project_tmp: Path, kind: str
) -> None:
    """Class 2: a job is either cancelled before any work or cancelled as a running job."""

    async with ServiceRig(kind, project_tmp, held=False) as rig:
        for index in range(12):
            name = f"race-{index}"
            await rig.submit(name)
            reply = await rig.cancel(name)
            if reply.status_code == 409:  # The ETag moved: the claim won. Cancel the running job.
                reply = await rig.cancel(name)
            assert reply.status_code in (200, 202, 409), reply.text
            ended = await rig.finished(name)
            if ended["queue"]["started_at"] is None:
                assert rig.ids[name] not in rig.started
        assert max(Counter(rig.started).values(), default=0) <= 1


async def test_a_stale_etag_does_not_cancel_a_waiting_correction(project_tmp: Path) -> None:
    async with ServiceRig("correction", project_tmp) as rig:
        for index in range(3):
            await rig.submit(f"etag-{index}")
        path = f"{PATHS['correction']}/etag-2"
        reply = await rig.client.post(
            f"{path}/cancel", headers=rig.headers("actor-1"), json={"expected_etag": "0" * 64}
        )
        assert (reply.status_code, reply.json()) == (409, {"error": "correction_cancel_conflict"})
        assert (await rig.get("etag-2"))["queue"]["phase"] == "waiting"
        details = await rig.client.get(f"{path}/details", headers=rig.headers("actor-1"))
        assert (details.status_code, details.json()) == (
            409,
            {"error": "correction_job_not_started"},
        )
        rig.release.set()


@both
async def test_a_job_that_waits_too_long_expires(project_tmp: Path, kind: str) -> None:
    # The wait bound must exceed the time three submissions take on a loaded machine (0.3 to
    # 0.45 s each was measured): a shorter bound expires the first two before they are claimed.
    async with ServiceRig(
        kind, project_tmp, max_wait_seconds=3.0, scan_interval_seconds=0.05
    ) as rig:
        for index in range(3):
            await rig.submit(f"expire-{index}")
        assert (await rig.get("expire-2"))["queue"]["expires_at"] is not None
        body = await rig.finished("expire-2")
        assert body["state"] == "timed_out" and body["queue"]["reason"] == "queue_wait_expired"
        # Claimed jobs are past the waiting clock and still run.
        await until(lambda: rig.running == 2)
        assert rig.ids["expire-2"] not in rig.started
        rig.release.set()


@both
async def test_an_unreadable_input_shows_the_wait_expiry_and_lets_others_run(
    project_tmp: Path, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Class 8: ``expires_at`` stays the wait expiry (here none), never the read deadline."""

    blocked: set[str] = set()
    read = DurableJobQueue._read_parts

    def guarded(self: DurableJobQueue, row: Any) -> tuple[bytes, ...]:
        if row.job_id in blocked:
            raise PermissionError("held by another program")
        return read(self, row)

    monkeypatch.setattr(DurableJobQueue, "_read_parts", guarded)
    async with ServiceRig(kind, project_tmp, scan_interval_seconds=0.05) as rig:
        for index in range(3):
            await rig.submit(f"busy-{index}")
        await until(lambda: rig.running == 2)
        blocked.add(rig.ids["busy-2"])
        await rig.submit("other", "actor-other")
        rig.release.set()
        await rig.finished("other", "actor-other")
        body = await rig.get("busy-2")
        assert body["queue"]["phase"] == "waiting" and body["queue"]["expires_at"] is None
        assert body["queue"]["reason"] == "queue_input_unreadable"
        blocked.clear()
        await rig.finished("busy-2")


# --- refusals -------------------------------------------------------------------------

BLOCKS = {
    "generation": "generation_pipeline.admission.queue",
    "correction": "correction.service.queue",
}


@both
async def test_storage_refusals_name_the_setting_the_limit_and_the_usage(
    project_tmp: Path, kind: str
) -> None:
    async with ServiceRig(kind, project_tmp / "small", disk_budget_bytes=16) as rig:
        reply = await rig.submit("large")
        body = reply.json()
        assert reply.status_code == 413 and body["error"] == "queue_request_exceeds_budget"
        assert body["setting"] == f"{BLOCKS[kind]}.disk_budget_bytes"
        assert body["limit"] == 16 and body["usage"] == 0 and body["requested"] > 16
        assert body["setting"] in body["detail"]
        size = body["requested"]
    async with ServiceRig(kind, project_tmp / "full", disk_budget_bytes=int(size * 1.5)) as rig:
        for index in range(2):  # Started jobs gave their queue bytes back.
            assert (await rig.submit(f"run-{index}")).status_code == 202
            await until(lambda wanted=index + 1: rig.running == wanted)
        assert (await rig.submit("wait-0")).status_code == 202
        reply = await rig.submit("wait-1")
        body = reply.json()
        assert reply.status_code == 429 and body["error"] == "queue_storage_budget"
        assert 0 < body["usage"] <= body["limit"] == int(size * 1.5)
        rig.release.set()
        await rig.finished("wait-0")
        # Bytes, not a count: the same request fits as soon as the line has moved.
        assert (await rig.submit("wait-1")).status_code == 202
    async with ServiceRig(kind, project_tmp / "disk", min_free_bytes=2**62) as rig:
        reply = await rig.submit("reserve")
        body = reply.json()
        assert reply.status_code == 507 and body["error"] == "queue_disk_reserve"
        assert body["setting"] == f"{BLOCKS[kind]}.min_free_bytes" and body["limit"] == 2**62
        assert 0 < body["usage"] < 2**62


@both
async def test_a_locked_store_answers_503_and_stores_nothing(project_tmp: Path, kind: str) -> None:
    async with ServiceRig(kind, project_tmp, held=False, busy_timeout_ms=60) as rig:
        lock = sqlite3.connect(rig.store.database_path, isolation_level=None)
        try:
            lock.execute("BEGIN IMMEDIATE")
            reply = await rig.submit("locked")
        finally:
            lock.close()
        body = reply.json()
        assert reply.status_code == 503 and body["error"] == "queue_store_busy", body
        assert body["setting"].endswith(".store.busy_timeout_ms") and body["limit"] == 60
        assert body["usage"] >= 50
        assert (await rig.submit("locked")).status_code == 202
        await rig.finished("locked")


@both
async def test_a_key_reused_for_another_request_keeps_its_public_code(
    project_tmp: Path, kind: str
) -> None:
    async with ServiceRig(kind, project_tmp) as rig:
        for index in range(3):
            await rig.submit(f"key-{index}")
        if kind == "generation":
            from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
            from tests.unit.test_generation_jobs_api import post

            body = {"prompt": PROMPT_TAGS, "n": 2}
            reply = await post(rig.client, body, key="key-2", headers=rig.headers("actor-1"))
            assert (reply.status_code, reply.json()) == (409, {"error": "idempotency_key_reused"})
        else:
            from test_correction_jobs_api import metadata, multipart
            from test_correction_runtime import png_bytes

            files = multipart(png_bytes(), "key-other")
            sent = metadata(png_bytes(), "key-other").replace(b"submit-key-other", b"submit-key-2")
            files["metadata"] = ("metadata.json", sent, "application/json")
            reply = await rig.client.post(PATHS[kind], files=files, headers=rig.headers("actor-1"))
            assert (reply.status_code, reply.json()) == (409, {"error": "correction_conflict"})
        rig.release.set()


# --- restart --------------------------------------------------------------------------


@both
async def test_restart_keeps_waiting_and_finished_jobs_and_runs_none_twice(
    project_tmp: Path, kind: str
) -> None:
    async with ServiceRig(kind, project_tmp) as first:
        first.release.set()
        await first.submit("done")
        await first.finished("done")
        first.release.clear()
        for name in ("run-0", "run-1", "wait-0", "wait-1", "wait-2"):
            await first.submit(name)
        await until(lambda: first.running == 2)
    interrupted = Counter(first.started)
    async with ServiceRig(kind, project_tmp, held=False) as second:
        second.ids = dict(first.ids)
        for name in first.ids:
            body = await second.finished(name)
            if name.startswith("wait"):
                assert second.ids[name] in second.started, (name, body)
        assert not set(second.started) & set(interrupted)
        assert max(Counter(second.started).values()) == 1


@both
@pytest.mark.parametrize("cut", ["claimed", "registered"])
async def test_a_stop_before_any_work_starts_the_job_once_after_the_restart(
    project_tmp: Path, kind: str, cut: str
) -> None:
    """The two durable cuts between the claim and the first work of a job."""

    async with ServiceRig(kind, project_tmp, scan_interval_seconds=3_600.0) as first:
        if cut == "claimed":
            first.service.hold_dispatch_while(lambda: True)
            assert (await first.submit("cut")).status_code == 202
            claim = await asyncio.to_thread(first.queue.claim_next, execution_seconds=600.0)
            assert isinstance(claim, QueueClaim)
        else:

            def fail(_claim: QueueClaim) -> None:
                raise OSError("test storage failure")

            first.queue.release_inputs = fail  # type: ignore[method-assign]
            assert (await first.submit("cut")).status_code == 202
            await until(lambda: first.store.get_job(first.ids["cut"]))
        assert first.started == []
    async with ServiceRig(kind, project_tmp, held=False) as second:
        second.ids = dict(first.ids)
        await second.finished("cut")
        assert second.started == [second.ids["cut"]]


@both
async def test_a_profile_change_ends_waiting_jobs_with_config_changed(
    project_tmp: Path, kind: str
) -> None:
    async with ServiceRig(kind, project_tmp) as first:
        for index in range(3):
            await first.submit(f"profile-{index}")
        await until(lambda: first.running == 2)
    async with ServiceRig(kind, project_tmp, held=False, config_sha256="d" * 64) as second:
        second.ids = dict(first.ids)
        body = await second.finished("profile-2")
        assert body["state"] == "failed" and body["queue"]["reason"] == "config_changed"
        assert second.started == []


@both
async def test_a_drain_starts_no_waiting_job_and_is_not_held_open_by_the_line(
    project_tmp: Path, kind: str
) -> None:
    """Class 5."""

    held = [False]
    async with ServiceRig(kind, project_tmp, scan_interval_seconds=0.05) as rig:
        for index in range(4):
            await rig.submit(f"drain-{index}")
        await until(lambda: rig.running == 2)
        held[0] = True
        rig.service.hold_dispatch_while(lambda: held[0])
        rig.release.set()
        await rig.finished("drain-0")
        await rig.finished("drain-1")
        await asyncio.sleep(0.15)
        assert (await rig.get("drain-2"))["queue"]["phase"] == "waiting"
        if kind == "correction":
            counters = rig.service.counters()
            assert (counters.requests_active, counters.queue_depth) == (0, 0)
        held[0] = False
        await rig.finished("drain-3")


async def test_an_in_process_correction_goes_before_the_public_line(project_tmp: Path) -> None:
    """Class 7: a running generation's own child never waits behind jobs of the queue."""

    from test_correction_jobs_api import CorrectionJobSubmissionEnvelope, metadata
    from test_correction_runtime import png_bytes

    async with ServiceRig("correction", project_tmp) as rig:
        for index in range(4):
            await rig.submit(f"line-{index}")
        await until(lambda: rig.running == 2)
        envelope = CorrectionJobSubmissionEnvelope.model_validate_json(
            metadata(png_bytes(), "child")
        )
        child = await rig.service._submit(envelope, png_bytes(), "actor-1", None)
        assert child.created
        rig.ids["child"] = "child"
        rig.release.set()
        await rig.finished("line-3")
        order = rig.names_started()
        assert order.index("child") == 2


# --- queued correction request --------------------------------------------------------


@pytest.mark.parametrize("bundle", [b"", b"bundle"])
@pytest.mark.parametrize("mask", [b"", b"mask"])
async def test_a_queued_correction_keeps_each_part_in_its_role(bundle: bytes, mask: bytes) -> None:
    prepared = PreparedCorrection(
        job_id="job-1",
        request_sha256=correction_request_digest(b"request", b"source", bundle, mask),
        preservation_mode="soft",
        preservation_mode_source="profile",
        source_media_type="image/png",
        named_edit=False,
        request_bytes=b"request",
        source_bytes=b"source",
        bundle_bytes=bundle,
        mask_bytes=mask,
    )
    parts = prepared.queue_parts("key-1")
    assert all(parts)  # The queue refuses an empty part.
    receipt = SimpleNamespace(job_id="job-1", request_sha256=prepared.request_sha256)

    def restore(items: tuple[bytes, ...]) -> tuple[PreparedCorrection, str]:
        claimed = SimpleNamespace(receipt=receipt, parts=items)
        return PreparedCorrection.from_queue(claimed)  # type: ignore[arg-type]

    assert restore(parts) == (prepared, "key-1")
    broken = [parts[:-1], (*parts, b"surplus"), (parts[0], parts[2], parts[1], *parts[3:])]
    if bundle and mask:
        broken.append((*parts[:3], mask, bundle))
    for items in broken:
        with pytest.raises(CorrectionRuntimeError):
            restore(items)


# --- pump -----------------------------------------------------------------------------


async def test_a_kick_during_a_pass_is_never_lost_and_a_failed_pass_recovers() -> None:
    seen: list[str] = []
    entered, go = asyncio.Event(), asyncio.Event()

    async def start_next() -> bool:
        seen.append("look")
        if len(seen) == 1:
            entered.set()
            await go.wait()
            raise RuntimeError("test failure")
        return False

    async def settle() -> None:
        seen.append("settle")

    import logging

    pump = QueuePump(
        start_next=start_next,
        settle_due=settle,
        own=asyncio.create_task,
        scan_interval_seconds=3_600.0,
        logger=logging.getLogger("test"),
    )
    pump.kick()
    await entered.wait()
    pump.kick()  # The pass has already looked: this job must still be found.
    go.set()
    await until(lambda: seen == ["look", "look"])
    pump.stop()
    pump.kick()
    await asyncio.sleep(0.01)
    assert seen == ["look", "look"]


async def test_a_pass_left_by_a_closed_event_loop_does_not_block_the_close(
    project_tmp: Path,
) -> None:
    """A runner that ends in its loop's shutdown starts a pass that this loop never finishes."""

    async def abandon() -> ServiceRig:
        rig = ServiceRig("generation", project_tmp)
        await rig.service.start()
        pump = rig.service._pump
        await until(lambda: pump._pass is not None and pump._pass.done())

        async def forever() -> bool:
            return await asyncio.Event().wait()

        pump._start_next = forever
        runner = asyncio.create_task(asyncio.Event().wait())
        runner.add_done_callback(rig.service._runner_ended)
        await asyncio.sleep(0)
        return rig

    def two_loops() -> None:
        rig = asyncio.run(abandon())
        assert [task.done() for task in rig.service._operations] == [False]
        asyncio.run(asyncio.wait_for(rig.service.aclose(), 10.0))

    await asyncio.to_thread(two_loops)


# --- configuration --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"), [("scan_interval_seconds", 0.25), ("max_concurrent_uploads", 11)]
)
async def test_new_queue_keys_take_a_value_and_have_no_default(field: str, value: object) -> None:
    payload = queue_settings_payload()
    assert getattr(QueueSettings.model_validate(payload | {field: value}), field) == value
    del payload[field]
    with pytest.raises(ValidationError, match=field):
        QueueSettings.model_validate(payload)


@both
async def test_the_retired_count_limit_is_refused_by_name(kind: str) -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    block, validate = (
        (settings["correction"]["service"], CorrectionServiceSettings.model_validate)
        if kind == "correction"
        else (
            settings["generation_pipeline"]["admission"],
            GenerationAdmissionSettings.model_validate,
        )
    )
    validate(block)
    with pytest.raises(ValidationError, match="max_queue_jobs is retired"):
        validate(block | {"max_queue_jobs": 8})


# --- kill runs ------------------------------------------------------------------------


async def test_killed_services_lose_no_job_and_run_none_twice(project_tmp: Path) -> None:
    """Twenty hard kills of a process that serves both stores, at spread points."""

    total = 80
    env = os.environ | {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}

    def child(mode: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(ROOT / "tests" / "unit" / "queue_service_rig.py"),
                str(project_tmp),
                str(total),
                mode,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
            cwd=ROOT,
        )

    def killed_round(index: int) -> None:
        process = child("serve")
        guard = threading.Timer(90, process.kill)
        guard.start()
        try:
            assert process.stdout is not None
            # Every fourth round dies during recovery, the others while jobs are served.
            wanted = "starting" if index % 4 == 3 else "ready"
            said: list[str] = []
            for line in process.stdout:
                said.append(line)
                if line.startswith(wanted):
                    break
            else:
                raise AssertionError("".join(said))
            time.sleep(0.05 + (index * 7 % 10) * 0.05)
            assert process.poll() is None, process.stdout.read()
        finally:
            process.kill()
            process.wait(30)
            guard.cancel()
            if process.stdout is not None:
                process.stdout.close()

    for index in range(KILLS):
        await asyncio.to_thread(killed_round, index)
    last = child("finish")
    output, _ = await asyncio.to_thread(last.communicate, None, 180)
    assert last.returncode == 0, output[-4_000:]
    for kind in KINDS:
        accepted = [line.split()[1] for line in lines(project_tmp / f"{kind}.accepted")]
        report = [json.loads(line) for line in lines(project_tmp / f"{kind}.report")]
        work = Counter(lines(project_tmp / f"{kind}.work"))
        assert len(set(accepted)) == len(report) == total
        assert {item["id"] for item in report} == set(accepted)
        assert all(item["phase"] == "finished" for item in report)
        assert max(work.values()) == 1, [item for item in work.items() if item[1] > 1]
        assert set(work) <= set(accepted)
        ended_by_kill = [item for item in report if item["id"] not in work]
        print(kind, Counter((item["state"], item["reason"]) for item in report), ended_by_kill)
        # A job without work is only the hand-over window: it ended with a reason, never lost.
        assert len(ended_by_kill) <= KILLS and all(item["reason"] for item in ended_by_kill)

"""The moments between line, claim and work in both queued services (R-263, R-267).

Every interleaving is forced with a gate on a real store call; only the models are scripted.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.openapi.utils import get_openapi
from test_automatic_dispatch import automatic_runtime
from test_automatic_recovery_and_stops import recover_once, refusing_authorizer, resting_job

from image_correction import job_queue
from image_correction.correction_http_client import _receipt_document
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_jobs_api import _OwnedRequestOperations
from image_correction.edit_e2e_service import EditServiceError
from image_correction.generation_http_client import parse_receipt
from image_correction.generation_jobs_api import _OwnedOperations
from image_correction.generation_pipeline import GenerationPipelineError, GenerationSubmission
from image_correction.job_queue import DurableJobQueue, QueuePump, UploadLane
from image_correction.resources import run_non_abandonable_thread
from image_correction.service_drain import DrainController
from image_correction.wp8_live_io import WP8LiveError, parse_job_receipt
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.queue_service_rig import KINDS, PATHS, ServiceRig, until

pytestmark = pytest.mark.asyncio
both = pytest.mark.parametrize("kind", KINDS)


class Gate:
    """Holds the worker thread that calls ``target.name`` until ``open`` is set."""

    def __init__(self, target: Any, name: str) -> None:
        self.entered, self.open = threading.Event(), threading.Event()
        self.calls = 0
        real = getattr(target, name)

        def held(*args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            self.entered.set()
            assert self.open.wait(30)
            return real(*args, **kwargs)

        setattr(target, name, held)


async def at_rest(rig: ServiceRig) -> None:
    """Wait for the pass of the start, so that a gate set next holds the first claim."""

    pump = rig.service._pump
    await until(lambda: pump._pass is not None and pump._pass.done())


def closing(rig: ServiceRig) -> asyncio.Task[None]:
    """Begin the close of the service. The stop is in force when this returns to the loop."""

    return asyncio.create_task(
        rig.service.aclose() if rig.kind == "generation" else rig.service.close()
    )


# --- F1: nothing starts once a drain or a close began ---------------------------------


@both
@pytest.mark.parametrize("stop", ["drain", "close"])
@pytest.mark.parametrize("cut", ["claim_next", "release_inputs"])
async def test_a_stop_set_during_a_start_leaves_the_job_for_the_next_process(
    project_tmp: Path, kind: str, stop: str, cut: str
) -> None:
    held = [False]
    async with ServiceRig(kind, project_tmp, held=False, scan_interval_seconds=3_600.0) as first:
        first.service.hold_dispatch_while(lambda: held[0])
        await at_rest(first)
        gate = Gate(first.queue, cut)
        assert (await first.submit("late")).status_code == 202
        await until(gate.entered.is_set)
        closed = None
        if stop == "drain":
            held[0] = True
        else:
            closed = closing(first)
            await until(lambda: first.service._pump._stopped)
        gate.open.set()
        if closed is None:
            await until(lambda: first.service._pump._pass.done())
            assert (await first.get("late"))["queue"]["phase"] == (
                "waiting" if cut == "claim_next" else "working"
            )
        else:
            await closed
            assert first.service.released
        assert first.started == []
        assert not first.queue.inputs_released(first.ids["late"])
    async with ServiceRig(kind, project_tmp, held=False) as second:
        second.ids = dict(first.ids)
        await second.finished("late")
        assert second.started == [second.ids["late"]]


async def test_a_drain_during_the_planning_setup_keeps_the_correction_queued(
    project_tmp: Path,
) -> None:
    """The correction row is stored and queued, so the next start plans it, once."""

    held = [False]
    async with ServiceRig("correction", project_tmp, held=False) as first:
        first.service.hold_dispatch_while(lambda: held[0])
        gate = Gate(first.service, "_planning_factory")
        await first.submit("late")
        await until(gate.entered.is_set)
        held[0] = True
        gate.open.set()
        await until(lambda: first.service._pump._pass.done())
        assert first.started == []
        row = first.store.get_job(first.ids["late"])
        assert row is not None and row.state is CorrectionJobState.QUEUED
    async with ServiceRig("correction", project_tmp, held=False) as second:
        second.ids = dict(first.ids)
        await second.finished("late")
        assert second.started == [second.ids["late"]]


async def test_a_close_cancels_running_work_while_a_launch_holds_the_lock(
    project_tmp: Path,
) -> None:
    async with ServiceRig("correction", project_tmp) as first:
        await first.submit("runs")
        await until(lambda: first.running == 1)
        gate = Gate(first.service, "_planning_factory")
        await first.submit("launching")
        await until(gate.entered.is_set)
        closed = closing(first)
        try:
            await until(lambda: first.running == 0)
            assert first.service._lock.locked() and not closed.done()
        finally:
            gate.open.set()
        await closed
        assert first.service.released and first.names_started() == ["runs"]
    async with ServiceRig("correction", project_tmp, held=False) as second:
        second.ids = dict(first.ids)
        await second.finished("launching")
        assert second.names_started() == ["launching"]


async def test_a_close_never_strands_a_job_that_waits_to_sign_off(project_tmp: Path) -> None:
    """A finished job needs the lock to leave the owner table. A close cannot cut that short."""

    async with ServiceRig("correction", project_tmp) as rig:
        await rig.submit("done")
        await until(lambda: rig.running == 1)
        task = rig.service._tasks[rig.ids["done"]]
        async with rig.service._lock:  # As a claim holds it.
            rig.release.set()
            await until(lambda: rig.store.get_job(rig.ids["done"]).state.is_terminal)
            await until(lambda: rig.service._lock._waiters)
            closed = closing(rig)
            await until(task.cancelling)
        await closed
        assert rig.service.released and rig.service._tasks == {}
        assert rig.queue.receipt(rig.ids["done"]).finished_at is not None


# --- F2: the upload cap counts the bodies in memory -----------------------------------


@both
@pytest.mark.parametrize("end", ["timeout", "abort"])
async def test_an_upload_keeps_its_turn_until_its_bytes_are_dropped(
    project_tmp: Path, kind: str, end: str
) -> None:
    async with ServiceRig(
        kind,
        project_tmp,
        max_concurrent_uploads=2,
        request_seconds=0.4 if end == "timeout" else 5.0,
    ) as rig:
        gate = Gate(rig.queue, "accept")
        sent = [asyncio.create_task(rig.submit(f"held-{index}")) for index in range(2)]
        await until(lambda: gate.calls == 2)
        if end == "abort":
            for task in sent:
                task.cancel()
        else:
            for task in sent:
                assert (await task).status_code >= 400
        third = asyncio.create_task(rig.submit("third"))
        # Without the cap the third body is with the store well within this time.
        await asyncio.sleep(0.2)
        assert gate.calls == 2 and not third.done()
        gate.open.set()
        assert (await third).status_code == 202
        await asyncio.gather(*sent, return_exceptions=True)
        rig.release.set()


@both
@pytest.mark.parametrize("cut", ["claim", "retire"])
async def test_drain_is_ordered_with_the_final_queue_commit(
    project_tmp: Path, kind: str, cut: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with ServiceRig(kind, project_tmp) as rig:
        await at_rest(rig)
        drain = DrainController(deadline_seconds=5)
        rig.service.hold_dispatch_while(lambda: drain.requested)
        bind = getattr(rig.service, "bind_dispatch_drain", None)
        if bind is not None:
            bind(drain)
        requested, entered, proceed = (threading.Event() for _ in range(3))
        observed = []
        write = rig.queue._write
        marker = (
            "SET state=?, started=?, deadline=?" if cut == "claim" else "SET retired=1 WHERE seq=?"
        )

        @contextmanager
        def observed_write():
            matched = False
            with write() as connection:

                class Connection:
                    def execute(self, sql, *args):
                        nonlocal matched
                        matched |= marker in sql
                        return connection.execute(sql, *args)

                    def __getattr__(self, name):
                        return getattr(connection, name)

                yield Connection()
                if matched:
                    entered.set()
                    assert proceed.wait(5)
                    observed.append(drain.requested)

        monkeypatch.setattr(rig.queue, "_write", observed_write)
        assert (await rig.submit("commit")).status_code == 202
        await until(entered.is_set)

        def request_drain() -> None:
            requested.set()
            drain.request("http")

        stop = asyncio.create_task(asyncio.to_thread(request_drain))
        try:
            await until(requested.is_set)
            await asyncio.wait((stop,), timeout=0.25)
        finally:
            proceed.set()
            await stop
        await at_rest(rig)
        assert observed == [False]
        assert drain.requested


@both
async def test_drain_orders_before_a_claim_with_input_read_in_progress(
    project_tmp: Path, kind: str
) -> None:
    async with ServiceRig(kind, project_tmp) as rig:
        await at_rest(rig)
        drain = DrainController(deadline_seconds=5)
        rig.service.bind_dispatch_drain(drain)
        gate = Gate(rig.queue, "_read_parts")
        assert (await rig.submit("reading")).status_code == 202
        await until(gate.entered.is_set)
        stop = asyncio.create_task(asyncio.to_thread(drain.request, "http"))
        try:
            await asyncio.wait_for(asyncio.shield(stop), 3)
        finally:
            gate.open.set()
            await stop
        await at_rest(rig)
        assert (await rig.get("reading"))["queue"]["phase"] == "waiting"
        assert not rig.queue.inputs_released(rig.ids["reading"])


@both
async def test_upload_turn_returns_after_cancelled_owner_joins_validator(kind: str) -> None:
    lane = UploadLane(1)
    entered, proceed = threading.Event(), threading.Event()
    operations = (
        _OwnedOperations(shutdown_timeout_seconds=0.05)
        if kind == "generation"
        else _OwnedRequestOperations(shutdown_timeout_seconds=0.05)
    )

    def validate() -> None:
        entered.set()
        assert proceed.wait(5)

    async def request() -> None:
        async with lane.turn() as turn:
            work = run_non_abandonable_thread(validate)
            if isinstance(operations, _OwnedOperations):
                await operations.run(work, timeout_seconds=5, turn=turn)
            else:
                await operations.run(
                    work, deadline_monotonic=asyncio.get_running_loop().time() + 5, turn=turn
                )

    request_task = asyncio.create_task(request())
    close = None
    try:
        await until(entered.is_set)
        (work_task,) = operations._tasks
        close = asyncio.create_task(operations.close())
        await until(work_task.cancelling)
        assert lane._turns.locked() and not close.done()
    finally:
        proceed.set()
        if close is not None:
            await asyncio.wait_for(close, 5)
        await asyncio.gather(request_task, return_exceptions=True)
    assert request_task.cancelled()
    assert not lane._turns.locked()


@pytest.mark.parametrize("route", ["deliverable", "candidates/0", "details", "plan-review-bundle"])
async def test_result_lookup_remains_owned_during_registration(
    project_tmp: Path, route: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with ServiceRig("correction", project_tmp) as rig:
        held = [True]
        rig.service.hold_dispatch_while(lambda: held[0])
        assert (await rig.submit("register")).status_code == 202
        job_id = rig.ids["register"]
        endpoint = f"{PATHS['correction']}/{job_id}/{route}"
        entered, proceed = threading.Event(), threading.Event()
        get_job = rig.store.get_job

        def paused_read(key: str):
            row = get_job(key)
            if key == job_id and row is None and not entered.is_set():
                entered.set()
                assert proceed.wait(5)
            return row

        monkeypatch.setattr(rig.store, "get_job", paused_read)
        pending = asyncio.create_task(rig.client.get(endpoint, headers=rig.headers("actor-1")))
        try:
            await until(entered.is_set)
            held[0] = False
            rig.service._pump.kick()
            await until(lambda: rig.running == 1)
        finally:
            proceed.set()
        reply = await pending
        assert reply.status_code == 409, reply.text
        assert reply.json() == {"error": "correction_job_not_started"}
        foreign = await rig.client.get(endpoint, headers=rig.headers("actor-other"))
        assert foreign.status_code == (404 if route in {"deliverable", "candidates/0"} else 403)


@pytest.mark.parametrize("retry", [False, True])
async def test_wall_rollback_does_not_restore_generation_claim_time(
    project_tmp: Path, retry: bool
) -> None:
    async with ServiceRig("generation", project_tmp) as rig:
        await at_rest(rig)
        service = rig.service
        budget = 9_000
        deadlines = service._settings.deadlines.model_copy(update={"job_seconds": budget})
        service._settings = service._settings.model_copy(update={"deadlines": deadlines})
        wall, now = service._clock(), [100.0]
        offset = [timedelta()]
        service._monotonic = lambda: now[0]
        service._clock = rig.queue._clock = lambda: wall + offset[0]
        claim_next = rig.queue.claim_next

        def delayed_return(**kwargs: Any) -> Any:
            result = claim_next(**kwargs)
            if result is not None:
                now[0] += budget / 3
                offset[0] -= timedelta(seconds=budget)
            return result

        rig.queue.claim_next = delayed_return
        if retry:
            register = service._register_claim

            async def fail_once(*args: Any) -> Any:
                service._register_claim = register
                raise OSError("scripted registration failure")

            service._register_claim = fail_once
        assert (await rig.submit("clock")).status_code == 202
        if retry:
            await at_rest(rig)
            now[0] += budget / 3
            offset[0] -= timedelta(seconds=budget)
            await service._start_unstarted(rig.ids["clock"])
        await until(lambda: rig.running == 1)
        run = service._runs[rig.ids["clock"]]
        assert run.deadline_monotonic == 100.0 + budget


async def test_generation_restart_uses_the_stored_utc_claim_deadline(project_tmp: Path) -> None:
    wall = datetime.now(UTC)
    async with ServiceRig("generation", project_tmp) as first:
        await at_rest(first)
        first.service._clock = first.queue._clock = lambda: wall
        first.service._monotonic = lambda: 100.0
        budget = first.service._settings.deadlines.job_seconds

        async def pause_registration(*_args: object) -> None:
            raise OSError("scripted registration failure")

        first.service._register_claim = pause_registration
        assert (await first.submit("restart")).status_code == 202
        await at_rest(first)
        job_id = first.ids["restart"]
        claim = first.queue.receipt(job_id)
        assert claim is not None and claim.deadline_at == wall + timedelta(seconds=budget)

    second = ServiceRig("generation", project_tmp)
    second.service._monotonic = lambda: 200.0
    second.service._clock = second.queue._clock = lambda: wall + timedelta(seconds=1_000)
    async with second:
        await until(lambda: second.running == 1)
        assert second.service._runs[job_id].deadline_monotonic == 200.0 + budget - 1_000


async def test_generation_admission_keeps_turn_after_its_parent_is_cancelled(
    project_tmp: Path,
) -> None:
    async with ServiceRig("generation", project_tmp) as rig:
        await at_rest(rig)
        gate = Gate(rig.queue, "accept")
        lane = UploadLane(1)
        operations = _OwnedOperations(shutdown_timeout_seconds=0.05)

        async def submit() -> None:
            async with lane.turn() as turn:
                await operations.run(
                    rig.service.submit(
                        actor_id="actor-1",
                        idempotency_key="shielded",
                        submission=GenerationSubmission(PROMPT_TAGS),
                        turn=turn,
                    ),
                    timeout_seconds=5,
                    turn=turn,
                )

        request_task = asyncio.create_task(submit())
        try:
            await until(gate.entered.is_set)
            await asyncio.wait_for(operations.close(), 5)
            with pytest.raises(asyncio.CancelledError):
                await request_task
            assert lane._turns.locked()
        finally:
            gate.open.set()
            if not request_task.done():
                await asyncio.gather(request_task, return_exceptions=True)
        await until(lambda: not lane._turns.locked())


@pytest.mark.parametrize("end", ["result", "error", "cancel"])
async def test_a_turn_is_free_only_after_work_ends(end: str) -> None:

    lane, work = UploadLane(1), asyncio.get_running_loop().create_future()
    async with lane.turn() as turn:
        turn.carry(work)
    assert lane._turns.locked()
    if end == "result":
        work.set_result(None)
    elif end == "error":
        work.set_exception(OSError("test failure"))
        assert work.exception()
    else:
        work.cancel()
    await asyncio.sleep(0)
    assert not lane._turns.locked()


@both
async def test_a_refused_upload_gives_its_turn_back(project_tmp: Path, kind: str) -> None:
    media = "application/json" if kind == "generation" else "multipart/form-data; boundary=x"
    async with ServiceRig(kind, project_tmp, max_concurrent_uploads=2) as rig:
        for index in range(5):
            reply = await rig.client.post(
                PATHS[kind],
                content=b"not a request",
                headers={
                    "content-type": media,
                    "idempotency-key": f"bad-{index}",
                    **rig.headers("actor-1"),
                },
            )
            assert reply.status_code in (400, 422), reply.text
        assert (await rig.submit("good")).status_code == 202
        rig.release.set()


# --- F3: every route knows a waiting job ----------------------------------------------


@both
async def test_every_job_route_knows_a_waiting_job(project_tmp: Path, kind: str) -> None:
    async with ServiceRig(kind, project_tmp) as rig:
        for index in range(3):
            await rig.submit(f"line-{index}")
        await until(lambda: rig.running == 2)
        prefix = PATHS[kind] + "/{job_id}"
        # Read from the application, so a route added later is covered too.
        document = get_openapi(title="test", version="1", routes=rig.app.routes)
        routes = [
            (method.upper(), path)
            for path, methods in document["paths"].items()
            if path.startswith(prefix)
            for method in methods
        ]
        assert len(routes) >= 6
        for method, template in routes:
            if template.endswith("/cancel"):
                continue
            path = template.replace("{job_id}", rig.ids["line-2"])
            path = path.replace("{ordinal}", "0").replace("{index}", "0")
            sent = {} if method == "GET" else {"json": {}}
            reply = await rig.client.request(method, path, headers=rig.headers("actor-1"), **sent)
            if kind == "correction" and template != prefix:
                assert (reply.status_code, reply.json()) == (
                    409,
                    {"error": "correction_job_not_started"},
                ), (method, template)
            else:
                assert reply.status_code not in (403, 404), (method, template, reply.text)
            foreign = await rig.client.request(
                method, path, headers=rig.headers("actor-other"), **sent
            )
            assert foreign.status_code != 409 and "queue" not in foreign.json(), template
        rig.release.set()


# --- F4: a stored job starts only under its own profile -------------------------------


@both
@pytest.mark.parametrize("digest", ["c" * 64, "d" * 64])
async def test_a_job_stopped_after_the_handover_is_checked_against_the_profile(
    project_tmp: Path, kind: str, digest: str
) -> None:
    async def stop_here(*_args: object, **_kwargs: object) -> None:
        return None

    async with ServiceRig(kind, project_tmp, held=False) as first:
        step = "_publish_claimed" if kind == "generation" else "_start_planning_locked"
        setattr(first.service, step, stop_here)
        await first.submit("stored")
        await until(lambda: first.queue.inputs_released(first.ids["stored"]))
        assert first.started == []
    async with ServiceRig(kind, project_tmp, held=False, config_sha256=digest) as second:
        second.ids = dict(first.ids)
        body = await second.finished("stored")
        if digest == "c" * 64:
            assert kind == "generation" or second.started == [second.ids["stored"]]
            assert body["reason_code"] != "config_changed"
        else:
            assert (body["state"], body["reason_code"]) == ("failed", "config_changed")
            assert body["queue"]["reason"] == "config_changed" and second.started == []


async def test_a_resting_automatic_job_of_another_profile_ends_without_work(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[str] = []
    runtime = automatic_runtime(project_tmp, [], authorizer=refusing_authorizer(attempts))
    plain = resting_job(runtime.store, "rest-other")
    cancelled = resting_job(runtime.store, "rest-cancelled")
    runtime.store.request_cancel(cancelled.job_id, expected_etag=cancelled.etag)
    receipt = SimpleNamespace(config_sha256="d" * 64)
    monkeypatch.setattr(DurableJobQueue, "receipt", lambda _self, _job_id: receipt)
    await recover_once(runtime, project_tmp)
    ended = runtime.store.get_job(plain.job_id)
    assert (ended.state, ended.reason_code) == (CorrectionJobState.FAILED, "config_changed")
    assert runtime.store.get_job(cancelled.job_id).state is CorrectionJobState.CANCELLED
    assert attempts == []
    await runtime.close()


# --- F5: one receipt, one story -------------------------------------------------------


# The production readers of a status reply, each as (body, job id) -> version.
READERS: dict[str, tuple[Callable[[bytes, str], int], ...]] = {
    "generation": (lambda data, job: parse_receipt(data, expected_job_id=job).version,),
    "correction": (
        lambda data, job: parse_job_receipt(data, expected_job_id=job, max_bytes=65_536).version,
        lambda data, job: _receipt_document(data, job)["version"],
    ),
}


def read_receipt(kind: str, body: dict[str, Any]) -> list[int]:
    return [reader(json.dumps(body).encode(), body["job_id"]) for reader in READERS[kind]]


@both
async def test_the_readers_take_the_receipt_of_every_phase(project_tmp: Path, kind: str) -> None:
    async with ServiceRig(kind, project_tmp) as rig:
        gate = Gate(rig.queue, "register_inputs")
        for name in ("claimed", "waits", "ends"):
            await rig.submit(name)
        await until(gate.entered.is_set)
        body = await rig.get("claimed")
        assert body["queue"]["phase"] == "working" and body["queue"]["started_at"] is not None
        assert body["version"] == 1 and set(read_receipt(kind, body)) == {1}
        body = await rig.get("waits")
        assert body["version"] == 0 and set(read_receipt(kind, body)) == {0}
        gate.open.set()
        await until(lambda: rig.running == 2)
        reply = await rig.cancel("ends")
        assert reply.json()["version"] == 1 and set(read_receipt(kind, reply.json())) == {1}
        rig.release.set()
        body = await rig.finished("claimed")
        assert body["version"] > 1 and set(read_receipt(kind, body)) == {body["version"]}


@both
async def test_the_readers_refuse_a_receipt_that_contradicts_itself(
    project_tmp: Path, kind: str
) -> None:
    async with ServiceRig(kind, project_tmp) as rig:
        for index in range(3):
            await rig.submit(f"read-{index}")
        await until(lambda: rig.running == 2)
        waiting, working = await rig.get("read-2"), await rig.get("read-0")
        rig.release.set()
        done = await rig.finished("read-0")
    end = {"finished_at": done["queue"]["finished_at"], "phase": "finished"}
    over = {key: done[key] for key in ("terminal_at",) if key in done}
    contradictions = [
        waiting | {"state": "completed"} | over,
        waiting | {"version": 1},
        waiting | {"queue": working["queue"]},
        waiting | {"queue": waiting["queue"] | {"phase": "working"}},
        waiting | {"queue": waiting["queue"] | end},
        waiting | {"queue": waiting["queue"] | end, "version": 1},
        waiting | {"queue": waiting["queue"] | end, "version": 1, "state": "completed"} | over,
        waiting | {"queue": waiting["queue"] | {"contract": "job-queue/2"}},
        waiting | {"queue": {k: v for k, v in waiting["queue"].items() if k != "phase"}},
        working | {"queue": waiting["queue"]},
        working | {"version": 0},
        working | {"queue": working["queue"] | end},
        done | {"version": 0},
    ]
    for index, body in enumerate(contradictions):
        for reader in READERS[kind]:
            with pytest.raises((WP8LiveError, GenerationPipelineError, EditServiceError)):
                reader(json.dumps(body).encode(), body["job_id"])
                raise AssertionError(index, body)


async def test_a_queue_end_written_before_the_row_still_reads_as_working(
    project_tmp: Path,
) -> None:
    """The row decides whether a stored job is over; the queue may know the end first."""

    async with ServiceRig("correction", project_tmp) as rig:
        await rig.submit("lag")
        await until(lambda: rig.running == 1)
        claim = rig.service._claims[rig.ids["lag"]]
        await asyncio.to_thread(
            rig.queue.finish, claim, state=CorrectionJobState.TIMED_OUT, reason="deadline_exceeded"
        )
        body = await rig.get("lag")
        assert body["state"] == "planning" and body["queue"]["phase"] == "working"
        assert body["queue"]["finished_at"] is None and body["queue"]["reason"] is None
        assert set(read_receipt("correction", body)) == {body["version"]}
        rig.release.set()


# --- F6: the working time starts at the claim -----------------------------------------


async def test_time_before_the_claim_is_not_charged_to_the_generation(project_tmp: Path) -> None:
    async with ServiceRig("generation", project_tmp) as rig:
        service, late = rig.service, [0.0]
        budget = service._settings.deadlines.job_seconds
        await at_rest(rig)
        monotonic, claim_next = service._monotonic, rig.queue.claim_next
        service._monotonic = lambda: monotonic() + late[0]

        def slow_claim(**kwargs: Any) -> Any:
            late[0] = budget * 0.8  # The store was busy this long before the claim began.
            return claim_next(**kwargs)

        rig.queue.claim_next = slow_claim
        await rig.submit("late")
        await until(lambda: rig.running == 1)
        run = service._runs[rig.ids["late"]]
        assert budget * 0.5 < run.deadline_monotonic - service._monotonic() <= budget
        rig.release.set()


# --- F7: work of a closed event loop is not work --------------------------------------


@both
@pytest.mark.parametrize("wait_first", [False, True])
async def test_a_pass_left_by_a_closed_event_loop_never_blocks_the_release(
    project_tmp: Path, kind: str, wait_first: bool
) -> None:
    def passes(rig: ServiceRig) -> set[asyncio.Task[Any]]:
        return rig.service._operations if kind == "generation" else rig.service._passes

    async def abandon() -> ServiceRig:
        rig = ServiceRig(kind, project_tmp)
        await (rig.service.start() if kind == "generation" else rig.service.recover())
        pump = rig.service._pump
        await at_rest(rig)

        async def forever() -> bool:
            return await asyncio.Event().wait()

        pump._start_next = forever
        ended = asyncio.create_task(asyncio.Event().wait())
        # A job that ends in the shutdown of its loop starts a pass this loop never finishes.
        ended.add_done_callback(lambda _task: pump.kick())
        await asyncio.sleep(0)
        return rig

    async def finish(rig: ServiceRig) -> None:
        async with asyncio.timeout(10):
            if wait_first and kind == "generation":
                await rig.service.wait_idle()
                assert not rig.service.has_owned_work
            await closing(rig)

    def two_loops() -> None:
        rig = asyncio.run(abandon())
        assert [task.done() for task in passes(rig)] == [False]
        asyncio.run(finish(rig))
        assert rig.service.released and not passes(rig)

    await asyncio.to_thread(two_loops)


async def test_a_later_loop_can_start_a_pass_again() -> None:
    seen: list[str] = []

    async def look() -> bool:
        seen.append("look")
        return len(seen) == 1 and await asyncio.Event().wait()

    pump = make_pump(look, 3_600.0)

    async def abandon() -> None:
        asyncio.create_task(asyncio.Event().wait()).add_done_callback(lambda _task: pump.kick())
        await asyncio.sleep(0)

    async def again() -> None:
        pump.kick()
        await until(lambda: len(seen) == 2)
        assert not pump._timer.done()

    await asyncio.to_thread(asyncio.run, abandon())
    assert seen == ["look"] and not pump._pass.done()
    await asyncio.to_thread(asyncio.run, again())


# --- F8: the scan interval is used as configured --------------------------------------


def make_pump(start_next: Callable[[], Any], interval: float) -> QueuePump:
    async def settle() -> None:
        return None

    return QueuePump(
        start_next=start_next,
        settle_due=settle,
        own=asyncio.create_task,
        scan_interval_seconds=interval,
        logger=logging.getLogger("test"),
    )


async def test_a_long_scan_interval_reaches_the_timer_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def nothing() -> bool:
        return False

    asked: list[float] = []

    async def record(seconds: float) -> None:
        asked.append(seconds)
        await asyncio.Event().wait()

    pump = make_pump(nothing, 3_000_000.0)
    monkeypatch.setattr(job_queue, "asyncio", SimpleNamespace(**vars(asyncio) | {"sleep": record}))
    pump.kick()
    for _ in range(5):
        await asyncio.sleep(0)
    pump.stop()
    assert asked == [3_000_000.0]

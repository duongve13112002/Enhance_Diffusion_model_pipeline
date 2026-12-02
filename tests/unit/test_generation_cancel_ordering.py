"""SQLite job lifecycle races, exercised with event barriers and scripted CPU callbacks."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

import pytest

from image_correction.generation_jobs import (
    GenerationJobConflictError,
    GenerationJobState,
    GenerationJobStore,
    GenerationJobStoreError,
)
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    StageFailureError,
)
from image_correction.image_generation import GenerationError
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import build_store, make_service, pipeline_settings
from tests.unit.test_generation_correction_lifecycle import settings_for
from tests.unit.test_generation_correction_stage import StubCorrector, failing_stages
from tests.unit.test_generation_pipeline_failures import ACTOR, manual_settings, retrieval_setup
from tests.unit.test_generation_resume_pipeline import crash, restart, waiting_under_resume


class ObservedLock(asyncio.Lock):
    def __init__(self) -> None:
        super().__init__()
        self.queued = asyncio.Event()

    async def acquire(self) -> Literal[True]:
        if self.locked():
            self.queued.set()
        return await super().acquire()


async def first_event(*events: asyncio.Event) -> None:
    waits = [asyncio.create_task(event.wait()) for event in events]
    try:
        await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for waiter in waits:
            waiter.cancel()
        await asyncio.gather(*waits, return_exceptions=True)


@pytest.mark.asyncio
async def test_plan_cannot_enter_from_a_snapshot_older_than_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, stages, store = make_service(tmp_path)
    await service.start()
    lock = ObservedLock()
    monkeypatch.setattr(service, "_owner_lock", lock)
    observed, read_now = asyncio.Event(), asyncio.Event()
    committed, signal_now = asyncio.Event(), asyncio.Event()
    entered, leave_stage = asyncio.Event(), asyncio.Event()
    calls_after_cancel: list[bool] = []
    original_db = service._db

    async def db(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        result = await original_db(function, *args, **kwargs)
        if (
            function == store.get_job
            and result is not None
            and result.state is GenerationJobState.PLANNING
            and not observed.is_set()
        ):
            observed.set()
            await read_now.wait()
        elif function == store.request_cancel:
            assert result.cancel_requested
            committed.set()
            await signal_now.wait()
        return result

    async def plan(context: Any) -> None:
        row = store.get_job(context.job_id)
        assert row is not None
        calls_after_cancel.append(row.cancel_requested)
        entered.set()
        await leave_stage.wait()

    stages.on_plan = plan
    monkeypatch.setattr(service, "_db", db)
    cancel = None
    try:
        async with asyncio.timeout(15):
            job, _ = await service.submit(
                actor_id=ACTOR,
                idempotency_key="admission",
                submission=GenerationSubmission(prompt=stages.plan_text),
            )
            await observed.wait()
            cancel = asyncio.create_task(service.cancel(ACTOR, job.job_id))
            await first_event(committed, lock.queued)
            read_now.set()
            await entered.wait()
            await committed.wait()  # The callback cannot hold the owner lock while running.
            signal_now.set()
            assert (await cancel).state is GenerationJobState.CANCELLED
            assert calls_after_cancel == [False]
    finally:
        read_now.set()
        signal_now.set()
        leave_stage.set()
        if cancel is not None:
            await asyncio.gather(cancel, return_exceptions=True)
        await service.aclose()


@pytest.mark.asyncio
async def test_close_drains_a_claimed_restored_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crashed = await waiting_under_resume(tmp_path)
    service, stages, _ = await restart(crashed, tmp_path, clock=lambda: NOW)
    reached_write, permit_write, closing = asyncio.Event(), asyncio.Event(), asyncio.Event()
    write_after_teardown: list[bool] = []
    original_db = service._db
    original_close = service._close

    async def db(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        if function == crashed.store.finalize:
            reached_write.set()
            await permit_write.wait()
            write_after_teardown.append(stages.closed)
        return await original_db(function, *args, **kwargs)

    async def close() -> None:
        closing.set()
        await original_close()

    monkeypatch.setattr(service, "_db", db)
    monkeypatch.setattr(service, "_close", close)
    selected = asyncio.create_task(service.select(ACTOR, crashed.job_id, 0))
    shutdown = None
    try:
        async with asyncio.timeout(15):
            await reached_write.wait()
            shutdown = asyncio.create_task(service.aclose())
            await closing.wait()
            if not service._concluding:
                # The original path has no owner to wait on. Capture its actual teardown.
                await shutdown
            permit_write.set()
            await shutdown
            result = await selected
            assert result.state is GenerationJobState.COMPLETED
            assert write_after_teardown == [False]
    finally:
        permit_write.set()
        await asyncio.gather(selected, return_exceptions=True)
        await service.aclose()


@pytest.mark.asyncio
async def test_cancel_committed_while_releasing_wins_over_planner_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, stages, store = make_service(tmp_path)
    await service.start()
    releasing, release_now, committed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    original_db, original_release = service._db, stages.release

    async def fail(_context: Any) -> None:
        raise StageFailureError("planner_execution_failed")

    async def release(job_id: str) -> None:
        releasing.set()
        await release_now.wait()
        await original_release(job_id)

    async def db(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        result = await original_db(function, *args, **kwargs)
        if function == store.request_cancel:
            assert result.cancel_requested
            committed.set()
        return result

    stages.on_plan = fail
    monkeypatch.setattr(stages, "release", release)
    monkeypatch.setattr(service, "_db", db)
    cancel = None
    try:
        async with asyncio.timeout(15):
            job, _ = await service.submit(
                actor_id=ACTOR,
                idempotency_key="finalize",
                submission=GenerationSubmission(prompt=stages.plan_text),
            )
            await releasing.wait()
            cancel = asyncio.create_task(service.cancel(ACTOR, job.job_id))
            await committed.wait()
            release_now.set()
            result = await cancel
            assert (result.state, result.reason_code) == (
                GenerationJobState.CANCELLED,
                "cancelled_by_caller",
            )
    finally:
        release_now.set()
        if cancel is not None:
            await asyncio.gather(cancel, return_exceptions=True)
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["fail", "resume"])
@pytest.mark.parametrize("path", ["live", "restored", "restored_timer"])
async def test_owned_selection_finishes_before_the_next_instance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: str, path: str
) -> None:
    settings = manual_settings()
    store = build_store(tmp_path, interruption_policy=policy)
    fire = asyncio.Event()

    async def timer(_seconds: float) -> None:
        await fire.wait()

    service, stages, _ = make_service(
        tmp_path, settings=settings, store=store, clock=lambda: NOW, sleep=timer
    )
    await service.start()
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="manual",
        submission=GenerationSubmission(prompt=stages.plan_text),
    )
    await asyncio.wait_for(service.wait_idle(), 15)
    assert (await service.get(ACTOR, job.job_id)).state is GenerationJobState.AWAITING_SELECTION
    if path != "live":
        await service.aclose()
        service, stages, _ = make_service(
            tmp_path, settings=settings, store=store, clock=lambda: NOW, sleep=timer
        )
        await service.start()
    at_write, permit_write, closing = asyncio.Event(), asyncio.Event(), asyncio.Event()
    ownership: list[tuple[bool, bool]] = []
    original_db, original_close = service._db, service._close

    async def db(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        if function == store.finalize:
            at_write.set()
            await permit_write.wait()
            hold = service._instance
            ownership.append((hold is not None and hold.held, stages.closed))
        return await original_db(function, *args, **kwargs)

    async def close() -> None:
        closing.set()
        await original_close()

    monkeypatch.setattr(service, "_db", db)
    monkeypatch.setattr(service, "_close", close)
    select = None
    successor, successor_stages, _ = make_service(
        tmp_path, settings=settings, store=store, clock=lambda: NOW, sleep=timer
    )
    try:
        async with asyncio.timeout(15):
            if path == "restored_timer":
                fire.set()
            else:
                select = asyncio.create_task(service.select(ACTOR, job.job_id, 0))
            await at_write.wait()
            assert job.job_id in service._concluding
            if select is not None:
                select.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await select
            close_task = asyncio.create_task(service.aclose())
            await closing.wait()
            permit_write.set()
            await close_task
            ended = await service.get(ACTOR, job.job_id)
            assert ended.state is GenerationJobState.COMPLETED
            assert ownership == [(True, False)]
            assert service._instance is not None and not service._instance.held
            assert await successor.start() == ()
            assert (await successor.get(ACTOR, job.job_id)).version == ended.version
            assert successor_stages.names() == []
    finally:
        permit_write.set()
        if select is not None:
            await asyncio.gather(select, return_exceptions=True)
        await service.aclose()
        await successor.aclose()


def create_open_row(store: GenerationJobStore) -> str:
    job, _ = store.create_job(
        actor_id=ACTOR,
        idempotency_key="arbitration",
        request_sha256="1" * 64,
        config_sha256="c" * 64,
        deadline_at=NOW + timedelta(seconds=60),
        now=NOW,
    )
    return job.job_id


@pytest.mark.parametrize(
    "proposed",
    [GenerationJobState.COMPLETED, GenerationJobState.FAILED, GenerationJobState.TIMED_OUT],
)
def test_finalize_prefers_a_durable_cancel_and_discards_conflicting_result(
    tmp_path: Path, proposed: GenerationJobState
) -> None:
    store = build_store(tmp_path)
    job_id = create_open_row(store)
    flagged = store.request_cancel(job_id)
    ended, applied = store.finalize(
        job_id,
        expected_version=flagged.version,
        expected_resumes=0,
        terminal_state=proposed,
        reason_code="proposed",
        record_update={
            "result": {"passed": True},
            "pass_proof": {"bound": True},
            "deliverable": {"state": proposed.value},
            "diagnostic": "kept",
        },
        now=NOW,
    )
    assert applied and (ended.state, ended.reason_code, ended.version) == (
        GenerationJobState.CANCELLED,
        "cancelled_by_caller",
        flagged.version + 1,
    )
    assert ended.record == {"diagnostic": "kept", "failure": "cancelled_by_caller"}
    assert store.request_cancel(job_id) == ended


def test_cancel_cannot_give_a_stale_epoch_or_version_the_terminal_write(tmp_path: Path) -> None:
    store = build_store(tmp_path, interruption_policy="resume")
    job_id = create_open_row(store)
    row = store.get_job(job_id)
    assert row is not None
    claim = store.claim_resume(
        job_id, expected_version=row.version, now=NOW, config_sha256="c" * 64
    )
    flagged = store.request_cancel(job_id)
    with pytest.raises(GenerationJobConflictError, match="job_superseded"):
        store.finalize(
            job_id,
            expected_version=None,
            expected_resumes=0,
            terminal_state=GenerationJobState.FAILED,
            reason_code="proposed",
            record_update=None,
            now=NOW,
        )
    with pytest.raises(GenerationJobConflictError, match="job_version_stale"):
        store.finalize(
            job_id,
            expected_version=claim.job.version,
            expected_resumes=1,
            terminal_state=GenerationJobState.FAILED,
            reason_code="proposed",
            record_update=None,
            now=NOW,
        )
    assert store.get_job(job_id) == flagged and not flagged.terminal
    ended, applied = store.finalize(
        job_id,
        expected_version=flagged.version,
        expected_resumes=1,
        terminal_state=GenerationJobState.FAILED,
        reason_code="proposed",
        record_update=None,
        now=NOW,
    )
    assert applied and ended.state is GenerationJobState.CANCELLED


@pytest.mark.parametrize("path", ["fail", "resume", "claim"])
def test_restart_arbitrates_cancel_before_expiry_and_configuration(
    tmp_path: Path, path: str
) -> None:
    store = build_store(tmp_path, interruption_policy="fail" if path == "fail" else "resume")
    job_id = create_open_row(store)
    flagged = store.request_cancel(job_id)
    after_deadline = flagged.deadline_at + timedelta(seconds=1)
    if path == "claim":
        claim = store.claim_resume(
            job_id, expected_version=flagged.version, now=after_deadline, config_sha256="d" * 64
        )
        assert claim.terminal == (GenerationJobState.CANCELLED, "cancelled_by_caller")
    else:
        assert store.recover_interrupted(now=after_deadline, config_sha256="d" * 64) == (
            (job_id, GenerationJobState.CANCELLED, "cancelled_by_caller"),
        )
    result = store.get_job(job_id)
    assert result is not None and result.record["failure"] == "cancelled_by_caller"
    assert result.record.get("deliverable") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel_first", [True, False])
async def test_correction_result_and_cancel_follow_parent_commit_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cancel_first: bool
) -> None:
    settings = settings_for("auto", "always")
    corrector = StubCorrector()
    service, stages, store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=corrector
    )
    await service.start()
    at_write, permit_write, committed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    original_db = service._db

    async def db(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        if function == store.finalize:
            at_write.set()
            await permit_write.wait()
        result = await original_db(function, *args, **kwargs)
        if function == store.request_cancel:
            committed.set()
        return result

    monkeypatch.setattr(service, "_db", db)
    cancel = None
    try:
        async with asyncio.timeout(15):
            job, _ = await service.submit(
                actor_id=ACTOR,
                idempotency_key="corrected",
                submission=GenerationSubmission(prompt=stages.plan_text),
            )
            await at_write.wait()
            assert len(corrector.calls) == 1 and corrector.running == 0
            if cancel_first:
                cancel = asyncio.create_task(service.cancel(ACTOR, job.job_id))
                await committed.wait()
            permit_write.set()
            await service.wait_idle()
            result = await service.get(ACTOR, job.job_id)
            if cancel_first:
                assert cancel is not None and await cancel == result
                assert result.state is GenerationJobState.NOT_COMPLETED
                assert result.record["correction"]["status"] == "cancelled"
                assert result.record["deliverable"]["kind"] == "generation"
                assert "pass_proof" not in result.record
            else:
                assert result.state is GenerationJobState.COMPLETED
                with pytest.raises(GenerationPipelineError, match="job_already_terminal"):
                    await service.cancel(ACTOR, job.job_id)
                assert result.record["correction"]["status"] == "corrected"
                assert result.record["deliverable"]["kind"] == "correction"
                assert result.record["pass_proof"]["deliverable"] == "correction"
    finally:
        permit_write.set()
        if cancel is not None:
            await asyncio.gather(cancel, return_exceptions=True)
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["retrieval", "retry", "resume", "correction"])
async def test_a_durable_cancel_defeats_each_waiting_callback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    corrector = StubCorrector()
    retrieval_stages = None
    if stage == "retrieval":
        base, retrieval_stages, _ = retrieval_setup()
    elif stage == "correction":
        base = settings_for("auto", "always")
    else:
        base = pipeline_settings()
    admission = base.admission.model_copy(
        update={"generator_busy_retries": 1, "generator_busy_backoff_seconds": 0.23}
    )
    settings = base.model_copy(update={"admission": admission})
    previous = (
        await crash(tmp_path, at="generate2", settings=settings) if stage == "resume" else None
    )
    blocked, proceed = asyncio.Event(), asyncio.Event()
    attempted: list[float] = []

    async def sleep(seconds: float) -> None:
        attempted.append(seconds)
        blocked.set()
        await proceed.wait()

    service, stages, store = make_service(
        tmp_path,
        retrieval_stages,
        settings=settings,
        store=None if previous is None else previous.store,
        corrector=corrector if stage == "correction" else None,
        sleep=sleep,
    )
    check = service._check_stage_admission

    async def before_callback(run: Any) -> None:
        current = run.timeline[-1]["stage"] if run.timeline else None
        has_wait = current == stage or (stage == "resume" and current is None)
        if has_wait and not blocked.is_set():
            blocked.set()
            await proceed.wait()
        await check(run)

    def busy(_context: Any, _call: Any) -> None:
        raise GenerationError("overloaded", 429)

    monkeypatch.setattr(service, "_check_stage_admission", before_callback)
    if stage == "retry":
        stages.on_generate = busy
    try:
        async with asyncio.timeout(20):
            await service.start()
            if previous is None:
                accepted, _ = await service.submit(
                    actor_id=ACTOR,
                    idempotency_key="waiting-callback",
                    submission=GenerationSubmission(prompt=stages.plan_text),
                )
                job_id = accepted.job_id
            else:
                job_id = previous.job_id
            await blocked.wait()
            flagged = await asyncio.to_thread(store.request_cancel, job_id)
            assert flagged.cancel_requested and not service._runs[job_id].cancel.is_set()
            proceed.set()
            await service.wait_idle()
            final = await service.get(ACTOR, job_id)
            if stage == "correction":
                assert corrector.calls == []
                assert final.state is GenerationJobState.COMPLETED
                assert final.record["correction"]["status"] == "cancelled"
            else:
                assert final.state is GenerationJobState.CANCELLED
                if stage == "retrieval":
                    assert "retrieve" not in stages.names()
                elif stage == "retry":
                    assert stages.names().count("generate_call") == 1
                    assert attempted == [0.23]
                else:
                    assert stages.resumed == [] and stages.names() == ["release"]
    finally:
        proceed.set()
        await service.aclose()


@pytest.mark.asyncio
async def test_cancel_wins_the_minimal_terminal_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, stages, store = make_service(tmp_path)
    await service.start()
    first_attempt, retry = asyncio.Event(), asyncio.Event()
    original_db = service._db
    replacements: list[bool] = []

    async def db(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        if function == store.finalize:
            replacements.append(kwargs["replace_record"])
            if not kwargs["replace_record"]:
                first_attempt.set()
                await retry.wait()
                raise GenerationJobStoreError("record_too_large")
        return await original_db(function, *args, **kwargs)

    monkeypatch.setattr(service, "_db", db)
    try:
        async with asyncio.timeout(15):
            job, _ = await service.submit(
                actor_id=ACTOR,
                idempotency_key="retry-write",
                submission=GenerationSubmission(prompt=stages.plan_text),
            )
            await first_attempt.wait()
            flagged = await asyncio.to_thread(store.request_cancel, job.job_id)
            assert flagged.cancel_requested and not flagged.terminal
            retry.set()
            await service.wait_idle()
            final = await service.get(ACTOR, job.job_id)
            assert replacements == [False, True]
            assert (final.state, final.reason_code) == (
                GenerationJobState.CANCELLED,
                "cancelled_by_caller",
            )
            assert final.record["persist_fallback"] is True
            assert "pass_proof" not in final.record and "deliverable" not in final.record
    finally:
        retry.set()
        await service.aclose()

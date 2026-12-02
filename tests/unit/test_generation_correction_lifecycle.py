"""GEN-CORRECT attempt 2: who owns the correction task, on every path that starts one.

Labelled doubles only (scripted generation stages, ``StubCorrector``). Invariant under test:
whichever path concludes a job (automatic selection, a manual ``select``, the selection timer),
``cancel`` and ``aclose`` reach its correction, ``aclose`` leaves nothing running, a graceful
stop ends the job ``failed`` / ``correction_interrupted`` exactly like a crash (decision 253),
and a caller cancel returns only once the job is terminal. The terminal is written once.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from image_correction.config import GenerationCorrectionSettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    CorrectionOutcome,
    GenerationPipelineService,
    GenerationStages,
    GenerationSubmission,
    _Decision,
)
from tests.config_factories import generation_correction_payload
from tests.unit.generation_acceptance_doubles import MISSING, PROMPT_TAGS, ScriptedTransport
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    build_store,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_correction_stage import StubCorrector

ACTOR = "actor-1"
PATHS = ("auto", "manual", "timer")
EVENTS = ("shutdown", "cancel", "crash")
# (correct_when, does the generation verdict pass?)
MODES = (("not_passed", False), ("always", False), ("always", True))


def assert_failed_candidate_delivered(record: dict[str, Any], reason: str) -> None:
    """Q2: a failed job's stored candidate, labelled ``unverified`` with the failure reason."""

    declared = record["deliverable"]
    assert declared["kind"] == "generation" and declared["state"] == "failed"
    assert declared["label"] == "unverified" and reason in declared["reason_codes"]
    assert declared["candidate_index"] == record["result"]["selected_candidate"]
    assert declared["correction_result_sha256"] is None and declared["unmet_requirement_ids"] == []
    assert record["result"]["label"] == "unverified"


def settings_for(path: str, correct_when: str) -> Any:
    correction = GenerationCorrectionSettings.model_validate(
        generation_correction_payload(
            mode="after_generation", provider_profile_id="profile-1", correct_when=correct_when
        )
    )
    base = pipeline_settings()
    updates: dict[str, Any] = {"correction": correction}
    if path != "auto":
        updates["acceptance"] = base.acceptance.model_copy(update={"selection": "manual"})
    return pipeline_settings(**updates)


async def drive(
    tmp_path: Path, path: str, correct_when: str, generation_passes: bool
) -> tuple[GenerationPipelineService, StubCorrector, Any, str, list[asyncio.Task[Any]]]:
    """Start a job on ``path`` and return once its correction is running (blocked)."""

    settings = settings_for(path, correct_when)
    fire = asyncio.Event()

    async def gated(_seconds: float) -> None:
        await fire.wait()

    stages = (
        ScriptedStages(settings)
        if generation_passes
        else ScriptedStages(settings, transport=ScriptedTransport({"r0": MISSING}))
    )
    store = build_store(tmp_path)
    corrector = StubCorrector(store, mode="block")
    service, _stages, _ = make_service(
        tmp_path, stages, settings=settings, store=store, corrector=corrector, sleep=gated
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="key-1",
        submission=GenerationSubmission(prompt=PROMPT_TAGS, n=1),
    )
    helpers: list[asyncio.Task[Any]] = []
    if path != "auto":
        for _ in range(500):
            if (
                await service.get(ACTOR, job.job_id)
            ).state is GenerationJobState.AWAITING_SELECTION:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("the job never reached the selection wait")
        if path == "manual":
            helpers.append(asyncio.ensure_future(service.select(ACTOR, job.job_id, 0)))
        else:
            fire.set()
    await asyncio.wait_for(corrector.entered.wait(), timeout=30)
    assert (await service.get(ACTOR, job.job_id)).state is GenerationJobState.CORRECTING
    return service, corrector, store, job.job_id, helpers


async def drive_into_the_window(
    tmp_path: Path, path: str, correct_when: str, generation_passes: bool
) -> tuple[GenerationPipelineService, StubCorrector, Any, str, asyncio.Event, list[Any]]:
    """Start a job on ``path`` and park it while the ``correcting`` row is written: the window
    after the pre-stage checks and before the correction task exists (the real window is the
    row's database write; parking after it makes it deterministic)."""

    settings = settings_for(path, correct_when)
    fire = asyncio.Event()
    in_write = asyncio.Event()
    gate = asyncio.Event()

    async def gated(_seconds: float) -> None:
        await fire.wait()

    stages = (
        ScriptedStages(settings)
        if generation_passes
        else ScriptedStages(settings, transport=ScriptedTransport({"r0": MISSING}))
    )
    store = build_store(tmp_path)
    corrector = StubCorrector(store, mode="block")
    service, _stages, _ = make_service(
        tmp_path, stages, settings=settings, store=store, corrector=corrector, sleep=gated
    )
    original = service._advance

    async def parked(run: Any, state: GenerationJobState, *args: Any) -> Any:
        result = await original(run, state, *args)
        if state is GenerationJobState.CORRECTING:
            in_write.set()
            await gate.wait()
        return result

    service._advance = parked  # type: ignore[method-assign]
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="key-1",
        submission=GenerationSubmission(prompt=PROMPT_TAGS, n=1),
    )
    helpers: list[Any] = []
    if path != "auto":
        for _ in range(500):
            if (
                await service.get(ACTOR, job.job_id)
            ).state is GenerationJobState.AWAITING_SELECTION:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("the job never reached the selection wait")
        if path == "manual":
            helpers.append(asyncio.ensure_future(service.select(ACTOR, job.job_id, 0)))
        else:
            fire.set()
    await asyncio.wait_for(in_write.wait(), timeout=30)
    assert corrector.calls == [] and service._runs[job.job_id].correction_task is None
    return service, corrector, store, job.job_id, gate, helpers


def settle(helpers: list[asyncio.Task[Any]]) -> Any:
    return asyncio.gather(*helpers, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize(("correct_when", "generation_passes"), MODES)
@pytest.mark.parametrize("event", EVENTS)
@pytest.mark.parametrize("path", PATHS)
async def test_every_start_path_has_the_same_terminal_mapping_for_shutdown_cancel_and_crash(
    tmp_path: Path, path: str, event: str, correct_when: str, generation_passes: bool
) -> None:
    service, corrector, store, job_id, helpers = await drive(
        tmp_path, path, correct_when, generation_passes
    )
    if event == "shutdown":
        await asyncio.wait_for(service.aclose(), timeout=30)
        await asyncio.wait_for(settle(helpers), timeout=30)
        # No correction survives aclose: the doubles saw the cancel and the release, and the
        # service holds no correction task or conclusion any more.
        assert corrector.cancelled == 1 and corrector.released == [job_id]
        assert corrector.closed == 1 and corrector.running == 0
        assert service._concluding == {} and service._runs == {} and service._tasks == {}
    elif event == "cancel":
        reply = await asyncio.wait_for(service.cancel(ACTOR, job_id), timeout=30)
        # The reply is terminal (never a stale ``correcting``) and is the generation verdict's.
        assert reply.terminal
        expected = (
            GenerationJobState.COMPLETED if generation_passes else GenerationJobState.NOT_COMPLETED
        )
        assert reply.state is expected
        assert reply.record["correction"]["status"] == "cancelled"
        assert corrector.cancelled == 1 and corrector.released == [job_id]
        await settle(helpers)
        await service.aclose()
    else:
        recovered = store.recover_interrupted(now=datetime.now(UTC), config_sha256="c" * 64)
        assert recovered == ((job_id, GenerationJobState.FAILED, "correction_interrupted"),)
        await asyncio.wait_for(service.aclose(), timeout=30)
        await asyncio.wait_for(settle(helpers), timeout=30)
    final = store.get_job(job_id)
    assert final is not None and final.terminal
    if event != "cancel":
        # Shutdown and crash alike: failed, never the generation verdict's own terminal, and the
        # generation result and the link to the correction job stay in the record.
        assert final.state is GenerationJobState.FAILED
        assert final.reason_code == "correction_interrupted"
        assert final.record["correction"]["status"] == "interrupted"
        assert final.record["correction"]["correction_job_id"] == f"{job_id}-correction"
        assert final.record["result"]["selected_candidate"] == 0
        assert final.record["result"]["passed"] is False
        # R3-ALWAYS-IMAGE B2 (Q2, S0.6 row moved; old: the deliverable key was cleared to null):
        # the verified candidate is delivered, state-bound to ``failed`` and labelled unverified
        # with the failure reason, never a pass and never a stale waiting deliverable.
        assert "pass_proof" not in final.record
        assert_failed_candidate_delivered(final.record, "correction_interrupted")


@pytest.mark.asyncio
@pytest.mark.parametrize(("correct_when", "generation_passes"), MODES)
@pytest.mark.parametrize("event", ["cancel", "shutdown"])
@pytest.mark.parametrize("path", PATHS)
async def test_a_cancel_or_stop_in_the_window_before_the_correction_task_exists_takes_effect(
    tmp_path: Path, path: str, event: str, correct_when: str, generation_passes: bool
) -> None:
    service, corrector, store, job_id, gate, helpers = await drive_into_the_window(
        tmp_path, path, correct_when, generation_passes
    )
    owner = service._tasks.get(job_id)
    request = asyncio.ensure_future(
        service.cancel(ACTOR, job_id) if event == "cancel" else service.aclose()
    )
    await asyncio.sleep(0.1)
    # The request waits for the conclusion; it never cancelled the owner task under it.
    assert not request.done()
    assert owner is None or not owner.cancelled()
    gate.set()
    await asyncio.wait_for(request, timeout=30)
    if event == "cancel":
        # The reply comes after the runner task has unwound, not merely after the terminal row.
        assert job_id not in service._tasks
    await asyncio.wait_for(settle(helpers), timeout=30)
    # The correction never starts: the task is cancelled before it first runs.
    assert corrector.calls == [] and corrector.released == [job_id]
    final = store.get_job(job_id)
    assert final is not None and final.terminal
    correction = final.record["correction"]
    assert correction["correction_job_id"] == f"{job_id}-correction"
    assert correction["status"] != "running"
    assert final.record["result"]["selected_candidate"] == 0
    if event == "cancel":
        expected = (
            GenerationJobState.COMPLETED if generation_passes else GenerationJobState.NOT_COMPLETED
        )
        assert request.result().state is expected and final.state is expected
        assert correction["status"] == "cancelled" and final.cancel_requested
        assert correction["reason"] == "cancelled_by_caller"
        await service.aclose()
    else:
        assert final.state is GenerationJobState.FAILED
        assert final.reason_code == "correction_interrupted"
        assert correction["status"] == "interrupted"
        # B2 (Q2, S0.6 row moved; old: deliverable was null): see the first row above.
        assert "pass_proof" not in final.record
        assert_failed_candidate_delivered(final.record, "correction_interrupted")
        assert corrector.closed == 1
    assert service._concluding == {} and service._runs == {} and service._tasks == {}


@pytest.mark.asyncio
async def test_a_graceful_stop_before_the_stage_starts_is_interrupted_not_a_generation_terminal(
    tmp_path: Path,
) -> None:
    advanced: list[GenerationJobState] = []

    class Closing(GenerationPipelineService):
        async def _advance(self, run: Any, state: GenerationJobState, *args: Any) -> Any:
            advanced.append(state)
            return await super()._advance(run, state, *args)

        async def _correct(self, pending: Any, selection: Any, decision: Any, stored: Any) -> Any:
            for run in self._runs.values():
                run.shutdown = True
            return await super()._correct(pending, selection, decision, stored)

    settings = settings_for("auto", "always")
    corrector = StubCorrector()
    store = build_store(tmp_path)
    service = Closing(
        settings=settings,
        store=store,
        stages=ScriptedStages(settings),
        config_sha256="c" * 64,
        corrector=corrector,
    )
    job, _ = await service.submit(
        actor_id=ACTOR, idempotency_key="k", submission=GenerationSubmission(prompt=PROMPT_TAGS)
    )
    await asyncio.wait_for(service.wait_idle(), timeout=30)
    final = await service.get(ACTOR, job.job_id)
    assert (
        final.state is GenerationJobState.FAILED and final.reason_code == "correction_interrupted"
    )
    assert corrector.calls == []
    # The stage is not even entered: the row never shows ``correcting``.
    assert GenerationJobState.CORRECTING not in advanced
    await service.aclose()


@pytest.mark.asyncio
async def test_a_cancel_before_the_stage_starts_skips_the_correction_without_running_it(
    tmp_path: Path,
) -> None:
    class Cancelled(GenerationPipelineService):
        async def _correct(self, pending: Any, selection: Any, decision: Any, stored: Any) -> Any:
            pending.run.cancel.set()
            return await super()._correct(pending, selection, decision, stored)

    settings = settings_for("auto", "always")
    corrector = StubCorrector()
    service = Cancelled(
        settings=settings,
        store=build_store(tmp_path),
        stages=ScriptedStages(settings),
        config_sha256="c" * 64,
        corrector=corrector,
    )
    job, _ = await service.submit(
        actor_id=ACTOR, idempotency_key="k", submission=GenerationSubmission(prompt=PROMPT_TAGS)
    )
    await asyncio.wait_for(service.wait_idle(), timeout=30)
    final = await service.get(ACTOR, job.job_id)
    assert corrector.calls == [] and final.record["correction"]["status"] == "cancelled"
    assert final.state is GenerationJobState.COMPLETED
    await service.aclose()


@pytest.mark.asyncio
async def test_durable_cancel_before_correction_admission_keeps_the_generation(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)

    class Cancelled(GenerationPipelineService):
        async def _check_stage_admission(self, run: Any) -> None:
            if run.timeline and run.timeline[-1]["stage"] == "correction":
                store.request_cancel(run.job_id)
                assert not run.cancel.is_set()
            await super()._check_stage_admission(run)

    settings = settings_for("auto", "always")
    corrector = StubCorrector()
    service = Cancelled(
        settings=settings,
        store=store,
        stages=cast(GenerationStages, ScriptedStages(settings)),
        config_sha256="c" * 64,
        corrector=corrector,
    )
    try:
        job, _ = await service.submit(
            actor_id=ACTOR, idempotency_key="k", submission=GenerationSubmission(prompt=PROMPT_TAGS)
        )
        await asyncio.wait_for(service.wait_idle(), timeout=10)
        final = await service.get(ACTOR, job.job_id)
        assert corrector.calls == [] and final.record["correction"]["status"] == "cancelled"
        assert final.state is GenerationJobState.COMPLETED
        assert final.record["timeline"][-1]["started_at"] is None
    finally:
        await service.aclose()


# --- the restart abandons the child correction job ---------------------------------------------


def _correcting_job(store: Any, link: str) -> str:
    from datetime import timedelta

    now = datetime.now(UTC)
    job, _ = store.create_job(
        actor_id=ACTOR,
        idempotency_key="k",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=now + timedelta(hours=1),
        now=now,
    )
    current = job
    for state in (
        GenerationJobState.PLANNING,
        GenerationJobState.RETRIEVING,
        GenerationJobState.ENHANCING,
        GenerationJobState.GENERATING,
        GenerationJobState.VERIFYING,
        GenerationJobState.CORRECTING,
    ):
        update = (
            {
                "result": {"selected_candidate": 0, "status": "x", "passed": False},
                "correction": {"status": "running", "correction_job_id": link},
            }
            if state is GenerationJobState.CORRECTING
            else None
        )
        current = store.transition(
            job.job_id, expected_version=current.version, to_state=state, record_update=update
        )
    return str(job.job_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", [False, True])
async def test_a_restart_abandons_the_correction_job_of_the_job_it_failed(
    tmp_path: Path, failing: bool
) -> None:
    store = build_store(tmp_path)
    job_id = _correcting_job(store, "gen-x-correction")
    corrector = StubCorrector()
    if failing:

        async def broken(_job: str) -> None:
            raise RuntimeError("test-owned abandon failure")

        corrector.abandon = broken  # type: ignore[method-assign]
    service, _s, _ = make_service(
        tmp_path, settings=settings_for("auto", "always"), store=store, corrector=corrector
    )
    recovered = await service.start()
    assert recovered == ((job_id, GenerationJobState.FAILED, "correction_interrupted"),)
    if not failing:
        assert corrector.abandoned == [job_id]
    final = store.get_job(job_id)
    assert final is not None and final.state is GenerationJobState.FAILED
    # The link survives the recovery, so the child can be found and stopped.
    assert final.record["correction"] == {
        "status": "interrupted",
        "correction_job_id": "gen-x-correction",
    }
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restart_with_nothing_interrupted_abandons_nothing(tmp_path: Path) -> None:
    corrector = StubCorrector()
    service, _s, _ = make_service(
        tmp_path, settings=settings_for("auto", "always"), corrector=corrector
    )
    assert await service.start() == ()
    assert corrector.abandoned == []
    await service.aclose()


def test_the_outcome_dataclass_carries_an_optional_precise_cause() -> None:
    outcome = CorrectionOutcome(
        correction_job_id="c",
        state="completed",
        reason_code=None,
        source_sha256="a" * 64,
        ledger_sha256="a" * 64,
        bundle_id=None,
        bundle_sha256=None,
        result_sha256=None,
        cap_reasons=(),
        passed=False,
    )
    assert outcome.unverified_reason is None
    assert _Decision(GenerationJobState.FAILED, "x").deliverable is None

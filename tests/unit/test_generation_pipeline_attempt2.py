"""GEN-PIPELINE attempt 2: stage overruns, bounded records, restart policy (labelled doubles).

* F1: a stage that uses up its own seconds is not the job deadline; every stage follows its
  own failure rule (planning, retrieval, enhancement, generation, verification) and a stage
  overrun never marks the whole job cancelled.
* F2: caller text is bounded before admission and a job record can never keep a job open.
* F3 (decision 245): ``fail`` ends a running job on restart; a manual-selection wait keeps
  waiting (attempt 3, decision 247: its choice is re-checked by hash before it can pass, see
  ``test_generation_pipeline_attempt3.py``).
* P3: pre-mortem rows CL-16, ID-12, PP-07 and the two mutants the first review found.

No network, GPU, model or credential; every collaborator is a scripted double.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

import pytest

from image_correction.auto_reference_client import AutoReferenceClientError
from image_correction.generation_jobs import (
    MAX_RECORD_BYTES,
    GenerationJob,
    GenerationJobState,
    GenerationJobStore,
    GenerationJobStoreError,
)
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    PromptOutcome,
)
from image_correction.generation_retrieval import GenerationRetrievalOutcome
from tests.unit.auto_reference_doubles import NOW, Ref
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    build_store,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    dated,
    finished,
    first_candidate_misses,
    manual_settings,
    no_sleep,
    retrieval_setup,
    short_deadlines,
    submit,
    until,
)
from tests.unit.test_generation_retrieval import (
    PREFIX,
    Service,
    _client,
    _keyword_set,
    _refs,
)

State = GenerationJobState


class SlowClient:
    """A knowledge client that only returns when the orchestrator stops it."""

    principal_id = "generation_retrieval"
    stopped_by_flag: ClassVar[list[bool]] = []

    def retrieve(self, _request: Any, *, now: Any, cancelled: Callable[[], bool]) -> Any:
        for _ in range(1000):
            if cancelled():
                SlowClient.stopped_by_flag.append(True)
                raise AutoReferenceClientError("cancelled")
            time.sleep(0.01)
        raise AutoReferenceClientError("too_late")


def with_deadlines(settings: Any, stages: ScriptedStages, **seconds: int) -> Any:
    updated = settings.model_copy(update={"deadlines": short_deadlines(**seconds)})
    stages.settings = updated
    return updated


# --- F1: every stage follows its own overrun rule --------------------------------------------


@pytest.mark.asyncio
async def test_a_retrieval_overrun_is_text_only_generation_capped_not_a_timeout(
    tmp_path: Path,
) -> None:
    """P1 of the first review: the job had 59 s left, retrieval used its own 1 s."""

    settings, stages, _service = retrieval_setup()
    settings = with_deadlines(settings, stages, job_seconds=60)
    stages.retrieval_client_factory = SlowClient
    SlowClient.stopped_by_flag.clear()
    service, _, _ = dated(tmp_path, settings, stages)
    started = time.monotonic()
    job = await finished(service, n=1)
    # The per-call stop flag really stopped the client: it left its loop long before its own
    # 10 s bound (a mutant without `stop.set()` waits the whole bound, a2 review MA).
    assert SlowClient.stopped_by_flag == [True] and time.monotonic() - started < 6
    assert job.state is State.COMPLETED_UNVERIFIED and job.reason_code == "candidate_unverified"
    assert job.record["retrieval"] == {"status": "unavailable", "cause": "stage_timeout"}
    assert "retrieval_unavailable" in job.record["caps"]
    assert "deadline_exceeded" not in job.record["caps"] and job.state is not State.TIMED_OUT
    assert stages.calls["generate_args"][0][2] == ()  # text-only: no reference was sent
    # The overrun stopped the retrieval client only: later stages are not seen as cancelled.
    assert all(not context.cancelled() for context in stages.calls["generate_call"])
    assert all(not context.cancelled() for context in stages.calls["accept"])
    entry = next(item for item in job.record["timeline"] if item["stage"] == "retrieval")
    assert entry["overrun"] is True
    await service.aclose()


@pytest.mark.asyncio
async def test_a_client_timeout_in_retrieval_is_also_unavailable_not_a_failure(
    tmp_path: Path,
) -> None:
    """Sibling form: the client raises a builtin ``TimeoutError`` (CL: client bound)."""

    settings, stages, _service = retrieval_setup()
    settings = with_deadlines(settings, stages, job_seconds=60)

    def boom(_context: Any) -> None:
        raise TimeoutError

    stages.on_retrieve = boom
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.record["retrieval"]["cause"] == "stage_timeout"
    assert "retrieval_unavailable" in job.record["caps"]
    await service.aclose()


@pytest.mark.asyncio
async def test_an_enhancement_overrun_generates_from_the_original_prompt_and_keeps_references(
    tmp_path: Path,
) -> None:
    """R3-GEN-ENHANCE-DEADLINE (Q1, Q4): the enhancement-off path runs after an overrun."""

    settings, stages, _service = retrieval_setup()
    settings = with_deadlines(settings, stages, job_seconds=60)

    async def slow(_context: Any) -> None:
        await asyncio.sleep(10)

    stages.on_prepare = slow
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert "enhancement_timeout" in job.record["caps"]
    assert "deadline_exceeded" not in job.record["caps"]
    prompt = stages.calls["generate_args"][0]
    assert prompt[1].startswith(stages.plan_text) and prompt[2] != ()
    assert job.record["prompt"]["send_references"] is True
    lineage = job.record["prompt"]["lineage"]
    assert lineage["stage_overrun"] == "enhancement_timeout"
    assert lineage["stage_deadline_seconds"] == settings.deadlines.enhancement_seconds
    assert len(stages.calls["fallback_prompt"]) == 1
    await service.aclose()


@pytest.mark.asyncio
async def test_a_generation_overrun_keeps_the_finished_candidates_and_verifies_them(
    tmp_path: Path,
) -> None:
    """P2 of the first review: ~4 s of job time were left and verification was skipped."""

    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)
    calls = 0

    async def slow_second(_context: Any, _call: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            await asyncio.sleep(10)

    stages.on_generate = slow_second
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await finished(service, n=4)
    assert job.state is State.COMPLETED_UNVERIFIED and job.reason_code == "candidate_unverified"
    assert "n_incomplete" in job.record["caps"] and "deadline_exceeded" not in job.record["caps"]
    generation = job.record["generation"]
    assert generation["produced"] == 2 and generation["last_failure"] == "generation_timeout"
    assert len(generation["failed_seeds"]) == 2  # the call in flight failed, nothing else
    assert "accept" in stages.names() and job.record["result"]["passed"] is False
    assert len(stages.calls["accept_args"][0]["candidates"]) == 2
    await service.aclose()


@pytest.mark.asyncio
async def test_a_verification_overrun_is_unverified_never_a_pass(tmp_path: Path) -> None:
    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)

    async def slow(_context: Any) -> None:
        await asyncio.sleep(10)

    stages.on_accept = slow
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await finished(service, n=2)
    assert job.state is State.COMPLETED_UNVERIFIED and job.reason_code == "verification_timeout"
    assert "verification_timeout" in job.record["caps"]
    assert "deadline_exceeded" not in job.record["caps"] and "pass_proof" not in job.record
    assert job.record["result"]["passed"] is False
    assert job.record["result"]["selection_status"] == "unverified_default"
    data, media = await service.candidate_bytes(ACTOR, job.job_id, 0)
    assert media == "image/png" and data.startswith(b"\x89PNG")
    await service.aclose()


@pytest.mark.asyncio
async def test_a_stage_budget_starts_when_the_stage_runs_not_while_it_waits_for_a_slot(
    tmp_path: Path,
) -> None:
    """One heavy slot: the second job waits ~0.8 s for it, then plans in 0.5 s of its own 1 s."""

    settings = pipeline_settings(deadlines=short_deadlines(job_seconds=30))
    assert settings.admission.max_concurrent_heavy_stages == 1
    stages = ScriptedStages(settings)
    calls = 0

    async def plan_time(_context: Any) -> None:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.8 if calls == 1 else 0.5)

    stages.on_plan = plan_time
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    first = await submit(service, key="k1")
    second = await submit(service, key="k2")
    await service.wait_idle()
    for job in (first, second):
        final = await service.get(ACTOR, job.job_id)
        assert final.state is State.COMPLETED, final.reason_code
    await service.aclose()


@pytest.mark.asyncio
async def test_the_job_deadline_still_wins_when_both_bounds_fire_together(
    tmp_path: Path,
) -> None:
    """A stage whose seconds equal what the job has left reads as the job deadline."""

    settings = pipeline_settings(deadlines=short_deadlines(job_seconds=5))
    stages = ScriptedStages(settings)

    async def slow(_context: Any) -> None:
        await asyncio.sleep(10)

    stages.on_plan = slow
    running: dict[str, Any] = {}

    def monotonic() -> float:
        # Every stage starts with exactly its own 1 s of job time left. The claim, which sets the
        # job deadline, comes before the job has a run.
        return time.monotonic() + (4.0 if running else 0.0)

    service, _, _ = make_service(tmp_path, stages, settings=settings, monotonic=monotonic)
    running = service._runs
    job = await finished(service)
    assert job.state is State.TIMED_OUT and job.reason_code == "deadline_exceeded"
    await service.aclose()


# --- F2: bounded caller input and a record that cannot strand a job --------------------------


def limited(limit: int, **updates: Any) -> Any:
    base = pipeline_settings()
    return pipeline_settings(
        admission=base.admission.model_copy(update={"max_prompt_characters": limit, **updates})
    )


@pytest.mark.parametrize(
    ("field", "code"),
    [("prompt", "prompt_too_long"), ("enhanced_prompt", "enhanced_prompt_too_long")],
)
@pytest.mark.asyncio
async def test_a_prompt_over_the_configured_length_is_refused_before_a_job_exists(
    tmp_path: Path, field: str, code: str
) -> None:
    settings = limited(20)
    settings = settings.model_copy(
        update={"enhancement": settings.enhancement.model_copy(update={"mode": "caller_supplied"})}
    )
    service, stages, store = make_service(tmp_path, ScriptedStages(settings), settings=settings)
    values = {"prompt": "entity:cat", "enhanced_prompt": None}
    values[field] = "é" * 21  # characters, not bytes: 42 bytes is still "21"
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR, idempotency_key="k1", submission=GenerationSubmission(**values)
        )
    assert (refused.value.code, refused.value.status) == (code, 413)
    assert store.count_open() == 0 and stages.names() == []
    # Exactly the limit is admitted (astral characters count once each).
    values[field] = "é" * 20 if field == "enhanced_prompt" else "entity:cat"
    values["prompt"] = "entity:cat"
    _job, created = await service.submit(
        actor_id=ACTOR, idempotency_key="k2", submission=GenerationSubmission(**values)
    )
    assert created
    await service.wait_idle()
    await service.aclose()


@pytest.mark.asyncio
async def test_the_job_record_keeps_prompt_digests_never_prompt_text(tmp_path: Path) -> None:
    service, stages, _store = make_service(tmp_path)
    job = await finished(service, n=1)
    request = job.record["request"]
    assert "prompt" not in request and "enhanced_prompt" not in request
    assert request["prompt_characters"] == len(stages.plan_text)
    assert len(request["prompt_sha256"]) == 64 and request["enhanced_prompt_sha256"] is None
    assert stages.plan_text not in json.dumps(dict(job.record), ensure_ascii=False)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_record_over_its_bound_ends_the_job_and_frees_its_queue_slot(
    tmp_path: Path,
) -> None:
    """P3 of the first review: the job stayed ``accepted`` forever and filled the queue."""

    settings = limited(8_192, max_concurrent_jobs=2)
    stages = ScriptedStages(settings)
    stages.prompt_override = PromptOutcome(
        generator_prompt="entity:cat",
        enhanced_prompt=None,
        send_references=False,
        cap_reasons=(),
        enhancer_saw=(),
        # Over the record bound, which grows with the job's candidate bound (fix 1).
        lineage={"blob": "z" * (MAX_RECORD_BYTES + 1)},
    )
    service, _, store = make_service(tmp_path, stages, settings=settings)
    for index in range(4):  # twice the capacity: every one is admitted and ends
        job = await finished(service, key=f"k{index}", n=1)
        assert job.state is State.FAILED and job.reason_code == "store_failed", index
        assert job.record["persist_fallback"] is True
        assert store.count_open() == 0
    stages.prompt_override = None
    ok = await finished(service, key="fine", n=1)
    assert ok.state is State.COMPLETED
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_whose_terminal_write_always_fails_does_not_hold_a_slot_and_is_reaped(
    tmp_path: Path,
) -> None:
    settings = limited(8_192, max_concurrent_jobs=2)
    stages = ScriptedStages(settings)

    async def crash(_context: Any, _call: Any) -> None:
        raise RuntimeError("unmapped")

    stages.on_generate = crash
    service, _, store = make_service(tmp_path, stages, settings=settings)
    broken = [True]
    real = store.finalize

    def finalize(*args: Any, **kwargs: Any) -> Any:
        if broken[0]:
            raise GenerationJobStoreError("database_locked")
        return real(*args, **kwargs)

    store.finalize = finalize  # type: ignore[method-assign]
    ids = []
    for index in range(3):  # capacity is 2: the third needs the stranded two excluded
        job = await submit(service, key=f"k{index}", n=1)
        ids.append(job.job_id)
        await service.wait_idle()
    assert store.count_open() == 3 and len(service._stranded) == 3
    broken[0] = False
    reaped = await service.get(ACTOR, ids[0])
    assert reaped.state is State.FAILED and reaped.reason_code == "persist_failed"
    assert store.count_open() == 0 and service._stranded == {}
    await service.aclose()


@pytest.mark.asyncio
async def test_a_pass_that_cannot_be_persisted_is_demoted_never_kept_as_a_pass(
    tmp_path: Path,
) -> None:
    service, _stages, store = make_service(tmp_path)
    real = store.finalize
    calls: list[str] = []

    def finalize(job_id: str, **kwargs: Any) -> Any:
        calls.append(kwargs["terminal_state"].value)
        if len(calls) == 1:
            raise GenerationJobStoreError("record_too_large")
        return real(job_id, **kwargs)

    store.finalize = finalize  # type: ignore[method-assign]
    job = await finished(service, n=1)
    assert calls[:2] == ["completed", "failed"]
    assert job.state is State.FAILED and job.reason_code == "persist_failed"
    assert "pass_proof" not in job.record
    # The minimal record must not carry the pass either (a1 review MC: it kept `passed: true`).
    assert job.record.get("result", {}).get("passed") is not True
    await service.aclose()


# --- F3: the restart policy (decision 245) -------------------------------------------------------


async def waiting_job(
    tmp_path: Path, *, config_sha256: str = "c" * 64, **kwargs: Any
) -> tuple[GenerationJob, GenerationJobStore]:
    """A manual-selection job left waiting by a service that then goes away."""

    settings = manual_settings()
    stages = ScriptedStages(settings, transport=first_candidate_misses([]))

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    store = build_store(tmp_path)
    service, _, _ = make_service(
        tmp_path,
        stages,
        settings=settings,
        store=store,
        sleep=never,
        clock=lambda: NOW,
        config_sha256=config_sha256,
        **kwargs,
    )
    job = await submit(service, n=2)
    await service.wait_idle()
    waiting = await service.get(ACTOR, job.job_id)
    assert waiting.state is State.AWAITING_SELECTION
    await service.aclose()
    assert (await asyncio.to_thread(store.get_job, job.job_id)).state is State.AWAITING_SELECTION
    return waiting, store


def restarted(
    tmp_path: Path, store: GenerationJobStore, **kwargs: Any
) -> tuple[Any, ScriptedStages]:
    settings = manual_settings()
    stages = ScriptedStages(settings)
    service, _, _ = make_service(tmp_path, stages, settings=settings, store=store, **kwargs)
    return service, stages


@pytest.mark.asyncio
async def test_a_job_interrupted_while_a_stage_ran_ends_failed_interrupted(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    created, _ = store.create_job(
        actor_id=ACTOR,
        idempotency_key="crash",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=NOW.replace(year=NOW.year + 1),
        now=NOW,
    )
    store.transition(created.job_id, expected_version=created.version, to_state=State.PLANNING)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW)
    recovered = await service.start()
    assert recovered == ((created.job_id, State.FAILED, "interrupted"),)
    assert store.get_job(created.job_id).state is State.FAILED
    await service.aclose()


@pytest.mark.asyncio
async def test_a_waiting_job_keeps_waiting_after_a_restart_and_a_checked_choice_can_pass(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    assert await service.start() == ()
    assert (await service.get(ACTOR, waiting.job_id)).state is State.AWAITING_SELECTION
    # Candidate 1 passed before the restart; its bytes and verdict record re-hash identically
    # (decision 247), so the live decision applies and the job completes.
    chosen = await service.select(ACTOR, waiting.job_id, 1)
    assert chosen.state is State.COMPLETED and chosen.reason_code == "all_automated_checks_passed"
    result = chosen.record["result"]
    assert result["selected_candidate"] == 1 and result["selection_status"] == "manual"
    assert result["passed"] is True and chosen.record["pass_proof"]["restored"] is True
    assert chosen.record["restored_recheck"] == "verified" and chosen.record["caps"] == []
    data, _media = await service.candidate_bytes(ACTOR, waiting.job_id, 1)
    assert data.startswith(b"\x89PNG")
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_wait_ends_at_its_original_deadline_with_the_top_ranked_pass(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)
    deadline = manual_settings().acceptance.selection_deadline_seconds
    slept: list[float] = []

    async def record_then_fire(seconds: float) -> None:
        slept.append(seconds)

    from datetime import timedelta

    service, _ = restarted(
        tmp_path,
        store,
        clock=lambda: NOW + timedelta(seconds=deadline + 5),
        sleep=record_then_fire,
    )
    await service.start()
    await until(lambda: store.get_job(waiting.job_id).terminal)
    final = store.get_job(waiting.job_id)
    assert slept == [0.0]  # the deadline passed while the process was down
    assert final.state is State.COMPLETED and final.record["pass_proof"]["restored"] is True
    assert final.record["result"]["selection_status"] == "deadline_default"
    assert final.record["result"]["selected_candidate"] == 1  # rank 1 before the restart
    assert final.record["requirement_verdicts"] == waiting.record["requirement_verdicts"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_wait_rearms_the_remaining_time_and_refuses_a_late_choice(
    tmp_path: Path,
) -> None:
    from datetime import timedelta

    waiting, store = await waiting_job(tmp_path)
    deadline = manual_settings().acceptance.selection_deadline_seconds
    slept: list[float] = []

    async def hold(seconds: float) -> None:
        slept.append(seconds)
        await asyncio.Event().wait()

    now = [NOW + timedelta(seconds=1_000)]
    service, _ = restarted(tmp_path, store, clock=lambda: now[0], sleep=hold)
    await service.start()
    await until(lambda: bool(slept))
    assert slept == [deadline - 1_000]
    now[0] = NOW + timedelta(seconds=deadline)
    with pytest.raises(GenerationPipelineError) as late:
        await service.select(ACTOR, waiting.job_id, 1)
    assert (late.value.status, late.value.code) == (409, "selection_deadline_expired")
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_wait_validates_the_choice_and_the_actor(tmp_path: Path) -> None:
    waiting, store = await waiting_job(tmp_path)

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    for bad, status in ((True, 400), ("1", 400), (99, 400), (-1, 400), (None, 400)):
        with pytest.raises(GenerationPipelineError) as raised:
            await service.select(ACTOR, waiting.job_id, bad)
        assert raised.value.status == status, bad
    with pytest.raises(GenerationPipelineError) as foreign:
        await service.select("someone-else", waiting.job_id, 1)
    assert foreign.value.status == 404
    assert (await service.get(ACTOR, waiting.job_id)).state is State.AWAITING_SELECTION
    cancelled = await service.cancel(ACTOR, waiting.job_id)
    assert cancelled.state is State.CANCELLED
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_wait_whose_candidate_bytes_are_gone_fails_closed(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    artifact = store.artifacts(waiting.job_id, "candidate")[1]
    (store.artifact_root / artifact.relative_path).unlink()
    final = await service.select(ACTOR, waiting.job_id, 1)
    assert final.state is State.FAILED and final.reason_code == "restored_candidate_unavailable"
    assert "pass_proof" not in final.record
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_candidate_that_no_longer_matches_its_ranked_digest_fails_closed(
    tmp_path: Path,
) -> None:
    """The stored bytes are intact for the store, but are not the bytes that were ranked."""

    import sqlite3

    waiting, store = await waiting_job(tmp_path)
    with sqlite3.connect(tmp_path / "jobs.sqlite3") as connection:
        (document,) = connection.execute(
            "SELECT record_json FROM generation_jobs WHERE job_id = ?", (waiting.job_id,)
        ).fetchone()
        record = json.loads(document)
        for item in record["ranking"]:
            item["candidate_sha256"] = "0" * 64
        connection.execute(
            "UPDATE generation_jobs SET record_json = ? WHERE job_id = ?",
            (json.dumps(record), waiting.job_id),
        )

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    final = await service.select(ACTOR, waiting.job_id, 1)
    assert final.state is State.FAILED and final.reason_code == "restored_candidate_unavailable"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_wait_written_under_another_configuration_is_not_kept(tmp_path: Path) -> None:
    waiting, store = await waiting_job(tmp_path, config_sha256="a" * 64)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW)
    recovered = await service.start()
    assert recovered == ((waiting.job_id, State.NEEDS_REVIEW, "config_changed"),)
    assert store.get_job(waiting.job_id).state is State.NEEDS_REVIEW
    await service.aclose()


@pytest.mark.asyncio
async def test_a_wait_with_an_unreadable_selection_state_is_not_kept(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    created, _ = store.create_job(
        actor_id=ACTOR,
        idempotency_key="odd",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=NOW.replace(year=NOW.year + 1),
        now=NOW,
    )
    job = created
    for state in (State.PLANNING, State.VERIFYING):
        job = store.transition(job.job_id, expected_version=job.version, to_state=state)
    store.transition(
        job.job_id,
        expected_version=job.version,
        to_state=State.AWAITING_SELECTION,
        record_update={"ranking": [{"candidate_index": 0}], "awaiting_since": "yesterday"},
    )
    service, _ = restarted(tmp_path, store, clock=lambda: NOW)
    recovered = await service.start()
    assert recovered == ((job.job_id, State.NEEDS_REVIEW, "selection_state_unreadable"),)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_graceful_shutdown_leaves_a_wait_open_for_the_next_start(tmp_path: Path) -> None:
    waiting, store = await waiting_job(tmp_path)

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    for _ in range(2):  # restore, shut down, restore again: the job is never lost or ended
        service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
        assert await service.start() == ()
        await service.aclose()
        assert store.get_job(waiting.job_id).state is State.AWAITING_SELECTION


# --- P3: pre-mortem rows and the two mutants the first review found ---------------------------


@pytest.mark.asyncio
async def test_id12_a_caller_enhanced_keyword_never_becomes_a_mandatory_requirement(
    tmp_path: Path,
) -> None:
    """Also kills the first review's M1: even if the enhanced keyword carries the id of an
    ORIGINAL requirement, its reference is not bound to that requirement."""

    keyword_set = _keyword_set("entity:cat", enhanced_tags="entity:hat")
    refs = {
        item.requirement_id: [Ref(f"img-{item.keyword_id}", raw=0.9)]
        for item in keyword_set.keywords
    }
    settings, stages, _ = retrieval_setup(refs, text="entity:cat", enhanced_tags="entity:hat")
    real = stages.retrieve

    def reuse_original_id(context: Any, plan: Any, **kwargs: Any) -> GenerationRetrievalOutcome:
        outcome = real(context, plan, **kwargs)
        original_id = next(
            item.ledger_requirement_id
            for item in outcome.bundle.keywords
            if item.source == "original"
        )
        keywords = tuple(
            item.model_copy(update={"ledger_requirement_id": original_id})
            if item.source != "original"
            else item
            for item in outcome.bundle.keywords
        )
        assert any(
            item.source != "original" and item.ledger_requirement_id == original_id
            for item in keywords
        )
        return GenerationRetrievalOutcome(
            outcome.bundle.model_copy(update={"keywords": keywords}),
            outcome.images,
            outcome.service_bundle_bytes,
        )

    stages.retrieve = reuse_original_id  # type: ignore[method-assign]
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, enhanced_prompt="entity:hat")
    assert job.state is State.COMPLETED_UNVERIFIED
    assert "reference_not_assignable" in job.record["caps"]
    accepted = stages.calls["accept_args"][0]["references"]
    assert len(accepted) == 1  # only the original keyword's reference is verified
    assert len(stages.calls["generate_args"][0][2]) == 2  # both are still sent
    await service.aclose()


@pytest.mark.asyncio
async def test_a_bundle_bound_to_another_ledger_is_dropped_and_capped(tmp_path: Path) -> None:
    """Kills the first review's M3: the ledger binding of ``_retrieve`` (ID-04 sibling)."""

    settings, stages, _ = retrieval_setup()
    real = stages.retrieve

    def other_ledger(context: Any, plan: Any, **kwargs: Any) -> GenerationRetrievalOutcome:
        outcome = real(context, plan, **kwargs)
        return GenerationRetrievalOutcome(
            outcome.bundle.model_copy(update={"ledger_sha256": "f" * 64}),
            outcome.images,
            outcome.service_bundle_bytes,
        )

    stages.retrieve = other_ledger  # type: ignore[method-assign]
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.record["retrieval"]["cause"] == "bundle_binding"
    assert "retrieval_unavailable" in job.record["caps"]
    assert stages.calls["generate_args"][0][2] == ()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_bundle_whose_prompt_digest_differs_is_dropped_and_capped(tmp_path: Path) -> None:
    settings, stages, _ = retrieval_setup()
    real = stages.retrieve

    def other_prompt(context: Any, plan: Any, **kwargs: Any) -> GenerationRetrievalOutcome:
        outcome = real(context, plan, **kwargs)
        return GenerationRetrievalOutcome(
            outcome.bundle.model_copy(update={"original_prompt_sha256": "e" * 64}),
            outcome.images,
            outcome.service_bundle_bytes,
        )

    stages.retrieve = other_prompt  # type: ignore[method-assign]
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.record["retrieval"]["cause"] == "bundle_binding"
    await service.aclose()


def test_cl16_an_unconfigured_generator_family_is_refused_at_load_not_at_the_first_job() -> None:
    """The enhancer has no template for a family without ``enhancement.prompt_ids``; the
    profile must name every family, so the case cannot reach a running job."""

    from pydantic import ValidationError

    from image_correction.config import GenerationEnhancementSettings

    enhancement = pipeline_settings().enhancement.model_dump(mode="python")
    enhancement["prompt_ids"] = {"flux2": next(iter(enhancement["prompt_ids"].values()))}
    with pytest.raises(ValidationError, match="every generator family"):
        GenerationEnhancementSettings.model_validate(enhancement)


def test_pp07_an_artifact_file_can_be_renamed_right_after_it_was_read(tmp_path: Path) -> None:
    """A handle held after ``read_artifact`` would make this fail with WinError 32."""

    store = build_store(tmp_path)
    job, _ = store.create_job(
        actor_id=ACTOR,
        idempotency_key="pp07",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=NOW.replace(year=NOW.year + 1),
        now=NOW,
    )
    artifact = store.add_artifact(job.job_id, "candidate", 0, b"png-bytes", media_type="image/png")
    data, _ = store.read_artifact(job.job_id, "candidate", 0)
    assert data == b"png-bytes"
    path = store.artifact_root / artifact.relative_path
    moved = path.with_name("moved.bin")
    path.rename(moved)
    moved.unlink()
    assert not path.exists()


@pytest.mark.asyncio
async def test_pp07_a_candidate_file_can_be_renamed_after_the_pipeline_read_it(
    tmp_path: Path,
) -> None:
    service, _stages, store = make_service(tmp_path)
    job = await finished(service, n=1)
    await service.candidate_bytes(ACTOR, job.job_id, 0)
    for artifact in store.artifacts(job.job_id):
        path = store.artifact_root / artifact.relative_path
        path.rename(path.with_name(path.name + ".moved"))
    await service.aclose()


_ = (PREFIX, Service, _client, _refs, no_sleep)

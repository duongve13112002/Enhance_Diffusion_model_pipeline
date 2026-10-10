"""Crash and restart of a generation job under ``interruption_policy: resume`` (R-241, 246).

Labelled doubles only: ``ScriptedStages`` stands in for every model and provider, the job store
is the real SQLite store, and a "crash" is a service that stops (``aclose`` under ``resume``
leaves a running job open exactly like a dead process) before a second service on the same store
starts. Decision 246 (a) candidates kept and seeds continued, (b) the Claude exemption hook,
(c) the selection deadline of the downtime and (d) the resume budget are pinned here, with the
fail-closed binding refusals and the single-claim rows of the Gemini pre-mortem catalogue.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from image_correction.generation_jobs import (
    GenerationJob,
    GenerationJobState,
    GenerationJobStore,
    read_verified_bundle,
)
from image_correction.generation_pipeline import (
    GenerationSubmission,
    GeneratorLimits,
    PromptOutcome,
)
from image_correction.generation_resume import (
    CANDIDATE_TAMPERED,
    CANDIDATE_UNAVAILABLE,
    CLOUD_DISPATCH_INTERRUPTED,
    CLOUD_NOT_REDISPATCHED,
    CLOUD_RIGHTS_UNAVAILABLE,
    GENERATOR_CHANGED,
    GENERATOR_UNAVAILABLE,
    PLAN_UNAVAILABLE,
    PROGRESS_UNREADABLE,
    PROMPT_UNAVAILABLE,
    REQUEST_UNAVAILABLE,
    RETRIEVAL_PARTIAL,
)
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    ScriptedStages,
    build_store,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_pipeline_failures import ACTOR, manual_settings, until

State = GenerationJobState
CONFIG = "c" * 64


async def _no_sleep(_seconds: float) -> None:
    return None


# The retrieval double dates its bundles at NOW: the service clock must agree.
DATED: dict[str, Any] = {"clock": lambda: NOW, "sleep": _no_sleep}


@dataclass
class Crashed:
    """A job a first service left open, with the evidence it wrote before stopping."""

    store: GenerationJobStore
    settings: Any
    job_id: str
    first: ScriptedStages


def stall(entered: asyncio.Event) -> Any:
    async def hold(*_args: Any) -> None:
        entered.set()
        await asyncio.Event().wait()

    return hold


def stall_on_generate(stages: ScriptedStages, entered: asyncio.Event, call_number: int) -> None:
    """Block the ``call_number``-th generator call (1-based) of this stage set."""

    async def hold(_context: Any, _call: Any) -> None:
        if len(stages.calls["generate_args"]) >= call_number:
            entered.set()
            await asyncio.Event().wait()

    stages.on_generate = hold


async def crash(
    tmp_path: Path,
    *,
    at: str,
    n: int = 4,
    settings: Any = None,
    stages: ScriptedStages | None = None,
    store: GenerationJobStore | None = None,
    seed: int | None = None,
    service_kwargs: dict[str, Any] | None = None,
    **limits: int | str,
) -> Crashed:
    """Run a job until it blocks at ``at`` (plan, prepare, generate1, generate2, accept), then
    stop the service like a crash would leave it."""

    chosen = settings or pipeline_settings()
    first = stages or ScriptedStages(chosen)
    job_store = store or build_store(tmp_path, interruption_policy="resume", **limits)
    entered = asyncio.Event()
    if at == "plan":
        first.on_plan = stall(entered)
    elif at == "prepare":
        first.on_prepare = stall(entered)
    elif at == "accept":
        first.on_accept = stall(entered)
    else:
        stall_on_generate(first, entered, int(at.removeprefix("generate")))
    service, _, _ = make_service(
        tmp_path,
        first,
        settings=chosen,
        store=job_store,
        config_sha256=CONFIG,
        **(service_kwargs or {}),
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="crash-key",
        submission=GenerationSubmission(prompt=first.plan_text, n=n, seed=seed),
    )
    await asyncio.wait_for(entered.wait(), timeout=30)
    await asyncio.wait_for(service.aclose(), timeout=30)
    left = job_store.get_job(job.job_id)
    assert left is not None and not left.terminal, "a crash must leave the job open"
    return Crashed(job_store, chosen, job.job_id, first)


async def restart(
    crashed: Crashed,
    tmp_path: Path,
    *,
    stages: ScriptedStages | None = None,
    config_sha256: str = CONFIG,
    **kwargs: Any,
) -> tuple[Any, ScriptedStages, tuple[Any, ...]]:
    second = stages or ScriptedStages(crashed.settings)
    service, _, _ = make_service(
        tmp_path,
        second,
        settings=crashed.settings,
        store=crashed.store,
        config_sha256=config_sha256,
        **kwargs,
    )
    recovered = await service.start()
    await asyncio.wait_for(service.wait_idle(), timeout=60)
    return service, second, recovered


def job_of(crashed: Crashed) -> GenerationJob:
    job = crashed.store.get_job(crashed.job_id)
    assert job is not None
    return job


def requested_seeds(stages: ScriptedStages) -> list[tuple[int, int]]:
    return [(call.seed, call.n) for call, _prompt, _refs in stages.calls.get("generate_args", [])]


def planned(stages: ScriptedStages, n: int, seed: int | None = None) -> list[tuple[int, int]]:
    return [(call.seed, call.n) for call in stages.plan_calls(GENERATOR, n, seed)]


def candidate_seeds(store: GenerationJobStore, job_id: str) -> list[int]:
    progress = store.get_job(job_id).record["progress"]  # type: ignore[union-attr]
    return [item["seed"] for item in progress["candidates"]]


def tamper(store: GenerationJobStore, job_id: str, kind: str, ordinal: int = 0) -> None:
    artifact = next(item for item in store.artifacts(job_id, kind) if item.ordinal == ordinal)
    path = store.artifact_root / artifact.relative_path
    path.write_bytes(path.read_bytes()[:-1] + b"X")


def forget(store: GenerationJobStore, job_id: str, kind: str, ordinal: int = 0) -> None:
    artifact = next(item for item in store.artifacts(job_id, kind) if item.ordinal == ordinal)
    (store.artifact_root / artifact.relative_path).unlink()


# the default stays "fail"


@pytest.mark.asyncio
async def test_the_fail_policy_still_ends_an_interrupted_job_and_stores_no_resume_evidence(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings()
    store = build_store(tmp_path)
    assert store.limits.interruption_policy == "fail"
    stages = ScriptedStages(settings)
    entered = asyncio.Event()
    stall_on_generate(stages, entered, 2)
    service, _, _ = make_service(tmp_path, stages, settings=settings, store=store)
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="k",
        submission=GenerationSubmission(prompt=stages.plan_text, n=4),
    )
    await asyncio.wait_for(entered.wait(), timeout=30)
    # No resume evidence is written under ``fail`` (not even the prompt text).
    assert {item.kind for item in store.artifacts(job.job_id)} == {"candidate"}
    await service.aclose()
    after = store.get_job(job.job_id)
    assert after is not None and after.state is State.FAILED and after.reason_code == "interrupted"
    second = ScriptedStages(settings)
    again, _, _ = make_service(tmp_path, second, settings=settings, store=store)
    assert await again.start() == ()
    assert second.resumed == [] and second.names() == []
    assert "resumes" not in after.record
    await again.aclose()


# decision 246 (a): keep what re-verifies, generate the rest, continue the seeds


@pytest.mark.asyncio
async def test_a_resume_keeps_the_verified_candidates_and_generates_only_the_missing_seeds(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="generate2", seed=40)
    assert planned(crashed.first, 4, 40) == [(40, 2), (42, 2)]
    assert candidate_seeds(crashed.store, crashed.job_id) == [40, 41]
    service, second, recovered = await restart(crashed, tmp_path)
    assert recovered == ()
    # Only the seeds no kept candidate covers, and they continue the original seed sequence.
    assert requested_seeds(second) == [(42, 2)]
    assert "plan" not in second.names() and "prepare_prompt" not in second.names()
    job = job_of(crashed)
    assert job.state is State.COMPLETED
    assert job.record["resumes"] == 1 and job.record["resumed_from"] == "generating"
    assert candidate_seeds(crashed.store, crashed.job_id) == [40, 41, 42, 43]
    assert [item.ordinal for item in crashed.store.artifacts(job.job_id, "candidate")] == [
        0,
        1,
        2,
        3,
    ]
    accepted = second.calls["accept_args"][0]["candidates"]
    assert [(item.index, item.seed) for item in accepted] == [(0, 40), (1, 41), (2, 42), (3, 43)]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_resume_without_a_finished_candidate_generates_every_planned_seed(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="generate1", seed=10)
    service, second, _ = await restart(crashed, tmp_path)
    assert requested_seeds(second) == planned(second, 4, 10) == [(10, 2), (12, 2)]
    assert job_of(crashed).state is State.COMPLETED
    await service.aclose()


@pytest.mark.asyncio
async def test_a_resume_reuses_the_stored_prompt_and_never_calls_the_enhancer_again(
    tmp_path: Path,
) -> None:
    stages = ScriptedStages(pipeline_settings())
    stages.prompt_override = PromptOutcome(
        generator_prompt=stages.plan_text,
        enhanced_prompt=None,
        send_references=False,
        cap_reasons=("enhancement_timeout",),
        enhancer_saw=(),
        lineage={"stored": "lineage"},
    )
    crashed = await crash(tmp_path, at="generate2", stages=stages, settings=stages.settings)
    service, second, _ = await restart(crashed, tmp_path)
    assert "prepare_prompt" not in second.names() and "fallback_prompt" not in second.names()
    sent = {prompt for _call, prompt, _refs in second.calls["generate_args"]}
    assert sent == {stages.plan_text}
    job = job_of(crashed)
    assert job.record["prompt"]["lineage"] == {"stored": "lineage"}
    assert "enhancement_timeout" in job.record["caps"]
    await service.aclose()


# each stage a job can be interrupted in


@pytest.mark.asyncio
async def test_a_job_interrupted_while_planning_is_planned_again(tmp_path: Path) -> None:
    crashed = await crash(tmp_path, at="plan")
    assert crashed.store.artifacts(crashed.job_id, "plan") == ()
    service, second, _ = await restart(crashed, tmp_path)
    assert second.names()[:2] == ["resume", "plan"]
    job = job_of(crashed)
    assert job.state is State.COMPLETED and job.record["resumed_from"] == "planning"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_interrupted_while_enhancing_keeps_its_plan_and_prepares_the_prompt(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="prepare")
    first_ledger = job_of(crashed).record["ledger_sha256"]
    service, second, _ = await restart(crashed, tmp_path)
    assert "plan" not in second.names() and "prepare_prompt" in second.names()
    job = job_of(crashed)
    assert job.state is State.COMPLETED and job.record["resumed_from"] == "enhancing"
    assert job.record["ledger_sha256"] == first_ledger
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_interrupted_while_verifying_is_verified_again_without_a_generator_call(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="accept", n=2)
    service, second, _ = await restart(crashed, tmp_path)
    assert requested_seeds(second) == []
    assert second.names().count("accept") == 1
    job = job_of(crashed)
    assert job.state is State.COMPLETED and job.record["resumed_from"] == "verifying"
    assert [item.seed for item in second.calls["accept_args"][0]["candidates"]] == [
        entry["seed"] for entry in job.record["progress"]["candidates"]
    ]
    await service.aclose()


@pytest.mark.asyncio
async def test_leftovers_of_an_interrupted_retrieval_fail_the_job_instead_of_being_mixed_in(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="plan")
    crashed.store.add_artifact(crashed.job_id, "reference", 0, b"stray", media_type="image/png")
    service, second, recovered = await restart(crashed, tmp_path)
    assert recovered == ((crashed.job_id, State.FAILED, RETRIEVAL_PARTIAL),)
    assert second.names() == [] and second.resumed == []
    await service.aclose()


# decision 246 (b): the Claude hook


@pytest.mark.asyncio
async def test_the_per_job_claude_exemption_runs_once_per_resumed_job_before_any_stage(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="generate2")
    service, second, _ = await restart(crashed, tmp_path)
    assert second.resumed == [crashed.job_id]
    assert second.names().index("resume") < second.names().index("generate_call")
    await service.aclose()


@pytest.mark.asyncio
async def test_a_failing_exemption_hook_does_not_stop_the_resume(tmp_path: Path) -> None:
    """Without the exemption the per-job call cap only gets stricter, never looser."""

    crashed = await crash(tmp_path, at="generate2")
    second = ScriptedStages(crashed.settings)

    async def broken(_job_id: str) -> None:
        raise RuntimeError("test-owned hook failure")

    second.resume_job = broken  # type: ignore[method-assign]
    service, _, _ = await restart(crashed, tmp_path, stages=second)
    assert job_of(crashed).state is State.COMPLETED
    await service.aclose()


@pytest.mark.asyncio
async def test_no_exemption_is_requested_for_a_job_that_is_refused(tmp_path: Path) -> None:
    crashed = await crash(tmp_path, at="generate2")
    tamper(crashed.store, crashed.job_id, "candidate", 0)
    service, second, _ = await restart(crashed, tmp_path)
    assert second.resumed == [] and job_of(crashed).reason_code == CANDIDATE_TAMPERED
    await service.aclose()


# decision 246 (c): deadlines that passed during the downtime


@pytest.mark.asyncio
async def test_a_job_deadline_that_passed_in_the_downtime_ends_timed_out_and_runs_nothing(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="generate2")
    job = job_of(crashed)
    service, second, recovered = await restart(
        crashed,
        tmp_path,
        clock=lambda: job.deadline_at + timedelta(seconds=1),
    )
    assert recovered == ((crashed.job_id, State.TIMED_OUT, "deadline_exceeded"),)
    assert second.names() == [] and second.resumed == []
    await service.aclose()


async def waiting_under_resume(tmp_path: Path) -> Crashed:
    settings = manual_settings()
    store = build_store(tmp_path, interruption_policy="resume")
    stages = ScriptedStages(settings)
    service, _, _ = make_service(
        tmp_path, stages, settings=settings, store=store, clock=lambda: NOW, config_sha256=CONFIG
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="wait",
        submission=GenerationSubmission(prompt=stages.plan_text, n=2),
    )
    await until(lambda: store.get_job(job.job_id).state is State.AWAITING_SELECTION)  # type: ignore[union-attr]
    await service.aclose()
    left = store.get_job(job.job_id)
    assert left is not None and left.state is State.AWAITING_SELECTION
    return Crashed(store, settings, job.job_id, stages)


@pytest.mark.asyncio
async def test_a_selection_deadline_that_passed_in_the_downtime_applies_the_configured_action(
    tmp_path: Path,
) -> None:
    """A wait is not a resumable stage: it is restored, and its deadline is the original one."""

    crashed = await waiting_under_resume(tmp_path)
    deadline = crashed.settings.acceptance.selection_deadline_seconds
    slept: list[float] = []

    async def fire(seconds: float) -> None:
        slept.append(seconds)

    service, second, _ = await restart(
        crashed, tmp_path, clock=lambda: NOW + timedelta(seconds=deadline + 5), sleep=fire
    )
    await until(lambda: job_of(crashed).terminal)
    final = job_of(crashed)
    assert slept == [0.0] and second.names() == []
    assert final.record["result"]["selection_status"] == "deadline_default"
    assert "resumes" not in final.record
    await service.aclose()


@pytest.mark.asyncio
async def test_a_waiting_job_is_never_claimed_for_a_resume(tmp_path: Path) -> None:
    crashed = await waiting_under_resume(tmp_path)
    assert crashed.store.resumable_jobs() == ()

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    service, second, recovered = await restart(crashed, tmp_path, clock=lambda: NOW, sleep=never)
    assert recovered == () and second.names() == [] and second.resumed == []
    assert job_of(crashed).state is State.AWAITING_SELECTION
    await service.aclose()


# decision 246 (d): the resume budget


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", [0, 1, 2])
async def test_the_resume_budget_bounds_the_restarts_of_one_job(
    tmp_path: Path, budget: int
) -> None:
    store = build_store(tmp_path, interruption_policy="resume", max_resumes_per_job=budget)
    crashed = await crash(tmp_path, at="generate1", store=store)
    for attempt in range(1, budget + 1):
        stages = ScriptedStages(crashed.settings)
        entered = asyncio.Event()
        stall_on_generate(stages, entered, 1)
        service, _, _ = make_service(
            tmp_path, stages, settings=crashed.settings, store=store, config_sha256=CONFIG
        )
        await service.start()
        await asyncio.wait_for(entered.wait(), timeout=30)
        assert job_of(crashed).record["resumes"] == attempt
        await asyncio.wait_for(service.aclose(), timeout=30)
        assert not job_of(crashed).terminal
    refused_stages = ScriptedStages(crashed.settings)
    service, _, recovered = await restart(crashed, tmp_path, stages=refused_stages)
    assert recovered == ((crashed.job_id, State.FAILED, "max_resumes_exceeded"),)
    assert refused_stages.names() == [] and refused_stages.resumed == []
    final = job_of(crashed)
    assert final.state is State.FAILED and final.reason_code == "max_resumes_exceeded"
    assert final.record.get("resumes", 0) == budget
    await service.aclose()


# decision 253: a correction is never resumed


@pytest.mark.asyncio
async def test_a_restart_in_the_correction_stage_ends_failed_correction_interrupted(
    tmp_path: Path,
) -> None:
    from tests.unit.test_generation_correction_lifecycle import _correcting_job

    store = build_store(tmp_path, interruption_policy="resume")
    job_id = _correcting_job(store, "gen-x-correction")
    stages = ScriptedStages(pipeline_settings())
    service, _, _ = make_service(
        tmp_path, stages, store=store, config_sha256=CONFIG, clock=lambda: NOW
    )
    recovered = await service.start()
    assert recovered == ((job_id, State.FAILED, "correction_interrupted"),)
    final = store.get_job(job_id)
    assert final is not None and final.record["result"]["selected_candidate"] == 0
    assert "resumes" not in final.record and stages.names() == [] and stages.resumed == []
    await service.aclose()


@pytest.mark.asyncio
async def test_a_graceful_stop_during_a_correction_is_correction_interrupted_under_resume(
    tmp_path: Path,
) -> None:
    from tests.unit.generation_acceptance_doubles import MISSING, ScriptedTransport
    from tests.unit.test_generation_correction_lifecycle import settings_for
    from tests.unit.test_generation_correction_stage import StubCorrector

    settings = settings_for("auto", "always")
    stages = ScriptedStages(settings, transport=ScriptedTransport({"r0": MISSING}))
    store = build_store(tmp_path, interruption_policy="resume")
    corrector = StubCorrector(store, mode="block")
    service, _, _ = make_service(
        tmp_path, stages, settings=settings, store=store, corrector=corrector
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="k",
        submission=GenerationSubmission(prompt=stages.plan_text, n=1),
    )
    await asyncio.wait_for(corrector.entered.wait(), timeout=30)
    await asyncio.wait_for(service.aclose(), timeout=30)
    final = store.get_job(job.job_id)
    assert final is not None and final.state is State.FAILED
    assert final.reason_code == "correction_interrupted" and "resumes" not in final.record
    assert store.resumable_jobs() == ()


# binding refusals: every re-check fails closed with a precise cause


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "ordinal", "action", "cause"),
    [
        ("candidate", 0, tamper, CANDIDATE_TAMPERED),
        ("candidate", 1, tamper, CANDIDATE_TAMPERED),
        ("candidate", 0, forget, CANDIDATE_UNAVAILABLE),
        ("request", 0, tamper, REQUEST_UNAVAILABLE),
        ("request", 0, forget, REQUEST_UNAVAILABLE),
        ("plan", 0, tamper, PLAN_UNAVAILABLE),
        ("plan", 0, forget, PLAN_UNAVAILABLE),
        ("prompt", 0, tamper, PROMPT_UNAVAILABLE),
        ("prompt", 0, forget, PROMPT_UNAVAILABLE),
    ],
)
async def test_rb_a_stored_artifact_that_does_not_re_verify_ends_the_job_failed_with_its_cause(
    tmp_path: Path, kind: str, ordinal: int, action: Any, cause: str
) -> None:
    crashed = await crash(tmp_path, at="generate2")
    action(crashed.store, crashed.job_id, kind, ordinal)
    service, second, recovered = await restart(crashed, tmp_path)
    assert recovered == ((crashed.job_id, State.FAILED, cause),)
    assert second.names() == [] and second.resumed == []
    final = job_of(crashed)
    assert final.state is State.FAILED and final.record["failure"] == cause
    assert final.record["recovered"] is True
    await service.aclose()


@pytest.mark.asyncio
async def test_rb_a_candidate_the_progress_does_not_account_for_refuses_the_resume(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="generate2")
    crashed.store.add_artifact(crashed.job_id, "candidate", 2, b"extra", media_type="image/png")
    service, second, recovered = await restart(crashed, tmp_path)
    assert recovered == ((crashed.job_id, State.FAILED, CANDIDATE_TAMPERED),)
    assert second.names() == []
    await service.aclose()


@pytest.mark.asyncio
async def test_rt_a_progress_entry_without_its_bytes_is_dropped_and_its_seed_generated_again(
    tmp_path: Path,
) -> None:
    """Torn write: the seed is durable before the bytes, so the last entry may have none."""

    crashed = await crash(tmp_path, at="generate2", seed=40)
    stored = json.loads(json.dumps(job_of(crashed).record["progress"]))
    stored["candidates"].append({"index": 2, "seed": 42, "sha256": "d" * 64})
    crashed.store.merge_record(
        crashed.job_id, expected_resumes=0, record_update={"progress": stored}
    )
    service, second, _ = await restart(crashed, tmp_path)
    assert requested_seeds(second) == [(42, 2)]
    assert candidate_seeds(crashed.store, crashed.job_id) == [40, 41, 42, 43]
    assert job_of(crashed).state is State.COMPLETED
    await service.aclose()


@pytest.mark.asyncio
async def test_rt_a_missing_entry_that_is_not_the_last_refuses_the_resume(tmp_path: Path) -> None:
    crashed = await crash(tmp_path, at="generate2", seed=40)
    stored = json.loads(json.dumps(job_of(crashed).record["progress"]))
    # Entry 0 now claims bytes that do not match: a gap before the last entry is never dropped.
    stored["candidates"][0]["sha256"] = "d" * 64
    crashed.store.merge_record(
        crashed.job_id, expected_resumes=0, record_update={"progress": stored}
    )
    service, second, recovered = await restart(crashed, tmp_path)
    assert recovered == ((crashed.job_id, State.FAILED, CANDIDATE_TAMPERED),)
    assert second.names() == []
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("damage", "cause"),
    [
        ("garbage", PROGRESS_UNREADABLE),
        ("unplanned_seed", PROGRESS_UNREADABLE),
        ("missing", CANDIDATE_TAMPERED),
    ],
)
async def test_rt_an_unreadable_progress_record_refuses_a_verifying_job(
    tmp_path: Path, damage: str, cause: str
) -> None:
    crashed = await crash(tmp_path, at="accept", n=2, seed=5)
    stored: Any = json.loads(json.dumps(job_of(crashed).record["progress"]))
    if damage == "garbage":
        stored = ["not", "an", "object"]
    elif damage == "unplanned_seed":
        stored["failed_seeds"] = [999]
    else:
        stored["candidates"] = stored["candidates"][:1]
    crashed.store.merge_record(
        crashed.job_id, expected_resumes=0, record_update={"progress": stored}
    )
    service, second, recovered = await restart(crashed, tmp_path)
    assert recovered == ((crashed.job_id, State.FAILED, cause),)
    assert second.names() == []
    await service.aclose()


@pytest.mark.asyncio
async def test_rf_another_configuration_ends_the_job_failed_config_changed(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="generate2")
    service, second, recovered = await restart(crashed, tmp_path, config_sha256="e" * 64)
    assert recovered == ((crashed.job_id, State.FAILED, "config_changed"),)
    assert second.names() == [] and second.resumed == []
    await service.aclose()


class ChangedIdentity(ScriptedStages):
    def limits(self, generator_id: str) -> GeneratorLimits:
        base = super().limits(generator_id)
        return GeneratorLimits(
            identity={**base.identity, "revision": "another"},
            reference_limit=base.reference_limit,
            candidate_max_pixels=base.candidate_max_pixels,
            reference_max_pixels=base.reference_max_pixels,
        )


class Unavailable(ScriptedStages):
    def limits(self, generator_id: str) -> GeneratorLimits:
        raise KeyError(generator_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("factory", "cause"),
    [(ChangedIdentity, GENERATOR_CHANGED), (Unavailable, GENERATOR_UNAVAILABLE)],
)
async def test_rf_a_changed_or_missing_generator_refuses_the_resume(
    tmp_path: Path, factory: Any, cause: str
) -> None:
    crashed = await crash(tmp_path, at="generate2")
    second = factory(crashed.settings)
    service, _, recovered = await restart(crashed, tmp_path, stages=second)
    assert recovered == ((crashed.job_id, State.FAILED, cause),)
    assert second.names() == [] and second.resumed == []
    await service.aclose()


# hosted generation: never sent again (GEN-GEMINI-WIRING)


class Hosted(ScriptedStages):
    """Labelled double of a hosted generator: the limits say ``cloud``; nothing is sent."""

    def limits(self, generator_id: str) -> GeneratorLimits:
        base = super().limits(generator_id)
        return GeneratorLimits(
            identity=base.identity,
            reference_limit=base.reference_limit,
            candidate_max_pixels=base.candidate_max_pixels,
            reference_max_pixels=base.reference_max_pixels,
            cloud=True,
        )


@pytest.mark.asyncio
async def test_ru_a_hosted_call_in_flight_at_the_crash_is_never_sent_again(tmp_path: Path) -> None:
    settings = pipeline_settings()
    crashed = await crash(
        tmp_path, at="generate2", seed=40, stages=Hosted(settings), settings=settings
    )
    assert len(crashed.first.calls["generate_args"]) == 2
    dispatch = [item["status"] for item in job_of(crashed).record["progress"]["cloud_calls"]]
    assert dispatch == ["finished", "dispatching"]
    second = Hosted(settings)
    service, _, _ = await restart(crashed, tmp_path, stages=second)
    assert requested_seeds(second) == [] and second.names().count("generate_call") == 0
    job = job_of(crashed)
    # The finished call's two candidates are verified; the interrupted call's seeds stay missing.
    assert candidate_seeds(crashed.store, crashed.job_id) == [40, 41]
    assert "n_incomplete" in job.record["caps"]
    assert job.record["generation"]["last_failure"] == CLOUD_DISPATCH_INTERRUPTED
    assert job.state is not State.COMPLETED or job.record["result"]["passed"] is not True
    await service.aclose()


@pytest.mark.asyncio
async def test_ru_a_hosted_call_that_was_never_dispatched_is_not_sent_by_the_restart(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings()
    stages = Hosted(settings)
    crashed = await crash(tmp_path, at="generate1", seed=40, stages=stages, settings=settings)
    # The dispatch marker of the first call was written, then nothing finished.
    second = Hosted(settings)
    service, _, recovered = await restart(crashed, tmp_path, stages=second)
    assert second.calls.get("generate_args", []) == []
    job = job_of(crashed)
    assert job.state is State.FAILED
    assert job.reason_code in {CLOUD_DISPATCH_INTERRUPTED, CLOUD_NOT_REDISPATCHED}
    assert recovered == () or recovered[0][2] == job.reason_code
    await service.aclose()


@pytest.mark.asyncio
async def test_ru_a_hosted_job_interrupted_before_the_prompt_stage_loses_its_rights(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings()
    crashed = await crash(tmp_path, at="prepare", stages=Hosted(settings), settings=settings)
    second = Hosted(settings)
    service, _, recovered = await restart(crashed, tmp_path, stages=second)
    assert recovered == ((crashed.job_id, State.FAILED, CLOUD_RIGHTS_UNAVAILABLE),)
    assert second.names() == [] and second.resumed == []
    await service.aclose()


# concurrency: a job is run once


@pytest.mark.asyncio
async def test_rc_two_services_starting_together_finish_the_job_once_with_one_candidate_set(
    tmp_path: Path,
) -> None:
    """Two live processes on one store are not a supported topology (no liveness lease exists,
    so the later claim supersedes the earlier one); the epoch fence still guarantees that the
    job is finished once and that the stale run's writes are refused."""

    crashed = await crash(tmp_path, at="generate2", seed=40)
    one, two = ScriptedStages(crashed.settings), ScriptedStages(crashed.settings)
    first, _, _ = make_service(
        tmp_path, one, settings=crashed.settings, store=crashed.store, config_sha256=CONFIG
    )
    other, _, _ = make_service(
        tmp_path, two, settings=crashed.settings, store=crashed.store, config_sha256=CONFIG
    )
    await asyncio.gather(first.start(), other.start())
    await asyncio.gather(first.wait_idle(), other.wait_idle())
    job = job_of(crashed)
    assert job.state is State.COMPLETED and job.record["resumes"] in {1, 2}
    assert [item.ordinal for item in crashed.store.artifacts(job.job_id, "candidate")] == [
        0,
        1,
        2,
        3,
    ]
    assert candidate_seeds(crashed.store, job.job_id) == [40, 41, 42, 43]
    assert len(one.resumed) + len(two.resumed) == job.record["resumes"]
    await asyncio.gather(first.aclose(), other.aclose())


@pytest.mark.asyncio
async def test_rc_a_second_start_of_one_service_never_runs_the_job_twice(tmp_path: Path) -> None:
    crashed = await crash(tmp_path, at="generate2", seed=40)
    service, second, _ = await restart(crashed, tmp_path)
    again = await service.start()
    await service.wait_idle()
    assert again == () and second.resumed == [crashed.job_id]
    assert requested_seeds(second) == [(42, 2)]
    await service.aclose()


@pytest.mark.asyncio
async def test_rc_a_cancel_requested_before_the_restart_ends_the_job_cancelled(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="generate2")
    crashed.store.request_cancel(crashed.job_id)
    service, second, recovered = await restart(crashed, tmp_path)
    assert recovered == ((crashed.job_id, State.CANCELLED, "cancelled_by_caller"),)
    assert second.names() == [] and second.resumed == []
    assert job_of(crashed).state is State.CANCELLED
    await service.aclose()


@pytest.mark.asyncio
async def test_rc_a_cancel_arriving_while_the_resume_checks_run_cancels_the_job(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="generate2")
    second = ScriptedStages(crashed.settings)

    async def cancel_during_the_hook(job_id: str) -> None:
        crashed.store.request_cancel(job_id)

    second.resume_job = cancel_during_the_hook  # type: ignore[method-assign]
    service, _, _ = await restart(crashed, tmp_path, stages=second)
    final = job_of(crashed)
    assert final.state is State.CANCELLED and second.names().count("generate_call") == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_rc_a_superseded_run_writes_nothing_and_leaves_the_job_to_its_successor(
    tmp_path: Path,
) -> None:
    """A run still alive after another process claimed the job is fenced by its epoch."""

    settings = pipeline_settings()
    stages = ScriptedStages(settings)
    store = build_store(tmp_path, interruption_policy="resume")
    gate = asyncio.Event()
    entered = asyncio.Event()

    async def slow(_context: Any, _call: Any) -> None:
        if len(stages.calls["generate_args"]) == 2:
            entered.set()
            await gate.wait()

    stages.on_generate = slow
    service, _, _ = make_service(
        tmp_path, stages, settings=settings, store=store, config_sha256=CONFIG
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="k",
        submission=GenerationSubmission(prompt=stages.plan_text, n=4, seed=40),
    )
    await asyncio.wait_for(entered.wait(), timeout=30)
    # Another process claims the job while this (slow, not dead) one still holds it.
    current = store.get_job(job.job_id)
    assert current is not None
    store.claim_resume(job.job_id, expected_version=current.version, now=NOW, config_sha256=CONFIG)
    gate.set()
    await asyncio.wait_for(service.wait_idle(), timeout=30)
    after = store.get_job(job.job_id)
    assert after is not None and not after.terminal and after.record["resumes"] == 1
    # The zombie's late chunk never became a candidate artifact or a progress entry.
    assert [item.ordinal for item in store.artifacts(job.job_id, "candidate")] == [0, 1]
    assert [item["seed"] for item in after.record["progress"]["candidates"]] == [40, 41]
    await service.aclose()


# bundle and reference closure (retrieval on)


@pytest.mark.asyncio
async def test_a_resume_over_a_stored_bundle_re_verifies_it_and_refuses_a_tampered_one(
    tmp_path: Path,
) -> None:
    from tests.unit.test_generation_pipeline_failures import retrieval_setup

    settings, stages, _service = retrieval_setup()
    crashed = await crash(
        tmp_path, at="generate2", stages=stages, settings=settings, service_kwargs=DATED
    )
    assert crashed.store.artifacts(crashed.job_id, "bundle")
    service, second, recovered = await restart(
        crashed, tmp_path, stages=_clone(stages, settings), **DATED
    )
    assert recovered == () and job_of(crashed).state is State.COMPLETED
    # Every stored reference is sent again, byte for byte, to the remaining generator call.
    sent = second.calls["generate_args"][0][2]
    assert len(sent) == len(crashed.store.artifacts(crashed.job_id, "reference")) > 0
    await service.aclose()


def _clone(stages: ScriptedStages, settings: Any) -> ScriptedStages:
    copy = ScriptedStages(settings, retrieval_client_factory=stages.retrieval_client_factory)
    copy.plan_text = stages.plan_text
    return copy


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["bundle", "reference"])
@pytest.mark.parametrize("damage", [tamper, forget])
async def test_rb_a_bundle_or_reference_that_does_not_re_verify_refuses_the_resume(
    tmp_path: Path, kind: str, damage: Any
) -> None:
    from tests.unit.test_generation_pipeline_failures import retrieval_setup

    settings, stages, _service = retrieval_setup()
    crashed = await crash(
        tmp_path, at="generate2", stages=stages, settings=settings, service_kwargs=DATED
    )
    damage(crashed.store, crashed.job_id, kind, 0)
    service, second, recovered = await restart(
        crashed, tmp_path, stages=_clone(stages, settings), **DATED
    )
    assert recovered == ((crashed.job_id, State.FAILED, "resume_retrieval_unavailable"),)
    assert second.names() == []
    await service.aclose()


@pytest.mark.asyncio
async def test_rr_a_bundle_that_expired_in_the_downtime_refuses_the_resume(tmp_path: Path) -> None:
    from tests.unit.test_generation_pipeline_failures import retrieval_setup

    settings, stages, _service = retrieval_setup()
    crashed = await crash(
        tmp_path, at="generate2", stages=stages, settings=settings, service_kwargs=DATED
    )
    bundle_record = job_of(crashed).record["retrieval"]
    assert "bundle_sha256" in bundle_record
    expires = read_verified_bundle(crashed.store, crashed.job_id).expires_at
    assert expires is not None and expires < job_of(crashed).deadline_at
    service, second, recovered = await restart(
        crashed,
        tmp_path,
        stages=_clone(stages, settings),
        clock=lambda: expires + timedelta(seconds=1),
        sleep=_no_sleep,
    )
    # Either the bundle's own expiry or the purge of its reference bytes ended it; never a run.
    assert len(recovered) == 1 and recovered[0][1] is State.FAILED
    assert recovered[0][2] in {"resume_retrieval_expired", "resume_retrieval_unavailable"}
    assert second.names() == []
    await service.aclose()

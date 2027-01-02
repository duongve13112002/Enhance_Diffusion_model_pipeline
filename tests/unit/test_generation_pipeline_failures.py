"""GEN-PIPELINE failure table (design section 5), deadlines, cancel and licence rows.

Each test names its pre-mortem ID (``tasks/archive/closed-20261231/R3_GEN_PIPELINE_PREMORTEM.md``
and the Gemini supplement). Fail-closed invariant: no failure, cap, unverifiable or disagreeing
verdict and no unmapped exception can end in ``completed``. Labelled doubles only; nothing here is
live inference.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from image_correction.auto_reference_client import AutoReferenceClientError
from image_correction.config import GenerationDeadlineSettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    GeneratedChunk,
    GenerationSubmission,
    PlanOutcome,
    PromptOutcome,
    StageFailureError,
)
from image_correction.generation_retrieval import GenerationRetrievalOutcome
from image_correction.image_generation import GenerationError
from image_correction.requirement_ledger import CoverageVerdict
from tests.unit.auto_reference_doubles import NOW, Ref
from tests.unit.generation_acceptance_doubles import (
    PROMPT_TAGS,
    ScriptedJudge,
    ScriptedTransport,
    tags_ledger,
)
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_retrieval import (
    ENHANCED_OPTION,
    Service,
    _client,
    _keyword_set,
    _refs,
    retrieval_settings,
)

ACTOR = "actor-1"
PAIR = "entity:cat, entity:hat"
State = GenerationJobState


async def no_sleep(_seconds: float) -> None:
    return None


async def submit(service: Any, *, prompt: str | None = None, key: str = "key-1", **fields: Any):
    job, created = await service.submit(
        actor_id=ACTOR,
        idempotency_key=key,
        submission=GenerationSubmission(
            prompt=service._stages.plan_text if prompt is None else prompt,
            **fields,
        ),
    )
    assert created
    return job


async def finished(service: Any, **kwargs: Any) -> Any:
    job = await submit(service, **kwargs)
    await service.wait_idle()
    return await service.get(ACTOR, job.job_id)


async def until(predicate: Callable[[], bool], seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < deadline, "condition not reached"
        await asyncio.sleep(0.01)


def retrieval_setup(
    refs: dict[str, list[Ref]] | None = None,
    *,
    text: str = PAIR,
    enhanced_tags: str | None = None,
    **service_kwargs: Any,
) -> tuple[Any, ScriptedStages, Service]:
    option = ENHANCED_OPTION if enhanced_tags is not None else {}
    keyword_set = _keyword_set(text, enhanced_tags=enhanced_tags)
    service = Service(_refs(keyword_set) if refs is None else refs, **service_kwargs)
    settings = pipeline_settings(retrieval=retrieval_settings(**option))
    if enhanced_tags is not None:
        settings = settings.model_copy(
            update={
                "enhancement": settings.enhancement.model_copy(update={"mode": "caller_supplied"})
            }
        )
    stages = ScriptedStages(settings, retrieval_client_factory=lambda: _client(service))
    stages.plan_text = text
    stages.enhanced_tags = enhanced_tags
    return settings, stages, service


def dated(tmp_path: Path, settings: Any, stages: Any, **kwargs: Any) -> Any:
    return make_service(
        tmp_path, stages, settings=settings, clock=lambda: NOW, sleep=no_sleep, **kwargs
    )


# --- retrieval rows (FT-01 .. FT-09, RT-01 .. RT-06) -------------------------------------


@pytest.mark.asyncio
async def test_references_are_sent_in_one_order_and_the_job_can_complete(tmp_path: Path) -> None:
    """ID-06: one ordered tuple feeds compose, generate and acceptance; LC-01: no duty."""

    settings, stages, _service = retrieval_setup()
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED, job.record
    _call, prompt, sent = stages.calls["generate_args"][0]
    accepted = stages.calls["accept_args"][0]["references"]
    assert len(sent) == len(accepted) == job.record["retrieval"]["references"] == 3
    assert [item.image.data for item in accepted] == list(sent)
    assert prompt.splitlines()[1:] and prompt.startswith(PAIR)
    assert "licence" not in job.record and job.record["caps"] == []
    await service.aclose()


@pytest.mark.asyncio
async def test_ft01_untrusted_ledger_skips_retrieval_and_enhancer_and_caps(tmp_path: Path) -> None:
    settings, stages, _ = retrieval_setup()
    _, ledger = tags_ledger(PAIR)
    stages.plan_override = PlanOutcome(
        ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}),
        None,
        "qwen",
        "qwen-planner",
    )
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert "ledger_untrusted" in job.record["caps"]
    assert "retrieve" not in stages.names() and "prepare_prompt" not in stages.names()
    assert job.record["retrieval"] == {"status": "skipped", "reason": "ledger_untrusted"}
    await service.aclose()


PLANNER_EVIDENCE = {
    "ledger_status": "needs_review",
    "coverage_verdict": "needs_review",
    "trusted": False,
    "requirement_count": 1,
    "diagnostic_codes": ["planner_segment_not_atomic", "trusted_ledger_incomplete"],
    "attempts": [
        {"attempt": "normal", "outcome": "incomplete_coverage"},
        {"attempt": "repair", "outcome": "incomplete_coverage"},
    ],
}


@pytest.mark.asyncio
async def test_the_planner_evidence_of_an_untrusted_ledger_is_kept_in_the_job_record(
    tmp_path: Path,
) -> None:
    """R3-PLANNER-DIAG: the record names why the ledger is untrusted, not only the cap."""

    settings, stages, _ = retrieval_setup()
    _, ledger = tags_ledger(PAIR)
    stages.plan_override = PlanOutcome(
        ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}),
        None,
        "qwen",
        "qwen-planner",
        PLANNER_EVIDENCE,
    )
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED and "ledger_untrusted" in job.record["caps"]
    assert job.record["planner_evidence"] == PLANNER_EVIDENCE
    # The identity record stays exactly the two fields the verdict binds and resume compares.
    assert job.record["planner"] == {"provider_id": "qwen", "model_id": "qwen-planner"}
    await service.aclose()


@pytest.mark.asyncio
async def test_a_failed_plan_stage_keeps_its_evidence_and_fixed_code(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)

    def refuse(_context: Any) -> None:
        raise StageFailureError("planner_identity_missing", PLANNER_EVIDENCE)

    stages.on_plan = refuse
    job = await finished(service)
    assert job.state is State.FAILED and job.reason_code == "planner_identity_missing"
    assert job.record["failure_evidence"] == PLANNER_EVIDENCE
    assert "planner_evidence" not in job.record
    await service.aclose()


def test_a_stage_failure_code_outside_the_allowlist_is_normalised_and_evidence_is_copied() -> None:
    evidence: dict[str, Any] = {"attempts": []}
    error = StageFailureError("Not A Code!", evidence)
    assert error.code == "stage_failed" and error.evidence == evidence
    evidence["attempts"] = [1]
    assert error.evidence == {"attempts": []}
    assert StageFailureError("x_y").evidence is None


@pytest.mark.asyncio
async def test_ft03_ft04_no_match_is_text_only_not_capped_and_can_complete(tmp_path: Path) -> None:
    keyword_set = _keyword_set(PAIR)
    refs = {
        item.requirement_id: [Ref(f"w-{item.keyword_id}", raw=0.1)] for item in keyword_set.keywords
    }
    settings, stages, knowledge = retrieval_setup(refs)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is State.COMPLETED
    assert job.record["retrieval"]["references"] == 0 and job.record["caps"] == []
    assert job.record["retrieval"]["keyword_resolution"] == {
        "record_version": "1",
        "bundle_sha256": job.record["retrieval"]["bundle_sha256"],
        "request_sha256": knowledge.built.bundle.request_sha256,
        "service_bundle_sha256": knowledge.built.bundle.bundle_sha256,
        "above_threshold_counts": [0, 0],
    }
    assert stages.calls["generate_args"][0][2] == ()
    await service.aclose()


@pytest.mark.parametrize(
    "service_kwargs",
    [
        {"error": httpx.ConnectError("down")},
        {"error": httpx.ReadTimeout("slow")},
        {"status": 503},
        {"status": 401},
    ],
    ids=["connect_error", "timeout", "http_503", "http_401"],
)
@pytest.mark.asyncio
async def test_ft06_unavailable_retrieval_is_capped_and_never_completes(
    tmp_path: Path, service_kwargs: dict[str, Any]
) -> None:
    settings, stages, _ = retrieval_setup({}, **service_kwargs)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert "retrieval_unavailable" in job.record["caps"]
    assert stages.calls["generate_args"][0][2] == ()
    await service.aclose()


@pytest.mark.asyncio
async def test_rt01_rt02_setup_failure_and_wrong_principal_are_capped(tmp_path: Path) -> None:
    for factory in (
        lambda: (_ for _ in ()).throw(RuntimeError("secret file missing")),
        None,
    ):
        settings, stages, fake = retrieval_setup()
        if factory is not None:
            stages.retrieval_client_factory = factory
        else:
            stages.retrieval_client_factory = lambda fake=fake: _client(
                fake, "correction_retrieval"
            )
        service, _, _ = dated(tmp_path / ("a" if factory else "b"), settings, stages)
        job = await finished(service)
        assert job.state is State.COMPLETED_UNVERIFIED
        assert "retrieval_unavailable" in job.record["caps"]
        assert "secret file" not in str(job.record)
        await service.aclose()


@pytest.mark.asyncio
async def test_rt04_retrieval_mode_off_never_calls_retrieve_and_is_not_capped(
    tmp_path: Path,
) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await finished(service)
    assert job.state is State.COMPLETED
    assert "retrieve" not in stages.names() and job.record["retrieval"] == {"status": "off"}
    await service.aclose()


@pytest.mark.asyncio
async def test_rt05_an_unmapped_exception_in_retrieval_is_unavailable_never_no_match(
    tmp_path: Path,
) -> None:
    settings, stages, _ = retrieval_setup()

    def explode(_context: Any) -> None:
        raise RuntimeError("thread machinery failed")

    stages.on_retrieve = explode
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.record["retrieval"]["status"] == "unavailable"
    assert "retrieval_unavailable" in job.record["caps"]
    await service.aclose()


@pytest.mark.asyncio
async def test_rt06_a_bundle_expired_before_generation_is_dropped_and_capped(
    tmp_path: Path,
) -> None:
    settings, stages, _ = retrieval_setup()
    service, _, _ = make_service(
        tmp_path,
        stages,
        settings=settings,
        clock=lambda: NOW + timedelta(days=3650),
        sleep=no_sleep,
    )
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.record["retrieval"]["cause"] == "bundle_binding"
    assert stages.calls["generate_args"][0][2] == ()
    await service.aclose()


@pytest.mark.asyncio
async def test_id04_a_bundle_bound_to_another_job_is_dropped_and_capped(tmp_path: Path) -> None:
    settings, stages, _ = retrieval_setup()
    real = stages.retrieve

    def foreign(context: Any, plan: Any, **kwargs: Any) -> GenerationRetrievalOutcome:
        outcome = real(context, plan, **kwargs)
        return GenerationRetrievalOutcome(
            outcome.bundle.model_copy(update={"job_id": "gen-someoneelse"}),
            outcome.images,
            outcome.service_bundle_bytes,
        )

    stages.retrieve = foreign  # type: ignore[method-assign]
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.record["retrieval"]["cause"] == "bundle_binding"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_caller_enhanced_only_reference_is_sent_but_cannot_pass(tmp_path: Path) -> None:
    """Decision pending: an enhanced-only keyword has no original-ledger requirement, so its
    reference cannot be verified; the job is capped ``reference_not_assignable``."""

    keyword_set = _keyword_set("entity:cat", enhanced_tags="entity:hat")
    refs = {
        item.requirement_id: [Ref(f"img-{item.keyword_id}", raw=0.9)]
        for item in keyword_set.keywords
    }
    settings, stages, _ = retrieval_setup(refs, text="entity:cat", enhanced_tags="entity:hat")
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, enhanced_prompt="entity:hat")
    assert job.state is State.COMPLETED_UNVERIFIED
    assert "reference_not_assignable" in job.record["caps"]
    sent = stages.calls["generate_args"][0][2]
    accepted = stages.calls["accept_args"][0]["references"]
    assert len(sent) == 2 and len(accepted) == 1
    await service.aclose()


# --- prompt and roster rows --------------------------------------------------------------


@pytest.mark.parametrize("cap", ["prompt_image_index_conflict", "roster_over_budget"])
@pytest.mark.asyncio
async def test_ft10_ft12_dropped_roster_means_text_only_call_and_no_identity_judgement(
    tmp_path: Path, cap: str
) -> None:
    settings, stages, _ = retrieval_setup()
    stages.prompt_override = PromptOutcome(
        generator_prompt=PAIR,
        enhanced_prompt=None,
        send_references=False,
        cap_reasons=(cap,),
        enhancer_saw=(),
        lineage={},
    )
    judge = ScriptedJudge()
    stages.judge = judge
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED and cap in job.record["caps"]
    assert stages.calls["generate_args"][0][2] == ()
    assert stages.calls["accept_args"][0]["references"] == () and judge.calls == []
    await service.aclose()


@pytest.mark.asyncio
async def test_ft11_an_enhancement_fallback_is_not_a_cap(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    stages.prompt_override = PromptOutcome(
        generator_prompt=PROMPT_TAGS,
        enhanced_prompt=None,
        send_references=False,
        cap_reasons=(),
        enhancer_saw=(),
        lineage={"reason": "enhancer_failed"},
    )
    job = await finished(service)
    assert job.state is State.COMPLETED
    assert job.record["prompt"]["lineage"] == {"reason": "enhancer_failed"}
    await service.aclose()


@pytest.mark.asyncio
async def test_id01_acceptance_only_ever_sees_the_original_trusted_ledger(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await finished(service)
    ledger = stages.calls["accept_args"][0]["ledger"]
    assert ledger.sha256 == job.record["ledger_sha256"] and ledger.enhanced_prompt_id is None
    await service.aclose()
    # A planner ledger that carries an enhanced-prompt identity is refused before any stage.
    other, stages2, _ = make_service(tmp_path / "other")
    _, original = tags_ledger(PROMPT_TAGS)
    stages2.plan_override = PlanOutcome(
        original.model_copy(update={"enhanced_prompt_id": "caller-enhanced"}), None, "qwen", "m"
    )
    refused = await finished(other)
    assert refused.state is State.FAILED and refused.reason_code == "ledger_binding_mismatch"
    assert "retrieve" not in stages2.names() and "generate_call" not in stages2.names()
    await other.aclose()


# --- generator rows (FT-15, FT-16, CL-05, CL-14, ID-11) -----------------------------------


@pytest.mark.asyncio
async def test_ft15_generator_failure_fails_the_job_without_rerouting(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path, sleep=no_sleep)

    def boom(_context: Any, _call: Any) -> None:
        raise GenerationError("generation_transport_failed", 502)

    stages.on_generate = boom
    job = await finished(service, n=2)
    assert job.state is State.FAILED and job.reason_code == "generator_failed"
    assert job.record["generator_errors"] == ["generation_transport_failed"]
    assert "accept" not in stages.names()  # CL-14: zero candidates never reach acceptance
    assert {args[0].n for args in stages.calls["generate_args"]} == {2}
    assert job.record["generator_identity"]["model"]
    await service.aclose()


@pytest.mark.asyncio
async def test_cl05_overloaded_is_retried_a_bounded_number_of_times(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path, sleep=no_sleep)
    retries = service._settings.admission.generator_busy_retries
    seen = 0

    def busy(_context: Any, _call: Any) -> None:
        nonlocal seen
        seen += 1
        if seen <= retries:
            raise GenerationError("overloaded", 429)

    stages.on_generate = busy
    ok = await finished(service, n=1)
    assert ok.state is State.COMPLETED and seen == retries + 1

    seen = -1000  # always busy
    failed = await finished(service, n=1, key="key-2")
    assert failed.state is State.FAILED and failed.reason_code == "generator_busy"
    await service.aclose()


@pytest.mark.asyncio
async def test_ft16_a_failed_chunk_keeps_the_other_candidates_and_caps_n_incomplete(
    tmp_path: Path,
) -> None:
    service, stages, _ = make_service(tmp_path, sleep=no_sleep)
    calls = 0

    def second_fails(_context: Any, _call: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise GenerationError("generation_transport_failed", 502)

    stages.on_generate = second_fails
    job = await finished(service, n=4, seed=10)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert "n_incomplete" in job.record["caps"]
    assert job.record["generation"]["produced"] == 2
    assert job.record["generation"]["failed_seeds"] == [12, 13]
    assert [item["seed"] for item in job.record["generation"]["candidates"]] == [10, 11]
    await service.aclose()


@pytest.mark.parametrize("what", ["identity", "digest", "count"])
@pytest.mark.asyncio
async def test_id11_a_generator_reply_that_does_not_match_is_failed(
    tmp_path: Path, what: str
) -> None:
    service, stages, _ = make_service(tmp_path)

    def reply(call: Any) -> GeneratedChunk:
        import hashlib

        from tests.unit.generation_acceptance_doubles import png_bytes

        images = tuple(png_bytes("red", (8, 6 + i)) for i in range(call.n))
        client = stages.settings.generators["flux2-klein"].client
        identity = dict(client.identity)
        if what == "identity":
            identity["model"] = "someone-else"
        digests = tuple(hashlib.sha256(item).hexdigest() for item in images)
        if what == "digest":
            digests = ("0" * 64,) * call.n
        seeds = tuple(range(call.n)) if what != "count" else ()
        return GeneratedChunk(images, seeds, digests, identity)

    stages.chunk_override = reply
    job = await finished(service, n=1)
    assert job.state is State.FAILED
    assert (
        job.reason_code
        == {
            "identity": "generator_identity_mismatch",
            "digest": "candidate_digest_mismatch",
            "count": "generator_output_invalid",
        }[what]
    )
    await service.aclose()


# --- verification rows (FT-17, FT-18, ID-02, ID-03) ---------------------------------------


@pytest.mark.asyncio
async def test_ft17_an_unavailable_verifier_is_completed_unverified(tmp_path: Path) -> None:
    stages = ScriptedStages(
        pipeline_settings(), transport=ScriptedTransport(error=RuntimeError("down"))
    )
    service, _, _ = make_service(tmp_path, stages)
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.record["measurement"]["selected_passed"] is False
    assert job.record["measurement"]["selected_unverifiable"] is True
    await service.aclose()


@pytest.mark.parametrize("verdict", [("mismatch", "consistent"), ("unknown", "unknown")])
@pytest.mark.asyncio
async def test_ft18_a_reference_identity_that_does_not_match_never_passes(
    tmp_path: Path, verdict: tuple[str, str]
) -> None:
    settings, stages, _ = retrieval_setup()
    judge = ScriptedJudge({"R1": verdict, "R2": verdict, "R3": verdict})
    stages.judge = judge
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is not State.COMPLETED and job.record["result"]["passed"] is False
    keywords = [row for call in judge.calls for row in json.loads(call["user_text"])["keywords"]]
    assert keywords and all(row["store_reference"] is True for row in keywords)
    await service.aclose()


@pytest.mark.asyncio
async def test_id02_a_result_of_another_job_is_failed(tmp_path: Path) -> None:
    from image_correction.generation_acceptance import accept_generation_candidates
    from tests.unit.generation_acceptance_doubles import real_verifier

    service, stages, _ = make_service(tmp_path)

    async def foreign(
        context: Any, plan: Any, *, candidates: Any, references: Any, cap_reasons: Any
    ) -> Any:
        return await accept_generation_candidates(
            job_id="gen-aaaaaaaaaaaaaaaaaaaaaaaa",
            ledger=plan.ledger,
            original_prompt=context.submission.prompt,
            candidates=candidates,
            references=(),
            cap_reasons=cap_reasons,
            settings=stages.settings.acceptance,
            verifier=real_verifier(ScriptedTransport()),
            judge=None,
            dino_client=None,
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
            max_identity_references_per_call=4,
            max_identity_extra_calls=0,
        )

    stages.accept = foreign  # type: ignore[method-assign]
    job = await finished(service)
    assert job.state is State.FAILED and job.reason_code == "verdict_binding_mismatch"
    await service.aclose()


@pytest.mark.asyncio
async def test_id03_verdict_caps_must_equal_the_job_caps(tmp_path: Path) -> None:
    """The dangerous case: the job is capped (retrieval unavailable) but the acceptance
    result carries no cap, so its verdict is a pass. The final decision refuses it."""

    from image_correction.generation_acceptance import accept_generation_candidates
    from tests.unit.generation_acceptance_doubles import real_verifier

    settings, stages, _ = retrieval_setup({}, status=503)

    async def capless(
        context: Any, plan: Any, *, candidates: Any, references: Any, cap_reasons: Any
    ) -> Any:
        return await accept_generation_candidates(
            job_id=context.job_id,
            ledger=plan.ledger,
            original_prompt=context.submission.prompt,
            candidates=candidates,
            references=references,
            cap_reasons=(),
            settings=settings.acceptance,
            verifier=real_verifier(ScriptedTransport()),
            judge=None,
            dino_client=None,
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
            max_identity_references_per_call=4,
            max_identity_extra_calls=0,
        )

    stages.accept = capless  # type: ignore[method-assign]
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is State.FAILED and job.reason_code == "verdict_cap_mismatch"
    assert "retrieval_unavailable" in job.record["caps"]
    await service.aclose()


# --- licence (R-238, PM-1, Q-2) ----------------------------------------------------------


def licensed_refs() -> dict[str, list[Ref]]:
    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    return {
        cat: [
            Ref(
                "cat-1",
                raw=0.9,
                license_id="CC-BY-SA-4.0",
                attribution_duties=("credit the author", "share alike"),
            )
        ],
        hat: [Ref("hat-1", raw=0.8)],
    }


@pytest.mark.asyncio
async def test_lc02_a_sent_reference_records_its_frozen_duty(tmp_path: Path) -> None:
    settings, stages, _ = retrieval_setup(licensed_refs())
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    duties = job.record["licence"]
    assert len(duties) == 1 and duties[0]["use"] == "generator"
    assert duties[0]["license_id"] == "CC-BY-SA-4.0"
    assert duties[0]["attribution_duties"] == ["credit the author", "share alike"]
    assert duties[0]["rights_policy_id"] == "rights-cat-1"
    assert len(duties[0]["rights_payload_sha256"]) == 64
    await service.aclose()


@pytest.mark.parametrize(("saw", "expected"), [((), []), ((1, 2), ["enhancer_only"])])
@pytest.mark.asyncio
async def test_lc03_q2_a_dropped_duty_reference_counts_only_if_the_enhancer_saw_it(
    tmp_path: Path, saw: tuple[int, ...], expected: list[str]
) -> None:
    settings, stages, _ = retrieval_setup(licensed_refs())
    stages.prompt_override = PromptOutcome(
        generator_prompt=PAIR,
        enhanced_prompt=None,
        send_references=False,
        cap_reasons=("roster_over_budget",),
        enhancer_saw=saw,
        lineage={},
    )
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert [item["use"] for item in job.record.get("licence", [])] == expected
    await service.aclose()


# --- deadlines (DL-01 .. DL-04, DL-08) ---------------------------------------------------


def short_deadlines(**updates: int) -> GenerationDeadlineSettings:
    values = {
        "job_seconds": 5,
        "planning_seconds": 1,
        "retrieval_seconds": 1,
        "enhancement_seconds": 1,
        "generation_seconds": 1,
        "verification_seconds": 1,
    }
    values.update(updates)
    return GenerationDeadlineSettings(**values)


@pytest.mark.asyncio
async def test_dl02_acceptance_receives_the_job_deadline(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    before = time.monotonic()
    job = await finished(service)
    deadline = stages.calls["accept_args"][0]["deadline"]
    window = service._settings.deadlines.job_seconds
    assert before + window - 5 < deadline < before + window + 5
    assert job.state is State.COMPLETED
    await service.aclose()


def _with_second_look(settings: Any, mode: str, timeout_seconds: int) -> Any:
    verification = settings.retrieval.reference_verification
    second = verification.second_look.model_copy(
        update={"mode": mode, "timeout_seconds": timeout_seconds}
    )
    block = verification.model_copy(update={"second_look": second})
    return settings.model_copy(
        update={
            "retrieval": settings.retrieval.model_copy(update={"reference_verification": block}),
            "deadlines": short_deadlines(job_seconds=30, verification_seconds=1),
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "completes"), [("on", True), ("off", False)])
async def test_the_verification_stage_wall_holds_the_second_look_while_it_is_on(
    tmp_path: Path, mode: str, completes: bool
) -> None:
    """Refrv F1: the second look runs inside the verification stage, so the stage wall is the
    verification deadline plus the second look's timeout; a first look that outlasts the plain
    deadline is not cancelled with its verdicts while the second look is on, and still is when
    it is off (a stage overrun stays unverifiable, never a pass)."""

    settings = _with_second_look(pipeline_settings(), mode, 3)
    stages = ScriptedStages(settings)

    async def slow_accept(_context: Any) -> None:
        await asyncio.sleep(1.6)  # beyond verification_seconds (1), inside 1 + 3

    stages.on_accept = slow_accept
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await finished(service)
    assert (job.state is State.COMPLETED) is completes
    await service.aclose()


def time_travel(
    stages: ScriptedStages,
    *,
    at: str,
    seconds: float | None = None,
    leave: float | None = None,
) -> Callable[[], float]:
    """A job clock that jumps forward when the stage hook ``at`` first runs.

    The orchestrator reads the job deadline from this clock when a stage starts, so a jump
    just before a stage leaves that stage less job time than its own seconds: the job
    deadline, not the stage budget, ends it (F1). ``at`` is ``limits`` (before planning,
    jumping ``seconds``) or ``on_prepare`` (before generation, jumping to exactly ``leave``
    job seconds before the deadline). ``leave`` reads the deadline from the stage context,
    so the planning, retrieval and import time a loaded runner spends before the hook can
    never eat the window the generation stage needs (a fixed jump could leave none).
    """

    offset = [0.0]

    def jump(amount: float) -> None:
        if not offset[0]:
            offset[0] = amount

    if at == "limits":
        assert seconds is not None and leave is None
        original = stages.limits

        def limits(generator_id: str) -> Any:
            jump(seconds)
            return original(generator_id)

        stages.limits = limits  # type: ignore[method-assign]
    else:
        assert at == "on_prepare" and leave is not None and seconds is None
        stages.on_prepare = lambda context: jump(
            max(context.deadline_monotonic - time.monotonic() - leave, 1e-9)
        )
    return lambda: time.monotonic() + offset[0]


@pytest.mark.asyncio
async def test_dl03_the_job_deadline_mid_generation_keeps_candidates_and_never_passes(
    tmp_path: Path,
) -> None:
    """R-205: with candidates the job is ``completed_unverified``, not ``timed_out``."""

    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)
    calls = 0

    async def slow_second(_context: Any, _call: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            await asyncio.sleep(10)

    stages.on_generate = slow_second
    clock = time_travel(stages, at="on_prepare", leave=0.7)
    service, _, _ = make_service(tmp_path, stages, settings=settings, monotonic=clock)
    job = await finished(service, n=4)
    assert job.state is State.COMPLETED_UNVERIFIED and job.reason_code == "deadline_exceeded"
    assert {"deadline_exceeded", "n_incomplete"} <= set(job.record["caps"])
    assert job.record["generation"]["produced"] == 2
    assert job.record["result"]["passed"] is False and "accept" not in stages.names()
    await service.aclose()


@pytest.mark.asyncio
async def test_dl01_the_job_deadline_in_a_slow_first_call_times_out_with_no_candidate(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)

    async def slow(_context: Any, _call: Any) -> None:
        await asyncio.sleep(10)

    stages.on_generate = slow
    clock = time_travel(stages, at="on_prepare", leave=0.7)
    service, _, _ = make_service(tmp_path, stages, settings=settings, monotonic=clock)
    started = time.monotonic()
    job = await finished(service, n=1)
    assert time.monotonic() - started < 5
    assert job.state is State.TIMED_OUT and job.reason_code == "deadline_exceeded"
    assert stages.released == [job.job_id]
    await service.aclose()


@pytest.mark.asyncio
async def test_the_job_deadline_in_planning_times_the_job_out_without_a_pass(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)

    async def slow(_context: Any) -> None:
        await asyncio.sleep(10)

    stages.on_plan = slow
    clock = time_travel(stages, at="limits", seconds=4.5)
    service, _, _ = make_service(tmp_path, stages, settings=settings, monotonic=clock)
    job = await finished(service)
    assert job.state is State.TIMED_OUT and job.reason_code == "deadline_exceeded"
    assert "generate_call" not in stages.names()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_planning_overrun_is_a_failure_of_that_stage_not_the_job_deadline(
    tmp_path: Path,
) -> None:
    """F1: the stage's own seconds ran out; 4 of the job's 5 seconds were still left."""

    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)

    async def slow(_context: Any) -> None:
        await asyncio.sleep(10)

    stages.on_plan = slow
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await finished(service)
    assert job.state is State.FAILED and job.reason_code == "planning_timeout"
    assert "deadline_exceeded" not in job.record["caps"]
    assert "generate_call" not in stages.names() and stages.released == [job.job_id]
    assert job.record["timeline"][0]["overrun"] is True
    await service.aclose()


@pytest.mark.asyncio
async def test_dl04_dl08_the_boundary_instant_is_expired_and_wall_clock_cannot_extend_it(
    tmp_path: Path,
) -> None:
    running: dict[str, Any] = {}
    window = pipeline_settings().deadlines.job_seconds

    def monotonic() -> float:
        # The claim, which sets the job deadline, comes before the job has a run.
        return float(window) if running else 0.0

    wall = iter([NOW + timedelta(seconds=-index) for index in range(1000)])
    service, stages, _ = make_service(
        tmp_path, monotonic=monotonic, clock=lambda: next(wall), sleep=no_sleep
    )
    running = service._runs
    job = await finished(service)
    assert job.state is State.TIMED_OUT and stages.names() == ["release"]
    await service.aclose()


# --- cancel, shutdown and cleanup (DL-09 .. DL-12, CL-06, CL-12) --------------------------


@pytest.mark.asyncio
async def test_dl09_cancel_during_retrieval_is_cancelled_not_unavailable(tmp_path: Path) -> None:
    settings, stages, _service = retrieval_setup()
    started = threading.Event()

    class CancelAware:
        principal_id = "generation_retrieval"

        def retrieve(self, _request: Any, *, now: Any, cancelled: Callable[[], bool]) -> Any:
            started.set()
            while not cancelled():
                time.sleep(0.01)
            raise AutoReferenceClientError("cancelled")

    stages.retrieval_client_factory = CancelAware
    service, _, _ = dated(tmp_path, settings, stages)
    job = await submit(service)
    await until(started.is_set)
    cancelled = await service.cancel(ACTOR, job.job_id)
    assert cancelled.state is State.CANCELLED
    assert "prepare_prompt" not in stages.names() and "generate_call" not in stages.names()
    assert stages.released == [job.job_id]
    await service.aclose()


@pytest.mark.parametrize("exit_kind", ["success", "error", "timeout", "stage_overrun", "cancel"])
@pytest.mark.asyncio
async def test_cl06_every_exit_releases_what_the_job_holds(tmp_path: Path, exit_kind: str) -> None:
    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)
    gate = asyncio.Event()

    async def behave(_context: Any, _call: Any) -> None:
        if exit_kind == "error":
            raise RuntimeError("unmapped")
        if exit_kind in {"timeout", "stage_overrun"}:
            await asyncio.sleep(10)
        if exit_kind == "cancel":
            gate.set()
            await asyncio.sleep(10)

    stages.on_generate = behave
    kwargs: dict[str, Any] = {}
    if exit_kind == "timeout":
        kwargs["monotonic"] = time_travel(stages, at="on_prepare", leave=0.7)
    service, _, _ = make_service(tmp_path, stages, settings=settings, **kwargs)
    job = await submit(service, n=1)
    if exit_kind == "cancel":
        await gate.wait()
        await service.cancel(ACTOR, job.job_id)
    await service.wait_idle()
    final = await service.get(ACTOR, job.job_id)
    assert final.terminal and stages.released == [job.job_id]
    expected = {
        "success": State.COMPLETED,
        "error": State.FAILED,
        "timeout": State.TIMED_OUT,
        "stage_overrun": State.FAILED,
        "cancel": State.CANCELLED,
    }[exit_kind]
    assert final.state is expected
    if exit_kind == "error":
        assert final.reason_code == "internal_error"
    if exit_kind == "stage_overrun":
        assert final.reason_code == "generation_timeout"
    await service.aclose()


@pytest.mark.asyncio
async def test_dl11_dl12_cancel_rules_and_foreign_jobs(tmp_path: Path) -> None:
    from image_correction.generation_pipeline import GenerationPipelineError

    service, _stages, _ = make_service(tmp_path)
    job = await finished(service)
    for call in (
        service.cancel("someone-else", job.job_id),
        service.get("someone-else", job.job_id),
        service.get(ACTOR, "gen-000000000000000000000000"),
    ):
        with pytest.raises(GenerationPipelineError) as raised:
            await call
        assert raised.value.status == 404 and raised.value.code == "generation_job_not_found"
    with pytest.raises(GenerationPipelineError) as late:
        await service.cancel(ACTOR, job.job_id)
    assert (late.value.status, late.value.code) == (409, "job_already_terminal")
    assert (await service.get(ACTOR, job.job_id)).state is State.COMPLETED
    await service.aclose()


@pytest.mark.asyncio
async def test_cl12_shutdown_cancels_running_jobs_and_closes_the_stages(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    gate = asyncio.Event()

    async def hang(_context: Any, _call: Any) -> None:
        gate.set()
        await asyncio.sleep(30)

    stages.on_generate = hang
    job = await submit(service, n=1)
    await gate.wait()
    await service.aclose()
    final = await service.get(ACTOR, job.job_id)
    assert final.state is State.FAILED and final.reason_code == "interrupted"
    assert stages.closed and stages.released == [job.job_id]


# --- concurrency (CL-01, CL-02, CL-04) -----------------------------------------------------


def _intervals(stages: ScriptedStages, names: tuple[str, ...]) -> list[tuple[float, float]]:
    return [(item[2], item[2]) for item in stages.events if item[0] in names]


@pytest.mark.parametrize(("heavy", "expect_overlap"), [(1, False), (2, True)])
@pytest.mark.asyncio
async def test_cl01_cl02_jobs_overlap_but_model_stages_respect_the_heavy_limit(
    tmp_path: Path, heavy: int, expect_overlap: bool
) -> None:
    """Measured, not claimed: with one heavy slot no two model stages run at once; with two
    they do. Both jobs are admitted before either finishes (the CPU side overlaps)."""

    base = pipeline_settings()
    settings = base.model_copy(
        update={
            "admission": base.admission.model_copy(update={"max_concurrent_heavy_stages": heavy})
        }
    )
    stages = ScriptedStages(settings)
    inside = {"now": 0, "peak": 0}

    async def busy(*_args: Any) -> None:
        inside["now"] += 1
        inside["peak"] = max(inside["peak"], inside["now"])
        await asyncio.sleep(0.15)
        inside["now"] -= 1

    stages.on_plan = busy
    stages.on_prepare = busy
    stages.on_generate = busy
    stages.on_accept = busy
    service, _, store = make_service(tmp_path, stages, settings=settings)
    first = await submit(service, key="k1", n=1)
    second = await submit(service, key="k2", n=1)
    await until(lambda: store.count_open() == 2)  # both run before either finished
    await service.wait_idle()
    assert (await service.get(ACTOR, first.job_id)).state is State.COMPLETED
    assert (await service.get(ACTOR, second.job_id)).state is State.COMPLETED
    assert (inside["peak"] > 1) is expect_overlap and inside["peak"] <= heavy
    await service.aclose()


@pytest.mark.asyncio
async def test_cl04_retrieval_runs_off_the_event_loop(tmp_path: Path) -> None:
    settings, stages, _ = retrieval_setup()
    stages.on_retrieve = lambda _context: time.sleep(0.4)
    service, _, _ = dated(tmp_path, settings, stages)
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    task = asyncio.create_task(ticker())
    await finished(service, n=1)
    task.cancel()
    assert ticks >= 10  # the loop kept running while the blocking client call slept
    await service.aclose()


# --- manual selection (ID-08, ID-09, ID-10, DL-14, PM-3) ----------------------------------


def manual_settings(**acceptance: Any) -> Any:
    base = pipeline_settings()
    return base.model_copy(
        update={
            "acceptance": base.acceptance.model_copy(update={"selection": "manual", **acceptance})
        }
    )


def first_candidate_misses(transport_calls: list[str]) -> ScriptedTransport:
    from tests.unit.generation_acceptance_doubles import MISSING, observation_reply

    def per_call(call: Any) -> str:
        transport_calls.append(call.request_id)
        return observation_reply(call, {"r0": MISSING} if call.request_id.endswith("-c0") else None)

    return ScriptedTransport(per_call=per_call)


@pytest.mark.asyncio
async def test_id09_a_manual_choice_never_upgrades_a_verdict(tmp_path: Path) -> None:
    from image_correction.generation_pipeline import GenerationPipelineError

    settings = manual_settings()
    stages = ScriptedStages(settings, transport=first_candidate_misses([]))
    release = asyncio.Event()

    async def wait(_seconds: float) -> None:
        await release.wait()

    service, _, _ = make_service(tmp_path, stages, settings=settings, sleep=wait)
    job = await submit(service, n=2)
    await service.wait_idle()
    waiting = await service.get(ACTOR, job.job_id)
    assert waiting.state is State.AWAITING_SELECTION
    assert [item["candidate_index"] for item in waiting.record["ranking"]] == [1, 0]
    # Strict validation first (ID-08): none of these resolves the job.
    for bad, status in ((True, 400), ("1", 400), (99, 400), (-1, 400)):
        with pytest.raises(GenerationPipelineError) as raised:
            await service.select(ACTOR, job.job_id, bad)
        assert raised.value.status == status
    with pytest.raises(GenerationPipelineError):
        await service.select("someone-else", job.job_id, 1)
    chosen = await service.select(ACTOR, job.job_id, 0)
    assert chosen.state is State.NOT_COMPLETED
    assert chosen.record["result"]["selection_status"] == "manual"
    assert chosen.record["result"]["passed"] is False
    release.set()
    with pytest.raises(GenerationPipelineError) as late:
        await service.select(ACTOR, job.job_id, 1)
    assert late.value.status == 409
    await service.aclose()


@pytest.mark.asyncio
async def test_a_manual_choice_of_the_passing_candidate_completes(tmp_path: Path) -> None:
    settings = manual_settings()
    stages = ScriptedStages(settings, transport=first_candidate_misses([]))

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    service, _, _ = make_service(tmp_path, stages, settings=settings, sleep=never)
    job = await submit(service, n=2)
    await service.wait_idle()
    chosen = await service.select(ACTOR, job.job_id, 1)
    assert chosen.state is State.COMPLETED and chosen.record["pass_proof"]
    data, media = await service.candidate_bytes(ACTOR, job.job_id, 1)
    assert media == "image/png" and data.startswith(b"\x89PNG")
    await service.aclose()


@pytest.mark.asyncio
async def test_dl14_the_selection_deadline_takes_the_top_candidate_as_deadline_default(
    tmp_path: Path,
) -> None:
    settings = manual_settings()
    stages = ScriptedStages(settings, transport=first_candidate_misses([]))
    release = asyncio.Event()

    async def wait(_seconds: float) -> None:
        await release.wait()

    service, _, _ = make_service(tmp_path, stages, settings=settings, sleep=wait)
    job = await submit(service, n=2)
    await service.wait_idle()
    assert (await service.get(ACTOR, job.job_id)).state is State.AWAITING_SELECTION
    release.set()
    await until(lambda: service._pending == {})
    await asyncio.sleep(0.2)
    final = await service.get(ACTOR, job.job_id)
    assert final.state is State.COMPLETED
    assert final.record["result"]["selection_status"] == "deadline_default"
    assert final.record["result"]["selected_candidate"] == 1
    await service.aclose()


@pytest.mark.asyncio
async def test_dl11_cancel_in_awaiting_selection_and_id10_select_in_automatic_mode(
    tmp_path: Path,
) -> None:
    from image_correction.generation_pipeline import GenerationPipelineError

    settings = manual_settings()
    stages = ScriptedStages(settings)

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    service, _, _ = make_service(tmp_path, stages, settings=settings, sleep=never)
    job = await submit(service, n=1)
    await service.wait_idle()
    cancelled = await service.cancel(ACTOR, job.job_id)
    assert cancelled.state is State.CANCELLED
    with pytest.raises(GenerationPipelineError) as raised:
        await service.select(ACTOR, job.job_id, 0)
    assert raised.value.status == 409
    await service.aclose()

    automatic, _, _ = make_service(tmp_path / "auto")
    done = await finished(automatic)
    with pytest.raises(GenerationPipelineError) as refused:
        await automatic.select(ACTOR, done.job_id, 0)
    assert (refused.value.status, refused.value.code) == (409, "manual_selection_not_enabled")
    await automatic.aclose()


class _SizeRefusingClient:
    """Labelled double: a knowledge client whose retrieval fails with a given client error."""

    principal_id = "generation_retrieval"

    def __init__(self, error: AutoReferenceClientError) -> None:
        self._error = error

    def retrieve(self, *_args: Any, **_kwargs: Any) -> Any:
        raise self._error


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (
            AutoReferenceClientError(
                "bundle_exceeds_client_bound", status=422, measured_bytes=3_000, bound_bytes=1_000
            ),
            {"bound_bytes": 1_000, "measured_bytes": 3_000},
        ),
        (AutoReferenceClientError("response_too_large", bound_bytes=1_000), {"bound_bytes": 1_000}),
        (AutoReferenceClientError("index_not_active", status=409), None),
    ],
    ids=["typed_refusal", "legacy_peer", "other_failure"],
)
@pytest.mark.asyncio
async def test_decision_740_job_record_carries_the_size_numbers_of_a_failed_retrieval(
    tmp_path: Path, error: AutoReferenceClientError, detail: dict[str, int] | None
) -> None:
    settings = pipeline_settings(retrieval=retrieval_settings())
    stages = ScriptedStages(settings, retrieval_client_factory=lambda: _SizeRefusingClient(error))
    stages.plan_text = PAIR
    stages.enhanced_tags = None
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    retrieval = job.record["retrieval"]
    assert retrieval["failure"] == error.code
    if detail is None:
        assert "failure_detail" not in retrieval
    else:
        assert retrieval["failure_detail"] == detail
    assert "retrieval_unavailable" in job.record["caps"]
    await service.aclose()

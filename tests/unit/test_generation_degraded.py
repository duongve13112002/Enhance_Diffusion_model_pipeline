"""R3-ALWAYS-IMAGE B2: generation degraded paths (decisions 375, 376, 378, 382, 384; R-261).

Labelled doubles only (scripted stages, a scripted verifier transport, a real Claude escalation
over a spy client): nothing here is live inference. Fail-closed invariants under test: a service
that is down costs the job a stage, never the image; an image delivered without a verified pass
is labelled ``unverified`` and never ``passed``; a failed job delivers a candidate only when the
store still holds it intact; a cancelled job and a job with no candidate stay imageless; a spent
cloud budget makes no cloud call at all.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import generation_acceptance as acceptance_module
from image_correction import generation_pipeline as pipeline_module
from image_correction.deliverable_label import (
    HEADER_REASON_CODES,
    HEADER_SHA256,
    HEADER_STATUS,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    MAX_REASON_CODES,
    failed_generation_record,
    generation_label_for,
)
from image_correction.generation_acceptance import GenerationCountGate
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_jobs_api import ROUTE_PREFIX
from image_correction.generation_pipeline import (
    CAP_ENHANCEMENT_TIMEOUT,
    CAP_ENHANCEMENT_UNAVAILABLE,
    PLANNER_UNAVAILABLE,
    GenerationPipelineError,
    PromptOutcome,
    StageFailureError,
    _Decision,
)
from image_correction.generation_planning import is_trusted_generation_ledger, planner_evidence
from image_correction.image_generation import GenerationError
from image_correction.language_fields import CountReading
from image_correction.prompt_enhancement import (
    _LOCAL_MODEL_FAILURE_REASONS,
    ENHANCEMENT_OVERRUN_REASONS,
    ENHANCEMENT_SKIPPED_REASONS,
    REWRITE_STAGE,
    EnhancementResult,
)
from image_correction.qwen_client import QwenClientError
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.visual_verifier import VisualVerifierError
from tests.support.field_readings import fielded_ledger
from tests.unit.auto_reference_doubles import NOW
from tests.unit.claude_fixtures import message
from tests.unit.generation_acceptance_doubles import (
    PROMPT_TAGS,
    UNCLEAR,
    ScriptedTransport,
    count_ledger,
    png_bytes,
)
from tests.unit.generation_pipeline_doubles import ScriptedStages, build_store, make_service
from tests.unit.test_claude_escalation import (
    LocalEnhancerDouble,
    controller_for,
    enhance,
    escalation_settings,
    reserve,
    settle,
)
from tests.unit.test_generation_count_reseed import SHORT as RESEED_SHORT
from tests.unit.test_generation_count_reseed import _accepted as reseed_accepted
from tests.unit.test_generation_count_reseed import (
    count_miss_or_doubt,
    reseed_settings,
)
from tests.unit.test_generation_count_reseed import run as reseed_run
from tests.unit.test_generation_deliverable import never, tamper
from tests.unit.test_generation_jobs import DIGEST, OTHER, create
from tests.unit.test_generation_jobs_api import build_app, client_for
from tests.unit.test_generation_pipeline_attempt2 import restarted, waiting_job
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    finished,
    first_candidate_misses,
    manual_settings,
    no_sleep,
    retrieval_setup,
    submit,
    until,
)
from tests.unit.test_generation_pipeline_runtime import (
    PROMPT_TAGS as RUNTIME_PROMPT,
)
from tests.unit.test_generation_pipeline_runtime import (
    FakeEnhancer,
    context,
    stages,
    tags_plan,
)
from tests.unit.test_generation_verification_escalation import escalation_for
from tests.unit.test_haiku_escalation import plan as plan_with
from tests.unit.test_haiku_escalation import repair_controller
from tests.unit.test_requirement_planner import valid_payload

State = GenerationJobState
ACTOR_HEADER = {"x-test-actor": ACTOR}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def serve(service: Any, job_id: str) -> httpx.Response:
    """The deliverable route of the real app over ``service`` (the actor owns the job)."""

    async with client_for(build_app(service)) as client:
        return await client.get(f"{ROUTE_PREFIX}/{job_id}/deliverable", headers=ACTOR_HEADER)


async def assert_unverified_image(
    service: Any, job: Any, *reasons: str, has_result: bool = True
) -> dict[str, Any]:
    """The receipt and the route agree: one ``unverified`` image whose digest is the served one,
    no pass proof and no unmet list. ``has_result=False`` is for a job a crash ended before any
    result was recorded (the store writes only the receipt then)."""

    declared = job.record["deliverable"]
    assert declared["label"] == LABEL_UNVERIFIED and declared["kind"] == "generation"
    assert declared["state"] == job.state.value and declared["unmet_requirement_ids"] == []
    for reason in reasons:
        assert reason in declared["reason_codes"], declared
    assert "pass_proof" not in job.record
    if has_result:
        assert job.record["result"]["passed"] is False
        assert job.record["result"]["label"] == LABEL_UNVERIFIED
    else:
        assert "result" not in job.record
    response = await serve(service, job.job_id)
    assert response.status_code == 200, response.text
    assert sha(response.content) == declared["sha256"] == response.headers[HEADER_SHA256]
    assert response.headers[HEADER_STATUS] == LABEL_UNVERIFIED
    assert response.headers[HEADER_REASON_CODES].split(",") == declared["reason_codes"]
    image = await service.deliverable_image(ACTOR, job.job_id)
    assert image.sha256 == declared["sha256"] and not image.label.is_pass
    return dict(declared)


# The exact 409 code of an imageless terminal, per state: a failed job names its missing
# deliverable, a cancelled or timed-out one has no result at all.
IMAGELESS_CODE = {
    State.FAILED: "job_has_no_deliverable",
    State.CANCELLED: "job_has_no_result",
    State.TIMED_OUT: "job_has_no_result",
}


async def assert_imageless(service: Any, job: Any) -> None:
    assert not job.record.get("deliverable") and "pass_proof" not in job.record
    response = await serve(service, job.job_id)
    assert response.status_code == 409 and HEADER_STATUS not in response.headers
    assert response.json() == {"error": IMAGELESS_CODE[job.state]}


# --- E13: the generator is down -> a terminal failure with a named reason, no image ----------


@pytest.mark.asyncio
async def test_e13_a_generator_that_is_down_ends_failed_and_names_it(tmp_path: Path) -> None:
    service, scripted, _ = make_service(tmp_path, sleep=no_sleep)

    def down(_context: Any, _call: Any) -> None:
        raise GenerationError("generation_transport_failed", 502)

    scripted.on_generate = down
    job = await finished(service, n=2)
    assert job.state is State.FAILED and job.reason_code == "generator_failed"
    assert job.record["failure"] == "generator_failed"
    assert job.record["generator_errors"] == ["generation_transport_failed"]
    assert "accept" not in scripted.names()  # nothing to verify, nothing delivered
    response = await serve(service, job.job_id)
    assert (response.status_code, response.json()) == (409, {"error": "job_has_no_deliverable"})
    assert HEADER_STATUS not in response.headers
    assert "pass_proof" not in job.record and not job.record.get("deliverable")
    await service.aclose()


# --- E3: a service that is down costs the stage, not the image ------------------------------


@pytest.mark.asyncio
async def test_e3_planner_down_generates_from_the_plain_prompt_and_delivers_unverified(
    tmp_path: Path,
) -> None:
    service, scripted, _ = make_service(tmp_path, sleep=no_sleep)

    def down(_context: Any) -> None:
        raise StageFailureError(PLANNER_UNAVAILABLE)

    scripted.on_plan = down
    job = await finished(service, n=2)
    assert job.state is State.COMPLETED_UNVERIFIED and job.reason_code == PLANNER_UNAVAILABLE
    declared = await assert_unverified_image(service, job, PLANNER_UNAVAILABLE)
    assert declared["candidate_index"] == 0 and declared["state"] == "completed_unverified"
    # The plain prompt, no reference and no verification: there is no ledger to verify with.
    _call, prompt, references = scripted.calls["generate_args"][0]
    assert prompt == PROMPT_TAGS and references == ()
    names = scripted.names()
    assert not {"accept", "retrieve", "prepare_prompt"} & set(names)
    assert PLANNER_UNAVAILABLE in job.record["caps"]
    assert job.record["retrieval"] == {"status": "skipped", "reason": PLANNER_UNAVAILABLE}
    await service.aclose()


@pytest.mark.asyncio
async def test_e3_planner_down_and_generator_down_still_ends_without_an_image(
    tmp_path: Path,
) -> None:
    service, scripted, _ = make_service(tmp_path, sleep=no_sleep)

    def planner(_context: Any) -> None:
        raise StageFailureError(PLANNER_UNAVAILABLE)

    def generator(_context: Any, _call: Any) -> None:
        raise GenerationError("generation_transport_failed", 502)

    scripted.on_plan, scripted.on_generate = planner, generator
    job = await finished(service)
    assert job.state is State.FAILED and job.reason_code == "generator_failed"
    await assert_imageless(service, job)
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code", ["planner_busy", "planner_request_invalid", "ledger_binding_mismatch"]
)
async def test_e3_only_an_unavailable_planner_degrades_other_planning_failures_stay_failed(
    tmp_path: Path, code: str
) -> None:
    """Fail closed: a busy, invalid or mis-bound planner reply is not 'the planner is down'."""

    service, scripted, _ = make_service(tmp_path, sleep=no_sleep)

    def refused(_context: Any) -> None:
        raise StageFailureError(code)

    scripted.on_plan = refused
    job = await finished(service)
    assert job.state is State.FAILED and job.reason_code == code
    assert "generate_call" not in scripted.names()
    await assert_imageless(service, job)
    await service.aclose()


@pytest.mark.asyncio
async def test_e3_a_planner_down_job_that_is_cancelled_stays_imageless(tmp_path: Path) -> None:
    service, scripted, _ = make_service(tmp_path, sleep=no_sleep)
    gate = asyncio.Event()

    async def blocked_generate(_context: Any, _call: Any) -> None:
        await gate.wait()

    def down(_context: Any) -> None:
        raise StageFailureError(PLANNER_UNAVAILABLE)

    scripted.on_plan, scripted.on_generate = down, blocked_generate
    job = await submit(service)
    await until(lambda: "generate_call" in scripted.names())
    await service.cancel(ACTOR, job.job_id)
    await service.wait_idle()
    ended = await service.get(ACTOR, job.job_id)
    assert ended.state is State.CANCELLED
    await assert_imageless(service, ended)
    await service.aclose()


@pytest.mark.asyncio
async def test_e3_enhancement_capped_unavailable_delivers_the_plain_image_unverified(
    tmp_path: Path,
) -> None:
    """The pipeline side: a job capped ``enhancement_unavailable`` is never a pass."""

    service, scripted, _ = make_service(tmp_path, sleep=no_sleep)
    scripted.prompt_override = PromptOutcome(
        generator_prompt=PROMPT_TAGS,
        enhanced_prompt=None,
        send_references=False,
        cap_reasons=(CAP_ENHANCEMENT_UNAVAILABLE,),
        enhancer_saw=(),
        lineage={"double": True, "reason": "enhancer_failed"},
    )
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    await assert_unverified_image(service, job, CAP_ENHANCEMENT_UNAVAILABLE)
    _call, prompt, _refs = scripted.calls["generate_args"][0]
    assert prompt == PROMPT_TAGS and CAP_ENHANCEMENT_UNAVAILABLE in job.record["caps"]
    await service.aclose()


# Every fallback reason the enhancer can end with and this suite knows by name: the local model's
# own vocabulary (the 30 B2-review reasons such as ``refused_truncated_response`` and
# ``invalid_output`` among them), the infrastructure and setup refusals, the pre-call refusals
# and the Claude escalation outcomes. The cap rule is fail closed, so a reason missing from this
# list is still capped (see the property test below).
SETUP_AND_PRECALL_REASONS = frozenset(
    {
        "enhancer_failed",
        "refused_overloaded",
        "refused_setup_required",
        "refused_model_mismatch",
        "refused_runtime_response_mismatch",
        "refused_evidence_write_failed",
        "refused_unknown",
        "enhancer_instance_unavailable",
        "enhancer_planner_not_configured",
        "enhancer_credential_context_refused",
        "enhancer_setup_unsupported",
        "planner_instance_identity_mismatch",
        "enhancer_cleanup_budget_insufficient",
        "original_ledger_unavailable",
        "generator_token_budget_unavailable",
        "generator_token_budget_identity_mismatch",
        "claude_budget_exhausted",
        "claude_usd_budget_exhausted",
        "claude_setup_refused",
        "claude_ledger_refused",
        "cancelled",
    }
)
KNOWN_FALLBACK_REASONS = (
    _LOCAL_MODEL_FAILURE_REASONS | ENHANCEMENT_OVERRUN_REASONS | SETUP_AND_PRECALL_REASONS
)


async def prepared(reason: object, enhanced: str | None = None) -> PromptOutcome:
    """``prepare_prompt`` over a labelled enhancer double that ends with ``reason``."""

    result = EnhancementResult(enhanced, {"reason": reason, "composed_prompt_fits": True})
    enhancer = FakeEnhancer(result=result)
    built, _, _ = stages(enhancer=enhancer)
    outcome = await built.prepare_prompt(context(), tags_plan(), (), {})
    assert enhancer.calls
    return outcome


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", sorted(KNOWN_FALLBACK_REASONS - ENHANCEMENT_OVERRUN_REASONS))
async def test_e3_the_runtime_caps_every_enhancer_fallback_that_is_not_an_overrun(
    reason: str,
) -> None:
    """B2 fix round 1 (F5), decision 130: the allowlist is the exemption, not the cap. An
    enhancer that failed (``enhancer_failed``), was refused (``refused_truncated_response``),
    or answered something the checks rejected (``invalid_output``) falls back to the plain
    prompt and caps the job, so it can never end as a plain completion."""

    outcome = await prepared(reason)
    assert outcome.enhanced_prompt is None and outcome.generator_prompt == RUNTIME_PROMPT
    assert CAP_ENHANCEMENT_UNAVAILABLE in outcome.cap_reasons
    assert CAP_ENHANCEMENT_TIMEOUT not in outcome.cap_reasons


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", sorted(ENHANCEMENT_OVERRUN_REASONS))
async def test_e3_an_overrun_keeps_its_own_cap_and_does_not_double_count(reason: str) -> None:
    outcome = await prepared(reason)
    assert CAP_ENHANCEMENT_TIMEOUT in outcome.cap_reasons
    assert CAP_ENHANCEMENT_UNAVAILABLE not in outcome.cap_reasons


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", sorted(ENHANCEMENT_SKIPPED_REASONS))
async def test_e3_a_deliberate_skip_adds_no_cap(reason: str) -> None:
    """Nothing failed: the profile or the caller chose no enhancement, so no enhancer ran."""

    outcome = await prepared(reason)
    assert outcome.enhanced_prompt is None
    assert not {CAP_ENHANCEMENT_UNAVAILABLE, CAP_ENHANCEMENT_TIMEOUT} & set(outcome.cap_reasons)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["caller_supplied_trusted", "ledger_equivalence_verified"])
async def test_e3_an_accepted_enhancement_adds_no_cap(reason: str) -> None:
    outcome = await prepared(reason, "a better horse")
    assert outcome.enhanced_prompt == "a better horse"
    assert not {CAP_ENHANCEMENT_UNAVAILABLE, CAP_ENHANCEMENT_TIMEOUT} & set(outcome.cap_reasons)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", [None, "", 7, ["disabled"], {"disabled"}])
async def test_e3_a_fallback_with_no_readable_reason_is_capped(reason: object) -> None:
    """Fail closed: a missing, empty or malformed reason is not an exemption (and an unhashable
    one cannot crash the stage)."""

    outcome = await prepared(reason)
    assert CAP_ENHANCEMENT_UNAVAILABLE in outcome.cap_reasons


@settings(max_examples=40, deadline=None)
@given(
    reason=st.one_of(
        st.text(max_size=40),
        st.sampled_from(sorted(KNOWN_FALLBACK_REASONS | ENHANCEMENT_SKIPPED_REASONS)),
    )
)
def test_e3_property_only_the_skipped_reasons_and_an_overrun_escape_the_unavailable_cap(
    reason: str,
) -> None:
    """Invariant over any reason the enhancer may ever emit: a fallback is capped unless it is
    one of the explicit skips; an overrun is capped with its own cap."""

    outcome = asyncio.run(prepared(reason))
    caps = set(outcome.cap_reasons)
    if reason in ENHANCEMENT_SKIPPED_REASONS:
        assert not {CAP_ENHANCEMENT_UNAVAILABLE, CAP_ENHANCEMENT_TIMEOUT} & caps
    elif reason in ENHANCEMENT_OVERRUN_REASONS:
        assert CAP_ENHANCEMENT_TIMEOUT in caps and CAP_ENHANCEMENT_UNAVAILABLE not in caps
    else:
        assert CAP_ENHANCEMENT_UNAVAILABLE in caps and CAP_ENHANCEMENT_TIMEOUT not in caps


def test_e3_the_exemption_set_is_closed_and_disjoint_from_the_overrun_set() -> None:
    """The only exemptions are two deliberate skips; nothing that failed is among them."""

    assert set(ENHANCEMENT_SKIPPED_REASONS) == {"disabled", "no_enhanced_prompt_supplied"}
    assert ENHANCEMENT_SKIPPED_REASONS.isdisjoint(KNOWN_FALLBACK_REASONS)
    assert len(_LOCAL_MODEL_FAILURE_REASONS - ENHANCEMENT_OVERRUN_REASONS) >= 30


@pytest.mark.asyncio
async def test_e3_knowledge_down_generates_text_only_and_delivers_unverified(
    tmp_path: Path,
) -> None:
    settings, scripted, _knowledge = retrieval_setup()

    def down(_context: Any) -> None:
        raise ConnectionError("knowledge service down")

    scripted.on_retrieve = down
    service, _, _ = make_service(
        tmp_path, scripted, settings=settings, clock=lambda: NOW, sleep=no_sleep
    )
    job = await finished(service)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert job.record["retrieval"]["status"] == "unavailable"
    await assert_unverified_image(service, job, "retrieval_unavailable")
    _call, _prompt, references = scripted.calls["generate_args"][0]
    assert references == ()
    await service.aclose()


# --- E4: a spent cloud budget makes no cloud call -------------------------------------------


def spent_escalation(root: Path) -> tuple[Any, Any]:
    """A real Claude verification escalation whose day share other jobs already spent."""

    escalation, store, claude = escalation_for(root, max_calls_per_job=1, max_calls_per_day=2)
    for number in range(2):
        settle(
            store,
            reserve(store, f"other-call-{number}", f"other-job-{number}", "verification"),
            "succeeded",
        )
    return escalation, claude


@pytest.mark.asyncio
@pytest.mark.parametrize("count_route", [None, "claude"])
async def test_e4_a_spent_budget_makes_no_cloud_call_and_delivers_unverified(
    tmp_path: Path, count_route: str | None
) -> None:
    """Generation reads no count through Claude, so the ``claude`` count gate only names the
    route that must attest: with the budget spent it stays unattested. Either way the spy sees
    no call and the image is delivered ``unverified``."""

    escalation, claude = spent_escalation(tmp_path / "claude")
    service, scripted, _ = make_service(tmp_path / "jobs", sleep=no_sleep)
    scripted.transport = ScriptedTransport(answers={"r0": UNCLEAR})
    scripted.escalation_factory = lambda: escalation
    if count_route is not None:
        scripted.count_gate = GenerationCountGate(
            enforcement="qualified_route", route=count_route, attesting_providers=("local",)
        )
    job = await finished(service, allow_cloud=True)
    assert job.state is State.NEEDS_REVIEW, job.record
    # The REAL ledger refuses the reservation before any dispatch (B2 fix round 1, F4): the
    # verifier wraps the refusal as ``visual_verifier_unavailable``, and the acceptance step
    # reads the closed budget code under it, so the recorded reason is the precise one.
    precise = "claude_escalation_failed_budget_exhausted"
    declared = await assert_unverified_image(service, job, precise)
    assert "claude_escalation_failed_visual_verifier_unavailable" not in declared["reason_codes"]
    assert claude.calls == []  # the cloud transport spy: the budget refused before dispatch
    assert len(scripted.calls["accept"]) == 1  # the local work went on, once
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (
            PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
            "claude_escalation_failed_budget_exhausted",
        ),
        (
            PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
            "claude_escalation_failed_usd_budget_exhausted",
        ),
    ],
)
async def test_e4_a_budget_refusal_names_its_closed_reason_and_the_cloud_is_not_called(
    tmp_path: Path, code: PlannerEscalationFailureCode, reason: str
) -> None:
    """A call-cap or USD refusal of the escalation controller: the exact closed reason, label
    ``unverified``, and the spy transport sees nothing."""

    escalation, claude = spent_escalation(tmp_path / "claude")

    async def refused(*_args: Any, **_kwargs: Any) -> Any:
        raise PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED, escalation_failure_code=code)

    escalation.verify = refused
    service, scripted, _ = make_service(tmp_path / "jobs", sleep=no_sleep)
    scripted.transport = ScriptedTransport(answers={"r0": UNCLEAR})
    scripted.escalation_factory = lambda: escalation
    job = await finished(service, allow_cloud=True)
    assert job.state is State.NEEDS_REVIEW, job.record
    declared = await assert_unverified_image(service, job, reason)
    assert declared["label"] != LABEL_PASSED and claude.calls == []
    await service.aclose()


@pytest.mark.asyncio
async def test_e4_without_cloud_permission_the_escalation_is_never_composed(
    tmp_path: Path,
) -> None:
    escalation, claude = spent_escalation(tmp_path / "claude")
    composed: list[int] = []
    service, scripted, _ = make_service(tmp_path / "jobs", sleep=no_sleep)
    scripted.transport = ScriptedTransport(answers={"r0": UNCLEAR})

    def factory() -> Any:
        composed.append(1)
        return escalation

    scripted.escalation_factory = factory
    job = await finished(service, allow_cloud=False)
    assert job.state is not State.COMPLETED
    await assert_unverified_image(service, job)
    assert composed == [] and claude.calls == []
    await service.aclose()


def test_e4_the_budget_code_under_the_verifier_wrapper_is_read_and_nothing_else() -> None:
    """The verifier wraps every transport error as ``visual_verifier_unavailable``; only a
    closed budget code (call cap or USD) in the cause chain gives a precise reason, and a
    cyclic or deep chain is bounded."""

    def wrapped(inner: BaseException) -> VisualVerifierError:
        wrapper = VisualVerifierError("visual_verifier_unavailable", "unavailable")
        wrapper.__cause__ = inner
        return wrapper

    for code in (
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
    ):
        refused = PlannerProviderError(
            PlannerAttemptOutcome.RATE_LIMITED, escalation_failure_code=code
        )
        assert acceptance_module._budget_refusal(wrapped(refused)) == code.value
    truncated = PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        escalation_failure_code=PlannerEscalationFailureCode.OUTPUT_TRUNCATED,
    )
    assert acceptance_module._budget_refusal(wrapped(truncated)) is None
    assert acceptance_module._budget_refusal(wrapped(RuntimeError("down"))) is None
    assert acceptance_module._budget_refusal(VisualVerifierError("x", "y")) is None
    loop = RuntimeError("loop")
    loop.__cause__ = loop
    assert acceptance_module._budget_refusal(wrapped(loop)) is None


@pytest.mark.asyncio
async def test_e4_the_planner_role_over_a_real_spent_budget_makes_no_cloud_call(
    tmp_path: Path,
) -> None:
    """The planner reads a Claude budget only as an escalation: with the day share spent by
    other jobs the REAL ledger refuses before dispatch, the transport spy sees nothing, and the
    ledger records the closed budget code. The local ledger then stands, untrusted."""

    controller, store, factory = repair_controller(
        tmp_path, message(valid_payload()), max_calls_per_day=2, max_calls_per_job=2
    )
    reserve(store, "other-1", job="other-job-1", role="planner")
    reserve(store, "other-2", job="other-job-2", role="planner")
    result, _qwen = await plan_with(controller)
    assert factory.client.calls == [] and not is_trusted_generation_ledger(result.ledger)
    last = result.ledger.planner_attempts[-1]
    assert last.escalation_failure_code is PlannerEscalationFailureCode.BUDGET_EXHAUSTED
    attribution = planner_evidence(result.ledger)["attribution"]
    assert attribution["untrusted_reason"] == "escalation_budget_exhausted"


@pytest.mark.asyncio
async def test_e4_the_enhancer_role_over_a_real_spent_budget_makes_no_cloud_call(
    tmp_path: Path,
) -> None:
    """The enhancer escalates only after a local model failure. With the day share spent the
    real ledger refuses before dispatch: zero transport calls, Claude's attempt names the
    closed budget code, and the runtime then caps the plain-prompt fallback."""

    controller, store, factory = controller_for(
        tmp_path,
        message(),
        configured=escalation_settings(max_calls_per_day=2, max_calls_per_job=2),
    )
    reserve(store, "other-1", job="other-job-1", role="prompt_enhancement")
    reserve(store, "other-2", job="other-job-2", role="prompt_enhancement")
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError("service_unavailable", "down")]})
    result = await enhance(controller, local)
    assert result.enhanced_prompt is None and factory.client.calls == []
    assert result.lineage["reason"] == "refused_service_unavailable"
    assert result.lineage["escalation"]["status"] == "failed"
    assert result.lineage["escalation"]["claude_attempt"]["reason"] == "claude_budget_exhausted"
    built, _, _ = stages(enhancer=FakeEnhancer(result=result))
    outcome = await built.prepare_prompt(context(), tags_plan(), (), {})
    assert outcome.enhanced_prompt is None and outcome.generator_prompt == RUNTIME_PROMPT
    assert CAP_ENHANCEMENT_UNAVAILABLE in outcome.cap_reasons


@pytest.mark.asyncio
async def test_e4_a_count_reseed_job_over_a_real_spent_budget_makes_no_cloud_call(
    tmp_path: Path,
) -> None:
    """The reseed rounds deny the escalation by construction (decision 295 F3) and the first
    check's one eligible call meets the REAL spent ledger: zero transport calls across all
    three acceptance rounds, the precise budget reason on the delivered image."""

    escalation, claude = spent_escalation(tmp_path / "claude")
    profile = reseed_settings({"max_rounds": 2, "deadline_share": 1.0}, deadlines=RESEED_SHORT)
    scripted = ScriptedStages(profile, transport=count_miss_or_doubt())
    scripted.escalation_factory = lambda: escalation
    prompt, ledger = count_ledger(readings=None, tags=("en",))
    count = next(item for item in ledger.requirements if item.kind.value == "count")
    ledger = fielded_ledger(
        ledger,
        ("en",),
        readings={count.id: CountReading("total", 2, None, "single", False, "horses")},
        max_quote_characters=64,
    )
    job, scripted = await reseed_run(
        tmp_path / "jobs",
        profile,
        scripted.transport,
        stages=scripted,
        allow_cloud=True,
        source=(prompt, ledger),
    )
    assert len(reseed_accepted(scripted)) == 3, (
        job.record.get("count_reseed"),
        job.record.get("ranking"),
    )  # the first check and both reseed rounds ran
    contexts = scripted.calls["accept"]
    assert [item.may_escalate for item in contexts] == [True, False, False]
    assert claude.calls == []
    assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
    assert job.state is not State.COMPLETED
    ranked = json.dumps(job.record["ranking"])
    assert "claude_escalation_failed_budget_exhausted" in ranked


# --- Q2: a failed job with a store-verified candidate delivers it, labelled unverified -------


async def failing_accept(tmp_path: Path, code: str | None = None) -> tuple[Any, Any, Any]:
    service, scripted, store = make_service(tmp_path, sleep=no_sleep)

    def broken(_context: Any) -> None:
        raise StageFailureError(code) if code else RuntimeError("verifier exploded")

    scripted.on_accept = broken
    job = await finished(service, n=2)
    return service, store, job


@pytest.mark.asyncio
async def test_q2_a_job_that_fails_after_generation_delivers_its_first_candidate(
    tmp_path: Path,
) -> None:
    service, _store, job = await failing_accept(tmp_path)
    assert job.state is State.FAILED and job.reason_code == "internal_error"
    declared = await assert_unverified_image(service, job, "internal_error")
    assert declared["state"] == "failed" and declared["candidate_index"] == 0
    assert declared["generation_candidate_sha256"] == declared["sha256"]
    assert declared["correction_result_sha256"] is None
    assert job.record["failure"] == "internal_error"
    await service.aclose()


@pytest.mark.asyncio
async def test_q2_the_failure_reason_is_the_stage_failure_code(tmp_path: Path) -> None:
    service, _store, job = await failing_accept(tmp_path, "verdict_binding_mismatch")
    assert job.reason_code == "verdict_binding_mismatch"
    await assert_unverified_image(service, job, "verdict_binding_mismatch")
    await service.aclose()


@pytest.mark.asyncio
async def test_q2_a_gate_failure_after_a_verdict_delivers_the_selected_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_conclude_job``'s own FAILED terminal (a binding the gate refused) with a verdict."""

    monkeypatch.setattr(
        pipeline_module,
        "_verdict_gate",
        lambda _facts: _Decision(State.FAILED, "verdict_cap_mismatch"),
    )
    service, _scripted, _ = make_service(tmp_path, sleep=no_sleep)
    job = await finished(service, n=2)
    assert job.state is State.FAILED and job.reason_code == "verdict_cap_mismatch"
    declared = await assert_unverified_image(service, job, "verdict_cap_mismatch")
    assert declared["unmet_requirement_ids"] == [] and declared["kind"] == "generation"
    await service.aclose()


@pytest.mark.asyncio
async def test_q2_a_gate_failure_over_changed_candidate_bytes_is_imageless(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate-failure terminal re-checks the stored bytes before it names a candidate."""

    monkeypatch.setattr(
        pipeline_module,
        "_verdict_gate",
        lambda _facts: _Decision(State.FAILED, "verdict_cap_mismatch"),
    )
    service, scripted, store = make_service(tmp_path, sleep=no_sleep)

    def change_bytes(context: Any) -> None:
        for artifact in store.artifacts(context.job_id, "candidate"):
            flip_first_byte(store._artifact_path(artifact))

    scripted.on_accept = change_bytes
    job = await finished(service, n=2)
    assert job.state is State.FAILED and job.reason_code == "verdict_cap_mismatch"
    await assert_imageless(service, job)
    await service.aclose()


@pytest.mark.asyncio
async def test_q2_a_cancelled_job_stays_imageless(tmp_path: Path) -> None:
    service, scripted, _ = make_service(tmp_path, sleep=no_sleep)
    gate = asyncio.Event()

    async def blocked_accept(_context: Any) -> None:
        await gate.wait()

    scripted.on_accept = blocked_accept
    job = await submit(service)
    await until(lambda: "accept" in scripted.names())
    await service.cancel(ACTOR, job.job_id)
    await service.wait_idle()
    ended = await service.get(ACTOR, job.job_id)
    assert ended.state is State.CANCELLED
    await assert_imageless(service, ended)
    await service.aclose()


@pytest.mark.asyncio
async def test_q2_a_candidate_the_store_no_longer_holds_intact_is_not_delivered(
    tmp_path: Path,
) -> None:
    """Fail closed: bytes that do not re-hash to the committed digest make the job imageless."""

    service, scripted, store = make_service(tmp_path, sleep=no_sleep)

    def tamper_then_break(context: Any) -> None:
        for artifact in store.artifacts(context.job_id, "candidate"):
            path = store._artifact_path(artifact)
            path.write_bytes(path.read_bytes() + b"tampered")
        raise RuntimeError("verifier exploded")

    scripted.on_accept = tamper_then_break
    job = await finished(service)
    assert job.state is State.FAILED and job.reason_code == "internal_error"
    await assert_imageless(service, job)
    await service.aclose()


@pytest.mark.asyncio
async def test_q2_a_failed_record_that_is_not_an_unverified_generation_image_is_refused(
    tmp_path: Path,
) -> None:
    """A tampered receipt cannot turn a failed job into a pass or a correction image."""

    service, _store, job = await failing_accept(tmp_path)

    def promote(record: dict[str, Any]) -> None:
        record["deliverable"]["label"] = "passed"
        record["deliverable"]["reason_codes"] = []

    tamper(service, promote)
    with pytest.raises(GenerationPipelineError) as refused:
        await service.deliverable_image(ACTOR, job.job_id)
    assert refused.value.code == "deliverable_label_inconsistent"
    await service.aclose()

    other, _store2, job2 = await failing_accept(tmp_path / "second")

    def corrected(record: dict[str, Any]) -> None:
        record["deliverable"]["kind"] = "correction"
        record["deliverable"]["correction_job_id"] = "corr-1"

    tamper(other, corrected)
    with pytest.raises(GenerationPipelineError) as second:
        await other.deliverable_image(ACTOR, job2.job_id)
    assert second.value.code == "deliverable_label_inconsistent"
    await other.aclose()


# --- Q2 at the store: a crash or a refused resume ends the job with the candidate -----------


def correcting_job(store: Any, data: bytes, *, selected: Any = 0, listed: str | None = None) -> Any:
    """A job a dead process left in ``correcting`` with one stored candidate (labelled double
    of the record the pipeline wrote before the correction started)."""

    job, _ = create(store)
    for step in (
        State.PLANNING,
        State.RETRIEVING,
        State.ENHANCING,
        State.GENERATING,
        State.VERIFYING,
    ):
        job = store.transition(job.job_id, expected_version=job.version, to_state=step)
    artifact = store.add_artifact(job.job_id, "candidate", 0, data, media_type="image/png")
    record = {
        "generation": {
            "candidates": [{"index": 0, "seed": 0, "sha256": listed or artifact.sha256}]
        },
        "result": {"selected_candidate": selected, "passed": True, "status": "x"},
        "caps": ["n_incomplete"],
    }
    return store.transition(
        job.job_id, expected_version=job.version, to_state=State.CORRECTING, record_update=record
    )


def recovered(store: Any, job: Any) -> Any:
    outcome = store.recover_interrupted(now=NOW, config_sha256=DIGEST)
    assert outcome == ((job.job_id, State.FAILED, "correction_interrupted"),)
    final = store.get_job(job.job_id)
    assert final is not None and final.state is State.FAILED
    return final


def test_q2_a_crash_in_the_correction_stage_delivers_the_verified_candidate(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    data = png_bytes("red")
    final = recovered(store, correcting_job(store, data))
    declared = final.record["deliverable"]
    assert declared == failed_generation_record(
        candidate_index=0,
        sha256=sha(data),
        reason="correction_interrupted",
        cap_reasons=("n_incomplete",),
    )
    assert declared["label"] == LABEL_UNVERIFIED and declared["state"] == "failed"
    assert "correction_interrupted" in declared["reason_codes"]
    assert "pass_proof" not in final.record
    assert final.record["result"]["passed"] is False
    assert final.record["result"]["label"] == LABEL_UNVERIFIED
    assert store.read_artifact(final.job_id, "candidate", 0)[0] == data


def flip_first_byte(path: Path) -> None:
    """Change the bytes without changing the size, so only the re-hash can notice."""

    data = path.read_bytes()
    path.write_bytes(bytes([data[0] ^ 1]) + data[1:])


def append_byte(path: Path) -> None:
    path.write_bytes(path.read_bytes() + b"x")


@pytest.mark.parametrize("change", [append_byte, flip_first_byte])
def test_q2_a_crashed_correction_whose_candidate_bytes_changed_stays_imageless(
    tmp_path: Path, change: Any
) -> None:
    store = build_store(tmp_path)
    job = correcting_job(store, png_bytes("red"))
    change(store._artifact_path(store.artifacts(job.job_id, "candidate")[0]))
    final = recovered(store, job)
    assert not final.record.get("deliverable") and "pass_proof" not in final.record


@pytest.mark.parametrize("listed", ["f" * 64, "not-a-digest"])
def test_q2_a_digest_the_record_does_not_bind_to_the_stored_bytes_stays_imageless(
    tmp_path: Path, listed: str
) -> None:
    store = build_store(tmp_path)
    final = recovered(store, correcting_job(store, png_bytes("red"), listed=listed))
    assert not final.record.get("deliverable")


@pytest.mark.parametrize("selected", [1, "0", None])
def test_q2_a_selected_candidate_the_record_does_not_list_stays_imageless(
    tmp_path: Path, selected: Any
) -> None:
    """A selection the record names but does not bind is never replaced by another candidate."""

    store = build_store(tmp_path)
    final = recovered(store, correcting_job(store, png_bytes("red"), selected=selected))
    if selected is None:
        # No selection recorded: the first listed, intact candidate is the one delivered.
        assert final.record["deliverable"]["candidate_index"] == 0
    else:
        assert not final.record.get("deliverable")


def test_q2_recovery_gives_a_timed_out_job_no_image(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store, key="k2", request=OTHER)
    store.transition(job.job_id, expected_version=job.version, to_state=State.PLANNING)
    outcome = store.recover_interrupted(now=NOW.replace(year=NOW.year + 1), config_sha256=DIGEST)
    assert outcome == ((job.job_id, State.TIMED_OUT, "deadline_exceeded"),)
    assert not store.get_job(job.job_id).record.get("deliverable")


def test_q2_a_refused_resume_keeps_the_stored_candidate_as_the_failed_image(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path, interruption_policy="resume")
    data = png_bytes("blue")
    job, _ = create(store)
    for step in (State.PLANNING, State.RETRIEVING, State.ENHANCING, State.GENERATING):
        job = store.transition(job.job_id, expected_version=job.version, to_state=step)
    artifact = store.add_artifact(job.job_id, "candidate", 0, data, media_type="image/png")
    job = store.merge_record(
        job.job_id,
        expected_resumes=0,
        record_update={
            "progress": {
                "candidates": [{"index": 0, "seed": 0, "sha256": artifact.sha256}],
                "failed_seeds": [],
                "last_failure": None,
                "cloud_calls": [],
            }
        },
    )
    claim = store.claim_resume(
        job.job_id, expected_version=job.version, now=NOW, config_sha256=OTHER
    )
    assert claim.terminal == (State.FAILED, "config_changed")
    declared = claim.job.record["deliverable"]
    assert declared["sha256"] == artifact.sha256 and declared["label"] == LABEL_UNVERIFIED
    assert "config_changed" in declared["reason_codes"] and declared["state"] == "failed"
    assert "pass_proof" not in claim.job.record


@pytest.mark.asyncio
async def test_q2_the_service_serves_a_recovered_failed_job_with_its_label(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    data = png_bytes("red")
    job = recovered(store, correcting_job(store, data))
    service, _, _ = make_service(tmp_path / "svc", store=store, sleep=no_sleep)
    # The job was created by the store helper's actor ``a1``; the service answers that actor.
    image = await service.deliverable_image("a1", job.job_id)
    assert image.data == data and image.sha256 == sha(data)
    assert image.label.label == LABEL_UNVERIFIED and not image.label.is_pass
    await service.aclose()


# --- the label core and the shared record builder -------------------------------------------


def test_q2_the_label_core_labels_a_failed_state_unverified_with_the_reason() -> None:
    label = generation_label_for(
        "failed", gate_passed=False, defect_reasons=("correction_interrupted",)
    )
    assert label.label == LABEL_UNVERIFIED and label.reason_codes == ("correction_interrupted",)
    bare = generation_label_for("failed", gate_passed=False)
    assert bare.label == LABEL_UNVERIFIED and bare.reason_codes


@given(
    gate=st.booleans(),
    defects=st.lists(st.sampled_from(["a_defect", "interrupted", "config_changed"]), max_size=3),
    caps=st.lists(st.sampled_from(["n_incomplete", "retrieval_unavailable", "x"]), max_size=3),
    listed=st.booleans(),
)
def test_q2_property_a_failed_state_is_never_a_pass_and_always_states_why(
    gate: bool, defects: list[str], caps: list[str], listed: bool
) -> None:
    label = generation_label_for(
        "failed",
        gate_passed=gate,
        defect_reasons=tuple(dict.fromkeys(defects)),
        cap_reasons=tuple(dict.fromkeys(caps)),
        unmet_list_available=listed,
    )
    assert label.label == LABEL_UNVERIFIED and label.reason_codes
    assert len(label.reason_codes) <= MAX_REASON_CODES and not label.unmet_requirement_ids


@given(
    index=st.integers(min_value=0, max_value=9),
    reason=st.sampled_from(["interrupted", "config_changed", "correction_interrupted"]),
    caps=st.lists(st.sampled_from(["n_incomplete", "deadline_exceeded"]), max_size=2, unique=True),
)
def test_q2_property_the_failed_record_is_flat_state_bound_and_never_a_pass(
    index: int, reason: str, caps: list[str]
) -> None:
    digest = "a" * 64
    record = failed_generation_record(
        candidate_index=index, sha256=digest, reason=reason, cap_reasons=tuple(caps)
    )
    assert record["kind"] == "generation" and record["state"] == State.FAILED.value
    assert record["label"] == LABEL_UNVERIFIED
    assert reason in record["reason_codes"]  # type: ignore[operator]
    assert record["sha256"] == record["generation_candidate_sha256"] == digest
    assert record["correction_result_sha256"] is None and record["candidate_index"] == index
    assert record["unmet_requirement_ids"] == [] and record["label"] != LABEL_PASSED


@pytest.mark.parametrize("digest", ["", "A" * 64, "a" * 63, "g" * 64])
def test_q2_the_failed_record_refuses_a_malformed_digest_or_index(digest: str) -> None:
    with pytest.raises(ValueError):
        failed_generation_record(candidate_index=0, sha256=digest, reason="interrupted")
    with pytest.raises(ValueError):
        failed_generation_record(candidate_index=-1, sha256="a" * 64, reason="interrupted")


def test_q2_the_failed_record_has_the_shape_of_the_pipeline_delivery_document() -> None:
    """The store builds its record through the label core; the pipeline's own delivery
    document for a failed state must have exactly the same keys and values."""

    delivery = pipeline_module._choose_deliverable(
        _Decision(State.FAILED, "internal_error"),
        verdict=None,
        candidate_index=3,
        candidate_sha256="c" * 64,
        caps=("n_incomplete",),
    )
    assert delivery is not None
    expected = failed_generation_record(
        candidate_index=3, sha256="c" * 64, reason="internal_error", cap_reasons=("n_incomplete",)
    )
    assert delivery.document(State.FAILED) == expected


def test_q2_a_failed_decision_never_offers_a_correction_image_or_an_unmet_list() -> None:
    offered = pipeline_module._CorrectionImage(
        "d" * 64, generation_label_for("completed_unverified", gate_passed=False), "corr-1"
    )
    delivery = pipeline_module._choose_deliverable(
        _Decision(State.FAILED, "correction_interrupted"),
        verdict=SimpleNamespace(),  # type: ignore[arg-type]
        candidate_index=0,
        candidate_sha256="c" * 64,
        caps=(),
        offered=offered,
    )
    assert delivery is not None and delivery.kind == "generation"
    assert delivery.correction_sha256 is None and delivery.label.label == LABEL_UNVERIFIED


def test_q2_an_unrecovered_candidate_makes_no_delivery() -> None:
    assert (
        pipeline_module._choose_deliverable(
            _Decision(State.FAILED, "internal_error"),
            verdict=None,
            candidate_index=None,
            candidate_sha256=None,
            caps=(),
        )
        is None
    )
    # A verdict-bound state with no verdict is never invented one.
    assert (
        pipeline_module._choose_deliverable(
            _Decision(State.COMPLETED, "all_automated_checks_passed", passed=True),
            verdict=None,
            candidate_index=0,
            candidate_sha256="c" * 64,
            caps=(),
        )
        is None
    )


@pytest.mark.asyncio
async def test_q2_a_manual_wait_keeps_its_awaiting_review_view(tmp_path: Path) -> None:
    """A wait is not a failure: the Q2 rule adds no image to it."""

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    settings = manual_settings()
    stages = ScriptedStages(settings, transport=first_candidate_misses([]))
    service, _scripted, _ = make_service(tmp_path, stages, settings=settings, sleep=never)
    job = await submit(service, n=2)
    await service.wait_idle()
    waiting = await service.get(ACTOR, job.job_id)
    assert waiting.state is State.AWAITING_SELECTION
    assert waiting.record["deliverable"]["label"] == "awaiting_review"
    await service.aclose()


# --- B2 fix round 1 (F1, F2): a restored wait that fails still delivers an intact candidate ----


def candidate_path(store: Any, job_id: str, index: int) -> Path:
    return store.artifact_root / store.artifacts(job_id, "candidate")[index].relative_path


def ranked(waiting: Any) -> list[int]:
    return [item["candidate_index"] for item in waiting.record["ranking"]]


async def restored_failure(service: Any, store: Any, job_id: str) -> Any:
    """The terminal row of a restored wait whose timer ran at once (``no_sleep``)."""

    await until(lambda: store.get_job(job_id).state is State.FAILED)
    return await service.get(ACTOR, job_id)


@pytest.mark.asyncio
async def test_f1_a_timer_default_whose_candidate_is_lost_delivers_the_next_intact_one(
    tmp_path: Path,
) -> None:
    """The deadline default is the top-ranked candidate; its bytes are gone, the other is not."""

    waiting, store = await waiting_job(tmp_path)
    top, other = ranked(waiting)
    candidate_path(store, waiting.job_id, top).unlink()
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=no_sleep)
    await service.start()
    final = await restored_failure(service, store, waiting.job_id)
    assert final.reason_code == "restored_candidate_unavailable"
    declared = await assert_unverified_image(service, final, "restored_candidate_unavailable")
    assert declared["candidate_index"] == other and declared["state"] == "failed"
    assert final.record["result"]["selected_candidate"] == other
    await service.aclose()


@pytest.mark.asyncio
async def test_f1_a_chosen_candidate_whose_bytes_changed_is_skipped_not_delivered(
    tmp_path: Path,
) -> None:
    """Same-size damage: only the re-hash notices, and the damaged bytes are never served."""

    waiting, store = await waiting_job(tmp_path)
    flip_first_byte(candidate_path(store, waiting.job_id, 1))
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    final = await service.select(ACTOR, waiting.job_id, 1)
    assert final.state is State.FAILED and final.reason_code == "restored_candidate_unavailable"
    declared = await assert_unverified_image(service, final, "restored_candidate_unavailable")
    assert declared["candidate_index"] == 0
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["unlink", "flip"])
async def test_f1_a_restored_wait_with_no_intact_candidate_stays_imageless(
    tmp_path: Path, change: str
) -> None:
    waiting, store = await waiting_job(tmp_path)
    for index in range(2):
        path = candidate_path(store, waiting.job_id, index)
        path.unlink() if change == "unlink" else flip_first_byte(path)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    final = await service.select(ACTOR, waiting.job_id, 0)
    assert final.state is State.FAILED and final.reason_code == "restored_candidate_unavailable"
    await assert_imageless(service, final)
    await service.aclose()


@pytest.mark.asyncio
async def test_f2_a_restored_wait_whose_recheck_raises_delivers_its_intact_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_restored_timer``'s exception branch (``internal_error``) is a Q2 delivery path."""

    waiting, store = await waiting_job(tmp_path)

    async def broken(*_args: Any) -> None:
        raise RuntimeError("recheck exploded")

    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=no_sleep)
    monkeypatch.setattr(type(service), "_recheck_restored", broken)
    await service.start()
    final = await restored_failure(service, store, waiting.job_id)
    assert final.reason_code == "internal_error"
    declared = await assert_unverified_image(service, final, "internal_error")
    assert declared["candidate_index"] == ranked(waiting)[0]
    await service.aclose()


@pytest.mark.asyncio
async def test_f2_the_exception_branch_walks_past_a_lost_top_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    waiting, store = await waiting_job(tmp_path)
    top, other = ranked(waiting)
    candidate_path(store, waiting.job_id, top).unlink()

    async def broken(*_args: Any) -> None:
        raise RuntimeError("recheck exploded")

    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=no_sleep)
    monkeypatch.setattr(type(service), "_recheck_restored", broken)
    await service.start()
    final = await restored_failure(service, store, waiting.job_id)
    declared = await assert_unverified_image(service, final, "internal_error")
    assert declared["candidate_index"] == other
    await service.aclose()


@pytest.mark.asyncio
async def test_f2_the_exception_branch_never_delivers_bytes_the_store_cannot_vouch_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mutant that skips the store check delivers the damaged top candidate here."""

    waiting, store = await waiting_job(tmp_path)
    for index in range(2):
        flip_first_byte(candidate_path(store, waiting.job_id, index))

    async def broken(*_args: Any) -> None:
        raise RuntimeError("recheck exploded")

    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=no_sleep)
    monkeypatch.setattr(type(service), "_recheck_restored", broken)
    await service.start()
    final = await restored_failure(service, store, waiting.job_id)
    assert final.reason_code == "internal_error"
    await assert_imageless(service, final)
    await service.aclose()


# --- B2 fix round 1 (F3): the committed row digest is part of "intact" ----------------------


def test_f3_a_candidate_whose_committed_digest_differs_is_not_intact(tmp_path: Path) -> None:
    """The record digest equals the file's hash, but the store's committed row says otherwise:
    the bytes are not what the store vouches for, so no image is delivered."""

    store = build_store(tmp_path)
    data = png_bytes("red")
    job = correcting_job(store, data)
    assert store.candidate_intact(job.job_id, 0, sha(data)) is True
    with sqlite3.connect(tmp_path / "jobs.sqlite3") as connection:
        connection.execute(
            "UPDATE generation_artifacts SET sha256 = ? "
            "WHERE job_id = ? AND kind = 'candidate' AND ordinal = 0",
            ("e" * 64, job.job_id),
        )
    assert store.candidate_intact(job.job_id, 0, sha(data)) is False
    assert store.candidate_intact(job.job_id, 0, "e" * 64) is False  # the file does not hash to it
    final = recovered(store, job)
    assert not final.record.get("deliverable") and "pass_proof" not in final.record


# --- B2 fix round 1 (F6): a recovered timed-out job delivers an intact candidate too ---------


def generating_job(store: Any, data: bytes) -> tuple[Any, Any]:
    """A job a dead process left in ``generating`` with one stored candidate in its progress."""

    job, _ = create(store, actor=ACTOR)
    for step in (State.PLANNING, State.RETRIEVING, State.ENHANCING, State.GENERATING):
        job = store.transition(job.job_id, expected_version=job.version, to_state=step)
    artifact = store.add_artifact(job.job_id, "candidate", 0, data, media_type="image/png")
    job = store.merge_record(
        job.job_id,
        expected_resumes=0,
        record_update={
            "progress": {
                "candidates": [{"index": 0, "seed": 0, "sha256": artifact.sha256}],
                "failed_seeds": [],
                "last_failure": None,
                "cloud_calls": [],
            }
        },
    )
    return job, artifact


PAST_DEADLINE = NOW.replace(year=NOW.year + 1)


def test_f6_a_recovered_timed_out_job_delivers_its_intact_candidate_unverified(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    data = png_bytes("red")
    job, artifact = generating_job(store, data)
    outcome = store.recover_interrupted(now=PAST_DEADLINE, config_sha256=DIGEST)
    assert outcome == ((job.job_id, State.TIMED_OUT, "deadline_exceeded"),)
    final = store.get_job(job.job_id)
    declared = final.record["deliverable"]
    assert declared == failed_generation_record(
        candidate_index=0, sha256=artifact.sha256, reason="deadline_exceeded", job_state="timed_out"
    )
    assert declared["state"] == "timed_out" and declared["label"] == LABEL_UNVERIFIED
    assert "deadline_exceeded" in declared["reason_codes"] and declared["kind"] == "generation"
    assert "pass_proof" not in final.record and final.state is State.TIMED_OUT


@pytest.mark.parametrize("change", ["unlink", "flip"])
def test_f6_a_recovered_timed_out_job_whose_candidate_changed_stays_imageless(
    tmp_path: Path, change: str
) -> None:
    store = build_store(tmp_path)
    job, artifact = generating_job(store, png_bytes("red"))
    path = store._artifact_path(artifact)
    path.unlink() if change == "unlink" else flip_first_byte(path)
    store.recover_interrupted(now=PAST_DEADLINE, config_sha256=DIGEST)
    final = store.get_job(job.job_id)
    assert final.state is State.TIMED_OUT and not final.record.get("deliverable")


def test_f6_a_resume_claimed_past_its_deadline_delivers_the_candidate(tmp_path: Path) -> None:
    store = build_store(tmp_path, interruption_policy="resume")
    job, artifact = generating_job(store, png_bytes("blue"))
    claim = store.claim_resume(
        job.job_id, expected_version=job.version, now=PAST_DEADLINE, config_sha256=DIGEST
    )
    assert claim.terminal == (State.TIMED_OUT, "deadline_exceeded")
    declared = claim.job.record["deliverable"]
    assert declared["state"] == "timed_out" and declared["sha256"] == artifact.sha256
    assert declared["label"] == LABEL_UNVERIFIED and "pass_proof" not in claim.job.record


def test_f6_a_cancelled_resume_claim_stays_imageless(tmp_path: Path) -> None:
    """``cancelled`` never delivers, whatever the store holds."""

    store = build_store(tmp_path, interruption_policy="resume")
    job, _artifact = generating_job(store, png_bytes("blue"))
    cancelling = store.request_cancel(job.job_id)
    claim = store.claim_resume(
        job.job_id, expected_version=cancelling.version, now=NOW, config_sha256=DIGEST
    )
    assert claim.terminal == (State.CANCELLED, "cancelled_by_caller")
    assert not claim.job.record.get("deliverable")


@pytest.mark.asyncio
async def test_f6_the_service_serves_a_recovered_timed_out_job_with_its_label(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    data = png_bytes("red")
    job, _ = generating_job(store, data)
    store.recover_interrupted(now=PAST_DEADLINE, config_sha256=DIGEST)
    service, _, _ = make_service(tmp_path / "svc", store=store, sleep=no_sleep)
    final = await service.get(ACTOR, job.job_id)
    assert final.state is State.TIMED_OUT
    declared = await assert_unverified_image(service, final, "deadline_exceeded", has_result=False)
    assert declared["state"] == "timed_out"
    image = await service.deliverable_image(ACTOR, job.job_id)
    assert image.data == data
    await service.aclose()


@pytest.mark.asyncio
async def test_f6_a_timed_out_receipt_that_is_not_an_unverified_generation_is_refused(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    job, _ = generating_job(store, png_bytes("red"))
    store.recover_interrupted(now=PAST_DEADLINE, config_sha256=DIGEST)
    service, _, _ = make_service(tmp_path / "svc", store=store, sleep=no_sleep)

    def promote(record: dict[str, Any]) -> None:
        record["deliverable"]["label"] = "passed"
        record["deliverable"]["reason_codes"] = []

    tamper(service, promote)
    with pytest.raises(GenerationPipelineError) as refused:
        await service.deliverable_image(ACTOR, job.job_id)
    assert refused.value.code == "deliverable_label_inconsistent"
    await service.aclose()


@pytest.mark.asyncio
async def test_f6_a_timed_out_job_without_a_candidate_keeps_its_no_result_answer(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    job, _ = create(store, actor=ACTOR)
    store.transition(job.job_id, expected_version=job.version, to_state=State.PLANNING)
    store.recover_interrupted(now=PAST_DEADLINE, config_sha256=DIGEST)
    service, _, _ = make_service(tmp_path / "svc", store=store, sleep=no_sleep)
    final = await service.get(ACTOR, job.job_id)
    assert final.state is State.TIMED_OUT
    await assert_imageless(service, final)  # 409 ``job_has_no_result``, pinned per state
    await service.aclose()


def test_f6_the_record_builder_binds_only_a_failed_or_timed_out_state() -> None:
    record = failed_generation_record(
        candidate_index=0, sha256="a" * 64, reason="deadline_exceeded", job_state="timed_out"
    )
    assert record["state"] == "timed_out" and record["label"] == LABEL_UNVERIFIED
    for state in ("completed", "cancelled", "passed", ""):
        with pytest.raises(ValueError):
            failed_generation_record(
                candidate_index=0, sha256="a" * 64, reason="deadline_exceeded", job_state=state
            )

"""Requirement planning for the generation route (R-206).

Text generation reads the user's original prompt alone. A typed input-image edit
uses edit intent and makes the admitted SOURCE canvas available to the planner.
The orchestrator calls :func:`plan_generation_prompt` once per job and passes the
returned frozen ledger object to retrieval, enhancement, acceptance and correction;
no later stage plans again. Requirements come only from the original prompt: the
enhanced prompt is never given to this planner call.
"""

from __future__ import annotations

from typing import Any, Final

from image_correction.planner_attribution import attempt_label, attribute_ledger
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    require_attempt_evidence,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerImage,
    PlannerProviderDescriptor,
    PlannerProviderKind,
    RequirementPlannerService,
    RequirementPlanningInvocation,
)
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE

# Protocol bounds of the persisted planner evidence: a planner sequence is one call plus at most
# one retry plus one escalation and its repair, and a ledger keeps a handful of diagnostics.
MAX_EVIDENCE_ATTEMPTS: Final = 8
MAX_EVIDENCE_DIAGNOSTICS: Final = 8


class GenerationPlanningError(RuntimeError):
    """The planner returned a ledger that is not bound to the submitted original prompt."""


def generation_prompt_envelope(
    request_id: str, role: PromptRole, raw_content: str
) -> PromptEnvelope:
    """The one envelope every generation stage builds for a prompt (decision 247, R-244).

    A generation prompt is always declared natural language, so a tag-style, JSON or XML
    prompt has no explicitly typed segments and goes through the VLM planner like any other
    prompt. The code-owned structured parser would bind such a prompt without a model
    attempt, and a ledger with no planner attempt names no planner identity, so a job could
    never pass. The envelope id and digest do not depend on the declared format, so every
    stage that builds this envelope binds to the same prompt.
    """

    return build_prompt_envelope(
        prompt_id=f"{request_id}-{role.value}",
        role=role,
        raw_content=raw_content,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def is_trusted_generation_ledger(ledger: RequirementLedger) -> bool:
    """Return whether later stages may build on this ledger (the ``ledger_untrusted`` test).

    ``status`` alone is not enough: a reply that leaves a prompt word uncovered keeps
    ``status`` complete while ``coverage_verdict`` needs review. This is the predicate every
    correction consumer applies (for example ``observation_audit._require_complete``). Its
    other two conjuncts, "not an upgraded v1 ledger" and "has a requirement", are implied
    by ``RequirementLedger`` validation for a complete, trusted ledger.
    """

    return (
        ledger.status is LedgerStatus.COMPLETE
        and ledger.coverage_verdict is CoverageVerdict.TRUSTED
    )


def authenticated_payload_rejection(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    descriptor: PlannerProviderDescriptor,
    allow_cloud: bool,
) -> bool:
    """Admit only the current, identity-checked rejection of the selected planner's payload."""

    if (
        ledger.original_prompt_id != original.prompt_id
        or ledger.original_prompt_sha256 != original.sha256
        or ledger.enhanced_prompt_id is not None
        or ledger.enhanced_prompt_sha256 is not None
        or ledger.status is not LedgerStatus.NEEDS_REVIEW
        or ledger.coverage_verdict is not CoverageVerdict.NEEDS_REVIEW
        or ledger.upgraded_from_version is not None
        or ledger.requirements
        or ledger.edit_job is not None
        or not descriptor.production_eligible
        or descriptor.runtime_revision is None
        or descriptor.provider_kind is not PlannerProviderKind.CLAUDE
        or descriptor.provider_id != PROVIDER_CLAUDE
        or descriptor.deployment_mode is not PlannerDeploymentMode.CLOUD_HOSTED
        or not allow_cloud
    ):
        return False

    attempts = ledger.planner_attempts
    if not attempts or len(attempts) > MAX_EVIDENCE_ATTEMPTS:
        return False
    if attempts[0].attempt is not PlannerAttemptKind.NORMAL:
        return False
    if any(
        item.attempt not in (PlannerAttemptKind.REPAIR, PlannerAttemptKind.FRESH)
        for item in attempts[1:]
    ):
        return False
    # A refused, unconfirmed or mismatched attempt anywhere defeats this exception.
    return all(
        item.response_identity_verified is True
        and item.response_sha256 is not None
        and item.provider_id == descriptor.provider_id
        and item.model_id == descriptor.model_id
        and item.runtime_revision == descriptor.runtime_revision
        and item.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
        and item.schema_error_category == "payload_validation"
        and bool(item.schema_error_codes)
        and item.qwen_failure_code is None
        and item.escalation_trigger is None
        and item.escalation_failure_code is None
        and item.provider_refusal_stage is None
        and item.provider_refusal_code is None
        and item.provider_failure_detail is None
        and item.repair_skip_reason is None
        and item.no_detail_reason is None
        for item in attempts
    )


async def plan_generation_prompt(
    service: RequirementPlannerService,
    *,
    request_id: str,
    original_prompt: str,
    allow_cloud: bool,
    escalation_job_id: str | None = None,
    source_image: PlannerImage | None = None,
) -> RequirementLedger:
    """Plan one generation job from its original prompt, with one planner service call.

    The presence of an admitted input image identifies an edit instruction. The
    configured planner decides whether to include its SOURCE image in the request.
    The returned ledger may be untrusted (see :func:`is_trusted_generation_ledger`); the
    caller owns the ``ledger_untrusted`` cap and must skip retrieval and enhancement
    for such a ledger. This function never upgrades or hides that status.

    ``escalation_job_id`` is the generation job's id, shared with the enhancer and
    acceptance (decision 236); a service with Claude escalation refuses ``None``.

    Raises:
        PlannerSourceImageMissingError: the service is configured with
            ``include_source_image=true``; a generation job has no image to show, so
            the call is refused instead of silently planning from text alone.
        ValueError: the request id or prompt violates the prompt/identifier contracts.
        GenerationPlanningError: the ledger is not bound to this exact original prompt.
    """

    if not isinstance(service, RequirementPlannerService):
        raise TypeError("service must be a RequirementPlannerService")
    if not isinstance(request_id, str):
        raise TypeError("request_id must be a string")
    if not isinstance(original_prompt, str):
        raise TypeError("original_prompt must be a string")
    if type(allow_cloud) is not bool:
        raise TypeError("allow_cloud must be a boolean")
    original = generation_prompt_envelope(request_id, PromptRole.ORIGINAL, original_prompt)
    invocation = RequirementPlanningInvocation(
        request_id=request_id,
        allow_cloud=allow_cloud,
        original_prompt=original,
        enhanced_prompt=None,
        source_image=source_image,
        edit_instruction=source_image is not None,
        escalation_job_id=escalation_job_id,
    )
    ledger = (await service.plan(invocation)).ledger
    # A self-consistent ledger is not authority: it must name this exact prompt and carry
    # no enhanced-prompt identity, or later stages would verify the wrong obligations.
    if (
        ledger.original_prompt_id != original.prompt_id
        or ledger.original_prompt_sha256 != original.sha256
        or ledger.enhanced_prompt_id is not None
        or (
            is_trusted_generation_ledger(ledger)
            and (ledger.edit_job is not None) != invocation.edit_instruction
        )
    ):
        raise GenerationPlanningError("planner ledger is not bound to the original prompt")
    return ledger


def planner_evidence(ledger: RequirementLedger) -> dict[str, Any]:
    """Bounded, payload-free record of how the planner sequence ended, for the job record.

    Only fixed labels, counts, digests, offsets and indices: no prompt or reply text, so the
    record can name why a ledger is untrusted (``diagnostic_codes``) and what every attempt
    returned (issue codes, item indices, spans) without retaining private content.

    Raises:
        PlannerEvidenceIncompleteError: a parsed attempt has neither detail nor a closed reason
            for none; the record is refused rather than written as an empty success.
    """

    attempts: list[dict[str, Any]] = []
    for index, attempt in enumerate(ledger.planner_attempts[:MAX_EVIDENCE_ATTEMPTS]):
        require_attempt_evidence(attempt)
        item: dict[str, Any] = {
            "index": index,
            "label": attempt_label(attempt),
            "attempt": attempt.attempt.value,
            "outcome": attempt.outcome.value,
            "provider_id": attempt.provider_id,
            "model_id": attempt.model_id,
            "response_sha256": attempt.response_sha256,
            "unmatched_excerpt_count": attempt.unmatched_excerpt_count,
            "uncovered_word_segment_count": attempt.uncovered_word_segment_count,
        }
        if attempt.qwen_failure_code is not None:
            item["qwen_failure_code"] = attempt.qwen_failure_code.value
        if attempt.schema_error_category is not None:
            item["schema_error_category"] = attempt.schema_error_category
            item["schema_error_codes"] = list(attempt.schema_error_codes)
        if attempt.response_identity_verified:
            item["response_identity_verified"] = True
            item["runtime_revision"] = attempt.runtime_revision
        if attempt.provider_failure_detail is not None:
            item["provider_failure_detail"] = attempt.provider_failure_detail
        if attempt.escalation_trigger is not None:
            item["escalation_trigger"] = attempt.escalation_trigger
        if attempt.escalation_failure_code is not None:
            item["escalation_failure_code"] = attempt.escalation_failure_code.value
        if attempt.detail is not None:
            item["detail"] = attempt.detail.model_dump(mode="json")
        if attempt.no_detail_reason is not None:
            item["no_detail_reason"] = attempt.no_detail_reason
        attempts.append(item)
    trusted = is_trusted_generation_ledger(ledger)
    return {
        "ledger_status": ledger.status.value,
        "coverage_verdict": ledger.coverage_verdict.value,
        "trusted": trusted,
        "requirement_count": len(ledger.requirements),
        "requirement_provider_ids": sorted(
            {
                item.source.provider_id
                for item in ledger.requirements
                if item.source.provider_id is not None
            }
        )[:MAX_EVIDENCE_ATTEMPTS],
        "diagnostic_codes": [item.code for item in ledger.diagnostics[:MAX_EVIDENCE_DIAGNOSTICS]],
        "attempts": attempts,
        # Decision 296e: who authored the final ledger and, if untrusted, model vs prompt/system.
        "attribution": attribute_ledger(ledger, trusted=trusted).as_record(),
    }

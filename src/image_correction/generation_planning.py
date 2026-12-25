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

from image_correction.claude_call_ledger import (
    ClaudeCeilingRaisePendingError,
    ClaudeCeilingRaiseStaleError,
    ClaudeLedgerError,
)
from image_correction.claude_capabilities import (
    ClaudeImageTransferError,
    ClaudeSetupError,
    ClaudeSpatialEvidenceError,
    ClaudeWindowRefusedError,
)
from image_correction.claude_usd_budget import ClaudeUsdSetupError
from image_correction.planner_attribution import (
    DEADLINE_DIAGNOSTIC,
    attempt_label,
    attribute_ledger,
)
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementLedger,
    operation_issue_from_attempts,
    require_attempt_evidence,
)
from image_correction.requirement_planner import (
    PLANNER_SAFETY_BLOCKED,
    PlannerDeploymentMode,
    PlannerImage,
    PlannerProviderDescriptor,
    PlannerProviderKind,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    safety_block_stands,
)
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE

# Protocol bounds of the persisted planner evidence: a planner sequence is one call plus at most
# one retry plus one escalation and its repair, and a ledger keeps a handful of diagnostics.
MAX_EVIDENCE_ATTEMPTS: Final = 8
MAX_EVIDENCE_DIAGNOSTICS: Final = 8
# Protocol-bound reason code of a job that ended in its planning stage.
PLANNER_IDENTITY_MISSING: Final = "planner_identity_missing"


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


# Decision 1050, protocol-bound attempt grammar. After the NORMAL call a payload refusal is
# repaired or asked fresh (REPAIR, FRESH); a reply-less failure is re-evaluated or asked fresh
# (REEVALUATION, FRESH), see ``RequirementPlannerService`` (requirement_planner.py).
_LOCAL_REJECTION_FOLLOW_KINDS: Final = frozenset(
    {PlannerAttemptKind.REPAIR, PlannerAttemptKind.FRESH}
)
_UNAVAILABLE_FOLLOW_KINDS: Final = frozenset(
    {PlannerAttemptKind.REEVALUATION, PlannerAttemptKind.FRESH}
)
# A1 binds the reply to configured artifacts. A managed launch does not re-verify its artifact
# hashes before serving (qwen_service start), so only an external service is admitted (N1).
_LOCAL_REJECTION_MODES: Final = frozenset({PlannerDeploymentMode.EXTERNAL})
_UNAVAILABLE_MODES: Final = frozenset(
    {PlannerDeploymentMode.MANAGED_LOCAL, PlannerDeploymentMode.EXTERNAL}
)


def _plain_unplanned_ledger(ledger: RequirementLedger, original: PromptEnvelope) -> bool:
    """C0 and C1: the ledger binds this plain prompt and holds no plan of any kind."""

    return (
        ledger.original_prompt_id == original.prompt_id
        and ledger.original_prompt_sha256 == original.sha256
        and ledger.enhanced_prompt_id is None
        and ledger.enhanced_prompt_sha256 is None
        and ledger.status is LedgerStatus.NEEDS_REVIEW
        and ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
        and ledger.upgraded_from_version is None
        and not ledger.requirements
        and ledger.edit_job is None
    )


def _local_descriptor(
    descriptor: PlannerProviderDescriptor, modes: frozenset[PlannerDeploymentMode]
) -> bool:
    """The selected primary is the configured local runtime planner in an admitted mode."""

    return (
        descriptor.provider_kind is PlannerProviderKind.LOCAL
        and descriptor.provider_id == LOCAL_PLANNER_PROVIDER_ID
        and descriptor.deployment_mode in modes
        and descriptor.local_runtime
        and not descriptor.cloud_first
        and descriptor.production_eligible
        and descriptor.runtime_revision is not None
    )


def _single_route_chain(
    ledger: RequirementLedger,
    descriptor: PlannerProviderDescriptor,
    follow: frozenset[PlannerAttemptKind],
) -> bool:
    """C2 and C3: one bounded chain of the descriptor alone, with no refusal or escalation."""

    attempts = ledger.planner_attempts
    if not attempts or len(attempts) > MAX_EVIDENCE_ATTEMPTS:
        return False
    if attempts[0].attempt is not PlannerAttemptKind.NORMAL:
        return False
    if any(item.attempt not in follow for item in attempts[1:]):
        return False
    return all(
        item.provider_id == descriptor.provider_id
        and item.model_id == descriptor.model_id
        and item.runtime_revision == descriptor.runtime_revision
        and not item.response_identity_verified
        and item.escalation_trigger is None
        and item.escalation_failure_code is None
        and item.provider_refusal_stage is None
        and item.provider_refusal_code is None
        and item.provider_failure_detail is None
        and item.repair_skip_reason is None
        and item.no_detail_reason is None
        and item.detail is None
        and item.order_check is None
        and item.operation_retag is None
        for item in attempts
    )


def local_payload_rejection(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    descriptor: PlannerProviderDescriptor,
    artifact_identity_sha256: str | None,
) -> bool:
    """Decision 1050 A1: every attempt is a bound payload refusal by the local planner."""

    if (
        artifact_identity_sha256 is None
        or not _plain_unplanned_ledger(ledger, original)
        or not _local_descriptor(descriptor, _LOCAL_REJECTION_MODES)
        or not _single_route_chain(ledger, descriptor, _LOCAL_REJECTION_FOLLOW_KINDS)
    ):
        return False
    return all(
        item.outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
        and item.schema_error_category == "payload_validation"
        and bool(item.schema_error_codes)
        and item.response_sha256 is not None
        and item.qwen_failure_code is None
        and item.local_reply_bound is True
        and item.artifact_identity_sha256 == artifact_identity_sha256
        for item in ledger.planner_attempts
    )


def _reply_less_failure(item: PlannerAttemptEvidence) -> bool:
    """A failure that received no reply: a deadline, a service (launcher) failure or no
    connection.

    A missing digest alone proves nothing: ``OTHER_QWEN_FAILURE`` collapses client codes raised
    after a reply arrived (``evidence_write_failed``, the provider's lease-close failure) and
    request-side refusals (``image_*``, ``request_budget_mismatch``), so it is refused (fail
    closed, decision 1050 review F2). A provider failure is admitted only without a Qwen code.
    The Qwen provider records a failure that follows a returned reply, or a lease-close error
    that replaced a reply-bearing client error, as ``OTHER_QWEN_FAILURE`` (review G1), so a
    code-less provider failure or a deadline here means no completed reply was seen. Known
    limit: a work deadline that expires while a received reply is being normalized is still
    recorded as a deadline (the client gives no "response received" signal).
    """

    if (
        item.response_sha256 is not None
        or item.schema_error_category is not None
        or item.schema_error_locations
        or item.schema_error_codes
        or item.schema_failure_capture is not None
        or item.local_reply_bound
        or item.artifact_identity_sha256 is not None
    ):
        return False
    code = item.qwen_failure_code
    if item.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED:
        return code is None
    if item.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE:
        return code is None
    # The client's ``service_unavailable`` (no connection) is recorded as a response failure.
    return (
        item.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
        and code is PlannerQwenFailureCode.SERVICE_UNAVAILABLE
    )


def local_planner_unavailable(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    descriptor: PlannerProviderDescriptor,
) -> bool:
    """Decision 1050 A3: every attempt of the local planner ended without any reply."""

    if (
        not _plain_unplanned_ledger(ledger, original)
        or not _local_descriptor(descriptor, _UNAVAILABLE_MODES)
        or not _single_route_chain(ledger, descriptor, _UNAVAILABLE_FOLLOW_KINDS)
    ):
        return False
    return all(_reply_less_failure(item) for item in ledger.planner_attempts)


# Decision 1066, protocol-bound: how an attempt that received a reply may end without a usable plan
# (``PROVIDER_FAILURE``: the Qwen client refused the reply itself, for example text of another
# runtime). A deadline or a rate limit judges no reply, and a safety refusal is the provider's
# answer to the request, so none of them is in this list.
_UNUSABLE_OUTCOMES: Final = frozenset(
    {
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        PlannerAttemptOutcome.PROVIDER_FAILURE,
    }
)
# Protocol-bound: how a fresh call may end without any reply. A safety block is an answer to
# the request, so it is not listed.
_REPLY_LESS_OUTCOMES: Final = frozenset(
    {
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        PlannerAttemptOutcome.PROVIDER_FAILURE,
        PlannerAttemptOutcome.RATE_LIMITED,
        PlannerAttemptOutcome.DEADLINE_EXCEEDED,
    }
)
# Protocol-bound: how an attempt names (``provider_failure_detail``) a call that failed on this
# machine, in the Claude setup or its call ledger. Only some of these also carry a refusal stage
# and code. A spent budget is recorded as a rate limit and is not one of them.
_LOCAL_FAILURE_DETAILS: Final = frozenset(
    error.__name__
    for error in (
        ClaudeSetupError,
        ClaudeImageTransferError,
        ClaudeSpatialEvidenceError,
        ClaudeWindowRefusedError,
        ClaudeUsdSetupError,
        ClaudeLedgerError,
        ClaudeCeilingRaisePendingError,
        ClaudeCeilingRaiseStaleError,
    )
)


def _failed_locally(item: PlannerAttemptEvidence) -> bool:
    return (
        item.provider_refusal_stage is not None
        or item.provider_refusal_code is not None
        or item.provider_failure_detail in _LOCAL_FAILURE_DETAILS
    )


def fresh_call_stop(ledger: RequirementLedger, *, edit: bool) -> str | None:
    """Decisions 1076, 1083: the reason code with which a planner call ends an edit, else ``None``.

    A safety block of any call is the provider's refusal and is never bypassed: without a usable
    plan its code ends a generation too. For a job with an input image (``edit``) only a trusted
    plan is usable, because correction sends an edit whose ledger is not trusted without a plan.
    A fresh call that failed on this machine says nothing about the provider, so it ends the edit
    as a first call that failed so does, whatever ledger the replies before it left; no other
    outcome stops an edit.
    """

    if safety_block_stands(ledger, trusted_plan_required=edit):
        return PLANNER_SAFETY_BLOCKED
    fresh = [item for item in ledger.planner_attempts if item.attempt is PlannerAttemptKind.FRESH]
    return PLANNER_IDENTITY_MISSING if any(_failed_locally(item) for item in fresh) else None


def _fresh_call_without_reply(item: PlannerAttemptEvidence) -> bool:
    """A fresh call the provider gave no reply to: it says nothing about the replies before it.

    The planner asks fresh only after a received reply left no plan, so without this the extra
    call would turn a job that goes on without a plan into a stopped one. A call that failed on
    this machine is not one of these (:func:`fresh_call_stop`).
    """

    return (
        item.attempt is PlannerAttemptKind.FRESH
        and item.response_sha256 is None
        and item.outcome in _REPLY_LESS_OUTCOMES
        and not _failed_locally(item)
    )


def edit_reply_unusable(ledger: RequirementLedger, original: PromptEnvelope) -> bool:
    """Decision 1066: the planner replied to this exact prompt and no reply holds a usable plan.

    Fail closed: an attempt must exist, every attempt must have received a reply and ended in a
    listed way with no provider refusal, and the reply must hold no question for the user and no
    operation the planner refused. An outage returns a ledger too, with a reply-less attempt, so
    one such attempt anywhere in the chain keeps the planner's own stop, except a fresh call the
    provider did not answer, which is only made after a reply already proved unusable. A call the
    overall deadline cut off records no attempt, only the ledger's deadline diagnostic, so that
    refuses too (the merged planner names it in its outcome, which its caller checks). It proves
    only that no plan exists, never what the user asked for.
    """

    attempts = ledger.planner_attempts
    return (
        _plain_unplanned_ledger(ledger, original)
        and all(item.code != DEADLINE_DIAGNOSTIC for item in ledger.diagnostics)
        and 0 < len(attempts) <= MAX_EVIDENCE_ATTEMPTS
        and all(
            _fresh_call_without_reply(item)
            or (
                item.outcome in _UNUSABLE_OUTCOMES
                and item.response_sha256 is not None
                and item.provider_refusal_stage is None
                and item.provider_refusal_code is None
            )
            for item in attempts
        )
        and ledger.clarification is None
        and operation_issue_from_attempts(attempts) is None
    )


def local_planner_overrun_admissible(descriptor: PlannerProviderDescriptor) -> bool:
    """Decision 1050 A3: a planning-stage overrun may admit the original prompt only for a local
    planner. A cloud call cut off by the stage is unsettled (and may still be billed)."""

    return _local_descriptor(descriptor, _UNAVAILABLE_MODES)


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
    configured planner decides whether to include its SOURCE image in the request; a job
    without one plans from text under either ``include_source_image`` value. The caller
    checks first that an edit job still has its image.
    The returned ledger may be untrusted (see :func:`is_trusted_generation_ledger`); the
    caller owns the ``ledger_untrusted`` cap and must skip retrieval and enhancement
    for such a ledger. This function never upgrades or hides that status.

    ``escalation_job_id`` is the generation job's id, shared with the enhancer and
    acceptance (decision 236); a service with Claude escalation refuses ``None``.

    Raises:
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
        if attempt.local_reply_bound:
            # Decision 1050: a local digest binding, labelled as such (no third-party proof).
            item["local_reply_bound"] = True
            item["runtime_revision"] = attempt.runtime_revision
            item["artifact_identity_sha256"] = attempt.artifact_identity_sha256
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

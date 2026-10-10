"""Text-only requirement planning for the generation route (R-206).

Generation has no SOURCE canvas, so planning reads the user's original prompt alone.
The orchestrator calls :func:`plan_generation_prompt` once per job and passes the
returned frozen ledger object to retrieval, enhancement, acceptance and correction;
no later stage plans again. Requirements come only from the original prompt: the
enhanced prompt is never given to this planner call.
"""

from __future__ import annotations

from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptRole
from image_correction.requirement_ledger import CoverageVerdict, LedgerStatus, RequirementLedger
from image_correction.requirement_planner import (
    RequirementPlannerService,
    RequirementPlanningInvocation,
)


class GenerationPlanningError(RuntimeError):
    """The planner returned a ledger that is not bound to the submitted original prompt."""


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


async def plan_generation_prompt(
    service: RequirementPlannerService,
    *,
    request_id: str,
    original_prompt: str,
    allow_cloud: bool,
    escalation_job_id: str | None = None,
) -> RequirementLedger:
    """Plan one generation job from its original prompt, with one planner service call.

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
    original = build_verified_prompt_envelope(
        request_id=request_id,
        role=PromptRole.ORIGINAL,
        raw_content=original_prompt,
        evidence=None,
    )
    invocation = RequirementPlanningInvocation(
        request_id=request_id,
        allow_cloud=allow_cloud,
        original_prompt=original,
        enhanced_prompt=None,
        source_image=None,
        escalation_job_id=escalation_job_id,
    )
    ledger = (await service.plan(invocation)).ledger
    # A self-consistent ledger is not authority: it must name this exact prompt and carry
    # no enhanced-prompt identity, or later stages would verify the wrong obligations.
    if (
        ledger.original_prompt_id != original.prompt_id
        or ledger.original_prompt_sha256 != original.sha256
        or ledger.enhanced_prompt_id is not None
    ):
        raise GenerationPlanningError("planner ledger is not bound to the original prompt")
    return ledger

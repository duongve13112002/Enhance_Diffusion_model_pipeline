"""Same-editor edit rounds (decision 282c): edit, verify, re-edit only the failed part."""

from __future__ import annotations

import time
from collections.abc import Callable, Collection
from dataclasses import replace
from typing import TYPE_CHECKING

from image_correction.audit_plan import RequirementStatus
from image_correction.auto_references import PreparedAutoReferences
from image_correction.config import ResolvedRuntimeSettings
from image_correction.correction_composition import ReviewedCorrectionComposer
from image_correction.correction_pipeline import (
    CorrectionPipelineResult,
    PipelineStatus,
    editor_placed_settled,
)
from image_correction.edit_round_reasons import (
    EDIT_ROUNDS_EXHAUSTED,
    ROUND_KEEP_UNCHANGED_OFF,
    ROUND_SCOPE_UNSUPPORTED,
    ROUNDS_DEADLINE_UNAVAILABLE,
    ROUNDS_NOT_APPLICABLE_RESIZED,
)
from image_correction.reference_multipass import ReferencePass, ReferencePassExecution
from image_correction.reference_pass_execution import (
    EDIT_ROUND_PHASE,
    EDIT_ROUND_WHOLE_PHASE,
    _persist_pass,
    keep_unchanged_off_refused,
)
from image_correction.region_scope import narrowed_plan
from image_correction.reviewed_authorizations import (
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
)
from image_correction.support_assembly import SupportAssemblyRequest, effective_reference_ids

if TYPE_CHECKING:
    from image_correction.correction_api import ReviewedCorrectionBinding

# Fail-closed allowlist: only a technically clean candidate whose sole defect is a
# mandatory requirement the verifier saw as violated is re-edited. Preservation
# failures, blocking issues, structural verdicts and unknowns stop the loop.
RETRYABLE_REASON_CODES = frozenset({"mandatory_visual_failure", "mandatory_requirement_failed"})
EDIT_ROUND_PREFIX = "edit-round-"


def effective_edit_rounds(
    support: SupportAssemblyRequest, resolved: ResolvedRuntimeSettings
) -> int:
    return resolve_edit_rounds(
        support.policy.max_edit_rounds, resolved.settings.execution.max_edit_rounds
    )


def resolve_edit_rounds(requested: int | None, deployment: int) -> int:
    """The request value when set, else the deployment maximum; larger values are refused."""

    if requested is None:
        return deployment
    if requested > deployment:
        raise ValueError("request max_edit_rounds exceeds the deployment maximum")
    return requested


def violated_requirement_ids(
    result: CorrectionPipelineResult, binding: ReviewedCorrectionBinding
) -> frozenset[str]:
    """Mandatory applicable requirements the result gate counted as violated."""

    if result.visual_report is None:
        return frozenset()
    trusted = {item.requirement_id: item for item in binding.work.requirements}
    return frozenset(
        check.requirement_id
        for check in result.visual_report.payload.checks
        if check.status is RequirementStatus.VIOLATED
        and check.requirement_id in trusted
        and trusted[check.requirement_id].mandatory
        and trusted[check.requirement_id].applicable
    )


def round_scope(
    result: CorrectionPipelineResult,
    binding: ReviewedCorrectionBinding,
    support: SupportAssemblyRequest,
    ordinal: int,
) -> ReferencePass | None:
    """The plan edits owning every violated requirement; None when the scope is not exact."""

    if not retry_shaped(result) or result.multipass or result.sent_resize is not None:
        return None
    violated = violated_requirement_ids(result, binding)
    # B4a: a dropped edit owns nothing, so a violated dropped requirement has no owner and the
    # round stops; the dropped edit's instruction is never re-sent.
    plan = narrowed_plan(support.reviewed_plan.plan, binding.work.dropped_edit_ids)
    owners = tuple(edit for edit in plan.edits if violated & set(edit.requirement_ids))
    owned = {value for edit in owners for value in edit.requirement_ids}
    if not violated or not violated.issubset(owned):
        return None
    effective = effective_reference_ids(support)
    references = tuple(
        dict.fromkeys(reference_id for edit in owners for reference_id in effective[edit.id])
    )
    return ReferencePass(
        object_id=f"{EDIT_ROUND_PREFIX}{ordinal}",
        edit_ids=tuple(edit.id for edit in owners),
        reference_ids=references,
        omitted_reference_ids=(),
    )


def round_skip_reason(
    result: CorrectionPipelineResult,
    binding: ReviewedCorrectionBinding,
    support: SupportAssemblyRequest,
    *,
    within: Collection[str] | None = None,
) -> str | None:
    """Why a retry-shaped result gets no round; None when it is not retry-shaped or one applies.

    A resized send has no source chain at the original geometry (the round validator binds
    each round to the previous final), and an inexact scope would re-edit an unowned or
    already satisfied requirement; both stop by name, never silently. ``within`` limits the
    owning edits to one multipass pass, so a lost earlier kind is an inexact scope too.
    """

    if not retry_shaped(result):
        return None
    if result.sent_resize is not None:
        return ROUNDS_NOT_APPLICABLE_RESIZED
    owners = round_scope(result, binding, support, 2)
    if owners is None or (within is not None and not set(owners.edit_ids).issubset(within)):
        return ROUND_SCOPE_UNSUPPORTED
    return None


def run_edit_rounds(
    *,
    first: CorrectionPipelineResult,
    first_binding: ReviewedCorrectionBinding,
    auto_references: PreparedAutoReferences | None,
    composer: ReviewedCorrectionComposer,
    registry: ReviewedExecutionRegistry,
    authorization: ReviewedExecutionAuthorization,
    resolved: ResolvedRuntimeSettings,
    support: SupportAssemblyRequest,
    deadline_monotonic: float,
    cancelled: Callable[[], bool],
    select_transport_source: Callable[[bytes, float], None],
    single_pass_user_references: bool = False,
) -> CorrectionPipelineResult:
    """Re-edit the failed edits with the same route until they pass or rounds run out.

    Every round starts from the previous final, protects already-satisfied requirements,
    keeps technical verification against the original source over the union of all
    round masks, and a passing round is re-verified against the whole request.
    """

    if not retry_shaped(first):
        return first
    if first.dropped_edit_ids and support.dropped_edit_ids is None:
        # Every later round carries the first round's drop scope (B4a).
        support = replace(support, dropped_edit_ids=first.dropped_edit_ids)
    max_rounds = effective_edit_rounds(support, resolved)
    if max_rounds == 1:
        # Rounds are off by configuration; nothing is skipped.
        return first
    skipped = round_skip_reason(first, first_binding, support)
    if skipped is not None:
        return _with_reason(first, skipped)
    if (
        single_pass_user_references
        or auto_references is not None
        or first.auto_references is not None
    ):
        # A new pass needs its own approved user roster and source, or a new automatic
        # reference identity judgement. This loop carries neither authority.
        return _with_reason(first, ROUND_SCOPE_UNSUPPORTED)
    placement_authority = registry.resolve_placement(
        authorization.job_id, actor_id=authorization.actor_id
    )
    _persist_pass(registry, first, 1, phase=EDIT_ROUND_PHASE)
    results = [first]
    bindings = [first_binding]
    masks = [_support_mask(first, first_binding)]
    current = first
    for ordinal in range(2, max_rounds + 1):
        scope = round_scope(current, bindings[-1], support, ordinal)
        if scope is None:
            skipped = round_skip_reason(current, bindings[-1], support)
            return _chain(current if skipped is None else _with_reason(current, skipped), results)
        if cancelled():
            return _chain(
                current.model_copy(
                    update={
                        "status": PipelineStatus.CANCELLED,
                        "reason_codes": ("edit_rounds_cancelled",),
                        "final_decision": None,
                    }
                ),
                results,
            )
        if time.monotonic() >= deadline_monotonic:
            return _chain(_with_reason(current, ROUNDS_DEADLINE_UNAVAILABLE), results)
        previous = current.final_candidate
        assert previous is not None
        select_transport_source(previous.data, deadline_monotonic)
        support_remaining = deadline_monotonic - time.monotonic()
        if support_remaining <= 0:
            return _chain(_with_reason(current, ROUNDS_DEADLINE_UNAVAILABLE), results)
        binding = composer.compose(
            authorization.authorization_id,
            replace(
                support,
                sam_timeout_seconds=min(support.sam_timeout_seconds, support_remaining),
                deadline_monotonic=deadline_monotonic,
            ),
            external_cancel_requested=cancelled,
            placement_authority=placement_authority,
            reference_pass=ReferencePassExecution(
                scope,
                ordinal,
                previous,
                frozenset(),
                tuple(mask for mask in masks if mask is not None),
            ),
        )
        work = binding.work.model_copy(update={"deadline_monotonic": deadline_monotonic})
        edited = binding.runner(work)
        if keep_unchanged_off_refused(edited):
            # Nothing was sent: the earlier round's picture stays the answer, with the reason.
            return _chain(_with_reason(current, ROUND_KEEP_UNCHANGED_OFF), results)
        current = edited
        _persist_pass(registry, current, ordinal, phase=EDIT_ROUND_PHASE)
        results.append(current)
        bindings.append(binding)
        masks.append(_support_mask(current, binding))
        # An editor-placed round left only with its unverifiable exterior is otherwise clean,
        # so like a passing round it needs the whole-request check (decisions 282c, 291a).
        if current.status is PipelineStatus.PASSED_AUTOMATED_CHECKS or editor_placed_settled(
            current
        ):
            whole = _verify_whole(current, bindings, first_binding, registry, deadline_monotonic)
            if retry_shaped(whole):
                # A whole-request failure has no round scope the loop owns: named stop.
                whole = _with_reason(whole, ROUND_SCOPE_UNSUPPORTED)
            return _chain(whole, results)
    if round_scope(current, bindings[-1], support, max_rounds + 1) is not None:
        current = _with_reason(current, EDIT_ROUNDS_EXHAUSTED)
    elif (skipped := round_skip_reason(current, bindings[-1], support)) is not None:
        current = _with_reason(current, skipped)
    return _chain(current, results)


def _verify_whole(
    result: CorrectionPipelineResult,
    bindings: list[ReviewedCorrectionBinding],
    first_binding: ReviewedCorrectionBinding,
    registry: ReviewedExecutionRegistry,
    deadline_monotonic: float,
) -> CorrectionPipelineResult:
    """One whole-request check of the delivered final over every region and reference."""

    terminal = bindings[-1]
    execution = terminal.work._reference_pass
    if execution is None or terminal.whole_verifier is None:
        raise ValueError("an edit round has no whole-request verifier")
    whole_work = terminal.work.model_copy(update={"deadline_monotonic": deadline_monotonic})
    whole_work._reference_pass = replace(
        execution,
        whole_regions=tuple(
            {
                region.region_id: region
                for binding in bindings
                if binding.work.edit_request is not None
                for region in binding.work.edit_request.regions
            }.values()
        ),
    )
    references = (
        ()
        if first_binding.work.edit_request is None
        else first_binding.work.edit_request.references
    )
    whole = terminal.whole_verifier(whole_work, result, references)
    _persist_pass(registry, whole, execution.ordinal, phase=EDIT_ROUND_WHOLE_PHASE)
    return whole


def _support_mask(
    result: CorrectionPipelineResult, binding: ReviewedCorrectionBinding
) -> bytes | None:
    return (
        result.composite.support_mask_png
        if result.composite is not None
        else binding.work.diagnostic_support_mask_png
    )


def retry_shaped(result: CorrectionPipelineResult) -> bool:
    """A technically clean candidate whose only defect is a violated mandatory requirement."""

    return (
        result.status is PipelineStatus.NOT_COMPLETED
        and set(result.reason_codes) == RETRYABLE_REASON_CODES
        and result.final_candidate is not None
        and result.technical_report is not None
    )


def _with_reason(result: CorrectionPipelineResult, code: str) -> CorrectionPipelineResult:
    return result.model_copy(
        update={"reason_codes": tuple(dict.fromkeys((*result.reason_codes, code)))}
    )


def _chain(
    result: CorrectionPipelineResult, rounds: list[CorrectionPipelineResult]
) -> CorrectionPipelineResult:
    if len(rounds) < 2:
        # Stopped before any re-edit: the first round alone is the terminal evidence.
        return result
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    fields["edit_rounds"] = tuple(rounds)
    # Construction re-runs every validator, including the round source chain.
    return CorrectionPipelineResult(**fields)

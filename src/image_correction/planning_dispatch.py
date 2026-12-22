"""Planning-incomplete edit dispatch (decision 1048): closed admission logic and its records.

An automatic edit job that stops in planning may still reach the editor once, labelled
unverified (gate G40), on one of two paths, each behind its own profile key:

- Path A (``correction.planning_dispatch.after_open_questions``): a trusted plan whose only stop
  is ``audit_plan_open_questions`` with observed violated rows (branch (a) of the reconciliation),
  an edit set equal to the violated set and at least one planned edit.
- Path B (``correction.planning_dispatch.unplanned_with_user_scope``): no usable plan; the job
  carries exactly one user scope (a reverified user mask, or a request-level global grant) and is
  sent once as an ``UnplannedEditDispatch`` built from the user's own instruction.

This module holds only pure decisions and records. Every predicate is a function of typed facts
and closed reason codes and returns exactly one closed code: the admitted dispatch reason or the
first refusal. The invariant is fail closed: an editor call may happen only when the predicate
returns an admitted reason; a wrong-typed (missing) fact, an unknown code or an extra reason
refuses. Nothing here sends a request, reads a store or changes a job.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from typing import Annotated, Final, Literal, Self

from pydantic import (
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    StringConstraints,
    ValidationError,
    model_validator,
)

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext, Recommendation
from image_correction.best_effort_edit import PROVIDER_FAILURE_AUDIT_CODES
from image_correction.contracts import ContractModel, RegistryId, Sha256Digest
from image_correction.deliverable_label import (
    REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
    REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
    REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
    REASON_TOKEN,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_reconciliation import (
    PLAN_OPEN_QUESTIONS_REASON,
    ObservationReconciliation,
    ReconciliationOutcome,
    reconcile_audit_plan,
)

# Protocol-bound: the automatic gate of every planning dispatch (``automatic_review``).
PLANNING_DISPATCH_GATE: Final = "G40"
# Protocol-bound: the profile keys a dispatch record names (``config.CorrectionSettings``).
KEY_AFTER_OPEN_QUESTIONS: Final = "correction.planning_dispatch.after_open_questions"
KEY_UNPLANNED_WITH_USER_SCOPE: Final = "correction.planning_dispatch.unplanned_with_user_scope"
# Safety-bound (decision 1048 Q5): a dispatch reaches the editor at most once (first eligible
# route, one round, no route fallback, no re-send of an ambiguous call). Not a profile value.
MAX_EDITOR_DISPATCHES: Final = 1

# Protocol-bound path and scope identifiers of the records.
PATH_OPEN_QUESTIONS: Final = "open_questions"
PATH_UNPLANNED: Final = "unplanned_user_scope"
SCOPE_USER_MASK: Final = "user_mask"
SCOPE_GLOBAL_EDIT: Final = "global_edit"
# Protocol-bound first-stop stages: whether the job stopped before the audit call was made, or at
# or after it (set structurally by the correction gate, never derived from a code).
FirstStopStage = Literal["planner_stage", "audit_stage"]
STAGE_PLANNER: Final[FirstStopStage] = "planner_stage"
STAGE_AUDIT: Final[FirstStopStage] = "audit_stage"

# Path A trigger (decisions 1048 Q1, Q2): exactly this reason tuple, nothing else beside it.
OPEN_QUESTION_TRIGGER: Final[tuple[str, ...]] = (PLAN_OPEN_QUESTIONS_REASON,)
# Path B triggers (Q1: ``planner_incomplete`` belongs here). Identity and binding stops
# (``planner_identity_mismatch``, ``reconciliation_missing``, ``reconciliation_mismatch``) are
# deliberately absent: they keep stopping.
UNPLANNED_TRIGGERS: Final[frozenset[str]] = frozenset(
    {
        "planner_execution_failed",
        "planner_incomplete",
        "audit_execution_failed",
        "audit_execution_invalid",
        "audit_plan_invalid",
    }
)
# Protocol-bound detail prefixes the correction gate adds beside a trigger.
AUDIT_ERROR_PREFIX: Final = "audit_error:"
AUDIT_REPLY_PREFIX: Final = "audit_reply:"
MERGED_UNAVAILABLE_PREFIX: Final = "merged_vlm_unavailable:"
# Protocol-bound: the audit error codes of a reply that arrived but failed validation (the codes
# ``audit_service`` pairs with an ``audit_reply:`` detail, plus the plan-assembly failure). Pinned
# against ``audit_service`` by a test, so drift there fails a test here.
REPLY_FAILURE_AUDIT_CODES: Final[frozenset[str]] = frozenset(
    {
        "response_validation_failed",
        "repair_validation_failed",
        "repair_prompt_failed",
        "unrepairable_response",
        "invalid_repair_response",
        "observation-audit-plan-invalid",
    }
)
# The triggers that may carry a merged-VLM detail (a failed merged call is a failed planning step).
_MERGED_DETAIL_TRIGGERS: Final[frozenset[str]] = frozenset(
    {"planner_execution_failed", "planner_incomplete"}
)

# Protocol-bound refusal codes (``planning_dispatch_<cause>``), kept beside G01 by the callers.
REFUSED_FACT_MISSING: Final = "planning_dispatch_fact_missing"
REFUSED_DISABLED: Final = "planning_dispatch_disabled"
REFUSED_NOT_AUTOMATIC: Final = "planning_dispatch_not_automatic"
REFUSED_JOB_NOT_PLANNING: Final = "planning_dispatch_job_not_planning"
REFUSED_CANCELLED: Final = "planning_dispatch_cancelled"
REFUSED_DEADLINE: Final = "planning_dispatch_deadline_expired"
REFUSED_TRIGGER: Final = "planning_dispatch_trigger_not_allowed"
REFUSED_LEDGER_UNTRUSTED: Final = "planning_dispatch_ledger_untrusted"
REFUSED_LEDGER_UNBOUND: Final = "planning_dispatch_ledger_unbound"
REFUSED_AUDIT_UNBOUND: Final = "planning_dispatch_audit_unbound"
REFUSED_NO_VIOLATION: Final = "planning_dispatch_no_violation"
REFUSED_EDIT_SET_MISMATCH: Final = "planning_dispatch_edit_set_mismatch"
REFUSED_PREDICATE_PARTICIPANT: Final = "planning_dispatch_predicate_participant"
REFUSED_PLAN_NOT_REVIEW: Final = "planning_dispatch_plan_not_review"
REFUSED_PLAN_WITHOUT_EDITS: Final = "planning_dispatch_plan_without_edits"
REFUSED_RETRIEVAL_PENDING: Final = "planning_dispatch_retrieval_pending"
REFUSED_UNVERIFIABLE: Final = "planning_dispatch_unverifiable_requirement"
REFUSED_KNOWLEDGE_UNRESOLVED: Final = "planning_dispatch_knowledge_unresolved"
REFUSED_PLACEMENT: Final = "planning_dispatch_placement"
REFUSED_PLAN_INVALID: Final = "planning_dispatch_plan_invalid"
REFUSED_REQUEST_UNREADABLE: Final = "planning_dispatch_request_unreadable"
REFUSED_NOT_SEMANTIC: Final = "planning_dispatch_not_semantic"
REFUSED_REFERENCES_NEED_PLAN: Final = "planning_dispatch_references_need_plan"
REFUSED_TEXT_EXPECTATION: Final = "planning_dispatch_text_expectation"
REFUSED_SCOPE_MISSING: Final = "planning_dispatch_scope_missing"
REFUSED_SCOPE_AMBIGUOUS: Final = "planning_dispatch_scope_ambiguous"
REFUSED_MASK_INVALID: Final = "planning_dispatch_mask_invalid"
REFUSED_GLOBAL_NOT_PERMITTED: Final = "planning_dispatch_global_not_permitted"
REFUSED_CHANGE_KIND_UNPROVEN: Final = "planning_dispatch_change_kind_unproven"
REFUSED_NO_ROUTE: Final = "planning_dispatch_no_route"
REFUSED_MASK_UNSUPPORTED: Final = "planning_dispatch_mask_unsupported"
REFUSED_GLOBAL_UNSUPPORTED: Final = "planning_dispatch_global_unsupported"
REFUSED_CLOUD_NOT_ALLOWED: Final = "planning_dispatch_cloud_not_allowed"
REFUSED_CLOUD_BUDGET: Final = "planning_dispatch_cloud_budget_exhausted"
REFUSED_PROMPT_UNFIT: Final = "planning_dispatch_prompt_unfit"
# Path A (T2): the job request digest the gate was given differs from the stored job's, or none
# was given; the gate's automatic-reference stage is on (its synthesis would re-plan the derived
# plan and re-bind the audit receipt, which a dispatch never does); the route cannot cap its
# attempt at one editor call; a second editor call of one dispatch attempt was refused.
REFUSED_REQUEST_UNBOUND: Final = "planning_dispatch_request_unbound"
REFUSED_AUTO_REFERENCES: Final = "planning_dispatch_auto_references"
REFUSED_SINGLE_DISPATCH_UNSUPPORTED: Final = "planning_dispatch_single_call_unsupported"
REFUSED_SECOND_DISPATCH: Final = "planning_dispatch_second_call_refused"

OPEN_QUESTION_REFUSALS: Final[frozenset[str]] = frozenset(
    {
        REFUSED_FACT_MISSING,
        REFUSED_DISABLED,
        REFUSED_NOT_AUTOMATIC,
        REFUSED_JOB_NOT_PLANNING,
        REFUSED_CANCELLED,
        REFUSED_DEADLINE,
        REFUSED_LEDGER_UNTRUSTED,
        REFUSED_LEDGER_UNBOUND,
        REFUSED_AUDIT_UNBOUND,
        REFUSED_TRIGGER,
        REFUSED_NO_VIOLATION,
        REFUSED_EDIT_SET_MISMATCH,
        REFUSED_PREDICATE_PARTICIPANT,
        REFUSED_PLAN_NOT_REVIEW,
        REFUSED_PLAN_WITHOUT_EDITS,
        REFUSED_RETRIEVAL_PENDING,
        REFUSED_UNVERIFIABLE,
        REFUSED_KNOWLEDGE_UNRESOLVED,
        REFUSED_PLACEMENT,
    }
)
UNPLANNED_REFUSALS: Final[frozenset[str]] = frozenset(
    {
        REFUSED_FACT_MISSING,
        REFUSED_DISABLED,
        REFUSED_NOT_AUTOMATIC,
        REFUSED_JOB_NOT_PLANNING,
        REFUSED_CANCELLED,
        REFUSED_DEADLINE,
        REFUSED_TRIGGER,
        REFUSED_REQUEST_UNREADABLE,
        REFUSED_NOT_SEMANTIC,
        REFUSED_REFERENCES_NEED_PLAN,
        REFUSED_PLACEMENT,
        REFUSED_TEXT_EXPECTATION,
        REFUSED_SCOPE_MISSING,
        REFUSED_SCOPE_AMBIGUOUS,
        REFUSED_MASK_INVALID,
        REFUSED_GLOBAL_NOT_PERMITTED,
        REFUSED_CHANGE_KIND_UNPROVEN,
        REFUSED_NO_ROUTE,
        REFUSED_MASK_UNSUPPORTED,
        REFUSED_GLOBAL_UNSUPPORTED,
        REFUSED_CLOUD_NOT_ALLOWED,
        REFUSED_CLOUD_BUDGET,
        REFUSED_PROMPT_UNFIT,
    }
)
# Every refusal code a caller may record, including the derived-plan, binding and route refusals
# of path A (T2).
REFUSAL_CODES: Final[frozenset[str]] = (
    OPEN_QUESTION_REFUSALS
    | UNPLANNED_REFUSALS
    | {
        REFUSED_PLAN_INVALID,
        REFUSED_REQUEST_UNBOUND,
        REFUSED_AUTO_REFERENCES,
        REFUSED_SINGLE_DISPATCH_UNSUPPORTED,
        REFUSED_SECOND_DISPATCH,
    }
)
DISPATCH_REASONS: Final[frozenset[str]] = frozenset(
    {
        REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
        REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
        REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
    }
)
# Protocol-bound domain tag of the descriptor's canonical bytes and the plan id prefix and width.
UNPLANNED_DESCRIPTOR_SCHEMA: Final = "planning-unplanned-dispatch-v1"
UNPLANNED_PLAN_ID_PREFIX: Final = "unplanned-"
UNPLANNED_PLAN_ID_DIGEST_CHARS: Final = 24


@dataclass(frozen=True, slots=True)
class DispatchDecision:
    """One closed code: the admitted dispatch reason, or the first refusal."""

    code: str

    @property
    def admitted(self) -> bool:
        return self.code in DISPATCH_REASONS


@dataclass(frozen=True, slots=True)
class OpenQuestionFacts:
    """Path A facts, each read by the caller from validated job, ledger, audit and plan state."""

    enabled: bool
    # The job is frozen ``automatic`` and the profile review mode is ``automatic``.
    automatic: bool
    planning: bool
    cancel_requested: bool
    deadline_expired: bool
    # COMPLETE, TRUSTED and not upgraded.
    ledger_trusted: bool
    # Bound to the invocation (or, for a prior ledger, to the request).
    ledger_bound: bool
    # Valid ``AuditExecution``, reconciliation present and equal to the recomputed one, the
    # comparison bound.
    audit_bound: bool
    reconciliation_edit: bool
    reason_codes: tuple[str, ...]
    violated_ids: frozenset[str]
    edit_requirement_ids: frozenset[str]
    predicate_only_ids: frozenset[str]
    recommendation_edit: bool
    plan_review: bool
    plan_edit_count: int
    retrieval_request_count: int
    unverifiable_requirement: bool
    knowledge_unresolved: bool
    placement_proposal: bool
    placement_review_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class UnplannedFacts:
    """Path B facts, each read by the caller from validated job, request, policy and route state."""

    enabled: bool
    automatic: bool
    planning: bool
    cancel_requested: bool
    deadline_expired: bool
    reason_codes: tuple[str, ...]
    # Path A's facts show branch (a) with an empty edit set (``open_questions_need_unplanned``).
    open_questions_without_edits: bool
    request_readable: bool
    semantic_preservation: bool
    # Explicit reference ids, a reference bundle or user references.
    carries_references: bool
    placement_job: bool
    # Expected text or a strict or lenient text mode.
    text_expectation: bool
    user_mask_count: int
    user_mask_reverified: bool
    user_mask_empty: bool
    user_mask_full_canvas: bool
    request_global_grant: bool
    deployment_global_grant: bool
    whole_image_ceiling_entry: bool
    # Q3 (still with the user): the one named input of the change-kind rule. The caller computes
    # it with ``unplanned_change_kinds_proven`` (the fail-closed form) unless the user decides
    # otherwise; swapping the rule changes only how this fact is computed.
    change_kinds_proven: bool
    # The first eligible route of the chain: production, not evaluation-only, not editor-placed
    # only, qualified for the dispatch's mask transport.
    route_found: bool
    route_mask_free: bool
    route_global_eligible: bool
    route_cloud_boundary: bool
    allow_cloud: bool
    cloud_editor_calls_remaining: int
    # The instruction fits the route's prompt budget untruncated.
    prompt_fits: bool


def _typed(facts: OpenQuestionFacts | UnplannedFacts) -> bool:
    """Whether every fact has exactly its declared runtime type (``None`` is a missing fact)."""

    for item in fields(facts):
        value = getattr(facts, item.name)
        declared = item.type
        if declared == "bool":
            ok = type(value) is bool
        elif declared == "int":
            ok = type(value) is int and value >= 0
        elif declared == "tuple[str, ...]":
            ok = type(value) is tuple and all(type(code) is str for code in value)
        elif declared == "frozenset[str]":
            ok = type(value) is frozenset and all(type(code) is str for code in value)
        else:  # pragma: no cover - a new fact type must be added here first
            ok = False
        if not ok:
            return False
    return True


def admit_open_questions(facts: OpenQuestionFacts) -> DispatchDecision:
    """Path A admission: admitted only for branch (a) of a trusted, bound, open-question stop."""

    if not isinstance(facts, OpenQuestionFacts) or not _typed(facts):
        return DispatchDecision(REFUSED_FACT_MISSING)
    if not facts.enabled:
        return DispatchDecision(REFUSED_DISABLED)
    common = _job_refusal(facts)
    if common is not None:
        return DispatchDecision(common)
    if not facts.ledger_trusted:
        return DispatchDecision(REFUSED_LEDGER_UNTRUSTED)
    if not facts.ledger_bound:
        return DispatchDecision(REFUSED_LEDGER_UNBOUND)
    if not facts.audit_bound:
        return DispatchDecision(REFUSED_AUDIT_UNBOUND)
    if (
        facts.reconciliation_edit
        or facts.recommendation_edit
        or facts.reason_codes != OPEN_QUESTION_TRIGGER
    ):
        return DispatchDecision(REFUSED_TRIGGER)
    if not facts.violated_ids:
        # Branch (b): nothing observed violated; an edit would widen the scope (Q2).
        return DispatchDecision(REFUSED_NO_VIOLATION)
    if facts.edit_requirement_ids != facts.violated_ids:
        return DispatchDecision(REFUSED_EDIT_SET_MISMATCH)
    if facts.violated_ids & facts.predicate_only_ids:
        return DispatchDecision(REFUSED_PREDICATE_PARTICIPANT)
    if not facts.plan_review:
        return DispatchDecision(REFUSED_PLAN_NOT_REVIEW)
    if facts.plan_edit_count < 1:
        return DispatchDecision(REFUSED_PLAN_WITHOUT_EDITS)
    if facts.retrieval_request_count != 0:
        return DispatchDecision(REFUSED_RETRIEVAL_PENDING)
    if facts.unverifiable_requirement:
        return DispatchDecision(REFUSED_UNVERIFIABLE)
    if facts.knowledge_unresolved:
        return DispatchDecision(REFUSED_KNOWLEDGE_UNRESOLVED)
    if facts.placement_proposal or facts.placement_review_codes:
        return DispatchDecision(REFUSED_PLACEMENT)
    return DispatchDecision(REASON_PLANNING_DISPATCH_OPEN_QUESTIONS)


def derive_open_question_plan(
    plan: AuditPlan,
    ledger: RequirementLedger,
    *,
    context: AuditPlanValidationContext,
    reference_comparison: bool,
) -> tuple[AuditPlan, ObservationReconciliation] | None:
    """Path A's EDIT plan: the model's REVIEW plan with only ``recommendation`` and
    ``open_questions`` changed, else ``None`` (fail closed).

    The derived plan is validated again from its JSON form with the audit's own trusted context
    (every ``AuditPlan`` validator runs: an EDIT plan must bind every violated row and carry no
    retrieval request); its dump must equal the model plan's in every other field (so no edit,
    region, requirement, reference or preservation item changes), and it must reconcile against
    the ledger to an authorized EDIT. No prompt count grant is carried over: a grant binds the
    model plan's digest, so a count edit keeps its stop.
    """

    if (
        not isinstance(plan, AuditPlan)
        or not isinstance(ledger, RequirementLedger)
        or not isinstance(context, AuditPlanValidationContext)
        or type(reference_comparison) is not bool
        or plan.recommendation is not Recommendation.REVIEW
    ):
        return None
    original = plan.model_dump(mode="json")
    payload = {**original, "recommendation": Recommendation.EDIT.value, "open_questions": []}
    try:
        derived = AuditPlan.validate_payload(payload, context=context)
    except (ValidationError, ValueError, TypeError):
        return None
    # The validated plan must dump to exactly the model plan with only those two fields changed:
    # no validator may have normalised, dropped or added anything else.
    if (
        derived.model_dump(mode="json") != payload
        or derived.recommendation is not Recommendation.EDIT
        or derived.open_questions
    ):
        return None
    reconciliation = reconcile_audit_plan(
        ledger, derived, reference_comparison=reference_comparison
    )
    if (
        reconciliation.outcome is not ReconciliationOutcome.EDIT
        or not reconciliation.edit_authorized
    ):
        return None
    return derived, reconciliation


def open_questions_need_unplanned(facts: OpenQuestionFacts) -> bool:
    """Whether path A's facts show branch (a) whose plan has no edit to send (Q2).

    Read with path A's key treated as on, so the two keys stay independent: only the empty edit
    set keeps path A from admitting the stop, and path B may then take it with a user scope.
    """

    if not isinstance(facts, OpenQuestionFacts):
        return False
    return admit_open_questions(replace(facts, enabled=True)).code == REFUSED_PLAN_WITHOUT_EDITS


def unplanned_trigger(
    reason_codes: Sequence[str], *, open_questions_without_edits: bool
) -> str | None:
    """The path B trigger of a stop, else ``None`` (fail closed).

    The first code is the trigger; every other code must be a detail the gate attaches to that
    trigger: ``audit_error:<provider failure code>``, or an ``audit_error:<reply failure code>``
    optionally paired with one ``audit_reply:<label>`` for ``audit_execution_failed``, and one
    ``merged_vlm_unavailable:<code>`` for the two planner triggers. Duplicates and anything else
    refuse.
    """

    if (
        type(reason_codes) is not tuple
        or not reason_codes
        or type(open_questions_without_edits) is not bool
    ):
        return None
    if not all(type(code) is str and REASON_TOKEN.fullmatch(code) for code in reason_codes):
        return None
    if len(set(reason_codes)) != len(reason_codes):
        return None
    trigger: str = reason_codes[0]
    details: tuple[str, ...] = reason_codes[1:]
    if trigger == PLAN_OPEN_QUESTIONS_REASON:
        return trigger if open_questions_without_edits and not details else None
    if trigger not in UNPLANNED_TRIGGERS:
        return None
    if trigger in _MERGED_DETAIL_TRIGGERS:
        merged = [code for code in details if _detail_tail(code, MERGED_UNAVAILABLE_PREFIX)]
        return trigger if len(merged) == len(details) and len(details) <= 1 else None
    if trigger != "audit_execution_failed":
        return trigger if not details else None
    errors = [code for code in details if _detail_tail(code, AUDIT_ERROR_PREFIX)]
    replies = [code for code in details if _detail_tail(code, AUDIT_REPLY_PREFIX)]
    if len(errors) != 1 or len(replies) > 1 or len(errors) + len(replies) != len(details):
        return None
    error_code = errors[0].removeprefix(AUDIT_ERROR_PREFIX)
    if error_code in PROVIDER_FAILURE_AUDIT_CODES and not replies:
        return trigger
    if error_code in REPLY_FAILURE_AUDIT_CODES:
        return trigger
    return None


def _detail_tail(code: str, prefix: str) -> bool:
    return code.startswith(prefix) and bool(code.removeprefix(prefix))


def unplanned_change_kinds_proven(
    granted: frozenset[str], ceiling_at_scope: frozenset[str]
) -> bool:
    """Q3, fail-closed form: path B may run only if the request grant covers every change kind the
    policy ceiling allows at the dispatch scope (``region`` for a mask, ``whole_image`` for global).

    Without a plan nothing proves which kind of change the editor will make, so a grant narrower
    than the ceiling refuses. An empty ceiling (nothing may change) refuses too.
    """

    if type(granted) is not frozenset or type(ceiling_at_scope) is not frozenset:
        return False
    return bool(ceiling_at_scope) and ceiling_at_scope <= granted


def admit_unplanned(facts: UnplannedFacts) -> DispatchDecision:
    """Path B admission: one user scope, no references, a proven change kind, one eligible route."""

    if not isinstance(facts, UnplannedFacts) or not _typed(facts):
        return DispatchDecision(REFUSED_FACT_MISSING)
    if not facts.enabled:
        return DispatchDecision(REFUSED_DISABLED)
    common = _job_refusal(facts)
    if common is not None:
        return DispatchDecision(common)
    if (
        unplanned_trigger(
            facts.reason_codes, open_questions_without_edits=facts.open_questions_without_edits
        )
        is None
    ):
        return DispatchDecision(REFUSED_TRIGGER)
    if not facts.request_readable:
        return DispatchDecision(REFUSED_REQUEST_UNREADABLE)
    if not facts.semantic_preservation:
        return DispatchDecision(REFUSED_NOT_SEMANTIC)
    if facts.carries_references:
        return DispatchDecision(REFUSED_REFERENCES_NEED_PLAN)
    if facts.placement_job:
        return DispatchDecision(REFUSED_PLACEMENT)
    if facts.text_expectation:
        return DispatchDecision(REFUSED_TEXT_EXPECTATION)
    mask = facts.user_mask_count > 0
    if mask and facts.request_global_grant:
        return DispatchDecision(REFUSED_SCOPE_AMBIGUOUS)
    if not mask and not facts.request_global_grant:
        return DispatchDecision(REFUSED_SCOPE_MISSING)
    if mask and (
        facts.user_mask_count != 1
        or not facts.user_mask_reverified
        or facts.user_mask_empty
        or facts.user_mask_full_canvas
    ):
        return DispatchDecision(REFUSED_MASK_INVALID)
    if not mask and not (facts.deployment_global_grant and facts.whole_image_ceiling_entry):
        return DispatchDecision(REFUSED_GLOBAL_NOT_PERMITTED)
    if not facts.change_kinds_proven:
        return DispatchDecision(REFUSED_CHANGE_KIND_UNPROVEN)
    if not facts.route_found:
        return DispatchDecision(REFUSED_NO_ROUTE)
    if mask and facts.route_mask_free:
        # Never drop the user's mask to fit a mask-free route.
        return DispatchDecision(REFUSED_MASK_UNSUPPORTED)
    if not mask and not facts.route_global_eligible:
        return DispatchDecision(REFUSED_GLOBAL_UNSUPPORTED)
    if facts.route_cloud_boundary and not facts.allow_cloud:
        return DispatchDecision(REFUSED_CLOUD_NOT_ALLOWED)
    if facts.route_cloud_boundary and facts.cloud_editor_calls_remaining < MAX_EDITOR_DISPATCHES:
        return DispatchDecision(REFUSED_CLOUD_BUDGET)
    if not facts.prompt_fits:
        return DispatchDecision(REFUSED_PROMPT_UNFIT)
    if mask:
        return DispatchDecision(REASON_PLANNING_DISPATCH_UNPLANNED_MASK)
    return DispatchDecision(REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL)


def _job_refusal(facts: OpenQuestionFacts | UnplannedFacts) -> str | None:
    """The shared job checks of both paths (as ``settle_without_plan`` makes them)."""

    if not facts.automatic:
        return REFUSED_NOT_AUTOMATIC
    if not facts.planning:
        return REFUSED_JOB_NOT_PLANNING
    if facts.cancel_requested:
        return REFUSED_CANCELLED
    if facts.deadline_expired:
        return REFUSED_DEADLINE
    return None


# The records reuse the wire-contract base (extra fields refused, frozen, inputs hidden in
# errors). It is not model-wide strict: stored readers re-validate ``json.loads`` dicts, whose
# arrays must still parse as tuples; scalar fields use the ``Strict*`` types instead. No record
# has a float field.
_RecordModel = ContractModel


ReasonCode = Annotated[StrictStr, StringConstraints(pattern=REASON_TOKEN.pattern)]


class PlanningFirstStop(_RecordModel):
    """Why an edit job stopped in planning (trace option 2), stored in its planning evidence.

    ``reasons`` are the stop's closed reason codes in the gate's order (never model or user
    text, never an open-question text); ``stage`` says whether the stop came before the audit call
    or at or after it, set by the gate where the audit call starts.
    """

    stage: FirstStopStage
    # The gate's own reason grammar (``RegistryId``), so every stop it can return is recordable.
    # No length cap of its own: on ``PreEditorOutcome`` it must equal the outcome's reason codes,
    # which that model already bounds.
    reasons: tuple[RegistryId, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_reasons(self) -> Self:
        if len(set(self.reasons)) != len(self.reasons):
            raise ValueError("first-stop reasons must be unique")
        return self


class UnplannedEditDispatch(_RecordModel):
    """The path B request identity: what one plan-less editor call is bound to.

    ``plan_sha256`` is the SHA-256 of ``canonical_bytes()``: the domain tag and every field except
    the instruction text, which is bound by ``instruction_sha256`` over its exact UTF-8 bytes. The
    instruction is kept exactly as given: never normalized, trimmed or re-encoded.
    """

    trigger: ReasonCode
    scope: Literal["user_mask", "global_edit"]
    request_sha256: Sha256Digest
    source_sha256: Sha256Digest
    instruction: StrictStr = Field(min_length=1)
    instruction_sha256: Sha256Digest
    user_mask_sha256: Sha256Digest | None
    policy_sha256: Sha256Digest
    route_id: RegistryId
    capability_id: RegistryId

    @model_validator(mode="after")
    def validate_binding(self) -> Self:
        if self.trigger not in UNPLANNED_TRIGGERS and self.trigger != PLAN_OPEN_QUESTIONS_REASON:
            raise ValueError("unplanned dispatch trigger is not allowlisted")
        try:
            instruction_bytes = self.instruction.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("unplanned dispatch instruction is not valid UTF-8 text") from None
        if hashlib.sha256(instruction_bytes).hexdigest() != self.instruction_sha256:
            raise ValueError("unplanned dispatch instruction digest does not match")
        if (self.scope == SCOPE_USER_MASK) != (self.user_mask_sha256 is not None):
            raise ValueError("a mask dispatch binds exactly one user mask; a global one none")
        return self

    def canonical_bytes(self) -> bytes:
        payload = self.model_dump(mode="json", exclude={"instruction"})
        payload["schema"] = UNPLANNED_DESCRIPTOR_SCHEMA
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode("ascii")

    @property
    def plan_sha256(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @property
    def plan_id(self) -> str:
        return UNPLANNED_PLAN_ID_PREFIX + self.plan_sha256[:UNPLANNED_PLAN_ID_DIGEST_CHARS]


class PlanningDispatchEvidence(_RecordModel):
    """The dispatch record of one admitted job (bundle and planning evidence field, T2 and T3).

    Two plan identities are kept: ``audit_plan_sha256`` (the model's plan, when there is one) and
    ``dispatch_plan_sha256`` (the derived plan of path A, or the descriptor digest of path B). No
    open-question text is stored; only their count.
    """

    path: Literal["open_questions", "unplanned_user_scope"]
    reason: ReasonCode
    # Bounded by the path rules below: path A is the one trigger, path B a trigger tuple that
    # ``unplanned_trigger`` accepts (at most a trigger and two closed details).
    first_stop_reasons: tuple[RegistryId, ...] = Field(min_length=1)
    config_key: Literal[
        "correction.planning_dispatch.after_open_questions",
        "correction.planning_dispatch.unplanned_with_user_scope",
    ]
    config_value: StrictBool
    request_sha256: Sha256Digest
    source_sha256: Sha256Digest
    policy_sha256: Sha256Digest
    ledger_sha256: Sha256Digest | None
    audit_plan_sha256: Sha256Digest | None
    dispatch_plan_sha256: Sha256Digest
    open_question_count: StrictInt | None = Field(ge=1)
    scope: Literal["user_mask", "global_edit"] | None
    user_mask_sha256: Sha256Digest | None
    # Path B names the one route it was admitted for; path A is written at planning time, before
    # the coordinator picks the first eligible route, so it names none (the candidate record
    # names the route that ran).
    route_id: RegistryId | None
    capability_id: RegistryId | None
    editor_logical_calls: StrictInt = Field(ge=0)
    transport_attempts: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def validate_path(self) -> Self:
        if self.config_value is not True:
            raise ValueError("a dispatch record names the key that admitted it")
        if len(set(self.first_stop_reasons)) != len(self.first_stop_reasons):
            raise ValueError("first-stop reasons must be unique")
        if self.editor_logical_calls > MAX_EDITOR_DISPATCHES:
            raise ValueError("a planning dispatch reaches the editor at most once")
        if (self.editor_logical_calls == 0) != (self.transport_attempts == 0):
            raise ValueError("transport attempts must match the logical editor call")
        if self.path == PATH_OPEN_QUESTIONS:
            if (
                self.config_key != KEY_AFTER_OPEN_QUESTIONS
                or self.reason != REASON_PLANNING_DISPATCH_OPEN_QUESTIONS
                or self.first_stop_reasons != OPEN_QUESTION_TRIGGER
                or self.ledger_sha256 is None
                or self.audit_plan_sha256 is None
                or self.audit_plan_sha256 == self.dispatch_plan_sha256
                or self.open_question_count is None
                or self.scope is not None
                or self.user_mask_sha256 is not None
                or self.route_id is not None
                or self.capability_id is not None
            ):
                raise ValueError("an open-question dispatch record is inconsistent")
            return self
        expected_reason = (
            REASON_PLANNING_DISPATCH_UNPLANNED_MASK
            if self.scope == SCOPE_USER_MASK
            else REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL
        )
        if (
            self.config_key != KEY_UNPLANNED_WITH_USER_SCOPE
            or self.scope is None
            or self.reason != expected_reason
            # The same trigger grammar admission used (closed details, bounded length).
            or unplanned_trigger(
                self.first_stop_reasons,
                open_questions_without_edits=(
                    self.first_stop_reasons[0] == PLAN_OPEN_QUESTIONS_REASON
                ),
            )
            is None
            or self.ledger_sha256 is not None
            or self.open_question_count is not None
            or (self.scope == SCOPE_USER_MASK) != (self.user_mask_sha256 is not None)
            or self.route_id is None
            or self.capability_id is None
        ):
            raise ValueError("an unplanned dispatch record is inconsistent")
        return self

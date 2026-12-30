"""Planning-incomplete edit dispatch (decision 1048): closed admission logic and its records.

An automatic edit job that stops in planning may still reach the editor once, labelled
unverified (gate G40), on one of two paths, each behind its own profile key:

- Path A (``correction.planning_dispatch.after_open_questions``): a trusted plan whose only stop
  is ``audit_plan_open_questions`` with observed violated rows (branch (a) of the reconciliation),
  an edit set equal to the violated set and at least one planned edit.
- Path B (``correction.planning_dispatch.unplanned_with_user_scope``): no usable plan; the job
  is a typed edit job (``edit-v1``, decision 1060) with exactly one user scope (a reverified user
  mask, or a request-level global grant) and is sent once as an ``UnplannedEditDispatch`` built
  from the user's own edit instruction.

Path B also serves the generate-then-correct leg (decision 1052) behind
``correction.planning_dispatch.unplanned_from_generation``. That leg's policy grants are copied
from the profile, so they never count: its scope is the generation request's own ``edit_scope``,
bound by the request digest, or, behind ``implied_whole_image_scope``, a scope recorded as
``implied``. The user's reference images travel as uploaded, and a few more closed stops qualify.

Three further keys extend path B (decisions 1065, 1066), each named in the record it admitted:
``after_unobserved_target`` (the audit could not observe a required row), ``carry_unsent_inputs``
(the request holds an enhanced prompt or user selections, which are recorded and never sent) and
``after_unusable_planner_reply`` (a generation-API edit whose planner replied, but unusably; a
planner that did not answer keeps its own stop).

This module holds only pure decisions and records. Every predicate is a function of typed facts
and closed reason codes and returns exactly one closed code: the admitted dispatch reason or the
first refusal. The invariant is fail closed: an editor call may happen only when the predicate
returns an admitted reason; a wrong-typed (missing) fact, an unknown code or an extra reason
refuses. Nothing here sends a request, reads a store or changes a job.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, replace
from typing import TYPE_CHECKING, Annotated, Final, Literal, Self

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
from image_correction.contracts import ContractModel, ImageSize, RegistryId, Sha256Digest
from image_correction.deliverable_label import (
    REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
    REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
    REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED,
    REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
    REASON_TOKEN,
    REASON_VERIFIER_VIOLATION_UNPLANNED,
)
from image_correction.editor_contracts import (
    KEEP_LAYOUT_TEXT,
    KEEP_POSE_TEXT,
    MAX_TEXT,
    CanvasMode,
    CanvasRequest,
    EditBinding,
    EditorCapabilities,
    EditorReferenceBinding,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    RegionBinding,
    RegionGuideBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.editor_projection import EditorTextPlan, sentence_problem
from image_correction.image_headers import read_encoded_image_header
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_reconciliation import (
    OBSERVATION_DEPENDENCY_CONFLICT,
    PLAN_OPEN_QUESTIONS_REASON,
    ObservationReconciliation,
    ReconciliationOutcome,
    reconcile_audit_plan,
)
from image_correction.user_supplied_references import (
    USER_REFERENCE_ROLE,
    USER_REFERENCE_ROLE_DESCRIPTION,
    declared_user_references,
    user_reference_id,
)

if TYPE_CHECKING:
    from image_correction.config import CorrectionPlanningDispatchSettings

# Protocol-bound: the automatic gate of every planning dispatch (``automatic_review``).
PLANNING_DISPATCH_GATE: Final = "G40"
# Protocol-bound: the profile keys a dispatch record names (``config.CorrectionSettings``).
KEY_AFTER_OPEN_QUESTIONS: Final = "correction.planning_dispatch.after_open_questions"
KEY_UNPLANNED_WITH_USER_SCOPE: Final = "correction.planning_dispatch.unplanned_with_user_scope"
# Decision 1052: the keys a generation-leg dispatch needs beside ``unplanned_with_user_scope``.
GenerationDispatchKey = Literal[
    "correction.planning_dispatch.unplanned_from_generation",
    "correction.planning_dispatch.implied_whole_image_scope",
    "correction.planning_dispatch.after_unplanned_violation",
]
KEY_UNPLANNED_FROM_GENERATION: Final[GenerationDispatchKey] = (
    "correction.planning_dispatch.unplanned_from_generation"
)
KEY_IMPLIED_WHOLE_IMAGE_SCOPE: Final[GenerationDispatchKey] = (
    "correction.planning_dispatch.implied_whole_image_scope"
)
KEY_AFTER_UNPLANNED_VIOLATION: Final[GenerationDispatchKey] = (
    "correction.planning_dispatch.after_unplanned_violation"
)
GENERATION_DISPATCH_KEYS: Final[frozenset[str]] = frozenset(
    {
        KEY_UNPLANNED_FROM_GENERATION,
        KEY_IMPLIED_WHOLE_IMAGE_SCOPE,
        KEY_AFTER_UNPLANNED_VIOLATION,
    }
)
# Decisions 1065 and 1066: the keys that extend path B. The first two serve a correction-API job
# as well as a generation leg; the third serves a generation leg only.
ExtensionDispatchKey = Literal[
    "correction.planning_dispatch.after_unobserved_target",
    "correction.planning_dispatch.carry_unsent_inputs",
    "correction.planning_dispatch.after_unusable_planner_reply",
]
KEY_AFTER_UNOBSERVED_TARGET: Final[ExtensionDispatchKey] = (
    "correction.planning_dispatch.after_unobserved_target"
)
KEY_CARRY_UNSENT_INPUTS: Final[ExtensionDispatchKey] = (
    "correction.planning_dispatch.carry_unsent_inputs"
)
KEY_AFTER_UNUSABLE_PLANNER_REPLY: Final[ExtensionDispatchKey] = (
    "correction.planning_dispatch.after_unusable_planner_reply"
)
EXTENSION_DISPATCH_KEYS: Final[frozenset[str]] = frozenset(
    {KEY_AFTER_UNOBSERVED_TARGET, KEY_CARRY_UNSENT_INPUTS, KEY_AFTER_UNUSABLE_PLANNER_REPLY}
)


def enabled_extension_keys(settings: CorrectionPlanningDispatchSettings) -> frozenset[str]:
    """The enabled path B extension keys of a profile, named as a dispatch record names them."""

    return frozenset(
        key
        for key, enabled in (
            (KEY_AFTER_UNOBSERVED_TARGET, settings.after_unobserved_target),
            (KEY_CARRY_UNSENT_INPUTS, settings.carry_unsent_inputs),
            (KEY_AFTER_UNUSABLE_PLANNER_REPLY, settings.after_unusable_planner_reply),
        )
        if enabled
    )


def enabled_generation_keys(settings: CorrectionPlanningDispatchSettings) -> frozenset[str]:
    """The enabled generation-leg keys of a profile, named as a dispatch record names them."""

    return frozenset(
        key
        for key, enabled in (
            (KEY_UNPLANNED_FROM_GENERATION, settings.unplanned_from_generation),
            (KEY_IMPLIED_WHOLE_IMAGE_SCOPE, settings.implied_whole_image_scope),
            (KEY_AFTER_UNPLANNED_VIOLATION, settings.after_unplanned_violation),
        )
        if enabled
    )


# Safety-bound (decision 1048 Q5): a dispatch reaches the editor at most once (first eligible
# route, one round, no route fallback, no re-send of an ambiguous call). Not a profile value.
MAX_EDITOR_DISPATCHES: Final = 1

# Protocol-bound path and scope identifiers of the records.
PATH_OPEN_QUESTIONS: Final = "open_questions"
PATH_UNPLANNED: Final = "unplanned_user_scope"
SCOPE_USER_MASK: Final = "user_mask"
SCOPE_GLOBAL_EDIT: Final = "global_edit"
# The generation request named no scope and the profile alone allows the whole image: never a user
# grant, and recorded as such.
SCOPE_IMPLIED: Final = "implied"

# Protocol-bound: the reserved id of an in-process correction job (the HTTP entry refuses it), and
# the digest-bound request metadata that names its generation job and the user's own edit scope.
IN_PROCESS_JOB_ID: Final = re.compile(r"^gen-[0-9a-f]{24}-correction$")
IN_PROCESS_JOB_SUFFIX: Final = "-correction"
GENERATION_JOB_METADATA_KEY: Final = "generation_job_id"
GENERATION_EDIT_SCOPE_KEY: Final = "generation_edit_scope"
EDIT_SCOPE_WHOLE_IMAGE: Final = "whole_image"
# Protocol-bound (decision 1066): digest-bound metadata of a generation leg whose planner reply was
# unusable, so its ledger is empty and names no edit job.
GENERATION_PLANNER_STOP_KEY: Final = "generation_planner_stop"
PLANNER_STOP_UNUSABLE_REPLY: Final = "planner_reply_unusable"
# Protocol-bound: digest-bound metadata of a generation leg whose source a generator made. Absent
# for an upload, for a reference used as the canvas and for an unknown origin.
GENERATION_SOURCE_ORIGIN_KEY: Final = "generation_source_origin"
SOURCE_ORIGIN_GENERATED: Final = "generator_output"
# Protocol-bound names of the request inputs a plan-less edit may carry but never sends. An
# enhanced prompt is never authoritative beside the user's own text, and ``user_selections`` is
# free JSON whose only reader is the audit prompt, so neither has a safe meaning without a plan.
UnsentInput = Literal["enhanced_prompt", "user_selections"]
INPUT_ENHANCED_PROMPT: Final[UnsentInput] = "enhanced_prompt"
INPUT_USER_SELECTIONS: Final[UnsentInput] = "user_selections"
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
# Decision 1065: the audit could not observe a required row. A trigger only behind its own key, for
# either kind of path B job, with details from ``_UNOBSERVED_STOP_DETAILS`` alone.
TRIGGER_TARGET_UNOBSERVED: Final = "observation_unresolved"
# Decision 1052, generation leg (and the details of ``TRIGGER_TARGET_UNOBSERVED``): stops where
# the audit or the placement step could not locate or decide something. Permission refusals,
# conflicts between requirements, an ambiguous request and an ambiguous reference role are
# deliberately absent: they keep stopping, as does any code not listed here.
TRIGGER_PRIOR_LEDGER_UNTRUSTED: Final = "prior_ledger_untrusted"
TRIGGER_PLACEMENT_REFUSED: Final = "placement_not_permitted"
GENERATION_STOP_DETAILS: Final[frozenset[str]] = frozenset(
    {
        "add_missing_object",
        "attribute_constraint_unverified",
        "attribute_grounding_mismatch",
        "attribute_target_not_visible",
        "edit_proposal_missing",
        "edit_scope_or_placement_unsupported",
        "editor_placement_unresolved",
        "observation_unresolved",
        "placement_not_attempted",
        "placement_relation_unsatisfied",
        "replacement_target_unresolved",
        "selector_target_unresolved",
    }
)
# Decision 1065: the reconciliation also reports a row read as satisfied although a row it depends
# on is not. That is usually the unseen row, but it can be a violated row unrelated to it. Accepted
# as a detail of this trigger alone, because the trigger comes first: a required row really was
# unseen. With the conflict code first, the stop stands.
_UNOBSERVED_STOP_DETAILS: Final[frozenset[str]] = GENERATION_STOP_DETAILS | {
    OBSERVATION_DEPENDENCY_CONFLICT
}
_GENERATION_TRIGGERS: Final[frozenset[str]] = frozenset(
    {
        TRIGGER_PRIOR_LEDGER_UNTRUSTED,
        TRIGGER_PLACEMENT_REFUSED,
        REASON_VERIFIER_VIOLATION_UNPLANNED,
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
# Path B (T3): a job of the generate-then-correct leg, whose policy grants are copied from the
# profile and so are not the user's; and a stored record that does not re-verify before a send.
REFUSED_GENERATION_LEG: Final = "planning_dispatch_generation_leg"
REFUSED_RECORD_INVALID: Final = "planning_dispatch_record_invalid"
# Decision 1052: a user reference the route cannot send exactly as uploaded (too many, too large,
# or it would have to be resized) stops the job; none is dropped or changed. So does a source or
# an encoded mask that puts the request over the client's image limits.
REFUSED_REFERENCES_UNFIT: Final = "planning_dispatch_references_unfit"
# Decision 1060: the prompt of a job not typed ``edit-v1`` describes a picture, not an edit.
REFUSED_NOT_EDIT_JOB: Final = "planning_dispatch_not_edit_job"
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
        REFUSED_GENERATION_LEG,
        REFUSED_NOT_EDIT_JOB,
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
        REFUSED_SINGLE_DISPATCH_UNSUPPORTED,
        REFUSED_MASK_UNSUPPORTED,
        REFUSED_GLOBAL_UNSUPPORTED,
        REFUSED_CLOUD_NOT_ALLOWED,
        REFUSED_CLOUD_BUDGET,
        REFUSED_REFERENCES_UNFIT,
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
        REFUSED_RECORD_INVALID,
    }
)
DISPATCH_REASONS: Final[frozenset[str]] = frozenset(
    {
        REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
        REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
        REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
        REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED,
    }
)
_SCOPE_REASONS: Final[Mapping[str, str]] = {
    SCOPE_USER_MASK: REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
    SCOPE_GLOBAL_EDIT: REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
    SCOPE_IMPLIED: REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED,
}
# Protocol-bound domain tag of the descriptor's canonical bytes and the plan id prefix and width.
UNPLANNED_DESCRIPTOR_SCHEMA: Final = "planning-unplanned-dispatch-v1"
UNPLANNED_RECORD_SCHEMA: Final = "planning-unplanned-record-v1"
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
    # The job comes from the generate-then-correct leg: its grants are the profile's, not the
    # user's, so no scope it carries is a user scope.
    generation_leg: bool
    # The request is typed ``edit-v1``, so its original prompt is an edit instruction.
    typed_edit_instruction: bool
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
    # The one named input of the change-kind rule. Decision 1049 (Q116 B) accepts a plan-less
    # edit whose kind of change nothing proved, so the caller states that acceptance here
    # (``CHANGE_KIND_ACCEPTED_UNPROVEN``) and the record says ``change_kind_checked: false``.
    # ``unplanned_change_kinds_proven`` is the stricter rule, should the user return to it.
    change_kinds_proven: bool
    # The first eligible route of the chain: production, not evaluation-only, not editor-placed
    # only, qualified for the dispatch's mask transport.
    route_found: bool
    # The route caps one attempt at one editor call (decision 1048 Q5).
    route_single_dispatch: bool
    route_mask_free: bool
    route_global_eligible: bool
    route_cloud_boundary: bool
    allow_cloud: bool
    cloud_editor_calls_remaining: int
    # The instruction fits the route's prompt budget untruncated.
    prompt_fits: bool
    # Decision 1052, the generation leg. Safety-bound: absent, every fact below refuses.
    # ``unplanned_from_generation`` and ``after_unplanned_violation`` of the profile.
    generation_enabled: bool = False
    violation_enabled: bool = False
    # Generation material at the gate, the reserved job id and the bound generation job id agree.
    generation_proven: bool = False
    # The generation request itself asked for the whole image (digest-bound), or the profile's
    # ``implied_whole_image_scope`` allows it for a request that named no scope.
    generation_scope_requested: bool = False
    generation_scope_implied: bool = False
    # The user's reference images of a proven generation leg, and whether the route sends every
    # one of them as uploaded, with the source and the encoded mask, inside its image limits. A
    # job without references needs the same proof for its source and mask.
    user_reference_count: int = 0
    user_references_fit: bool = False
    # Decisions 1065 and 1066. Safety-bound: absent, each one refuses. The three ``*_enabled``
    # facts are the profile's keys.
    unobserved_enabled: bool = False
    unsent_inputs_enabled: bool = False
    # ``carries_references`` is true only because of an enhanced prompt or user selections.
    only_unsent_inputs: bool = False
    unusable_reply_enabled: bool = False
    # The stored request of a proven leg says its planner reply was unusable.
    unusable_reply_stop: bool = False


def is_generation_leg(job_id: str, metadata: Mapping[str, object]) -> bool:
    """Whether a stored request is the in-process correction of the generation job it names.

    The HTTP entry refuses the reserved id, so forged metadata alone never qualifies.
    """

    generation_job = metadata.get(GENERATION_JOB_METADATA_KEY)
    return (
        type(generation_job) is str
        and IN_PROCESS_JOB_ID.fullmatch(job_id) is not None
        and job_id == generation_job + IN_PROCESS_JOB_SUFFIX
    )


def is_generated_candidate(job_id: str, metadata: Mapping[str, object]) -> bool:
    """Whether the source of a generation leg is a picture that a generator of that job made.

    An adopted upload or reference, and a request that states no origin, are not.
    """

    return (
        is_generation_leg(job_id, metadata)
        and metadata.get(GENERATION_SOURCE_ORIGIN_KEY) == SOURCE_ORIGIN_GENERATED
    )


GenerationScope = Literal["global_edit", "implied", "user_mask"]


def generation_scope(job_id: str, metadata: Mapping[str, object]) -> GenerationScope | None:
    """The scope a proven generation leg runs in: the user's own, or ``implied`` when the request
    named none. ``None`` for any other job and for an unknown value (fail closed)."""

    if not is_generation_leg(job_id, metadata):
        return None
    if GENERATION_EDIT_SCOPE_KEY not in metadata:
        return SCOPE_IMPLIED
    if metadata[GENERATION_EDIT_SCOPE_KEY] == SCOPE_USER_MASK:
        return SCOPE_USER_MASK
    return (
        SCOPE_GLOBAL_EDIT if metadata[GENERATION_EDIT_SCOPE_KEY] == EDIT_SCOPE_WHOLE_IMAGE else None
    )


def generation_planner_stop(job_id: str, metadata: Mapping[str, object]) -> str | None:
    """The planner stop a proven generation leg declares, else ``None``; ``ValueError`` for a
    value this build does not know (the job then keeps its stop)."""

    if GENERATION_PLANNER_STOP_KEY not in metadata or not is_generation_leg(job_id, metadata):
        return None
    if metadata[GENERATION_PLANNER_STOP_KEY] != PLANNER_STOP_UNUSABLE_REPLY:
        raise ValueError("generation planner stop is unknown")
    return PLANNER_STOP_UNUSABLE_REPLY


def unsent_request_inputs(
    enhanced_prompt: str | None, user_selections: Mapping[str, object]
) -> tuple[UnsentInput, ...]:
    """The inputs of a request that a plan-less edit records and never sends, in fixed order."""

    return (
        *((INPUT_ENHANCED_PROMPT,) if enhanced_prompt is not None else ()),
        *((INPUT_USER_SELECTIONS,) if user_selections else ()),
    )


def _extension_keys(
    trigger: str, unsent_inputs: tuple[UnsentInput, ...], *, unusable_reply: bool
) -> tuple[ExtensionDispatchKey, ...]:
    """Exactly the extension keys that admit this dispatch, in one fixed order."""

    return (
        *((KEY_AFTER_UNOBSERVED_TARGET,) if trigger == TRIGGER_TARGET_UNOBSERVED else ()),
        *((KEY_CARRY_UNSENT_INPUTS,) if unsent_inputs else ()),
        *((KEY_AFTER_UNUSABLE_PLANNER_REPLY,) if unusable_reply else ()),
    )


def _generation_keys(scope: str | None, trigger: str) -> tuple[GenerationDispatchKey, ...]:
    """Exactly the generation keys that admit this scope and trigger, in one fixed order."""

    return (
        KEY_UNPLANNED_FROM_GENERATION,
        *((KEY_IMPLIED_WHOLE_IMAGE_SCOPE,) if scope == SCOPE_IMPLIED else ()),
        *(
            (KEY_AFTER_UNPLANNED_VIOLATION,)
            if trigger == REASON_VERIFIER_VIOLATION_UNPLANNED
            else ()
        ),
    )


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
    set keeps path A from admitting the stop, and path B may then take it with a user scope. The
    edit ids come from the plan's own edits, so an empty plan names none; path A's predicate is
    asked again as if one edit carried the violated rows, and every other condition must hold.
    """

    if (
        not isinstance(facts, OpenQuestionFacts)
        or not _typed(facts)
        or facts.plan_edit_count != 0
        or facts.edit_requirement_ids not in (frozenset(), facts.violated_ids)
    ):
        return False
    with_edits = replace(
        facts, enabled=True, edit_requirement_ids=facts.violated_ids, plan_edit_count=1
    )
    return admit_open_questions(with_edits).admitted


def unplanned_trigger(
    reason_codes: Sequence[str],
    *,
    open_questions_without_edits: bool,
    generation_stops: bool = False,
    violation_stop: bool = False,
    unobserved_stop: bool = False,
) -> str | None:
    """The path B trigger of a stop, else ``None`` (fail closed).

    The first code is the trigger; every other code must be a detail the gate attaches to that
    trigger: ``audit_error:<provider failure code>``, or an ``audit_error:<reply failure code>``
    optionally paired with one ``audit_reply:<label>`` for ``audit_execution_failed``, and one
    ``merged_vlm_unavailable:<code>`` for the two planner triggers. Duplicates and anything else
    refuse.

    ``generation_stops`` (a proven generation leg with its key on) also takes an untrusted prior
    ledger, open questions whose details are all in ``GENERATION_STOP_DETAILS``, and a placement
    refusal with exactly one such detail; ``violation_stop`` adds the unplanned violation.
    ``unobserved_stop`` (its key on, any path B job) takes a row the audit could not observe when
    every other code is in ``_UNOBSERVED_STOP_DETAILS``, so a conflict in the request still refuses.
    """

    if (
        type(reason_codes) is not tuple
        or not reason_codes
        or type(open_questions_without_edits) is not bool
        or type(generation_stops) is not bool
        or type(violation_stop) is not bool
        or type(unobserved_stop) is not bool
    ):
        return None
    if not all(type(code) is str and REASON_TOKEN.fullmatch(code) for code in reason_codes):
        return None
    if len(set(reason_codes)) != len(reason_codes):
        return None
    trigger: str = reason_codes[0]
    details: tuple[str, ...] = reason_codes[1:]
    listed = generation_stops and set(details) <= GENERATION_STOP_DETAILS
    if trigger == TRIGGER_TARGET_UNOBSERVED:
        return trigger if unobserved_stop and set(details) <= _UNOBSERVED_STOP_DETAILS else None
    if trigger == PLAN_OPEN_QUESTIONS_REASON:
        return trigger if (listed if details else open_questions_without_edits) else None
    if trigger == TRIGGER_PLACEMENT_REFUSED:
        return trigger if listed and len(details) == 1 else None
    if trigger == TRIGGER_PRIOR_LEDGER_UNTRUSTED:
        return trigger if generation_stops and not details else None
    if trigger == REASON_VERIFIER_VIOLATION_UNPLANNED:
        return trigger if generation_stops and violation_stop and not details else None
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
    """Path B admission: a typed edit, one scope, no input only a plan can place, a proven change
    kind, one eligible route.

    A generation leg needs its own key and proof; its policy grant is the profile's and is never
    read, so its scope is the request's own or, behind a second key, implied.
    """

    if not isinstance(facts, UnplannedFacts) or not _typed(facts):
        return DispatchDecision(REFUSED_FACT_MISSING)
    if not facts.enabled:
        return DispatchDecision(REFUSED_DISABLED)
    common = _job_refusal(facts)
    if common is not None:
        return DispatchDecision(common)
    leg = facts.generation_leg and facts.generation_enabled and facts.generation_proven
    if (
        unplanned_trigger(
            facts.reason_codes,
            open_questions_without_edits=facts.open_questions_without_edits,
            generation_stops=leg,
            violation_stop=facts.violation_enabled,
            unobserved_stop=facts.unobserved_enabled,
        )
        is None
    ):
        return DispatchDecision(REFUSED_TRIGGER)
    if facts.unusable_reply_stop and not (
        leg
        and facts.unusable_reply_enabled
        and facts.reason_codes == (TRIGGER_PRIOR_LEDGER_UNTRUSTED,)
    ):
        return DispatchDecision(REFUSED_TRIGGER)
    if not facts.request_readable:
        return DispatchDecision(REFUSED_REQUEST_UNREADABLE)
    if facts.generation_leg and not leg:
        return DispatchDecision(REFUSED_GENERATION_LEG)
    if not facts.typed_edit_instruction:
        return DispatchDecision(REFUSED_NOT_EDIT_JOB)
    if not facts.semantic_preservation:
        return DispatchDecision(REFUSED_NOT_SEMANTIC)
    unsent_only = facts.unsent_inputs_enabled and facts.only_unsent_inputs
    if (facts.carries_references and not unsent_only) or (
        facts.user_reference_count > 0 and not leg
    ):
        return DispatchDecision(REFUSED_REFERENCES_NEED_PLAN)
    if facts.placement_job:
        return DispatchDecision(REFUSED_PLACEMENT)
    if facts.text_expectation:
        return DispatchDecision(REFUSED_TEXT_EXPECTATION)
    mask = facts.user_mask_count > 0
    if (
        mask
        and (
            facts.request_global_grant
            or facts.generation_scope_requested
            or facts.generation_scope_implied
        )
    ) or (facts.generation_scope_requested and facts.generation_scope_implied):
        return DispatchDecision(REFUSED_SCOPE_AMBIGUOUS)
    granted = (
        facts.generation_scope_requested or facts.generation_scope_implied
        if leg
        else facts.request_global_grant
    )
    if not mask and not granted:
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
    if not facts.route_single_dispatch:
        return DispatchDecision(REFUSED_SINGLE_DISPATCH_UNSUPPORTED)
    if mask and facts.route_mask_free:
        # Never drop the user's mask to fit a mask-free route.
        return DispatchDecision(REFUSED_MASK_UNSUPPORTED)
    if not mask and not facts.route_global_eligible:
        return DispatchDecision(REFUSED_GLOBAL_UNSUPPORTED)
    if facts.route_cloud_boundary and not facts.allow_cloud:
        return DispatchDecision(REFUSED_CLOUD_NOT_ALLOWED)
    if facts.route_cloud_boundary and facts.cloud_editor_calls_remaining < MAX_EDITOR_DISPATCHES:
        return DispatchDecision(REFUSED_CLOUD_BUDGET)
    if not facts.user_references_fit:
        return DispatchDecision(REFUSED_REFERENCES_UNFIT)
    if not facts.prompt_fits:
        return DispatchDecision(REFUSED_PROMPT_UNFIT)
    if mask:
        return DispatchDecision(REASON_PLANNING_DISPATCH_UNPLANNED_MASK)
    if leg and facts.generation_scope_implied:
        return DispatchDecision(REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED)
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


class UnplannedReference(_RecordModel):
    """One user reference of a plan-less dispatch: its uploaded bytes' digest and its label. The
    reference id is derived from the digest (``user_reference_id``)."""

    sha256: Sha256Digest
    subject: StrictStr = Field(min_length=1)


class UnplannedEditDispatch(_RecordModel):
    """The path B request identity: what one plan-less editor call is bound to.

    ``plan_sha256`` is the SHA-256 of ``canonical_bytes()``: the domain tag and every field except
    the instruction text, which is bound by ``instruction_sha256`` over its exact UTF-8 bytes. The
    instruction is kept exactly as given: never normalized, trimmed or re-encoded.
    """

    trigger: ReasonCode
    scope: Literal["user_mask", "global_edit", "implied"]
    request_sha256: Sha256Digest
    source_sha256: Sha256Digest
    instruction: StrictStr = Field(min_length=1)
    instruction_sha256: Sha256Digest
    user_mask_sha256: Sha256Digest | None
    policy_sha256: Sha256Digest
    route_id: RegistryId
    capability_id: RegistryId
    # Decision 1052: a generation-leg dispatch names the further keys that admitted it and the
    # user's references in send order. Omitted when empty, so any other dispatch keeps its bytes.
    generation_keys: tuple[GenerationDispatchKey, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    references: tuple[UnplannedReference, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    # Decisions 1065 and 1066: the extension keys that admitted it, and the request inputs that
    # were not sent. Omitted when empty, like the two fields above.
    extension_keys: tuple[ExtensionDispatchKey, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    unsent_inputs: tuple[UnsentInput, ...] = Field(default=(), exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def validate_binding(self) -> Self:
        generation = bool(self.generation_keys)
        unusable_reply = KEY_AFTER_UNUSABLE_PLANNER_REPLY in self.extension_keys
        if self.extension_keys != _extension_keys(
            self.trigger, self.unsent_inputs, unusable_reply=unusable_reply
        ) or (
            unusable_reply and not (generation and self.trigger == TRIGGER_PRIOR_LEDGER_UNTRUSTED)
        ):
            raise ValueError("an unplanned dispatch names exactly the extension keys it needs")
        if len(set(self.unsent_inputs)) != len(self.unsent_inputs):
            raise ValueError("an unplanned dispatch names each unsent input once")
        if not (
            self.trigger in UNPLANNED_TRIGGERS
            or self.trigger == PLAN_OPEN_QUESTIONS_REASON
            or self.trigger == TRIGGER_TARGET_UNOBSERVED
            or (generation and self.trigger in _GENERATION_TRIGGERS)
        ):
            raise ValueError("unplanned dispatch trigger is not allowlisted")
        if (
            self.generation_keys != _generation_keys(self.scope, self.trigger)
            if generation
            else self.scope == SCOPE_IMPLIED or self.references
        ):
            raise ValueError("a generation-leg dispatch names exactly the keys that admit it")
        if len({item.sha256 for item in self.references}) != len(self.references):
            raise ValueError("an unplanned dispatch binds each user reference once")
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
    scope: Literal["user_mask", "global_edit", "implied"] | None
    user_mask_sha256: Sha256Digest | None
    # Path B names the one route it was admitted for; path A is written at planning time, before
    # the coordinator picks the first eligible route, so it names none (the candidate record
    # names the route that ran).
    route_id: RegistryId | None
    capability_id: RegistryId | None
    editor_logical_calls: StrictInt = Field(ge=0)
    transport_attempts: StrictInt = Field(ge=0)
    # Path B states that nothing proved which kind of change the edit makes (decision 1049);
    # omitted on path A, whose reviewed edits carry their kinds, so its bytes stay.
    change_kind_checked: StrictBool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 1052: the further keys of a generation-leg dispatch; omitted for any other one.
    generation_keys: tuple[GenerationDispatchKey, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    # Decisions 1065 and 1066: the extension keys of a path B dispatch; omitted when none.
    extension_keys: tuple[ExtensionDispatchKey, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )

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
                or self.change_kind_checked is not None
                or self.generation_keys
                or self.extension_keys
            ):
                raise ValueError("an open-question dispatch record is inconsistent")
            return self
        if (
            self.config_key != KEY_UNPLANNED_WITH_USER_SCOPE
            or self.scope is None
            or self.reason != _SCOPE_REASONS[self.scope]
            # The same trigger grammar admission used (closed details, bounded length).
            or unplanned_trigger(
                self.first_stop_reasons,
                open_questions_without_edits=(
                    self.first_stop_reasons[0] == PLAN_OPEN_QUESTIONS_REASON
                ),
                generation_stops=bool(self.generation_keys),
                violation_stop=KEY_AFTER_UNPLANNED_VIOLATION in self.generation_keys,
                unobserved_stop=KEY_AFTER_UNOBSERVED_TARGET in self.extension_keys,
            )
            is None
            or self.ledger_sha256 is not None
            or self.open_question_count is not None
            or (self.scope == SCOPE_USER_MASK) != (self.user_mask_sha256 is not None)
            or self.route_id is None
            or self.capability_id is None
            or self.change_kind_checked is not False
        ):
            raise ValueError("an unplanned dispatch record is inconsistent")
        return self


# Protocol-bound: decision 1049 (Q116 B) lets a plan-less edit run although nothing proved its
# kind of change; every path B record says so (``change_kind_checked: false``).
CHANGE_KIND_ACCEPTED_UNPROVEN: Final = True


class UnplannedDispatchRecord(_RecordModel):
    """The stored path B record: the evidence and the descriptor of one admitted dispatch.

    Written before the job is queued. It authorises nothing alone: the coordinator and the route
    each re-read it and call ``unplanned_record_matches`` with digests recomputed from the stored
    inputs, the route once more right before sending.
    """

    schema_version: Literal["planning-unplanned-record-v1"]
    evidence: PlanningDispatchEvidence
    descriptor: UnplannedEditDispatch

    @model_validator(mode="after")
    def validate_parts_agree(self) -> Self:
        evidence, descriptor = self.evidence, self.descriptor
        if (
            evidence.path != PATH_UNPLANNED
            or evidence.dispatch_plan_sha256 != descriptor.plan_sha256
            or evidence.first_stop_reasons[0] != descriptor.trigger
            or evidence.scope != descriptor.scope
            or evidence.request_sha256 != descriptor.request_sha256
            or evidence.source_sha256 != descriptor.source_sha256
            or evidence.policy_sha256 != descriptor.policy_sha256
            or evidence.user_mask_sha256 != descriptor.user_mask_sha256
            or evidence.route_id != descriptor.route_id
            or evidence.capability_id != descriptor.capability_id
            or evidence.generation_keys != descriptor.generation_keys
            or evidence.extension_keys != descriptor.extension_keys
            # Written before the send, so it can never claim one.
            or evidence.editor_logical_calls != 0
        ):
            raise ValueError("an unplanned dispatch record's parts disagree")
        return self


def unplanned_record(
    descriptor: UnplannedEditDispatch, *, first_stop_reasons: tuple[str, ...], reason: str
) -> UnplannedDispatchRecord:
    """The record of one admitted plan-less dispatch, before any editor call."""

    return UnplannedDispatchRecord(
        schema_version=UNPLANNED_RECORD_SCHEMA,
        evidence=PlanningDispatchEvidence(
            path=PATH_UNPLANNED,
            reason=reason,
            first_stop_reasons=first_stop_reasons,
            config_key=KEY_UNPLANNED_WITH_USER_SCOPE,
            config_value=True,
            request_sha256=descriptor.request_sha256,
            source_sha256=descriptor.source_sha256,
            policy_sha256=descriptor.policy_sha256,
            ledger_sha256=None,
            audit_plan_sha256=None,
            dispatch_plan_sha256=descriptor.plan_sha256,
            open_question_count=None,
            scope=descriptor.scope,
            user_mask_sha256=descriptor.user_mask_sha256,
            route_id=descriptor.route_id,
            capability_id=descriptor.capability_id,
            editor_logical_calls=0,
            transport_attempts=0,
            change_kind_checked=False,
            generation_keys=descriptor.generation_keys,
            extension_keys=descriptor.extension_keys,
        ),
        descriptor=descriptor,
    )


def generation_references(
    job_id: str, metadata: Mapping[str, object]
) -> tuple[UnplannedReference, ...]:
    """The user references a generation leg's digest-bound metadata declares, in order (none for
    any other job, whose references need a plan); ``ValueError`` when the declaration is bad."""

    if not is_generation_leg(job_id, metadata):
        return ()
    return tuple(
        UnplannedReference(sha256=digest, subject=subject)
        for digest, subject in declared_user_references(metadata)
    )


def unplanned_descriptor(
    *,
    trigger: str,
    request_sha256: str,
    source: bytes,
    instruction: str,
    user_mask: bytes | None,
    global_grant: bool,
    policy_sha256: str,
    route_id: str,
    capability_id: str,
    leg_scope: GenerationScope | None = None,
    references: tuple[UnplannedReference, ...] = (),
    unsent_inputs: tuple[UnsentInput, ...] = (),
    planner_stop: str | None = None,
) -> UnplannedEditDispatch:
    """The descriptor of the stored inputs in hand; ``ValueError`` without exactly one scope.

    ``leg_scope`` (``generation_scope``) marks a generation leg: it replaces ``global_grant``,
    which on that leg is the profile's and is not read. ``unsent_inputs`` and ``planner_stop``
    come from the stored request; the keys that admit them are named in the descriptor.
    """

    granted = global_grant if leg_scope is None else leg_scope != SCOPE_USER_MASK
    if (user_mask is not None) == granted:
        raise ValueError("an unplanned dispatch needs exactly one user scope")
    scope = leg_scope or (SCOPE_GLOBAL_EDIT if user_mask is None else SCOPE_USER_MASK)
    return UnplannedEditDispatch(
        trigger=trigger,
        scope=scope,
        request_sha256=request_sha256,
        source_sha256=hashlib.sha256(source).hexdigest(),
        instruction=instruction,
        # A lone surrogate raises ``UnicodeEncodeError`` (a ``ValueError``): refused, never fixed.
        instruction_sha256=hashlib.sha256(instruction.encode("utf-8")).hexdigest(),
        user_mask_sha256=None if user_mask is None else hashlib.sha256(user_mask).hexdigest(),
        policy_sha256=policy_sha256,
        route_id=route_id,
        capability_id=capability_id,
        generation_keys=() if leg_scope is None else _generation_keys(scope, trigger),
        references=references,
        extension_keys=_extension_keys(
            trigger, unsent_inputs, unusable_reply=planner_stop is not None
        ),
        unsent_inputs=unsent_inputs,
    )


def unplanned_record_matches(
    record: UnplannedDispatchRecord,
    *,
    request_sha256: str,
    source: bytes,
    instruction: str,
    user_mask: bytes | None,
    global_grant: bool,
    policy_sha256: str,
    route_id: str,
    capability_id: str,
    leg_scope: GenerationScope | None = None,
    references: tuple[UnplannedReference, ...] = (),
    unsent_inputs: tuple[UnsentInput, ...] = (),
    planner_stop: str | None = None,
) -> bool:
    """Whether the record is exactly the one these stored inputs produce (fail closed).

    The descriptor is rebuilt whole and compared, so no field can be left unchecked.
    """

    if not isinstance(record, UnplannedDispatchRecord):
        return False
    try:
        expected = unplanned_descriptor(
            trigger=record.descriptor.trigger,
            request_sha256=request_sha256,
            source=source,
            instruction=instruction,
            user_mask=user_mask,
            global_grant=global_grant,
            policy_sha256=policy_sha256,
            route_id=route_id,
            capability_id=capability_id,
            leg_scope=leg_scope,
            references=references,
            unsent_inputs=unsent_inputs,
            planner_stop=planner_stop,
        )
    except ValueError:
        return False
    return expected == record.descriptor


def record_keys_enabled(record: UnplannedDispatchRecord, enabled: frozenset[str]) -> bool:
    """Whether every key that admitted this record is still on in the running profile."""

    descriptor = record.descriptor
    return {
        record.evidence.config_key,
        *descriptor.generation_keys,
        *descriptor.extension_keys,
    } <= enabled


# Protocol-bound binding ids and region text of a plan-less request: the one requirement, region
# and edit it carries, and its two permission-derived preservation items.
_UNPLANNED_REQUIREMENT_ID: Final = "unplanned-requirement"
_UNPLANNED_REGION_ID: Final = "unplanned-region"
_UNPLANNED_EDIT_ID: Final = "unplanned-edit"
_UNPLANNED_KEEP_POSE_ID: Final = "unplanned-keep-pose"
_UNPLANNED_KEEP_LAYOUT_ID: Final = "unplanned-keep-layout"
_UNPLANNED_REGION_TEXT: Final = {
    SCOPE_USER_MASK: "The area the user marked for this edit.",
    SCOPE_GLOBAL_EDIT: "The whole image, as the user permitted.",
    SCOPE_IMPLIED: "The whole image.",
}
# Protocol-bound: the transfer scope of every user reference, as on the planned path
# (``support_assembly._user_reference_binding``); a test pins the two together.
_UNPLANNED_DO_NOT_TRANSFER: Final = ("all properties not explicitly allowed",)


def unplanned_instruction_fits(instruction: str) -> bool:
    """Whether the request contract can carry the instruction whole (it is never cut)."""

    return bool(instruction.strip()) and len(instruction) <= MAX_TEXT


def unplanned_request_is_bound(
    descriptor: UnplannedEditDispatch,
    request: EditRequest,
    *,
    support_mask_png: bytes,
    editor_text: EditorTextPlan | None,
) -> bool:
    """Whether the request is exactly the one this descriptor and support build (fail closed).

    It is rebuilt whole and compared, so no field can be left unchecked. ``editor_text`` comes
    from the profile, never from the request, so an added or dropped sentence refuses. The keep
    lines are the ones the request carries; the route compares them with the stored permissions
    itself.
    """

    kept = {item.preservation_id for item in request.preservation}
    size = request.source.descriptor.size
    images = tuple(
        item.image.data for item in request.references if isinstance(item.image, ImagePayload)
    )
    try:
        expected = build_unplanned_edit_request(
            descriptor,
            source_image_id=request.source.descriptor.image_id,
            source=request.source.data,
            support_mask_png=support_mask_png,
            editor_text=editor_text,
            allow_pose_change=_UNPLANNED_KEEP_POSE_ID not in kept,
            allow_layout_change=_UNPLANNED_KEEP_LAYOUT_ID not in kept,
            capabilities=request.capabilities,
            max_image_pixels=size.width * size.height,
            reference_images=images,
            max_reference_pixels=max(
                (
                    item.image.descriptor.size.width * item.image.descriptor.size.height
                    for item in request.references
                ),
                default=1,
            ),
        )
    except ValueError:
        return False
    return expected == request


def _unplanned_references(
    descriptor: UnplannedEditDispatch, images: tuple[bytes, ...], max_reference_pixels: int
) -> tuple[EditorReferenceBinding, ...]:
    """Every user reference once, in the descriptor's order, as the bytes it names."""

    if len(images) != len(descriptor.references):
        raise ValueError("unplanned dispatch references differ from its descriptor")
    bindings = []
    for bound, data in zip(descriptor.references, images, strict=True):
        if hashlib.sha256(data).hexdigest() != bound.sha256:
            raise ValueError("unplanned dispatch references differ from its descriptor")
        reference_id = user_reference_id(bound.sha256)
        bindings.append(
            EditorReferenceBinding(
                reference_id=reference_id,
                image=_payload(
                    f"{reference_id}-image", ImageRole.REFERENCE, data, max_reference_pixels
                ),
                role=USER_REFERENCE_ROLE,
                role_description=USER_REFERENCE_ROLE_DESCRIPTION,
                requirement_ids=(_UNPLANNED_REQUIREMENT_ID,),
                edit_ids=(_UNPLANNED_EDIT_ID,),
                region_ids=(_UNPLANNED_REGION_ID,),
                allowed_transfers=(),
                do_not_transfer=_UNPLANNED_DO_NOT_TRANSFER,
                subject=bound.subject,
            )
        )
    return tuple(bindings)


def _payload(image_id: str, role: ImageRole, data: bytes, max_image_pixels: int) -> ImagePayload:
    header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType(header.media_type),
            size=ImageSize(width=header.width, height=header.height),
            byte_count=len(data),
        ),
        data=data,
    )


def _unplanned_preservation(
    *, allow_pose_change: bool, allow_layout_change: bool
) -> tuple[PreservationBinding, ...]:
    """The keep lines of the permissions the request does not grant."""

    items = (
        (allow_pose_change, _UNPLANNED_KEEP_POSE_ID, KEEP_POSE_TEXT),
        (allow_layout_change, _UNPLANNED_KEEP_LAYOUT_ID, KEEP_LAYOUT_TEXT),
    )
    return tuple(
        PreservationBinding(preservation_id=identifier, text=text, mandatory=True)
        for allowed, identifier, text in items
        if not allowed
    )


def _unplanned_sentence(
    descriptor: UnplannedEditDispatch, editor_text: EditorTextPlan | None
) -> str | None:
    """The sentence a direct prompt form opens with: the dispatch's own instruction or nothing."""

    if editor_text is None or editor_text.sentence is None:
        return None
    if sentence_problem(editor_text, descriptor.instruction_sha256) is not None:
        raise ValueError("unplanned dispatch sentence is not its own sendable instruction")
    # Every user image is sent, first and in order, so the numbers the sentence names stay true.
    if editor_text.user_image_ids != tuple(
        user_reference_id(item.sha256) for item in descriptor.references
    ):
        raise ValueError("unplanned dispatch sentence names other user images")
    return editor_text.sentence


def _unplanned_canvas(capabilities: EditorCapabilities, size: ImageSize) -> CanvasRequest:
    """The canvas a planned job would use on this route (``support_assembly._canvas_request``)."""

    if CanvasMode.SOURCE_SIZE in capabilities.canvas_modes:
        return CanvasRequest(mode=CanvasMode.SOURCE_SIZE)
    if CanvasMode.FIXED_SIZE in capabilities.canvas_modes:
        return CanvasRequest(mode=CanvasMode.FIXED_SIZE)
    return CanvasRequest(mode=CanvasMode.EXPLICIT_SIZE, size=size)


def build_unplanned_edit_request(
    descriptor: UnplannedEditDispatch,
    *,
    source_image_id: str,
    source: bytes,
    support_mask_png: bytes,
    editor_text: EditorTextPlan | None,
    allow_pose_change: bool,
    allow_layout_change: bool,
    capabilities: EditorCapabilities,
    max_image_pixels: int,
    reference_images: tuple[bytes, ...] = (),
    max_reference_pixels: int = 1,
) -> EditRequest:
    """The one editor request of a plan-less dispatch, or ``ValueError`` (never a changed input).

    It holds the user's exact instruction, one region that is the dispatch's own scope, every user
    reference the descriptor names (``reference_images``, in its order), and the keep lines of the
    permissions the request does not grant. ``support_mask_png`` is the user mask, or
    the full canvas of a global grant. A route without a mask transport may run only the global
    grant, so a user mask is never dropped. ``editor_text`` (``unplanned_editor_text``) selects the
    prompt form: with a sentence the compiler prints the instruction once, first; ``None`` is the
    checklist. The obligations are the same in both forms.
    """

    if hashlib.sha256(source).hexdigest() != descriptor.source_sha256:
        raise ValueError("unplanned dispatch source differs from its descriptor")
    mask_scope = descriptor.scope == SCOPE_USER_MASK
    transport = capabilities.mask_transport
    support_sha256 = hashlib.sha256(support_mask_png).hexdigest()
    if mask_scope and (
        transport is MaskTransport.NONE or support_sha256 != descriptor.user_mask_sha256
    ):
        raise ValueError("unplanned dispatch user mask cannot be sent as given")
    source_payload = _payload(source_image_id, ImageRole.SOURCE, source, max_image_pixels)
    preservation = _unplanned_preservation(
        allow_pose_change=allow_pose_change, allow_layout_change=allow_layout_change
    )
    references = _unplanned_references(descriptor, reference_images, max_reference_pixels)
    support_id = f"support-{support_sha256[:UNPLANNED_PLAN_ID_DIGEST_CHARS]}"
    regions, edits = (_UNPLANNED_REGION_ID,), (_UNPLANNED_EDIT_ID,)
    native_mask = None
    region_guide = None
    if transport is MaskTransport.NATIVE_MASK:
        native_mask = NativeMaskBinding(
            image=_payload(support_id, ImageRole.NATIVE_MASK, support_mask_png, max_image_pixels),
            region_ids=regions,
            edit_ids=edits,
        )
    elif transport is MaskTransport.VISUAL_HINT:
        region_guide = RegionGuideBinding(
            image=_payload(support_id, ImageRole.REGION_GUIDE, support_mask_png, max_image_pixels),
            region_ids=regions,
            edit_ids=edits,
        )
    return EditRequest(
        schema_version="0.1",
        request_id=f"edit-{descriptor.plan_sha256[:UNPLANNED_PLAN_ID_DIGEST_CHARS]}",
        plan_id=descriptor.plan_id,
        plan_sha256=descriptor.plan_sha256,
        source=source_payload,
        requirements=(
            RequirementBinding(
                requirement_id=_UNPLANNED_REQUIREMENT_ID,
                text=descriptor.instruction,
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=preservation,
        regions=(
            RegionBinding(
                region_id=_UNPLANNED_REGION_ID,
                support_kind=RegionSupportKind.VISIBLE if mask_scope else RegionSupportKind.GLOBAL,
                requirement_ids=(_UNPLANNED_REQUIREMENT_ID,),
                edit_ids=edits,
                source_sha256=descriptor.source_sha256,
                description=_UNPLANNED_REGION_TEXT[descriptor.scope],
            ),
        ),
        edits=(
            EditBinding(
                edit_id=_UNPLANNED_EDIT_ID,
                requirement_ids=(_UNPLANNED_REQUIREMENT_ID,),
                region_ids=regions,
                preservation_ids=tuple(item.preservation_id for item in preservation),
                reference_ids=tuple(item.reference_id for item in references),
                change_instruction=descriptor.instruction,
            ),
        ),
        references=references,
        selected_mask_transport=transport,
        region_guide=region_guide,
        native_mask=native_mask,
        # Admission requires semantic preservation; a composite route certifies outside itself.
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=_unplanned_canvas(capabilities, source_payload.descriptor.size),
        capabilities=capabilities,
        user_sentence=_unplanned_sentence(descriptor, editor_text),
    )

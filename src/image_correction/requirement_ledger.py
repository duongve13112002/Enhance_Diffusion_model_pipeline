"""Trusted, source-bound requirement ledger contracts and structured extraction."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from enum import StrEnum
from typing import Annotated, Any, Final, Literal, NamedTuple, Self, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema
from pydantic_core import InitErrorDetails, PydanticCustomError

from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED, PromptCountVerdict
from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ALLOWED_NEGATIVE_CHANGE_KINDS, ChangeKind
from image_correction.claude_capabilities import ClaudeRefusalCode, ClaudeRefusalStage
from image_correction.contracts import (
    PLANNER_ATTEMPT_PROTOCOL_LIMIT,
    PlannerWireRevision,
    RegistryId,
    Sha256Digest,
)
from image_correction.fold_order_types import OrderCheckVerdicts, Span
from image_correction.prompt_segments import (
    PromptSegment,
    _is_clean_span_cut,
    contextual_excerpt_occurrences,
    excerpt_is_ambiguous,
    excerpt_occurrences,
    locate_excerpt,
    nfc_occurrences,
    segment_prompt,
    spans_coincide,
)
from image_correction.prompts import ParseStatus, PromptEnvelope, PromptFormat, PromptRole
from image_correction.text_carriers import (
    CarrierPiece,
    Polarity,
    carrier_role,
    join_carriers,
    negative_display_span,
)
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
    stored_provider_id,
)

LEDGER_CONTRACT_VERSION: Literal["3"] = "3"
MAX_LEDGER_REQUIREMENTS = 512
MAX_LEDGER_TEXT = 4_096
# A single selector fits the same protocol text budget as all selector excerpts together.
MAX_SOURCE_SELECTOR_CHARACTERS = MAX_LEDGER_TEXT
# Protocol-bound evidence schema bound; the configured cap is ``requirement_planner.max_attempts``.
MAX_PLANNER_ATTEMPTS = PLANNER_ATTEMPT_PROTOCOL_LIMIT
# Protocol identity of the local provider selected by requirement_planner.provider (decision 456).
LOCAL_PLANNER_PROVIDER_ID = PROVIDER_LOCAL
# Fixed schema-failure labels. The wire-v1 labels remain valid so that durable
# evidence recorded before planner wire v2 can still be revalidated.
PlannerSchemaCode = Literal[
    "negative_target_binding",
    "item_non_object",
    "field_missing",
    "field_invalid",
    "field_extra",
    "reason_pattern_invalid",
    "reason_length_invalid",
    "reason_type_invalid",
    "duplicate_unresolved_reason",
    "complete_without_requirements",
    "complete_with_unresolved_reasons",
    "incomplete_without_reason",
    "self_dependency",
    "dependency_out_of_range",
    "source_offset_pair",
    "source_offset_order",
    "duplicate_dependency_index",
    "other_validation",
    "binding_version",
    "binding_duplicate",
    "binding_self",
    "binding_range",
    "binding_cycle",
    "binding_kind",
    "binding_target_kind",
    "binding_segment",
    "root_non_object",
    "non_visual_item_non_object",
    "clarification_non_object",
    "excerpt_blank",
    "requested_edit_not_negative",
    "clarification_question_invalid",
    "string_not_unicode",
]
# Fixed result labels of the opt-in saved failing reply (decision 551): a write error or an
# existing file is evidence, never a change of the planning outcome.
PlannerCaptureLabel = Literal["written", "exists", "too_large", "failed"]


class LedgerModel(BaseModel):
    """Immutable model used at the trusted planner boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class LedgerStatus(StrEnum):
    COMPLETE = "complete"
    NEEDS_REVIEW = "needs_review"


class CoverageVerdict(StrEnum):
    TRUSTED = "trusted"
    NEEDS_REVIEW = "needs_review"


class ExtractionMethod(StrEnum):
    STRUCTURED = "structured"
    LOCAL = PROVIDER_LOCAL
    GEMINI = PROVIDER_GEMINI
    CLAUDE = PROVIDER_CLAUDE
    OPENAI = PROVIDER_OPENAI
    REVIEWED_REPLAY = "reviewed_replay"

    @classmethod
    def _missing_(cls, value: object) -> ExtractionMethod | None:
        # Read side only: a stored ledger keeps ``qwen`` / ``gemini_flash_lite`` (decision 456).
        resolved = stored_provider_id(value) if isinstance(value, str) else None
        return cls(resolved) if resolved is not None and resolved != value else None


class PlannerAttemptKind(StrEnum):
    NORMAL = "normal"
    REPAIR = "repair"
    REEVALUATION = "reevaluation"
    FALLBACK = "fallback"
    # A further call with the NORMAL prompt after an unusable first reply (decision pending,
    # Q114): the same provider, model and contract, no repair text. May repeat, bounded by the
    # sequence cap.
    FRESH = "fresh"


class PlannerAttemptOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    RESPONSE_FAILURE = "response_failure"
    SCHEMA_FAILURE = "schema_failure"
    DOMAIN_FAILURE = "domain_failure"
    INCOMPLETE_COVERAGE = "incomplete_coverage"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    RATE_LIMITED = "rate_limited"
    SAFETY_BLOCKED = "safety_blocked"
    PROVIDER_FAILURE = "provider_failure"


class PlannerQwenFailureCode(StrEnum):
    """Fixed Qwen failure labels that may enter durable planner evidence."""

    INVALID_COMPLETION = "invalid_completion"
    TRUNCATED_RESPONSE = "truncated_response"
    UNSUPPORTED_FINISH_STATE = "unsupported_finish_state"
    RESPONSE_TOO_LARGE = "response_too_large"
    MODEL_MISMATCH = "model_mismatch"
    SERVICE_UNAVAILABLE = "service_unavailable"
    OTHER_QWEN_FAILURE = "other_qwen_failure"


# Protocol-bound drift set (T93 4E): the codes of ``qwen_client.QWEN_CLIENT_FAILURE_CODES`` that
# have no label above and are recorded as ``other_qwen_failure`` (``deadline_exceeded`` is no Qwen
# label: its outcome carries none). A test requires every exported code to be a label above or
# listed here; a new client code fails it until someone decides which.
QWEN_CODES_WITHOUT_PLANNER_LABEL: Final = frozenset(
    {
        "deadline_exceeded",
        "evidence_write_failed",
        "image_budget_exceeded",
        "image_hash_mismatch",
        "image_manifest_mismatch",
        "image_read_failed",
        "image_transfer_multiframe",
        "image_transfer_oversized",
        "image_transfer_total_unfittable",
        "image_transfer_undecodable",
        "image_transfer_unfittable",
        "image_transfer_unsupported_mode",
        "invalid_image_path",
        "invalid_json_structure",
        "invalid_repair_response",
        "repair_prompt_failed",
        "repair_validation_failed",
        "request_budget_mismatch",
        "response_schema_required",
        "response_validation_failed",
        "runtime_response_mismatch",
        "unexpected_reasoning_output",
        "unrepairable_response",
        "unsupported_image",
    }
)


class PlannerEscalationFailureCode(StrEnum):
    """Fixed Claude failure labels that tell a model failure from a prompt/system one."""

    BUDGET_EXHAUSTED = "budget_exhausted"
    USD_BUDGET_EXHAUSTED = "usd_budget_exhausted"
    # Decision 412: the primary VLM arm's window has no call left.
    ARM_WINDOW_EXHAUSTED = "arm_window_exhausted"
    OUTPUT_TRUNCATED = "output_truncated"


# Protocol-bound dependent-item vocabulary. An integer is a reply-local entity position.
NegativeTargetTag = Literal["none", "predicate", "text"]
NegativeTarget = Annotated[StrictInt, Field(ge=0, lt=MAX_LEDGER_REQUIREMENTS)] | NegativeTargetTag


OperationIssueCode = Literal[
    "operation_missing_destination", "operation_endpoint_conflict", "operation_attachment_conflict"
]
OPERATION_ISSUE_CODES: frozenset[OperationIssueCode] = frozenset(
    {
        "operation_missing_destination",
        "operation_endpoint_conflict",
        "operation_attachment_conflict",
    }
)
# Protocol-bound names of the two bounded retag repairs (n7fix6).
OperationRetagForm = Literal["entity_attribute", "removal_negative"]
# The one refusal each form may repair, and nothing else.
_RETAG_FORM_ISSUE: Final[Mapping[OperationRetagForm, OperationIssueCode]] = {
    "entity_attribute": "operation_missing_destination",
    "removal_negative": "operation_attachment_conflict",
}
OPERATION_REPAIR_CHANGED: Final = "operation_repair_changed_binding"
OPERATION_RETAG_GRANT_REFUSED: Final = "operation_retag_grant_refused"

PlannerIssueCode = Literal[
    "segment_invalid",
    "excerpt_not_found",
    "segment_uncovered",
    "segment_not_atomic",
    "words_uncovered",
    "binding_unbound",
    "binding_ambiguous",
    "binding_duplicate_conflict",
    "binding_negative_target_span",
    "binding_negative_target_count",
    "binding_negative_scope",
    "binding_selector_target_missing",
    "binding_selector_target_conflict",
    "binding_selector_scope",
    "binding_inference_conflict",
    "binding_fan_out",
    "binding_entity_in_identity",
    "change_kind_conflict",
    "text_unbound",
    OperationIssueCode,
    "operation_removal_carrier_missing",
]
# An entity-targeted negative states that entity's absence. The only count group it may carry is
# the same statement in numbers (wire enum members, protocol-bound): a total or at-most of zero.
NEGATIVE_COUNT_ISSUE: Final = "binding_negative_target_count"
ABSENCE_COUNT_BASES: Final = frozenset({"total", "at_most"})
# Missing atomic coverage and explicit binding refusals block the ledger. Other
# unmatched excerpts, uncovered words and a text that did not bind (``text_unbound``, counted on
# the ledger instead) remain advisory and visible to review.
BLOCKING_PLANNER_ISSUES: frozenset[str] = frozenset(
    {
        "segment_uncovered",
        "segment_not_atomic",
        "binding_unbound",
        "binding_ambiguous",
        "binding_duplicate_conflict",
        "binding_negative_target_span",
        "binding_negative_target_count",
        "binding_negative_scope",
        "binding_selector_target_missing",
        "binding_selector_target_conflict",
        "binding_selector_scope",
        "binding_inference_conflict",
        "binding_fan_out",
        "binding_entity_in_identity",
        "change_kind_conflict",
        *OPERATION_ISSUE_CODES,
        "operation_removal_carrier_missing",
    }
)
# Size bounds of one attempt's detail record (an evidence-schema limit, not a deployment choice).
# The reply parser already caps items at MAX_LEDGER_REQUIREMENTS, so the item bound never cuts.
# The issue and uncovered-run bounds are chosen as 4 x that cap, not derived from any payload
# limit: item-level findings are few per item, but segment-level ones scale with the prompt's
# segments, so a very long prompt (thousands of sentences) can exceed them. Over a bound the
# builder records ``truncation`` and the attempt is a domain failure, never a silent cut.
DETAIL_MAX_ITEMS: Final = MAX_LEDGER_REQUIREMENTS
DETAIL_MAX_ISSUES: Final = 4 * MAX_LEDGER_REQUIREMENTS
DETAIL_MAX_UNCOVERED: Final = 4 * MAX_LEDGER_REQUIREMENTS
# Outcomes of an attempt whose reply parsed into a planner payload (or that owes a closed reason
# for having none): such an attempt must carry ``detail`` or ``no_detail_reason``.
_PARSED_OUTCOMES: Final = frozenset(
    {
        PlannerAttemptOutcome.SUCCEEDED,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
    }
)
NoDetailReason = Literal["no_plan_requested", "identity_mismatch", "provider_reported"]
NEGATIVE_REPAIR_SKIPPED: Final = "planner_repair_skipped_undeclared_negative"
SELECTOR_REPAIR_SKIPPED: Final = "planner_repair_skipped_source_selector"
UNREADABLE_SCOPE_REPAIR_SKIPPED: Final = "planner_repair_skipped_unreadable_scope"
RepairSkipReason = Literal[
    "planner_repair_skipped_undeclared_negative",
    "planner_repair_skipped_source_selector",
    "planner_repair_skipped_unreadable_scope",
]
# Protocol-bound grammar of ``provider_failure_detail``: a class name, then an optional HTTP status.
PROVIDER_FAILURE_DETAIL_PATTERN: Final = r"^[A-Za-z][A-Za-z0-9]{0,47}(:[1-5][0-9]{2})?$"


class PlannerDetailItem(LedgerModel):
    """One reply item as the model declared it: offsets, enums and indices, never text.

    ``index`` is the item's position in the reply before any deduplication, so ``depends_on``
    and ``duplicate_of`` refer to the same numbering. ``change_kind`` and ``requested_edit`` are
    the declared values; the binding lifts or drops them deterministically from ``kind``. An
    unlocated excerpt keeps only its length in characters and a sha256.
    """

    index: StrictInt = Field(ge=0)
    segment: StrictInt = Field(ge=0)
    kind: RequirementKind
    start: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    end: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    excerpt_length: StrictInt | None = Field(
        default=None, ge=1, le=MAX_LEDGER_TEXT, exclude_if=lambda value: value is None
    )
    excerpt_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    change_kind: ChangeKind | None = Field(default=None, exclude_if=lambda value: value is None)
    requested_edit: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    negative_target: NegativeTarget | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    depends_on: tuple[StrictInt, ...] | None = Field(
        default=None, max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value is None
    )
    covered_by: tuple[StrictInt, ...] | None = Field(
        default=None, max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value is None
    )
    duplicate_of: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_item(self) -> Self:
        if (self.start is None) != (self.end is None):
            raise ValueError("detail item span needs both offsets")
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise ValueError("detail item span is empty")
        located = self.start is not None
        if located == (self.excerpt_length is not None) or located == (
            self.excerpt_sha256 is not None
        ):
            raise ValueError("only an unlocated detail item keeps an excerpt length and hash")
        if self.depends_on is not None and (
            any(value < 0 for value in self.depends_on)
            or any(a >= b for a, b in zip(self.depends_on, self.depends_on[1:], strict=False))
        ):
            raise ValueError("detail item dependencies must be sorted, unique and non-negative")
        if self.covered_by is not None and (
            self.kind is not RequirementKind.EVENT
            or not self.requested_edit
            or any(value < 0 or value == self.index for value in self.covered_by)
            or len(set(self.covered_by)) != len(self.covered_by)
        ):
            raise ValueError("detail command coverage must contain distinct non-self indices")
        if self.duplicate_of is not None and self.duplicate_of >= self.index:
            raise ValueError("a duplicate points at an earlier item")
        return self


SelectorIssueRole = Literal[
    "selector", "edit_carrier", "source_target", "retained_anchor", "final_dependent"
]
OperationIssueRole = Literal["operation_source", "operation_destination", "operation_attachment"]


class PlannerDetailIssue(LedgerModel):
    """One planner issue as a code and coordinates; the issue text is never kept."""

    code: PlannerIssueCode
    blocking: StrictBool
    item: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    segment: StrictInt = Field(ge=0)
    start: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    end: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    role: SelectorIssueRole | OperationIssueRole | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    target_item: StrictInt | None = Field(
        default=None, ge=0, lt=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value is None
    )
    dependent_item: StrictInt | None = Field(
        default=None, ge=0, lt=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value is None
    )
    selector_index: StrictInt | None = Field(
        default=None, ge=0, lt=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_issue(self) -> Self:
        if self.blocking != (self.code in BLOCKING_PLANNER_ISSUES):
            raise ValueError("detail issue blocking flag disagrees with its code")
        if (self.start is None) != (self.end is None) or (
            self.start is not None and self.end is not None and self.end <= self.start
        ):
            raise ValueError("detail issue span is invalid")
        return self

    def sort_key(self) -> tuple[bool, int, int, int, str]:
        return (
            self.item is None,
            self.item or 0,
            self.segment,
            -1 if self.start is None else self.start,
            self.code,
        )


class PlannerDetailUncovered(LedgerModel):
    """A run of prompt words no atomic excerpt covers: a span and its unit count only."""

    segment: StrictInt = Field(ge=0)
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=1)
    units: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def validate_span(self) -> Self:
        if self.end <= self.start:
            raise ValueError("uncovered span is empty")
        return self


class PlannerDetailSpan(LedgerModel):
    """A source span as offsets only (a non_visual row the binder dropped, never its text)."""

    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def validate_span(self) -> Self:
        if self.end <= self.start:
            raise ValueError("detail span is empty")
        return self


class PlannerDetailTruncation(LedgerModel):
    """How many entries a bound cut; present only when something was cut, never silent."""

    omitted_items: StrictInt = Field(ge=0)
    omitted_issues: StrictInt = Field(ge=0)
    omitted_uncovered: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def validate_cut(self) -> Self:
        if not (self.omitted_items or self.omitted_issues or self.omitted_uncovered):
            raise ValueError("a truncation record must omit something")
        return self


class PlannerAttemptDetail(LedgerModel):
    """What one parsed planner reply said and where it failed, without any prompt text.

    The counts are totals of the reply; the lists hold every entry unless ``truncation`` says
    otherwise. Lists are in reply order (items by index, issues by item then segment then
    offset, uncovered runs by segment then offset), so equal replies serialize equally.
    """

    items: tuple[PlannerDetailItem, ...] = Field(max_length=DETAIL_MAX_ITEMS)
    issues: tuple[PlannerDetailIssue, ...] = Field(max_length=DETAIL_MAX_ISSUES)
    uncovered: tuple[PlannerDetailUncovered, ...] = Field(max_length=DETAIL_MAX_UNCOVERED)
    item_count: StrictInt = Field(ge=0)
    issue_count: StrictInt = Field(ge=0)
    blocking_issue_count: StrictInt = Field(ge=0)
    uncovered_count: StrictInt = Field(ge=0)
    # Denominator for externally adjudicated predicate-to-entity mistypes on the laptop round.
    entity_negative_target_count: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    # Decision 795. These are indices in the first reply, before any repair reordering.
    negative_target_from_repair: tuple[
        Annotated[StrictInt, Field(ge=0, lt=MAX_LEDGER_REQUIREMENTS)], ...
    ] = Field(default=(), max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: not value)
    # n7fx3: non_visual rows fully inside a bound selector span, dropped at admission because the
    # selector already covers those letters. Sorted, unique, offsets only; omitted while empty.
    dropped_non_visual: tuple[PlannerDetailSpan, ...] = Field(
        default=(), max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: not value
    )
    truncation: PlannerDetailTruncation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_detail(self) -> Self:
        supplied = self.negative_target_from_repair
        if supplied != tuple(sorted(set(supplied))):
            raise ValueError("supplied negative targets must be in first-reply index order")
        dropped = [(item.start, item.end) for item in self.dropped_non_visual]
        if dropped != sorted(set(dropped)):
            raise ValueError("dropped non_visual spans must be sorted and unique")
        cut = self.truncation or PlannerDetailTruncation.model_construct(
            omitted_items=0, omitted_issues=0, omitted_uncovered=0
        )
        if (
            len(self.items) + cut.omitted_items != self.item_count
            or len(self.issues) + cut.omitted_issues != self.issue_count
            or len(self.uncovered) + cut.omitted_uncovered != self.uncovered_count
        ):
            raise ValueError("detail counts disagree with its lists")
        recorded_blocking = sum(item.blocking for item in self.issues)
        if self.entity_negative_target_count is not None and not (
            sum(isinstance(item.negative_target, int) for item in self.items)
            <= self.entity_negative_target_count
            <= sum(isinstance(item.negative_target, int) for item in self.items) + cut.omitted_items
        ):
            raise ValueError("detail entity negative target count disagrees with its items")
        if self.truncation is None:
            if recorded_blocking != self.blocking_issue_count:
                raise ValueError("detail blocking count disagrees with its issues")
        elif not recorded_blocking <= self.blocking_issue_count <= self.issue_count:
            raise ValueError("detail blocking count is out of range")
        if any(a.index >= b.index for a, b in zip(self.items, self.items[1:], strict=False)):
            raise ValueError("detail items must be in reply order")
        if any(
            target >= self.item_count for item in self.items for target in item.covered_by or ()
        ):
            raise ValueError("detail command coverage index exceeds the reply item count")
        keys = [item.sort_key() for item in self.issues]
        if keys != sorted(keys):
            raise ValueError("detail issues must be in canonical order")
        runs = [(item.segment, item.start, item.end) for item in self.uncovered]
        if runs != sorted(runs):
            raise ValueError("detail uncovered runs must be in source order")
        return self


class PlannerEvidenceIncompleteError(ValueError):
    """A parsed planner attempt carries neither detail nor a closed reason for having none."""


class LedgerDiagnostic(LedgerModel):
    code: RegistryId
    message: Annotated[str, Field(min_length=1, max_length=256)]


OrderCheckOutcome = Literal[
    "completed",
    "response_refused",
    "provider_failure",
    "deadline_exceeded",
    "too_many_candidates",
    "provider_unsupported",
]
# The checker prompt revisions a record can name (``fold_order_check`` keeps the texts and
# asserts it offers exactly these names).
OrderCheckRevision = Literal["FOLD_ORDER_CHECK_V01", "FOLD_ORDER_CHECK_V02", "FOLD_ORDER_CHECK_V03"]


class OrderCheckEvidence(LedgerModel):
    """What the second key of the edit-fragment fold did for one reply (T-FOLD-RISKS).

    Counts, a digest, the prompt revision and the time the check added; never prompt text or
    reply text. Absent when the profile's ``edit_fold_check`` is ``off`` or the reply flagged no
    event. ``prompt_revision`` is omitted while absent (a record written before V02, or a check
    that ended before a prompt was rendered), so stored evidence keeps its bytes.
    """

    outcome: OrderCheckOutcome
    candidates: StrictInt = Field(ge=1)
    confirmed: StrictInt = Field(ge=0)
    response_sha256: Sha256Digest | None = None
    elapsed_ms: StrictInt = Field(ge=0)
    prompt_revision: OrderCheckRevision | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def counts_follow_the_outcome(self) -> Self:
        if self.confirmed > self.candidates:
            raise ValueError("an order check cannot confirm more events than it was asked about")
        if self.outcome != "completed" and self.confirmed:
            raise ValueError("only a completed order check confirms an event")
        if (self.outcome in {"completed", "response_refused"}) != (
            self.response_sha256 is not None
        ):
            raise ValueError("an order check names the reply it read exactly when it read one")
        return self


class OperationRetagEvidence(LedgerModel):
    """The accepted retag's source reply and stable application-owned entity identity.

    ``form`` names the one change the repair may make (n7fix6). ``entity_attribute``: the entity
    ``first_item`` changes from ``object_replace`` to ``attribute``. ``removal_negative``:
    ``entity_id`` is an ``object_replace`` entity and ``first_item`` its removal negative, whose
    ``change_kind`` changes from ``object_remove`` to ``object_replace``. Neither form moves a
    span, an edge or an entity; the default form keeps stored ledgers byte-identical.
    """

    previous_reply_sha256: Sha256Digest
    entity_id: RegistryId
    first_item: StrictInt = Field(ge=0, lt=MAX_LEDGER_REQUIREMENTS)
    form: OperationRetagForm = Field(
        default="entity_attribute", exclude_if=lambda value: value == "entity_attribute"
    )


class PlannerAttemptEvidence(LedgerModel):
    """Redacted provider evidence; raw prompts and responses are never stored here."""

    provider_id: RegistryId
    model_id: RegistryId
    runtime_revision: RegistryId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    attempt: PlannerAttemptKind
    outcome: PlannerAttemptOutcome
    response_sha256: Sha256Digest | None = None
    # Historical attempts carry no affirmative proof of a rejected reply's identity.
    response_identity_verified: StrictBool = Field(
        default=False, exclude_if=lambda value: not value
    )
    qwen_failure_code: PlannerQwenFailureCode | None = None
    schema_error_category: Literal["json_structure", "payload_validation"] | None = None
    schema_error_locations: tuple[str, ...] = Field(default=(), max_length=8)
    schema_error_codes: tuple[PlannerSchemaCode, ...] = Field(default=(), max_length=8)
    # Advisory planner-reply findings, recorded as counts so no prompt text is retained.
    unmatched_excerpt_count: StrictInt = Field(default=0, ge=0, le=MAX_LEDGER_REQUIREMENTS)
    uncovered_word_segment_count: StrictInt = Field(default=0, ge=0, le=MAX_LEDGER_REQUIREMENTS)
    # Decision 236 label of an escalated attempt; omitted otherwise so old evidence
    # serializes unchanged (the ledger digest excludes attempts in any case).
    escalation_trigger: (
        Literal["per_request", "failure_rate_window", "primary_vlm_route"] | None
    ) = Field(default=None, exclude_if=lambda value: value is None)
    # Why a Claude call failed when the outcome alone cannot say (decision 296e).
    escalation_failure_code: PlannerEscalationFailureCode | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # What a parsed reply said (offsets, enums, indices; never text) and, when a parsed-outcome
    # attempt has none, the closed reason. Both are omitted while absent, so stored attempts keep
    # their bytes; ``require_attempt_evidence`` refuses a new parsed attempt with neither.
    detail: PlannerAttemptDetail | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    no_detail_reason: NoDetailReason | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    repair_skip_reason: RepairSkipReason | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    negative_repair_baseline: Literal["absent", "recoverable"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    operation_retag: OperationRetagEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 551: what the opt-in saved-reply write of a schema-failing (or, edplan, a
    # schema-valid but coverage-failing) attempt did. Omitted while absent (switch off), so stored
    # attempts keep their bytes.
    schema_failure_capture: PlannerCaptureLabel | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # T-FOLD-RISKS: the second key of the edit-fragment fold. Omitted while absent (switch off or
    # no flagged event), so stored attempts keep their bytes.
    order_check: OrderCheckEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Part 6: what kind of failure a call that returned no reply was, so two ``provider_failure``
    # attempts can be told apart: the exception class name and, for an HTTP status error, its
    # status (``APIStatusError:529``). Never a body, URL or message; omitted while absent.
    provider_failure_detail: (
        Annotated[str, Field(pattern=PROVIDER_FAILURE_DETAIL_PATTERN)] | None
    ) = Field(default=None, exclude_if=lambda value: value is None)
    provider_refusal_stage: ClaudeRefusalStage | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    provider_refusal_code: ClaudeRefusalCode | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 1050: the local planner's own binding of a refused reply (served model alias and
    # call identity matched, received bytes re-hashed, configured artifact digest). Omitted while
    # absent, so stored attempts keep their bytes. It is a local digest, never a third-party proof.
    local_reply_bound: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    artifact_identity_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_local_reply_binding(self) -> Self:
        if (self.artifact_identity_sha256 is not None) != self.local_reply_bound:
            raise ValueError("a local reply binding needs its artifact digest and nothing else")
        if self.local_reply_bound and (
            self.provider_id != LOCAL_PLANNER_PROVIDER_ID
            or self.runtime_revision is None
            or self.outcome is not PlannerAttemptOutcome.SCHEMA_FAILURE
            or self.response_sha256 is None
            or self.schema_error_category != "payload_validation"
            or self.response_identity_verified
            or self.qwen_failure_code is not None
        ):
            raise ValueError("a local reply binding needs a received local payload refusal")
        return self

    @model_validator(mode="after")
    def validate_detail_evidence(self) -> Self:
        if self.operation_retag is not None and (
            self.attempt is not PlannerAttemptKind.REPAIR
            or self.outcome is not PlannerAttemptOutcome.SUCCEEDED
            or self.response_sha256 is None
            or self.detail is None
        ):
            raise ValueError("an operation retag requires a successful, bound repair")
        if (
            self.negative_repair_baseline is not None
            and self.attempt is not PlannerAttemptKind.REPAIR
        ):
            raise ValueError("a negative repair baseline belongs to a repair attempt")
        if self.repair_skip_reason is not None and self.attempt is PlannerAttemptKind.REPAIR:
            raise ValueError("a skipped repair belongs to the preceding attempt")
        if self.provider_failure_detail is not None and self.outcome in _PARSED_OUTCOMES:
            raise ValueError("a provider failure detail needs a failed attempt")
        if (self.provider_refusal_stage is None) != (self.provider_refusal_code is None) or (
            self.provider_refusal_stage is not None
            and (
                self.outcome is not PlannerAttemptOutcome.PROVIDER_FAILURE
                or self.response_sha256 is not None
            )
        ):
            raise ValueError("a local refusal needs both labels and no response")
        if self.detail is not None:
            if (
                self.detail.negative_target_from_repair
                and self.attempt is not PlannerAttemptKind.REPAIR
            ):
                raise ValueError("supplied negative targets need a repair attempt")
            if self.outcome not in _PARSED_OUTCOMES or self.no_detail_reason is not None:
                raise ValueError("planner detail needs a parsed outcome and no absence reason")
            truncated = self.detail.truncation is not None
            blocking = self.detail.blocking_issue_count
            domain_failure = self.outcome is PlannerAttemptOutcome.DOMAIN_FAILURE
            if truncated and not domain_failure:
                raise ValueError("a truncated planner detail is a domain failure")
            incomplete = self.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
            if not truncated and not domain_failure and (blocking > 0) != incomplete:
                raise ValueError("planner outcome disagrees with its blocking issues")
            if not truncated and (
                self.unmatched_excerpt_count
                != sum(
                    item.code in {"excerpt_not_found", "segment_invalid"}
                    for item in self.detail.issues
                )
                or self.uncovered_word_segment_count
                != sum(item.code == "words_uncovered" for item in self.detail.issues)
            ):
                raise ValueError("planner counters disagree with the detail issues")
        elif self.no_detail_reason is not None:
            allowed = {
                "no_plan_requested": {
                    PlannerAttemptOutcome.SUCCEEDED,
                    PlannerAttemptOutcome.DOMAIN_FAILURE,
                },
                "identity_mismatch": {PlannerAttemptOutcome.DOMAIN_FAILURE},
                "provider_reported": _PARSED_OUTCOMES,
            }[self.no_detail_reason]
            if self.outcome not in allowed:
                raise ValueError("planner detail absence reason does not match the outcome")
        return self

    @model_validator(mode="after")
    def validate_schema_error_evidence(self) -> Self:
        # The primary VLM arm (decision 412) has no attempt before its call: its first call is
        # the normal attempt, every other escalation label is a fallback after a local failure.
        escalated_kinds = (
            {PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR}
            if self.escalation_trigger == "primary_vlm_route"
            else {PlannerAttemptKind.FALLBACK, PlannerAttemptKind.REPAIR}
        )
        if self.escalation_trigger is not None and self.attempt not in escalated_kinds:
            raise ValueError("an escalated planner attempt must be the fallback or repair attempt")
        if not escalation_failure_code_matches_outcome(self.escalation_failure_code, self.outcome):
            raise ValueError("escalation failure code does not match planner outcome")
        if not qwen_failure_code_matches_outcome(self.qwen_failure_code, self.outcome):
            raise ValueError("Qwen failure code does not match planner outcome")
        # A received reply that a provider's own validator refused (the Claude planner client)
        # is a response failure with a digest; it keeps its outcome and may carry the labels.
        received_response_failure = (
            self.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
            and self.response_sha256 is not None
        )
        if self.response_identity_verified and (
            self.provider_id != PROVIDER_CLAUDE
            or not received_response_failure
            or self.schema_error_category != "payload_validation"
            or self.qwen_failure_code is not None
            or self.escalation_failure_code is not None
            or self.provider_failure_detail is not None
            or self.provider_refusal_stage is not None
            or self.provider_refusal_code is not None
        ):
            raise ValueError(
                "verified response identity requires a received Claude payload refusal"
            )
        if (
            self.schema_error_category is not None
            and self.outcome is not PlannerAttemptOutcome.SCHEMA_FAILURE
            and not received_response_failure
        ):
            raise ValueError("schema error category requires schema failure")
        if self.schema_failure_capture is not None and (
            self.outcome
            not in {PlannerAttemptOutcome.SCHEMA_FAILURE, PlannerAttemptOutcome.INCOMPLETE_COVERAGE}
            and not received_response_failure
        ):
            raise ValueError(
                "a saved failing reply requires a schema, coverage or received response failure"
            )
        if self.schema_error_locations and self.schema_error_category != "payload_validation":
            raise ValueError("schema locations require payload validation failure")
        if self.schema_error_codes and (
            self.schema_error_category != "payload_validation"
            or len(self.schema_error_codes) != len(self.schema_error_locations)
        ):
            raise ValueError("schema codes require aligned payload-validation locations")
        if any(
            len(label) > 128 or not re.fullmatch(r"[a-z_]+(?:\.[a-z_]+)*", label)
            for label in self.schema_error_locations
        ):
            raise ValueError("schema error location is invalid")
        return self


def escalation_failure_code_matches_outcome(
    code: PlannerEscalationFailureCode | None,
    outcome: PlannerAttemptOutcome,
) -> bool:
    if code is None:
        return True
    if code in {
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
    }:
        return outcome is PlannerAttemptOutcome.RATE_LIMITED
    return outcome is PlannerAttemptOutcome.RESPONSE_FAILURE


def qwen_failure_code_matches_outcome(
    code: PlannerQwenFailureCode | None,
    outcome: PlannerAttemptOutcome,
) -> bool:
    if code is None:
        return True
    if code is PlannerQwenFailureCode.OTHER_QWEN_FAILURE:
        return outcome in {
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            PlannerAttemptOutcome.PROVIDER_FAILURE,
        }
    return outcome is PlannerAttemptOutcome.RESPONSE_FAILURE


class RequirementSourceSpan(LedgerModel):
    """Exact authoritative source evidence for one requirement."""

    prompt_id: RegistryId
    prompt_sha256: Sha256Digest
    locator: Annotated[str, Field(min_length=1, max_length=2_048)]
    start: StrictInt | None = Field(default=None, ge=0)
    end: StrictInt | None = Field(default=None, ge=0)
    excerpt: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT, repr=False)]
    excerpt_sha256: Sha256Digest
    extraction_method: ExtractionMethod
    provider_id: RegistryId | None = None

    @field_validator("excerpt")
    @classmethod
    def excerpt_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("requirement source excerpt must not be blank")
        return value

    @model_validator(mode="after")
    def validate_span_and_provenance(self) -> Self:
        if (self.start is None) != (self.end is None):
            raise ValueError("source offsets must be supplied together")
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise ValueError("source offsets must identify a non-empty span")
        if hashlib.sha256(self.excerpt.encode("utf-8")).hexdigest() != self.excerpt_sha256:
            raise ValueError("source excerpt hash does not match")
        provider_authored = self.extraction_method is not ExtractionMethod.STRUCTURED
        if provider_authored != (self.provider_id is not None):
            raise ValueError("only provider-authored requirements identify a provider")
        return self


class LedgerRequirement(LedgerModel):
    model_atomic: StrictBool | None = Field(default=None, exclude_if=lambda value: value is None)
    id: RegistryId
    kind: RequirementKind
    text: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT)]
    mandatory: Literal[True] = True
    source: RequirementSourceSpan
    depends_on: Annotated[
        tuple[RegistryId, ...], Field(default=(), max_length=MAX_LEDGER_REQUIREMENTS)
    ]
    # Protocol evidence, omitted on old ledgers to preserve their serialized hashes.
    binding_evidence: Literal["explicit_agrees", "explicit_no_inference"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R-259: the change kind the planner bound to this requirement's verbatim excerpt. None
    # (omitted from dumps, so old ledger digests keep their bytes) is untagged: no edit bound to
    # it is ever authorised. A negative requirement carries one only when it is flagged below.
    change_kind: ChangeKind | None = Field(default=None, exclude_if=lambda value: value is None)
    # F-REMOVAL: the planner's flag that this negative item is an instruction to edit (remove,
    # erase, replace), not a description of what must be absent. Default false and omitted from
    # dumps while false, so every stored ledger digest keeps its bytes.
    requested_edit: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    # A tag ("predicate"/"text") or the durable ID of the excluded entity.
    negative_target: RegistryId | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def negative_requirement_kind_follows_the_flag(self) -> Self:
        negative = self.kind is RequirementKind.NEGATIVE
        if self.requested_edit and not negative:
            raise ValueError("only a negative requirement may be flagged requested_edit")
        if negative and self.change_kind is not None and not self.requested_edit:
            raise ValueError("an unflagged negative requirement authorises no change kind")
        if self.requested_edit and self.change_kind not in ALLOWED_NEGATIVE_CHANGE_KINDS:
            raise ValueError("a flagged negative requirement needs a removal-type change kind")
        if self.negative_target is not None and (
            not negative
            or self.negative_target == "none"
            or (
                self.negative_target == "predicate" and (not self.depends_on or self.requested_edit)
            )
            or (
                self.negative_target not in ("predicate", "text")
                and self.negative_target not in self.depends_on
            )
            or (
                self.requested_edit
                and (self.negative_target == "text") != (self.change_kind is ChangeKind.TEXT)
            )
        ):
            raise ValueError("requirement negative_target is incompatible with its binding")
        return self

    @field_validator("text")
    @classmethod
    def text_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("requirement text must not be blank")
        return value

    @field_validator("depends_on")
    @classmethod
    def dependencies_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("requirement dependencies must be unique")
        return value


FoldReason = Literal["edit_verb_event", "requested_edit_negative_respan", "edit_connective"]
# Protocol-bound: the kinds each fold reason may name on the wire.
_FOLDED_KINDS_BY_REASON: Final[dict[str, frozenset[RequirementKind]]] = {
    "edit_verb_event": frozenset({RequirementKind.EVENT}),
    "requested_edit_negative_respan": frozenset({RequirementKind.NEGATIVE}),
    "edit_connective": frozenset({RequirementKind.RELATION, RequirementKind.EVENT}),
}


class FoldedFragment(LedgerModel):
    """A planner item an edit job did not keep as an audited requirement (T-LEDGER-FOLD).

    Offsets into the original prompt only (the prompt digest is already on the ledger), so
    nothing leaves the ledger silently and no prompt text is repeated. ``edit_verb_event``: a
    verb-only event dropped; its words stay covered. ``requested_edit_negative_respan``: a flagged
    negative narrowed from ``[start, end)`` to the one entity it names, ``[kept_start, kept_end)``.
    ``edit_connective``: the unflagged relation or event that links the taken object to the
    replacement of a flagged replace order ("thành", "into") dropped; its words stay covered.
    """

    reason: FoldReason
    kind: RequirementKind
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=1)
    kept_start: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    kept_end: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    change_kind: ChangeKind
    # V13: IDs of the retained obligations the model explicitly named as carriers.
    model_carriers: tuple[RegistryId, ...] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_LEDGER_REQUIREMENTS,
        exclude_if=lambda value: value is None,
    )
    # T-FOLD-RISKS: digest of the checker reply whose ``order`` verdict let this fold happen;
    # omitted while the fold ran on the planner's flag alone, so every earlier ledger keeps its
    # bytes.
    order_check_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def span_follows_the_reason(self) -> Self:
        if self.end <= self.start:
            raise ValueError("folded fragment offsets must identify a non-empty span")
        respan = self.reason == "requested_edit_negative_respan"
        if self.kind not in _FOLDED_KINDS_BY_REASON[self.reason]:
            raise ValueError("the folded kind must be the one the reason folds")
        if respan != (self.kept_start is not None and self.kept_end is not None) or (
            (self.kept_start is None) != (self.kept_end is None)
        ):
            raise ValueError("only a re-spanned negative names the span it kept")
        if (
            self.kept_start is not None
            and self.kept_end is not None
            and not (self.start <= self.kept_start < self.kept_end <= self.end)
        ):
            raise ValueError("the kept span must lie inside the folded span")
        return self


# Protocol-bound wire vocabulary of ``PlannerClarification.interpretation`` (planner wire v7+).
CLARIFICATION_CLEAR: Final = "clear"
CLARIFICATION_USABLE: Final = "usable"
CLARIFICATION_NONE: Final = "none"
# Safety-bound: invisible or direction-changing characters would hide or reorder the question a
# person reads (bidi embedding, override and isolate controls; the Unicode tag block).
_QUESTION_REFUSED_RANGES: Final = (
    range(0x202A, 0x202F),
    range(0x2066, 0x206A),
    range(0xE0000, 0xE0080),
)


def question_text_is_safe(text: str) -> bool:
    """One visible line a person can read: encodable, no control, separator or hidden character."""

    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    visible = False
    for character in text:
        category = unicodedata.category(character)
        if category in {"Cc", "Zl", "Zp"} or any(
            ord(character) in span for span in _QUESTION_REFUSED_RANGES
        ):
            return False
        visible = visible or category not in {"Cf", "Zs"}
    return visible


class PlannerClarification(LedgerModel):
    """The planner's question about an unclear prompt (R-260, planner wire v7+).

    ``clear``: the prompt is unambiguous (normalised to ``None`` before the gate).
    ``usable``: the prompt can be carried out on a best reading and the question would still
    help. ``none``: no reading can be carried out. The text is advisory model output shown to
    a person: it is bounded here and again by ``correction.clarification.max_question_characters``.
    """

    interpretation: Literal["clear", "usable", "none"]
    question: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT, repr=False)]

    @field_validator("question")
    @classmethod
    def question_is_one_visible_line(cls, value: str) -> str:
        if not question_text_is_safe(value):
            raise PydanticCustomError(
                "planner_clarification_question", "clarification question must be one visible line"
            )
        return value


# Protocol-bound vocabularies of the structure check recorded on a ledger (T-LANG-MODEL-FIRST). They
# mirror ``language_fields.FieldStatus`` and ``SegmentShape`` as plain strings so this module needs
# no import of the checker; a test pins both sides to the same values.
#
# Parser limits, not deployment choices: a JSON-safe integer bound for a count, the number of input
# images one request can carry and the number of language tags a payload may name.
MAX_FIELD_COUNT_VALUE: Final = 1_000_000
MAX_FIELD_IMAGE_INDEX: Final = 64
MAX_PAYLOAD_LANGUAGES: Final = 8
# Protocol-bound shape of a language tag (BCP 47 subset: ``und`` or 2-3 letters plus subtags). The
# tag is data about the prompt, never a list of languages the code knows. Plain groups, not
# ``(?:``: the local grammar converter of the pinned llama.cpp does not read a non-capturing group.
LANGUAGE_TAG_PATTERN: Final = r"^(und|[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8}){0,3})$"
CountScope = Literal["main_subject", "whole_scene", "unresolved"]
CountBasisName = Literal["total", "added", "removed", "at_least", "at_most", "range", "ordinal"]
CountUnitName = Literal["single", "pair", "dozen", "set", "group", "other"]
FieldStatusName = Literal["ok", "absent", "unknown", "mixed", "refused"]
SegmentShapeName = Literal["affirmative", "removal_only", "unproven", "refused"]
# Protocol-bound: the polarity enum of the wire-v8 planner fields (see ``_OptionalQuote`` below).
PolarityName = Literal["affirmative", "negative", "mixed", "unknown"]
# Protocol-bound: the closed relation enum of the wire-v12 planner fields (G7b). The first seven
# values are the geometry vocabulary of ``observation_audit.PlacementRelation`` (a test keeps them
# equal); ``other`` is the model's statement that the relation is none of them, which a placement
# refuses. The model reads the relation in the prompt's own language; no word of any language
# maps to a value in source.
RelationTypeName = Literal["on", "in", "above", "below", "left of", "right of", "next to", "other"]
RelationAnchorRole = Literal["free_region", "physical", "uncertain"]
HOST_RELATION_TYPES: Final = frozenset({"on", "in"})
# Safety-bound: one record never lists more reasons per item than the checker has distinct checks.
MAX_FIELD_REASONS: Final = 16
_REASON_CODE: Final = r"^[a-z][a-z0-9_]{0,63}$"


class LanguageCountRecord(LedgerModel):
    """A checked count a planner item stated (T-LANG-MODEL-FIRST G2): the model's reading.

    ``digit_bound`` is retained historical metadata and grants no authority. The model supplies
    the integer; independent-reader policy comes from configuration. ``start``/``end`` bind the
    item to its exact source span. ``noun_quote`` is the model's source quote of the thing counted
    (wire-v11), retained for edit-side readers that do not hold the ledger. Missing noun evidence
    stays unverified; entity labels and the legacy digit flag cannot replace it.
    """

    noun_quote: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    scope: CountScope | None = Field(default=None, exclude_if=lambda value: value is None)
    basis: CountBasisName
    value: StrictInt = Field(ge=0, le=MAX_FIELD_COUNT_VALUE)
    value_high: StrictInt | None = Field(
        default=None, ge=0, le=MAX_FIELD_COUNT_VALUE, exclude_if=lambda value: value is None
    )
    unit: CountUnitName
    digit_bound: StrictBool
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=0)


class LanguageImageRecord(LedgerModel):
    """A checked image number a planner item stated (T-LANG-MODEL-FIRST G3): the model's reading.

    ``index`` is the 1-based position of an input image the item's text refers to; its quote was
    located in the prompt and its digits (when it has any) equal ``index``. ``start``/``end`` are
    the item's span in the original prompt, as for ``LanguageCountRecord``. The quote is not stored.
    """

    index: StrictInt = Field(ge=1, le=MAX_FIELD_IMAGE_INDEX)
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=0)


class LanguageRelationRecord(LedgerModel):
    """A checked relation a RELATION item stated (T-LANG-MODEL-FIRST G7b): the model's reading.

    ``relation`` is the closed enum value the model chose. ``anchor_start``/``anchor_end`` are the
    span in the original prompt of the ENTITY item the model named as the anchor (an index inside
    the item's ``depends_on``), so a later stage binds the anchor to the ledger entity that covers
    the same text, by position, as a count reading is bound. No text is stored.
    """

    relation: RelationTypeName
    anchor_start: StrictInt = Field(ge=0)
    anchor_end: StrictInt = Field(ge=0)
    anchor_role: SkipJsonSchema[RelationAnchorRole | None] = Field(
        default=None, exclude_if=lambda value: value is None
    )


class CheckedNegations(LedgerModel):
    """Checked half-open prompt positions and the planner's declaration of completeness."""

    complete: StrictBool
    count: StrictInt = Field(ge=0, le=MAX_LEDGER_TEXT)
    spans: tuple[tuple[StrictInt, StrictInt], ...] = Field(max_length=MAX_LEDGER_TEXT)


class LanguageItemRecord(LedgerModel):
    """The structure verdict of one planner item (index in reply order); no text, no quotes."""

    item: StrictInt = Field(ge=0, le=MAX_LEDGER_REQUIREMENTS)
    segment: StrictInt = Field(ge=0)
    status: FieldStatusName
    reasons: tuple[Annotated[str, Field(pattern=_REASON_CODE)], ...] = Field(
        default=(), max_length=MAX_FIELD_REASONS
    )
    # Omitted while None, so a ledger minted before the carrier keeps its bytes and carries no
    # reading (a word-bound count of such a ledger is unverifiable, never read from words).
    count: LanguageCountRecord | None = Field(default=None, exclude_if=lambda value: value is None)
    # Same rule for the image number: a record minted before this carrier keeps its bytes.
    image_index: LanguageImageRecord | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # The model-stated polarity and the item's span in the original prompt, so a keyword is
    # admitted by the item that covers it, not by its whole segment (T-LANG-MODEL-FIRST G5e).
    # Omitted while None: a record minted before this carrier keeps its bytes and grants no
    # per-item authority.
    polarity: PolarityName | None = Field(default=None, exclude_if=lambda value: value is None)
    # Checked half-open prompt coordinates, never the quote itself. Older records omit them.
    negation_span: tuple[StrictInt, StrictInt] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    negation_evidence: CheckedNegations | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    start: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    end: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    # The model's statement that the item's noun phrase holds no spelled number (G2d); the edit
    # path reads it through ``noun_without_numeral``. Omitted while None, so stored bytes stay.
    plain_noun_phrase: StrictBool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # The checked relation of a RELATION item (G7b); omitted while None, so stored bytes stay.
    relation: LanguageRelationRecord | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class LanguageShapeRecord(LedgerModel):
    segment: StrictInt = Field(ge=0)
    shape: SegmentShapeName


class LanguageFieldsRecord(LedgerModel):
    """What the structure check said about the reply the ledger was minted from.

    Carried only under ``requirement_planner.language_fields.mode: required`` and omitted while
    absent, so every ``off`` ledger keeps its bytes. ``max_quote_characters`` is the bound the check
    ran with, so a stored ledger says which profile value judged its quotes. The record grants
    nothing: authority also needs a listed identity and a second reader
    (``language_fields.segment_authority``).
    """

    max_quote_characters: StrictInt = Field(ge=1)
    language: tuple[Annotated[str, Field(pattern=LANGUAGE_TAG_PATTERN)], ...] | None = Field(
        default=None, max_length=MAX_PAYLOAD_LANGUAGES, exclude_if=lambda value: value is None
    )
    items: tuple[LanguageItemRecord, ...] = Field(max_length=MAX_LEDGER_REQUIREMENTS)
    shapes: tuple[LanguageShapeRecord, ...] = Field(max_length=MAX_LEDGER_REQUIREMENTS)


class CarrierRow(NamedTuple):
    """The typed structure of one ledger row that the negative-carrier rule reads."""

    id: str
    kind: RequirementKind
    start: int | None
    end: int | None
    depends_on: tuple[str, ...]
    requested_edit: bool
    negative_target: str | None = None


def _inside(row: CarrierRow, negative: CarrierRow) -> bool:
    # Half-open containment, never mere overlap: a row that straddles or abuts the span stays out.
    return (
        row.kind is not RequirementKind.NEGATIVE
        and row.start is not None
        and row.end is not None
        and negative.start is not None
        and negative.end is not None
        and negative.start <= row.start
        and row.end <= negative.end
    )


def negative_carrier_rows(
    rows: Iterable[CarrierRow], *, include_edit_targets: bool
) -> frozenset[str]:
    """Only an exclusive, contained entity exclusion can fold its dependent rows."""
    folded, _ = negative_scope_fold(rows, include_edit_targets=include_edit_targets)
    return folded


def negative_scope_fold(
    rows: Iterable[CarrierRow], *, include_edit_targets: bool
) -> tuple[frozenset[str], frozenset[str]]:
    """Return folded rows and ambiguous negative IDs.

    Each seed is one contained entity with one owner. Growth stays within that
    owner's span and requires all dependencies to be owned there. Context and
    predicate participants, and the dependencies of any retained positive, stay
    mandatory. A seed that would consume a required entity invalidates its scope.
    """
    items = tuple(rows)
    by_id = {row.id: row for row in items}
    entities = tuple(row for row in items if row.kind is RequirementKind.ENTITY)
    negatives = tuple(row for row in items if row.kind is RequirementKind.NEGATIVE)
    owners: dict[str, list[CarrierRow]] = {}
    by_span: dict[tuple[int | None, int | None], set[str]] = {}
    blocked = {
        dependency
        for negative in negatives
        for dependency in negative.depends_on
        if dependency != negative.negative_target
    }
    for negative in negatives:
        target_id = negative.negative_target
        if target_id is not None and target_id not in ("predicate", "text"):
            owners.setdefault(target_id, []).append(negative)
            by_span.setdefault((negative.start, negative.end), set()).add(target_id)
    seeds = {}
    conflicts: set[str] = set()
    for negative in negatives:
        if negative.negative_target in ("predicate", "text"):
            contained = {entity.id for entity in entities if _inside(entity, negative)}
            if not contained <= set(negative.depends_on) or (
                negative.negative_target == "text" and contained
            ):
                conflicts.add(negative.id)
    for target_id, declarations in owners.items():
        target = by_id.get(target_id)
        for negative in declarations:
            contained = {entity.id for entity in entities if _inside(entity, negative)}
            siblings = by_span[(negative.start, negative.end)]
            if (
                target is None
                or target.kind is not RequirementKind.ENTITY
                or target_id not in negative.depends_on
                or contained.intersection(negative.depends_on) != {target_id}
                or not contained <= siblings
                or any(
                    row.negative_target in ("predicate", "text")
                    and (row.start, row.end) == (negative.start, negative.end)
                    for row in negatives
                )
                or len(declarations) != 1
                or target_id in blocked
                or any(
                    row.kind is RequirementKind.COUNT
                    and (row.start, row.end) == (negative.start, negative.end)
                    for row in items
                )
            ):
                conflicts.add(negative.id)
            elif include_edit_targets or not negative.requested_edit:
                seeds[negative.id] = target_id
    # Do not admit a partial fold for a shared clause whose sibling scope is unresolved.
    conflicting_spans = {(by_id[item].start, by_id[item].end) for item in conflicts}
    for negative in negatives:
        if (negative.start, negative.end) in conflicting_spans:
            conflicts.add(negative.id)
            seeds.pop(negative.id, None)
    while True:
        folded: set[str] = set()
        for negative in negatives:
            seed = seeds.get(negative.id)
            if seed is None or seed in blocked:
                continue
            owned = {seed}
            grew = True
            while grew:
                grew = False
                for row in items:
                    if (
                        row.id not in owned
                        and row.id not in blocked
                        and row.kind is not RequirementKind.ENTITY
                        and _inside(row, negative)
                        and row.depends_on
                        and owned.issuperset(row.depends_on)
                    ):
                        owned.add(row.id)
                        grew = True
            folded |= owned
        ambiguous = {
            dependency
            for row in items
            if row.kind is not RequirementKind.NEGATIVE and row.id not in folded
            for dependency in row.depends_on
            if dependency in folded
        }
        if not ambiguous:
            return frozenset(folded), frozenset(conflicts)
        blocked |= ambiguous
        invalid = {
            (negative.start, negative.end)
            for negative in negatives
            if seeds.get(negative.id) in ambiguous
        }
        for negative in negatives:
            if (negative.start, negative.end) in invalid:
                conflicts.add(negative.id)
                seeds.pop(negative.id, None)


SourceSelectorExcerpt = Annotated[
    str, Field(min_length=1, max_length=MAX_SOURCE_SELECTOR_CHARACTERS, repr=False)
]


class BoundSourceSelector(LedgerModel):
    """Original-prompt grounding keyed by durable requirement identities."""

    segment: StrictInt = Field(ge=0)
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(gt=0)
    excerpt: SourceSelectorExcerpt
    edit_carrier: RegistryId
    source_target: RegistryId
    retained_anchors: tuple[RegistryId, ...] = Field(max_length=MAX_LEDGER_REQUIREMENTS)
    remove_count: StrictInt | None = Field(
        default=None, gt=0, le=MAX_FIELD_COUNT_VALUE, exclude_if=lambda value: value is None
    )


class BoundEditCount(LedgerModel):
    """A planner declaration, which carries no authority to execute a count."""

    requirement_id: RegistryId
    target_ids: tuple[RegistryId, ...]
    basis: Literal["added", "removed", "total", "ordinal"]
    value: StrictInt = Field(gt=0, le=MAX_FIELD_COUNT_VALUE)
    quantity_span: tuple[StrictInt, StrictInt]
    noun_span: tuple[StrictInt, StrictInt]

    def agrees_with(self, digest: str, verdict: PromptCountVerdict, prompt: str) -> bool:
        return (
            isinstance(prompt, str)
            and hashlib.sha256(prompt.encode("utf-8")).hexdigest() == digest
            and type(verdict.value) is int
            and verdict.prompt_sha256 == digest
            and verdict.target_ids == self.target_ids
            and verdict.basis == self.basis
            and verdict.unit == "single"
            and verdict.value == self.value
            and verdict.value_high is None
            and (
                verdict.quantity_span[1] <= verdict.noun_span[0]
                or verdict.noun_span[1] <= verdict.quantity_span[0]
            )
            and spans_coincide(self.quantity_span, verdict.quantity_span, text=prompt)
            and spans_coincide(self.noun_span, verdict.noun_span, text=prompt)
        )


class RequirementLedger(LedgerModel):
    """Canonical mandatory obligations whose IDs are application-owned and stable."""

    contract_version: Literal["3"]
    planner_payload_version: Literal["3", "4", "5", "6"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Recomputed replay marker makes a missing/downgraded lineage fail downstream,
    # including when every proposal item was deterministically typed by the parser.
    reviewed_proposal_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    stage: Literal["requirement_ledger"] = "requirement_ledger"
    ledger_id: RegistryId
    original_prompt_id: RegistryId
    original_prompt_sha256: Sha256Digest
    enhanced_prompt_id: RegistryId | None = None
    enhanced_prompt_sha256: Sha256Digest | None = None
    status: LedgerStatus
    coverage_verdict: CoverageVerdict
    model_coverage_complete: StrictBool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    upgraded_from_version: Literal["1", "2"] | None = None
    requirements: Annotated[
        tuple[LedgerRequirement, ...], Field(max_length=MAX_LEDGER_REQUIREMENTS)
    ]
    source_selectors: tuple[BoundSourceSelector, ...] = Field(
        default=(), max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: not value
    )
    bound_edit_counts: tuple[BoundEditCount, ...] = Field(
        default=(), max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: not value
    )
    source_selector_count: StrictInt = Field(
        default=0, ge=0, le=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value == 0
    )
    diagnostics: Annotated[
        tuple[LedgerDiagnostic, ...], Field(default=(), max_length=MAX_LEDGER_REQUIREMENTS)
    ]
    planner_attempts: Annotated[
        tuple[PlannerAttemptEvidence, ...], Field(default=(), max_length=MAX_PLANNER_ATTEMPTS)
    ]
    # R-260: the accepted payload's question, omitted while absent so every stored ledger
    # digest keeps its bytes. It never changes status, coverage or any requirement.
    clarification: PlannerClarification | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # T-E2d: how many planner items tagged as expected text (identity or flagged negative with
    # change kind ``text``) could not be bound to the prompt (translated, invented, wrong
    # segment, ambiguous). Omitted while zero so every stored ledger digest keeps its bytes. A
    # non-zero count means the text result of the job can never read "no text was asked".
    unbound_text_items: StrictInt = Field(default=0, ge=0, exclude_if=lambda value: value == 0)
    # T-LEDGER-FOLD: the planner items an edit job narrowed or dropped before auditing. Omitted
    # while empty (every generation ledger and every stored digest keeps its bytes); part of
    # ``sha256`` once present, so an audit stays bound to the exact folded ledger.
    folded_fragments: tuple[FoldedFragment, ...] = Field(
        default=(), max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: not value
    )
    # T-FOLD-RISKS (open point 1 of T-LEDGER-FOLD): ``edit-v1`` says this ledger was minted for an
    # Images Edit job, the only job whose planner-flagged negative may exempt the entity it takes
    # away. Omitted while None (every generation ledger and stored digest keeps its bytes). A
    # protocol-bound wire literal like ``CorrectionRequest.edit_job``, never a deployment choice.
    edit_job: Literal["edit-v1"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # T-LANG-MODEL-FIRST: the structure verdict of a ``language_fields: required`` reply, omitted
    # while None (every ``off`` ledger and stored digest keeps its bytes); part of ``sha256`` once
    # present, so a later stage reads the verdict the ledger was minted with.
    language_fields: LanguageFieldsRecord | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    def negative_carrier_ids(self, *, include_edit_targets: bool = True) -> frozenset[str]:
        """Rows folded into a typed negative instead of being judged as positive obligations.

        See ``negative_carrier_rows``. SOURCE audits pass ``include_edit_targets=False`` so
        they can still locate the target of an explicitly declared edit command.
        """

        return negative_carrier_rows(
            self._scope_carrier_rows(), include_edit_targets=include_edit_targets
        )

    def _scope_carrier_rows(self) -> tuple[CarrierRow, ...]:
        return _strip_covered_swap_sources(
            (ledger_carrier_row(item), item.change_kind) for item in self.requirements
        )

    @model_validator(mode="before")
    @classmethod
    def old_intent_evidence_requires_review(cls, value: Any) -> Any:
        if isinstance(value, dict) and value.get("coverage_verdict") == "trusted":
            requirements = value.get("requirements")
            fragments = value.get("folded_fragments", ())
            if (
                value.get("model_coverage_complete") is not True
                or not isinstance(requirements, (list, tuple))
                or not isinstance(fragments, (list, tuple))
                or any(
                    (
                        item.model_atomic is not True
                        if isinstance(item, LedgerRequirement)
                        else not isinstance(item, dict) or item.get("model_atomic") is not True
                    )
                    for item in requirements
                )
                or any(
                    not (
                        item.model_carriers
                        if isinstance(item, FoldedFragment)
                        else isinstance(item, dict) and item.get("model_carriers")
                    )
                    for item in fragments
                )
            ):
                return {**value, "coverage_verdict": CoverageVerdict.NEEDS_REVIEW}
        return value

    @model_validator(mode="before")
    @classmethod
    def upgrade_legacy_for_review(cls, value: Any) -> Any:
        # Version 2 ledgers were minted before the superset binding and atomic
        # coverage rules; the raw prompt is not stored, so the verdict cannot be
        # recomputed and a stored trusted verdict is never kept.
        if isinstance(value, dict) and value.get("contract_version") == "2":
            if value.get("upgraded_from_version") is not None:
                raise ValueError("a version 2 ledger cannot carry an upgrade marker")
            return {
                **value,
                "contract_version": "3",
                "coverage_verdict": CoverageVerdict.NEEDS_REVIEW,
                "upgraded_from_version": "2",
            }
        if isinstance(value, dict) and value.get("contract_version") == "1":
            v1_fields = set(cls.model_fields) - {
                "coverage_verdict",
                "model_coverage_complete",
                "upgraded_from_version",
                "planner_payload_version",
                "reviewed_proposal_sha256",
                "clarification",
                "unbound_text_items",
                "folded_fragments",
                "edit_job",
                "language_fields",
                "bound_edit_counts",
            }
            if set(value) - v1_fields:
                raise ValueError("v1 ledger contains fields outside the v1 schema")
            legacy_requirements = value.get("requirements")
            if isinstance(legacy_requirements, (list, tuple)) and any(
                isinstance(item, dict)
                and ("binding_evidence" in item or "change_kind" in item or "model_atomic" in item)
                for item in legacy_requirements
            ):
                raise ValueError("v1 ledger requirement contains fields outside the v1 schema")
            return {
                **value,
                "contract_version": "3",
                "coverage_verdict": CoverageVerdict.NEEDS_REVIEW,
                "upgraded_from_version": "1",
            }
        return value

    @model_validator(mode="after")
    def validate_complete_graph(self) -> Self:
        if (
            self.upgraded_from_version is not None
            and self.coverage_verdict is not CoverageVerdict.NEEDS_REVIEW
        ):
            raise ValueError("upgraded ledger coverage requires review")
        if (self.enhanced_prompt_id is None) != (self.enhanced_prompt_sha256 is None):
            raise ValueError("enhanced prompt identity and digest must be supplied together")
        if self.enhanced_prompt_id == self.original_prompt_id:
            raise ValueError("original and enhanced prompts require distinct provenance IDs")
        requirement_ids = [item.id for item in self.requirements]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("ledger requirement IDs must be unique")
        known = set(requirement_ids)
        graph: dict[str, tuple[str, ...]] = {}
        for item in self.requirements:
            if (
                item.source.prompt_id != self.original_prompt_id
                or item.source.prompt_sha256 != self.original_prompt_sha256
            ):
                raise ValueError("ledger requirements must come from the original prompt")
            if item.id in item.depends_on:
                raise ValueError("ledger requirements may not depend on themselves")
            if not set(item.depends_on).issubset(known):
                raise ValueError("ledger requirement dependency is unknown")
            graph[item.id] = item.depends_on
        _require_acyclic(graph)
        by_id = {item.id: item for item in self.requirements}
        if (
            self.bound_edit_counts
            and self.planner_payload_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        ):
            raise ValueError("bound edit counts require planner payload version 6")
        counted_ids: set[str] = set()
        for claim in self.bound_edit_counts:
            owner = by_id.get(claim.requirement_id)
            if owner is None or claim.requirement_id in counted_ids:
                raise ValueError("bound edit count owner is missing or duplicated")
            counted_ids.add(claim.requirement_id)
            count_targets = owner.depends_on or (
                (owner.id,) if owner.kind is RequirementKind.ENTITY else ()
            )
            if (
                not count_targets
                or claim.target_ids != tuple(sorted(count_targets))
                or any(by_id[target].kind is not RequirementKind.ENTITY for target in count_targets)
            ):
                raise ValueError("bound edit count targets differ from the owner")
            start, end = owner.source.start, owner.source.end
            if (
                start is None
                or end is None
                or any(
                    not start <= first < last <= end
                    for first, last in (claim.quantity_span, claim.noun_span)
                )
                or _selector_overlap(claim.quantity_span, claim.noun_span)
            ):
                raise ValueError("bound edit count evidence differs from the owner")
        for item in self.requirements:
            if item.negative_target is not None and (
                self.planner_payload_version not in TYPED_NEGATIVE_PAYLOAD_VERSIONS
                or item.source.start is None
                or item.source.end is None
                or any(
                    by_id[target].kind is not RequirementKind.ENTITY for target in item.depends_on
                )
            ):
                raise ValueError("typed negative scope requires exact entity bindings")
            if item.binding_evidence is None:
                continue
            if self.planner_payload_version not in ("3", "4", "5", "6"):
                raise ValueError("explicit binding evidence requires planner bindings")
            if item.kind not in _DEPENDENT_KINDS:
                raise ValueError("explicit binding evidence requires a dependent kind")
            targets = [by_id[target] for target in item.depends_on]
            if any(target.kind is not RequirementKind.ENTITY for target in targets):
                raise ValueError("explicit binding evidence requires entity targets")
            if (
                item.source.start is None
                or item.source.end is None
                or any(
                    target.source.start is None or target.source.end is None for target in targets
                )
            ):
                raise ValueError("explicit binding evidence requires exact source offsets")
        _, negative_conflicts = negative_scope_fold(
            self._scope_carrier_rows(), include_edit_targets=True
        )
        if (
            negative_conflicts
            or self.has_untyped_model_negative
            or any(
                item.negative_target == "text"
                and (
                    item.text != item.source.excerpt
                    or negative_display_span(item.source.excerpt, 0, len(item.source.excerpt))
                    is None
                )
                for item in self.requirements
            )
        ):
            object.__setattr__(self, "coverage_verdict", CoverageVerdict.NEEDS_REVIEW)
        if self.status is LedgerStatus.COMPLETE:
            if not self.requirements:
                raise ValueError("a complete ledger requires at least one requirement")
            if self.diagnostics:
                raise ValueError("a complete ledger cannot retain unresolved diagnostics")
        elif not self.diagnostics:
            raise ValueError("an incomplete ledger requires a review diagnostic")
        attempt_pairs = [
            (item.provider_id, item.attempt)
            for item in self.planner_attempts
            if item.attempt is not PlannerAttemptKind.FRESH
        ]
        if len(attempt_pairs) != len(set(attempt_pairs)):
            raise ValueError("planner attempts must be unique per provider and attempt kind")
        for position, attempt_item in enumerate(self.planner_attempts):
            if attempt_item.attempt is PlannerAttemptKind.FRESH and not any(
                earlier.attempt is PlannerAttemptKind.NORMAL
                and (earlier.provider_id, earlier.model_id)
                == (attempt_item.provider_id, attempt_item.model_id)
                for earlier in self.planner_attempts[:position]
            ):
                raise ValueError("a fresh planner attempt follows a normal attempt of its provider")
        self._validate_operation_retag(by_id)
        # T-FOLD-RISKS (fix round 1): a fold names the checker reply it relied on, and the attempt
        # evidence must hold that reply, so a digest cannot be typed in or left out.
        completed_checks = {
            item.order_check.response_sha256
            for item in self.planner_attempts
            if item.order_check is not None and item.order_check.outcome == "completed"
        }
        for fragment in self.folded_fragments:
            if fragment.model_carriers is not None and (
                len(fragment.model_carriers) != len(set(fragment.model_carriers))
                or not set(fragment.model_carriers) <= known
            ):
                raise ValueError("fold model carriers must name distinct retained requirements")
            if fragment.order_check_sha256 is not None:
                if fragment.order_check_sha256 not in completed_checks:
                    raise ValueError("a folded fragment names an order check no attempt completed")
            elif completed_checks and fragment.reason == "edit_verb_event":
                raise ValueError("an event dropped after a completed order check must name it")
        if len(self.source_selectors) != self.source_selector_count:
            raise ValueError("source selector evidence count disagrees")
        if self.source_selectors:
            _validate_stored_selectors(self, by_id)
        if (
            self.clarification is not None
            and self.clarification.interpretation == CLARIFICATION_CLEAR
        ):
            # Normalise explicit "clear" to absent so digests and gate match omission.
            object.__setattr__(self, "clarification", None)
        return self

    def _validate_operation_retag(self, rows: Mapping[str, LedgerRequirement]) -> None:
        stamped = tuple(
            (position, stamp)
            for position, attempt in enumerate(self.planner_attempts)
            if (stamp := attempt.operation_retag) is not None
        )
        if not stamped:
            return
        (position, proof) = stamped[0]
        if (
            len(stamped) != 1
            or position != len(self.planner_attempts) - 1
            or position == 0
            or self.edit_job is None
        ):
            raise ValueError("an edit ledger needs exactly one final operation repair proof")
        first, repair = self.planner_attempts[position - 1 : position + 1]
        if (
            first.response_sha256 != proof.previous_reply_sha256
            or (first.provider_id, first.model_id) != (repair.provider_id, repair.model_id)
            or not _first_operation_reply(self.planner_attempts[:position])
            or first.detail is None
            or repair.detail is None
            or len(first.detail.issues) != 1
            or first.detail.issues[0].code != _RETAG_FORM_ISSUE[proof.form]
            or first.detail.issues[0].item != proof.first_item
            or proof.first_item >= len(first.detail.items)
        ):
            raise ValueError("operation retag proof does not name the first refused operation")
        item = first.detail.items[proof.first_item]
        target = rows.get(proof.entity_id)
        if proof.form == "removal_negative":
            self._validate_removal_negative_retag(proof, item, target, first.detail, repair.detail)
            return
        if (
            item.kind is not RequirementKind.ENTITY
            or item.change_kind is not ChangeKind.OBJECT_REPLACE
            or target is None
            or target.kind is not RequirementKind.ENTITY
            or target.change_kind is not ChangeKind.ATTRIBUTE
            or (target.source.start, target.source.end) != (item.start, item.end)
            or sum(
                row.kind is RequirementKind.ENTITY
                and row.change_kind is ChangeKind.ATTRIBUTE
                and (row.start, row.end) == (item.start, item.end)
                for row in repair.detail.items
            )
            != 1
        ):
            raise ValueError("operation retag proof does not bind the repaired entity")

    @staticmethod
    def _validate_removal_negative_retag(
        proof: OperationRetagEvidence,
        item: PlannerDetailItem,
        target: LedgerRequirement | None,
        first: PlannerAttemptDetail,
        repair: PlannerAttemptDetail,
    ) -> None:
        """The removal negative, and only it, moved from object_remove to its entity's kind."""

        pointer = item.negative_target
        entity = (
            first.items[pointer]
            if isinstance(pointer, int) and pointer < len(first.items)
            else None
        )
        span = None if entity is None else (entity.start, entity.end)
        if (
            item.kind is not RequirementKind.NEGATIVE
            or not item.requested_edit
            or item.change_kind is not ChangeKind.OBJECT_REMOVE
            or entity is None
            or entity.kind is not RequirementKind.ENTITY
            or entity.change_kind is not ChangeKind.OBJECT_REPLACE
            or target is None
            or target.kind is not RequirementKind.ENTITY
            or target.change_kind is not ChangeKind.OBJECT_REPLACE
            or (target.source.start, target.source.end) != span
            or sum(
                row.kind is RequirementKind.NEGATIVE
                and row.requested_edit
                and row.change_kind is ChangeKind.OBJECT_REPLACE
                and (row.start, row.end) == (item.start, item.end)
                and isinstance(row.negative_target, int)
                and row.negative_target < len(repair.items)
                and (repair.items[row.negative_target].start, repair.items[row.negative_target].end)
                == span
                for row in repair.items
            )
            != 1
        ):
            raise ValueError("operation retag proof does not bind the repaired removal negative")

    @property
    def operation_retag(self) -> OperationRetagEvidence | None:
        return next(
            (
                attempt.operation_retag
                for attempt in self.planner_attempts
                if attempt.operation_retag is not None
            ),
            None,
        )

    @property
    def has_untyped_model_negative(self) -> bool:
        return any(
            item.kind is RequirementKind.NEGATIVE
            and item.source.extraction_method is not ExtractionMethod.STRUCTURED
            and item.negative_target is None
            for item in self.requirements
        )

    @property
    def sha256(self) -> str:
        """Return a deterministic digest used to bind later observations."""

        payload = self.model_dump(mode="json", exclude={"planner_attempts"})
        if (retag := self.operation_retag) is not None:
            payload["operation_retag"] = retag.model_dump(mode="json")
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


def ledger_carrier_row(item: LedgerRequirement) -> CarrierRow:
    return CarrierRow(
        item.id,
        item.kind,
        item.source.start,
        item.source.end,
        item.depends_on,
        item.requested_edit,
        item.negative_target,
    )


def _strip_covered_swap_sources(
    rows: Iterable[tuple[CarrierRow, ChangeKind | None]],
) -> tuple[CarrierRow, ...]:
    """Hide a covered replace source on its swap connector before negative-scope folding.

    A swap connector binds its replaced source entity together with at least one distinct
    added destination entity. Leaving the covered source in ``depends_on`` causes
    ``negative_scope_fold`` to misread that connective link as positive reuse of the
    removed source, while non-swap relations keep every dependency visible.
    """

    items = tuple(rows)
    replace_sources = {
        row.id
        for row, change_kind in items
        if row.kind is RequirementKind.ENTITY and change_kind is ChangeKind.OBJECT_REPLACE
    }
    add_destinations = {
        row.id
        for row, change_kind in items
        if row.kind is RequirementKind.ENTITY and change_kind is ChangeKind.OBJECT_ADD
    }
    covered_sources = {
        row.negative_target
        for row, _ in items
        if row.kind is RequirementKind.NEGATIVE
        and row.requested_edit
        and row.negative_target in replace_sources
    }
    if not (covered_sources and add_destinations):
        return tuple(row for row, _ in items)
    projected: list[CarrierRow] = []
    for row, change_kind in items:
        if (
            row.kind in {RequirementKind.RELATION, RequirementKind.EVENT}
            and change_kind is ChangeKind.OBJECT_REPLACE
        ):
            deps = set(row.depends_on)
            destinations = deps & add_destinations
            strippable = {target for target in deps & covered_sources if destinations - {target}}
            if strippable:
                row = row._replace(
                    depends_on=tuple(dep for dep in row.depends_on if dep not in strippable)
                )
        projected.append(row)
    return tuple(projected)


def negative_requirement_label(
    text: str,
    target: str | None,
    participants: Iterable[str],
    texts: Mapping[str, str],
    *,
    compare_source: bool = False,
) -> str:
    """Name the bound scope and the separately required context in verifier data."""
    context = ", ".join(
        f"{identifier} ({texts[identifier]})" for identifier in participants if identifier != target
    )
    if target == "predicate":
        if compare_source:
            return f"{text} [Bound constraint. Required visible participants: {context}]"
        return f"{text} [Forbidden predicate. Required visible participants: {context}]"
    if target == "text":
        span = negative_display_span(text, 0, len(text))
        if span is None:
            return f"{text} [Negative display string unbound]"
        scope = f"Forbidden display string: {text[span[0] : span[1]]}"
    elif target is not None:
        scope = f"Excluded entity: {target} ({texts[target]})"
    else:
        return f"{text} [Negative scope untyped]"
    suffix = f". Required visible context: {context}" if context else ""
    return f"{text} [{scope}{suffix}]"


def negative_requirement_plain_label(
    text: str,
    target: str | None,
    participants: Iterable[str],
    texts: Mapping[str, str],
    *,
    observe_source: bool = False,
) -> str:
    """The same bound absence for a reader that never sees requirement ids (b1fix A3).

    The local correction planner reads rows by their ``rN`` key; an opaque requirement id and a
    bracketed scaffold in the label only cost it the reading (Batch 1: every row read "not
    applicable"). The ids stay in the structured row fields; the label names texts only.
    """

    context = "; ".join(texts[item] for item in participants if item != target)
    keep = f"; keep visible: {context}" if context else ""
    if target == "predicate":
        if observe_source:
            return f"{text} (bound constraint{keep})"
        return f"{text} (forbidden state or action{keep})"
    if target == "text":
        span = negative_display_span(text, 0, len(text))
        if span is None:
            return f"{text} (forbidden display string unbound)"
        return f"{text} (forbidden display string: {text[span[0] : span[1]]}{keep})"
    if target is not None:
        return f"{text} (excluded: {texts[target]}{keep})"
    return f"{text} (negative scope untyped)"


PLANNER_PAYLOAD_CONTRACT_VERSION: Literal["5"] = "5"
CONTEXTUAL_PLANNER_PAYLOAD_VERSION: Literal["6"] = "6"
SELECTOR_PAYLOAD_VERSIONS: Final = frozenset({"5", "6"})
TYPED_NEGATIVE_PAYLOAD_VERSIONS: Final = frozenset({"4", *SELECTOR_PAYLOAD_VERSIONS})
PlannerRole = Literal[
    "final", "retained", "preservation", "negative", "command", "counted_removal", "swap"
]
_V6_REPAIR_BASELINE = object()


def planner_payload_version(wire_revision: PlannerWireRevision) -> Literal["5", "6"]:
    return (
        CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        if wire_revision == "v16"
        else PLANNER_PAYLOAD_CONTRACT_VERSION
    )


# Protocol-bound closed vocabularies of the wire-v8 language fields (T-LANG-MODEL-FIRST). They are
# the enums the grammar offers the model; the profile chooses whether the fields are asked for
# (``requirement_planner.language_fields.mode``), never which values exist.
_OptionalQuote = Annotated[
    str | None,
    Field(
        default=None,
        min_length=1,
        max_length=MAX_LEDGER_TEXT,
        repr=False,
        exclude_if=lambda value: value is None,
    ),
]
_OptionalCountValue = Annotated[
    StrictInt | None,
    Field(default=None, ge=0, le=MAX_FIELD_COUNT_VALUE, exclude_if=lambda value: value is None),
]
_OptionalImageIndex = Annotated[
    StrictInt | None,
    Field(default=None, ge=1, le=MAX_FIELD_IMAGE_INDEX, exclude_if=lambda value: value is None),
]


# Protocol-bound: the two kinds the wire flag ``requested_edit`` may sit on (decision 561).
_FLAGGABLE_KINDS: Final = frozenset({RequirementKind.NEGATIVE, RequirementKind.EVENT})
_NON_FLAGGABLE_KIND_VALUES: Final = frozenset(
    kind.value for kind in RequirementKind if kind not in _FLAGGABLE_KINDS
)


class PlannerSourceContext(LedgerModel):
    left_context: str | None = Field(
        default=None, max_length=MAX_LEDGER_TEXT, repr=False, exclude_if=lambda value: value is None
    )
    right_context: str | None = Field(
        default=None, max_length=MAX_LEDGER_TEXT, repr=False, exclude_if=lambda value: value is None
    )

    @property
    def source_context(self) -> tuple[str, str] | None:
        if self.left_context is None or self.right_context is None:
            return None
        return self.left_context, self.right_context


# Protocol-bound names in the flat generation planner reply.
NEGATION_INVENTORY_FIELDS: Final = ("negation_complete", "negation_count", "negation_quotes")


class NegationEvidence(LedgerModel):
    """Generation inventory. Each non-overlapping quote costs at least one text unit."""

    complete: StrictBool
    count: StrictInt = Field(ge=0, le=MAX_LEDGER_TEXT)
    quotes: tuple[
        Annotated[str, Field(strict=True, min_length=1, max_length=MAX_LEDGER_TEXT)], ...
    ] = Field(max_length=MAX_LEDGER_TEXT, repr=False)

    @model_validator(mode="after")
    def check_count(self) -> Self:
        if self.count != len(self.quotes):
            raise ValueError("negation inventory count differs from quote list")
        return self


class PlannerRequirementItem(PlannerSourceContext):
    """One model-proposed obligation bound to an application-owned segment index."""

    segment: StrictInt = Field(ge=0)
    atomic: StrictBool | None = Field(default=None, exclude_if=lambda value: value is None)
    kind: RequirementKind
    excerpt: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT, repr=False)]
    role: PlannerRole | None = Field(default=None, exclude_if=lambda value: value is None)
    # Protocol-bound zero-based references into this reply's requirements array.
    # Missing means unverified; [] explicitly declares no entity participant.
    depends_on: tuple[StrictInt, ...] | None = Field(
        default=None, max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value is None
    )
    negative_target: NegativeTarget | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # V13: only a flagged command event may name retained obligations covering its intent.
    covered_by: tuple[StrictInt, ...] | None = Field(
        default=None, max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value is None
    )
    # R-259: a closed enum chosen by the planner for this excerpt; the grammar requires it, the
    # model leaves it optional so an old reply parses as untagged (and authorises nothing).
    change_kind: ChangeKind | None = Field(default=None, exclude_if=lambda value: value is None)
    # F-REMOVAL (wire-v7): true on a negative item that instructs an edit; strict boolean.
    # Decision 561 (V22): also true on an event item that IS the edit operation the user orders
    # (the command, not an action the image must show); on an event only the edit-fragment fold
    # reads it (``BoundRequirement.edit_command``), and only on an edit job.
    requested_edit: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    # T-LANG-MODEL-FIRST (wire-v8, prompt V23): the model's reading of this item, all optional so
    # a v7 reply parses as untagged and authorises nothing from these fields. Omitted from dumps
    # while absent. Shape only here; ``language_fields.evaluate_fields`` is the structural check
    # (exact NFC quote binding, structured fields and model polarity consistency).
    polarity: PolarityName | None = Field(default=None, exclude_if=lambda value: value is None)
    negation_quote: _OptionalQuote = None
    # Only the generation extension projects this object. Preserve the legacy provider schema.
    negation_evidence: SkipJsonSchema[NegationEvidence | None] = Field(
        default=None, exclude_if=lambda value: value is None
    )
    count_basis: CountBasisName | None = Field(default=None, exclude_if=lambda value: value is None)
    count_value: _OptionalCountValue = None
    count_value_high: _OptionalCountValue = None
    count_unit: CountUnitName | None = Field(default=None, exclude_if=lambda value: value is None)
    count_quote: _OptionalQuote = None
    # Wire-v11 (prompt V25): the thing the number counts, copied from this item's own excerpt.
    count_noun_quote: _OptionalQuote = None
    count_scope: CountScope | Literal["inapplicable"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    image_index: _OptionalImageIndex = None
    image_index_quote: _OptionalQuote = None
    plain_noun_phrase: StrictBool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Wire-v12 (prompt V26, G7b): on a RELATION item, the relation the model reads in the item's own
    # words (closed enum) and the ENTITY item that is its anchor, by reply position; the anchor
    # must also be listed in ``depends_on``. Shape only here; ``language_fields.evaluate_fields``
    # checks the position (in ``depends_on``, an entity, located).
    relation_type: RelationTypeName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    relation_anchor: StrictInt | None = Field(
        default=None, ge=0, lt=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value is None
    )
    relation_anchor_role: SkipJsonSchema[RelationAnchorRole | None] = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("excerpt")
    @classmethod
    def excerpt_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise PydanticCustomError("planner_excerpt_blank", "planner excerpt must not be blank")
        return value

    @model_validator(mode="after")
    def only_a_negative_or_event_item_is_flagged(self) -> Self:
        if self.requested_edit and self.kind not in _FLAGGABLE_KINDS:
            raise PydanticCustomError(
                "planner_item_flag",
                "only a negative or an event item may be flagged requested_edit",
            )
        return self


class PlannerNonVisualItem(PlannerSourceContext):
    """Words the model explicitly declares to carry no visual obligation."""

    segment: StrictInt = Field(ge=0)
    excerpt: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT, repr=False)]


_SelectorIndex = Annotated[StrictInt, Field(ge=0, lt=MAX_LEDGER_REQUIREMENTS)]


class PlannerSourceSelector(PlannerNonVisualItem):
    """A source-only quote with explicit indices into the reply's requirements."""

    excerpt: SourceSelectorExcerpt
    edit_carrier: _SelectorIndex
    source_target: _SelectorIndex
    retained_anchors: tuple[_SelectorIndex, ...] = Field(max_length=MAX_LEDGER_REQUIREMENTS)


def is_participantless_predicate_negative(row: PlannerRequirementItem) -> bool:
    """Whether ``row`` is an unflagged predicate negative with explicit empty ``depends_on``."""
    return (
        row.kind is RequirementKind.NEGATIVE
        and row.negative_target == "predicate"
        and not row.requested_edit
        and row.change_kind is not ChangeKind.TEXT
        and row.depends_on == ()
    )


def _is_tolerated_negative_baseline_failure(
    requirements: Sequence[PlannerRequirementItem], failure: tuple[str, int | None, int | None]
) -> bool:
    code, index, _ = failure
    if index is None:
        return False
    row = requirements[index]
    if code == "planner_negative_target_missing":
        return (
            "negative_target" not in row.model_fields_set and row.kind is RequirementKind.NEGATIVE
        )
    if code == "planner_negative_target_participants":
        return is_participantless_predicate_negative(row)
    return False


def without_participantless_predicate_negatives(
    payload: RequirementPlannerPayload,
) -> RequirementPlannerPayload:
    """Move unflagged empty-predicate negatives to ``non_visual`` for baseline analysis."""
    if not any(is_participantless_predicate_negative(row) for row in payload.requirements):
        return payload
    kept_indices = [
        index
        for index, row in enumerate(payload.requirements)
        if not is_participantless_predicate_negative(row)
    ]
    index_map = {old: new for new, old in enumerate(kept_indices)}
    kept_rows: list[PlannerRequirementItem] = []
    for old in kept_indices:
        row = payload.requirements[old]
        updates: dict[str, object] = {}
        for field, indexes in (("depends_on", row.depends_on), ("covered_by", row.covered_by)):
            if indexes is not None:
                updates[field] = tuple(index_map.get(item, -1) for item in indexes)
        if isinstance(row.negative_target, int):
            updates["negative_target"] = index_map.get(row.negative_target, -1)
        if isinstance(row.relation_anchor, int):
            updates["relation_anchor"] = index_map.get(row.relation_anchor, -1)
        kept_rows.append(row.model_copy(update=updates) if updates else row)
    extra_non_visual = tuple(
        PlannerNonVisualItem(
            segment=row.segment,
            excerpt=row.excerpt,
            left_context=row.left_context,
            right_context=row.right_context,
        )
        for row in payload.requirements
        if is_participantless_predicate_negative(row)
    )
    selectors = payload.source_selectors
    if selectors is not None:
        selectors = tuple(
            sel.model_copy(
                update={
                    "edit_carrier": index_map.get(sel.edit_carrier, -1),
                    "source_target": index_map.get(sel.source_target, -1),
                    "retained_anchors": tuple(
                        index_map.get(anchor, -1) for anchor in sel.retained_anchors
                    ),
                }
            )
            for sel in selectors
        )
    return payload.model_copy(
        update={
            "requirements": tuple(kept_rows),
            "non_visual": (*payload.non_visual, *extra_non_visual),
            "source_selectors": selectors,
        }
    )


class RequirementPlannerPayload(LedgerModel):
    """Strict planner reply shared by local and external planner providers.

    The application owns offsets and durable IDs. V3 carries explicit bindings and
    semantic declarations. V4 disambiguates negative scope. V2 and V3 remain readable.
    """

    coverage_complete: StrictBool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    contract_version: Literal["2", "3", "4", "5", "6"] = "2"
    stage: Literal["requirement_planning"] = "requirement_planning"
    requirements: Annotated[
        tuple[PlannerRequirementItem, ...], Field(max_length=MAX_LEDGER_REQUIREMENTS)
    ]
    source_selectors: tuple[PlannerSourceSelector, ...] | None = Field(
        default=None, max_length=MAX_LEDGER_REQUIREMENTS, exclude_if=lambda value: value is None
    )
    non_visual: Annotated[
        tuple[PlannerNonVisualItem, ...], Field(default=(), max_length=MAX_LEDGER_REQUIREMENTS)
    ]
    # R-260 (wire v7): optional and omitted while absent; a v2 reply cannot carry it.
    clarification: PlannerClarification | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Wire-v8: the language tags of the prompt as the model reads them (``und`` allowed), shape
    # only. Data about the prompt for the restorer trigger, never a decision about the request.
    language: (
        Annotated[
            tuple[Annotated[str, Field(pattern=LANGUAGE_TAG_PATTERN)], ...],
            Field(min_length=1, max_length=MAX_PAYLOAD_LANGUAGES),
        ]
        | None
    ) = Field(default=None, exclude_if=lambda value: value is None)

    def _absent_wire_fields(self) -> list[InitErrorDetails]:
        """Required wire fields of a v5/v6 reply that the reply left out, each at its own location.

        An absent field is a field fault (``field_missing``: repairable, and the repair feedback
        names it), never a version mismatch: the contract version is already right when this runs.
        """

        present = self.model_fields_set
        found: list[InitErrorDetails] = []

        def add(error_type: str, *location: str | int, ctx: dict[str, Any] | None = None) -> None:
            detail: InitErrorDetails = {"type": error_type, "loc": location, "input": None}
            if ctx is not None:
                detail["ctx"] = ctx
            found.append(detail)

        if self.contract_version in SELECTOR_PAYLOAD_VERSIONS:
            if "source_selectors" not in present:
                add("missing", "source_selectors")
            elif self.source_selectors is None:
                add("tuple_type", "source_selectors")
        if self.contract_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
            return found
        for name in ("stage", "non_visual", "coverage_complete"):
            if name not in present:
                add("missing", name)
        if "coverage_complete" in present and self.coverage_complete is None:
            add("bool_type", "coverage_complete")
        if not self.requirements:
            add(
                "too_short",
                "requirements",
                ctx={"field_type": "Tuple", "min_length": 1, "actual_length": 0},
            )
        for group, rows in (
            ("requirements", self.requirements),
            ("non_visual", self.non_visual),
            ("source_selectors", self.source_selectors or ()),
        ):
            for index, row in enumerate(rows):
                for side in ("left_context", "right_context"):
                    if getattr(row, side) is None:
                        add("missing", group, index, side)
        for index, item in enumerate(self.requirements):
            for name in ("atomic", "change_kind"):
                if getattr(item, name) is None:
                    add("missing", "requirements", index, name)
        return found

    @model_validator(mode="after")
    def validate_bindings(self, info: ValidationInfo) -> Self:
        absent = self._absent_wire_fields()
        if absent:
            raise ValidationError.from_exception_data(type(self).__name__, absent)
        if (self.contract_version in SELECTOR_PAYLOAD_VERSIONS) != (
            "source_selectors" in self.model_fields_set
        ) or ("source_selectors" in self.model_fields_set and self.source_selectors is None):
            raise PydanticCustomError(
                "planner_binding_version", "payload v5 and v6 require a source_selectors array"
            )
        self._validate_contextual_roles(
            tolerate_row_role_conflicts=info.context is _V6_REPAIR_BASELINE
        )
        if self.contract_version == "2" and (
            "coverage_complete" in self.model_fields_set
            or any("atomic" in item.model_fields_set for item in self.requirements)
        ):
            raise PydanticCustomError(
                "planner_binding_version", "semantic declarations require payload v3"
            )
        if self.contract_version == "2" and self.clarification is not None:
            raise PydanticCustomError(
                "planner_binding_version", "clarification requires payload v3"
            )
        if self.contract_version == "2" and any(
            {"depends_on", "covered_by"}.intersection(item.model_fields_set)
            for item in self.requirements
        ):
            raise PydanticCustomError("planner_binding_version", "bindings require payload v3")
        failures = planner_binding_failures(
            self.requirements,
            typed_negatives=self.contract_version in TYPED_NEGATIVE_PAYLOAD_VERSIONS,
        )
        if info.context is _V6_REPAIR_BASELINE:
            failures = tuple(
                failure
                for failure in failures
                if not _is_tolerated_negative_baseline_failure(self.requirements, failure)
            )
        if failures:
            # The first failure in rule order is the one error (and fixed code) of the refusal.
            error_type, message = planner_binding_error(failures[0][0])
            raise PydanticCustomError(error_type, message)
        if (
            self.clarification is not None
            and self.clarification.interpretation == CLARIFICATION_CLEAR
        ):
            # Normalise explicit "clear" to absent so repair digests and ledgers match omission.
            object.__setattr__(self, "clarification", None)
        return self

    def _validate_contextual_roles(self, *, tolerate_row_role_conflicts: bool = False) -> None:
        """Check the v6 role of every row against its kind and change kind.

        ``tolerate_row_role_conflicts`` is set only while reading a refused reply as a repair
        baseline: a role conflict on a row that is neither a negative nor a flagged edit command
        leaves the negative declarations readable, and the repair exists to fix exactly that
        row. The repaired reply is always decoded strictly (``decode_planner_reply``).
        """
        rows = (*self.requirements, *self.non_visual, *(self.source_selectors or ()))
        if self.contract_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
            if any(
                {"left_context", "right_context", "role"} & row.model_fields_set for row in rows
            ):
                raise PydanticCustomError(
                    "planner_binding_version", "context and role fields require payload v6"
                )
            return
        # Presence of every explicit v6 wire field was checked by ``_absent_wire_fields``.
        for position in contextual_role_conflicts(self.requirements):
            if not (
                tolerate_row_role_conflicts
                and _role_conflict_is_repairable(self.requirements[position])
            ):
                raise PydanticCustomError("planner_binding_kind", "v6 role conflicts with row")
        if selector_carrier_conflicts(
            self.requirements, [item.edit_carrier for item in self.source_selectors or ()]
        ):
            raise PydanticCustomError("planner_binding_kind", "v6 selector carrier role invalid")


def normalize_negation_inventory_reply(raw: object, *, require_flat: bool = False) -> object:
    """Translate wire fields before strict validation or read-only repair baseline extraction."""
    if not isinstance(raw, dict):
        return raw
    requirements = raw.get("requirements")
    if not isinstance(requirements, list) or len(requirements) > MAX_LEDGER_REQUIREMENTS:
        return raw
    rows: list[object] = []
    for index, row in enumerate(requirements):
        if isinstance(row, dict) and "negation_evidence" in row and require_flat:
            raise ValidationError.from_exception_data(
                RequirementPlannerPayload.__name__,
                [
                    {
                        "type": "extra_forbidden",
                        "loc": ("requirements", index, "negation_evidence"),
                        "input": None,
                    }
                ],
            )
        if (
            isinstance(row, dict)
            and "negation_evidence" not in row
            and row.keys() & NEGATION_INVENTORY_FIELDS
        ):
            row = dict(row)
            row["negation_evidence"] = {
                name: row.pop(field)
                for field, name in zip(
                    NEGATION_INVENTORY_FIELDS, ("complete", "count", "quotes"), strict=True
                )
                if field in row
            }
        rows.append(row)
    return {**raw, "requirements": rows}


def check_negation_wire(payload: RequirementPlannerPayload, *, inventories: bool) -> None:
    """Bind each active row to the requested wire, including merged and repaired replies."""
    for index, row in enumerate(payload.requirements):
        present = row.model_fields_set
        if inventories:
            if (
                row.negation_evidence is not None
                and "negation_quote" not in present
                and row.polarity is not None
            ):
                continue
            code: Literal["missing", "extra_forbidden"] = "missing"
        elif "negation_evidence" in present:
            code = "extra_forbidden"
        else:
            continue
        raise ValidationError.from_exception_data(
            RequirementPlannerPayload.__name__,
            [{"type": code, "loc": ("requirements", index, "negation_evidence"), "input": None}],
        )


def decode_planner_reply(
    raw: object,
    wire_revision: PlannerWireRevision,
    *,
    inventories: bool = False,
    anchor_roles: bool = False,
) -> RequirementPlannerPayload:
    """Decode an active reply under the revision in the request, including repairs.

    Both active revisions need payload v5 or later, so a reply without ``contract_version`` is an
    absent required key (``field_missing``, repairable), not a version mismatch: the model default
    would otherwise fill in "2" and hide the absence behind a final ``binding_version``.
    """
    expected = planner_payload_version(wire_revision)
    if inventories:
        raw = normalize_negation_inventory_reply(raw, require_flat=True)
    if isinstance(raw, dict) and "contract_version" not in raw:
        absent: list[InitErrorDetails] = [
            {"type": "missing", "loc": ("contract_version",), "input": None}
        ]
        try:
            # The requested version stands in so every other fault keeps its own label.
            RequirementPlannerPayload.model_validate({**raw, "contract_version": expected})
        except ValidationError as error:
            lines = error.errors(include_input=False)
            if any(line["type"] != "missing" for line in lines):
                raise
            absent.extend({"type": "missing", "loc": line["loc"], "input": None} for line in lines)
        raise ValidationError.from_exception_data(RequirementPlannerPayload.__name__, absent)
    payload = RequirementPlannerPayload.model_validate(raw)
    check_negation_wire(payload, inventories=inventories)
    check_anchor_role_wire(payload, anchor_roles=anchor_roles)
    if payload.contract_version != expected:
        raise ValidationError.from_exception_data(
            RequirementPlannerPayload.__name__,
            [
                {
                    "type": PydanticCustomError(
                        "planner_binding_version", "planner reply revision mismatch"
                    ),
                    "loc": ("contract_version",),
                    "input": payload.contract_version,
                }
            ],
        )
    return payload


def check_anchor_role_wire(payload: RequirementPlannerPayload, *, anchor_roles: bool) -> None:
    """Enforce the role's conditional wire presence after decoding participant indices."""
    faults: list[InitErrorDetails] = []
    rows = payload.requirements
    for index, row in enumerate(rows):
        present = "relation_anchor_role" in row.model_fields_set
        eligible = anchor_roles and planner_add_anchor_index(row, rows) is not None
        if eligible and row.relation_anchor_role is None:
            code: Literal["missing", "extra_forbidden"] = "missing"
        elif not eligible and present:
            code = "extra_forbidden"
        else:
            continue
        faults.append(
            {"type": code, "loc": ("requirements", index, "relation_anchor_role"), "input": None}
        )
    if faults:
        raise ValidationError.from_exception_data(RequirementPlannerPayload.__name__, faults)


def decode_contextual_repair_baseline(raw: object) -> RequirementPlannerPayload | None:
    """Read a v6 baseline, allowing decision 795's absent negative type and a repairable role."""
    if (
        not isinstance(raw, dict)
        or raw.get("contract_version") != CONTEXTUAL_PLANNER_PAYLOAD_VERSION
    ):
        return None
    try:
        return RequirementPlannerPayload.model_validate(raw, context=_V6_REPAIR_BASELINE)
    except ValidationError as error:
        if not any(
            item.get("type") == "planner_item_flag" for item in error.errors(include_input=False)
        ):
            return None
        rows = raw.get("requirements")
        if not isinstance(rows, list):
            return None
        cleaned = [
            {k: v for k, v in row.items() if k != "requested_edit"}
            if isinstance(row, dict)
            and row.get("requested_edit") is True
            and isinstance(row.get("kind"), str)
            and row["kind"] in _NON_FLAGGABLE_KIND_VALUES
            else row
            for row in rows
        ]
        try:
            return RequirementPlannerPayload.model_validate(
                {**raw, "requirements": cleaned},
                context=_V6_REPAIR_BASELINE,
            )
        except ValidationError:
            return None


RoleNeed = Literal["covered_by", "count_basis_removed"]


@dataclass(frozen=True, slots=True)
class ContextualRoleConflict:
    """One v6 row whose role its kind and change kind do not allow (validator facts only).

    Every field is a closed value of the wire model (list position, enum member, role literal,
    flag), never prompt or reply text, so a feedback line built from it echoes nothing free-form.
    """

    position: int
    kind: RequirementKind
    change_kind: ChangeKind | None
    requested_edit: bool
    role: PlannerRole | None
    allowed: tuple[PlannerRole, ...]
    # The field the one allowed role also needs (an unmet or merely stated precondition).
    need: RoleNeed | None
    need_unmet: bool


@dataclass(frozen=True, slots=True)
class SelectorCarrierConflict:
    """One v6 source selector whose ``edit_carrier`` row is absent or has a role it cannot use."""

    selector: int
    carrier: int
    carrier_role: PlannerRole | None
    in_range: bool


def selector_carrier_roles() -> tuple[PlannerRole, ...]:
    """Protocol-bound: the roles a source selector's ``edit_carrier`` row may carry."""
    return ("negative", "counted_removal")


def role_rule(
    kind: RequirementKind, change_kind: ChangeKind | None, requested_edit: bool
) -> tuple[tuple[PlannerRole, ...], RoleNeed | None]:
    """The roles a v6 row of this kind, change kind and edit flag may carry, and the need."""
    if kind is RequirementKind.NEGATIVE:
        return (("negative",) if requested_edit else ("negative", "preservation")), None
    if kind is RequirementKind.EVENT and requested_edit:
        return ("command",), "covered_by"
    if kind is RequirementKind.COUNT and change_kind is ChangeKind.OBJECT_REMOVE:
        return ("counted_removal",), "count_basis_removed"
    if kind in {RequirementKind.EVENT, RequirementKind.RELATION} and (
        change_kind is ChangeKind.OBJECT_REPLACE
    ):
        return ("swap",), None
    if kind is RequirementKind.ENTITY and change_kind not in {
        ChangeKind.OBJECT_ADD,
        ChangeKind.OBJECT_REMOVE,
        ChangeKind.OBJECT_REPLACE,
    }:
        return ("final", "retained"), None
    return ("final",), None


def contextual_role_rule(
    row: PlannerRequirementItem,
) -> tuple[tuple[PlannerRole, ...], RoleNeed | None]:
    """The roles a v6 row may carry, and the field the sole allowed role also needs.

    The one rule of the role/kind/change-kind contract: the validator, the repair baseline, the
    refusal feedback and the wire schema's per-branch role enum (``contextual_role_branches``)
    all read it, so what is refused is exactly what is explained and what the schema offers.
    """
    return role_rule(row.kind, row.change_kind, row.requested_edit)


_RoleSignature = tuple[tuple[tuple[PlannerRole, ...], tuple[ChangeKind, ...]], ...]


@dataclass(frozen=True, slots=True)
class RoleBranch:
    """One cell of the kind x change-kind space whose rows share the same allowed roles."""

    kinds: tuple[RequirementKind, ...]
    change_kinds: tuple[ChangeKind, ...]
    roles: tuple[PlannerRole, ...]


def contextual_role_branches(*, dependent: bool) -> tuple[RoleBranch, ...]:
    """Partition the kinds of one wire branch family by the roles ``role_rule`` allows.

    Derived from ``role_rule`` alone (no second table to drift): for every kind and change kind
    the roles are the union over the edit flag values that kind can carry on the wire (the flag is
    on the dependent family only), in ``PlannerRole`` order. Change kinds that allow the same roles
    form one cell per kind, and kinds with identical cells share them. A reply row whose role is
    not in its cell's roles is one the validator refuses for the role alone; the sole roles that
    also need a field (``covered_by``, ``count_basis``) stay checked locally.
    """
    order = get_args(PlannerRole)
    flags = (False, True) if dependent else (False,)
    cells: dict[_RoleSignature, list[RequirementKind]] = {}
    for kind in RequirementKind:
        if (kind in _DEPENDENT_KINDS) != dependent:
            continue
        by_roles: dict[tuple[PlannerRole, ...], list[ChangeKind]] = {}
        for change_kind in ChangeKind:
            union = {role for flag in flags for role in role_rule(kind, change_kind, flag)[0]}
            roles = tuple(role for role in order if role in union)
            by_roles.setdefault(roles, []).append(change_kind)
        signature = tuple((roles, tuple(kinds)) for roles, kinds in by_roles.items())
        cells.setdefault(signature, []).append(kind)
    return tuple(
        RoleBranch(tuple(kinds), change_kinds, roles)
        for signature, kinds in cells.items()
        for roles, change_kinds in signature
    )


def _role_need_met(row: PlannerRequirementItem, need: RoleNeed | None) -> bool:
    if need == "covered_by":
        return bool(row.covered_by)
    if need == "count_basis_removed":
        return row.count_basis == "removed"
    return True


def contextual_role_conflict_facts(
    requirements: Sequence[PlannerRequirementItem],
) -> tuple[ContextualRoleConflict, ...]:
    """The v6 rows whose ``role`` the kind and change kind do not allow, with the allowed set."""
    conflicts: list[ContextualRoleConflict] = []
    for position, row in enumerate(requirements):
        allowed, need = contextual_role_rule(row)
        need_met = _role_need_met(row, need)
        if row.role in allowed and need_met:
            continue
        conflicts.append(
            ContextualRoleConflict(
                position=position,
                kind=row.kind,
                change_kind=row.change_kind,
                requested_edit=row.requested_edit,
                role=row.role,
                allowed=allowed,
                need=need,
                need_unmet=not need_met,
            )
        )
    return tuple(conflicts)


def contextual_role_conflicts(requirements: Sequence[PlannerRequirementItem]) -> tuple[int, ...]:
    """Positions of the v6 rows whose ``role`` the kind and change kind do not allow."""
    return tuple(item.position for item in contextual_role_conflict_facts(requirements))


def selector_carrier_conflicts(
    requirements: Sequence[PlannerRequirementItem],
    carriers: Sequence[int],
) -> tuple[SelectorCarrierConflict, ...]:
    """The v6 selectors (by ``edit_carrier`` position) whose carrier row cannot carry a selector."""
    conflicts: list[SelectorCarrierConflict] = []
    for index, carrier in enumerate(carriers):
        in_range = carrier < len(requirements)
        role = requirements[carrier].role if in_range else None
        if not in_range or role not in selector_carrier_roles():
            conflicts.append(
                SelectorCarrierConflict(
                    selector=index, carrier=carrier, carrier_role=role, in_range=in_range
                )
            )
    return tuple(conflicts)


def _role_conflict_is_repairable(row: PlannerRequirementItem) -> bool:
    """A role conflict on a negative or a flagged command leaves the edit scope in doubt."""
    return row.kind is not RequirementKind.NEGATIVE and not row.requested_edit


# The covered_by rules, each reported by ``planner_binding_failures`` under its own code (so the
# repair names the field) and raised under the wire error type and message it always had.
_COVERAGE_ERRORS: Final = {
    "planner_coverage_kind": ("planner_binding_kind", "only command events declare covered_by"),
    "planner_coverage_duplicate": ("planner_binding_duplicate", "duplicate coverage index"),
    "planner_coverage_self": ("planner_binding_self", "command cannot cover itself"),
    "planner_coverage_range": ("planner_binding_range", "coverage index is out of range"),
    "planner_coverage_target_kind": (
        "planner_binding_target_kind",
        "coverage must name retained visual obligations",
    ),
}


def planner_binding_error(code: str) -> tuple[str, str]:
    """The ``(error type, message)`` a failure code of ``planner_binding_failures`` is raised as."""

    if code in _COVERAGE_ERRORS:
        return _COVERAGE_ERRORS[code]
    return code, _BINDING_MESSAGES[code]


# The target of a negative without role preservation, by what its row forbids or removes.
_NEGATIVE_TARGET_CHOICE: Final = (
    "text for a quoted display string, the zero-based position of the entity row for an "
    "excluded, removed or replaced entity, and predicate for anything else"
)
# Fixed repair wording, shared by generation and edit jobs. Each message names the correction of
# every branch of ``_negative_target_error`` that returns its code, for every payload version still
# read: versions 2 and 3 have no typed negative, so only an omitted field validates there.
NEGATIVE_TARGET_ERRORS: Final = {
    "planner_negative_target_missing": (
        "negative_target is absent or null; omit the field on entity and global rows, and on "
        "every row when contract_version is 2 or 3; otherwise use none on every nonnegative "
        "dependent row, predicate on a negative with role preservation, and on any other negative "
        + _NEGATIVE_TARGET_CHOICE
    ),
    "planner_negative_target_kind": (
        "negative_target does not fit the row; omit the field on entity and global rows, and on "
        "every row when contract_version is 2 or 3; otherwise a row for what is forbidden has "
        "kind negative; use only none on every nonnegative dependent row, only predicate on a "
        "negative with role preservation, and on any other negative never none but "
        + _NEGATIVE_TARGET_CHOICE
    ),
    "planner_negative_target_self": (
        "negative_target cannot point to its own item; use " + _NEGATIVE_TARGET_CHOICE
    ),
    "planner_negative_target_range": (
        "negative_target is outside the requirements list; use " + _NEGATIVE_TARGET_CHOICE
    ),
    "planner_negative_target_dependency": (
        "negative_target must be listed in depends_on when it is a position; use "
        + _NEGATIVE_TARGET_CHOICE
    ),
    "planner_negative_target_entity": (
        "negative_target must name an atomic entity when it is a position; use "
        + _NEGATIVE_TARGET_CHOICE
    ),
    "planner_negative_target_participants": (
        "predicate needs depends_on to list the affirmative atomic entity row of every thing it "
        "describes and of every other thing its excerpt names; an excluded entity takes its "
        "position as negative_target instead, and a forbidden quoted display string takes text "
        "with change_kind text; a clause that names neither a thing to depict nor such a string "
        "is never a negative: a forbidden scene, style, view or layout is a global row, and a "
        "clause that only keeps or forbids change is a non_visual row"
    ),
    "planner_negative_target_edit": (
        "negative_target and the edit flag or change kind disagree; a forbidden, removed or "
        "replaced quoted display string takes text with change_kind text, an ordered removal or "
        "replacement of an object takes the position of its entity row with change_kind "
        "object_remove or object_replace, and every other negative takes requested_edit false, a "
        "change_kind other than text, and the position of an excluded entity row or else predicate"
    ),
}


_BINDING_MESSAGES: Final = {
    "planner_binding_duplicate": "duplicate binding index",
    "planner_binding_self": "self binding is forbidden",
    "planner_binding_range": "binding index is out of range",
    "planner_binding_cycle": "binding cycle is forbidden",
    "planner_binding_kind": "dependent kind cannot bind entities",
    "planner_binding_target_kind": "binding target must be an entity",
    **NEGATIVE_TARGET_ERRORS,
}


_EdgeFailure = tuple[str, int | None]
_PlannerEdgeField = Literal["depends_on", "covered_by"]


@dataclass(frozen=True, slots=True)
class _PlannerEdgeCheck:
    graph: tuple[int, ...]
    legal: tuple[int, ...]
    index_failures: tuple[_EdgeFailure, ...]
    source_failure: str | None
    target_failures: tuple[_EdgeFailure, ...]


def _check_planner_edges(
    requirements: Sequence[PlannerRequirementItem | None],
    index: int,
    item: PlannerRequirementItem,
    field: _PlannerEdgeField,
) -> _PlannerEdgeCheck:
    """Check one edge declaration. An unavailable row cannot prove a legal peer."""
    if field == "depends_on":
        indexes = item.depends_on or ()
        prefix = "planner_binding"
        source_allowed = not indexes or item.kind in _DEPENDENT_KINDS
    else:
        indexes = item.covered_by or ()
        prefix = "planner_coverage"
        source_allowed = item.covered_by is None or (
            item.kind is RequirementKind.EVENT and item.requested_edit
        )
    distinct = tuple(dict.fromkeys(indexes))
    in_range = tuple(target for target in distinct if 0 <= target < len(requirements))
    graph = tuple(target for target in in_range if target != index)
    index_failures: list[_EdgeFailure] = []
    if len(distinct) != len(indexes):
        index_failures.append((f"{prefix}_duplicate", None))
    if index in distinct:
        index_failures.append((f"{prefix}_self", index))
    if len(in_range) != len(distinct):
        index_failures.append((f"{prefix}_range", None))
    source_failure = None if source_allowed else f"{prefix}_kind"
    legal: list[int] = []
    target_failures: list[_EdgeFailure] = []
    for position in in_range:
        target = requirements[position]
        if target is None:
            continue
        target_allowed = (
            target.kind is RequirementKind.ENTITY
            if field == "depends_on"
            else target.kind is not RequirementKind.EVENT or not target.requested_edit
        )
        if not target_allowed:
            target_failures.append((f"{prefix}_target_kind", position))
        elif source_allowed and position != index:
            legal.append(position)
    return _PlannerEdgeCheck(
        graph, tuple(legal), tuple(index_failures), source_failure, tuple(target_failures)
    )


def _cycle_back_edge(graph: Mapping[str, tuple[str, ...]]) -> tuple[int, int] | None:
    """One ``(position, position it depends on)`` edge that closes a cycle, or ``None``.

    Iterative depth-first search over the same dependency graph ``_require_acyclic`` refuses, so the
    row is a fact of the graph; it never decides whether the reply is refused.
    """
    state: dict[str, bool] = {}  # True while on the current path, False once finished
    for start in graph:
        if start in state:
            continue
        state[start] = True
        stack = [(start, iter(graph[start]))]
        while stack:
            node, edges = stack[-1]
            for dependency in edges:
                if state.get(dependency) is True:
                    return int(node), int(dependency)
                if dependency not in state:
                    state[dependency] = True
                    stack.append((dependency, iter(graph[dependency])))
                    break
            else:
                state[node] = False
                stack.pop()
    return None


def planner_binding_failures(
    requirements: Sequence[PlannerRequirementItem],
    *,
    typed_negatives: bool = False,
) -> tuple[tuple[str, int | None, int | None], ...]:
    """Every binding rule the reply breaks, as ``(code, item position, target position)``.

    ``code`` is the wire error type for a depends_on rule and a ``planner_coverage_*`` code for a
    covered_by rule (``planner_binding_error`` gives the wire error type and message of either).

    The single source of the binding rules: ``RequirementPlannerPayload.validate_bindings`` raises
    the first entry (rule order: per-item duplicate/self/range, the cycle, then per-item kind,
    target kind), and the repair of a refused reply names all of them by position
    because a model validator has no item location of its own. A cycle names the edge that closes
    it (the item and the position it lists); ``None`` marks "no single item".
    """

    found: list[tuple[str, int | None, int | None]] = []
    dependencies = [
        _check_planner_edges(requirements, index, item, "depends_on")
        for index, item in enumerate(requirements)
    ]
    for index, check in enumerate(dependencies):
        found.extend((code, index, target) for code, target in check.index_failures)
    if not any(code == "planner_binding_range" for code, _i, _t in found):
        # Self edges have their own failure. Longer loops keep the raw graph diagnostic.
        graph = {
            str(index): tuple(map(str, check.graph)) for index, check in enumerate(dependencies)
        }
        try:
            _require_acyclic(graph)
        except ValueError:
            # Name the edge that closes a cycle (row and the position it depends on) when found.
            edge = _cycle_back_edge(graph)
            found.append(("planner_binding_cycle", *(edge or (None, None))))
    for index, check in enumerate(dependencies):
        if check.source_failure is not None:
            found.append((check.source_failure, index, None))
        found.extend((code, index, target) for code, target in check.target_failures)
    # covered_by rules, after every depends_on rule (the order the refusal always had).
    for index, item in enumerate(requirements):
        if item.covered_by is None:
            continue
        check = _check_planner_edges(requirements, index, item, "covered_by")
        if check.source_failure is not None:
            found.append((check.source_failure, index, None))
        found.extend((code, index, target) for code, target in check.index_failures)
        found.extend((code, index, target) for code, target in check.target_failures)
    for index, item in enumerate(requirements):
        error = _negative_target_error(requirements, index, item, typed_negatives=typed_negatives)
        if error is not None:
            scope_target = item.negative_target
            found.append((error, index, scope_target if isinstance(scope_target, int) else None))
    return tuple(found)


def planner_relation_binding_problem(
    item: PlannerRequirementItem, dependencies: Collection[int], count: int
) -> str | None:
    """Check the anchor structure against the dependencies admitted by the caller."""
    if item.relation_type is None and item.relation_anchor is None:
        return None
    if item.relation_type is None or item.relation_anchor is None:
        return "relation_incomplete"
    if item.kind is not RequirementKind.RELATION:
        return "relation_on_wrong_kind"
    if not 0 <= item.relation_anchor < count or item.relation_anchor not in dependencies:
        return "relation_anchor_not_participant"
    return None


def planner_add_anchor_index(
    relation: PlannerRequirementItem, rows: Sequence[PlannerRequirementItem]
) -> int | None:
    """Identify an affirmative on/in relation with exactly one explicit ADD subject."""
    participants = relation.depends_on or ()
    anchor = relation.relation_anchor
    if (
        relation.polarity != "affirmative"
        or relation.relation_type not in HOST_RELATION_TYPES
        or planner_relation_binding_problem(relation, participants, len(rows)) is not None
        or anchor is None
        or len(participants) != 2
        or participants[0] == participants[1]
        or any(not 0 <= index < len(rows) for index in participants)
    ):
        return None
    (subject,) = (index for index in participants if index != anchor)
    if (
        rows[anchor].kind is RequirementKind.ENTITY
        and rows[anchor].polarity == "affirmative"
        and rows[subject].kind is RequirementKind.ENTITY
        and rows[subject].polarity == "affirmative"
        and rows[subject].change_kind is ChangeKind.OBJECT_ADD
    ):
        return anchor
    return None


def _negative_target_error(
    requirements: Sequence[PlannerRequirementItem],
    index: int,
    item: PlannerRequirementItem,
    *,
    typed_negatives: bool,
) -> str | None:
    target = item.negative_target
    if target is None:
        if "negative_target" in item.model_fields_set or (
            typed_negatives and item.kind in _DEPENDENT_KINDS
        ):
            return "planner_negative_target_missing"
        return None
    if not typed_negatives or item.kind not in _DEPENDENT_KINDS:
        return "planner_negative_target_kind"
    if item.kind is not RequirementKind.NEGATIVE:
        return None if target == "none" else "planner_negative_target_kind"
    if target == "none" or (item.role == "preservation" and target != "predicate"):
        return "planner_negative_target_kind"
    if target == "predicate":
        if item.requested_edit or item.change_kind is ChangeKind.TEXT:
            return "planner_negative_target_edit"
        if not item.depends_on or any(
            not 0 <= position < len(requirements)
            or requirements[position].atomic is not True
            or requirements[position].polarity not in (None, "affirmative")
            for position in item.depends_on
        ):
            return "planner_negative_target_participants"
        return None
    if target == "text":
        return None if item.change_kind is ChangeKind.TEXT else "planner_negative_target_edit"
    if target == index:
        return "planner_negative_target_self"
    if target >= len(requirements):
        return "planner_negative_target_range"
    if (
        requirements[target].kind is not RequirementKind.ENTITY
        or requirements[target].atomic is not True
    ):
        return "planner_negative_target_entity"
    if target not in (item.depends_on or ()):
        return "planner_negative_target_dependency"
    if item.change_kind is ChangeKind.TEXT or (
        item.requested_edit and item.change_kind not in ALLOWED_NEGATIVE_CHANGE_KINDS
    ):
        return "planner_negative_target_edit"
    return None


@dataclass(frozen=True, slots=True)
class PlannerIssue:
    """A precise, repairable disagreement between a planner reply and the source."""

    code: PlannerIssueCode
    segment: int
    detail: str
    # Zero-based position of the reply item the issue names; ``None`` for a segment-level issue.
    # Rendered into a repair prompt as the item index and, read from the previous reply, its
    # excerpt (``_feedback_text``); the issue itself never stores the excerpt.
    item: int | None = None
    role: SelectorIssueRole | OperationIssueRole | None = None
    target_item: int | None = None
    dependent_item: int | None = None
    selector_index: int | None = None
    # Prompt offsets (code points, end exclusive) of the text a ``segment_uncovered`` issue found
    # outside every declared span; empty for any other issue. Offsets only: the repair prompt
    # reads the quote back from the prompt it already holds.
    spans: tuple[tuple[int, int], ...] = ()

    @property
    def blocking(self) -> bool:
        return self.code in BLOCKING_PLANNER_ISSUES


@dataclass(frozen=True, slots=True)
class BoundRequirement:
    """A requirement kind bound to an exact authoritative source span."""

    segment: PromptSegment
    kind: RequirementKind
    start: int
    end: int
    provider_authored: bool
    explicit_dependencies: tuple[tuple[int, int, RequirementKind], ...] | None = None
    binding_evidence: Literal["explicit_agrees", "explicit_no_inference"] | None = None
    change_kind: ChangeKind | None = None
    requested_edit: bool = False
    edit_command: bool = False
    atomic: bool = False
    explicit_carriers: tuple[RequirementKey, ...] | None = None
    negative_target: tuple[int, int, RequirementKind] | Literal["predicate", "text"] | None = None
    count_basis: CountBasisName | None = None
    # Only an explicit false licenses a split in a later reply (decision 1103).
    declared_non_atomic: bool = False


RequirementKey = tuple[int, int, RequirementKind] | tuple[int, int, RequirementKind, str]


def _negative_key(
    target: tuple[int, int, RequirementKind] | Literal["predicate", "text"] | None,
) -> str | None:
    return f"entity:{target[0]}:{target[1]}" if isinstance(target, tuple) else target


def _bound_key(item: BoundRequirement) -> RequirementKey:
    base = (item.start, item.end, item.kind)
    scope = _negative_key(item.negative_target)
    return base if scope is None else (*base, scope)


def _bound_requirement_id(original: PromptEnvelope, item: BoundRequirement) -> str:
    return _requirement_id(
        original.sha256,
        f"{item.segment.locator}[{item.start}:{item.end}]",
        item.kind,
        original.raw_content[item.start : item.end],
        negative_key=_negative_key(item.negative_target),
    )


def planner_segments(original: PromptEnvelope) -> tuple[PromptSegment, ...]:
    """Expose every prompt segment to the model; declared keys never replace intent reading."""

    return tuple(replace(item, declared_kind=None) for item in segment_prompt(original))


def build_structured_requirement_ledger(
    original: PromptEnvelope, enhanced: PromptEnvelope | None = None
) -> RequirementLedger:
    """Bind explicitly typed atomic segments; any other segment requires the planner."""

    _validate_prompt_roles(original, enhanced)
    segments = planner_segments(original)
    requirements = [
        BoundRequirement(item, item.declared_kind, item.start, item.end, False)
        for item in segments
        if item.declared_kind is not None
    ]
    diagnostics: list[LedgerDiagnostic] = []
    if not segments:
        diagnostics.append(
            LedgerDiagnostic(
                code="prompt_has_no_content",
                message="The authoritative prompt contains no nonblank content.",
            )
        )
    elif original.parse_status is not ParseStatus.PARSED:
        # The raw text is still segmented and planned; the code tells review why.
        diagnostics.append(
            LedgerDiagnostic(
                code="source_not_losslessly_parsed",
                message="The authoritative prompt was not parsed losslessly.",
            )
        )
    elif len(requirements) != len(segments):
        unstructured = original.declared_format in {
            PromptFormat.NATURAL_LANGUAGE,
            PromptFormat.OPAQUE,
        }
        diagnostics.append(
            LedgerDiagnostic(
                code=(
                    "unstructured_prompt_requires_planner"
                    if unstructured
                    else "structured_semantics_unresolved"
                ),
                message="Some prompt segments have no explicit kind and require a planner.",
            )
        )
    return _ledger(
        original,
        enhanced,
        requirements=[] if diagnostics else requirements,
        diagnostics=diagnostics,
        attempts=(),
        provider_id=None,
        extraction_method=ExtractionMethod.STRUCTURED,
        coverage_verdict=CoverageVerdict.TRUSTED
        if not diagnostics
        else CoverageVerdict.NEEDS_REVIEW,
    )


def untyped_planner_segments(original: PromptEnvelope) -> tuple[PromptSegment, ...]:
    """Return the segments a planner provider must classify."""

    return tuple(item for item in planner_segments(original) if item.declared_kind is None)


@dataclass(frozen=True, slots=True)
class PlannerReplyTrace:
    """Where each reply item landed in the source, as offsets only (never text).

    Offsets are code-point indices into ``original.raw_content``. ``item_spans`` and
    ``duplicate_of`` are parallel to the reply's ``requirements`` before any deduplication.
    """

    item_spans: tuple[tuple[int, int] | None, ...]
    duplicate_of: tuple[int | None, ...]
    segment_spans: tuple[tuple[int, int, int], ...]
    uncovered: tuple[tuple[int, int, int], ...]
    source_selectors: tuple[BoundSourceSelector, ...] = ()
    non_visual_spans: tuple[Span, ...] = ()
    # non_visual spans fully inside a bound selector, dropped at admission (not in the above).
    dropped_non_visual_spans: tuple[Span, ...] = ()


CreditedSpan = tuple[int, int, int]
"""A prompt segment index and the source span of an ambiguous text the planner accounted for."""


def resolve_planner_payload(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    edit_instruction: bool = False,
) -> tuple[tuple[BoundRequirement, ...], tuple[PlannerIssue, ...]]:
    """Bind a planner reply to source spans; see ``_resolve_planner_reply`` for the contract."""

    bound, issues, _credited, _trace = _resolve_planner_reply(
        original, payload, edit_instruction=edit_instruction
    )
    return bound, issues


def resolve_planner_payload_traced(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    edit_instruction: bool = False,
) -> tuple[tuple[BoundRequirement, ...], tuple[PlannerIssue, ...], PlannerReplyTrace]:
    """The binding of ``resolve_planner_payload`` plus where each reply item landed (offsets)."""

    bound, issues, _credited, trace = _resolve_planner_reply(
        original, payload, edit_instruction=edit_instruction
    )
    return bound, issues, trace


def resolve_planner_credit(
    original: PromptEnvelope, payload: RequirementPlannerPayload
) -> tuple[tuple[BoundRequirement, ...], tuple[PlannerIssue, ...], tuple[CreditedSpan, ...]]:
    """The binding of ``resolve_planner_payload`` plus the spans of the texts it left unbound."""

    bound, issues, credited, _trace = _resolve_planner_reply(original, payload)
    return bound, issues, credited


NegativeScopeBinding = tuple[str, str, tuple[str, ...], bool, ChangeKind | None]
UntypedNegativeScope = tuple[int, int, tuple[str, ...], bool, ChangeKind | None]


@dataclass(frozen=True, slots=True)
class SelectorBaseline:
    state: Literal["present", "absent", "unreadable"]
    selectors: tuple[BoundSourceSelector, ...] = ()
    declaration_sha256: str | None = None
    protected_declarations: frozenset[str] | None = None


ABSENT_SELECTORS = SelectorBaseline("absent")
UNREADABLE_SELECTORS = SelectorBaseline("unreadable")


_SELECTOR_NONVISUAL_OVERLAP_DETAIL = "Source selector overlaps non_visual."


def _is_nonvisual_selector_overlap_issue(issue: PlannerIssue) -> bool:
    return (
        issue.blocking
        and issue.code == "binding_selector_scope"
        and issue.role == "selector"
        and issue.selector_index is not None
        and bool(issue.spans)
        and issue.detail == _SELECTOR_NONVISUAL_OVERLAP_DETAIL
    )


@dataclass(frozen=True, slots=True)
class NegativeScopeBaseline:
    declared: frozenset[NegativeScopeBinding]
    missing: tuple[tuple[int, UntypedNegativeScope], ...] = ()
    state: Literal["absent", "recoverable", "unsafe"] = "recoverable"
    selectors: SelectorBaseline = ABSENT_SELECTORS
    scope_unreadable: bool = False
    # Spans of the first reply's rows whose v6 role the baseline decode tolerated; the repair is
    # asked to fix them, so the declaration digest leaves their role out on both sides.
    role_conflict_spans: frozenset[Span] = frozenset()
    # Spans of unflagged predicate negatives with empty depends_on tolerated so a repair can move
    # unanchored preservation/negation prose to non_visual.
    participantless_predicate_spans: frozenset[Span] = frozenset()
    # Uncovered prompt spans on a v16 edit attempt so repair can declare missed filler in non_visual
    # while holding requirements and selectors frozen.
    uncovered_spans: frozenset[Span] = frozenset()
    # Valid v16 edit selector spans that overlapped non_visual on attempt 0 so repair can drop the
    # redundant non_visual overlap while keeping those exact selectors and requirements frozen.
    nonvisual_selector_spans: frozenset[Span] = frozenset()
    before_non_visual_spans: tuple[Span, ...] = ()
    # Decisions 988, 990: the first reply was refused as a whole (repairable labels only). It binds
    # nothing, so the repaired reply is validated as a fresh reply: no first-reply baseline is
    # read or invented.
    whole_reply_refused: bool = False

    @property
    def repair_evidence(self) -> Literal["absent", "recoverable"] | None:
        return None if self.state == "unsafe" else self.state

    @property
    def repair_skip_reason(self) -> RepairSkipReason | None:
        if self.state != "unsafe":
            return None
        if self.selectors.state == "unreadable":
            return SELECTOR_REPAIR_SKIPPED
        if self.scope_unreadable:
            return UNREADABLE_SCOPE_REPAIR_SKIPPED
        return NEGATIVE_REPAIR_SKIPPED


@dataclass(frozen=True, slots=True)
class CompletedDeclarations:
    """Every declaration of a reply, with the keep clauses at ``clauses`` in completed form."""

    clauses: frozenset[Span]
    sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class CompletedScopeBaseline(NegativeScopeBaseline):
    """The scope of a first reply that one correction completes.

    The correction is a split or incomplete keep clause made whole, or (edits) the refused counts
    of a negative cleared. The repair is asked for that alone, so its whole declaration set must
    equal ``completed`` (``repair_changes_selectors``).
    """

    completed: CompletedDeclarations


ABSENT_NEGATIVE_SCOPE = NegativeScopeBaseline(frozenset(), state="absent")
UNSAFE_NEGATIVE_SCOPE = NegativeScopeBaseline(frozenset(), state="unsafe")
UNSAFE_SELECTOR_SCOPE = replace(UNSAFE_NEGATIVE_SCOPE, selectors=UNREADABLE_SELECTORS)
UNREADABLE_REPAIR_SCOPE = replace(UNSAFE_NEGATIVE_SCOPE, scope_unreadable=True)
WHOLE_REFUSAL_SCOPE = NegativeScopeBaseline(frozenset(), state="absent", whole_reply_refused=True)


def selector_baseline(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    missing_negative_spans: frozenset[Span] = frozenset(),
    role_conflict_spans: frozenset[Span] = frozenset(),
    omit_removal_carriers_for: frozenset[Span] = frozenset(),
    participantless_predicate_spans: frozenset[Span] = frozenset(),
    include_non_visual: bool = True,
    allow_nonvisual_selector_overlap: bool = False,
    edit_instruction: bool | None = None,
) -> SelectorBaseline:
    if payload.source_selectors is None:
        return ABSENT_SELECTORS
    contextual = payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
    if not payload.source_selectors and not contextual:
        return SelectorBaseline("present")
    effective_edit = (
        bool(payload.source_selectors) if edit_instruction is None else edit_instruction
    )
    _, issues, _, trace = _resolve_planner_reply(
        original,
        payload,
        edit_instruction=effective_edit,
        allow_nonvisual_selector_overlap=allow_nonvisual_selector_overlap,
    )
    if (
        any(
            issue.blocking and (issue.item is not None or issue.selector_index is not None)
            for issue in issues
        )
        or (payload.source_selectors and not trace.source_selectors)
        or (contextual and any(index is not None for index in trace.duplicate_of))
    ):
        return UNREADABLE_SELECTORS
    if contextual and any(
        planner_relation_binding_problem(row, row.depends_on or (), len(payload.requirements))
        for row in payload.requirements
    ):
        protected = _scope_free_contextual_declarations(
            original, payload.model_dump(mode="json"), protect_root=True
        )
        if protected is not None:
            return SelectorBaseline("present", protected_declarations=protected)
    digest = _planner_declarations_sha256(
        payload,
        trace.item_spans,
        non_visual_spans=trace.non_visual_spans,
        missing_negative_spans=missing_negative_spans,
        role_conflict_spans=role_conflict_spans,
        omit_removal_carriers_for=omit_removal_carriers_for,
        participantless_predicate_spans=participantless_predicate_spans,
        include_non_visual=include_non_visual,
    )
    if digest is None:
        return UNREADABLE_SELECTORS
    return SelectorBaseline("present", trace.source_selectors, digest)


def _planner_declarations_sha256(
    payload: RequirementPlannerPayload,
    spans: tuple[Span | None, ...],
    *,
    retagged_item: int | None = None,
    non_visual_spans: tuple[Span, ...] = (),
    missing_negative_spans: frozenset[Span] = frozenset(),
    role_conflict_spans: frozenset[Span] = frozenset(),
    omit_removal_carriers_for: frozenset[Span] = frozenset(),
    participantless_predicate_spans: frozenset[Span] = frozenset(),
    include_non_visual: bool = True,
    retagged_kind: ChangeKind = ChangeKind.ATTRIBUTE,
) -> str | None:
    if payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
        return _contextual_declarations_sha256(
            payload,
            spans,
            non_visual_spans,
            retagged_item,
            missing_negative_spans,
            role_conflict_spans,
            omit_removal_carriers_for,
            participantless_predicate_spans,
            include_non_visual,
            retagged_kind,
        )
    keys = [(span, row.kind.value) for span, row in zip(spans, payload.requirements, strict=True)]
    declarations = []
    for index, row in enumerate(payload.requirements):
        item = row.model_dump(
            mode="json",
            exclude={
                "depends_on",
                "covered_by",
                "negative_target",
                "relation_anchor",
            },
        )
        if index == retagged_item:
            item["change_kind"] = retagged_kind.value
        for field, indexes in (("depends_on", row.depends_on), ("covered_by", row.covered_by)):
            if indexes is not None:
                if any(index >= len(keys) for index in indexes):
                    return None
                item[field] = sorted(keys[i] for i in indexes)
        for field, value in (
            ("negative_target", row.negative_target),
            ("relation_anchor", row.relation_anchor),
        ):
            if isinstance(value, int) and value >= len(keys):
                return None
            item[field] = keys[value] if isinstance(value, int) else value
        item = {
            key: unicodedata.normalize("NFC", value) if isinstance(value, str) else value
            for key, value in item.items()
        }
        declarations.append(json.dumps(item, sort_keys=True, ensure_ascii=False))
    return hashlib.sha256("\n".join(sorted(declarations)).encode()).hexdigest()


# Authority is projected by an allowlist. Only verified locations replace the source text.
CONTEXTUAL_DIGEST_ROOT = frozenset(
    {"stage", "contract_version", "coverage_complete", "language", "clarification"}
)
CONTEXTUAL_DIGEST_SCALARS = frozenset(
    {
        "segment",
        "atomic",
        "kind",
        "role",
        "change_kind",
        "requested_edit",
        "polarity",
        "negation_quote",
        "negation_evidence",
        "count_basis",
        "count_value",
        "count_value_high",
        "count_unit",
        "count_quote",
        "count_noun_quote",
        "count_scope",
        "image_index",
        "image_index_quote",
        "plain_noun_phrase",
        "relation_type",
        "relation_anchor_role",
    }
)
CONTEXTUAL_DIGEST_EDGES = frozenset(
    {
        "depends_on",
        "covered_by",
        "negative_target",
        "relation_anchor",
    }
)
CONTEXTUAL_DIGEST_LOCATION = frozenset({"excerpt", "left_context", "right_context"})


def _contextual_declarations_sha256(
    payload: RequirementPlannerPayload,
    spans: tuple[Span | None, ...],
    non_visual_spans: tuple[Span, ...],
    retagged_item: int | None,
    missing_negative_spans: frozenset[Span],
    role_conflict_spans: frozenset[Span] = frozenset(),
    omit_removal_carriers_for: frozenset[Span] = frozenset(),
    participantless_predicate_spans: frozenset[Span] = frozenset(),
    include_non_visual: bool = True,
    retagged_kind: ChangeKind = ChangeKind.ATTRIBUTE,
) -> str | None:
    if any(span is None for span in spans):
        return None
    if set(PlannerRequirementItem.model_fields) != (
        CONTEXTUAL_DIGEST_SCALARS | CONTEXTUAL_DIGEST_EDGES | CONTEXTUAL_DIGEST_LOCATION
    ):
        return None
    keys = [(span, row.kind.value) for span, row in zip(spans, payload.requirements, strict=True)]
    declarations: list[str] = []
    for index, row in enumerate(payload.requirements):
        if (
            participantless_predicate_spans
            and spans[index] in participantless_predicate_spans
            and is_participantless_predicate_negative(row)
        ):
            continue
        if omit_removal_carriers_for and (
            (
                row.kind is RequirementKind.EVENT
                and row.requested_edit
                and row.change_kind is ChangeKind.OBJECT_REMOVE
            )
            or (
                row.kind is RequirementKind.NEGATIVE
                and row.requested_edit
                and row.change_kind is ChangeKind.OBJECT_REMOVE
                and isinstance(row.negative_target, int)
                and 0 <= row.negative_target < len(spans)
                and spans[row.negative_target] in omit_removal_carriers_for
            )
        ):
            continue
        item = row.model_dump(mode="json", include=set(CONTEXTUAL_DIGEST_SCALARS))
        if index == retagged_item:
            item["change_kind"] = retagged_kind.value
        for name, indexes in (("depends_on", row.depends_on), ("covered_by", row.covered_by)):
            if indexes is not None:
                if any(not 0 <= pointer < len(keys) for pointer in indexes):
                    return None
                item[name] = sorted(keys[pointer] for pointer in indexes)
        negative_target = row.negative_target
        if row.kind is RequirementKind.NEGATIVE and spans[index] in missing_negative_spans:
            negative_target = None
        for name, target in (
            ("negative_target", negative_target),
            ("relation_anchor", row.relation_anchor),
        ):
            if type(target) is int and not 0 <= target < len(keys):
                return None
            item[name] = keys[target] if isinstance(target, int) else target
        if spans[index] in role_conflict_spans and _role_conflict_is_repairable(row):
            item["role"] = None
        elif row.role == "swap":
            parties = row.depends_on or ()
            for role, change in (
                ("swap_source", ChangeKind.OBJECT_REPLACE),
                ("swap_destination", ChangeKind.OBJECT_ADD),
            ):
                item[role] = sorted(
                    keys[pointer]
                    for pointer in parties
                    if payload.requirements[pointer].change_kind is change
                )
        item["span"] = spans[index]
        for key, value in item.items():
            if isinstance(value, str):
                item[key] = unicodedata.normalize("NFC", value)
        declarations.append(json.dumps(item, sort_keys=True, ensure_ascii=False))
    if set(RequirementPlannerPayload.model_fields) != (
        CONTEXTUAL_DIGEST_ROOT | {"requirements", "source_selectors", "non_visual"}
    ):
        return None
    if set(PlannerNonVisualItem.model_fields) != CONTEXTUAL_DIGEST_LOCATION | {"segment"}:
        return None
    if set(PlannerSourceSelector.model_fields) != (
        CONTEXTUAL_DIGEST_LOCATION
        | {"segment", "edit_carrier", "source_target", "retained_anchors"}
    ):
        return None
    graph = {
        "root": payload.model_dump(mode="json", include=set(CONTEXTUAL_DIGEST_ROOT)),
        "rows": sorted(declarations),
        **({"non_visual": sorted(non_visual_spans)} if include_non_visual else {}),
    }
    return hashlib.sha256(json.dumps(graph, sort_keys=True).encode("ascii")).hexdigest()


def operation_issue_from_attempts(attempts: Iterable[PlannerAttemptEvidence]) -> str | None:
    """Select a closed operation refusal from already recorded evidence."""
    for attempt in attempts:
        if attempt.detail is not None:
            for issue in attempt.detail.issues:
                if issue.code in OPERATION_ISSUE_CODES:
                    return issue.code
    return None


def _first_operation_reply(attempts: Sequence[PlannerAttemptEvidence]) -> bool:
    """Only the job's first attempt may grant a retag."""
    return (
        len(attempts) == 1
        and attempts[0].attempt is PlannerAttemptKind.NORMAL
        and attempts[0].outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    )


@dataclass(frozen=True, slots=True)
class OperationRetagBaseline:
    """Frozen declarations from the first eligible provider reply."""

    admission: _PlannerAdmission
    proof: OperationRetagEvidence

    @property
    def order_verdicts(self) -> OrderCheckVerdicts | None:
        return self.admission.order_verdicts

    def replays(self, content: str | None, attempts: Sequence[PlannerAttemptEvidence]) -> bool:
        return (
            content is not None
            and _first_operation_reply(attempts)
            and attempts[-1].response_sha256 == self.proof.previous_reply_sha256
            and hashlib.sha256(content.encode("utf-8")).hexdigest()
            == self.proof.previous_reply_sha256
        )

    def keeps_declarations(self, analysis: PlannerReplyAnalysis) -> bool:
        """Recognize a readable repair that leaves the original refusal in place."""
        return (
            analysis.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
            and analysis.detail.truncation is None
            and _same_operation_declarations(self.admission, analysis._admission)
        )


def operation_retag_baseline(
    analysis: PlannerReplyAnalysis,
    ledger: RequirementLedger,
    attempts: Sequence[PlannerAttemptEvidence],
) -> OperationRetagBaseline | None:
    """Freeze one isolated refusal a bounded retag may repair, before dispatching the repair.

    Two refusals qualify, each alone in its reply (``_RETAG_FORM_ISSUE``): a missing destination
    of an in-place property change, and a removal negative that disagrees with the
    ``object_replace`` entity it targets.
    """
    first = analysis._admission
    if (
        not first.edit_instruction
        or not _first_operation_reply(attempts)
        or analysis.detail.truncation is not None
        or analysis.detail.uncovered_count != 0
        or len(first.issues) != 1
        or ledger.model_coverage_complete is not True
        or ledger.unbound_text_items
        or any(row.atomic is not True for row in first.payload.requirements)
        or any(item is None for item in first.trace.item_spans)
        or any(item is not None for item in first.trace.duplicate_of)
    ):
        return None
    (issue,) = first.issues
    index = issue.item
    digest = attempts[-1].response_sha256
    form = next((name for name, code in _RETAG_FORM_ISSUE.items() if code == issue.code), None)
    if (
        form is None
        or index is None
        or digest is None
        or tuple(item.code for item in ledger.diagnostics) != (f"planner_{issue.code}",)
    ):
        return None
    if form == "removal_negative":
        return _removal_negative_baseline(first, ledger, index, digest)
    span = first.trace.item_spans[index]
    declared = first.payload.requirements[index]
    segment = planner_segments(first.original)[declared.segment]
    target = next(
        (
            row
            for row in ledger.requirements
            if row.kind is RequirementKind.ENTITY and (row.source.start, row.source.end) == span
        ),
        None,
    )
    if (
        target is None
        or target.change_kind is not ChangeKind.OBJECT_REPLACE
        or _selector_span(first.original.raw_content, segment, declared.excerpt) != span
        or any(
            row.change_kind is ChangeKind.OBJECT_REPLACE
            and row.id != target.id
            and target.id in row.depends_on
            for row in ledger.requirements
        )
        or any(
            fragment.change_kind is ChangeKind.OBJECT_REPLACE
            and target.id in (fragment.model_carriers or ())
            for fragment in first.folded
        )
        or any(
            target.id in (selector.edit_carrier, selector.source_target, *selector.retained_anchors)
            for selector in first.trace.source_selectors
        )
    ):
        return None
    properties = [
        row
        for row in ledger.requirements
        if row.kind is RequirementKind.ATTRIBUTE and target.id in row.depends_on
    ]
    if len(properties) != 1 or (
        properties[0].change_kind is not ChangeKind.ATTRIBUTE
        or properties[0].depends_on != (target.id,)
    ):
        return None
    return OperationRetagBaseline(
        first,
        OperationRetagEvidence(previous_reply_sha256=digest, entity_id=target.id, first_item=index),
    )


def _removal_negative_baseline(
    first: _PlannerAdmission, ledger: RequirementLedger, index: int, digest: str
) -> OperationRetagBaseline | None:
    """The removal negative of one ``object_replace`` entity tagged ``object_remove`` (n7fix6).

    The entity, every span and every edge are already the declared ones; only the negative's
    tag disagrees with its entity's, so the repair may move that tag and nothing else. The
    entity is the one the negative targets, inside the negative's own excerpt, and no other
    flagged negative targets it.
    """
    rows = first.payload.requirements
    declared = rows[index]
    pointer = declared.negative_target
    if (
        declared.kind is not RequirementKind.NEGATIVE
        or not declared.requested_edit
        or declared.change_kind is not ChangeKind.OBJECT_REMOVE
        or not isinstance(pointer, int)
        or isinstance(pointer, bool)
        or not 0 <= pointer < len(rows)
        or pointer == index
        or pointer not in (declared.depends_on or ())
        or rows[pointer].kind is not RequirementKind.ENTITY
        or rows[pointer].change_kind is not ChangeKind.OBJECT_REPLACE
        or sum(
            row.kind is RequirementKind.NEGATIVE and row.negative_target == pointer for row in rows
        )
        != 1
    ):
        return None
    negative_span = first.trace.item_spans[index]
    entity_span = first.trace.item_spans[pointer]
    if (
        negative_span is None
        or entity_span is None
        or not negative_span[0] <= entity_span[0]
        or not entity_span[1] <= negative_span[1]
    ):
        return None
    target = next(
        (
            row
            for row in ledger.requirements
            if row.kind is RequirementKind.ENTITY
            and (row.source.start, row.source.end) == entity_span
        ),
        None,
    )
    if target is None or target.change_kind is not ChangeKind.OBJECT_REPLACE:
        return None
    return OperationRetagBaseline(
        first,
        OperationRetagEvidence(
            previous_reply_sha256=digest,
            entity_id=target.id,
            first_item=index,
            form="removal_negative",
        ),
    )


def admit_operation_retag(
    baseline: OperationRetagBaseline | None,
    analysis: PlannerReplyAnalysis,
    repaired: RequirementLedger,
) -> OperationRetagEvidence | None:
    """Accept only the one declared edit-kind delta on the same uniquely bound entity."""
    after = analysis._admission
    if (
        baseline is None
        or not after.edit_instruction
        or analysis.issues
        or analysis.detail.truncation is not None
        or repaired.status is not LedgerStatus.COMPLETE
        or repaired.coverage_verdict is not CoverageVerdict.TRUSTED
    ):
        return None
    before, proof = baseline.admission, baseline.proof
    if proof.form == "removal_negative":
        # The negative takes its entity's tag; the replaced entity keeps the one it declared.
        if not _same_operation_declarations(
            before,
            after,
            retagged_item=proof.first_item,
            retagged_kind=ChangeKind.OBJECT_REPLACE,
        ):
            return None
        carriers = [
            row
            for row in repaired.requirements
            if row.kind is RequirementKind.NEGATIVE and row.negative_target == proof.entity_id
        ]
        entity = next((row for row in repaired.requirements if row.id == proof.entity_id), None)
        if (
            len(carriers) != 1
            or carriers[0].change_kind is not ChangeKind.OBJECT_REPLACE
            or not carriers[0].requested_edit
            or entity is None
            or entity.change_kind is not ChangeKind.OBJECT_REPLACE
        ):
            return None
        return proof
    if not _same_operation_declarations(before, after, retagged_item=proof.first_item):
        return None
    if tuple(operation_facts(repaired).attribute_targets.values()).count(proof.entity_id) != 1:
        return None
    return proof


def _same_operation_declarations(
    before: _PlannerAdmission,
    after: _PlannerAdmission,
    *,
    retagged_item: int | None = None,
    retagged_kind: ChangeKind = ChangeKind.ATTRIBUTE,
) -> bool:
    excluded = {"requirements", "source_selectors"}
    if before.payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
        excluded.add("non_visual")
    if (
        before.original != after.original
        or before.payload.model_dump(exclude=excluded) != after.payload.model_dump(exclude=excluded)
        or (before.payload.source_selectors is None) != (after.payload.source_selectors is None)
        or before.trace.source_selectors != after.trace.source_selectors
        or before.folded != after.folded
        or any(span is None for span in after.trace.item_spans)
        or any(index is not None for index in after.trace.duplicate_of)
    ):
        return False
    expected = _planner_declarations_sha256(
        before.payload,
        before.trace.item_spans,
        retagged_item=retagged_item,
        non_visual_spans=before.trace.non_visual_spans,
        retagged_kind=retagged_kind,
    )
    return expected is not None and expected == _planner_declarations_sha256(
        after.payload, after.trace.item_spans, non_visual_spans=after.trace.non_visual_spans
    )


def repair_changes_operation_declarations(
    original: PromptEnvelope,
    first: RequirementPlannerPayload | None,
    repaired: RequirementPlannerPayload,
) -> bool:
    """Hold an incomplete operation to the first reply's exact declared graph."""
    if first is None:
        return True
    _, _, _, before = _resolve_planner_reply(original, first, edit_instruction=True)
    _, _, _, after = _resolve_planner_reply(original, repaired, edit_instruction=True)
    if any(span is None for span in (*before.item_spans, *after.item_spans)):
        return True
    digest = _planner_declarations_sha256(
        first, before.item_spans, non_visual_spans=before.non_visual_spans
    )
    return (
        digest is None
        or digest
        != _planner_declarations_sha256(
            repaired, after.item_spans, non_visual_spans=after.non_visual_spans
        )
        or before.source_selectors != after.source_selectors
    )


def _raw_negation_inventory_is_empty(row: dict[str, Any]) -> bool:
    if "negation_evidence" not in row:
        return True
    inventory = row["negation_evidence"]
    return (
        isinstance(inventory, dict)
        and inventory.keys() == NegationEvidence.model_fields.keys()
        and type(inventory["complete"]) is bool
        and type(inventory["count"]) is int
        and inventory["count"] == 0
        and inventory["quotes"] == []
    )


def _scope_free_contextual_declarations(
    original: PromptEnvelope, plan: object, *, protect_root: bool = False
) -> frozenset[str] | None:
    """Read protected facts from a bounded v6 reply that proves both scopes absent."""
    if (
        not isinstance(plan, dict)
        or plan.get("contract_version") != CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        or plan.get("source_selectors") != []
    ):
        return None
    rows = plan.get("requirements")
    if not isinstance(rows, list) or len(rows) > MAX_LEDGER_REQUIREMENTS:
        return None
    kinds = {kind.value for kind in RequirementKind if kind is not RequirementKind.NEGATIVE}
    if not all(
        isinstance(row, dict)
        and isinstance(row.get("kind"), str)
        and row["kind"] in kinds
        and row.get("negative_target", "none") == "none"
        and row.get("polarity") not in ("negative", "mixed")
        and row.get("negation_quote") is None
        and _raw_negation_inventory_is_empty(row)
        for row in rows
    ):
        return None

    segments = {segment.index: segment for segment in planner_segments(original)}
    raw = original.raw_content
    bound: dict[int, tuple[PlannerRequirementItem, Span, set[str]]] = {}
    declarations: set[str] = set()
    if protect_root:
        for name in CONTEXTUAL_DIGEST_ROOT:
            value = plan.get(name)
            if (
                name == "clarification"
                and isinstance(value, dict)
                and value.get("interpretation") == CLARIFICATION_CLEAR
            ):
                value = None
            declarations.add(json.dumps(("root", name, value)))
    for index, value in enumerate(rows):
        unreadable: set[str] = set()
        try:
            row = PlannerRequirementItem.model_validate(value)
        except ValidationError as error:
            unreadable = {
                item["loc"][0]
                for item in error.errors(include_input=False)
                if item["loc"] and isinstance(item["loc"][0], str)
            }
            if not unreadable or unreadable & (CONTEXTUAL_DIGEST_LOCATION | {"segment", "kind"}):
                continue
            try:
                row = PlannerRequirementItem.model_validate(
                    {name: field for name, field in value.items() if name not in unreadable}
                )
            except ValidationError:
                continue
        if (
            row.source_context is not None
            and (
                location := _locate(
                    raw, segments, row.segment, row.excerpt, [], context=row.source_context
                )
            )
            is not None
        ):
            bound[index] = (row, (location[1], location[2]), unreadable)

    # Keep original positions. An event with an unreadable flag cannot establish coverage.
    located: list[PlannerRequirementItem | None] = [None] * len(rows)
    for index, (row, _, unreadable) in bound.items():
        if row.kind is not RequirementKind.EVENT or "requested_edit" not in unreadable:
            located[index] = row

    for index, (row, span, unreadable) in bound.items():
        key = (span, row.kind.value)
        scalars = row.model_dump(mode="json", include=set(CONTEXTUAL_DIGEST_SCALARS - unreadable))
        dependencies = _check_planner_edges(located, index, row, "depends_on")
        relation_problem = planner_relation_binding_problem(row, dependencies.legal, len(rows))
        if relation_problem == "relation_on_wrong_kind" or (
            relation_problem == "relation_incomplete" and row.relation_anchor is not None
        ):
            scalars.pop("relation_type", None)
        if {"kind", "change_kind", "requested_edit", "role"}.isdisjoint(unreadable):
            allowed_roles, role_need = contextual_role_rule(row)
            if (
                row.role not in allowed_roles or not _role_need_met(row, role_need)
            ) and _role_conflict_is_repairable(row):
                scalars.pop("role", None)
        for name, value in scalars.items():
            normalized = unicodedata.normalize("NFC", value) if isinstance(value, str) else value
            declarations.add(json.dumps((key, name, normalized)))
        coverage = _check_planner_edges(located, index, row, "covered_by")
        for name, indexes, check in (
            ("depends_on", row.depends_on, dependencies),
            ("covered_by", row.covered_by, coverage),
        ):
            peers = sorted((bound[i][1], bound[i][0].kind.value) for i in check.legal)
            if indexes is not None and check.source_failure is None and len(peers) == len(indexes):
                declarations.add(json.dumps((key, name, peers)))
            declarations.update(json.dumps((key, name, peer)) for peer in peers)
        if relation_problem is None and row.relation_anchor is not None:
            target, target_span, _ = bound[row.relation_anchor]
            peer = (target_span, target.kind.value)
            declarations.add(json.dumps((key, "relation_anchor", peer)))

    non_visual = plan.get("non_visual")
    if not isinstance(non_visual, list) or len(non_visual) > MAX_LEDGER_REQUIREMENTS:
        return frozenset(declarations)
    for value in non_visual:
        try:
            fragment = PlannerNonVisualItem.model_validate(value)
        except ValidationError:
            continue
        if (
            fragment.source_context is not None
            and (
                location := _locate(
                    raw,
                    segments,
                    fragment.segment,
                    fragment.excerpt,
                    [],
                    context=fragment.source_context,
                )
            )
            is not None
        ):
            declarations.add(json.dumps(("non_visual", location[1], location[2])))
    return frozenset(declarations)


def raw_selector_baseline(
    original: PromptEnvelope, plan: object, *, edit_instruction: bool | None = None
) -> SelectorBaseline:
    """Read the same declarations from standalone or nested JSON after an unrelated refusal."""
    if not isinstance(plan, dict):
        return ABSENT_SELECTORS
    if plan.get("contract_version") == CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
        payload = decode_contextual_repair_baseline(plan)
        baseline = (
            UNREADABLE_SELECTORS
            if payload is None
            else selector_baseline(original, payload, edit_instruction=edit_instruction)
        )
        if baseline.state != "unreadable":
            return baseline
        protected = _scope_free_contextual_declarations(original, plan)
        if protected is not None:
            return SelectorBaseline("present", protected_declarations=protected)
        return UNREADABLE_SELECTORS
    if "source_selectors" not in plan:
        return (
            UNREADABLE_SELECTORS
            if plan.get("contract_version") == PLANNER_PAYLOAD_CONTRACT_VERSION
            else ABSENT_SELECTORS
        )
    if plan["source_selectors"] == []:
        return SelectorBaseline("present")
    if "contract_version" in plan and plan["contract_version"] != PLANNER_PAYLOAD_CONTRACT_VERSION:
        return UNREADABLE_SELECTORS
    try:
        payload = RequirementPlannerPayload.model_validate(
            {
                "contract_version": PLANNER_PAYLOAD_CONTRACT_VERSION,
                "requirements": plan.get("requirements"),
                "source_selectors": plan["source_selectors"],
                "non_visual": plan.get("non_visual", ()),
            }
        )
    except ValidationError:
        return UNREADABLE_SELECTORS
    return selector_baseline(original, payload, edit_instruction=edit_instruction)


def _alnum_offsets(raw: str, spans: Iterable[Span]) -> set[int]:
    return {pos for start, end in spans for pos in range(start, end) if raw[pos].isalnum()}


def _non_visual_only_absorbs_spans(
    original: PromptEnvelope,
    before_non_visual_spans: Sequence[Span],
    repaired: RequirementPlannerPayload,
    *,
    allowed_added_spans: frozenset[Span] = frozenset(),
    removable_spans: frozenset[Span] = frozenset(),
    edit_instruction: bool | None = None,
) -> bool:
    after_edit = bool(repaired.source_selectors) if edit_instruction is None else edit_instruction
    _, _, _, after = _resolve_planner_reply(original, repaired, edit_instruction=after_edit)
    raw = original.raw_content
    before_nv = _alnum_offsets(raw, before_non_visual_spans)
    after_nv = _alnum_offsets(raw, after.non_visual_spans)
    required = before_nv - _alnum_offsets(raw, removable_spans)
    allowed = before_nv | _alnum_offsets(raw, allowed_added_spans)
    return required <= after_nv <= allowed


def repair_changes_selectors(
    baseline: NegativeScopeBaseline | None,
    original: PromptEnvelope,
    repaired: RequirementPlannerPayload,
    *,
    first_payload: RequirementPlannerPayload | None = None,
    uncarried_removal_spans: frozenset[Span] = frozenset(),
    edit_instruction: bool | None = None,
) -> bool:
    if baseline is not None and baseline.whole_reply_refused:
        # Decision 988: no selector was read from the refused reply, so there is nothing to
        # change; the repaired selectors were validated as a fresh reply's when its ledger formed.
        return False
    if (
        isinstance(baseline, CompletedScopeBaseline)
        and _completed_declarations(
            original,
            repaired,
            baseline.completed.clauses,
            edit_instruction=(
                bool(repaired.source_selectors) if edit_instruction is None else edit_instruction
            ),
        )
        != baseline.completed
    ):
        return True
    first = ABSENT_SELECTORS if baseline is None else baseline.selectors
    missing = (
        frozenset((scope[0], scope[1]) for _, scope in baseline.missing)
        if baseline is not None and repaired.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        else frozenset()
    )
    role_conflicts = (
        baseline.role_conflict_spans
        if baseline is not None and repaired.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        else frozenset()
    )
    participantless = (
        baseline.participantless_predicate_spans
        if baseline is not None and repaired.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        else frozenset()
    )
    uncovered = (
        baseline.uncovered_spans
        if baseline is not None and repaired.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        else frozenset()
    )
    nonvisual_selectors = (
        baseline.nonvisual_selector_spans
        if baseline is not None and repaired.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        else frozenset()
    )
    after = selector_baseline(
        original,
        repaired,
        missing_negative_spans=missing,
        role_conflict_spans=role_conflicts,
        edit_instruction=edit_instruction,
    )
    if after.protected_declarations is not None:
        return True
    if first.protected_declarations is not None:
        protected = _scope_free_contextual_declarations(
            original, repaired.model_dump(mode="json"), protect_root=True
        )
        return (
            after.state != "present"
            or protected is None
            or not first.protected_declarations <= protected
        )
    if (
        first.state == "unreadable"
        or after.state == "unreadable"
        or first.selectors != after.selectors
    ):
        return True
    allow_nv_repair = bool(
        uncarried_removal_spans or participantless or uncovered or nonvisual_selectors
    )
    if first.declaration_sha256 == after.declaration_sha256 and not allow_nv_repair:
        return False
    if allow_nv_repair and repaired.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
        allow_nv_flex = bool(participantless or uncovered or nonvisual_selectors)
        if uncarried_removal_spans:
            if (
                first_payload is None
                or first_payload.contract_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION
            ):
                return True
            first_base = selector_baseline(
                original,
                first_payload,
                missing_negative_spans=missing,
                role_conflict_spans=role_conflicts,
                omit_removal_carriers_for=uncarried_removal_spans,
                participantless_predicate_spans=participantless,
                include_non_visual=not allow_nv_flex,
                allow_nonvisual_selector_overlap=bool(nonvisual_selectors),
                edit_instruction=edit_instruction,
            )
            if first_base.state != "present" or first_base.declaration_sha256 is None:
                return True
            first_sha = first_base.declaration_sha256
        elif (
            first_payload is not None
            and first_payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        ):
            first_base = selector_baseline(
                original,
                first_payload,
                missing_negative_spans=missing,
                role_conflict_spans=role_conflicts,
                participantless_predicate_spans=participantless,
                include_non_visual=False,
                allow_nonvisual_selector_overlap=bool(nonvisual_selectors),
                edit_instruction=edit_instruction,
            )
            if first_base.state != "present" or first_base.declaration_sha256 is None:
                return True
            first_sha = first_base.declaration_sha256
        elif allow_nv_flex and first.declaration_sha256 is not None:
            first_sha = first.declaration_sha256
        else:
            return True

        after_base = selector_baseline(
            original,
            repaired,
            missing_negative_spans=missing,
            role_conflict_spans=role_conflicts,
            omit_removal_carriers_for=uncarried_removal_spans,
            include_non_visual=not allow_nv_flex,
            edit_instruction=edit_instruction,
        )
        if after_base.state != "present" or after_base.declaration_sha256 != first_sha:
            return True
        if not allow_nv_flex:
            return False
        before_nv_spans: tuple[Span, ...] = (
            baseline.before_non_visual_spans if baseline is not None else ()
        )
        if not before_nv_spans and first_payload is not None:
            before_edit = (
                bool(first_payload.source_selectors)
                if edit_instruction is None
                else edit_instruction
            )
            _, _, _, before_trace = _resolve_planner_reply(
                original,
                first_payload,
                edit_instruction=before_edit,
                allow_nonvisual_selector_overlap=bool(nonvisual_selectors),
            )
            before_nv_spans = before_trace.non_visual_spans
        return not _non_visual_only_absorbs_spans(
            original,
            before_nv_spans,
            repaired,
            allowed_added_spans=participantless | uncovered,
            removable_spans=nonvisual_selectors,
            edit_instruction=edit_instruction,
        )
    return True


def negative_scope_baseline(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload | None,
    *,
    reply_indices: tuple[int, ...] | None = None,
    edit_instruction: bool | None = None,
) -> NegativeScopeBaseline | None:
    """Bind every first-reply negative by offsets and durable participant identities."""
    if payload is None:
        return None
    negative_indices = {
        index
        for index, item in enumerate(payload.requirements)
        if item.kind is RequirementKind.NEGATIVE
    }
    missing_indices = {
        index for index in negative_indices if payload.requirements[index].negative_target is None
    }
    if any(
        "negative_target" in payload.requirements[index].model_fields_set
        for index in missing_indices
    ):
        return None
    protected = negative_indices | {
        participant
        for index in negative_indices
        for participant in payload.requirements[index].depends_on or ()
    }
    effective_edit = (
        bool(payload.source_selectors) if edit_instruction is None else edit_instruction
    )
    bound, issues, _, trace = _resolve_planner_reply(
        original, payload, edit_instruction=effective_edit
    )
    counted = {
        issue.item
        for issue in issues
        if issue.code == NEGATIVE_COUNT_ISSUE and issue.item is not None
    }
    if counted:
        # The first reply's scope is what it declares apart from the refused count fields. The
        # repair must reproduce exactly that scope (every span, target, participant, flag and
        # selector declaration), so the only change it may make to these rows is the count.
        payload = _without_negative_counts(payload, counted)
        bound, issues, _, trace = _resolve_planner_reply(
            original, payload, edit_instruction=effective_edit
        )
    completed = _with_completed_predicate_scopes(payload, issues, trace)
    if completed is not None:
        # The first reply names the clause but not every participant, or splits it into one row per
        # participant. The scope to reproduce is the one row the binding rule admits.
        payload, kept, clauses = completed
        baseline = negative_scope_baseline(
            original,
            payload,
            reply_indices=tuple(
                index if reply_indices is None else reply_indices[index] for index in kept
            ),
            edit_instruction=edit_instruction,
        )
        frozen = _completed_declarations(
            original, payload, clauses, edit_instruction=effective_edit
        )
        # A reply that stays refused once its clauses are complete has more to fix than a repair
        # held to that completion may change: no targeted repair, as for any unreadable scope.
        return None if baseline is None or frozen is None else _held_to(baseline, frozen)
    contextual_edit = (
        payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION and effective_edit
    )
    nonvisual_overlap_issues = [
        issue for issue in issues if _is_nonvisual_selector_overlap_issue(issue)
    ]
    if any(
        issue.blocking
        and (issue.item in protected or issue.selector_index is not None)
        and not _is_nonvisual_selector_overlap_issue(issue)
        for issue in issues
    ) or (nonvisual_overlap_issues and not contextual_edit):
        return None
    nonvisual_selector_spans: frozenset[Span] = frozenset()
    effective_trace = trace
    if nonvisual_overlap_issues:
        _, recovered_issues, _, recovered_trace = _resolve_planner_reply(
            original,
            payload,
            edit_instruction=effective_edit,
            allow_nonvisual_selector_overlap=True,
        )
        if (
            any(
                issue.blocking and (issue.item in protected or issue.selector_index is not None)
                for issue in recovered_issues
            )
            or not recovered_trace.source_selectors
        ):
            return None
        nonvisual_selector_spans = frozenset(
            (selector.start, selector.end) for selector in recovered_trace.source_selectors
        )
        effective_trace = recovered_trace
    ids = {_bound_key(item): _bound_requirement_id(original, item) for item in bound}
    declared: set[NegativeScopeBinding] = set()
    untyped: dict[tuple[int, int], UntypedNegativeScope] = {}
    participantless_spans: set[Span] = set()
    for item in bound:
        if item.kind is not RequirementKind.NEGATIVE:
            continue
        if (
            item.negative_target == "predicate"
            and item.explicit_dependencies == ()
            and not item.requested_edit
        ):
            participantless_spans.add((item.start, item.end))
            continue
        if any(dep not in ids for dep in item.explicit_dependencies or ()) or (
            isinstance(item.negative_target, tuple) and item.negative_target not in ids
        ):
            # A participant the binder refused has no durable identity: no baseline, no raise.
            return None
        row = _bound_carrier_row(item, ids[_bound_key(item)], ids)
        metadata = (tuple(sorted(row.depends_on)), row.requested_edit, item.change_kind)
        if row.negative_target is None:
            untyped[item.start, item.end] = (item.start, item.end, *metadata)
        else:
            declared.add((row.id, row.negative_target, *metadata))
    missing: list[tuple[int, UntypedNegativeScope]] = []
    for index in sorted(missing_indices):
        span = trace.item_spans[index]
        scope = None if span is None else untyped.get(span)
        raw_item = payload.requirements[index]
        if scope is None or scope[3] != raw_item.requested_edit:
            return None
        start, end = scope[:2]
        if _splits_combining_sequence(original.raw_content, start, end):
            return None
        if not scope[2] and (
            (raw_item.requested_edit and raw_item.change_kind is not ChangeKind.TEXT)
            or negative_display_span(original.raw_content, start, end) is None
        ):
            # A text exclusion is the only type that can bind with no participants.
            return None
        missing.append((index if reply_indices is None else reply_indices[index], scope))
    role_conflict_spans = (
        frozenset(
            span
            for position in contextual_role_conflicts(payload.requirements)
            if (span := trace.item_spans[position]) is not None
        )
        if payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        else frozenset()
    )
    uncovered_spans = (
        frozenset((start, end) for _, start, end in effective_trace.uncovered)
        if contextual_edit
        else frozenset()
    )
    allow_nv_flex = bool(participantless_spans or uncovered_spans or nonvisual_selector_spans)
    selectors = selector_baseline(
        original,
        payload,
        role_conflict_spans=role_conflict_spans,
        participantless_predicate_spans=frozenset(participantless_spans),
        include_non_visual=not allow_nv_flex,
        allow_nonvisual_selector_overlap=bool(nonvisual_selector_spans),
        edit_instruction=edit_instruction,
    )
    if selectors.state == "unreadable":
        return None
    held = NegativeScopeBaseline(
        frozenset(declared),
        tuple(missing),
        selectors=selectors,
        role_conflict_spans=role_conflict_spans,
        participantless_predicate_spans=frozenset(participantless_spans),
        uncovered_spans=uncovered_spans,
        nonvisual_selector_spans=nonvisual_selector_spans,
        before_non_visual_spans=effective_trace.non_visual_spans,
    )
    if counted and effective_edit and reply_indices is None:
        # An edit refused for these counts alone: clearing them is all its repair may do. A reply
        # with more to fix, or one read only in part (``reply_indices``), keeps the general hold.
        frozen = _completed_declarations(
            original, payload, frozenset(), edit_instruction=effective_edit
        )
        if frozen is not None:
            return _held_to(held, frozen)
    return held


def _held_to(
    scope: NegativeScopeBaseline, completed: CompletedDeclarations
) -> CompletedScopeBaseline:
    values: dict[str, Any] = {
        field.name: getattr(scope, field.name) for field in fields(NegativeScopeBaseline)
    }
    return CompletedScopeBaseline(**values, completed=completed)


def raw_negative_scope_baseline(
    original: PromptEnvelope, raw: object, *, edit_instruction: bool | None = None
) -> NegativeScopeBaseline | None:
    """Recover negative declarations from bounded JSON rejected elsewhere in the reply."""
    rows = raw.get("requirements") if isinstance(raw, dict) else None
    if not isinstance(rows, list) or len(rows) > MAX_LEDGER_REQUIREMENTS:
        return None
    parsed: dict[int, PlannerRequirementItem] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(kind := row.get("kind"), str):
            return None
        if kind not in RequirementKind._value2member_map_:
            return None
        try:
            parsed[index] = PlannerRequirementItem.model_validate(row)
        except ValidationError:
            if kind == RequirementKind.NEGATIVE:
                return None
    negatives = {index for index, row in parsed.items() if row.kind is RequirementKind.NEGATIVE}
    if not negatives:
        return NegativeScopeBaseline(frozenset())
    positions = {index: position for position, index in enumerate(parsed)}
    remapped = []
    for row in parsed.values():
        updates: dict[str, object] = {}
        for field, indexes in (("depends_on", row.depends_on), ("covered_by", row.covered_by)):
            if indexes is not None:
                updates[field] = tuple(positions.get(index, -1) for index in indexes)
        if isinstance(row.negative_target, int):
            updates["negative_target"] = positions.get(row.negative_target, -1)
        remapped.append(row.model_copy(update=updates))
    protected = {positions[index] for index in negatives}
    for position in tuple(protected):
        protected.update(remapped[position].depends_on or ())
    if any(
        index in protected
        and not _is_tolerated_negative_baseline_failure(remapped, (code, index, target))
        for code, index, target in planner_binding_failures(remapped, typed_negatives=True)
    ):
        return None
    # This internal projection binds scope only. The entire repaired reply still
    # goes through the strict payload model and the ordinary coverage gate.
    payload = RequirementPlannerPayload.model_construct(
        contract_version="4", requirements=tuple(remapped)
    )
    return negative_scope_baseline(
        original, payload, reply_indices=tuple(parsed), edit_instruction=edit_instruction
    )


def record_repair_skip(attempts: list[PlannerAttemptEvidence], reason: RepairSkipReason) -> None:
    """Annotate the first call without inventing an attempt or provider charge."""
    attempts[-1] = attempts[-1].model_copy(update={"repair_skip_reason": reason})


def uncarried_removal_targets(
    attempts: Iterable[PlannerAttemptEvidence],
    requirements: Iterable[LedgerRequirement],
) -> frozenset[str]:
    """Return entity IDs whose first-reply ``object_remove`` lacked a removal carrier."""
    first = next(iter(attempts), None)
    if (
        first is None
        or first.attempt is not PlannerAttemptKind.NORMAL
        or first.detail is None
        or first.detail.truncation is not None
    ):
        return frozenset()
    missing_issues = [
        issue for issue in first.detail.issues if issue.code == "operation_removal_carrier_missing"
    ]
    if not missing_issues:
        return frozenset()
    items_by_index = {item.index: item for item in first.detail.items}
    flagged_indices: set[int] = set()
    remove_spans: set[Span] = set()
    for issue in missing_issues:
        if issue.item is None or issue.item not in items_by_index:
            return frozenset()
        item = items_by_index[issue.item]
        flagged_indices.add(item.index)
        if item.kind is RequirementKind.ENTITY and item.change_kind is ChangeKind.OBJECT_REMOVE:
            if (
                item.start is None
                or item.end is None
                or item.duplicate_of is not None
                or (
                    (issue.start is not None or issue.end is not None)
                    and (issue.start, issue.end) != (item.start, item.end)
                )
            ):
                return frozenset()
            remove_spans.add((item.start, item.end))
    if not remove_spans:
        return frozenset()
    if any(
        item.index not in flagged_indices
        and item.kind is RequirementKind.ENTITY
        and item.change_kind is ChangeKind.OBJECT_REMOVE
        and item.start is not None
        and item.end is not None
        and (item.start, item.end) in remove_spans
        for item in first.detail.items
    ):
        return frozenset()
    return frozenset(
        row.id
        for row in requirements
        if row.kind is RequirementKind.ENTITY
        and row.change_kind is ChangeKind.OBJECT_REMOVE
        and row.source.start is not None
        and row.source.end is not None
        and (row.source.start, row.source.end) in remove_spans
    )


def repair_changes_negative_scope(
    baseline: NegativeScopeBaseline | None,
    requirements: Iterable[LedgerRequirement],
    *,
    uncarried_removals: frozenset[str] = frozenset(),
) -> bool:
    return (
        repair_supplied_negative_targets(
            baseline, requirements, uncarried_removals=uncarried_removals
        )
        is None
    )


def repair_supplied_negative_targets(
    baseline: NegativeScopeBaseline | None,
    requirements: Iterable[LedgerRequirement],
    *,
    uncarried_removals: frozenset[str] = frozenset(),
    retag: OperationRetagEvidence | None = None,
) -> dict[str, tuple[int, ...]] | None:
    """Match repaired negative rows to first-reply indices. Fresh rows have no prior indices.

    An admitted removal-negative retag changed one tag, the negative's change_kind, from
    object_remove to object_replace (n7fix6); that one negative matches its first-reply scope
    under the first reply's tag. Every other difference still fails the match.
    """
    if baseline is None or baseline.state == "unsafe":
        return None
    if baseline.whole_reply_refused:
        # Decision 988: no scope was read from the refused reply, so every negative is fresh.
        return {}
    negatives = (
        item
        for item in requirements
        if item.kind is RequirementKind.NEGATIVE
        and item.source.extraction_method is not ExtractionMethod.STRUCTURED
    )
    declared = set(baseline.declared)
    missing: dict[UntypedNegativeScope, list[int]] = {}
    for index, scope in baseline.missing:
        missing.setdefault(scope, []).append(index)
    supplied: dict[str, tuple[int, ...]] = {}
    for item in negatives:
        target = item.negative_target
        if target is None:
            return None
        kind = item.change_kind
        if (
            retag is not None
            and retag.form == "removal_negative"
            and target == retag.entity_id
            and kind is ChangeKind.OBJECT_REPLACE
        ):
            kind = ChangeKind.OBJECT_REMOVE
        metadata = (tuple(sorted(item.depends_on)), item.requested_edit, kind)
        binding = (item.id, target, *metadata)
        if binding in declared:
            declared.remove(binding)
            continue
        start, end = item.source.start, item.source.end
        if start is None or end is None:
            return None
        matching = [(start, end, *metadata)]
        if target == "text" and negative_display_span(item.text, 0, len(item.text)) == (
            1,
            len(item.text) - 1,
        ):
            # The resolved quote includes delimiters that the first excerpt may have omitted.
            matching.append((start + 1, end - 1, *metadata))
        matched = [scope for scope in matching if scope in missing]
        if len(matched) == 1:
            supplied[item.id] = tuple(missing.pop(matched[0]))
        elif (
            not matched
            and item.requested_edit
            and item.change_kind is ChangeKind.OBJECT_REMOVE
            and target in uncarried_removals
            and item.depends_on == (target,)
        ):
            # Repair may add the missing negative carrier for an uncarried remove entity.
            supplied[item.id] = ()
        elif matched or item.requested_edit:
            return None
        else:
            # A fresh typed negative may restore its own carrier without gaining edit authority.
            supplied[item.id] = ()
    return None if declared or missing else supplied


def with_repaired_negative_targets(
    attempt: PlannerAttemptEvidence, supplied: Mapping[str, tuple[int, ...]] | None
) -> PlannerAttemptEvidence:
    """Record a bound type addition using the redacted repair detail."""
    if not supplied or attempt.detail is None:
        return attempt
    indices = tuple(sorted(index for group in supplied.values() for index in group))
    if not indices:
        return attempt
    detail = attempt.detail.model_copy(update={"negative_target_from_repair": indices})
    return attempt.model_copy(update={"detail": detail})


def _resolve_planner_reply(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    edit_instruction: bool = False,
    order_verdicts: OrderCheckVerdicts | None = None,
    allow_nonvisual_selector_overlap: bool = False,
) -> tuple[
    tuple[BoundRequirement, ...],
    tuple[PlannerIssue, ...],
    tuple[CreditedSpan, ...],
    PlannerReplyTrace,
]:
    """Bind model-declared atomic obligations and dependencies by exact NFC evidence.

    Completeness and atomicity are model statements, never inferred from text width, words,
    containment, identity spelling or overlap. Legacy replies remain readable but review.
    """

    raw = original.raw_content
    segments = planner_segments(original)
    by_index = {item.index: item for item in segments}
    issues: list[PlannerIssue] = []
    uncovered_runs: list[tuple[int, int, int]] = []
    places: dict[int, tuple[int, int]] = {}
    base_keys: dict[int, tuple[int, int, RequirementKind]] = {}
    represented: set[int] = set()
    for index, item in enumerate(payload.requirements):
        located = _locate(
            raw, by_index, item.segment, item.excerpt, issues, index, context=item.source_context
        )
        if located is None:
            issues.append(
                PlannerIssue("binding_unbound", item.segment, "Model quote is unbound.", index)
            )
            continue
        segment, start, end = located
        if item.source_context is None and excerpt_is_ambiguous(raw, segment, item.excerpt):
            issues.append(
                PlannerIssue("binding_ambiguous", item.segment, "Model quote is ambiguous.", index)
            )
            continue
        places[index] = (start, end)
        base_keys[index] = (start, end, item.kind)
        if item.atomic is not True:
            issues.append(
                PlannerIssue(
                    "segment_not_atomic",
                    item.segment,
                    "Model atomicity is missing or incomplete.",
                    index,
                )
            )
        else:
            represented.add(item.segment)
        if item.kind in _DEPENDENT_KINDS and item.depends_on is None:
            issues.append(
                PlannerIssue(
                    "binding_unbound", item.segment, "Model dependencies are missing.", index
                )
            )
        if item.kind is RequirementKind.EVENT and item.requested_edit and not item.covered_by:
            issues.append(
                PlannerIssue(
                    "binding_unbound",
                    item.segment,
                    "Model command coverage evidence is missing or empty.",
                    index,
                )
            )
    nonvisual_spans: list[Span] = []
    for nonvisual in payload.non_visual:
        located = _locate(
            raw,
            by_index,
            nonvisual.segment,
            nonvisual.excerpt,
            issues,
            context=nonvisual.source_context,
        )
        if located is None or (
            nonvisual.source_context is None
            and excerpt_is_ambiguous(raw, by_index[nonvisual.segment], nonvisual.excerpt)
        ):
            issues.append(
                PlannerIssue("binding_unbound", nonvisual.segment, "Nonvisual evidence is unbound.")
            )
        else:
            represented.add(nonvisual.segment)
            nonvisual_spans.append((located[1], located[2]))
    if payload.coverage_complete is not True:
        issues.append(
            PlannerIssue("segment_uncovered", 0, "Model coverage is missing or incomplete.")
        )
    for segment in segments:
        if segment.index not in represented:
            issues.append(
                PlannerIssue("segment_uncovered", segment.index, "No model coverage evidence.")
            )
    targets: dict[int, tuple[int, int, RequirementKind] | Literal["predicate", "text"]] = {}
    keys: dict[int, RequirementKey] = dict(base_keys)
    display_places: dict[int, tuple[int, int]] = {}
    for index, item in enumerate(payload.requirements):
        if item.kind is not RequirementKind.NEGATIVE or index not in base_keys:
            continue
        start, end = places[index]
        target = item.negative_target
        if isinstance(target, int):
            entity = base_keys.get(target)
            if (
                entity is None
                or not start <= entity[0] < entity[1] <= end
                or _splits_combining_sequence(raw, start, end)
                or _splits_combining_sequence(raw, entity[0], entity[1])
            ):
                issues.append(
                    PlannerIssue(
                        "binding_negative_target_span",
                        item.segment,
                        "The entity target must bind inside its exclusion.",
                        index,
                    )
                )
                del keys[index]
                continue
            if negative_count_conflicts(item):
                # A distinct code: unlike a span miss, only the model's own count fields are
                # wrong, so the one repair may remove them (``negative_scope_baseline``).
                issues.append(
                    PlannerIssue(
                        NEGATIVE_COUNT_ISSUE,
                        item.segment,
                        "A negative that names an entity states only its absence: remove "
                        "count_basis, count_value, count_value_high, count_unit, count_quote and "
                        "count_noun_quote from this item.",
                        index,
                    )
                )
                del keys[index]
                continue
            targets[index] = entity
        elif target in ("predicate", "text"):
            display = negative_display_span(raw, start, end) if target == "text" else None
            segment = by_index[item.segment]
            if _splits_combining_sequence(raw, start, end) or (
                target == "text"
                and (display is None or not segment.start < display[0] < display[1] < segment.end)
            ):
                issues.append(
                    PlannerIssue(
                        "binding_negative_target_span",
                        item.segment,
                        "The typed negative requires an exact, unambiguous source span.",
                        index,
                    )
                )
                del keys[index]
                continue
            if display == (start, end):
                # Keep the paired delimiters in durable source evidence for verification.
                display_places[index] = (start - 1, end + 1)
                base_keys[index] = (start - 1, end + 1, item.kind)
            targets[index] = target
        if index in targets:
            scope = _negative_key(targets[index])
            assert scope is not None
            keys[index] = (*base_keys[index], scope)
    bound: dict[RequirementKey, BoundRequirement] = {}
    first: dict[RequirementKey, int] = {}
    duplicate: dict[int, int] = {}
    bound_items: set[int] = set()
    conflicting_items: set[int] = set()
    for index, item in enumerate(payload.requirements):
        if index not in keys:
            continue
        dependencies = item.depends_on
        if dependencies is not None and any(target not in keys for target in dependencies):
            issues.append(
                PlannerIssue("binding_unbound", item.segment, "Model dependency is unbound.", index)
            )
            continue
        if item.covered_by is not None and any(target not in keys for target in item.covered_by):
            issues.append(
                PlannerIssue(
                    "binding_unbound", item.segment, "Model command carrier is unbound.", index
                )
            )
            continue
        explicit = (
            None
            if dependencies is None
            else tuple(sorted({base_keys[target] for target in dependencies}))
        )
        start, end = display_places.get(index, places[index])
        edit_command = item.requested_edit and item.kind is RequirementKind.EVENT
        change = item.change_kind
        requested_edit = item.requested_edit and not edit_command
        if item.kind is RequirementKind.NEGATIVE:
            requested_edit = requested_edit and change in ALLOWED_NEGATIVE_CHANGE_KINDS
            change = change if requested_edit else None
        value = BoundRequirement(
            by_index[item.segment],
            item.kind,
            start,
            end,
            True,
            explicit_dependencies=explicit,
            binding_evidence="explicit_no_inference"
            if explicit is not None and item.kind in _DEPENDENT_KINDS
            else None,
            change_kind=change,
            requested_edit=requested_edit,
            edit_command=edit_command,
            atomic=item.atomic is True,
            declared_non_atomic=item.atomic is False,
            explicit_carriers=None
            if item.covered_by is None
            else tuple(sorted({keys[target] for target in item.covered_by})),
            negative_target=targets.get(index),
            count_basis=item.count_basis,
        )
        key = keys[index]
        bound_items.add(index)
        if key in bound:
            duplicate[index] = first[key]
            if bound[key] != value:
                conflicting_items.update((index, first[key]))
                same_endpoint = (
                    edit_instruction
                    and item.kind is RequirementKind.ENTITY
                    and {bound[key].change_kind, change}
                    == {ChangeKind.OBJECT_REPLACE, ChangeKind.OBJECT_ADD}
                )
                issues.append(
                    PlannerIssue(
                        "operation_endpoint_conflict"
                        if same_endpoint
                        else "binding_duplicate_conflict",
                        item.segment,
                        "Duplicate model declarations disagree.",
                        index,
                        "operation_destination" if same_endpoint else None,
                        first[key] if same_endpoint else None,
                    )
                )
        else:
            bound[key] = value
            first[key] = index
    # Missing metadata can block admission while the declaration still has an exact carrier.
    # Conflicting duplicates leave both declarations unresolved, including the retained carrier.
    for index, item in enumerate(payload.requirements):
        if (index not in bound_items or index in conflicting_items) and (
            item.negative_target == "text"
            or _declares_text(item.kind, item.change_kind, item.requested_edit)
        ):
            issues.append(_text_unbound(item.segment, index))
    ordered = tuple(sorted(bound.values(), key=_bound_key))
    discharged = (
        _discharged_commands(ordered, order_verdicts, contract_version=payload.contract_version)
        if edit_instruction and not any(issue.blocking for issue in issues)
        else ()
    )
    issues.extend(_scope_issues(original, bound, first, discharged))
    selectors, selector_issues = _bind_source_selectors(
        original,
        payload,
        edit_instruction,
        by_index,
        places,
        {
            index: bound[key]
            for index, key in keys.items()
            if index in bound_items and index not in conflicting_items and index not in duplicate
        },
        nonvisual_spans,
        allow_nonvisual_overlap=allow_nonvisual_selector_overlap,
    )
    issues.extend(selector_issues)
    nonvisual_spans_kept, dropped_nonvisual = _drop_selector_covered_non_visual(
        nonvisual_spans, selectors
    )
    nonvisual_spans = list(nonvisual_spans_kept)
    if edit_instruction and payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
        evidence = [
            span
            for index, span in places.items()
            if index in bound_items
            and index not in conflicting_items
            and payload.requirements[index].atomic is True
        ]
        evidence.extend(nonvisual_spans)
        evidence.extend((selector.start, selector.end) for selector in selectors)
        covered = sorted(evidence)
        for segment in segments:
            runs = _uncovered_runs(raw, segment, covered)
            if runs:
                uncovered_runs.extend((segment.index, start, end) for start, end in runs)
                issues.append(
                    PlannerIssue(
                        "segment_uncovered",
                        segment.index,
                        "Edit segment has undeclared text.",
                        spans=runs,
                    )
                )
    trace = PlannerReplyTrace(
        item_spans=tuple(places.get(index) for index in range(len(payload.requirements))),
        duplicate_of=tuple(duplicate.get(index) for index in range(len(payload.requirements))),
        segment_spans=tuple((item.index, item.start, item.end) for item in segments),
        uncovered=tuple(uncovered_runs),
        source_selectors=selectors,
        non_visual_spans=tuple(nonvisual_spans),
        dropped_non_visual_spans=dropped_nonvisual,
    )
    return (
        ordered,
        tuple(issues),
        tuple((item.segment, item.start, item.end) for item in selectors),
        trace,
    )


_NEGATIVE_COUNT_FIELDS: Final = (
    "count_basis",
    "count_value",
    "count_value_high",
    "count_unit",
    "count_quote",
    "count_noun_quote",
)


def negative_count_conflicts(item: PlannerRequirementItem) -> bool:
    """Whether an entity-targeted negative carries a count other than zero-absence.

    ``count_basis`` is the declaration that a count group is present (the rule before this
    function); a zero total or zero at-most states the same absence the target already states, so
    it is neither a conflict nor read by the binding. Every other group (a positive value, a
    range, an added or removed delta, an ordinal) changes the obligation and is never dropped here.
    """

    if item.count_basis is None:
        return False
    return not (
        item.count_basis in ABSENCE_COUNT_BASES
        and item.count_value == 0
        and item.count_value_high is None
    )


def _without_negative_counts(
    payload: RequirementPlannerPayload, indices: Collection[int]
) -> RequirementPlannerPayload:
    """The reply as it reads once the count fields of the named negatives are cleared."""

    cleared = dict.fromkeys(_NEGATIVE_COUNT_FIELDS)
    rows = tuple(
        row.model_copy(update=cleared) if index in indices else row
        for index, row in enumerate(payload.requirements)
    )
    return payload.model_copy(update={"requirements": rows})


# Protocol-bound: the two refusals of a predicate row that does not hold its whole clause.
_PREDICATE_SCOPE_ISSUES: Final = frozenset({"binding_negative_scope", "binding_duplicate_conflict"})


def _with_completed_predicate_scopes(
    payload: RequirementPlannerPayload, issues: Iterable[PlannerIssue], trace: PlannerReplyTrace
) -> tuple[RequirementPlannerPayload, tuple[int, ...], frozenset[Span]] | None:
    """The reply with one complete row per refused predicate clause, the kept row positions and
    the completed clauses.

    The binding rule admits one unflagged predicate row per clause, naming every entity inside its
    span. A refused clause keeps its first row and gains the participants the rule demands; its
    other rows fold into that one. Structure only (kind, target, flag, spans). ``None`` when no
    row changes or when a clause mixes in a row this rule does not cover (flagged, text or without
    declared participants), so nothing but a participant list is ever completed.
    """

    rows = payload.requirements
    spans = trace.item_spans
    refused = {
        spans[issue.item]
        for issue in issues
        if issue.item is not None and issue.code in _PREDICATE_SCOPE_ISSUES
    }
    clauses: dict[Span, list[int]] = {}
    for index, row in enumerate(rows):
        span = spans[index]
        if span is not None and span in refused and row.kind is RequirementKind.NEGATIVE:
            clauses.setdefault(span, []).append(index)
    folded: dict[int, int] = {}
    participants: dict[int, tuple[int, ...]] = {}
    for (start, end), indices in clauses.items():
        if any(
            rows[index].negative_target != "predicate"
            or rows[index].requested_edit
            or rows[index].change_kind is ChangeKind.TEXT
            or rows[index].depends_on is None
            for index in indices
        ):
            return None
        named = {pointer for index in indices for pointer in rows[index].depends_on or ()}
        named |= {
            index
            for index, row in enumerate(rows)
            if row.kind is RequirementKind.ENTITY
            and (span := spans[index]) is not None
            and start <= span[0]
            and span[1] <= end
        }
        if any(not 0 <= pointer < len(rows) for pointer in named):
            return None
        # Two entity rows on one span are one participant.
        unique = {spans[pointer] or pointer: pointer for pointer in sorted(named, reverse=True)}
        complete = tuple(sorted(unique.values()))
        if len(indices) > 1 or set(rows[indices[0]].depends_on or ()) != set(complete):
            participants[indices[0]] = complete
            folded.update(dict.fromkeys(indices[1:], indices[0]))
    if not participants:
        return None
    kept = tuple(index for index in range(len(rows)) if index not in folded)
    position = {index: place for place, index in enumerate(kept)}
    position.update({index: position[first] for index, first in folded.items()})

    def moved(pointers: tuple[int, ...]) -> tuple[int, ...]:
        # A pointer the reply declared out of range stays out of range and is refused as before.
        return tuple(dict.fromkeys(position.get(pointer, len(rows)) for pointer in pointers))

    requirements = []
    for index in kept:
        row = rows[index]
        updates: dict[str, object] = {}
        depends_on = participants.get(index, row.depends_on)
        for field, pointers in (("depends_on", depends_on), ("covered_by", row.covered_by)):
            if pointers is not None:
                updates[field] = moved(pointers)
        for field, target in (
            ("negative_target", row.negative_target),
            ("relation_anchor", row.relation_anchor),
        ):
            if isinstance(target, int):
                updates[field] = position.get(target, len(rows))
        requirements.append(row.model_copy(update=updates))
    update: dict[str, object] = {"requirements": tuple(requirements)}
    if payload.source_selectors:
        update["source_selectors"] = tuple(
            selector.model_copy(
                update={
                    "edit_carrier": position.get(selector.edit_carrier, len(rows)),
                    "source_target": position.get(selector.source_target, len(rows)),
                    "retained_anchors": moved(selector.retained_anchors),
                }
            )
            for selector in payload.source_selectors
        )
    clause_spans = frozenset(span for index in participants if (span := spans[index]) is not None)
    return payload.model_copy(update=update), kept, clause_spans


def _completed_declarations(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    clauses: frozenset[Span],
    *,
    edit_instruction: bool,
) -> CompletedDeclarations | None:
    """Every declaration of ``payload``, or ``None`` when the binder still refuses the reply.

    Rows (kind, source text, change kind, flags, counts, roles and every binding), non-visual
    spans and the coverage statement; ``repair_changes_selectors`` compares the selectors. Only
    the negation reading of a completed clause is left out: the first reply stated it for a part
    of the clause.
    """

    _, issues, _, trace = _resolve_planner_reply(
        original, payload, edit_instruction=edit_instruction
    )
    places = [span for span in trace.item_spans if span is not None]
    if any(issue.blocking for issue in issues) or len(places) != len(trace.item_spans):
        return None
    reading = dict.fromkeys(("polarity", "negation_quote", "negation_evidence"))
    rows = tuple(
        row.model_copy(update=reading)
        if row.negative_target == "predicate" and span in clauses
        else row
        for row, span in zip(payload.requirements, trace.item_spans, strict=True)
    )
    digest = _planner_declarations_sha256(
        payload.model_copy(update={"requirements": rows}),
        trace.item_spans,
        non_visual_spans=trace.non_visual_spans,
    )
    if digest is None:
        return None
    graph = [digest, sorted(places), sorted(trace.non_visual_spans), payload.coverage_complete]
    return CompletedDeclarations(
        clauses, hashlib.sha256(json.dumps(graph).encode("ascii")).hexdigest()
    )


def _splits_combining_sequence(raw: str, start: int, end: int) -> bool:
    return any(
        0 < offset < len(raw) and unicodedata.category(raw[offset]).startswith("M")
        for offset in (start, end)
    )


def _selector_span(raw: str, segment: PromptSegment, excerpt: str) -> Span | None:
    matches = excerpt_occurrences(raw, segment, excerpt)
    if not excerpt.strip() or len(matches) != 1:
        return None
    ((start, end),) = matches
    if _splits_combining_sequence(raw, start, end):
        return None
    for offset in (start, end):
        if segment.start < offset < segment.end and all(
            char.isalnum() or unicodedata.category(char)[0] == "M"
            for char in raw[offset - 1 : offset + 1]
        ):
            return None
    return start, end


def _alnum_run(raw: str, start: int, end: int) -> Span | None:
    """The part of ``raw[start:end]`` from its first to its last alphanumeric character."""

    first = next((i for i in range(start, end) if raw[i].isalnum()), None)
    if first is None:
        return None
    last = next(i for i in range(end - 1, first - 1, -1) if raw[i].isalnum())
    return first, last + 1


def _uncovered_runs(raw: str, segment: PromptSegment, evidence: Sequence[Span]) -> tuple[Span, ...]:
    """Every gap of the segment that holds an alphanumeric character and no declared span.

    ``evidence`` is sorted by start. A gap is trimmed to its first and last alphanumeric
    character, so the run names the text the reply left out and nothing around it. The rule is
    structural (character class and offsets); no word is read.
    """

    runs: list[Span] = []
    cursor = segment.start
    for start, end in evidence:
        if end <= cursor or start >= segment.end:
            continue
        run = _alnum_run(raw, cursor, max(cursor, start))
        if run is not None:
            runs.append(run)
        cursor = min(segment.end, max(cursor, end))
    tail = _alnum_run(raw, cursor, segment.end)
    if tail is not None:
        runs.append(tail)
    return tuple(runs)


def _has_uncovered_material(raw: str, segment: PromptSegment, evidence: Sequence[Span]) -> bool:
    return bool(_uncovered_runs(raw, segment, evidence))


def _selector_overlap(a: Span, b: Span) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _span_within(inner: Span, outer: Span) -> bool:
    """Whether a non-empty ``inner`` span lies fully inside ``outer`` (equality counts)."""

    return outer[0] <= inner[0] < inner[1] <= outer[1]


def _drop_selector_covered_non_visual(
    nonvisual: Sequence[Span], selectors: Sequence[BoundSourceSelector]
) -> tuple[tuple[Span, ...], tuple[Span, ...]]:
    """Split ``non_visual`` spans into kept and fully selector-covered (dropped) ones.

    A selector already covers its own letters, so a non_visual row fully inside one is a
    redundant second declaration of the same text and carries no obligation. Partial overlaps
    never reach here as droppable: the binder refuses them, or the repair path recovers them.
    """

    spans = [(item.start, item.end) for item in selectors]
    kept: list[Span] = []
    dropped: list[Span] = []
    for other in nonvisual:
        (dropped if any(_span_within(other, span) for span in spans) else kept).append(other)
    return tuple(kept), tuple(dropped)


def _selector_destinations(payload: RequirementPlannerPayload, source: int) -> frozenset[int]:
    rows = payload.requirements
    return frozenset(
        target
        for row in rows
        if row.change_kind is ChangeKind.OBJECT_REPLACE
        and row.kind in (RequirementKind.RELATION, RequirementKind.EVENT)
        and source in (row.depends_on or ())
        for target in row.depends_on or ()
        if 0 <= target < len(rows)
        and rows[target].kind is RequirementKind.ENTITY
        and rows[target].change_kind is ChangeKind.OBJECT_ADD
    )


def _declared_selector_count(
    raw: str, carrier: PlannerRequirementItem, bound: BoundRequirement
) -> int | None:
    if (
        carrier.kind is not RequirementKind.COUNT
        or carrier.change_kind is not ChangeKind.OBJECT_REMOVE
        or carrier.count_basis != "removed"
        or carrier.count_value is None
        or carrier.count_value <= 0
        or carrier.count_unit != "single"
        or carrier.count_quote is None
        or carrier.count_noun_quote is None
    ):
        return None
    excerpt = raw[bound.start : bound.end]
    return (
        carrier.count_value
        if all(
            len(nfc_occurrences(excerpt, quote)) == 1
            for quote in (carrier.count_quote, carrier.count_noun_quote)
        )
        else None
    )


def _bind_source_selectors(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    edit_instruction: bool,
    segments: Mapping[int, PromptSegment],
    places: Mapping[int, Span],
    bound: Mapping[int, BoundRequirement],
    nonvisual: Sequence[Span],
    *,
    allow_nonvisual_overlap: bool = False,
) -> tuple[tuple[BoundSourceSelector, ...], tuple[PlannerIssue, ...]]:
    proposals = payload.source_selectors or ()
    if not proposals:
        return (), ()
    raw = original.raw_content
    rows = payload.requirements
    targets = {
        (row.negative_target, index)
        for index, row in enumerate(rows)
        if type(row.negative_target) is int
    }
    edited = (
        {target for target, _ in targets}
        | {
            index
            for index, row in enumerate(rows)
            if row.kind is RequirementKind.ENTITY
            and row.change_kind in {ChangeKind.OBJECT_ADD, ChangeKind.OBJECT_REPLACE}
        }
        | {item.source_target for item in proposals}
        | {
            target
            for row in rows
            if row.kind is RequirementKind.COUNT and row.change_kind is ChangeKind.OBJECT_REMOVE
            for target in row.depends_on or ()
        }
    )
    selected: list[BoundSourceSelector] = []
    issues: list[PlannerIssue] = []
    span_chars = 0
    for index, selector in enumerate(proposals):
        carrier = selector.edit_carrier
        target = selector.source_target
        anchors = set(selector.retained_anchors)
        issue = PlannerIssue(
            "binding_selector_scope",
            selector.segment,
            "Source selector scope is unbound.",
            carrier if carrier < len(rows) else None,
            "selector",
            target,
            selector_index=index,
        )
        if target not in bound:
            issues.append(
                replace(issue, code="binding_selector_target_missing", role="source_target")
            )
            continue
        if (
            not edit_instruction
            or carrier not in bound
            or bound[carrier].segment.index != selector.segment
        ):
            issues.append(replace(issue, role="edit_carrier"))
            continue
        op = rows[carrier]
        # Structural proof for comparison and repair. The ledger independently checks
        # whether the declared value can be admitted as an effective removal count.
        count = _declared_selector_count(raw, op, bound[carrier])
        destinations = (
            _selector_destinations(payload, target)
            if op.change_kind is ChangeKind.OBJECT_REPLACE
            else frozenset()
        )
        if (
            rows[target].kind is not RequirementKind.ENTITY
            or op.depends_on != (target,)
            or not all(bound[i].atomic for i in (carrier, target))
            or any(peer != carrier for other, peer in targets if other == target)
            or any(
                other.source_target == target and other.edit_carrier != carrier
                for other in proposals
            )
            or not (
                (
                    op.kind is RequirementKind.NEGATIVE
                    and bound[carrier].requested_edit
                    and op.negative_target == target
                    and (
                        op.change_kind is ChangeKind.OBJECT_REMOVE
                        or (len(destinations) == 1 and destinations <= bound.keys())
                    )
                )
                or (
                    count is not None
                    and op.negative_target == "none"
                    and any(
                        row.requested_edit and carrier in (row.covered_by or ())
                        for row in rows
                        if row.kind is RequirementKind.EVENT
                    )
                )
            )
        ):
            issues.append(
                replace(issue, code="binding_selector_target_conflict", role="source_target")
            )
            continue
        if (
            len(anchors) != len(selector.retained_anchors)
            or not anchors <= bound.keys()
            or anchors & edited
            or any(
                rows[i].kind is not RequirementKind.ENTITY or not bound[i].atomic for i in anchors
            )
        ):
            issues.append(replace(issue, role="retained_anchor"))
            continue
        segment = segments[selector.segment]
        span = _selector_span(raw, segment, selector.excerpt)
        if (
            span is not None
            and selector.source_context is not None
            and (
                contextual_excerpt_occurrences(
                    raw, segment, selector.excerpt, *selector.source_context
                )
                != (span,)
            )
        ):
            span = None
        if span is None:
            issues.append(issue)
            continue
        conflict = next(
            (
                peer
                for peer, other in places.items()
                if _selector_overlap(span, other)
                and not (peer in anchors and _span_within(other, span))
                and not (
                    span == other
                    and rows[peer].kind is RequirementKind.RELATION
                    and rows[peer].depends_on
                    and destinations.intersection(rows[peer].depends_on or ())
                    and set(rows[peer].depends_on or ()) <= anchors | destinations
                )
            ),
            None,
        )
        start, end = span
        span_chars += end - start
        if conflict is not None:
            issues.append(replace(issue, role="final_dependent", dependent_item=conflict))
            continue
        if span_chars > MAX_SOURCE_SELECTOR_CHARACTERS or any(
            _selector_overlap(span, (item.start, item.end)) for item in selected
        ):
            issues.append(issue)
            continue
        if not allow_nonvisual_overlap:
            # A row fully inside the selector is dropped by the resolver, not refused.
            nonvisual_overlaps = tuple(
                other
                for other in nonvisual
                if _selector_overlap(span, other) and not _span_within(other, span)
            )
            if nonvisual_overlaps:
                issues.append(
                    replace(
                        issue,
                        detail=_SELECTOR_NONVISUAL_OVERLAP_DETAIL,
                        spans=nonvisual_overlaps,
                    )
                )
                continue
        selected.append(
            BoundSourceSelector(
                segment=selector.segment,
                start=start,
                end=end,
                excerpt=raw[start:end],
                edit_carrier=_bound_requirement_id(original, bound[carrier]),
                source_target=_bound_requirement_id(original, bound[target]),
                retained_anchors=tuple(
                    sorted(_bound_requirement_id(original, bound[i]) for i in anchors)
                ),
                remove_count=count,
            )
        )
    # Detect omitted material between declarations on selector-bearing segments in pre-v16
    # replies; v16 validates edit-segment coverage directly via ``segment_uncovered`` while
    # preserving valid selectors so repair remains eligible.
    if payload.contract_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
        for admitted in selected:
            segment = segments[admitted.segment]
            evidence = sorted(
                [*places.values(), *nonvisual, *((item.start, item.end) for item in selected)]
            )
            if _has_uncovered_material(raw, segment, evidence):
                issues.append(
                    PlannerIssue(
                        "binding_selector_scope",
                        admitted.segment,
                        "Selector segment has undeclared text.",
                        role="selector",
                        selector_index=next(
                            index
                            for index, item in enumerate(proposals)
                            if item.segment == admitted.segment
                        ),
                    )
                )
    return (() if issues else tuple(sorted(selected, key=lambda item: item.start))), tuple(issues)


def _validate_stored_selectors(
    ledger: RequirementLedger, by_id: Mapping[str, LedgerRequirement]
) -> None:
    if ledger.edit_job is None or ledger.planner_payload_version not in SELECTOR_PAYLOAD_VERSIONS:
        raise ValueError("source selectors require a current edit ledger")
    replacements = replacement_bindings(ledger)
    touched = {
        item.negative_target for item in ledger.requirements if item.negative_target is not None
    }
    touched.update(item.source_target for item in ledger.source_selectors)
    touched.update(
        target
        for row in ledger.requirements
        if row.kind is RequirementKind.COUNT and row.change_kind is ChangeKind.OBJECT_REMOVE
        for target in row.depends_on
    )
    end = 0
    span_chars = 0
    carriers: dict[str, str] = {}
    for selector in ledger.source_selectors:
        carrier = by_id.get(selector.edit_carrier)
        target = by_id.get(selector.source_target)
        anchors = set(selector.retained_anchors)
        span_chars += len(selector.excerpt)
        if (
            selector.start < end
            or selector.end - selector.start != len(selector.excerpt)
            or span_chars > MAX_SOURCE_SELECTOR_CHARACTERS
            or carrier is None
            or target is None
            or carrier.model_atomic is not True
            or target.model_atomic is not True
            or target.kind is not RequirementKind.ENTITY
            or carrier.depends_on != (target.id,)
            or carriers.setdefault(target.id, carrier.id) != carrier.id
            or not anchors <= by_id.keys()
            or anchors & touched
            or len(anchors) != len(selector.retained_anchors)
            or any(
                by_id[i].kind is not RequirementKind.ENTITY
                or by_id[i].model_atomic is not True
                or by_id[i].change_kind in {ChangeKind.OBJECT_ADD, ChangeKind.OBJECT_REPLACE}
                for i in anchors
            )
        ):
            raise ValueError("source selector evidence is inconsistent")
        if selector.remove_count is not None:
            if (
                carrier.kind is not RequirementKind.COUNT
                or carrier.change_kind is not ChangeKind.OBJECT_REMOVE
            ):
                raise ValueError("count selector has no counted edit carrier")
        elif (
            not carrier.requested_edit
            or carrier.negative_target != target.id
            or not (
                carrier.change_kind is ChangeKind.OBJECT_REMOVE
                or (
                    carrier.change_kind is ChangeKind.OBJECT_REPLACE
                    and not replacements.unresolved
                    and replacements.sources.get(carrier.id) == target.id
                )
            )
        ):
            raise ValueError("source selector has no authorized edit carrier")
        end = selector.end


def _scope_issues(
    original: PromptEnvelope,
    bound: Mapping[RequirementKey, BoundRequirement],
    first: Mapping[RequirementKey, int],
    discharged: Sequence[BoundRequirement],
) -> tuple[PlannerIssue, ...]:
    ids = {key: _bound_requirement_id(original, item) for key, item in bound.items()}
    # A model dependency or entity target that names a typed negative, or an item the binder
    # already refused, has no carrier key here; the reply is refused as unbound, never read blind.
    unbound_keys = {
        key
        for key, item in bound.items()
        if any(dep not in ids for dep in item.explicit_dependencies or ())
        or any(carrier not in bound for carrier in item.explicit_carriers or ())
        or (isinstance(item.negative_target, tuple) and item.negative_target not in ids)
    }
    unbound = tuple(
        PlannerIssue(
            "binding_unbound", item.segment.index, "Model dependency is unbound.", first[key]
        )
        for key, item in bound.items()
        if key in unbound_keys
    )
    # An order's covered removal establishes which participant is consumed. Leave all
    # other edges visible to the scope check, including dependencies of retained rows.
    covered_targets = {
        _bound_key(command): {
            ids[target]
            for key in command.explicit_carriers or ()
            if (carrier := bound[key]).requested_edit
            and isinstance(target := carrier.negative_target, tuple)
            and target in ids
        }
        for command in discharged
        if _bound_key(command) not in unbound_keys
    }
    rows = []
    for key, item in bound.items():
        if key in unbound_keys:
            # Refused above; the fold still runs over every row that resolves, so an ambiguous
            # negative scope stays reported beside the unbound row (it is not hidden by it).
            continue
        row = _bound_carrier_row(item, ids[key], ids)
        if targets := covered_targets.get(key):
            row = row._replace(
                depends_on=tuple(dep for dep in row.depends_on if dep not in targets)
            )
        rows.append((row, item.change_kind))
    _, conflicts = negative_scope_fold(
        _strip_covered_swap_sources(rows),
        include_edit_targets=True,
    )
    return unbound + tuple(
        PlannerIssue(
            "binding_negative_scope",
            item.segment.index,
            # Rendered into the one repair prompt: name the rule the row broke.
            "One clause is one predicate row, and its depends_on lists every entity row whose "
            "excerpt lies inside the clause."
            if item.negative_target == "predicate"
            else "Negative scope is ambiguous.",
            first[key],
        )
        for key, item in bound.items()
        if ids[key] in conflicts
    )


def _bound_carrier_row(
    item: BoundRequirement, identifier: str, ids: Mapping[RequirementKey, str]
) -> CarrierRow:
    target = item.negative_target
    return CarrierRow(
        identifier,
        item.kind,
        item.start,
        item.end,
        tuple(ids[key] for key in item.explicit_dependencies or ()),
        item.requested_edit,
        ids[target] if isinstance(target, tuple) else target,
    )


def _locate(
    raw: str,
    by_index: Mapping[int, PromptSegment],
    index: int,
    excerpt: str,
    issues: list[PlannerIssue],
    item: int | None = None,
    *,
    exact: bool = True,
    context: tuple[str, str] | None = None,
) -> tuple[PromptSegment, int, int] | None:
    segment = by_index.get(index)
    if segment is None or segment.declared_kind is not None:
        issues.append(PlannerIssue("segment_invalid", index, excerpt, item))
        return None
    if context is not None:
        matches = contextual_excerpt_occurrences(raw, segment, excerpt, *context)
        if len(matches) == 1:
            start, end = matches[0]
            return segment, start, end
        code: PlannerIssueCode = "binding_ambiguous" if matches else "excerpt_not_found"
        issues.append(PlannerIssue(code, index, "Contextual quote is unresolved.", item))
        return None
    located = locate_excerpt(raw, segment, excerpt, prefer_exact=exact)
    if located is None:
        issues.append(PlannerIssue("excerpt_not_found", index, excerpt, item))
        return None
    return segment, located[0], located[1]


@dataclass(frozen=True, slots=True)
class _PlannerAdmission:
    original: PromptEnvelope
    payload: RequirementPlannerPayload
    edit_instruction: bool
    order_verdicts: OrderCheckVerdicts | None
    bound: tuple[BoundRequirement, ...]
    requirements: tuple[BoundRequirement, ...]
    issues: tuple[PlannerIssue, ...]
    trace: PlannerReplyTrace
    folded: tuple[FoldedFragment, ...]


def _prepare_planner_admission(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    edit_instruction: bool,
    order_verdicts: OrderCheckVerdicts | None,
    *,
    fold_edit: bool = True,
) -> _PlannerAdmission:
    bound, issues, credited, trace = _resolve_planner_reply(
        original, payload, edit_instruction=edit_instruction, order_verdicts=order_verdicts
    )
    requirements = bound
    folded: tuple[FoldedFragment, ...] = ()
    if edit_instruction:
        if fold_edit and not any(issue.blocking for issue in issues):
            requirements, _, folded = _fold_edit_fragments(
                original,
                requirements,
                credited,
                order_verdicts=order_verdicts,
                contract_version=payload.contract_version,
            )
        if not any(issue.blocking and issue.code.startswith("binding_") for issue in issues):
            issues += _planner_operation_issues(original, payload, requirements, folded, trace)
    return _PlannerAdmission(
        original,
        payload,
        edit_instruction,
        order_verdicts,
        bound,
        requirements,
        issues,
        trace,
        folded,
    )


def _planner_operation_issues(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    requirements: tuple[BoundRequirement, ...],
    folded: tuple[FoldedFragment, ...],
    trace: PlannerReplyTrace,
) -> tuple[PlannerIssue, ...]:
    rows = _mint_requirements(original, requirements, ExtractionMethod.STRUCTURED, None)
    row_by_key = {
        (row.source.start, row.source.end, row.kind): row.id
        for row in rows
        if row.source.start is not None and row.source.end is not None
    }
    count_removals = frozenset(
        row_by_key[(req.start, req.end, req.kind)]
        for req in requirements
        if req.kind is RequirementKind.COUNT
        and req.change_kind is ChangeKind.OBJECT_REMOVE
        and req.count_basis == "removed"
        and req.explicit_dependencies
        and (req.start, req.end, req.kind) in row_by_key
    )
    facts = _operation_facts(rows, folded, payload.contract_version, count_removals=count_removals)
    if not facts.problems:
        return ()
    coordinates = {
        (span, row.kind): index
        for index, (span, row) in enumerate(
            zip(trace.item_spans, payload.requirements, strict=True)
        )
        if span is not None and trace.duplicate_of[index] is None
    }
    positions = {
        row.id: coordinates.get(((row.source.start, row.source.end), row.kind))
        for row in rows
        if row.source.start is not None and row.source.end is not None
    }
    issues = []
    for problem in facts.problems:
        item = positions.get(problem.row_id) if problem.row_id is not None else None
        related = positions.get(problem.related_id) if problem.related_id is not None else None
        issues.append(
            PlannerIssue(
                problem.code,
                payload.requirements[item].segment if item is not None else 0,
                "The declared edit does not have complete, distinct operation bindings.",
                item,
                problem.role,
                related,
            )
        )
    return tuple(issues)


@dataclass(frozen=True, slots=True)
class PlannerReplyAnalysis:
    """One resolution of a planner reply: its bound items, its issues and its recorded detail."""

    bound: tuple[BoundRequirement, ...]
    issues: tuple[PlannerIssue, ...]
    detail: PlannerAttemptDetail
    _admission: _PlannerAdmission

    @property
    def source_spans(self) -> tuple[Span | None, ...]:
        return self._admission.trace.item_spans

    def declared_requirements(self) -> tuple[LedgerRequirement, ...]:
        """Exact bound rows including commands discharged by the edit fold."""
        return _mint_requirements(
            self._admission.original, self.bound, ExtractionMethod.STRUCTURED, None
        )

    @property
    def outcome(self) -> PlannerAttemptOutcome:
        """The attempt outcome: a cut detail is a domain failure, never a trusted plan."""

        if self.detail.truncation is not None:
            return PlannerAttemptOutcome.DOMAIN_FAILURE
        if any(item.blocking for item in self.issues):
            return PlannerAttemptOutcome.INCOMPLETE_COVERAGE
        return PlannerAttemptOutcome.SUCCEEDED

    def evidence_fields(self) -> dict[str, Any]:
        """The ``PlannerAttemptEvidence`` fields this analysis owns (counters and detail)."""

        return {
            "unmatched_excerpt_count": sum(
                item.code in {"excerpt_not_found", "segment_invalid"} for item in self.issues
            ),
            # Legacy counter: only the retired ``words_uncovered`` issue feeds it, so it stays 0 for
            # a payload-v6 reply (stored evidence pins this rule). The real measure of undeclared
            # text is ``detail.uncovered`` / ``detail.uncovered_count``.
            "uncovered_word_segment_count": sum(
                item.code == "words_uncovered" for item in self.issues
            ),
            "detail": self.detail,
        }


def analyse_planner_reply(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    edit_instruction: bool = False,
    order_verdicts: OrderCheckVerdicts | None = None,
) -> PlannerReplyAnalysis:
    """Resolve a planner reply once and record where each finding sits (offsets, no text).

    Every attempt that parses a payload builds its detail here, so no provider path can mint a
    parsed attempt with an empty record. A span outside the prompt is an internal defect and
    raises; a bound overrun is recorded as ``truncation`` and the outcome becomes a domain failure.
    """

    admission = _prepare_planner_admission(original, payload, edit_instruction, order_verdicts)
    bound, issues, trace = admission.bound, admission.issues, admission.trace
    raw = original.raw_content
    segment_spans = {index: (start, end) for index, start, end in trace.segment_spans}
    items: list[PlannerDetailItem] = []
    for index, requirement in enumerate(payload.requirements):
        span = trace.item_spans[index]
        located: dict[str, Any] = (
            {"start": span[0], "end": span[1]}
            if span is not None
            else {
                "excerpt_length": len(requirement.excerpt),
                "excerpt_sha256": hashlib.sha256(requirement.excerpt.encode("utf-8")).hexdigest(),
            }
        )
        items.append(
            PlannerDetailItem(
                index=index,
                segment=requirement.segment,
                kind=requirement.kind,
                change_kind=requirement.change_kind,
                requested_edit=requirement.requested_edit,
                depends_on=(
                    None
                    if requirement.depends_on is None
                    else tuple(sorted(set(requirement.depends_on)))
                ),
                covered_by=requirement.covered_by,
                negative_target=requirement.negative_target,
                duplicate_of=trace.duplicate_of[index],
                **located,
            )
        )
    entries: list[PlannerDetailIssue] = []
    for issue in issues:
        span = None
        if issue.code == "segment_uncovered" and issue.spans:
            # The extent of the undeclared text; the runs themselves are in ``uncovered``.
            span = (issue.spans[0][0], issue.spans[-1][1])
        elif issue.code in {"segment_uncovered", "segment_not_atomic"}:
            span = segment_spans.get(issue.segment)
        elif issue.item is not None and issue.item < len(trace.item_spans):
            span = trace.item_spans[issue.item]
        entries.append(
            PlannerDetailIssue(
                code=issue.code,
                blocking=issue.blocking,
                item=issue.item,
                segment=issue.segment,
                start=None if span is None else span[0],
                end=None if span is None else span[1],
                role=issue.role,
                target_item=issue.target_item,
                dependent_item=issue.dependent_item,
                selector_index=issue.selector_index,
            )
        )
    entries.sort(key=PlannerDetailIssue.sort_key)
    runs = [
        PlannerDetailUncovered(
            # One model-declared uncovered obligation; no prose measurement.
            segment=segment,
            start=start,
            end=end,
            units=1,
        )
        for segment, start, end in sorted(trace.uncovered)
    ]
    for span_start, span_end in (
        *(item for item in trace.item_spans if item is not None),
        *((start, end) for _, start, end in trace.uncovered),
        *trace.dropped_non_visual_spans,
    ):
        if not 0 <= span_start < span_end <= len(raw):
            raise ValueError("planner detail span lies outside the prompt")
    cut = PlannerDetailTruncation.model_construct(
        omitted_items=max(0, len(items) - DETAIL_MAX_ITEMS),
        omitted_issues=max(0, len(entries) - DETAIL_MAX_ISSUES),
        omitted_uncovered=max(0, len(runs) - DETAIL_MAX_UNCOVERED),
    )
    truncated = bool(cut.omitted_items or cut.omitted_issues or cut.omitted_uncovered)
    detail = PlannerAttemptDetail(
        items=tuple(items[:DETAIL_MAX_ITEMS]),
        issues=tuple(entries[:DETAIL_MAX_ISSUES]),
        uncovered=tuple(runs[:DETAIL_MAX_UNCOVERED]),
        dropped_non_visual=tuple(
            PlannerDetailSpan(start=start, end=end)
            for start, end in sorted(set(trace.dropped_non_visual_spans))
        ),
        item_count=len(items),
        issue_count=len(entries),
        blocking_issue_count=sum(item.blocking for item in entries),
        uncovered_count=len(runs),
        entity_negative_target_count=(
            sum(isinstance(item.negative_target, int) for item in items)
            if payload.contract_version in TYPED_NEGATIVE_PAYLOAD_VERSIONS
            else None
        ),
        truncation=(
            PlannerDetailTruncation(
                omitted_items=cut.omitted_items,
                omitted_issues=cut.omitted_issues,
                omitted_uncovered=cut.omitted_uncovered,
            )
            if truncated
            else None
        ),
    )
    return PlannerReplyAnalysis(bound=bound, issues=issues, detail=detail, _admission=admission)


def require_attempt_evidence(attempt: PlannerAttemptEvidence) -> None:
    """Refuse a parsed-outcome attempt that has neither detail nor a closed reason for none.

    Called where an attempt is written and again where the job record is built, so an attempt
    whose evidence a code path forgot cannot reach a record as an empty success.
    """

    if (
        attempt.outcome in _PARSED_OUTCOMES
        and attempt.detail is None
        and attempt.no_detail_reason is None
    ):
        raise PlannerEvidenceIncompleteError(
            f"planner attempt {attempt.attempt.value}/{attempt.outcome.value} has no detail"
        )


def unparsed_domain_reason(outcome: PlannerAttemptOutcome) -> NoDetailReason | None:
    """The closed reason of a provider-reported outcome that never produced a payload.

    A provider error carries its own outcome; one that names a parsed outcome (a domain failure,
    or a synthetic coverage result) parsed nothing here, so it owes a reason instead of detail.
    """

    return "provider_reported" if outcome in _PARSED_OUTCOMES else None


def _declares_text(kind: object, change_kind: object, requested_edit: object) -> bool:
    return change_kind == ChangeKind.TEXT and not (
        kind == RequirementKind.NEGATIVE and requested_edit is False
    )


def _text_unbound(segment: int, item: int) -> PlannerIssue:
    return PlannerIssue("text_unbound", segment, "A text item did not bind to the prompt.", item)


CarrierKey = tuple[str, int, int, Polarity]


def _carrier_keys(
    raw: str,
    items: Iterable[
        tuple[str, int, int, RequirementKind, ChangeKind | None, bool, str | None, str | None]
    ],
) -> frozenset[CarrierKey]:
    """Join the visible text spans identified by the bound rows."""

    pieces: list[CarrierPiece] = []
    for segment, start, end, kind, change_kind, flagged, identity, negative_target in items:
        role = carrier_role(
            kind=kind,
            change_kind=change_kind,
            requested_edit=flagged,
            negative_target=negative_target,
        )
        if negative_target == "text":
            display = negative_display_span(raw, start, end)
            if display is None:
                continue
            start, end = display
        if role == "present" or role == "absent":
            pieces.append(CarrierPiece(segment, start, end, role, identity))
    return frozenset(
        (found.segment, found.start, found.end, found.polarity)
        for found in join_carriers(raw, pieces)
    )


class TextBaseline(NamedTuple):
    """Immutable text evidence: the first reply's carriers and unresolved declarations.

    A malformed plan can add unresolved evidence without establishing any bound carriers.
    Each fingerprint has one entry per occurrence in a reply, independent of reply order.
    """

    carriers: frozenset[CarrierKey] | None
    unresolved: frozenset[tuple[str, int]]

    def include(self, later: TextBaseline | None) -> TextBaseline:
        if later is None:
            return self
        return TextBaseline(self.carriers, self.unresolved | later.unresolved)


def _unresolved_text_items(
    items: Iterable[tuple[object, object, object, object]],
) -> frozenset[tuple[str, int]]:
    counts: Counter[str] = Counter()
    for item in items:
        # Internal evidence identity only. A matching fingerprint never authorizes a binding.
        encoded = json.dumps(item, sort_keys=True).encode("ascii")
        counts[hashlib.sha256(encoded).hexdigest()] += 1
    return frozenset(
        (digest, ordinal) for digest, count in counts.items() for ordinal in range(count)
    )


def unreadable_text_baseline(raw_plan: object) -> TextBaseline | None:
    """Count explicit text tags in an already bounded object that failed the strict decoder."""

    requirements = raw_plan.get("requirements") if isinstance(raw_plan, dict) else None
    if not isinstance(requirements, list):
        return None
    unresolved = _unresolved_text_items(
        (row.get("segment"), row.get("kind"), row.get("requested_edit", False), row.get("excerpt"))
        for row in requirements
        if isinstance(row, dict)
        and not (
            row.get("kind") == RequirementKind.NEGATIVE and row.get("negative_target") == "text"
        )
        and _declares_text(
            row.get("kind"), row.get("change_kind"), row.get("requested_edit", False)
        )
    )
    return TextBaseline(None, unresolved) if unresolved else None


def text_baseline(
    original: PromptEnvelope, payload: RequirementPlannerPayload | None
) -> TextBaseline | None:
    """The text baseline of a reply, read through the ledger's own binding.

    None (no readable reply or no plan) has no baseline: a repair after it is held to nothing
    (a recorded residual shared with R-259), while an empty set is a readable reply without text.
    """

    if payload is None:
        return None
    bound, issues = resolve_planner_payload(original, payload)
    carriers = _carrier_keys(
        original.raw_content,
        (
            (
                item.segment.locator,
                item.start,
                item.end,
                item.kind,
                item.change_kind,
                item.requested_edit,
                None,
                "text" if item.negative_target == "text" else None,
            )
            for item in bound
            if item.provider_authored
        ),
    )
    unresolved_items = (
        payload.requirements[issue.item]
        for issue in issues
        if issue.code == "text_unbound" and issue.item is not None
    )
    return TextBaseline(
        carriers,
        _unresolved_text_items(
            (item.segment, item.kind, item.requested_edit, item.excerpt)
            for item in unresolved_items
        ),
    )


def text_carrier_spans(
    original: PromptEnvelope, payload: RequirementPlannerPayload | None
) -> frozenset[CarrierKey] | None:
    """The joined text carrier spans of a reply (``text_baseline`` without the unbound count)."""

    baseline = text_baseline(original, payload)
    return None if baseline is None else baseline.carriers


def carry_unbound_text(
    ledger: RequirementLedger, baseline: TextBaseline | None
) -> RequirementLedger:
    """The repaired ledger with at least the first reply's unbound text count.

    The count is a negative fact about the job's text: a repair reply that leaves out the item
    the first reply could not bind must still read "a text was asked and could not be bound".
    """

    if baseline is None or ledger.unbound_text_items >= len(baseline.unresolved):
        return ledger
    return ledger.model_copy(update={"unbound_text_items": len(baseline.unresolved)})


def repair_changes_text(
    first: TextBaseline | None,
    original: PromptEnvelope,
    requirements: Iterable[LedgerRequirement],
    *,
    supplied_negative_ids: Collection[str] = (),
) -> bool:
    """True when a repaired ledger's text carriers differ from the first reply's.

    Added, moved, widened, re-polarised or dropped: a repair may keep the texts the first reply
    named, never change what the image is checked for. ``first`` None (no baseline) holds nothing.
    """

    if first is None or first.carriers is None:
        return False
    rows = tuple(
        (
            item.source.locator.rpartition("[")[0],
            item.source.start,
            item.source.end,
            item.kind,
            item.change_kind,
            item.requested_edit,
            item.id,
            item.negative_target,
        )
        for item in requirements
        if item.source.start is not None and item.source.end is not None
    )
    repaired = _carrier_keys(original.raw_content, rows)
    # A newly declared or newly typed negative may add its own text carrier.
    supplied = _carrier_keys(
        original.raw_content, (row for row in rows if row[6] in supplied_negative_ids)
    )
    return repaired != first.carriers | supplied


def flagged_negative_spans(
    original: PromptEnvelope, payload: RequirementPlannerPayload | None
) -> frozenset[tuple[int, int]]:
    """The source spans of the payload's negative items that carry ``requested_edit``.

    Read through the same binding as a ledger (``resolve_planner_payload``), so a flag that
    binding would demote or refuse is not counted. None (no readable reply or no plan) has none.
    """

    if payload is None:
        return frozenset()
    bound, _ = resolve_planner_payload(original, payload)
    return frozenset(
        (item.start, item.end)
        for item in bound
        if item.provider_authored and item.kind is RequirementKind.NEGATIVE and item.requested_edit
    )


def flagged_event_spans(
    original: PromptEnvelope, payload: RequirementPlannerPayload | None
) -> frozenset[tuple[int, int]]:
    """The source spans of the payload's event items that carry ``edit_command``.

    Read through the same binding as a ledger, like ``flagged_negative_spans``. None (no readable
    reply or no plan) has none.
    """

    if payload is None:
        return frozenset()
    bound, _ = resolve_planner_payload(original, payload)
    return frozenset(
        (item.start, item.end)
        for item in bound
        if item.provider_authored and item.kind is RequirementKind.EVENT and item.edit_command
    )


def repair_raises_edit_command(
    flagged: frozenset[tuple[int, int]], folded: Iterable[FoldedFragment]
) -> bool:
    """True when a repaired ledger folds on an event flag the first reply did not set.

    ``edit_verb_event`` drops a flagged event, so a dropped event outside every first-reply
    flagged span means the repair turned the flag on (decision 561), the same hold as the edit
    flag of a negative. ``edit_connective`` rests on a flagged event it does not drop (the order
    naming the taken or added object), so any connective fold with no first-reply flagged event
    at all is a raise (decision 568; conservative, a miss ends in review, never in a fold).
    ``flagged`` is empty when the first reply was unreadable or had no plan.
    """

    return any(
        (
            fragment.reason == "edit_verb_event"
            and not any(start <= fragment.start and fragment.end <= end for start, end in flagged)
        )
        or (fragment.reason == "edit_connective" and not flagged)
        for fragment in folded
    )


def repair_raises_edit_flag(
    flagged: frozenset[tuple[int, int]], requirements: Iterable[LedgerRequirement]
) -> bool:
    """True when a repaired requirement carries the edit flag outside every first-reply span.

    The one hold every repair of a model reply goes through (F-REMOVAL; the planner service and
    the merged-VLM service share it): a repair may keep a flag the first reply set, on the same
    span or a narrower one inside it, and may never turn one on. ``flagged`` is empty when the
    first reply was unreadable or had no plan, so then no flag may appear at all.
    """

    return any(
        item.requested_edit
        and not any(
            item.source.start is not None
            and item.source.end is not None
            and start <= item.source.start
            and item.source.end <= end
            for start, end in flagged
        )
        for item in requirements
    )


@dataclass(frozen=True, slots=True)
class ReplacementBindings:
    """Binding of each connected row, including claims with no retained endpoint."""

    sources: dict[str, str | None]
    unresolved: bool


@dataclass(frozen=True, slots=True)
class OperationProblem:
    code: OperationIssueCode | Literal["operation_removal_carrier_missing"]
    row_id: str | None
    role: OperationIssueRole
    related_id: str | None = None


@dataclass(frozen=True, slots=True)
class OperationFacts:
    replacements: ReplacementBindings
    attribute_targets: dict[str, str]
    problems: tuple[OperationProblem, ...]


def _ledger_removed_count_ids(ledger: RequirementLedger) -> frozenset[str]:
    removed: set[str] = {
        claim.requirement_id for claim in ledger.bound_edit_counts if claim.basis == "removed"
    }
    removed.update(
        selector.edit_carrier
        for selector in ledger.source_selectors
        if selector.remove_count is not None
    )
    if (
        ledger.planner_payload_version in {"3", "4", "5", None}
        and not ledger.bound_edit_counts
        and ledger.language_fields is None
    ):
        removed.update(
            row.id
            for row in ledger.requirements
            if row.kind is RequirementKind.COUNT
            and row.change_kind is ChangeKind.OBJECT_REMOVE
            and row.depends_on
        )
    return frozenset(removed)


def operation_facts(ledger: RequirementLedger, *, edit_instruction: bool = False) -> OperationFacts:
    """Check a current or reused ledger when it is about to authorize an edit."""
    if (
        (ledger.edit_job is None and not edit_instruction)
        or ledger.status is not LedgerStatus.COMPLETE
        or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
        or ledger.upgraded_from_version is not None
        or all(
            row.source.extraction_method is ExtractionMethod.STRUCTURED
            for row in ledger.requirements
        )
    ):
        return OperationFacts(ReplacementBindings({}, False), {}, ())
    return _operation_facts(
        ledger.requirements,
        ledger.folded_fragments,
        ledger.planner_payload_version,
        count_removals=_ledger_removed_count_ids(ledger),
    )


def replacement_bindings(ledger: RequirementLedger) -> ReplacementBindings:
    return operation_facts(ledger).replacements


def _operation_facts(
    requirements: Sequence[LedgerRequirement],
    folded_fragments: Sequence[FoldedFragment],
    payload_version: str | None,
    *,
    count_removals: frozenset[str] = frozenset(),
) -> OperationFacts:
    """Resolve typed claims and attached obligations without inferring edit kinds."""
    by_id = {row.id: row for row in requirements}
    sources = {
        row.id
        for row in requirements
        if row.kind is RequirementKind.ENTITY and row.change_kind is ChangeKind.OBJECT_REPLACE
    }
    destinations = {
        row.id
        for row in requirements
        if row.kind is RequirementKind.ENTITY and row.change_kind is ChangeKind.OBJECT_ADD
    }
    participants = sources | destinations
    connector_kinds = {RequirementKind.EVENT, RequirementKind.RELATION}
    connectors = {
        row.id
        for row in requirements
        if row.kind in connector_kinds and row.change_kind is ChangeKind.OBJECT_REPLACE
    }
    negative_sources = {
        row.id: row.negative_target
        for row in requirements
        if row.kind is RequirementKind.NEGATIVE
        and row.change_kind is ChangeKind.OBJECT_REPLACE
        and row.requested_edit
        and row.negative_target in sources
        and row.depends_on == (row.negative_target,)
    }
    # Partial claims participate too. An explicit edge through either endpoint may complete one.
    claims: list[set[str]] = []
    for row in requirements:
        bound = participants.intersection(row.depends_on)
        if (
            row.id in connectors
            or (row.id in sources and bound & destinations)
            or (row.id in destinations and bound & sources)
        ):
            claims.append({row.id, *bound})
        elif row.change_kind is ChangeKind.OBJECT_REPLACE:
            target = negative_sources.get(row.id)
            claims.append({row.id} if target is None else {row.id, target})
    folded = [
        fragment.model_carriers or ()
        for fragment in folded_fragments
        if fragment.change_kind is ChangeKind.OBJECT_REPLACE and fragment.kind in connector_kinds
    ]
    unattached: set[str] = set()
    unbound_fold = False
    for carriers in folded:
        anchors = (participants | connectors | negative_sources.keys()).intersection(carriers)
        if anchors:
            claims.append(anchors)
        else:
            unbound_fold = True
            unattached.update(carriers)
    # Join overlapping claims before choosing a source. A shared endpoint must never split
    # competing claims into independently admissible operations.
    components: list[set[str]] = []
    for members in claims:
        disjoint = []
        for component in components:
            if component & members:
                members.update(component)
            else:
                disjoint.append(component)
        components = [*disjoint, members]
    core: dict[str, str | None] = {}
    problems: list[OperationProblem] = []
    if unbound_fold:
        problems.append(
            OperationProblem(
                "operation_endpoint_conflict", min(unattached, default=None), "operation_source"
            )
        )
    for members in components:
        source_ids = members & sources
        destination_ids = members & destinations
        source = min(source_ids, default=None)
        destination = min(destination_ids, default=None)
        if len(source_ids) == 1 and not destination_ids:
            problems.append(
                OperationProblem("operation_missing_destination", source, "operation_source")
            )
            source = None
        elif (
            len(source_ids) != 1
            or len(destination_ids) != 1
            or len(members & negative_sources.keys()) > 1
            or (
                source is not None
                and destination is not None
                and _aliased_operation_endpoints(by_id[source], by_id[destination])
            )
        ):
            problems.append(
                OperationProblem(
                    "operation_endpoint_conflict",
                    source or min(members),
                    "operation_destination",
                    destination,
                )
            )
            source = None
        core.update(dict.fromkeys(members, source))

    # A destination relation may use a retained entity as context. Keep the relation
    # in the group without pulling that entity into the edit. This applies to the v5
    # final-state graph whether or not the planner also declared a source selector.
    destination_context: dict[str, str] = {}
    if payload_version in SELECTOR_PAYLOAD_VERSIONS:
        retained = {
            row.id
            for row in requirements
            if row.kind is RequirementKind.ENTITY and row.id not in participants
        } - {row.negative_target for row in requirements if row.negative_target is not None}
        for row in requirements:
            targets = set(row.depends_on)
            if row.kind is not RequirementKind.RELATION or row.change_kind is not ChangeKind.LAYOUT:
                continue
            endpoints = targets & destinations
            if len(endpoints) == 1 and targets - endpoints <= retained:
                endpoint = next(iter(endpoints))
                if core.get(endpoint) is not None:
                    destination_context[row.id] = endpoint

    # Traverse bindings in both directions so a stored obligation cannot hide behind another row.
    neighbors: dict[str, set[str]] = {row.id: set() for row in requirements}
    for row in requirements:
        targets = (
            {destination_context[row.id]} if row.id in destination_context else set(row.depends_on)
        )
        if row.negative_target in neighbors:
            targets.add(row.negative_target)
        neighbors[row.id].update(targets)
        for target in targets:
            neighbors[target].add(row.id)
    for first, *rest in (carriers for carriers in folded if carriers):
        neighbors[first].update(rest)
        for target in rest:
            neighbors[target].add(first)
    connected = set(core) | unattached
    pending = list(connected)
    while pending:
        new = neighbors[pending.pop()] - connected
        connected.update(new)
        pending.extend(new)

    result = core.copy()
    for row in requirements:
        if row.id in connected and row.id not in core:
            result[row.id] = (
                core[destination_context[row.id]]
                if row.id in destination_context
                else _replacement_attachment_source(row, core, destinations)
            )
    conflict = next(
        (
            row.id
            for row in requirements
            if row.id in result and row.id not in core and result[row.id] is None
        ),
        None,
    )
    crossed = next(
        (
            (row.id, peer)
            for row in requirements
            if row.id in result
            for peer in sorted(neighbors[row.id])
            if result[row.id] != result[peer]
        ),
        None,
    )
    if not problems and (conflict is not None or crossed is not None):
        row_id, related = (conflict, None) if conflict is not None else crossed or (None, None)
        problems.append(
            OperationProblem(
                "operation_attachment_conflict", row_id, "operation_attachment", related
            )
        )
    replacements = ReplacementBindings(result, bool(problems))
    consumed = {
        row.negative_target
        for row in requirements
        if row.requested_edit and row.negative_target is not None
    }
    attributes: dict[str, str] = {}
    for row in requirements:
        if (
            row.kind not in {RequirementKind.ATTRIBUTE, RequirementKind.COUNT}
            or row.change_kind is not ChangeKind.ATTRIBUTE
            or row.id in result
        ):
            continue
        entity = by_id.get(row.depends_on[0]) if len(row.depends_on) == 1 else None
        if (
            # There is no approval contract for a count row selecting an attribute subset.
            row.kind is RequirementKind.COUNT
            or entity is None
            or entity.kind is not RequirementKind.ENTITY
            or entity.id in consumed
            or entity.change_kind is ChangeKind.OBJECT_REMOVE
        ):
            problems.append(
                OperationProblem(
                    "operation_attachment_conflict",
                    row.id,
                    "operation_attachment",
                    None if entity is None else entity.id,
                )
            )
        elif entity.id not in destinations:
            attributes[row.id] = entity.id
    removal_edit_negatives = {
        row.id: row.negative_target
        for row in requirements
        if row.kind is RequirementKind.NEGATIVE
        and row.change_kind is ChangeKind.OBJECT_REMOVE
        and row.requested_edit
        and row.negative_target in by_id
        and by_id[row.negative_target].kind is RequirementKind.ENTITY
        and row.negative_target in row.depends_on
    }
    removal_unflagged_negatives = {
        row.id: row.negative_target
        for row in requirements
        if row.kind is RequirementKind.NEGATIVE
        and not row.requested_edit
        and row.change_kind in {None, ChangeKind.OBJECT_REMOVE}
        and row.negative_target in by_id
        and by_id[row.negative_target].kind is RequirementKind.ENTITY
        and row.negative_target in row.depends_on
    }
    removal_counts = {
        row.id: deps
        for row in requirements
        if row.kind is RequirementKind.COUNT
        and row.change_kind is ChangeKind.OBJECT_REMOVE
        and row.id in count_removals
        for deps in (
            tuple(
                dep
                for dep in row.depends_on
                if dep in by_id and by_id[dep].kind is RequirementKind.ENTITY
            ),
        )
        if deps
    }
    edit_carried_removals = set(removal_edit_negatives.values()) | {
        dep for deps in removal_counts.values() for dep in deps
    }
    unflagged_carried_removals = set(removal_unflagged_negatives.values())
    carried_removals = edit_carried_removals | unflagged_carried_removals
    removal_edit_carriers = set(removal_edit_negatives) | set(removal_counts)
    remove_entities = {
        row.id
        for row in requirements
        if row.kind is RequirementKind.ENTITY and row.change_kind is ChangeKind.OBJECT_REMOVE
    }
    for row in requirements:
        if row.change_kind is not ChangeKind.OBJECT_REMOVE:
            continue
        if row.kind is RequirementKind.ENTITY:
            carried = row.id in carried_removals
        elif row.kind is RequirementKind.COUNT:
            carried = row.id in removal_counts
        elif row.kind is RequirementKind.NEGATIVE:
            carried = row.id in removal_edit_negatives or row.id in removal_unflagged_negatives
        elif row.kind is RequirementKind.EVENT:
            remove_deps = tuple(
                dep
                for dep in row.depends_on
                if dep in by_id and by_id[dep].change_kind is ChangeKind.OBJECT_REMOVE
            )
            if remove_deps:
                carried = any(
                    dep in edit_carried_removals or dep in removal_edit_carriers
                    for dep in remove_deps
                )
            else:
                carried = bool(edit_carried_removals) and remove_entities <= edit_carried_removals
        elif row.kind in {RequirementKind.RELATION, RequirementKind.ATTRIBUTE}:
            carried = any(
                dep in carried_removals or dep in removal_edit_carriers for dep in row.depends_on
            )
        else:
            carried = False
        if not carried:
            problems.append(
                OperationProblem("operation_removal_carrier_missing", row.id, "operation_source")
            )
    for fragment in folded_fragments:
        if (
            fragment.reason == "edit_verb_event"
            and fragment.change_kind is ChangeKind.OBJECT_REMOVE
            and not (set(fragment.model_carriers or ()) & removal_edit_carriers)
        ):
            problems.append(
                OperationProblem(
                    "operation_removal_carrier_missing",
                    min(fragment.model_carriers or (), default=None),
                    "operation_source",
                )
            )
    return OperationFacts(replacements, attributes, tuple(problems))


def _aliased_operation_endpoints(source: LedgerRequirement, destination: LedgerRequirement) -> bool:
    left, right = source.source, destination.source
    return (
        left.prompt_id == right.prompt_id
        and left.start is not None
        and left.end is not None
        and right.start is not None
        and right.end is not None
        and left.start < right.end
        and right.start < left.end
    )


_REPLACEMENT_ATTACHMENT_PAIRS: Final = frozenset(
    {
        (RequirementKind.ATTRIBUTE, ChangeKind.ATTRIBUTE),
        (RequirementKind.COUNT, ChangeKind.COUNT),
        # A quantity stated on the destination ("two cups") may be typed as an added count; the
        # edit-count readers (`effective_count_edit`, `_bound_edit_counts`) accept the same shape.
        (RequirementKind.COUNT, ChangeKind.OBJECT_ADD),
    }
)


def _replacement_attachment_source(
    row: LedgerRequirement, core: Mapping[str, str | None], destinations: set[str]
) -> str | None:
    """Only ungated attribute and count modifiers inherit a replacement destination's source.

    The single-parent guard keeps a count row naming a source, a retained entity, a removal
    target or two parents refused: it binds only when its one parent is the destination.
    """
    if (
        (row.kind, row.change_kind) in _REPLACEMENT_ATTACHMENT_PAIRS
        and len(row.depends_on) == 1
        and row.depends_on[0] in destinations
    ):
        return core.get(row.depends_on[0])
    return None


def is_replacement_count_row(row: LedgerRequirement) -> bool:
    """A count row that may bind to a replacement destination (typed ``count`` or ``object_add``).

    One predicate for every consumer that special-cases a replacement-bound count (the audit
    stage's remove-count offer and count authorization), so the two typings agree.
    """

    return row.change_kind is ChangeKind.COUNT or (
        row.kind is RequirementKind.COUNT
        and (row.kind, row.change_kind) in _REPLACEMENT_ATTACHMENT_PAIRS
    )


def replacement_sources(ledger: RequirementLedger) -> dict[str, str | None]:
    """Map each connected row to its authorized replacement source, if one is proven."""
    return replacement_bindings(ledger).sources


def effective_count_edit(row: LedgerRequirement, readings: Mapping[str, object]) -> bool:
    """An explicit count operation or a typed quantity attached to an object edit."""

    return row.change_kind is ChangeKind.COUNT or (
        row.change_kind
        in {ChangeKind.OBJECT_ADD, ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE}
        and (row.kind is RequirementKind.COUNT or row.id in readings)
    )


def _bound_edit_counts(admission: _PlannerAdmission) -> tuple[BoundEditCount, ...] | None:
    payload = admission.payload
    if (
        not admission.edit_instruction
        or payload.contract_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION
    ):
        return ()
    original = admission.original
    spans = admission.trace.item_spans
    ids = {
        _bound_key(item): _bound_requirement_id(original, item) for item in admission.requirements
    }
    counts = []
    for row, span in zip(payload.requirements, spans, strict=True):
        if row.change_kind is not ChangeKind.COUNT and not (
            row.change_kind
            in {ChangeKind.OBJECT_ADD, ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE}
            and (row.kind is RequirementKind.COUNT or row.count_basis is not None)
        ):
            continue
        if (
            span is None
            or row.count_basis not in {"added", "removed", "total", "ordinal"}
            or (row.change_kind is ChangeKind.OBJECT_REMOVE and row.count_basis != "removed")
            or (row.change_kind is ChangeKind.OBJECT_ADD and row.count_basis == "removed")
            or row.count_unit != "single"
            or row.count_value is None
            or row.count_value <= 0
            or row.count_value_high is not None
            or row.count_quote is None
            or row.count_noun_quote is None
        ):
            return None
        target_ids = []
        for index in row.depends_on or ():
            target = spans[index]
            target_id = None if target is None else ids.get((*target, RequirementKind.ENTITY))
            if target_id is None:
                return None
            target_ids.append(target_id)
        if not target_ids and row.kind is RequirementKind.ENTITY:
            target_id = ids.get((*span, RequirementKind.ENTITY))
            if target_id is not None:
                target_ids.append(target_id)
        excerpt = original.raw_content[span[0] : span[1]]
        quantity = nfc_occurrences(excerpt, row.count_quote)
        noun = nfc_occurrences(excerpt, row.count_noun_quote)
        if len(quantity) != 1 or len(noun) != 1 or _selector_overlap(quantity[0], noun[0]):
            return None
        quantity_span = (span[0] + quantity[0][0], span[0] + quantity[0][1])
        noun_span = (span[0] + noun[0][0], span[0] + noun[0][1])
        if not (
            _is_clean_span_cut(original.raw_content, quantity_span[0])
            and _is_clean_span_cut(original.raw_content, quantity_span[1])
            and _is_clean_span_cut(original.raw_content, noun_span[0])
            and _is_clean_span_cut(original.raw_content, noun_span[1])
        ):
            return None
        requirement_id = ids.get((*span, row.kind))
        if requirement_id is None or not target_ids:
            return None
        counts.append(
            BoundEditCount(
                requirement_id=requirement_id,
                target_ids=tuple(sorted(target_ids)),
                basis=row.count_basis,
                value=row.count_value,
                quantity_span=quantity_span,
                noun_span=noun_span,
            )
        )
    return tuple(counts)


def ledger_from_planner_payload(
    *,
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None,
    payload: RequirementPlannerPayload,
    extraction_method: ExtractionMethod,
    provider_id: str,
    attempts: tuple[PlannerAttemptEvidence, ...],
    edit_instruction: bool,
    order_verdicts: OrderCheckVerdicts | None,
    analysis: PlannerReplyAnalysis | None = None,
    count_verdicts: tuple[PromptCountVerdict, ...] = (),
    stage_count_review: bool = False,
) -> RequirementLedger:
    """Bind a provider reply to exact source spans and mint stable application IDs.

    ``edit_instruction`` (T-LEDGER-FOLD, decision 559) says the prompt is an instruction to edit
    an existing image, not a description of one; required, no default, so a caller that cannot
    know passes ``False`` and keeps the unfolded ledger. Only an edit instruction folds
    (``fold_edit_fragments``). Reviewed replays keep the edit marker and selectors but never fold
    without a live order-check evidence path.
    ``order_verdicts`` (T-FOLD-RISKS) is the second key of the fold: ``None`` when the profile's
    ``edit_fold_check`` is ``off``, else the checker's verdicts (possibly none); required, no
    default. An edit instruction also marks the ledger ``edit_job`` (exemption authority).
    """

    _validate_prompt_roles(original, enhanced)
    if extraction_method is ExtractionMethod.STRUCTURED:
        raise ValueError("provider payloads require a provider extraction method")
    if type(edit_instruction) is not bool:
        raise ValueError("edit_instruction must be a boolean")
    admission = (
        _prepare_planner_admission(
            original,
            payload,
            edit_instruction,
            order_verdicts,
            fold_edit=extraction_method is not ExtractionMethod.REVIEWED_REPLAY,
        )
        if analysis is None
        else analysis._admission
    )
    if (
        admission.original is not original
        or admission.payload is not payload
        or admission.edit_instruction != edit_instruction
        or admission.order_verdicts is not order_verdicts
        or (extraction_method is ExtractionMethod.REVIEWED_REPLAY and bool(admission.folded))
    ):
        raise ValueError("planner analysis belongs to a different admission")
    requirements, issues, trace = admission.requirements, admission.issues, admission.trace
    coverage_verdict = (
        CoverageVerdict.TRUSTED
        if payload.coverage_complete is True
        and all(item.atomic for item in requirements)
        and not any(item.blocking for item in issues)
        else CoverageVerdict.NEEDS_REVIEW
    )
    diagnostics = [
        LedgerDiagnostic(
            code=f"planner_{code}",
            message=(
                "The planner reply has an unresolved explicit binding refusal."
                if code.startswith("binding_") or code.startswith("operation_")
                else "The planner reply left a prompt segment without an atomic requirement."
            ),
        )
        for code in dict.fromkeys(item.code for item in issues if item.blocking)
    ]
    bound_edit_counts = () if diagnostics else _bound_edit_counts(admission)
    if bound_edit_counts is None or (
        not stage_count_review
        and any(
            not any(
                claim.agrees_with(original.sha256, verdict, original.raw_content)
                for verdict in count_verdicts
            )
            for claim in bound_edit_counts
        )
    ):
        coverage_verdict = CoverageVerdict.NEEDS_REVIEW
        diagnostics.append(
            LedgerDiagnostic(
                code=EDIT_COUNT_VERDICT_REQUIRED,
                message="An independent prompt-grounded verdict is required for the edit count.",
            )
        )
    if not requirements and not diagnostics:
        diagnostics.append(
            LedgerDiagnostic(
                code="planner_segment_uncovered",
                message="The planner reply did not bind every prompt segment to exact source text.",
            )
        )
    invalid_binding = any(
        item.code.startswith("binding_") and item.code != "binding_negative_scope"
        for item in issues
    )
    return _ledger(
        original,
        enhanced,
        requirements=[] if invalid_binding else list(requirements),
        diagnostics=diagnostics,
        attempts=attempts,
        provider_id=provider_id,
        extraction_method=extraction_method,
        coverage_verdict=coverage_verdict,
        model_coverage_complete=payload.coverage_complete,
        planner_payload_version=(
            payload.contract_version if payload.contract_version != "2" else None
        ),
        clarification=(
            None
            if payload.clarification is None
            or payload.clarification.interpretation == CLARIFICATION_CLEAR
            else payload.clarification
        ),
        unbound_text_items=sum(item.code == "text_unbound" for item in issues),
        folded_fragments=() if invalid_binding else admission.folded,
        edit_job=edit_instruction,
        source_selectors=trace.source_selectors
        if coverage_verdict is CoverageVerdict.TRUSTED
        else (),
        bound_edit_counts=bound_edit_counts or (),
    )


def _model_command_carried(
    command: BoundRequirement,
    requirements: tuple[BoundRequirement, ...],
    order_verdicts: OrderCheckVerdicts | None,
    *,
    contract_version: str | None = None,
) -> bool:
    """Validate explicit model coverage IDs; never infer which obligation carries intent."""

    carriers = command.explicit_carriers
    if not carriers:
        return False
    by_key = {_bound_key(item): item for item in requirements}
    if any(
        key not in by_key or not by_key[key].atomic or by_key[key].edit_command for key in carriers
    ):
        return False
    carrier_rows = tuple(by_key[key] for key in carriers)
    if not _operation_carriers_valid(
        command.change_kind, carrier_rows, requirements, contract_version=contract_version
    ):
        return False
    if order_verdicts is not None:
        verdict = order_verdicts.verdicts.get((command.start, command.end))
        if order_verdicts.response_sha256 is None or verdict is None or verdict.role != "order":
            return False
        entities = {(key[0], key[1]) for key in carriers if key[2] is RequirementKind.ENTITY}
        if not set(verdict.taken) <= entities:
            return False
    return True


def _is_removal_carrier_row(row: BoundRequirement, *, contract_version: str | None = None) -> bool:
    has_binding = (
        isinstance(row.negative_target, tuple) or bool(row.explicit_dependencies)
        if contract_version in TYPED_NEGATIVE_PAYLOAD_VERSIONS
        else True
    )
    return (
        row.kind is RequirementKind.NEGATIVE
        and row.requested_edit
        and row.change_kind is ChangeKind.OBJECT_REMOVE
        and has_binding
    ) or (
        row.kind is RequirementKind.COUNT
        and row.change_kind is ChangeKind.OBJECT_REMOVE
        and row.count_basis == "removed"
        and bool(row.explicit_dependencies)
    )


def _operation_carriers_valid(
    change_kind: ChangeKind | None,
    carriers: tuple[BoundRequirement, ...],
    requirements: tuple[BoundRequirement, ...],
    *,
    contract_version: str | None = None,
) -> bool:
    """Require an edit verb's carriers to include or bind a real operation carrier of its class."""
    if change_kind is ChangeKind.OBJECT_REMOVE:
        carrier_keys = {_bound_key(row) for row in carriers}
        return any(
            _is_removal_carrier_row(row, contract_version=contract_version)
            and (
                _bound_key(row) in carrier_keys
                or row.negative_target in carrier_keys
                or any(dep in carrier_keys for dep in row.explicit_dependencies or ())
            )
            for row in requirements
        )
    if change_kind is ChangeKind.OBJECT_REPLACE:
        if contract_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
            return True
        return any(
            row.change_kind is ChangeKind.OBJECT_ADD
            or (
                row.kind is RequirementKind.NEGATIVE
                and row.requested_edit
                and row.change_kind is ChangeKind.OBJECT_REPLACE
                and isinstance(row.negative_target, tuple)
            )
            for row in carriers
        )
    if change_kind is ChangeKind.ATTRIBUTE:
        if contract_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
            return True
        return any(
            (
                row.kind is RequirementKind.ATTRIBUTE
                and row.change_kind is ChangeKind.ATTRIBUTE
                and bool(row.explicit_dependencies)
            )
            or (row.kind is RequirementKind.GLOBAL and row.change_kind is ChangeKind.ATTRIBUTE)
            or (
                row.kind is RequirementKind.NEGATIVE
                and row.requested_edit
                and row.change_kind is ChangeKind.ATTRIBUTE
                and isinstance(row.negative_target, tuple)
            )
            for row in carriers
        )
    return True


def _discharged_commands(
    requirements: tuple[BoundRequirement, ...],
    order_verdicts: OrderCheckVerdicts | None,
    *,
    contract_version: str | None = None,
) -> tuple[BoundRequirement, ...]:
    declared = {_bound_key(item) for item in requirements}
    return tuple(
        item
        for item in requirements
        if item.provider_authored
        and item.atomic
        and item.kind is RequirementKind.EVENT
        and item.edit_command
        and item.change_kind is not None
        and item.explicit_dependencies is not None
        and set(item.explicit_dependencies) <= declared
        and not any(
            (item.start, item.end, item.kind) in (other.explicit_dependencies or ())
            for other in requirements
        )
        and _model_command_carried(
            item, requirements, order_verdicts, contract_version=contract_version
        )
    )


def _fold_edit_fragments(
    original: PromptEnvelope,
    requirements: tuple[BoundRequirement, ...],
    credited: tuple[CreditedSpan, ...],
    *,
    order_verdicts: OrderCheckVerdicts | None,
    contract_version: str | None = None,
) -> tuple[tuple[BoundRequirement, ...], tuple[CreditedSpan, ...], tuple[FoldedFragment, ...]]:
    """Fold only explicit model edit-command events; never narrow negative obligations."""

    dropped = _discharged_commands(requirements, order_verdicts, contract_version=contract_version)
    if not dropped or len(dropped) == len(requirements):
        return requirements, credited, ()
    fragments: list[FoldedFragment] = []
    by_key = {_bound_key(item): item for item in requirements}
    for item in dropped:
        assert item.change_kind is not None
        fragments.append(
            FoldedFragment(
                reason="edit_verb_event",
                kind=item.kind,
                start=item.start,
                end=item.end,
                change_kind=item.change_kind,
                model_carriers=tuple(
                    _bound_requirement_id(original, by_key[key])
                    for key in item.explicit_carriers or ()
                ),
                order_check_sha256=None
                if order_verdicts is None
                else order_verdicts.response_sha256,
            )
        )
    return (
        tuple(item for item in requirements if item not in dropped),
        (*credited, *((item.segment.index, item.start, item.end) for item in dropped)),
        tuple(fragments),
    )


def fold_edit_fragments(
    original: PromptEnvelope,
    requirements: tuple[BoundRequirement, ...],
    credited: tuple[CreditedSpan, ...],
    *,
    order_verdicts: OrderCheckVerdicts | None,
) -> tuple[tuple[BoundRequirement, ...], tuple[CreditedSpan, ...], tuple[FoldedFragment, ...]]:
    """Fold only explicit model edit-command events; never narrow negative obligations."""
    return _fold_edit_fragments(original, requirements, credited, order_verdicts=order_verdicts)


@dataclass(frozen=True, slots=True)
class OrderCandidate:
    """One flagged command event the order check may confirm (source spans and prompt text)."""

    start: int
    end: int
    excerpt: str
    segment_index: int
    segment_text: str
    # All model-declared entities, in prompt order: (start, end, excerpt).
    entities: tuple[tuple[int, int, str], ...]


def planner_order_candidates(
    original: PromptEnvelope, payload: RequirementPlannerPayload | None
) -> tuple[OrderCandidate, ...]:
    """The flagged provider events of a reply, bound like a ledger, for the order check.

    Every event the planner flagged ``requested_edit`` (bound as ``edit_command``) is a
    candidate, ordered by span; an unreadable reply or none flagged has none. The check can only
    keep events, so a candidate the fold would not drop anyway costs nothing but a verdict.
    """

    if payload is None:
        return ()
    bound, _ = resolve_planner_payload(original, payload)
    raw = original.raw_content
    candidates: list[OrderCandidate] = []
    seen: set[Span] = set()
    for item in sorted(bound, key=lambda value: (value.start, value.end)):
        if (
            not (
                item.provider_authored and item.kind is RequirementKind.EVENT and item.edit_command
            )
            or (item.start, item.end) in seen
        ):
            continue
        seen.add((item.start, item.end))
        entities = tuple(
            (other.start, other.end, raw[other.start : other.end])
            for other in sorted(bound, key=lambda value: (value.start, value.end))
            if other.kind is RequirementKind.ENTITY
        )
        candidates.append(
            OrderCandidate(
                start=item.start,
                end=item.end,
                excerpt=raw[item.start : item.end],
                segment_index=item.segment.index,
                segment_text=raw,
                entities=entities,
            )
        )
    return tuple(candidates)


def assess_coverage(
    original: PromptEnvelope,
    requirements: tuple[BoundRequirement, ...],
    *,
    credited: Sequence[CreditedSpan] = (),
) -> CoverageVerdict:
    """Legacy source-only assessment cannot certify semantic coverage without a model reply."""

    return CoverageVerdict.NEEDS_REVIEW


# Kinds that state a property of, relation between or fact about entities.
_DEPENDENT_KINDS = frozenset(
    {
        RequirementKind.ATTRIBUTE,
        RequirementKind.COUNT,
        RequirementKind.IDENTITY,
        RequirementKind.RELATION,
        RequirementKind.EVENT,
        RequirementKind.NEGATIVE,
    }
)


def _mint_requirements(
    original: PromptEnvelope,
    requirements: Sequence[BoundRequirement],
    extraction_method: ExtractionMethod,
    provider_id: str | None,
) -> tuple[LedgerRequirement, ...]:
    raw = original.raw_content
    minted: list[tuple[BoundRequirement, str, str]] = []
    for item in requirements:
        locator = f"{item.segment.locator}[{item.start}:{item.end}]"
        minted.append((item, locator, _bound_requirement_id(original, item)))
    ledger_requirements: list[LedgerRequirement] = []
    minted_ids = {_bound_key(item): item_id for item, _, item_id in minted}
    for item, locator, requirement_id in minted:
        # Execute only the model's explicit entity references, never span-containment inference.
        carrier = _bound_carrier_row(item, requirement_id, minted_ids)
        text = raw[item.start : item.end]
        ledger_requirements.append(
            LedgerRequirement(
                id=requirement_id,
                model_atomic=item.atomic if item.provider_authored else None,
                kind=item.kind,
                text=text,
                source=_source(
                    original,
                    locator=locator,
                    excerpt=text,
                    start=item.start,
                    end=item.end,
                    method=(
                        extraction_method if item.provider_authored else ExtractionMethod.STRUCTURED
                    ),
                    provider_id=provider_id if item.provider_authored else None,
                ),
                depends_on=carrier.depends_on,
                negative_target=carrier.negative_target,
                binding_evidence=item.binding_evidence,
                change_kind=item.change_kind,
                requested_edit=item.requested_edit,
            )
        )
    return tuple(ledger_requirements)


def _ledger(
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None,
    *,
    requirements: list[BoundRequirement],
    diagnostics: list[LedgerDiagnostic],
    attempts: tuple[PlannerAttemptEvidence, ...],
    provider_id: str | None,
    extraction_method: ExtractionMethod,
    coverage_verdict: CoverageVerdict,
    model_coverage_complete: bool | None = None,
    planner_payload_version: Literal["3", "4", "5", "6"] | None = None,
    clarification: PlannerClarification | None = None,
    unbound_text_items: int = 0,
    folded_fragments: tuple[FoldedFragment, ...] = (),
    edit_job: bool = False,
    source_selectors: tuple[BoundSourceSelector, ...] = (),
    bound_edit_counts: tuple[BoundEditCount, ...] = (),
) -> RequirementLedger:
    ledger_requirements = _mint_requirements(original, requirements, extraction_method, provider_id)
    complete = bool(ledger_requirements) and not diagnostics
    return RequirementLedger(
        contract_version=LEDGER_CONTRACT_VERSION,
        planner_payload_version=planner_payload_version,
        ledger_id=_ledger_id(original.sha256),
        original_prompt_id=original.prompt_id,
        original_prompt_sha256=original.sha256,
        enhanced_prompt_id=None if enhanced is None else enhanced.prompt_id,
        enhanced_prompt_sha256=None if enhanced is None else enhanced.sha256,
        status=LedgerStatus.COMPLETE if complete else LedgerStatus.NEEDS_REVIEW,
        coverage_verdict=coverage_verdict if complete else CoverageVerdict.NEEDS_REVIEW,
        model_coverage_complete=model_coverage_complete,
        requirements=ledger_requirements,
        source_selectors=source_selectors,
        bound_edit_counts=bound_edit_counts,
        source_selector_count=len(source_selectors),
        diagnostics=tuple(diagnostics),
        planner_attempts=attempts,
        clarification=clarification,
        unbound_text_items=unbound_text_items,
        folded_fragments=folded_fragments,
        edit_job="edit-v1" if edit_job else None,
    )


def _source(
    original: PromptEnvelope,
    *,
    locator: str,
    excerpt: str,
    start: int | None,
    end: int | None,
    method: ExtractionMethod,
    provider_id: str | None = None,
) -> RequirementSourceSpan:
    if start is not None and end is not None and original.raw_content[start:end] != excerpt:
        raise ValueError("source offsets do not match the authoritative prompt")
    return RequirementSourceSpan(
        prompt_id=original.prompt_id,
        prompt_sha256=original.sha256,
        locator=locator,
        start=start,
        end=end,
        excerpt=excerpt,
        excerpt_sha256=hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
        extraction_method=method,
        provider_id=provider_id,
    )


def _validate_prompt_roles(original: PromptEnvelope, enhanced: PromptEnvelope | None) -> None:
    if original.role is not PromptRole.ORIGINAL or not original.authoritative:
        raise ValueError("the ledger requires an authoritative original prompt")
    if enhanced is not None and (
        enhanced.role is not PromptRole.ENHANCED or enhanced.authoritative
    ):
        raise ValueError("the enhanced prompt must remain non-authoritative")


def _ledger_id(prompt_sha256: str) -> str:
    return f"ledger_{prompt_sha256[:24]}"


def _requirement_id(
    prompt_sha256: str,
    locator: str,
    kind: RequirementKind,
    text: str,
    *,
    negative_key: str | None = None,
) -> str:
    identity = f"{prompt_sha256}\x00{locator}\x00{kind.value}\x00{text}"
    if negative_key is not None:
        identity += f"\x00{negative_key}"
    return f"req_{hashlib.sha256(identity.encode()).hexdigest()[:24]}"


def _require_acyclic(graph: Mapping[str, tuple[str, ...]]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise ValueError("ledger requirement dependencies must be acyclic")
        if node in visited:
            return
        visiting.add(node)
        for dependency in graph[node]:
            visit(dependency)
        visiting.remove(node)
        visited.add(node)

    for node in graph:
        visit(node)

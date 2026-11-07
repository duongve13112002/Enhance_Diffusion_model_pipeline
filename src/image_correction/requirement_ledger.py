"""Trusted, source-bound requirement ledger contracts and structured extraction."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Annotated, Any, Final, Literal, NamedTuple, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ALLOWED_NEGATIVE_CHANGE_KINDS, ChangeKind
from image_correction.contracts import PLANNER_ATTEMPT_PROTOCOL_LIMIT, RegistryId, Sha256Digest
from image_correction.fold_order_types import OrderCheckVerdicts, Span
from image_correction.prompt_segments import (
    PromptSegment,
    excerpt_is_ambiguous,
    excerpt_occurrences,
    excerpt_units,
    locate_excerpt,
    segment_prompt,
    uncovered_alnum_spans,
)
from image_correction.prompts import ParseStatus, PromptEnvelope, PromptFormat, PromptRole
from image_correction.text_carriers import (
    CarrierPiece,
    Polarity,
    carrier_role,
    join_carriers,
    quoted_spans,
)
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    stored_provider_id,
)

LEDGER_CONTRACT_VERSION: Literal["3"] = "3"
MAX_LEDGER_REQUIREMENTS = 512
MAX_LEDGER_TEXT = 4_096
# Protocol-bound evidence schema bound; the configured cap is ``requirement_planner.max_attempts``.
MAX_PLANNER_ATTEMPTS = PLANNER_ATTEMPT_PROTOCOL_LIMIT
# Protocol identity of the local provider selected by requirement_planner.provider (decision 456).
LOCAL_PLANNER_PROVIDER_ID = PROVIDER_LOCAL
# Fixed schema-failure labels. The wire-v1 labels remain valid so that durable
# evidence recorded before planner wire v2 can still be revalidated.
PlannerSchemaCode = Literal[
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


class PlannerEscalationFailureCode(StrEnum):
    """Fixed Claude failure labels that tell a model failure from a prompt/system one."""

    BUDGET_EXHAUSTED = "budget_exhausted"
    USD_BUDGET_EXHAUSTED = "usd_budget_exhausted"
    # Decision 412: the primary VLM arm's window has no call left.
    ARM_WINDOW_EXHAUSTED = "arm_window_exhausted"
    OUTPUT_TRUNCATED = "output_truncated"


PlannerIssueCode = Literal[
    "segment_invalid",
    "excerpt_not_found",
    "segment_uncovered",
    "segment_not_atomic",
    "words_uncovered",
    "binding_unbound",
    "binding_ambiguous",
    "binding_duplicate_conflict",
    "binding_inference_conflict",
    "binding_fan_out",
    "binding_entity_in_identity",
    "change_kind_conflict",
    "text_unbound",
]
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
        "binding_inference_conflict",
        "binding_fan_out",
        "binding_entity_in_identity",
        "change_kind_conflict",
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
    depends_on: tuple[StrictInt, ...] | None = Field(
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
        if self.duplicate_of is not None and self.duplicate_of >= self.index:
            raise ValueError("a duplicate points at an earlier item")
        return self


class PlannerDetailIssue(LedgerModel):
    """One planner issue as a code and coordinates; the issue text is never kept."""

    code: PlannerIssueCode
    blocking: StrictBool
    item: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    segment: StrictInt = Field(ge=0)
    start: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    end: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)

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
    truncation: PlannerDetailTruncation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_detail(self) -> Self:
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
        if self.truncation is None:
            if recorded_blocking != self.blocking_issue_count:
                raise ValueError("detail blocking count disagrees with its issues")
        elif not recorded_blocking <= self.blocking_issue_count <= self.issue_count:
            raise ValueError("detail blocking count is out of range")
        if any(a.index >= b.index for a, b in zip(self.items, self.items[1:], strict=False)):
            raise ValueError("detail items must be in reply order")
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
    # Decision 551: what the opt-in saved-reply write of a schema-failing attempt did. Omitted
    # while absent (switch off), so stored attempts keep their bytes.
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

    @model_validator(mode="after")
    def validate_detail_evidence(self) -> Self:
        if self.provider_failure_detail is not None and self.outcome in _PARSED_OUTCOMES:
            raise ValueError("a provider failure detail needs a failed attempt")
        if self.detail is not None:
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
        if (
            self.schema_error_category is not None
            and self.outcome is not PlannerAttemptOutcome.SCHEMA_FAILURE
            and not received_response_failure
        ):
            raise ValueError("schema error category requires schema failure")
        if self.schema_failure_capture is not None and (
            self.outcome is not PlannerAttemptOutcome.SCHEMA_FAILURE
            and not received_response_failure
        ):
            raise ValueError("a saved failing reply requires a schema or received response failure")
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

    @model_validator(mode="after")
    def negative_requirement_kind_follows_the_flag(self) -> Self:
        negative = self.kind is RequirementKind.NEGATIVE
        if self.requested_edit and not negative:
            raise ValueError("only a negative requirement may be flagged requested_edit")
        if negative and self.change_kind is not None and not self.requested_edit:
            raise ValueError("an unflagged negative requirement authorises no change kind")
        if self.requested_edit and self.change_kind not in ALLOWED_NEGATIVE_CHANGE_KINDS:
            raise ValueError("a flagged negative requirement needs a removal-type change kind")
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


# Protocol-bound wire vocabulary of ``PlannerClarification.interpretation`` (planner wire v7).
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
    """The planner's question about an unclear prompt (R-260, planner wire v7).

    ``usable``: the prompt can be carried out on a best reading and the question would still
    help. ``none``: no reading can be carried out. The text is advisory model output shown to
    a person: it is bounded here and again by ``correction.clarification.max_question_characters``.
    """

    interpretation: Literal["usable", "none"]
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
# Safety-bound: one record never lists more reasons per item than the checker has distinct checks.
MAX_FIELD_REASONS: Final = 16
_REASON_CODE: Final = r"^[a-z][a-z0-9_]{0,63}$"


class LanguageCountRecord(LedgerModel):
    """A checked count a planner item stated (T-LANG-MODEL-FIRST G2): the model's reading.

    ``digit_bound`` says the quote's digits (read by Unicode numeric value) equal ``value``; a
    word-bound count (False) is typed only when an independent reader agrees. ``start``/``end``
    are the item's span in the original prompt, so a later stage binds the reading to the ledger
    requirement that covers the same text; the number's quote is not stored. ``noun_quote`` is the
    item's verbatim quote of the thing counted (wire-v11), kept because the edit side holds no
    ledger: it is what every counter and the translator read. Omitted while None (older replies).
    """

    noun_quote: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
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


class RequirementLedger(LedgerModel):
    """Canonical mandatory obligations whose IDs are application-owned and stable."""

    contract_version: Literal["3"]
    planner_payload_version: Literal["3"] | None = Field(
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
    upgraded_from_version: Literal["1", "2"] | None = None
    requirements: Annotated[
        tuple[LedgerRequirement, ...], Field(max_length=MAX_LEDGER_REQUIREMENTS)
    ]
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
                "upgraded_from_version",
                "planner_payload_version",
                "reviewed_proposal_sha256",
                "clarification",
                "unbound_text_items",
                "folded_fragments",
                "edit_job",
                "language_fields",
            }
            if set(value) - v1_fields:
                raise ValueError("v1 ledger contains fields outside the v1 schema")
            legacy_requirements = value.get("requirements")
            if isinstance(legacy_requirements, (list, tuple)) and any(
                isinstance(item, dict) and ("binding_evidence" in item or "change_kind" in item)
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
        for item in self.requirements:
            if item.binding_evidence is None:
                continue
            if self.planner_payload_version != "3":
                raise ValueError("explicit binding evidence requires planner payload v3")
            if item.kind not in _DEPENDENT_KINDS:
                raise ValueError("explicit binding evidence requires a dependent kind")
            segment_locator = item.source.locator.rpartition("[")[0]
            targets = [by_id[target] for target in item.depends_on]
            if any(
                target.kind is not RequirementKind.ENTITY
                or target.source.locator.rpartition("[")[0] != segment_locator
                for target in targets
            ):
                raise ValueError("explicit binding evidence requires same-segment entity targets")
            if (
                item.source.start is None
                or item.source.end is None
                or any(
                    target.source.start is None or target.source.end is None for target in targets
                )
            ):
                raise ValueError("explicit binding evidence requires exact source offsets")
            inferred = {
                other.id
                for other in self.requirements
                if other.kind is RequirementKind.ENTITY
                and other.source.locator.rpartition("[")[0] == segment_locator
                and other.source.start is not None
                and other.source.end is not None
                and item.source.start <= other.source.start < other.source.end <= item.source.end
                and (item.source.start, item.source.end) != (other.source.start, other.source.end)
            }
            if (not inferred <= set(item.depends_on)) or (
                (item.binding_evidence == "explicit_agrees") != bool(inferred)
            ):
                raise ValueError("explicit binding evidence conflicts with span inference")
            if item.kind in _SINGLE_SUBJECT_KINDS and _fans_out(
                len(item.depends_on), len(inferred), set(item.depends_on) == inferred
            ):
                raise ValueError("explicit binding names more subjects than its excerpt describes")
        if self.status is LedgerStatus.COMPLETE:
            if not self.requirements:
                raise ValueError("a complete ledger requires at least one requirement")
            if self.diagnostics:
                raise ValueError("a complete ledger cannot retain unresolved diagnostics")
        elif not self.diagnostics:
            raise ValueError("an incomplete ledger requires a review diagnostic")
        attempt_pairs = [(item.provider_id, item.attempt) for item in self.planner_attempts]
        if len(attempt_pairs) != len(set(attempt_pairs)):
            raise ValueError("planner attempts must be unique per provider and attempt kind")
        # T-FOLD-RISKS (fix round 1): a fold names the checker reply it relied on, and the attempt
        # evidence must hold that reply, so a digest cannot be typed in or left out.
        completed_checks = {
            item.order_check.response_sha256
            for item in self.planner_attempts
            if item.order_check is not None and item.order_check.outcome == "completed"
        }
        for fragment in self.folded_fragments:
            if fragment.order_check_sha256 is not None:
                if fragment.order_check_sha256 not in completed_checks:
                    raise ValueError("a folded fragment names an order check no attempt completed")
            elif completed_checks and fragment.reason == "edit_verb_event":
                raise ValueError("an event dropped after a completed order check must name it")
        return self

    @property
    def sha256(self) -> str:
        """Return a deterministic digest used to bind later observations."""

        payload = self.model_dump(mode="json", exclude={"planner_attempts"})
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


PLANNER_PAYLOAD_CONTRACT_VERSION: Literal["3"] = "3"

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


class PlannerRequirementItem(LedgerModel):
    """One model-proposed obligation bound to an application-owned segment index."""

    segment: StrictInt = Field(ge=0)
    kind: RequirementKind
    excerpt: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT, repr=False)]
    # Protocol-bound zero-based references into this reply's requirements array.
    # None means inference; an explicit empty tuple is cross-checked as an assertion.
    depends_on: tuple[StrictInt, ...] | None = Field(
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
    # (quote in the segment, digits equal the value, polarity agrees with the NEGATIVE items).
    polarity: PolarityName | None = Field(default=None, exclude_if=lambda value: value is None)
    negation_quote: _OptionalQuote = None
    count_basis: CountBasisName | None = Field(default=None, exclude_if=lambda value: value is None)
    count_value: _OptionalCountValue = None
    count_value_high: _OptionalCountValue = None
    count_unit: CountUnitName | None = Field(default=None, exclude_if=lambda value: value is None)
    count_quote: _OptionalQuote = None
    # Wire-v11 (prompt V25): the thing the number counts, copied from this item's own excerpt.
    count_noun_quote: _OptionalQuote = None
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


class PlannerNonVisualItem(LedgerModel):
    """Words the model explicitly declares to carry no visual obligation."""

    segment: StrictInt = Field(ge=0)
    excerpt: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT, repr=False)]


class RequirementPlannerPayload(LedgerModel):
    """Strict planner reply shared by local and external planner providers.

    The application owns offsets and durable IDs. V3 permits reply-local entity
    references; v2 keeps historical span-containment inference.
    """

    contract_version: Literal["2", "3"] = "2"
    stage: Literal["requirement_planning"] = "requirement_planning"
    requirements: Annotated[
        tuple[PlannerRequirementItem, ...], Field(max_length=MAX_LEDGER_REQUIREMENTS)
    ]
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

    @model_validator(mode="after")
    def validate_bindings(self) -> Self:
        if self.contract_version == "2" and self.clarification is not None:
            raise PydanticCustomError(
                "planner_binding_version", "clarification requires payload v3"
            )
        if self.contract_version == "2" and any(
            "depends_on" in item.model_fields_set for item in self.requirements
        ):
            raise PydanticCustomError("planner_binding_version", "bindings require payload v3")
        failures = planner_binding_failures(self.requirements)
        if failures:
            # The first failure in rule order is the one error (and fixed code) of the refusal.
            code, _item, _target = failures[0]
            raise PydanticCustomError(code, _BINDING_MESSAGES[code])
        return self


_BINDING_MESSAGES: Final = {
    "planner_binding_duplicate": "duplicate binding index",
    "planner_binding_self": "self binding is forbidden",
    "planner_binding_range": "binding index is out of range",
    "planner_binding_cycle": "binding cycle is forbidden",
    "planner_binding_kind": "dependent kind cannot bind entities",
    "planner_binding_target_kind": "binding target must be an entity",
    "planner_binding_segment": "cross-segment binding is unsupported",
}


def planner_binding_failures(
    requirements: Sequence[PlannerRequirementItem],
) -> tuple[tuple[str, int | None, int | None], ...]:
    """Every binding rule the reply breaks, as ``(error type, item position, target position)``.

    The single source of the binding rules: ``RequirementPlannerPayload.validate_bindings`` raises
    the first entry (rule order: per-item duplicate/self/range, the cycle, then per-item kind,
    target kind and segment), and the repair of a refused reply names all of them by position
    because a model validator has no item location of its own. ``None`` marks "no single item".
    """

    found: list[tuple[str, int | None, int | None]] = []
    graph: dict[str, tuple[str, ...]] = {}
    count = len(requirements)
    for index, item in enumerate(requirements):
        dependencies = item.depends_on or ()
        if len(dependencies) != len(set(dependencies)):
            found.append(("planner_binding_duplicate", index, None))
        if index in dependencies:
            found.append(("planner_binding_self", index, index))
        if any(target < 0 or target >= count for target in dependencies):
            found.append(("planner_binding_range", index, None))
        # A self edge is already its own failure; the cycle rule names only longer loops.
        graph[str(index)] = tuple(
            str(target)
            for target in dict.fromkeys(dependencies)
            if 0 <= target < count and target != index
        )
    if not any(code == "planner_binding_range" for code, _i, _t in found):
        try:
            _require_acyclic(graph)
        except ValueError:
            found.append(("planner_binding_cycle", None, None))
    for index, item in enumerate(requirements):
        if item.depends_on and item.kind not in _DEPENDENT_KINDS:
            found.append(("planner_binding_kind", index, None))
        for target_index in dict.fromkeys(item.depends_on or ()):
            if not 0 <= target_index < count:
                continue
            target = requirements[target_index]
            if target.kind is not RequirementKind.ENTITY:
                found.append(("planner_binding_target_kind", index, target_index))
            if target.segment != item.segment:
                found.append(("planner_binding_segment", index, target_index))
    return tuple(found)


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


def _require_atomic_limit(value: int) -> None:
    # No source ceiling (decision 315): the profile value RequirementPlannerSettings
    # .max_atomic_excerpt_units is the only bound.
    if type(value) is not int or value < 1:
        raise ValueError("atomic excerpt unit limit must be a positive integer")


def planner_segments(
    original: PromptEnvelope,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[PromptSegment, ...]:
    """Segment the prompt; a declared kind binds only an atomic segment.

    A declared segment longer than the atomic limit (for example one typed tag or
    JSON value holding a whole sentence) is handed to the planner for decomposition,
    so an explicit catch-all cannot bypass the atomicity rule. So is a declared segment under
    an undeclared ancestor key (``{"x": {"entity": "cat"}}``): the key above it may negate the
    branch in any language, and only the planner, which receives the whole key path, can read it.
    """

    _require_atomic_limit(max_atomic_excerpt_units)
    return tuple(
        item
        if item.declared_kind is None
        or (item.path_declared and excerpt_units(item.text) <= max_atomic_excerpt_units)
        else replace(item, declared_kind=None)
        for item in segment_prompt(original)
    )


def build_structured_requirement_ledger(
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None = None,
    *,
    max_atomic_excerpt_units: int,
) -> RequirementLedger:
    """Bind explicitly typed atomic segments; any other segment requires the planner."""

    _validate_prompt_roles(original, enhanced)
    segments = planner_segments(original, max_atomic_excerpt_units=max_atomic_excerpt_units)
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
                message="The authoritative prompt contains no alphanumeric content.",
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


def untyped_planner_segments(
    original: PromptEnvelope,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[PromptSegment, ...]:
    """Return the segments a planner provider must classify."""

    return tuple(
        item
        for item in planner_segments(original, max_atomic_excerpt_units=max_atomic_excerpt_units)
        if item.declared_kind is None
    )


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


CreditedSpan = tuple[int, int, int]
"""A prompt segment index and the source span of an ambiguous text the planner accounted for."""


def resolve_planner_payload(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[tuple[BoundRequirement, ...], tuple[PlannerIssue, ...]]:
    """Bind a planner reply to source spans; see ``_resolve_planner_reply`` for the contract."""

    bound, issues, _credited, _trace = _resolve_planner_reply(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
    return bound, issues


def resolve_planner_payload_traced(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[tuple[BoundRequirement, ...], tuple[PlannerIssue, ...], PlannerReplyTrace]:
    """The binding of ``resolve_planner_payload`` plus where each reply item landed (offsets)."""

    bound, issues, _credited, trace = _resolve_planner_reply(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
    return bound, issues, trace


def resolve_planner_credit(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[tuple[BoundRequirement, ...], tuple[PlannerIssue, ...], tuple[CreditedSpan, ...]]:
    """The binding of ``resolve_planner_payload`` plus the spans of the texts it left unbound."""

    bound, issues, credited, _trace = _resolve_planner_reply(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
    return bound, issues, credited


def _resolve_planner_reply(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[
    tuple[BoundRequirement, ...],
    tuple[PlannerIssue, ...],
    tuple[CreditedSpan, ...],
    PlannerReplyTrace,
]:
    """Bind a planner reply to exact source spans and check language-neutral coverage.

    Every untyped segment must contain at least one atomic requirement, meaning an
    excerpt of at most ``max_atomic_excerpt_units`` script-neutral units (see
    ``excerpt_units``); otherwise the segment was omitted or collapsed into one
    catch-all and the issue blocks the ledger. Excerpts that do not occur in their
    segment are never bound, and words outside every atomic or non-visual excerpt
    are reported; both are advisory. Explicitly typed segments are bound by the
    application and never re-labelled. The third value lists the spans of a present text that
    matched several places and so bound no requirement: the words stay accounted for in the
    coverage verdict (``assess_coverage``), and only the text result is unverified.
    """

    _require_atomic_limit(max_atomic_excerpt_units)
    raw = original.raw_content
    segments = planner_segments(original, max_atomic_excerpt_units=max_atomic_excerpt_units)
    by_index = {item.index: item for item in segments}
    credited: list[CreditedSpan] = []
    issues: list[PlannerIssue] = []
    bound: dict[tuple[int, int, RequirementKind], BoundRequirement] = {}
    atomic: dict[int, list[tuple[int, int]]] = {item.index: [] for item in segments}
    covering: dict[int, list[tuple[int, int]]] = {item.index: [] for item in segments}
    for segment in segments:
        if segment.declared_kind is not None:
            bound[(segment.start, segment.end, segment.declared_kind)] = BoundRequirement(
                segment, segment.declared_kind, segment.start, segment.end, False
            )
            atomic[segment.index].append((segment.start, segment.end))
            covering[segment.index].append((segment.start, segment.end))
    reply_spans: dict[int, tuple[int, int, RequirementKind]] = {}
    item_spans: dict[int, tuple[int, int]] = {}
    first_by_key: dict[tuple[int, int, RequirementKind], int] = {}
    duplicate_of: dict[int, int] = {}
    uncovered_spans: list[tuple[int, int, int]] = []
    # Reply items left out on purpose (a present text that matched several places) and the
    # places they could be: later passes over the reply must read a skip as a skip, never as a
    # binding the planner lost (bug class: a skip in one pass read as missing in the next).
    skipped_text: set[int] = set()
    text_spans: list[tuple[int, int, int]] = []
    binding_endpoints = {
        endpoint
        for index, requirement in enumerate(payload.requirements)
        if requirement.depends_on is not None
        for endpoint in (index, *requirement.depends_on)
    }
    chosen = _carrier_places(raw, by_index, payload)
    pooled = _repeated_places(raw, by_index, payload, binding_endpoints)
    for index, requirement in enumerate(payload.requirements):
        # T-E2d: an identity or flagged negative the planner tagged ``text`` carries the text the
        # image must show or lose. It must bind to exactly one place of the prompt: an item that
        # cannot is counted on the ledger (never silently dropped) and one that matches several
        # places is not guessed. A ``text`` tag on any other kind (a plain negative apart) is a
        # text the planner meant, so it is counted when it does not bind either.
        role = carrier_role(
            kind=requirement.kind,
            change_kind=requirement.change_kind,
            requested_edit=requirement.requested_edit,
        )
        carrier = role in _CARRIER_ROLES
        # Exact spelling never tells two places apart for a binding endpoint (decision 535):
        # a model that lowercases "Red" would bind it to another word, so an endpoint is
        # unique only when one whole word matches in any case, as before decision 533.
        endpoint = not carrier and index in binding_endpoints
        exact_places = not carrier and not endpoint
        tagged = role != "not_text" and (
            requirement.kind is not RequirementKind.NEGATIVE or requirement.requested_edit
        )
        located = _locate(
            raw,
            by_index,
            requirement.segment,
            requirement.excerpt,
            issues,
            index,
            exact=exact_places,
        )
        if located is None:
            if tagged:
                issues.append(_text_unbound(requirement.segment, index))
            continue
        segment, start, end = located
        ambiguous = excerpt_is_ambiguous(
            raw, segment, requirement.excerpt, prefer_exact=exact_places, any_case=endpoint
        )
        place = chosen.get(index)
        if carrier and ambiguous and place is not None:
            # The other occurrences lie inside another text of this reply (the new text
            # contains the old one): the one place left is this text.
            start, end = place
            ambiguous = False
        elif not carrier:
            ambiguous = index in binding_endpoints and ambiguous
            if index in pooled:
                # A repeated word no binding names: the reply lists each place in prompt
                # order. More items than places has no reading, so it is refused.
                pooled_place = pooled[index]
                if pooled_place is None:
                    item_spans[index] = (start, end)
                    issues.append(
                        PlannerIssue(
                            "binding_ambiguous",
                            requirement.segment,
                            "More items name this repeated excerpt than the segment has places.",
                            index,
                        )
                    )
                    if tagged:
                        issues.append(_text_unbound(requirement.segment, index))
                    continue
                start, end = pooled_place
        if ambiguous and role == "present":
            # Only the text result is in doubt: no requirement is bound, the other
            # requirements keep their trust, and the words the planner accounted for stay
            # covered. An absent text authorises an edit, so that one stays blocking below. The
            # item has no single place, so the attempt detail keeps it unlocated (no span).
            issues.append(_text_unbound(requirement.segment, index))
            skipped_text.add(index)
            for found_start, found_end in excerpt_occurrences(
                raw, segment, requirement.excerpt, prefer_exact=False
            ):
                text_spans.append((segment.index, found_start, found_end))
                covering[segment.index].append((found_start, found_end))
                if excerpt_units(raw[found_start:found_end]) <= max_atomic_excerpt_units:
                    atomic[segment.index].append((found_start, found_end))
                    credited.append((segment.index, found_start, found_end))
            continue
        item_spans[index] = (start, end)
        if ambiguous:
            issues.append(
                PlannerIssue(
                    "binding_ambiguous",
                    requirement.segment,
                    "Explicit binding endpoint matches multiple source occurrences.",
                    index,
                )
            )
            if tagged:
                issues.append(_text_unbound(requirement.segment, index))
            continue
        # A negative requirement authorises no change kind (R-259) unless the planner flagged it
        # as an instruction to edit with a removal-type kind (F-REMOVAL); any other flagged or
        # kind-bearing negative keeps neither, so it can only lose authority here.
        change_kind: ChangeKind | None = requirement.change_kind
        # An event's flag is the edit command (decision 561): it never reaches the ledger
        # requirement, only the fold reads it.
        edit_command = requirement.requested_edit and requirement.kind is RequirementKind.EVENT
        requested_edit = requirement.requested_edit and not edit_command
        if requirement.kind is RequirementKind.NEGATIVE:
            lifted = requested_edit and change_kind in ALLOWED_NEGATIVE_CHANGE_KINDS
            change_kind = change_kind if lifted else None
            requested_edit = lifted
        existing = bound.get((start, end, requirement.kind))
        first_index = first_by_key.setdefault((start, end, requirement.kind), index)
        if first_index != index:
            duplicate_of[index] = first_index
        if (
            existing is not None
            and existing.provider_authored
            and (
                existing.change_kind != change_kind
                or existing.requested_edit != requested_edit
                or existing.edit_command != edit_command
            )
        ):
            issues.append(
                PlannerIssue(
                    "change_kind_conflict",
                    requirement.segment,
                    "Duplicate obligation names two different change kinds or edit flags.",
                    index,
                )
            )
            if tagged:
                issues.append(_text_unbound(requirement.segment, index))
            continue
        reply_spans[index] = (start, end, requirement.kind)
        # Identical duplicates describe the same obligation and are merged.
        bound.setdefault(
            (start, end, requirement.kind),
            BoundRequirement(
                segment,
                requirement.kind,
                start,
                end,
                True,
                change_kind=change_kind,
                requested_edit=requested_edit,
                edit_command=edit_command,
            ),
        )
        covering[segment.index].append((start, end))
        if excerpt_units(raw[start:end]) <= max_atomic_excerpt_units:
            atomic[segment.index].append((start, end))
    declared_bindings: dict[
        tuple[int, int, RequirementKind], tuple[tuple[int, int, RequirementKind], ...] | None
    ] = {}
    for index, requirement in enumerate(payload.requirements):
        targets = requirement.depends_on
        if index in skipped_text:
            # Its own binding goes with it; no payload names it as a target (targets must be
            # entities, and a text is an identity or a negative).
            continue
        if targets is not None and (
            index not in reply_spans or any(target not in reply_spans for target in targets)
        ):
            issues.append(
                PlannerIssue(
                    "binding_unbound",
                    requirement.segment,
                    "Explicit binding lacks an exact source-bound item.",
                    index,
                )
            )
            continue
        if index not in reply_spans:
            continue
        key = reply_spans[index]
        dependencies = (
            None if targets is None else tuple(sorted({reply_spans[target] for target in targets}))
        )
        if key in declared_bindings and declared_bindings[key] != dependencies:
            issues.append(
                PlannerIssue(
                    "binding_duplicate_conflict",
                    requirement.segment,
                    "Duplicate obligation has contradictory binding declarations.",
                    index,
                )
            )
            continue
        declared_bindings[key] = dependencies
        item = bound[key]
        if dependencies is None or item.kind not in _DEPENDENT_KINDS:
            continue
        # Compare every structurally inferred entity, including partial relation scopes.
        inferred = tuple(
            other_key
            for other_key, other in bound.items()
            if other.kind is RequirementKind.ENTITY
            and other.segment.index == item.segment.index
            and item.start <= other.start
            and other.end <= item.end
            and (other.start, other.end) != (item.start, item.end)
        )
        # Superset rule: the targets must include every contained entity. Extra
        # same-segment targets are a participant list, which only relation, event and
        # negative items have; an attribute, count or identity describes the entities
        # its excerpt contains or, when it contains none, exactly one subject.
        if not set(inferred) <= set(dependencies):
            issues.append(
                PlannerIssue(
                    "binding_inference_conflict",
                    requirement.segment,
                    "Explicit binding disagrees with span-contained entities.",
                    index,
                )
            )
        elif item.kind in _SINGLE_SUBJECT_KINDS and _fans_out(
            len(dependencies), len(inferred), set(dependencies) == set(inferred)
        ):
            issues.append(
                PlannerIssue(
                    "binding_fan_out",
                    requirement.segment,
                    "Explicit binding names more subjects than the excerpt describes.",
                    index,
                )
            )
        bound[key] = replace(
            item,
            explicit_dependencies=dependencies,
            binding_evidence="explicit_agrees" if inferred else "explicit_no_inference",
        )
    # Identity text (a name, a quoted sign) is not a scene: an object extracted from
    # inside it would become a physical requirement the prompt never made.
    # A text left unbound for ambiguity is identity text at each of its places.
    refused_identity: set[tuple[int, int]] = set()
    identities = [
        (identity.segment.index, identity.start, identity.end)
        for identity in bound.values()
        if identity.kind is RequirementKind.IDENTITY
    ] + text_spans
    for identity_segment, identity_start, identity_end in identities:
        for other in bound.values():
            if (
                other.kind is RequirementKind.ENTITY
                and other.segment.index == identity_segment
                and identity_start <= other.start
                and other.end <= identity_end
                and (other.start, other.end) != (identity_start, identity_end)
                and (identity_start, identity_end) not in refused_identity
            ):
                refused_identity.add((identity_start, identity_end))
                issues.append(
                    PlannerIssue(
                        "binding_entity_in_identity",
                        identity_segment,
                        "An entity lies inside identity text.",
                    )
                )
    # Non-visual excerpts are located for advisory issues only; they never excuse
    # uncovered words, so the advisory list agrees with the coverage verdict.
    for declared in payload.non_visual:
        _locate(raw, by_index, declared.segment, declared.excerpt, issues)
    for segment in segments:
        if not atomic[segment.index]:
            code: PlannerIssueCode = (
                "segment_not_atomic" if covering[segment.index] else "segment_uncovered"
            )
            issues.append(PlannerIssue(code, segment.index, segment.text))
            continue
        missing = uncovered_alnum_spans(raw, segment, atomic[segment.index])
        if missing:
            issues.append(
                PlannerIssue(
                    "words_uncovered", segment.index, " ".join(raw[a:b] for a, b in missing)
                )
            )
            uncovered_spans.extend((segment.index, a, b) for a, b in missing)
    ordered = tuple(
        sorted(bound.values(), key=lambda item: (item.start, item.end, item.kind.value))
    )
    count = len(payload.requirements)
    trace = PlannerReplyTrace(
        item_spans=tuple(item_spans.get(index) for index in range(count)),
        duplicate_of=tuple(duplicate_of.get(index) for index in range(count)),
        segment_spans=tuple((item.index, item.start, item.end) for item in segments),
        uncovered=tuple(uncovered_spans),
    )
    return ordered, tuple(issues), tuple(credited), trace


def _locate(
    raw: str,
    by_index: Mapping[int, PromptSegment],
    index: int,
    excerpt: str,
    issues: list[PlannerIssue],
    item: int | None = None,
    *,
    exact: bool = True,
) -> tuple[PromptSegment, int, int] | None:
    segment = by_index.get(index)
    if segment is None or segment.declared_kind is not None:
        issues.append(PlannerIssue("segment_invalid", index, excerpt, item))
        return None
    located = locate_excerpt(raw, segment, excerpt, prefer_exact=exact)
    if located is None:
        issues.append(PlannerIssue("excerpt_not_found", index, excerpt, item))
        return None
    return segment, located[0], located[1]


@dataclass(frozen=True, slots=True)
class PlannerReplyAnalysis:
    """One resolution of a planner reply: its bound items, its issues and its recorded detail."""

    bound: tuple[BoundRequirement, ...]
    issues: tuple[PlannerIssue, ...]
    detail: PlannerAttemptDetail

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
            "uncovered_word_segment_count": sum(
                item.code == "words_uncovered" for item in self.issues
            ),
            "detail": self.detail,
        }


def analyse_planner_reply(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    max_atomic_excerpt_units: int,
) -> PlannerReplyAnalysis:
    """Resolve a planner reply once and record where each finding sits (offsets, no text).

    Every attempt that parses a payload builds its detail here, so no provider path can mint a
    parsed attempt with an empty record. A span outside the prompt is an internal defect and
    raises; a bound overrun is recorded as ``truncation`` and the outcome becomes a domain failure.
    """

    bound, issues, trace = resolve_planner_payload_traced(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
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
                duplicate_of=trace.duplicate_of[index],
                **located,
            )
        )
    entries: list[PlannerDetailIssue] = []
    for issue in issues:
        span = None
        if issue.code in {"segment_uncovered", "segment_not_atomic"}:
            span = segment_spans.get(issue.segment)
        elif issue.item is not None:
            span = trace.item_spans[issue.item]
        entries.append(
            PlannerDetailIssue(
                code=issue.code,
                blocking=issue.blocking,
                item=issue.item,
                segment=issue.segment,
                start=None if span is None else span[0],
                end=None if span is None else span[1],
            )
        )
    entries.sort(key=PlannerDetailIssue.sort_key)
    runs = [
        PlannerDetailUncovered(
            segment=segment, start=start, end=end, units=max(1, excerpt_units(raw[start:end]))
        )
        for segment, start, end in sorted(trace.uncovered)
    ]
    for span_start, span_end in (
        *(item for item in trace.item_spans if item is not None),
        *((start, end) for _, start, end in trace.uncovered),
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
        item_count=len(items),
        issue_count=len(entries),
        blocking_issue_count=sum(item.blocking for item in entries),
        uncovered_count=len(runs),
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
    return PlannerReplyAnalysis(bound=bound, issues=issues, detail=detail)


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


_CARRIER_ROLES: Final = frozenset({"present", "absent"})


def _carrier_places(
    raw: str,
    by_index: Mapping[int, PromptSegment],
    payload: RequirementPlannerPayload,
) -> dict[int, tuple[int, int] | None]:
    """The one place of each carrier whose excerpt matches several, or None when still unclear.

    A text that occurs inside a longer text of the same reply (``OPEN`` inside the new
    ``OPEN NOW``) is not ambiguous: the occurrences inside another, uniquely placed carrier
    are the other text's. Of what is left, the one occurrence spelled exactly as the excerpt
    is the text (``CAFE`` the sign, not the plain word ``cafe``), else the one occurrence
    inside a quoted span. Two equal texts at two places, or any doubt, stay ambiguous.
    """

    places: dict[int, tuple[tuple[int, int], ...]] = {}
    for index, requirement in enumerate(payload.requirements):
        segment = by_index.get(requirement.segment)
        role = carrier_role(
            kind=requirement.kind,
            change_kind=requirement.change_kind,
            requested_edit=requirement.requested_edit,
        )
        if segment is not None and segment.declared_kind is None and role in _CARRIER_ROLES:
            places[index] = excerpt_occurrences(
                raw, segment, requirement.excerpt, prefer_exact=False
            )
    anchors = {index: spans[0] for index, spans in places.items() if len(spans) == 1}
    quoted = quoted_spans(raw)
    chosen: dict[int, tuple[int, int] | None] = {}
    for index, spans in places.items():
        if len(spans) < 2:
            continue
        left = [
            span
            for span in spans
            if not any(
                other != index and anchor != span and anchor[0] <= span[0] and span[1] <= anchor[1]
                for other, anchor in anchors.items()
            )
        ]
        exact = [
            span for span in left if raw[span[0] : span[1]] == payload.requirements[index].excerpt
        ]
        inside = [
            span
            for span in left
            if any(open_ <= span[0] and span[1] <= close for open_, close in quoted)
        ]
        chosen[index] = next((found[0] for found in (left, exact, inside) if len(found) == 1), None)
    return chosen


def _repeated_places(
    raw: str,
    by_index: Mapping[int, PromptSegment],
    payload: RequirementPlannerPayload,
    endpoints: set[int],
) -> dict[int, tuple[int, int] | None]:
    """The place of each item that names a word the segment repeats and no binding names.

    Such an item only covers words, so its place is read from the reply order: of the items
    that share one set of places, the first takes the first place, the second the second, and
    so on, in one pool across kinds. An item past the last place maps to None (refused). A
    binding endpoint never takes part (its place must be unique, or it is ambiguous), and a
    text carrier has its own rule (``_carrier_places``). Fewer items than places leave the
    later places uncovered, which the coverage verdict reports.
    """

    groups: dict[tuple[int, tuple[tuple[int, int], ...]], list[int]] = {}
    for index, requirement in enumerate(payload.requirements):
        segment = by_index.get(requirement.segment)
        if segment is None or segment.declared_kind is not None or index in endpoints:
            continue
        role = carrier_role(
            kind=requirement.kind,
            change_kind=requirement.change_kind,
            requested_edit=requirement.requested_edit,
        )
        if role in _CARRIER_ROLES:
            continue
        places = excerpt_occurrences(raw, segment, requirement.excerpt)
        if len(places) > 1:
            groups.setdefault((segment.index, places), []).append(index)
    pooled: dict[int, tuple[int, int] | None] = {}
    for (_segment, places), indexes in groups.items():
        for position, index in enumerate(indexes):
            pooled[index] = places[position] if position < len(places) else None
    return pooled


def _text_unbound(segment: int, item: int | None = None) -> PlannerIssue:
    return PlannerIssue("text_unbound", segment, "A text item did not bind to the prompt.", item)


CarrierKey = tuple[str, int, int, Polarity]


def _carrier_keys(
    raw: str,
    items: Iterable[tuple[str, int, int, RequirementKind, ChangeKind | None, bool, str | None]],
) -> frozenset[CarrierKey]:
    """The joined carrier spans of ``(segment, start, end, kind, change_kind, flagged, id)``."""

    pieces: list[CarrierPiece] = []
    for segment, start, end, kind, change_kind, flagged, identity in items:
        role = carrier_role(kind=kind, change_kind=change_kind, requested_edit=flagged)
        if role == "present" or role == "absent":
            pieces.append(CarrierPiece(segment, start, end, role, identity))
    return frozenset(
        (found.segment, found.start, found.end, found.polarity)
        for found in join_carriers(raw, pieces)
    )


class TextBaseline(NamedTuple):
    """What a repair is held to about text: the first reply's carriers and its unbound texts.

    ``unbound`` counts the first reply's text items that did not bind (``text_unbound``): a repair
    that drops such an item must not turn "unverified" into "no text was asked", so the repaired
    ledger keeps at least this count (``carry_unbound_text``).
    """

    carriers: frozenset[CarrierKey]
    unbound: int


def text_baseline(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload | None,
    *,
    max_atomic_excerpt_units: int,
) -> TextBaseline | None:
    """The text baseline of a reply, read through the ledger's own binding.

    None (no readable reply or no plan) has no baseline: a repair after it is held to nothing
    (a recorded residual shared with R-259), while an empty set is a readable reply without text.
    """

    if payload is None:
        return None
    bound, issues = resolve_planner_payload(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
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
            )
            for item in bound
            if item.provider_authored
        ),
    )
    return TextBaseline(carriers, sum(issue.code == "text_unbound" for issue in issues))


def text_carrier_spans(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload | None,
    *,
    max_atomic_excerpt_units: int,
) -> frozenset[CarrierKey] | None:
    """The joined text carrier spans of a reply (``text_baseline`` without the unbound count)."""

    baseline = text_baseline(original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units)
    return None if baseline is None else baseline.carriers


def carry_unbound_text(
    ledger: RequirementLedger, baseline: TextBaseline | None
) -> RequirementLedger:
    """The repaired ledger with at least the first reply's unbound text count.

    The count is a negative fact about the job's text: a repair reply that leaves out the item
    the first reply could not bind must still read "a text was asked and could not be bound".
    """

    if baseline is None or ledger.unbound_text_items >= baseline.unbound:
        return ledger
    return ledger.model_copy(update={"unbound_text_items": baseline.unbound})


def repair_changes_text(
    first: TextBaseline | None,
    original: PromptEnvelope,
    requirements: Iterable[LedgerRequirement],
) -> bool:
    """True when a repaired ledger's text carriers differ from the first reply's.

    Added, moved, widened, re-polarised or dropped: a repair may keep the texts the first reply
    named, never change what the image is checked for. ``first`` None (no baseline) holds nothing.
    """

    if first is None:
        return False
    repaired = _carrier_keys(
        original.raw_content,
        (
            (
                item.source.locator.rpartition("[")[0],
                item.source.start,
                item.source.end,
                item.kind,
                item.change_kind,
                item.requested_edit,
                item.id,
            )
            for item in requirements
            if item.source.start is not None and item.source.end is not None
        ),
    )
    return repaired != first.carriers


def flagged_negative_spans(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload | None,
    *,
    max_atomic_excerpt_units: int,
) -> frozenset[tuple[int, int]]:
    """The source spans of the payload's negative items that carry ``requested_edit``.

    Read through the same binding as a ledger (``resolve_planner_payload``), so a flag that
    binding would demote or refuse is not counted. None (no readable reply or no plan) has none.
    """

    if payload is None:
        return frozenset()
    bound, _ = resolve_planner_payload(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
    return frozenset(
        (item.start, item.end)
        for item in bound
        if item.provider_authored and item.kind is RequirementKind.NEGATIVE and item.requested_edit
    )


def flagged_event_spans(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload | None,
    *,
    max_atomic_excerpt_units: int,
) -> frozenset[tuple[int, int]]:
    """The source spans of the payload's event items that carry ``edit_command``.

    Read through the same binding as a ledger, like ``flagged_negative_spans``. None (no readable
    reply or no plan) has none.
    """

    if payload is None:
        return frozenset()
    bound, _ = resolve_planner_payload(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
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


def ledger_from_planner_payload(
    *,
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None,
    payload: RequirementPlannerPayload,
    extraction_method: ExtractionMethod,
    provider_id: str,
    attempts: tuple[PlannerAttemptEvidence, ...],
    max_atomic_excerpt_units: int,
    min_blocking_uncovered_run_units: int,
    max_uncovered_unit_fraction: float,
    edit_instruction: bool,
    order_verdicts: OrderCheckVerdicts | None,
) -> RequirementLedger:
    """Bind a provider reply to exact source spans and mint stable application IDs.

    ``edit_instruction`` (T-LEDGER-FOLD, decision 559) says the prompt is an instruction to edit
    an existing image, not a description of one; required, no default, so a caller that cannot
    know passes ``False`` and keeps the unfolded ledger. Only an edit instruction folds
    (``fold_edit_fragments``): a generation or described-image ledger is built exactly as before.
    ``order_verdicts`` (T-FOLD-RISKS) is the second key of the fold: ``None`` when the profile's
    ``edit_fold_check`` is ``off``, else the checker's verdicts (possibly none); required, no
    default. An edit instruction also marks the ledger ``edit_job`` (exemption authority).
    """

    _validate_prompt_roles(original, enhanced)
    if extraction_method is ExtractionMethod.STRUCTURED:
        raise ValueError("provider payloads require a provider extraction method")
    if type(edit_instruction) is not bool:
        raise ValueError("edit_instruction must be a boolean")
    requirements, issues, credited = resolve_planner_credit(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
    folded: tuple[FoldedFragment, ...] = ()
    if edit_instruction:
        requirements, credited, folded = fold_edit_fragments(
            original,
            requirements,
            credited,
            max_atomic_excerpt_units=max_atomic_excerpt_units,
            order_verdicts=order_verdicts,
        )
    coverage_verdict = assess_coverage(
        original,
        requirements,
        credited=credited,
        max_atomic_excerpt_units=max_atomic_excerpt_units,
        min_blocking_uncovered_run_units=min_blocking_uncovered_run_units,
        max_uncovered_unit_fraction=max_uncovered_unit_fraction,
    )
    diagnostics = [
        LedgerDiagnostic(
            code=f"planner_{code}",
            message=(
                "The planner reply has an unresolved explicit binding refusal."
                if code.startswith("binding_")
                else "The planner reply left a prompt segment without an atomic requirement."
            ),
        )
        for code in dict.fromkeys(item.code for item in issues if item.blocking)
    ]
    if not requirements and not diagnostics:
        diagnostics.append(
            LedgerDiagnostic(
                code="planner_segment_uncovered",
                message="The planner reply did not bind every prompt segment to exact source text.",
            )
        )
    return _ledger(
        original,
        enhanced,
        requirements=[]
        if any(item.code.startswith("binding_") for item in issues)
        else list(requirements),
        diagnostics=diagnostics,
        attempts=attempts,
        provider_id=provider_id,
        extraction_method=extraction_method,
        coverage_verdict=coverage_verdict,
        planner_payload_version="3" if payload.contract_version == "3" else None,
        clarification=payload.clarification,
        unbound_text_items=sum(item.code == "text_unbound" for item in issues),
        folded_fragments=() if any(item.code.startswith("binding_") for item in issues) else folded,
        edit_job=edit_instruction,
    )


# Protocol-bound: the change kinds that mark an event as a verb ordering an object-level edit
# ("replace", "add", "remove" in any language). A subset of ``ChangeKind``, the same class as
# ``ALLOWED_NEGATIVE_CHANGE_KINDS``; not a deployment choice.
_EDIT_VERB_CHANGE_KINDS: Final = frozenset(
    {ChangeKind.OBJECT_ADD, ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE}
)


# Protocol-bound: the kinds that qualify an entity (a number, a property, a relation, a name). A
# negative holding one of them states more than "this object": narrowing it would loosen or change
# the check ("no more than two dogs"), so such a negative keeps its span.
_QUALIFYING_KINDS: Final = frozenset(
    {
        RequirementKind.COUNT,
        RequirementKind.ATTRIBUTE,
        RequirementKind.RELATION,
        RequirementKind.IDENTITY,
    }
)


def _order_has_carrier(
    event: BoundRequirement,
    requirements: tuple[BoundRequirement, ...],
    checked_taken: tuple[Span, ...] | None = None,
) -> bool:
    """True when a flagged command event's order is still carried by a retained requirement.

    ``checked_taken`` (T-FOLD-RISKS) is the checker's reading of the entities the order takes
    away, ``None`` when no check ran. With a check, every taken span must be an entity of the
    event's segment that a retained flagged negative covers, a removing or replacing order must
    take at least one. That closes the hole of the incoming-only rule below, whose outgoing set
    comes from the planner's change-kind tags: a replaced entity tagged ``layout`` or left
    untagged is missing from it, but the checker's reading still demands its own negative.

    Dropping the event is safe only when a requirement tied to THIS event's own objects still
    states the edit (decision 562). Tied means the event's declared dependency entities, never
    just the segment: a second order next to it ("... and remove the hat") has its own objects.

    * ``object_add``: a retained non-event ``object_add`` requirement that is one of the event's
      declared dependencies (the entity to add).
    * ``object_remove`` and ``object_replace``: a provider-authored flagged negative whose span
      contains or equals one of the event's dependency entities, or that declares one of them as
      its dependency (a negative is never dropped, and a re-span keeps its entity).
    * ``object_replace`` whose dependencies are only the incoming (``object_add``) entities, as in
      a reply that links "into Y" to Y alone: carried by a flagged negative of the segment only
      when every entity the segment takes away (``object_remove``/``object_replace``) is covered
      by such a negative, so no second removal is left without its carrier.

    Otherwise the event is the only carrier of the order and stays, so the job goes to review.
    """

    same = [item for item in requirements if item.segment.index == event.segment.index]
    by_key = {(item.start, item.end, item.kind): item for item in same}
    linked = [by_key[key] for key in event.explicit_dependencies or () if key in by_key]
    if event.change_kind is ChangeKind.OBJECT_ADD:
        return any(
            item.kind is not RequirementKind.EVENT and item.change_kind is ChangeKind.OBJECT_ADD
            for item in linked
        )
    negatives = [
        item
        for item in same
        if item.provider_authored and item.kind is RequirementKind.NEGATIVE and item.requested_edit
    ]

    def takes(negative: BoundRequirement, target: BoundRequirement) -> bool:
        return (negative.start <= target.start and target.end <= negative.end) or (
            target.start,
            target.end,
            target.kind,
        ) in (negative.explicit_dependencies or ())

    taken_items: list[BoundRequirement] = []
    if checked_taken is not None:
        entity_at = {
            (item.start, item.end): item for item in same if item.kind is RequirementKind.ENTITY
        }
        for span in checked_taken:
            taken_item = entity_at.get(span)
            if taken_item is None or not any(takes(negative, taken_item) for negative in negatives):
                return False
            taken_items.append(taken_item)
        if not taken_items and event.change_kind in {
            ChangeKind.OBJECT_REMOVE,
            ChangeKind.OBJECT_REPLACE,
        }:
            return False
    entities = [item for item in linked if item.kind is RequirementKind.ENTITY]
    if any(takes(negative, entity) for negative in negatives for entity in entities):
        return True
    if event.change_kind is not ChangeKind.OBJECT_REPLACE or not negatives:
        return False
    if not entities or any(entity.change_kind is not ChangeKind.OBJECT_ADD for entity in entities):
        return False
    outgoing = [
        item
        for item in same
        if item.kind is RequirementKind.ENTITY
        and item.change_kind in {ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE}
    ]
    return bool(outgoing) and all(
        any(takes(negative, item) for negative in negatives) for item in outgoing
    )


def _only_command_words_remain(
    raw: str,
    negative: BoundRequirement,
    target: BoundRequirement,
    requirements: Iterable[BoundRequirement],
    confirmed: Mapping[Span, object] | None = None,
) -> bool:
    """True when every letter or digit of ``negative`` outside ``target`` is a flagged command.

    The residue of a re-span ("Đổi" in "Đổi bát mì") must be the planner's own flagged command
    event; an exception ("except the cat") or a new object ("with a dog") is unflagged text and
    keeps the span. Characters, not words: no word list, any script. With a check
    (``confirmed`` not None) the event must also be one the checker confirmed as an order.
    """

    covered = [(target.start, target.end)] + [
        (item.start, item.end)
        for item in requirements
        if item.provider_authored
        and item.kind is RequirementKind.EVENT
        and item.edit_command
        and item.segment.index == negative.segment.index
        and (confirmed is None or (item.start, item.end) in confirmed)
    ]
    return all(
        any(start <= position < end for start, end in covered) or not raw[position].isalnum()
        for position in range(negative.start, negative.end)
    )


# Protocol-bound: the kinds that can declare ``depends_on`` on both the taken and the added object,
# so the only kinds a replace order's connective ("into", "with") can arrive as.
_CONNECTIVE_KINDS: Final = frozenset({RequirementKind.RELATION, RequirementKind.EVENT})


def _edit_connectives(requirements: tuple[BoundRequirement, ...]) -> list[BoundRequirement]:
    """The unflagged items that only link the taken object to its replacement (decision 568).

    "Đổi bát mì thành bát phở bò": the planner flags the verb but types "thành" as a normal
    relation (the wire refuses a flag on a relation), so the fold had nothing to drop. Structure
    only, every miss keeps the item (S27, no word list): an unflagged relation or event tagged
    ``object_replace`` whose declared dependencies are exactly two entities of its segment, X (taken
    by a flagged negative) and Y (an ``object_add`` entity no negative takes); a flagged
    ``object_replace`` command event of the segment depends on X or Y; the item's span overlaps
    no other item (it holds no thing) and nothing declares a dependency on it. A real relation
    ("on the table", "next to Y") has another change kind or another dependency set and stays.
    At most one item folds per (X, Y) pair: when two or more qualify ("with" and "in the same
    pose"), none does and the ledger stays in review.
    """

    keyed = {(item.segment.index, item.start, item.end, item.kind): item for item in requirements}
    negatives = [
        item
        for item in requirements
        if item.provider_authored and item.kind is RequirementKind.NEGATIVE and item.requested_edit
    ]
    referenced = {key for item in requirements for key in item.explicit_dependencies or ()}

    def takes(negative: BoundRequirement, target: BoundRequirement) -> bool:
        return negative.segment.index == target.segment.index and (
            (negative.start <= target.start and target.end <= negative.end)
            or (target.start, target.end, target.kind) in (negative.explicit_dependencies or ())
        )

    candidates: dict[frozenset[tuple[int, int, int, RequirementKind]], list[BoundRequirement]] = {}
    for item in requirements:
        dependencies = item.explicit_dependencies
        if (
            not item.provider_authored
            or item.kind not in _CONNECTIVE_KINDS
            or item.change_kind is not ChangeKind.OBJECT_REPLACE
            or item.requested_edit
            or item.edit_command
            or dependencies is None
            or len(dependencies) != 2
            or (item.start, item.end, item.kind) in referenced
            or any(
                other is not item
                and other.segment.index == item.segment.index
                and other.start < item.end
                and item.start < other.end
                for other in requirements
            )
        ):
            continue
        first = keyed.get((item.segment.index, *dependencies[0]))
        second = keyed.get((item.segment.index, *dependencies[1]))
        if (
            first is None
            or second is None
            or first.kind is not RequirementKind.ENTITY
            or second.kind is not RequirementKind.ENTITY
        ):
            continue
        for taken, added in ((first, second), (second, first)):
            if (
                taken is not added
                and added.change_kind is ChangeKind.OBJECT_ADD
                and any(takes(negative, taken) for negative in negatives)
                and not any(takes(negative, added) for negative in negatives)
                and any(
                    command.provider_authored
                    and command.kind is RequirementKind.EVENT
                    and command.edit_command
                    and command.change_kind is ChangeKind.OBJECT_REPLACE
                    and command.segment.index == item.segment.index
                    and {(end.start, end.end, end.kind) for end in (taken, added)}
                    & set(command.explicit_dependencies or ())  # the order names X or Y
                    for command in requirements
                )
            ):
                pair = frozenset(
                    (item.segment.index, end.start, end.end, end.kind) for end in (taken, added)
                )
                candidates.setdefault(pair, []).append(item)
                break
    # One connective links one taken object to one replacement. A second item over the same pair
    # ("in the same pose") may be a real constraint, so no item of a shared pair folds.
    return [items[0] for items in candidates.values() if len(items) == 1]


def fold_edit_fragments(
    original: PromptEnvelope,
    requirements: tuple[BoundRequirement, ...],
    credited: tuple[CreditedSpan, ...],
    *,
    max_atomic_excerpt_units: int,
    order_verdicts: OrderCheckVerdicts | None,
) -> tuple[tuple[BoundRequirement, ...], tuple[CreditedSpan, ...], tuple[FoldedFragment, ...]]:
    """Keep edit-instruction fragments that name no visible thing out of the audited ledger.

    Only structure decides (kind, change kind, declared bindings, spans), never a word list, so
    it holds in every language. ``order_verdicts`` is the optional second key (T-FOLD-RISKS,
    decision 562): ``None`` folds on the planner's flag alone, an object (even an empty one)
    additionally requires the checker's ``order`` verdict for every flagged event the fold drops
    or relies on, so the result is always a subset of the flag-only fold. Two fail-closed
    classes, each matched exactly, any miss keeps the item as it is:

    * ``edit_verb_event``: a provider event the planner flagged ``requested_edit`` (bound as
      ``edit_command``, decision 561: the event IS the edit operation, not an action the image
      shows; it never reaches the ledger requirement), tagged
      with an object-level change kind, with a declared non-empty ``depends_on``, overlapping
      no entity span, sharing its span with no other item, and whose order survives in a
      retained carrier of its segment (``_order_has_carrier``, decision 562). Dropped; its span
      is credited so the words stay covered. An event without the flag is kept: a depicted
      action ("add a dog catching a ball") is never dropped, on an edit job or any other.
    * ``requested_edit_negative_respan``: a provider negative flagged ``requested_edit`` whose
      only dependency (declared, else the entities inside its span) is one entity strictly
      inside its span, whose span holds no count, attribute, relation or identity item, and
      whose every other word lies inside a flagged command-event span of its segment (the
      verb of the order, never an exception or a new object; decision 562).
      Narrowed to that entity's span (kind, flag and change kind unchanged, no explicit
      binding, as the planner's own clean form); the original span is credited. It stays an
      audited requirement; nothing is exempted (F1, decision 516).

    * ``edit_connective`` (``_edit_connectives``): the one unflagged relation or event linking the
      taken object to its replacement of a flagged replace order. Dropped, its span credited; two
      such items over one pair fold neither.

    A fold that would leave no requirement is not applied. Everything is decided on the input
    list, never on earlier folds, so the result does not depend on order.
    """

    raw = original.raw_content
    confirmed = (
        None
        if order_verdicts is None
        else {
            span: verdict
            for span, verdict in order_verdicts.verdicts.items()
            if verdict.role == "order"
        }
    )
    check_sha = None if order_verdicts is None else order_verdicts.response_sha256
    entities = [item for item in requirements if item.kind is RequirementKind.ENTITY]
    occupied = Counter((item.start, item.end) for item in requirements)
    keys = {(item.start, item.end, item.kind) for item in requirements}
    # An item another item declares a dependency on keeps its key: dropping or re-spanning it
    # would leave that declared binding pointing at nothing.
    referenced = {key for item in requirements for key in item.explicit_dependencies or ()}

    def inside(item: BoundRequirement) -> list[BoundRequirement]:
        return [
            entity
            for entity in entities
            if entity.segment.index == item.segment.index
            and item.start <= entity.start
            and entity.end <= item.end
            and (entity.start, entity.end) != (item.start, item.end)
        ]

    dropped: list[BoundRequirement] = []
    respanned: dict[BoundRequirement, BoundRequirement] = {}
    change_of: dict[BoundRequirement, ChangeKind] = {}
    new_keys: set[tuple[int, int, RequirementKind]] = set()
    for item in requirements:
        change = item.change_kind
        if (
            not item.provider_authored
            or change is None
            or (item.start, item.end, item.kind) in referenced
        ):
            continue
        change_of[item] = change
        contained = inside(item)
        if (
            item.kind is RequirementKind.EVENT
            and item.edit_command
            and change in _EDIT_VERB_CHANGE_KINDS
            and item.explicit_dependencies
            and not item.requested_edit
            and not any(
                entity.segment.index == item.segment.index
                and entity.start < item.end
                and item.start < entity.end
                for entity in entities
            )
            and occupied[(item.start, item.end)] == 1
            and (
                _order_has_carrier(item, requirements)
                if confirmed is None
                else (item.start, item.end) in confirmed
                and _order_has_carrier(item, requirements, confirmed[(item.start, item.end)].taken)
            )
        ):
            dropped.append(item)
        elif (
            item.kind is RequirementKind.NEGATIVE
            and item.requested_edit
            and len(contained) == 1
            and not any(
                other.kind in _QUALIFYING_KINDS
                and other.segment.index == item.segment.index
                and item.start <= other.start
                and other.end <= item.end
                for other in requirements
            )
        ):
            target = contained[0]
            target_key = (target.start, target.end, RequirementKind.ENTITY)
            declared = item.explicit_dependencies
            new_key = (target.start, target.end, RequirementKind.NEGATIVE)
            if (
                (declared is not None and set(declared) != {target_key})
                or (new_key in keys or new_key in new_keys)
                or not _only_command_words_remain(raw, item, target, requirements, confirmed)
            ):
                continue
            new_keys.add(new_key)
            respanned[item] = replace(
                item,
                start=target.start,
                end=target.end,
                explicit_dependencies=None,
                binding_evidence=None,
            )
    connectives = _edit_connectives(requirements)
    change_of.update(dict.fromkeys(connectives, ChangeKind.OBJECT_REPLACE))
    dropped.extend(connectives)
    if not dropped and not respanned:
        return requirements, credited, ()
    if len(dropped) >= len(requirements):
        return requirements, credited, ()
    folded: list[FoldedFragment] = []
    extra: list[CreditedSpan] = []
    for item in dropped:
        folded.append(
            FoldedFragment(
                reason="edit_connective" if item in connectives else "edit_verb_event",
                kind=item.kind,
                start=item.start,
                end=item.end,
                change_kind=change_of[item],
                order_check_sha256=check_sha,
            )
        )
    for item, kept in respanned.items():
        folded.append(
            FoldedFragment(
                reason="requested_edit_negative_respan",
                kind=item.kind,
                start=item.start,
                end=item.end,
                kept_start=kept.start,
                kept_end=kept.end,
                change_kind=change_of[item],
                order_check_sha256=check_sha,
            )
        )
    for item in (*dropped, *respanned):
        if excerpt_units(raw[item.start : item.end]) <= max_atomic_excerpt_units:
            extra.append((item.segment.index, item.start, item.end))
    kept_items = [respanned.get(item, item) for item in requirements if item not in dropped]
    ordered = tuple(sorted(kept_items, key=lambda item: (item.start, item.end, item.kind.value)))
    folded.sort(key=lambda fragment: (fragment.start, fragment.end, fragment.reason))
    return ordered, (*credited, *extra), tuple(folded)


@dataclass(frozen=True, slots=True)
class OrderCandidate:
    """One flagged command event the order check may confirm (source spans and prompt text)."""

    start: int
    end: int
    excerpt: str
    segment_index: int
    segment_text: str
    # The entity items of the same segment, in prompt order: (start, end, excerpt).
    entities: tuple[tuple[int, int, str], ...]


def planner_order_candidates(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload | None,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[OrderCandidate, ...]:
    """The flagged provider events of a reply, bound like a ledger, for the order check.

    Every event the planner flagged ``requested_edit`` (bound as ``edit_command``) is a
    candidate, ordered by span; an unreadable reply or none flagged has none. The check can only
    keep events, so a candidate the fold would not drop anyway costs nothing but a verdict.
    """

    if payload is None:
        return ()
    bound, _ = resolve_planner_payload(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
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
            if other.kind is RequirementKind.ENTITY and other.segment.index == item.segment.index
        )
        candidates.append(
            OrderCandidate(
                start=item.start,
                end=item.end,
                excerpt=raw[item.start : item.end],
                segment_index=item.segment.index,
                segment_text=item.segment.text,
                entities=entities,
            )
        )
    return tuple(candidates)


def assess_coverage(
    original: PromptEnvelope,
    requirements: tuple[BoundRequirement, ...],
    *,
    credited: Sequence[CreditedSpan] = (),
    max_atomic_excerpt_units: int,
    min_blocking_uncovered_run_units: int,
    max_uncovered_unit_fraction: float,
) -> CoverageVerdict:
    """Measure atomic source spans without a language-specific vocabulary.

    Only application-typed segments and planner excerpts of at most
    ``max_atomic_excerpt_units`` units cover words; a long span would otherwise
    excuse every word it contains, which is the hole this measure closes. ``credited``
    adds the already-atomic spans of an ambiguous present text (it binds no requirement,
    so its words must not distrust the rest of the ledger).
    """

    _require_atomic_limit(max_atomic_excerpt_units)
    if type(min_blocking_uncovered_run_units) is not int or min_blocking_uncovered_run_units < 1:
        raise ValueError("minimum blocking uncovered run must be a positive integer")
    if type(max_uncovered_unit_fraction) is not float or not 0 <= max_uncovered_unit_fraction < 1:
        raise ValueError("maximum uncovered fraction must be a float in [0, 1)")
    total = 0
    uncovered = 0
    longest = 0
    raw = original.raw_content
    for segment in segment_prompt(original):
        total += excerpt_units(segment.text)
        cursor = segment.start
        spans = sorted(
            (item.start, item.end)
            for item in requirements
            if item.segment.index == segment.index
            and (
                not item.provider_authored
                or excerpt_units(raw[item.start : item.end]) <= max_atomic_excerpt_units
            )
        ) + sorted((start, end) for index, start, end in credited if index == segment.index)
        spans.sort()
        for start, end in spans:
            if start > cursor:
                units = excerpt_units(raw[cursor:start])
                uncovered += units
                longest = max(longest, units)
            cursor = max(cursor, end)
        if cursor < segment.end:
            units = excerpt_units(raw[cursor : segment.end])
            uncovered += units
            longest = max(longest, units)
    if (
        total == 0
        or longest >= min_blocking_uncovered_run_units
        or uncovered / total > max_uncovered_unit_fraction
    ):
        return CoverageVerdict.NEEDS_REVIEW
    return CoverageVerdict.TRUSTED


# Kinds with one subject: they bind the entities their excerpt contains, else one entity.
_SINGLE_SUBJECT_KINDS = frozenset(
    {RequirementKind.ATTRIBUTE, RequirementKind.COUNT, RequirementKind.IDENTITY}
)


def _fans_out(targets: int, contained: int, same_set: bool) -> bool:
    """Return whether a single-subject item names subjects beyond its excerpt."""

    return not same_set if contained else targets > 1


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
    planner_payload_version: Literal["3"] | None = None,
    clarification: PlannerClarification | None = None,
    unbound_text_items: int = 0,
    folded_fragments: tuple[FoldedFragment, ...] = (),
    edit_job: bool = False,
) -> RequirementLedger:
    raw = original.raw_content
    minted: list[tuple[BoundRequirement, str, str]] = []
    for item in requirements:
        locator = f"{item.segment.locator}[{item.start}:{item.end}]"
        text = raw[item.start : item.end]
        minted.append((item, locator, _requirement_id(original.sha256, locator, item.kind, text)))
    ledger_requirements: list[LedgerRequirement] = []
    minted_ids = {(item.start, item.end, item.kind): item_id for item, _, item_id in minted}
    for item, locator, requirement_id in minted:
        # A dependent requirement relies on each entity whose span it strictly contains
        # in the same segment: a structural derivation that needs no vocabulary. On an edit job
        # a flagged removal order also relies on the entity it names with the SAME span (the
        # re-spanned or planner-clean form of "remove the hat"): the link tells the post-edit
        # rules which entity the order takes away (decision 562) and is the one the wider,
        # un-narrowed span already had. Other jobs keep their ledger bytes.
        names_its_entity = (
            edit_job and item.kind is RequirementKind.NEGATIVE and item.requested_edit
        )
        depends_on = tuple(
            other_id
            for other, _other_locator, other_id in minted
            if item.kind in _DEPENDENT_KINDS
            and other.kind is RequirementKind.ENTITY
            and other.segment.index == item.segment.index
            and item.start <= other.start
            and other.end <= item.end
            and (names_its_entity or (other.start, other.end) != (item.start, item.end))
        )
        if item.explicit_dependencies is not None:
            depends_on = tuple(dict.fromkeys(minted_ids[key] for key in item.explicit_dependencies))
        text = raw[item.start : item.end]
        ledger_requirements.append(
            LedgerRequirement(
                id=requirement_id,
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
                depends_on=depends_on,
                binding_evidence=item.binding_evidence,
                change_kind=item.change_kind,
                requested_edit=item.requested_edit,
            )
        )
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
        requirements=tuple(ledger_requirements),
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
) -> str:
    encoded = f"{prompt_sha256}\x00{locator}\x00{kind.value}\x00{text}".encode()
    return f"req_{hashlib.sha256(encoded).hexdigest()[:24]}"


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

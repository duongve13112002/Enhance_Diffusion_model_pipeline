"""Trusted, source-bound requirement ledger contracts and structured extraction."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Annotated, Any, Final, Literal, Self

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
from image_correction.prompt_segments import (
    PromptSegment,
    excerpt_is_ambiguous,
    excerpt_units,
    locate_excerpt,
    segment_prompt,
    uncovered_alnum_spans,
)
from image_correction.prompts import ParseStatus, PromptEnvelope, PromptFormat, PromptRole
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
]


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
]
# Missing atomic coverage and explicit binding refusals block the ledger. Other
# unmatched excerpts and uncovered words remain advisory and visible to review.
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

    @model_validator(mode="after")
    def validate_detail_evidence(self) -> Self:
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
        if (
            self.schema_error_category is not None
            and self.outcome is not PlannerAttemptOutcome.SCHEMA_FAILURE
        ):
            raise ValueError("schema error category requires schema failure")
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
            raise ValueError("clarification question must be one visible line")
        return value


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
    # F-REMOVAL (wire-v7): true only on a negative item that instructs an edit; strict boolean.
    requested_edit: StrictBool = Field(default=False, exclude_if=lambda value: not value)

    @field_validator("excerpt")
    @classmethod
    def excerpt_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("planner excerpt must not be blank")
        return value

    @model_validator(mode="after")
    def only_a_negative_item_is_flagged(self) -> Self:
        if self.requested_edit and self.kind is not RequirementKind.NEGATIVE:
            raise ValueError("only a negative item may be flagged requested_edit")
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
        graph: dict[str, tuple[str, ...]] = {}
        for index, item in enumerate(self.requirements):
            dependencies = item.depends_on or ()
            if len(dependencies) != len(set(dependencies)):
                raise PydanticCustomError("planner_binding_duplicate", "duplicate binding index")
            if index in dependencies:
                raise PydanticCustomError("planner_binding_self", "self binding is forbidden")
            if any(target < 0 or target >= len(self.requirements) for target in dependencies):
                raise PydanticCustomError("planner_binding_range", "binding index is out of range")
            graph[str(index)] = tuple(str(target) for target in dependencies)
        try:
            _require_acyclic(graph)
        except ValueError as error:
            raise PydanticCustomError(
                "planner_binding_cycle", "binding cycle is forbidden"
            ) from error
        for item in self.requirements:
            if item.depends_on and item.kind not in _DEPENDENT_KINDS:
                raise PydanticCustomError(
                    "planner_binding_kind", "dependent kind cannot bind entities"
                )
            for target_index in item.depends_on or ():
                target = self.requirements[target_index]
                if target.kind is not RequirementKind.ENTITY:
                    raise PydanticCustomError(
                        "planner_binding_target_kind", "binding target must be an entity"
                    )
                if target.segment != item.segment:
                    raise PydanticCustomError(
                        "planner_binding_segment", "cross-segment binding is unsupported"
                    )
        return self


@dataclass(frozen=True, slots=True)
class PlannerIssue:
    """A precise, repairable disagreement between a planner reply and the source."""

    code: PlannerIssueCode
    segment: int
    detail: str
    # Zero-based position of the reply item the issue names; ``None`` for a segment-level issue.
    # Never rendered into a repair prompt, so the prompt digests do not depend on it.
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


# Protocol-bound ceiling shared with RequirementPlannerSettings.max_atomic_excerpt_units.
MAX_ATOMIC_EXCERPT_UNITS_CEILING = 64


def _require_atomic_limit(value: int) -> None:
    if type(value) is not int or not 1 <= value <= MAX_ATOMIC_EXCERPT_UNITS_CEILING:
        raise ValueError(
            "atomic excerpt unit limit must be an integer in "
            f"[1, {MAX_ATOMIC_EXCERPT_UNITS_CEILING}]"
        )


def planner_segments(
    original: PromptEnvelope,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[PromptSegment, ...]:
    """Segment the prompt; a declared kind binds only an atomic segment.

    A declared segment longer than the atomic limit (for example one typed tag or
    JSON value holding a whole sentence) is handed to the planner for decomposition,
    so an explicit catch-all cannot bypass the atomicity rule.
    """

    _require_atomic_limit(max_atomic_excerpt_units)
    return tuple(
        item
        if item.declared_kind is None or excerpt_units(item.text) <= max_atomic_excerpt_units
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


def resolve_planner_payload(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[tuple[BoundRequirement, ...], tuple[PlannerIssue, ...]]:
    """Bind a planner reply to source spans; see ``resolve_planner_payload_traced``."""

    bound, issues, _ = resolve_planner_payload_traced(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
    return bound, issues


def resolve_planner_payload_traced(
    original: PromptEnvelope,
    payload: RequirementPlannerPayload,
    *,
    max_atomic_excerpt_units: int,
) -> tuple[tuple[BoundRequirement, ...], tuple[PlannerIssue, ...], PlannerReplyTrace]:
    """Bind a planner reply to exact source spans and check language-neutral coverage.

    Every untyped segment must contain at least one atomic requirement, meaning an
    excerpt of at most ``max_atomic_excerpt_units`` script-neutral units (see
    ``excerpt_units``); otherwise the segment was omitted or collapsed into one
    catch-all and the issue blocks the ledger. Excerpts that do not occur in their
    segment are never bound, and words outside every atomic or non-visual excerpt
    are reported; both are advisory. Explicitly typed segments are bound by the
    application and never re-labelled.
    """

    _require_atomic_limit(max_atomic_excerpt_units)
    raw = original.raw_content
    segments = planner_segments(original, max_atomic_excerpt_units=max_atomic_excerpt_units)
    by_index = {item.index: item for item in segments}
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
    binding_endpoints = {
        endpoint
        for index, requirement in enumerate(payload.requirements)
        if requirement.depends_on is not None
        for endpoint in (index, *requirement.depends_on)
    }
    for index, requirement in enumerate(payload.requirements):
        located = _locate(raw, by_index, requirement.segment, requirement.excerpt, issues, index)
        if located is None:
            continue
        segment, start, end = located
        item_spans[index] = (start, end)
        if index in binding_endpoints and excerpt_is_ambiguous(raw, segment, requirement.excerpt):
            issues.append(
                PlannerIssue(
                    "binding_ambiguous",
                    requirement.segment,
                    "Explicit binding endpoint matches multiple source occurrences.",
                    index,
                )
            )
            continue
        # A negative requirement authorises no change kind (R-259) unless the planner flagged it
        # as an instruction to edit with a removal-type kind (F-REMOVAL); any other flagged or
        # kind-bearing negative keeps neither, so it can only lose authority here.
        change_kind: ChangeKind | None = requirement.change_kind
        requested_edit = requirement.requested_edit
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
            and (existing.change_kind != change_kind or existing.requested_edit != requested_edit)
        ):
            issues.append(
                PlannerIssue(
                    "change_kind_conflict",
                    requirement.segment,
                    "Duplicate obligation names two different change kinds or edit flags.",
                    index,
                )
            )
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
    refused_identity: set[tuple[int, int]] = set()
    for identity in bound.values():
        if identity.kind is not RequirementKind.IDENTITY:
            continue
        for other in bound.values():
            if (
                other.kind is RequirementKind.ENTITY
                and other.segment.index == identity.segment.index
                and identity.start <= other.start
                and other.end <= identity.end
                and (other.start, other.end) != (identity.start, identity.end)
                and (identity.start, identity.end) not in refused_identity
            ):
                refused_identity.add((identity.start, identity.end))
                issues.append(
                    PlannerIssue(
                        "binding_entity_in_identity",
                        identity.segment.index,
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
    return ordered, tuple(issues), trace


def _locate(
    raw: str,
    by_index: Mapping[int, PromptSegment],
    index: int,
    excerpt: str,
    issues: list[PlannerIssue],
    item: int | None = None,
) -> tuple[PromptSegment, int, int] | None:
    segment = by_index.get(index)
    if segment is None or segment.declared_kind is not None:
        issues.append(PlannerIssue("segment_invalid", index, excerpt, item))
        return None
    located = locate_excerpt(raw, segment, excerpt)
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
) -> RequirementLedger:
    """Bind a provider reply to exact source spans and mint stable application IDs."""

    _validate_prompt_roles(original, enhanced)
    if extraction_method is ExtractionMethod.STRUCTURED:
        raise ValueError("provider payloads require a provider extraction method")
    requirements, issues = resolve_planner_payload(
        original, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
    coverage_verdict = assess_coverage(
        original,
        requirements,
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
    )


def assess_coverage(
    original: PromptEnvelope,
    requirements: tuple[BoundRequirement, ...],
    *,
    max_atomic_excerpt_units: int,
    min_blocking_uncovered_run_units: int,
    max_uncovered_unit_fraction: float,
) -> CoverageVerdict:
    """Measure atomic source spans without a language-specific vocabulary.

    Only application-typed segments and planner excerpts of at most
    ``max_atomic_excerpt_units`` units cover words; a long span would otherwise
    excuse every word it contains, which is the hole this measure closes.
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
        )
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
        # in the same segment: a structural derivation that needs no vocabulary.
        depends_on = tuple(
            other_id
            for other, _other_locator, other_id in minted
            if item.kind in _DEPENDENT_KINDS
            and other.kind is RequirementKind.ENTITY
            and other.segment.index == item.segment.index
            and item.start <= other.start
            and other.end <= item.end
            and (other.start, other.end) != (item.start, item.end)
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

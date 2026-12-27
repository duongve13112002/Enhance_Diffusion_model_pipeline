"""Deterministic admission of reviewed ledger proposals, never live inference."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.config import RequirementPlannerSettings
from image_correction.contracts import CorrectionPolicy, RegistryId, Sha256Digest
from image_correction.language_fields import (
    AuthorityDecision,
    AuthorityScope,
    attach_language_record,
    ledger_requirement_decisions,
    ledger_segment_decisions,
    refuse_ignored_fields,
    requirement_segments,
)
from image_correction.polarity_authority import model_negative_scope
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompt_segments import locate_excerpt, segment_prompt
from image_correction.prompts import ParseStatus, PromptEnvelope, PromptRole
from image_correction.requirement_ledger import (
    CONTEXTUAL_PLANNER_PAYLOAD_VERSION,
    LEDGER_CONTRACT_VERSION,
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementLedger,
    RequirementPlannerPayload,
    check_negation_wire,
    ledger_from_planner_payload,
    planner_segments,
    resolve_planner_payload_traced,
)
from image_correction.vlm_provider_ids import same_stored_identity

# Protocol-bound: the planner implements one normal call and one bounded retry.
_RETRY_FAILURES = frozenset(
    {
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
    }
)
LEDGER_FAILURE_CODES = frozenset({"planner_incomplete", "planner_execution_failed"})
# Only output failures with a recorded response from the configured model qualify.
_QWEN_OUTPUT_FAILURES = frozenset(
    {
        PlannerQwenFailureCode.INVALID_COMPLETION,
        PlannerQwenFailureCode.TRUNCATED_RESPONSE,
        PlannerQwenFailureCode.UNSUPPORTED_FINISH_STATE,
        PlannerQwenFailureCode.RESPONSE_TOO_LARGE,
    }
)


class ReviewedLedgerError(ValueError):
    """Fixed, redacted admission code; no proposed text is exposed."""


def _view_character_allowed(character: str) -> bool:
    """Shared transport guard for evidence text; no script or spelling classification."""

    return character in " \t\r\n" or unicodedata.category(character) not in {"Cc", "Cf", "Cs"}


class ReviewedLedgerProposal(BaseModel):
    """Application-owned IDs and verdicts cannot be supplied by the reviewer."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    schema_version: Literal["reviewed-ledger-proposal-v1"]
    original_prompt_id: RegistryId
    original_prompt_sha256: Sha256Digest
    enhanced_prompt_id: RegistryId | None
    enhanced_prompt_sha256: Sha256Digest | None
    payload: RequirementPlannerPayload

    @model_validator(mode="after")
    def paired_enhanced_identity(self) -> Self:
        if (self.enhanced_prompt_id is None) != (self.enhanced_prompt_sha256 is None):
            raise ValueError("enhanced prompt identity must be paired")
        # Reviewed omissions cannot be excused by a model's non-visual assertion.
        if self.payload.non_visual:
            raise ValueError("reviewed ledger proposals cannot suppress source coverage")
        # The reviewed edit proposal has no generation-planner wire negotiation.
        check_negation_wire(self.payload, inventories=False)
        return self


def require_qwen_failure_proof(
    *,
    reason_codes: tuple[str, ...],
    ledger: RequirementLedger | None,
    attempts: tuple[PlannerAttemptEvidence, ...],
    qwen_provider: str,
    qwen_model: str,
) -> None:
    """Admit actual terminal Qwen output failures, never infrastructure or fallback."""

    if not reason_codes or not set(reason_codes).issubset(LEDGER_FAILURE_CODES):
        raise ReviewedLedgerError("ledger_parent_failure_not_allowed")
    expected_provider = (
        LOCAL_PLANNER_PROVIDER_ID if qwen_provider == "configured_vision" else qwen_provider
    )
    if ledger is not None and (
        ledger.contract_version != LEDGER_CONTRACT_VERSION
        or ledger.upgraded_from_version is not None
        or ledger.reviewed_proposal_sha256 is not None
        or ledger.coverage_verdict is CoverageVerdict.TRUSTED
        or ledger.planner_attempts != attempts
        or any(
            item.source.extraction_method
            not in {ExtractionMethod.STRUCTURED, ExtractionMethod.LOCAL}
            or (
                item.source.extraction_method is ExtractionMethod.LOCAL
                and not same_stored_identity(item.source.provider_id, expected_provider)
            )
            for item in ledger.requirements
        )
        or any(item.code == "planner_deadline_exceeded" for item in ledger.diagnostics)
    ):
        raise ReviewedLedgerError("ledger_parent_not_replaceable")
    if (
        not 1 <= len(attempts) <= 2
        or attempts[0].attempt is not PlannerAttemptKind.NORMAL
        or any(
            item.provider_id != expected_provider
            or item.model_id != qwen_model
            or item.response_sha256 is None
            or item.outcome not in _RETRY_FAILURES | {PlannerAttemptOutcome.SUCCEEDED}
            or (
                item.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
                and item.qwen_failure_code not in _QWEN_OUTPUT_FAILURES
            )
            for item in attempts
        )
    ):
        raise ReviewedLedgerError("ledger_qwen_attempts_not_exhausted")
    terminal_coverage = (
        ledger is not None
        and ledger.status is LedgerStatus.COMPLETE
        and ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    )
    if len(attempts) == 1:
        if attempts[0].outcome is not PlannerAttemptOutcome.SUCCEEDED or not terminal_coverage:
            raise ReviewedLedgerError("ledger_qwen_attempts_not_exhausted")
    elif (
        attempts[0].outcome not in _RETRY_FAILURES
        or attempts[1].attempt
        is not (
            PlannerAttemptKind.REEVALUATION
            if attempts[0].outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
            else PlannerAttemptKind.REPAIR
        )
        or (attempts[1].outcome is PlannerAttemptOutcome.SUCCEEDED and not terminal_coverage)
    ):
        raise ReviewedLedgerError("ledger_qwen_attempts_not_exhausted")


def request_prompt_envelopes(request: object) -> tuple[PromptEnvelope, PromptEnvelope | None]:
    """Use the exact production parser/identity checks, including wire 0.6."""
    from image_correction.contracts import CorrectionRequest, CorrectionRequestV06

    if not isinstance(request, (CorrectionRequest, CorrectionRequestV06)):
        raise ReviewedLedgerError("ledger_request_invalid")
    evidence = request.prompt_evidence if isinstance(request, CorrectionRequestV06) else None
    original = build_verified_prompt_envelope(
        request_id=request.request_id,
        role=PromptRole.ORIGINAL,
        raw_content=request.original_prompt,
        evidence=None if evidence is None else evidence.original,
    )
    enhanced = None
    if request.enhanced_prompt is not None:
        enhanced = build_verified_prompt_envelope(
            request_id=request.request_id,
            role=PromptRole.ENHANCED,
            raw_content=request.enhanced_prompt,
            evidence=None if evidence is None else evidence.enhanced,
        )
    return original, enhanced


def construct_reviewed_ledger(
    proposal: ReviewedLedgerProposal,
    *,
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None,
    settings: RequirementPlannerSettings,
    policy: CorrectionPolicy,
    provider_id: str,
    edit_instruction: bool = False,
) -> RequirementLedger:
    """Construct source-bound coverage; edit policy is enforced with the plan.

    The policy argument retains the existing admission interface. Requirement kinds
    describe prompt content and do not consume or grant its edit permissions.
    """

    if (
        proposal.original_prompt_id != original.prompt_id
        or proposal.original_prompt_sha256 != original.sha256
        or proposal.enhanced_prompt_id != (None if enhanced is None else enhanced.prompt_id)
        or proposal.enhanced_prompt_sha256 != (None if enhanced is None else enhanced.sha256)
    ):
        raise ReviewedLedgerError("ledger_prompt_identity_mismatch")
    if original.parse_status is not ParseStatus.PARSED:
        raise ReviewedLedgerError("ledger_structure_unparsed")
    contextual = proposal.payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
    if not contextual:
        by_index = {item.index: item for item in planner_segments(original)}
        for item in proposal.payload.requirements:
            segment = by_index.get(item.segment)
            if segment is None or segment.declared_kind is not None:
                raise ReviewedLedgerError("ledger_segment_invalid")
            span = locate_excerpt(original.raw_content, segment, item.excerpt)
            if span is None or (
                unicodedata.normalize("NFC", original.raw_content[span[0] : span[1]])
                != unicodedata.normalize("NFC", item.excerpt)
            ):
                raise ReviewedLedgerError("ledger_excerpt_not_exact")
    # Bind selectors only on a typed edit job. The reviewed extraction method also keeps
    # command rows in the ledger because this path has no recorded order-check evidence.
    edit_selector_plan = edit_instruction and (
        contextual or bool(proposal.payload.source_selectors)
    )
    _bound, issues, trace = resolve_planner_payload_traced(
        original, proposal.payload, edit_instruction=edit_selector_plan
    )
    if any(
        item.blocking or item.code in {"excerpt_not_found", "segment_invalid"} for item in issues
    ):
        raise ReviewedLedgerError("ledger_planner_validation_failed")
    # No word is read to find a denial: under ``language_fields.mode: required`` the proposal's
    # polarity fields are checked structurally (`attach_language_record` below) and scope comes
    # from them plus a second reader; under ``off`` a field is refused (an ignored value) and
    # no segment earns non-removal authority.
    fields = settings.language_fields
    if fields.mode == "off" and refuse_ignored_fields(proposal.payload, fields.mode):
        raise ReviewedLedgerError("ledger_fields_not_enabled")
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=enhanced,
        payload=proposal.payload,
        extraction_method=ExtractionMethod.REVIEWED_REPLAY,
        provider_id=provider_id,
        attempts=(),
        edit_instruction=edit_selector_plan,
        order_verdicts=None,
        stage_count_review=settings.count_verdict.route == "reader",
    )
    if (
        ledger.status is not LedgerStatus.COMPLETE
        or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    ):
        raise ReviewedLedgerError("ledger_coverage_not_trusted")
    proposal_digest = hashlib.sha256(
        json.dumps(
            proposal.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    reviewed = RequirementLedger.model_validate(
        {
            **ledger.model_dump(mode="python"),
            "reviewed_proposal_sha256": proposal_digest,
        }
    )
    if fields.mode == "off":
        return reviewed
    return attach_language_record(
        reviewed,
        proposal.payload,
        original,
        max_quote_characters=fields.max_quote_characters,
        source_spans=trace.item_spans if contextual else None,
    )


def reviewed_child_matches(
    computed: RequirementLedger,
    stored: RequirementLedger,
    *,
    legacy: bool,
    child_sha256: str,
) -> bool:
    """Compare in the stored format without changing the ledger used for authority."""
    if stored.sha256 != child_sha256:
        return False
    checked = computed.language_fields
    prior = stored.language_fields
    if legacy:
        computed = computed.model_copy(update={"language_fields": None})
    elif checked is not None and prior is not None:
        if len(checked.items) != len(prior.items):
            return False
        rows = []
        for current, original in zip(checked.items, prior.items, strict=True):
            # Only the pre-coordinate encoding may omit this key. A supplied null
            # cannot stand in for a missing span, even though dumps omit None.
            if "negation_span" not in original.model_fields_set:
                current = current.model_copy(update={"negation_span": None})
            elif original.negation_span is None:
                return False
            rows.append(current)
        computed = computed.model_copy(
            update={"language_fields": checked.model_copy(update={"items": tuple(rows)})}
        )
    return computed == stored and computed.sha256 == child_sha256


@dataclass(frozen=True, slots=True)
class ReviewedAuthority:
    """What a reviewed child proved beyond its checked fields (T-LANG-MODEL-FIRST, decision 588).

    ``produced_by`` is the (provider id, model) that typed the proposal. ``human_reviewed`` is a
    proposal the operator corrected: the person is the first reader and no measurement report is
    needed; a model simulation must be a listed identity. ``second_reader_affirmed`` records that
    the fork's judge call affirmed every wanted requirement (``run_reviewed_second_reader``).
    """

    produced_by: tuple[str, str] | None
    human_reviewed: bool
    second_reader_affirmed: bool

    def __post_init__(self) -> None:
        if self.human_reviewed and self.produced_by is None:
            raise ValueError("a human-reviewed authority names who typed the proposal")

    @classmethod
    def live(cls, *, second_reader_affirmed: bool) -> ReviewedAuthority:
        """A planner-made ledger: its own attempts name the producer, no person typed it.

        ``produced_by`` stays None so the ledger's recorded planner attempts are the identity
        that must be listed in ``language_fields.authority``.
        """

        return cls(
            produced_by=None, human_reviewed=False, second_reader_affirmed=second_reader_affirmed
        )


def relation_reader_authority(
    ledger: RequirementLedger,
    stored: ReviewedAuthority | None,
    stamps: Sequence[str | None],
) -> ReviewedAuthority | None:
    """The authority a relation envelope gate may use.

    A reviewed child keeps the authority its lineage recorded. A planner-made ledger earns one
    only from verdict stamps (the second reader's answer bound to this exact ledger digest); one
    missing or differently bound stamp, or no stamp at all, is no authority (removal-only).
    """

    if stored is not None:
        return stored
    if stamps and all(item == ledger.sha256 for item in stamps):
        return ReviewedAuthority.live(second_reader_affirmed=True)
    return None


def reviewed_segment_decisions(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    settings: RequirementPlannerSettings,
    authority: ReviewedAuthority | None,
) -> Mapping[int, AuthorityDecision] | None:
    """The authority each segment of a reviewed ledger earns, or None when none can be earned.

    None (every segment removal-only) when the profile mode is ``off``, the ledger carries no
    checked record (a legacy bundle, a proposal without fields) or no authority was recorded.
    """

    fields = settings.language_fields
    if fields.mode == "off" or ledger.language_fields is None or authority is None:
        return None
    listed = [(item.provider_id, item.model) for item in fields.authority]
    if authority.human_reviewed and authority.produced_by is not None:
        listed.append(authority.produced_by)
    verdicts = (
        {
            item.id: "affirmed"
            for item in ledger.requirements
            if item.kind is not RequirementKind.NEGATIVE
        }
        if authority.second_reader_affirmed
        else None
    )
    spans = [(item.index, item.start, item.end) for item in segment_prompt(original)]
    return ledger_segment_decisions(
        ledger,
        mode=fields.mode,
        listed=listed,
        requirement_segments=requirement_segments(ledger, spans),
        verdicts=verdicts,
        produced_by=None if authority.produced_by is None else [authority.produced_by],
    )


def structural_negative_scope(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    settings: RequirementPlannerSettings,
) -> frozenset[str]:
    """Compatibility entry point: only checked model polarity establishes scope."""

    scope = model_negative_scope(ledger, original)
    if scope is None:
        raise ReviewedLedgerError("ledger_negation_unsupported")
    return scope


def reviewed_negative_scope(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    settings: RequirementPlannerSettings,
    authority: ReviewedAuthority | None,
) -> frozenset[str]:
    """Requirements without checked model polarity and configured reader authority review."""

    scope = structural_negative_scope(ledger, original=original, settings=settings)
    fields = settings.language_fields
    if fields.mode == "off" or authority is None:
        return frozenset(item.id for item in ledger.requirements)
    listed = [(item.provider_id, item.model) for item in fields.authority]
    if authority.human_reviewed and authority.produced_by is not None:
        listed.append(authority.produced_by)
    spans = [(item.index, item.start, item.end) for item in segment_prompt(original)]
    decisions = ledger_requirement_decisions(
        ledger,
        mode=fields.mode,
        listed=listed,
        requirement_segments=requirement_segments(ledger, spans),
        verdicts=(
            {item.id: "affirmed" for item in ledger.requirements}
            if authority.second_reader_affirmed
            else None
        ),
        produced_by=None if authority.produced_by is None else [authority.produced_by],
    )
    return scope | frozenset(
        item.id
        for item in ledger.requirements
        if item.id not in decisions or decisions[item.id].scope is not AuthorityScope.NON_REMOVAL
    )


def require_reviewed_negative_operations(
    ledger: RequirementLedger,
    plan: AuditPlan,
    *,
    original: PromptEnvelope,
    settings: RequirementPlannerSettings,
    authority: ReviewedAuthority | None,
) -> None:
    """Only removal is certified for edits bound to a removal-only scope."""

    scope = reviewed_negative_scope(
        ledger, original=original, settings=settings, authority=authority
    )
    for edit in plan.edits:
        if (
            scope.intersection(edit.requirement_ids)
            and edit.operation is not EditOperationKind.REMOVE
        ):
            raise ReviewedLedgerError("ledger_negative_operation_not_allowed")


def require_affirmative_relation_group(
    ledger: RequirementLedger,
    plan: AuditPlan,
    group_requirement_ids: Sequence[str],
    *,
    original: PromptEnvelope,
    settings: RequirementPlannerSettings,
    authority: ReviewedAuthority | None,
) -> None:
    """Mechanical negative gate for a reviewed relation envelope (N055 gate 2).

    Every group requirement, including participant and component dependencies, must
    be outside the removal-only scope recomputed from the raw prompt, and the whole
    plan must still pass the negative-operation gate. An operator's affirmative
    certificate never overrides either check. The plan's requirement identities and
    kinds must equal the admitted ledger's exactly.
    """

    if tuple((item.id, item.kind) for item in plan.requirements) != tuple(
        (item.id, item.kind) for item in ledger.requirements
    ):
        raise ReviewedLedgerError("relation_envelope_ledger_mismatch")
    known = {item.id for item in ledger.requirements}
    if not group_requirement_ids or not set(group_requirement_ids) <= known:
        raise ReviewedLedgerError("relation_envelope_ledger_mismatch")
    scope = reviewed_negative_scope(
        ledger, original=original, settings=settings, authority=authority
    )
    if scope.intersection(group_requirement_ids):
        raise ReviewedLedgerError("relation_envelope_negative_scope")
    require_reviewed_negative_operations(
        ledger, plan, original=original, settings=settings, authority=authority
    )

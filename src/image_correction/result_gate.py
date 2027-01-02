"""Application-owned final status gate for technical and visual evidence."""

from __future__ import annotations

from contextlib import suppress
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, model_validator

from image_correction.audit_plan import RequirementStatus
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.editor_placed_exterior import (
    EDITOR_PLACED_EXTERIOR_TEMPLATE_SHA256,
    EditorPlacedExteriorRecord,
    ExteriorVerdict,
)
from image_correction.source_mark_evidence import (
    SOURCE_MARK_MISBOUND_REASON,
    SOURCE_MARK_MISSING_REASON,
    SOURCE_MARK_SCHEMA,
    SourceMarkGateInput,
    SourceMarkOutcome,
    SourceMarkRecord,
)
from image_correction.structural_verification import (
    GlobalStructurePixelInput,
    StructuralDecision,
    StructuralVerdict,
    StructuralVerificationRecord,
    evaluate_global_structure,
)
from image_correction.technical_verifier import (
    TechnicalOutcome,
    TechnicalVerificationReport,
    is_editor_placed_shape,
)
from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    FrozenRequirement,
    NewIssueSeverity,
    PreservationStatus,
    StructuralComparison,
    VerificationModel,
    VerificationReport,
)

MAX_GATE_REASONS = 512
# Protocol-bound: the unresolved optional checks of an advisory pass are the optional
# requirement ids plus the optional preservation ids, each list capped at ``MAX_GATE_REASONS``
# in ``ResultGateInput``, so the union cannot exceed the sum of the two list bounds.
MAX_GATE_ADVISORY_CHECK_IDS = 2 * MAX_GATE_REASONS
EDITOR_PLACED_UNVERIFIED_REASON = "editor_placed_preservation_unverifiable"
# The gate would pass but holds no exterior reading yet: the pipeline runs one judgement.
EDITOR_PLACED_EXTERIOR_MISSING_REASON = "editor_placed_exterior_missing"
# R3-POLICY-CHOICES (decision 319(3)): an advisory pass is a distinct record. It never
# carries ``all_automated_checks_passed`` (invariant O2), so every consumer of the full pass
# code refuses it; the unresolved optional check ids travel in ``advisory_check_ids``.
FULL_PASS_REASONS = ("all_automated_checks_passed",)
ADVISORY_PASS_REASONS = ("mandatory_checks_passed", "optional_checks_advisory")
OPTIONAL_VIOLATED_REASON = "optional_requirement_violated"
OptionalCheckMode = Literal["block", "advisory"]


class FinalResultStatus(StrEnum):
    PASSED_AUTOMATED_CHECKS = "passed_automated_checks"
    COMPLETED_UNVERIFIED = "completed_unverified"
    NEEDS_REVIEW = "needs_review"
    NOT_COMPLETED = "not_completed"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"


class CandidateExecutionStatus(StrEnum):
    READY = "ready"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"


class OptionalCheckPolicy(VerificationModel):
    """How an optional check that did not come out clean weighs on the final status.

    ``unverifiable`` covers an optional check the verifier could not read; ``violated``
    covers an optional requirement VIOLATED or an optional preservation FAILED. Both only
    ever touch checks the trusted frozen registry marked optional (O1): a mandatory
    failure, an untrusted or disagreeing verifier and every other review reason are
    unaffected. ``advisory`` for a failed check while an unreadable one still blocks is
    refused: a check that failed cannot weigh less than one that could not be read.
    """

    unverifiable: OptionalCheckMode
    violated: OptionalCheckMode

    @model_validator(mode="after")
    def failed_never_weighs_less_than_unread(self) -> Self:
        if self.violated == "advisory" and self.unverifiable == "block":
            raise ValueError(
                "optional_policy_inconsistent: optional_violation_policy advisory requires "
                "optional_check_policy advisory"
            )
        return self


# Safety-bound: the fail-closed policy for a caller that was not handed a configured one
# (tests, tooling); production routes pass ``correction.review`` values explicitly.
BLOCK_OPTIONAL_CHECKS = OptionalCheckPolicy(unverifiable="block", violated="block")


class EditorPlacedGateInput(VerificationModel):
    """Decision 291a: the configured pass policy and, under ``visual``, the exterior reading."""

    policy: Literal["unverified", "visual"]
    exterior: EditorPlacedExteriorRecord | None = None

    @model_validator(mode="after")
    def reading_only_under_visual(self) -> Self:
        if self.policy == "unverified" and self.exterior is not None:
            raise ValueError("the unverified policy never consults an exterior reading")
        return self


class ResultGateInput(VerificationModel):
    """All trusted evidence required to make one final application decision."""

    execution_status: CandidateExecutionStatus
    requirements: Annotated[
        tuple[FrozenRequirement, ...], Field(min_length=1, max_length=MAX_GATE_REASONS)
    ]
    preservation_goals: Annotated[
        tuple[FrozenPreservationGoal, ...], Field(max_length=MAX_GATE_REASONS)
    ] = ()
    preservation_mode: Literal["semantic", "pixel_exact"]
    optional_policy: OptionalCheckPolicy
    require_global_structure: StrictBool = False
    # R-028 (decision 512): the configured pixel thresholds and the measured report. Absent means
    # no pixel evidence was gathered; the decision then carries no pixel report and the
    # coordinator never auto-passes on it.
    global_structure_pixels: GlobalStructurePixelInput | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    exact_pixel_evidence: StrictBool = False
    technical_report: TechnicalVerificationReport | None = None
    visual_report: VerificationReport | None = None
    editor_placed: EditorPlacedGateInput | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 840: present exactly under ``source_marks.mode: enforce``.
    source_marks: SourceMarkGateInput | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_input_shape(self) -> Self:
        if self.technical_report is not None and self.technical_report.editor_placed != (
            self.editor_placed is not None
        ):
            raise ValueError("an editor-placed technical report and gate policy go together")
        requirement_ids = [item.requirement_id for item in self.requirements]
        preservation_ids = [item.preservation_id for item in self.preservation_goals]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("gate requirement IDs must be unique")
        if len(preservation_ids) != len(set(preservation_ids)):
            raise ValueError("gate preservation IDs must be unique")
        if (
            self.execution_status is CandidateExecutionStatus.READY
            and self.technical_report is None
        ):
            raise ValueError("a ready candidate requires a technical report")
        if self.execution_status is not CandidateExecutionStatus.READY and (
            self.technical_report is not None or self.visual_report is not None
        ):
            raise ValueError("non-ready execution cannot attach candidate verification evidence")
        if self.preservation_mode == "semantic" and self.exact_pixel_evidence:
            raise ValueError("exact pixel evidence is meaningful only in pixel_exact mode")
        return self


class FinalResultDecision(VerificationModel):
    """Final status and bounded machine-readable application reasons."""

    status: FinalResultStatus
    reason_codes: Annotated[
        tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_GATE_REASONS)
    ]
    candidate_retained_sha256: Sha256Digest | None
    independent_visual_evidence: StrictBool
    trusted_visual_evidence: StrictBool
    structural_verification: StructuralVerificationRecord | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Pre-mortem 1.5: the policy an editor-placed decision was made under.
    editor_placed_policy: Literal["unverified", "visual"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Optional checks an advisory pass left unresolved; empty (and omitted) otherwise.
    advisory_check_ids: tuple[RegistryId, ...] = Field(
        default=(), max_length=MAX_GATE_ADVISORY_CHECK_IDS, exclude_if=lambda value: not value
    )
    # Decision 840: the enforced source-mark record the decision was made with (its
    # ``in_scope_changed`` is the labelled T4 cost of a pass); omitted when not enforced.
    source_marks: SourceMarkRecord | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def require_unique_reasons(self) -> Self:
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("final result reason codes must be unique")
        if (
            self.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
            and self.editor_placed_policy == "unverified"
        ):
            raise ValueError("an unverified editor-placed result never passes")
        if self.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS:
            if self.reason_codes == FULL_PASS_REASONS:
                advisory = False
            elif self.reason_codes == ADVISORY_PASS_REASONS:
                advisory = True
            else:
                raise ValueError("a pass carries exactly the full or the advisory pass reasons")
            if advisory != bool(self.advisory_check_ids):
                raise ValueError("an advisory pass names its unresolved optional checks")
        elif self.advisory_check_ids:
            raise ValueError("only an advisory pass names unresolved optional checks")
        if self.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS and (
            self.candidate_retained_sha256 is None or not self.trusted_visual_evidence
        ):
            raise ValueError("accepted automation requires a candidate and trusted evidence")
        return self


def apply_result_gate(gate_input: ResultGateInput) -> FinalResultDecision:
    """Retain existing mandatory checks and require affirmative global structure.

    A structural comparison that reports a change is never ignored, even when the caller
    did not require global structure; absent or unverified evidence blocks a pass only when
    structure is required. A pixel verdict joins the structural verdict only when the pixel
    input decides (``structure_verified``); otherwise it is recorded in the receipt and changes
    no status.
    """
    decision = _structural_decision(gate_input)
    if gate_input.source_marks is not None:
        decision = _source_mark_decision(gate_input, gate_input.source_marks, decision)
    return decision


def _source_mark_decision(
    gate_input: ResultGateInput,
    marks: SourceMarkGateInput,
    decision: FinalResultDecision,
) -> FinalResultDecision:
    """Decision 840 (R-262): settle the enforced source marks after every other check.

    Fail-closed allowlist: a pass survives only with a ``passed`` record bound to the gated
    source and candidate. A ``failed`` record (a mark outside the permitted change lost or
    altered) is a preservation defect: a pass or a review becomes NOT_COMPLETED. Any other
    record (unverified, absent, misbound) turns a pass into review and adds its reason to a
    review. Every other status is kept.
    """

    record = marks.record
    technical = gate_input.technical_report
    if record is None:
        outcome, reason = SourceMarkOutcome.UNVERIFIED, SOURCE_MARK_MISSING_REASON
    elif (
        type(record) is not SourceMarkRecord
        or record.schema_id != SOURCE_MARK_SCHEMA
        or technical is None
        or record.source_sha256 != technical.source_sha256
        or record.candidate_sha256 != technical.candidate_sha256
        or (
            record.non_text_cloud_job_sha256 is not None
            and record.non_text_cloud_job_sha256 != marks.cloud_job_sha256
        )
    ):
        outcome, reason = SourceMarkOutcome.UNVERIFIED, SOURCE_MARK_MISBOUND_REASON
    else:
        outcome, reason = record.outcome, record.gate_reason
    status, reasons = decision.status, decision.reason_codes
    if outcome is SourceMarkOutcome.FAILED and status in {
        FinalResultStatus.PASSED_AUTOMATED_CHECKS,
        FinalResultStatus.NEEDS_REVIEW,
    }:
        status = FinalResultStatus.NOT_COMPLETED
        reasons = (
            (reason,)
            if decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
            else tuple(dict.fromkeys((*reasons, reason)))
        )
    elif outcome is not SourceMarkOutcome.PASSED:
        if status is FinalResultStatus.PASSED_AUTOMATED_CHECKS:
            status, reasons = FinalResultStatus.NEEDS_REVIEW, (reason,)
        elif status is FinalResultStatus.NEEDS_REVIEW:
            reasons = tuple(dict.fromkeys((*reasons, reason)))
    values = decision.model_dump()
    values.update(
        status=status,
        reason_codes=reasons,
        advisory_check_ids=decision.advisory_check_ids if status is decision.status else (),
        source_marks=record if type(record) is SourceMarkRecord else None,
    )
    return FinalResultDecision.model_validate(values)


def _structural_decision(gate_input: ResultGateInput) -> FinalResultDecision:
    decision = _apply_result_gate(gate_input)
    if gate_input.editor_placed is not None:
        decision = _editor_placed_decision(gate_input, gate_input.editor_placed, decision)
    if gate_input.technical_report is None:
        return decision
    technical = gate_input.technical_report
    visual = gate_input.visual_report
    evidence = None if visual is None else visual.payload.structural_comparison
    if not gate_input.require_global_structure and evidence is None:
        return decision
    verdict = evaluate_global_structure(
        evidence,
        gate_input.global_structure_pixels,
        source_sha256=technical.source_sha256,
        candidate_sha256=technical.candidate_sha256,
    )
    comparison = None
    if type(evidence) is StructuralComparison:
        with suppress(ValueError, TypeError):
            comparison = StructuralComparison.model_validate(
                evidence.model_dump(mode="python", warnings=False)
            )
    if visual is not None and (
        visual.provenance.source_sha256 != technical.source_sha256
        or visual.provenance.candidate_sha256 != technical.candidate_sha256
        or not visual.provenance.is_trusted_verifier
    ):
        # Reuse configured trust; never infer a new planner/verifier relation.
        verdict = StructuralDecision(
            verdict=StructuralVerdict.UNVERIFIED,
            reason_code="global_structure_evidence_untrusted_or_misbound",
            pixel=verdict.pixel,
            pixel_verdict=verdict.pixel_verdict,
            pixel_reason_code=verdict.pixel_reason_code,
        )
    if not gate_input.require_global_structure and verdict.verdict is not StructuralVerdict.CHANGED:
        return decision
    record = StructuralVerificationRecord(
        **verdict.model_dump(),
        source_sha256=technical.source_sha256,
        candidate_sha256=technical.candidate_sha256,
        comparison=comparison,
    )
    values = decision.model_dump()
    values["advisory_check_ids"] = decision.advisory_check_ids
    values["structural_verification"] = record
    if (
        decision.status
        in {
            FinalResultStatus.PASSED_AUTOMATED_CHECKS,
            FinalResultStatus.NEEDS_REVIEW,
        }
        and verdict.verdict is not StructuralVerdict.UNCHANGED
    ):
        # Mode-free: the coordinator owns automatic conversion after durable replay.
        values.update(
            status=(
                FinalResultStatus.NOT_COMPLETED
                if verdict.verdict is StructuralVerdict.CHANGED
                and technical.outcome is TechnicalOutcome.PASSED
                else FinalResultStatus.NEEDS_REVIEW
            ),
            reason_codes=tuple(dict.fromkeys((*decision.reason_codes, verdict.reason_code))),
            advisory_check_ids=(),
        )
    return FinalResultDecision.model_validate(values)


def _apply_result_gate(gate_input: ResultGateInput) -> FinalResultDecision:
    """Choose final status without scores or model recommendation overrides."""

    if not isinstance(gate_input, ResultGateInput):
        raise TypeError("gate_input must be a ResultGateInput")
    if gate_input.execution_status is CandidateExecutionStatus.FAILED:
        return _decision(FinalResultStatus.FAILED, ("candidate_execution_failed",))
    if gate_input.execution_status is CandidateExecutionStatus.UNSUPPORTED:
        return _decision(FinalResultStatus.UNSUPPORTED, ("candidate_execution_unsupported",))
    if gate_input.preservation_mode == "pixel_exact" and not gate_input.exact_pixel_evidence:
        return _decision(
            FinalResultStatus.UNSUPPORTED,
            ("pixel_exact_evidence_unavailable",),
            gate_input.technical_report,
        )

    technical = gate_input.technical_report
    assert technical is not None
    if technical.outcome is TechnicalOutcome.FAILED:
        return _decision(
            FinalResultStatus.FAILED,
            ("technical_verification_failed",),
            technical,
        )
    if technical.outcome is TechnicalOutcome.NOT_COMPLETED:
        return _decision(
            FinalResultStatus.NOT_COMPLETED,
            ("technical_candidate_rejected",),
            technical,
        )
    if technical.outcome is TechnicalOutcome.NEEDS_REVIEW and not (
        # Decision 289a: the editor-placed leakage gap alone is settled by its policy.
        gate_input.editor_placed is not None and is_editor_placed_shape(technical)
    ):
        return _decision(
            FinalResultStatus.NEEDS_REVIEW,
            ("technical_evidence_unresolved",),
            technical,
        )

    visual = gate_input.visual_report
    if visual is None:
        return _decision(
            FinalResultStatus.NEEDS_REVIEW,
            ("visual_verification_missing",),
            technical,
        )
    schema_problem = _coverage_problem(gate_input, visual)
    if schema_problem is not None:
        return _decision(FinalResultStatus.FAILED, (schema_problem,), technical)
    if (
        visual.provenance.source_sha256 != technical.source_sha256
        or visual.provenance.candidate_sha256 != technical.candidate_sha256
    ):
        return _decision(
            FinalResultStatus.FAILED,
            ("verification_provenance_mismatch",),
            technical,
        )

    requirement_by_id = {item.requirement_id: item for item in gate_input.requirements}
    preservation_by_id = {item.preservation_id: item for item in gate_input.preservation_goals}
    mandatory_failures = tuple(
        check.requirement_id
        for check in visual.payload.checks
        if requirement_by_id[check.requirement_id].mandatory
        and requirement_by_id[check.requirement_id].applicable
        and check.status is RequirementStatus.VIOLATED
    )
    mandatory_preservation_failures = tuple(
        check.preservation_id
        for check in visual.payload.preservation_checks
        if preservation_by_id[check.preservation_id].mandatory
        and check.status is PreservationStatus.FAILED
    )
    has_blocking_issue = any(
        issue.severity is NewIssueSeverity.BLOCKING for issue in visual.payload.new_issues
    )
    if mandatory_failures or mandatory_preservation_failures or has_blocking_issue:
        reasons = ["mandatory_visual_failure"]
        if mandatory_failures:
            reasons.append("mandatory_requirement_failed")
        if mandatory_preservation_failures:
            reasons.append("mandatory_preservation_failed")
        if has_blocking_issue:
            reasons.append("blocking_new_issue")
        return _decision(FinalResultStatus.NOT_COMPLETED, tuple(reasons), technical)

    mandatory_unknown = any(
        requirement_by_id[check.requirement_id].mandatory
        and requirement_by_id[check.requirement_id].applicable
        and check.status is RequirementStatus.UNVERIFIABLE
        for check in visual.payload.checks
    )
    mandatory_preservation_unknown = any(
        preservation_by_id[check.preservation_id].mandatory
        and check.status is PreservationStatus.UNVERIFIABLE
        for check in visual.payload.preservation_checks
    )
    # Only checks the trusted frozen registry marked optional; a verifier reply never
    # changes the flag (the coverage check above already bound ids and applicability).
    optional_unverifiable = tuple(
        check.requirement_id
        for check in visual.payload.checks
        if requirement_by_id[check.requirement_id].applicable
        and not requirement_by_id[check.requirement_id].mandatory
        and check.status is RequirementStatus.UNVERIFIABLE
    ) + tuple(
        check.preservation_id
        for check in visual.payload.preservation_checks
        if not preservation_by_id[check.preservation_id].mandatory
        and check.status is PreservationStatus.UNVERIFIABLE
    )
    optional_violated = tuple(
        check.requirement_id
        for check in visual.payload.checks
        if requirement_by_id[check.requirement_id].applicable
        and not requirement_by_id[check.requirement_id].mandatory
        and check.status is RequirementStatus.VIOLATED
    ) + tuple(
        check.preservation_id
        for check in visual.payload.preservation_checks
        if not preservation_by_id[check.preservation_id].mandatory
        and check.status is PreservationStatus.FAILED
    )
    policy = gate_input.optional_policy
    unverifiable_blocks = bool(optional_unverifiable) and policy.unverifiable == "block"
    violated_blocks = bool(optional_violated) and policy.violated == "block"
    has_uncertain_issue = any(
        issue.severity is NewIssueSeverity.UNCERTAIN for issue in visual.payload.new_issues
    )
    is_independent = visual.provenance.is_independent_from_planner
    review_reasons: list[RegistryId] = []
    if mandatory_unknown:
        review_reasons.append("mandatory_requirement_unverifiable")
    if mandatory_preservation_unknown:
        review_reasons.append("mandatory_preservation_unverifiable")
    if unverifiable_blocks or (violated_blocks and policy.unverifiable == "block"):
        review_reasons.append("optional_check_unresolved")
    elif violated_blocks:
        review_reasons.append(OPTIONAL_VIOLATED_REASON)
    if visual.payload.uncertainties:
        review_reasons.append("verifier_uncertainty")
    if visual.provenance.escalation is not None and visual.provenance.escalation.disagreements:
        # Decision 242: a verifier disagreement never passes, whatever checks the caller
        # evaluates; the disagreement record is for PM review.
        review_reasons.append("verifier_disagreement")
    if has_uncertain_issue:
        review_reasons.append("uncertain_new_issue")
    if not visual.provenance.is_trusted_verifier:
        review_reasons.append("visual_evidence_not_trusted")
    if review_reasons:
        return _decision(
            FinalResultStatus.NEEDS_REVIEW,
            tuple(review_reasons),
            technical,
            independent=is_independent,
            trusted=visual.provenance.is_trusted_verifier,
        )

    advisory_ids = tuple(dict.fromkeys((*optional_unverifiable, *optional_violated)))
    return _decision(
        FinalResultStatus.PASSED_AUTOMATED_CHECKS,
        ADVISORY_PASS_REASONS if advisory_ids else FULL_PASS_REASONS,
        technical,
        independent=is_independent,
        trusted=True,
        advisory_check_ids=advisory_ids,
    )


def _editor_placed_decision(
    gate_input: ResultGateInput,
    editor_placed: EditorPlacedGateInput,
    decision: FinalResultDecision,
) -> FinalResultDecision:
    """Settle an editor-placed decision under its policy (decisions 289a, 291a).

    Fail-closed allowlist: a pass survives only under ``visual``, with every applicable
    mandatory requirement SATISFIED and an exterior ``no_change`` bound to this source
    and candidate. NOT_COMPLETED keeps its exact reasons (rounds, decision 282c); any
    other unresolved result names the unverifiable preservation.
    """

    status, reasons = decision.status, decision.reason_codes
    unverified = EDITOR_PLACED_UNVERIFIED_REASON
    if status is FinalResultStatus.PASSED_AUTOMATED_CHECKS:
        technical, visual = gate_input.technical_report, gate_input.visual_report
        assert technical is not None and visual is not None
        exterior = editor_placed.exterior
        mandatory = tuple(
            check.status
            for check in visual.payload.checks
            if any(
                item.requirement_id == check.requirement_id and item.mandatory and item.applicable
                for item in gate_input.requirements
            )
        )
        if editor_placed.policy == "unverified":
            status, reasons = FinalResultStatus.NEEDS_REVIEW, (unverified,)
        elif not mandatory or any(item is not RequirementStatus.SATISFIED for item in mandatory):
            status = FinalResultStatus.NEEDS_REVIEW
            reasons = ("editor_placed_requirements_unproven", unverified)
        elif exterior is None:
            status = FinalResultStatus.NEEDS_REVIEW
            reasons = (EDITOR_PLACED_EXTERIOR_MISSING_REASON, unverified)
        elif (
            type(exterior) is not EditorPlacedExteriorRecord
            or exterior.template_sha256 != EDITOR_PLACED_EXTERIOR_TEMPLATE_SHA256
            or exterior.source_sha256 != technical.source_sha256
            or exterior.candidate_sha256 != technical.candidate_sha256
        ):
            status = FinalResultStatus.NEEDS_REVIEW
            reasons = ("editor_placed_exterior_misbound", unverified)
        elif exterior.verdict is ExteriorVerdict.CHANGED:
            status, reasons = FinalResultStatus.NOT_COMPLETED, ("editor_placed_exterior_changed",)
        elif exterior.verdict is not ExteriorVerdict.NO_CHANGE:
            status = FinalResultStatus.NEEDS_REVIEW
            reasons = ("editor_placed_exterior_unverifiable", unverified)
    elif status is FinalResultStatus.NEEDS_REVIEW:
        reasons = tuple(dict.fromkeys((*reasons, unverified)))
    values = decision.model_dump()
    values.update(
        status=status,
        reason_codes=reasons,
        editor_placed_policy=editor_placed.policy,
        advisory_check_ids=(
            decision.advisory_check_ids if reasons == decision.reason_codes else ()
        ),
    )
    return FinalResultDecision.model_validate(values)


def _coverage_problem(
    gate_input: ResultGateInput,
    report: VerificationReport,
) -> RegistryId | None:
    expected_requirements = {item.requirement_id: item for item in gate_input.requirements}
    expected_preservations = {item.preservation_id: item for item in gate_input.preservation_goals}
    check_ids = [item.requirement_id for item in report.payload.checks]
    preservation_ids = [item.preservation_id for item in report.payload.preservation_checks]
    if len(check_ids) != len(set(check_ids)) or set(check_ids) != set(expected_requirements):
        return "verification_requirement_coverage_invalid"
    if len(preservation_ids) != len(set(preservation_ids)) or set(preservation_ids) != set(
        expected_preservations
    ):
        return "verification_preservation_coverage_invalid"
    for check in report.payload.checks:
        expected = expected_requirements[check.requirement_id]
        not_applicable = check.status is RequirementStatus.NOT_APPLICABLE
        # A row the placer left open (decision 502) may read not_applicable; that is only
        # coverage, never a pass: the placement judge alone accepts such a verdict.
        if expected.applicable == not_applicable and not (
            expected.applicable and expected.placer_not_applicable
        ):
            return "verification_applicability_invalid"
    return None


def _decision(
    status: FinalResultStatus,
    reasons: tuple[RegistryId, ...],
    technical: TechnicalVerificationReport | None = None,
    *,
    independent: bool = False,
    trusted: bool = False,
    advisory_check_ids: tuple[RegistryId, ...] = (),
) -> FinalResultDecision:
    return FinalResultDecision(
        advisory_check_ids=advisory_check_ids,
        status=status,
        reason_codes=reasons,
        candidate_retained_sha256=None if technical is None else technical.candidate_sha256,
        independent_visual_evidence=independent,
        trusted_visual_evidence=trusted,
    )

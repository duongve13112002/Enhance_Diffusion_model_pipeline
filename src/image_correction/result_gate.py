"""Application-owned final status gate for technical and visual evidence."""

from __future__ import annotations

from contextlib import suppress
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, model_validator

from image_correction.audit_plan import RequirementStatus
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.structural_verification import (
    StructuralVerdict,
    StructuralVerificationRecord,
    evaluate_global_structure,
)
from image_correction.technical_verifier import TechnicalOutcome, TechnicalVerificationReport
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
    require_global_structure: StrictBool = False
    exact_pixel_evidence: StrictBool = False
    technical_report: TechnicalVerificationReport | None = None
    visual_report: VerificationReport | None = None

    @model_validator(mode="after")
    def validate_input_shape(self) -> Self:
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

    @model_validator(mode="after")
    def require_unique_reasons(self) -> Self:
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("final result reason codes must be unique")
        if self.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS and (
            self.candidate_retained_sha256 is None or not self.trusted_visual_evidence
        ):
            raise ValueError("accepted automation requires a candidate and trusted evidence")
        return self


def apply_result_gate(gate_input: ResultGateInput) -> FinalResultDecision:
    """Retain existing mandatory checks and require affirmative global structure.

    A structural comparison that reports a change is never ignored, even when the caller
    did not require global structure; absent or unverified evidence blocks a pass only when
    structure is required.
    """
    decision = _apply_result_gate(gate_input)
    if gate_input.technical_report is None:
        return decision
    technical = gate_input.technical_report
    visual = gate_input.visual_report
    evidence = None if visual is None else visual.payload.structural_comparison
    if not gate_input.require_global_structure and evidence is None:
        return decision
    verdict = evaluate_global_structure(evidence)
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
        verdict = type(verdict)(
            verdict=StructuralVerdict.UNVERIFIED,
            reason_code="global_structure_evidence_untrusted_or_misbound",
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
    if technical.outcome is TechnicalOutcome.NEEDS_REVIEW:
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
    optional_unresolved = any(
        requirement_by_id[check.requirement_id].applicable
        and not requirement_by_id[check.requirement_id].mandatory
        and check.status in {RequirementStatus.VIOLATED, RequirementStatus.UNVERIFIABLE}
        for check in visual.payload.checks
    ) or any(
        not preservation_by_id[check.preservation_id].mandatory
        and check.status in {PreservationStatus.FAILED, PreservationStatus.UNVERIFIABLE}
        for check in visual.payload.preservation_checks
    )
    has_uncertain_issue = any(
        issue.severity is NewIssueSeverity.UNCERTAIN for issue in visual.payload.new_issues
    )
    is_independent = visual.provenance.is_independent_from_planner
    review_reasons: list[RegistryId] = []
    if mandatory_unknown:
        review_reasons.append("mandatory_requirement_unverifiable")
    if mandatory_preservation_unknown:
        review_reasons.append("mandatory_preservation_unverifiable")
    if optional_unresolved:
        review_reasons.append("optional_check_unresolved")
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

    return _decision(
        FinalResultStatus.PASSED_AUTOMATED_CHECKS,
        ("all_automated_checks_passed",),
        technical,
        independent=is_independent,
        trusted=True,
    )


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
        applicable = expected_requirements[check.requirement_id].applicable
        if applicable == (check.status is RequirementStatus.NOT_APPLICABLE):
            return "verification_applicability_invalid"
    return None


def _decision(
    status: FinalResultStatus,
    reasons: tuple[RegistryId, ...],
    technical: TechnicalVerificationReport | None = None,
    *,
    independent: bool = False,
    trusted: bool = False,
) -> FinalResultDecision:
    return FinalResultDecision(
        status=status,
        reason_codes=reasons,
        candidate_retained_sha256=None if technical is None else technical.candidate_sha256,
        independent_visual_evidence=independent,
        trusted_visual_evidence=trusted,
    )

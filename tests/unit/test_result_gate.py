"""Tests for mandatory-dominant application result gating."""

from __future__ import annotations

import hashlib
import io

import pytest
from PIL import Image, ImageDraw

from image_correction.masking import encode_binary_mask
from image_correction.result_gate import (
    BLOCK_OPTIONAL_CHECKS,
    CandidateExecutionStatus,
    FinalResultStatus,
    ResultGateInput,
    apply_result_gate,
)
from image_correction.technical_verifier import (
    TechnicalVerificationRequest,
    verify_raw_candidate,
)
from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    FrozenRequirement,
    VerificationPayload,
    VerificationProvenance,
    VerificationReport,
    VerificationValidationContext,
)


def image_bytes(*, changed: bool) -> bytes:
    image = Image.new("RGB", (3, 2), (0, 0, 0))
    if changed:
        image.putpixel((1, 1), (255, 0, 0))
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def technical_report() -> object:
    source = image_bytes(changed=False)
    candidate = image_bytes(changed=True)
    support = Image.new("L", (3, 2), 0)
    ImageDraw.Draw(support).point((1, 1), fill=255)
    return verify_raw_candidate(
        TechnicalVerificationRequest(
            source_bytes=source,
            candidate_bytes=candidate,
            expected_source_sha256=hashlib.sha256(source).hexdigest(),
            claimed_candidate_sha256=hashlib.sha256(candidate).hexdigest(),
            claimed_candidate_media_type="image/png",
            expected_width=3,
            expected_height=2,
            max_candidate_bytes=100_000,
            max_image_pixels=100,
            support_mask_png=encode_binary_mask(support),
            outside_support_mode="gate",
            pixel_change_threshold=0,
        )
    )


REQUIREMENTS = (
    FrozenRequirement(requirement_id="mandatory-1", mandatory=True),
    FrozenRequirement(requirement_id="optional-1", mandatory=False),
)
PRESERVATIONS = (FrozenPreservationGoal(preservation_id="preserve-1", mandatory=True),)


def visual_report(
    *,
    mandatory_status: str = "satisfied",
    optional_status: str = "satisfied",
    preservation_status: str = "passed",
    uncertainties: tuple[str, ...] = (),
    severity: str | None = None,
    same_model: bool = False,
    recommendation: str = "accept",
) -> VerificationReport:
    technical = technical_report()
    raw = {
        "schema_version": "0.5",
        "stage": "verify",
        "checks": [
            {
                "requirement_id": "mandatory-1",
                "status": mandatory_status,
                "evidence": "Mandatory evidence.",
            },
            {
                "requirement_id": "optional-1",
                "status": optional_status,
                "evidence": "Optional evidence.",
            },
        ],
        "preservation_checks": [
            {
                "preservation_id": "preserve-1",
                "status": preservation_status,
                "evidence": "Preservation evidence.",
            }
        ],
        "new_issues": []
        if severity is None
        else [
            {
                "description": "A new issue.",
                "affected_requirement_ids": ["mandatory-1"],
                "severity": severity,
            }
        ],
        "uncertainties": list(uncertainties),
        "recommendation": recommendation,
    }
    payload = VerificationPayload.validate_payload(
        raw,
        context=VerificationValidationContext(
            requirements=REQUIREMENTS,
            preservation_goals=PRESERVATIONS,
        ),
    )
    provenance = VerificationProvenance(
        independence_scope="model",
        verifier_provider_id="qwen" if same_model else "gemini",
        verifier_model_id="planner-model" if same_model else "judge-model",
        planner_provider_id="qwen",
        planner_model_id="planner-model",
        evidence_source="live_service",
        prompt_revision="V06",
        prompt_sha256="a" * 64,
        source_sha256=technical.source_sha256,  # type: ignore[attr-defined]
        candidate_sha256=technical.candidate_sha256,  # type: ignore[attr-defined]
    )
    return VerificationReport(payload=payload, provenance=provenance)


def gate(report: VerificationReport | None, **updates: object) -> ResultGateInput:
    values: dict[str, object] = {
        "execution_status": CandidateExecutionStatus.READY,
        "requirements": REQUIREMENTS,
        "preservation_goals": PRESERVATIONS,
        "preservation_mode": "semantic",
        "optional_policy": BLOCK_OPTIONAL_CHECKS,
        "technical_report": technical_report(),
        "visual_report": report,
    }
    values.update(updates)
    return ResultGateInput.model_validate(values)


def test_all_checks_can_pass_despite_advisory_reject_recommendation() -> None:
    decision = apply_result_gate(gate(visual_report(recommendation="reject")))
    assert decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert decision.independent_visual_evidence


def test_mandatory_failure_dominates_other_passes_and_model_accept() -> None:
    decision = apply_result_gate(gate(visual_report(mandatory_status="violated")))
    assert decision.status is FinalResultStatus.NOT_COMPLETED
    assert "mandatory_requirement_failed" in decision.reason_codes

    preservation = apply_result_gate(gate(visual_report(preservation_status="failed")))
    assert preservation.status is FinalResultStatus.NOT_COMPLETED

    blocking = apply_result_gate(gate(visual_report(severity="blocking")))
    assert blocking.status is FinalResultStatus.NOT_COMPLETED


def test_mandatory_unknown_and_uncertainty_require_review() -> None:
    unknown = apply_result_gate(gate(visual_report(mandatory_status="unverifiable")))
    assert unknown.status is FinalResultStatus.NEEDS_REVIEW

    uncertain = apply_result_gate(gate(visual_report(uncertainties=("Detail is too small.",))))
    assert uncertain.status is FinalResultStatus.NEEDS_REVIEW


def test_same_planner_and_verifier_is_not_independent_acceptance_evidence() -> None:
    decision = apply_result_gate(gate(visual_report(same_model=True)))
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert not decision.independent_visual_evidence
    assert "visual_evidence_not_trusted" in decision.reason_codes


def test_pixel_exact_without_exact_evidence_is_unsupported() -> None:
    decision = apply_result_gate(
        gate(visual_report(), preservation_mode="pixel_exact", exact_pixel_evidence=False)
    )
    assert decision.status is FinalResultStatus.UNSUPPORTED


def test_spoofed_or_stale_provenance_fails_instead_of_accepting() -> None:
    report = visual_report()
    spoofed = report.model_copy(
        update={"provenance": report.provenance.model_copy(update={"candidate_sha256": "f" * 64})}
    )
    decision = apply_result_gate(gate(spoofed))
    assert decision.status is FinalResultStatus.FAILED
    assert decision.reason_codes == ("verification_provenance_mismatch",)


def test_upstream_unsupported_and_failed_remain_distinct() -> None:
    unsupported = ResultGateInput(
        execution_status="unsupported",
        requirements=REQUIREMENTS,
        preservation_goals=PRESERVATIONS,
        preservation_mode="semantic",
        optional_policy=BLOCK_OPTIONAL_CHECKS,
    )
    failed = unsupported.model_copy(update={"execution_status": CandidateExecutionStatus.FAILED})

    assert apply_result_gate(unsupported).status is FinalResultStatus.UNSUPPORTED
    assert apply_result_gate(failed).status is FinalResultStatus.FAILED


@pytest.mark.parametrize(
    "scope,passes", [("trust_all", True), ("model", False), ("provider", False)]
)
def test_same_model_trust_policy_never_claims_independent_evidence(
    scope: str, passes: bool
) -> None:
    report = visual_report(same_model=True)
    provenance = report.provenance.model_validate(
        report.provenance.model_dump() | {"independence_scope": scope}
    )
    report = report.model_copy(update={"provenance": provenance})
    decision = apply_result_gate(gate(report))
    assert (decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS) == passes
    assert not decision.independent_visual_evidence
    assert decision.trusted_visual_evidence == passes
    assert provenance.relation == "same_model"

"""Result-gate tests for the separate preservation axis (R3-P, user decision 153).

Technical reports come from the real deterministic verifier on tiny synthetic images; the
visual reports are labelled test payloads, not model output.
"""

from __future__ import annotations

import hashlib
import io
from functools import cache
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.masking import encode_binary_mask
from image_correction.result_gate import (
    CandidateExecutionStatus,
    FinalResultDecision,
    FinalResultStatus,
    ResultGateInput,
    apply_result_gate,
)
from image_correction.technical_verifier import (
    AUTOMATED_PRESERVATION_CLASSES,
    PreservationEvidenceClass,
    TechnicalOutcome,
    TechnicalVerificationReport,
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
from tests.bounded_drift_fixtures import bounded_drift_settings, box_mask, scene

ROUTE_DIGEST = "ab" * 32
OTHER_DIGEST = "cd" * 32
Class = PreservationEvidenceClass
REQUIREMENTS = (FrozenRequirement(requirement_id="mandatory-1", mandatory=True),)
PRESERVATIONS = (FrozenPreservationGoal(preservation_id="preserve-1", mandatory=True),)


def _png(array: np.ndarray) -> bytes:
    with io.BytesIO() as output:
        Image.fromarray(array, "RGB").save(output, format="PNG")
        return output.getvalue()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@cache
def technical(kind: str) -> TechnicalVerificationReport:
    """Real verifier reports: one per evidence situation the gate must distinguish."""

    source = scene()
    support_area = box_mask(192, 128, (80, 40, 120, 80))
    candidate = source.copy()
    candidate[support_area] = 255 - candidate[support_area]
    if kind == "needs_review":
        support = None
    else:
        support = encode_binary_mask(Image.fromarray(support_area.astype(np.uint8) * 255, "L"))
    if kind == "rejected":
        candidate[0:40, 0:60] = 255 - candidate[0:40, 0:60]
    source_png, candidate_png = _png(source), _png(candidate)
    fields: dict[str, Any] = {
        "source_bytes": source_png,
        "candidate_bytes": candidate_png,
        "expected_source_sha256": _sha(source_png),
        "claimed_candidate_sha256": _sha(candidate_png),
        "claimed_candidate_media_type": "image/png",
        "expected_width": 192,
        "expected_height": 128,
        "max_candidate_bytes": 10_000_000,
        "max_image_pixels": 1_000_000,
        "support_mask_png": support,
        "global_edit": kind == "global_unmeasured",
    }
    if kind in {"bounded_verified", "rejected", "needs_review", "composite_raw"}:
        fields.update(
            preservation_mode="bounded_drift",
            bounded_drift=bounded_drift_settings(),
            route_profile_sha256=ROUTE_DIGEST,
            delivered_by_composite=kind == "composite_raw",
            max_outside_support_change_ratio=1.0 if kind == "composite_raw" else 0.0,
        )
    report = verify_raw_candidate(TechnicalVerificationRequest(**fields))
    expected = {
        "certified": (TechnicalOutcome.PASSED, Class.PIXEL_EXACT_CERTIFIED),
        "global_unmeasured": (TechnicalOutcome.PASSED, Class.UNVERIFIED),
        "bounded_verified": (TechnicalOutcome.PASSED, Class.BOUNDED_DRIFT_VERIFIED),
        "composite_raw": (TechnicalOutcome.PASSED, Class.UNVERIFIED),
        "rejected": (TechnicalOutcome.NOT_COMPLETED, Class.UNVERIFIED),
        "needs_review": (TechnicalOutcome.NEEDS_REVIEW, Class.UNVERIFIED),
    }[kind]
    assert (report.outcome, report.preservation_evidence_class) == expected, report.checks
    return report


KINDS = (
    "certified",
    "global_unmeasured",
    "bounded_verified",
    "composite_raw",
    "rejected",
    "needs_review",
)


def visual(
    report: TechnicalVerificationReport,
    *,
    mandatory: str = "satisfied",
    preservation: str = "passed",
    independent: bool = True,
    spoofed: bool = False,
    uncertain: bool = False,
) -> VerificationReport:
    payload = VerificationPayload.validate_payload(
        {
            "schema_version": "0.5",
            "stage": "verify",
            "checks": [
                {"requirement_id": "mandatory-1", "status": mandatory, "evidence": "Evidence."}
            ],
            "preservation_checks": [
                {"preservation_id": "preserve-1", "status": preservation, "evidence": "Kept."}
            ],
            "new_issues": [],
            "uncertainties": ["Detail is small."] if uncertain else [],
            "recommendation": "accept",
        },
        context=VerificationValidationContext(
            requirements=REQUIREMENTS, preservation_goals=PRESERVATIONS
        ),
    )
    provenance = VerificationProvenance(
        verifier_provider_id="judge" if independent else "qwen",
        verifier_model_id="judge-model" if independent else "planner-model",
        planner_provider_id="qwen",
        planner_model_id="planner-model",
        evidence_source="live_service",
        prompt_revision="V06",
        prompt_sha256="a" * 64,
        source_sha256=report.source_sha256,
        candidate_sha256="f" * 64 if spoofed else report.candidate_sha256,
    )
    return VerificationReport(payload=payload, provenance=provenance)


def gate_input(kind: str, mode: str, **updates: Any) -> ResultGateInput:
    report = technical(kind)
    values: dict[str, Any] = {
        "execution_status": CandidateExecutionStatus.READY,
        "requirements": REQUIREMENTS,
        "preservation_goals": PRESERVATIONS,
        "preservation_mode": mode,
        "exact_pixel_evidence": mode == "pixel_exact",
        "expected_route_profile_sha256": ROUTE_DIGEST if mode == "bounded_drift" else None,
        "technical_report": report,
        "visual_report": visual(report),
    }
    values.update(updates)
    return ResultGateInput.model_validate(values)


def test_semantic_mode_passes_only_with_measured_evidence() -> None:
    certified = apply_result_gate(gate_input("certified", "semantic"))
    assert certified.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert certified.preservation_evidence_class is Class.PIXEL_EXACT_CERTIFIED
    # The visual verifier alone judged preservation: review at most (PM triage 8).
    semantic = apply_result_gate(gate_input("global_unmeasured", "semantic"))
    assert semantic.status is FinalResultStatus.NEEDS_REVIEW
    assert semantic.reason_codes == ("preservation_semantic_only",)
    assert semantic.preservation_evidence_class is Class.SEMANTIC_ONLY


def test_pixel_exact_requires_the_measured_certified_class() -> None:
    passed = apply_result_gate(gate_input("certified", "pixel_exact"))
    assert passed.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    # The capability flag is necessary but never sufficient.
    unmeasured = apply_result_gate(gate_input("global_unmeasured", "pixel_exact"))
    assert unmeasured.status is FinalResultStatus.UNSUPPORTED
    assert unmeasured.reason_codes == ("pixel_exact_evidence_unavailable",)
    flag_missing = apply_result_gate(
        gate_input("certified", "pixel_exact", exact_pixel_evidence=False)
    )
    assert flag_missing.status is FinalResultStatus.UNSUPPORTED


def test_bounded_drift_passes_with_bound_evidence_and_reports_the_class() -> None:
    decision = apply_result_gate(gate_input("bounded_verified", "bounded_drift"))
    assert decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert decision.preservation_evidence_class is Class.BOUNDED_DRIFT_VERIFIED


def test_evidence_from_another_route_profile_fails() -> None:
    decision = apply_result_gate(
        gate_input("bounded_verified", "bounded_drift", expected_route_profile_sha256=OTHER_DIGEST)
    )
    assert decision.status is FinalResultStatus.FAILED
    assert decision.reason_codes == ("preservation_binding_mismatch",)
    # Evidence in a mode that binds no route profile is never reused either.
    semantic = apply_result_gate(gate_input("bounded_verified", "semantic"))
    assert semantic.status is FinalResultStatus.FAILED
    assert semantic.reason_codes == ("preservation_binding_mismatch",)


def test_bounded_drift_without_evidence_needs_review() -> None:
    decision = apply_result_gate(gate_input("composite_raw", "bounded_drift"))
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert decision.reason_codes == ("bounded_drift_evidence_missing",)


def test_identity_requirement_sends_bounded_drift_to_review_only() -> None:
    bounded = apply_result_gate(
        gate_input("bounded_verified", "bounded_drift", identity_requirement_present=True)
    )
    assert bounded.status is FinalResultStatus.NEEDS_REVIEW
    assert bounded.reason_codes == ("identity_drift_unverified",)
    assert bounded.preservation_evidence_class is Class.BOUNDED_DRIFT_VERIFIED
    # Zero changed outside pixels cannot have changed an identity outside the edit.
    certified = apply_result_gate(
        gate_input("certified", "semantic", identity_requirement_present=True)
    )
    assert certified.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS


@pytest.mark.parametrize(
    ("mode", "updates", "message"),
    [
        ("semantic", {"exact_pixel_evidence": True}, "only in pixel_exact"),
        ("bounded_drift", {"exact_pixel_evidence": True}, "only in pixel_exact"),
        ("semantic", {"expected_route_profile_sha256": ROUTE_DIGEST}, "only in bounded_drift"),
        ("pixel_exact", {"expected_route_profile_sha256": ROUTE_DIGEST}, "only in bounded_drift"),
        ("bounded_drift", {"expected_route_profile_sha256": None}, "requires the route profile"),
    ],
)
def test_gate_input_binds_mode_specific_evidence(
    mode: str, updates: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        gate_input("certified", mode, **updates)


@pytest.mark.parametrize("evidence_class", [Class.SEMANTIC_ONLY, Class.UNVERIFIED])
def test_accepted_decision_requires_an_automated_class(evidence_class: Class) -> None:
    with pytest.raises(ValidationError, match="measured preservation evidence"):
        FinalResultDecision(
            status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
            reason_codes=("all_automated_checks_passed",),
            candidate_retained_sha256="0" * 64,
            independent_visual_evidence=True,
            preservation_evidence_class=evidence_class,
        )


@given(
    kind=st.sampled_from(KINDS),
    mode=st.sampled_from(("semantic", "pixel_exact", "bounded_drift")),
    exact_flag=st.booleans(),
    digest=st.sampled_from((ROUTE_DIGEST, OTHER_DIGEST)),
    identity=st.booleans(),
    mandatory=st.sampled_from(("satisfied", "violated", "unverifiable")),
    preservation=st.sampled_from(("passed", "failed", "unverifiable")),
    independent=st.booleans(),
    spoofed=st.booleans(),
    uncertain=st.booleans(),
    with_visual=st.booleans(),
)
def test_no_acceptance_without_an_allowed_class_and_a_visual_pass(
    kind: str,
    mode: str,
    exact_flag: bool,
    digest: str,
    identity: bool,
    mandatory: str,
    preservation: str,
    independent: bool,
    spoofed: bool,
    uncertain: bool,
    with_visual: bool,
) -> None:
    """Fail-closed invariant: PASSED needs a measured allowed class bound to this route,
    a passed technical outcome and a clean independent visual verdict."""

    report = technical(kind)
    gate = gate_input(
        kind,
        mode,
        exact_pixel_evidence=exact_flag and mode == "pixel_exact",
        expected_route_profile_sha256=digest if mode == "bounded_drift" else None,
        identity_requirement_present=identity,
        visual_report=(
            visual(
                report,
                mandatory=mandatory,
                preservation=preservation,
                independent=independent,
                spoofed=spoofed,
                uncertain=uncertain,
            )
            if with_visual
            else None
        ),
    )
    decision = apply_result_gate(gate)
    if decision.preservation_evidence_class is Class.SEMANTIC_ONLY:
        assert decision.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
    if decision.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS:
        return
    assert decision.preservation_evidence_class in AUTOMATED_PRESERVATION_CLASSES
    assert decision.preservation_evidence_class is report.preservation_evidence_class
    assert report.outcome is TechnicalOutcome.PASSED
    assert with_visual and not spoofed and not uncertain and independent
    assert (mandatory, preservation) == ("satisfied", "passed")
    if mode == "pixel_exact":
        assert exact_flag and decision.preservation_evidence_class is Class.PIXEL_EXACT_CERTIFIED
    if report.bounded_drift is not None:
        assert mode == "bounded_drift" and digest == ROUTE_DIGEST
    if mode == "bounded_drift":
        assert report.bounded_drift is not None
    if identity:
        assert decision.preservation_evidence_class is Class.PIXEL_EXACT_CERTIFIED

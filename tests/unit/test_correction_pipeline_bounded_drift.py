"""Pipeline tests for bounded-drift binding, interruption and identity review (R3-P).

The editor, technical and visual verifiers are labelled test doubles; the technical
report is a real bounded-drift verifier report re-keyed to the doubles' byte digests.
"""

from __future__ import annotations

from functools import cache
from typing import Any

import pytest

from image_correction.bounded_drift import BoundedDriftInterruptedError
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    PipelineStage,
    PipelineStatus,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import EditorResult, EditRequest
from image_correction.technical_verifier import (
    PreservationEvidenceClass,
    TechnicalVerificationReport,
    verify_raw_candidate,
)
from tests.unit.test_correction_pipeline import (
    CANDIDATE_SHA256,
    SOURCE_SHA256,
    edit_plan_payload,
    editor_result,
    pipeline_input,
    reviewed_plan,
    visual_report,
)
from tests.unit.test_technical_verifier_bounded_drift import (
    ROUTE_DIGEST,
    bd_request,
    encode,
    inside_edit,
)

OTHER_DIGEST = "cd" * 32


@cache
def bounded_report() -> TechnicalVerificationReport:
    measured = verify_raw_candidate(bd_request(encode(inside_edit())))
    assert measured.preservation_evidence_class is (
        PreservationEvidenceClass.BOUNDED_DRIFT_VERIFIED
    )
    return TechnicalVerificationReport.model_validate(
        {
            **measured.model_dump(mode="python"),
            "source_sha256": SOURCE_SHA256,
            "candidate_sha256": CANDIDATE_SHA256,
        }
    )


def bounded_input(**kwargs: Any) -> CorrectionPipelineInput:
    return pipeline_input(**kwargs).model_copy(
        update={"requested_preservation_mode": "bounded_drift"}
    )


def pipeline(
    technical: Any = None,
    *,
    route_digest: str | None = ROUTE_DIGEST,
    editor: Any = None,
    **kwargs: Any,
) -> CorrectionPipeline:
    return CorrectionPipeline(
        editor=editor or (lambda _request, _instruction: editor_result()),
        technical_verifier=technical or (lambda _request, _result: bounded_report()),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
        bounded_drift_route_profile_sha256=route_digest,
        **kwargs,
    )


def test_bound_evidence_passes_and_reports_its_class() -> None:
    result = pipeline().run(bounded_input())
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert result.final_decision is not None
    assert result.final_decision.preservation_evidence_class is (
        PreservationEvidenceClass.BOUNDED_DRIFT_VERIFIED
    )


def test_evidence_from_another_route_profile_fails_at_the_gate() -> None:
    result = pipeline(route_digest=OTHER_DIGEST).run(bounded_input())
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("preservation_binding_mismatch",)


def test_missing_route_profile_fails_before_the_editor() -> None:
    called = False

    def editor(_request: EditRequest, _instruction: object) -> EditorResult:
        nonlocal called
        called = True
        return editor_result()

    result = pipeline(route_digest=None, editor=editor).run(bounded_input())
    assert result.status is PipelineStatus.FAILED
    assert result.terminal_stage is PipelineStage.PREFLIGHT
    assert result.reason_codes == ("bounded_drift_route_profile_missing",)
    assert not called


@pytest.mark.parametrize("digest", ["A" * 64, "a" * 63, 7])
def test_invalid_route_profile_digest_is_refused(digest: object) -> None:
    with pytest.raises(ValueError, match="route profile"):
        pipeline(route_digest=digest)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("control", "expected", "reason"),
    [
        ("cancel", PipelineStatus.CANCELLED, "cancellation_requested"),
        ("deadline", PipelineStatus.TIMED_OUT, "deadline_exceeded"),
        ("neither", PipelineStatus.FAILED, "technical_verification_interrupted"),
    ],
)
def test_interrupted_measurement_reports_why_it_stopped(
    control: str, expected: PipelineStatus, reason: str
) -> None:
    state = {"stopped": False}

    def technical(_request: EditRequest, _result: EditorResult) -> TechnicalVerificationReport:
        state["stopped"] = True
        raise BoundedDriftInterruptedError("stopped by the test control")

    result = pipeline(
        technical,
        cancel_requested=lambda: control == "cancel" and state["stopped"],
        monotonic=lambda: 10.0 if control == "deadline" and state["stopped"] else 0.0,
    ).run(bounded_input(deadline=5.0))
    assert result.status is expected
    assert result.terminal_stage is PipelineStage.TECHNICAL_VERIFY
    assert result.reason_codes == (reason,)
    # The raw candidate stays retained for inspection.
    assert result.editor_result is not None and result.editor_result.candidate is not None


def test_identity_requirement_sends_a_bounded_drift_pass_to_review() -> None:
    payload = edit_plan_payload()
    payload["requirements"][0]["kind"] = "identity"  # type: ignore[index]
    replay = reviewed_plan(payload)
    result = pipeline().run(bounded_input(replay=replay))
    assert result.status is PipelineStatus.NEEDS_REVIEW
    assert result.reason_codes == ("identity_drift_unverified",)

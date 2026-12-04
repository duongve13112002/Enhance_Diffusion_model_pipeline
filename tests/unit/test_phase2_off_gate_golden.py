"""R-261/R-262 baseline controls, captured at 46cb3913 before adding OCR verdicts."""

from __future__ import annotations

from hashlib import sha256
from itertools import product

from image_correction.correction_pipeline import CorrectionPipeline
from image_correction.result_gate import apply_result_gate
from tests.unit import test_correction_pipeline as pipeline_fixtures
from tests.unit import test_result_gate as gate_fixtures


def test_generic_gate_without_source_marks_keeps_the_baseline_decisions() -> None:
    requirement_states = ("satisfied", "violated", "unverifiable")
    preservation_states = ("passed", "failed", "unverifiable")
    issue_states = (None, "blocking", "nonblocking", "uncertain")
    decisions = []
    for mandatory, optional, preservation, severity in product(
        requirement_states, requirement_states, preservation_states, issue_states
    ):
        report = gate_fixtures.visual_report(
            mandatory_status=mandatory,
            optional_status=optional,
            preservation_status=preservation,
            severity=severity,
        )
        decision = apply_result_gate(gate_fixtures.gate(report))
        candidate_sha256 = report.provenance.candidate_sha256
        assert decision.candidate_retained_sha256 == candidate_sha256
        # Assert the binding, then normalize the digest of the platform-encoded PNG.
        decisions.append(decision.model_dump_json().replace(candidate_sha256, "0" * 64))

    assert len(decisions) == 108
    assert (
        sha256("\n".join(decisions).encode()).hexdigest()
        == "26da9e173886b8eafebbcc2945cc7b79b0aeabcec71cbd9b9b3513752ceb2208"
    )


def test_correction_without_text_evidence_keeps_decision_and_report_bytes() -> None:
    result = CorrectionPipeline(
        editor=lambda *_: pipeline_fixtures.editor_result(),
        technical_verifier=lambda *_: pipeline_fixtures.technical_report(),
        visual_verifier=lambda *_: pipeline_fixtures.visual_report(),
        preservation=pipeline_fixtures.NATIVE_ONLY_PRESERVATION,
        monotonic=lambda: 0.0,
        timing_clock=lambda: 0.0,
    ).run(pipeline_fixtures.pipeline_input())

    assert result.final_decision is not None
    assert result.visual_report is not None
    assert (
        sha256(result.final_decision.model_dump_json().encode()).hexdigest()
        == "7c1d33b65db4131ec70f12cc92506ca9f661b78acd53607eaa7e23e97670d0fd"
    )
    assert (
        sha256(result.visual_report.model_dump_json().encode()).hexdigest()
        == "73f9a279e2ced68cb63e65ce5e5a1a5dc11a5bee40a1c03b874ba46da21cc60c"
    )

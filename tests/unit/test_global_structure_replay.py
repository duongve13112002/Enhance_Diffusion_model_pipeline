"""R-028 coordinator replay: the structure pass re-measures and re-gates the stored pixels.

Decision 512 / 130, pre-mortem gap 3.5 and item 7.4. The store and the judges are labelled test
doubles (as in ``test_semantic_default``); the measurement stub is used only where a passing
report is needed, because the stored harness images are three pixels wide.
"""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from test_candidate_coordinator import route, settings
from test_composite_pipeline import _compose, _strategy
from test_global_structure_metrics import PARAMETERS
from test_global_structure_pixel_gate import PARAMS, counts, report_for
from test_reviewed_authorizations import _stored_review_probe
from test_support_assembly import _request

import image_correction.candidate_coordinator as coordinator_module
from image_correction.candidate_coordinator import CandidateCoordinator, _result_summary
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.global_structure_metrics import (
    GlobalStructureParameters,
    GlobalStructureReason,
    GlobalStructureReport,
    measure_global_structure,
)
from image_correction.result_gate import (
    BLOCK_OPTIONAL_CHECKS,
    CandidateExecutionStatus,
    FinalResultStatus,
    ResultGateInput,
    apply_result_gate,
)
from image_correction.structural_verification import GlobalStructurePixelInput, StructuralVerdict
from image_correction.support_assembly import _preservation_bindings
from image_correction.verification_contracts import FrozenRequirement


class Harness:
    """The raw global candidate of ``test_semantic_default`` with a rewritable final decision."""

    def __init__(
        self,
        support: Any = None,
        *,
        service_id: str = "sdxl",
        resolved: Any = None,
        strategy: Any = None,
    ) -> None:
        binding, _, _ = _compose(strategy or _strategy(), kind="global")
        self.result = binding.runner(binding.work)
        self.store, _registry, self.authorization, _ = _stored_review_probe(
            support or _request("global")
        )
        if service_id != self.authorization.service_id:
            self.authorization = self.store.bind(
                replace(self.authorization, service_id=service_id), self.store.payloads["review"]
            )
        self.coordinator = CandidateCoordinator(
            store=self.store,
            routes=(route(service_id, lambda context: self.result, lambda: None),),
            settings=replace(settings(service_id), allow_global_edit=True),
            resolved=resolved,
        )
        self.route = replace(
            self.coordinator._routes[0], capability_id=self.result.replay_key.capability_id
        )
        self.candidate = self.result.editor_result.candidate
        self.store.put("raw", CorrectionArtifactKind.RAW_CANDIDATE, self.candidate.data)
        self.record = SimpleNamespace(
            ordinal=0,
            raw_candidate_artifact_id="raw",
            result_artifact_id="report",
            service_id=service_id,
            production_eligible=self.route.production_eligible,
            evaluation_only=self.route.evaluation_only,
            reviewable=True,
        )
        self.store.candidates_for_job = lambda job: (self.record,)
        self.technical = self.result.technical_report
        self.publish(self.result)

    def publish(self, result: Any) -> None:
        self.result = result
        report = json.dumps(
            _result_summary(result, composite_artifact_id=None),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
        self.store.put("report", CorrectionArtifactKind.FINAL_REPORT, report)
        self.record.result_sha256 = self.store.records["report"].sha256
        self.record.pipeline_status = result.status.value
        self.record.reason_codes = result.reason_codes

    def record_pixels(self, pixels: GlobalStructurePixelInput | None) -> Any:
        """Re-gate exactly as the replay does, then store the pipeline result that carries it."""

        plan = self.authorization.support_request.reviewed_plan
        _, goals, _ = _preservation_bindings(plan.plan)
        decision = apply_result_gate(
            ResultGateInput(
                execution_status=CandidateExecutionStatus.READY,
                requirements=tuple(
                    FrozenRequirement(requirement_id=item.id, mandatory=True)
                    for item in plan.plan.requirements
                ),
                preservation_goals=goals,
                preservation_mode="semantic",
                optional_policy=BLOCK_OPTIONAL_CHECKS,
                require_global_structure=True,
                global_structure_pixels=pixels,
                technical_report=self.technical,
                visual_report=self.result.visual_report,
            )
        )
        status = (
            self.result.status
            if decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
            else type(self.result.status)(decision.status.value)
        )
        self.publish(
            self.result.model_copy(
                update={
                    "final_decision": decision,
                    "status": status,
                    "reason_codes": decision.reason_codes,
                }
            )
        )
        return decision

    def replay(self, *, allow_unverified: bool = False) -> bool:
        return self.coordinator._has_automatic_global_evidence(
            self.route, 0, self.result, allow_unverified=allow_unverified
        )

    def configure(self, **updates: Any) -> None:
        self.coordinator._settings = replace(self.coordinator._settings, **updates)


def pixels_for(harness: Harness, **kwargs: Any) -> GlobalStructurePixelInput:
    parameters = kwargs.pop("parameters", PARAMS)
    decides = kwargs.pop("decides", True)
    return GlobalStructurePixelInput(
        parameters=parameters,
        report=report_for(harness.technical, parameters, **kwargs),
        decides=decides,
    )


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Harness:
    return Harness()


Call = tuple[bytes, bytes, GlobalStructureParameters]


def stub_measure(
    monkeypatch: pytest.MonkeyPatch, report: GlobalStructureReport | None
) -> list[Call]:
    calls: list[Call] = []

    def fake(source: bytes, candidate: bytes, parameters: GlobalStructureParameters) -> Any:
        calls.append((source, candidate, parameters))
        return report

    monkeypatch.setattr(coordinator_module, "measure_global_structure", fake)
    return calls


VERIFIED = {"automatic_global_pass": "structure_verified", "global_structure": PARAMS}


def test_the_baseline_replay_without_pixels_still_holds(harness: Harness) -> None:
    assert harness.replay() is True


def test_structure_verified_passes_only_with_a_recorded_and_remeasured_report(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pixels = pixels_for(harness)
    decision = harness.record_pixels(pixels)
    assert decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    calls = stub_measure(monkeypatch, pixels.report)
    harness.configure(**VERIFIED)
    assert harness.replay() is True
    (source, candidate, parameters) = calls[0]
    assert candidate == harness.candidate.data
    assert source == harness.store.payloads["source"]
    assert parameters == PARAMS


def test_structure_verified_refuses_a_decision_without_a_pixel_report(harness: Harness) -> None:
    harness.record_pixels(None)
    harness.configure(**VERIFIED)
    assert harness.replay() is False
    # The unverified-only policy never passes anything on it either, but it replays as before.
    harness.configure(automatic_global_pass="completed_unverified_only", global_structure=PARAMS)
    assert harness.replay() is True


def test_a_report_without_deployment_parameters_is_refused(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pixels = pixels_for(harness)
    harness.record_pixels(pixels)
    stub_measure(monkeypatch, pixels.report)
    harness.configure(automatic_global_pass="structure_verified", global_structure=None)
    assert harness.replay() is False


def test_the_thresholds_of_this_deployment_decide_not_the_recorded_ones(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pixels = pixels_for(harness)
    harness.record_pixels(pixels)
    stub_measure(monkeypatch, pixels.report)
    stricter = GlobalStructureParameters(**(PARAMETERS | {"edge_agreement_min": 0.99}))
    harness.configure(automatic_global_pass="structure_verified", global_structure=stricter)
    assert harness.replay() is False


def test_a_recorded_report_that_does_not_match_the_stored_pixels_is_refused(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pixels = pixels_for(harness)
    harness.record_pixels(pixels)
    forged_better = report_for(harness.technical, measurement=counts(source_edge_pixels=2000))
    stub_measure(monkeypatch, forged_better)  # what the stored pixels really measure
    harness.configure(**VERIFIED)
    assert harness.replay() is False


def test_a_missing_or_foreign_stored_source_is_refused(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pixels = pixels_for(harness)
    harness.record_pixels(pixels)
    stub_measure(monkeypatch, pixels.report)
    harness.configure(**VERIFIED)
    real = harness.coordinator._artifact_bytes
    source = harness.store.payloads["source"]
    shown: list[list[tuple[str, bytes]]] = []

    def stored_sources(job_id: str, kind: CorrectionArtifactKind) -> list[tuple[str, bytes]]:
        if kind is CorrectionArtifactKind.SOURCE_IMAGE:
            return shown[0]
        return real(job_id, kind)

    monkeypatch.setattr(harness.coordinator, "_artifact_bytes", stored_sources)
    digest = harness.technical.source_sha256
    for listing, expected in (
        ([], False),
        ([(digest, source), (digest, source)], False),
        ([("d" * 64, source)], False),
        ([(digest, source)], True),
    ):
        shown[:] = [listing]
        assert harness.replay() is expected


@pytest.mark.parametrize(
    "kwargs",
    [
        {"measurement": counts(source_edge_matched=0)},
        {"measurement": counts(source_edge_pixels=0, source_edge_matched=0)},
        {"reason": GlobalStructureReason.CANVAS_MISMATCH},
    ],
)
def test_an_unverified_or_changed_structure_never_replays_as_a_pass(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, kwargs: dict[str, Any]
) -> None:
    """Pre-mortem 7.4: the coordinator cannot turn an unverifiable measurement into a pass."""

    pixels = pixels_for(harness, **kwargs)
    decision = harness.record_pixels(pixels)
    assert decision.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
    stub_measure(monkeypatch, pixels.report)
    harness.configure(**VERIFIED)
    assert harness.replay() is False


def test_a_recording_decision_replays_when_unverified_only_and_never_as_a_structure_pass(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1 (B1 fix 1): a changed pixel verdict recorded in the dark mode must not auto-pass later."""

    pixels = pixels_for(harness, decides=False, measurement=counts(source_edge_matched=0))
    decision = harness.record_pixels(pixels)
    assert decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert decision.structural_verification is not None
    assert decision.structural_verification.pixel_verdict is StructuralVerdict.CHANGED
    stub_measure(monkeypatch, pixels.report)
    harness.configure(automatic_global_pass="completed_unverified_only", global_structure=PARAMS)
    assert harness.replay() is True
    # The structure mode re-gates the same measurement as CHANGED, so the recorded pass differs.
    harness.configure(**VERIFIED)
    assert harness.replay() is False


def test_a_deciding_decision_does_not_replay_in_a_mode_that_would_gate_it_differently(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pixels = pixels_for(harness, decides=True, measurement=counts(source_edge_matched=0))
    decision = harness.record_pixels(pixels)
    assert decision.status is FinalResultStatus.NOT_COMPLETED
    stub_measure(monkeypatch, pixels.report)
    harness.configure(**VERIFIED)
    assert harness.replay() is False


def test_the_real_measurement_of_a_tiny_stored_pair_replays_as_unverified_only(
    harness: Harness,
) -> None:
    """No stub: the stored three-pixel images are below the minimum dimension."""

    source = harness.store.payloads["source"]
    report = measure_global_structure(source, harness.candidate.data, PARAMS)
    assert report.reason is GlobalStructureReason.IMAGE_TOO_SMALL
    decision = harness.record_pixels(
        GlobalStructurePixelInput(parameters=PARAMS, report=report, decides=True)
    )
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    harness.configure(**VERIFIED)
    assert harness.replay() is False
    assert harness.replay(allow_unverified=True) is True

"""B1 fix 1 (F1, decision 512): the pixel verdict decides only under ``structure_verified``.

The same changed edit runs through the real :class:`CorrectionPipeline` twice. With the recording
input (``completed_unverified_only``) it ends exactly as it did before the pixel check existed;
with the deciding input (``structure_verified``) it ends not completed. The pixel measurement is
a labelled double (the stored fixture bytes are not images); the metrics themselves are covered
by ``test_global_structure_metrics.py``.
"""

from __future__ import annotations

from functools import partial
from typing import Any

import pytest
from test_correction_pipeline import (
    edit_request,
    editor_result,
    pipeline_input,
    technical_report,
    visual_report,
)
from test_global_structure import comparison
from test_global_structure_pixel_gate import PARAMS, counts, report_for

from image_correction import correction_pipeline as pipeline_module
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineResult,
    PipelineStatus,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import RegionSupportKind
from image_correction.global_structure_metrics import GlobalStructureMeasurement
from image_correction.result_gate import FinalResultStatus
from image_correction.structural_verification import StructuralVerdict


def global_request() -> Any:
    request = edit_request()
    region = request.regions[0].model_copy(update={"support_kind": RegionSupportKind.GLOBAL})
    return request.model_copy(update={"regions": (region,)})


def inventory_unchanged_report() -> Any:
    report = visual_report()
    return report.model_copy(
        update={
            "payload": report.payload.model_copy(update={"structural_comparison": comparison()})
        }
    )


def run(
    monkeypatch: pytest.MonkeyPatch,
    measurement: GlobalStructureMeasurement,
    *,
    decides: bool,
    configured: bool = True,
) -> CorrectionPipelineResult:
    report = report_for(technical_report(), PARAMS, measurement=measurement)
    monkeypatch.setattr(pipeline_module, "measure_global_structure", lambda *_args: report)
    pipeline = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: inventory_unchanged_report(),
        capability_preflight=lambda _request: (),
        preservation=NATIVE_ONLY_PRESERVATION,
        global_structure=PARAMS if configured else None,
        global_structure_decides=decides,
    )
    return pipeline.run(pipeline_input(request=global_request()))


CHANGED_EDGES = counts(source_edge_matched=0)
BIG_REGION = counts(
    changed_pixels=5000, largest_component_pixels=5000, largest_component_box=(0, 0, 1, 1)
)


@pytest.mark.parametrize("measurement", [CHANGED_EDGES, BIG_REGION])
def test_a_changed_pixel_verdict_changes_nothing_in_the_recording_mode(
    monkeypatch: pytest.MonkeyPatch, measurement: GlobalStructureMeasurement
) -> None:
    before = run(monkeypatch, counts(), decides=False, configured=False)
    result = run(monkeypatch, measurement, decides=False)
    assert before.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    # Delivered exactly as before the pixel check: same status, reasons and candidate.
    assert result.status is before.status
    assert result.reason_codes == before.reason_codes
    assert result.final_decision is not None and before.final_decision is not None
    assert result.final_decision.status is before.final_decision.status
    assert (
        result.final_decision.candidate_retained_sha256
        == before.final_decision.candidate_retained_sha256
    )
    # The finding is in the receipt.
    evidence = result.final_decision.structural_verification
    assert evidence is not None and evidence.pixel is not None
    assert evidence.verdict is StructuralVerdict.UNCHANGED
    assert evidence.pixel_verdict is StructuralVerdict.CHANGED
    assert evidence.pixel_reason_code is not None


@pytest.mark.parametrize(
    ("measurement", "reason"),
    [
        (CHANGED_EDGES, "global_structure_edge_agreement_low"),
        (BIG_REGION, "global_structure_changed_component_large"),
    ],
)
def test_the_same_changed_edit_ends_not_completed_in_the_structure_mode(
    monkeypatch: pytest.MonkeyPatch, measurement: GlobalStructureMeasurement, reason: str
) -> None:
    result = run(monkeypatch, measurement, decides=True)
    assert result.status is PipelineStatus.NOT_COMPLETED
    assert result.final_decision is not None
    assert result.final_decision.status is FinalResultStatus.NOT_COMPLETED
    assert reason in result.final_decision.reason_codes
    evidence = result.final_decision.structural_verification
    assert evidence is not None and evidence.verdict is StructuralVerdict.CHANGED
    assert evidence.pixel_verdict is StructuralVerdict.CHANGED


def test_an_unchanged_edit_passes_in_both_modes_and_records_the_pixel_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for decides in (False, True):
        result = run(monkeypatch, counts(), decides=decides)
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
        assert result.final_decision is not None
        evidence = result.final_decision.structural_verification
        assert evidence is not None and evidence.pixel_verdict is StructuralVerdict.UNCHANGED


@pytest.mark.parametrize("decides", [False, True])
def test_the_composer_hands_the_mode_and_the_parameters_to_the_pipeline(
    monkeypatch: pytest.MonkeyPatch, decides: bool
) -> None:
    """The route's mode must reach the pipeline that gates; a dropped flag would go dark or live."""

    import test_composite_pipeline as composite_fixtures

    import image_correction.correction_composition as composition_module

    seen: list[dict[str, Any]] = []

    class SpyPipeline(CorrectionPipeline):
        def __init__(self, **kwargs: Any) -> None:
            seen.append(kwargs)
            super().__init__(**kwargs)

    monkeypatch.setattr(composition_module, "CorrectionPipeline", SpyPipeline)
    monkeypatch.setattr(
        composite_fixtures,
        "ReviewedCorrectionComposer",
        partial(
            composition_module.ReviewedCorrectionComposer,
            global_structure=PARAMS,
            global_structure_decides=decides,
        ),
    )
    composite_fixtures._compose(composite_fixtures._strategy())
    assert len(seen) == 1
    assert seen[0]["global_structure"] == PARAMS
    assert seen[0]["global_structure_decides"] is decides


def test_the_pipeline_refuses_a_deciding_mode_without_parameters_or_a_non_bool() -> None:
    common: dict[str, Any] = {
        "editor": lambda _request, _instruction: editor_result(),
        "technical_verifier": lambda _request, _result: technical_report(),
        "visual_verifier": lambda _request, _result, _technical: inventory_unchanged_report(),
        "preservation": NATIVE_ONLY_PRESERVATION,
    }
    with pytest.raises(ValueError):
        CorrectionPipeline(**common, global_structure_decides=True)
    for bad in (1, "yes", None):
        with pytest.raises(TypeError):
            CorrectionPipeline(**common, global_structure=PARAMS, global_structure_decides=bad)

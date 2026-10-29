"""R-028 pixel evidence in the structural decision, the result gate and the coordinator replay.

Decision 512 / 130, pre-mortem gap 3.5 and item 7.4. The pixel reports here are built by hand
(labelled doubles bound to the technical report's hashes) so each rule is probed alone; the
measurement itself is covered by ``test_global_structure_metrics.py``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from test_global_structure import comparison
from test_global_structure_metrics import PARAMETERS
from test_result_gate import gate, technical_report, visual_report

from image_correction.global_structure_metrics import (
    GLOBAL_STRUCTURE_IMPLEMENTATION_VERSION,
    GlobalStructureMeasurement,
    GlobalStructureParameters,
    GlobalStructureReason,
    GlobalStructureReport,
    GlobalStructureState,
    parameters_digest,
)
from image_correction.result_gate import (
    FinalResultDecision,
    FinalResultStatus,
    ResultGateInput,
    apply_result_gate,
)
from image_correction.structural_verification import (
    GlobalStructurePixelInput,
    StructuralVerdict,
    StructuralVerificationRecord,
    evaluate_global_structure,
)

PARAMS = GlobalStructureParameters(**PARAMETERS)


def counts(**updates: Any) -> GlobalStructureMeasurement:
    values: dict[str, Any] = {
        "analysis_width": 100,
        "analysis_height": 100,
        "downscale_factor": 1,
        "source_edge_pixels": 1000,
        "candidate_edge_pixels": 1000,
        "source_edge_matched": 1000,
        "candidate_edge_matched": 1000,
        "changed_pixels": 0,
        "largest_component_pixels": 0,
        "largest_component_box": None,
    }
    values.update(updates)
    return GlobalStructureMeasurement(**values)


def report_for(
    technical: Any,
    parameters: GlobalStructureParameters = PARAMS,
    *,
    measurement: GlobalStructureMeasurement | None = None,
    reason: GlobalStructureReason | None = None,
    **updates: Any,
) -> GlobalStructureReport:
    measured = reason is None
    values: dict[str, Any] = {
        "implementation_version": GLOBAL_STRUCTURE_IMPLEMENTATION_VERSION,
        "state": GlobalStructureState.MEASURED if measured else GlobalStructureState.UNVERIFIABLE,
        "reason": reason,
        "measurement": (measurement or counts()) if measured else None,
        "source_sha256": technical.source_sha256,
        "candidate_sha256": technical.candidate_sha256,
        "parameters_sha256": parameters_digest(parameters),
    }
    values.update(updates)
    return GlobalStructureReport(**values)


def decide(pixels: Any, **kwargs: Any) -> Any:
    technical = technical_report()
    defaults = {
        "source_sha256": technical.source_sha256,
        "candidate_sha256": technical.candidate_sha256,
    }
    return evaluate_global_structure(comparison(), pixels, **(defaults | kwargs))


def pixel_input(*, decides: bool = True, **updates: Any) -> GlobalStructurePixelInput:
    technical = technical_report()
    return GlobalStructurePixelInput(
        parameters=PARAMS, report=report_for(technical, **updates), decides=decides
    )


def pixel_gate(pixels: GlobalStructurePixelInput | None, **updates: Any) -> FinalResultDecision:
    report = visual_report()
    report = report.model_copy(
        update={
            "payload": report.payload.model_copy(update={"structural_comparison": comparison()})
        }
    )
    return apply_result_gate(
        gate(report, require_global_structure=True, global_structure_pixels=pixels, **updates)
    )


# the decision


def test_unchanged_pixels_and_inventory_are_unchanged_and_carry_the_report() -> None:
    pixels = pixel_input()
    decision = decide(pixels)
    assert decision.verdict is StructuralVerdict.UNCHANGED
    assert decision.reason_code == "global_structure_unchanged"
    assert decision.pixel == pixels.report


@pytest.mark.parametrize(
    ("measurement", "verdict", "reason"),
    [
        (counts(source_edge_matched=799), "changed", "global_structure_edge_agreement_low"),
        (counts(candidate_edge_matched=799), "changed", "global_structure_edge_agreement_low"),
        (counts(source_edge_matched=800, candidate_edge_matched=800), "unchanged", None),
        (
            counts(
                changed_pixels=101,
                largest_component_pixels=101,
                largest_component_box=(0, 0, 1, 1),
            ),
            "changed",
            "global_structure_changed_component_large",
        ),
        (
            counts(
                changed_pixels=100,
                largest_component_pixels=100,
                largest_component_box=(0, 0, 1, 1),
            ),
            "unchanged",
            None,
        ),
        (
            counts(candidate_edge_pixels=0, candidate_edge_matched=0),
            "changed",
            "global_structure_candidate_texture_lost",
        ),
        (
            counts(candidate_edge_pixels=99, candidate_edge_matched=99),
            "changed",
            "global_structure_candidate_texture_lost",
        ),
        (
            counts(source_edge_pixels=0, source_edge_matched=0),
            "unverified",
            "global_structure_insufficient_texture",
        ),
        (
            counts(source_edge_pixels=99, source_edge_matched=99),
            "unverified",
            "global_structure_insufficient_texture",
        ),
    ],
)
def test_each_threshold_is_applied_to_the_configured_parameters(
    measurement: GlobalStructureMeasurement, verdict: str, reason: str | None
) -> None:
    # The block tolerates 10 % of 10 000 pixels as one changed region and 100 texture pixels.
    parameters = PARAMS.model_copy(
        update={
            "largest_changed_component_max_fraction": 0.01,
            "min_changed_area_fraction": 0.001,
            "edge_agreement_min": 0.8,
            "min_edge_pixel_fraction": 0.01,
        }
    )
    technical = technical_report()
    report = report_for(technical, parameters, measurement=measurement)
    decision = decide(GlobalStructurePixelInput(parameters=parameters, report=report, decides=True))
    assert decision.verdict is StructuralVerdict(verdict)
    if reason is not None:
        assert decision.reason_code == reason


@pytest.mark.parametrize("reason", list(GlobalStructureReason))
def test_an_unmeasurable_pair_is_unverified_with_its_own_reason(
    reason: GlobalStructureReason,
) -> None:
    decision = decide(pixel_input(reason=reason))
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == f"global_structure_{reason.value}"
    assert decision.pixel is not None and decision.pixel.measurement is None


def test_a_missing_report_is_unverified() -> None:
    decision = decide(GlobalStructurePixelInput(parameters=PARAMS, report=None, decides=True))
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_pixel_evidence_missing"
    assert decision.pixel is None


def test_a_report_made_under_other_parameters_is_unverified() -> None:
    """The digest covers the thresholds, so a record can neither loosen nor tighten them."""

    technical = technical_report()
    looser = PARAMS.model_copy(update={"edge_agreement_min": 0.1})
    report = report_for(technical, looser)
    decision = decide(GlobalStructurePixelInput(parameters=PARAMS, report=report, decides=True))
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_pixel_parameters_mismatch"


def test_a_report_from_another_implementation_version_is_unverified() -> None:
    decision = decide(pixel_input(implementation_version="0"))
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_pixel_parameters_mismatch"


@pytest.mark.parametrize("field", ["source_sha256", "candidate_sha256"])
def test_a_report_for_another_image_pair_is_misbound(field: str) -> None:
    decision = decide(pixel_input(**{field: "f" * 64}))
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_pixel_misbound"


def test_without_the_verified_hashes_the_report_is_misbound() -> None:
    decision = evaluate_global_structure(comparison(), pixel_input())
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_pixel_misbound"


@pytest.mark.parametrize(
    "forged",
    [object(), {"parameters": PARAMS, "report": None}, "unchanged", 1, [PARAMS]],
)
def test_malformed_pixel_input_is_unverified(forged: object) -> None:
    decision = decide(forged)
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_pixel_evidence_invalid"


def test_a_constructed_report_that_skips_validation_cannot_pass() -> None:
    technical = technical_report()
    good = report_for(technical)
    forged = good.model_construct(
        **{**good.__dict__, "state": GlobalStructureState.MEASURED, "measurement": None}
    )
    decision = decide(GlobalStructurePixelInput.model_construct(parameters=PARAMS, report=forged))
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_pixel_evidence_invalid"


def test_the_weaker_verdict_of_inventory_and_pixels_wins() -> None:
    technical = technical_report()
    kwargs = {
        "source_sha256": technical.source_sha256,
        "candidate_sha256": technical.candidate_sha256,
    }
    bad = pixel_input(measurement=counts(source_edge_matched=0))
    changed = evaluate_global_structure(comparison(source_inventory_complete=False), bad, **kwargs)
    assert changed.verdict is StructuralVerdict.CHANGED  # changed beats unverified
    unverified = evaluate_global_structure(
        comparison(source_inventory_complete=False), pixel_input(), **kwargs
    )
    assert unverified.verdict is StructuralVerdict.UNVERIFIED
    assert unverified.reason_code == "global_structure_inventory_incomplete"
    assert evaluate_global_structure(None, pixel_input(), **kwargs).verdict is (
        StructuralVerdict.UNVERIFIED
    )


def test_without_pixels_the_decision_is_the_old_inventory_only_one() -> None:
    decision = evaluate_global_structure(comparison())
    assert decision.verdict is StructuralVerdict.UNCHANGED
    assert decision.pixel is None
    assert "pixel" not in decision.model_dump(mode="json")


# the result gate


def test_the_gate_passes_only_with_pixel_evidence_recorded_in_the_decision() -> None:
    pixels = pixel_input()
    decision = pixel_gate(pixels)
    assert decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert decision.structural_verification is not None
    assert decision.structural_verification.pixel == pixels.report
    # The legacy call (no pixel evidence) still passes at the gate but records no pixel report,
    # which is what the coordinator refuses for structure_verified.
    legacy = pixel_gate(None)
    assert legacy.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert legacy.structural_verification is not None
    assert legacy.structural_verification.pixel is None


def test_a_decision_with_a_pixel_report_round_trips_and_old_dumps_still_load() -> None:
    decision = pixel_gate(pixel_input())
    dumped = json.loads(decision.model_dump_json())
    assert FinalResultDecision.model_validate(dumped) == decision
    legacy = json.loads(pixel_gate(None).model_dump_json())
    assert "pixel" not in legacy["structural_verification"]
    reloaded = FinalResultDecision.model_validate(legacy).structural_verification
    assert reloaded is not None and reloaded.pixel is None


@pytest.mark.parametrize(
    ("measurement", "status", "reason"),
    [
        (
            counts(source_edge_matched=0),
            FinalResultStatus.NOT_COMPLETED,
            "global_structure_edge_agreement_low",
        ),
        (
            counts(source_edge_pixels=0, source_edge_matched=0),
            FinalResultStatus.NEEDS_REVIEW,
            "global_structure_insufficient_texture",
        ),
    ],
)
def test_a_failing_pixel_metric_blocks_the_pass(
    measurement: GlobalStructureMeasurement, status: FinalResultStatus, reason: str
) -> None:
    decision = pixel_gate(pixel_input(measurement=measurement))
    assert decision.status is status
    assert reason in decision.reason_codes
    assert decision.structural_verification is not None
    assert decision.structural_verification.pixel is not None


def test_an_unverifiable_measurement_never_passes_the_gate() -> None:
    """Pre-mortem 7.4: an unmeasurable pair reaches review, not a pass."""

    decision = pixel_gate(pixel_input(reason=GlobalStructureReason.CANVAS_MISMATCH))
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert "global_structure_canvas_mismatch" in decision.reason_codes


def test_a_deciding_pixel_change_is_never_ignored_when_structure_is_not_required() -> None:
    report = visual_report()
    report = report.model_copy(
        update={
            "payload": report.payload.model_copy(update={"structural_comparison": comparison()})
        }
    )
    bad = pixel_input(measurement=counts(source_edge_matched=0), decides=True)
    decision = apply_result_gate(
        gate(report, require_global_structure=False, global_structure_pixels=bad)
    )
    assert decision.status is FinalResultStatus.NOT_COMPLETED


# B1 fix 1 (F1, decision 512): under completed_unverified_only the pixel verdict is evidence only

RECORD_ONLY_CASES = [
    counts(source_edge_matched=0),
    counts(candidate_edge_matched=0),
    counts(candidate_edge_pixels=0, candidate_edge_matched=0),
    counts(changed_pixels=5000, largest_component_pixels=5000, largest_component_box=(0, 0, 1, 1)),
    counts(source_edge_pixels=0, source_edge_matched=0),
]


@pytest.mark.parametrize("measurement", RECORD_ONLY_CASES)
def test_a_recording_pixel_input_leaves_the_decision_as_it_was_before_the_pixel_check(
    measurement: GlobalStructureMeasurement,
) -> None:
    baseline = pixel_gate(None)
    recorded = pixel_gate(pixel_input(measurement=measurement, decides=False))
    assert recorded.status is baseline.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert recorded.reason_codes == baseline.reason_codes
    assert recorded.candidate_retained_sha256 == baseline.candidate_retained_sha256
    evidence = recorded.structural_verification
    assert evidence is not None and evidence.verdict is StructuralVerdict.UNCHANGED
    assert evidence.reason_code == "global_structure_unchanged"
    assert evidence.pixel is not None and evidence.pixel_verdict is not StructuralVerdict.UNCHANGED
    assert evidence.pixel_reason_code is not None


@pytest.mark.parametrize("measurement", RECORD_ONLY_CASES[:4])
def test_the_same_changed_pixels_end_changed_when_the_input_decides(
    measurement: GlobalStructureMeasurement,
) -> None:
    decision = pixel_gate(pixel_input(measurement=measurement, decides=True))
    assert decision.status is FinalResultStatus.NOT_COMPLETED
    recorded = pixel_gate(pixel_input(measurement=measurement, decides=False))
    assert decision.structural_verification is not None
    assert recorded.structural_verification is not None
    # One finding, two modes: only the verdict differs, the evidence is the same.
    assert (
        decision.structural_verification.pixel_verdict
        == recorded.structural_verification.pixel_verdict
    )
    assert decision.structural_verification.pixel == recorded.structural_verification.pixel


def test_a_recording_pixel_input_keeps_the_inventorys_own_verdict() -> None:
    lost = comparison(
        objects=[
            {
                "object_id": "person-1",
                "description": "Protected person",
                "source_count": 2,
                "candidate_count": 1,
            }
        ]
    )
    report = visual_report()
    report = report.model_copy(
        update={"payload": report.payload.model_copy(update={"structural_comparison": lost})}
    )
    decision = apply_result_gate(
        gate(
            report,
            require_global_structure=True,
            global_structure_pixels=pixel_input(decides=False),
        )
    )
    assert decision.status is FinalResultStatus.NOT_COMPLETED
    assert "global_structure_object_lost" in decision.reason_codes


@pytest.mark.parametrize("decides", [False, True])
def test_the_decision_always_records_what_the_pixel_part_found(decides: bool) -> None:
    decision = pixel_gate(pixel_input(measurement=counts(source_edge_matched=0), decides=decides))
    assert decision.structural_verification is not None
    assert decision.structural_verification.pixel_verdict is StructuralVerdict.CHANGED
    assert decision.structural_verification.pixel_reason_code == (
        "global_structure_edge_agreement_low"
    )


def test_the_deciding_flag_has_no_default_and_must_be_a_real_bool() -> None:
    technical = technical_report()
    with pytest.raises(ValueError):
        GlobalStructurePixelInput.model_validate(
            {"parameters": PARAMS.model_dump(), "report": report_for(technical).model_dump()}
        )
    with pytest.raises(ValueError):
        GlobalStructurePixelInput.model_validate(
            {
                "parameters": PARAMS.model_dump(),
                "report": report_for(technical).model_dump(),
                "decides": 0,
            }
        )


def test_an_unreadable_pixel_input_decides_even_in_the_recording_mode() -> None:
    """Fail closed: a forged or malformed input cannot hide behind the recording mode."""

    decision = decide(object())
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_pixel_evidence_invalid"
    forged = GlobalStructurePixelInput.model_construct(parameters=PARAMS, report=None, decides="no")
    assert decide(forged).verdict is StructuralVerdict.UNVERIFIED


def test_an_old_decision_dump_without_pixel_fields_stays_valid_and_unchanged() -> None:
    decision = pixel_gate(None)
    assert decision.structural_verification is not None
    dumped = decision.structural_verification.model_dump()
    assert "pixel" not in dumped
    assert "pixel_verdict" not in dumped and "pixel_reason_code" not in dumped
    assert StructuralVerificationRecord.model_validate(dumped) == decision.structural_verification


def test_the_gate_input_refuses_foreign_pixel_input() -> None:
    with pytest.raises(ValueError):
        ResultGateInput.model_validate(
            gate(None).model_dump() | {"global_structure_pixels": {"parameters": 1, "report": 2}}
        )


def test_the_record_class_carries_the_pixel_report() -> None:
    assert "pixel" in StructuralVerificationRecord.model_fields

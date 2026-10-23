"""Verifier integration of the exterior-preservation metric (R-059, R-060, R3-PRES-REPORT)."""

from __future__ import annotations

import hashlib
import io
from typing import Any, Literal

import numpy as np
import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError

from image_correction.masking import encode_binary_mask
from image_correction.preservation_metric import (
    PreservationMetricBinding,
    PreservationMetricParameters,
    PreservationMetricState,
    PreservationReasonCode,
)
from image_correction.technical_verifier import (
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    TechnicalVerificationReport,
    TechnicalVerificationRequest,
    verify_raw_candidate,
)

SIZE = 112
MANIFEST = "c" * 64
Mode = Literal["off", "report", "gate"]


def parameters(**overrides: Any) -> PreservationMetricParameters:
    values: dict[str, Any] = {
        "metric_id": "aligned_tiled_residual_v1",
        "tile_px": 16,
        "exterior_margin_px": 0,
        "max_registration_shift_px": 8.0,
        "registration_min_overlap_fraction": 0.5,
        "registration_trim_fraction": 0.15,
        "local_shift_radius_px": 1,
        "colour_fit_trim_fraction": 0.1,
        "colour_fit_max_samples": 100_000,
        "max_colour_gain_deviation": 0.3,
        "max_colour_offset": 40.0,
        "min_exterior_tiles": 2,
        "min_tile_exterior_fraction": 0.5,
        "min_measured_exterior_fraction": 0.5,
        "tile_delta_e_threshold": 2.3,
        "tile_structure_threshold": 2.0,
        "pass_max_flagged_tile_ratio": 0.0,
        "reject_above_flagged_tile_ratio": 0.1,
    }
    values.update(overrides)
    return PreservationMetricParameters(**values)


def _source_image() -> Image.Image:
    rng = np.random.default_rng(3)
    small = rng.integers(0, 255, (14, 14, 3), dtype=np.uint8)
    big = Image.fromarray(small).resize((160, 160), Image.Resampling.BICUBIC)
    return big.crop((16, 16, 16 + SIZE, 16 + SIZE))


SOURCE_IMAGE = _source_image()


def png(image: Image.Image) -> bytes:
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


SOURCE = png(SOURCE_IMAGE)


def support_mask(box: tuple[int, int, int, int] = (40, 40, 70, 70)) -> bytes:
    image = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(image).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=255)
    return encode_binary_mask(image)


def candidate_png(*, leak: bool = False, shift: int = 0, inside_only: bool = False) -> bytes:
    pixels = np.asarray(SOURCE_IMAGE).copy()
    pixels[44:60, 44:60] = 255 - pixels[44:60, 44:60]
    if leak:
        pixels[0:48, 0:32] = 255 - pixels[0:48, 0:32]
    if inside_only:
        pixels = np.asarray(SOURCE_IMAGE).copy()
        pixels[44:60, 44:60] = 0
    if shift:
        pixels = np.roll(pixels, shift, axis=1)
    return png(Image.fromarray(pixels))


def binding(mode: Mode, **overrides: Any) -> PreservationMetricBinding | None:
    if mode == "off":
        return None
    return PreservationMetricBinding(
        parameters=parameters(**overrides),
        calibration_manifest_sha256=MANIFEST if mode == "gate" else None,
    )


def make_request(
    candidate: bytes,
    *,
    mode: Mode,
    metric: PreservationMetricBinding | Literal["by-mode"] | None = "by-mode",
    support: bytes | None = None,
    global_edit: bool = False,
    source: bytes = SOURCE,
    size: int = SIZE,
) -> TechnicalVerificationRequest:
    return TechnicalVerificationRequest(
        source_bytes=source,
        candidate_bytes=candidate,
        expected_source_sha256=hashlib.sha256(source).hexdigest(),
        claimed_candidate_sha256=hashlib.sha256(candidate).hexdigest(),
        claimed_candidate_media_type="image/png",
        expected_width=size,
        expected_height=size,
        max_candidate_bytes=5_000_000,
        max_image_pixels=1_000_000,
        support_mask_png=support_mask() if support is None else support,
        global_edit=global_edit,
        outside_support_mode=mode,
        preservation_metric=binding(mode) if metric == "by-mode" else metric,
        pixel_change_threshold=0,
    )


def check_status(report: TechnicalVerificationReport) -> TechnicalCheckStatus:
    return next(
        item.status
        for item in report.checks
        if item.check_id is TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES
    )


@pytest.mark.parametrize("leak", [False, True], ids=["clean", "leaking"])
def test_report_mode_never_alters_the_outcome(leak: bool) -> None:
    # MS-01: the diagnostic is attached; outcome and every check equal the metric-free run.
    candidate = candidate_png(leak=leak)
    with_metric = verify_raw_candidate(make_request(candidate, mode="report"))
    without = verify_raw_candidate(make_request(candidate, mode="report", metric=None))
    assert with_metric.outcome is without.outcome
    assert with_metric.checks == without.checks
    assert with_metric.pixel_metrics == without.pixel_metrics
    assert without.preservation_report is None
    diagnostic = with_metric.preservation_report
    assert diagnostic is not None
    assert diagnostic.state is PreservationMetricState.DIAGNOSTIC_UNCALIBRATED
    assert diagnostic.affects_outcome is False
    assert check_status(with_metric) is TechnicalCheckStatus.NOT_APPLICABLE


def test_report_binds_the_raw_candidate_and_mask_hashes() -> None:
    candidate = candidate_png(leak=True)
    report = verify_raw_candidate(make_request(candidate, mode="report"))
    diagnostic = report.preservation_report
    assert diagnostic is not None and diagnostic.measurement is not None
    assert diagnostic.candidate_sha256 == hashlib.sha256(candidate).hexdigest()
    assert diagnostic.source_sha256 == hashlib.sha256(SOURCE).hexdigest()
    assert diagnostic.support_mask_sha256 == hashlib.sha256(support_mask()).hexdigest()
    assert diagnostic.measurement.flagged_tiles >= 1


def test_off_mode_computes_nothing_and_refuses_a_metric(monkeypatch: pytest.MonkeyPatch) -> None:
    # MS-05: a disabled route never reaches the metric code.
    import image_correction.technical_verifier as verifier

    def explode(**_: object) -> object:
        raise AssertionError("metric must not run in off mode")

    monkeypatch.setattr(verifier, "build_preservation_report", explode)
    report = verify_raw_candidate(make_request(candidate_png(leak=True), mode="off"))
    assert report.preservation_report is None
    assert check_status(report) is TechnicalCheckStatus.NOT_APPLICABLE
    with pytest.raises(ValidationError, match="off"):
        make_request(candidate_png(), mode="off", metric=binding("report"))


def test_the_mode_is_required_and_has_no_hidden_default() -> None:
    # MS-04
    request = make_request(candidate_png(), mode="gate", metric=None).model_dump()
    request.pop("outside_support_mode")
    with pytest.raises(ValidationError, match="outside_support_mode"):
        TechnicalVerificationRequest.model_validate(request)
    assert TechnicalVerificationRequest.model_fields["outside_support_mode"].is_required()


def test_binding_rules_per_mode() -> None:
    candidate = candidate_png()
    with pytest.raises(ValidationError, match="uncalibrated"):
        make_request(candidate, mode="report", metric=binding("gate"))
    with pytest.raises(ValidationError, match="requires the bound calibration manifest"):
        make_request(candidate, mode="gate", metric=binding("report"))


def test_gate_without_a_metric_is_the_legacy_zero_tolerance_check() -> None:
    clean = verify_raw_candidate(
        make_request(candidate_png(inside_only=True), mode="gate", metric=None)
    )
    assert clean.outcome is TechnicalOutcome.PASSED and clean.preservation_report is None
    leaking = verify_raw_candidate(make_request(candidate_png(leak=True), mode="gate", metric=None))
    assert leaking.outcome is TechnicalOutcome.NOT_COMPLETED


def test_gate_passes_only_inside_the_calibrated_zone() -> None:
    report = verify_raw_candidate(make_request(candidate_png(inside_only=True), mode="gate"))
    assert report.outcome is TechnicalOutcome.PASSED
    assert check_status(report) is TechnicalCheckStatus.PASSED
    diagnostic = report.preservation_report
    assert diagnostic is not None
    assert diagnostic.state is PreservationMetricState.WITHIN_CALIBRATED_BOUNDS
    assert diagnostic.affects_outcome and diagnostic.calibration_manifest_sha256 == MANIFEST


def test_gate_rejects_an_exceeding_candidate() -> None:
    report = verify_raw_candidate(make_request(candidate_png(leak=True), mode="gate"))
    assert report.outcome is TechnicalOutcome.NOT_COMPLETED
    assert check_status(report) is TechnicalCheckStatus.FAILED
    assert report.preservation_report is not None
    assert report.preservation_report.state is PreservationMetricState.EXCEEDS_CALIBRATED_BOUNDS


def test_gate_sends_the_review_zone_to_review_never_to_pass() -> None:
    metric = PreservationMetricBinding(
        parameters=parameters(reject_above_flagged_tile_ratio=0.9),
        calibration_manifest_sha256=MANIFEST,
    )
    report = verify_raw_candidate(
        make_request(candidate_png(leak=True), mode="gate", metric=metric)
    )
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert check_status(report) is TechnicalCheckStatus.UNVERIFIABLE


def test_gate_fails_closed_when_the_metric_cannot_measure() -> None:
    # MS-03: a registration shift beyond the bound is never a pass.
    report = verify_raw_candidate(make_request(candidate_png(shift=20), mode="gate"))
    assert report.outcome is not TechnicalOutcome.PASSED
    assert check_status(report) is TechnicalCheckStatus.UNVERIFIABLE
    diagnostic = report.preservation_report
    assert diagnostic is not None
    assert diagnostic.state is PreservationMetricState.UNVERIFIABLE
    assert diagnostic.reason_code is PreservationReasonCode.REGISTRATION_OUT_OF_BOUNDS


def test_gate_fails_closed_on_an_unexpected_metric_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.preservation_metric as metric_module

    def broken(*_: object, **__: object) -> object:
        raise ArithmeticError("synthetic fault")

    monkeypatch.setattr(metric_module, "measure_exterior_preservation", broken)
    report = verify_raw_candidate(make_request(candidate_png(inside_only=True), mode="gate"))
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert report.preservation_report is not None
    assert report.preservation_report.reason_code is PreservationReasonCode.COMPUTATION_ERROR


def test_missing_or_invalid_support_mask_never_passes_in_gate() -> None:
    missing = verify_raw_candidate(
        TechnicalVerificationRequest.model_validate(
            {**make_request(candidate_png(), mode="gate").model_dump(), "support_mask_png": None}
        )
    )
    assert missing.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert missing.preservation_report is not None
    assert missing.preservation_report.reason_code is PreservationReasonCode.SUPPORT_MASK_MISSING
    wrong_canvas = encode_binary_mask(Image.new("L", (SIZE - 4, SIZE), 255))
    invalid = verify_raw_candidate(make_request(candidate_png(), mode="gate", support=wrong_canvas))
    assert invalid.outcome is TechnicalOutcome.FAILED
    assert invalid.preservation_report is not None
    assert invalid.preservation_report.reason_code is PreservationReasonCode.SUPPORT_MASK_INVALID


def test_global_edit_is_not_applicable_and_never_a_metric_pass() -> None:
    # FF-04 / FP-06
    for mode in ("report", "gate"):
        report = verify_raw_candidate(
            make_request(candidate_png(leak=True), mode=mode, global_edit=True)
        )
        diagnostic = report.preservation_report
        assert diagnostic is not None
        assert diagnostic.state is PreservationMetricState.NOT_APPLICABLE
        assert diagnostic.reason_code is PreservationReasonCode.GLOBAL_EDIT
        assert check_status(report) is TechnicalCheckStatus.NOT_APPLICABLE


def test_full_canvas_local_support_is_unverifiable_and_needs_review_in_gate() -> None:
    # A local edit with nothing measurable outside the mask must never pass (Gemini F3, Opus F2).
    full = encode_binary_mask(Image.new("L", (SIZE, SIZE), 255))
    report = verify_raw_candidate(make_request(candidate_png(), mode="gate", support=full))
    diagnostic = report.preservation_report
    assert diagnostic is not None
    assert diagnostic.state is PreservationMetricState.UNVERIFIABLE
    assert diagnostic.reason_code is PreservationReasonCode.EMPTY_EXTERIOR
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert check_status(report) is TechnicalCheckStatus.UNVERIFIABLE


def test_margin_swallowed_exterior_is_needs_review_in_gate() -> None:
    request = make_request(
        candidate_png(),
        mode="gate",
        metric=binding("gate", exterior_margin_px=60),
    )
    report = verify_raw_candidate(request)
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert check_status(report) is TechnicalCheckStatus.UNVERIFIABLE
    assert report.preservation_report is not None
    assert (
        report.preservation_report.reason_code is PreservationReasonCode.EXTERIOR_REMOVED_BY_MARGIN
    )


def test_thin_measured_exterior_is_needs_review_in_gate() -> None:
    request = make_request(
        candidate_png(),
        mode="gate",
        metric=binding("gate", exterior_margin_px=30),
    )
    report = verify_raw_candidate(request)
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert report.preservation_report is not None
    assert (
        report.preservation_report.reason_code
        is PreservationReasonCode.INSUFFICIENT_MEASURED_EXTERIOR
    )


def test_full_canvas_support_in_report_mode_leaves_the_outcome_unchanged() -> None:
    full = encode_binary_mask(Image.new("L", (SIZE, SIZE), 255))
    with_metric = verify_raw_candidate(make_request(candidate_png(), mode="report", support=full))
    without = verify_raw_candidate(
        make_request(candidate_png(), mode="report", support=full, metric=None)
    )
    assert with_metric.outcome is without.outcome
    assert with_metric.checks == without.checks


def test_global_edit_in_gate_is_not_applicable_and_contributes_no_metric_pass() -> None:
    report = verify_raw_candidate(
        make_request(candidate_png(leak=True), mode="gate", global_edit=True)
    )
    assert check_status(report) is TechnicalCheckStatus.NOT_APPLICABLE
    assert report.preservation_report is not None
    assert report.preservation_report.state is PreservationMetricState.NOT_APPLICABLE


def test_mismatched_candidate_pixel_mode_reports_unverifiable_in_every_metric_mode() -> None:
    grey = png(Image.fromarray(np.asarray(SOURCE_IMAGE)[..., 0]))
    for mode in ("report", "gate"):
        report = verify_raw_candidate(make_request(grey, mode=mode))
        assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
        assert report.preservation_report is not None
        assert report.preservation_report.state is PreservationMetricState.UNVERIFIABLE
        assert report.preservation_report.reason_code is PreservationReasonCode.PIXEL_MODE_MISMATCH


def test_report_serialisation_names_no_pass_and_omits_the_block_when_absent() -> None:
    report = verify_raw_candidate(make_request(candidate_png(leak=True), mode="report"))
    dumped = report.model_dump(mode="json")
    assert dumped["preservation_report"]["state"] == "diagnostic_uncalibrated"
    assert dumped["preservation_report"]["affects_outcome"] is False
    plain = verify_raw_candidate(make_request(candidate_png(leak=True), mode="report", metric=None))
    assert "preservation_report" not in plain.model_dump(mode="json")
    assert TechnicalVerificationReport.model_validate(dumped) == report


def test_report_digest_changes_with_the_candidate_bytes() -> None:
    first = verify_raw_candidate(make_request(candidate_png(leak=True), mode="report"))
    second = verify_raw_candidate(make_request(candidate_png(inside_only=True), mode="report"))
    assert first.preservation_report is not None and second.preservation_report is not None
    assert first.preservation_report.candidate_sha256 != second.preservation_report.candidate_sha256

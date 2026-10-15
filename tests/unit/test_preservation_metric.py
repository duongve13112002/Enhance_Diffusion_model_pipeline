"""Exterior-preservation metric tests on synthetic rasters only (R-060, R3-PRES-REPORT)."""

from __future__ import annotations

import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.preservation_metric import (
    ALIGNED_TILED_RESIDUAL_V1,
    GateDecision,
    PreservationMetricBinding,
    PreservationMetricError,
    PreservationMetricParameters,
    PreservationMetricReport,
    PreservationMetricState,
    PreservationReasonCode,
    build_preservation_report,
    gate_decision,
    measure_exterior_preservation,
    non_measured_report,
    parameters_digest,
)

SIZE = 112
MANIFEST = "a" * 64


def parameters(**overrides: Any) -> PreservationMetricParameters:
    # Test-only starting values; the metric has no source defaults.
    values: dict[str, Any] = {
        "metric_id": ALIGNED_TILED_RESIDUAL_V1,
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


def _field(seed: int, size: int = 160, cells: int = 14) -> Image.Image:
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 255, (cells, cells, 3), dtype=np.uint8)
    return Image.fromarray(small).resize((size, size), Image.Resampling.BICUBIC)


BIG = _field(3)
SOURCE = BIG.crop((16, 16, 16 + SIZE, 16 + SIZE))


def center_support() -> np.ndarray:
    support = np.zeros((SIZE, SIZE), dtype=np.bool_)
    support[40:70, 40:70] = True
    return support


def flags(support: np.ndarray) -> bytes:
    return bytes(int(value) for value in support.reshape(-1))


def measure(candidate: Image.Image, **overrides: Any):
    return measure_exterior_preservation(
        SOURCE, candidate, center_support(), parameters(**overrides)
    )


def edited(box: tuple[int, int, int, int], *, invert: bool = True) -> Image.Image:
    pixels = np.asarray(SOURCE).copy()
    x0, y0, x1, y1 = box
    if invert:
        pixels[y0:y1, x0:x1] = 255 - pixels[y0:y1, x0:x1]
    else:
        pixels[y0:y1, x0:x1] = 0
    return Image.fromarray(pixels)


def digest(image: Image.Image) -> str:
    return hashlib.sha256(image.tobytes()).hexdigest()


def report(
    candidate: Image.Image,
    *,
    mode: str = "report",
    support: np.ndarray | None = None,
    global_edit: bool = False,
    source: Image.Image = SOURCE,
    params: PreservationMetricParameters | None = None,
) -> PreservationMetricReport:
    chosen = center_support() if support is None else support
    binding = PreservationMetricBinding(
        parameters=params or parameters(),
        calibration_manifest_sha256=MANIFEST if mode == "gate" else None,
    )
    return build_preservation_report(
        binding=binding,
        mode=mode,
        source=source,
        candidate=candidate,
        support_flags=flags(chosen),
        support_mask_sha256="b" * 64,
        global_edit=global_edit,
        source_sha256=digest(source),
        candidate_sha256=digest(candidate),
    )


def test_identical_candidate_flags_nothing() -> None:
    result = measure(SOURCE)
    assert result.flagged_tiles == 0 and result.evaluated_tiles > 0
    assert result.flagged_tile_ratio == 0.0


@pytest.mark.parametrize(
    "box", [(18, 17, 130, 129), (15, 15, 127, 127), (14, 19, 126, 131)], ids=str
)
def test_integer_shift_is_registered_not_flagged(box: tuple[int, int, int, int]) -> None:
    result = measure(BIG.crop(box))
    assert result.flagged_tiles == 0
    assert (round(result.shift_dy_px), round(result.shift_dx_px)) != (0, 0)


@pytest.mark.parametrize("offset", [(16.5, 16.5), (16.25, 16.75)], ids=str)
def test_fractional_shift_is_registered_not_flagged(offset: tuple[float, float]) -> None:
    shifted = BIG.transform(
        BIG.size,
        Image.Transform.AFFINE,
        (1, 0, offset[0], 0, 1, offset[1]),
        Image.Resampling.BICUBIC,
    ).crop((0, 0, SIZE, SIZE))
    assert measure(shifted).flagged_tiles == 0


def test_mild_jpeg_recompression_is_tolerated() -> None:
    buffer = io.BytesIO()
    SOURCE.save(buffer, "JPEG", quality=95)
    buffer.seek(0)
    assert measure(Image.open(buffer).convert("RGB")).flagged_tile_ratio <= 0.1


@pytest.mark.parametrize("gain,offset", [(0.95, 6.0), (0.9, 20.0)], ids=str)
def test_global_colour_gain_and_offset_are_fitted_out(gain: float, offset: float) -> None:
    # Chosen to stay inside 0..255: clipping is a non-affine change the fit must not hide.
    pixels = np.clip(np.asarray(SOURCE).astype(float) * gain + offset, 0, 255).astype(np.uint8)
    assert measure(Image.fromarray(pixels)).flagged_tiles == 0


@pytest.mark.parametrize(
    "box",
    [(0, 0, 16, 16), (0, 0, 32, 32), (80, 80, 96, 96), (82, 82, 90, 90)],
    ids=["tile", "four-tiles", "tile-far", "8x8-patch"],
)
def test_exterior_edit_is_flagged_inside_its_own_tiles(box: tuple[int, int, int, int]) -> None:
    # FP-03: a small high-contrast patch must not average away.
    result = measure(edited(box, invert=box != (82, 82, 90, 90)))
    assert result.flagged_tiles >= 1
    x0, y0, x1, y1 = box
    for tile in result.flagged_tile_origins:
        assert x0 - 16 < tile.x < x1 and y0 - 16 < tile.y < y1


def test_edit_inside_the_support_is_not_exterior_change() -> None:
    assert measure(edited((44, 44, 60, 60), invert=False)).flagged_tiles == 0


def test_registration_beyond_the_configured_bound_is_refused() -> None:
    with pytest.raises(PreservationMetricError) as error:
        measure(BIG.crop((28, 16, 140, 128)), max_registration_shift_px=4.0)
    assert error.value.code is PreservationReasonCode.REGISTRATION_OUT_OF_BOUNDS


def test_empty_exterior_is_unverifiable_never_not_applicable() -> None:
    # A local edit whose mask covers the canvas has nothing measurable: it must not look clean.
    full = np.ones((SIZE, SIZE), dtype=np.bool_)
    result = report(SOURCE, support=full)
    assert result.state is PreservationMetricState.UNVERIFIABLE
    assert result.reason_code is PreservationReasonCode.EMPTY_EXTERIOR
    assert result.measurement is None
    gate = report(SOURCE, mode="gate", support=full)
    assert gate.state is PreservationMetricState.UNVERIFIABLE and gate.affects_outcome


def test_margin_that_swallows_the_exterior_is_unverifiable() -> None:
    with pytest.raises(PreservationMetricError) as error:
        measure(SOURCE, exterior_margin_px=60)
    assert error.value.code is PreservationReasonCode.EXTERIOR_REMOVED_BY_MARGIN
    result = report(SOURCE, params=parameters(exterior_margin_px=60))
    assert result.state is PreservationMetricState.UNVERIFIABLE
    assert result.reason_code is PreservationReasonCode.EXTERIOR_REMOVED_BY_MARGIN


def test_empty_support_mask_measures_the_whole_canvas() -> None:
    # FP-05: a local edit with an empty mask is judged on the full canvas, not skipped.
    empty = np.zeros((SIZE, SIZE), dtype=np.bool_)
    changed = report(edited((0, 0, 48, 48)), support=empty)
    assert changed.measurement is not None and changed.measurement.flagged_tiles >= 1
    assert report(SOURCE, support=empty).measurement is not None


def test_global_edit_reports_not_applicable_even_when_unchanged() -> None:
    result = report(SOURCE, global_edit=True)
    assert result.state is PreservationMetricState.NOT_APPLICABLE
    assert result.reason_code is PreservationReasonCode.GLOBAL_EDIT


def test_missing_support_flags_are_unverifiable() -> None:
    binding = PreservationMetricBinding(parameters=parameters())
    result = build_preservation_report(
        binding=binding,
        mode="report",
        source=SOURCE,
        candidate=SOURCE,
        support_flags=None,
        support_mask_sha256=None,
        global_edit=False,
        source_sha256=digest(SOURCE),
        candidate_sha256=digest(SOURCE),
    )
    assert result.state is PreservationMetricState.UNVERIFIABLE
    assert result.reason_code is PreservationReasonCode.SUPPORT_MASK_MISSING


def test_wrong_size_support_flags_are_unverifiable() -> None:
    binding = PreservationMetricBinding(parameters=parameters())
    result = build_preservation_report(
        binding=binding,
        mode="report",
        source=SOURCE,
        candidate=SOURCE,
        support_flags=b"\x00" * 10,
        support_mask_sha256=None,
        global_edit=False,
        source_sha256=digest(SOURCE),
        candidate_sha256=digest(SOURCE),
    )
    assert result.reason_code is PreservationReasonCode.SUPPORT_MASK_INVALID


@pytest.mark.parametrize(
    ("candidate", "code"),
    [
        (SOURCE.resize((SIZE - 1, SIZE)), PreservationReasonCode.CANVAS_MISMATCH),
        (SOURCE.convert("L"), PreservationReasonCode.PIXEL_MODE_MISMATCH),
    ],
    ids=["canvas", "mode"],
)
def test_canvas_and_pixel_mode_mismatch_are_unverifiable(
    candidate: Image.Image, code: PreservationReasonCode
) -> None:
    result = report(candidate)
    assert result.state is PreservationMetricState.UNVERIFIABLE
    assert result.reason_code is code


def test_alpha_images_are_unsupported_not_flattened() -> None:
    rgba = SOURCE.convert("RGBA")
    result = report(rgba, source=rgba)
    assert result.state is PreservationMetricState.UNVERIFIABLE
    assert result.reason_code is PreservationReasonCode.ALPHA_MODE_UNSUPPORTED


def test_flat_exterior_never_yields_a_non_finite_pass() -> None:
    # FP-04: zero-variance tiles must end in finite numbers or an explicit non-pass state.
    flat = Image.new("RGB", (SIZE, SIZE), (200, 200, 200))
    result = report(flat, source=flat, mode="gate")
    if result.measurement is None:
        assert result.state is PreservationMetricState.UNVERIFIABLE
    else:
        values = (result.measurement.mean_tile_delta_e, result.measurement.max_tile_delta_e)
        assert all(np.isfinite(values))


def test_report_mode_is_an_uncalibrated_diagnostic_that_never_affects_outcome() -> None:
    result = report(edited((0, 0, 48, 48)))
    assert result.state is PreservationMetricState.DIAGNOSTIC_UNCALIBRATED
    assert result.mode == "report" and result.affects_outcome is False
    assert result.calibration_manifest_sha256 is None
    assert "pass" not in result.state.value and "within" not in result.state.value


def test_gate_mode_maps_the_decision_band_and_binds_the_manifest() -> None:
    clean = report(SOURCE, mode="gate")
    assert clean.state is PreservationMetricState.WITHIN_CALIBRATED_BOUNDS
    assert clean.affects_outcome and clean.calibration_manifest_sha256 == MANIFEST
    dirty = report(edited((0, 0, 96, 32)), mode="gate")
    assert dirty.state is PreservationMetricState.EXCEEDS_CALIBRATED_BOUNDS
    review = report(
        edited((0, 0, 16, 16)),
        mode="gate",
        params=parameters(pass_max_flagged_tile_ratio=0.0, reject_above_flagged_tile_ratio=0.9),
    )
    assert review.state is PreservationMetricState.NEEDS_REVIEW_CALIBRATED


def test_report_hashes_bind_source_candidate_and_mask() -> None:
    candidate = edited((0, 0, 16, 16))
    result = report(candidate)
    assert result.source_sha256 == digest(SOURCE)
    assert result.candidate_sha256 == digest(candidate)
    assert result.support_mask_sha256 == "b" * 64
    with pytest.raises(ValidationError):
        PreservationMetricReport.model_validate(
            {**result.model_dump(mode="json"), "candidate_sha256": "zz"}
        )


def test_report_state_contract_rejects_contradictions() -> None:
    base = report(SOURCE).model_dump(mode="json")
    for patch in (
        {"state": "within_calibrated_bounds"},
        {"affects_outcome": True},
        {"calibration_manifest_sha256": MANIFEST},
        {"measurement": None},
        {"reason_code": "empty_exterior"},
        {"state": "unverifiable"},
    ):
        with pytest.raises(ValidationError):
            PreservationMetricReport.model_validate({**base, **patch})
    gate = report(SOURCE, mode="gate").model_dump(mode="json")
    for patch in (
        {"affects_outcome": False},
        {"calibration_manifest_sha256": None},
        {"state": "diagnostic_uncalibrated"},
    ):
        with pytest.raises(ValidationError):
            PreservationMetricReport.model_validate({**gate, **patch})


def test_non_measured_report_accepts_only_non_measured_states() -> None:
    binding = PreservationMetricBinding(parameters=parameters())
    with pytest.raises(ValueError, match="non-measured"):
        non_measured_report(
            binding=binding,
            mode="report",
            state=PreservationMetricState.DIAGNOSTIC_UNCALIBRATED,
            reason=PreservationReasonCode.GLOBAL_EDIT,
            source_sha256="a" * 64,
            candidate_sha256="b" * 64,
        )


def test_unknown_metric_id_is_refused_as_unsupported() -> None:
    with pytest.raises(ValidationError, match="unsupported"):
        parameters(metric_id="dists_v1")


@pytest.mark.parametrize(
    "overrides",
    [
        {"pass_max_flagged_tile_ratio": 0.5, "reject_above_flagged_tile_ratio": 0.1},
        {"tile_px": 4},
        {"tile_delta_e_threshold": float("nan")},
        {"max_registration_shift_px": float("inf")},
        {"tile_structure_threshold": 0.0},
        {"unknown_field": 1},
    ],
    ids=str,
)
def test_parameters_refuse_invalid_values(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        parameters(**overrides)


OVERRIDES: dict[str, Any] = {
    "tile_px": 32,
    "exterior_margin_px": 2,
    "max_registration_shift_px": 6.0,
    "registration_min_overlap_fraction": 0.6,
    "registration_trim_fraction": 0.2,
    "local_shift_radius_px": 2,
    "colour_fit_trim_fraction": 0.2,
    "colour_fit_max_samples": 50_000,
    "max_colour_gain_deviation": 0.2,
    "max_colour_offset": 30.0,
    "min_exterior_tiles": 3,
    "min_tile_exterior_fraction": 0.6,
    "min_measured_exterior_fraction": 0.7,
    "tile_delta_e_threshold": 3.0,
    "tile_structure_threshold": 3.0,
    "pass_max_flagged_tile_ratio": 0.05,
    "reject_above_flagged_tile_ratio": 0.2,
}


@pytest.mark.parametrize("field", sorted(OVERRIDES))
def test_every_tuning_value_is_pinned_by_the_parameters_digest(field: str) -> None:
    assert parameters_digest(parameters(**{field: OVERRIDES[field]})) != parameters_digest(
        parameters()
    )


def test_tile_size_override_changes_the_evaluated_tile_count() -> None:
    assert measure(SOURCE, tile_px=32).evaluated_tiles < measure(SOURCE).evaluated_tiles


def test_margin_override_shrinks_the_measured_exterior() -> None:
    assert measure(SOURCE, exterior_margin_px=12).exterior_pixels < measure(SOURCE).exterior_pixels


def test_threshold_override_changes_what_is_flagged() -> None:
    pixels = np.asarray(SOURCE).copy()
    pixels[0:16, 0:16] = np.clip(pixels[0:16, 0:16].astype(int) + 12, 0, 255)
    candidate = Image.fromarray(pixels.astype(np.uint8))
    assert measure(candidate).flagged_tiles >= 1
    loose = measure(candidate, tile_delta_e_threshold=100.0, tile_structure_threshold=100.0)
    assert loose.flagged_tiles == 0


def test_min_exterior_tiles_override_refuses_a_thin_exterior() -> None:
    with pytest.raises(PreservationMetricError) as error:
        measure(SOURCE, min_exterior_tiles=500)
    assert error.value.code is PreservationReasonCode.INSUFFICIENT_EXTERIOR_TILES


def test_gate_decision_boundaries_are_inclusive_pass_then_review_then_reject() -> None:
    result = measure(edited((0, 0, 16, 16)))
    ratio = result.flagged_tile_ratio
    assert ratio > 0.0
    at_ratio = parameters(pass_max_flagged_tile_ratio=ratio, reject_above_flagged_tile_ratio=ratio)
    assert gate_decision(result, at_ratio) is GateDecision.PASS
    below = parameters(pass_max_flagged_tile_ratio=ratio / 2, reject_above_flagged_tile_ratio=ratio)
    assert gate_decision(result, below) is GateDecision.REVIEW
    reject = parameters(
        pass_max_flagged_tile_ratio=ratio / 4, reject_above_flagged_tile_ratio=ratio / 2
    )
    assert gate_decision(result, reject) is GateDecision.REJECT


def test_concurrent_measurements_match_the_serial_result() -> None:
    candidate = edited((0, 0, 32, 32))
    serial = measure(candidate).model_dump()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: measure(candidate).model_dump(), range(8)))
    assert all(item == serial for item in results)


def test_measurement_does_not_mutate_its_inputs() -> None:
    before = SOURCE.tobytes()
    candidate = edited((0, 0, 16, 16))
    support = center_support()
    snapshot = (candidate.tobytes(), support.copy())
    measure_exterior_preservation(SOURCE, candidate, support, parameters())
    assert SOURCE.tobytes() == before
    assert candidate.tobytes() == snapshot[0] and (support == snapshot[1]).all()


@settings(deadline=None)
@given(dy=st.integers(-3, 3), dx=st.integers(-3, 3))
def test_property_integer_translation_is_tolerated(dy: int, dx: int) -> None:
    shifted = BIG.crop((16 + dx, 16 + dy, 16 + dx + SIZE, 16 + dy + SIZE))
    assert measure(shifted).flagged_tiles == 0


@settings(deadline=None)
@given(
    column=st.integers(0, SIZE // 16 - 1),
    row=st.integers(0, SIZE // 16 - 1),
)
def test_property_any_inverted_exterior_tile_is_flagged(column: int, row: int) -> None:
    x0, y0 = column * 16, row * 16
    if x0 < 70 and x0 + 16 > 40 and y0 < 70 and y0 + 16 > 40:
        return
    result = measure(edited((x0, y0, x0 + 16, y0 + 16)))
    assert result.flagged_tiles >= 1


def ring_support() -> np.ndarray:
    support = np.zeros((SIZE, SIZE), dtype=np.bool_)
    support[44:84, 44:84] = True
    return support


def test_leak_ring_beside_an_off_grid_mask_is_flagged() -> None:
    # Tiles straddling the mask boundary are scored on their exterior pixels.
    candidate = edited((38, 38, 90, 90))
    result = measure_exterior_preservation(SOURCE, candidate, ring_support(), parameters())
    assert result.flagged_tiles >= 1
    assert gate_decision(result, parameters()) is GateDecision.REJECT


@pytest.mark.parametrize("shift", [(1, 0), (2, 0), (0, 2), (2, 2), (-2, 1)], ids=str)
def test_damaged_border_strip_after_a_shift_is_flagged(shift: tuple[int, int]) -> None:
    dx, dy = shift
    pixels = np.asarray(BIG.crop((16 + dx, 16 + dy, 16 + dx + SIZE, 16 + dy + SIZE))).copy()
    pixels[:, :8] = 255 - pixels[:, :8]
    pixels[:8, :] = 255 - pixels[:8, :]
    pixels[:, -8:] = 255 - pixels[:, -8:]
    pixels[-8:, :] = 255 - pixels[-8:, :]
    result = measure(Image.fromarray(pixels))
    assert result.flagged_tiles >= 1
    assert gate_decision(result, parameters()) is not GateDecision.PASS


def test_shifted_clean_candidate_still_passes_with_partial_tiles_scored() -> None:
    result = measure(BIG.crop((18, 18, 18 + SIZE, 18 + SIZE)))
    assert result.flagged_tiles == 0
    assert gate_decision(result, parameters()) is GateDecision.PASS


@pytest.mark.parametrize("shift", [(1, 1), (2, 2), (-3, 2), (5, 0)], ids=str)
def test_border_tiles_stay_scored_after_a_global_shift(shift: tuple[int, int]) -> None:
    # Pixels the shifted canvas cannot supply are unusable, but the rest of a border tile
    # keeps its local search and its score; otherwise a clean shift would shed tiles.
    dx, dy = shift
    candidate = BIG.crop((16 + dx, 16 + dy, 16 + dx + SIZE, 16 + dy + SIZE))
    baseline = measure(SOURCE)
    shifted = measure(candidate)
    assert shifted.evaluated_tiles == baseline.evaluated_tiles
    assert shifted.measured_exterior_fraction >= 0.85 * baseline.measured_exterior_fraction


def test_measured_exterior_fraction_is_reported_and_bounded() -> None:
    result = measure(SOURCE)
    assert 0.5 <= result.measured_exterior_fraction < 1.0


def test_insufficient_measured_exterior_is_unverifiable() -> None:
    # Margin 30 leaves only a thin ring of the canvas measurable: below the floor.
    with pytest.raises(PreservationMetricError) as error:
        measure(SOURCE, exterior_margin_px=30)
    assert error.value.code is PreservationReasonCode.INSUFFICIENT_MEASURED_EXTERIOR
    result = report(SOURCE, params=parameters(exterior_margin_px=30))
    assert result.state is PreservationMetricState.UNVERIFIABLE
    assert result.reason_code is PreservationReasonCode.INSUFFICIENT_MEASURED_EXTERIOR
    relaxed = measure(SOURCE, exterior_margin_px=30, min_measured_exterior_fraction=0.2)
    assert relaxed.measured_exterior_fraction < 0.5


def test_measured_floor_override_can_refuse_any_halo() -> None:
    with pytest.raises(PreservationMetricError) as error:
        measure(SOURCE, min_measured_exterior_fraction=1.0)
    assert error.value.code is PreservationReasonCode.INSUFFICIENT_MEASURED_EXTERIOR


def test_tile_fraction_override_drops_clean_straddling_tiles_from_the_evidence() -> None:
    strict = parameters(min_tile_exterior_fraction=1.0, min_measured_exterior_fraction=0.1)
    lenient = measure_exterior_preservation(SOURCE, SOURCE, ring_support(), parameters())
    narrow = measure_exterior_preservation(SOURCE, SOURCE, ring_support(), strict)
    assert narrow.evaluated_tiles < lenient.evaluated_tiles
    assert narrow.excluded_tiles > lenient.excluded_tiles


def test_tile_fraction_override_never_hides_a_damaged_straddling_tile() -> None:
    # Sub-fraction tiles are still scored for flags: a stricter fraction removes clean
    # evidence, never damage.
    candidate = edited((38, 38, 90, 90))
    strict = parameters(min_tile_exterior_fraction=1.0, min_measured_exterior_fraction=0.1)
    result = measure_exterior_preservation(SOURCE, candidate, ring_support(), strict)
    assert result.flagged_tiles >= 1
    assert gate_decision(result, strict) is GateDecision.REJECT


def example_parameters(**overrides: Any) -> PreservationMetricParameters:
    # Mirrors docs/examples/preservation-metric.example.yaml, so the sub-fraction case runs
    # at the shipped tile size, margin, tile fraction and coverage floor.
    values: dict[str, Any] = {
        "tile_px": 32,
        "exterior_margin_px": 4,
        "registration_trim_fraction": 0.1,
        "local_shift_radius_px": 2,
        "colour_fit_max_samples": 262_144,
        "max_colour_gain_deviation": 0.2,
        "max_colour_offset": 20.0,
        "min_exterior_tiles": 16,
        "min_tile_exterior_fraction": 0.5,
        "min_measured_exterior_fraction": 0.8,
        "tile_delta_e_threshold": 2.3,
        "tile_structure_threshold": 6.0,
        "pass_max_flagged_tile_ratio": 0.02,
        "reject_above_flagged_tile_ratio": 0.1,
    }
    values.update(overrides)
    return parameters(**values)


EXAMPLE_FIELD = _field(5, size=288, cells=22)
EXAMPLE_SOURCE = EXAMPLE_FIELD.crop((16, 16, 272, 272))


def example_support() -> np.ndarray:
    # Off-grid: the straddling tiles keep 11-12 of 32 rows or columns once margin and halo
    # are removed, below the 0.5 tile fraction.
    support = np.zeros((256, 256), dtype=np.bool_)
    support[81:176, 81:176] = True
    return support


@pytest.mark.parametrize(
    "band",
    [
        (slice(65, 81), slice(96, 160)),
        (slice(176, 192), slice(96, 160)),
        (slice(96, 160), slice(65, 81)),
        (slice(96, 160), slice(176, 192)),
    ],
    ids=["top", "bottom", "left", "right"],
)
def test_one_sided_band_in_sub_fraction_tiles_is_never_a_pass(
    band: tuple[slice, slice],
) -> None:
    params = example_parameters()
    clean = measure_exterior_preservation(EXAMPLE_SOURCE, EXAMPLE_SOURCE, example_support(), params)
    assert clean.excluded_tiles > 0
    pixels = np.asarray(EXAMPLE_SOURCE).copy()
    pixels[band] = 255 - pixels[band]
    result = measure_exterior_preservation(
        EXAMPLE_SOURCE, Image.fromarray(pixels), example_support(), params
    )
    assert result.flagged_tiles >= 1
    assert result.evaluated_tiles == clean.evaluated_tiles + result.flagged_tiles
    assert gate_decision(result, params) is not GateDecision.PASS


@pytest.mark.parametrize("shift", [(0, 0), (1, 2), (-2, 1)], ids=str)
def test_clean_candidate_passes_with_sub_fraction_tiles_scored(shift: tuple[int, int]) -> None:
    dx, dy = shift
    candidate = EXAMPLE_FIELD.crop((16 + dx, 16 + dy, 272 + dx, 272 + dy))
    params = example_parameters()
    result = measure_exterior_preservation(EXAMPLE_SOURCE, candidate, example_support(), params)
    assert result.flagged_tiles == 0
    assert gate_decision(result, params) is GateDecision.PASS


EDGE_SOURCE = BIG.crop((16, 16, 116, 116))


def edge_support() -> np.ndarray:
    support = np.zeros((100, 100), dtype=np.bool_)
    support[40:60, 40:60] = True
    return support


def test_partial_edge_tiles_of_a_non_multiple_canvas_count_as_evidence() -> None:
    # 100 px is not a multiple of the 16 px tile: the 4 px edge tiles are judged on their own
    # area, so a clean edge tile is evidence, not an exclusion.
    # Of the 7 x 7 tiles only the one at (48, 48) is excluded: the support and its halo leave
    # 87 of its 256 pixels, below the 0.5 fraction. All 13 narrow edge tiles count.
    result = measure_exterior_preservation(EDGE_SOURCE, EDGE_SOURCE, edge_support(), parameters())
    assert result.evaluated_tiles == 48
    assert result.excluded_tiles == 1
    # The clean sub-fraction tile is scored for flags but its 87 pixels are not coverage.
    assert result.exterior_pixels == 100 * 100 - 22 * 22 - 87


@pytest.mark.parametrize("strip", [4, 7])
@pytest.mark.parametrize("shift", [(0, 0), (2, 0)], ids=str)
def test_damaged_edge_strip_of_a_non_multiple_canvas_is_rejected(
    strip: int, shift: tuple[int, int]
) -> None:
    dx, dy = shift
    pixels = np.asarray(BIG.crop((16 + dx, 16 + dy, 116 + dx, 116 + dy))).copy()
    pixels[:, -strip:] = 255 - pixels[:, -strip:]
    pixels[-strip:, :] = 255 - pixels[-strip:, :]
    result = measure_exterior_preservation(
        EDGE_SOURCE, Image.fromarray(pixels), edge_support(), parameters()
    )
    assert gate_decision(result, parameters()) is GateDecision.REJECT


def test_only_a_declared_global_edit_may_be_not_applicable() -> None:
    base = report(SOURCE, global_edit=True).model_dump(mode="json")
    assert base["state"] == "not_applicable"
    for code in ("empty_exterior", "exterior_removed_by_margin", "insufficient_measured_exterior"):
        with pytest.raises(ValidationError):
            PreservationMetricReport.model_validate({**base, "reason_code": code})
    gate = report(SOURCE, mode="gate", global_edit=True)
    assert gate.state is PreservationMetricState.NOT_APPLICABLE
    assert gate.reason_code is PreservationReasonCode.GLOBAL_EDIT


@settings(deadline=None)
@given(margin=st.integers(0, 70), floor=st.sampled_from([0.1, 0.4, 0.8]))
def test_property_unmeasured_exterior_is_never_a_measurement_within_bounds(
    margin: int, floor: float
) -> None:
    # Fail-closed coverage: any measurement returned covers at least the configured fraction
    # of the pixels outside the support mask; everything else raises a typed refusal.
    params = parameters(exterior_margin_px=margin, min_measured_exterior_fraction=floor)
    try:
        result = measure_exterior_preservation(SOURCE, SOURCE, center_support(), params)
    except PreservationMetricError as error:
        assert error.code in {
            PreservationReasonCode.EXTERIOR_REMOVED_BY_MARGIN,
            PreservationReasonCode.INSUFFICIENT_MEASURED_EXTERIOR,
            PreservationReasonCode.INSUFFICIENT_EXTERIOR_TILES,
        }
        return
    assert result.measured_exterior_fraction >= floor

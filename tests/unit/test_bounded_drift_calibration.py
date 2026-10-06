"""Tests of the bounded-drift calibration tool (R3-P, decision 153 design item 6).

Tiny synthetic canvases only; the WP8 calibration itself is recorded in N057.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
from PIL import Image

import image_correction.bounded_drift_calibration as calibration
from image_correction.bounded_drift import (
    BoundedDriftCommonSettings,
    BoundedDriftSeamGeometry,
    BoundedDriftSettings,
)
from image_correction.bounded_drift_calibration import (
    THRESHOLD_FIELDS,
    CalibrationError,
    CalibrationSource,
    HeldOutLabel,
    SampleResult,
    agreement_summary,
    apply_gamma,
    coons_fill,
    defect_magnitude,
    derive_thresholds,
    dilate,
    discover_candidates,
    edit_inside,
    evaluate_held_out,
    load_calibration_sources,
    load_inputs,
    measure_noise_floor,
    rotate_hue,
    run_synthetic_calibration,
    scramble_blocks,
    select_box,
    separation_summary,
    tint,
    translate,
)
from image_correction.bounded_drift_metrics import delta_e00_rgb
from image_correction.masking import encode_binary_mask
from tests.bounded_drift_fixtures import (
    bounded_drift_payload,
    bounded_drift_settings,
    box_mask,
    scene,
)

ROOT = Path(__file__).resolve().parents[2]
# A gamma of +-10% moves mid-tones by up to 11 levels, so the tiny-canvas geometry uses
# the same 16-level per-pixel tolerance as the N057 calibration.
COMMON = BoundedDriftCommonSettings.model_validate(
    bounded_drift_payload(common={"per_pixel_tolerance": 16})["common"]
)
SUPPORT_BOX = (80, 44, 112, 76)
# The fixture's seam geometry (test-only values for the tiny canvases).
SEAM_GEOMETRY = BoundedDriftSeamGeometry.model_validate(
    {
        key: value
        for key, value in bounded_drift_payload()["seam"].items()
        if key in BoundedDriftSeamGeometry.model_fields
    }
)


def _png(rgb: npt.NDArray[np.uint8]) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buffer, format="PNG")
    return buffer.getvalue()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _luma(rgb: npt.NDArray[np.uint8]) -> npt.NDArray[np.float64]:
    result: npt.NDArray[np.float64] = rgb.astype(np.float64) @ np.array([0.299, 0.587, 0.114])
    return result


def test_translate_moves_content_and_replicates_the_edge() -> None:
    image = scene(seed=3)
    moved = translate(image, 2, -1)
    assert np.array_equal(moved[0:-2, 2:], image[1:-1, 0:-2])
    # The uncovered left columns repeat the source's first column.
    assert np.array_equal(moved[0:-2, 0], image[1:-1, 0])
    assert np.array_equal(translate(image, 0, 0), image)


def test_gamma_is_monotone_and_one_is_the_identity() -> None:
    ramp = np.arange(256, dtype=np.uint8).reshape(16, 16, 1).repeat(3, axis=2)
    assert np.array_equal(apply_gamma(ramp, 1.0), ramp)
    for gamma in (0.9, 1.1):
        values = apply_gamma(ramp, gamma).reshape(-1, 3)[:, 0].astype(int)
        assert np.all(np.diff(values) >= 0)
        assert values[0] == 0 and values[-1] == 255


def test_hue_rotation_keeps_luma_and_zero_degrees_is_the_identity() -> None:
    image = scene(seed=4)
    assert np.abs(rotate_hue(image, 0.0).astype(int) - image.astype(int)).max() <= 1
    rotated = rotate_hue(image, 20.0)
    assert not np.array_equal(rotated, image)
    # Clipping at the gamut boundary moves luma a little; most pixels keep it.
    error = np.abs(_luma(rotated) - _luma(image))
    assert float(np.median(error)) <= 1.0


def test_tint_keeps_luma_and_visibly_moves_neutral_colours() -> None:
    image = scene(seed=4)
    assert np.abs(tint(image, 0.0, 0.0).astype(int) - image.astype(int)).max() <= 1
    tinted = tint(image, 0.0, calibration.PROTECTED_TINT_Q)
    assert float(np.median(np.abs(_luma(tinted) - _luma(image)))) <= 1.0
    # A hue rotation cannot move a neutral; the Q offset moves it past CIEDE2000 5.
    greys = np.array([[[v, v, v] for v in (40, 90, 128, 180, 230)]], dtype=np.uint8)
    assert float(delta_e00_rgb(greys[0], rotate_hue(greys, 10.0)[0]).max()) <= 0.5
    shifted = delta_e00_rgb(greys[0], tint(greys, 0.0, calibration.PROTECTED_TINT_Q)[0])
    assert float(shifted.min()) >= 5.0
    cast = delta_e00_rgb(greys[0], tint(greys, 0.0, calibration.SEAM_TINT_Q)[0])
    assert float(cast.min()) >= calibration.VISIBLE_DELTA_E


def test_coons_fill_keeps_the_border_and_erases_the_inside() -> None:
    image = scene(seed=5)
    filled = coons_fill(image, 10, 12, 20)
    box = (slice(12, 32), slice(10, 30))
    assert np.array_equal(filled[12, 10:30], image[12, 10:30])
    assert np.array_equal(filled[12:32, 29], image[12:32, 29])
    assert not np.array_equal(filled[box], image[box])
    outside = np.ones(image.shape[:2], dtype=np.bool_)
    outside[box] = False
    assert np.array_equal(filled[outside], image[outside])
    flat = np.full((40, 40, 3), 90, dtype=np.uint8)
    assert np.array_equal(coons_fill(flat, 5, 5, 20), flat)


def test_scramble_permutes_blocks_and_keeps_their_content() -> None:
    image = scene(seed=6)
    scrambled = scramble_blocks(image, 16, 16, 32, np.random.default_rng(1))
    assert not np.array_equal(scrambled, image)

    def blocks(array: npt.NDArray[np.uint8]) -> list[bytes]:
        patch = array[16:48, 16:48]
        return sorted(
            patch[y : y + 8, x : x + 8].tobytes() for y in range(0, 32, 8) for x in range(0, 32, 8)
        )

    assert blocks(scrambled) == blocks(image)
    with pytest.raises(CalibrationError, match="two blocks"):
        scramble_blocks(image, 0, 0, 12, np.random.default_rng(1))


def test_edit_changes_only_the_support_unless_a_halo_is_asked() -> None:
    image = scene(seed=7)
    support = box_mask(192, 128, SUPPORT_BOX)
    edited = edit_inside(image, support)
    assert np.array_equal(edited[~support], image[~support])
    assert not np.array_equal(edited[support], image[support])
    haloed = edit_inside(image, support, calibration.NATIVE_HALO_PX)
    near = dilate(support, calibration.NATIVE_HALO_PX)
    assert np.array_equal(haloed[~near], image[~near])
    assert not np.array_equal(haloed[near & ~support], image[near & ~support])
    assert np.array_equal(haloed[support], edited[support])


def test_dilation_matches_a_brute_force_reference() -> None:
    rng = np.random.default_rng(8)
    mask = rng.random((23, 31)) > 0.93
    for radius in (0, 1, 3):
        expected = np.zeros_like(mask)
        for y, x in zip(*np.nonzero(mask), strict=True):
            expected[max(0, y - radius) : y + radius + 1, max(0, x - radius) : x + radius + 1] = (
                True
            )
        assert np.array_equal(dilate(mask, radius), expected)


def test_box_selection_follows_energy_and_avoids_forbidden_pixels() -> None:
    image = np.full((128, 192, 3), 120, dtype=np.uint8)
    checker = (np.indices((20, 20)).sum(axis=0) % 2 * 200).astype(np.uint8)
    image[60:80, 120:140] = checker[..., None]
    nothing = np.zeros((128, 192), dtype=np.bool_)
    x, y = select_box(image, nothing, 16, "max") or (-1, -1)
    assert 120 - 16 < x < 140 and 60 - 16 < y < 80
    forbidden = box_mask(192, 128, (100, 40, 192, 100))
    chosen = select_box(image, forbidden, 16, "max")
    assert chosen is not None
    assert not forbidden[chosen[1] : chosen[1] + 16, chosen[0] : chosen[0] + 16].any()
    assert select_box(image, nothing, 16, "min") == (16, 16)
    assert select_box(image, nothing, 16, "median") is not None
    # Contrast finds a distinct object even where a texture has more gradient energy.
    image[20:36, 30:46] = 250
    x, y = select_box(image, nothing, 16, "contrast") or (-1, -1)
    assert 30 - 16 < x < 46 and 20 - 16 < y < 36
    assert select_box(image, nothing, 16, "max") != (x, y)
    assert select_box(image, np.ones((128, 192), dtype=np.bool_), 16, "max") is None
    assert select_box(image, nothing, 100, "max") is None


# Neutral values: no drift on every metric, so a test sets only the values it reads.
METRIC_DEFAULTS = {
    spec.metric: (1.0 if spec.direction == "min" else 0.0) for spec in THRESHOLD_FIELDS
}


def _result(
    scope: str,
    expected: str,
    *,
    decisive: bool = True,
    verdict: str = "passed",
    generator: str | None = None,
    **metrics: float,
) -> SampleResult:
    values: dict[str, float | None] = dict(METRIC_DEFAULTS)
    values.update(metrics)
    return SampleResult(
        scope=scope,  # type: ignore[arg-type]
        expected=expected,  # type: ignore[arg-type]
        generator=generator or f"{scope}-{expected}",
        source_name="s",
        decisive=decisive,
        metrics=values,
        violations=(),
        unavailable=(),
        verdict=verdict,
    )


def _all_scopes(*extra: SampleResult) -> list[SampleResult]:
    return [
        _result("local", "good"),
        _result("global", "good"),
        _result("seam", "good"),
        *extra,
    ]


def _derived(results: list[SampleResult]) -> tuple[BoundedDriftSettings, dict[str, Any]]:
    settings, derivation = derive_thresholds(results, COMMON, SEAM_GEOMETRY)
    return settings, {f"{item['section']}.{item['field']}": item for item in derivation}


def test_thresholds_sit_at_the_midpoint_between_good_and_nearest_bad() -> None:
    settings, records = _derived(
        _all_scopes(
            _result("local", "good", leak_ratio=0.02, edge_ssim=0.9, component_pixels=20),
            _result("local", "bad", leak_ratio=0.05, edge_ssim=0.8, component_pixels=25),
            _result("local", "bad", leak_ratio=0.2, edge_ssim=0.5, component_pixels=900),
            # Probes never pull a threshold, whether good or bad.
            _result("local", "bad", decisive=False, leak_ratio=0.021, component_pixels=21),
            _result("local", "good", decisive=False, leak_ratio=0.9, component_pixels=5000),
        )
    )
    assert settings.local.max_leak_ratio == pytest.approx(0.035)
    assert settings.local.min_edge_ssim == pytest.approx(0.85)
    # 25 px lies inside the good-side bound (20 * 1.5 + 16 = 46): the midpoint goes
    # to the nearest bad beyond it, and 25 px must be caught by another metric.
    assert settings.local.max_component_pixels == 460
    assert records["local.max_component_pixels"]["bad_within_margin"] == 1
    assert records["local.max_component_pixels"]["good_side_bound"] == 46
    record = records["local.max_leak_ratio"]
    assert (record["worst_good"], record["nearest_bad"], record["basis"]) == (
        0.02,
        0.05,
        "midpoint",
    )
    assert record["separating_bad"] == 2


def test_a_metric_that_separates_no_bad_sample_keeps_headroom() -> None:
    settings, records = _derived(
        _all_scopes(
            _result("local", "good", leak_ratio=0.02, edge_dice=0.9),
            _result("local", "bad", leak_ratio=0.01, edge_dice=0.97),
        )
    )
    assert settings.local.max_leak_ratio == pytest.approx(0.031)
    assert settings.local.min_edge_dice == pytest.approx(0.85)
    assert records["local.max_leak_ratio"]["basis"] == "headroom"
    assert records["local.min_edge_dice"]["nearest_bad"] is None


def test_out_of_range_values_are_clipped_to_the_safety_range() -> None:
    settings, records = _derived(
        _all_scopes(_result("local", "good", delta_e_p95=30.0, edge_ssim=0.05))
    )
    assert settings.local.max_delta_e_p95 == 25.0
    assert records["local.max_delta_e_p95"]["basis"] == "headroom_clipped_high"
    assert settings.local.min_edge_ssim == pytest.approx(0.1)
    assert records["local.min_edge_ssim"]["basis"] == "headroom_clipped_low"


def test_protected_and_seam_limits_come_from_their_own_samples() -> None:
    settings, _ = _derived(
        _all_scopes(
            _result("local", "good", protected_delta_e_mean=0.4),
            _result("protected", "bad", protected_delta_e_mean=2.4),
            _result("seam", "good", seam_excess_p95=3.0, seam_tone_step=1.0),
            _result("seam", "bad", seam_excess_p95=9.0, seam_tone_step=5.0),
            # A local bad sample never sets a protected limit.
            _result("local", "bad", protected_delta_e_mean=0.6),
        )
    )
    assert settings.protected.max_delta_e_mean == pytest.approx(1.4)
    assert settings.seam.max_seam_excess_p95 == pytest.approx(6.0)
    # The bad lies beyond the good-side bound: the midpoint of 1.0 and 5.0.
    assert settings.seam.max_tone_step_delta_e == pytest.approx(3.0)
    # The seam geometry is the input, never derived.
    assert settings.seam.model_dump(include=set(BoundedDriftSeamGeometry.model_fields)) == (
        SEAM_GEOMETRY.model_dump()
    )


def test_a_field_without_good_samples_is_refused() -> None:
    with pytest.raises(CalibrationError, match=r"global_edit\.min_edge_ssim"):
        derive_thresholds(
            [_result("local", "good"), _result("seam", "good")], COMMON, SEAM_GEOMETRY
        )


def test_a_bad_just_past_the_bound_keeps_the_bound() -> None:
    settings, records = _derived(
        _all_scopes(
            _result("local", "good", leak_ratio=0.02, edge_dice=0.98),
            _result("local", "bad", leak_ratio=0.0311, edge_dice=0.9699),
            _result("local", "bad", leak_ratio=0.025, edge_dice=0.975),
        )
    )
    assert settings.local.max_leak_ratio == pytest.approx(0.031)
    assert records["local.max_leak_ratio"]["basis"] == "bound"
    assert records["local.max_leak_ratio"]["bad_within_margin"] == 1
    assert settings.local.min_edge_dice == pytest.approx(0.97)
    assert records["local.min_edge_dice"]["basis"] == "bound"


def test_rounding_keeps_the_threshold_between_the_distributions() -> None:
    # The bound 1.23456 * 1.5 + 0.1 = 1.95184 would round up to 1.952, past the bad.
    settings, _ = _derived(
        _all_scopes(
            _result("local", "good", delta_e_mean=1.23456),
            _result("local", "bad", delta_e_mean=1.95185),
        )
    )
    assert 1.95184 <= settings.local.max_delta_e_mean < 1.95185


def test_separation_reports_failed_good_and_missed_bad_samples() -> None:
    def outcome(result: SampleResult, violations: tuple[str, ...], verdict: str) -> SampleResult:
        return SampleResult(
            scope=result.scope,
            expected=result.expected,
            generator=result.generator,
            source_name=result.source_name,
            decisive=result.decisive,
            metrics=result.metrics,
            violations=violations,
            unavailable=(),
            verdict=verdict,
        )

    clean = separation_summary(
        [
            _result("local", "good"),
            outcome(_result("local", "bad"), ("outside_leak_ratio",), "failed"),
        ]
    )
    assert clean["overlap"] is False
    assert clean["counts"]["local"] == {"good": 1, "good_passed": 1, "bad": 1, "bad_detected": 1}
    # Every required defect lacks a decisive sample here: not separated.
    assert clean["separated"] is False
    assert {"scope": "local", "generator": "object_deletion"} in clean["coverage_gaps"]
    detections = {
        "local": "outside_leak_ratio",
        "global": "edge_dice",
        "protected": "protected_delta_e_mean",
        "seam": "seam_excess_p95",
    }
    covered = [
        outcome(_result(scope, "bad", generator=generator), (detections[scope],), "failed")
        for scope, generators in calibration.REQUIRED_DEFECTS.items()
        for generator in generators
    ]
    complete = separation_summary([_result("local", "good"), *covered])
    assert complete["coverage_gaps"] == [] and complete["separated"] is True
    # An invisible (non-decisive) defect does not cover its generator.
    partial = separation_summary(
        [
            outcome(_result("local", "bad", decisive=False, generator=item.generator), (), "passed")
            if item.generator == "patch_scramble"
            else item
            for item in covered
        ]
    )
    assert partial["coverage_gaps"] == [{"scope": "local", "generator": "patch_scramble"}]
    summary = separation_summary(
        [
            outcome(_result("local", "good"), ("edge_ssim",), "failed"),
            # A protected violation does not detect a local defect.
            outcome(_result("local", "bad"), ("protected_leak_ratio",), "failed"),
            outcome(_result("seam", "bad"), ("seam_excess_p95",), "failed"),
            outcome(_result("local", "bad", decisive=False), (), "passed"),
            # A failing good probe (the dusk relight) is reported, not an overlap.
            outcome(_result("global", "good", decisive=False), ("edge_dice",), "failed"),
        ]
    )
    assert summary["overlap"] is True and summary["separated"] is False
    assert [item["scope"] for item in summary["good_failed"]] == ["local"]
    assert [item["violations"] for item in summary["bad_missed"]] == [["protected_leak_ratio"]]
    assert [(item["expected"], item["detected"], item["passed"]) for item in summary["probes"]] == [
        ("bad", False, True),
        ("good", True, False),
    ]


def _tiny_sources() -> list[CalibrationSource]:
    support = box_mask(192, 128, SUPPORT_BOX)
    return [
        CalibrationSource(name="first", rgb=scene(seed=11), supports=(support,)),
        CalibrationSource(name="second", rgb=scene(seed=12), supports=()),
    ]


def test_synthetic_calibration_runs_both_passes_on_every_scope() -> None:
    sources = _tiny_sources()
    result = run_synthetic_calibration(sources, COMMON, SEAM_GEOMETRY)
    payload = result.as_json(sources)
    assert {item["scope"] for item in payload["samples"]} == {
        "local",
        "global",
        "protected",
        "seam",
    }
    assert len(result.first_pass) == len(result.second_pass)
    assert [(item.scope, item.generator) for item in result.first_pass] == [
        (item.scope, item.generator) for item in result.second_pass
    ]
    assert payload["thresholds_sha256"] == result.thresholds.thresholds_sha256()
    assert any(item["reason"] == "no paired support mask" for item in payload["skipped"])
    assert len(payload["derivation"]) == len(THRESHOLD_FIELDS)
    # The derived thresholds pass every known-good sample by construction.
    assert result.separation["good_failed"] == []
    generators = {item.generator for item in result.first_pass}
    assert {
        "compound_regen",
        "relight_warm_regen",
        "object_deletion",
        "seam_blurred_raw",
        "seam_colour_cast",
        "seam_tight_clean_regen",
        "seam_tight_colour_cast",
        "scene_replacement",
    } <= generators
    # Probes by design: the dusk envelope, the native halo, the deletion floor and the
    # tight-mask seam defects (their edit edge lies on the composite boundary).
    by_design = ("relight_dusk", "native_halo_", "object_deletion_floor_")
    for item in result.first_pass:
        tight_defect = item.generator.startswith("seam_tight_") and item.expected == "bad"
        if item.generator.startswith(by_design) or tight_defect:
            assert not item.decisive
        elif item.expected == "bad" and item.generator != "shift_3px":
            assert item.magnitude is not None
            assert item.decisive == (item.magnitude >= calibration.VISIBLE_DELTA_E)
        else:
            assert item.decisive
    with pytest.raises(CalibrationError, match="at least one source"):
        run_synthetic_calibration([], COMMON, SEAM_GEOMETRY)


def test_synthetic_samples_are_deterministic() -> None:
    sources = _tiny_sources()
    first = [
        (item.generator, item.candidate.tobytes())
        for item in calibration.iter_synthetic_samples(sources, COMMON, SEAM_GEOMETRY)
        if isinstance(item, calibration.CalibrationSample)
    ]
    second = [
        (item.generator, item.candidate.tobytes())
        for item in calibration.iter_synthetic_samples(sources, COMMON, SEAM_GEOMETRY)
        if isinstance(item, calibration.CalibrationSample)
    ]
    assert first == second


def test_defect_magnitude_is_the_mean_ciede2000_inside_the_region(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = scene(seed=9)
    region = box_mask(192, 128, (10, 10, 60, 50))
    assert defect_magnitude(base, base, region) == 0.0
    assert defect_magnitude(base, base, np.zeros_like(region)) == 0.0
    changed = rotate_hue(base, 40.0)
    expected = float(np.mean(delta_e00_rgb(base[region], changed[region])))
    whole = defect_magnitude(base, changed, region)
    assert whole == pytest.approx(expected, abs=1e-6)
    # The chunk size bounds memory only; it never changes the value.
    monkeypatch.setattr(calibration, "MAGNITUDE_CHUNK_PIXELS", 7)
    assert defect_magnitude(base, changed, region) == whole


def test_an_invisible_defect_is_a_probe_and_a_visible_one_is_decisive() -> None:
    flat = np.full((128, 192, 3), 120, dtype=np.uint8)
    support = box_mask(192, 128, SUPPORT_BOX)
    sources = [
        CalibrationSource(name="flat", rgb=flat, supports=(support,)),
        CalibrationSource(name="textured", rgb=scene(seed=13), supports=()),
    ]
    samples = {
        (item.scope, item.generator): item
        for item in calibration.iter_synthetic_samples(sources, COMMON, SEAM_GEOMETRY)
        if isinstance(item, calibration.CalibrationSample) and item.source_name == "flat"
    }
    # Deleting part of a flat field changes nothing an observer could see.
    deletion = samples[("local", "object_deletion")]
    assert deletion.magnitude is not None
    assert deletion.magnitude < calibration.VISIBLE_DELTA_E and not deletion.decisive
    # A textured foreign patch on the flat field is plainly visible.
    patch = samples[("local", "foreign_patch")]
    assert patch.magnitude is not None
    assert patch.magnitude >= calibration.VISIBLE_DELTA_E and patch.decisive
    assert samples[("local", "shift_3px")].decisive


def test_seam_samples_use_both_mask_geometries() -> None:
    sources = _tiny_sources()
    support = sources[0].supports[0]
    dilated = dilate(support, calibration.SEAM_MASK_MARGIN_PX)
    seams = [
        item
        for item in calibration.iter_synthetic_samples(sources, COMMON, SEAM_GEOMETRY)
        if isinstance(item, calibration.CalibrationSample) and item.scope == "seam"
    ]
    names = [item.generator for item in seams]
    defects = ("blurred_raw", "offset", "brightness_step", "colour_cast")
    goods = ("clean_regen", "clean_jpeg_q90", "clean_noise")
    assert names == [
        prefix + name for prefix in ("seam_", "seam_tight_") for name in (*goods, *defects)
    ]
    for item in seams:
        assert item.seam is not None and item.support is not None
        expected_mask = support if item.generator.startswith("seam_tight_") else dilated
        assert np.array_equal(item.seam.composite_mask, expected_mask)
        assert np.array_equal(item.support, expected_mask)
        # A composite: the source outside the mask, the raw inside it.
        assert np.array_equal(item.candidate[~expected_mask], item.source[~expected_mask])
        assert np.array_equal(item.candidate[expected_mask], item.seam.raw_rgb[expected_mask])
    by_name = {item.generator: item for item in seams}
    cast = by_name["seam_colour_cast"]
    assert cast.magnitude is not None and cast.magnitude >= calibration.VISIBLE_DELTA_E
    assert cast.decisive and not by_name["seam_tight_colour_cast"].decisive
    assert by_name["seam_tight_clean_regen"].decisive


def test_protected_recolour_is_visible_and_decisive() -> None:
    """Run 2's hue rotation could not move a neutral region; the Q tint must (N057)."""

    neutral = np.full((128, 192, 3), 110, dtype=np.uint8)
    neutral[10:40, 140:170] = 205
    support = box_mask(192, 128, SUPPORT_BOX)
    sources = [
        CalibrationSource(name="neutral", rgb=neutral, supports=(support,)),
        CalibrationSource(name="textured", rgb=scene(seed=13), supports=()),
    ]
    recolour = next(
        item
        for item in calibration.iter_synthetic_samples(sources, COMMON, SEAM_GEOMETRY)
        if isinstance(item, calibration.CalibrationSample)
        and item.generator == "protected_recolour"
    )
    assert recolour.magnitude is not None and recolour.magnitude >= 5.0
    assert recolour.decisive


def _write_row(
    run: Path,
    row: str,
    source: bytes,
    raw: bytes,
    *,
    support: bytes | None,
    final: bytes | None,
    checks: list[dict[str, str]] | None = None,
) -> Path:
    directory = run / "candidates" / row
    directory.mkdir(parents=True)
    (directory / f"raw_candidate-{_sha(raw)[:16]}.png").write_bytes(raw)
    composite = None
    if support is not None and final is not None:
        (directory / f"support_mask-{_sha(support)[:16]}.png").write_bytes(support)
        (directory / f"composite_candidate-{_sha(final)[:16]}.png").write_bytes(final)
        composite = {
            "provenance": {
                "support_mask_sha256": _sha(support),
                "final_sha256": _sha(final),
                "raw_candidate_sha256": _sha(raw),
            }
        }
    report = {
        "candidate": {"sha256": _sha(raw)},
        "preservation_strategy": "deterministic_composite",
        "composite": composite,
        "technical_report": {"source_sha256": _sha(source), "checks": checks or []},
    }
    (directory / "final_report-0000000000000000.json").write_text(
        json.dumps(report), encoding="utf-8"
    )
    return directory


GLOBAL_CHECKS = [
    {
        "check_id": "outside_support_changes",
        "status": "not_applicable",
        "reason": "outside-support leakage is not applicable to an approved global edit",
    }
]


def _fake_run(root: Path) -> tuple[Path, dict[str, bytes]]:
    run = root / "runs" / "wp8-tiny"
    source_rgb = scene(seed=21)
    source = _png(source_rgb)
    store = run / "store" / "artifacts" / "job-1"
    store.mkdir(parents=True)
    (store / f"source_image-{_sha(source)}.blob").write_bytes(source)
    support_mask = box_mask(192, 128, SUPPORT_BOX)
    support = encode_binary_mask(Image.fromarray(support_mask.astype(np.uint8) * 255))
    # An edit confined to the support, so the outside is untouched.
    raw_rgb = source_rgb.copy()
    raw_rgb[support_mask] = 255 - raw_rgb[support_mask]
    raw = _png(raw_rgb)
    final = _png(np.where(support_mask[..., None], raw_rgb, source_rgb).astype(np.uint8))
    _write_row(
        run, "main--C01--N--route-a--off--initial--0px", source, raw, support=support, final=final
    )
    relit = _png(apply_gamma(source_rgb, 1.3))
    _write_row(
        run,
        "main--C06--N--route-a--off--initial--0px",
        source,
        relit,
        support=None,
        final=None,
        checks=GLOBAL_CHECKS,
    )
    broken = _write_row(
        run, "main--C07--N--route-a--off--initial--0px", source, raw, support=support, final=final
    )
    next(broken.glob("raw_candidate-*.png")).write_bytes(_png(source_rgb))
    _write_row(
        run, "main--C08--N--route-a--off--initial--0px", source, raw, support=None, final=None
    )
    return run, {"source": source, "raw": raw, "final": final, "support": support}


def test_discovery_verifies_digests_and_classifies_rows(tmp_path: Path) -> None:
    run, data = _fake_run(tmp_path)
    found, skipped = discover_candidates(run)
    assert [(item.row.split("--")[1], item.global_edit) for item in found] == [
        ("C01", False),
        ("C06", True),
        ("C07", False),
    ]
    assert [item["row"].split("--")[1] for item in skipped] == ["C08"]
    assert "not an approved global edit" in skipped[0]["reason"]
    sources = load_calibration_sources(found, max_image_pixels=1 << 20)
    assert len(sources) == 1 and len(sources[0].supports) == 1
    assert sources[0].name == _sha(data["source"])[:12]
    with pytest.raises(CalibrationError, match="no candidates"):
        discover_candidates(tmp_path)


def test_held_out_evaluation_runs_the_verifier_and_scores_labels(tmp_path: Path) -> None:
    run, _ = _fake_run(tmp_path)
    found, _ = discover_candidates(run)
    settings = bounded_drift_settings()
    labels = {
        "wp8-tiny/main--C01--N--route-a--off--initial--0px/native_raw": HeldOutLabel(
            label="good", source="test"
        ),
        "wp8-tiny/main--C01--N--route-a--off--initial--0px/composite_final": HeldOutLabel(
            label="bad", source="test"
        ),
    }
    # C07's raw file no longer matches the digest its report names: refused, never measured.
    tampered = [item for item in found if "C07" in item.row]
    with pytest.raises(CalibrationError, match="digest mismatch"):
        evaluate_held_out(
            tampered, settings, labels, max_image_pixels=1 << 20, max_candidate_bytes=1 << 22
        )
    usable = [item for item in found if "C07" not in item.row]
    results = evaluate_held_out(
        usable, settings, labels, max_image_pixels=1 << 20, max_candidate_bytes=1 << 22
    )
    by_key = {item.key.split("/", 1)[1]: item for item in results}
    native = by_key["main--C01--N--route-a--off--initial--0px/native_raw"]
    assert native.outcome == "passed" and native.evidence_class == "bounded_drift_verified"
    assert native.agrees is True
    final = by_key["main--C01--N--route-a--off--initial--0px/composite_final"]
    assert final.check_statuses["composite_seam"] == "passed"
    assert final.evidence_class == "pixel_exact_certified"
    assert final.agrees is False
    relit = by_key["main--C06--N--route-a--off--initial--0px/global_raw"]
    assert relit.role == "global_raw" and relit.label == "unlabelled" and relit.agrees is None
    assert relit.metrics["edge_ssim"] is not None
    assert agreement_summary(results) == {
        "native_raw": {"labelled": 1, "agreed": 1},
        "composite_final": {"labelled": 1, "agreed": 0},
    }
    assert results[0].as_json()["key"] == results[0].key
    # Identical inputs are evaluated once.
    assert (
        len(
            evaluate_held_out(
                usable * 2, settings, {}, max_image_pixels=1 << 20, max_candidate_bytes=1 << 22
            )
        )
        == 3
    )


def test_noise_floor_measures_native_raws_far_from_the_support(tmp_path: Path) -> None:
    run, _ = _fake_run(tmp_path)
    found = [item for item in discover_candidates(run)[0] if "C07" not in item.row]
    rows = measure_noise_floor(found, bounded_drift_settings(), 6, max_image_pixels=1 << 20)
    assert [row["key"].split("--")[1] for row in rows] == ["C01"]
    # The stand-in edit changes only the support: nothing beyond 6 px.
    assert rows[0]["metrics"]["leak_ratio"] == 0.0 and rows[0]["verdict"] == "passed"
    with pytest.raises(CalibrationError, match="far_px"):
        measure_noise_floor(found, bounded_drift_settings(), -1, max_image_pixels=1 << 20)


def test_inputs_file_is_validated(tmp_path: Path) -> None:
    tracked = load_inputs(ROOT / "docs" / "note" / "N057-bounded-drift-calibration-inputs.json")
    assert tracked.seam_geometry.seam_band_px >= 1 and tracked.held_out_labels
    # A v1 file (one seam_band_px field) is refused, not read with defaults.
    legacy = {
        "schema_version": "bounded-drift-calibration-inputs-v1",
        "geometry": bounded_drift_payload()["common"],
        "seam_band_px": 2,
        "held_out_labels": {},
    }
    (tmp_path / "legacy.json").write_text(json.dumps(legacy), encoding="utf-8")
    with pytest.raises(CalibrationError, match="invalid"):
        load_inputs(tmp_path / "legacy.json")
    path = tmp_path / "inputs.json"
    path.write_text(json.dumps({"schema_version": "other"}), encoding="utf-8")
    with pytest.raises(CalibrationError, match="invalid"):
        load_inputs(path)
    with pytest.raises(CalibrationError, match="unreadable"):
        load_inputs(tmp_path / "missing.json")


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "bounded_drift_calibration_script", ROOT / "scripts" / "bounded_drift_calibration.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _cli_project(tmp_path: Path) -> Path:
    _fake_run(tmp_path)
    inputs = {
        "schema_version": "bounded-drift-calibration-inputs-v2",
        "geometry": bounded_drift_payload()["common"],
        "seam_geometry": SEAM_GEOMETRY.model_dump(),
        "held_out_labels": {
            "wp8-tiny/main--C01--N--route-a--off--initial--0px/native_raw": {
                "label": "good",
                "source": "test",
            }
        },
    }
    (tmp_path / "inputs.json").write_text(json.dumps(inputs), encoding="utf-8")
    broken = next((tmp_path / "runs" / "wp8-tiny" / "candidates").glob("*C07*"))
    for path in broken.iterdir():
        path.unlink()
    broken.rmdir()
    return tmp_path


def _main(script: ModuleType) -> Callable[..., int]:
    main: Callable[..., int] = script.main
    return main


def test_cli_synthetic_then_held_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _cli_project(tmp_path)
    main = _main(_script())
    common = ["--project-root", str(project), "--inputs", "inputs.json", "--run", "runs/wp8-tiny"]
    code = main(["synthetic", *common, "--output", ".tmp/synthetic.json"])
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary["command"] == "synthetic" and summary["output"] == ".tmp/synthetic.json"
    assert code == (0 if summary["separated"] else 1)
    payload = json.loads((project / ".tmp" / "synthetic.json").read_text(encoding="utf-8"))
    assert summary["coverage_gaps"] == len(payload["separation"]["coverage_gaps"])
    if not summary["separated"]:
        # A held-out run refuses a calibration that did not separate the sets.
        code = main(
            ["held-out", *common, "--thresholds", ".tmp/synthetic.json", "--output", ".tmp/h.json"]
        )
        assert code == 1
        payload["separation"]["separated"] = True
        (project / ".tmp" / "synthetic.json").write_text(json.dumps(payload), encoding="utf-8")
    code = main(
        ["held-out", *common, "--thresholds", ".tmp/synthetic.json", "--output", ".tmp/h.json"]
    )
    held = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and held["unmatched_labels"] == []
    written = json.loads((project / ".tmp" / "h.json").read_text(encoding="utf-8"))
    assert written["thresholds_sha256"] == payload["thresholds_sha256"]
    assert {row["role"] for row in written["results"]} == {
        "native_raw",
        "composite_final",
        "global_raw",
    }
    assert written["noise_floor"][0]["far_px"] == 64


def test_cli_bounds_and_floor_distance_reach_the_measurement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Configuration audit: each documented CLI default (decode pixel bound, candidate
    # byte bound, noise-floor distance) has a non-default override that changes the run.
    project = _cli_project(tmp_path)
    main = _main(_script())
    common = ["--project-root", str(project), "--inputs", "inputs.json", "--run", "runs/wp8-tiny"]
    tiny = ["--max-image-pixels", "16"]
    assert main(["synthetic", *common, *tiny, "--output", ".tmp/s.json"]) == 1
    assert "image refused" in capsys.readouterr().out
    settings = bounded_drift_settings()
    frozen = {
        "thresholds": settings.model_dump(mode="json"),
        "thresholds_sha256": settings.thresholds_sha256(),
        "separation": {"separated": True},
    }
    (project / ".tmp").mkdir(exist_ok=True)
    (project / ".tmp" / "frozen.json").write_text(json.dumps(frozen), encoding="utf-8")
    held_out = ["held-out", *common, "--thresholds", ".tmp/frozen.json"]
    overrides = ["--far-px", "6", "--max-candidate-bytes", "64"]
    assert main([*held_out, *overrides, "--output", ".tmp/h.json"]) == 0
    written = json.loads((project / ".tmp" / "h.json").read_text(encoding="utf-8"))
    assert written["noise_floor"] and {row["far_px"] for row in written["noise_floor"]} == {6}
    # Every stored candidate exceeds the 64-byte bound, so none can pass.
    assert written["results"]
    assert all(row["outcome"] != "passed" for row in written["results"])


def test_cli_refuses_unsafe_or_inconsistent_arguments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _cli_project(tmp_path)
    script = _script()
    main = _main(script)
    common = ["--project-root", str(project), "--inputs", "inputs.json", "--run", "runs/wp8-tiny"]
    assert main(["synthetic", *common, "--output", "outputs/x.json"]) == 2
    assert main(["synthetic", *common[:-1], "elsewhere/run", "--output", ".tmp/x.json"]) == 2
    assert main(["synthetic", "--project-root", str(project)]) == 2
    (project / ".tmp").mkdir(exist_ok=True)
    (project / ".tmp" / "exists.json").write_text("{}", encoding="utf-8")
    assert main(["synthetic", *common, "--output", ".tmp/exists.json"]) == 2
    tampered = {"thresholds": bounded_drift_payload(), "thresholds_sha256": "0" * 64}
    tampered["separation"] = {"separated": True}
    (project / ".tmp" / "t.json").write_text(json.dumps(tampered), encoding="utf-8")
    assert (
        main(["held-out", *common, "--thresholds", ".tmp/t.json", "--output", ".tmp/h2.json"]) == 1
    )
    assert "digest" in capsys.readouterr().out
    # The origin check refuses an image_correction imported from another checkout.
    assert main(["synthetic", *common, "--output", ".tmp/y.json"], checkout=tmp_path) == 2
    assert "imported from" in capsys.readouterr().out

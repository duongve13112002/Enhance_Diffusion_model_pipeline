"""Tests of the composite seam's tone term (R3-P attempt 2, N057 option 1).

The tone term compares the raw's and the composite's mean CIELAB in a ring just outside
the composite mask. Tiny synthetic canvases only; the calibration is recorded in N057.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import numpy.typing as npt
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import bounded_drift_metrics as metrics
from image_correction.bounded_drift import (
    BoundedDriftInterruptedError,
    BoundedDriftReport,
    BoundedDriftSeamMetrics,
)
from image_correction.bounded_drift_calibration import extract_metrics, tint
from image_correction.bounded_drift_metrics import SeamInput, delta_e00_rgb, measure_bounded_drift
from tests.bounded_drift_fixtures import bounded_drift_settings, box_mask, scene

# The fixture's tone limit (test-only) and a support well inside the 192x128 scene.
TONE_LIMIT = 4.0
SUPPORT = (60, 30, 130, 90)

UInt8Array = npt.NDArray[np.uint8]
BoolArray = npt.NDArray[np.bool_]


def _composite(source: UInt8Array, raw: UInt8Array, mask: BoolArray) -> UInt8Array:
    result: UInt8Array = np.where(mask[..., None], raw, source).astype(np.uint8)
    return result


def _measure(
    source: UInt8Array,
    raw: UInt8Array,
    mask: BoolArray,
    **overrides: dict[str, object],
) -> BoundedDriftReport:
    return measure_bounded_drift(
        source,
        _composite(source, raw, mask),
        support=mask,
        global_edit=False,
        protected=(),
        settings=bounded_drift_settings(**overrides),
        should_stop=lambda: False,
        seam=SeamInput(raw_rgb=raw, composite_mask=mask),
    )


def _seam(report: BoundedDriftReport) -> BoundedDriftSeamMetrics:
    assert report.seam is not None
    return report.seam


def test_tone_step_flags_a_chroma_only_seam_that_the_luma_term_misses() -> None:
    """The run-2 miss class: a seam with no luma step (N057 run 2, seam_offset on 2e7b)."""

    source = scene(seed=31)
    mask = box_mask(192, 128, SUPPORT)
    # A whole-raw chroma cast that keeps luma: only the composite has a step.
    raw = tint(source, 0.0, 12.0)
    report = _measure(source, raw, mask)
    seam = _seam(report)
    assert seam.tone_step_ring is not None and seam.tone_step_ring > TONE_LIMIT
    assert "seam_tone_step" in report.violations
    assert not {"seam_excess_mean", "seam_excess_p95"} & set(report.violations)
    # Outside the mask the composite is the source, so the drift checks see nothing.
    assert report.outside is not None and report.outside.changed_pixels == 0


def test_a_clean_composite_has_no_tone_step() -> None:
    source = scene(seed=34)
    mask = box_mask(192, 128, SUPPORT)
    raw = source.copy()
    raw[mask] = 255 - raw[mask]
    report = _measure(source, raw, mask)
    seam = _seam(report)
    assert (seam.tone_step_ring, seam.tone_step_cell_max) == (0.0, 0.0)
    assert seam.tone_cells > 0 and seam.tone_ring_pixels > 0
    assert "seam_tone_step" not in report.violations


def test_tone_guard_keeps_the_raw_edge_spill_out_of_the_ring() -> None:
    """Configuration audit: ``tone_guard_px`` decides whether a 1 px edit spill counts."""

    source = scene(seed=32)
    mask = box_mask(192, 128, SUPPORT)
    raw = source.copy()
    spill = box_mask(192, 128, (SUPPORT[0] - 1, SUPPORT[1] - 1, SUPPORT[2] + 1, SUPPORT[3] + 1))
    raw[spill] = 255 - raw[spill]
    guarded = _seam(_measure(source, raw, mask))
    assert guarded.tone_guard_px == 2 and guarded.tone_step_ring == 0.0
    unguarded_report = _measure(source, raw, mask, seam={"tone_guard_px": 0})
    unguarded = _seam(unguarded_report)
    assert unguarded.tone_guard_px == 0
    assert unguarded.tone_step_ring is not None and unguarded.tone_step_ring > TONE_LIMIT
    assert "seam_tone_step" in unguarded_report.violations


def test_tone_cells_localize_a_seam_on_one_side() -> None:
    """Configuration audit: ``tone_cell_px`` and ``min_tone_cell_pixels`` change the verdict.

    A cast on a 20 px stretch of the ring's left side is diluted in the whole-ring mean
    but not in its own cell. Cells below the minimum are judged only through the ring.
    """

    source = scene(seed=33)
    mask = box_mask(192, 128, SUPPORT)
    raw = source.copy()
    left = box_mask(192, 128, (0, 40, SUPPORT[0], 60))
    raw[left] = tint(source, 0.0, 12.0)[left]
    report = _measure(source, raw, mask)
    seam = _seam(report)
    assert seam.tone_step_ring is not None and seam.tone_step_cell_max is not None
    assert seam.tone_step_ring < TONE_LIMIT < seam.tone_step_cell_max
    assert "seam_tone_step" in report.violations
    # The calibration reads the same worst value the verdict uses.
    assert extract_metrics(report)["seam_tone_step"] == seam.tone_step_cell_max
    # One cell over the whole canvas judges only the diluted mean.
    whole_report = _measure(source, raw, mask, seam={"tone_cell_px": 256})
    whole = _seam(whole_report)
    assert whole.tone_cells == 1 and whole.tone_step_cell_max == whole.tone_step_ring
    assert "seam_tone_step" not in whole_report.violations
    sparse_report = _measure(source, raw, mask, seam={"min_tone_cell_pixels": 32 * 32})
    sparse = _seam(sparse_report)
    assert sparse.tone_cells == 0 and sparse.tone_step_cell_max is None
    assert "seam_tone_step" not in sparse_report.violations


def test_tone_limit_is_the_configured_value() -> None:
    """Configuration audit: ``max_tone_step_delta_e`` decides the tone verdict."""

    source = scene(seed=35)
    mask = box_mask(192, 128, SUPPORT)
    raw = tint(source, 0.0, 12.0)
    seam = _seam(_measure(source, raw, mask))
    assert seam.tone_step_ring is not None and seam.tone_step_cell_max is not None
    step = max(seam.tone_step_ring, seam.tone_step_cell_max)
    above = _measure(source, raw, mask, seam={"max_tone_step_delta_e": step + 0.01})
    below = _measure(source, raw, mask, seam={"max_tone_step_delta_e": step - 0.01})
    at = _measure(source, raw, mask, seam={"max_tone_step_delta_e": step})
    assert "seam_tone_step" not in above.violations
    assert "seam_tone_step" not in at.violations
    assert "seam_tone_step" in below.violations


def test_a_non_finite_tone_step_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """A NaN colour difference becomes the largest quantum, so it can only fail."""

    source = scene(seed=39)
    mask = box_mask(192, 128, SUPPORT)
    raw = source.copy()
    monkeypatch.setattr(
        metrics, "_mean_colour_steps", _nan_steps(metrics._mean_colour_steps), raising=True
    )
    report = _measure(source, raw, mask)
    assert _seam(report).tone_step_ring == 655.35
    assert "seam_tone_step" in report.violations


def _nan_steps(
    original: Callable[[npt.NDArray[np.float64]], list[float]],
) -> Callable[[npt.NDArray[np.float64]], list[float]]:
    def patched(means: npt.NDArray[np.float64]) -> list[float]:
        poisoned = means.copy()
        poisoned[0] = np.nan
        return original(poisoned)

    return patched


def test_an_empty_tone_ring_is_unverifiable() -> None:
    source = scene(seed=36)
    # The mask leaves a 2 px frame; the ring (3-4 px out) falls outside the canvas.
    mask = box_mask(192, 128, (2, 2, 190, 126))
    raw = source.copy()
    raw[mask] = 255 - raw[mask]
    report = _measure(source, raw, mask)
    seam = _seam(report)
    assert seam.tone_ring_pixels == 0 and seam.tone_step_ring is None
    assert "seam_tone_ring_empty" in report.unavailable
    assert report.verdict != "passed"


def test_a_grid_beyond_the_cell_bound_is_judged_as_a_ring_and_unverifiable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = scene(seed=37)
    mask = box_mask(192, 128, SUPPORT)
    raw = source.copy()
    raw[mask] = 255 - raw[mask]
    monkeypatch.setattr(metrics, "MAX_TILE_GROUPS", 2)
    report = _measure(source, raw, mask)
    seam = _seam(report)
    assert seam.tone_cells == 0 and seam.tone_step_ring == 0.0
    assert "seam_tone_cells_unavailable" in report.unavailable
    assert report.verdict == "unverifiable"


def test_tone_pass_polls_the_stop_predicate() -> None:
    source = scene(seed=38)
    mask = box_mask(192, 128, SUPPORT)
    raw = source.copy()
    stops = iter([False] * 10_000)
    calls = {"count": 0}

    def should_stop() -> bool:
        calls["count"] += 1
        return next(stops)

    measure_bounded_drift(
        source,
        _composite(source, raw, mask),
        support=mask,
        global_edit=False,
        protected=(),
        settings=bounded_drift_settings(),
        should_stop=should_stop,
        seam=SeamInput(raw_rgb=raw, composite_mask=mask),
    )
    total = calls["count"]
    # Stopping at the last poll interrupts the tone pass, the measurement's final loop.
    interrupted = iter([False] * (total - 1) + [True])
    with pytest.raises(BoundedDriftInterruptedError):
        measure_bounded_drift(
            source,
            _composite(source, raw, mask),
            support=mask,
            global_edit=False,
            protected=(),
            settings=bounded_drift_settings(),
            should_stop=lambda: next(interrupted),
            seam=SeamInput(raw_rgb=raw, composite_mask=mask),
        )


_BYTES = st.integers(min_value=0, max_value=255)
_COLOURS = st.tuples(_BYTES, _BYTES, _BYTES)


@settings(max_examples=40, deadline=None)
@given(
    source_colour=_COLOURS,
    raw_colour=_COLOURS,
    limit=st.floats(min_value=0.05, max_value=25.0, allow_nan=False),
)
def test_tone_step_of_uniform_colours_is_their_ciede2000(
    source_colour: tuple[int, int, int], raw_colour: tuple[int, int, int], limit: float
) -> None:
    """Property: the ring step is the colours' CIEDE2000, and it fails exactly above the
    limit (no input passes a step above the configured value)."""

    height, width = 64, 64
    source = np.full((height, width, 3), source_colour, dtype=np.uint8)
    raw = np.full((height, width, 3), raw_colour, dtype=np.uint8)
    mask = box_mask(width, height, (16, 16, 48, 48))
    report = _measure(source, raw, mask, seam={"max_tone_step_delta_e": limit})
    seam = _seam(report)
    expected = float(
        delta_e00_rgb(
            np.asarray([raw_colour], dtype=np.uint8), np.asarray([source_colour], dtype=np.uint8)
        )[0]
    )
    assert seam.tone_step_ring == pytest.approx(expected, abs=0.011)
    worst = max(seam.tone_step_ring or 0.0, seam.tone_step_cell_max or 0.0)
    assert ("seam_tone_step" in report.violations) == (worst > limit)
    if source_colour == raw_colour:
        assert worst == 0.0


def test_seam_metrics_reject_inconsistent_tone_fields() -> None:
    base = {
        "band_px": 2,
        "band_pixels": 10,
        "excess_mean": 0.0,
        "excess_p95": 0.0,
        "tone_guard_px": 2,
        "tone_cell_px": 32,
        "tone_ring_pixels": 10,
        "tone_cells": 1,
        "tone_step_ring": 0.5,
        "tone_step_cell_max": 0.5,
    }
    BoundedDriftSeamMetrics.model_validate(base)
    for changes in (
        {"tone_step_ring": None},
        {"tone_ring_pixels": 0},
        {"tone_step_cell_max": None},
        {"tone_cells": 0},
    ):
        with pytest.raises(ValidationError):
            BoundedDriftSeamMetrics.model_validate({**base, **changes})

"""Bounded-drift threshold calibration (R3-P, user decision 153, design item 6).

The calibration has three steps; ``scripts/bounded_drift_calibration.py`` runs them:

1. ``iter_synthetic_samples`` builds known-good and known-bad pairs from source images
   and the real support masks paired with them. Known-good degradations model a benign
   regeneration of an edit confined to the support: JPEG recompression, mild noise,
   gamma +-10%, a 1 px shift, a VAE-like blur and their compound. Known-bad defects
   model preservation failures: small-object deletion, a pasted foreign patch, a
   background recolour, a patch scramble and a 3 px shift. Every defect sits on top of
   a known-good sample of its scope, so detection must beat a realistic floor.
   Protected-region, composite-seam and approved-global-edit samples follow the same
   pattern; seam samples use a dilated and a tight composite mask (``_seam_samples``).
   A content defect is decisive only when it is visible: its mean CIEDE2000
   against its own base, inside the defect region, is at least ``VISIBLE_DELTA_E``.
   Invisible defects, the 2 px native halo and the dusk relight are reported probes.
2. ``run_synthetic_calibration`` measures every sample with permissive limits, places
   each threshold at the good-side bound (the worst known-good value plus
   ``NON_SEPARATING_HEADROOM``) or, when a decisive known-bad lies beyond that bound, at
   the midpoint between the worst known-good value and the nearest such bad
   (``derive_thresholds``). It then measures every sample again with the derived limits
   and reports any known-good sample that fails or decisive bad sample that passes (an
   overlap: the metrics cannot separate the sets) and any required defect without a
   decisive sample (a coverage gap).
3. ``evaluate_held_out`` runs the real technical verifier once, with frozen thresholds,
   over stored editor candidates; ``measure_noise_floor`` measures native raw
   candidates far from their support.

Inputs are read only. Results hold metric values and thresholds, never pixels. The
results and their reading are in ``docs/note/N057-bounded-drift-calibration.md``.

The synthetic geometry below is ``protocol-bound`` for this calibration method: changing
it changes what "known good" and "known bad" mean, so it is recorded in N057 with every
result instead of being a deployment setting.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
from PIL import Image, ImageFilter
from pydantic import BaseModel, ConfigDict, Field

from image_correction.bounded_drift import (
    MAX_BAND_OR_TILE_LEAK_RATIO,
    MAX_CANVAS_PIXELS,
    MAX_COMPONENT_FRACTION,
    MAX_DELTA_E_MEAN,
    MAX_DELTA_E_P95,
    MAX_LEAK_RATIO,
    MAX_LOCAL_DELTA_E,
    MAX_SEAM_EXCESS,
    MAX_TONE_STEP_DELTA_E,
    MIN_EDGE_AGREEMENT,
    BoundedDriftCommonSettings,
    BoundedDriftReport,
    BoundedDriftSeamGeometry,
    BoundedDriftSettings,
    route_profile_sha256,
)
from image_correction.bounded_drift_metrics import (
    SeamInput,
    delta_e00_rgb,
    measure_bounded_drift,
)
from image_correction.deterministic_composite import CompositeRefusalError, canonical_rgba8
from image_correction.masking import MaskValidationError, validate_mask_png
from image_correction.technical_verifier import (
    TechnicalCheckId,
    TechnicalOutcome,
    TechnicalVerificationRequest,
    verify_raw_candidate,
)

UInt8Array = npt.NDArray[np.uint8]
BoolArray = npt.NDArray[np.bool_]
Int64Array = npt.NDArray[np.int64]
FloatArray = npt.NDArray[np.float64]

Scope = Literal["local", "global", "protected", "seam"]
Expectation = Literal["good", "bad"]
HeldOutRole = Literal["native_raw", "composite_final", "global_raw"]
Label = Literal["good", "bad", "unlabelled"]

CALIBRATION_SCHEMA_VERSION = "bounded-drift-calibration-v2"
INPUTS_SCHEMA_VERSION = "bounded-drift-calibration-inputs-v2"

# Synthetic geometry (protocol-bound for this method; see the module docstring). Sizes
# scale with the canvas long side so the same definitions hold on any canvas.
NATIVE_HALO_PX = 2
PLACEMENT_MARGIN_PX = 16
OBJECT_SIDE_FRACTION = 0.03
FLOOR_PROBE_SIDE_FRACTIONS = (0.015, 0.0075)
GLOBAL_OBJECT_SIDE_FRACTION = 0.06
PROTECTED_SIDE_FRACTION = 0.08
PROTECTED_DEFECT_SIDE_FRACTION = 0.015
SCRAMBLE_BLOCK_PX = 8
MIN_DEFECT_SIDE_PX = 4
RECOLOUR_HUE_DEGREES = 20.0
# Luma-preserving chroma offsets on the YIQ Q axis (8-bit units). A hue rotation leaves a
# neutral region unchanged (run 2's protected recolour reached only CIEDE2000 1.2-2.7); a
# Q offset of +12 gave 4.35-16.25 on every probed colour, neutral or saturated (attempt 2
# research table). The protected recolour uses +16 so its smallest expected value is
# above 5, a different colour on the perceptual scale; the seam cast uses +12.
PROTECTED_TINT_Q = 16.0
SEAM_TINT_Q = 12.0
# The dilated seam geometry: the composite mask is the support dilated by this margin,
# and the stand-in edit stays inside the support, so the raw has no edit edge within the
# seam band, the tone ring or a 6 px offset of the edit (6 + 3 + 4 < 16).
SEAM_MASK_MARGIN_PX = 16
JPEG_QUALITY = 90
COMPOUND_JPEG_QUALITY = 92
NOISE_SIGMA = 2.0
COMPOUND_NOISE_SIGMA = 1.5
GAMMAS = (0.9, 1.1)
COMPOUND_GAMMA = 0.95
GOOD_SHIFT = (1, 1)
BAD_SHIFT = (3, 0)
SEAM_BLUR_PX = 12
SEAM_OFFSET = (6, 4)
SEAM_STEP = 32
DUSK_GAMMA = 1.5
DUSK_GAINS = (0.80, 0.85, 1.05)
WARM_GAMMA = 0.8
WARM_GAINS = (1.05, 0.98, 0.85)
SOFTEN_SATURATION = 0.6
# A content defect is a known-bad only when an observer would see it: a mean CIEDE2000
# of 3.5 is a clear difference (Mokrzycki and Tatol 2011; the N057 research table).
VISIBLE_DELTA_E = 3.5
# Pixels per chunk when the defect magnitude is averaged (bounds the float temporaries).
MAGNITUDE_CHUNK_PIXELS = 65_536
# Threshold placement: never closer to the worst good value than 50% headroom over it
# plus a small absolute step (the good-side bound); halfway to the nearest decisive bad
# value beyond that bound when there is one.
NON_SEPARATING_HEADROOM = 1.5
SIGNIFICANT_DIGITS = 4
# Every required defect needs at least one decisive sample in its scope.
REQUIRED_DEFECTS: dict[Scope, tuple[str, ...]] = {
    "local": (
        "object_deletion",
        "foreign_patch",
        "background_recolour",
        "patch_scramble",
        "shift_3px",
    ),
    "global": ("object_deletion", "foreign_patch", "scene_replacement", "shift_3px"),
    "protected": ("protected_recolour", "protected_deletion"),
    "seam": ("seam_blurred_raw", "seam_offset", "seam_brightness_step", "seam_colour_cast"),
}

# ITU-R 601 luma and the NTSC YIQ chroma axes; the inverse is computed, not transcribed.
_YIQ = np.array(
    [[0.299, 0.587, 0.114], [0.596, -0.274, -0.322], [0.211, -0.523, 0.312]],
    dtype=np.float64,
)
_YIQ_INVERSE = np.linalg.inv(_YIQ)

_DECISION_CODES: dict[Scope, Callable[[str], bool]] = {
    "local": lambda code: not code.startswith(("protected_", "seam_")),
    "global": lambda code: not code.startswith(("protected_", "seam_")),
    "protected": lambda code: code.startswith("protected_"),
    "seam": lambda code: code.startswith("seam_"),
}


class CalibrationError(ValueError):
    """An input could not be read, verified or used for calibration."""


@dataclass(frozen=True, slots=True)
class CalibrationSource:
    """One decoded source image and the support masks paired with it."""

    name: str
    rgb: UInt8Array
    supports: tuple[BoolArray, ...]


@dataclass(frozen=True, slots=True)
class CalibrationSample:
    """One synthetic pair: the delivered image and everything it is measured against.

    ``decisive`` is False for a probe: a sample that is reported but neither sets a
    threshold nor counts as an overlap. ``magnitude`` is the defect's mean CIEDE2000
    against its own base inside the defect region (``None`` for known-good samples and
    geometric defects).
    """

    scope: Scope
    expected: Expectation
    generator: str
    source_name: str
    decisive: bool
    source: UInt8Array
    candidate: UInt8Array
    support: BoolArray | None
    protected: tuple[BoolArray, ...] = ()
    seam: SeamInput | None = None
    magnitude: float | None = None


@dataclass(frozen=True, slots=True)
class SkippedSample:
    scope: Scope
    generator: str
    source_name: str
    reason: str


@dataclass(frozen=True, slots=True)
class SampleResult:
    """The metrics of one measured sample, without its pixels."""

    scope: Scope
    expected: Expectation
    generator: str
    source_name: str
    decisive: bool
    metrics: dict[str, float | None]
    violations: tuple[str, ...]
    unavailable: tuple[str, ...]
    verdict: str
    magnitude: float | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "expected": self.expected,
            "generator": self.generator,
            "source": self.source_name,
            "decisive": self.decisive,
            "magnitude": self.magnitude,
            "metrics": self.metrics,
            "violations": list(self.violations),
            "unavailable": list(self.unavailable),
            "verdict": self.verdict,
        }


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """How one threshold field is derived from one metric of one scope."""

    section: Literal["local", "global_edit", "protected", "seam"]
    field: str
    scope: Scope
    metric: str
    direction: Literal["max", "min"]
    integer: bool
    lower: float
    upper: float
    step: float


THRESHOLD_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(
        "local", "max_leak_ratio", "local", "leak_ratio", "max", False, 0.0, MAX_LEAK_RATIO, 0.001
    ),
    FieldSpec(
        "local",
        "max_band_leak_ratio",
        "local",
        "band_leak_ratio",
        "max",
        False,
        0.0,
        MAX_BAND_OR_TILE_LEAK_RATIO,
        0.001,
    ),
    FieldSpec(
        "local",
        "max_component_pixels",
        "local",
        "component_pixels",
        "max",
        True,
        1,
        MAX_CANVAS_PIXELS,
        16,
    ),
    FieldSpec(
        "local",
        "max_component_fraction",
        "local",
        "component_fraction",
        "max",
        False,
        1e-6,
        MAX_COMPONENT_FRACTION,
        1e-5,
    ),
    FieldSpec(
        "local", "min_edge_ssim", "local", "edge_ssim", "min", False, MIN_EDGE_AGREEMENT, 1.0, 0.01
    ),
    FieldSpec(
        "local", "min_edge_dice", "local", "edge_dice", "min", False, MIN_EDGE_AGREEMENT, 1.0, 0.01
    ),
    FieldSpec(
        "local",
        "max_structural_component_pixels",
        "local",
        "structural_component_pixels",
        "max",
        True,
        1,
        MAX_CANVAS_PIXELS,
        16,
    ),
    FieldSpec(
        "local",
        "max_structural_component_fraction",
        "local",
        "structural_component_fraction",
        "max",
        False,
        1e-6,
        MAX_COMPONENT_FRACTION,
        1e-5,
    ),
    FieldSpec(
        "local",
        "max_delta_e_mean",
        "local",
        "delta_e_mean",
        "max",
        False,
        0.01,
        MAX_DELTA_E_MEAN,
        0.1,
    ),
    FieldSpec(
        "local", "max_delta_e_p95", "local", "delta_e_p95", "max", False, 0.01, MAX_DELTA_E_P95, 0.1
    ),
    FieldSpec(
        "local",
        "max_tile_delta_e_p95",
        "local",
        "tile_delta_e_p95",
        "max",
        False,
        0.01,
        MAX_DELTA_E_P95,
        0.1,
    ),
    FieldSpec(
        "local",
        "max_tile_leak_ratio",
        "local",
        "tile_leak_ratio",
        "max",
        False,
        0.0,
        MAX_BAND_OR_TILE_LEAK_RATIO,
        0.001,
    ),
    FieldSpec(
        "local",
        "max_local_delta_e",
        "local",
        "local_delta_e",
        "max",
        False,
        0.01,
        MAX_LOCAL_DELTA_E,
        0.1,
    ),
    FieldSpec(
        "global_edit",
        "min_edge_ssim",
        "global",
        "edge_ssim",
        "min",
        False,
        MIN_EDGE_AGREEMENT,
        1.0,
        0.01,
    ),
    FieldSpec(
        "global_edit",
        "min_edge_dice",
        "global",
        "edge_dice",
        "min",
        False,
        MIN_EDGE_AGREEMENT,
        1.0,
        0.01,
    ),
    FieldSpec(
        "global_edit",
        "max_structural_component_pixels",
        "global",
        "structural_component_pixels",
        "max",
        True,
        1,
        MAX_CANVAS_PIXELS,
        16,
    ),
    FieldSpec(
        "global_edit",
        "max_structural_component_fraction",
        "global",
        "structural_component_fraction",
        "max",
        False,
        1e-6,
        MAX_COMPONENT_FRACTION,
        1e-5,
    ),
    FieldSpec(
        "protected",
        "max_leak_ratio",
        "protected",
        "protected_leak_ratio",
        "max",
        False,
        0.0,
        MAX_LEAK_RATIO,
        0.001,
    ),
    FieldSpec(
        "protected",
        "max_component_pixels",
        "protected",
        "protected_component_pixels",
        "max",
        True,
        1,
        MAX_CANVAS_PIXELS,
        16,
    ),
    FieldSpec(
        "protected",
        "max_delta_e_mean",
        "protected",
        "protected_delta_e_mean",
        "max",
        False,
        0.01,
        MAX_DELTA_E_MEAN,
        0.1,
    ),
    FieldSpec(
        "protected",
        "max_delta_e_p95",
        "protected",
        "protected_delta_e_p95",
        "max",
        False,
        0.01,
        MAX_DELTA_E_P95,
        0.1,
    ),
    FieldSpec(
        "protected",
        "max_local_delta_e",
        "protected",
        "protected_local_delta_e",
        "max",
        False,
        0.01,
        MAX_LOCAL_DELTA_E,
        0.1,
    ),
    FieldSpec(
        "seam",
        "max_seam_excess_mean",
        "seam",
        "seam_excess_mean",
        "max",
        False,
        0.01,
        MAX_SEAM_EXCESS,
        0.1,
    ),
    FieldSpec(
        "seam",
        "max_seam_excess_p95",
        "seam",
        "seam_excess_p95",
        "max",
        False,
        0.01,
        MAX_SEAM_EXCESS,
        0.1,
    ),
    FieldSpec(
        "seam",
        "max_tone_step_delta_e",
        "seam",
        "seam_tone_step",
        "max",
        False,
        0.01,
        MAX_TONE_STEP_DELTA_E,
        0.1,
    ),
)


class _InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class HeldOutLabel(_InputModel):
    label: Literal["good", "bad"]
    source: str = Field(min_length=1, max_length=500)


class CalibrationInputs(_InputModel):
    """The tracked calibration inputs: measurement geometry and held-out labels."""

    schema_version: Literal["bounded-drift-calibration-inputs-v2"]
    geometry: BoundedDriftCommonSettings
    seam_geometry: BoundedDriftSeamGeometry
    held_out_labels: dict[str, HeldOutLabel] = Field(default_factory=dict)


def load_inputs(path: Path) -> CalibrationInputs:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CalibrationError(f"calibration inputs are unreadable: {path.name}") from error
    try:
        return CalibrationInputs.model_validate(payload)
    except ValueError as error:
        raise CalibrationError(f"calibration inputs are invalid: {error}") from error


def permissive_settings(
    common: BoundedDriftCommonSettings, seam_geometry: BoundedDriftSeamGeometry
) -> BoundedDriftSettings:
    """The loosest valid limits, so the first pass only records metric values."""

    return BoundedDriftSettings.model_validate(
        {
            "common": common.model_dump(),
            "local": {
                "max_leak_ratio": MAX_LEAK_RATIO,
                "max_band_leak_ratio": MAX_BAND_OR_TILE_LEAK_RATIO,
                "max_component_pixels": MAX_CANVAS_PIXELS,
                "max_component_fraction": MAX_COMPONENT_FRACTION,
                "min_edge_ssim": MIN_EDGE_AGREEMENT,
                "min_edge_dice": MIN_EDGE_AGREEMENT,
                "max_structural_component_pixels": MAX_CANVAS_PIXELS,
                "max_structural_component_fraction": MAX_COMPONENT_FRACTION,
                "max_delta_e_mean": MAX_DELTA_E_MEAN,
                "max_delta_e_p95": MAX_DELTA_E_P95,
                "max_tile_delta_e_p95": MAX_DELTA_E_P95,
                "max_tile_leak_ratio": MAX_BAND_OR_TILE_LEAK_RATIO,
                "max_local_delta_e": MAX_LOCAL_DELTA_E,
            },
            "global_edit": {
                "min_edge_ssim": MIN_EDGE_AGREEMENT,
                "min_edge_dice": MIN_EDGE_AGREEMENT,
                "max_structural_component_pixels": MAX_CANVAS_PIXELS,
                "max_structural_component_fraction": MAX_COMPONENT_FRACTION,
            },
            "protected": {
                "max_leak_ratio": MAX_LEAK_RATIO,
                "max_component_pixels": MAX_CANVAS_PIXELS,
                "max_delta_e_mean": MAX_DELTA_E_MEAN,
                "max_delta_e_p95": MAX_DELTA_E_P95,
                "max_local_delta_e": MAX_LOCAL_DELTA_E,
            },
            "seam": {
                **seam_geometry.model_dump(),
                "max_seam_excess_mean": MAX_SEAM_EXCESS,
                "max_seam_excess_p95": MAX_SEAM_EXCESS,
                "max_tone_step_delta_e": MAX_TONE_STEP_DELTA_E,
            },
        }
    )


def extract_metrics(report: BoundedDriftReport) -> dict[str, float | None]:
    """The decision metrics of one report, named as ``THRESHOLD_FIELDS`` reads them."""

    outside = report.outside
    structure = report.structure
    tiles = report.tiles
    protected = report.protected[0].metrics if report.protected else None
    seam = report.seam
    alignment = report.alignment
    return {
        "shift_px": None
        if alignment is None
        else float(max(abs(alignment.shift_x), abs(alignment.shift_y))),
        "leak_ratio": None if outside is None else outside.leak_ratio,
        "band_leak_ratio": report.band_leak_ratio,
        "component_pixels": None if outside is None else float(outside.largest_component_pixels),
        "component_fraction": None if outside is None else outside.largest_component_fraction,
        "delta_e_mean": None if outside is None else outside.delta_e_mean,
        "delta_e_p95": None if outside is None else outside.delta_e_p95,
        "local_delta_e": None if outside is None else outside.max_local_delta_e,
        "tile_delta_e_p95": None if tiles is None else tiles.max_delta_e_p95,
        "tile_leak_ratio": None if tiles is None else tiles.max_leak_ratio,
        "edge_ssim": None if structure is None else structure.edge_ssim,
        "edge_dice": None if structure is None else structure.edge_dice,
        "structural_component_pixels": None
        if structure is None
        else float(structure.largest_structural_component_pixels),
        "structural_component_fraction": None
        if structure is None
        else structure.largest_structural_component_fraction,
        "protected_leak_ratio": None if protected is None else protected.leak_ratio,
        "protected_component_pixels": None
        if protected is None
        else float(protected.largest_component_pixels),
        "protected_delta_e_mean": None if protected is None else protected.delta_e_mean,
        "protected_delta_e_p95": None if protected is None else protected.delta_e_p95,
        "protected_local_delta_e": None if protected is None else protected.max_local_delta_e,
        "seam_excess_mean": None if seam is None else seam.excess_mean,
        "seam_excess_p95": None if seam is None else seam.excess_p95,
        # The tone limit applies to the worst of the ring and its judged cells.
        "seam_tone_step": None
        if seam is None or seam.tone_step_ring is None
        else max(seam.tone_step_ring, seam.tone_step_cell_max or 0.0),
    }


def _seed(*parts: str) -> np.random.Generator:
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).digest()
    return np.random.default_rng(int.from_bytes(digest[:8], "big"))


def _box_sums(values: Int64Array, side: int) -> Int64Array:
    """Sums of every side x side window, indexed by its top-left corner."""

    integral = np.zeros((values.shape[0] + 1, values.shape[1] + 1), dtype=np.int64)
    np.cumsum(
        np.cumsum(values, axis=0, dtype=np.int64), axis=1, dtype=np.int64, out=integral[1:, 1:]
    )
    result: Int64Array = (
        integral[side:, side:]
        - integral[:-side, side:]
        - integral[side:, :-side]
        + integral[:-side, :-side]
    )
    return result


def dilate(mask: BoolArray, radius: int) -> BoolArray:
    """Square dilation by ``radius`` pixels (outside the frame is never set)."""

    if radius <= 0:
        return mask.copy()
    size = 2 * radius + 1
    padded = np.pad(mask.astype(np.int64), radius)
    result: BoolArray = _box_sums(padded, size) > 0
    return result


def _luma(rgb: UInt8Array) -> Int64Array:
    weights = np.array([299, 587, 114], dtype=np.int64)
    result: Int64Array = (rgb.astype(np.int64) @ weights) // 1000
    return result


def _contrast(rgb: UInt8Array, side: int) -> FloatArray:
    """How much each box's core stands out from its border ring (max over channels).

    The core is the central ``side // 2`` square; the ring is the box's outer band of
    width ``side // 8``. A high value marks an object distinct from its surroundings,
    which an inpaint of the box (``coons_fill``) visibly removes.
    """

    core_side = max(1, side // 2)
    core_offset = (side - core_side) // 2
    ring_width = max(1, side // 8)
    inner_side = side - 2 * ring_width
    rows = rgb.shape[0] - side + 1
    cols = rgb.shape[1] - side + 1
    ring_count = side * side - max(0, inner_side) ** 2
    result = np.zeros((rows, cols), dtype=np.float64)
    for channel in range(3):
        values = rgb[..., channel].astype(np.int64)
        outer = _box_sums(values, side)
        inner = (
            _box_sums(values, inner_side)[
                ring_width : ring_width + rows, ring_width : ring_width + cols
            ]
            if inner_side > 0
            else 0
        )
        core = _box_sums(values, core_side)[
            core_offset : core_offset + rows, core_offset : core_offset + cols
        ]
        difference = np.abs(
            core.astype(np.float64) / (core_side * core_side)
            - (outer - inner).astype(np.float64) / ring_count
        )
        np.maximum(result, difference, out=result)
    return result


def select_box(
    rgb: UInt8Array,
    forbidden: BoolArray,
    side: int,
    mode: Literal["max", "min", "median", "contrast"],
) -> tuple[int, int] | None:
    """Top-left (x, y) of an allowed side x side box.

    ``max``, ``min`` and ``median`` rank boxes by gradient energy; ``contrast`` picks the
    box whose core stands out most from its border (an object). A box is allowed when it
    lies ``PLACEMENT_MARGIN_PX`` inside the frame and touches no forbidden pixel. Ties
    resolve to the first position in raster order.
    """

    height, width = forbidden.shape
    margin = PLACEMENT_MARGIN_PX
    if side <= 0 or side + 2 * margin > min(height, width):
        return None
    if mode == "contrast":
        energy: Int64Array | FloatArray = _contrast(rgb, side)
    else:
        luma = _luma(rgb)
        gradient = np.zeros((height, width), dtype=np.int64)
        gradient[:, 1:] += np.abs(np.diff(luma, axis=1))
        gradient[1:, :] += np.abs(np.diff(luma, axis=0))
        energy = _box_sums(gradient, side)
    blocked = _box_sums(forbidden.astype(np.int64), side) > 0
    stride = max(1, side // 4)
    rows = np.arange(margin, height - side - margin + 1, stride)
    cols = np.arange(margin, width - side - margin + 1, stride)
    grid_energy = energy[np.ix_(rows, cols)]
    allowed = ~blocked[np.ix_(rows, cols)]
    positions = np.flatnonzero(allowed)
    if positions.size == 0:
        return None
    values = grid_energy.reshape(-1)[positions]
    if mode in ("max", "contrast"):
        chosen = positions[int(np.argmax(values))]
    elif mode == "min":
        chosen = positions[int(np.argmin(values))]
    else:
        order = np.argsort(values, kind="stable")
        chosen = positions[int(order[order.size // 2])]
    row, col = divmod(int(chosen), cols.size)
    return int(cols[col]), int(rows[row])


def translate(image: UInt8Array, dx: int, dy: int) -> UInt8Array:
    """Move content by (dx, dy) pixels, replicating the edge into the uncovered border."""

    height, width = image.shape[:2]
    pad_y, pad_x = abs(dy), abs(dx)
    padded = np.pad(image, ((pad_y, pad_y), (pad_x, pad_x), (0, 0)), mode="edge")
    top, left = pad_y - dy, pad_x - dx
    result: UInt8Array = padded[top : top + height, left : left + width].copy()
    return result


def apply_gamma(image: UInt8Array, gamma: float) -> UInt8Array:
    table = np.rint(255.0 * (np.arange(256, dtype=np.float64) / 255.0) ** gamma)
    lut = np.clip(table, 0, 255).astype(np.uint8)
    result: UInt8Array = lut[image]
    return result


def add_noise(image: UInt8Array, sigma: float, rng: np.random.Generator) -> UInt8Array:
    noisy = image.astype(np.float64) + rng.normal(0.0, sigma, size=image.shape)
    result: UInt8Array = np.clip(np.rint(noisy), 0, 255).astype(np.uint8)
    return result


def jpeg_roundtrip(image: UInt8Array, quality: int) -> UInt8Array:
    buffer = io.BytesIO()
    Image.fromarray(image, mode="RGB").save(buffer, format="JPEG", quality=quality)
    buffer.seek(0)
    with Image.open(buffer) as decoded:
        result: UInt8Array = np.asarray(decoded.convert("RGB"), dtype=np.uint8).copy()
    return result


def vae_like_blur(image: UInt8Array, rng: np.random.Generator) -> UInt8Array:
    """Halve and restore the resolution (Lanczos), then add sigma-1 noise."""

    height, width = image.shape[:2]
    picture = Image.fromarray(image, mode="RGB")
    small = picture.resize((max(1, width // 2), max(1, height // 2)), Image.Resampling.LANCZOS)
    restored = np.asarray(small.resize((width, height), Image.Resampling.LANCZOS), dtype=np.uint8)
    return add_noise(restored, 1.0, rng)


def compound_regeneration(image: UInt8Array, rng: np.random.Generator) -> UInt8Array:
    """The benign floor every defect sits on: JPEG, gamma, VAE-like blur and noise."""

    degraded = apply_gamma(jpeg_roundtrip(image, COMPOUND_JPEG_QUALITY), COMPOUND_GAMMA)
    return add_noise(vae_like_blur(degraded, rng), COMPOUND_NOISE_SIGMA, rng)


def rotate_hue(image: UInt8Array, degrees: float) -> UInt8Array:
    """Rotate chroma about the luma axis in YIQ coordinates (luma is kept)."""

    yiq = image.astype(np.float64) @ _YIQ.T
    angle = math.radians(degrees)
    cosine, sine = math.cos(angle), math.sin(angle)
    i_axis = yiq[..., 1] * cosine - yiq[..., 2] * sine
    q_axis = yiq[..., 1] * sine + yiq[..., 2] * cosine
    rotated = np.stack([yiq[..., 0], i_axis, q_axis], axis=-1) @ _YIQ_INVERSE.T
    result: UInt8Array = np.clip(np.rint(rotated), 0, 255).astype(np.uint8)
    return result


def tint(image: UInt8Array, i_shift: float, q_shift: float) -> UInt8Array:
    """Offset the YIQ chroma axes by fixed 8-bit amounts (luma is kept up to clipping)."""

    yiq = image.astype(np.float64) @ _YIQ.T
    yiq[..., 1] += i_shift
    yiq[..., 2] += q_shift
    shifted = yiq @ _YIQ_INVERSE.T
    result: UInt8Array = np.clip(np.rint(shifted), 0, 255).astype(np.uint8)
    return result


def scale_channels(image: UInt8Array, gains: tuple[float, float, float]) -> UInt8Array:
    scaled = image.astype(np.float64) * np.asarray(gains, dtype=np.float64)
    result: UInt8Array = np.clip(np.rint(scaled), 0, 255).astype(np.uint8)
    return result


def desaturate(image: UInt8Array, saturation: float) -> UInt8Array:
    values = image.astype(np.float64)
    luma = (values @ _YIQ[0])[..., None]
    result: UInt8Array = np.clip(np.rint(luma + saturation * (values - luma)), 0, 255).astype(
        np.uint8
    )
    return result


def coons_fill(image: UInt8Array, x0: int, y0: int, side: int) -> UInt8Array:
    """Erase a box by bilinearly blending its four borders (a simple inpaint)."""

    patch = image[y0 : y0 + side, x0 : x0 + side].astype(np.float64)
    v = np.linspace(0.0, 1.0, side)[:, None, None]
    u = np.linspace(0.0, 1.0, side)[None, :, None]
    vertical = (1.0 - v) * patch[0][None] + v * patch[-1][None]
    horizontal = (1.0 - u) * patch[:, 0][:, None] + u * patch[:, -1][:, None]
    corners = (
        (1.0 - u) * (1.0 - v) * patch[0, 0]
        + u * (1.0 - v) * patch[0, -1]
        + (1.0 - u) * v * patch[-1, 0]
        + u * v * patch[-1, -1]
    )
    filled = image.copy()
    filled[y0 : y0 + side, x0 : x0 + side] = np.clip(
        np.rint(vertical + horizontal - corners), 0, 255
    ).astype(np.uint8)
    return filled


def scramble_blocks(
    image: UInt8Array, x0: int, y0: int, side: int, rng: np.random.Generator
) -> UInt8Array:
    """Permute the ``SCRAMBLE_BLOCK_PX`` blocks of a box (a text-patch scramble)."""

    block = SCRAMBLE_BLOCK_PX
    count = side // block
    if count < 2:
        raise CalibrationError("a scramble box needs at least two blocks per side")
    span = count * block
    patch = image[y0 : y0 + span, x0 : x0 + span]
    blocks = (
        patch.reshape(count, block, count, block, 3).swapaxes(1, 2).reshape(-1, block, block, 3)
    )
    order = rng.permutation(blocks.shape[0])
    if np.array_equal(order, np.arange(order.size)):
        order = np.roll(order, 1)
    shuffled = blocks[order].reshape(count, count, block, block, 3).swapaxes(1, 2)
    result = image.copy()
    result[y0 : y0 + span, x0 : x0 + span] = shuffled.reshape(span, span, 3)
    return result


def edit_inside(source: UInt8Array, support: BoolArray, halo_px: int = 0) -> UInt8Array:
    """A stand-in edit: rotate the channels inside the support.

    ``halo_px`` > 0 also half-blends the edit into that many pixels outside the support
    (the native-halo probe); a known-good edit changes only the support.
    """

    rotated = source[..., [1, 2, 0]]
    edited = source.copy()
    edited[support] = rotated[support]
    if halo_px > 0:
        halo = dilate(support, halo_px) & ~support
        blended = (source[halo].astype(np.uint16) + rotated[halo].astype(np.uint16)) // 2
        edited[halo] = blended.astype(np.uint8)
    return edited


def defect_magnitude(base: UInt8Array, defective: UInt8Array, region: BoolArray) -> float:
    """Mean CIEDE2000 between ``base`` and ``defective`` inside ``region``.

    Averaged in fixed-size chunks with an exact float sum, so the value is independent of
    the chunking and memory stays bounded. An empty region has magnitude 0.
    """

    first = base[region]
    second = defective[region]
    if first.shape[0] == 0:
        return 0.0
    partial: list[float] = []
    for start in range(0, first.shape[0], MAGNITUDE_CHUNK_PIXELS):
        stop = start + MAGNITUDE_CHUNK_PIXELS
        partial.extend(delta_e00_rgb(first[start:stop], second[start:stop]).tolist())
    return round(math.fsum(partial) / len(partial), 6)


def composite(source: UInt8Array, raw: UInt8Array, mask: BoolArray) -> UInt8Array:
    result: UInt8Array = np.where(mask[..., None], raw, source)
    return result


def box_mask(shape: tuple[int, int], x0: int, y0: int, side: int) -> BoolArray:
    mask = np.zeros(shape, dtype=np.bool_)
    mask[y0 : y0 + side, x0 : x0 + side] = True
    return mask


def _side(long_side: int, fraction: float) -> int:
    return max(MIN_DEFECT_SIDE_PX, round(long_side * fraction))


def _resize_to(image: UInt8Array, width: int, height: int) -> UInt8Array:
    picture = Image.fromarray(image, mode="RGB").resize((width, height), Image.Resampling.LANCZOS)
    result: UInt8Array = np.asarray(picture, dtype=np.uint8).copy()
    return result


def _box_blur(image: UInt8Array, radius: int) -> UInt8Array:
    picture = Image.fromarray(image, mode="RGB").filter(ImageFilter.BoxBlur(radius))
    result: UInt8Array = np.asarray(picture, dtype=np.uint8).copy()
    return result


SampleOrSkip = CalibrationSample | SkippedSample


def _defect(
    scope: Scope,
    generator: str,
    item: CalibrationSource,
    base: UInt8Array,
    candidate: UInt8Array,
    region: BoolArray,
    support: BoolArray | None,
    protected: tuple[BoolArray, ...] = (),
    seam: SeamInput | None = None,
    *,
    probe: bool = False,
    magnitude_of: tuple[UInt8Array, UInt8Array] | None = None,
) -> CalibrationSample:
    """A content defect, decisive only when visible (and not a probe).

    The magnitude compares ``candidate`` with ``base`` inside ``region`` unless
    ``magnitude_of`` names another (base, defective) pair, as for a seam raw.
    """

    first, second = magnitude_of if magnitude_of is not None else (base, candidate)
    magnitude = defect_magnitude(first, second, region)
    return CalibrationSample(
        scope,
        "bad",
        generator,
        item.name,
        not probe and magnitude >= VISIBLE_DELTA_E,
        item.rgb,
        candidate,
        support,
        protected,
        seam,
        magnitude,
    )


def iter_synthetic_samples(
    sources: Sequence[CalibrationSource],
    common: BoundedDriftCommonSettings,
    seam_geometry: BoundedDriftSeamGeometry,
) -> Iterator[SampleOrSkip]:
    """Yield every synthetic sample lazily (each holds full-size arrays)."""

    for position, item in enumerate(sources):
        foreign = sources[(position + 1) % len(sources)]
        yield from _global_samples(item, foreign)
        if not item.supports:
            yield SkippedSample("local", "*", item.name, "no paired support mask")
            continue
        support = item.supports[0]
        yield from _local_samples(item, foreign, support, common)
        yield from _seam_samples(item, support, seam_geometry)


def _good_degradations(image: UInt8Array, name: str) -> Iterator[tuple[str, UInt8Array]]:
    yield f"jpeg_q{JPEG_QUALITY}", jpeg_roundtrip(image, JPEG_QUALITY)
    yield "noise_sigma2", add_noise(image, NOISE_SIGMA, _seed(name, "noise"))
    for gamma in GAMMAS:
        yield f"gamma_{gamma}", apply_gamma(image, gamma)
    yield "shift_1px", translate(image, *GOOD_SHIFT)
    yield "vae_like_blur", vae_like_blur(image, _seed(name, "vae"))
    yield "compound_regen", compound_regeneration(image, _seed(name, "compound"))


def _local_samples(
    item: CalibrationSource,
    foreign: CalibrationSource,
    support: BoolArray,
    common: BoundedDriftCommonSettings,
) -> Iterator[SampleOrSkip]:
    source = item.rgb
    height, width = support.shape
    long_side = max(height, width)
    edited = edit_inside(source, support)
    forbidden = dilate(support, PLACEMENT_MARGIN_PX + common.boundary_band_px)
    # A protected region guards a distinct object, as a user would choose it.
    protected_side = _side(long_side, PROTECTED_SIDE_FRACTION)
    protected_at = select_box(source, forbidden, protected_side, "contrast")
    protected = (
        ()
        if protected_at is None
        else (box_mask((height, width), protected_at[0], protected_at[1], protected_side),)
    )
    for generator, candidate in _good_degradations(edited, item.name):
        yield CalibrationSample(
            "local", "good", generator, item.name, True, source, candidate, support, protected
        )

    base = compound_regeneration(edited, _seed(item.name, "compound"))
    # The native-halo probe: the same regeneration of an edit that bleeds outside the
    # support. Whether that is acceptable is the boundary band's question, so it is
    # reported and never sets a threshold.
    halo_edit = edit_inside(source, support, NATIVE_HALO_PX)
    halo = dilate(support, NATIVE_HALO_PX) & ~support
    yield _defect(
        "local",
        f"native_halo_{NATIVE_HALO_PX}px",
        item,
        base,
        compound_regeneration(halo_edit, _seed(item.name, "compound")),
        halo,
        support,
        probe=True,
    )
    side = _side(long_side, OBJECT_SIDE_FRACTION)
    deletion_at = select_box(source, forbidden, side, "contrast")
    if deletion_at is None:
        yield SkippedSample("local", "object_deletion", item.name, "no allowed placement")
    else:
        yield _defect(
            "local",
            "object_deletion",
            item,
            base,
            coons_fill(base, deletion_at[0], deletion_at[1], side),
            box_mask((height, width), deletion_at[0], deletion_at[1], side),
            support,
        )
    for fraction in FLOOR_PROBE_SIDE_FRACTIONS:
        probe_side = _side(long_side, fraction)
        probe_at = select_box(source, forbidden, probe_side, "contrast")
        generator = f"object_deletion_floor_{probe_side}px"
        if probe_at is None:
            yield SkippedSample("local", generator, item.name, "no allowed placement")
            continue
        yield _defect(
            "local",
            generator,
            item,
            base,
            coons_fill(base, probe_at[0], probe_at[1], probe_side),
            box_mask((height, width), probe_at[0], probe_at[1], probe_side),
            support,
            probe=True,
        )
    paste_at = select_box(source, forbidden, side, "min")
    donor_side = min(side, *foreign.rgb.shape[:2])
    donor_at = select_box(
        foreign.rgb, np.zeros(foreign.rgb.shape[:2], dtype=np.bool_), donor_side, "max"
    )
    if paste_at is None or donor_at is None or donor_side != side:
        yield SkippedSample("local", "foreign_patch", item.name, "no allowed placement")
    else:
        pasted = base.copy()
        pasted[paste_at[1] : paste_at[1] + side, paste_at[0] : paste_at[0] + side] = foreign.rgb[
            donor_at[1] : donor_at[1] + side, donor_at[0] : donor_at[0] + side
        ]
        yield _defect(
            "local",
            "foreign_patch",
            item,
            base,
            pasted,
            box_mask((height, width), paste_at[0], paste_at[1], side),
            support,
        )
    recolour_region = _far_half(support, forbidden)
    yield _defect(
        "local",
        "background_recolour",
        item,
        base,
        np.where(recolour_region[..., None], rotate_hue(base, RECOLOUR_HUE_DEGREES), base),
        recolour_region,
        support,
    )
    scramble_side = max(2 * SCRAMBLE_BLOCK_PX, 2 * side - (2 * side) % SCRAMBLE_BLOCK_PX)
    scramble_at = select_box(source, forbidden, scramble_side, "max")
    if scramble_at is None:
        yield SkippedSample("local", "patch_scramble", item.name, "no allowed placement")
    else:
        yield _defect(
            "local",
            "patch_scramble",
            item,
            base,
            scramble_blocks(
                base, scramble_at[0], scramble_at[1], scramble_side, _seed(item.name, "scramble")
            ),
            box_mask((height, width), scramble_at[0], scramble_at[1], scramble_side),
            support,
        )
    # A geometric defect is decisive by definition (the brief lists the 3 px shift).
    yield CalibrationSample(
        "local", "bad", "shift_3px", item.name, True, source, translate(base, *BAD_SHIFT), support
    )
    if not protected:
        yield SkippedSample("protected", "*", item.name, "no allowed protected placement")
        return
    region = protected[0]
    yield _defect(
        "protected",
        "protected_recolour",
        item,
        base,
        np.where(region[..., None], tint(base, 0.0, PROTECTED_TINT_Q), base),
        region,
        support,
        protected,
    )
    defect_side = _side(long_side, PROTECTED_DEFECT_SIDE_FRACTION)
    # The deleted object lies inside the protected region.
    defect_at = select_box(source, ~region, defect_side, "contrast")
    if defect_at is None:
        yield SkippedSample("protected", "protected_deletion", item.name, "no allowed placement")
        return
    yield _defect(
        "protected",
        "protected_deletion",
        item,
        base,
        coons_fill(base, defect_at[0], defect_at[1], defect_side),
        box_mask((height, width), defect_at[0], defect_at[1], defect_side),
        support,
        protected,
    )


def _far_half(support: BoolArray, forbidden: BoolArray) -> BoolArray:
    """The allowed pixels of the half-frame with the least support (the recolour area)."""

    height, width = support.shape
    halves = {
        "left": (slice(0, height), slice(0, width // 2)),
        "right": (slice(0, height), slice(width // 2, width)),
        "top": (slice(0, height // 2), slice(0, width)),
        "bottom": (slice(height // 2, height), slice(0, width)),
    }
    name = min(halves, key=lambda key: (int(np.count_nonzero(support[halves[key]])), key))
    region = np.zeros_like(support)
    region[halves[name]] = True
    region &= ~forbidden
    return region


def _seam_samples(
    item: CalibrationSource, support: BoolArray, seam_geometry: BoundedDriftSeamGeometry
) -> Iterator[SampleOrSkip]:
    """Composite finals in two mask geometries (pre-registered for run 3).

    * Dilated (``seam_*``): the composite mask is the support dilated by
      ``SEAM_MASK_MARGIN_PX`` and the stand-in edit stays inside the support, so the raw
      continues the source across the mask boundary. Its defects are decisive when
      visible.
    * Tight (``seam_tight_*``, run 2's geometry): the composite mask is the support, so
      the edit's own edge lies on the boundary. Its clean composites are decisive
      known-goods, because production masks are tight (``mask_dilation_px: 0``). Its
      defects are probes: a whole-raw change there also changes the edit next to the
      original background, which is not necessarily a seam.

    Each defect changes the whole raw. Its magnitude is the mean CIEDE2000 between the
    edited and the defective image (before regeneration) in the inner seam band. The
    outer side is the unchanged source, so this is the step the defect adds across the
    boundary. The tight geometry keeps run 2's seeds.
    """

    source = item.rgb
    edited = edit_inside(source, support)
    stepped = np.clip(edited.astype(np.int16) + SEAM_STEP, 0, 255).astype(np.uint8)
    defects = (
        ("blurred_raw", _box_blur(edited, SEAM_BLUR_PX)),
        ("offset", translate(edited, *SEAM_OFFSET)),
        ("brightness_step", stepped),
        ("colour_cast", tint(edited, 0.0, SEAM_TINT_Q)),
    )
    geometries = (
        ("seam_", "seam-dilated", dilate(support, SEAM_MASK_MARGIN_PX), False),
        ("seam_tight_", "seam", support, True),
    )
    for prefix, seed, mask, probe in geometries:
        inner_band = mask & dilate(~mask, seam_geometry.seam_band_px)
        goods = (
            ("clean_regen", compound_regeneration(edited, _seed(item.name, seed))),
            (f"clean_jpeg_q{JPEG_QUALITY}", jpeg_roundtrip(edited, JPEG_QUALITY)),
            ("clean_noise", add_noise(edited, NOISE_SIGMA, _seed(item.name, f"{seed}-n"))),
        )
        for name, raw in goods:
            yield CalibrationSample(
                "seam",
                "good",
                prefix + name,
                item.name,
                True,
                source,
                composite(source, raw, mask),
                mask,
                (),
                SeamInput(raw_rgb=raw, composite_mask=mask),
            )
        rng = _seed(item.name, f"{seed}-bad")
        for name, defective in defects:
            raw = compound_regeneration(defective, rng)
            final = composite(source, raw, mask)
            yield _defect(
                "seam",
                prefix + name,
                item,
                final,
                final,
                inner_band,
                mask,
                (),
                SeamInput(raw_rgb=raw, composite_mask=mask),
                probe=probe,
                magnitude_of=(edited, defective),
            )


def _global_samples(item: CalibrationSource, foreign: CalibrationSource) -> Iterator[SampleOrSkip]:
    source = item.rgb
    height, width = source.shape[:2]
    warm = scale_channels(apply_gamma(source, WARM_GAMMA), WARM_GAINS)
    base = compound_regeneration(warm, _seed(item.name, "g-warm-compound"))
    goods = (
        ("relight_warm", warm),
        (
            "soften_desaturate",
            desaturate(vae_like_blur(source, _seed(item.name, "soft")), SOFTEN_SATURATION),
        ),
        ("compound_regen", compound_regeneration(source, _seed(item.name, "g-compound"))),
        ("relight_warm_regen", base),
    )
    for generator, candidate in goods:
        yield CalibrationSample(
            "global", "good", generator, item.name, True, source, candidate, None
        )
    # The envelope probe: a heavy relight that pushes dark edges below the edge
    # threshold. Triage 2 sends such an edit to NEEDS_REVIEW, so it is reported only.
    dusk = scale_channels(apply_gamma(source, DUSK_GAMMA), DUSK_GAINS)
    yield CalibrationSample("global", "good", "relight_dusk", item.name, False, source, dusk, None)
    nothing = np.zeros((height, width), dtype=np.bool_)
    side = _side(max(height, width), GLOBAL_OBJECT_SIDE_FRACTION)
    deletion_at = select_box(source, nothing, side, "contrast")
    if deletion_at is None:
        yield SkippedSample("global", "object_deletion", item.name, "no allowed placement")
    else:
        yield _defect(
            "global",
            "object_deletion",
            item,
            base,
            coons_fill(base, deletion_at[0], deletion_at[1], side),
            box_mask((height, width), deletion_at[0], deletion_at[1], side),
            None,
        )
    paste_at = select_box(source, nothing, side, "min")
    donor_at = select_box(foreign.rgb, np.zeros(foreign.rgb.shape[:2], dtype=np.bool_), side, "max")
    if paste_at is None or donor_at is None:
        yield SkippedSample("global", "foreign_patch", item.name, "no allowed placement")
    else:
        pasted = base.copy()
        pasted[paste_at[1] : paste_at[1] + side, paste_at[0] : paste_at[0] + side] = foreign.rgb[
            donor_at[1] : donor_at[1] + side, donor_at[0] : donor_at[0] + side
        ]
        yield _defect(
            "global",
            "foreign_patch",
            item,
            base,
            pasted,
            box_mask((height, width), paste_at[0], paste_at[1], side),
            None,
        )
    replacement = scale_channels(
        apply_gamma(_resize_to(foreign.rgb, width, height), WARM_GAMMA), WARM_GAINS
    )
    yield _defect(
        "global",
        "scene_replacement",
        item,
        base,
        replacement,
        np.ones((height, width), dtype=np.bool_),
        None,
    )
    yield CalibrationSample(
        "global", "bad", "shift_3px", item.name, True, source, translate(base, *BAD_SHIFT), None
    )


def measure_samples(
    samples: Iterable[SampleOrSkip],
    settings: BoundedDriftSettings,
    *,
    skipped: list[SkippedSample],
    progress: Callable[[str], None] | None = None,
) -> list[SampleResult]:
    """Measure each sample and keep only its metrics; skipped samples are collected."""

    results: list[SampleResult] = []
    for sample in samples:
        if isinstance(sample, SkippedSample):
            skipped.append(sample)
            continue
        report = measure_bounded_drift(
            sample.source,
            sample.candidate,
            support=sample.support,
            global_edit=sample.support is None,
            protected=list(sample.protected),
            settings=settings,
            should_stop=lambda: False,
            seam=sample.seam,
        )
        results.append(
            SampleResult(
                scope=sample.scope,
                expected=sample.expected,
                generator=sample.generator,
                source_name=sample.source_name,
                decisive=sample.decisive,
                metrics=extract_metrics(report),
                violations=report.violations,
                unavailable=report.unavailable,
                verdict=report.verdict,
                magnitude=sample.magnitude,
            )
        )
        if progress is not None:
            progress(f"{sample.scope}/{sample.expected}/{sample.generator}/{sample.source_name}")
    return results


def _feeds(result: SampleResult, scope: Scope) -> bool:
    # Probes never set a threshold.
    if not result.decisive:
        return False
    # Local known-good samples carry an untouched protected region, so they are also the
    # known-good set of the protected thresholds.
    if scope == "protected" and result.scope == "local" and result.expected == "good":
        return True
    return result.scope == scope


def _round_threshold(value: float, low: float, high: float) -> float:
    """``value`` to SIGNIFICANT_DIGITS digits when that keeps it inside [low, high)."""

    if value == 0.0:
        return 0.0
    digits = SIGNIFICANT_DIGITS - 1 - math.floor(math.log10(abs(value)))
    rounded = round(value, digits)
    return rounded if low <= rounded < high else round(value, 6)


def derive_thresholds(
    results: Sequence[SampleResult],
    common: BoundedDriftCommonSettings,
    seam_geometry: BoundedDriftSeamGeometry,
) -> tuple[BoundedDriftSettings, list[dict[str, Any]]]:
    """Place every threshold between the good and bad distributions of its metric."""

    sections: dict[str, dict[str, float | int]] = {
        "local": {},
        "global_edit": {},
        "protected": {},
        "seam": dict(seam_geometry.model_dump()),
    }
    derivation: list[dict[str, Any]] = []
    for spec in THRESHOLD_FIELDS:
        good: list[float] = []
        bad: list[float] = []
        for result in results:
            if not _feeds(result, spec.scope):
                continue
            value = result.metrics.get(spec.metric)
            if value is None:
                continue
            if result.expected == "good":
                good.append(value)
            elif result.scope == spec.scope:
                bad.append(value)
        if not good:
            raise CalibrationError(f"no known-good value for {spec.section}.{spec.field}")
        value, record = _place(spec, good, bad)
        sections[spec.section][spec.field] = value
        derivation.append(record)
    settings = BoundedDriftSettings.model_validate({"common": common.model_dump(), **sections})
    return settings, derivation


def _place(
    spec: FieldSpec, good: list[float], bad: list[float]
) -> tuple[float | int, dict[str, Any]]:
    """The threshold: the good-side bound, or halfway to the nearest bad beyond it.

    The bound keeps ``NON_SEPARATING_HEADROOM`` over the worst good value, so a bad value
    just past the worst good never pins the limit there; such a bad is reported as
    inside the margin and must be detected by another metric.
    """

    if spec.direction == "max":
        worst = max(good)
        bound = worst * NON_SEPARATING_HEADROOM + spec.step
        beyond = [value for value in bad if value > bound]
        nearest = min(beyond) if beyond else None
        within = sum(1 for value in bad if worst < value <= bound)
        raw = bound if nearest is None else max(bound, worst + (nearest - worst) / 2.0)
    else:
        worst = min(good)
        bound = worst - max(spec.step, (1.0 - worst) * (NON_SEPARATING_HEADROOM - 1.0))
        beyond = [value for value in bad if value < bound]
        nearest = max(beyond) if beyond else None
        within = sum(1 for value in bad if bound <= value < worst)
        raw = bound if nearest is None else min(bound, worst - (worst - nearest) / 2.0)
    basis = "headroom" if nearest is None else "bound" if raw == bound else "midpoint"
    value: float | int
    if spec.integer:
        value = math.floor(raw) if spec.direction == "max" else math.ceil(raw)
    elif spec.direction == "max":
        value = _round_threshold(raw, worst, math.inf if nearest is None else nearest)
    else:
        value = -_round_threshold(-raw, -worst, math.inf if nearest is None else -nearest)
    if value < spec.lower:
        value, basis = (int(spec.lower) if spec.integer else spec.lower), f"{basis}_clipped_low"
    elif value > spec.upper:
        value, basis = (int(spec.upper) if spec.integer else spec.upper), f"{basis}_clipped_high"
    return value, {
        "section": spec.section,
        "field": spec.field,
        "metric": spec.metric,
        "direction": spec.direction,
        "worst_good": worst,
        "good_side_bound": round(bound, 6),
        "nearest_bad": nearest,
        "good_count": len(good),
        "bad_count": len(bad),
        "separating_bad": len(beyond),
        "bad_within_margin": within,
        "value": value,
        "basis": basis,
    }


def separation_summary(results: Sequence[SampleResult]) -> dict[str, Any]:
    """Known-good samples must pass; each decisive bad must violate a limit of its scope.

    Probes are reported with their outcome only. A required defect without any decisive
    sample in its scope is a coverage gap: the run cannot show that it is detected.
    """

    good_failed: list[dict[str, Any]] = []
    bad_missed: list[dict[str, Any]] = []
    probes: list[dict[str, Any]] = []
    counts: dict[str, dict[str, int]] = {}
    covered: set[tuple[str, str]] = set()
    for result in results:
        tally = counts.setdefault(
            result.scope, {"good": 0, "good_passed": 0, "bad": 0, "bad_detected": 0}
        )
        label = {
            "scope": result.scope,
            "generator": result.generator,
            "source": result.source_name,
            "magnitude": result.magnitude,
            "violations": list(result.violations),
            "unavailable": list(result.unavailable),
        }
        detected = any(_DECISION_CODES[result.scope](code) for code in result.violations)
        if not result.decisive:
            probes.append(
                {
                    **label,
                    "expected": result.expected,
                    "passed": result.verdict == "passed",
                    "detected": detected,
                }
            )
            continue
        if result.expected == "good":
            tally["good"] += 1
            if result.verdict == "passed":
                tally["good_passed"] += 1
            else:
                good_failed.append(label)
            continue
        covered.add((result.scope, result.generator))
        tally["bad"] += 1
        if detected:
            tally["bad_detected"] += 1
        else:
            bad_missed.append(label)
    gaps = [
        {"scope": scope, "generator": generator}
        for scope, generators in REQUIRED_DEFECTS.items()
        for generator in generators
        if (scope, generator) not in covered
    ]
    overlap = bool(good_failed or bad_missed)
    return {
        "counts": counts,
        "good_failed": good_failed,
        "bad_missed": bad_missed,
        "probes": probes,
        "coverage_gaps": gaps,
        "overlap": overlap,
        "separated": not overlap and not gaps,
    }


@dataclass(frozen=True, slots=True)
class SyntheticCalibration:
    thresholds: BoundedDriftSettings
    derivation: list[dict[str, Any]]
    first_pass: list[SampleResult]
    second_pass: list[SampleResult]
    skipped: list[SkippedSample]
    separation: dict[str, Any]

    def as_json(self, sources: Sequence[CalibrationSource]) -> dict[str, Any]:
        return {
            "schema_version": CALIBRATION_SCHEMA_VERSION,
            "sources": [
                {
                    "name": item.name,
                    "width": int(item.rgb.shape[1]),
                    "height": int(item.rgb.shape[0]),
                    "supports": len(item.supports),
                }
                for item in sources
            ],
            "thresholds": self.thresholds.model_dump(mode="json"),
            "thresholds_sha256": self.thresholds.thresholds_sha256(),
            "derivation": self.derivation,
            "separation": self.separation,
            "skipped": [
                {
                    "scope": item.scope,
                    "generator": item.generator,
                    "source": item.source_name,
                    "reason": item.reason,
                }
                for item in self.skipped
            ],
            "samples": [item.as_json() for item in self.second_pass],
        }


def run_synthetic_calibration(
    sources: Sequence[CalibrationSource],
    common: BoundedDriftCommonSettings,
    seam_geometry: BoundedDriftSeamGeometry,
    *,
    progress: Callable[[str], None] | None = None,
) -> SyntheticCalibration:
    """Measure, derive the thresholds, then measure again with them (two passes)."""

    if not sources:
        raise CalibrationError("calibration needs at least one source image")
    skipped: list[SkippedSample] = []
    first = measure_samples(
        iter_synthetic_samples(sources, common, seam_geometry),
        permissive_settings(common, seam_geometry),
        skipped=skipped,
        progress=progress,
    )
    thresholds, derivation = derive_thresholds(first, common, seam_geometry)
    second = measure_samples(
        iter_synthetic_samples(sources, common, seam_geometry),
        thresholds,
        skipped=[],
        progress=progress,
    )
    return SyntheticCalibration(
        thresholds=thresholds,
        derivation=derivation,
        first_pass=first,
        second_pass=second,
        skipped=skipped,
        separation=separation_summary(second),
    )


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_verified(path: Path, expected_sha256: str) -> bytes:
    data = path.read_bytes()
    if _sha256(data) != expected_sha256:
        raise CalibrationError(f"digest mismatch for {path.name}")
    return data


def decode_rgb(data: bytes, *, max_image_pixels: int) -> UInt8Array:
    """Decode with the verifier's canonical rules (refuses any ambiguous interpretation)."""

    try:
        image = canonical_rgba8(data, max_image_pixels=max_image_pixels, role="source")
    except CompositeRefusalError as error:
        raise CalibrationError(f"image refused: {error}") from error
    result: UInt8Array = np.asarray(image.rgba.convert("RGB"), dtype=np.uint8).copy()
    return result


def decode_mask(data: bytes, *, width: int, height: int) -> BoolArray:
    try:
        validated = validate_mask_png(data, width=width, height=height)
    except MaskValidationError as error:
        raise CalibrationError(f"support mask refused: {error}") from error
    with Image.open(io.BytesIO(validated.png)) as decoded:
        decoded.load()
        result: BoolArray = np.asarray(decoded.convert("L"), dtype=np.uint8) == 255
    return result


def _object(value: object, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CalibrationError(f"{name} is not an object")
    return value


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise CalibrationError(f"{name} is not a non-empty string")
    return value


@dataclass(frozen=True, slots=True)
class StoredCandidate:
    """One stored editor candidate row, with every file it refers to verified by digest."""

    run: str
    row: str
    route: str
    strategy: str
    source_sha256: str
    source_path: Path
    raw_sha256: str
    raw_path: Path
    support_sha256: str | None
    support_path: Path | None
    composite_sha256: str | None
    composite_path: Path | None
    global_edit: bool


def _single(paths: list[Path], name: str) -> Path | None:
    if len(paths) > 1:
        raise CalibrationError(f"more than one {name}")
    return paths[0] if paths else None


def discover_candidates(run_root: Path) -> tuple[list[StoredCandidate], list[dict[str, str]]]:
    """Read a WP8-style run layout: ``candidates/<row>/`` plus ``store/artifacts``.

    Each row needs its final report and raw candidate; a local row also needs its support
    mask. Files are matched to the report by SHA-256; any mismatch skips the row.
    """

    run = run_root.name
    candidates_dir = run_root / "candidates"
    if not candidates_dir.is_dir():
        raise CalibrationError(f"{run} has no candidates directory")
    blobs: dict[str, Path] = {}
    for blob in sorted((run_root / "store" / "artifacts").glob("*/source_image-*.blob")):
        blobs.setdefault(blob.stem.removeprefix("source_image-"), blob)
    found: list[StoredCandidate] = []
    skipped: list[dict[str, str]] = []
    for row_dir in sorted(path for path in candidates_dir.iterdir() if path.is_dir()):
        row = row_dir.name
        try:
            found.append(_stored_candidate(run, row_dir, blobs))
        except CalibrationError as error:
            skipped.append({"run": run, "row": row, "reason": str(error)})
    return found, skipped


def _stored_candidate(run: str, row_dir: Path, blobs: Mapping[str, Path]) -> StoredCandidate:
    report_path = _single(sorted(row_dir.glob("final_report-*.json")), "final report")
    raw_path = _single(sorted(row_dir.glob("raw_candidate-*.png")), "raw candidate")
    if report_path is None or raw_path is None:
        raise CalibrationError("no final report or raw candidate")
    report = _object(json.loads(report_path.read_text(encoding="utf-8")), "final report")
    parts = row_dir.name.split("--")
    if len(parts) < 4:
        raise CalibrationError("row name does not name a route")
    technical = _object(report.get("technical_report"), "technical report")
    source_sha256 = _text(technical.get("source_sha256"), "source digest")
    raw_sha256 = _text(_object(report.get("candidate"), "candidate").get("sha256"), "raw digest")
    source_path = blobs.get(source_sha256)
    if source_path is None:
        raise CalibrationError("source blob not found")
    strategy = _text(report.get("preservation_strategy"), "preservation strategy")
    composite_record = report.get("composite")
    support_path = _single(sorted(row_dir.glob("support_mask-*.png")), "support mask")
    composite_path = _single(sorted(row_dir.glob("composite_candidate-*.png")), "composite")
    support_sha256 = composite_sha256 = None
    if composite_record is None:
        checks = technical.get("checks")
        global_edit = isinstance(checks, list) and any(
            isinstance(check, dict)
            and check.get("check_id") == TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES.value
            and check.get("status") == "not_applicable"
            and "global edit" in str(check.get("reason", ""))
            for check in checks
        )
        if not global_edit or support_path is not None or composite_path is not None:
            raise CalibrationError("a row without a composite is not an approved global edit")
    else:
        global_edit = False
        provenance = _object(_object(composite_record, "composite").get("provenance"), "provenance")
        support_sha256 = _text(provenance.get("support_mask_sha256"), "support digest")
        composite_sha256 = _text(provenance.get("final_sha256"), "composite digest")
        if support_path is None or composite_path is None:
            raise CalibrationError("a composite row lacks its support mask or composite")
        if _text(provenance.get("raw_candidate_sha256"), "raw digest") != raw_sha256:
            raise CalibrationError("composite provenance names another raw candidate")
    return StoredCandidate(
        run=run,
        row=row_dir.name,
        route=parts[3],
        strategy=strategy,
        source_sha256=source_sha256,
        source_path=source_path,
        raw_sha256=raw_sha256,
        raw_path=raw_path,
        support_sha256=support_sha256,
        support_path=support_path,
        composite_sha256=composite_sha256,
        composite_path=composite_path,
        global_edit=global_edit,
    )


def load_calibration_sources(
    candidates: Sequence[StoredCandidate], *, max_image_pixels: int
) -> list[CalibrationSource]:
    """Unique source images with their paired support masks (sorted by digest)."""

    supports: dict[str, dict[str, Path]] = {}
    paths: dict[str, Path] = {}
    for item in candidates:
        paths.setdefault(item.source_sha256, item.source_path)
        masks = supports.setdefault(item.source_sha256, {})
        if item.support_sha256 is not None and item.support_path is not None:
            masks.setdefault(item.support_sha256, item.support_path)
    sources: list[CalibrationSource] = []
    for digest in sorted(paths):
        rgb = decode_rgb(_read_verified(paths[digest], digest), max_image_pixels=max_image_pixels)
        height, width = rgb.shape[:2]
        decoded = tuple(
            decode_mask(_read_verified(path, mask_digest), width=width, height=height)
            for mask_digest, path in sorted(supports[digest].items())
        )
        sources.append(CalibrationSource(name=digest[:12], rgb=rgb, supports=decoded))
    return sources


@dataclass(frozen=True, slots=True)
class HeldOutResult:
    key: str
    route: str
    role: HeldOutRole
    label: Label
    label_source: str | None
    outcome: str
    evidence_class: str
    check_statuses: dict[str, str]
    violations: tuple[str, ...]
    unavailable: tuple[str, ...]
    metrics: dict[str, float | None]
    agrees: bool | None

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "route": self.route,
            "role": self.role,
            "label": self.label,
            "label_source": self.label_source,
            "outcome": self.outcome,
            "evidence_class": self.evidence_class,
            "check_statuses": self.check_statuses,
            "violations": list(self.violations),
            "unavailable": list(self.unavailable),
            "metrics": self.metrics,
            "agrees": self.agrees,
        }


def held_out_roles(item: StoredCandidate) -> tuple[HeldOutRole, ...]:
    """A global row is its raw; a local row is measured natively and as its composite."""

    if item.global_edit:
        return ("global_raw",)
    return ("native_raw", "composite_final")


def evaluate_held_out(
    candidates: Sequence[StoredCandidate],
    settings: BoundedDriftSettings,
    labels: Mapping[str, HeldOutLabel],
    *,
    max_image_pixels: int,
    max_candidate_bytes: int,
    progress: Callable[[str], None] | None = None,
) -> list[HeldOutResult]:
    """Run the real technical verifier in ``bounded_drift`` mode on each stored image.

    Identical inputs (same role and digests) are evaluated once. Agreement compares the
    outcome with the label: a good image must pass, a bad one must not.
    """

    results: list[HeldOutResult] = []
    seen: set[tuple[str, ...]] = set()
    for item in candidates:
        for role in held_out_roles(item):
            identity = (
                role,
                item.source_sha256,
                item.raw_sha256,
                item.support_sha256 or "",
                item.composite_sha256 or "",
            )
            if identity in seen:
                continue
            seen.add(identity)
            key = f"{item.run}/{item.row}/{role}"
            results.append(
                _evaluate_one(
                    item,
                    role,
                    key,
                    settings,
                    labels.get(key),
                    max_image_pixels=max_image_pixels,
                    max_candidate_bytes=max_candidate_bytes,
                )
            )
            if progress is not None:
                progress(key)
    return results


def _evaluate_one(
    item: StoredCandidate,
    role: HeldOutRole,
    key: str,
    settings: BoundedDriftSettings,
    label: HeldOutLabel | None,
    *,
    max_image_pixels: int,
    max_candidate_bytes: int,
) -> HeldOutResult:
    source = _read_verified(item.source_path, item.source_sha256)
    raw = _read_verified(item.raw_path, item.raw_sha256)
    support = (
        None
        if item.support_path is None or item.support_sha256 is None
        else _read_verified(item.support_path, item.support_sha256)
    )
    composite_final = role == "composite_final"
    if composite_final:
        assert item.composite_path is not None and item.composite_sha256 is not None
        candidate = _read_verified(item.composite_path, item.composite_sha256)
    else:
        candidate = raw
    with Image.open(io.BytesIO(source)) as header:
        width, height = header.size
    strategy = "deterministic_composite" if composite_final else "native_only"
    request = TechnicalVerificationRequest(
        source_bytes=source,
        candidate_bytes=candidate,
        expected_source_sha256=item.source_sha256,
        claimed_candidate_sha256=_sha256(candidate),
        claimed_candidate_media_type="image/png",
        expected_width=width,
        expected_height=height,
        max_candidate_bytes=max_candidate_bytes,
        max_image_pixels=max_image_pixels,
        support_mask_png=support,
        global_edit=role == "global_raw",
        preservation_mode="bounded_drift",
        bounded_drift=settings,
        route_profile_sha256=route_profile_sha256(
            route_id=item.route,
            strategy=strategy,
            technical={"calibration": "held-out"},
            thresholds_sha256=settings.thresholds_sha256(),
        ),
        seam_raw_candidate_bytes=raw if composite_final else None,
    )
    report = verify_raw_candidate(request)
    evidence = report.bounded_drift
    statuses = {
        check.check_id.value: check.status.value
        for check in report.checks
        if check.check_id
        in {
            TechnicalCheckId.BOUNDED_DRIFT,
            TechnicalCheckId.COMPOSITE_SEAM,
            TechnicalCheckId.CANDIDATE_FORMAT_PARITY,
            TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
        }
    }
    passed = report.outcome is TechnicalOutcome.PASSED
    return HeldOutResult(
        key=key,
        route=item.route,
        role=role,
        label="unlabelled" if label is None else label.label,
        label_source=None if label is None else label.source,
        outcome=report.outcome.value,
        evidence_class=report.preservation_evidence_class.value,
        check_statuses=statuses,
        violations=() if evidence is None else evidence.report.violations,
        unavailable=() if evidence is None else evidence.report.unavailable,
        metrics={} if evidence is None else extract_metrics(evidence.report),
        agrees=None if label is None else passed == (label.label == "good"),
    )


def agreement_summary(results: Sequence[HeldOutResult]) -> dict[str, dict[str, int]]:
    summary: dict[str, dict[str, int]] = {}
    for result in results:
        if result.agrees is None:
            continue
        tally = summary.setdefault(result.role, {"labelled": 0, "agreed": 0})
        tally["labelled"] += 1
        tally["agreed"] += int(result.agrees)
    return summary


def measure_noise_floor(
    candidates: Sequence[StoredCandidate],
    settings: BoundedDriftSettings,
    far_px: int,
    *,
    max_image_pixels: int,
) -> list[dict[str, Any]]:
    """Drift of each native raw candidate farther than ``far_px`` from its support."""

    if far_px < 0:
        raise CalibrationError("far_px must not be negative")
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in candidates:
        if item.global_edit or item.support_path is None or item.support_sha256 is None:
            continue
        identity = (item.source_sha256, item.raw_sha256, item.support_sha256)
        if identity in seen:
            continue
        seen.add(identity)
        source = decode_rgb(
            _read_verified(item.source_path, item.source_sha256), max_image_pixels=max_image_pixels
        )
        raw = decode_rgb(
            _read_verified(item.raw_path, item.raw_sha256), max_image_pixels=max_image_pixels
        )
        if raw.shape != source.shape:
            rows.append({"key": f"{item.run}/{item.row}", "route": item.route, "skipped": "canvas"})
            continue
        height, width = source.shape[:2]
        support = decode_mask(
            _read_verified(item.support_path, item.support_sha256), width=width, height=height
        )
        report = measure_bounded_drift(
            source,
            raw,
            support=dilate(support, far_px),
            global_edit=False,
            protected=[],
            settings=settings,
            should_stop=lambda: False,
        )
        rows.append(
            {
                "key": f"{item.run}/{item.row}",
                "route": item.route,
                "far_px": far_px,
                "verdict": report.verdict,
                "violations": list(report.violations),
                "metrics": extract_metrics(report),
            }
        )
    return rows

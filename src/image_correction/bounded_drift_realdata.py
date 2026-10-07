"""Real-data calibration preparation for bounded drift (R3-P attempt 3, decision 159b).

Two offline, CPU-only tools over stored editor candidates (read only):

1. ``diagnose_pair`` measures how an editor's raw output is displaced against its source:
   windowed phase correlation per tile with sub-pixel refinement by an upsampled DFT, a
   robust affine fit (translation and scale per axis) over the tiles away from the edit,
   and the far-field difference before and after removing the fitted translation.
   ``qwen21_condition_geometry`` gives the pinned Qwen-Image-2.1 condition canvas and
   the displacement a half-token RoPE hypothesis predicts. The attempt-3 measurement
   refuted that hypothesis (N057); the prediction stays in the report so the
   comparison is visible.
2. ``build_label_package`` turns the stored candidates into a per-group labelling sheet
   for the user: every image is referenced by path and bound by SHA-256, and items the
   attempt-2 held-out evaluation already measured are flagged so they never enter a
   future test split.

This is a diagnosis. Nothing here registers, warps or composites a delivered image, and
the technical verifier never imports this module: alignment must never hide drift
(CLAUDE.md section 10). The registered far-field residual is reported only to show how
much of a route's drift a declared registration step could explain.
"""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import numpy as np
import numpy.typing as npt

from image_correction.bounded_drift_calibration import (
    CalibrationError,
    HeldOutRole,
    StoredCandidate,
    decode_mask,
    decode_rgb,
    dilate,
    held_out_roles,
)

UInt8Array = npt.NDArray[np.uint8]
BoolArray = npt.NDArray[np.bool_]
FloatArray = npt.NDArray[np.float64]
ComplexArray = npt.NDArray[np.complex128]

DISPLACEMENT_SCHEMA_VERSION: Final = "bounded-drift-displacement-v1"
LABEL_PACKAGE_SCHEMA_VERSION: Final = "bounded-drift-label-package-v1"

# Method constants (protocol-bound for this diagnosis; N057 attempt 3 records them).
# Sub-pixel refinement evaluates the inverse DFT of the normalised cross-power spectrum on
# a 1/UPSAMPLE_FACTOR px grid within REFINE_HALF_WIDTH_PX of the integer peak (the
# matrix-multiply DFT of Guizar-Sicairos, Thurman and Fienup, Opt. Lett. 33(2), 2008).
UPSAMPLE_FACTOR: Final = 20
REFINE_HALF_WIDTH_PX: Final = 1.5
# Cross-power bins weaker than this fraction of the strongest bin carry no phase.
SPECTRUM_FLOOR: Final = 1e-9
# Robust fit: a tile is dropped when its residual exceeds the median residual plus
# ROBUST_SCALE robust sigmas (MAD x 1.4826), or MIN_GATE_PX if that is larger; at most
# FIT_ROUNDS refits, never below MIN_FIT_TILES tiles.
ROBUST_SCALE: Final = 3.0
MAD_TO_SIGMA: Final = 1.4826
MIN_GATE_PX: Final = 0.25
FIT_ROUNDS: Final = 3
MIN_FIT_TILES: Final = 4
MIN_TILE_PX: Final = 32
REPORT_DECIMALS: Final = 4

# Pinned Qwen-Image-2.1 geometry (artifact-bound: Diffusers e0118ade
# ``pipeline_qwenimage21.py``: ``vae_scale_factor = 16``, ``calculate_dimensions`` rounds
# to 32, and the target is floored to ``vae_scale_factor * 2``).
QWEN21_VAE_SCALE: Final = 16
QWEN21_DIMENSION_MULTIPLE: Final = 32

LABEL_VALUES: Final = ("good", "bad", "unsure")
CSV_COLUMNS: Final = (
    "item_id",
    "group",
    "case",
    "route",
    "role",
    "output_path",
    "output_sha256",
    "source_path",
    "source_sha256",
    "mask_path",
    "mask_sha256",
    "raw_path",
    "raw_sha256",
    "held_out_3_seen",
    "split",
    "label",
    "note",
)
LABEL_INSTRUCTIONS: Final = (
    "Judge preservation only, not whether the edit succeeded.",
    "For a local item, look outside the white area of the mask: label 'bad' if anything "
    "there changed in a way you would not accept (an object lost, added or moved, changed "
    "text, a visible seam, halo or ghost, a colour or texture change, or the whole picture "
    "shifted). Label 'good' if you would accept that area as unchanged.",
    "For a global item (no mask), ignore the intended lighting or colour change and judge "
    "whether the scene keeps its objects, layout and text.",
    "Use 'unsure' when you cannot decide; unsure items are left out of the calibration.",
)


@dataclass(frozen=True, slots=True)
class PhaseCorrelation:
    """Displacement ``(dx, dy)`` with ``moved(x) ~ reference(x - d)``, and its peak (0..1)."""

    dx: float
    dy: float
    peak: float


@dataclass(frozen=True, slots=True)
class TileShift:
    x: float
    y: float
    dx: float
    dy: float
    peak: float


@dataclass(frozen=True, slots=True)
class DisplacementFit:
    """Per-axis ``d = translation + (scale - 1) * (position - centre)`` over inlier tiles."""

    translation_x: float
    translation_y: float
    scale_x: float | None
    scale_y: float | None
    edge_displacement_px: float | None
    residual_rms_px: float
    tiles_used: int
    tiles_fitted: int


@dataclass(frozen=True, slots=True)
class DisplacementSettings:
    """Diagnosis geometry; the CLI exposes every field with a documented default."""

    tile_px: int
    stride_px: int
    min_peak: float
    exclude_margin_px: int
    far_px: int
    pixel_tolerance: int

    def __post_init__(self) -> None:
        if type(self.tile_px) is not int or self.tile_px < MIN_TILE_PX:
            raise ValueError(f"tile_px must be an int of at least {MIN_TILE_PX}")
        if type(self.stride_px) is not int or self.stride_px < 1:
            raise ValueError("stride_px must be a positive int")
        if not math.isfinite(self.min_peak) or not 0.0 < self.min_peak <= 1.0:
            raise ValueError("min_peak must lie in (0, 1]")
        for name in ("exclude_margin_px", "far_px"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative int")
        if type(self.pixel_tolerance) is not int or not 0 <= self.pixel_tolerance <= 255:
            raise ValueError("pixel_tolerance must be an int in 0..255")


@dataclass(frozen=True, slots=True)
class Qwen21ConditionGeometry:
    """Condition canvas of the pinned pipeline and a refuted half-token prediction.

    Half-token hypothesis (N057 attempt 3, refuted by measurement: at 2048 px it predicts
    -8 px on both axes, the stored raws show about -3 px in x and under 1.5 px in y):
    the pinned RoPE lays every image block on a zero-based
    token grid whose geometric centre is index -0.5 (even token count) or -1 (odd). If
    the transformer maps a condition token to the target by the token-count ratio about
    index 0, content moves by ``vae_scale * (centre_c * ratio - centre_t)`` per axis. With
    equal canvases (ratio 1, same parity) the prediction is 0.
    """

    condition_width: int
    condition_height: int
    target_width: int
    target_height: int
    half_token_dx: float
    half_token_dy: float

    @property
    def canvases_match(self) -> bool:
        return (self.condition_width, self.condition_height) == (
            self.target_width,
            self.target_height,
        )


def luma(rgb: UInt8Array) -> FloatArray:
    """Pillow's fixed-point ITU-R 601-2 luma (``L`` conversion), as float64."""

    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
        raise ValueError("luma needs an (H, W, 3) uint8 image")
    wide = rgb.astype(np.int64)
    value = (wide[..., 0] * 19595 + wide[..., 1] * 38470 + wide[..., 2] * 7471 + 0x8000) >> 16
    result: FloatArray = value.astype(np.float64)
    return result


def _signed(index: float, length: int) -> float:
    return index - length if index > length / 2 else index


def phase_correlation(reference: FloatArray, moved: FloatArray) -> PhaseCorrelation:
    """Windowed phase correlation, refined to ``1 / UPSAMPLE_FACTOR`` px.

    The tiles are mean-removed and Hann-windowed. The peak is the normalised correlation
    at the refined location: 1 for a pure circular shift, near 0 for unrelated content.
    A flat tile (no spectrum) returns a zero peak, so callers drop it.
    """

    if reference.shape != moved.shape or reference.ndim != 2:
        raise ValueError("phase correlation needs two 2-D arrays of one shape")
    height, width = reference.shape
    if min(height, width) < 8:
        raise ValueError("phase correlation needs at least 8 px per axis")
    window = np.outer(np.hanning(height), np.hanning(width))
    first = np.fft.fft2((reference - reference.mean()) * window)
    second = np.fft.fft2((moved - moved.mean()) * window)
    cross: ComplexArray = second * np.conj(first)
    magnitude = np.abs(cross)
    strongest = float(magnitude.max())
    if not math.isfinite(strongest) or strongest <= 0.0:
        return PhaseCorrelation(dx=0.0, dy=0.0, peak=0.0)
    normalised: ComplexArray = np.divide(
        cross,
        magnitude,
        out=np.zeros_like(cross),
        where=magnitude > strongest * SPECTRUM_FLOOR,
    )
    surface = np.fft.ifft2(normalised).real
    row, column = np.unravel_index(int(np.argmax(surface)), surface.shape)
    offsets = np.arange(
        -REFINE_HALF_WIDTH_PX * UPSAMPLE_FACTOR, REFINE_HALF_WIDTH_PX * UPSAMPLE_FACTOR + 1
    )
    offsets = offsets / UPSAMPLE_FACTOR
    rows = float(row) + offsets
    columns = float(column) + offsets
    row_kernel = np.exp(2j * np.pi * np.outer(rows, np.fft.fftfreq(height)))
    column_kernel = np.exp(2j * np.pi * np.outer(np.fft.fftfreq(width), columns))
    fine = (row_kernel @ normalised @ column_kernel).real / (height * width)
    fine_row, fine_column = np.unravel_index(int(np.argmax(fine)), fine.shape)
    return PhaseCorrelation(
        dx=_signed(float(columns[fine_column]) % width, width),
        dy=_signed(float(rows[fine_row]) % height, height),
        peak=float(fine[fine_row, fine_column]),
    )


def measure_tiles(
    reference: FloatArray,
    moved: FloatArray,
    *,
    excluded: BoolArray | None,
    settings: DisplacementSettings,
) -> tuple[list[TileShift], int]:
    """Phase-correlate every tile clear of ``excluded``; keep tiles at ``min_peak`` or above.

    Returns the confident tiles and the number of tiles measured.
    """

    if reference.shape != moved.shape:
        raise ValueError("reference and moved images differ in shape")
    if excluded is not None and excluded.shape != reference.shape:
        raise ValueError("the exclusion mask does not match the images")
    height, width = reference.shape
    tile = settings.tile_px
    if tile > min(height, width):
        raise ValueError("tile_px exceeds the image")
    tiles: list[TileShift] = []
    measured = 0
    for top in range(0, height - tile + 1, settings.stride_px):
        for left in range(0, width - tile + 1, settings.stride_px):
            if excluded is not None and bool(excluded[top : top + tile, left : left + tile].any()):
                continue
            measured += 1
            result = phase_correlation(
                reference[top : top + tile, left : left + tile],
                moved[top : top + tile, left : left + tile],
            )
            if result.peak >= settings.min_peak:
                tiles.append(
                    TileShift(
                        x=left + tile / 2,
                        y=top + tile / 2,
                        dx=result.dx,
                        dy=result.dy,
                        peak=result.peak,
                    )
                )
    return tiles, measured


def _axis_fit(
    positions: FloatArray, values: FloatArray, weights: FloatArray, centre: float
) -> tuple[float, float | None]:
    root = np.sqrt(weights)
    design = np.column_stack([np.ones_like(positions), positions - centre]) * root[:, None]
    solution, _, rank, _ = np.linalg.lstsq(design, values * root, rcond=None)
    if rank < 2:
        return float(np.average(values, weights=weights)), None
    return float(solution[0]), float(solution[1])


def fit_displacement(tiles: Sequence[TileShift], width: int, height: int) -> DisplacementFit | None:
    """Peak-weighted affine fit per axis with robust rejection; ``None`` below 4 tiles."""

    if len(tiles) < MIN_FIT_TILES:
        return None
    xs = np.array([item.x for item in tiles])
    ys = np.array([item.y for item in tiles])
    dxs = np.array([item.dx for item in tiles])
    dys = np.array([item.dy for item in tiles])
    weights = np.array([item.peak for item in tiles])
    keep = np.ones(len(tiles), dtype=bool)
    centre_x, centre_y = width / 2, height / 2

    def solve(mask: BoolArray) -> tuple[float, float | None, float, float | None]:
        tx, sx = _axis_fit(xs[mask], dxs[mask], weights[mask], centre_x)
        ty, sy = _axis_fit(ys[mask], dys[mask], weights[mask], centre_y)
        return tx, sx, ty, sy

    def residuals(fit: tuple[float, float | None, float, float | None]) -> FloatArray:
        tx, sx, ty, sy = fit
        rx = dxs - (tx + (sx or 0.0) * (xs - centre_x))
        ry = dys - (ty + (sy or 0.0) * (ys - centre_y))
        result: FloatArray = np.hypot(rx, ry)
        return result

    fit = solve(keep)
    for _ in range(FIT_ROUNDS):
        error = residuals(fit)
        sigma = MAD_TO_SIGMA * float(np.median(np.abs(error[keep] - np.median(error[keep]))))
        gate = max(MIN_GATE_PX, ROBUST_SCALE * sigma + float(np.median(error[keep])))
        candidate = error <= gate
        if int(candidate.sum()) < MIN_FIT_TILES or bool(np.array_equal(candidate, keep)):
            break
        keep = candidate
        fit = solve(keep)
    tx, sx, ty, sy = fit
    error = residuals(fit)[keep]
    edges = [
        abs(value) * extent
        for value, extent in ((sx, width / 2), (sy, height / 2))
        if value is not None
    ]
    return DisplacementFit(
        translation_x=tx,
        translation_y=ty,
        scale_x=None if sx is None else 1.0 + sx,
        scale_y=None if sy is None else 1.0 + sy,
        edge_displacement_px=max(edges) if edges else None,
        residual_rms_px=float(np.sqrt(np.mean(error**2))),
        tiles_used=int(keep.sum()),
        tiles_fitted=len(tiles),
    )


def fourier_shift(image: FloatArray, dx: float, dy: float) -> FloatArray:
    """Band-limited circular shift: ``result(x) = image(x - d)``. Diagnosis only."""

    height, width = image.shape
    phase = np.exp(
        -2j * np.pi * (np.fft.fftfreq(height)[:, None] * dy + np.fft.fftfreq(width)[None, :] * dx)
    )
    result: FloatArray = np.fft.ifft2(np.fft.fft2(image) * phase).real
    return result


def registration_residual(
    reference: FloatArray,
    moved: FloatArray,
    far: BoolArray,
    *,
    dx: float,
    dy: float,
    pixel_tolerance: int,
) -> dict[str, float | int | None]:
    """Far-field luma difference before and after removing a translation (diagnosis only).

    The border that a circular shift wraps (``ceil(|d|) + 2`` px) is left out. ``over``
    counts pixels whose absolute luma difference exceeds ``pixel_tolerance``.
    """

    margin = math.ceil(max(abs(dx), abs(dy))) + 2
    area = far.copy()
    area[:margin, :] = False
    area[-margin:, :] = False
    area[:, :margin] = False
    area[:, -margin:] = False
    pixels = int(area.sum())
    if pixels == 0:
        return {
            "pixels": 0,
            "mean_before": None,
            "mean_after": None,
            "over_before": None,
            "over_after": None,
        }
    before = np.abs(moved - reference)[area]
    after = np.abs(moved - fourier_shift(reference, dx, dy))[area]
    return {
        "pixels": pixels,
        "mean_before": float(before.mean()),
        "mean_after": float(after.mean()),
        "over_before": float((before > pixel_tolerance).mean()),
        "over_after": float((after > pixel_tolerance).mean()),
    }


def _calculate_dimensions(target_area: int, ratio: float) -> tuple[int, int]:
    # Same arithmetic as the pinned pipeline's ``calculate_dimensions`` (Python ``round``).
    width = math.sqrt(target_area * ratio)
    height = width / ratio
    return (
        round(width / QWEN21_DIMENSION_MULTIPLE) * QWEN21_DIMENSION_MULTIPLE,
        round(height / QWEN21_DIMENSION_MULTIPLE) * QWEN21_DIMENSION_MULTIPLE,
    )


def _grid_centre(tokens: int) -> float:
    # The pinned RoPE indices run from -(n - n // 2) to n // 2 - 1.
    return (-(tokens - tokens // 2) + tokens // 2 - 1) / 2


def qwen21_condition_geometry(
    width: int, height: int, condition_resolution: int
) -> Qwen21ConditionGeometry:
    """The pinned pipeline's condition canvas for a source passed as the target size."""

    if min(width, height, condition_resolution) <= 0:
        raise ValueError("sizes and the condition resolution must be positive")
    condition_width, condition_height = _calculate_dimensions(
        condition_resolution * condition_resolution, width / height
    )
    step = QWEN21_VAE_SCALE * 2
    target_width, target_height = width // step * step, height // step * step
    predictions = []
    for condition, target in ((condition_width, target_width), (condition_height, target_height)):
        condition_tokens = condition // QWEN21_VAE_SCALE
        target_tokens = target // QWEN21_VAE_SCALE
        ratio = target_tokens / condition_tokens
        predictions.append(
            QWEN21_VAE_SCALE
            * (_grid_centre(condition_tokens) * ratio - _grid_centre(target_tokens))
        )
    return Qwen21ConditionGeometry(
        condition_width=condition_width,
        condition_height=condition_height,
        target_width=target_width,
        target_height=target_height,
        half_token_dx=predictions[0],
        half_token_dy=predictions[1],
    )


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, REPORT_DECIMALS)


def diagnose_pair(
    source: UInt8Array,
    raw: UInt8Array,
    *,
    support: BoolArray | None,
    settings: DisplacementSettings,
) -> dict[str, Any]:
    """Displacement of ``raw`` against ``source`` away from the support (or whole frame)."""

    if source.shape != raw.shape:
        raise ValueError("source and raw differ in size")
    height, width = source.shape[:2]
    if support is not None and support.shape != (height, width):
        raise ValueError("the support mask does not match the images")
    reference = luma(source)
    moved = luma(raw)
    excluded = None if support is None else dilate(support, settings.exclude_margin_px)
    tiles, measured = measure_tiles(reference, moved, excluded=excluded, settings=settings)
    fit = fit_displacement(tiles, width, height)
    far = (
        np.ones((height, width), dtype=bool)
        if support is None
        else ~dilate(support, settings.far_px)
    )
    residual = (
        None
        if fit is None
        else registration_residual(
            reference,
            moved,
            far,
            dx=fit.translation_x,
            dy=fit.translation_y,
            pixel_tolerance=settings.pixel_tolerance,
        )
    )
    return {
        "width": width,
        "height": height,
        "tiles_measured": measured,
        "tiles_confident": len(tiles),
        "fit": None
        if fit is None
        else {
            "translation_x": _round(fit.translation_x),
            "translation_y": _round(fit.translation_y),
            "scale_x": _round(fit.scale_x),
            "scale_y": _round(fit.scale_y),
            "edge_displacement_px": _round(fit.edge_displacement_px),
            "residual_rms_px": _round(fit.residual_rms_px),
            "tiles_used": fit.tiles_used,
            "tiles_fitted": fit.tiles_fitted,
        },
        "tile_median": None
        if not tiles
        else {
            "dx": _round(float(np.median([item.dx for item in tiles]))),
            "dy": _round(float(np.median([item.dy for item in tiles]))),
            "peak": _round(float(np.median([item.peak for item in tiles]))),
        },
        "far_field": None
        if residual is None
        else {
            key: _round(value) if isinstance(value, float) else value
            for key, value in residual.items()
        },
    }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_verified(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if _sha256(data) != expected:
        raise CalibrationError(f"digest mismatch for {path.name}")
    return data


def diagnose_candidate(
    item: StoredCandidate,
    *,
    settings: DisplacementSettings,
    max_image_pixels: int,
    condition_resolution: int | None,
) -> dict[str, Any]:
    """Diagnose one stored row's raw candidate (files verified against their digests)."""

    source = decode_rgb(
        _read_verified(item.source_path, item.source_sha256), max_image_pixels=max_image_pixels
    )
    raw = decode_rgb(
        _read_verified(item.raw_path, item.raw_sha256), max_image_pixels=max_image_pixels
    )
    support = None
    if item.support_path is not None and item.support_sha256 is not None:
        height, width = source.shape[:2]
        support = decode_mask(
            _read_verified(item.support_path, item.support_sha256), width=width, height=height
        )
    return _with_prediction(
        {
            "key": f"{item.run}/{item.row}",
            "route": item.route,
            "global_edit": item.global_edit,
            "source_sha256": item.source_sha256,
            "raw_sha256": item.raw_sha256,
            **diagnose_pair(source, raw, support=support, settings=settings),
        },
        condition_resolution,
    )


def diagnose_files(
    key: str,
    source_path: Path,
    raw_path: Path,
    *,
    settings: DisplacementSettings,
    max_image_pixels: int,
    condition_resolution: int | None,
) -> dict[str, Any]:
    """Diagnose an unmasked source and raw pair (a qualification run's whole frame)."""

    source_bytes = source_path.read_bytes()
    raw_bytes = raw_path.read_bytes()
    source = decode_rgb(source_bytes, max_image_pixels=max_image_pixels)
    raw = decode_rgb(raw_bytes, max_image_pixels=max_image_pixels)
    return _with_prediction(
        {
            "key": key,
            "route": None,
            "global_edit": None,
            "source_sha256": _sha256(source_bytes),
            "raw_sha256": _sha256(raw_bytes),
            **diagnose_pair(source, raw, support=None, settings=settings),
        },
        condition_resolution,
    )


def _with_prediction(row: dict[str, Any], condition_resolution: int | None) -> dict[str, Any]:
    if condition_resolution is None:
        row["qwen21_prediction"] = None
        return row
    geometry = qwen21_condition_geometry(row["width"], row["height"], condition_resolution)
    row["qwen21_prediction"] = {
        "condition_resolution": condition_resolution,
        "condition_canvas": [geometry.condition_width, geometry.condition_height],
        "target_canvas": [geometry.target_width, geometry.target_height],
        "canvases_match": geometry.canvases_match,
        "half_token_dx": _round(geometry.half_token_dx),
        "half_token_dy": _round(geometry.half_token_dy),
    }
    return row


_ROLES: Final[dict[str, HeldOutRole]] = {
    "native_raw": "native_raw",
    "composite_final": "composite_final",
    "global_raw": "global_raw",
}


@dataclass(frozen=True, slots=True)
class GroupSpec:
    """A labelling group: one route (or ``*`` for any) and one candidate role."""

    name: str
    route: str
    role: HeldOutRole

    @classmethod
    def parse(cls, value: str) -> GroupSpec:
        name, separator, rest = value.partition("=")
        route, colon, role = rest.partition(":")
        if not separator or not colon or not name or not route or not role:
            raise ValueError(f"group {value!r} is not NAME=ROUTE:ROLE")
        if not name.replace("_", "").isalnum() or not name.isascii():
            raise ValueError(f"group name {name!r} must be ASCII letters, digits or '_'")
        if role not in _ROLES:
            raise ValueError(f"group role {role!r} is not a candidate role")
        return cls(name=name, route=route, role=_ROLES[role])

    def matches(self, item: StoredCandidate, role: HeldOutRole) -> bool:
        return role == self.role and self.route in ("*", item.route)


@dataclass(frozen=True, slots=True)
class LabelItem:
    item_id: str
    group: str
    case: str
    route: str
    role: HeldOutRole
    run: str
    row: str
    output_path: str
    output_sha256: str
    source_path: str
    source_sha256: str
    mask_path: str
    mask_sha256: str
    raw_path: str
    raw_sha256: str
    held_out_3_seen: bool
    also_in: tuple[str, ...]

    @property
    def split(self) -> str:
        # Items the attempt-2 held-out run measured never enter a future test split.
        return "calibration" if self.held_out_3_seen else "unassigned"

    def csv_row(self) -> dict[str, str]:
        return {
            "item_id": self.item_id,
            "group": self.group,
            "case": self.case,
            "route": self.route,
            "role": self.role,
            "output_path": self.output_path,
            "output_sha256": self.output_sha256,
            "source_path": self.source_path,
            "source_sha256": self.source_sha256,
            "mask_path": self.mask_path,
            "mask_sha256": self.mask_sha256,
            "raw_path": self.raw_path,
            "raw_sha256": self.raw_sha256,
            "held_out_3_seen": "yes" if self.held_out_3_seen else "no",
            "split": self.split,
            "label": "",
            "note": "",
        }


def _identity(item: StoredCandidate, role: HeldOutRole) -> tuple[str, ...]:
    # The attempt-2 evaluation deduplicated by exactly this identity.
    return (
        role,
        item.source_sha256,
        item.raw_sha256,
        item.support_sha256 or "",
        item.composite_sha256 or "",
    )


def seen_identities(
    candidates: Sequence[StoredCandidate], held_out_keys: Sequence[str]
) -> set[tuple[str, ...]]:
    """Identities of every candidate a held-out report measured; an unknown key fails."""

    by_key = {
        f"{item.run}/{item.row}/{role}": _identity(item, role)
        for item in candidates
        for role in held_out_roles(item)
    }
    missing = sorted(set(held_out_keys) - by_key.keys())
    if missing:
        raise CalibrationError(f"held-out keys not found among the runs: {missing[:3]}")
    return {by_key[key] for key in held_out_keys}


def _relative(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def build_label_items(
    candidates: Sequence[StoredCandidate],
    groups: Sequence[GroupSpec],
    seen: set[tuple[str, ...]],
    *,
    root: Path,
    max_per_group: int,
) -> tuple[list[LabelItem], dict[str, int]]:
    """Deduplicated items per group (sorted by case and route), capped per group.

    Every referenced file is re-read and checked against its digest. Returns the items
    and, per group, how many were left out by the cap.
    """

    if max_per_group < 1:
        raise ValueError("max_per_group must be positive")
    if len({group.name for group in groups}) != len(groups):
        raise ValueError("group names must be unique")
    chosen: dict[str, dict[tuple[str, ...], tuple[StoredCandidate, list[str]]]] = {}
    for group in groups:
        entries = chosen.setdefault(group.name, {})
        for item in candidates:
            for role in held_out_roles(item):
                if not group.matches(item, role):
                    continue
                identity = _identity(item, role)
                if identity in entries:
                    entries[identity][1].append(f"{item.run}/{item.row}")
                else:
                    entries[identity] = (item, [])
    items: list[LabelItem] = []
    omitted: dict[str, int] = {}
    for group in groups:
        group_entries = sorted(
            chosen[group.name].items(),
            key=lambda entry: (entry[1][0].row.split("--")[1], entry[1][0].row),
        )
        omitted[group.name] = max(0, len(group_entries) - max_per_group)
        for number, (identity, (item, duplicates)) in enumerate(
            group_entries[:max_per_group], start=1
        ):
            role = group.role
            if role == "composite_final":
                # held_out_roles yields composite_final only for a row with a composite;
                # an explicit check (not an assert) keeps that true under python -O.
                if item.composite_path is None or item.composite_sha256 is None:
                    raise CalibrationError(f"{item.run}/{item.row} has no composite")
                output_path, output_sha = item.composite_path, item.composite_sha256
            else:
                output_path, output_sha = item.raw_path, item.raw_sha256
            _read_verified(output_path, output_sha)
            _read_verified(item.source_path, item.source_sha256)
            _read_verified(item.raw_path, item.raw_sha256)
            mask_path = mask_sha = ""
            if item.support_path is not None and item.support_sha256 is not None:
                _read_verified(item.support_path, item.support_sha256)
                mask_path, mask_sha = _relative(root, item.support_path), item.support_sha256
            items.append(
                LabelItem(
                    item_id=f"{group.name}-{number:02d}",
                    group=group.name,
                    case=item.row.split("--")[1],
                    route=item.route,
                    role=role,
                    run=item.run,
                    row=item.row,
                    output_path=_relative(root, output_path),
                    output_sha256=output_sha,
                    source_path=_relative(root, item.source_path),
                    source_sha256=item.source_sha256,
                    mask_path=mask_path,
                    mask_sha256=mask_sha,
                    raw_path=_relative(root, item.raw_path),
                    raw_sha256=item.raw_sha256,
                    held_out_3_seen=identity in seen,
                    also_in=tuple(duplicates),
                )
            )
    return items, omitted


def labels_csv(items: Sequence[LabelItem]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for item in items:
        writer.writerow(item.csv_row())
    return buffer.getvalue()


def contact_sheet_html(
    items: Sequence[LabelItem], *, root: Path, sheet_dir: Path, package_id: str
) -> str:
    """A self-contained local page: source, output and mask per item, a flicker toggle,
    good/bad/unsure buttons and a CSV export. Images are linked by relative path only.

    ``package_id`` is the sha256 of the package's ``labels.csv``. Item ids repeat across
    packages (``flux_native-01``) and every ``file://`` page can share one browser
    storage origin, so saved labels are keyed by the package and each label is kept
    with the output digest it was given for. A label saved for other bytes is dropped,
    never carried over, and the export names the package it belongs to."""
    if len(package_id) != 64 or any(c not in "0123456789abcdef" for c in package_id):
        raise CalibrationError("label package id must be a lowercase sha256 hex digest")

    def link(project_path: str) -> str:
        if not project_path:
            return ""
        target = (root / project_path).resolve()
        return Path(os.path.relpath(target, sheet_dir.resolve())).as_posix()

    records = [
        {
            **item.csv_row(),
            "source_link": link(item.source_path),
            "output_link": link(item.output_path),
            "mask_link": link(item.mask_path),
        }
        for item in items
    ]
    data = json.dumps(records, sort_keys=True).replace("</", "<\\/")
    instructions = "".join(f"<li>{html.escape(text)}</li>" for text in LABEL_INSTRUCTIONS)
    columns = json.dumps(list(CSV_COLUMNS))
    return (
        _PAGE.replace("__INSTRUCTIONS__", instructions)
        .replace("__DATA__", data)
        .replace("__COLUMNS__", columns)
        .replace("__PACKAGE__", json.dumps(package_id))
    )


_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Preservation labels</title>
<style>
:root {
  --bg: #ffffff; --fg: #1d1d1f; --muted: #6e6e73; --line: #d2d2d7;
  --good: #1a7f37; --bad: #c62828; --unsure: #8a6d00;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #161618; --fg: #f2f2f4; --muted: #a1a1a6; --line: #3a3a3c;
    --good: #4ac26b; --bad: #ff6b6b; --unsure: #e3b341;
  }
}
body {
  background: var(--bg); color: var(--fg); font: 15px/1.45 system-ui, sans-serif;
  margin: 0 16px 48px;
}
header {
  position: sticky; top: 0; z-index: 2; background: var(--bg);
  border-bottom: 1px solid var(--line); padding: 8px 0;
}
section { border-bottom: 1px solid var(--line); padding: 16px 0; }
.frames { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-start; }
figure { margin: 0; max-width: 100%; }
figure img {
  display: block; max-width: min(46vw, 640px); max-height: 70vh;
  border: 1px solid var(--line);
}
figure.mask img { max-width: min(20vw, 240px); }
figcaption, .meta { color: var(--muted); font-size: 13px; }
button {
  font: inherit; padding: 4px 12px; margin-right: 6px; border: 1px solid var(--line);
  background: transparent; color: var(--fg); border-radius: 6px; cursor: pointer;
}
button.on { font-weight: 600; }
button.on[data-v=good] { border-color: var(--good); color: var(--good); }
button.on[data-v=bad] { border-color: var(--bad); color: var(--bad); }
button.on[data-v=unsure] { border-color: var(--unsure); color: var(--unsure); }
input[type=text] { font: inherit; width: min(560px, 90vw); }
</style>
</head>
<body>
<header>
<strong>Preservation labels</strong> <span id="count"></span>
<button id="export">Export labels CSV</button>
<details><summary>How to label</summary><ol>__INSTRUCTIONS__</ol>
<p class="meta">Flicker shows the source and the output in one frame, so a shift or a
change stands out. Labels are kept in this browser only; export the CSV and give it
to the PM.</p></details>
</header>
<main id="items"></main>
<script>
const items = __DATA__;
const columns = __COLUMNS__;
const PACKAGE = __PACKAGE__;
const KEY = "preservation-labels-v2:" + PACKAGE;
let saved = {};
try { saved = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { saved = {}; }
if (saved === null || typeof saved !== "object") saved = {};
// A saved label counts only for the exact output bytes it was given for.
for (const item of items) {
  const st = saved[item.item_id];
  if (st && st.output_sha256 !== item.output_sha256) delete saved[item.item_id];
}
function persist() { try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {} }
function count() {
  const done = items.filter(i => saved[i.item_id] && saved[i.item_id].label).length;
  document.getElementById("count").textContent = done + " / " + items.length + " labelled";
}
const SEEN = " | measured by the attempt-2 held-out run (calibration only)";
const main = document.getElementById("items");
for (const item of items) {
  const s = document.createElement("section");
  const state = saved[item.item_id] || {label: "", note: ""};
  state.output_sha256 = item.output_sha256;
  saved[item.item_id] = state;
  const title = document.createElement("h3");
  title.textContent = item.item_id + " (" + [item.case, item.route, item.role].join(", ") + ")";
  const meta = document.createElement("p");
  meta.className = "meta";
  meta.textContent = "output sha256 " + item.output_sha256.slice(0, 16)
    + (item.held_out_3_seen === "yes" ? SEEN : "");
  const frames = document.createElement("div");
  frames.className = "frames";
  const choice = document.createElement("p");
  s.append(title, meta, frames, choice);
  const figure = (src, caption, cls) => {
    const f = document.createElement("figure");
    if (cls) f.className = cls;
    const img = document.createElement("img");
    img.loading = "lazy"; img.src = src; img.alt = caption;
    const c = document.createElement("figcaption");
    c.textContent = caption;
    f.append(img, c); frames.append(f); return img;
  };
  figure(item.source_link, "source");
  const out = figure(item.output_link, "output");
  if (item.mask_link) figure(item.mask_link, "edit mask (white = allowed to change)", "mask");
  let timer = null;
  const flick = document.createElement("button");
  flick.textContent = "Flicker";
  flick.onclick = () => {
    if (timer) {
      clearInterval(timer); timer = null;
      out.src = item.output_link; flick.textContent = "Flicker";
      return;
    }
    let showSource = false;
    timer = setInterval(() => {
      showSource = !showSource;
      out.src = showSource ? item.source_link : item.output_link;
    }, 600);
    flick.textContent = "Stop";
  };
  choice.append(flick);
  for (const v of ["good", "bad", "unsure"]) {
    const b = document.createElement("button");
    b.dataset.v = v; b.textContent = v;
    if (state.label === v) b.classList.add("on");
    b.onclick = () => {
      state.label = state.label === v ? "" : v;
      for (const x of choice.querySelectorAll("button[data-v]")) {
        x.classList.toggle("on", x.dataset.v === state.label);
      }
      persist(); count();
    };
    choice.append(b);
  }
  const note = document.createElement("input");
  note.type = "text"; note.placeholder = "note (optional)"; note.value = state.note || "";
  note.oninput = () => { state.note = note.value; persist(); };
  choice.append(note);
  main.append(s);
}
count();
function cell(v) {
  v = String(v == null ? "" : v);
  return /[",\\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
}
document.getElementById("export").onclick = () => {
  const exported = columns.concat(["package_id"]);
  const lines = [exported.join(",")];
  for (const item of items) {
    const st = saved[item.item_id] || {};
    const own = st.output_sha256 === item.output_sha256;
    const row = Object.assign({}, item, {
      label: own ? st.label || "" : "", note: own ? st.note || "" : "", package_id: PACKAGE
    });
    lines.push(exported.map(c => cell(row[c])).join(","));
  }
  const blob = new Blob([lines.join("\\n") + "\\n"], {type: "text/csv"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = "labels-filled.csv"; a.click();
};
</script>
</body>
</html>
"""


def label_manifest(
    items: Sequence[LabelItem],
    groups: Sequence[GroupSpec],
    omitted: Mapping[str, int],
    *,
    runs: Sequence[str],
    held_out_report: str,
    held_out_report_sha256: str,
    csv_sha256: str,
) -> dict[str, Any]:
    per_group: dict[str, dict[str, int]] = {}
    for item in items:
        tally = per_group.setdefault(item.group, {"items": 0, "held_out_3_seen": 0})
        tally["items"] += 1
        tally["held_out_3_seen"] += int(item.held_out_3_seen)
    return {
        "schema_version": LABEL_PACKAGE_SCHEMA_VERSION,
        "runs": list(runs),
        "held_out_report": held_out_report,
        "held_out_report_sha256": held_out_report_sha256,
        "groups": [
            {"name": group.name, "route": group.route, "role": group.role} for group in groups
        ],
        "per_group": per_group,
        "omitted_by_cap": dict(omitted),
        "labels_csv_sha256": csv_sha256,
        "label_values": list(LABEL_VALUES),
        "instructions": list(LABEL_INSTRUCTIONS),
        "items": [
            {
                "item_id": item.item_id,
                "group": item.group,
                "key": f"{item.run}/{item.row}/{item.role}",
                "output_sha256": item.output_sha256,
                "source_sha256": item.source_sha256,
                "mask_sha256": item.mask_sha256 or None,
                "raw_sha256": item.raw_sha256,
                "held_out_3_seen": item.held_out_3_seen,
                "split": item.split,
                "also_in": list(item.also_in),
            }
            for item in items
        ],
    }

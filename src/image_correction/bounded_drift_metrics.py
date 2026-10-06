"""Deterministic CPU measurement of bounded drift between a source and a delivered image.

The research evidence for every formula is recorded in ``tasks/R3_BOUNDED_DRIFT_TASK.md``
(Attempt 1, Research evidence) and summarized in ``docs/note/N057``:

* CIEDE2000 follows Sharma, Wu and Dalal (2005) and their reference ``deltaE2000.m``,
  including the modular hue difference and mean hue; sRGB is decoded and converted to
  CIELAB with the CSS Color 4 rational matrix and D65 white, without adaptation.
* Luma uses Pillow's ITU-R 601-2 fixed-point weights, so it is exact.
* Alignment is an exhaustive integer search within ``shift_tolerance_px`` of the
  gradient sum of absolute differences over compared pixels only; it never compares a
  pixel that lies in the support at either position (PM triage 1).
* Structure compares Sobel magnitude maps of block-mean luma: SSIM (Wang et al. 2004
  formula, uniform 7x7 window, population statistics) and a hysteresis edge Dice.
* Components are 8-connected (fail-closed: diagonal contact never splits a change).
* A composite final's seam has a luma term (Sobel excess over the raw across the mask
  boundary) and a tone term (CIEDE2000 between the raw's and the composite's mean
  CIELAB in a ring just outside the mask, per cell and over the ring; R3-P attempt 2).

Determinism: integer arithmetic wherever possible; CIEDE2000 and seam gradients are
quantized to 1/100 per pixel and seam tone steps to 1/100 per cell, and summarized with
exact integer sums; float means use ``math.fsum`` or per-strip sums in input order;
every metric is rounded to ``METRIC_DECIMALS`` before comparison. A
transcendental result within a few ulp of a quantization boundary can still differ
across CPUs (named residual R-NUM-1).
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from image_correction.bounded_drift import (
    EDGE_HYSTERESIS,
    MAX_PROTECTED_REGIONS,
    MAX_REPORTED_TILES,
    MAX_TILE_GROUPS,
    METRIC_DECIMALS,
    METRIC_QUANTUM_SCALE,
    P95_PERCENT,
    SOBEL_NORMALIZER,
    SSIM_DYNAMIC_RANGE,
    SSIM_K1,
    SSIM_K2,
    SSIM_WINDOW,
    BoundedDriftAlignment,
    BoundedDriftAreaMetrics,
    BoundedDriftBox,
    BoundedDriftBudgetError,
    BoundedDriftInterruptedError,
    BoundedDriftProtectedRegion,
    BoundedDriftReport,
    BoundedDriftSeamMetrics,
    BoundedDriftSettings,
    BoundedDriftStructureMetrics,
    BoundedDriftTile,
    BoundedDriftTileMetrics,
)

UInt8Array = npt.NDArray[np.uint8]
BoolArray = npt.NDArray[np.bool_]
Int16Array = npt.NDArray[np.int16]
Int32Array = npt.NDArray[np.int32]
Int64Array = npt.NDArray[np.int64]
UInt16Array = npt.NDArray[np.uint16]
FloatArray = npt.NDArray[np.float64]
StopPredicate = Callable[[], bool]

# Protocol-bound working-memory model. Measured with tracemalloc on noise, inverted
# checkerboard and identical inputs from 256x192 to 1536x1024 (R3-P attempt 1): about
# 15 MiB of strip temporaries plus 48 bytes per canvas pixel, excluding the decoded
# inputs (12 bytes per pixel with a seam). The constants add the inputs and a margin;
# test_working_memory_stays_within_the_estimate pins the bound.
WORKING_BYTES_FIXED = 32 * 1024 * 1024
WORKING_BYTES_PER_PIXEL = 72
WORKING_BYTES_PER_PROTECTED_PIXEL = 4
WORKING_BYTES_PER_SEAM_PIXEL = 16
# Protocol-bound strip size for the float CIEDE2000 and seam passes (bounded temporaries).
STRIP_PIXELS = 65_536
# Protocol-bound polling interval of the tile-merge loop.
_MERGE_POLL_INTERVAL = 256
_QUANTUM_MAX = int(np.iinfo(np.uint16).max)

# CSS Color 4 ``lin_sRGB_to_XYZ`` (D65, exact rationals) and the D65 white it maps to.
_RGB_TO_XYZ = (
    (506752 / 1228815, 87881 / 245763, 12673 / 70218),
    (87098 / 409605, 175762 / 245763, 12673 / 175545),
    (7918 / 409605, 87881 / 737289, 1001167 / 1053270),
)
_D65_WHITE = (0.3127 / 0.3290, 1.0, (1.0 - 0.3127 - 0.3290) / 0.3290)
# CIE exact constants: epsilon = 216/24389 and kappa = 24389/27.
_LAB_EPSILON = 216 / 24389
_LAB_KAPPA = 24389 / 27
# Pillow ``L24`` fixed-point ITU-R 601-2 luma weights (sum 65536) and rounding term.
_LUMA_WEIGHTS = (19595, 38470, 7471)
_LUMA_ROUND = 0x8000
_LUMA_SHIFT = 16
_POW25_7 = 25.0**7


def _srgb_decode_table() -> FloatArray:
    values = []
    for index in range(256):
        encoded = index / 255
        values.append(encoded / 12.92 if encoded <= 0.04045 else ((encoded + 0.055) / 1.055) ** 2.4)
    return np.asarray(values, dtype=np.float64)


_SRGB_LINEAR = _srgb_decode_table()


@dataclass(frozen=True, slots=True)
class SeamInput:
    """The raw candidate on the source canvas and the exact composite mask."""

    raw_rgb: UInt8Array
    composite_mask: BoolArray


def estimate_working_bytes(width: int, height: int, *, protected_regions: int, seam: bool) -> int:
    """Upper bound on the measurement's working memory for one canvas."""

    pixels = width * height
    return (
        WORKING_BYTES_FIXED
        + pixels * WORKING_BYTES_PER_PIXEL
        + pixels * WORKING_BYTES_PER_PROTECTED_PIXEL * protected_regions
        + (pixels * WORKING_BYTES_PER_SEAM_PIXEL if seam else 0)
    )


def measure_bounded_drift(
    source_rgb: UInt8Array,
    candidate_rgb: UInt8Array,
    *,
    support: BoolArray | None,
    global_edit: bool,
    protected: Sequence[BoolArray],
    settings: BoundedDriftSettings,
    should_stop: StopPredicate,
    seam: SeamInput | None = None,
) -> BoundedDriftReport:
    """Measure drift of ``candidate_rgb`` against ``source_rgb`` and decide the verdict.

    ``support`` is the approved edit area of a local edit (``None`` only for an approved
    global edit, whose comparison area is the whole frame). ``protected`` holds one mask
    per protected region; each keeps strict limits in every mode. ``seam`` is given only
    for a composite final. Raises ``BoundedDriftInterruptedError`` when ``should_stop``
    returns anything but ``False`` and ``BoundedDriftBudgetError`` when the canvas would
    exceed ``max_working_bytes``.
    """

    _validate_inputs(source_rgb, candidate_rgb, support, global_edit, protected, seam)
    height, width = source_rgb.shape[:2]
    common = settings.common
    if (
        estimate_working_bytes(
            width, height, protected_regions=len(protected), seam=seam is not None
        )
        > common.max_working_bytes
    ):
        raise BoundedDriftBudgetError("bounded-drift working memory exceeds the budget")
    _poll(should_stop)
    canvas_pixels = width * height
    violations: set[str] = set()
    unavailable: set[str] = set()

    luma_source = _luma(source_rgb)
    luma_candidate = _luma(candidate_rgb)
    excluded = None if global_edit else support
    alignment, offset = _align(
        luma_source, luma_candidate, excluded, common.shift_tolerance_px, should_stop
    )
    if alignment is None or offset is None:
        unavailable.add("alignment_empty")
        offset = (0, 0)
    elif max(abs(alignment.shift_x), abs(alignment.shift_y)) >= common.shift_tolerance_px:
        violations.add("alignment_shift_at_tolerance")
    shift_y, shift_x = offset
    rows, cols = _overlap(height, shift_y), _overlap(width, shift_x)
    source_view = source_rgb[rows[0] : rows[1], cols[0] : cols[1]]
    candidate_view = candidate_rgb[rows[2] : rows[3], cols[2] : cols[3]]
    luma_source_view = luma_source[rows[0] : rows[1], cols[0] : cols[1]]
    luma_candidate_view = luma_candidate[rows[2] : rows[3], cols[2] : cols[3]]
    if excluded is None:
        compared = np.ones(source_view.shape[:2], dtype=np.bool_)
        support_view: BoolArray | None = None
    else:
        # Never compare a pixel that lies in the support at either position.
        support_view = (
            excluded[rows[0] : rows[1], cols[0] : cols[1]]
            | excluded[rows[2] : rows[3], cols[2] : cols[3]]
        )
        compared = ~support_view
    protected_views = [mask[rows[0] : rows[1], cols[0] : cols[1]] for mask in protected]

    difference = _max_channel_difference(source_view, candidate_view)
    changed = difference > common.per_pixel_tolerance
    needed = compared.copy()
    for mask in protected_views:
        needed |= mask
    needed &= difference > 0
    quantized, finite = _quantized_delta_e(source_view, candidate_view, needed, should_stop)
    if not finite:
        violations.add("non_finite_metric")
    del needed

    outside = _area_metrics(
        compared,
        changed,
        quantized,
        common.component_opening_px,
        common.local_window_px,
        canvas_pixels,
        (cols[0], rows[0]),
        should_stop,
    )
    if outside is None:
        unavailable.add("outside_empty")

    band_pixels = band_changed = 0
    band_ratio: float | None = None
    tiles: BoundedDriftTileMetrics | None = None
    local = settings.local
    if support_view is not None:
        band = _dilate(support_view, common.boundary_band_px) & compared
        band_pixels = int(np.count_nonzero(band))
        band_changed = int(np.count_nonzero(band & changed))
        del band
        if band_pixels:
            band_ratio = _round(band_changed / band_pixels)
            if band_ratio > local.max_band_leak_ratio:
                violations.add("band_leak_ratio")
        else:
            unavailable.add("band_empty")
        tiles = _tile_metrics(
            compared,
            changed,
            quantized,
            common.tile_size_px,
            common.min_tile_outside_pixels,
            should_stop,
        )
        if tiles is None:
            unavailable.add("tiles_unavailable")
        else:
            if tiles.max_delta_e_p95 > local.max_tile_delta_e_p95:
                violations.add("tile_delta_e_p95")
            if tiles.max_leak_ratio > local.max_tile_leak_ratio:
                violations.add("tile_leak_ratio")
        if outside is not None:
            for code, value, limit in (
                ("outside_leak_ratio", outside.leak_ratio, local.max_leak_ratio),
                (
                    "outside_component_pixels",
                    outside.largest_component_pixels,
                    local.max_component_pixels,
                ),
                (
                    "outside_component_fraction",
                    outside.largest_component_fraction,
                    local.max_component_fraction,
                ),
                ("outside_delta_e_mean", outside.delta_e_mean, local.max_delta_e_mean),
                ("outside_delta_e_p95", outside.delta_e_p95, local.max_delta_e_p95),
                ("outside_local_delta_e", outside.max_local_delta_e, local.max_local_delta_e),
            ):
                if value > limit:
                    violations.add(code)
    del difference

    _poll(should_stop)
    structure = _structure_metrics(
        luma_source_view,
        luma_candidate_view,
        compared,
        common.downsample_long_side,
        common.edge_threshold,
        canvas_pixels,
        should_stop,
    )
    if structure is None:
        unavailable.add("structure_unavailable")
    else:
        if global_edit:
            limits = settings.global_edit
            ssim_min, dice_min = limits.min_edge_ssim, limits.min_edge_dice
            component_pixels = limits.max_structural_component_pixels
            component_fraction = limits.max_structural_component_fraction
        else:
            ssim_min, dice_min = local.min_edge_ssim, local.min_edge_dice
            component_pixels = local.max_structural_component_pixels
            component_fraction = local.max_structural_component_fraction
        if structure.edge_ssim < ssim_min:
            violations.add("edge_ssim")
        if structure.edge_dice < dice_min:
            violations.add("edge_dice")
        if structure.largest_structural_component_pixels > component_pixels:
            violations.add("structural_component_pixels")
        if structure.largest_structural_component_fraction > component_fraction:
            violations.add("structural_component_fraction")

    protected_reports: list[BoundedDriftProtectedRegion] = []
    strict = settings.protected
    for position, mask in enumerate(protected_views):
        _poll(should_stop)
        metrics = _area_metrics(
            mask,
            changed,
            quantized,
            common.component_opening_px,
            common.local_window_px,
            canvas_pixels,
            (cols[0], rows[0]),
            should_stop,
        )
        if metrics is None:
            # The region left the aligned overlap or is empty: it cannot be verified.
            unavailable.add("protected_empty")
            continue
        # ``index`` is the region's input position, so evidence binds it to its mask.
        protected_reports.append(BoundedDriftProtectedRegion(index=position, metrics=metrics))
        for code, value, limit in (
            ("protected_leak_ratio", metrics.leak_ratio, strict.max_leak_ratio),
            (
                "protected_component_pixels",
                metrics.largest_component_pixels,
                strict.max_component_pixels,
            ),
            ("protected_delta_e_mean", metrics.delta_e_mean, strict.max_delta_e_mean),
            ("protected_delta_e_p95", metrics.delta_e_p95, strict.max_delta_e_p95),
            ("protected_local_delta_e", metrics.max_local_delta_e, strict.max_local_delta_e),
        ):
            if value > limit:
                violations.add(code)
    del changed, quantized

    seam_metrics: BoundedDriftSeamMetrics | None = None
    if seam is not None:
        seam_metrics, seam_unavailable = _seam_metrics(
            candidate_rgb,
            seam.raw_rgb,
            luma_candidate,
            seam.composite_mask,
            settings,
            should_stop,
        )
        unavailable |= seam_unavailable
        if seam_metrics is not None:
            seam_limits = settings.seam
            if seam_metrics.excess_mean > seam_limits.max_seam_excess_mean:
                violations.add("seam_excess_mean")
            if seam_metrics.excess_p95 > seam_limits.max_seam_excess_p95:
                violations.add("seam_excess_p95")
            tone_steps = [
                value
                for value in (seam_metrics.tone_step_ring, seam_metrics.tone_step_cell_max)
                if value is not None
            ]
            if tone_steps and max(tone_steps) > seam_limits.max_tone_step_delta_e:
                violations.add("seam_tone_step")

    ordered_violations = tuple(sorted(violations))
    ordered_unavailable = tuple(sorted(unavailable))
    return BoundedDriftReport(
        scope="global" if global_edit else "local",
        thresholds_sha256=settings.thresholds_sha256(),
        canvas_width=width,
        canvas_height=height,
        alignment=alignment,
        outside=outside,
        band_pixels=band_pixels,
        band_changed_pixels=band_changed,
        band_leak_ratio=band_ratio,
        tiles=tiles,
        structure=structure,
        protected=tuple(protected_reports),
        seam=seam_metrics,
        violations=ordered_violations,
        unavailable=ordered_unavailable,
        verdict=(
            "failed" if ordered_violations else "unverifiable" if ordered_unavailable else "passed"
        ),
    )


def _validate_inputs(
    source_rgb: UInt8Array,
    candidate_rgb: UInt8Array,
    support: BoolArray | None,
    global_edit: bool,
    protected: Sequence[BoolArray],
    seam: SeamInput | None,
) -> None:
    for image in (source_rgb, candidate_rgb):
        if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 3:
            raise TypeError("bounded-drift images must be uint8 (height, width, 3) arrays")
        if image.shape[2] != 3:
            raise ValueError("bounded-drift images must have three channels")
    if source_rgb.shape != candidate_rgb.shape:
        raise ValueError("bounded-drift images must share one canvas")
    shape = source_rgb.shape[:2]
    if min(shape) < 1:
        raise ValueError("bounded-drift canvas is empty")
    if type(global_edit) is not bool:
        raise TypeError("global_edit must be a boolean")
    if global_edit != (support is None):
        raise ValueError("a support mask is required exactly for a local edit")
    masks = [*protected, *(() if support is None else (support,))]
    if seam is not None:
        masks.append(seam.composite_mask)
        if seam.raw_rgb.dtype != np.uint8 or seam.raw_rgb.shape != source_rgb.shape:
            raise ValueError("seam raw candidate must be uint8 on the source canvas")
    for mask in masks:
        if not isinstance(mask, np.ndarray) or mask.dtype != np.bool_ or mask.shape != shape:
            raise ValueError("bounded-drift masks must be boolean arrays on the source canvas")
    if len(protected) > MAX_PROTECTED_REGIONS:
        raise ValueError("too many protected regions for one bounded-drift report")


def _poll(should_stop: StopPredicate) -> None:
    # Anything but an explicit ``False`` (including an error value) stops the work.
    if should_stop() is not False:
        raise BoundedDriftInterruptedError("bounded-drift measurement interrupted")


def _round(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("bounded-drift metric is not finite")
    return round(float(value), METRIC_DECIMALS)


def _luma(rgb: UInt8Array) -> UInt8Array:
    """Pillow ``L`` conversion (ITU-R 601-2, fixed point), exactly."""

    red, green, blue = _LUMA_WEIGHTS
    accumulator = rgb[..., 0].astype(np.uint32) * red
    accumulator += rgb[..., 1].astype(np.uint32) * green
    accumulator += rgb[..., 2].astype(np.uint32) * blue
    accumulator += _LUMA_ROUND
    accumulator >>= _LUMA_SHIFT
    return accumulator.astype(np.uint8)


def _overlap(length: int, shift: int) -> tuple[int, int, int, int]:
    """Source [s0, s1) and candidate [c0, c1) index ranges for candidate = source + shift."""

    start = max(0, -shift)
    stop = min(length, length - shift)
    return start, stop, start + shift, stop + shift


def _align(
    luma_source: UInt8Array,
    luma_candidate: UInt8Array,
    excluded: BoolArray | None,
    radius: int,
    should_stop: StopPredicate,
) -> tuple[BoundedDriftAlignment | None, tuple[int, int] | None]:
    """Best integer shift by gradient SAD over pixels outside the support at both ends.

    Ties prefer the smaller Chebyshev norm, then the smaller L1 norm, then (dy, dx) in
    lexicographic order, so the result is unique.
    """

    source = luma_source.astype(np.int16)
    candidate = luma_candidate.astype(np.int16)
    gradients = (
        (np.diff(source, axis=1), np.diff(candidate, axis=1)),
        (np.diff(source, axis=0), np.diff(candidate, axis=0)),
    )
    del source, candidate
    if excluded is None:
        valid: tuple[BoolArray | None, BoolArray | None] = (None, None)
    else:
        allowed = ~excluded
        valid = (allowed[:, 1:] & allowed[:, :-1], allowed[1:, :] & allowed[:-1, :])
        del allowed
    offsets = sorted(
        (max(abs(dy), abs(dx)), abs(dy) + abs(dx), dy, dx)
        for dy in range(-radius, radius + 1)
        for dx in range(-radius, radius + 1)
    )
    best: tuple[int, int, int, int] | None = None
    for _, _, dy, dx in offsets:
        _poll(should_stop)
        cost = 0
        count = 0
        for (source_gradient, candidate_gradient), valid_map in zip(gradients, valid, strict=True):
            rows = _overlap(source_gradient.shape[0], dy)
            cols = _overlap(source_gradient.shape[1], dx)
            if rows[1] <= rows[0] or cols[1] <= cols[0]:
                continue
            left = source_gradient[rows[0] : rows[1], cols[0] : cols[1]]
            right = candidate_gradient[rows[2] : rows[3], cols[2] : cols[3]]
            absolute = np.abs(left - right)
            if valid_map is None:
                cost += int(absolute.sum(dtype=np.int64))
                count += absolute.size
            else:
                mask = (
                    valid_map[rows[0] : rows[1], cols[0] : cols[1]]
                    & valid_map[rows[2] : rows[3], cols[2] : cols[3]]
                )
                cost += int(absolute[mask].sum(dtype=np.int64))
                count += int(np.count_nonzero(mask))
        if count == 0:
            continue
        # Exact rational comparison of cost / count; strict improvement keeps the order.
        if best is None or cost * best[1] < best[0] * count:
            best = (cost, count, dy, dx)
    if best is None:
        return None, None
    cost, count, dy, dx = best
    return (
        BoundedDriftAlignment(
            shift_x=dx,
            shift_y=dy,
            search_radius_px=radius,
            compared_gradients=count,
            mean_gradient_cost=_round(cost / count),
        ),
        (dy, dx),
    )


def _max_channel_difference(source: UInt8Array, candidate: UInt8Array) -> UInt8Array:
    """Largest absolute per-channel difference, computed without uint8 wrap-around."""

    result = np.zeros(source.shape[:2], dtype=np.uint8)
    for channel in range(3):
        difference = np.abs(
            source[..., channel].astype(np.int16) - candidate[..., channel].astype(np.int16)
        ).astype(np.uint8)
        np.maximum(result, difference, out=result)
    return result


def _srgb_to_lab(rgb: UInt8Array) -> tuple[FloatArray, FloatArray, FloatArray]:
    """CIELAB (D65 white, no adaptation) of (N, 3) 8-bit sRGB samples."""

    linear = _SRGB_LINEAR[rgb]
    red, green, blue = linear[:, 0], linear[:, 1], linear[:, 2]
    channels = []
    for row, white in zip(_RGB_TO_XYZ, _D65_WHITE, strict=True):
        # Separate multiply and add ufuncs: no fused or BLAS-reordered arithmetic.
        value = red * row[0] + green * row[1] + blue * row[2]
        ratio = value / white
        channels.append(
            np.where(
                ratio > _LAB_EPSILON,
                np.cbrt(ratio),
                (_LAB_KAPPA * ratio + 16.0) / 116.0,
            )
        )
    f_x, f_y, f_z = channels
    return 116.0 * f_y - 16.0, 500.0 * (f_x - f_y), 200.0 * (f_y - f_z)


def _seventh_power(value: FloatArray) -> FloatArray:
    square = value * value
    return square * square * square * value


def ciede2000(
    lightness_1: FloatArray,
    a_1: FloatArray,
    b_1: FloatArray,
    lightness_2: FloatArray,
    a_2: FloatArray,
    b_2: FloatArray,
) -> FloatArray:
    """CIEDE2000 colour difference with kL = kC = kH = 1 (Sharma, Wu and Dalal 2005)."""

    chroma_mean = (np.sqrt(a_1 * a_1 + b_1 * b_1) + np.sqrt(a_2 * a_2 + b_2 * b_2)) / 2.0
    chroma_mean_7 = _seventh_power(chroma_mean)
    g_factor = 0.5 * (1.0 - np.sqrt(chroma_mean_7 / (chroma_mean_7 + _POW25_7)))
    a_prime_1 = (1.0 + g_factor) * a_1
    a_prime_2 = (1.0 + g_factor) * a_2
    chroma_1 = np.sqrt(a_prime_1 * a_prime_1 + b_1 * b_1)
    chroma_2 = np.sqrt(a_prime_2 * a_prime_2 + b_2 * b_2)
    chroma_product = chroma_1 * chroma_2
    zero_chroma = chroma_product == 0

    hue_1 = np.arctan2(b_1, a_prime_1)
    hue_1 = hue_1 + 2.0 * math.pi * (hue_1 < 0)
    hue_1 = np.where((np.abs(a_prime_1) + np.abs(b_1)) == 0, 0.0, hue_1)
    hue_2 = np.arctan2(b_2, a_prime_2)
    hue_2 = hue_2 + 2.0 * math.pi * (hue_2 < 0)
    hue_2 = np.where((np.abs(a_prime_2) + np.abs(b_2)) == 0, 0.0, hue_2)

    delta_lightness = lightness_2 - lightness_1
    delta_chroma = chroma_2 - chroma_1
    # The modular hue difference stays within [-pi, pi]; it is 0 for a zero chroma.
    delta_hue = hue_2 - hue_1
    delta_hue = delta_hue - 2.0 * math.pi * (delta_hue > math.pi)
    delta_hue = delta_hue + 2.0 * math.pi * (delta_hue < -math.pi)
    delta_hue = np.where(zero_chroma, 0.0, delta_hue)
    delta_big_hue = 2.0 * np.sqrt(chroma_product) * np.sin(delta_hue / 2.0)

    lightness_mean = (lightness_1 + lightness_2) / 2.0
    chroma_prime_mean = (chroma_1 + chroma_2) / 2.0
    hue_mean = (hue_1 + hue_2) / 2.0
    hue_mean = hue_mean - (np.abs(hue_1 - hue_2) > math.pi) * math.pi
    hue_mean = hue_mean + (hue_mean < 0) * 2.0 * math.pi
    hue_mean = np.where(zero_chroma, hue_1 + hue_2, hue_mean)

    lightness_offset = (lightness_mean - 50.0) * (lightness_mean - 50.0)
    s_l = 1.0 + 0.015 * lightness_offset / np.sqrt(20.0 + lightness_offset)
    s_c = 1.0 + 0.045 * chroma_prime_mean
    t_factor = (
        1.0
        - 0.17 * np.cos(hue_mean - math.pi / 6.0)
        + 0.24 * np.cos(2.0 * hue_mean)
        + 0.32 * np.cos(3.0 * hue_mean + math.pi / 30.0)
        - 0.20 * np.cos(4.0 * hue_mean - 63.0 * math.pi / 180.0)
    )
    s_h = 1.0 + 0.015 * chroma_prime_mean * t_factor
    hue_mean_degrees = hue_mean * (180.0 / math.pi)
    exponent = (hue_mean_degrees - 275.0) / 25.0
    delta_theta = (30.0 * math.pi / 180.0) * np.exp(-(exponent * exponent))
    chroma_prime_mean_7 = _seventh_power(chroma_prime_mean)
    r_c = 2.0 * np.sqrt(chroma_prime_mean_7 / (chroma_prime_mean_7 + _POW25_7))
    r_t = -np.sin(2.0 * delta_theta) * r_c

    lightness_term = delta_lightness / s_l
    chroma_term = delta_chroma / s_c
    hue_term = delta_big_hue / s_h
    squared = (
        lightness_term * lightness_term
        + chroma_term * chroma_term
        + hue_term * hue_term
        + r_t * chroma_term * hue_term
    )
    result: FloatArray = np.sqrt(squared)
    return result


def delta_e00_rgb(first: UInt8Array, second: UInt8Array) -> FloatArray:
    """CIEDE2000 between matching (N, 3) 8-bit sRGB samples, with the metric's colour path."""

    return ciede2000(*_srgb_to_lab(first), *_srgb_to_lab(second))


def _quantized_delta_e(
    source: UInt8Array,
    candidate: UInt8Array,
    needed: BoolArray,
    should_stop: StopPredicate,
) -> tuple[UInt16Array, bool]:
    """CIEDE2000 x 100 per pixel (uint16), computed in strips where ``needed`` is set.

    Pixels outside ``needed`` are 0 (they are identical or never summarized). A
    non-finite difference is stored as the largest quantum, so it can only fail.
    """

    height, width = needed.shape
    quantized = np.zeros((height, width), dtype=np.uint16)
    finite = True
    rows_per_strip = max(1, STRIP_PIXELS // max(1, width))
    for start in range(0, height, rows_per_strip):
        _poll(should_stop)
        stop = min(height, start + rows_per_strip)
        selected = needed[start:stop]
        if not selected.any():
            continue
        lab_1 = _srgb_to_lab(source[start:stop][selected])
        lab_2 = _srgb_to_lab(candidate[start:stop][selected])
        difference = ciede2000(*lab_1, *lab_2)
        scaled = np.rint(difference * METRIC_QUANTUM_SCALE)
        bad = ~np.isfinite(scaled)
        if bad.any():
            finite = False
            scaled[bad] = _QUANTUM_MAX
        strip = quantized[start:stop]
        strip[selected] = np.minimum(scaled, _QUANTUM_MAX).astype(np.uint16)
    return quantized, finite


def _p95_index(count: int) -> int:
    """Zero-based rank of the inverted-CDF 95th percentile of ``count`` values."""

    return (P95_PERCENT * count + 99) // 100 - 1


def _box_count(mask: BoolArray, radius: int, pad_value: bool) -> Int32Array:
    """Set pixels in each (2r + 1)^2 square, treating outside the frame as ``pad_value``."""

    size = 2 * radius + 1
    padded = np.pad(mask, radius, mode="constant", constant_values=pad_value)
    columns = np.zeros((padded.shape[0], padded.shape[1] + 1), dtype=np.int32)
    np.cumsum(padded, axis=1, dtype=np.int32, out=columns[:, 1:])
    del padded
    horizontal = columns[:, size:] - columns[:, :-size]
    del columns
    rows = np.zeros((horizontal.shape[0] + 1, horizontal.shape[1]), dtype=np.int32)
    np.cumsum(horizontal, axis=0, dtype=np.int32, out=rows[1:])
    del horizontal
    result: Int32Array = rows[size:] - rows[:-size]
    return result


def _dilate(mask: BoolArray, radius: int) -> BoolArray:
    if radius == 0:
        return mask.copy()
    result: BoolArray = _box_count(mask, radius, False) > 0
    return result


def _erode(mask: BoolArray, radius: int, *, border: bool) -> BoolArray:
    if radius == 0:
        return mask.copy()
    size = 2 * radius + 1
    result: BoolArray = _box_count(mask, radius, border) == size * size
    return result


def _opening(mask: BoolArray, radius: int) -> BoolArray:
    """Square opening; the frame border never erodes (fail-closed: keeps more change)."""

    if radius == 0:
        return mask
    return _dilate(_erode(mask, radius, border=True), radius)


def largest_component(
    mask: BoolArray, should_stop: StopPredicate
) -> tuple[int, tuple[int, int, int, int] | None]:
    """Pixel count and half-open box (x0, y0, x1, y1) of the largest 8-connected set.

    Runs of set pixels are joined by a vectorized union-find: a run touches each run of
    the next row that overlaps its columns widened by one pixel on both sides. Ties keep
    the component with the smallest first run, so the result is unique.
    """

    height, width = mask.shape
    if not mask.any():
        return 0, None
    padded = np.zeros((height, width + 2), dtype=np.int8)
    padded[:, 1:-1] = mask
    edges = np.diff(padded, axis=1)
    del padded
    start_rows, start_cols = np.nonzero(edges == 1)
    end_rows, end_cols = np.nonzero(edges == -1)
    del edges
    stride = width + 2
    start_rows = start_rows.astype(np.int64)
    start_cols = start_cols.astype(np.int64)
    end_cols = end_cols.astype(np.int64)
    start_key = start_rows * stride + start_cols
    end_key = end_rows.astype(np.int64) * stride + end_cols
    next_row = (start_rows + 1) * stride
    # Run b of the next row touches run a when start_b <= end_a and end_b >= start_a
    # (ends are exclusive, so this is 8-connectivity).
    low = np.searchsorted(end_key, next_row + start_cols, side="left")
    high = np.searchsorted(start_key, next_row + end_cols, side="right")
    counts = np.maximum(high - low, 0)
    total = int(counts.sum(dtype=np.int64))
    runs = start_rows.size
    parent = np.arange(runs, dtype=np.int64)
    if total:
        first = np.repeat(np.arange(runs, dtype=np.int64), counts)
        offsets = np.arange(total, dtype=np.int64) - np.repeat(np.cumsum(counts) - counts, counts)
        second = np.repeat(low, counts) + offsets
        while True:
            _poll(should_stop)
            root_first = parent[first]
            root_second = parent[second]
            if np.array_equal(root_first, root_second):
                break
            smaller = np.minimum(root_first, root_second)
            # Hook each root to the smallest root it touches, then compress every path.
            np.minimum.at(parent, root_first, smaller)
            np.minimum.at(parent, root_second, smaller)
            while True:
                compressed = parent[parent]
                if np.array_equal(compressed, parent):
                    break
                parent = compressed
    lengths = end_cols - start_cols
    sizes = np.bincount(parent, weights=lengths, minlength=runs).astype(np.int64)
    root = int(np.argmax(sizes))
    members = parent == root
    box = (
        int(start_cols[members].min()),
        int(start_rows[members].min()),
        int(end_cols[members].max()),
        int(start_rows[members].max()) + 1,
    )
    return int(sizes[root]), box


def _area_metrics(
    area: BoolArray,
    changed: BoolArray,
    quantized: UInt16Array,
    opening_px: int,
    window_px: int,
    canvas_pixels: int,
    origin: tuple[int, int],
    should_stop: StopPredicate,
) -> BoundedDriftAreaMetrics | None:
    pixels = int(np.count_nonzero(area))
    if pixels == 0:
        return None
    changed_area = changed & area
    changed_pixels = int(np.count_nonzero(changed_area))
    opened = _opening(changed_area, opening_px)
    del changed_area
    component_pixels, box = largest_component(opened, should_stop)
    del opened
    values = quantized[area]
    mean = int(values.sum(dtype=np.int64)) / (pixels * METRIC_QUANTUM_SCALE)
    rank = _p95_index(pixels)
    p95 = int(np.partition(values, rank)[rank]) / METRIC_QUANTUM_SCALE
    del values
    local = _max_local_mean(area, quantized, window_px)
    return BoundedDriftAreaMetrics(
        pixels=pixels,
        changed_pixels=changed_pixels,
        leak_ratio=_round(changed_pixels / pixels),
        largest_component_pixels=component_pixels,
        largest_component_fraction=_round(component_pixels / canvas_pixels),
        largest_component_box=(
            None
            if box is None
            else BoundedDriftBox(
                x0=box[0] + origin[0],
                y0=box[1] + origin[1],
                x1=box[2] + origin[0],
                y1=box[3] + origin[1],
            )
        ),
        delta_e_mean=_round(mean),
        delta_e_p95=_round(p95),
        max_local_delta_e=_round(mean if local is None else local),
    )


def _window_sums(values: npt.NDArray[np.int64], window: int) -> npt.NDArray[np.int64]:
    """Sums over every window x window square fully inside the frame."""

    columns = np.zeros((values.shape[0], values.shape[1] + 1), dtype=np.int64)
    np.cumsum(values, axis=1, dtype=np.int64, out=columns[:, 1:])
    horizontal = columns[:, window:] - columns[:, :-window]
    del columns
    rows = np.zeros((horizontal.shape[0] + 1, horizontal.shape[1]), dtype=np.int64)
    np.cumsum(horizontal, axis=0, dtype=np.int64, out=rows[1:])
    del horizontal
    result: npt.NDArray[np.int64] = rows[window:] - rows[:-window]
    return result


def _max_local_mean(area: BoolArray, quantized: UInt16Array, window_px: int) -> float | None:
    """Largest mean over windows at least half inside ``area`` (None when none exists)."""

    height, width = area.shape
    window = min(window_px, height, width)
    rows = np.flatnonzero(area.any(axis=1))
    cols = np.flatnonzero(area.any(axis=0))
    # Only windows touching the area's bounding box can qualify.
    top = max(0, int(rows[0]) - window + 1)
    bottom = min(height, int(rows[-1]) + window)
    left = max(0, int(cols[0]) - window + 1)
    right = min(width, int(cols[-1]) + window)
    region = area[top:bottom, left:right]
    if min(region.shape) < window:
        return None
    weights = np.where(region, quantized[top:bottom, left:right], 0).astype(np.int64)
    sums = _window_sums(weights, window)
    del weights
    counts = _window_sums(region.astype(np.int64), window)
    eligible = counts * 2 >= window * window
    if not eligible.any():
        return None
    means = sums[eligible] / counts[eligible]
    return float(means.max()) / METRIC_QUANTUM_SCALE


def _tile_metrics(
    area: BoolArray,
    changed: BoolArray,
    quantized: UInt16Array,
    tile_px: int,
    min_pixels: int,
    should_stop: StopPredicate,
) -> BoundedDriftTileMetrics | None:
    height, width = area.shape
    tiles_x = -(-width // tile_px)
    tiles_y = -(-height // tile_px)
    tile_count = tiles_x * tiles_y
    if tile_count > MAX_TILE_GROUPS or not area.any():
        return None
    tile_map = (np.arange(height, dtype=np.int32) // tile_px)[:, None] * tiles_x + (
        np.arange(width, dtype=np.int32) // tile_px
    )[None, :]
    tiles_in_area = tile_map[area]
    changed_tiles = tile_map[area & changed]
    del tile_map
    counts = np.bincount(tiles_in_area, minlength=tile_count).astype(np.int64)
    changed_counts = np.bincount(changed_tiles, minlength=tile_count).astype(np.int64)
    del changed_tiles
    group_of = _merge_tiles(counts.tolist(), tiles_x, tiles_y, min_pixels, should_stop)
    # Number the groups by their first tile in raster order, so the order is unique.
    first_tile: dict[int, int] = {}
    for tile, group in enumerate(group_of):
        if group >= 0 and group not in first_tile:
            first_tile[group] = tile
    representatives = list(first_tile)
    numbering = {group: index for index, group in enumerate(representatives)}
    tiles_per_group = [0] * len(representatives)
    group_index = np.full(tile_count, -1, dtype=np.int64)
    for tile, group in enumerate(group_of):
        if group >= 0:
            group_index[tile] = numbering[group]
            tiles_per_group[numbering[group]] += 1
    groups = group_index[tiles_in_area]
    del tiles_in_area
    _poll(should_stop)
    keys = np.sort(groups * (_QUANTUM_MAX + 1) + quantized[area].astype(np.int64))
    pixels_per_group = np.bincount(groups, minlength=len(representatives)).astype(np.int64)
    del groups
    changed_per_group = np.zeros(len(representatives), dtype=np.int64)
    np.add.at(changed_per_group, group_index[group_index >= 0], changed_counts[group_index >= 0])
    starts = np.cumsum(pixels_per_group) - pixels_per_group
    reports: list[BoundedDriftTile] = []
    for index, group in enumerate(representatives):
        count = int(pixels_per_group[index])
        value = int(keys[int(starts[index]) + _p95_index(count)]) & _QUANTUM_MAX
        tile = first_tile[group]
        reports.append(
            BoundedDriftTile(
                tile_x=tile % tiles_x,
                tile_y=tile // tiles_x,
                tiles=tiles_per_group[index],
                pixels=count,
                delta_e_p95=_round(value / METRIC_QUANTUM_SCALE),
                leak_ratio=_round(int(changed_per_group[index]) / count),
            )
        )
    worst = sorted(
        reports, key=lambda item: (-item.delta_e_p95, -item.leak_ratio, item.tile_y, item.tile_x)
    )
    return BoundedDriftTileMetrics(
        groups=len(reports),
        max_delta_e_p95=max(item.delta_e_p95 for item in reports),
        max_leak_ratio=max(item.leak_ratio for item in reports),
        worst=tuple(worst[:MAX_REPORTED_TILES]),
    )


def _merge_tiles(
    counts: list[int],
    tiles_x: int,
    tiles_y: int,
    min_pixels: int,
    should_stop: StopPredicate,
) -> list[int]:
    """Merge each tile group below ``min_pixels`` into its largest 4-neighbour group.

    The smallest group merges first (ties: the lowest group id); the receiving group is
    the adjacent non-empty group with the most pixels (ties: the lowest group id). A
    group with no non-empty neighbour stays as it is. Returns the group of every tile,
    or -1 for a tile without compared pixels.
    """

    group_of = [tile if count > 0 else -1 for tile, count in enumerate(counts)]
    members = {tile: [tile] for tile, count in enumerate(counts) if count > 0}
    size = {tile: count for tile, count in enumerate(counts) if count > 0}
    heap = [(count, tile) for tile, count in size.items() if count < min_pixels]
    heapq.heapify(heap)
    iterations = 0
    while heap:
        iterations += 1
        if iterations % _MERGE_POLL_INTERVAL == 0:
            _poll(should_stop)
        count, group = heapq.heappop(heap)
        if group not in members or size[group] != count:
            continue
        best: tuple[int, int] | None = None
        for tile in members[group]:
            row, column = divmod(tile, tiles_x)
            for neighbour_row, neighbour_column in (
                (row - 1, column),
                (row + 1, column),
                (row, column - 1),
                (row, column + 1),
            ):
                if not (0 <= neighbour_row < tiles_y and 0 <= neighbour_column < tiles_x):
                    continue
                neighbour = group_of[neighbour_row * tiles_x + neighbour_column]
                if neighbour < 0 or neighbour == group:
                    continue
                candidate = (-size[neighbour], neighbour)
                if best is None or candidate < best:
                    best = candidate
        if best is None:
            continue
        target = best[1]
        for tile in members[group]:
            group_of[tile] = target
        members[target].extend(members.pop(group))
        size[target] += size.pop(group)
        if size[target] < min_pixels:
            heapq.heappush(heap, (size[target], target))
    return group_of


def _block_sums(values: UInt8Array | BoolArray, factor: int) -> npt.NDArray[np.int64]:
    """Exact sums over factor x factor blocks; the one resampling path for image and mask."""

    rows = values.shape[0] // factor
    cols = values.shape[1] // factor
    cropped = values[: rows * factor, : cols * factor]
    result: npt.NDArray[np.int64] = np.sum(
        cropped.reshape(rows, factor, cols, factor), axis=(1, 3), dtype=np.int64
    )
    return result


def _sobel_magnitude(grid: npt.NDArray[np.int64], scale: float) -> FloatArray:
    """Sobel magnitude of an integer grid on its interior, divided by 8 * ``scale``."""

    gx = (grid[:-2, 2:] + 2 * grid[1:-1, 2:] + grid[2:, 2:]) - (
        grid[:-2, :-2] + 2 * grid[1:-1, :-2] + grid[2:, :-2]
    )
    gy = (grid[2:, :-2] + 2 * grid[2:, 1:-1] + grid[2:, 2:]) - (
        grid[:-2, :-2] + 2 * grid[:-2, 1:-1] + grid[:-2, 2:]
    )
    gx_float = gx.astype(np.float64)
    gy_float = gy.astype(np.float64)
    result: FloatArray = np.sqrt(gx_float * gx_float + gy_float * gy_float) / (
        SOBEL_NORMALIZER * scale
    )
    return result


def _box_sum_float(values: FloatArray, radius: int) -> FloatArray:
    """Sums over (2r + 1)^2 squares centred inside the frame, by sequential cumsums."""

    size = 2 * radius + 1
    columns = np.zeros((values.shape[0], values.shape[1] + 1), dtype=np.float64)
    np.cumsum(values, axis=1, out=columns[:, 1:])
    horizontal = columns[:, size:] - columns[:, :-size]
    rows = np.zeros((horizontal.shape[0] + 1, horizontal.shape[1]), dtype=np.float64)
    np.cumsum(horizontal, axis=0, out=rows[1:])
    result: FloatArray = rows[size:] - rows[:-size]
    return result


def _structure_metrics(
    luma_source: UInt8Array,
    luma_candidate: UInt8Array,
    compared: BoolArray,
    long_side: int,
    edge_threshold: float,
    canvas_pixels: int,
    should_stop: StopPredicate,
) -> BoundedDriftStructureMetrics | None:
    height, width = compared.shape
    factor = max(1, -(-max(height, width) // long_side))
    grid_height, grid_width = height // factor, width // factor
    radius = SSIM_WINDOW // 2
    if grid_height < SSIM_WINDOW + 2 or grid_width < SSIM_WINDOW + 2:
        return None
    block = factor * factor
    source_grid = _block_sums(luma_source, factor)
    candidate_grid = _block_sums(luma_candidate, factor)
    # A cell is compared only when every one of its pixels is compared.
    cells = _block_sums(compared, factor) == block
    # The Sobel stencil needs all 3x3 cells; the result covers the interior only.
    gradient_valid = _erode(cells, 1, border=False)[1:-1, 1:-1]
    del cells
    magnitude_source = _sobel_magnitude(source_grid, float(block))
    magnitude_candidate = _sobel_magnitude(candidate_grid, float(block))
    del source_grid, candidate_grid
    _poll(should_stop)
    compared_cells = int(np.count_nonzero(gradient_valid))
    # A window counts only when all 49 of its cells are compared; outside the frame is
    # never compared, so every counted window is centred ``radius`` cells inside it.
    full = _box_count(gradient_valid, radius, False) == SSIM_WINDOW * SSIM_WINDOW
    windows = full[radius:-radius, radius:-radius]
    del full
    window_count = int(np.count_nonzero(windows))
    if window_count == 0:
        return None
    x = np.where(gradient_valid, magnitude_source, 0.0)
    y = np.where(gradient_valid, magnitude_candidate, 0.0)
    area = float(SSIM_WINDOW * SSIM_WINDOW)
    mean_x = _box_sum_float(x, radius)[windows] / area
    mean_y = _box_sum_float(y, radius)[windows] / area
    second_x = _box_sum_float(x * x, radius)[windows] / area
    second_y = _box_sum_float(y * y, radius)[windows] / area
    cross = _box_sum_float(x * y, radius)[windows] / area
    del x, y
    # Population statistics, as in Wang et al. 2004.
    variance_x = np.maximum(second_x - mean_x * mean_x, 0.0)
    variance_y = np.maximum(second_y - mean_y * mean_y, 0.0)
    covariance = cross - mean_x * mean_y
    c1 = (SSIM_K1 * SSIM_DYNAMIC_RANGE) ** 2
    c2 = (SSIM_K2 * SSIM_DYNAMIC_RANGE) ** 2
    ssim = ((2.0 * mean_x * mean_y + c1) * (2.0 * covariance + c2)) / (
        (mean_x * mean_x + mean_y * mean_y + c1) * (variance_x + variance_y + c2)
    )
    edge_ssim = min(1.0, max(-1.0, math.fsum(ssim.tolist()) / ssim.size))
    del mean_x, mean_y, second_x, second_y, cross, variance_x, variance_y, covariance, ssim

    weak = edge_threshold * EDGE_HYSTERESIS
    edges_source = gradient_valid & (magnitude_source >= edge_threshold)
    edges_candidate = gradient_valid & (magnitude_candidate >= edge_threshold)
    disappeared = edges_source & (magnitude_candidate < weak)
    appeared = edges_candidate & (magnitude_source < weak)
    source_edges = int(np.count_nonzero(edges_source))
    candidate_edges = int(np.count_nonzero(edges_candidate))
    lost = int(np.count_nonzero(disappeared))
    gained = int(np.count_nonzero(appeared))
    denominator = source_edges + candidate_edges
    # Two empty edge sets agree completely (PM triage 9).
    dice = 1.0 if denominator == 0 else 1.0 - (lost + gained) / denominator
    component_cells, _ = largest_component(disappeared | appeared, should_stop)
    component_pixels = min(canvas_pixels, component_cells * block)
    return BoundedDriftStructureMetrics(
        downsample_factor=factor,
        grid_width=grid_width,
        grid_height=grid_height,
        compared_cells=compared_cells,
        ssim_windows=window_count,
        edge_ssim=_round(edge_ssim),
        edge_dice=_round(dice),
        source_edge_cells=source_edges,
        candidate_edge_cells=candidate_edges,
        disappeared_edge_cells=lost,
        appeared_edge_cells=gained,
        largest_structural_component_pixels=component_pixels,
        largest_structural_component_fraction=_round(component_pixels / canvas_pixels),
    )


def _seam_metrics(
    final_rgb: UInt8Array,
    raw_rgb: UInt8Array,
    luma_final: UInt8Array,
    composite_mask: BoolArray,
    settings: BoundedDriftSettings,
    should_stop: StopPredicate,
) -> tuple[BoundedDriftSeamMetrics | None, set[str]]:
    """The two seam terms of a composite final and the codes of what was unmeasurable.

    Luma term: the excess Sobel magnitude of the composite over the raw in a band across
    the mask boundary (PM triage 3). The frame border is not a seam: erosion treats
    outside the frame as inside the mask. Only pixels whose full 3x3 Sobel stencil lies
    in the frame are measured.

    Tone term: for a pixel pair across the boundary, ``F(p) - F(q)`` equals the raw's own
    step ``R(p) - R(q)`` plus ``R(q) - S(q)``, where ``F = S`` outside the mask. The
    second part is what the composite adds; its coherent component is the difference of
    the raw's and the composite's mean colour in a ring outside the mask (``_tone_steps``).
    """

    geometry = settings.seam
    band_px = geometry.seam_band_px
    band = _dilate(composite_mask, band_px) & ~_erode(composite_mask, band_px, border=True)
    band[0, :] = False
    band[-1, :] = False
    band[:, 0] = False
    band[:, -1] = False
    height, width = band.shape
    values: list[UInt16Array] = []
    rows_per_strip = max(1, STRIP_PIXELS // max(1, width))
    final = luma_final.astype(np.int32)
    raw = _luma(raw_rgb).astype(np.int32)
    for start in range(1, height - 1, rows_per_strip):
        _poll(should_stop)
        stop = min(height - 1, start + rows_per_strip)
        rows, cols = np.nonzero(band[start:stop])
        if rows.size == 0:
            continue
        rows = rows + start
        excess = _pointwise_sobel(final, rows, cols) - _pointwise_sobel(raw, rows, cols)
        scaled = np.rint(np.maximum(excess, 0.0) * METRIC_QUANTUM_SCALE)
        values.append(np.minimum(scaled, _QUANTUM_MAX).astype(np.uint16))
    # Free the full-canvas luma copies before the tone pass allocates its ring.
    del final, raw, band
    if not values:
        return None, {"seam_band_empty"}
    joined = np.concatenate(values)
    count = joined.size
    rank = _p95_index(count)
    excess_mean = _round(int(joined.sum(dtype=np.int64)) / (count * METRIC_QUANTUM_SCALE))
    excess_p95 = _round(int(np.partition(joined, rank)[rank]) / METRIC_QUANTUM_SCALE)
    del joined
    tone = _tone_steps(final_rgb, raw_rgb, composite_mask, settings, should_stop)
    return (
        BoundedDriftSeamMetrics(
            band_px=band_px,
            band_pixels=count,
            excess_mean=excess_mean,
            excess_p95=excess_p95,
            tone_guard_px=geometry.tone_guard_px,
            tone_cell_px=geometry.tone_cell_px,
            tone_ring_pixels=tone.ring_pixels,
            tone_cells=tone.cells,
            tone_step_ring=tone.ring_step,
            tone_step_cell_max=tone.cell_max,
        ),
        tone.unavailable,
    )


@dataclass(frozen=True, slots=True)
class _ToneSteps:
    ring_pixels: int
    cells: int
    ring_step: float | None
    cell_max: float | None
    unavailable: set[str]


def _tone_steps(
    final_rgb: UInt8Array,
    raw_rgb: UInt8Array,
    composite_mask: BoolArray,
    settings: BoundedDriftSettings,
    should_stop: StopPredicate,
) -> _ToneSteps:
    """CIEDE2000 between the raw's and the composite's mean CIELAB in the tone ring.

    The ring is the pixels outside the mask farther than ``tone_guard_px`` and at most
    ``tone_guard_px + seam_band_px`` away (square distance), so the raw's own edge spill
    stays out of it. It is judged as a whole and per ``tone_cell_px`` cell with at least
    ``min_tone_cell_pixels`` ring pixels. A grid with more than ``MAX_TILE_GROUPS`` cells
    is judged as a whole only and reported unavailable per cell (fail-closed). Sums are
    accumulated per strip in input order, so the result is deterministic.
    """

    geometry = settings.seam
    guard = geometry.tone_guard_px
    ring = _dilate(composite_mask, guard + geometry.seam_band_px)
    ring &= ~_dilate(composite_mask, guard)
    ring_pixels = int(np.count_nonzero(ring))
    if ring_pixels == 0:
        return _ToneSteps(0, 0, None, None, {"seam_tone_ring_empty"})
    height, width = ring.shape
    cell = geometry.tone_cell_px
    cells_x = -(-width // cell)
    cell_count = cells_x * -(-height // cell)
    per_cell = cell_count <= MAX_TILE_GROUPS
    bins = cell_count if per_cell else 1
    counts = np.zeros(bins, dtype=np.int64)
    # Rows 0-2 hold the raw's L*, a*, b* sums and rows 3-5 the composite's.
    sums = np.zeros((6, bins), dtype=np.float64)
    rows_per_strip = max(1, STRIP_PIXELS // max(1, width))
    for start in range(0, height, rows_per_strip):
        _poll(should_stop)
        stop = min(height, start + rows_per_strip)
        rows, cols = np.nonzero(ring[start:stop])
        if rows.size == 0:
            continue
        rows = rows + start
        ids = (
            (rows // cell) * cells_x + cols // cell
            if per_cell
            else np.zeros(rows.size, dtype=np.int64)
        )
        counts += np.bincount(ids, minlength=bins)
        for offset, image in ((0, raw_rgb), (3, final_rgb)):
            for channel, values in enumerate(_srgb_to_lab(image[rows, cols])):
                sums[offset + channel] += np.bincount(ids, weights=values, minlength=bins)
    del ring
    totals = np.asarray([math.fsum(row.tolist()) for row in sums], dtype=np.float64)
    ring_step = _mean_colour_steps(totals[:, None] / ring_pixels)[0]
    cells = 0
    cell_max: float | None = None
    unavailable: set[str] = set()
    if not per_cell:
        unavailable.add("seam_tone_cells_unavailable")
    else:
        judged = counts >= geometry.min_tone_cell_pixels
        cells = int(np.count_nonzero(judged))
        if cells:
            cell_max = max(_mean_colour_steps(sums[:, judged] / counts[judged]))
    return _ToneSteps(ring_pixels, cells, ring_step, cell_max, unavailable)


def _mean_colour_steps(means: FloatArray) -> list[float]:
    """Quantized CIEDE2000 of each column's raw mean (rows 0-2) and final mean (rows 3-5).

    A non-finite difference becomes the largest quantum, so it can only fail.
    """

    differences = ciede2000(means[0], means[1], means[2], means[3], means[4], means[5])
    scaled = np.rint(differences * METRIC_QUANTUM_SCALE)
    scaled[~np.isfinite(scaled)] = _QUANTUM_MAX
    quantized = np.minimum(scaled, _QUANTUM_MAX).astype(np.int64)
    return [_round(int(value) / METRIC_QUANTUM_SCALE) for value in quantized.tolist()]


def _pointwise_sobel(luma: npt.NDArray[np.int32], rows: Int64Array, cols: Int64Array) -> FloatArray:
    def at(row_offset: int, col_offset: int) -> npt.NDArray[np.int32]:
        sampled: npt.NDArray[np.int32] = luma[rows + row_offset, cols + col_offset]
        return sampled

    gx = (at(-1, 1) + 2 * at(0, 1) + at(1, 1)) - (at(-1, -1) + 2 * at(0, -1) + at(1, -1))
    gy = (at(1, -1) + 2 * at(1, 0) + at(1, 1)) - (at(-1, -1) + 2 * at(-1, 0) + at(-1, 1))
    gx_float = gx.astype(np.float64)
    gy_float = gy.astype(np.float64)
    result: FloatArray = np.sqrt(gx_float * gx_float + gy_float * gy_float) / SOBEL_NORMALIZER
    return result

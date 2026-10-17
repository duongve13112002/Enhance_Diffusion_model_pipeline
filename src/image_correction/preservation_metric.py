"""Alignment-normalised tiled exterior-preservation metric (R-060, N066 rank 1).

The metric compares a raw editor candidate with its source outside the reviewed support
mask. It estimates a global sub-pixel translation by masked normalised cross-correlation,
optionally re-aligns each exterior tile by a bounded integer search, fits a per-channel colour
gain and offset on the exterior, and then scores every fully exterior tile by its mean
CIE76 colour difference and its gradient-magnitude residual. All tuning values arrive
through :class:`PreservationMetricParameters`; the module holds no deployment choice.

The result is a diagnostic. A report-mode measurement is never an acceptance record, and
every failure path returns an explicit non-pass state instead of a neutral score.
"""

from __future__ import annotations

import hashlib
import json
import math
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Any, Final, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from image_correction.contracts import Sha256Digest

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray
    from PIL import Image

ALIGNED_TILED_RESIDUAL_V1: Final = "aligned_tiled_residual_v1"
SUPPORTED_METRIC_IDS: Final = frozenset({ALIGNED_TILED_RESIDUAL_V1})
# Artifact-bound: bumped whenever the measurement arithmetic changes, so a calibration
# manifest recorded against older arithmetic is stale and cannot authorise a gate.
# Version 2 scores partial exterior tiles and adds the measured-coverage floor.
PRESERVATION_METRIC_IMPLEMENTATION_VERSION: Final = "2"

# Protocol-bound: a report lists at most this many flagged tile origins so one record
# stays bounded; the flagged counts are exact and the list says when it is truncated.
MAX_REPORTED_FLAGGED_TILES: Final = 64
# Protocol-bound numeric guard: how far past the canvas edge an edge-replicated sample may
# lie and still count as valid evidence (half a pixel).
_SAMPLE_TOLERANCE_PX: Final = 0.5
# Protocol-bound numeric guard: windows whose variance falls below this carry no texture.
_VARIANCE_FLOOR: Final = 1e-6
# Artifact-bound: CIE 1931 sRGB (D65) to XYZ matrix, D65 white point and CIELAB constants.
_SRGB_TO_XYZ: Final = (
    (0.4124564, 0.3575761, 0.1804375),
    (0.2126729, 0.7151522, 0.0721750),
    (0.0193339, 0.1191920, 0.9503041),
)
_D65_WHITE: Final = (0.95047, 1.0, 1.08883)
_LAB_EPSILON: Final = 216.0 / 24389.0
_LAB_KAPPA: Final = 24389.0 / 27.0

UnitRatio = Annotated[StrictFloat, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
FiniteFloat = Annotated[StrictFloat, Field(allow_inf_nan=False)]


class PreservationMetricError(Exception):
    """A measurement could not be completed; ``code`` is a stable reason."""

    def __init__(self, code: PreservationReasonCode) -> None:
        super().__init__(code.value)
        self.code = code


class PreservationReasonCode(StrEnum):
    """Stable reasons for a non-measured preservation state."""

    GLOBAL_EDIT = "global_edit_not_applicable"
    EMPTY_EXTERIOR = "empty_exterior"
    EXTERIOR_REMOVED_BY_MARGIN = "exterior_removed_by_margin"
    SUPPORT_MASK_MISSING = "support_mask_missing"
    SUPPORT_MASK_INVALID = "support_mask_invalid"
    ALPHA_MODE_UNSUPPORTED = "alpha_mode_unsupported"
    PIXEL_MODE_MISMATCH = "pixel_mode_mismatch"
    CANVAS_MISMATCH = "canvas_mismatch"
    INSUFFICIENT_EXTERIOR_TILES = "insufficient_exterior_tiles"
    INSUFFICIENT_MEASURED_EXTERIOR = "insufficient_measured_exterior"
    REGISTRATION_OUT_OF_BOUNDS = "registration_out_of_bounds"
    COLOUR_FIT_OUT_OF_BOUNDS = "colour_fit_out_of_bounds"
    NON_FINITE_MEASUREMENT = "non_finite_measurement"
    COMPUTATION_ERROR = "computation_error"


class PreservationMetricParameters(BaseModel):
    """Every tuning value of the metric; the calibration manifest pins the same fields."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    metric_id: StrictStr
    tile_px: StrictInt = Field(ge=8, le=512)
    exterior_margin_px: StrictInt = Field(ge=0, le=256)
    max_registration_shift_px: FiniteFloat = Field(ge=0.0, allow_inf_nan=False)
    registration_min_overlap_fraction: FiniteFloat = Field(gt=0.0, le=1.0)
    registration_trim_fraction: FiniteFloat = Field(ge=0.0, lt=0.5)
    local_shift_radius_px: StrictInt = Field(ge=0, le=16)
    colour_fit_trim_fraction: FiniteFloat = Field(ge=0.0, lt=0.5)
    colour_fit_max_samples: StrictInt = Field(ge=1_024, le=16_777_216)
    max_colour_gain_deviation: FiniteFloat = Field(ge=0.0, le=1.0)
    max_colour_offset: FiniteFloat = Field(ge=0.0, le=255.0)
    min_exterior_tiles: StrictInt = Field(ge=1, le=1_000_000)
    # Every tile with a usable exterior pixel is scored for flags; it counts as clean evidence
    # only when its usable pixels cover at least this share of it.
    min_tile_exterior_fraction: FiniteFloat = Field(gt=0.0, le=1.0)
    # Share of the pixels outside the support mask that must be scored; margin, halo and
    # unscored tiles all count as unmeasured, so unmeasured damage cannot read as a pass.
    min_measured_exterior_fraction: FiniteFloat = Field(gt=0.0, le=1.0)
    tile_delta_e_threshold: FiniteFloat = Field(gt=0.0, allow_inf_nan=False)
    tile_structure_threshold: FiniteFloat = Field(gt=0.0, allow_inf_nan=False)
    pass_max_flagged_tile_ratio: UnitRatio
    reject_above_flagged_tile_ratio: UnitRatio

    @field_validator("metric_id")
    @classmethod
    def validate_supported_metric(cls, value: str) -> str:
        if value not in SUPPORTED_METRIC_IDS:
            raise ValueError(f"preservation metric {value!r} is unsupported; not implemented")
        return value

    @model_validator(mode="after")
    def validate_decision_band(self) -> Self:
        if self.pass_max_flagged_tile_ratio > self.reject_above_flagged_tile_ratio:
            raise ValueError(
                "pass_max_flagged_tile_ratio cannot exceed reject_above_flagged_tile_ratio"
            )
        return self


class GateDecision(StrEnum):
    PASS = "pass"
    REVIEW = "review"
    REJECT = "reject"


class FlaggedTile(BaseModel):
    """Origin and scores of one flagged tile, in source-canvas pixels."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    x: StrictInt = Field(ge=0)
    y: StrictInt = Field(ge=0)
    delta_e: FiniteFloat = Field(ge=0.0)
    structure_residual: FiniteFloat = Field(ge=0.0)


class PreservationMeasurement(BaseModel):
    """Finite measurements of one completed exterior comparison."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    exterior_pixels: StrictInt = Field(gt=0)
    measured_exterior_fraction: UnitRatio
    evaluated_tiles: StrictInt = Field(gt=0)
    excluded_tiles: StrictInt = Field(ge=0)
    flagged_tiles: StrictInt = Field(ge=0)
    flagged_tile_ratio: UnitRatio
    shift_dy_px: FiniteFloat
    shift_dx_px: FiniteFloat
    registration_peak: FiniteFloat = Field(ge=0.0)
    locally_shifted_tiles: StrictInt = Field(ge=0)
    colour_gain: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    colour_offset: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    mean_tile_delta_e: FiniteFloat = Field(ge=0.0)
    max_tile_delta_e: FiniteFloat = Field(ge=0.0)
    mean_tile_structure_residual: FiniteFloat = Field(ge=0.0)
    max_tile_structure_residual: FiniteFloat = Field(ge=0.0)
    flagged_tile_origins: tuple[FlaggedTile, ...] = Field(max_length=MAX_REPORTED_FLAGGED_TILES)
    flagged_tile_origins_truncated: StrictBool

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        if self.flagged_tiles > self.evaluated_tiles:
            raise ValueError("flagged tiles exceed the evaluated tiles")
        if len(self.flagged_tile_origins) > self.flagged_tiles:
            raise ValueError("listed flagged tiles exceed the flagged count")
        if self.flagged_tile_origins_truncated != (
            len(self.flagged_tile_origins) < self.flagged_tiles
        ):
            raise ValueError("truncation flag disagrees with the listed flagged tiles")
        return self


def gate_decision(
    measurement: PreservationMeasurement,
    parameters: PreservationMetricParameters,
) -> GateDecision:
    """Map a finished measurement to the calibrated pass, review or reject zone."""

    ratio = measurement.flagged_tile_ratio
    if ratio <= parameters.pass_max_flagged_tile_ratio:
        return GateDecision.PASS
    if ratio <= parameters.reject_above_flagged_tile_ratio:
        return GateDecision.REVIEW
    return GateDecision.REJECT


class PreservationMetricState(StrEnum):
    """Report state; no value reads as an unqualified pass.

    ``diagnostic_uncalibrated`` is the only measured state of ``report`` mode and never
    carries acceptance meaning. The three ``*_calibrated_bounds`` states exist only in
    ``gate`` mode and require a bound calibration manifest.
    """

    DIAGNOSTIC_UNCALIBRATED = "diagnostic_uncalibrated"
    NOT_APPLICABLE = "not_applicable"
    UNVERIFIABLE = "unverifiable"
    WITHIN_CALIBRATED_BOUNDS = "within_calibrated_bounds"
    NEEDS_REVIEW_CALIBRATED = "needs_review_calibrated"
    EXCEEDS_CALIBRATED_BOUNDS = "exceeds_calibrated_bounds"


_GATE_STATES = frozenset(
    {
        PreservationMetricState.WITHIN_CALIBRATED_BOUNDS,
        PreservationMetricState.NEEDS_REVIEW_CALIBRATED,
        PreservationMetricState.EXCEEDS_CALIBRATED_BOUNDS,
    }
)


class PreservationMetricReport(BaseModel):
    """Hash-bound outcome of one metric run on one raw candidate."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    metric_id: StrictStr
    mode: Annotated[str, Field(pattern="^(report|gate)$")]
    state: PreservationMetricState
    reason_code: PreservationReasonCode | None = None
    affects_outcome: StrictBool
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    support_mask_sha256: Sha256Digest | None = None
    calibration_manifest_sha256: Sha256Digest | None = None
    parameters: PreservationMetricParameters
    measurement: PreservationMeasurement | None = None

    @model_validator(mode="after")
    def validate_state_contract(self) -> Self:
        if self.metric_id != self.parameters.metric_id:
            raise ValueError("report metric id differs from its parameters")
        measured = self.state in _GATE_STATES or (
            self.state is PreservationMetricState.DIAGNOSTIC_UNCALIBRATED
        )
        if measured != (self.measurement is not None):
            raise ValueError("only a measured state carries a measurement")
        if measured != (self.reason_code is None):
            raise ValueError("a non-measured state needs exactly one reason code")
        if (self.state is PreservationMetricState.NOT_APPLICABLE) != (
            self.reason_code is PreservationReasonCode.GLOBAL_EDIT
        ):
            raise ValueError("only a declared global edit is not applicable")
        if self.mode == "report":
            if self.state in _GATE_STATES:
                raise ValueError("a report-mode run cannot hold a calibrated state")
            if self.affects_outcome or self.calibration_manifest_sha256 is not None:
                raise ValueError("report mode never affects the outcome or binds a manifest")
        else:
            if self.state is PreservationMetricState.DIAGNOSTIC_UNCALIBRATED:
                raise ValueError("a gate-mode run cannot be an uncalibrated diagnostic")
            if not self.affects_outcome or self.calibration_manifest_sha256 is None:
                raise ValueError("gate mode affects the outcome and binds its manifest")
        return self


def parameters_digest(parameters: PreservationMetricParameters) -> str:
    """SHA-256 of the canonical parameter JSON; the calibration manifest pins this value."""

    canonical = json.dumps(
        parameters.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PreservationMetricBinding(BaseModel):
    """Verifier-side metric request: parameters plus, for ``gate``, the bound manifest hash."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    parameters: PreservationMetricParameters
    calibration_manifest_sha256: Sha256Digest | None = None


def _make_report(
    *,
    binding: PreservationMetricBinding,
    mode: str,
    state: PreservationMetricState,
    source_sha256: str,
    candidate_sha256: str,
    support_mask_sha256: str | None,
    reason: PreservationReasonCode | None = None,
    measurement: PreservationMeasurement | None = None,
) -> PreservationMetricReport:
    return PreservationMetricReport(
        metric_id=binding.parameters.metric_id,
        mode=mode,
        state=state,
        reason_code=reason,
        affects_outcome=mode == "gate",
        source_sha256=source_sha256,
        candidate_sha256=candidate_sha256,
        support_mask_sha256=support_mask_sha256,
        calibration_manifest_sha256=binding.calibration_manifest_sha256,
        parameters=binding.parameters,
        measurement=measurement,
    )


def non_measured_report(
    *,
    binding: PreservationMetricBinding,
    mode: str,
    state: PreservationMetricState,
    reason: PreservationReasonCode,
    source_sha256: str,
    candidate_sha256: str,
    support_mask_sha256: str | None = None,
) -> PreservationMetricReport:
    """Explicit non-pass report for a run that never reached the measurement."""

    if state not in {PreservationMetricState.NOT_APPLICABLE, PreservationMetricState.UNVERIFIABLE}:
        raise ValueError("a non-measured report is not_applicable or unverifiable")
    return _make_report(
        binding=binding,
        mode=mode,
        state=state,
        reason=reason,
        source_sha256=source_sha256,
        candidate_sha256=candidate_sha256,
        support_mask_sha256=support_mask_sha256,
    )


def build_preservation_report(
    *,
    binding: PreservationMetricBinding,
    mode: str,
    source: Image.Image,
    candidate: Image.Image,
    support_flags: bytes | None,
    support_mask_sha256: str | None,
    global_edit: bool,
    source_sha256: str,
    candidate_sha256: str,
) -> PreservationMetricReport:
    """Run the metric on raw decoded pixels and return a report; never raises for data faults.

    ``support_flags`` holds one byte per pixel (1 inside the approved edit region). Every
    data fault becomes an explicit non-pass state; only programming errors propagate.
    """

    parameters = binding.parameters

    def finish(
        state: PreservationMetricState,
        *,
        reason: PreservationReasonCode | None = None,
        measurement: PreservationMeasurement | None = None,
    ) -> PreservationMetricReport:
        return _make_report(
            binding=binding,
            mode=mode,
            state=state,
            reason=reason,
            measurement=measurement,
            source_sha256=source_sha256,
            candidate_sha256=candidate_sha256,
            support_mask_sha256=support_mask_sha256,
        )

    if global_edit:
        return finish(
            PreservationMetricState.NOT_APPLICABLE, reason=PreservationReasonCode.GLOBAL_EDIT
        )
    if support_flags is None:
        return finish(
            PreservationMetricState.UNVERIFIABLE,
            reason=PreservationReasonCode.SUPPORT_MASK_MISSING,
        )
    try:
        import numpy as np

        width, height = source.size
        if len(support_flags) != width * height:
            raise PreservationMetricError(PreservationReasonCode.SUPPORT_MASK_INVALID)
        support = np.frombuffer(support_flags, dtype=np.uint8).reshape(height, width) > 0
        measurement = measure_exterior_preservation(source, candidate, support, parameters)
    except PreservationMetricError as error:
        # Only a declared global edit is not applicable; a local edit that leaves nothing to
        # measure is unverifiable, never a pass.
        return finish(PreservationMetricState.UNVERIFIABLE, reason=error.code)
    except (ArithmeticError, ValueError, ImportError, MemoryError):
        return finish(
            PreservationMetricState.UNVERIFIABLE, reason=PreservationReasonCode.COMPUTATION_ERROR
        )
    if mode == "report":
        return finish(PreservationMetricState.DIAGNOSTIC_UNCALIBRATED, measurement=measurement)
    decision = gate_decision(measurement, parameters)
    state = {
        GateDecision.PASS: PreservationMetricState.WITHIN_CALIBRATED_BOUNDS,
        GateDecision.REVIEW: PreservationMetricState.NEEDS_REVIEW_CALIBRATED,
        GateDecision.REJECT: PreservationMetricState.EXCEEDS_CALIBRATED_BOUNDS,
    }[decision]
    return finish(state, measurement=measurement)


def _unit_ratio(value: float) -> float:
    return min(1.0, max(0.0, value))


def measure_exterior_preservation(
    source: Image.Image,
    candidate: Image.Image,
    support: NDArray[np.bool_] | None,
    parameters: PreservationMetricParameters,
) -> PreservationMeasurement:
    """Measure exterior change; raises :class:`PreservationMetricError` when it cannot.

    ``support`` is True inside the approved edit region; ``None`` means an empty region.
    Both images must share size and a colour mode without alpha.
    """

    import numpy as np

    if source.size != candidate.size:
        raise PreservationMetricError(PreservationReasonCode.CANVAS_MISMATCH)
    if source.mode != candidate.mode:
        raise PreservationMetricError(PreservationReasonCode.PIXEL_MODE_MISMATCH)
    if source.mode not in {"L", "RGB"}:
        raise PreservationMetricError(PreservationReasonCode.ALPHA_MODE_UNSUPPORTED)
    width, height = source.size
    source_rgb = np.asarray(source.convert("RGB"), dtype=np.float32)
    candidate_rgb = np.asarray(candidate.convert("RGB"), dtype=np.float32)
    if support is None:
        support = np.zeros((height, width), dtype=np.bool_)
    if support.shape != (height, width) or support.dtype != np.bool_:
        raise PreservationMetricError(PreservationReasonCode.SUPPORT_MASK_INVALID)
    # Every pixel the editor was meant to leave alone; the coverage floor is measured on it.
    unsupported_pixels = int((~support).sum())
    if unsupported_pixels == 0:
        raise PreservationMetricError(PreservationReasonCode.EMPTY_EXTERIOR)
    outside = ~_dilate(support, parameters.exterior_margin_px)
    # One pixel of halo keeps gradient taps from reading a possibly edited support pixel.
    exterior = ~_dilate(~outside, 1)
    if not exterior.any():
        raise PreservationMetricError(PreservationReasonCode.EXTERIOR_REMOVED_BY_MARGIN)
    tile = parameters.tile_px

    source_luma = _luma(source_rgb)
    candidate_luma = _luma(candidate_rgb)
    shift_dy, shift_dx, peak = _estimate_shift(source_luma, candidate_luma, exterior, parameters)
    robust = _registration_inliers(
        source_luma, candidate_luma, exterior, (shift_dy, shift_dx), parameters
    )
    if robust is not None:
        shift_dy, shift_dx, peak = _estimate_shift(source_luma, candidate_luma, robust, parameters)
    if math.hypot(shift_dy, shift_dx) > parameters.max_registration_shift_px:
        raise PreservationMetricError(PreservationReasonCode.REGISTRATION_OUT_OF_BOUNDS)
    aligned, in_canvas = _translate(candidate_rgb, shift_dy, shift_dx)
    valid = ~_dilate(~in_canvas, 1)

    # Fit colour before the local search so a global colour change cannot steer tile shifts.
    gain, offset = _fit_colour(source_rgb, aligned, exterior & valid, parameters)
    fitted = np.clip(aligned * gain + offset, 0.0, 255.0)
    # Structure is computed on the contiguous image, then travels with the pixels so tile
    # shifts cannot create seams in the gradient.
    stacked = np.concatenate((fitted, _lightness_gradient(fitted)[..., None]), axis=-1)
    # Every tile holding a usable exterior pixel is scored, so damage beside the mask edge or
    # the shifted canvas border cannot hide in an unscored tile. Only tiles whose usable
    # pixels reach ``min_tile_exterior_fraction`` count as clean evidence; a smaller tile can
    # add a flag (and is then counted as evaluated) but never dilutes the flagged ratio.
    canvas_tiles = _tile_sum(np.ones((height, width), dtype=np.float32), tile)
    usable = exterior & valid
    usable_tiles = _tile_sum(usable.astype(np.float32), tile)
    has_usable = usable_tiles > 0
    eligible = has_usable & (usable_tiles >= parameters.min_tile_exterior_fraction * canvas_tiles)
    choice_shifts, matched = _local_alignment(
        source_luma, _luma(fitted), valid, usable, has_usable, parameters
    )
    evaluated = eligible & matched
    partial = has_usable & ~eligible & matched
    scored = evaluated | partial
    exterior_tile_count = int((_tile_sum(exterior.astype(np.float32), tile) > 0).sum())
    if int(evaluated.sum()) < parameters.min_exterior_tiles:
        raise PreservationMetricError(PreservationReasonCode.INSUFFICIENT_EXTERIOR_TILES)
    stacked, valid = _apply_local_shifts(stacked, valid, choice_shifts, scored, tile)
    scored_mask = _upsample(scored, tile, height, width) & valid & exterior
    # The coverage floor counts clean-evidence tiles only, as before partial tiles were scored.
    pixel_mask = scored_mask & _upsample(evaluated, tile, height, width)
    measured_fraction = _unit_ratio(float(pixel_mask.sum()) / unsupported_pixels)
    if measured_fraction < parameters.min_measured_exterior_fraction:
        raise PreservationMetricError(PreservationReasonCode.INSUFFICIENT_MEASURED_EXTERIOR)

    delta_e = np.zeros((height, width), dtype=np.float32)
    delta_e[scored_mask] = _delta_e76(source_rgb[scored_mask], stacked[..., :3][scored_mask])
    structure = np.zeros((height, width), dtype=np.float32)
    structure[scored_mask] = np.abs(_lightness_gradient(source_rgb) - stacked[..., 3])[scored_mask]

    weights = _tile_sum(scored_mask.astype(np.float32), tile)
    with np.errstate(invalid="ignore", divide="ignore"):
        tile_delta_e = _tile_sum(delta_e, tile) / weights
        tile_structure = _tile_sum(structure, tile) / weights
    if not (
        np.isfinite(tile_delta_e[scored]).all()
        and np.isfinite(tile_structure[scored]).all()
        and np.isfinite(gain).all()
        and np.isfinite(offset).all()
    ):
        raise PreservationMetricError(PreservationReasonCode.NON_FINITE_MEASUREMENT)

    over_threshold = (tile_delta_e > parameters.tile_delta_e_threshold) | (
        tile_structure > parameters.tile_structure_threshold
    )
    flagged = scored & over_threshold
    evaluated = evaluated | flagged
    evaluated_count = int(evaluated.sum())
    excluded = exterior_tile_count - evaluated_count
    delta_e_values = tile_delta_e[evaluated]
    structure_values = tile_structure[evaluated]
    flagged_count = int(flagged.sum())
    origins = _flagged_origins(flagged, tile_delta_e, tile_structure, tile)
    return PreservationMeasurement(
        exterior_pixels=int(pixel_mask.sum()),
        measured_exterior_fraction=measured_fraction,
        evaluated_tiles=evaluated_count,
        excluded_tiles=excluded,
        flagged_tiles=flagged_count,
        flagged_tile_ratio=_unit_ratio(flagged_count / evaluated_count),
        shift_dy_px=float(shift_dy),
        shift_dx_px=float(shift_dx),
        registration_peak=float(peak),
        locally_shifted_tiles=int((choice_shifts[evaluated] != 0).any(axis=-1).sum()),
        colour_gain=(float(gain[0]), float(gain[1]), float(gain[2])),
        colour_offset=(float(offset[0]), float(offset[1]), float(offset[2])),
        mean_tile_delta_e=float(delta_e_values.mean()),
        max_tile_delta_e=float(delta_e_values.max()),
        mean_tile_structure_residual=float(structure_values.mean()),
        max_tile_structure_residual=float(structure_values.max()),
        flagged_tile_origins=origins[:MAX_REPORTED_FLAGGED_TILES],
        flagged_tile_origins_truncated=len(origins) > MAX_REPORTED_FLAGGED_TILES,
    )


def _luma(rgb: NDArray[Any]) -> NDArray[Any]:
    import numpy as np

    return (
        rgb[..., 0] * np.float32(0.2126729)
        + rgb[..., 1] * np.float32(0.7151522)
        + rgb[..., 2] * np.float32(0.0721750)
    ).astype(np.float32, copy=False)


def _tile_sum(values: NDArray[Any], tile: int) -> NDArray[Any]:
    import numpy as np

    height, width = values.shape
    padded = np.pad(values, ((0, -height % tile), (0, -width % tile)))
    return padded.reshape(padded.shape[0] // tile, tile, padded.shape[1] // tile, tile).sum(
        axis=(1, 3), dtype=np.float64
    )


def _upsample(tiles: NDArray[Any], tile: int, height: int, width: int) -> NDArray[Any]:
    import numpy as np

    expanded = np.repeat(np.repeat(tiles, tile, axis=0), tile, axis=1)
    return expanded[:height, :width]


def _dilate(mask: NDArray[np.bool_], radius: int) -> NDArray[np.bool_]:
    """Chebyshev dilation through an integral image, independent of the radius."""

    import numpy as np

    if radius == 0 or not mask.any():
        return mask
    height, width = mask.shape
    padded = np.pad(mask.astype(np.int32), radius)
    integral = np.pad(padded.cumsum(axis=0).cumsum(axis=1), ((1, 0), (1, 0)))
    size = 2 * radius + 1
    window = (
        integral[size : size + height, size : size + width]
        - integral[:height, size : size + width]
        - integral[size : size + height, :width]
        + integral[:height, :width]
    )
    return window > 0


def _estimate_shift(
    source: NDArray[Any],
    candidate: NDArray[Any],
    exterior: NDArray[np.bool_],
    parameters: PreservationMetricParameters,
) -> tuple[float, float, float]:
    """Return ``(dy, dx, peak)`` where ``candidate[y + dy, x + dx] ~= source[y, x]``.

    Masked normalised cross-correlation (Padfield, 2012) over the exterior only, so the
    identical hole left by the support mask cannot create a false zero-shift peak. The
    integer peak is refined by a parabola per axis. A texture-free exterior returns a zero
    shift with peak 0.
    """

    import numpy as np

    height, width = source.shape
    radius = math.ceil(parameters.max_registration_shift_px)
    radius_y, radius_x = min(radius, height - 1), min(radius, width - 1)
    mask = exterior.astype(np.float64)
    if radius == 0 or not exterior.any():
        return 0.0, 0.0, 0.0
    mean = float(source[exterior].mean()), float(candidate[exterior].mean())
    fixed = (source.astype(np.float64) - mean[0]) * mask
    moving = (candidate.astype(np.float64) - mean[1]) * mask
    shape = (height + radius_y, width + radius_x)

    def spectrum(values: NDArray[Any]) -> NDArray[Any]:
        return np.fft.rfft2(values, s=shape)

    def correlate(left: NDArray[Any], right: NDArray[Any]) -> NDArray[Any]:
        return np.fft.irfft2(np.conj(left) * right, s=shape)

    m_f, f_f, f_g = spectrum(mask), spectrum(fixed), spectrum(moving)
    ff_f, gg_f = spectrum(fixed * fixed), spectrum(moving * moving)
    overlap = correlate(m_f, m_f)
    sum_f, sum_g = correlate(f_f, m_f), correlate(m_f, f_g)
    cross = correlate(f_f, f_g)
    var_f = correlate(ff_f, m_f) - sum_f**2 / np.maximum(overlap, 1.0)
    var_g = correlate(m_f, gg_f) - sum_g**2 / np.maximum(overlap, 1.0)
    numerator = cross - sum_f * sum_g / np.maximum(overlap, 1.0)

    rows = np.arange(-radius_y, radius_y + 1) % shape[0]
    cols = np.arange(-radius_x, radius_x + 1) % shape[1]
    window = np.ix_(rows, cols)
    overlap_w, numerator_w, var_f_w, var_g_w = (
        overlap[window],
        numerator[window],
        var_f[window],
        var_g[window],
    )
    enough = overlap_w >= parameters.registration_min_overlap_fraction * float(exterior.sum())
    texture = (var_f_w > _VARIANCE_FLOOR * overlap_w) & (var_g_w > _VARIANCE_FLOOR * overlap_w)
    usable = enough & texture
    if not usable.any():
        return 0.0, 0.0, 0.0
    with np.errstate(invalid="ignore", divide="ignore"):
        ncc = np.where(usable, numerator_w / np.sqrt(np.maximum(var_f_w * var_g_w, 0.0)), -np.inf)
    best_y, best_x = np.unravel_index(int(np.argmax(ncc)), ncc.shape)
    peak = float(ncc[best_y, best_x])
    if not np.isfinite(peak):
        raise PreservationMetricError(PreservationReasonCode.NON_FINITE_MEASUREMENT)
    if peak <= 0.0:
        return 0.0, 0.0, 0.0
    on_edge = (best_y in {0, ncc.shape[0] - 1} and ncc.shape[0] > 1) or (
        best_x in {0, ncc.shape[1] - 1} and ncc.shape[1] > 1
    )
    if on_edge:
        raise PreservationMetricError(PreservationReasonCode.REGISTRATION_OUT_OF_BOUNDS)
    dy = (best_y - radius_y) + _parabolic_offset(ncc[best_y - 1 : best_y + 2, best_x])
    dx = (best_x - radius_x) + _parabolic_offset(ncc[best_y, best_x - 1 : best_x + 2])
    return float(dy), float(dx), peak


def _registration_inliers(
    source_luma: NDArray[Any],
    candidate_luma: NDArray[Any],
    exterior: NDArray[np.bool_],
    shift: tuple[float, float],
    parameters: PreservationMetricParameters,
) -> NDArray[np.bool_] | None:
    """Exterior mask without the worst-fitting tiles, for a second registration pass.

    Only registration uses it; the evaluation still covers every exterior tile, so a
    localised edit cannot hide by being trimmed. ``None`` means no trimming applies.
    """

    import numpy as np

    trim, tile = parameters.registration_trim_fraction, parameters.tile_px
    if trim == 0.0:
        return None
    aligned, inside = _translate(candidate_luma, *shift)
    usable = exterior & inside
    weights = _tile_sum(usable.astype(np.float32), tile)
    present = weights > 0
    if present.sum() < 2:
        return None
    residual = _tile_sum(np.abs(source_luma - aligned) * usable, tile)
    scores = residual[present] / weights[present]
    cutoff = float(np.quantile(scores, 1.0 - trim))
    dropped = present & (residual > cutoff * np.maximum(weights, 1.0))
    if not dropped.any():
        return None
    kept = exterior & ~_upsample(dropped, tile, *exterior.shape)
    return kept if kept.any() else None


def _parabolic_offset(samples: NDArray[Any]) -> float:
    """Sub-sample peak offset from three neighbouring scores; 0 when any is unusable."""

    import numpy as np

    left, centre, right = (float(v) for v in samples)
    if not all(math.isfinite(v) for v in (left, centre, right)):
        return 0.0
    curvature = left - 2.0 * centre + right
    if curvature >= 0.0:
        return 0.0
    return float(np.clip(0.5 * (left - right) / curvature, -0.5, 0.5))


def _translate(image: NDArray[Any], dy: float, dx: float) -> tuple[NDArray[Any], NDArray[np.bool_]]:
    """Sample ``image`` at ``(y + dy, x + dx)`` bilinearly with edge replication.

    ``valid`` marks pixels whose sample position lies within ``_SAMPLE_TOLERANCE_PX`` of the
    canvas, so a numerically tiny shift never invalidates a border row or column.
    """

    import numpy as np

    height, width = image.shape[:2]
    rows = np.arange(height, dtype=np.float64) + dy
    cols = np.arange(width, dtype=np.float64) + dx
    valid_rows = (rows >= -_SAMPLE_TOLERANCE_PX) & (rows <= height - 1 + _SAMPLE_TOLERANCE_PX)
    valid_cols = (cols >= -_SAMPLE_TOLERANCE_PX) & (cols <= width - 1 + _SAMPLE_TOLERANCE_PX)
    rows = np.clip(rows, 0.0, height - 1.0)
    cols = np.clip(cols, 0.0, width - 1.0)
    row0 = np.floor(rows).astype(np.intp)
    col0 = np.floor(cols).astype(np.intp)
    row1 = np.minimum(row0 + 1, height - 1)
    col1 = np.minimum(col0 + 1, width - 1)
    fy = (rows - row0).astype(np.float32)[:, None, None]
    fx = (cols - col0).astype(np.float32)[None, :, None]
    sample = image if image.ndim == 3 else image[..., None]
    top = sample[row0][:, col0] * (1.0 - fx) + sample[row0][:, col1] * fx
    bottom = sample[row1][:, col0] * (1.0 - fx) + sample[row1][:, col1] * fx
    result = (top * (1.0 - fy) + bottom * fy).astype(np.float32)
    return (
        result if image.ndim == 3 else result[..., 0],
        valid_rows[:, None] & valid_cols[None, :],
    )


def _local_alignment(
    source_luma: NDArray[Any],
    aligned_luma: NDArray[Any],
    valid: NDArray[np.bool_],
    usable: NDArray[np.bool_],
    eligible: NDArray[np.bool_],
    parameters: PreservationMetricParameters,
) -> tuple[NDArray[Any], NDArray[np.bool_]]:
    """Choose a bounded integer shift per ``eligible`` tile; ``matched`` marks scorable tiles.

    ``usable`` holds the exterior pixels valid under the global alignment. A shift is allowed
    only when every usable pixel of the tile stays valid, so a border tile is never slid onto
    content outside the canvas; the zero shift always qualifies.
    """

    import numpy as np

    tile, radius = parameters.tile_px, parameters.local_shift_radius_px
    height, width = source_luma.shape
    tiles_y, tiles_x = eligible.shape
    shifts = np.zeros((tiles_y, tiles_x, 2), dtype=np.int32)
    usable_f = usable.astype(np.float32)
    if radius == 0:
        return shifts, eligible
    padded_luma = np.pad(aligned_luma, radius)
    padded_valid = np.pad(valid, radius)
    best = np.full((tiles_y, tiles_x), np.inf)
    order = sorted(
        ((sy, sx) for sy in range(-radius, radius + 1) for sx in range(-radius, radius + 1)),
        key=lambda item: (abs(item[0]) + abs(item[1]), item),
    )
    for sy, sx in order:
        window = (slice(radius + sy, radius + sy + height), slice(radius + sx, radius + sx + width))
        cost = _tile_sum(np.abs(source_luma - padded_luma[window]) * usable_f, tile)
        unusable = _tile_sum((usable & ~padded_valid[window]).astype(np.float32), tile) > 0
        cost = np.where(unusable, np.inf, cost)
        better = eligible & (cost < best)
        best = np.where(better, cost, best)
        shifts[better] = (sy, sx)
    return shifts, np.isfinite(best)


def _apply_local_shifts(
    aligned: NDArray[Any],
    valid: NDArray[np.bool_],
    shifts: NDArray[Any],
    evaluated: NDArray[np.bool_],
    tile: int,
) -> tuple[NDArray[Any], NDArray[np.bool_]]:
    import numpy as np

    if not shifts[evaluated].any():
        return aligned, valid
    height, width = valid.shape
    radius = int(np.abs(shifts[evaluated]).max())
    padded = np.pad(aligned, ((radius, radius), (radius, radius), (0, 0)))
    padded_valid = np.pad(valid, radius)
    result = np.zeros_like(aligned)
    result_valid = np.zeros_like(valid)
    for sy, sx in {tuple(int(v) for v in item) for item in shifts[evaluated]}:
        chosen = evaluated & (shifts[..., 0] == sy) & (shifts[..., 1] == sx)
        pixels = _upsample(chosen, tile, height, width)
        window = (slice(radius + sy, radius + sy + height), slice(radius + sx, radius + sx + width))
        result[pixels] = padded[window][pixels]
        result_valid[pixels] = padded_valid[window][pixels]
    return result, result_valid


def _fit_colour(
    source: NDArray[Any],
    aligned: NDArray[Any],
    pixel_mask: NDArray[np.bool_],
    parameters: PreservationMetricParameters,
) -> tuple[NDArray[Any], NDArray[Any]]:
    """Trimmed per-channel gain and offset fitted on the evaluated exterior."""

    import numpy as np

    indices = np.flatnonzero(pixel_mask)
    if indices.size < 2:
        raise PreservationMetricError(PreservationReasonCode.INSUFFICIENT_EXTERIOR_TILES)
    stride = max(1, math.ceil(indices.size / parameters.colour_fit_max_samples))
    indices = indices[::stride]
    target = source.reshape(-1, 3)[indices].astype(np.float64)
    moving = aligned.reshape(-1, 3)[indices].astype(np.float64)
    gain = np.ones(3, dtype=np.float64)
    offset = np.zeros(3, dtype=np.float64)
    for channel in range(3):
        x, y = moving[:, channel], target[:, channel]
        keep = np.ones(x.shape, dtype=np.bool_)
        for _ in range(2):
            gain[channel], offset[channel] = _least_squares(x[keep], y[keep])
            residual = np.abs(y - (gain[channel] * x + offset[channel]))
            kept = max(2, math.ceil((1.0 - parameters.colour_fit_trim_fraction) * x.size))
            threshold = np.partition(residual, kept - 1)[kept - 1]
            keep = residual <= threshold
    if (
        np.abs(gain - 1.0).max() > parameters.max_colour_gain_deviation
        or np.abs(offset).max() > parameters.max_colour_offset
    ):
        raise PreservationMetricError(PreservationReasonCode.COLOUR_FIT_OUT_OF_BOUNDS)
    return gain.astype(np.float32), offset.astype(np.float32)


def _least_squares(x: NDArray[Any], y: NDArray[Any]) -> tuple[float, float]:
    """Gain and offset mapping ``x`` to ``y``; a constant ``x`` yields an offset-only fit."""

    mean_x, mean_y = float(x.mean()), float(y.mean())
    variance = float(((x - mean_x) ** 2).mean())
    if variance < 1e-9:
        return 1.0, mean_y - mean_x
    covariance = float(((x - mean_x) * (y - mean_y)).mean())
    gain = covariance / variance
    return gain, mean_y - gain * mean_x


def _srgb_to_lab(rgb: NDArray[Any]) -> NDArray[Any]:
    import numpy as np

    scaled = np.clip(rgb.astype(np.float64) / 255.0, 0.0, 1.0)
    linear = np.where(scaled <= 0.04045, scaled / 12.92, ((scaled + 0.055) / 1.055) ** 2.4)
    xyz = linear @ np.asarray(_SRGB_TO_XYZ, dtype=np.float64).T
    ratio = xyz / np.asarray(_D65_WHITE, dtype=np.float64)
    f = np.where(ratio > _LAB_EPSILON, np.cbrt(ratio), (_LAB_KAPPA * ratio + 16.0) / 116.0)
    return np.stack(
        (
            116.0 * f[..., 1] - 16.0,
            500.0 * (f[..., 0] - f[..., 1]),
            200.0 * (f[..., 1] - f[..., 2]),
        ),
        axis=-1,
    )


def _delta_e76(left: NDArray[Any], right: NDArray[Any]) -> NDArray[Any]:
    import numpy as np

    difference = _srgb_to_lab(left) - _srgb_to_lab(right)
    result: NDArray[Any] = np.sqrt((difference**2).sum(axis=-1)).astype(np.float32)
    return result


def _lightness_gradient(rgb: NDArray[Any]) -> NDArray[Any]:
    """Per-pixel gradient magnitude of CIE L*."""

    import numpy as np

    lightness = _srgb_to_lab(rgb)[..., 0].astype(np.float32)
    grad_y, grad_x = np.gradient(lightness)
    result: NDArray[Any] = np.hypot(grad_y, grad_x).astype(np.float32)
    return result


def _flagged_origins(
    flagged: NDArray[np.bool_],
    tile_delta_e: NDArray[Any],
    tile_structure: NDArray[Any],
    tile: int,
) -> tuple[FlaggedTile, ...]:
    import numpy as np

    rows, cols = np.nonzero(flagged)
    return tuple(
        FlaggedTile(
            x=int(col) * tile,
            y=int(row) * tile,
            delta_e=float(tile_delta_e[row, col]),
            structure_residual=float(tile_structure[row, col]),
        )
        for row, col in zip(rows.tolist(), cols.tolist(), strict=True)
    )

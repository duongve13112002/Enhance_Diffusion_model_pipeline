"""Bounded-drift preservation contracts (R3-P, user decision 153).

``bounded_drift`` verifies that a delivered image did not change much outside the
approved edit instead of requiring pixel-exact preservation. This module holds only
validated thresholds, their digest and the metric report, so the configuration loader
can import it without NumPy. The measurement lives in ``bounded_drift_metrics``, which
the technical verifier imports only when a route runs this check.

Every threshold is required. Each field has its mathematical range plus a documented
safety range (``safety-bound``) that rejects vacuous values, such as a leak ratio of 1.0
or a minimum edge agreement of 0. The values themselves must come from the
calibration in ``docs/note/N057-bounded-drift-calibration.md``; no tracked profile
sets them until that calibration separates its known-good and known-bad sets.
"""

from __future__ import annotations

import hashlib
import json
from itertools import pairwise
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    model_validator,
)

from image_correction.contracts import Sha256Digest

# Protocol-bound: the report schema, the digest domains and the rounding of every metric
# before comparison (6 decimals), so the same bytes give the same verdict on any host.
BOUNDED_DRIFT_SCHEMA_VERSION: Literal["bounded-drift-v2"] = "bounded-drift-v2"
THRESHOLDS_DIGEST_DOMAIN = b"image-correction/bounded-drift-thresholds/v1\n"
ROUTE_PROFILE_DIGEST_DOMAIN = b"image-correction/bounded-drift-route-profile/v1\n"
METRIC_DECIMALS = 6
# Protocol-bound: CIEDE2000, seam gradients and seam tone steps are quantized to 1/100,
# so their statistics are exact integer sums (research table: transcendental ufuncs may
# differ by about 1 ulp across CPUs).
METRIC_QUANTUM_SCALE = 100
# Protocol-bound: the p95 statistics use the inverted-CDF definition (an element).
P95_PERCENT = 95
# Protocol-bound: SSIM constants of Wang et al. 2004 on an 8-bit scale (K1, K2, L) and the
# uniform window side used by scikit-image's default; Sobel kernels are divided by 8.
SSIM_K1 = 0.01
SSIM_K2 = 0.03
SSIM_DYNAMIC_RANGE = 255.0
SSIM_WINDOW = 7
SOBEL_NORMALIZER = 8
# Protocol-bound: an edge counts as kept while the other map keeps half its threshold.
EDGE_HYSTERESIS = 0.5
# Bounded report sizes (protocol-bound parser limits).
MAX_REPORTED_TILES = 8
MAX_PROTECTED_REGIONS = 64
MAX_TILE_GROUPS = 65_536
MAX_VIOLATIONS = 64
MAX_REASON_CODE = 64

# Safety-bound limits. A larger search radius costs (2r + 1)^2 full-frame passes and
# would let a real displacement pass as alignment; 4 px is the widest search admitted.
MAX_SHIFT_TOLERANCE_PX = 4
MAX_PER_PIXEL_TOLERANCE = 64
MIN_DOWNSAMPLE_LONG_SIDE = 64
MAX_DOWNSAMPLE_LONG_SIDE = 4_096
MIN_TILE_SIZE_PX = 16
MAX_TILE_SIZE_PX = 1_024
MAX_BOUNDARY_BAND_PX = 64
MIN_LOCAL_WINDOW_PX = 3
MAX_LOCAL_WINDOW_PX = 256
MAX_EDGE_THRESHOLD = 64.0
MAX_COMPONENT_OPENING_PX = 8
MIN_WORKING_BYTES = 16 * 1024 * 1024
MAX_WORKING_BYTES = 8 * 1024 * 1024 * 1024
MAX_LEAK_RATIO = 0.5
MAX_BAND_OR_TILE_LEAK_RATIO = 0.9
MAX_COMPONENT_FRACTION = 0.5
MIN_EDGE_AGREEMENT = 0.1
MAX_DELTA_E_MEAN = 10.0
MAX_DELTA_E_P95 = 25.0
MAX_LOCAL_DELTA_E = 40.0
MAX_SEAM_BAND_PX = 32
MAX_SEAM_EXCESS = 128.0
# The tone ring must stay near the seam it judges: a guard beyond 16 px measures content
# that no longer borders the mask. Cells follow the tile bounds; a mean-colour step above
# 25 CIEDE2000 is far past "different colours", so a larger limit could never fail.
MAX_TONE_GUARD_PX = 16
MIN_TONE_CELL_PX = 16
MAX_TONE_CELL_PX = 1_024
MAX_TONE_STEP_DELTA_E = 25.0
# Bounded parser limit equal to the technical verifier's canvas bound.
MAX_CANVAS_PIXELS = 268_435_456


class BoundedDriftInterruptedError(RuntimeError):
    """Cancellation or the deadline stopped the bounded-drift measurement."""


class BoundedDriftBudgetError(ValueError):
    """The measurement would exceed the configured working-memory budget."""


class _SettingsModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class _ReportModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


Ratio = Annotated[StrictFloat, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
Metric = Annotated[StrictFloat, Field(allow_inf_nan=False)]
NonNegativeMetric = Annotated[StrictFloat, Field(ge=0.0, allow_inf_nan=False)]
Count = Annotated[StrictInt, Field(ge=0, le=MAX_CANVAS_PIXELS)]
ReasonCode = Annotated[
    str, Field(min_length=1, max_length=MAX_REASON_CODE, pattern=r"^[a-z0-9_]+$")
]


class BoundedDriftCommonSettings(_SettingsModel):
    """Measurement geometry shared by the local, global, protected and seam sets.

    * ``per_pixel_tolerance``: a pixel changed when any 8-bit channel differs by more.
    * ``downsample_long_side``: the structural grid's longest side (block means).
    * ``shift_tolerance_px``: the integer alignment search radius at full resolution; a
      best shift whose larger component reaches it fails.
    * ``tile_size_px`` and ``min_tile_outside_pixels``: the outside tile grid; a tile with
      fewer outside pixels merges into a neighbour.
    * ``boundary_band_px``: the band just outside support with its own leak limit.
    * ``local_window_px``: the window of the maximum local mean CIEDE2000.
    * ``edge_threshold``: Sobel magnitude of an edge, in 8-bit luma units per grid cell
      (each Sobel kernel divided by 8, on block means).
    * ``component_opening_px``: square opening radius applied before component sizing.
    * ``max_working_bytes``: the working-memory budget; a larger canvas is unverifiable.
    """

    per_pixel_tolerance: StrictInt = Field(ge=0, le=MAX_PER_PIXEL_TOLERANCE)
    downsample_long_side: StrictInt = Field(
        ge=MIN_DOWNSAMPLE_LONG_SIDE, le=MAX_DOWNSAMPLE_LONG_SIDE
    )
    shift_tolerance_px: StrictInt = Field(ge=1, le=MAX_SHIFT_TOLERANCE_PX)
    tile_size_px: StrictInt = Field(ge=MIN_TILE_SIZE_PX, le=MAX_TILE_SIZE_PX)
    min_tile_outside_pixels: StrictInt = Field(ge=1, le=MAX_TILE_SIZE_PX * MAX_TILE_SIZE_PX)
    boundary_band_px: StrictInt = Field(ge=1, le=MAX_BOUNDARY_BAND_PX)
    local_window_px: StrictInt = Field(ge=MIN_LOCAL_WINDOW_PX, le=MAX_LOCAL_WINDOW_PX)
    edge_threshold: StrictFloat = Field(gt=0.0, le=MAX_EDGE_THRESHOLD, allow_inf_nan=False)
    component_opening_px: StrictInt = Field(ge=0, le=MAX_COMPONENT_OPENING_PX)
    max_working_bytes: StrictInt = Field(ge=MIN_WORKING_BYTES, le=MAX_WORKING_BYTES)

    @model_validator(mode="after")
    def validate_tile_minimum(self) -> Self:
        if self.min_tile_outside_pixels > self.tile_size_px * self.tile_size_px:
            raise ValueError("min_tile_outside_pixels exceeds one tile's area")
        return self


class BoundedDriftLocalThresholds(_SettingsModel):
    """Limits for the area outside a local edit's support (every value required)."""

    max_leak_ratio: StrictFloat = Field(ge=0.0, le=MAX_LEAK_RATIO, allow_inf_nan=False)
    max_band_leak_ratio: StrictFloat = Field(
        ge=0.0, le=MAX_BAND_OR_TILE_LEAK_RATIO, allow_inf_nan=False
    )
    max_component_pixels: StrictInt = Field(ge=1, le=MAX_CANVAS_PIXELS)
    max_component_fraction: StrictFloat = Field(
        gt=0.0, le=MAX_COMPONENT_FRACTION, allow_inf_nan=False
    )
    min_edge_ssim: StrictFloat = Field(ge=MIN_EDGE_AGREEMENT, le=1.0, allow_inf_nan=False)
    min_edge_dice: StrictFloat = Field(ge=MIN_EDGE_AGREEMENT, le=1.0, allow_inf_nan=False)
    max_structural_component_pixels: StrictInt = Field(ge=1, le=MAX_CANVAS_PIXELS)
    max_structural_component_fraction: StrictFloat = Field(
        gt=0.0, le=MAX_COMPONENT_FRACTION, allow_inf_nan=False
    )
    max_delta_e_mean: StrictFloat = Field(gt=0.0, le=MAX_DELTA_E_MEAN, allow_inf_nan=False)
    max_delta_e_p95: StrictFloat = Field(gt=0.0, le=MAX_DELTA_E_P95, allow_inf_nan=False)
    max_tile_delta_e_p95: StrictFloat = Field(gt=0.0, le=MAX_DELTA_E_P95, allow_inf_nan=False)
    max_tile_leak_ratio: StrictFloat = Field(
        ge=0.0, le=MAX_BAND_OR_TILE_LEAK_RATIO, allow_inf_nan=False
    )
    max_local_delta_e: StrictFloat = Field(gt=0.0, le=MAX_LOCAL_DELTA_E, allow_inf_nan=False)


class BoundedDriftGlobalThresholds(_SettingsModel):
    """Whole-frame structural limits for an approved global edit; colour is exempt."""

    min_edge_ssim: StrictFloat = Field(ge=MIN_EDGE_AGREEMENT, le=1.0, allow_inf_nan=False)
    min_edge_dice: StrictFloat = Field(ge=MIN_EDGE_AGREEMENT, le=1.0, allow_inf_nan=False)
    max_structural_component_pixels: StrictInt = Field(ge=1, le=MAX_CANVAS_PIXELS)
    max_structural_component_fraction: StrictFloat = Field(
        gt=0.0, le=MAX_COMPONENT_FRACTION, allow_inf_nan=False
    )


class BoundedDriftProtectedThresholds(_SettingsModel):
    """Strict limits applied to every protected region in every mode, colour included."""

    max_leak_ratio: StrictFloat = Field(ge=0.0, le=MAX_LEAK_RATIO, allow_inf_nan=False)
    max_component_pixels: StrictInt = Field(ge=1, le=MAX_CANVAS_PIXELS)
    max_delta_e_mean: StrictFloat = Field(gt=0.0, le=MAX_DELTA_E_MEAN, allow_inf_nan=False)
    max_delta_e_p95: StrictFloat = Field(gt=0.0, le=MAX_DELTA_E_P95, allow_inf_nan=False)
    max_local_delta_e: StrictFloat = Field(gt=0.0, le=MAX_LOCAL_DELTA_E, allow_inf_nan=False)


class BoundedDriftSeamGeometry(_SettingsModel):
    """Where a composite final's seam is measured (every value required).

    * ``seam_band_px``: the half-width of the band straddling the mask boundary in which
      the composite's luma gradient is compared with the raw's; also the width of the
      tone ring.
    * ``tone_guard_px``: the tone ring starts this far outside the mask, beyond the
      raw's own edge spill, and is ``seam_band_px`` wide.
    * ``tone_cell_px`` and ``min_tone_cell_pixels``: the ring is judged per square cell
      of the canvas grid, so a local seam is not diluted by a long clean boundary; a cell
      with fewer ring pixels is judged only through the whole ring.
    """

    seam_band_px: StrictInt = Field(ge=1, le=MAX_SEAM_BAND_PX)
    tone_guard_px: StrictInt = Field(ge=0, le=MAX_TONE_GUARD_PX)
    tone_cell_px: StrictInt = Field(ge=MIN_TONE_CELL_PX, le=MAX_TONE_CELL_PX)
    min_tone_cell_pixels: StrictInt = Field(ge=1, le=MAX_TONE_CELL_PX * MAX_TONE_CELL_PX)

    @model_validator(mode="after")
    def validate_tone_cell_minimum(self) -> Self:
        if self.min_tone_cell_pixels > self.tone_cell_px * self.tone_cell_px:
            raise ValueError("min_tone_cell_pixels exceeds one tone cell's area")
        return self


class BoundedDriftSeamThresholds(BoundedDriftSeamGeometry):
    """Composite-final seam limits.

    Two terms, both measured against the raw candidate behind the composite:

    * luma: the excess Sobel magnitude of the composite over the raw in the band across
      the mask boundary (texture, ghost outlines);
    * tone: the CIEDE2000 between the raw's and the composite's mean colour in the ring
      just outside the mask, per cell and over the whole ring. Outside the mask the
      composite is the source, so this is the coherent step, in lightness or chroma, the
      composite adds at its boundary.
    """

    max_seam_excess_mean: StrictFloat = Field(gt=0.0, le=MAX_SEAM_EXCESS, allow_inf_nan=False)
    max_seam_excess_p95: StrictFloat = Field(gt=0.0, le=MAX_SEAM_EXCESS, allow_inf_nan=False)
    max_tone_step_delta_e: StrictFloat = Field(
        gt=0.0, le=MAX_TONE_STEP_DELTA_E, allow_inf_nan=False
    )


class BoundedDriftSettings(_SettingsModel):
    """One route's complete bounded-drift threshold set (no field has a default)."""

    common: BoundedDriftCommonSettings
    local: BoundedDriftLocalThresholds
    global_edit: BoundedDriftGlobalThresholds
    protected: BoundedDriftProtectedThresholds
    seam: BoundedDriftSeamThresholds

    def thresholds_sha256(self) -> str:
        """Digest of every threshold, so a changed value invalidates earlier verification."""

        return _domain_digest(THRESHOLDS_DIGEST_DOMAIN, self.model_dump(mode="json"))


def route_profile_sha256(
    *,
    route_id: str,
    strategy: str,
    technical: dict[str, int | float | str | None],
    thresholds_sha256: str,
) -> str:
    """Digest of one route's verification profile: identity, strategy and thresholds."""

    if not route_id or not strategy:
        raise ValueError("route profile identity is incomplete")
    return _domain_digest(
        ROUTE_PROFILE_DIGEST_DOMAIN,
        {
            "route_id": route_id,
            "strategy": strategy,
            "technical": technical,
            "bounded_drift_thresholds_sha256": thresholds_sha256,
        },
    )


def _domain_digest(domain: bytes, value: object) -> str:
    # Canonical JSON: sorted keys, no whitespace, and Python's shortest float repr.
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(domain + encoded.encode("utf-8")).hexdigest()


class BoundedDriftAlignment(_ReportModel):
    """The chosen integer shift (candidate pixel = source pixel + shift)."""

    shift_x: StrictInt = Field(ge=-MAX_SHIFT_TOLERANCE_PX, le=MAX_SHIFT_TOLERANCE_PX)
    shift_y: StrictInt = Field(ge=-MAX_SHIFT_TOLERANCE_PX, le=MAX_SHIFT_TOLERANCE_PX)
    search_radius_px: StrictInt = Field(ge=1, le=MAX_SHIFT_TOLERANCE_PX)
    compared_gradients: Count
    mean_gradient_cost: NonNegativeMetric


class BoundedDriftBox(_ReportModel):
    """A half-open pixel box in source coordinates."""

    x0: StrictInt = Field(ge=0)
    y0: StrictInt = Field(ge=0)
    x1: StrictInt = Field(gt=0)
    y1: StrictInt = Field(gt=0)

    @model_validator(mode="after")
    def validate_order(self) -> Self:
        if self.x1 <= self.x0 or self.y1 <= self.y0:
            raise ValueError("box must be non-empty")
        return self


class BoundedDriftAreaMetrics(_ReportModel):
    """Pixel-level drift over one compared area (outside support or a protected region)."""

    pixels: StrictInt = Field(gt=0, le=MAX_CANVAS_PIXELS)
    changed_pixels: Count
    leak_ratio: Ratio
    largest_component_pixels: Count
    largest_component_fraction: Ratio
    largest_component_box: BoundedDriftBox | None
    delta_e_mean: NonNegativeMetric
    delta_e_p95: NonNegativeMetric
    # The largest mean over windows at least half inside the area; an area smaller than
    # every such window reports its own mean.
    max_local_delta_e: NonNegativeMetric

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        if self.changed_pixels > self.pixels or self.largest_component_pixels > self.pixels:
            raise ValueError("area counts exceed the compared pixels")
        if (self.largest_component_pixels == 0) != (self.largest_component_box is None):
            raise ValueError("a component box is present exactly for a non-empty component")
        return self


class BoundedDriftTile(_ReportModel):
    """One merged tile group, located by its first tile (column, row)."""

    tile_x: StrictInt = Field(ge=0)
    tile_y: StrictInt = Field(ge=0)
    tiles: StrictInt = Field(ge=1, le=MAX_TILE_GROUPS)
    pixels: StrictInt = Field(gt=0, le=MAX_CANVAS_PIXELS)
    delta_e_p95: NonNegativeMetric
    leak_ratio: Ratio


class BoundedDriftTileMetrics(_ReportModel):
    groups: StrictInt = Field(ge=1, le=MAX_TILE_GROUPS)
    max_delta_e_p95: NonNegativeMetric
    max_leak_ratio: Ratio
    worst: Annotated[
        tuple[BoundedDriftTile, ...], Field(min_length=1, max_length=MAX_REPORTED_TILES)
    ]


class BoundedDriftStructureMetrics(_ReportModel):
    """Edge-map agreement on the downsampled luma grid over the compared area."""

    downsample_factor: StrictInt = Field(ge=1)
    grid_width: StrictInt = Field(ge=1)
    grid_height: StrictInt = Field(ge=1)
    compared_cells: Count
    ssim_windows: Count
    edge_ssim: Annotated[StrictFloat, Field(ge=-1.0, le=1.0, allow_inf_nan=False)]
    edge_dice: Ratio
    source_edge_cells: Count
    candidate_edge_cells: Count
    disappeared_edge_cells: Count
    appeared_edge_cells: Count
    largest_structural_component_pixels: Count
    largest_structural_component_fraction: Ratio


class BoundedDriftProtectedRegion(_ReportModel):
    index: StrictInt = Field(ge=0, lt=MAX_PROTECTED_REGIONS)
    metrics: BoundedDriftAreaMetrics


class BoundedDriftSeamMetrics(_ReportModel):
    """The luma band excess and the tone ring step of one composite final.

    ``tone_step_ring`` is ``None`` exactly when the ring has no pixel, and
    ``tone_step_cell_max`` exactly when no cell has enough ring pixels.
    """

    band_px: StrictInt = Field(ge=1, le=MAX_SEAM_BAND_PX)
    band_pixels: Count
    excess_mean: NonNegativeMetric
    excess_p95: NonNegativeMetric
    tone_guard_px: StrictInt = Field(ge=0, le=MAX_TONE_GUARD_PX)
    tone_cell_px: StrictInt = Field(ge=MIN_TONE_CELL_PX, le=MAX_TONE_CELL_PX)
    tone_ring_pixels: Count
    tone_cells: StrictInt = Field(ge=0, le=MAX_TILE_GROUPS)
    tone_step_ring: NonNegativeMetric | None
    tone_step_cell_max: NonNegativeMetric | None

    @model_validator(mode="after")
    def validate_tone(self) -> Self:
        if (self.tone_step_ring is None) != (self.tone_ring_pixels == 0):
            raise ValueError("a ring tone step is reported exactly for a non-empty ring")
        if (self.tone_step_cell_max is None) != (self.tone_cells == 0):
            raise ValueError("a cell tone step is reported exactly for judged cells")
        return self


BoundedDriftVerdict = Literal["passed", "failed", "unverifiable"]


class BoundedDriftReport(_ReportModel):
    """Every bounded-drift metric of one delivered image and the verdict they give.

    ``violations`` names each limit a metric exceeded; ``unavailable`` names each
    required metric that could not be measured. Any violation fails; otherwise any
    unavailable metric makes the check unverifiable; otherwise it passes.
    """

    schema_version: Literal["bounded-drift-v2"] = BOUNDED_DRIFT_SCHEMA_VERSION
    scope: Literal["local", "global"]
    thresholds_sha256: Sha256Digest
    canvas_width: StrictInt = Field(gt=0)
    canvas_height: StrictInt = Field(gt=0)
    alignment: BoundedDriftAlignment | None
    outside: BoundedDriftAreaMetrics | None
    band_pixels: Count
    band_changed_pixels: Count
    band_leak_ratio: Ratio | None
    tiles: BoundedDriftTileMetrics | None
    structure: BoundedDriftStructureMetrics | None
    protected: Annotated[
        tuple[BoundedDriftProtectedRegion, ...], Field(max_length=MAX_PROTECTED_REGIONS)
    ] = ()
    seam: BoundedDriftSeamMetrics | None = None
    violations: Annotated[tuple[ReasonCode, ...], Field(max_length=MAX_VIOLATIONS)] = ()
    unavailable: Annotated[tuple[ReasonCode, ...], Field(max_length=MAX_VIOLATIONS)] = ()
    verdict: BoundedDriftVerdict

    @model_validator(mode="after")
    def validate_verdict(self) -> Self:
        for codes in (self.violations, self.unavailable):
            if len(codes) != len(set(codes)) or list(codes) != sorted(codes):
                raise ValueError("bounded-drift codes must be sorted and unique")
        expected: BoundedDriftVerdict = (
            "failed" if self.violations else "unverifiable" if self.unavailable else "passed"
        )
        if self.verdict != expected:
            raise ValueError("bounded-drift verdict does not follow its violations")
        if self.verdict == "passed" and (
            self.alignment is None or self.structure is None or self.outside is None
        ):
            raise ValueError("a passed bounded-drift report requires every metric")
        if self.scope == "local" and self.verdict == "passed" and self.tiles is None:
            raise ValueError("a passed local report requires the tile metrics")
        if self.band_changed_pixels > self.band_pixels:
            raise ValueError("band changes exceed the band")
        indexes = [item.index for item in self.protected]
        if any(left >= right for left, right in pairwise(indexes)):
            raise ValueError("protected regions must be indexed in increasing input order")
        return self


class BoundedDriftEvidence(_ReportModel):
    """One bounded-drift report bound to every input that decided it.

    The technical report beside it binds the source and delivered-image digests. This
    record adds the route profile (identity, strategy, technical limits and thresholds),
    the threshold digest, the support and protected mask digests in input order, and for
    a composite final the composite mask and raw candidate the seam was measured
    against. The result gate re-checks ``route_profile_sha256`` against the route that
    produced the candidate, so a threshold or route change invalidates the evidence.
    """

    route_profile_sha256: Sha256Digest
    thresholds_sha256: Sha256Digest
    # None exactly for an approved global edit, whose comparison area is the whole frame.
    support_mask_sha256: Sha256Digest | None
    protected_mask_sha256s: Annotated[
        tuple[Sha256Digest, ...], Field(max_length=MAX_PROTECTED_REGIONS)
    ] = ()
    composite_mask_sha256: Sha256Digest | None = None
    raw_candidate_sha256: Sha256Digest | None = None
    report: BoundedDriftReport

    @model_validator(mode="after")
    def validate_binding(self) -> Self:
        report = self.report
        if report.thresholds_sha256 != self.thresholds_sha256:
            raise ValueError("bounded-drift report was measured under other thresholds")
        if (self.support_mask_sha256 is None) != (report.scope == "global"):
            raise ValueError("a support mask digest is bound exactly for a local edit")
        if any(item.index >= len(self.protected_mask_sha256s) for item in report.protected):
            raise ValueError("a protected region report has no bound mask")
        seam_bound = self.composite_mask_sha256 is not None
        if seam_bound != (self.raw_candidate_sha256 is not None):
            raise ValueError("a seam binds the composite mask and the raw candidate together")
        seam_measured = report.seam is not None or "seam_band_empty" in report.unavailable
        if seam_bound != seam_measured:
            raise ValueError("a seam is measured exactly for a bound composite final")
        return self

"""Deterministic pixel structure metrics for a global edit (R-028, decision 512).

Two CPU measurements compare the SOURCE and the CANDIDATE of a global edit: edge agreement
between their edge maps and the fraction of the canvas covered by the largest connected
changed component. Both work on the luma gradient, so a colour or relight change that keeps
the structure is exempt (R-028), while a lost or added object moves edges and fails.

All arithmetic is integer, with no module state, so the result is identical on every platform
and safe to compute concurrently. Every tuning value arrives through
:class:`GlobalStructureParameters` (``correction.global_structure``); this module holds no
deployment choice. A measurement is evidence, never a verdict: the thresholds are applied by
the structural decision from the configured parameters, not from a recorded value.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from enum import StrEnum
from fractions import Fraction
from typing import TYPE_CHECKING, Annotated, Final, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.contracts import Sha256Digest

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

# Artifact-bound: bumped whenever the measurement arithmetic changes, so a record made by an
# older implementation is refused by the structural decision and cannot authorise a pass.
GLOBAL_STRUCTURE_IMPLEMENTATION_VERSION: Final = "1"
# Protocol-bound (metric definition): the opaque matte under which transparent pixels are
# composited for both images, so an alpha source and an opaque candidate compare equally.
_ALPHA_MATTE: Final = 128
# Artifact-bound: ITU-R BT.709 luma weights in ten-thousandths (they sum to 10000).
_LUMA_WEIGHTS: Final = (2126, 7152, 722)
_LUMA_SCALE: Final = 10_000
# Safety-bound: the Sobel kernels need a pixel with all eight neighbours on the analysis plane.
SOBEL_MINIMUM_SIDE: Final = 3

UnitFraction = Annotated[StrictFloat, Field(gt=0.0, le=1.0, allow_inf_nan=False)]
OpenUnitFraction = Annotated[StrictFloat, Field(gt=0.0, lt=1.0, allow_inf_nan=False)]


class GlobalStructureReason(StrEnum):
    """Stable reasons for an image pair that could not be measured."""

    IMAGE_UNDECODABLE = "image_undecodable"
    IMAGE_TOO_LARGE = "image_too_large"
    CANVAS_MISMATCH = "canvas_mismatch"
    IMAGE_TOO_SMALL = "image_too_small"
    COMPUTATION_ERROR = "computation_error"


class GlobalStructureState(StrEnum):
    MEASURED = "measured"
    UNVERIFIABLE = "unverifiable"


class GlobalStructureParameters(BaseModel):
    """Every tuning value of the metrics; ``correction.global_structure`` holds these fields."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    # Thresholds the structural decision applies.
    edge_agreement_min: UnitFraction
    largest_changed_component_max_fraction: UnitFraction
    # A changed component fails only if it also covers at least this share of the canvas. The
    # profile is refused when this exceeds the maximum fraction (it would silently switch the
    # maximum off), so the maximum always decides and this is a declared lower bound of it.
    min_changed_area_fraction: UnitFraction
    # Texture floor: share of the canvas that must be edge pixels before an edge map is evidence.
    min_edge_pixel_fraction: OpenUnitFraction
    # Edge map: Sobel L1 gradient of the 8-bit luma plane; a pixel is an edge when its gradient
    # is at least this floor and within the strongest ``edge_density_fraction`` of the image.
    edge_min_gradient: StrictInt = Field(ge=1)
    edge_density_fraction: OpenUnitFraction
    # Chebyshev radius within which an edge of the other image counts as the same edge.
    edge_match_tolerance_px: StrictInt = Field(ge=0)
    # Chebyshev radius that joins unmatched edges into one changed region.
    changed_dilation_px: StrictInt = Field(ge=0)
    # Inputs: both images are at least this long on the shorter side and are analysed on a
    # plane whose longer side is at most ``analysis_max_side_px`` (integer block mean).
    min_dimension_px: StrictInt = Field(ge=SOBEL_MINIMUM_SIDE)
    analysis_max_side_px: StrictInt = Field(ge=SOBEL_MINIMUM_SIDE)
    max_image_pixels: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def validate_component_bounds(self) -> Self:
        # Exact decimals, as the thresholds are compared: a floor above the maximum would let a
        # changed region of any size below the floor pass the component test.
        if exact_ratio(self.min_changed_area_fraction) > exact_ratio(
            self.largest_changed_component_max_fraction
        ):
            raise ValueError(
                "min_changed_area_fraction must not exceed largest_changed_component_max_fraction"
            )
        return self


def parameters_digest(parameters: GlobalStructureParameters) -> str:
    """SHA-256 of the canonical parameter JSON; a record binds the configuration it used."""

    canonical = json.dumps(
        parameters.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def exact_ratio(value: float) -> Fraction:
    """The decimal a profile author wrote: ``0.8`` is exactly 4/5, never its binary neighbour."""

    return Fraction(repr(float(value)))


class GlobalStructureMeasurement(BaseModel):
    """Integer counts of one completed comparison; the derived ratios are exact properties."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    analysis_width: StrictInt = Field(ge=SOBEL_MINIMUM_SIDE)
    analysis_height: StrictInt = Field(ge=SOBEL_MINIMUM_SIDE)
    downscale_factor: StrictInt = Field(ge=1)
    source_edge_pixels: StrictInt = Field(ge=0)
    candidate_edge_pixels: StrictInt = Field(ge=0)
    # Source edge pixels with a candidate edge within the tolerance, and the reverse.
    source_edge_matched: StrictInt = Field(ge=0)
    candidate_edge_matched: StrictInt = Field(ge=0)
    changed_pixels: StrictInt = Field(ge=0)
    largest_component_pixels: StrictInt = Field(ge=0)
    # (top, left, bottom, right) of the largest component in analysis pixels, bottom and right
    # exclusive, ties broken by scan order; None when nothing changed.
    largest_component_box: tuple[StrictInt, StrictInt, StrictInt, StrictInt] | None

    @property
    def analysis_pixels(self) -> int:
        return self.analysis_width * self.analysis_height

    @property
    def edge_recall(self) -> float:
        """Share of source edges the candidate keeps (a lost object lowers it)."""
        return _share(self.source_edge_matched, self.source_edge_pixels)

    @property
    def edge_precision(self) -> float:
        """Share of candidate edges the source has (an added object lowers it)."""
        return _share(self.candidate_edge_matched, self.candidate_edge_pixels)

    @property
    def edge_agreement(self) -> float:
        return min(self.edge_recall, self.edge_precision)

    @property
    def largest_changed_component_fraction(self) -> float:
        return _share(self.largest_component_pixels, self.analysis_pixels)

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        total = self.analysis_pixels
        if (
            self.source_edge_pixels > total
            or self.candidate_edge_pixels > total
            or self.source_edge_matched > self.source_edge_pixels
            or self.candidate_edge_matched > self.candidate_edge_pixels
            or self.changed_pixels > total
            or self.largest_component_pixels > self.changed_pixels
        ):
            raise ValueError("global structure counts are inconsistent")
        if (self.largest_component_box is None) != (self.largest_component_pixels == 0):
            raise ValueError("the largest component box and its size disagree")
        return self

    def edge_agreement_meets(self, parameters: GlobalStructureParameters) -> bool:
        """Exact test of ``min(recall, precision) >= edge_agreement_min`` on the integer counts."""

        floor = exact_ratio(parameters.edge_agreement_min)
        return (
            self.source_edge_pixels > 0
            and self.candidate_edge_pixels > 0
            and Fraction(self.source_edge_matched, self.source_edge_pixels) >= floor
            and Fraction(self.candidate_edge_matched, self.candidate_edge_pixels) >= floor
        )

    def component_within_bound(self, parameters: GlobalStructureParameters) -> bool:
        """True unless the largest changed component is both big enough to count and too big."""

        total = self.analysis_pixels
        area = self.largest_component_pixels
        counts = Fraction(area, total) >= exact_ratio(parameters.min_changed_area_fraction)
        too_big = Fraction(area, total) > exact_ratio(
            parameters.largest_changed_component_max_fraction
        )
        return not (counts and too_big)

    def source_has_texture(self, parameters: GlobalStructureParameters) -> bool:
        return self._has_texture(self.source_edge_pixels, parameters)

    def candidate_has_texture(self, parameters: GlobalStructureParameters) -> bool:
        return self._has_texture(self.candidate_edge_pixels, parameters)

    def _has_texture(self, edge_pixels: int, parameters: GlobalStructureParameters) -> bool:
        floor = exact_ratio(parameters.min_edge_pixel_fraction) * self.analysis_pixels
        return edge_pixels > 0 and edge_pixels >= floor


class GlobalStructureReport(BaseModel):
    """One measured or unmeasurable pair, bound to its images and to the configuration used."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    implementation_version: StrictStr
    state: GlobalStructureState
    reason: GlobalStructureReason | None
    measurement: GlobalStructureMeasurement | None
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    parameters_sha256: Sha256Digest

    @model_validator(mode="after")
    def validate_state_contract(self) -> Self:
        measured = self.state is GlobalStructureState.MEASURED
        if measured != (self.measurement is not None) or measured != (self.reason is None):
            raise ValueError("a measured report carries a measurement and no reason, else a reason")
        return self


class _UnmeasurableError(Exception):
    def __init__(self, reason: GlobalStructureReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


def _share(part: int, whole: int) -> float:
    return part / whole if whole > 0 else 0.0


def measure_global_structure(
    source: bytes, candidate: bytes, parameters: GlobalStructureParameters
) -> GlobalStructureReport:
    """Measure one source/candidate pair; a data fault is an explicit unverifiable report."""

    if not isinstance(source, bytes) or not isinstance(candidate, bytes):
        raise TypeError("source and candidate must be bytes")
    if not isinstance(parameters, GlobalStructureParameters):
        raise TypeError("parameters must be GlobalStructureParameters")
    digests = {
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "candidate_sha256": hashlib.sha256(candidate).hexdigest(),
        "parameters_sha256": parameters_digest(parameters),
        "implementation_version": GLOBAL_STRUCTURE_IMPLEMENTATION_VERSION,
    }
    try:
        measurement = _measure(source, candidate, parameters)
    except _UnmeasurableError as fault:
        return _unverifiable(fault.reason, digests)
    except (ArithmeticError, ValueError, OSError, MemoryError, ImportError):
        return _unverifiable(GlobalStructureReason.COMPUTATION_ERROR, digests)
    return GlobalStructureReport(
        state=GlobalStructureState.MEASURED, reason=None, measurement=measurement, **digests
    )


def _unverifiable(reason: GlobalStructureReason, digests: dict[str, str]) -> GlobalStructureReport:
    return GlobalStructureReport(
        state=GlobalStructureState.UNVERIFIABLE, reason=reason, measurement=None, **digests
    )


def _measure(
    source: bytes, candidate: bytes, parameters: GlobalStructureParameters
) -> GlobalStructureMeasurement:
    import numpy as np

    source_rgb = _decode_rgb(source, parameters.max_image_pixels)
    candidate_rgb = _decode_rgb(candidate, parameters.max_image_pixels)
    if source_rgb.shape != candidate_rgb.shape:
        # Never resized: a different canvas is not evidence of an unchanged structure.
        raise _UnmeasurableError(GlobalStructureReason.CANVAS_MISMATCH)
    height, width = source_rgb.shape[:2]
    if min(height, width) < parameters.min_dimension_px:
        raise _UnmeasurableError(GlobalStructureReason.IMAGE_TOO_SMALL)
    factor = max(1, -(-max(height, width) // parameters.analysis_max_side_px))
    source_plane = _block_mean(_luma(source_rgb), factor)
    candidate_plane = _block_mean(_luma(candidate_rgb), factor)
    plane_height, plane_width = source_plane.shape
    if min(plane_height, plane_width) < SOBEL_MINIMUM_SIDE:
        raise _UnmeasurableError(GlobalStructureReason.IMAGE_TOO_SMALL)

    keep = max(1, math.ceil(exact_ratio(parameters.edge_density_fraction) * source_plane.size))
    source_edges = _edge_map(source_plane, parameters.edge_min_gradient, keep)
    candidate_edges = _edge_map(candidate_plane, parameters.edge_min_gradient, keep)
    radius = parameters.edge_match_tolerance_px
    near_source = _dilate(source_edges, radius)
    near_candidate = _dilate(candidate_edges, radius)
    lost = source_edges & ~near_candidate
    added = candidate_edges & ~near_source
    changed = _dilate(lost | added, parameters.changed_dilation_px)
    area, box = _largest_component(changed)
    return GlobalStructureMeasurement(
        analysis_width=plane_width,
        analysis_height=plane_height,
        downscale_factor=factor,
        source_edge_pixels=int(source_edges.sum()),
        candidate_edge_pixels=int(candidate_edges.sum()),
        source_edge_matched=int((source_edges & near_candidate).sum()),
        candidate_edge_matched=int((candidate_edges & near_source).sum()),
        changed_pixels=int(np.count_nonzero(changed)),
        largest_component_pixels=area,
        largest_component_box=box,
    )


def _decode_rgb(data: bytes, max_image_pixels: int) -> NDArray[np.uint8]:
    """Decode fully, apply the EXIF orientation and composite alpha on the fixed matte."""

    import numpy as np
    from PIL import Image

    from image_correction.image_headers import displayed_image

    try:
        with Image.open(io.BytesIO(data)) as opened:
            # Pillow warns above ``Image.MAX_IMAGE_PIXELS`` and raises above twice that. A warning
            # is a refusal here, so the same ceiling is applied to the header size directly:
            # ``warnings.catch_warnings`` rewrites the process-wide filter list and is not
            # thread-safe, which this function must be.
            pixels = opened.width * opened.height
            ceiling = Image.MAX_IMAGE_PIXELS
            if pixels > max_image_pixels or (ceiling is not None and pixels > ceiling):
                raise _UnmeasurableError(GlobalStructureReason.IMAGE_TOO_LARGE)
            with displayed_image(data, opened) as oriented:
                rgba = np.asarray(oriented.convert("RGBA"), dtype=np.int32)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise _UnmeasurableError(GlobalStructureReason.IMAGE_TOO_LARGE) from error
    except (OSError, ValueError, SyntaxError, TypeError) as error:
        raise _UnmeasurableError(GlobalStructureReason.IMAGE_UNDECODABLE) from error
    alpha = rgba[..., 3:4]
    blended = (rgba[..., :3] * alpha + _ALPHA_MATTE * (255 - alpha) + 127) // 255
    return blended.astype(np.uint8)


def _luma(rgb: NDArray[np.uint8]) -> NDArray[np.int32]:
    import numpy as np

    wide = rgb.astype(np.int32)
    red, green, blue = _LUMA_WEIGHTS
    weighted = wide[..., 0] * red + wide[..., 1] * green + wide[..., 2] * blue
    return ((weighted + _LUMA_SCALE // 2) // _LUMA_SCALE).astype(np.int32)


def _block_mean(plane: NDArray[np.int32], factor: int) -> NDArray[np.int32]:
    """Integer mean of ``factor`` x ``factor`` blocks; the edge pixels are replicated to fill."""

    import numpy as np

    if factor == 1:
        return plane
    height, width = plane.shape
    padded = np.pad(plane, ((0, -height % factor), (0, -width % factor)), mode="edge")
    rows, cols = padded.shape
    sums = padded.reshape(rows // factor, factor, cols // factor, factor).sum(
        axis=(1, 3), dtype=np.int64
    )
    area = factor * factor
    return ((sums + area // 2) // area).astype(np.int32)


def _sobel_l1(plane: NDArray[np.int32]) -> NDArray[np.int32]:
    import numpy as np

    p = np.pad(plane, 1, mode="edge")
    gx = (p[:-2, 2:] + 2 * p[1:-1, 2:] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[1:-1, :-2] + p[2:, :-2])
    gy = (p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[:-2, 1:-1] + p[:-2, 2:])
    return (np.abs(gx) + np.abs(gy)).astype(np.int32)


def _edge_map(plane: NDArray[np.int32], min_gradient: int, keep: int) -> NDArray[np.bool_]:
    """Pixels at or above the gradient floor and within the strongest ``keep`` (ties included)."""

    import numpy as np

    magnitude = _sobel_l1(plane)
    flat = magnitude.ravel()
    keep = min(keep, flat.size)
    cut = int(np.partition(flat, flat.size - keep)[flat.size - keep])
    return magnitude >= max(cut, min_gradient)


def _dilate(mask: NDArray[np.bool_], radius: int) -> NDArray[np.bool_]:
    """Chebyshev dilation through an integral image, so the cost does not depend on the radius."""

    import numpy as np

    if radius == 0:
        return mask
    height, width = mask.shape
    padded = np.pad(mask.astype(np.int64), radius)
    integral = np.pad(padded.cumsum(axis=0).cumsum(axis=1), ((1, 0), (1, 0)))
    side = 2 * radius + 1
    window = (
        integral[side : side + height, side : side + width]
        - integral[:height, side : side + width]
        - integral[side : side + height, :width]
        + integral[:height, :width]
    )
    return window > 0


def _largest_component(
    mask: NDArray[np.bool_],
) -> tuple[int, tuple[int, int, int, int] | None]:
    """Area and box of the largest 8-connected component; ties go to the first in scan order.

    Run-length union-find over rows: only the local arrays below exist, so concurrent calls
    cannot interfere.
    """

    import numpy as np

    height = mask.shape[0]
    starts: list[int] = []
    ends: list[int] = []
    rows: list[int] = []
    parent: list[int] = []

    def find(index: int) -> int:
        root = index
        while parent[root] != root:
            root = parent[root]
        while parent[index] != root:
            parent[index], index = root, parent[index]
        return root

    previous = (0, 0)
    for y in range(height):
        row = mask[y]
        low = len(starts)
        if row.any():
            padded = np.concatenate(([False], row, [False]))
            edges = np.flatnonzero(padded[1:] != padded[:-1])
            for begin, end in zip(edges[0::2].tolist(), edges[1::2].tolist(), strict=True):
                parent.append(len(starts))
                starts.append(begin)
                ends.append(end)
                rows.append(y)
        high = len(starts)
        reach = previous[0]
        for current in range(low, high):
            while reach < previous[1] and ends[reach] < starts[current]:
                reach += 1
            touching = reach
            while touching < previous[1] and starts[touching] <= ends[current]:
                # The lower index is the root, so the labelling never depends on call order.
                first, second = find(touching), find(current)
                if first != second:
                    parent[max(first, second)] = min(first, second)
                touching += 1
        previous = (low, high)
    if not starts:
        return 0, None
    area: dict[int, int] = {}
    box: dict[int, list[int]] = {}
    for index in range(len(starts)):
        root = find(index)
        area[root] = area.get(root, 0) + ends[index] - starts[index]
        extent = box.setdefault(root, [rows[index], starts[index], rows[index] + 1, ends[index]])
        extent[0] = min(extent[0], rows[index])
        extent[1] = min(extent[1], starts[index])
        extent[2] = max(extent[2], rows[index] + 1)
        extent[3] = max(extent[3], ends[index])
    # Roots are first-run indices, so ascending root order is scan order.
    best = max(sorted(area), key=lambda root: area[root])
    top, left, bottom, right = box[best]
    return area[best], (top, left, bottom, right)

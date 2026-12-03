"""Correction-side per-reference pixel cap (R2 WP12-B2b decision 55).

A FLUX.2 Klein reference route may declare ``reference_max_pixels``. Before any
transport, every larger reference is downscaled to fit it. Each side is rounded to the
route's size multiple without upscaling or exceeding the cap; the resulting relative
width/height ratio error must fit ``reference_max_aspect_error``.
The resize uses Lanczos, the filter the pinned FLUX.2 Klein pipeline would use for its
own 1 MP reference resize; that resize never runs for the managed adapter's list input
(N032), where the pipeline instead center-crops every reference to the first reference's
size (N032 addendum, WP12-B2c QA P3-6). The result is a lossless PNG that keeps the
reference's colour metadata. Because the cap runs in the correction pipeline, the same
bytes reach a managed or a remote Images Edit provider, and the sent size and digest are
recorded. The managed FLUX.2 Klein listener refuses any larger reference (decision 59).

R2 WP12-B2e (Codex review of WP12-B2d, medium): the pinned pipeline also rounds the first
reference down to its size multiple and center-crops the whole set to that size, so a
reference whose sides are not multiples would lose its edge pixels silently. Every sent
reference is therefore brought to the route's size multiple by the same transform, even
one that already fits the cap: a 1000x1000 reference is sent as 992x992 at multiple 16.
Only a reference whose sides are already multiples and that fits the cap is sent
unchanged. Every reference gets a record of its original and sent size and digest. The
managed listener refuses a reference whose sides are not multiples with
``reference_size_not_multiple`` instead of letting the pipeline crop it.

A reference that cannot be decoded unambiguously (``deterministic_composite.canonical_rgba8``)
or whose side would round below one size multiple is refused with
``reference_downscale_unsupported``; nothing is silently skipped.

R2 WP12-B2d (PM decision, fail closed): because the pinned pipeline would center-crop every
later reference to the first one's size, a reference set whose sent sizes are not all
exactly the first reference's sent size is refused with ``reference_geometry_mismatch``
before any decode. There is no common-canvas transform. The managed listener refuses such
a set as well.

Decision 447 (R3-MULTIREF-SIZE): that refusal is the route's ``reference_size_policy``
``one_size``. Under ``per_reference`` every sent reference keeps its own planned size (the
regular pipeline encodes each at its own size natively; the managed inpaint adapter does
so through its pinned-file-bound hook), and only the per-reference cap, the size multiple
and the aspect tolerance apply. There is still no common-canvas transform.
"""

from __future__ import annotations

import hashlib
import math
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, model_validator

from image_correction.auto_reference_access import (
    AutomaticReferenceImage,
    transformed_reference,
)
from image_correction.config import FLUX_REFERENCE_MAX_PIXELS, ReferenceSizePolicy
from image_correction.contracts import ImageSize, RegistryId, Sha256Digest
from image_correction.deterministic_composite import (
    CompositeRefusalError,
    canonical_rgba8,
    encode_color_png,
)
from image_correction.editor_contracts import (
    EditorReferenceBinding,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN_MISMATCH,
    EditReferencePlanMismatchError,
    PlannedEditReference,
    validate_edit_reference_plan,
)

# Stable refusal codes (protocol-bound). The listener answers the geometry and the size
# multiple codes with 422.
REFERENCE_DOWNSCALE_UNSUPPORTED: Final = "reference_downscale_unsupported"
REFERENCE_GEOMETRY_MISMATCH: Final = "reference_geometry_mismatch"
REFERENCE_SIZE_NOT_MULTIPLE: Final = "reference_size_not_multiple"
REFERENCE_ASPECT_DISTORTED: Final = "reference_aspect_distorted"
REFERENCE_TOO_LARGE_FOR_HARDWARE: Final = "reference_too_large_for_hardware"
# Suffix of a downscaled reference's image ID, as for a composite-route sent image.
_SENT_IMAGE_SUFFIX: Final = ".sent"
# Lossless PNG container setting (protocol-bound): it changes only the compressed bytes,
# never a decoded pixel, and is fixed so the sent digest is reproducible.
_PNG_COMPRESS_LEVEL: Final = 6


class ReferenceDownscaleError(ValueError):
    """A reference cannot be brought under the route's cap without an interpretation."""

    code = REFERENCE_DOWNSCALE_UNSUPPORTED


class ReferenceTooLargeError(ReferenceDownscaleError):
    """A reference exceeds the hardware pixel bound while no long side was chosen: the job is
    refused, never shrunk on its own (decision 349(4))."""

    code = REFERENCE_TOO_LARGE_FOR_HARDWARE

    def __init__(self, message: str, *, original: tuple[int, int], max_pixels: int) -> None:
        super().__init__(message)
        self.original = original
        self.max_pixels = max_pixels


class ReferenceGeometryMismatchError(ReferenceDownscaleError):
    """The sent references would not all share the first reference's exact size."""

    code = REFERENCE_GEOMETRY_MISMATCH


class ReferenceAspectDistortedError(ReferenceDownscaleError):
    """No admissible rounding near the planned scale preserves aspect sufficiently."""

    code = REFERENCE_ASPECT_DISTORTED

    def __init__(
        self,
        message: str,
        *,
        original: tuple[int, int],
        proposed: tuple[int, int],
        relative_error: float,
        tolerance: float,
    ) -> None:
        super().__init__(message)
        self.original = original
        self.proposed = proposed
        self.relative_error = relative_error
        self.tolerance = tolerance
        self.provenance: ReferenceAspectRefusalRecord | None = None


class ReferenceAspectRefusalRecord(BaseModel):
    """The reviewed reference and rejected rounded size, without storing private bytes."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    reference_id: RegistryId
    original_sha256: Sha256Digest
    original_width: StrictInt = Field(ge=1)
    original_height: StrictInt = Field(ge=1)
    proposed_width: StrictInt = Field(ge=1)
    proposed_height: StrictInt = Field(ge=1)
    relative_error: StrictFloat = Field(gt=0)
    tolerance: float = Field(gt=0, lt=1)


def require_uniform_reference_sizes(sizes: Sequence[tuple[int, int]]) -> None:
    """Refuse a reference set whose sizes are not all exactly the first one's."""

    if any(size != sizes[0] for size in sizes[1:]):
        raise ReferenceGeometryMismatchError(
            "every sent reference must have exactly the first reference's size"
        )


@dataclass(frozen=True, slots=True)
class ReferenceCap:
    """One route's validated cap: pixels, size multiple, decode bound and size policy."""

    max_pixels: int
    size_multiple: int
    max_decode_pixels: int
    max_aspect_error: float
    size_policy: ReferenceSizePolicy
    # Decision 349: the user's long side, and whether the route may shrink at all. ``shrink``
    # False (no long side chosen) refuses a reference above ``max_pixels`` instead of shrinking
    # it; the legacy default keeps every other caller's behaviour.
    long_side: int | None = None
    shrink: bool = True

    def __post_init__(self) -> None:
        if self.size_policy not in ("one_size", "per_reference"):
            raise ValueError("reference size policy is invalid")
        if type(self.shrink) is not bool or (not self.shrink and self.long_side is not None):
            raise ValueError("a reference long side needs shrinking to be allowed")
        if self.long_side is not None and (
            type(self.long_side) is not int or self.long_side < self.size_multiple
        ):
            raise ValueError("reference long side is invalid")
        values = (self.max_pixels, self.size_multiple, self.max_decode_pixels)
        if any(type(value) is not int or value < 1 for value in values):
            raise ValueError("reference cap values must be positive integers")
        if not self.size_multiple**2 <= self.max_pixels <= FLUX_REFERENCE_MAX_PIXELS:
            raise ValueError("reference cap is outside its supported range")
        if type(self.max_aspect_error) is not float or not 0 < self.max_aspect_error < 1:
            raise ValueError("reference aspect tolerance must be a float in (0, 1)")


class SentReferenceRecord(BaseModel):
    """Provenance of one reference under a cap: what was reviewed and what was sent."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    reference_id: RegistryId
    original_image_id: RegistryId
    original_sha256: Sha256Digest
    original_width: StrictInt = Field(ge=1)
    original_height: StrictInt = Field(ge=1)
    original_byte_count: StrictInt = Field(ge=1)
    sent_image_id: RegistryId
    sent_sha256: Sha256Digest
    sent_width: StrictInt = Field(ge=1)
    sent_height: StrictInt = Field(ge=1)
    sent_byte_count: StrictInt = Field(ge=1)
    # Artifact-bound: only the FLUX.2 route downscales; its reference area is the pinned
    # pipeline's (``FLUX_REFERENCE_MAX_PIXELS``). A Qwen-Image reference is never resized.
    max_pixels: StrictInt = Field(ge=1, le=FLUX_REFERENCE_MAX_PIXELS)
    # Decision 349: the long side the size was planned with. Absent from the serialized form
    # while None, so a record made without a long side keeps its digest.
    long_side: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_record(self) -> SentReferenceRecord:
        unchanged = self.sent_sha256 == self.original_sha256
        if unchanged != (
            (self.sent_width, self.sent_height) == (self.original_width, self.original_height)
        ):
            raise ValueError("sent reference size and digest disagree")
        if self.sent_width * self.sent_height > self.max_pixels:
            raise ValueError("sent reference exceeds its cap")
        if self.sent_width > self.original_width or self.sent_height > self.original_height:
            raise ValueError("a sent reference is never upscaled")
        return self

    @property
    def downscaled(self) -> bool:
        return self.sent_sha256 != self.original_sha256


def _largest_reference_grid_pair(
    width: int,
    height: int,
    side_bound: int,
    max_pixels: int,
    grid: int,
    tolerance: float,
) -> tuple[int, int] | None:
    """Scan the shorter grid axis and bisect for the largest valid other side."""

    columns = min(width, side_bound) // grid
    rows = min(height, side_bound) // grid
    cell_budget = max_pixels // (grid * grid)
    fix_width = columns <= rows
    fixed_max, growing_max = sorted((columns, rows))
    best: tuple[int, float] = (0, 0.0)
    target = None
    for fixed in range(1, min(fixed_max, cell_budget) + 1):
        upper = min(growing_max, cell_budget // fixed)

        def rising_error(growing: int, fixed: int = fixed) -> float:
            # Signed relative error increases as the free axis grows, including at the
            # floating-point boundary used by the adjacent-grid check.
            if fix_width:
                return 1.0 - fixed * height / (growing * width)
            return growing * height / (fixed * width) - 1.0

        growing = bisect_right(range(1, upper + 1), tolerance, key=rising_error)
        if growing:
            error = abs(rising_error(growing))
            key = (fixed * growing, -error)
            if error <= tolerance and key > best:
                best = key
                target = (
                    (fixed * grid, growing * grid) if fix_width else (growing * grid, fixed * grid)
                )
    return target


def planned_reference_size(
    width: int,
    height: int,
    max_pixels: int,
    size_multiple: int,
    max_aspect_error: float,
    *,
    long_side: int | None = None,
    shrink: bool = True,
) -> tuple[int, int]:
    """Return the sent size of a ``width`` x ``height`` reference under ``max_pixels``.

    Scale uniformly to the cap, then consider the adjacent size multiples around each
    ideal side. Choose the admissible pair with the least relative width/height error,
    favouring more pixels on a tie. If no adjacent pair fits, choose the largest
    admissible grid pair under the same limits. Refuse if the grid cannot fit.

    ``long_side`` (decision 349) additionally brings the longest side down to that many
    pixels, ratio kept, and never up. ``shrink=False`` (decision 349(4), no long side
    chosen) does not shrink at all: a reference above ``max_pixels`` raises
    :class:`ReferenceTooLargeError` and one that fits can be aligned to the grid.
    """

    values = (width, height, max_pixels, size_multiple)
    if any(type(value) is not int or value < 1 for value in values):
        raise ValueError("reference geometry must be positive integers")
    if type(max_aspect_error) is not float or not 0 < max_aspect_error < 1:
        raise ValueError("reference aspect tolerance must be a float in (0, 1)")
    if long_side is not None and (type(long_side) is not int or long_side < 1):
        raise ValueError("reference long side must be a positive integer")
    if type(shrink) is not bool:
        raise ValueError("reference shrink flag must be a boolean")
    if not shrink and long_side is not None:
        raise ValueError("a reference long side needs shrinking to be allowed")
    if not shrink and width * height > max_pixels:
        raise ReferenceTooLargeError(
            "reference exceeds the hardware pixel bound and no long side was chosen",
            original=(width, height),
            max_pixels=max_pixels,
        )
    scale = min(1.0, math.sqrt(max_pixels / (width * height)))
    if long_side is not None:
        scale = min(scale, long_side / max(width, height))
    ideal_width, ideal_height = width * scale, height * scale
    side_bound = max(width, height) if long_side is None else min(long_side, max(width, height))

    def adjacent(ideal: float, original: int) -> set[int]:
        floor = int(ideal) // size_multiple * size_multiple
        return {
            side
            for side in (floor, floor + size_multiple)
            if size_multiple <= side <= original and side <= side_bound
        }

    candidates = [
        (candidate_width, candidate_height)
        for candidate_width in adjacent(ideal_width, width)
        for candidate_height in adjacent(ideal_height, height)
        if candidate_width * candidate_height <= max_pixels
    ]

    def aspect_error(size: tuple[int, int]) -> float:
        return abs(size[0] * height / (size[1] * width) - 1.0)

    adjacent_best = min(
        candidates, key=lambda size: (aspect_error(size), -(size[0] * size[1])), default=None
    )
    if adjacent_best is not None and aspect_error(adjacent_best) <= max_aspect_error:
        return adjacent_best
    target = _largest_reference_grid_pair(
        width, height, side_bound, max_pixels, size_multiple, max_aspect_error
    )
    # The search predicate omits the grid factor, so recheck with the shared formula: at an
    # exact-tolerance boundary the two can differ by one ulp and only ``aspect_error`` decides.
    if target is not None and aspect_error(target) <= max_aspect_error:
        return target
    proposed = adjacent_best if adjacent_best is not None else target
    if proposed is None:
        raise ReferenceDownscaleError("reference would round to an empty canvas")
    raise ReferenceAspectDistortedError(
        "reference rounding exceeds the configured aspect error tolerance",
        original=(width, height),
        proposed=proposed,
        relative_error=aspect_error(proposed),
        tolerance=max_aspect_error,
    )


def downscale_reference_png(
    data: bytes, target: tuple[int, int], *, max_decode_pixels: int
) -> bytes:
    """Return the Lanczos downscale of one reference as a lossless, colour-kept PNG."""

    try:
        decoded = canonical_rgba8(data, max_image_pixels=max_decode_pixels, role="source")
    except CompositeRefusalError as error:
        raise ReferenceDownscaleError("reference cannot be decoded unambiguously") from error
    if target[0] > decoded.size[0] or target[1] > decoded.size[1]:
        raise ReferenceDownscaleError("a reference is never upscaled")
    # canonical_rgba8 admits only fully opaque pixels, so alpha carries no information and
    # is dropped before resampling (no premultiplication runs).
    resized = decoded.rgba.convert("RGB").resize(target, Image.Resampling.LANCZOS)
    if decoded.decoded_mode == "RGBA":
        resized = resized.convert("RGBA")
    return encode_color_png(resized, decoded.color, _PNG_COMPRESS_LEVEL)


def sent_image_id(image_id: str) -> str:
    """Derive the bounded registry ID of a downscaled reference."""

    limit = 128 - len(_SENT_IMAGE_SUFFIX)
    if len(image_id) <= limit:
        return image_id + _SENT_IMAGE_SUFFIX
    digest = hashlib.sha256(image_id.encode("utf-8")).hexdigest()[:16]
    return image_id[: limit - 17] + "-" + digest + _SENT_IMAGE_SUFFIX


def cap_reference(
    reference: EditorReferenceBinding, cap: ReferenceCap, *, target: tuple[int, int] | None = None
) -> tuple[EditorReferenceBinding, SentReferenceRecord]:
    """Return the reference to send and its provenance record."""

    original = reference.image.descriptor
    size = original.size
    if target is None:
        target = _planned_bound_reference(reference, cap)
    sent = reference
    if target != (size.width, size.height):
        replacement: ImagePayload | AutomaticReferenceImage
        if isinstance(reference.image, AutomaticReferenceImage):
            # The access layer derives the same Lanczos PNG; its bytes never leave it.
            replacement = transformed_reference(
                reference.image,
                image_id=sent_image_id(original.image_id),
                algorithm="lanczos",
                composite_source_resample=None,
                width=target[0],
                height=target[1],
                max_decode_pixels=cap.max_decode_pixels,
                png_compress_level=_PNG_COMPRESS_LEVEL,
            )
        else:
            data = downscale_reference_png(
                reference.image.data, target, max_decode_pixels=cap.max_decode_pixels
            )
            descriptor = ImageDescriptor(
                image_id=sent_image_id(original.image_id),
                role=ImageRole.REFERENCE,
                sha256=hashlib.sha256(data).hexdigest(),
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=target[0], height=target[1]),
                byte_count=len(data),
            )
            replacement = ImagePayload(descriptor=descriptor, data=data)
        sent = reference.model_copy(update={"image": replacement})
    descriptor = sent.image.descriptor
    record = SentReferenceRecord(
        reference_id=reference.reference_id,
        original_image_id=original.image_id,
        original_sha256=original.sha256,
        original_width=size.width,
        original_height=size.height,
        original_byte_count=original.byte_count,
        sent_image_id=descriptor.image_id,
        sent_sha256=descriptor.sha256,
        sent_width=descriptor.size.width,
        sent_height=descriptor.size.height,
        sent_byte_count=descriptor.byte_count,
        max_pixels=cap.max_pixels,
        long_side=cap.long_side,
    )
    return sent, record


def _planned_bound_reference(
    reference: EditorReferenceBinding, cap: ReferenceCap
) -> tuple[int, int]:
    descriptor = reference.image.descriptor
    size = descriptor.size
    try:
        return planned_reference_size(
            size.width,
            size.height,
            cap.max_pixels,
            cap.size_multiple,
            cap.max_aspect_error,
            long_side=cap.long_side,
            shrink=cap.shrink,
        )
    except ReferenceAspectDistortedError as error:
        error.provenance = ReferenceAspectRefusalRecord(
            reference_id=reference.reference_id,
            original_sha256=descriptor.sha256,
            original_width=size.width,
            original_height=size.height,
            proposed_width=error.proposed[0],
            proposed_height=error.proposed[1],
            relative_error=error.relative_error,
            tolerance=error.tolerance,
        )
        raise


def cap_request_references(
    request: EditRequest,
    cap: ReferenceCap,
    *,
    planned: tuple[PlannedEditReference, ...] | None = None,
) -> tuple[EditRequest, tuple[SentReferenceRecord, ...]]:
    """Return the request with every reference under ``cap`` and one record per reference.

    The planned sent sizes are checked first: under ``one_size`` a set that would not
    share the first reference's exact size is refused before any reference is decoded
    (WP12-B2d); under ``per_reference`` each size is planned on its own and kept.
    """

    if not isinstance(cap, ReferenceCap):
        raise TypeError("reference cap is invalid")
    required_ids = frozenset(
        reference_id for edit in request.edits for reference_id in edit.reference_ids
    )
    planned = validate_edit_reference_plan(
        request.references, planned, original=True, required_ids=required_ids
    )
    if not request.references:
        return request, ()
    if planned is None:
        targets = [_planned_bound_reference(reference, cap) for reference in request.references]
    else:
        targets = []
        for reference, row in zip(request.references, planned, strict=True):
            size = reference.image.descriptor.size
            target = (row.sent_width, row.sent_height)
            width, height = target
            if (
                width > size.width
                or height > size.height
                or width * height > cap.max_pixels
                or width % cap.size_multiple
                or height % cap.size_multiple
                or (cap.long_side is not None and max(target) > cap.long_side)
                or abs(width * size.height / (height * size.width) - 1) > cap.max_aspect_error
                or (
                    target != (size.width, size.height)
                    and size.width * size.height > cap.max_decode_pixels
                )
            ):
                raise EditReferencePlanMismatchError(EDIT_REFERENCE_PLAN_MISMATCH)
            targets.append(target)
    if cap.size_policy == "one_size":
        require_uniform_reference_sizes(targets)
    pairs = [
        cap_reference(reference, cap, target=target)
        for reference, target in zip(request.references, targets, strict=True)
    ]
    records = tuple(record for _, record in pairs)
    validate_edit_reference_plan(tuple(reference for reference, _ in pairs), planned, exact=True)
    if not any(record.downscaled for record in records):
        return request, records
    rebuilt = EditRequest.model_validate(
        {
            **{name: getattr(request, name) for name in type(request).model_fields},
            "references": tuple(reference for reference, _ in pairs),
        }
    )
    return rebuilt, records

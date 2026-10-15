"""Original-canvas geometry and lossless binary-mask operations."""

from __future__ import annotations

import hashlib
import io
import math
from dataclasses import dataclass
from typing import Literal

from PIL import Image, ImageChops

from .sam3_contracts import NormalizedBox, PixelBox


class MaskValidationError(ValueError):
    """Raised when a mask is not lossless, binary or source-sized."""


MAX_MASK_CANDIDATES = 128


@dataclass(frozen=True, slots=True)
class MaskCandidate:
    """One validated-service candidate plus explicit identity-selection trust."""

    candidate_id: str
    mask_png: bytes
    trusted: bool = False

    def __post_init__(self) -> None:
        if (
            not isinstance(self.candidate_id, str)
            or not self.candidate_id
            or len(self.candidate_id) > 128
            or any(character in self.candidate_id for character in "\r\n\x00")
        ):
            raise ValueError("candidate identifier is invalid")
        if type(self.mask_png) is not bytes:
            raise ValueError("candidate mask must be bytes")
        if type(self.trusted) is not bool:
            raise ValueError("candidate trust must be a boolean")


@dataclass(frozen=True, slots=True)
class CandidateMaskSelection:
    """A candidate union, trusted singleton, or explicit review decision."""

    status: Literal["ready", "review_required"]
    mask: ValidatedMask | None
    candidate_ids: tuple[str, ...]
    reason: Literal["selected", "no_candidates", "ambiguous_trusted_candidates"]

    def __post_init__(self) -> None:
        if self.status == "ready" and (self.mask is None or self.reason != "selected"):
            raise ValueError("ready selection requires a selected mask")
        if self.status == "review_required" and self.mask is not None:
            raise ValueError("review selection cannot expose an editable mask")


@dataclass(frozen=True, slots=True)
class PlacementGuide:
    """A normalized placement footprint whose trust is decided outside SAM."""

    box: NormalizedBox
    trusted: bool

    def __post_init__(self) -> None:
        if not isinstance(self.box, NormalizedBox):
            raise ValueError("placement box must be normalized")
        if type(self.trusted) is not bool:
            raise ValueError("placement trust must be a boolean")


@dataclass(frozen=True, slots=True)
class EditSupportResult:
    """A bounded editable support mask or a no-mask review/conflict outcome."""

    status: Literal["ready", "review_required", "conflict"]
    mask: ValidatedMask | None
    source: Literal["visible", "placement", "global", "none"]
    reason: Literal[
        "ready",
        "no_visible_support",
        "ambiguous_visible_candidates",
        "untrusted_placement",
        "empty_host_intersection",
        "insufficient_host_contact",
        "protected_overlap",
    ]

    def __post_init__(self) -> None:
        if self.status == "ready" and (self.mask is None or self.reason != "ready"):
            raise ValueError("ready edit support requires a mask")
        if self.status != "ready" and self.mask is not None:
            raise ValueError("review or conflict edit support cannot expose a mask")


def normalized_box_to_pixels(box: NormalizedBox, width: int, height: int) -> PixelBox:
    """Convert normalized XYXY to clamped half-open pixels without losing edge coverage."""

    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ValueError("source dimensions must be positive integers")
    x0 = max(0, min(width - 1, math.floor(box.x0 * width)))
    y0 = max(0, min(height - 1, math.floor(box.y0 * height)))
    x1 = max(x0 + 1, min(width, math.ceil(box.x1 * width)))
    y1 = max(y0 + 1, min(height, math.ceil(box.y1 * height)))
    return PixelBox(x0=x0, y0=y0, x1=x1, y1=y1)


@dataclass(frozen=True, slots=True)
class ValidatedMask:
    """A decoded, source-sized binary mask with stable geometry evidence."""

    png: bytes
    sha256: str
    width: int
    height: int
    area_pixels: int
    box: PixelBox


def encode_binary_mask(image: Image.Image) -> bytes:
    """Encode a binary image as deterministic lossless grayscale PNG."""

    grayscale = image.convert("L")
    extrema = grayscale.getextrema()
    if not isinstance(extrema, tuple) or extrema[0] not in {0, 255} or extrema[1] not in {0, 255}:
        raise MaskValidationError("mask must contain only binary 0/255 values")
    with io.BytesIO() as output:
        grayscale.save(output, format="PNG", optimize=False, compress_level=9)
        return output.getvalue()


def validate_mask_png(png: bytes, *, width: int, height: int) -> ValidatedMask:
    """Decode and validate one original-canvas binary PNG mask."""

    if not png or len(png) > 32 * 1024 * 1024:
        raise MaskValidationError("mask PNG size is invalid")
    try:
        with Image.open(io.BytesIO(png)) as decoded:
            decoded.load()
            mask = decoded.convert("L")
    except (OSError, ValueError) as error:
        raise MaskValidationError("mask PNG could not be decoded") from error
    if mask.size != (width, height):
        raise MaskValidationError("mask does not match the source canvas")
    extrema = mask.getextrema()
    colors = mask.getcolors(maxcolors=3)
    if (
        not isinstance(extrema, tuple)
        or extrema[0] not in {0, 255}
        or extrema[1] not in {0, 255}
        or colors is None
        or any(value not in {0, 255} for _, value in colors)
    ):
        raise MaskValidationError("mask must contain only binary 0/255 values")
    box = mask.getbbox()
    if box is None:
        raise MaskValidationError("mask must contain at least one selected pixel")
    histogram = mask.histogram()
    return ValidatedMask(
        png=png,
        sha256=hashlib.sha256(png).hexdigest(),
        width=width,
        height=height,
        area_pixels=histogram[255],
        box=PixelBox(x0=box[0], y0=box[1], x1=box[2], y1=box[3]),
    )


def combine_masks(
    masks: tuple[bytes, ...],
    *,
    width: int,
    height: int,
    operation: str = "union",
) -> ValidatedMask:
    """Union or intersect validated binary masks on the unchanged source canvas."""

    if not masks:
        raise MaskValidationError("at least one mask is required")
    decoded = _decode_validated_masks(masks, width=width, height=height)
    result = decoded[0]
    for image in decoded[1:]:
        if operation == "union":
            result = ImageChops.lighter(result, image)
        elif operation == "intersection":
            result = ImageChops.darker(result, image)
        else:
            raise ValueError("mask operation must be union or intersection")
    return validate_mask_png(encode_binary_mask(result), width=width, height=height)


def intersect_masks(
    masks: tuple[bytes, ...],
    *,
    width: int,
    height: int,
) -> ValidatedMask | None:
    """Intersect masks and return ``None`` for an empty intersection."""

    if not masks:
        raise MaskValidationError("at least one mask is required")
    decoded = _decode_validated_masks(masks, width=width, height=height)
    result = decoded[0]
    for image in decoded[1:]:
        result = ImageChops.darker(result, image)
    if result.getbbox() is None:
        return None
    return validate_mask_png(encode_binary_mask(result), width=width, height=height)


def masks_overlap(left: bytes, right: bytes, *, width: int, height: int) -> bool:
    """Return whether two validated protected/edit masks share any selected pixel."""

    return intersect_masks((left, right), width=width, height=height) is not None


def shares_instance(
    left: tuple[bytes, ...],
    right: tuple[bytes, ...],
    *,
    width: int,
    height: int,
    min_overlap: float,
) -> bool:
    """Whether a ``left`` and a ``right`` mask are one instance.

    Two masks are one instance when their intersection covers at least ``min_overlap`` of
    the smaller mask's area. Measuring against the smaller mask also catches one mask that
    holds another, such as a merged mask of two objects that contains one of them.
    """

    if (
        isinstance(min_overlap, bool)
        or not isinstance(min_overlap, (int, float))
        or not math.isfinite(min_overlap)
        or not 0 < min_overlap <= 1
    ):
        raise MaskValidationError("instance overlap fraction is invalid")
    sides: list[list[tuple[ValidatedMask, Image.Image]]] = []
    for group in (left, right):
        decoded: list[tuple[ValidatedMask, Image.Image]] = []
        for png in group:
            validated = validate_mask_png(png, width=width, height=height)
            with Image.open(io.BytesIO(png)) as image:
                decoded.append((validated, image.convert("L")))
        sides.append(decoded)
    for first, first_image in sides[0]:
        for second, second_image in sides[1]:
            box = (
                max(first.box.x0, second.box.x0),
                max(first.box.y0, second.box.y0),
                min(first.box.x1, second.box.x1),
                min(first.box.y1, second.box.y1),
            )
            if box[0] >= box[2] or box[1] >= box[3]:
                continue
            shared = ImageChops.darker(first_image.crop(box), second_image.crop(box)).histogram()[
                255
            ]
            if shared >= min_overlap * min(first.area_pixels, second.area_pixels):
                return True
    return False


def select_candidate_masks(
    candidates: tuple[MaskCandidate, ...],
    *,
    selection: Literal["one", "all"],
    width: int,
    height: int,
) -> CandidateMaskSelection:
    """Select a trusted singleton or union all source-canvas candidate masks."""

    if not isinstance(candidates, tuple) or len(candidates) > MAX_MASK_CANDIDATES:
        raise ValueError("candidate set is outside the supported bound")
    if selection not in {"one", "all"}:
        raise ValueError("selection must be one or all")
    if any(not isinstance(candidate, MaskCandidate) for candidate in candidates):
        raise ValueError("candidate set is invalid")
    candidate_ids = tuple(candidate.candidate_id for candidate in candidates)
    if len(candidate_ids) != len(set(candidate_ids)):
        raise ValueError("candidate identifiers must be unique")
    if not candidates:
        return CandidateMaskSelection(
            status="review_required",
            mask=None,
            candidate_ids=(),
            reason="no_candidates",
        )
    if selection == "all":
        selected = combine_masks(
            tuple(candidate.mask_png for candidate in candidates),
            width=width,
            height=height,
        )
        return CandidateMaskSelection(
            status="ready",
            mask=selected,
            candidate_ids=candidate_ids,
            reason="selected",
        )
    trusted = tuple(candidate for candidate in candidates if candidate.trusted)
    if len(trusted) != 1:
        return CandidateMaskSelection(
            status="review_required",
            mask=None,
            candidate_ids=candidate_ids,
            reason="ambiguous_trusted_candidates",
        )
    selected = validate_mask_png(trusted[0].mask_png, width=width, height=height)
    return CandidateMaskSelection(
        status="ready",
        mask=selected,
        candidate_ids=(trusted[0].candidate_id,),
        reason="selected",
    )


def build_edit_support(
    selection: CandidateMaskSelection,
    *,
    width: int,
    height: int,
    host_mask: bytes | None = None,
    placement: PlacementGuide | None = None,
    allow_global: bool = False,
    protected_mask: bytes | None = None,
) -> EditSupportResult:
    """Build visible, placement, or global support without expanding permission."""

    if not isinstance(selection, CandidateMaskSelection):
        raise ValueError("candidate selection is invalid")
    if type(allow_global) is not bool:
        raise ValueError("global permission must be a boolean")
    if selection.status == "ready":
        assert selection.mask is not None
        support = selection.mask
        source: Literal["visible", "placement", "global", "none"] = "visible"
        if host_mask is not None:
            intersected = intersect_masks(
                (support.png, host_mask),
                width=width,
                height=height,
            )
            if intersected is None:
                return EditSupportResult(
                    status="review_required",
                    mask=None,
                    source="visible",
                    reason="empty_host_intersection",
                )
            support = intersected
    elif selection.reason != "no_candidates":
        return EditSupportResult(
            status="review_required",
            mask=None,
            source="none",
            reason="ambiguous_visible_candidates",
        )
    elif placement is not None and not placement.trusted:
        return EditSupportResult(
            status="review_required",
            mask=None,
            source="none",
            reason="untrusted_placement",
        )
    elif placement is not None:
        support = _mask_from_pixel_box(
            normalized_box_to_pixels(placement.box, width, height),
            width=width,
            height=height,
        )
        source = "placement"
    elif allow_global:
        support = _mask_from_pixel_box(
            PixelBox(x0=0, y0=0, x1=width, y1=height),
            width=width,
            height=height,
        )
        source = "global"
    else:
        return EditSupportResult(
            status="review_required",
            mask=None,
            source="none",
            reason="no_visible_support",
        )
    if protected_mask is not None and masks_overlap(
        support.png,
        protected_mask,
        width=width,
        height=height,
    ):
        return EditSupportResult(
            status="conflict",
            mask=None,
            source=source,
            reason="protected_overlap",
        )
    return EditSupportResult(status="ready", mask=support, source=source, reason="ready")


def _decode_validated_masks(
    masks: tuple[bytes, ...],
    *,
    width: int,
    height: int,
) -> list[Image.Image]:
    decoded: list[Image.Image] = []
    for png in masks:
        validate_mask_png(png, width=width, height=height)
        with Image.open(io.BytesIO(png)) as image:
            decoded.append(image.convert("L"))
    return decoded


def _mask_from_pixel_box(box: PixelBox, *, width: int, height: int) -> ValidatedMask:
    image = Image.new("L", (width, height), 0)
    image.paste(255, (box.x0, box.y0, box.x1, box.y1))
    return validate_mask_png(encode_binary_mask(image), width=width, height=height)

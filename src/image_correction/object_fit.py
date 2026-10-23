"""Object-fit margin geometry for object-replacement supports (R3-OBJECT-FIT, decisions 473, 474).

Pure and provider-neutral: no I/O, no editor arguments. The support of a replaced object is
its reviewed silhouette; with the option on, a centred margin (the silhouette's bounding box
scaled by the profile ``factor``) becomes extra editable support. The margin is clipped to the
frame, the user mask, every protected mask and every other region's support, so it never
reaches a pixel that was not already editable or free. The silhouette is always kept whole.
The result carries the requested box, the applied box and the clip reasons, so the evidence
and the preservation checks see the margin as part of the editable region.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from fractions import Fraction
from typing import Final

from PIL import Image, ImageChops
from pydantic import BaseModel, ConfigDict, Field

from .config import ObjectFitSettings
from .contracts import RegistryId, Sha256Digest
from .masking import ValidatedMask, encode_binary_mask, validate_mask_png

# Protocol-bound closed refusal names; each is a ``support_status`` reason, never a silent skip.
OBJECT_FIT_SCOPE_UNSUPPORTED: Final = "object_fit_scope_unsupported"
OBJECT_FIT_MIXED_OPERATIONS: Final = "object_fit_mixed_operations"
OBJECT_FIT_MASK_UNSUPPORTED: Final = "object_fit_mask_unsupported"
OBJECT_FIT_DILATION_FORBIDDEN: Final = "object_fit_dilation_forbidden"

# Protocol-bound clip reason vocabulary recorded in the evidence.
CLIP_PER_SIDE_CAP: Final = "per_side_cap"
CLIP_FRAME: Final = "frame"
CLIP_USER_MASK: Final = "user_mask"
CLIP_HOST_REGION: Final = "host_region"
CLIP_PROTECTED: Final = "protected"
CLIP_OTHER_REGION: Final = "other_region"


class ObjectFitEvidence(BaseModel):
    """What was asked and what was applied for one fitted region."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)

    region_id: RegistryId
    factor: float = Field(gt=1.0, allow_inf_nan=False)
    per_side_cap_px: int | None = Field(ge=1)
    keep_aspect: bool
    original_box_xyxy: tuple[int, int, int, int]
    # The factor-scaled box before any clip; it may lie outside the frame.
    requested_box_xyxy: tuple[int, int, int, int]
    applied_box_xyxy: tuple[int, int, int, int]
    original_area_pixels: int = Field(gt=0)
    applied_area_pixels: int = Field(gt=0)
    applied_mask_sha256: Sha256Digest
    clip_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ObjectFitResult:
    mask: ValidatedMask
    evidence: ObjectFitEvidence


def fit_object(
    original: ValidatedMask,
    *,
    region_id: str,
    settings: ObjectFitSettings,
    allowed_png: bytes | None,
    host_png: bytes | None,
    protected_png: bytes | None,
    others_png: bytes | None,
) -> ObjectFitResult:
    """Return the silhouette plus its clipped margin, with the evidence record."""

    if not settings.enabled or settings.factor is None or settings.keep_aspect is None:
        raise ValueError("object fit requires enabled settings")
    width, height = original.width, original.height
    box = original.box
    box_width, box_height = box.x1 - box.x0, box.y1 - box.y0
    # Exact rational arithmetic: the factor is an unbounded profile value (decision 315), so a
    # float product could overflow to infinity. Outward rounding, so the requested scale is
    # never understated.
    extra = (Fraction(settings.factor) - 1) / 2
    grow_x = math.ceil(extra * box_width)
    grow_y = math.ceil(extra * box_height)
    requested = (box.x0 - grow_x, box.y0 - grow_y, box.x1 + grow_x, box.y1 + grow_y)
    cap = settings.per_side_cap_px
    room_x = min(box.x0, width - box.x1)
    room_y = min(box.y0, height - box.y1)
    reasons: list[str] = []
    if settings.keep_aspect:
        # One uniform scale for both axes: the largest that no side clips.
        cap_ratio = (
            Fraction(1) if cap is None else min(Fraction(cap, grow_x), Fraction(cap, grow_y))
        )
        room_ratio = min(Fraction(room_x, grow_x), Fraction(room_y, grow_y))
        scale = min(Fraction(1), cap_ratio, room_ratio)
        left = right = math.floor(scale * grow_x)
        top = bottom = math.floor(scale * grow_y)
        if scale < 1.0 and cap_ratio <= room_ratio:
            reasons.append(CLIP_PER_SIDE_CAP)
        if scale < 1.0 and room_ratio <= cap_ratio:
            reasons.append(CLIP_FRAME)
    else:
        sides = (
            (box.x0, grow_x),
            (width - box.x1, grow_x),
            (box.y0, grow_y),
            (height - box.y1, grow_y),
        )
        grown = [min(want if cap is None else min(want, cap), room) for room, want in sides]
        left, right, top, bottom = grown
        if cap is not None and any(want > cap for _, want in sides):
            reasons.append(CLIP_PER_SIDE_CAP)
        if any(room < (want if cap is None else min(want, cap)) for room, want in sides):
            reasons.append(CLIP_FRAME)
    applied_box = (box.x0 - left, box.y0 - top, box.x1 + right, box.y1 + bottom)
    base = _image(original.png)
    ring = Image.new("L", base.size, 0)
    ring.paste(255, applied_box)
    ring = ImageChops.subtract(ring, base)
    for clip, png in (
        (CLIP_USER_MASK, allowed_png),
        (CLIP_HOST_REGION, host_png),
        (CLIP_PROTECTED, protected_png),
        (CLIP_OTHER_REGION, others_png),
    ):
        if png is None:
            continue
        before = ring.histogram()[255]
        mask = _image(png)
        # The user mask and the host region keep their pixels; the others remove theirs.
        ring = (
            ImageChops.darker(ring, mask)
            if clip in {CLIP_USER_MASK, CLIP_HOST_REGION}
            else ImageChops.subtract(ring, mask)
        )
        if ring.histogram()[255] < before:
            reasons.append(clip)
    fitted = validate_mask_png(
        encode_binary_mask(ImageChops.lighter(base, ring)), width=width, height=height
    )
    evidence = ObjectFitEvidence(
        region_id=region_id,
        factor=settings.factor,
        per_side_cap_px=cap,
        keep_aspect=settings.keep_aspect,
        original_box_xyxy=(box.x0, box.y0, box.x1, box.y1),
        requested_box_xyxy=requested,
        applied_box_xyxy=(fitted.box.x0, fitted.box.y0, fitted.box.x1, fitted.box.y1),
        original_area_pixels=original.area_pixels,
        applied_area_pixels=fitted.area_pixels,
        applied_mask_sha256=fitted.sha256,
        clip_reasons=tuple(reasons),
    )
    return ObjectFitResult(fitted, evidence)


def _image(png: bytes) -> Image.Image:
    with Image.open(io.BytesIO(png)) as decoded:
        return decoded.convert("L")

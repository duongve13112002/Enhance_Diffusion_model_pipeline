"""Correction-side per-reference pixel cap (R2 WP12-B2b decision 55).

A FLUX.2 Klein reference route may declare ``reference_max_pixels``. Before any
transport, every larger reference is downscaled to fit it: the aspect ratio is kept,
both sides are rounded down to the route's size multiple, and nothing is ever upscaled.
The resize uses Lanczos, the filter the pinned FLUX.2 Klein pipeline would use for its
own 1 MP reference resize; that resize never runs for the managed adapter's list input
(N032), where the pipeline instead center-crops every reference to the first reference's
size (N032 addendum, WP12-B2c QA P3-6). The result is a lossless PNG that keeps the
reference's colour metadata. Because the cap runs in the correction pipeline, the same
bytes reach a managed or a remote Images Edit provider, and the sent size and digest are
recorded. The managed FLUX.2 Klein listener refuses any larger reference (decision 59).

A reference that already fits is sent unchanged. A reference that cannot be decoded
unambiguously (``deterministic_composite.canonical_rgba8``) or whose side would round to
zero is refused with ``reference_downscale_unsupported``; nothing is silently skipped.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Final

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from image_correction.config import FLUX_REFERENCE_MAX_PIXELS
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

# Stable refusal code (protocol-bound).
REFERENCE_DOWNSCALE_UNSUPPORTED: Final = "reference_downscale_unsupported"
# Suffix of a downscaled reference's image ID, as for a composite-route sent image.
_SENT_IMAGE_SUFFIX: Final = ".sent"
# Lossless PNG container setting (protocol-bound): it changes only the compressed bytes,
# never a decoded pixel, and is fixed so the sent digest is reproducible.
_PNG_COMPRESS_LEVEL: Final = 6


class ReferenceDownscaleError(ValueError):
    """A reference cannot be brought under the route's cap without an interpretation."""

    code = REFERENCE_DOWNSCALE_UNSUPPORTED


@dataclass(frozen=True, slots=True)
class ReferenceCap:
    """One route's validated cap: pixels, size multiple and the decode bound."""

    max_pixels: int
    size_multiple: int
    max_decode_pixels: int

    def __post_init__(self) -> None:
        values = (self.max_pixels, self.size_multiple, self.max_decode_pixels)
        if any(type(value) is not int or value < 1 for value in values):
            raise ValueError("reference cap values must be positive integers")
        if not self.size_multiple**2 <= self.max_pixels <= FLUX_REFERENCE_MAX_PIXELS:
            raise ValueError("reference cap is outside its supported range")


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
    max_pixels: StrictInt = Field(ge=1, le=FLUX_REFERENCE_MAX_PIXELS)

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


def planned_reference_size(
    width: int, height: int, max_pixels: int, size_multiple: int
) -> tuple[int, int]:
    """Return the sent size of a ``width`` x ``height`` reference under ``max_pixels``.

    A reference that fits is unchanged. Otherwise both sides scale by
    ``sqrt(max_pixels / (width * height))`` and round down to ``size_multiple``; a side
    that would round to zero is refused.
    """

    values = (width, height, max_pixels, size_multiple)
    if any(type(value) is not int or value < 1 for value in values):
        raise ValueError("reference geometry must be positive integers")
    if width * height <= max_pixels:
        return width, height
    scale = math.sqrt(max_pixels / (width * height))
    sent_width = int(width * scale) // size_multiple * size_multiple
    sent_height = int(height * scale) // size_multiple * size_multiple
    # Floating-point rounding must never let the product exceed the cap.
    while sent_width * sent_height > max_pixels and min(sent_width, sent_height) > 0:
        if sent_width >= sent_height:
            sent_width -= size_multiple
        else:
            sent_height -= size_multiple
    if min(sent_width, sent_height) < size_multiple:
        raise ReferenceDownscaleError("reference would round to an empty canvas")
    return sent_width, sent_height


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
    reference: EditorReferenceBinding, cap: ReferenceCap
) -> tuple[EditorReferenceBinding, SentReferenceRecord]:
    """Return the reference to send and its provenance record."""

    original = reference.image.descriptor
    size = original.size
    target = planned_reference_size(size.width, size.height, cap.max_pixels, cap.size_multiple)
    sent = reference
    if target != (size.width, size.height):
        data = downscale_reference_png(
            reference.image.data, target, max_decode_pixels=cap.max_decode_pixels
        )
        image = ImagePayload(
            descriptor=ImageDescriptor(
                image_id=sent_image_id(original.image_id),
                role=ImageRole.REFERENCE,
                sha256=hashlib.sha256(data).hexdigest(),
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=target[0], height=target[1]),
                byte_count=len(data),
            ),
            data=data,
        )
        sent = reference.model_copy(update={"image": image})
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
    )
    return sent, record


def cap_request_references(
    request: EditRequest, cap: ReferenceCap
) -> tuple[EditRequest, tuple[SentReferenceRecord, ...]]:
    """Return the request with every reference under ``cap`` and one record per reference."""

    if not isinstance(cap, ReferenceCap):
        raise TypeError("reference cap is invalid")
    if not request.references:
        return request, ()
    pairs = [cap_reference(reference, cap) for reference in request.references]
    records = tuple(record for _, record in pairs)
    if not any(record.downscaled for record in records):
        return request, records
    rebuilt = EditRequest.model_validate(
        {
            **request.model_dump(mode="python"),
            "references": tuple(reference for reference, _ in pairs),
        }
    )
    return rebuilt, records

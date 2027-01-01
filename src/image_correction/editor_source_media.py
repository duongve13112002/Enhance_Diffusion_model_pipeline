"""Decision 1216 source transport in the checked displayed coordinate frame."""

from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated, Literal

from PIL import Image
from pydantic import ConfigDict, Field, StrictInt, StrictStr
from pydantic.dataclasses import dataclass as validated_dataclass

from .image_headers import (
    displayed_image,
    read_encoded_image_header,
    read_image_orientation,
    read_png_structure,
)
from .image_transfer import encode_png

if TYPE_CHECKING:
    from .editor_contracts import EditorResult, EditRequest, ImagePayload

EditSourceOrientation = Literal["preserve_bytes", "upright"]
SourceTransform = Literal["none", "exif_transpose_png"]

# EXIF orientation is an enumerated TIFF field, with identity encoded as 1.
_IDENTITY_ORIENTATION = 1
_LAST_EXIF_ORIENTATION = 8
_PNG_BYTE_SAMPLE_BITS = 8
_Size = tuple[Annotated[StrictInt, Field(gt=0)], Annotated[StrictInt, Field(gt=0)]]
_Digest = Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]


@validated_dataclass(
    frozen=True, slots=True, config=ConfigDict(extra="forbid", hide_input_in_errors=True)
)
class SourceOrientationRecord:
    """Payload-free evidence of the orientation step."""

    original_sha256: _Digest
    sent_sha256: _Digest
    original_size: _Size
    displayed_size: _Size
    sent_size: _Size
    exif_orientation: Annotated[
        StrictInt, Field(ge=_IDENTITY_ORIENTATION, le=_LAST_EXIF_ORIENTATION)
    ]
    transform: SourceTransform


@dataclass(frozen=True, slots=True)
class OrientedEditSource:
    data: bytes = field(repr=False)
    media_type: str
    record: SourceOrientationRecord


class EditSupportGeometryError(ValueError):
    """The support bytes and displayed source have different dimensions."""


def orient_edit_source(
    data: bytes, policy: EditSourceOrientation, *, max_image_pixels: int
) -> OrientedEditSource:
    """Derive upright bytes without a resize, color conversion, or reoriented support."""
    if policy not in ("preserve_bytes", "upright"):
        raise ValueError("invalid edit source orientation policy")
    header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
    digest = hashlib.sha256(data).hexdigest()
    media_type = header.media_type
    displayed_size = (header.width, header.height)
    sent = data
    transform: SourceTransform = "none"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                orientation = read_image_orientation(data, opened)
                original_size = opened.size
                if policy == "upright" and orientation != _IDENTITY_ORIENTATION:
                    if (
                        opened.format == "PNG"
                        and read_png_structure(data).bit_depth > _PNG_BYTE_SAMPLE_BITS
                        and not opened.mode.startswith("I;16")
                    ):
                        raise ValueError("orientation would narrow PNG samples")
                    icc = opened.info.get("icc_profile")
                    with displayed_image(data, opened) as upright:
                        sent = encode_png(
                            upright, icc_profile=icc if isinstance(icc, bytes) else None
                        )
                    media_type = "image/png"
                    transform = "exif_transpose_png"
    except (
        Image.DecompressionBombWarning,
        Image.DecompressionBombError,
        OSError,
        SyntaxError,
        ValueError,
    ):
        raise ValueError("edit source orientation cannot be applied") from None
    return OrientedEditSource(
        sent,
        media_type,
        SourceOrientationRecord(
            original_sha256=digest,
            sent_sha256=digest if sent is data else hashlib.sha256(sent).hexdigest(),
            original_size=original_size,
            displayed_size=displayed_size,
            sent_size=original_size if transform == "none" else displayed_size,
            exif_orientation=orientation,
            transform=transform,
        ),
    )


def validate_edit_support(
    data: bytes,
    source: SourceOrientationRecord,
    *,
    max_image_pixels: int,
    encoded_source_required: bool = True,
) -> None:
    """Require the support and the encoded source to share the displayed frame."""
    if encoded_source_required and (
        source.sent_size != source.displayed_size
        or (source.transform == "none" and source.exif_orientation != _IDENTITY_ORIENTATION)
    ):
        raise EditSupportGeometryError("encoded edit source geometry differs from support")
    header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
    if (header.width, header.height) != source.displayed_size:
        raise EditSupportGeometryError("edit support geometry differs from the displayed source")
    with Image.open(io.BytesIO(data)) as opened:
        if read_image_orientation(data, opened) != _IDENTITY_ORIENTATION:
            raise ValueError("edit support must be stored in its displayed orientation")


def prepare_editor_source(
    request: EditRequest,
    policy: EditSourceOrientation,
    *,
    max_image_pixels: int,
    encoded_source_required: bool = True,
) -> tuple[ImagePayload, SourceOrientationRecord]:
    """Rebind the source payload only after checking its original identity and support."""
    from .editor_contracts import ImageMediaType, ImagePayload

    source = request.source
    prepared = orient_edit_source(source.data, policy, max_image_pixels=max_image_pixels)
    record = prepared.record
    if record.original_sha256 != source.descriptor.sha256 or record.displayed_size != (
        source.descriptor.size.width,
        source.descriptor.size.height,
    ):
        raise ValueError("edit source differs from its descriptor")
    original = read_encoded_image_header(source.data, max_image_pixels=max_image_pixels)
    if original.media_type != source.descriptor.media_type or len(source.data) != (
        source.descriptor.byte_count
    ):
        raise ValueError("edit source differs from its descriptor")
    for support in (request.native_mask, request.soft_mask, request.region_guide):
        if support is not None:
            if hashlib.sha256(support.image.data).hexdigest() != support.image.descriptor.sha256:
                raise ValueError("edit support differs from its descriptor")
            validate_edit_support(
                support.image.data,
                record,
                max_image_pixels=max_image_pixels,
                encoded_source_required=encoded_source_required,
            )
    if prepared.data is source.data:
        return source, record
    return ImagePayload(
        descriptor=source.descriptor.model_copy(
            update={
                "sha256": record.sent_sha256,
                "media_type": ImageMediaType(prepared.media_type),
                "byte_count": len(prepared.data),
            }
        ),
        data=prepared.data,
    ), record


def rebind_oriented_source(request: EditRequest, source: ImagePayload) -> EditRequest:
    """Use the verified derivative with the same displayed-frame support bindings."""
    if source is request.source:
        return request
    original_digest = request.source.descriptor.sha256
    if any(region.source_sha256 != original_digest for region in request.regions):
        raise ValueError("edit region belongs to a different source")
    return request.model_copy(
        update={
            "source": source,
            "regions": tuple(
                region.model_copy(update={"source_sha256": source.descriptor.sha256})
                for region in request.regions
            ),
        }
    )


def record_source_orientation(
    result: EditorResult, record: SourceOrientationRecord
) -> EditorResult:
    if result.provenance is None:
        return result
    provenance = result.provenance
    # A listener may orient the original when its client preserved the bytes.
    downstream = provenance.source_orientation
    if (
        record.transform != "none"
        and downstream is not None
        and downstream.original_sha256 == record.sent_sha256
        and downstream.transform != "none"
    ):
        raise ValueError("the editor applied a second orientation transform")
    return result.model_copy(
        update={
            "provenance": provenance.model_copy(
                update={
                    "source_orientation": record,
                    "source_sha256": (
                        None if provenance.source_sha256 is None else record.original_sha256
                    ),
                }
            )
        }
    )

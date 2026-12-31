"""The optional user edit mask of a correction job (decision 384).

The mask travels in its own role-typed field end to end: it is never a reference, never
counted against the reference budget and never inferred from one. This module owns the
refusal vocabulary and the one strict, read-only decode every writer and reader of the
mask uses, so an uploaded, stored and replayed mask are judged by the same rules.
"""

from __future__ import annotations

import hashlib
import io
import struct
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from PIL import ExifTags, Image

from image_correction.deliverable_label import (
    REASON_OUT_OF_REGION_DROPPED,
    REASON_USER_MASK_EXCLUDES_PLAN,
    REASON_USER_MASK_SOFT_GUIDE,
)
from image_correction.image_headers import (
    AlternateOrientationError,
    ImageFrameError,
    read_exif_orientation,
    read_png_structure,
    require_single_frame_image,
)

# Protocol-bound: the wire role and media type of the user mask part.
USER_MASK_ROLE: Final = "mask"
USER_MASK_MEDIA_TYPE: Final = "image/png"
# Protocol-bound: the sample depth and the two editable/preserved values of a mask PNG
# (255 = editable, 0 = preserved). Grey values are refused, never thresholded.
_MASK_BIT_DEPTH: Final = 8
_EDITABLE: Final = 255
_PRESERVED: Final = 0
# Protocol-bound: the colour count that admits only the two mask values.
_MAX_MASK_COLORS: Final = 2
# Protocol-bound: EXIF orientation 1 is the identity. The source is read EXIF-corrected, so a
# mask carrying any other orientation would not line up with the pixels it was drawn on.
_IDENTITY_ORIENTATION: Final = 1

# Protocol-bound refusal tokens (HTTP 422 error codes); the set is closed.
MASK_GEOMETRY_MISMATCH: Final = "mask_geometry_mismatch"
MASK_MULTI_FRAME: Final = "mask_multi_frame"
MASK_NOT_AN_IMAGE: Final = "mask_not_an_image"
MASK_MEDIA_TYPE_INVALID: Final = "mask_media_type_invalid"
MASK_NOT_BINARY: Final = "mask_not_binary"
MASK_ORIENTATION_NOT_IDENTITY: Final = "mask_orientation_not_identity"
MASK_EMPTY: Final = "mask_empty"
MASK_IN_REFERENCE_SLOT: Final = "mask_in_reference_slot"
REFERENCE_PART_NOT_ACCEPTED: Final = "reference_part_not_accepted"
REFERENCE_SENT_AS_MASK: Final = "reference_sent_as_mask"
MASK_METADATA_MISMATCH: Final = "mask_metadata_mismatch"
# Refused by name where a masked job would be forked or re-derived (never dropped).
USER_MASK_FORK_UNSUPPORTED: Final = "user_mask_fork_unsupported"
# The planned support lies wholly outside the user mask; B4b replaces this with a re-plan.
USER_MASK_EXCLUDES_PLAN: Final = REASON_USER_MASK_EXCLUDES_PLAN
# B4a (decisions 375-378, 384): an edit whose own support lies wholly outside the user mask is
# a planner error; it is dropped, never edited and never widened to fit.
OUT_OF_REGION_DROPPED: Final = REASON_OUT_OF_REGION_DROPPED
# The declared drop scope differs from the one the support geometry yields (fail closed).
OUT_OF_REGION_SCOPE_MISMATCH: Final = "out_of_region_scope_mismatch"
# A drop together with evidence B4a cannot narrow safely (relation envelopes, automatic
# references, placement or editor-placed regions): the source is answered, nothing is edited.
OUT_OF_REGION_UNSUPPORTED: Final = "out_of_region_unsupported"
# The reasons that end a masked job with the unedited source (``not_edited``).
SOURCE_DELIVERY_REASONS: Final = frozenset({USER_MASK_EXCLUDES_PLAN, OUT_OF_REGION_UNSUPPORTED})
# The stored mask no longer matches the request digest (dropped, extra or altered).
USER_MASK_INTEGRITY: Final = "user_mask_integrity"
# A mask-free editor capability cannot carry the mask, so it never serves a masked job.
USER_MASK_EDITOR_UNSUPPORTED: Final = "user_mask_editor_unsupported"
# A soft-guide editor (mask sent as a visual hint) delivers the result unverified.
USER_MASK_SOFT_GUIDE: Final = REASON_USER_MASK_SOFT_GUIDE

USER_MASK_REFUSAL_CODES: Final = frozenset(
    {
        MASK_GEOMETRY_MISMATCH,
        MASK_MULTI_FRAME,
        MASK_NOT_AN_IMAGE,
        MASK_MEDIA_TYPE_INVALID,
        MASK_NOT_BINARY,
        MASK_ORIENTATION_NOT_IDENTITY,
        MASK_EMPTY,
        MASK_IN_REFERENCE_SLOT,
        REFERENCE_PART_NOT_ACCEPTED,
        REFERENCE_SENT_AS_MASK,
        MASK_METADATA_MISMATCH,
        USER_MASK_FORK_UNSUPPORTED,
        USER_MASK_EXCLUDES_PLAN,
        OUT_OF_REGION_SCOPE_MISMATCH,
        OUT_OF_REGION_UNSUPPORTED,
        USER_MASK_INTEGRITY,
        USER_MASK_EDITOR_UNSUPPORTED,
    }
)


def order_routes_for_user_mask[Route](
    routes: Sequence[Route],
    *,
    mask_free: Callable[[Route], bool],
    soft_mask: Callable[[Route], bool],
) -> tuple[Route, ...]:
    """The routes a masked job may run, in order: hard-mask first, soft-guide second.

    Decision 384: a mask-free route would drop the mask, so it never serves a masked job;
    the order inside each group is the configured one. The coordinator, the operator and the
    registry all read this one function, so a route cursor names the same route in each.
    """

    return (
        *(item for item in routes if not mask_free(item) and not soft_mask(item)),
        *(item for item in routes if soft_mask(item)),
    )


class UserMaskError(ValueError):
    """A user mask refused by a named, closed-vocabulary code."""

    def __init__(self, code: str) -> None:
        if code not in USER_MASK_REFUSAL_CODES:
            raise ValueError("user mask refusal code is not registered")
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ValidatedUserMask:
    """Identity of an accepted mask; the editable pixels are exactly the upload's 255s."""

    sha256: str
    width: int
    height: int
    editable_pixels: int


def validate_user_mask(
    data: bytes,
    *,
    source_width: int,
    source_height: int,
    max_image_pixels: int,
) -> ValidatedUserMask:
    """Decode one uploaded mask once and return its identity, or raise ``UserMaskError``.

    Accepts only a single-frame, 8-bit, single-channel PNG whose size equals the source and
    whose pixels are exactly 0 (preserved) or 255 (editable), with at least one editable
    pixel. The bytes are not rewritten: the editable pixels are the upload's own.
    """

    if type(data) is not bytes or not data:
        raise UserMaskError(MASK_NOT_AN_IMAGE)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                image_format = opened.format
                size = opened.size
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise UserMaskError(MASK_GEOMETRY_MISMATCH) from None
    except (OSError, ValueError):
        raise UserMaskError(MASK_NOT_AN_IMAGE) from None
    if image_format != "PNG":
        raise UserMaskError(MASK_MEDIA_TYPE_INVALID)
    if size != (source_width, source_height) or size[0] * size[1] > max_image_pixels:
        raise UserMaskError(MASK_GEOMETRY_MISMATCH)
    try:
        require_single_frame_image(data)
        structure = read_png_structure(data)
    except ImageFrameError:
        raise UserMaskError(MASK_MULTI_FRAME) from None
    except AlternateOrientationError:
        raise UserMaskError(MASK_ORIENTATION_NOT_IDENTITY) from None
    except ValueError:
        raise UserMaskError(MASK_NOT_AN_IMAGE) from None
    if structure.animated:
        raise UserMaskError(MASK_MULTI_FRAME)
    if structure.bit_depth != _MASK_BIT_DEPTH:
        raise UserMaskError(MASK_NOT_BINARY)
    try:
        with Image.open(io.BytesIO(data)) as decoded:
            decoded.load()
            if decoded.mode != "L" or decoded.has_transparency_data:
                raise UserMaskError(MASK_NOT_BINARY)
            # After ``load()``, so an eXIf chunk placed after the pixel data is seen too. The
            # strict parse refuses a malformed eXIf payload; ``getexif`` (Pillow 12.3.0) also
            # reads a ``Raw profile type exif`` text chunk and an XMP ``tiff:Orientation``; its
            # "Corrupt EXIF data" warning is an error here, so a damaged directory is refused.
            chunk_orientation = read_exif_orientation(decoded.info.get("exif"))
            with warnings.catch_warnings():
                warnings.simplefilter("error", UserWarning)
                read_orientation = decoded.getexif().get(
                    ExifTags.Base.Orientation, _IDENTITY_ORIENTATION
                )
            if (
                chunk_orientation != _IDENTITY_ORIENTATION
                or read_orientation != _IDENTITY_ORIENTATION
            ):
                raise UserMaskError(MASK_ORIENTATION_NOT_IDENTITY)
            colors = decoded.getcolors(maxcolors=_MAX_MASK_COLORS)
    except UserMaskError:
        raise
    except (
        OSError,
        ValueError,
        SyntaxError,
        UserWarning,
        struct.error,
        Image.DecompressionBombError,
    ):
        raise UserMaskError(MASK_NOT_AN_IMAGE) from None
    if colors is None or any(value not in {_PRESERVED, _EDITABLE} for _, value in colors):
        raise UserMaskError(MASK_NOT_BINARY)
    editable = sum(count for count, value in colors if value == _EDITABLE)
    if editable < 1:
        raise UserMaskError(MASK_EMPTY)
    return ValidatedUserMask(
        sha256=hashlib.sha256(data).hexdigest(),
        width=size[0],
        height=size[1],
        editable_pixels=editable,
    )


def user_mask_part_issue(
    declared_role: str,
    declared_media_type: str,
    declared_byte_count: int,
    declared_sha256: str,
    *,
    part_media_type: str | None,
    data: bytes,
) -> str | None:
    """Return the refusal code for a declaration that disagrees with the mask part, if any."""

    if declared_role != USER_MASK_ROLE:
        return REFERENCE_SENT_AS_MASK if declared_role == "reference" else MASK_METADATA_MISMATCH
    if declared_media_type != USER_MASK_MEDIA_TYPE or part_media_type != USER_MASK_MEDIA_TYPE:
        return MASK_MEDIA_TYPE_INVALID
    if declared_byte_count != len(data) or declared_sha256 != hashlib.sha256(data).hexdigest():
        return MASK_METADATA_MISMATCH
    return None


__all__ = [
    "USER_MASK_MEDIA_TYPE",
    "USER_MASK_REFUSAL_CODES",
    "USER_MASK_ROLE",
    "UserMaskError",
    "ValidatedUserMask",
    "user_mask_part_issue",
    "validate_user_mask",
]

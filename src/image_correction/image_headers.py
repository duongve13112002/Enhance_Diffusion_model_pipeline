"""Bounded encoded-image header validation without pixel decoding."""

from __future__ import annotations

import hashlib
import io
import warnings
import zlib
from dataclasses import dataclass
from typing import Literal

from PIL import Image

MAX_EXIF_BYTES = 262_144
# PNG wire constants (protocol-bound): the signature and the APNG chunk types.
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_APNG_CHUNKS = frozenset({b"acTL", b"fcTL", b"fdAT"})
# Protocol-bound metadata carriers recognizable without loading pixels or inflating text chunks.
_PNG_ALTERNATE_EXIF = (b"Raw profile type exif\0", b"XML:com.adobe.xmp\0")
_EXIF_TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}
# WebP RIFF wire constants (protocol-bound): the VP8X animation flag and the
# animation chunk types.
_WEBP_ANIMATION_FLAG = 0x02
_WEBP_ANIMATION_CHUNKS = frozenset({b"ANIM", b"ANMF"})
_VP8X_BODY_BYTES = 10


class ImagePixelBoundError(ValueError):
    """The declared pixel count is above the caller's bound or Pillow's bomb limit."""


class ImageFrameError(ValueError):
    """A decodable image that is animated or holds more than one frame."""


class ImageOrientationError(ValueError):
    """The encoded bytes do not identify one valid displayed orientation."""


class AlternateOrientationError(ImageOrientationError):
    """A secondary metadata carrier can change how a decoder displays the image."""


@dataclass(frozen=True, slots=True)
class EncodedImageHeader:
    """Lazy encoded-image identity needed before transient-child decoding."""

    media_type: str
    width: int
    height: int


def validate_encoded_image_header(
    data: bytes,
    *,
    expected_sha256: str,
    expected_width: int,
    expected_height: int,
    expected_media_type: str,
    max_image_pixels: int,
) -> None:
    """Validate identity, lazy container metadata and oriented dimensions."""

    if not data or hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError("image digest is invalid")
    if expected_media_type not in {"image/png", "image/jpeg", "image/webp"}:
        raise ValueError("image media type is unsupported")
    header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
    if header.media_type != expected_media_type:
        raise ValueError("image media type does not match its bytes")
    if (header.width, header.height) != (expected_width, expected_height):
        raise ValueError("image dimensions do not match metadata")


@dataclass(frozen=True, slots=True)
class PngStructure:
    """IHDR sample depth and APNG presence read from the raw PNG chunk stream."""

    bit_depth: int
    animated: bool
    orientation: int
    alternate_orientation: bool


def read_png_structure(data: bytes) -> PngStructure:
    """Walk every PNG chunk header; report the IHDR bit depth and any APNG chunk.

    Pillow silently narrows 16-bit samples to 8 bits and exposes only the default
    image of an APNG, so callers that need exact 8-bit single-frame semantics read the
    declared structure here instead of trusting the decoded mode.
    """

    if type(data) is not bytes or not data.startswith(_PNG_SIGNATURE):
        raise ValueError("PNG signature is missing")
    offset = len(_PNG_SIGNATURE)
    bit_depth: int | None = None
    animated = False
    orientation: int | None = None
    alternate_orientation = False
    while True:
        if offset + 12 > len(data):
            raise ValueError("PNG chunk stream is truncated")
        length = int.from_bytes(data[offset : offset + 4], "big")
        kind = data[offset + 4 : offset + 8]
        body_end = offset + 8 + length
        if body_end + 4 > len(data):
            if kind == b"eXIf":
                raise ImageOrientationError("PNG EXIF metadata is truncated")
            raise ValueError("PNG chunk body is truncated")
        if bit_depth is None:
            if kind != b"IHDR" or length != 13:
                raise ValueError("PNG must start with IHDR")
            # IHDR body: width (4), height (4), then the bit depth byte.
            bit_depth = data[offset + 16]
        elif kind in _APNG_CHUNKS:
            animated = True
        elif kind == b"eXIf":
            body = offset + 8
            if alternate_orientation:
                raise AlternateOrientationError("PNG has multiple orientation carriers")
            if (
                orientation is not None
                or length > MAX_EXIF_BYTES
                or zlib.crc32(memoryview(data)[offset + 4 : body_end])
                != int.from_bytes(data[body_end : body_end + 4], "big")
            ):
                raise ImageOrientationError("PNG EXIF metadata is invalid or duplicated")
            orientation = _checked_exif(data[body:body_end])
        elif kind in {b"tEXt", b"zTXt", b"iTXt"} and data.startswith(
            _PNG_ALTERNATE_EXIF, offset + 8, body_end
        ):
            if orientation is not None or alternate_orientation:
                raise AlternateOrientationError("PNG has multiple orientation carriers")
            alternate_orientation = True
        elif kind == b"IEND":
            return PngStructure(
                bit_depth=bit_depth,
                animated=animated,
                orientation=orientation or 1,
                alternate_orientation=alternate_orientation,
            )
        offset = body_end + 4


def read_webp_animated(data: bytes) -> bool:
    """Walk every WebP RIFF chunk; report a VP8X animation flag or any animation chunk.

    Pillow reports ``n_frames == 1`` for an animated WebP holding one ``ANMF`` frame,
    so the declared container structure is read here instead.
    """

    return _read_webp_metadata(data)[0]


def read_webp_canvas_size(data: bytes) -> tuple[int, int]:
    """Read the first WebP chunk's canvas before Pillow allocates its decoder."""
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("WebP RIFF header is missing")
    kind = data[12:16]
    length = int.from_bytes(data[16:20], "little")
    body = data[20:30]
    # WebP wire terms: extended dimensions are 24-bit. VP8 and VP8L use 14 bits.
    side_mask = (1 << 14) - 1
    if kind == b"VP8X" and min(length, len(body)) >= _VP8X_BODY_BYTES:
        return 1 + int.from_bytes(body[4:7], "little"), 1 + int.from_bytes(body[7:10], "little")
    if kind == b"VP8L" and min(length, len(body)) >= 5 and body[0] == 0x2F:
        packed = int.from_bytes(body[1:5], "little")
        return 1 + (packed & side_mask), 1 + ((packed >> 14) & side_mask)
    if kind == b"VP8 " and min(length, len(body)) >= 10 and body[3:6] == b"\x9d\x01\x2a":
        width = int.from_bytes(body[6:8], "little") & side_mask
        height = int.from_bytes(body[8:10], "little") & side_mask
        if width and height:
            return width, height
    raise ValueError("WebP canvas header is invalid")


def _read_webp_metadata(data: bytes) -> tuple[bool, int]:
    if type(data) is not bytes or len(data) < 12 or data[:4] != b"RIFF":
        raise ValueError("WebP RIFF header is missing")
    if data[8:12] != b"WEBP":
        raise ValueError("WebP RIFF header is missing")
    end = 8 + int.from_bytes(data[4:8], "little")
    if end > len(data):
        raise ValueError("WebP RIFF stream is truncated")
    offset = 12
    animated = False
    orientation: int | None = None
    while offset < end:
        if offset + 8 > end:
            raise ValueError("WebP chunk header is truncated")
        kind = data[offset : offset + 4]
        length = int.from_bytes(data[offset + 4 : offset + 8], "little")
        body = offset + 8
        if body + length > end:
            raise ValueError("WebP chunk body is truncated")
        if kind == b"VP8X":
            if offset != 12 or length < _VP8X_BODY_BYTES:
                raise ValueError("WebP VP8X chunk is invalid")
            animated = animated or bool(data[body] & _WEBP_ANIMATION_FLAG)
        elif kind in _WEBP_ANIMATION_CHUNKS:
            animated = True
        elif kind == b"EXIF":
            if orientation is not None or length > MAX_EXIF_BYTES:
                raise ImageOrientationError("WebP EXIF metadata is invalid or duplicated")
            orientation = _checked_exif(data[body : body + length])
        elif kind == b"XMP " and data.find(b"tiff:Orientation", body, body + length) != -1:
            raise ImageOrientationError("WebP XMP orientation is unsupported")
        # RIFF chunk bodies are padded to an even length.
        offset = body + length + (length & 1)
    if offset == 12 or offset != end:
        raise ValueError("WebP chunk stream is invalid")
    return animated, orientation or 1


def require_single_frame_image(data: bytes) -> None:
    """Refuse an animated or multi-frame image instead of silently reading frame 0.

    Checks Pillow's frame count and, because Pillow hides a single-frame APNG or
    animated WebP behind ``n_frames == 1``, the declared PNG or WebP structure.
    """

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                image_format = opened.format
                frames = getattr(opened, "n_frames", 1)
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        ValueError,
    ) as error:
        raise ValueError("image could not be decoded") from error
    if (
        frames != 1
        or (image_format == "PNG" and read_png_structure(data).animated)
        or (image_format == "WEBP" and read_webp_animated(data))
    ):
        raise ImageFrameError("image must be a single still frame")


def read_encoded_image_header(data: bytes, *, max_image_pixels: int) -> EncodedImageHeader:
    """Read bounded format, pixel count and oriented dimensions without ``load()``."""

    if not data:
        raise ValueError("image could not be decoded")
    if type(max_image_pixels) is not int or max_image_pixels < 1:
        raise ValueError("image pixel bound is invalid")
    webp_size = None
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        webp_size = read_webp_canvas_size(data)
        if webp_size[0] * webp_size[1] > max_image_pixels:
            raise ImagePixelBoundError("image pixel count exceeds its configured bound")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                image_format = opened.format
                size = opened.size
                if webp_size is not None and size != webp_size:
                    raise ValueError("WebP decoder dimensions differ from the canvas header")
                if size[0] * size[1] > max_image_pixels:
                    raise ImagePixelBoundError("image pixel count exceeds its configured bound")
                orientation = read_image_orientation(data, opened)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ImagePixelBoundError("image pixel count exceeds its configured bound") from error
    except (ImagePixelBoundError, ImageOrientationError, ImageFrameError):
        raise
    except (OSError, ValueError) as error:
        raise ValueError("image could not be decoded") from error
    media_type = {
        "PNG": "image/png",
        "JPEG": "image/jpeg",
        "WEBP": "image/webp",
    }.get(image_format or "")
    if media_type is None:
        raise ValueError("image media type is unsupported")
    if orientation in {5, 6, 7, 8}:
        size = (size[1], size[0])
    return EncodedImageHeader(media_type=media_type, width=size[0], height=size[1])


def _checked_exif(payload: object) -> int:
    try:
        return read_exif_orientation(payload)
    except ValueError as error:
        raise ImageOrientationError("image EXIF orientation metadata is invalid") from error


def read_image_orientation(data: bytes, opened: Image.Image) -> int:
    """Read one checked orientation in the exact encoded frame without loading pixels."""
    if getattr(opened, "n_frames", 1) != 1:
        raise ImageFrameError("image must be a single still frame")
    if opened.format == "PNG":
        png = read_png_structure(data)
        if png.animated:
            raise ImageFrameError("image must be a single still frame")
        if png.alternate_orientation:
            raise AlternateOrientationError("PNG alternate EXIF or XMP metadata is unsupported")
        return png.orientation
    if opened.format == "WEBP":
        animated, orientation = _read_webp_metadata(data)
        if animated:
            raise ImageFrameError("image must be a single still frame")
        return orientation
    if opened.format == "JPEG":
        blocks = (payload for marker, payload in getattr(opened, "applist", ()) if marker == "APP1")
        seen_exif = False
        for payload in blocks:
            if payload.startswith(b"Exif\x00\x00"):
                if seen_exif:
                    raise ImageOrientationError("JPEG EXIF metadata is duplicated")
                seen_exif = True
            elif b"tiff:Orientation" in payload:
                raise ImageOrientationError("JPEG XMP orientation is unsupported")
    elif opened.format != "MPO":
        # Other raster formats have no defined orientation in the encoded-image contract.
        if opened.info.get("exif") is not None:
            raise ImageOrientationError("image orientation format is unsupported")
        return 1
    return _checked_exif(opened.info.get("exif"))


def displayed_image(data: bytes, opened: Image.Image) -> Image.Image:
    """Decode the same displayed frame the header describes."""
    method = _EXIF_TRANSPOSE.get(read_image_orientation(data, opened))
    display = opened.copy() if method is None else opened.transpose(method)
    if method is not None:
        # A derivative is already in the displayed frame. Do not attach the old transform.
        display.info.pop("exif", None)
        display.info.pop("Raw profile type exif", None)
    return display


def read_exif_orientation(payload: object) -> int:
    """Read TIFF IFD0 orientation from bounded EXIF bytes without loading pixels."""

    if payload is None:
        return 1
    if not isinstance(payload, bytes) or not payload or len(payload) > MAX_EXIF_BYTES:
        raise ValueError("image EXIF metadata is invalid")
    view = memoryview(payload)
    if bytes(view[:6]) == b"Exif\x00\x00":
        view = view[6:]
    if len(view) < 8:
        raise ValueError("image EXIF metadata is invalid")
    byte_order = bytes(view[:2])
    if byte_order == b"II":
        order: Literal["little", "big"] = "little"
    elif byte_order == b"MM":
        order = "big"
    else:
        raise ValueError("image EXIF byte order is invalid")

    def unsigned(offset: int, width: int) -> int:
        end = offset + width
        if offset < 0 or end > len(view):
            raise ValueError("image EXIF offset is invalid")
        return int.from_bytes(view[offset:end], byteorder=order, signed=False)

    if unsigned(2, 2) != 42:
        raise ValueError("image EXIF TIFF marker is invalid")
    directory_offset = unsigned(4, 4)
    entry_count = unsigned(directory_offset, 2)
    directory_end = directory_offset + 2 + entry_count * 12
    # A TIFF directory includes the u32 link to the next IFD. Orientation applies to IFD0.
    if directory_offset < 8 or directory_end + 4 > len(view):
        raise ValueError("image EXIF directory is invalid")

    orientation: int | None = None
    for index in range(entry_count):
        entry = directory_offset + 2 + index * 12
        if unsigned(entry, 2) != 274:
            continue
        if orientation is not None or unsigned(entry + 2, 2) != 3 or unsigned(entry + 4, 4) != 1:
            raise ValueError("image EXIF orientation is invalid")
        orientation = unsigned(entry + 8, 2)
        if orientation not in range(1, 9):
            raise ValueError("image EXIF orientation is invalid")
    return orientation or 1

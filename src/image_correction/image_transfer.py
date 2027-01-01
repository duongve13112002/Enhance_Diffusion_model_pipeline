"""Provider-neutral transfer fit for images that go to a VLM (run 439, ``req-gen-02``).

An image admitted by a local pixel bound can still be refused at a provider boundary by a
byte bound that depends on its content: the 4096x2430 photograph of ``req-gen-02`` is a
1.6 MB JPEG but an 11.9 MB lossless PNG derivative, over the Claude per-image limit. The
fit brings every such image under the provider's validated ``image_transfer`` profile
block (``max_transfer_bytes``, ``max_edge_px``, ``min_edge_px``, ``max_aspect_error``) by
one uniform Lanczos downscale: never a crop, never an upscale, the relative aspect error
within ``max_aspect_error``. An image that fits is passed through unchanged. An image that
cannot be fitted at or above ``min_edge_px`` is refused with ``image_transfer_unfittable``;
it is never dropped and never sent. Every transfer carries a record of the original and the
transfer size and sha256 so a report can bind both.

The limits themselves (the provider's documented per-image bound) stay in the provider's
artifact (the Claude capability snapshot, the Gemini inline request limit); the profile
states the bound the deployment works to and the provider adapter refuses a profile that
exceeds the artifact. See ``docs/note/R3-vlm-image-transfer-limits.md``.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import struct
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from threading import Lock
from typing import Any, Final, Self

import numpy as np
from PIL import Image, ImageCms, UnidentifiedImageError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    model_validator,
)

from image_correction.image_headers import (
    ImageFrameError,
    ImageOrientationError,
    displayed_image,
    read_image_orientation,
    read_png_structure,
)

# Closed refusal codes (protocol-bound vocabulary of a refused transfer).
IMAGE_TRANSFER_UNFITTABLE: Final = "image_transfer_unfittable"
IMAGE_TRANSFER_UNDECODABLE: Final = "image_transfer_undecodable"
# More than one frame would have to be cut to the first one to be re-encoded.
IMAGE_TRANSFER_MULTIFRAME: Final = "image_transfer_multiframe"
# A pixel mode with no defined 8-bit mapping (``I``, ``F``): converting it would clip.
IMAGE_TRANSFER_UNSUPPORTED_MODE: Final = "image_transfer_unsupported_mode"
# A header that declares more pixels than the decoder admits (decompression bomb).
IMAGE_TRANSFER_OVERSIZED: Final = "image_transfer_oversized"
# Every image fits alone but the set cannot be brought under the total bound.
IMAGE_TRANSFER_TOTAL_UNFITTABLE: Final = "image_transfer_total_unfittable"
# The closed vocabulary of a refused transfer: an input property, never a model failure, so it
# never feeds a paid escalation (decision 456 6).
IMAGE_TRANSFER_CODES: Final = frozenset(
    {
        IMAGE_TRANSFER_UNFITTABLE,
        IMAGE_TRANSFER_UNDECODABLE,
        IMAGE_TRANSFER_MULTIFRAME,
        IMAGE_TRANSFER_UNSUPPORTED_MODE,
        IMAGE_TRANSFER_OVERSIZED,
        IMAGE_TRANSFER_TOTAL_UNFITTABLE,
    }
)
# Protocol-bound names of the value transform a re-encode applies besides the uniform scale.
TONE_NONE: Final = "none"
TONE_RESCALE_16_TO_8: Final = "rescale_16_to_8"
# ``turned_cmyk_to_srgb``. The version changes whenever the same original would give other pixels.
TONE_UPRIGHT_CMYK_TO_SRGB: Final = "upright_cmyk_to_srgb_v1"
# Safety-bound memory guard on ONE whole-file read from disk, independent of the host. The
# bytes are held whole, the decoder then builds its own copy and the fit holds an encoded
# candidate, so about three times this size is resident per image; 128 MiB caps that at roughly
# 0.4 GB for any input, however large a hostile or corrupt file claims to be. It is a read
# bound, not a transfer bound (the fit has its own) and not a profile choice: an original
# above it is refused before any decode, and a deployment that needs a different memory budget
# sets the transfer bound of the profile, which applies to the fitted bytes.
MAX_SOURCE_READ_BYTES: Final = 134_217_728
# Protocol-bound: the nominal range of a 16-bit sample and of its 8-bit target.
_SIXTEEN_BIT_MAX: Final = 65_535
_EIGHT_BIT_MAX: Final = 255
# Protocol-bound EXIF orientation tag and the orientations that swap the axes.
EXIF_ORIENTATION_TAG: Final = 274
_AXIS_SWAPPING_ORIENTATIONS: Final = frozenset({5, 6, 7, 8})
# Protocol-bound (ICC profile embedding in JPEG): each APP2 part starts with this name and a NUL,
# then one byte for its number (from 1) and one for the number of parts.
_ICC_NAME: Final = b"ICC_PROFILE"
_ICC_SIGNATURE: Final = _ICC_NAME + b"\x00"
_ICC_PART_HEADER_BYTES: Final = len(_ICC_SIGNATURE) + 2
# Lossless PNG container setting (protocol-bound): it changes only the compressed bytes,
# never a decoded pixel, and is fixed so the transfer digest is reproducible.
PNG_COMPRESS_LEVEL: Final = 6
# Protocol-bound (PNG and Pillow raw modes): per IHDR colour type of a 16-bit colour PNG, the raw
# modes that give its byte planes. Grey with alpha reads as four plain bytes per pixel.
_SIXTEEN_BIT_PLANES: Final[Mapping[int, tuple[str, ...]]] = {
    2: ("RGB;16B", "RGB;16L"),
    4: ("RGBA",),
    6: ("RGBA;16B", "RGBA;16L"),
}
_PNG_SUB_FILTER: Final = 1
_PNG_COLOUR_CHUNKS: Final = frozenset(
    {b"cHRM", b"cICP", b"gAMA", b"iCCP", b"sBIT", b"sRGB", b"tRNS"}
)


class ImageTransferError(ValueError):
    """A refused transfer; ``code`` is the closed reason, the message carries no pixels."""

    code: str = IMAGE_TRANSFER_UNFITTABLE

    def __init__(self, message: str, *, code: str = IMAGE_TRANSFER_UNFITTABLE) -> None:
        super().__init__(message)
        self.code = code


class ImageTransferSettings(BaseModel):
    """One provider's validated transfer bound; every key is required (decision 315)."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    # Largest encoded transfer image in bytes (before any base64 wrapping).
    max_transfer_bytes: StrictInt = Field(ge=1)
    # Largest long edge of a transfer image.
    max_edge_px: StrictInt = Field(ge=1)
    # Smallest long edge a fit may reach; a smaller fit is a refusal, not a degraded send.
    min_edge_px: StrictInt = Field(ge=1)
    # Relative error of the transfer width/height ratio against the original's.
    max_aspect_error: StrictFloat = Field(gt=0, lt=1, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("image_transfer must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.min_edge_px > self.max_edge_px:
            raise ValueError("image_transfer min_edge_px cannot exceed max_edge_px")
        return self


@dataclass(frozen=True, slots=True)
class ImageTransferRecord:
    """What was reviewed and what was sent for one image (digests, sizes, scale)."""

    original_sha256: str
    original_bytes: int
    original_width: int
    original_height: int
    transfer_sha256: str
    transfer_bytes: int
    transfer_width: int
    transfer_height: int
    # The named value transform of the re-encode besides the uniform scale (``TONE_*``).
    tone_transform: str = TONE_NONE

    @classmethod
    def of(
        cls,
        original: bytes,
        original_size: tuple[int, int],
        transfer: bytes,
        transfer_size: tuple[int, int],
        tone_transform: str = TONE_NONE,
    ) -> Self:
        """The record of one transfer; ``original_size`` is in the oriented (displayed) frame."""

        return cls(
            hashlib.sha256(original).hexdigest(),
            len(original),
            original_size[0],
            original_size[1],
            hashlib.sha256(transfer).hexdigest(),
            len(transfer),
            transfer_size[0],
            transfer_size[1],
            tone_transform,
        )

    @property
    def scaled(self) -> bool:
        return (self.transfer_width, self.transfer_height) != (
            self.original_width,
            self.original_height,
        )

    @property
    def scale(self) -> float:
        # An unread (0x0) record was passed on unchanged, so its scale is 1.
        longest = max(self.original_width, self.original_height)
        if longest == 0:
            return 1.0
        return max(self.transfer_width, self.transfer_height) / longest

    def as_dict(self) -> dict[str, Any]:
        return {
            "original_sha256": self.original_sha256,
            "original_bytes": self.original_bytes,
            "original_width": self.original_width,
            "original_height": self.original_height,
            "transfer_sha256": self.transfer_sha256,
            "transfer_bytes": self.transfer_bytes,
            "transfer_width": self.transfer_width,
            "transfer_height": self.transfer_height,
            "transfer_scaled": self.scaled,
            "tone_transform": self.tone_transform,
        }


@dataclass(frozen=True, slots=True)
class FittedImage:
    """The transfer bytes of a fitted decoded image and their size."""

    data: bytes
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class TransferredImage:
    """An encoded image ready for the wire, with its record."""

    data: bytes
    media_type: str
    width: int
    height: int
    record: ImageTransferRecord


def transfer_entries(
    stage: str, call_id: str, records: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Job-record entries of one call's transfers: the stage and call id, then the record."""

    return [{"stage": stage, "call_id": call_id, **record} for record in records]


def transfer_hashes_sha256(hashes: Iterable[tuple[str, str]]) -> str:
    """One digest of a call's ordered pictures: each original hash with the hash that was sent."""

    pairs = [[original, sent] for original, sent in hashes]
    return hashlib.sha256(json.dumps(pairs, separators=(",", ":")).encode("ascii")).hexdigest()


class ImageTransferLog:
    """Memory-only transfer entries of local VLM calls by owner id, for the job record."""

    def __init__(self) -> None:
        self._entries: dict[str, list[dict[str, Any]]] = {}
        self._lock = Lock()

    def add(self, owner_id: str, stage: str, records: Iterable[Mapping[str, Any]]) -> None:
        entries = transfer_entries(stage, owner_id, records)
        if entries:
            with self._lock:
                self._entries.setdefault(owner_id, []).extend(entries)

    def entries(self, owner_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._entries.get(owner_id, ())]

    def discard(self, owner_id: str) -> None:
        with self._lock:
            self._entries.pop(owner_id, None)


def encode_png(image: Image.Image, *, icc_profile: bytes | None = None) -> bytes:
    """The lossless PNG derivative encoding shared by every provider adapter."""

    options: dict[str, Any] = {"format": "PNG", "compress_level": PNG_COMPRESS_LEVEL}
    if icc_profile:
        options["icc_profile"] = icc_profile
    with io.BytesIO() as output:
        image.save(output, **options)
        return output.getvalue()


def upright_sixteen_bit_png(data: bytes) -> bytes:
    """The displayed frame of a 16-bit colour PNG, with both bytes of every sample kept.

    Pillow opens these files in an 8-bit mode and keeps only the high byte of a sample
    (``PngImagePlugin._MODES``, 12.3.0). Its raw decoder modes give each byte plane unchanged, so
    the planes are turned one by one and written as one 16-bit PNG. Colour chunks are copied as
    they are. A file that is not 16-bit colour is a ``ValueError``.
    """

    # Protocol-bound: the IHDR colour type is the byte after the bit depth.
    if read_png_structure(data).bit_depth != 16 or (colour_type := data[25]) not in (
        _SIXTEEN_BIT_PLANES
    ):
        raise ValueError("PNG is not a 16-bit colour image")
    planes = []
    for raw_mode in _SIXTEEN_BIT_PLANES[colour_type]:
        with Image.open(io.BytesIO(data)) as opened:
            opened.tile = [tile._replace(args=raw_mode) for tile in opened.tile]
            with displayed_image(data, opened) as upright:
                planes.append(np.asarray(upright).copy())
    height, width = planes[0].shape[:2]
    samples = planes[0] if len(planes) == 1 else np.stack(planes, axis=-1)
    rows = samples.reshape(height, -1)
    # The PNG "Sub" filter: each byte minus the same byte of the pixel to its left (modulo 256).
    pixel_bytes = rows.shape[1] // width
    filtered = np.full((height, 1 + rows.shape[1]), _PNG_SUB_FILTER, dtype=np.uint8)
    filtered[:, 1:] = rows
    filtered[:, 1 + pixel_bytes :] -= rows[:, :-pixel_bytes]
    header = struct.pack(">IIBBBBB", width, height, 16, colour_type, 0, 0, 0)
    return b"".join(
        (
            data[:8],
            _png_chunk(b"IHDR", header),
            *_png_colour_chunks(data),
            _png_chunk(b"IDAT", zlib.compress(filtered.tobytes(), PNG_COMPRESS_LEVEL)),
            _png_chunk(b"IEND", b""),
        )
    )


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _png_colour_chunks(data: bytes) -> Iterator[bytes]:
    """The chunks before the pixel data that say how a sample is read, byte for byte."""

    offset = 8
    while (kind := data[offset + 4 : offset + 8]) not in {b"IDAT", b"IEND", b""}:
        end = offset + 12 + int.from_bytes(data[offset : offset + 4], "big")
        if kind in _PNG_COLOUR_CHUNKS:
            yield data[offset:end]
        offset = end


def applied_orientation(exif: Mapping[int, Any]) -> int:
    """The EXIF orientation a decoder applies: 1 for an absent or invalid value."""

    value = exif.get(EXIF_ORIENTATION_TAG, 1)
    return value if type(value) is int and value in range(1, 9) else 1


def oriented_size(size: tuple[int, int], orientation: int) -> tuple[int, int]:
    """The displayed size of an encoded image: the frame both routes record the original in."""

    width, height = size
    return (height, width) if orientation in _AXIS_SWAPPING_ORIENTATIONS else (width, height)


def tone_transform_of(image: Image.Image) -> str:
    """The named value transform ``to_eight_bit`` applies to this image."""

    return TONE_RESCALE_16_TO_8 if image.mode.startswith("I;16") else TONE_NONE


def to_eight_bit(image: Image.Image) -> Image.Image:
    """The image with 8-bit samples, scaled by value range; unchanged when it is not high-bit.

    ``convert("RGB")`` clips a high-bit-depth sample to 255, which is not a uniform transform: a
    near-black 16-bit image would come out mid-grey and a bright one saturated. ``I;16*`` has a
    defined nominal range (0..65535), so it is rescaled linearly to 0..255 (rounded). ``I`` and
    ``F`` have no nominal range, so any scale would be a guess: they are refused.
    """

    mode = image.mode
    if mode.startswith("I;16"):
        samples = np.asarray(image).astype(np.uint32)
        scaled = (samples * _EIGHT_BIT_MAX + _SIXTEEN_BIT_MAX // 2) // _SIXTEEN_BIT_MAX
        return Image.fromarray(scaled.astype(np.uint8), "L")
    if mode in ("I", "F"):
        raise ImageTransferError(
            "image sample range is undefined for transfer", code=IMAGE_TRANSFER_UNSUPPORTED_MODE
        )
    return image


def is_turned_cmyk(opened: Image.Image, orientation: int) -> bool:
    """Whether the picture needs ``turned_cmyk_to_srgb``: only JPEG stores CMYK, and writing a
    turned JPEG again changes its samples, so no provider can be sent its upright CMYK form."""

    return orientation != 1 and opened.mode == "CMYK"


def _jpeg_icc_profile(opened: Image.Image) -> bytes | None:
    """The ICC profile joined from every APP2 part before the scan; ``None`` when there is none.

    Pillow joins only the parts before the frame header and does not notice a repeated number. A
    part may stand anywhere before the scan and in any order, but each number from 1 to the total
    must be there exactly once. Anything else is refused: a guessed profile gives wrong colours.
    The name alone marks a part, so one with a damaged header is refused and never read as absent.
    """

    payloads = [
        payload
        for marker, payload in getattr(opened, "applist", ())
        if marker == "APP2" and payload.startswith(_ICC_NAME)
    ]
    if not payloads:
        return None
    parts = {
        payload[_ICC_PART_HEADER_BYTES - 2]: payload[_ICC_PART_HEADER_BYTES:]
        for payload in payloads
        if payload.startswith(_ICC_SIGNATURE)
        and len(payload) >= _ICC_PART_HEADER_BYTES
        and payload[_ICC_PART_HEADER_BYTES - 1] == len(payloads)
    }
    if sorted(parts) != list(range(1, len(payloads) + 1)):
        raise ImageTransferError(
            "CMYK image has an unreadable ICC profile", code=IMAGE_TRANSFER_UNSUPPORTED_MODE
        )
    return b"".join(parts[number] for number in sorted(parts))


def turned_cmyk_to_srgb(opened: Image.Image, displayed: Image.Image) -> Image.Image:
    """The 8-bit sRGB pixels of a CMYK JPEG's ``displayed`` frame (``opened`` is the file).

    The embedded ICC profile decides the colours; without one it is Pillow's CMYK to RGB. A
    profile that cannot be read or applied is refused, because ignoring it gives wrong colours.
    The result names no profile: an untagged PNG is read as sRGB, and the sRGB profile that lcms
    writes carries its creation time, so the sent hash could not be reproduced.
    """

    icc = _jpeg_icc_profile(opened)
    if icc is None:
        return displayed.convert("RGB")
    try:
        with io.BytesIO(icc) as stream:
            converted = ImageCms.profileToProfile(
                displayed,
                ImageCms.ImageCmsProfile(stream),
                ImageCms.createProfile("sRGB"),
                outputMode="RGB",
            )
    except (OSError, TypeError, ValueError, ImageCms.PyCMSError):
        converted = None
    if converted is None:
        raise ImageTransferError(
            "CMYK image has an unusable ICC profile", code=IMAGE_TRANSFER_UNSUPPORTED_MODE
        )
    converted.info.pop("icc_profile", None)
    return converted


@dataclass(frozen=True, slots=True)
class SentPicture:
    """One picture of an outgoing request, measured from the bytes in that request."""

    sha256: str
    byte_count: int
    width: int
    height: int

    @classmethod
    def of(cls, data: bytes) -> Self:
        """Never raises: bytes that no decoder identifies have the size 0x0, as in their record."""

        try:
            with Image.open(io.BytesIO(data)) as opened:
                width, height = opened.size
        except (OSError, ValueError, Image.DecompressionBombError):
            width = height = 0
        return cls(hashlib.sha256(data).hexdigest(), len(data), width, height)


def transfer_is_proven(original: bytes, sent: SentPicture, record: Mapping[str, Any]) -> bool:
    """Whether ``record`` tells the truth about ``original`` and the picture that was ``sent``.

    Every expected value comes from those two, never from the record. The sent picture of a turned
    CMYK original must also be the named conversion of these very bytes, made again here.
    """

    original_sha256 = hashlib.sha256(original).hexdigest()
    try:
        with Image.open(io.BytesIO(original)) as opened:
            orientation = read_image_orientation(original, opened)
            size = oriented_size(opened.size, orientation)
            if is_turned_cmyk(opened, orientation):
                tone = TONE_UPRIGHT_CMYK_TO_SRGB
                if not _is_srgb_conversion(original, opened, sent):
                    return False
            else:
                tone = TONE_NONE if sent.sha256 == original_sha256 else tone_transform_of(opened)
    except (OSError, ValueError, Image.DecompressionBombError):
        return False
    expected = ImageTransferRecord(
        original_sha256,
        len(original),
        *size,
        sent.sha256,
        sent.byte_count,
        sent.width,
        sent.height,
        tone,
    ).as_dict()
    # The type counts too: ``True`` equals 1 but is no size.
    return all(
        type(record.get(name)) is type(value) and record.get(name) == value
        for name, value in expected.items()
    )


def _is_srgb_conversion(original: bytes, opened: Image.Image, sent: SentPicture) -> bool:
    size = (sent.width, sent.height)
    with (
        displayed_image(original, opened) as displayed,
        turned_cmyk_to_srgb(opened, displayed) as converted,
    ):
        # A fit only scales down.
        if not (0 < sent.width <= converted.width and 0 < sent.height <= converted.height):
            return False
        if size == converted.size:
            data = encode_png(converted)
        else:
            with converted.resize(size, Image.Resampling.LANCZOS) as scaled:
                data = encode_png(scaled)
    return hashlib.sha256(data).hexdigest() == sent.sha256


def fit_total[T](
    items: Sequence[T],
    *,
    size_of: Callable[[T], int],
    refit: Callable[[int, int], T],
    budget: int,
    fixed_bytes: int = 0,
) -> list[T]:
    """Bring a fitted set under a total byte bound by scaling every too-large image uniformly.

    Each image keeps its own uniform scale; none is dropped. Over the bound the room is shared by
    water-filling: images are taken smallest first, and an image that fits the current equal share
    keeps its size and returns its unused room to the others, so a large image is scaled no more
    than the bound needs. Every remaining image is then refitted to the same share, so the sum
    cannot exceed the bound. The order is by (size, index), so the result is deterministic.
    ``fixed_bytes`` is room taken by images that cannot be refitted. If no share is feasible the
    set is refused with ``image_transfer_total_unfittable``.
    """

    result = list(items)
    if sum(size_of(item) for item in result) + fixed_bytes <= budget:
        return result
    refused = ImageTransferError(
        "images exceed the total transfer bound and cannot be fitted",
        code=IMAGE_TRANSFER_TOTAL_UNFITTABLE,
    )
    room = budget - fixed_bytes
    pending = sorted(range(len(result)), key=lambda index: (size_of(result[index]), index))
    while pending and size_of(result[pending[0]]) <= room // len(pending):
        room -= size_of(result[pending.pop(0)])
    share = room // len(pending) if pending else 0
    if share < 1:
        raise refused
    for index in pending:
        try:
            result[index] = refit(index, share)
        except ImageTransferError:
            raise refused from None
    return result


def _scaled_size(
    width: int, height: int, edge: int, max_aspect_error: float
) -> tuple[int, int] | None:
    """The size with long edge ``edge`` whose rounded short side keeps the aspect, or None."""

    long_side, short_side = (width, height) if width >= height else (height, width)
    exact = short_side * edge / long_side
    best: tuple[float, int] | None = None
    for short in {max(1, math.floor(exact)), max(1, math.ceil(exact))}:
        error = abs((edge / short) / (long_side / short_side) - 1)
        if best is None or error < best[0]:
            best = (error, short)
    assert best is not None
    if best[0] > max_aspect_error:
        return None
    short = best[1]
    return (edge, short) if width >= height else (short, edge)


def fit_decoded(
    image: Image.Image,
    settings: ImageTransferSettings,
    *,
    encode: Callable[[Image.Image], bytes],
    edge_cap: int | None = None,
    size_at_edge: Callable[[int], tuple[int, int] | None] | None = None,
) -> FittedImage:
    """Encode ``image`` under the bound, scaling it uniformly when it does not fit as is.

    ``edge_cap`` is a provider ceiling below the profile's ``max_edge_px`` (for example the
    Claude many-image edge). The scale search starts from the byte ratio of the last
    encoding and moves the long edge strictly down, so it terminates at ``min_edge_px``.
    """

    width, height = image.size
    long_edge = max(width, height)
    cap = settings.max_edge_px if edge_cap is None else min(settings.max_edge_px, edge_cap)
    bound = settings.max_transfer_bytes
    edge = min(long_edge, cap)
    if long_edge <= cap and (size_at_edge is None or size_at_edge(edge) == image.size):
        data = encode(image)
        if len(data) <= bound:
            return FittedImage(data, width, height)
        edge = min(edge - 1, math.floor(edge * math.sqrt(bound / len(data))))
    while edge >= settings.min_edge_px:
        size = (
            _scaled_size(width, height, edge, settings.max_aspect_error)
            if size_at_edge is None
            else size_at_edge(edge)
        )
        if size is None:
            edge -= 1
            continue
        resized = image.resize(size, Image.Resampling.LANCZOS)
        try:
            data = encode(resized)
        finally:
            resized.close()
        if len(data) <= bound:
            return FittedImage(data, size[0], size[1])
        edge = min(edge - 1, math.floor(edge * math.sqrt(bound / len(data))))
    raise ImageTransferError("image exceeds the per-image transfer bound and cannot be fitted")


def _opaque_record(data: bytes) -> ImageTransferRecord:
    digest = hashlib.sha256(data).hexdigest()
    return ImageTransferRecord(digest, len(data), 0, 0, digest, len(data), 0, 0)


def fit_encoded_image(
    data: bytes,
    media_type: str,
    settings: ImageTransferSettings,
    *,
    edge_cap: int | None = None,
    size_at_edge: Callable[[int], tuple[int, int] | None] | None = None,
) -> TransferredImage:
    """Pass an upright encoded image through when it fits, else re-encode it as a PNG.

    A rotated image is always re-encoded upright, also when it fits: a model endpoint need not
    read the orientation tag, and every record and region is in the displayed frame.
    ``media_type`` is the caller's already-verified type of ``data``. Bytes that no decoder can
    identify but that are within the byte bound pass through unchanged (their size is recorded as
    0x0: the bytes were never decoded). An identified image is never passed on that way: a turn,
    a scale or an orientation that cannot be read is a refusal.
    """

    cap = settings.max_edge_px if edge_cap is None else min(settings.max_edge_px, edge_cap)
    identified = False
    try:
        with Image.open(io.BytesIO(data)) as opened:
            identified = True
            orientation = read_image_orientation(data, opened)
            original_size = oriented_size(opened.size, orientation)
            if (
                orientation == 1
                and len(data) <= settings.max_transfer_bytes
                and max(original_size) <= cap
                and (size_at_edge is None or size_at_edge(max(original_size)) == original_size)
            ):
                return TransferredImage(
                    data,
                    media_type,
                    original_size[0],
                    original_size[1],
                    ImageTransferRecord.of(data, original_size, data, original_size),
                )
            if getattr(opened, "n_frames", 1) != 1:
                raise ImageTransferError(
                    "image has several frames and would be cut to the first",
                    code=IMAGE_TRANSFER_MULTIFRAME,
                )
            icc = opened.info.get("icc_profile")
            icc_profile = icc if isinstance(icc, bytes) else None
            with displayed_image(data, opened) as oriented:
                if is_turned_cmyk(opened, orientation):
                    tone, icc_profile = TONE_UPRIGHT_CMYK_TO_SRGB, None
                    converted = turned_cmyk_to_srgb(opened, oriented)
                else:
                    tone = tone_transform_of(oriented)
                    narrowed = to_eight_bit(oriented)
                    try:
                        has_alpha = "A" in narrowed.getbands() or "transparency" in oriented.info
                        converted = narrowed.convert("RGBA" if has_alpha else "RGB")
                    finally:
                        if narrowed is not oriented:
                            narrowed.close()
    except ImageTransferError:
        raise
    except ImageFrameError:
        raise ImageTransferError(
            "image must be a single still frame", code=IMAGE_TRANSFER_MULTIFRAME
        ) from None
    except ImageOrientationError:
        raise ImageTransferError(
            "image orientation is ambiguous", code=IMAGE_TRANSFER_UNDECODABLE
        ) from None
    except Image.DecompressionBombError:
        # A header that declares this many pixels is never passed on unread (a 0x0 record).
        raise ImageTransferError(
            "image declares more pixels than can be decoded", code=IMAGE_TRANSFER_OVERSIZED
        ) from None
    except (OSError, ValueError, UnidentifiedImageError):
        if not identified and len(data) <= settings.max_transfer_bytes:
            return TransferredImage(data, media_type, 0, 0, _opaque_record(data))
        raise ImageTransferError(
            "image could not be decoded for transfer", code=IMAGE_TRANSFER_UNDECODABLE
        ) from None
    try:
        fitted = fit_decoded(
            converted,
            settings,
            encode=lambda candidate: encode_png(candidate, icc_profile=icc_profile),
            edge_cap=edge_cap,
            size_at_edge=size_at_edge,
        )
    finally:
        converted.close()
    return TransferredImage(
        fitted.data,
        "image/png",
        fitted.width,
        fitted.height,
        ImageTransferRecord.of(
            data, original_size, fitted.data, (fitted.width, fitted.height), tone
        ),
    )


def fit_encoded_set(
    sources: Sequence[tuple[bytes, str]],
    settings: ImageTransferSettings,
    *,
    budget: int,
    fixed_bytes: int = 0,
    edge_caps: Sequence[int | None] | None = None,
    base64_budget: bool = False,
) -> list[TransferredImage]:
    """Fit every ``(bytes, media type)`` alone, then the whole set under ``budget`` bytes.

    ``edge_caps`` holds one provider edge ceiling per image. ``fixed_bytes`` is as in ``fit_total``.
    ``base64_budget`` says that ``budget`` counts the base64 text of each image, not its bytes.
    """

    caps = [None] * len(sources) if edge_caps is None else edge_caps

    def fit(index: int, bounds: ImageTransferSettings) -> TransferredImage:
        data, media_type = sources[index]
        return fit_encoded_image(data, media_type, bounds, edge_cap=caps[index])

    def size_of(item: TransferredImage) -> int:
        # Protocol-bound: base64 writes four characters per started group of three bytes.
        return 4 * ((len(item.data) + 2) // 3) if base64_budget else len(item.data)

    def refit(index: int, share: int) -> TransferredImage:
        room = share // 4 * 3 if base64_budget else share
        return fit(index, settings.model_copy(update={"max_transfer_bytes": room}))

    return fit_total(
        [fit(index, settings) for index in range(len(sources))],
        size_of=size_of,
        refit=refit,
        budget=budget,
        fixed_bytes=fixed_bytes,
    )

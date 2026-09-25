"""Transparent deterministic composite of a raw editor candidate over its source.

This is the narrow, user-selected exception to the no-reinsertion rule (CLAUDE.md
section 10). The final image takes candidate pixels only inside the reviewed binary
support mask and source pixels everywhere else. The raw candidate bytes are never
modified; the final is a separate lossless PNG whose provenance binds the source,
mask, raw and final hashes and states that the editor itself did not preserve the
outside pixels. Every comparison uses decoded, EXIF-corrected RGBA8 pixels.
"""

from __future__ import annotations

import hashlib
import io
import re
import struct
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal, Self

import PIL
from PIL import Image, ImageChops, ImageFilter, PngImagePlugin
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from image_correction.contracts import Sha256Digest
from image_correction.editor_contracts import MAX_MASK_IMAGE_BYTES

COMPOSITE_PROVENANCE_SCHEMA: Literal["deterministic_composite_v1"] = "deterministic_composite_v1"
# Bounded validation limit for the inner seam band: one 3x3 erosion pass per pixel.
MAX_INNER_FEATHER_PX = 64
# Bounded validation limit of zlib/PNG compression levels (protocol-bound).
MAX_PNG_COMPRESS_LEVEL = 9
# EXIF orientation tag (protocol-bound, EXIF 2.32 table 4).
_EXIF_ORIENTATION_TAG = 0x0112
# Only these decoded modes map to RGBA8 without an interpretation choice (safety-bound).
_CANONICAL_MODES = frozenset({"RGB", "RGBA"})
_DECODABLE_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
# Pillow ``point`` lookup tables: any nonzero value becomes 255 or 1.
_BINARY_TABLE = [0] + [255] * 255
_ONE_TABLE = [0] + [1] * 255
# PNG wire facts (protocol-bound, PNG 3rd edition): signature, IHDR bit-depth offset and
# the colour-interpretation chunks. Canonical RGBA8 needs 8-bit samples; Pillow would
# otherwise silently keep only the high byte of a 16-bit sample.
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_REQUIRED_BIT_DEPTH = 8
# Colour chunks carried from the source into the final and compared with the candidate.
_PNG_CARRIED_COLOR_CHUNKS = (b"gAMA", b"cHRM", b"sRGB")
# Colour chunks this composite cannot reproduce exactly are refused as ambiguous.
_PNG_REFUSED_COLOR_CHUNKS = frozenset({b"cICP", b"mDCV", b"cLLI", b"sBIT"})


class PreservationStrategyName(StrEnum):
    """Explicit per-route preservation strategy; there is no implicit fallback."""

    NATIVE_ONLY = "native_only"
    DETERMINISTIC_COMPOSITE = "deterministic_composite"


class CandidateColorMetadata(StrEnum):
    """What a composite route declares about the colour metadata of its raw candidates.

    ``untagged``: the editor writes candidates without iCCP, gAMA, cHRM or sRGB, so a
    source that carries any of them cannot match and is refused before the editor call.
    An untagged candidate is never assumed to share the source colour space.
    ``undeclared``: nothing is known in advance; only the post-call comparison applies.
    """

    UNTAGGED = "untagged"
    UNDECLARED = "undeclared"


@dataclass(frozen=True, slots=True)
class PreservationStrategy:
    """Validated route strategy plus the composite limits taken from its profile."""

    name: PreservationStrategyName
    inner_feather_px: int | None
    png_compress_level: int | None
    max_final_bytes: int | None
    max_image_pixels: int | None
    candidate_color_metadata: CandidateColorMetadata | None

    def __post_init__(self) -> None:
        if not isinstance(self.name, PreservationStrategyName):
            raise TypeError("preservation strategy name is invalid")
        values = (
            self.inner_feather_px,
            self.png_compress_level,
            self.max_final_bytes,
            self.max_image_pixels,
        )
        if self.name is PreservationStrategyName.NATIVE_ONLY:
            if any(value is not None for value in values) or (
                self.candidate_color_metadata is not None
            ):
                raise ValueError("native_only preservation takes no composite settings")
            return
        if any(type(value) is not int for value in values):
            raise ValueError("deterministic composite requires every integer setting")
        if not isinstance(self.candidate_color_metadata, CandidateColorMetadata):
            raise ValueError("deterministic composite requires a candidate colour declaration")
        assert self.inner_feather_px is not None
        assert self.png_compress_level is not None
        assert self.max_final_bytes is not None
        assert self.max_image_pixels is not None
        if not 0 <= self.inner_feather_px <= MAX_INNER_FEATHER_PX:
            raise ValueError("composite inner feather width is out of bounds")
        if not 0 <= self.png_compress_level <= MAX_PNG_COMPRESS_LEVEL:
            raise ValueError("composite PNG compression level is out of bounds")
        if self.max_final_bytes < 1 or self.max_image_pixels < 1:
            raise ValueError("composite byte and pixel bounds must be positive")

    @property
    def is_composite(self) -> bool:
        return self.name is PreservationStrategyName.DETERMINISTIC_COMPOSITE


NATIVE_ONLY_PRESERVATION = PreservationStrategy(
    name=PreservationStrategyName.NATIVE_ONLY,
    inner_feather_px=None,
    png_compress_level=None,
    max_final_bytes=None,
    max_image_pixels=None,
    candidate_color_metadata=None,
)


class CompositeCode(StrEnum):
    """Stable, data-free refusal and outcome codes of the composite boundary."""

    CANVAS_UNSUPPORTED = "composite_canvas_unsupported"
    SUPPORT_MASK_MISSING = "composite_support_mask_missing"
    SUPPORT_MASK_INVALID = "composite_support_mask_invalid"
    SUPPORT_MASK_MISMATCH = "composite_support_mask_mismatch"
    SUPPORT_MASK_FULL = "composite_support_mask_full"
    SUPPORT_MASK_EMPTY = "composite_support_mask_empty"
    SOURCE_UNDECODABLE = "composite_source_undecodable"
    SOURCE_PIXEL_BOUND_EXCEEDED = "composite_source_pixel_bound_exceeded"
    SOURCE_PIXEL_FORMAT_UNSUPPORTED = "composite_source_pixel_format_unsupported"
    SOURCE_ALPHA_AMBIGUOUS = "composite_source_alpha_ambiguous"
    SOURCE_EXIF_AMBIGUOUS = "composite_source_exif_ambiguous"
    SOURCE_MULTIFRAME = "composite_source_multiframe"
    SOURCE_COLOR_AMBIGUOUS = "composite_source_color_ambiguous"
    CANDIDATE_UNDECODABLE = "composite_candidate_undecodable"
    CANDIDATE_PIXEL_BOUND_EXCEEDED = "composite_candidate_pixel_bound_exceeded"
    CANDIDATE_PIXEL_FORMAT_UNSUPPORTED = "composite_candidate_pixel_format_unsupported"
    CANDIDATE_ALPHA_AMBIGUOUS = "composite_candidate_alpha_ambiguous"
    CANDIDATE_EXIF_AMBIGUOUS = "composite_candidate_exif_ambiguous"
    CANDIDATE_MULTIFRAME = "composite_candidate_multiframe"
    CANDIDATE_COLOR_AMBIGUOUS = "composite_candidate_color_ambiguous"
    CANDIDATE_COLOR_MISMATCH = "composite_candidate_color_mismatch"
    ROUTE_OUTPUT_COLOR_MISMATCH = "composite_route_output_color_mismatch"
    CANDIDATE_CANVAS_MISMATCH = "composite_candidate_canvas_mismatch"
    FINAL_UNDECODABLE = "composite_final_undecodable"
    FINAL_TOO_LARGE = "composite_final_too_large"
    HASH_MISSING = "composite_hash_missing"
    HASH_MISMATCH = "composite_hash_mismatch"
    VERIFICATION_FAILED = "composite_verification_failed"


# Proven pre-call rejections: no editor call happened, so the ordered candidate policy
# may advance to the next configured route exactly as for a capability rejection.
COMPOSITE_PRECALL_REFUSALS = frozenset(
    {
        CompositeCode.CANVAS_UNSUPPORTED.value,
        CompositeCode.SUPPORT_MASK_FULL.value,
        CompositeCode.SOURCE_PIXEL_BOUND_EXCEEDED.value,
        CompositeCode.SOURCE_PIXEL_FORMAT_UNSUPPORTED.value,
        CompositeCode.SOURCE_ALPHA_AMBIGUOUS.value,
        CompositeCode.SOURCE_EXIF_AMBIGUOUS.value,
        CompositeCode.SOURCE_MULTIFRAME.value,
        CompositeCode.SOURCE_COLOR_AMBIGUOUS.value,
        CompositeCode.ROUTE_OUTPUT_COLOR_MISMATCH.value,
    }
)


class CompositeRefusalError(ValueError):
    """The composite cannot be produced without an interpretation choice."""

    def __init__(self, code: CompositeCode) -> None:
        super().__init__(code.value)
        self.code = code


class CompositeInterruptedError(RuntimeError):
    """Cancellation or the deadline stopped the composite before it finished."""


StopPredicate = Callable[[], bool]


def _check_stop(should_stop: StopPredicate | None) -> None:
    if should_stop is not None and should_stop() is not False:
        # Anything but an explicit ``False`` (including an error value) stops the work.
        raise CompositeInterruptedError("composite interrupted")


_ROLE_CODES: dict[str, dict[str, CompositeCode]] = {
    "source": {
        "undecodable": CompositeCode.SOURCE_UNDECODABLE,
        "pixel_bound": CompositeCode.SOURCE_PIXEL_BOUND_EXCEEDED,
        "format": CompositeCode.SOURCE_PIXEL_FORMAT_UNSUPPORTED,
        "alpha": CompositeCode.SOURCE_ALPHA_AMBIGUOUS,
        "exif": CompositeCode.SOURCE_EXIF_AMBIGUOUS,
        "frames": CompositeCode.SOURCE_MULTIFRAME,
        "color": CompositeCode.SOURCE_COLOR_AMBIGUOUS,
    },
    "candidate": {
        "undecodable": CompositeCode.CANDIDATE_UNDECODABLE,
        "pixel_bound": CompositeCode.CANDIDATE_PIXEL_BOUND_EXCEEDED,
        "format": CompositeCode.CANDIDATE_PIXEL_FORMAT_UNSUPPORTED,
        "alpha": CompositeCode.CANDIDATE_ALPHA_AMBIGUOUS,
        "exif": CompositeCode.CANDIDATE_EXIF_AMBIGUOUS,
        "frames": CompositeCode.CANDIDATE_MULTIFRAME,
        "color": CompositeCode.CANDIDATE_COLOR_AMBIGUOUS,
    },
    # A final that fails canonical decoding is a composite defect, never a user input.
    "final": {
        "undecodable": CompositeCode.FINAL_UNDECODABLE,
        "pixel_bound": CompositeCode.FINAL_UNDECODABLE,
        "format": CompositeCode.FINAL_UNDECODABLE,
        "alpha": CompositeCode.FINAL_UNDECODABLE,
        "exif": CompositeCode.FINAL_UNDECODABLE,
        "frames": CompositeCode.FINAL_UNDECODABLE,
        "color": CompositeCode.FINAL_UNDECODABLE,
    },
}


ColorChunkName = Literal["iCCP", "gAMA", "cHRM", "sRGB"]


@dataclass(frozen=True, slots=True)
class ColorSignature:
    """The metadata that decides how stored RGB samples are interpreted.

    ``icc_profile`` is the decompressed embedded profile (PNG iCCP, JPEG APP2 or WebP
    ICCP); ``png_chunks`` are the raw gAMA, cHRM and sRGB chunk bodies in that order.
    Two images whose signatures differ must not be mixed pixel by pixel.
    """

    icc_profile: bytes | None
    png_chunks: tuple[tuple[bytes, bytes], ...]

    @property
    def chunk_names(self) -> tuple[ColorChunkName, ...]:
        names: list[ColorChunkName] = ["iCCP"] if self.icc_profile is not None else []
        lookup: dict[bytes, ColorChunkName] = {b"gAMA": "gAMA", b"cHRM": "cHRM", b"sRGB": "sRGB"}
        names.extend(lookup[kind] for kind, _ in self.png_chunks)
        return tuple(names)

    @property
    def sha256(self) -> str:
        digest = hashlib.sha256()
        items = list(self.png_chunks)
        if self.icc_profile is not None:
            items.insert(0, (b"iCCP", self.icc_profile))
        for kind, body in items:
            digest.update(kind + struct.pack(">I", len(body)) + body)
        return digest.hexdigest()


class _ColorAmbiguityError(ValueError):
    """Colour metadata this composite cannot reproduce or compare exactly."""


class _BitDepthError(ValueError):
    """PNG samples are not 8-bit."""


def _png_color_facts(data: bytes) -> tuple[tuple[tuple[bytes, bytes], ...], bool]:
    """Walk the PNG chunks before IDAT; return carried colour chunks and iCCP presence."""

    if not data.startswith(_PNG_SIGNATURE):
        raise ValueError("PNG signature is missing")
    offset = len(_PNG_SIGNATURE)
    seen: dict[bytes, bytes] = {}
    header_seen = False
    while True:
        if offset + 8 > len(data):
            raise ValueError("PNG chunk header is truncated")
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        kind = data[offset + 4 : offset + 8]
        body_end = offset + 8 + length
        if body_end + 4 > len(data):
            raise ValueError("PNG chunk body is truncated")
        if not header_seen:
            if kind != b"IHDR" or length != 13:
                raise ValueError("PNG must start with IHDR")
            header_seen = True
            # IHDR body: width (4), height (4), then the bit depth byte.
            if data[offset + 16] != _PNG_REQUIRED_BIT_DEPTH:
                raise _BitDepthError("PNG bit depth is not 8")
        elif kind in (b"IDAT", b"IEND"):
            break
        elif kind in _PNG_REFUSED_COLOR_CHUNKS:
            raise _ColorAmbiguityError("PNG carries colour metadata that cannot be reproduced")
        elif kind in _PNG_CARRIED_COLOR_CHUNKS or kind == b"iCCP":
            if kind in seen:
                raise _ColorAmbiguityError("PNG repeats a colour chunk")
            seen[kind] = data[offset + 8 : body_end]
        offset = body_end + 4
    if b"iCCP" in seen and b"sRGB" in seen:
        # PNG forbids both; Pillow would also drop sRGB when writing an ICC profile.
        raise _ColorAmbiguityError("PNG carries both iCCP and sRGB")
    carried = tuple((kind, seen[kind]) for kind in _PNG_CARRIED_COLOR_CHUNKS if kind in seen)
    return carried, b"iCCP" in seen


@dataclass(frozen=True, slots=True)
class CanonicalImage:
    """Decoded RGBA8 pixels plus the unambiguous decoded mode and colour metadata."""

    rgba: Image.Image
    decoded_mode: Literal["RGB", "RGBA"]
    color: ColorSignature

    @property
    def size(self) -> tuple[int, int]:
        return self.rgba.size


def canonical_rgba8(
    data: bytes,
    *,
    max_image_pixels: int,
    role: Literal["source", "candidate", "final"],
) -> CanonicalImage:
    """Decode bytes to EXIF-corrected RGBA8 or refuse any ambiguous interpretation.

    Only single-frame 8-bit RGB or RGBA images with an absent or identity EXIF
    orientation, no palette transparency, fully opaque alpha and reproducible colour
    metadata are accepted. Under those rules the EXIF correction is the identity, so the
    canonical canvas equals the stored canvas.
    """

    codes = _ROLE_CODES[role]
    if type(data) is not bytes or not data:
        raise CompositeRefusalError(codes["undecodable"])
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                if opened.format not in _DECODABLE_FORMATS:
                    raise CompositeRefusalError(codes["format"])
                png_chunks: tuple[tuple[bytes, bytes], ...] = ()
                has_iccp = False
                if opened.format == "PNG":
                    try:
                        png_chunks, has_iccp = _png_color_facts(data)
                    except _BitDepthError as error:
                        raise CompositeRefusalError(codes["format"]) from error
                    except _ColorAmbiguityError as error:
                        raise CompositeRefusalError(codes["color"]) from error
                icc_profile = opened.info.get("icc_profile")
                if icc_profile is not None and (type(icc_profile) is not bytes or not icc_profile):
                    raise CompositeRefusalError(codes["color"])
                if has_iccp and icc_profile is None:
                    # An iCCP chunk Pillow could not read is an unknown interpretation.
                    raise CompositeRefusalError(codes["color"])
                color = ColorSignature(icc_profile=icc_profile, png_chunks=png_chunks)
                if opened.width * opened.height > max_image_pixels:
                    raise CompositeRefusalError(codes["pixel_bound"])
                if getattr(opened, "n_frames", 1) != 1:
                    raise CompositeRefusalError(codes["frames"])
                orientation = opened.getexif().get(_EXIF_ORIENTATION_TAG)
                if orientation not in (None, 1):
                    raise CompositeRefusalError(codes["exif"])
                if opened.mode not in _CANONICAL_MODES:
                    raise CompositeRefusalError(codes["format"])
                if "transparency" in opened.info:
                    raise CompositeRefusalError(codes["alpha"])
                opened.load()
                decoded_mode: Literal["RGB", "RGBA"] = "RGBA" if opened.mode == "RGBA" else "RGB"
                rgba = opened.convert("RGBA")
    except CompositeRefusalError:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        ValueError,
        SyntaxError,
    ) as error:
        raise CompositeRefusalError(codes["undecodable"]) from error
    if rgba.getchannel("A").getextrema() != (255, 255):
        raise CompositeRefusalError(codes["alpha"])
    return CanonicalImage(rgba=rgba, decoded_mode=decoded_mode, color=color)


@dataclass(frozen=True, slots=True)
class SupportMask:
    """A strictly binary, source-canvas support mask bound by its PNG digest."""

    image: Image.Image
    sha256: str
    support_pixels: int
    outside_pixels: int


def decode_support_mask(png: bytes, *, width: int, height: int) -> SupportMask:
    """Decode a lossless 0/255 grayscale PNG mask; an empty mask is valid here."""

    if type(png) is not bytes or not png or len(png) > MAX_MASK_IMAGE_BYTES:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_INVALID)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(png)) as opened:
                if (
                    opened.format != "PNG"
                    or opened.mode != "L"
                    or getattr(opened, "n_frames", 1) != 1
                    or opened.size != (width, height)
                ):
                    raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_INVALID)
                opened.load()
                mask = opened.copy()
    except CompositeRefusalError:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        ValueError,
        SyntaxError,
    ) as error:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_INVALID) from error
    histogram = mask.histogram()
    if sum(histogram[1:255]) != 0:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_INVALID)
    return SupportMask(
        image=mask,
        sha256=hashlib.sha256(png).hexdigest(),
        support_pixels=histogram[255],
        outside_pixels=histogram[0],
    )


def band_weights(
    mask: Image.Image,
    inner_feather_px: int,
    *,
    should_stop: StopPredicate | None = None,
) -> Image.Image:
    """Return candidate weights: 0 outside, 255 in the core, a ramp in the inner band.

    A mask pixel whose 8-connected (chessboard) distance to the nearest outside pixel
    is ``d`` receives ``round(255 * min(d, f + 1) / (f + 1))`` for ``f`` band pixels.
    The image border is not a seam: the erosion replicates edge pixels. Integer lookup
    tables keep the result identical on every platform with the same Pillow build.

    Cost: one 3x3 erosion pass per band pixel, measured at about 17 ns per image pixel
    per pass on the development host (R2 WP11, N035). ``should_stop`` is checked
    before every pass so cancellation and the candidate deadline bound the loop.
    """

    if type(inner_feather_px) is not int or not 0 <= inner_feather_px <= MAX_INNER_FEATHER_PX:
        raise ValueError("inner feather width is out of bounds")
    binary = mask.point(_BINARY_TABLE)
    if inner_feather_px == 0:
        return binary
    # ``depth`` counts the erosions a pixel survives: 0 next to the outside, f in the core.
    depth = Image.new("L", binary.size, 0)
    current = binary
    for _ in range(inner_feather_px):
        _check_stop(should_stop)
        current = current.filter(ImageFilter.MinFilter(3))
        depth = ImageChops.add(depth, current.point(_ONE_TABLE))
    denominator = inner_feather_px + 1
    table = [
        min(255, ((value + 1) * 510 + denominator) // (2 * denominator)) for value in range(256)
    ]
    # ``multiply`` with a 0/255 mask is exact: 255 keeps the weight and 0 clears it.
    return ImageChops.multiply(depth.point(table), binary)


def _any_channel_nonzero(image: Image.Image) -> Image.Image:
    bands = image.split()
    combined = bands[0]
    for band in bands[1:]:
        combined = ImageChops.lighter(combined, band)
    return combined


def _count_nonzero(image: Image.Image, where: Image.Image | None = None) -> int:
    selected = image if where is None else ImageChops.darker(image, where)
    histogram = selected.histogram()
    return sum(histogram) - histogram[0]


class CompositeMeasurements(BaseModel):
    """Exact decoded-pixel counts measured from the encoded final bytes."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    support_pixels: StrictInt = Field(ge=0)
    outside_pixels: StrictInt = Field(ge=0)
    feather_band_pixels: StrictInt = Field(ge=0)
    inside_changed_pixels: StrictInt = Field(ge=0)
    raw_outside_changed_pixels: StrictInt = Field(ge=0)
    outside_mismatch_pixels: StrictInt = Field(ge=0)
    core_mismatch_pixels: StrictInt = Field(ge=0)
    band_out_of_range_pixels: StrictInt = Field(ge=0)


def measure_composite(
    *,
    source: CanonicalImage,
    candidate: CanonicalImage,
    final: CanonicalImage,
    mask: SupportMask,
    inner_feather_px: int,
    weights: Image.Image | None = None,
    should_stop: StopPredicate | None = None,
) -> CompositeMeasurements:
    """Compare decoded final pixels with the source outside and the candidate inside.

    ``weights`` may pass the band already computed for this mask and feather width, so
    the erosion loop runs once per composite; re-verification recomputes it.
    """

    if not source.size == candidate.size == final.size == mask.image.size:
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    binary = mask.image.point(_BINARY_TABLE)
    outside = ImageChops.invert(binary)
    if weights is None:
        weights = band_weights(mask.image, inner_feather_px, should_stop=should_stop)
    elif weights.size != mask.image.size or weights.mode != "L":
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    core = weights.point([0] * 255 + [255])
    band = weights.point([0] + [255] * 254 + [0])
    final_vs_source = _any_channel_nonzero(ImageChops.difference(final.rgba, source.rgba))
    final_vs_candidate = _any_channel_nonzero(ImageChops.difference(final.rgba, candidate.rgba))
    raw_vs_source = _any_channel_nonzero(ImageChops.difference(candidate.rgba, source.rgba))
    lower = ImageChops.darker(source.rgba, candidate.rgba)
    upper = ImageChops.lighter(source.rgba, candidate.rgba)
    out_of_range = ImageChops.lighter(
        _any_channel_nonzero(ImageChops.subtract(lower, final.rgba)),
        _any_channel_nonzero(ImageChops.subtract(final.rgba, upper)),
    )
    return CompositeMeasurements(
        support_pixels=mask.support_pixels,
        outside_pixels=mask.outside_pixels,
        feather_band_pixels=_count_nonzero(band),
        inside_changed_pixels=_count_nonzero(final_vs_source, binary),
        raw_outside_changed_pixels=_count_nonzero(raw_vs_source, outside),
        outside_mismatch_pixels=_count_nonzero(final_vs_source, outside),
        core_mismatch_pixels=_count_nonzero(final_vs_candidate, core),
        band_out_of_range_pixels=_count_nonzero(out_of_range),
    )


class CompositeProvenance(BaseModel):
    """Hash-bound record of one transparent composite; never a backend capability."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal["deterministic_composite_v1"] = COMPOSITE_PROVENANCE_SCHEMA
    strategy: Literal["deterministic_composite"] = "deterministic_composite"
    outcome: Literal["composited", "no_op"]
    source_sha256: Sha256Digest
    support_mask_sha256: Sha256Digest
    raw_candidate_sha256: Sha256Digest
    final_sha256: Sha256Digest
    final_media_type: Literal["image/png"] = "image/png"
    final_byte_count: StrictInt = Field(ge=1)
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    comparison_format: Literal["rgba8_exif_corrected"] = "rgba8_exif_corrected"
    decoder: str = Field(min_length=1, max_length=64)
    source_decoded_mode: Literal["RGB", "RGBA"]
    candidate_decoded_mode: Literal["RGB", "RGBA"]
    final_decoded_mode: Literal["RGB", "RGBA"]
    # Source colour metadata carried into the final; the candidate's is identical.
    color_chunks: tuple[ColorChunkName, ...] = Field(max_length=4)
    color_signature_sha256: Sha256Digest
    inner_feather_px: StrictInt = Field(ge=0, le=MAX_INNER_FEATHER_PX)
    png_compress_level: StrictInt = Field(ge=0, le=MAX_PNG_COMPRESS_LEVEL)
    support_pixels: StrictInt = Field(ge=0)
    outside_pixels: StrictInt = Field(ge=1)
    feather_band_pixels: StrictInt = Field(ge=0)
    inside_changed_pixels: StrictInt = Field(ge=0)
    raw_outside_changed_pixels: StrictInt = Field(ge=0)
    outside_mismatch_pixels: Literal[0] = 0
    core_mismatch_pixels: Literal[0] = 0
    band_out_of_range_pixels: Literal[0] = 0
    editor_outside_preservation_claimed: Literal[False] = False

    @model_validator(mode="after")
    def counts_are_consistent(self) -> Self:
        if self.support_pixels + self.outside_pixels != self.width * self.height:
            raise ValueError("composite mask counts do not cover the canvas")
        if self.feather_band_pixels > self.support_pixels:
            raise ValueError("composite band exceeds the support mask")
        if self.inside_changed_pixels > self.support_pixels:
            raise ValueError("composite inside changes exceed the support mask")
        if self.raw_outside_changed_pixels > self.outside_pixels:
            raise ValueError("raw outside changes exceed the outside area")
        if (self.outcome == "no_op") != (self.support_pixels == 0):
            raise ValueError("only an empty support mask is a composite no-op")
        if self.final_decoded_mode != self.source_decoded_mode:
            raise ValueError("composite final must keep the source pixel mode")
        if len(set(self.color_chunks)) != len(self.color_chunks):
            raise ValueError("composite colour chunks must be unique")
        return self


@dataclass(frozen=True, slots=True)
class CompositeOutcome:
    """Final PNG bytes and their provenance; the raw candidate is not part of it."""

    final_png: bytes
    provenance: CompositeProvenance


@dataclass(frozen=True, slots=True)
class CompositeInputs:
    """Exact bytes and the hashes they must match; a missing hash is a refusal."""

    source_bytes: bytes
    raw_candidate_bytes: bytes
    support_mask_png: bytes | None
    expected_source_sha256: str | None
    expected_raw_candidate_sha256: str | None
    expected_support_mask_sha256: str | None


def composite_source_facts(
    source_bytes: bytes,
    support_mask_png: bytes | None,
    *,
    max_image_pixels: int,
) -> tuple[CanonicalImage, SupportMask]:
    """Pre-call validation of the source canvas and support mask."""

    if support_mask_png is None:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_MISSING)
    source = canonical_rgba8(source_bytes, max_image_pixels=max_image_pixels, role="source")
    width, height = source.size
    mask = decode_support_mask(support_mask_png, width=width, height=height)
    if mask.outside_pixels == 0:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_FULL)
    return source, mask


def route_output_color_refusal(
    strategy: PreservationStrategy,
    source_color: ColorSignature,
) -> CompositeCode | None:
    """Pre-call refusal when the route's declared output cannot match the source colour.

    Only a certain mismatch is refused: an ``untagged`` route against a source that
    carries colour metadata. The post-call comparison of the actual candidate stays in
    force for every route.
    """

    if strategy.candidate_color_metadata is CandidateColorMetadata.UNTAGGED and (
        source_color.icc_profile is not None or source_color.png_chunks
    ):
        return CompositeCode.ROUTE_OUTPUT_COLOR_MISMATCH
    return None


def _encode_final(output: Image.Image, color: ColorSignature, compress_level: int) -> bytes:
    """Write the lossless final PNG carrying exactly the source colour metadata."""

    options: dict[str, Any] = {
        "format": "PNG",
        "optimize": False,
        "compress_level": compress_level,
    }
    if color.png_chunks:
        info = PngImagePlugin.PngInfo()
        for kind, body in color.png_chunks:
            info.add(kind, body)
        options["pnginfo"] = info
    if color.icc_profile is not None:
        options["icc_profile"] = color.icc_profile
    with io.BytesIO() as buffer:
        output.save(buffer, **options)
        return buffer.getvalue()


def deterministic_composite(
    inputs: CompositeInputs,
    strategy: PreservationStrategy,
    *,
    should_stop: StopPredicate | None = None,
) -> CompositeOutcome:
    """Build and independently verify the final lossless PNG, or refuse precisely.

    ``should_stop`` (cancellation or deadline) is checked between the costly steps and
    inside the feather loop; it raises :class:`CompositeInterruptedError`.
    """

    if not isinstance(strategy, PreservationStrategy) or not strategy.is_composite:
        raise TypeError("deterministic composite requires its explicit strategy")
    assert strategy.inner_feather_px is not None
    assert strategy.png_compress_level is not None
    assert strategy.max_final_bytes is not None
    assert strategy.max_image_pixels is not None
    expected = (
        inputs.expected_source_sha256,
        inputs.expected_raw_candidate_sha256,
        inputs.expected_support_mask_sha256,
    )
    if any(value is None or _SHA256.fullmatch(value) is None for value in expected):
        raise CompositeRefusalError(CompositeCode.HASH_MISSING)
    if inputs.support_mask_png is None:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_MISSING)
    actual = (
        hashlib.sha256(inputs.source_bytes).hexdigest(),
        hashlib.sha256(inputs.raw_candidate_bytes).hexdigest(),
        hashlib.sha256(inputs.support_mask_png).hexdigest(),
    )
    if actual != expected:
        raise CompositeRefusalError(CompositeCode.HASH_MISMATCH)
    source, mask = composite_source_facts(
        inputs.source_bytes,
        inputs.support_mask_png,
        max_image_pixels=strategy.max_image_pixels,
    )
    candidate = canonical_rgba8(
        inputs.raw_candidate_bytes,
        max_image_pixels=strategy.max_image_pixels,
        role="candidate",
    )
    if candidate.size != source.size:
        raise CompositeRefusalError(CompositeCode.CANDIDATE_CANVAS_MISMATCH)
    if candidate.color != source.color:
        # Inside-mask samples would otherwise be read in another colour space.
        raise CompositeRefusalError(CompositeCode.CANDIDATE_COLOR_MISMATCH)
    _check_stop(should_stop)
    weights = band_weights(mask.image, strategy.inner_feather_px, should_stop=should_stop)
    _check_stop(should_stop)
    blended = Image.composite(candidate.rgba, source.rgba, weights)
    output = blended if source.decoded_mode == "RGBA" else blended.convert("RGB")
    final_png = _encode_final(output, source.color, strategy.png_compress_level)
    if len(final_png) > strategy.max_final_bytes:
        raise CompositeRefusalError(CompositeCode.FINAL_TOO_LARGE)
    final = canonical_rgba8(final_png, max_image_pixels=strategy.max_image_pixels, role="final")
    _check_stop(should_stop)
    measurements = measure_composite(
        source=source,
        candidate=candidate,
        final=final,
        mask=mask,
        inner_feather_px=strategy.inner_feather_px,
        weights=weights,
    )
    if (
        measurements.outside_mismatch_pixels
        or measurements.core_mismatch_pixels
        or measurements.band_out_of_range_pixels
        or final.decoded_mode != source.decoded_mode
        or final.color != source.color
    ):
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    width, height = source.size
    provenance = CompositeProvenance(
        outcome="composited" if mask.support_pixels else "no_op",
        source_sha256=actual[0],
        support_mask_sha256=actual[2],
        raw_candidate_sha256=actual[1],
        final_sha256=hashlib.sha256(final_png).hexdigest(),
        final_byte_count=len(final_png),
        width=width,
        height=height,
        decoder=f"Pillow {PIL.__version__}",
        source_decoded_mode=source.decoded_mode,
        candidate_decoded_mode=candidate.decoded_mode,
        final_decoded_mode=final.decoded_mode,
        color_chunks=source.color.chunk_names,
        color_signature_sha256=source.color.sha256,
        inner_feather_px=strategy.inner_feather_px,
        png_compress_level=strategy.png_compress_level,
        support_pixels=measurements.support_pixels,
        outside_pixels=measurements.outside_pixels,
        feather_band_pixels=measurements.feather_band_pixels,
        inside_changed_pixels=measurements.inside_changed_pixels,
        raw_outside_changed_pixels=measurements.raw_outside_changed_pixels,
    )
    return CompositeOutcome(final_png=final_png, provenance=provenance)


def verify_composite_outcome(
    inputs: CompositeInputs,
    outcome: CompositeOutcome,
    *,
    max_image_pixels: int,
    should_stop: StopPredicate | None = None,
) -> CompositeMeasurements:
    """Re-verify a stored final against its bound inputs from bytes alone."""

    provenance = outcome.provenance
    if inputs.support_mask_png is None:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_MISSING)
    if (
        hashlib.sha256(inputs.source_bytes).hexdigest() != provenance.source_sha256
        or hashlib.sha256(inputs.raw_candidate_bytes).hexdigest() != provenance.raw_candidate_sha256
        or hashlib.sha256(inputs.support_mask_png).hexdigest() != provenance.support_mask_sha256
        or hashlib.sha256(outcome.final_png).hexdigest() != provenance.final_sha256
        or len(outcome.final_png) != provenance.final_byte_count
    ):
        raise CompositeRefusalError(CompositeCode.HASH_MISMATCH)
    source = canonical_rgba8(inputs.source_bytes, max_image_pixels=max_image_pixels, role="source")
    candidate = canonical_rgba8(
        inputs.raw_candidate_bytes, max_image_pixels=max_image_pixels, role="candidate"
    )
    final = canonical_rgba8(outcome.final_png, max_image_pixels=max_image_pixels, role="final")
    if candidate.color != source.color:
        raise CompositeRefusalError(CompositeCode.CANDIDATE_COLOR_MISMATCH)
    width, height = source.size
    mask = decode_support_mask(inputs.support_mask_png, width=width, height=height)
    measurements = measure_composite(
        source=source,
        candidate=candidate,
        final=final,
        mask=mask,
        inner_feather_px=provenance.inner_feather_px,
        should_stop=should_stop,
    )
    if (
        measurements.outside_mismatch_pixels
        or measurements.core_mismatch_pixels
        or measurements.band_out_of_range_pixels
        or measurements.support_pixels != provenance.support_pixels
        or measurements.feather_band_pixels != provenance.feather_band_pixels
        or final.color != source.color
        or source.color.sha256 != provenance.color_signature_sha256
        or source.color.chunk_names != provenance.color_chunks
    ):
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    return measurements


__all__ = [
    "COMPOSITE_PRECALL_REFUSALS",
    "COMPOSITE_PROVENANCE_SCHEMA",
    "MAX_INNER_FEATHER_PX",
    "MAX_PNG_COMPRESS_LEVEL",
    "NATIVE_ONLY_PRESERVATION",
    "CandidateColorMetadata",
    "CanonicalImage",
    "ColorSignature",
    "CompositeCode",
    "CompositeInputs",
    "CompositeInterruptedError",
    "CompositeMeasurements",
    "CompositeOutcome",
    "CompositeProvenance",
    "CompositeRefusalError",
    "PreservationStrategy",
    "PreservationStrategyName",
    "SupportMask",
    "band_weights",
    "canonical_rgba8",
    "composite_source_facts",
    "decode_support_mask",
    "deterministic_composite",
    "measure_composite",
    "route_output_color_refusal",
    "verify_composite_outcome",
]

"""Front-side intake of one OCR image: bounds, one frame, orientation, alpha, size, PNG.

The reader sees a flattened RGB PNG no larger than ``max_long_side``; the caller's answer
is expressed in the *original* pixels (``coordinate_frame`` says which pixel grid that is).
Pixel counts are checked before any pixel is loaded, and every decoder failure is an
``image_invalid``; nothing about the bytes reaches an error message.
"""

from __future__ import annotations

import io
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from .config import OcrSettings
from .embedding_inputs import (
    EmbeddingImageLimits,
    EmbeddingInputError,
    EncodedEmbeddingImage,
    parse_image_data_uri,
)
from .ocr_contracts import CoordinateFrame, OcrError

if TYPE_CHECKING:
    from PIL.Image import Image as PilImage

# Protocol-bound: Pillow decoder names per accepted media type.
_PILLOW_FORMATS: Final = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
# Pillow codec effort only; the PNG is lossless so this never changes a pixel.
_PNG_COMPRESS_LEVEL: Final = 1


@dataclass(frozen=True, slots=True)
class OcrImageLimits:
    max_image_bytes: int
    max_image_pixels: int
    allowed_media_types: frozenset[str]
    max_long_side: int
    exif_orientation: str
    alpha_background: tuple[int, int, int]

    @classmethod
    def from_settings(cls, settings: OcrSettings) -> OcrImageLimits:
        return cls(
            max_image_bytes=settings.max_image_bytes,
            max_image_pixels=settings.max_image_pixels,
            allowed_media_types=frozenset(settings.allowed_image_media_types),
            max_long_side=settings.max_long_side,
            exif_orientation=settings.exif_orientation,
            alpha_background=settings.alpha_background,
        )


@dataclass(frozen=True, slots=True)
class PreparedImage:
    """One image ready for a worker; sizes are ``(width, height)``."""

    original: tuple[int, int]
    reader_input: tuple[int, int]
    frame: CoordinateFrame
    png: bytes
    sha256: str


def prepare_images(uris: Sequence[object], limits: OcrImageLimits) -> tuple[PreparedImage, ...]:
    """Prepare every image of one request in order; the first failure rejects all."""
    wire = EmbeddingImageLimits(
        max_images_per_input=max(len(uris), 1),
        max_image_bytes=limits.max_image_bytes,
        max_image_pixels=limits.max_image_pixels,
        allowed_media_types=limits.allowed_media_types,
    )
    try:
        encoded = [parse_image_data_uri(uri, wire) for uri in uris]
    except EmbeddingInputError as error:
        raise OcrError(
            "image_too_large" if error.code == "image_too_large" else "image_invalid"
        ) from None
    return tuple(prepare_image(item, limits) for item in encoded)


def prepare_image(encoded: EncodedEmbeddingImage, limits: OcrImageLimits) -> PreparedImage:
    from PIL import Image, ImageOps

    format_name = _PILLOW_FORMATS.get(encoded.media_type)
    if format_name is None or encoded.media_type not in limits.allowed_media_types:
        raise OcrError("image_invalid")
    frame: CoordinateFrame = (
        "oriented_pixels" if limits.exif_orientation == "apply" else "stored_pixels"
    )
    try:
        with warnings.catch_warnings():
            # A decompression-bomb warning is a refusal, never a logged continuation.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(encoded.data), formats=[format_name]) as image:
                width, height = image.size
                if width < 1 or height < 1 or width * height > limits.max_image_pixels:
                    raise OcrError("image_too_large")
                if getattr(image, "n_frames", 1) != 1:
                    raise OcrError("image_invalid")
                image.load()
                oriented = ImageOps.exif_transpose(image) if frame == "oriented_pixels" else image
                flat = _flatten(oriented, limits.alpha_background)
    except OcrError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise OcrError("image_too_large") from None
    except Exception:
        # The bytes are untrusted: any decoder failure (UnidentifiedImageError, OSError,
        # SyntaxError, a plugin's struct.error) is an invalid image, never a server error.
        raise OcrError("image_invalid") from None
    original = flat.size
    reader_input = _shrunk(original, limits.max_long_side)
    if reader_input != original:
        flat = flat.resize(reader_input, Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    flat.save(buffer, format="PNG", compress_level=_PNG_COMPRESS_LEVEL)
    return PreparedImage(
        original=original,
        reader_input=reader_input,
        frame=frame,
        png=buffer.getvalue(),
        sha256=encoded.sha256,
    )


def _flatten(image: PilImage, background: tuple[int, int, int]) -> PilImage:
    from PIL import Image

    has_alpha = image.mode in {"RGBA", "LA", "PA", "RGBa", "La"} or (
        image.mode == "P" and "transparency" in image.info
    )
    if not has_alpha:
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    canvas = Image.new("RGBA", rgba.size, (*background, 255))
    return Image.alpha_composite(canvas, rgba).convert("RGB")


def _shrunk(size: tuple[int, int], max_long_side: int) -> tuple[int, int]:
    """Shrink-only fit: an image already inside the cap is never enlarged."""
    width, height = size
    longest = max(width, height)
    if longest <= max_long_side:
        return size
    scale = max_long_side / longest
    return max(1, round(width * scale)), max(1, round(height * scale))

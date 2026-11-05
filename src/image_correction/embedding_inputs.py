"""Fail-closed parsing of the multimodal ``messages`` embedding wire.

The grammar follows vLLM's chat-embedding request (N060 section 6.4) and is an
allowlist: one ``user`` message per conversation, whose content is a string or a list of
``text`` and ``image_url`` parts. Every other shape is rejected with a documented code:

- ``modality_not_supported``: a ``video_url``, ``input_audio``, ``audio_url`` or any
  other part type (decision 160c: video and audio are unsupported);
- ``mixed_input_unsupported``: text and image in one conversation or in one batch
  (PM decision 3);
- ``image_invalid``: a non-``data:`` URL, a media type outside the configured set,
  malformed base64, a signature that does not match the declared media type, or bytes
  Pillow cannot decode as exactly one still image;
- ``image_too_large``: encoded bytes or decoded pixels above the configured bounds;
- ``invalid_request``: any other structural error.

Images are fetched from nowhere: only ``data:`` URIs are accepted (no server-side request
forgery, no local file reads). Decoding happens under byte, pixel and media-type bounds
before any model work.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

INVALID_REQUEST: Final = "invalid_request"
MODALITY_NOT_SUPPORTED: Final = "modality_not_supported"
MIXED_INPUT_UNSUPPORTED: Final = "mixed_input_unsupported"
IMAGE_INVALID: Final = "image_invalid"
IMAGE_TOO_LARGE: Final = "image_too_large"

# Protocol-bound: the exact data-URI shape the wire accepts, and each media type's
# structural signature and Pillow decoder name.
_DATA_URI_PREFIX: Final = "data:"
_BASE64_MARKER: Final = ";base64"
_PILLOW_FORMATS: Final = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
_PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
_JPEG_SIGNATURE: Final = b"\xff\xd8\xff"
_TEXT_PART_KEYS: Final = frozenset({"type", "text"})
_IMAGE_PART_KEYS: Final = frozenset({"type", "image_url"})
_MESSAGE_KEYS: Final = frozenset({"role", "content"})


class EmbeddingInputError(ValueError):
    """A fixed, payload-free rejection of one embedding request input."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class EmbeddingImageLimits:
    """Validated image bounds from ``knowledge.embedding``."""

    max_images_per_input: int
    max_image_bytes: int
    max_image_pixels: int
    allowed_media_types: frozenset[str]


@dataclass(frozen=True, slots=True)
class EncodedEmbeddingImage:
    """One data-URI image after byte, media-type and signature checks."""

    media_type: str
    data: bytes
    sha256: str


@dataclass(frozen=True, slots=True, eq=False)
class EmbeddingImage:
    """One decoded still image converted to RGB, ready for the image processor."""

    media_type: str
    sha256: str
    width: int
    height: int
    pixels: Any


@dataclass(frozen=True, slots=True)
class ParsedEmbeddingMessages:
    """One request's conversations, all text or all image."""

    kind: Literal["text", "image"]
    texts: tuple[str, ...]
    images: tuple[EncodedEmbeddingImage, ...]


def base64_encoded_length(byte_count: int) -> int:
    """Length of the padded standard base64 encoding of ``byte_count`` bytes."""

    if byte_count < 0:
        raise ValueError("byte count cannot be negative")
    return 4 * ((byte_count + 2) // 3)


def parse_embedding_messages(
    raw: object,
    *,
    limits: EmbeddingImageLimits | None,
    max_inputs: int,
) -> ParsedEmbeddingMessages:
    """Parse one ``messages`` value or reject it with a documented code.

    ``raw`` is one conversation (a list of message objects) or a batch (a list of
    conversations). ``limits`` is ``None`` when the service does not serve images, and
    every image part is then ``modality_not_supported``.
    """

    if not isinstance(raw, list) or not raw:
        raise EmbeddingInputError(INVALID_REQUEST, "Embedding messages must be a list.")
    if all(isinstance(item, dict) for item in raw):
        conversations: list[object] = [raw]
    elif all(isinstance(item, list) for item in raw):
        conversations = list(raw)
    else:
        raise EmbeddingInputError(INVALID_REQUEST, "Embedding messages are malformed.")
    if len(conversations) > max_inputs:
        raise EmbeddingInputError(INVALID_REQUEST, "Embedding input count exceeds its bound.")
    texts: list[str] = []
    images: list[EncodedEmbeddingImage] = []
    for conversation in conversations:
        conversation_texts, conversation_images = _parse_conversation(conversation, limits)
        texts.extend(conversation_texts)
        images.extend(conversation_images)
        if texts and images:
            raise EmbeddingInputError(
                MIXED_INPUT_UNSUPPORTED, "Mixed text and image embedding input is unsupported."
            )
    if images:
        return ParsedEmbeddingMessages(kind="image", texts=(), images=tuple(images))
    return ParsedEmbeddingMessages(kind="text", texts=tuple(texts), images=())


def _parse_conversation(
    conversation: object,
    limits: EmbeddingImageLimits | None,
) -> tuple[list[str], list[EncodedEmbeddingImage]]:
    if not isinstance(conversation, list) or len(conversation) != 1:
        raise EmbeddingInputError(
            INVALID_REQUEST, "Each embedding conversation must hold exactly one message."
        )
    message = conversation[0]
    if not isinstance(message, dict) or set(message) != _MESSAGE_KEYS:
        raise EmbeddingInputError(INVALID_REQUEST, "Embedding message fields are invalid.")
    if message["role"] != "user":
        raise EmbeddingInputError(INVALID_REQUEST, "Embedding message role must be user.")
    content = message["content"]
    if isinstance(content, str):
        return [_validated_text(content)], []
    if not isinstance(content, list) or not content:
        raise EmbeddingInputError(INVALID_REQUEST, "Embedding message content is invalid.")
    texts: list[str] = []
    images: list[EncodedEmbeddingImage] = []
    for part in content:
        part_type = part.get("type") if isinstance(part, dict) else None
        if not isinstance(part, dict) or not isinstance(part_type, str):
            raise EmbeddingInputError(INVALID_REQUEST, "Embedding content part is invalid.")
        if part_type == "text":
            if set(part) != _TEXT_PART_KEYS:
                raise EmbeddingInputError(INVALID_REQUEST, "Embedding text part is invalid.")
            texts.append(_validated_text(part["text"]))
        elif part_type == "image_url":
            if limits is None:
                raise EmbeddingInputError(
                    MODALITY_NOT_SUPPORTED, "Image embedding input is unsupported."
                )
            if set(part) != _IMAGE_PART_KEYS:
                raise EmbeddingInputError(INVALID_REQUEST, "Embedding image part is invalid.")
            source = part["image_url"]
            if not isinstance(source, dict) or set(source) != {"url"}:
                raise EmbeddingInputError(INVALID_REQUEST, "Embedding image part is invalid.")
            images.append(parse_image_data_uri(source["url"], limits))
        else:
            # Allowlist: video, audio and every unknown part type are refused here.
            raise EmbeddingInputError(
                MODALITY_NOT_SUPPORTED, "Embedding content part type is unsupported."
            )
        if texts and images:
            raise EmbeddingInputError(
                MIXED_INPUT_UNSUPPORTED, "Mixed text and image embedding input is unsupported."
            )
    if len(texts) > 1:
        raise EmbeddingInputError(
            INVALID_REQUEST, "An embedding conversation holds at most one text part."
        )
    if limits is not None and len(images) > limits.max_images_per_input:
        raise EmbeddingInputError(
            INVALID_REQUEST, "An embedding conversation exceeds its image count bound."
        )
    return texts, images


def _validated_text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EmbeddingInputError(INVALID_REQUEST, "Embedding text must be a non-blank string.")
    return value


def parse_image_data_uri(url: object, limits: EmbeddingImageLimits) -> EncodedEmbeddingImage:
    """Decode one ``data:<media type>;base64,<payload>`` URI under the configured bounds."""

    if not isinstance(url, str) or not url.startswith(_DATA_URI_PREFIX):
        raise EmbeddingInputError(IMAGE_INVALID, "Embedding images must be base64 data URIs.")
    header, separator, payload = url[len(_DATA_URI_PREFIX) :].partition(",")
    if not separator or not header.endswith(_BASE64_MARKER):
        raise EmbeddingInputError(IMAGE_INVALID, "Embedding images must be base64 data URIs.")
    media_type = header[: -len(_BASE64_MARKER)]
    if media_type not in limits.allowed_media_types or media_type not in _PILLOW_FORMATS:
        raise EmbeddingInputError(IMAGE_INVALID, "Embedding image media type is unsupported.")
    if len(payload) > base64_encoded_length(limits.max_image_bytes):
        raise EmbeddingInputError(IMAGE_TOO_LARGE, "Embedding image exceeds its byte bound.")
    try:
        data = base64.b64decode(payload.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError):
        raise EmbeddingInputError(IMAGE_INVALID, "Embedding image base64 is malformed.") from None
    if not data:
        raise EmbeddingInputError(IMAGE_INVALID, "Embedding image is empty.")
    if len(data) > limits.max_image_bytes:
        raise EmbeddingInputError(IMAGE_TOO_LARGE, "Embedding image exceeds its byte bound.")
    if not _signature_matches(media_type, data):
        raise EmbeddingInputError(
            IMAGE_INVALID, "Embedding image bytes do not match their media type."
        )
    return EncodedEmbeddingImage(
        media_type=media_type,
        data=data,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def _signature_matches(media_type: str, data: bytes) -> bool:
    if media_type == "image/png":
        return data.startswith(_PNG_SIGNATURE)
    if media_type == "image/jpeg":
        return data.startswith(_JPEG_SIGNATURE)
    if media_type == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def decode_embedding_image(
    encoded: EncodedEmbeddingImage,
    limits: EmbeddingImageLimits,
    *,
    alpha_on_white: bool = False,
) -> EmbeddingImage:
    """Decode exactly one still image with Pillow, checking pixels before any load.

    ``alpha_on_white`` composites an RGBA image onto a white background like the
    Qwen3-VL-Embedding card (``qwen_vl_utils`` ``to_rgb``); the default converts to RGB and
    drops alpha, as every other caller expects.
    """

    from PIL import Image

    pillow_format = _PILLOW_FORMATS.get(encoded.media_type)
    if pillow_format is None or encoded.media_type not in limits.allowed_media_types:
        raise EmbeddingInputError(IMAGE_INVALID, "Embedding image media type is unsupported.")
    if len(encoded.data) > limits.max_image_bytes:
        raise EmbeddingInputError(IMAGE_TOO_LARGE, "Embedding image exceeds its byte bound.")
    try:
        with warnings.catch_warnings():
            # A decompression-bomb warning is a refusal, never a logged continuation.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(encoded.data), formats=[pillow_format]) as image:
                width, height = image.size
                if width < 1 or height < 1 or width * height > limits.max_image_pixels:
                    raise EmbeddingInputError(
                        IMAGE_TOO_LARGE, "Embedding image exceeds its pixel bound."
                    )
                if getattr(image, "n_frames", 1) != 1:
                    raise EmbeddingInputError(
                        IMAGE_INVALID, "Embedding images must be one still frame."
                    )
                image.load()
                if alpha_on_white and image.mode == "RGBA":
                    rgb = Image.new("RGB", image.size, (255, 255, 255))
                    rgb.paste(image, mask=image.split()[3])
                else:
                    rgb = image.convert("RGB")
    except EmbeddingInputError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise EmbeddingInputError(
            IMAGE_TOO_LARGE, "Embedding image exceeds its pixel bound."
        ) from None
    except Exception:
        # Allowlist: the bytes are untrusted, so any other decoder failure (for example
        # UnidentifiedImageError, OSError, SyntaxError or a plugin's struct.error) is an
        # invalid image, never an unclassified server error.
        raise EmbeddingInputError(IMAGE_INVALID, "Embedding image could not be decoded.") from None
    if rgb.size != (width, height):
        raise EmbeddingInputError(IMAGE_INVALID, "Embedding image could not be decoded.")
    return EmbeddingImage(
        media_type=encoded.media_type,
        sha256=encoded.sha256,
        width=width,
        height=height,
        pixels=rgb,
    )


def decode_embedding_images(
    encoded: Sequence[EncodedEmbeddingImage],
    limits: EmbeddingImageLimits,
    *,
    alpha_on_white: bool = False,
) -> tuple[EmbeddingImage, ...]:
    """Decode every image of one request in order; the first failure rejects all."""

    return tuple(
        decode_embedding_image(item, limits, alpha_on_white=alpha_on_white) for item in encoded
    )


__all__ = [
    "IMAGE_INVALID",
    "IMAGE_TOO_LARGE",
    "INVALID_REQUEST",
    "MIXED_INPUT_UNSUPPORTED",
    "MODALITY_NOT_SUPPORTED",
    "EmbeddingImage",
    "EmbeddingImageLimits",
    "EmbeddingInputError",
    "EncodedEmbeddingImage",
    "ParsedEmbeddingMessages",
    "base64_encoded_length",
    "decode_embedding_image",
    "decode_embedding_images",
    "parse_embedding_messages",
    "parse_image_data_uri",
]

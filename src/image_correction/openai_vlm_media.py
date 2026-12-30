"""Canonical image identity and geometry at the OpenAI VLM wire boundary."""

from __future__ import annotations

import hashlib
import json
from bisect import bisect_right
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final, Literal

from PIL import Image

from image_correction.image_headers import EncodedImageHeader, read_encoded_image_header
from image_correction.image_transfer import TransferredImage, fit_encoded_set

if TYPE_CHECKING:
    from image_correction.openai_vlm_settings import Vision
    from image_correction.vlm_providers import ProviderImage


EditReferenceMode = Literal["source_candidate_only", "exact_user_roster"]
SOURCE_CANDIDATE_ONLY: Final[EditReferenceMode] = "source_candidate_only"
EXACT_USER_ROSTER: Final[EditReferenceMode] = "exact_user_roster"
# Protocol-bound: the fixed lead of every edit-verifier picture call.
EDIT_LEAD_LABELS: Final = ("SOURCE", "CANDIDATE")


def transfer_receipt(index: int, image: ProviderImage) -> str:
    """Bind the ordered, labelled encoded bytes with the existing OpenAI receipt grammar.

    The bytes are the original ones that the job grant names, never the fitted wire bytes.
    """

    fields = [index, image.label, image.mime_type, hashlib.sha256(image.data).hexdigest()]
    encoded = json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _patches(width: int, height: int, edge: int) -> int:
    return ((width + edge - 1) // edge) * ((height + edge - 1) // edge)


def inspect_vision_image(image: ProviderImage, vision: Vision) -> EncodedImageHeader:
    """Check the identity of one original picture. Its size is free: the transfer fit follows."""

    if image.mime_type not in vision.mime_types or not image.data:
        raise ValueError("OpenAI transfer identity refused")
    # Safety-bound: the decoder's own decompression limit. ``None`` would mean "switched off".
    limit = Image.MAX_IMAGE_PIXELS
    if limit is None:
        raise ValueError("OpenAI pictures need the decoder's pixel limit")
    header = read_encoded_image_header(image.data, max_image_pixels=limit)
    if header.media_type != image.mime_type:
        raise ValueError("unsupported OpenAI image")
    return header


def _patch_edge_cap(header: EncodedImageHeader, vision: Vision) -> int:
    """The largest long edge whose uniform scale stays within ``max_patches``."""

    long_edge, short_edge = sorted((header.width, header.height), reverse=True)

    def patches(edge: int) -> int:
        # The fit rounds the short side, so count its upper value.
        short = -(-short_edge * edge // long_edge)
        return _patches(edge, short, vision.patch_edge_pixels)

    return bisect_right(range(1, long_edge + 1), vision.max_patches, key=patches)


def fit_vision_images(
    images: Sequence[ProviderImage], vision: Vision
) -> list[tuple[TransferredImage, int]]:
    """Every picture as it goes on the wire, with its protocol patch count.

    A picture or set that exceeds the profile's byte, edge or patch limits is scaled down by the
    fit that all VLM lanes share. What cannot be fitted is a ``ValueError``.
    """

    headers = [inspect_vision_image(image, vision) for image in images]
    fitted = fit_encoded_set(
        [(image.data, image.mime_type) for image in images],
        vision.image_transfer,
        budget=vision.max_total_bytes,
        edge_caps=[_patch_edge_cap(header, vision) for header in headers],
    )
    sent = [(item, _patches(item.width, item.height, vision.patch_edge_pixels)) for item in fitted]
    if any(
        item.media_type not in vision.mime_types
        or not 0 < len(item.data) <= vision.max_image_bytes
        or not 0 < patches <= vision.max_patches
        for item, patches in sent
    ):
        raise ValueError("unsupported OpenAI image")
    return sent

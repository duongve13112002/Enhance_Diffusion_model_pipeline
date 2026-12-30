"""Canonical image identity and geometry at the OpenAI VLM wire boundary."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Final, Literal

from image_correction.image_headers import EncodedImageHeader, read_encoded_image_header

if TYPE_CHECKING:
    from image_correction.openai_vlm_settings import Vision
    from image_correction.vlm_providers import ProviderImage


EditReferenceMode = Literal["source_candidate_only", "exact_user_roster"]
SOURCE_CANDIDATE_ONLY: Final[EditReferenceMode] = "source_candidate_only"
EXACT_USER_ROSTER: Final[EditReferenceMode] = "exact_user_roster"
# Protocol-bound: the fixed lead of every edit-verifier picture call.
EDIT_LEAD_LABELS: Final = ("SOURCE", "CANDIDATE")


def transfer_receipt(index: int, image: ProviderImage) -> str:
    """Bind the ordered, labelled encoded bytes with the existing OpenAI receipt grammar."""

    fields = [index, image.label, image.mime_type, hashlib.sha256(image.data).hexdigest()]
    encoded = json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def inspect_vision_image(image: ProviderImage, vision: Vision) -> tuple[EncodedImageHeader, int]:
    """Check the encoded image and compute its protocol patch count without rendering it."""

    if (
        image.mime_type not in vision.mime_types
        or not 0 < len(image.data) <= vision.max_image_bytes
    ):
        raise ValueError("OpenAI transfer identity refused")
    edge = vision.patch_edge_pixels
    header = read_encoded_image_header(image.data, max_image_pixels=vision.max_patches * edge**2)
    patches = ((header.width + edge - 1) // edge) * ((header.height + edge - 1) // edge)
    if header.media_type != image.mime_type or patches > vision.max_patches:
        raise ValueError("unsupported OpenAI image")
    return header, patches

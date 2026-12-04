"""Prompt-text to reference-image retrieval channel and its reciprocal-rank fusion (decision 558).

The text channel embeds an asset's metadata text; this channel additionally embeds the asset's
own pixels. A keyword's query vector (the one the text channel already uses) is compared with
each record's ``image_vector``; the two orders are merged by weighted reciprocal-rank fusion.

The channel only changes which records enter, and in which order they leave, the candidate pool
of ``knowledge_auto_bundles.resolve_keyword``. It never relaxes a gate: rights, class uses,
concept-pool allowlist, blob checks and the VLM reference verifier all see an image-channel
candidate exactly as they see a text candidate. Every value is a validated profile setting;
none is a source constant.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, model_validator

from image_correction.reference_retrieval import ScoredRetrievalRecord

# Protocol-bound: the label of the digest payload, so a digest of another purpose never collides.
_DIGEST_PURPOSE = "image-channel-v1"


class ImageChannelError(ValueError):
    """A channel setting, vector or digest input is invalid."""


class ImageChannelThresholds(BaseModel):
    """The values that change what the channel selects; bound into the automatic threshold set."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True, strict=True)

    top_k: StrictInt = Field(ge=1)
    min_cosine: StrictFloat = Field(ge=-1.0, le=1.0, allow_inf_nan=False)
    rrf_k: StrictInt = Field(ge=1)
    text_weight: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    image_weight: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # Digest of the image vectors the active snapshot was built from.
    image_channel_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_weights(self) -> ImageChannelThresholds:
        if not math.isfinite(self.text_weight + self.image_weight):
            raise ValueError("image channel fusion weights must be finite")
        return self


def image_channel_digest(
    *,
    identity_sha256: str,
    image_max_soft_tokens: int | None,
    assets: Iterable[tuple[str, str]],
    preprocessing: Mapping[str, object] | None = None,
) -> str:
    """Bind the embedding run, the image size bound and every embedded (record, blob) pair.

    ``preprocessing`` names the pixel pipeline and bounds (family-owned, see
    ``embedding_families.qwen3_vl_image_preprocessing``); a family with none keeps the digest
    it always had, so only the Qwen3-VL channel digest changes with its preprocessing.
    """

    pairs = sorted((record_id, blob_sha256) for record_id, blob_sha256 in assets)
    if not pairs or len({record_id for record_id, _ in pairs}) != len(pairs):
        raise ImageChannelError("image channel digest needs unique embedded records")
    payload: dict[str, object] = {
        "purpose": _DIGEST_PURPOSE,
        "identity_sha256": identity_sha256,
        "image_max_soft_tokens": image_max_soft_tokens,
        "assets": pairs,
    }
    if preprocessing is not None:
        payload["preprocessing"] = dict(preprocessing)
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ImageChannelError("image channel vectors differ in dimension")
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    if norm == 0.0 or not math.isfinite(norm):
        raise ImageChannelError("image channel cosine needs finite non-zero vectors")
    return max(-1.0, min(1.0, dot / norm))


def apply_image_channel(
    scored: Sequence[ScoredRetrievalRecord],
    query_vector: Sequence[float],
    thresholds: ImageChannelThresholds,
) -> tuple[ScoredRetrievalRecord, ...]:
    """Merge the text order with the image order and return the re-scored records.

    ``scored`` is every record of one snapshot for one keyword. Text ranks follow the existing
    weighted-sum order. Image ranks follow the cosine of ``query_vector`` with each record's image
    vector; only the ``top_k`` best image hits join the fusion, and only those whose cosine
    reaches ``min_cosine`` are ``image_eligible`` (may enter the pool without clearing the text
    cosine floor). ``fusion_score`` becomes the weighted reciprocal-rank score scaled into [0, 1]
    by its maximum, ``w_text / (k + 1) + w_image / (k + 1)``. Records without an image vector keep
    only their text term. The result is not sorted: callers rank it with their own total order.
    """

    text_order = sorted(
        scored,
        key=lambda item: (-item.fusion_score, -item.raw_cosine, item.record.record_id),
    )
    text_rank = {item.record.record_id: rank for rank, item in enumerate(text_order, start=1)}
    image_cosines: dict[str, float] = {}
    for item in scored:
        vector = item.record.image_vector
        if vector is not None:
            image_cosines[item.record.record_id] = _cosine(query_vector, vector)
    image_order = sorted(
        image_cosines, key=lambda record_id: (-image_cosines[record_id], record_id)
    )
    image_rank = {
        record_id: rank for rank, record_id in enumerate(image_order[: thresholds.top_k], start=1)
    }
    ceiling = (thresholds.text_weight + thresholds.image_weight) / (thresholds.rrf_k + 1)
    result: list[ScoredRetrievalRecord] = []
    for item in scored:
        record_id = item.record.record_id
        fused = thresholds.text_weight / (thresholds.rrf_k + text_rank[record_id])
        rank = image_rank.get(record_id)
        if rank is not None:
            fused += thresholds.image_weight / (thresholds.rrf_k + rank)
        cosine = image_cosines.get(record_id)
        result.append(
            replace(
                item,
                fusion_score=min(1.0, fused / ceiling),
                image_cosine=cosine,
                image_rank=rank,
                image_eligible=rank is not None
                and cosine is not None
                and cosine >= thresholds.min_cosine,
            )
        )
    return tuple(result)


__all__ = [
    "ImageChannelError",
    "ImageChannelThresholds",
    "apply_image_channel",
    "image_channel_digest",
]

"""Deterministic selection and snapshot evidence for representative pictures."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt

from image_correction.concept_retrieval_contracts import MAX_WIRE_ASSET_IDS
from image_correction.knowledge_contracts import canonical_json_bytes

_DIGEST = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_REPRESENTATIVE_ALGORITHM = "depicted-groups-cosine-v1"


class ReferenceSelectionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    representatives_per_concept: StrictInt = Field(ge=1, le=MAX_WIRE_ASSET_IDS)
    near_duplicate_cosine: StrictFloat = Field(gt=-1, le=1, allow_inf_nan=False)

    def sha256(self) -> str:
        return hashlib.sha256(
            canonical_json_bytes((_REPRESENTATIVE_ALGORITHM, self.model_dump(mode="json")))
        ).hexdigest()


class RepresentativePicture(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    record_id: str
    picture_sha256: _DIGEST
    concept_ids: tuple[str, ...]


class ImageProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    embedding_sha256: _DIGEST
    selection_sha256: _DIGEST | None
    pictures: tuple[RepresentativePicture, ...]
    vectors_sha256: _DIGEST
    representatives: dict[str, tuple[str, ...]]

    def sha256(self) -> str:
        return hashlib.sha256(canonical_json_bytes(self.model_dump(mode="json"))).hexdigest()


def select_representatives(
    pictures: Sequence[RepresentativePicture],
    vectors: Mapping[str, tuple[float, ...]],
    settings: ReferenceSelectionSettings,
    *,
    previous: ImageProjection | None = None,
    refreshed: frozenset[str] = frozenset(),
) -> dict[str, tuple[str, ...]]:
    """One group before its repeats, with centroid and maximin cosine ordering."""
    by_concept = _pictures_by_concept(pictures)
    previous_groups = {} if previous is None else _pictures_by_concept(previous.pictures)
    selection_sha256 = settings.sha256()
    selected: dict[str, tuple[str, ...]] = {}
    for concept, members in sorted(by_concept.items()):
        if (
            previous is not None
            and previous.selection_sha256 == selection_sha256
            and concept in previous.representatives
            and previous_groups.get(concept) == members
            and refreshed.isdisjoint(picture.picture_sha256 for picture in members)
        ):
            selected[concept] = previous.representatives[concept]
        else:
            selected[concept] = _select_concept(members, vectors, settings)
    return selected


def _pictures_by_concept(
    pictures: Sequence[RepresentativePicture],
) -> dict[str, list[RepresentativePicture]]:
    by_concept: dict[str, list[RepresentativePicture]] = defaultdict(list)
    for picture in sorted(pictures, key=lambda item: item.record_id):
        for concept in picture.concept_ids:
            by_concept[concept].append(picture)
    return by_concept


def _select_concept(
    pictures: Sequence[RepresentativePicture],
    vectors: Mapping[str, tuple[float, ...]],
    settings: ReferenceSelectionSettings,
) -> tuple[str, ...]:
    import numpy as np

    rows = np.asarray([vectors[picture.picture_sha256] for picture in pictures], dtype=np.float64)
    if rows.ndim != 2 or not rows.shape[1] or not np.isfinite(rows).all():
        raise ValueError("representative vectors must be finite and share a dimension")
    # Scale before squaring so even extreme finite input has a meaningful norm.
    scale = np.max(np.abs(rows), axis=1)
    if np.any(scale == 0):
        raise ValueError("representative vectors cannot be zero")
    rows /= scale[:, None]
    rows /= np.sqrt(np.einsum("ij,ij->i", rows, rows, optimize=False))[:, None]
    delta = rows - rows.mean(axis=0)
    centroid_distances = np.einsum("ij,ij->i", delta, delta, optimize=False)
    closest = np.full(len(pictures), np.inf)
    # Unit vectors have squared Euclidean distance 2 * (1 - cosine).
    minimum_distance = 2 * (1 - settings.near_duplicate_cosine)
    groups = [picture.concept_ids for picture in pictures]
    used_groups: set[tuple[str, ...]] = set()
    selected: list[str] = []
    for _ in range(settings.representatives_per_concept):
        eligible = np.flatnonzero(closest > minimum_distance).tolist()
        if not eligible:
            break
        fresh = [index for index in eligible if groups[index] not in used_groups]
        if fresh:
            fewest = min(len(groups[index]) for index in fresh)
            eligible = [index for index in fresh if len(groups[index]) == fewest]
        best = (
            min(eligible, key=lambda index: (centroid_distances[index], index))
            if not selected
            else max(eligible, key=lambda index: (closest[index], -index))
        )
        selected.append(pictures[best].record_id)
        used_groups.add(groups[best])
        delta = rows - rows[best]
        distances = np.einsum("ij,ij->i", delta, delta, optimize=False)
        np.minimum(closest, distances, out=closest)
    return tuple(selected)

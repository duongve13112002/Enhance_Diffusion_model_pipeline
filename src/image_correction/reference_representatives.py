"""Deterministic selection and snapshot evidence for representative pictures."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, model_validator

from image_correction.concept_retrieval_contracts import MAX_WIRE_ASSET_IDS
from image_correction.knowledge_contracts import canonical_json_bytes

_DIGEST = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_REPRESENTATIVE_ALGORITHM = "depicted-groups-cosine-v1"
PictureOrder = Literal[
    "fewest_unrequested", "most_requested", "keyword_score", "representative_rank"
]


class ReferenceSelectionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    representatives_per_concept: StrictInt = Field(ge=1, le=MAX_WIRE_ASSET_IDS)
    near_duplicate_cosine: StrictFloat = Field(gt=-1, le=1, allow_inf_nan=False)
    max_pictures_per_concept: StrictInt = Field(ge=1)
    order_policy: tuple[PictureOrder, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_request_selection(self) -> Self:
        if self.max_pictures_per_concept > self.representatives_per_concept:
            raise ValueError("max_pictures_per_concept exceeds representatives_per_concept")
        if len(set(self.order_policy)) != len(self.order_policy):
            raise ValueError("order_policy criteria must be unique")
        return self

    def sha256(self) -> str:
        return hashlib.sha256(
            canonical_json_bytes((_REPRESENTATIVE_ALGORITHM, self.model_dump(mode="json")))
        ).hexdigest()


class RepresentativePicture(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    record_id: str
    picture_sha256: _DIGEST
    concept_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PictureChoice:
    requirement_id: str
    concept_id: str
    asset_id: str
    record_id: str
    shown: frozenset[str]
    keyword_score: float
    representative_rank: int
    item_alone: bool = False


@dataclass(frozen=True, slots=True)
class PictureChoices:
    pictures: tuple[str, ...]
    bindings: tuple[PictureChoice, ...]
    capped_requirements: frozenset[str]


def picture_order_key(
    choice: PictureChoice,
    wanted: frozenset[str],
    policy: Sequence[PictureOrder],
    *,
    prefer_item_alone: bool = False,
) -> tuple[int | float | str, ...]:
    criteria = {
        "fewest_unrequested": len(choice.shown - wanted),
        "most_requested": -len(choice.shown & wanted),
        "keyword_score": -choice.keyword_score,
        "representative_rank": choice.representative_rank,
    }
    return (
        int(prefer_item_alone and not choice.item_alone),
        *(criteria[item] for item in policy),
        choice.record_id,
    )


def choose_request_pictures(
    candidates: Sequence[PictureChoice],
    *,
    wanted: frozenset[str],
    settings: ReferenceSelectionSettings,
    per_keyword_limit: int,
    total_limit: int,
    admit: Callable[[tuple[PictureChoice, ...]], bool],
    prefer_item_alone: bool = False,
) -> PictureChoices:
    """Give uncovered requirements first access to slots, then choose extras."""

    def order(item: PictureChoice) -> tuple[int | float | str, ...]:
        return picture_order_key(
            item, wanted, settings.order_policy, prefer_item_alone=prefer_item_alone
        )

    by_picture: dict[str, list[PictureChoice]] = defaultdict(list)
    keyword_counts: dict[str, int] = defaultdict(int)
    concept_pictures: dict[str, set[str]] = defaultdict(set)
    chosen: dict[str, None] = {}
    bindings: list[PictureChoice] = []
    rejected: set[str] = set()
    for candidate in sorted(candidates, key=lambda item: (order(item), item.requirement_id)):
        by_picture[candidate.asset_id].append(candidate)

    def available(candidate: PictureChoice) -> bool:
        pictures = concept_pictures[candidate.concept_id]
        return keyword_counts[candidate.requirement_id] < per_keyword_limit and (
            candidate.asset_id in pictures or len(pictures) < settings.max_pictures_per_concept
        )

    processed: set[tuple[str, str]] = set()
    for first_picture in (True, False):
        while True:
            groups = [
                tuple(
                    candidate
                    for candidate in group
                    if (candidate.requirement_id, asset_id) not in processed
                    and available(candidate)
                )
                for asset_id, group in by_picture.items()
                if asset_id not in rejected and (asset_id in chosen or len(chosen) < total_limit)
            ]
            eligible = [
                group
                for group in groups
                if group
                and (
                    not first_picture
                    or any(not keyword_counts[row.requirement_id] for row in group)
                )
            ]
            if not eligible:
                break
            group = min(
                eligible,
                key=lambda rows: min(
                    order(row)
                    for row in rows
                    if not first_picture or not keyword_counts[row.requirement_id]
                ),
            )
            if first_picture:
                group = tuple(row for row in group if not keyword_counts[row.requirement_id])
            asset_id = group[0].asset_id
            if not admit(group):
                rejected.add(asset_id)
                continue
            chosen[asset_id] = None
            for row in group:
                bindings.append(row)
                processed.add((row.requirement_id, asset_id))
                keyword_counts[row.requirement_id] += 1
                concept_pictures[row.concept_id].add(asset_id)
    capped = frozenset(
        row.requirement_id
        for row in candidates
        if not keyword_counts[row.requirement_id]
        and row.asset_id not in rejected
        and (not available(row) or len(chosen) >= total_limit)
    )
    return PictureChoices(tuple(chosen), tuple(bindings), capped)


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

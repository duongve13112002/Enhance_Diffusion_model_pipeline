"""Pure scoring of the concept-pool route (R3-ROUTE-A W1; R-261; decisions 434, 435, 440).

Moved from ``scripts/retrieval_eval/concept_route.py`` (the measured spike harness) with no change
of behaviour, so the harness and the knowledge service call one implementation. A concept has one
or two vectors: its label, and its label plus the first sentence of its description. A query is
scored against a concept by its best cosine over those vectors and any additional query vector.
The pool is the top-k concepts whose score reaches the threshold. The caller supplies k, the
threshold and the description cut. These functions validate the arguments without loading a model.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Final

from image_correction.reference_retrieval import _raw_cosine

# Protocol-bound: the text frame of the second vector, the production snapshot's ``Description:``
# line (``knowledge_text_projection``); the measured vectors used exactly this frame.
DESCRIPTION_MARK: Final = "\nDescription: "
_SENTENCE_END = re.compile(r"[.!?…](?=\s|$)")


class PoolScoringError(ValueError):
    """An input of the concept-pool scorer is invalid."""


def _positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise PoolScoringError(f"{name} must be a positive integer")
    return value


def first_sentence(text: str, max_characters: int) -> str:
    """The text up to the first sentence end, cut at a word boundary above the limit."""

    _positive_int(max_characters, "max_characters")
    flat = " ".join(text.split())
    match = _SENTENCE_END.search(flat)
    sentence = flat[: match.end()] if match else flat
    if len(sentence) > max_characters:
        cut = sentence[:max_characters]
        sentence = cut[: cut.rfind(" ")] if " " in cut else cut
    return sentence.strip()


def short_description(description: str, max_characters: int) -> str:
    """The first sentence of a concept description (empty when it has none)."""

    return first_sentence(description, max_characters)


def clean_text(value: str) -> str:
    """NFC with collapsed whitespace: the cleaning ``knowledge_text_projection`` applies."""

    return " ".join(unicodedata.normalize("NFC", value).split())


def _folded(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def concept_texts(label: str, description: str, max_characters: int) -> tuple[str, str]:
    """The cleaned label and the short description that gets its own vector (``""``: none).

    Both texts are NFC-cleaned before the first-sentence cut, as in the snapshot text the harness
    measured. A description that equals the label under the projection's fold (NFC, casefold) is
    dropped there and gets no second vector here either.
    """

    clean_label = clean_text(label)
    clean_description = clean_text(description)
    if _folded(clean_description) == _folded(clean_label):
        return clean_label, ""
    return clean_label, short_description(clean_description, max_characters)


def vector_texts(label: str, short: str) -> tuple[str, ...]:
    """Vector 1: the label; vector 2: the label plus its short description (if any)."""

    if not short:
        return (label,)
    return (label, f"{label}{DESCRIPTION_MARK}{short}")


def rank_concepts(
    query_vector: Sequence[float],
    concept_vectors: Mapping[str, Sequence[Sequence[float]]],
    *,
    restored_vector: Sequence[float] | None = None,
) -> list[tuple[str, float]]:
    """Concepts by their best cosine over the supplied query and concept vectors, then by ID."""

    queries: tuple[tuple[float, ...], ...] = (tuple(query_vector),)
    if restored_vector is not None:
        queries += (tuple(restored_vector),)
    scored = []
    for concept_id, vectors in concept_vectors.items():
        if not vectors:
            raise PoolScoringError("every concept needs at least one vector")
        scored.append(
            (
                max(_raw_cosine(query, tuple(vector)) for vector in vectors for query in queries),
                concept_id,
            )
        )
    if any(not math.isfinite(score) for score, _ in scored):
        raise PoolScoringError("a concept score is not finite")
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [(concept_id, score) for score, concept_id in scored]


def pool_of(
    ranked: Sequence[tuple[str, float]], k: int, threshold: float | None
) -> list[tuple[str, float]]:
    """The top-k concepts whose score reaches ``threshold`` (``None``: no threshold)."""

    _positive_int(k, "k")
    if threshold is not None and (
        isinstance(threshold, bool)
        or not isinstance(threshold, int | float)
        or not math.isfinite(threshold)
    ):
        raise PoolScoringError("the threshold must be a finite number")
    return [(c, s) for c, s in ranked[:k] if threshold is None or s >= threshold]


__all__ = [
    "DESCRIPTION_MARK",
    "PoolScoringError",
    "clean_text",
    "concept_texts",
    "first_sentence",
    "pool_of",
    "rank_concepts",
    "short_description",
    "vector_texts",
]

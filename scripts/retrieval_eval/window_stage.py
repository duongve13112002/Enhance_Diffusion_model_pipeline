"""Window-stage rankings of the concept-retrieval evaluation (R3-CONCEPT-RETRIEVAL batch 2).

Each prompt goes through ``normalize_query`` and ``word_windows``; every window is scored
by ``window_scoring.WindowScorer`` (sample-checked against the production
``score_records_async``). Per concept the stage keeps the best raw cosine
and the best lexical score over the windows, then ranks three stages:

- ``dense``: concepts by best window cosine (ties by concept id);
- ``lexical``: concepts some window matched lexically, by best lexical score;
- ``fused``: ``rrf_fuse`` over the two channels, each cut to ``per_channel_limit`` first.

Acceptance is provisional (no reranker yet): the first concept of a stage's ranking whose
best window cosine reaches the profile's ``min_dense_cosine``. A refused mention plan
(``no_mentions``, ``window_limit_exceeded``) ranks nothing and accepts nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, get_args

from image_correction.concept_decision import rrf_fuse
from image_correction.concept_mentions import (
    MentionPlan,
    UncoveredScriptNegation,
    normalize_query,
    word_windows,
)

# Protocol-bound stage and channel names of the window evaluation.
DENSE = "dense"
LEXICAL = "lexical"
FUSED = "fused"
STAGES = (DENSE, LEXICAL, FUSED)
NEGATION_POLICIES: tuple[UncoveredScriptNegation, ...] = get_args(UncoveredScriptNegation)


@dataclass(frozen=True)
class WindowSettings:
    """The ``word_windows`` limits; every value comes from an explicit CLI argument."""

    max_words: int
    max_unspaced_characters: int
    max_windows: int
    include_whole_prompt: bool


def plan_windows(
    text: str, settings: WindowSettings, policy: UncoveredScriptNegation
) -> MentionPlan:
    return word_windows(
        normalize_query(text),
        max_words=settings.max_words,
        max_unspaced_characters=settings.max_unspaced_characters,
        max_windows=settings.max_windows,
        include_whole_prompt=settings.include_whole_prompt,
        uncovered_script_negation=policy,
    )


def window_texts(texts: Iterable[str], settings: WindowSettings) -> set[str]:
    """Every window text of every prompt under either negation policy (the embed set)."""

    found: set[str] = set()
    for text in texts:
        for policy in NEGATION_POLICIES:
            found |= {window.text for window in plan_windows(text, settings, policy).windows}
    return found


@dataclass
class WindowBest:
    """Per concept, the best raw cosine and the best positive lexical score so far."""

    cosine: dict[str, float]
    lexical: dict[str, float]

    @classmethod
    def empty(cls) -> WindowBest:
        return cls({}, {})

    @classmethod
    def of(
        cls, best_cosine: Mapping[str, float], lexical_scores: Iterable[Mapping[str, float]]
    ) -> WindowBest:
        """The same result as ``add`` over the windows, from the per-record best cosine
        (taken by the caller) and each window's matched lexical scores."""

        lexical: dict[str, float] = {}
        for scores in lexical_scores:
            for concept, score in scores.items():
                if score > lexical.get(concept, 0.0):
                    lexical[concept] = score
        return cls(dict(best_cosine), lexical)

    def add(self, scored_records: Iterable[Any]) -> None:
        """Merge one window's ``ScoredRetrievalRecord`` items."""

        for item in scored_records:
            concept = item.record.record_id
            if concept not in self.cosine or item.raw_cosine > self.cosine[concept]:
                self.cosine[concept] = item.raw_cosine
            # A record the lexical query did not match scores exactly 0.0.
            if item.lexical_score > self.lexical.get(concept, 0.0):
                self.lexical[concept] = item.lexical_score


def _by_score(scores: Mapping[str, float]) -> list[str]:
    return sorted(scores, key=lambda concept: (-scores[concept], concept))


def stage_rankings(
    best: WindowBest,
    *,
    per_channel_limit: int,
    rrf_k: int,
    channel_weights: Mapping[str, float],
) -> dict[str, list[str]]:
    if isinstance(per_channel_limit, bool) or per_channel_limit < 1:
        raise ValueError("per_channel_limit must be a positive integer")
    dense = _by_score(best.cosine)[:per_channel_limit]
    lexical = _by_score(best.lexical)[:per_channel_limit]
    fused = rrf_fuse({DENSE: dense, LEXICAL: lexical}, k=rrf_k, channel_weights=channel_weights)
    return {DENSE: dense, LEXICAL: lexical, FUSED: [concept for concept, _ in fused]}


def accept(order: Sequence[str], best_cosine: Mapping[str, float], floor: float) -> str | None:
    """The first ranked concept whose best window cosine reaches ``floor``."""

    return next((concept for concept in order if best_cosine[concept] >= floor), None)


__all__ = [
    "DENSE",
    "FUSED",
    "LEXICAL",
    "NEGATION_POLICIES",
    "STAGES",
    "WindowBest",
    "WindowSettings",
    "accept",
    "plan_windows",
    "stage_rankings",
    "window_texts",
]

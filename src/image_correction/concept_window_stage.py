"""Candidate rankings over explicit model-selected concept quotations.

The legacy window API now binds exact NFC quotes, without tokenizing prose. Dense and
lexical channels score those model fields; their ranks are candidate retrieval evidence,
never an attestation of intent. Missing, unbound or over-limit readings rank nothing.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from image_correction.concept_decision import rrf_fuse
from image_correction.concept_mentions import MentionPlan, normalize_query, word_windows

# Protocol-bound stage and channel names of the window stages.
DENSE = "dense"
LEXICAL = "lexical"
FUSED = "fused"
STAGES = (DENSE, LEXICAL, FUSED)


@dataclass(frozen=True)
class WindowSettings:
    """The ``word_windows`` limits; every value comes from a profile or an explicit argument."""

    max_windows: int


def plan_windows(
    text: str, settings: WindowSettings, *, model_quotes: Sequence[str] | None = None
) -> MentionPlan:
    return word_windows(
        normalize_query(text),
        max_windows=settings.max_windows,
        model_quotes=model_quotes,
    )


def lexical_texts(plan: MentionPlan) -> list[str]:
    """The texts the lexical channel scores for one plan, in order, without repeats."""

    return list(dict.fromkeys(window.text for window in plan.windows))


def window_texts(
    texts: Iterable[str],
    settings: WindowSettings,
    *,
    model_quotes: Mapping[str, Sequence[str]],
) -> set[str]:
    """The embed set of explicitly supplied model quotations; missing readings refuse."""

    found: set[str] = set()
    for text in texts:
        if text not in model_quotes:
            raise ValueError("model reading is missing for an embedding prompt")
        plan = plan_windows(text, settings, model_quotes=model_quotes[text])
        if plan.refusal is not None:
            raise ValueError(f"model mention plan refused: {plan.refusal}")
        found |= {window.text for window in plan.windows}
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


def whole_prompt_ranking(cosines: Mapping[str, float]) -> list[str]:
    """Lever (b): concepts by the whole prompt's dense cosine (ties by concept id). Its
    candidates have no source window, so they only add and stay unbound."""

    return _by_score(cosines)


def stage_rankings(
    best: WindowBest,
    *,
    per_channel_limit: int,
    rrf_k: int,
    channel_weights: Mapping[str, float],
) -> dict[str, list[str]]:
    if isinstance(per_channel_limit, bool) or per_channel_limit < 1:
        raise ValueError("per_channel_limit must be a positive integer")
    check_channel_weights(channel_weights)
    dense = _by_score(best.cosine)[:per_channel_limit]
    lexical = _by_score(best.lexical)[:per_channel_limit]
    # ``rrf_fuse`` takes positive weights only: a zero-weight channel is switched off.
    active = {DENSE: dense, LEXICAL: lexical}
    active = {channel: ranking for channel, ranking in active.items() if channel_weights[channel]}
    weights = {channel: channel_weights[channel] for channel in active}
    fused = rrf_fuse(active, k=rrf_k, channel_weights=weights)
    return {DENSE: dense, LEXICAL: lexical, FUSED: [concept for concept, _ in fused]}


def check_channel_weights(channel_weights: Mapping[str, float]) -> None:
    """Weights for exactly the dense and lexical channels, finite, >= 0, one of them > 0."""

    if set(channel_weights) != {DENSE, LEXICAL}:
        raise ValueError("channel weights must name exactly the dense and lexical channels")
    values = list(channel_weights.values())
    if any(
        isinstance(value, bool) or not isinstance(value, int | float) for value in values
    ) or any(not math.isfinite(value) or value < 0.0 for value in values):
        raise ValueError("channel weights must be finite numbers >= 0")
    if not any(value > 0.0 for value in values):
        raise ValueError("at least one channel weight must be positive")


def accept(order: Sequence[str], best_cosine: Mapping[str, float], floor: float) -> str | None:
    """The first ranked concept whose best window cosine reaches ``floor``."""

    return next((concept for concept in order if best_cosine[concept] >= floor), None)


def fused_group_top(
    extra: WindowBest,
    *,
    per_channel_limit: int,
    rrf_k: int,
    channel_weights: Mapping[str, float],
    keep: int,
) -> list[dict[str, Any]]:
    """The first ``keep`` fused concepts of a group kept apart from the plain stages (lever (c)
    restored windows), as the saved pool-row items."""

    order = stage_rankings(
        extra,
        per_channel_limit=per_channel_limit,
        rrf_k=rrf_k,
        channel_weights=channel_weights,
    )[FUSED]
    return [
        {
            "concept_id": concept,
            "best_window_cosine": extra.cosine[concept],
            "best_window_lexical": extra.lexical.get(concept, 0.0),
        }
        for concept in order[:keep]
    ]


__all__ = [
    "DENSE",
    "FUSED",
    "LEXICAL",
    "STAGES",
    "WindowBest",
    "WindowSettings",
    "accept",
    "check_channel_weights",
    "fused_group_top",
    "lexical_texts",
    "plan_windows",
    "stage_rankings",
    "whole_prompt_ranking",
    "window_texts",
]

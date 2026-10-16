"""Window-stage rankings of concept retrieval (R3-CONCEPT-RETRIEVAL, moved to ``src`` by C1).

Each prompt goes through ``normalize_query`` and ``word_windows``; every window is scored
by ``concept_window_scoring.WindowScorer``. Per concept the stage keeps the best raw cosine
and the best lexical score over the windows, then ranks three stages:

- ``dense``: concepts by best window cosine (ties by concept id);
- ``lexical``: concepts some window matched lexically, by best lexical score;
- ``fused``: ``rrf_fuse`` over the two channels, each cut to ``per_channel_limit`` first;
  a channel with weight 0 is left out (at least one weight must be positive).

The lexical channel reads either every window (``windows``) or the whole-prompt window plus
the plan's kept segments (``prompt_and_segments``); the dense channel always reads windows.

Under ``unaccented_cue_spans: keep_flagged`` the plan's rule-6 ambiguous windows are scored
apart (``flagged_lexical_texts``, a separate ``WindowBest``): they never change the plain
rankings, and only add candidates that need the pool stage's negation check. The
whole-prompt dense ranking (``whole_prompt_ranking``, lever (b)) and the plain windows of a
restored prompt (lever (c)) are kept apart the same way.

Acceptance by a cosine floor (``accept``) is provisional and only used by the evaluation
harness. A refused mention plan (``no_mentions``, ``window_limit_exceeded``) ranks nothing
and accepts nothing.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, get_args

from image_correction.concept_decision import rrf_fuse
from image_correction.concept_mentions import (
    AMBIGUOUS_UNACCENTED_CUE,
    MentionPlan,
    NegationScope,
    UnaccentedCueSpans,
    UncoveredScriptNegation,
    normalize_query,
    word_windows,
)

# Protocol-bound stage and channel names of the window stages.
DENSE = "dense"
LEXICAL = "lexical"
FUSED = "fused"
STAGES = (DENSE, LEXICAL, FUSED)
NEGATION_POLICIES: tuple[UncoveredScriptNegation, ...] = get_args(UncoveredScriptNegation)
NEGATION_SCOPES: tuple[NegationScope, ...] = get_args(NegationScope)
UNACCENTED_CUE_POLICIES: tuple[UnaccentedCueSpans, ...] = get_args(UnaccentedCueSpans)
LexicalInput = Literal["windows", "prompt_and_segments"]
LEXICAL_INPUTS: tuple[LexicalInput, ...] = get_args(LexicalInput)


@dataclass(frozen=True)
class WindowSettings:
    """The ``word_windows`` limits; every value comes from a profile or an explicit argument."""

    max_words: int
    max_unspaced_characters: int
    max_windows: int
    include_whole_prompt: bool
    negation_scope: NegationScope
    unaccented_cue_spans: UnaccentedCueSpans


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
        negation_scope=settings.negation_scope,
        unaccented_cue_spans=settings.unaccented_cue_spans,
    )


def lexical_texts(plan: MentionPlan, lexical_input: LexicalInput) -> list[str]:
    """The texts the lexical channel scores for one plan, in order, without repeats."""

    if lexical_input == "windows":
        texts = [window.text for window in plan.windows]
    elif lexical_input == "prompt_and_segments":
        whole = [window.text for window in plan.windows if window.kind == "whole"]
        texts = whole + [plan.query.text[start:end] for start, end in plan.segments]
    else:
        raise ValueError(f"lexical input must be one of {', '.join(LEXICAL_INPUTS)}")
    return list(dict.fromkeys(texts))


def flagged_lexical_texts(plan: MentionPlan, lexical_input: LexicalInput) -> list[str]:
    """The lexical texts of the rule-6 ambiguous windows: the windows themselves, or the
    trimmed ambiguous spans that were cut into windows (``prompt_and_segments``)."""

    if lexical_input == "windows":
        texts = [window.text for window in plan.ambiguous_windows]
    elif lexical_input == "prompt_and_segments":
        query = plan.query.text
        texts = [
            query[span.start : span.end].strip()
            for span in plan.ambiguous
            if span.reason == AMBIGUOUS_UNACCENTED_CUE
        ]
        texts = [text for text in texts if any(character.isalnum() for character in text)]
    else:
        raise ValueError(f"lexical input must be one of {', '.join(LEXICAL_INPUTS)}")
    return list(dict.fromkeys(texts))


def window_texts(texts: Iterable[str], settings: WindowSettings) -> set[str]:
    """Every window text, plain or ambiguous, of every prompt under either negation policy
    (the embed set)."""

    found: set[str] = set()
    for text in texts:
        for policy in NEGATION_POLICIES:
            plan = plan_windows(text, settings, policy)
            found |= {window.text for window in plan.windows + plan.ambiguous_windows}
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
    """Lever (b): concepts by the whole prompt's dense cosine (ties by concept id). It reads
    no negation scope, so its candidates only add and need a check before acceptance."""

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
    """The first ``keep`` fused concepts of a group kept apart from the plain stages (rule 6
    flagged windows, lever (c) restored windows), as the saved pool-row items."""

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
    "LEXICAL_INPUTS",
    "NEGATION_POLICIES",
    "NEGATION_SCOPES",
    "STAGES",
    "UNACCENTED_CUE_POLICIES",
    "LexicalInput",
    "WindowBest",
    "WindowSettings",
    "accept",
    "check_channel_weights",
    "flagged_lexical_texts",
    "fused_group_top",
    "lexical_texts",
    "plan_windows",
    "stage_rankings",
    "whole_prompt_ranking",
    "window_texts",
]

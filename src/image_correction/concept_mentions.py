"""Bind model-provided concept quotations; never extract keyword windows from prose."""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from .word_boundaries import unique_quote_span

WindowKind = Literal["model_quote", "whole"]
WINDOW_LIMIT_EXCEEDED: Final = "window_limit_exceeded"
NO_MENTIONS: Final = "no_mentions"
MODEL_READING_MISSING: Final = "model_reading_missing"
MODEL_QUOTE_UNBOUND: Final = "model_quote_unbound"


@dataclass(frozen=True)
class NormalizedQuery:
    text: str
    folded: str
    removed_characters: int


@dataclass(frozen=True)
class MentionWindow:
    start: int
    end: int
    text: str
    folded: str
    kind: WindowKind
    units: int


@dataclass(frozen=True)
class MentionPlan:
    query: NormalizedQuery
    windows: tuple[MentionWindow, ...]
    refusal: str | None
    segments: tuple[tuple[int, int], ...]


def normalize_query(value: str) -> NormalizedQuery:
    """NFC only: controls and spelling are never removed to manufacture a binding."""
    if not isinstance(value, str):
        raise TypeError("prompt must be a string")
    text = unicodedata.normalize("NFC", value)
    return NormalizedQuery(text, text, 0)


def trigram_fold(value: str) -> str:
    """Legacy storage-key API: exact NFC only, never spelling-based intent equivalence."""
    return unicodedata.normalize("NFC", value)


def word_windows(
    query: NormalizedQuery,
    *,
    max_windows: int,
    model_quotes: Sequence[str] | None = None,
) -> MentionPlan:
    """Legacy API name for explicit model-quote binding; no words/scripts are read.

    Missing model data is a failed plan, distinct from an explicit empty model list.
    Repeated source occurrences require a wider model quote; code never invents the entity.
    """
    if not isinstance(query, NormalizedQuery):
        raise TypeError("query must be a NormalizedQuery")
    if type(max_windows) is not int or max_windows < 1:
        raise ValueError("max_windows must be a positive integer")
    if model_quotes is None:
        return MentionPlan(query, (), MODEL_READING_MISSING, ())
    if isinstance(model_quotes, (str, bytes)):
        raise TypeError("model_quotes must be a sequence of quoted spans")
    if len(model_quotes) > max_windows:
        return MentionPlan(query, (), WINDOW_LIMIT_EXCEEDED, ())
    windows = []
    seen = set()
    for raw in model_quotes:
        if not isinstance(raw, str):
            return MentionPlan(query, (), MODEL_QUOTE_UNBOUND, ())
        quote = unicodedata.normalize("NFC", raw)
        span = unique_quote_span(query.text, quote)
        if span is None:
            return MentionPlan(query, (), MODEL_QUOTE_UNBOUND, ())
        start, end = span
        if (start, end) not in seen:
            seen.add((start, end))
            windows.append(MentionWindow(start, end, quote, quote, "model_quote", 1))
    if not windows:
        return MentionPlan(query, (), NO_MENTIONS, ())
    return MentionPlan(query, tuple(windows), None, tuple((w.start, w.end) for w in windows))


__all__ = [
    "MODEL_QUOTE_UNBOUND",
    "MODEL_READING_MISSING",
    "NO_MENTIONS",
    "WINDOW_LIMIT_EXCEEDED",
    "MentionPlan",
    "MentionWindow",
    "NormalizedQuery",
    "WindowKind",
    "normalize_query",
    "trigram_fold",
    "word_windows",
]

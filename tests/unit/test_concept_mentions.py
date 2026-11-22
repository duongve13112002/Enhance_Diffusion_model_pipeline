"""Explicit model quotations replace rule-extracted prompt windows."""

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.concept_mentions import (
    MODEL_QUOTE_UNBOUND,
    MODEL_READING_MISSING,
    NO_MENTIONS,
    WINDOW_LIMIT_EXCEEDED,
    normalize_query,
    trigram_fold,
    word_windows,
)


@pytest.mark.parametrize(
    "quote",
    ["red car", "F-16 aircraft", "iPhone 15", "東京タワー tower", "ไม่มีแมว", "ما من قطة", "✦"],
)
def test_model_chooses_an_intact_mention_in_any_script(quote: str) -> None:
    query = normalize_query(f"|{quote}|")
    plan = word_windows(query, max_windows=1, model_quotes=(quote,))
    assert plan.refusal is None
    assert len(plan.windows) == 1
    assert plan.windows[0].text == quote
    assert query.text[plan.windows[0].start : plan.windows[0].end] == quote


def test_missing_and_explicit_empty_model_readings_are_distinct() -> None:
    query = normalize_query("red car")
    assert word_windows(query, max_windows=1).refusal == MODEL_READING_MISSING
    assert word_windows(query, max_windows=1, model_quotes=()).refusal == NO_MENTIONS


def test_no_binding_by_case_accents_compatibility_or_whitespace() -> None:
    for quote in ("MA", "má", " ma ", "\U0001d426a", "m\u200ba"):
        assert (
            word_windows(normalize_query("ma"), max_windows=1, model_quotes=(quote,)).refusal
            == MODEL_QUOTE_UNBOUND
        )


def test_repeated_quote_requires_a_wider_model_span() -> None:
    query = normalize_query("red cup, red vase")
    assert word_windows(query, max_windows=1, model_quotes=("red",)).refusal == MODEL_QUOTE_UNBOUND
    assert word_windows(query, max_windows=1, model_quotes=("red cup",)).refusal is None


def test_limit_refuses_the_whole_model_list_without_truncation() -> None:
    plan = word_windows(normalize_query("red car"), max_windows=1, model_quotes=("red", "car"))
    assert plan.refusal == WINDOW_LIMIT_EXCEEDED and not plan.windows


@pytest.mark.parametrize("limit", [0, -1, True])
def test_invalid_limits_are_refused(limit: int) -> None:
    with pytest.raises(ValueError):
        word_windows(normalize_query("x"), max_windows=limit, model_quotes=("x",))


@given(st.text(min_size=1))
def test_binding_and_normalization_use_only_nfc(quote: str) -> None:
    normalized = unicodedata.normalize("NFC", quote)
    query = normalize_query(quote)
    assert query.text == normalized and query.folded == normalized
    assert query.removed_characters == 0
    assert trigram_fold(quote) == normalized
    plan = word_windows(query, max_windows=1, model_quotes=(quote,))
    assert plan.refusal is None and plan.windows[0].text == normalized


@pytest.mark.parametrize("prompt,quote", [("aaa", "aa"), ("東京東京東京", "東京東京")])
def test_overlapping_quote_occurrences_do_not_acquire_an_arbitrary_span(
    prompt: str, quote: str
) -> None:
    plan = word_windows(normalize_query(prompt), max_windows=1, model_quotes=(quote,))
    assert plan.refusal == MODEL_QUOTE_UNBOUND and not plan.windows

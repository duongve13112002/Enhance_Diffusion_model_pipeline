"""R3-ROUTEA-CONTEXT: the sentence a route-A call carries (decision 446).

The cut is pure and language-neutral: the keyword's planner offsets pick the planner segment that
holds it, a long segment is narrowed around the keyword without parting a base letter from its
combining mark, and anything unproven returns a closed failure code and no text.

Invariant under test (a fail-closed allowlist): a context is ``raw[start:end]`` of a source whose
digest equals the recorded one, lies inside one planner segment, contains the whole keyword span
and is at most ``limit`` characters; every other input is a ``ContextFailure``. CPU only.
"""

from __future__ import annotations

import hashlib
import unicodedata

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from image_correction.route_a_context import (
    FAILURE_CODES,
    NO_OFFSETS,
    NO_SOURCE_TEXT,
    SOURCE_HASH_MISMATCH,
    SPAN_EXCEEDS_LIMIT,
    SPAN_NOT_IN_SEGMENT,
    ContextFailure,
    KeywordContext,
    cut_context,
    is_continuation,
    recompute_context,
    segments_of,
)

VI = (
    "Một người đàn ông mặc áo dài đội khăn đóng đứng trước đình làng. "
    "Cạnh ông là cô gái cầm nón lá."
)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def span_of(raw: str, needle: str, nth: int = 0) -> tuple[int, int]:
    start = -1
    for _ in range(nth + 1):
        start = raw.index(needle, start + 1)
    return start, start + len(needle)


def cut(raw: str, needle: str, limit: int = 400) -> KeywordContext | ContextFailure:
    segments = segments_of(raw, sha(raw))
    assert not isinstance(segments, ContextFailure)
    return cut_context(raw, segments, span_of(raw, needle), limit)


# --- the examples -------------------------------------------------------------------------------


def test_the_sentence_of_a_vietnamese_keyword_is_its_planner_segment() -> None:
    result = cut(VI, "khăn đóng")

    assert isinstance(result, KeywordContext)
    assert result.text == "Một người đàn ông mặc áo dài đội khăn đóng đứng trước đình làng."
    assert VI[result.start : result.end] == result.text
    assert result.sha256 == sha(result.text)
    second = cut(VI, "nón lá")
    assert isinstance(second, KeywordContext)
    assert second.text == "Cạnh ông là cô gái cầm nón lá."


@pytest.mark.parametrize(
    ("raw", "needle", "sentence"),
    [
        pytest.param(
            # The planner's segmenter treats a CJK full stop as a separator, not as sentence text.
            "山の上に赤い灯籠がある。池のそばに猫がいる。",
            "猫",
            "池のそばに猫がいる",
            id="cjk",
        ),
        pytest.param("A red lantern. A blue boat; two cats!", "boat", "A blue boat;", id="latin"),
        # Multilingual fixture text, kept verbatim.
        pytest.param(
            "فانوس أحمر.\nقارب أزرق",  # noqa: RUF001
            "قارب",
            "قارب أزرق",
            id="arabic-newline",
        ),
    ],
)
def test_the_same_cut_serves_other_scripts_with_no_language_rule(
    raw: str, needle: str, sentence: str
) -> None:
    result = cut(raw, needle)

    assert isinstance(result, KeywordContext) and result.text == sentence


def test_a_long_sentence_is_narrowed_around_the_keyword_to_the_limit() -> None:
    raw = "đèn lồng đỏ " * 12 + "nón lá " + "thuyền xanh " * 12 + "."

    result = cut(raw, "nón lá", limit=60)

    assert isinstance(result, KeywordContext)
    assert len(result.text) <= 60 and "nón lá" in result.text
    # A cut segment ends on whitespace edges, never mid-word.
    assert raw[result.start - 1].isspace() and raw[result.end].isspace()
    # ... and still carries the room the limit allows (not just the keyword).
    assert len(result.text) >= 60 - len("thuyền") - 1


@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_a_sentence_far_over_the_limit_keeps_a_window_about_as_wide_as_the_limit(form: str) -> None:
    # Task example 2: a ~360-character sentence, the keyword in the middle, limit 120.
    raw = unicodedata.normalize(form, "đèn lồng đỏ " * 14 + "nón lá " + "thuyền xanh " * 14 + ".")
    needle = unicodedata.normalize(form, "nón lá")
    longest = max(len(word) for word in raw.split())

    result = cut(raw, needle, limit=120)

    assert isinstance(result, KeywordContext) and needle in result.text
    assert 120 - longest - 1 <= len(result.text) <= 120
    assert result.start < raw.index(needle) and raw.index(needle) + len(needle) < result.end


def test_a_whitespace_snap_never_lands_on_a_mark_whose_base_was_cut_away() -> None:
    # Hypothesis found it: a space followed by a combining mark; the snap made the mark the first
    # character of the window.
    raw = "aaaa ́a"

    segments = segments_of(raw, sha(raw))
    assert not isinstance(segments, ContextFailure)
    result = cut_context(raw, segments, (6, 7), 3)

    assert isinstance(result, KeywordContext)
    assert not is_continuation(result.text[0]) and result.text == "a"


def test_a_decomposed_text_is_never_cut_between_a_letter_and_its_mark() -> None:
    raw = unicodedata.normalize("NFD", "đèn lồng đỏ " * 10 + "nón lá" + " thuyền xanh" * 10)
    needle = unicodedata.normalize("NFD", "nón lá")

    for limit in range(len(needle), len(needle) + 40):
        result = cut(raw, needle, limit)
        assert isinstance(result, KeywordContext)
        assert len(result.text) <= limit and needle in result.text
        assert not is_continuation(raw[result.start])
        assert result.end == len(raw) or not is_continuation(raw[result.end])


def test_a_cut_without_any_whitespace_still_never_parts_a_letter_from_its_mark() -> None:
    # No whitespace edge exists to snap to, so only the cluster guard keeps the cut whole.
    raw = unicodedata.normalize("NFD", "đèn" * 30 + "nón" + "lồng" * 30)
    needle = unicodedata.normalize("NFD", "nón")

    for limit in range(len(needle), len(needle) + 40):
        result = cut(raw, needle, limit)
        assert isinstance(result, KeywordContext)
        assert len(result.text) <= limit and needle in result.text
        assert result.start == 0 or not is_continuation(raw[result.start])
        assert result.end == len(raw) or not is_continuation(raw[result.end])


def test_a_segment_that_fits_the_limit_is_sent_whole() -> None:
    result = cut(
        VI,
        "khăn đóng",
        limit=len("Một người đàn ông mặc áo dài đội khăn đóng đứng trước đình làng."),
    )

    assert isinstance(result, KeywordContext) and result.text.endswith("đình làng.")


# --- the closed failures ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("span", "limit", "code"),
    [
        pytest.param(None, 400, NO_OFFSETS, id="no-offsets"),
        pytest.param((5, 5), 400, SPAN_NOT_IN_SEGMENT, id="empty-span"),
        pytest.param((9, 5), 400, SPAN_NOT_IN_SEGMENT, id="inverted-span"),
        pytest.param((-1, 4), 400, SPAN_NOT_IN_SEGMENT, id="negative-start"),
        pytest.param((0, len(VI) + 1), 400, SPAN_NOT_IN_SEGMENT, id="past-the-end"),
        pytest.param((60, 80), 400, SPAN_NOT_IN_SEGMENT, id="across-two-segments"),
        pytest.param((10, 30), 5, SPAN_EXCEEDS_LIMIT, id="span-longer-than-limit"),
        pytest.param((10, 20), 0, SPAN_EXCEEDS_LIMIT, id="zero-limit"),
        pytest.param((10, 20), True, SPAN_EXCEEDS_LIMIT, id="bool-limit"),
    ],
)
def test_an_unproven_span_returns_a_closed_failure_and_no_text(
    span: tuple[int, int] | None, limit: int, code: str
) -> None:
    segments = segments_of(VI, sha(VI))
    assert not isinstance(segments, ContextFailure)

    result = cut_context(VI, segments, span, limit)

    assert result == ContextFailure(code)
    assert code in FAILURE_CODES


def test_a_source_text_that_is_not_the_recorded_one_yields_no_segments() -> None:
    assert segments_of(VI, sha(VI + "x")) == ContextFailure(SOURCE_HASH_MISMATCH)
    assert segments_of(VI, None) == ContextFailure(SOURCE_HASH_MISMATCH)
    assert segments_of(None, sha(VI)) == ContextFailure(NO_SOURCE_TEXT)
    assert segments_of("", sha(VI)) == ContextFailure(NO_SOURCE_TEXT)
    assert segments_of("lone \ud800 surrogate", sha("x")) == ContextFailure("segmentation_failed")


def test_a_verifier_recomputes_the_recorded_text_and_a_forged_offset_differs() -> None:
    start, end = span_of(VI, "khăn đóng")
    sent = cut(VI, "khăn đóng")
    assert isinstance(sent, KeywordContext)

    again = recompute_context({"original": VI}, "original", start, end, 400, sha(VI))
    assert again == sent
    assert recompute_context({"original": VI}, "caller_enhanced", start, end, 400, sha(VI)) == (
        ContextFailure(NO_SOURCE_TEXT)
    )
    other = recompute_context({"original": VI}, "original", *span_of(VI, "nón lá"), 400, sha(VI))
    assert isinstance(other, KeywordContext) and other.sha256 != sent.sha256


# --- properties (Hypothesis ``ci`` profile) -----------------------------------------------------

# Letters, spaces, terminal punctuation of two scripts, combining marks, a joiner, a Hangul vowel
# jamo, a Han and an Arabic letter (a multilingual fixture, kept verbatim).
ALPHABET = st.sampled_from(
    [
        *"abcdeé ạăđ.!?;\n。 ",
        *map(chr, (0x0301, 0x0323, 0x200D, 0x1161, 0x4E2D, 0x0627)),
        "  ",
    ]
)
TEXTS = st.lists(ALPHABET, min_size=1, max_size=120).map("".join)


@given(raw=TEXTS, data=st.data(), limit=st.integers(min_value=1, max_value=60))
def test_property_a_context_is_a_bounded_substring_holding_the_whole_span(
    raw: str, data: st.DataObject, limit: int
) -> None:
    assume(raw.strip())
    segments = segments_of(raw, sha(raw))
    assume(not isinstance(segments, ContextFailure))
    assert not isinstance(segments, ContextFailure)
    start = data.draw(st.integers(min_value=0, max_value=len(raw) - 1))
    end = data.draw(st.integers(min_value=start + 1, max_value=len(raw)))

    result = cut_context(raw, segments, (start, end), limit)
    again = cut_context(raw, segments, (start, end), limit)

    assert result == again  # pure
    holders = [item for item in segments if item.start <= start and end <= item.end]
    if isinstance(result, ContextFailure):
        assert result.code in FAILURE_CODES
        if result.code == SPAN_EXCEEDS_LIMIT:
            assert end - start > limit
        else:
            assert result.code == SPAN_NOT_IN_SEGMENT and len(holders) != 1
        return
    assert len(holders) == 1
    segment = holders[0]
    assert result.text == raw[result.start : result.end]
    assert result.sha256 == sha(result.text)
    assert segment.start <= result.start <= start and end <= result.end <= segment.end
    assert len(result.text) <= limit
    # The cut never parts a letter from its mark, except at the span's own edge or the segment's.
    assert result.start in (segment.start, start) or not is_continuation(raw[result.start])
    assert result.end in (segment.end, end) or not is_continuation(raw[result.end])


WORDS = st.lists(
    st.builds(
        str.__add__,
        st.sampled_from(list("abcdeéạ")),
        st.text(alphabet=st.sampled_from([*"abcdeéạ", "́", "̣"]), max_size=7),
    ),
    min_size=1,
    max_size=60,
)


@given(words=WORDS, data=st.data(), limit=st.integers(min_value=1, max_value=90))
def test_property_a_cut_window_is_at_least_the_limit_minus_the_longest_word(
    words: list[str], data: st.DataObject, limit: int
) -> None:
    # One segment of single-space-separated words (no terminal punctuation), the keyword one word.
    index = data.draw(st.integers(min_value=0, max_value=len(words) - 1))
    raw = " ".join(words)
    start = sum(len(word) + 1 for word in words[:index])
    end = start + len(words[index])
    assume(end - start <= limit)
    segments = segments_of(raw, sha(raw))
    assume(not isinstance(segments, ContextFailure) and len(segments) == 1)
    assert not isinstance(segments, ContextFailure)

    result = cut_context(raw, segments, (start, end), limit)

    assert isinstance(result, KeywordContext)
    longest = max(len(word) for word in words)
    segment = segments[0]
    room = segment.end - segment.start
    assert len(result.text) <= limit
    assert len(result.text) >= min(room, limit - longest - 1)
    assert result.text == raw[result.start : result.end]
    assert not is_continuation(result.text[0])
    assert result.end == len(raw) or not is_continuation(raw[result.end])


@given(raw=TEXTS, data=st.data())
def test_property_a_span_that_fits_the_limit_inside_one_segment_always_gets_a_context(
    raw: str, data: st.DataObject
) -> None:
    assume(raw.strip())
    segments = segments_of(raw, sha(raw))
    assume(not isinstance(segments, ContextFailure) and len(segments) > 0)
    assert not isinstance(segments, ContextFailure)
    segment = data.draw(st.sampled_from(segments))
    start = data.draw(st.integers(min_value=segment.start, max_value=segment.end - 1))
    end = data.draw(st.integers(min_value=start + 1, max_value=segment.end))
    limit = data.draw(st.integers(min_value=end - start, max_value=end - start + 40))

    result = cut_context(raw, segments, (start, end), limit)

    assert isinstance(result, KeywordContext)
    assert result.start <= start and end <= result.end and len(result.text) <= limit

"""Prompt normalisation and mention windows (R3-CONCEPT-RETRIEVAL pre-mortem classes 1-2).

The plan is negation-blind (decisions 576, 577; ``concept-retrieval-v2``): no window is cut,
flagged or refused for a negation in any language. Authority over a negated mention comes after
the merged call.
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import concept_mentions as module
from image_correction.concept_mentions import (
    NO_MENTIONS,
    WINDOW_LIMIT_EXCEEDED,
    MentionPlan,
    MentionWindow,
    NormalizedQuery,
    normalize_query,
    trigram_fold,
    word_windows,
)

# Test-only vocabulary: Vietnamese, English, CJK, Thai and Hangul words, delimiters and
# invisible characters.
_WORDS = (
    "áo",
    "dài",
    "nón",
    "lá",
    "phở",
    "bò",
    "bánh",
    "bột",
    "lọc",
    "Hồ",
    "Gươm",
    "đỏ",
    "lady",
    "red",
    "café",
    "8k",
    "旗袍",
    "茶",
    "\N{THAI CHARACTER TO TAO}\N{THAI CHARACTER MAI TRI}\N{THAI CHARACTER MO MA}"
    "\N{THAI CHARACTER YO YAK}\N{THAI CHARACTER SARA AM}",
    "\N{HANGUL SYLLABLE HAN}\N{HANGUL SYLLABLE BOG}",
)
_SEPARATORS = (" ", " ", " ", ", ", ". ", "\n", " - ", "\N{FULLWIDTH COMMA}")
_IGNORABLES = (
    "\N{ZERO WIDTH SPACE}",
    "\N{ZERO WIDTH NON-JOINER}",
    "\N{ZERO WIDTH JOINER}",
    "\N{LEFT-TO-RIGHT MARK}",
    "\N{WORD JOINER}",
    "\N{ZERO WIDTH NO-BREAK SPACE}",
    "\N{SOFT HYPHEN}",
    "\N{COMBINING GRAPHEME JOINER}",
    "\N{VARIATION SELECTOR-16}",
    "\x00",
    "\x07",
)

prompts = st.lists(
    st.tuples(st.sampled_from(_WORDS), st.sampled_from(_SEPARATORS)), min_size=0, max_size=14
).map(lambda parts: "".join(word + separator for word, separator in parts))


def _plan(text: str, **overrides: object) -> MentionPlan:
    settings: dict[str, object] = {
        "max_words": 4,
        "max_unspaced_characters": 6,
        "max_windows": 256,
        "include_whole_prompt": True,
    }
    settings.update(overrides)
    return word_windows(normalize_query(text), **settings)  # type: ignore[arg-type]


def _texts(plan: MentionPlan) -> set[str]:
    return {window.text for window in plan.windows}


def test_the_plan_and_its_windows_carry_no_negation_field() -> None:
    assert set(MentionPlan.__dataclass_fields__) == {"query", "windows", "refusal", "segments"}
    assert set(MentionWindow.__dataclass_fields__) == {
        "start",
        "end",
        "text",
        "folded",
        "kind",
        "units",
    }
    assert set(NormalizedQuery.__dataclass_fields__) == {"text", "folded", "removed_characters"}


@given(st.text(max_size=40))
def test_normalisation_is_idempotent_and_nfc(value: str) -> None:
    once = normalize_query(value)
    assert normalize_query(once.text).text == once.text
    assert unicodedata.is_normalized("NFC", once.text)
    assert once.folded == trigram_fold(once.text)


@given(st.text(max_size=40))
def test_nfd_and_nfc_inputs_normalise_identically(value: str) -> None:
    assert normalize_query(unicodedata.normalize("NFD", value)) == normalize_query(
        unicodedata.normalize("NFC", value)
    )


@given(st.text(max_size=30), st.lists(st.tuples(st.integers(0, 30), st.sampled_from(_IGNORABLES))))
def test_invisible_characters_never_change_the_text(
    value: str, inserts: list[tuple[int, str]]
) -> None:
    noisy = value
    for position, character in inserts:
        index = min(position, len(noisy))
        noisy = noisy[:index] + character + noisy[index:]
    assert normalize_query(noisy).text == normalize_query(value).text
    assert not any(
        unicodedata.category(character) in {"Cf", "Cs"} for character in normalize_query(noisy).text
    )


def test_whitespace_controls_become_spaces_and_newline_stays() -> None:
    assert normalize_query("a\tb\rc\nd").text == "a b c\nd"
    assert normalize_query("a\N{ZERO WIDTH SPACE}b").removed_characters == 1


@given(st.text(max_size=30))
def test_trigram_fold_is_idempotent(value: str) -> None:
    assert trigram_fold(trigram_fold(value)) == trigram_fold(value)


@pytest.mark.parametrize(
    ("first", "second"),
    [("hoà", "hòa"), ("thuỷ", "thủy"), ("Đà Nẵng", "da nang"), ("BÁNH BỘT LỌC", "banh bot loc")],
)
def test_trigram_fold_unifies_vietnamese_spellings(first: str, second: str) -> None:
    assert trigram_fold(first) == trigram_fold(second)


@given(st.text(alphabet=st.characters(min_codepoint=0x0E01, max_codepoint=0x0E5B), max_size=20))
def test_trigram_fold_keeps_thai_marks(value: str) -> None:
    assert trigram_fold(value) == unicodedata.normalize("NFC", value.casefold())


def test_trigram_fold_drops_latin_marks_only() -> None:
    thai = "\N{THAI CHARACTER TO TAO}\N{THAI CHARACTER MAI THO}\N{THAI CHARACTER MO MA}"
    assert trigram_fold("İstanbul") == "istanbul"
    assert trigram_fold(thai) == thai


@given(prompts)
def test_windows_are_spans_of_one_clause_and_one_run(text: str) -> None:
    plan = _plan(text)
    normalized = plan.query.text
    for window in plan.windows:
        assert window.text == normalized[window.start : window.end]
        assert window.folded == trigram_fold(window.text)
        if window.kind == "whole":
            continue
        assert not any(character in module._CLAUSE_DELIMITERS for character in window.text)
        unspaced = [module._unspaced(character) for character in window.text if character.isalnum()]
        assert all(unspaced) or not any(unspaced)
        limit = 4 if window.kind == "words" else 6
        assert 1 <= window.units <= limit


def _units(plan: MentionPlan) -> set[tuple[int, int]]:
    """Every word or character unit of the prompt."""

    text = plan.query.text
    return {
        unit
        for start, end in module._clauses(text)
        for _, units in module._runs(text, start, end)
        for unit in units
    }


@given(prompts)
def test_every_unit_of_the_prompt_is_a_single_window(text: str) -> None:
    plan = _plan(text)
    if plan.refusal is not None:
        return
    singles = {(window.start, window.end) for window in plan.windows if window.units == 1}
    assert _units(plan) <= singles


@given(prompts, st.integers(1, 40))
def test_the_window_limit_refuses_and_never_truncates(text: str, limit: int) -> None:
    full = _plan(text, max_windows=10_000)
    capped = _plan(text, max_windows=limit)
    if len(full.windows) > limit:
        assert capped.windows == ()
        assert capped.refusal == WINDOW_LIMIT_EXCEEDED
    else:
        assert capped == full


@given(prompts, st.lists(st.tuples(st.integers(0, 60), st.sampled_from(_IGNORABLES))))
def test_plans_ignore_invisible_characters_and_decomposition(
    text: str, inserts: list[tuple[int, str]]
) -> None:
    noisy = unicodedata.normalize("NFD", text)
    for position, character in inserts:
        index = min(position, len(noisy))
        noisy = noisy[:index] + character + noisy[index:]
    clean, dirty = _plan(text), _plan(noisy)
    assert (dirty.query.text, dirty.query.folded) == (clean.query.text, clean.query.folded)
    assert (dirty.windows, dirty.refusal, dirty.segments) == (
        clean.windows,
        clean.refusal,
        clean.segments,
    )


def test_long_natural_prompt_fits_the_committed_window_limit() -> None:
    prompt = (
        "A highly detailed, cinematic 8k photograph of an elegant young Vietnamese woman "
        "wearing a traditional royal blue silk áo dài, walking gracefully through a blooming "
        "lotus garden in Hanoi during morning mist"
    )
    plan = _plan(prompt)
    assert plan.refusal is None
    assert "áo dài" in _texts(plan)
    assert len(plan.windows) <= 256


def test_mixed_scripts_window_per_run() -> None:
    plan = _plan("Một cô gái mặc 旗袍 và áo dài đi dạo cạnh Hồ Gươm")
    texts = _texts(plan)
    assert {"旗袍", "旗", "áo dài", "Hồ Gươm"} <= texts
    assert not any("旗" in text and "mặc" in text for text in texts - {plan.query.text})


def test_zero_width_characters_inside_a_name_are_removed() -> None:
    plan = _plan(
        "Chụp ảnh người phụ nữ mặc áo\N{ZERO WIDTH SPACE}\N{ZERO WIDTH NON-JOINER}dài"
        "\N{LEFT-TO-RIGHT MARK} lụa trắng"
    )
    assert plan.query.removed_characters == 3
    assert "áodài" in _texts(plan)


# Negation-blind plan: a negated phrase is windowed exactly like an affirmative one, in every
# language, so the retrieval stage never decides polarity (decisions 576, 577).
@pytest.mark.parametrize(
    ("prompt", "mentions"),
    [
        (
            "Người phụ nữ mặc váy dạ hội hiện đại, tuyệt đối không có áo dài, không đội nón lá",
            {"áo dài", "nón lá"},
        ),
        ("Cô gái đang mặc áo tứ thân truyền thống, không phải áo dài, tay cầm hoa sen", {"áo dài"}),
        ("Portrait of a young lady, completely without ao dai, sitting at a café", {"ao dai"}),
        ("Đám cưới miền Bắc xưa thì không thể thiếu áo dài và trầu cau", {"áo dài", "trầu cau"}),
        ("Bàn tiệc có 0 bát phở bò và 3 đĩa bánh cuốn", {"phở bò", "bánh cuốn"}),
        ("khong co non la", {"non la"}),
        ("着物を着ていない女性", {"着物"}),
        ("不要旗袍\N{FULLWIDTH COMMA}穿奥黛", {"旗袍", "奥黛"}),
        ("ไม่มี non la", {"non la"}),
        ("sin sombrero, con una gorra", {"sombrero", "gorra"}),
        ("áo dài removed", {"áo dài"}),
    ],
)
def test_a_negated_phrase_is_windowed_like_an_affirmative_one(
    prompt: str, mentions: set[str]
) -> None:
    plan = _plan(prompt)
    assert plan.refusal is None
    assert mentions <= _texts(plan)
    # No clause is dropped: every clause with a letter or digit is a segment.
    kept = [
        prompt_text
        for prompt_text in (plan.query.text[s:e] for s, e in module._clauses(plan.query.text))
        if any(character.isalnum() for character in prompt_text)
    ]
    assert [plan.query.text[s:e] for s, e in plan.segments] == [item.strip() for item in kept]


def test_a_prompt_made_only_of_a_negation_still_has_windows() -> None:
    plan = _plan("Áo dài thì không cần")
    assert plan.windows and plan.refusal is None
    assert "Áo dài" in _texts(plan)


def test_a_prompt_without_a_letter_or_digit_has_no_mention() -> None:
    plan = _plan("... !!! ,")
    assert plan.windows == () and plan.refusal == NO_MENTIONS


def test_scripts_without_spaces_and_hangul_are_windowed() -> None:
    japanese = "着物を着た女性"
    plan = _plan(japanese)
    assert plan.windows
    # Seven characters exceed the limit of 6, so the whole prompt is a window too.
    assert {window.kind for window in plan.windows} == {"characters", "whole"}
    korean_text = (
        "\N{HANGUL SYLLABLE HAN}\N{HANGUL SYLLABLE BOG}"
        " \N{HANGUL SYLLABLE IB}\N{HANGUL SYLLABLE EUN}"
    )
    korean = _plan(korean_text)
    assert {window.text for window in korean.windows} == {
        "\N{HANGUL SYLLABLE HAN}\N{HANGUL SYLLABLE BOG}",
        "\N{HANGUL SYLLABLE IB}\N{HANGUL SYLLABLE EUN}",
        korean_text,
    }
    assert {window.kind for window in korean.windows} == {"words"}


def test_whole_prompt_window_follows_the_setting() -> None:
    prompt = "áo dài đỏ, phố cổ Hà Nội"
    whole = [window for window in _plan(prompt).windows if window.kind == "whole"]
    assert [(window.text, window.units) for window in whole] == [(prompt, 7)]
    assert not any(
        window.kind == "whole" for window in _plan(prompt, include_whole_prompt=False).windows
    )
    # A negation does not remove the whole-prompt window.
    assert any(window.kind == "whole" for window in _plan("áo dài đỏ, không đội nón lá").windows)
    # A run within the limit already has a window equal to the prompt: no duplicate.
    assert {window.kind for window in _plan("áo dài đỏ trên").windows} == {"words"}
    assert {window.kind for window in _plan("水上木偶").windows} == {"characters"}
    # Longer than the limit, no window spans it, so the whole prompt is read too.
    long_words = [w for w in _plan("áo dài đỏ trên phố cổ").windows if w.kind == "whole"]
    assert [(w.text, w.units) for w in long_words] == [("áo dài đỏ trên phố cổ", 6)]
    long_chars = _plan("水上木偶戏表演吧").windows
    assert [w.units for w in long_chars if w.kind == "whole"] == [8]


_CUE_WORDS = ("không có", "without", "no", "not", "thiếu", "rather than", "0", "removed", "nhưng")


@given(prompts, st.sampled_from(_WORDS), st.sampled_from(_CUE_WORDS))
def test_a_negated_clause_adds_windows_and_removes_none(text: str, target: str, cue: str) -> None:
    """The object of any cue is a window, and the windows of the rest of the prompt stay."""

    base = _plan(text, max_windows=10_000)
    longer = _plan(text + "\n" + cue + " " + target, max_windows=10_000)
    assert longer.refusal is None
    spans = {(w.start, w.end) for w in base.windows if w.kind != "whole"}
    assert spans <= {(w.start, w.end) for w in longer.windows if w.kind != "whole"}
    negated = len(longer.query.text) - len(normalize_query(target).text)
    assert any(w.start >= negated and w.units == 1 for w in longer.windows)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("max_words", 0),
        ("max_words", True),
        ("max_unspaced_characters", -1),
        ("max_windows", 1.5),
        ("include_whole_prompt", 1),
    ],
)
def test_invalid_settings_are_refused(name: str, value: object) -> None:
    with pytest.raises(ValueError, match=name):
        _plan("áo dài", **{name: value})


def test_a_retired_negation_setting_is_a_type_error() -> None:
    for name in ("negation_scope", "unaccented_cue_spans", "uncovered_script_negation"):
        with pytest.raises(TypeError):
            _plan("áo dài", **{name: "phrase_v1"})


def test_non_string_prompt_is_refused() -> None:
    with pytest.raises(TypeError):
        normalize_query(b"ao dai")  # type: ignore[arg-type]


def _segments(plan: MentionPlan) -> list[str]:
    return [plan.query.text[start:end] for start, end in plan.segments]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("phở gà, không có phở bò", ["phở gà", "không có phở bò"]),
        ("a cake without sugar, near the window", ["a cake without sugar", "near the window"]),
        ("  a red bicycle  ", ["a red bicycle"]),
        ("!!! , phở", ["phở"]),
        ("không có phở bò", ["không có phở bò"]),
    ],
)
def test_segments_are_the_trimmed_clauses(text: str, expected: list[str]) -> None:
    assert _segments(_plan(text)) == expected


def test_a_refused_plan_keeps_no_segment() -> None:
    plan = _plan("phở bò nóng hổi", max_windows=1)
    assert plan.refusal == WINDOW_LIMIT_EXCEEDED and plan.segments == ()


@given(prompts)
def test_segments_are_trimmed_and_hold_every_part_window(text: str) -> None:
    plan = _plan(text)
    query = plan.query.text
    for start, end in plan.segments:
        segment = query[start:end]
        assert segment == segment.strip() and any(c.isalnum() for c in segment)
    for window in plan.windows:
        if window.kind != "whole":
            assert any(s <= window.start and window.end <= e for s, e in plan.segments)

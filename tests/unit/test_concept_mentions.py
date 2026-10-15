"""Prompt normalisation and mention windows (R3-CONCEPT-RETRIEVAL pre-mortem classes 1-2)."""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import concept_mentions as module
from image_correction import generation_keyword_gate as gate
from image_correction.concept_mentions import (
    NEGATED_SCOPE_EXCLUDED,
    NEGATION_UNVERIFIABLE_SCRIPT,
    NO_MENTIONS,
    WINDOW_LIMIT_EXCEEDED,
    MentionPlan,
    normalize_query,
    trigram_fold,
    word_windows,
)

# Test-only vocabulary: affirmative Vietnamese, English, CJK, Thai and Hangul words (no cue
# of the gate tables), delimiters and invisible characters.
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
    "\u0e15\u0e49\u0e21\u0e22\u0e33",
    "\ud55c\ubcf5",
)
_SEPARATORS = (" ", " ", " ", ", ", ". ", "\n", " - ", "\uff0c")
_IGNORABLES = (
    "\u200b",
    "\u200c",
    "\u200d",
    "\u200e",
    "\u2060",
    "\ufeff",
    "\u00ad",
    "\u034f",
    "\ufe0f",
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
        "uncovered_script_negation": "exclude",
    }
    settings.update(overrides)
    return word_windows(normalize_query(text), **settings)  # type: ignore[arg-type]


def _texts(plan: MentionPlan) -> set[str]:
    return {window.text for window in plan.windows}


def test_cue_coverage_mirrors_the_gate_tables() -> None:
    assert module._CUE_LATIN_RANGES == gate._LATIN_RANGES
    assert module._CUE_CJK_RANGE == gate._CJK_RANGE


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
    assert normalize_query("a\u200bb").removed_characters == 1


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
    assert trigram_fold("İstanbul") == "istanbul"
    assert trigram_fold("\u0e15\u0e49\u0e21") == "\u0e15\u0e49\u0e21"


@given(prompts)
def test_windows_are_spans_of_one_clause_and_one_run(text: str) -> None:
    plan = _plan(text, uncovered_script_negation="keep_flagged")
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
        for clause in plan.excluded:
            assert window.end <= clause.start or clause.end <= window.start


@given(prompts)
def test_every_unit_of_a_kept_clause_is_a_single_window(text: str) -> None:
    plan = _plan(text, uncovered_script_negation="keep_flagged")
    if plan.refusal is not None:
        return
    singles = {(window.start, window.end) for window in plan.windows if window.units == 1}
    for kind, units in (
        run
        for start, end in module._clauses(plan.query.text)
        if not any(clause.start == start for clause in plan.excluded)
        for run in module._runs(plan.query.text, start, end)
    ):
        assert kind in ("words", "characters")
        assert set(units) <= singles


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
    assert (dirty.windows, dirty.excluded, dirty.refusal) == (
        clean.windows,
        clean.excluded,
        clean.refusal,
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


def test_invisible_characters_cannot_split_a_negation_cue() -> None:
    plan = _plan("kh\u200bông có áo dài")
    assert plan.windows == ()
    assert [clause.reason for clause in plan.excluded] == [NEGATED_SCOPE_EXCLUDED]


def test_zero_width_characters_inside_a_name_are_removed() -> None:
    plan = _plan("Chụp ảnh người phụ nữ mặc áo\u200b\u200cdài\u200e lụa trắng")
    assert plan.query.removed_characters == 3
    assert "áodài" in _texts(plan)


def test_vietnamese_negated_clauses_yield_no_window() -> None:
    plan = _plan(
        "Người phụ nữ mặc váy dạ hội hiện đại, tuyệt đối không có áo dài, không đội nón lá"
    )
    assert plan.refusal is None
    assert not any("áo dài" in text or "nón lá" in text for text in _texts(plan))
    assert [clause.reason for clause in plan.excluded] == [NEGATED_SCOPE_EXCLUDED] * 2


def test_contrastive_negation_excludes_only_its_clause() -> None:
    plan = _plan("Cô gái đang mặc áo tứ thân truyền thống, không phải áo dài, tay cầm hoa sen")
    texts = _texts(plan)
    assert "áo tứ thân" in texts
    assert "hoa sen" in texts
    assert not any("dài" in text for text in texts)


def test_english_without_excludes_its_clause() -> None:
    plan = _plan(
        "Portrait of a young lady in casual jeans and t-shirt, completely without ao dai, "
        "sitting at a café"
    )
    assert not any("ao dai" in text for text in _texts(plan))
    assert "young lady" in _texts(plan)


def test_double_negation_is_excluded_as_documented_over_exclusion() -> None:
    plan = _plan("Đám cưới miền Bắc xưa thì không thể thiếu áo dài và trầu cau")
    assert plan.windows == ()
    assert plan.refusal == NO_MENTIONS


def test_zero_quantity_excludes_its_clause() -> None:
    plan = _plan("Bàn tiệc có 0 bát phở bò và 3 đĩa bánh cuốn")
    assert not any("phở bò" in text for text in _texts(plan))
    assert plan.refusal == NO_MENTIONS


def test_scripts_without_cue_lists_follow_the_profile() -> None:
    japanese = "着物を着た女性"
    excluded = _plan(japanese, uncovered_script_negation="exclude")
    assert excluded.windows == ()
    assert [clause.reason for clause in excluded.excluded] == [NEGATION_UNVERIFIABLE_SCRIPT]
    flagged = _plan(japanese, uncovered_script_negation="keep_flagged")
    assert flagged.windows and all(window.negation_unverifiable for window in flagged.windows)
    # Seven characters exceed the limit of 6, so the whole prompt is a window too.
    assert {window.kind for window in flagged.windows} == {"characters", "whole"}
    korean = _plan("\ud55c\ubcf5 \uc785\uc740", uncovered_script_negation="keep_flagged")
    assert {window.text for window in korean.windows} == {
        "\ud55c\ubcf5",
        "\uc785\uc740",
        "\ud55c\ubcf5 \uc785\uc740",
    }
    assert {window.kind for window in korean.windows} == {"words"}


def test_whole_prompt_window_needs_no_exclusion_and_the_setting() -> None:
    prompt = "áo dài đỏ, phố cổ Hà Nội"
    whole = [window for window in _plan(prompt).windows if window.kind == "whole"]
    assert [(window.text, window.units) for window in whole] == [(prompt, 7)]
    assert not any(
        window.kind == "whole" for window in _plan(prompt, include_whole_prompt=False).windows
    )
    assert not any(
        window.kind == "whole" for window in _plan("áo dài đỏ, không đội nón lá").windows
    )
    # A run within the limit already has a window equal to the prompt: no duplicate.
    assert {window.kind for window in _plan("áo dài đỏ trên").windows} == {"words"}
    assert {window.kind for window in _plan("水上木偶").windows} == {"characters"}
    # Longer than the limit, no window spans it, so the whole prompt is read too.
    long_words = [w for w in _plan("áo dài đỏ trên phố cổ").windows if w.kind == "whole"]
    assert [(w.text, w.units) for w in long_words] == [("áo dài đỏ trên phố cổ", 6)]
    long_chars = _plan("水上木偶戏表演吧").windows
    assert [w.units for w in long_chars if w.kind == "whole"] == [8]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("max_words", 0),
        ("max_words", True),
        ("max_unspaced_characters", -1),
        ("max_windows", 1.5),
        ("include_whole_prompt", 1),
        ("uncovered_script_negation", "ignore"),
    ],
)
def test_invalid_settings_are_refused(name: str, value: object) -> None:
    with pytest.raises(ValueError, match=name):
        _plan("áo dài", **{name: value})


def test_non_string_prompt_is_refused() -> None:
    with pytest.raises(TypeError):
        normalize_query(b"ao dai")  # type: ignore[arg-type]

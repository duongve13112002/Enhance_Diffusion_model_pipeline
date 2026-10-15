"""Prompt normalisation and mention windows (R3-CONCEPT-RETRIEVAL pre-mortem classes 1-2)."""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import concept_mentions as module
from image_correction import generation_keyword_gate as gate
from image_correction.concept_mentions import (
    AMBIGUOUS_UNACCENTED_CUE,
    AMBIGUOUS_WINDOW_LIMIT,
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
# under ``phrase_v1``; the gate reads "nón" as "non"), delimiters and invisible characters.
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
        "negation_scope": "phrase_v1",
        "unaccented_cue_spans": "exclude",
    }
    settings.update(overrides)
    return word_windows(normalize_query(text), **settings)  # type: ignore[arg-type]


def _texts(plan: MentionPlan) -> set[str]:
    return {window.text for window in plan.windows}


def test_cue_coverage_mirrors_the_gate_tables() -> None:
    assert module._CUE_LATIN_RANGES == gate._LATIN_RANGES
    assert module._CUE_CJK_RANGE == gate._CJK_RANGE
    assert module._VIETNAMESE_MARKED_CUES == gate._VIETNAMESE_ACCENTED
    assert module._MARKED_CUES == gate._ACCENTED_CUES
    # Every listed pair holds a marked cue syllable; every forward or adjacent word and the
    # kept plain cue is a table word or the skeleton of a marked one ("cam" of "cấm").
    for pair in module._NOT_CUE_PAIRS | module._PRIVATIVE_PAIRS:
        assert any(word in module._VIETNAMESE_MARKED_CUES for word in pair.split()), pair
    marked = {gate.skeleton_text(cue) for cue in module._MARKED_CUES}
    for word in module._FORWARD_CUES | module._ADJACENT_CUES | module._KEPT_PLAIN_CUES:
        assert gate.denial_cues(word) or word in marked, word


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


def _units_outside(plan: MentionPlan) -> set[tuple[int, int]]:
    """Every word or character unit of the prompt that no excluded span touches."""

    text = plan.query.text
    return {
        unit
        for start, end in module._clauses(text)
        for _, units in module._runs(text, start, end)
        for unit in units
        if not any(span.start < unit[1] and unit[0] < span.end for span in plan.excluded)
    }


@given(prompts)
def test_every_unit_outside_an_excluded_span_is_a_single_window(text: str) -> None:
    plan = _plan(text, uncovered_script_negation="keep_flagged")
    if plan.refusal is not None:
        return
    singles = {(window.start, window.end) for window in plan.windows if window.units == 1}
    assert _units_outside(plan) <= singles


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


# Measured refused positives of the tune set (step 19), each with mentions that must
# survive under ``phrase_v1`` and words no window may hold.
@pytest.mark.parametrize(
    ("prompt", "kept", "dropped"),
    [
        # D1: marked syllables are no skeleton hits ("bàn"→ban, "Nón"→non, "nô"→no).
        ("Thay đổi vật dụng trên bàn thành một Chiếc nồi cơm điện", {"nồi cơm điện"}, ()),
        ("Nón lá trên bàn", {"Nón lá", "bàn"}, ()),
        ("Tranh dân gian Đông Hồ vẽ cảnh nô đùa", {"Đông Hồ", "nô đùa"}, ()),
        # D2: unmarked homographs in a prompt written with marks.
        ("Chân dung cô gái cầm quả cà chua", {"Chân dung", "cà chua"}, ()),
        ("Cành hoa mai vàng ngày Tết", {"hoa mai"}, ()),
        # D4: compounds holding a cue syllable.
        ("Không gian ấm cúng với áo dài", {"Không gian", "áo dài"}, ()),
        ("Một thiếu nữ không đội nón lá, mặc áo dài", {"thiếu nữ", "áo dài"}, ("nón",)),
        ("Đĩa bún chả Hà Nội", {"bún chả"}, ()),
        ("tai nghe không dây màu đỏ", {"tai nghe", "màu đỏ"}, ("dây",)),
        # Whole words: a liftable cue inside a hyphen compound is no cue.
        ("a polyphonic free-reed wood-and-bamboo mouth organ", {"free-reed", "mouth organ"}, ()),
        ("a no-hat rule for the parade", {"rule", "parade"}, ("hat",)),
        # Scope: a preposed cue removes its phrase only.
        (
            "Chụp bức ảnh bữa ăn sáng chỉ có phở gà thanh ngọt hoàn toàn không có phở bò",
            {"phở gà"},
            ("bò",),
        ),
        (
            "Buc tranh nghe thuat ve Ao tu than hien len tuyet dep trong khong gian dam am",
            {"Ao tu than"},
            ("gian",),
        ),
        ("Áo dài trắng không chiết eo", {"Áo dài trắng"}, ("eo",)),
        ("a dress without overlapping buttons, with a red sash", {"dress", "red sash"}, ("butt",)),
        ("an ao dai with frog closures rather than buttons", {"frog closures"}, ("buttons",)),
        ("no scarf but a hat", {"a hat"}, ("scarf",)),
        ("Không đội nón lá nhưng mặc áo dài", {"áo dài"}, ("nón",)),
        ("a less crowded street in Hanoi", {"street in Hanoi"}, ("crowded",)),
        ("a cake free of sugar and milk", {"a cake"}, ("sugar", "milk")),
        ("不要旗袍\uff0c穿奥黛", {"奥黛"}, ("旗袍",)),
        # Kept cues: "khong" in a marked prompt (typo) and the slang "ko".
        ("Người phụ nữ khong đội nón lá", {"Người phụ nữ"}, ("nón",)),
        ("Cô gái ko đội nón", {"Cô gái"}, ("nón",)),
    ],
)
def test_phrase_scope_keeps_affirmative_mentions(
    prompt: str, kept: set[str], dropped: tuple[str, ...]
) -> None:
    texts = _texts(_plan(prompt))
    assert kept <= texts
    assert not any(word in text for word in dropped for text in texts)


@pytest.mark.parametrize(
    "prompt",
    [
        # Postposed and fail-closed forms remove the whole phrase.
        "Áo dài thì không cần",
        "có áo dài không",
        "a woman whose scarf is not red",
        "áo dài removed",
        "0 bát phở bò",
        "Đám cưới miền Bắc xưa thì không thể thiếu áo dài và trầu cau",
    ],
)
def test_phrase_scope_removes_postposed_negation(prompt: str) -> None:
    plan = _plan(prompt)
    assert plan.windows == ()
    assert plan.refusal == NO_MENTIONS


def test_clause_scope_keeps_the_previous_behaviour() -> None:
    # R3-GATE-ACCENT: marked "Nón"/"bàn" are no cues for the gate; the unmarked "Non"/"ban" are.
    assert _plan("Nón lá trên bàn", negation_scope="clause").windows
    clause = _plan("Non la tren ban", negation_scope="clause")
    assert clause.windows == ()
    assert [(span.start, span.end) for span in clause.excluded] == [(0, 15)]
    phrase = _plan("phở gà, không có phở bò", negation_scope="phrase_v1")
    assert [(span.start, span.end) for span in phrase.excluded] == [(8, 23)]


def test_a_contrast_word_inside_a_cue_is_no_phrase_boundary() -> None:
    text = "a cat but for the collar, a dog but a hat"
    prompt = module._Prompt.of(text, [(6, 13)])
    but = text.rindex("but")
    assert prompt.boundaries == ((24, 25), (but, but + 3))


def test_a_span_is_never_lifted_when_any_view_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    # Labelled test double: two views of one span disagree on liftability ("never" first).
    monkeypatch.setattr(module, "denial_cues", lambda text: ((8, 12, None), (8, 12, "free")))
    assert "sugar" not in " ".join(_texts(_plan("a sugar-free cake")))


def test_flagged_clauses_still_cut_their_negated_phrase() -> None:
    plan = _plan("ชุดไทย without hat", uncovered_script_negation="keep_flagged")
    assert not any("hat" in window.text for window in plan.windows)
    assert all(window.negation_unverifiable for window in plan.windows)
    assert "ชุด" in _texts(plan)


# Test-only: affirmative words the gate reads as cues and ``phrase_v1`` does not.
_FALSE_CUES = (
    "bàn",
    "bán",
    "bản",
    "nô",
    "Nón",
    "chua",
    "cho",
    "bo",
    "dung",
    "mai",
    "không gian",
    "thiếu nữ",
    "bún chả",
    "ra khỏi",
    "free-reed",
    "grille-less",
    "non-rigid",
)
false_cue_prompts = st.lists(
    st.tuples(st.sampled_from(_WORDS + _FALSE_CUES), st.sampled_from(_SEPARATORS)),
    min_size=1,
    max_size=10,
).map(lambda parts: "đỏ " + "".join(word + separator for word, separator in parts))


@given(false_cue_prompts)
def test_a_positive_prompt_without_cue_words_never_loses_a_mention(text: str) -> None:
    plan = _plan(text, uncovered_script_negation="keep_flagged")
    assert plan.excluded == ()
    singles = {(window.start, window.end) for window in plan.windows if window.units == 1}
    assert _units_outside(plan) <= singles


_CUE_WORDS = ("không có", "without", "no", "not", "thiếu", "rather than", "0", "removed", "nhưng")


@given(
    st.lists(
        st.tuples(st.sampled_from(_WORDS + _CUE_WORDS), st.sampled_from(_SEPARATORS)),
        max_size=12,
    ).map(lambda parts: "".join(word + separator for word, separator in parts))
)
def test_phrase_scope_never_reads_more_than_the_clause_scope_removes(text: str) -> None:
    def spans(plan: MentionPlan) -> set[tuple[int, int]]:
        return {(window.start, window.end) for window in plan.windows if window.kind != "whole"}

    clause = _plan(text, negation_scope="clause", max_windows=10_000)
    phrase = _plan(text, negation_scope="phrase_v1", max_windows=10_000)
    # Phrase scopes lie inside the clauses the clause scope excludes.
    assert spans(clause) <= spans(phrase)
    for span in phrase.excluded:
        assert any(span.start >= low and span.end <= high for low, high in _excluded(clause))


def _excluded(plan: MentionPlan) -> list[tuple[int, int]]:
    return [(span.start, span.end) for span in plan.excluded]


@given(prompts, st.sampled_from(_WORDS), st.sampled_from(("không có ", "without ", "no ")))
def test_the_object_of_a_preposed_cue_is_never_a_window(text: str, target: str, cue: str) -> None:
    prompt = text + "\n" + cue + target
    plan = _plan(prompt, uncovered_script_negation="keep_flagged", max_windows=10_000)
    negated = len(plan.query.text) - len(target)
    assert not any(window.end > negated for window in plan.windows)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("negation_scope", "sentence"),
        ("max_words", 0),
        ("max_words", True),
        ("max_unspaced_characters", -1),
        ("max_windows", 1.5),
        ("include_whole_prompt", 1),
        ("uncovered_script_negation", "ignore"),
        ("unaccented_cue_spans", "include"),
        ("unaccented_cue_spans", None),
    ],
)
def test_invalid_settings_are_refused(name: str, value: object) -> None:
    with pytest.raises(ValueError, match=name):
        _plan("áo dài", **{name: value})


def test_non_string_prompt_is_refused() -> None:
    with pytest.raises(TypeError):
        normalize_query(b"ao dai")  # type: ignore[arg-type]


def _segments(plan: MentionPlan) -> list[str]:
    return [plan.query.text[start:end] for start, end in plan.segments]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("phở gà, không có phở bò", ["phở gà"]),
        ("a cake without sugar, near the window", ["a cake", "near the window"]),
        ("  a red bicycle  ", ["a red bicycle"]),
        ("!!! , phở", ["phở"]),
        ("không có phở bò", []),
    ],
)
def test_segments_are_the_trimmed_kept_spans(text: str, expected: list[str]) -> None:
    assert _segments(_plan(text)) == expected


def test_a_refused_plan_keeps_no_segment() -> None:
    plan = _plan("phở bò nóng hổi", max_windows=1)
    assert plan.refusal == WINDOW_LIMIT_EXCEEDED and plan.segments == ()


@given(prompts)
def test_segments_avoid_exclusions_and_hold_every_part_window(text: str) -> None:
    plan = _plan(text)
    query = plan.query.text
    for start, end in plan.segments:
        segment = query[start:end]
        assert segment == segment.strip() and any(c.isalnum() for c in segment)
        assert not any(span.start < end and start < span.end for span in plan.excluded)
    for window in plan.windows:
        if window.kind != "whole":
            assert any(s <= window.start and window.end <= e for s, e in plan.segments)


# Rule 6: prompts typed without accents ("khong" may be "không" or a name part).

_UNACCENTED = ("ao", "dai", "non", "la", "pho", "red", "lady", "Mot", "Cot", "8k")
_UNACCENTED_CUES = ("khong co", "chua", "bo", "cho", "mai", "without", "no", "rather than")
unaccented_prompts = st.lists(
    st.tuples(
        st.sampled_from(_UNACCENTED + _UNACCENTED_CUES), st.sampled_from((" ", ", ", ". ", "\n"))
    ),
    min_size=1,
    max_size=10,
).map(lambda parts: "".join(word + separator for word, separator in parts))


def _base(plan: MentionPlan) -> tuple[object, ...]:
    return plan.windows, plan.excluded, plan.refusal, plan.segments


@given(unaccented_prompts, st.sampled_from((3, 40, 10_000)))
def test_flagged_cue_spans_only_add_windows(text: str, limit: int) -> None:
    excluded = _plan(text, max_windows=limit)
    flagged = _plan(text, max_windows=limit, unaccented_cue_spans="keep_flagged")
    assert _base(flagged) == _base(excluded)
    assert (excluded.ambiguous, excluded.ambiguous_windows) == ((), ())
    assert not any(window.negation_ambiguous for window in flagged.windows)
    reasons = {span.reason for span in flagged.ambiguous}
    assert reasons <= {AMBIGUOUS_UNACCENTED_CUE, AMBIGUOUS_WINDOW_LIMIT}
    if AMBIGUOUS_WINDOW_LIMIT in reasons:
        assert flagged.ambiguous_windows == ()
    else:
        assert len(flagged.windows) + len(flagged.ambiguous_windows) <= limit
    for span in flagged.ambiguous:
        # An ambiguous span is a negated scope that rule 6 re-reads, never new text.
        assert any(
            low.start <= span.start and span.end <= low.end and low.reason == NEGATED_SCOPE_EXCLUDED
            for low in flagged.excluded
        )
    for window in flagged.ambiguous_windows:
        assert window.negation_ambiguous and window.kind == "words"
        assert window.text == flagged.query.text[window.start : window.end]
        assert any(
            span.start <= window.start and window.end <= span.end for span in flagged.ambiguous
        )


@given(unaccented_prompts)
def test_a_prompt_with_any_mark_has_no_ambiguous_span(text: str) -> None:
    plan = _plan("đỏ " + text, unaccented_cue_spans="keep_flagged", max_windows=10_000)
    assert (plan.ambiguous, plan.ambiguous_windows) == ((), ())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("khong co non la", {"khong co non la", "non la", "non"}),
        ("Chua Mot Cot", {"Chua Mot Cot", "Mot Cot"}),
        ("bo ao dai, non la", {"bo ao dai", "ao dai", "non la"}),
        ("ao dai red, khong co non la", {"non la"}),
    ],
)
def test_unaccented_cue_scopes_become_flagged_windows(text: str, expected: set[str]) -> None:
    plan = _plan(text, unaccented_cue_spans="keep_flagged")
    assert expected <= {window.text for window in plan.ambiguous_windows}
    assert not expected & _texts(plan)
    assert {span.reason for span in plan.ambiguous} == {AMBIGUOUS_UNACCENTED_CUE}


@pytest.mark.parametrize(
    "text", ["không có nón lá", "áo dài, khong co non la", "a lady without non la"]
)
def test_marked_prompts_and_english_cues_stay_excluded(text: str) -> None:
    plan = _plan(text, unaccented_cue_spans="keep_flagged")
    assert (plan.ambiguous, plan.ambiguous_windows) == ((), ())
    assert "non la" not in _texts(plan) and "nón lá" not in _texts(plan)


def test_flagged_windows_that_overflow_the_limit_are_dropped_whole() -> None:
    plan = _plan("ao dai red, khong co non la", unaccented_cue_spans="keep_flagged", max_windows=8)
    assert plan.refusal is None and len(plan.windows) == 6
    assert plan.ambiguous_windows == ()
    assert {span.reason for span in plan.ambiguous} == {AMBIGUOUS_WINDOW_LIMIT}
    refused = _plan(
        "ao dai red, khong co non la", unaccented_cue_spans="keep_flagged", max_windows=5
    )
    assert refused.refusal == WINDOW_LIMIT_EXCEEDED and refused.ambiguous_windows == ()
    assert {span.reason for span in refused.ambiguous} == {AMBIGUOUS_WINDOW_LIMIT}


def test_flagged_cue_spans_need_the_phrase_scope() -> None:
    with pytest.raises(ValueError, match="unaccented_cue_spans"):
        _plan("khong co non la", negation_scope="clause", unaccented_cue_spans="keep_flagged")
    assert _plan("khong co non la", negation_scope="clause").ambiguous == ()

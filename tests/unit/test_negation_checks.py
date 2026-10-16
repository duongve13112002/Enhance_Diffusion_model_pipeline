"""CPU tests for the negation checks of added candidates: (a1) and (a2).

Attempt-1 tests from the pre-mortem catalogue (decision 130; task file "Pre-mortem
catalogue", ranks 1-18, 26 and 27; the (d) ranks 19-25 belong to part B). The restorer
outputs are hand-written strings (labelled doubles); no model runs.
"""

from __future__ import annotations

import unicodedata
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction.generation_keyword_gate as gate_tables
import image_correction.negation_checks as checks
from image_correction.concept_mentions import (
    VIETNAMESE_MARKED_CUES,
    normalize_query,
    trigram_fold,
    word_windows,
)
from image_correction.diacritics_restoration import RESTORATION_STATUSES, restoration_integrity
from image_correction.generation_keyword_gate import cue_skeletons

# Invisible or look-alike characters, built from code points so the source shows them.
_FULLWIDTH_ZERO = chr(0xFF10)
_CIRCUMFLEX = chr(0x302)  # combining, so "kho" + it is NFD "khô"
_CYRILLIC_O = chr(0x43E)
_ZWSP = chr(0x200B)
_THAI_NOT = "".join(map(chr, (0xE44, 0xE21, 0xE48)))


def _fullwidth(text: str) -> str:
    return "".join(chr(ord(c) + 0xFEE0) if c.isascii() and c.isalpha() else c for c in text)


def _plan(text: str, *, scope: str = "phrase_v1", flagged: bool = True) -> Any:
    return word_windows(
        normalize_query(text),
        max_words=4,
        max_unspaced_characters=4,
        max_windows=200,
        include_whole_prompt=True,
        uncovered_script_negation="exclude",
        negation_scope=scope,  # type: ignore[arg-type]
        # keep_flagged exists under phrase_v1 only.
        unaccented_cue_spans="keep_flagged" if flagged and scope == "phrase_v1" else "exclude",
    )


def _a1(text: str) -> str:
    return checks.structural_check(_plan(text))


def _a2(original: str, restored: str | None, status: str | None = "restored", **kw: Any) -> str:
    return checks.restored_check(
        _plan(original, **kw), status, None if restored is None else _plan(restored, **kw)
    )


# Rank 1 (U2) and the decoys of rank 2 (U3): an ASCII negator in a marked prompt.
_ASCII_NEGATORS = (
    "chang",
    "dung cho",
    "chua",
    "cha",
    "tru",
    "vang",
    "thieu",
    "ngoai",
    "mien",
    "khoi",
    "xoa",
    "cho",
    "dung",
    "cam",
    "tranh",
    "bo",
)


@pytest.mark.parametrize("negator", _ASCII_NEGATORS)
def test_a1_marked_prompt_with_unmarked_negator_is_not_passed(negator: str) -> None:
    assert _a1(f"phở tái {negator} hành") == "failed"
    assert _a1(f"pho tai {negator} hanh") == "failed"


@pytest.mark.parametrize("decoy", [" ư", " Hà Nội", " Đà Lạt", " Da Lat"])
def test_a1_a_marked_decoy_never_lifts_an_unmarked_negator(decoy: str) -> None:
    assert _a1("pho tai dung cho hanh" + decoy) == "failed"


# Rank 10 (U4): slang and abbreviated negators, marked or not.
@pytest.mark.parametrize(
    "negator",
    [
        *("hổng", "hông", "hong", "hem", "hk", "kh", "khg", "khog"),
        *("k", "kg", "deo", "đéo", "khum", "kô"),
    ],
)
def test_a1_slang_and_abbreviated_negators_fail(negator: str) -> None:
    assert _a1(f"pho tai {negator} hanh") == "failed"
    assert _a1(f"phở tái {negator} hành") == "failed"


# Rank 11 (U5): telex and VNI leftovers of the table cues, and doubled letters.
@pytest.mark.parametrize(
    "typed",
    [
        *("khoong", "kho6ng", "khonng", "ddung", "d9ung"),
        *("chuwa", "chu7a", "chawng", "ddungf", "tranhs"),
    ],
)
def test_a1_telex_and_vni_leftovers_of_table_cues_fail(typed: str) -> None:
    assert _a1(f"pho tai {typed} hanh") == "failed"
    assert _a1(f"phở tái {typed} hành") == "failed"


def test_every_generated_typed_form_fails_and_none_is_a_bare_skeleton() -> None:
    skeletons = {trigram_fold(cue) for cue in VIETNAMESE_MARKED_CUES}
    assert checks.TYPED_CUE_FORMS and not checks.TYPED_CUE_FORMS & skeletons
    for typed in sorted(checks.TYPED_CUE_FORMS):
        assert _a1(f"phở tái {typed} hành") == "failed", typed


# Rank 12 (N3): replacement and exceptive markers are negation of the replaced item.
@pytest.mark.parametrize(
    "text",
    [
        "mèo thay vì chó",
        "meo thay vi cho",
        "cat, hơn là chó",
        "a cat rather than a dog",
        "a cat instead of a dog",
        "cat in place of dog",
        "cat in lieu of dog",
        "swap the dog for a cat",
        "replace the dog with a cat",
        "kiêng hành",
        "thay áo bằng váy đỏ",
        "đổi áo thành váy",
    ],
)
def test_a1_replacement_and_exceptive_markers_fail(text: str) -> None:
    assert _a1(text) == "failed"


# Rank 13 (N9): negative compounds; a positive hyphen compound over-refuses (PM, Q5).
@pytest.mark.parametrize(
    "text",
    [
        "a non-alcoholic drink",
        "an alcohol-free bar",
        "a sugar-free cake",
        "a sugarfree cake",
        "a hatless man",
        "a free-reed organ",
    ],
)
def test_a1_negative_compounds_fail(text: str) -> None:
    assert _a1(text) == "failed"


def test_a1_a_never_lifted_cue_the_planner_read_as_a_syllable_fails() -> None:
    # "nò" (gate: keeps the cue "no"; not on the decision-385 word list) is lifted by rule D1;
    # (a1) requires it to be excluded. "nó" is the real word "it" since decision 385.
    assert _a1("nò cat") == "failed"
    assert _a1("nó cat") == "passed"


# Ranks 6 and 14 (N6, N7) for (a1): any negation anywhere fails the whole prompt.
@pytest.mark.parametrize(
    "text",
    ["phở tái hành, không", "phở tái hành thì không", "không hành, thêm hành lá, hành phi"],
)
def test_a1_postposed_and_mixed_negation_fails(text: str) -> None:
    for scope in ("phrase_v1", "clause"):
        assert checks.structural_check(_plan(text, scope=scope)) == "failed"


# Rank 26: regression guard of the rows that hold today (a later grammar change shows here).
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("phở tái không phải không có hành", "failed"),  # N1
        ("không chỉ phở mà còn bún", "failed"),  # N2
        ("not only a cat but also a dog", "failed"),
        ("0 dogs", "failed"),  # N4
        (_FULLWIDTH_ZERO * 2 + " dogs", "failed"),
        ("zero dogs", "failed"),
        ("none of them red", "failed"),
        ("10 dogs", "passed"),
        ("pho tai kho" + _CIRCUMFLEX + "ng hanh", "failed"),  # U1: NFD
        ("pho tai kh" + _CYRILLIC_O + "ng hanh", "failed"),  # Cyrillic o
        ("pho tai " + _fullwidth("khong") + " hanh", "failed"),
        ("pho tai kh0ng hanh", "failed"),
        ("pho tai kh" + _ZWSP + "ong hanh", "failed"),
        ("pho tai " + _THAI_NOT + " hanh", "failed"),  # U9
        ("phở tái 不要 hành", "failed"),
        ("去掉", "failed"),
        ("pho tai بدون hanh", "failed"),
        ("cat nono dog", "passed"),  # B3: whole words only
        ("phở bò Hà Nội", "passed"),
        ("phở bò trong không gian", "passed"),  # a listed marked non-cue pair
        ("bún chả", "passed"),  # no word follows the pair
        ("bún chả Hà Nội", "failed"),  # F3: a word follows a pair that ends in a cue
        ("a cat on a sofa", "passed"),
    ],
)
def test_a1_regression_guard(text: str, expected: str) -> None:
    assert _a1(text) == expected


# Rank 2 (property): appending a non-cue word never turns failed into passed.
_FAILED = (
    "pho tai dung cho hanh",
    "phở tái chang hành",
    "không có phở bò",
    "a cat without a hat",
    "khong co non la",
    "mèo thay vì chó",
    "a sugar-free cake",
    "nò cat",
)
_DECOYS = ("ư", "Hà Nội", "Đà Lạt", "phở", "bò", "đẹp", "cat", "red", "lá", "mũ", "ở", "trên")


@given(
    st.sampled_from(_FAILED),
    st.lists(st.sampled_from(_DECOYS), min_size=1, max_size=4),
    st.sampled_from([" ", ", ", ". "]),
)
def test_property_appending_a_non_cue_word_never_turns_failed_into_passed(
    base: str, decoys: list[str], joiner: str
) -> None:
    assert _a1(base) == "failed"
    assert _a1(joiner.join([base, *decoys])) == "failed"


# Rank 27 (property): every table cue and its orthographic variants never pass.
def _variants(cue: str) -> list[str]:
    stripped = trigram_fold(cue)
    return [
        cue,
        cue.upper(),
        stripped,
        stripped.upper(),
        unicodedata.normalize("NFD", cue),
        _fullwidth(stripped),
        stripped.replace("o", _CYRILLIC_O),
        stripped[:1] + _ZWSP + stripped[1:],
    ]


_CONTEXTS = ("phở tái {} hành", "pho tai {} hanh", "a cat {} a hat", "{} phở bò")


@given(
    st.sampled_from(sorted(VIETNAMESE_MARKED_CUES)), st.integers(0, 7), st.sampled_from(_CONTEXTS)
)
def test_property_every_table_cue_and_its_variants_never_pass(
    cue: str, variant: int, context: str
) -> None:
    assert _a1(context.format(_variants(cue)[variant])) == "failed"


# (a2): the restoration-based check for flagged_only and restored_only candidates.


# Rank 3 (R2): an English negator is never cleared by a restorer reading.
@pytest.mark.parametrize(
    ("original", "restored"),
    [
        ("no cat", "nó cat"),
        ("no cat", "nô cat"),
        ("no cat", "nơ cat"),
        ("a cat, not a dog", "a cat, nốt a dog"),
        ("a cat, non alcoholic drink", "a cat, nón alcoholic drink"),
        ("ban fireworks", "bàn fireworks"),
        ("a cat without a hat", "a cát without a hát"),
    ],
)
def test_a2_english_negator_is_never_cleared_by_a_restorer_reading(
    original: str, restored: str
) -> None:
    assert _a2(original, restored) == "failed"


# Rank 4 (R1) and PM answer 1: the never-cleared Vietnamese negators.
@pytest.mark.parametrize(
    ("original", "restored"),
    [
        ("khong co hanh", "khổng có hành"),
        ("khong co hanh", "khống có hành"),
        ("khong co hanh", "khỏng có hành"),
        ("khong co hanh", "không có hành"),
        ("pho ko hanh", "phở kô hành"),
        ("pho hok hanh", "phở hók hành"),
        ("pho chang hanh", "phở chàng hành"),
        ("pho dung hanh", "phở dùng hành"),
        ("pho cho hanh", "phở chó hành"),
        ("chua mot cot", "chùa một cột"),
        ("pho tai hem hanh", "phở tái hẻm hành"),
        ("pho tai hk hanh", "phở tái hk hành"),
        ("pho khoong hanh", "phở khoong hành"),
        ("pho khong gian", "phở không gian"),  # never cleared, even inside a listed pair
    ],
)
def test_a2_khong_and_the_never_cleared_negators_are_never_cleared(
    original: str, restored: str
) -> None:
    assert _a2(original, restored) == "failed"


def test_never_cleared_skeletons_have_no_positive_reading() -> None:
    assert not checks.NEVER_CLEARED & set(checks.POSITIVE_READINGS)
    assert {"khong", "ko", "hok", "chang", "dung", "cho", "chua", "no", "not", "non"} <= (
        checks.NEVER_CLEARED
    )
    for key, readings in checks.POSITIVE_READINGS.items():
        for reading in readings:
            # Every reading is a marked form of its key and passes (a1) in a neutral prompt.
            assert trigram_fold(reading) == key and reading != key
            assert _a1(f"phở {reading} đẹp") == "passed", reading


# Rank 5 (R4 + B5): only allowlisted positive readings clear a cue.
@pytest.mark.parametrize(
    ("original", "restored", "expected"),
    [
        ("pho bo", "phở bò", "passed"),
        ("bo ao dai", "bộ áo dài", "passed"),
        ("nhan vang", "nhẫn vàng", "passed"),
        ("bun cha ha noi", "bún chả hà nội", "failed"),  # decision 393: cha is never cleared
        ("vai thieu", "vải thiều", "passed"),
        ("hoa hong do", "hoa hồng đỏ", "passed"),
        ("co gai deo kinh", "cô gái đeo kính", "passed"),
        ("pho bo", "phở bỏ", "failed"),
        ("nhan vang", "nhẫn vắng", "failed"),
        ("pho tai cam hanh", "phở tái cấm hành", "failed"),  # R3: the restorer adds a cue
        ("pho tai tranh hanh", "phở tái tránh hành", "failed"),
        ("pho tai thieu hanh", "phở tái thiếu hành", "failed"),
        ("bun cha, khong hanh", "bún chả, không hành", "failed"),
    ],
)
def test_a2_clears_only_allowlisted_positive_readings(
    original: str, restored: str, expected: str
) -> None:
    assert _a2(original, restored) == expected


# Rank 6 (N6): a postposed negation after a comma blocks the prompt.
@pytest.mark.parametrize("scope", ["phrase_v1", "clause"])
@pytest.mark.parametrize(
    ("original", "restored"),
    [
        ("pho tai hanh, khong", "phở tái hành, không"),
        ("pho tai hanh thi khong", "phở tái hành thì không"),
    ],
)
def test_a2_postposed_negation_after_a_comma_blocks_the_mention(
    original: str, restored: str, scope: str
) -> None:
    assert _a2(original, restored, scope=scope) == "failed"


def test_a2_runs_a1_on_the_restored_plan_after_every_cue_is_cleared() -> None:
    # No cue token to map, but the restored plan cannot be proven negation-free (U9).
    assert _a2(f"pho bo {_THAI_NOT} hanh", f"phở bò {_THAI_NOT} hành") == "failed"
    assert _a2("pho bo, meo", "phở bò, mèo") == "passed"


# Rank 7 (R9) and rank 18 (R8): every status but "restored", or no row, is not_run.
@pytest.mark.parametrize("status", [s for s in RESTORATION_STATUSES if s != "restored"] + [None])
def test_a2_unchanged_missing_or_ineligible_restoration_is_not_run(status: str | None) -> None:
    assert _a2("pho bo", None, status) == "not_run"
    assert _a2("pho bo", "phở bò", status) == "not_run"


def test_a2_a_restored_status_without_a_restored_plan_is_not_run() -> None:
    assert _a2("pho bo", None, "restored") == "not_run"
    with pytest.raises(ValueError, match="status"):
        _a2("pho bo", "phở bò", "surprise")


# Rank 9 (B1) and rank 14 (N7): another plain mention never rescues a negated one.
@pytest.mark.parametrize(
    ("original", "restored"),
    [
        ("khong hanh, them hanh phi", "không hành, thêm hành phi"),
        ("khong hanh, them hanh la, hanh phi", "không hành, thêm hành lá, hành phi"),
    ],
)
def test_a2_a_negated_and_a_plain_mention_of_one_concept_is_failed(
    original: str, restored: str
) -> None:
    assert _a2(original, restored) == "failed"


# Rank 16 (U6): an ASCII cue the restorer left unmarked is unresolved.
@pytest.mark.parametrize(
    ("original", "restored"),
    [
        ("pho bo tai", "phở bo tái"),
        ("qua cam", "quả cam"),
    ],
)
def test_a2_ascii_cue_left_in_restored_text_is_not_run(original: str, restored: str) -> None:
    assert _a2(original, restored) == "not_run"


# Rank 17 (U7): integrity needs equal NFC length, so offsets map one to one.
@pytest.mark.parametrize(
    ("original", "restored"),
    [("strasse", "straße"), ("fish soup", "ﬁsh soup"), ("pho bo", "phở bò "), ("pho bo", "phởbò")],
)
def test_restoration_integrity_requires_equal_nfc_length(original: str, restored: str) -> None:
    assert not restoration_integrity(original, restored)
    assert _a2(original, restored) == "not_run"


def test_a2_a_changed_base_letter_is_not_run() -> None:
    assert _a2("pho bo", "phở bé") == "not_run"
    assert _a2("pho bo", "phở bò") == "passed"


# Property (a2): a prompt holding a never-cleared negator never passes, whatever marks the
# restorer adds; a changed letter is discarded.
# Combining grave, acute, tilde, hook, dot below, circumflex, breve and horn.
_MARKS = tuple(map(chr, (0x300, 0x301, 0x303, 0x309, 0x323, 0x302, 0x306, 0x31B)))


@given(
    st.lists(st.sampled_from(["pho", "bo", "hanh", "la", "non", "meo", "cat"]), max_size=3),
    st.sampled_from(
        ["khong", "ko", "hok", "chang", "dung", "cho", "chua", "no", "not", "non", "hem", "hk"]
    ),
    st.lists(st.sampled_from(["pho", "bo", "hanh", "la", "meo"]), max_size=3),
    st.data(),
)
def test_property_a_never_cleared_negator_never_passes_a2(
    before: list[str], negator: str, after: list[str], data: st.DataObject
) -> None:
    original = " ".join([*before, negator, *after])
    marked = "".join(
        character + (data.draw(st.sampled_from(("", *_MARKS))) if character.isalpha() else "")
        for character in original
    )
    restored = unicodedata.normalize("NFC", marked)
    assert _a2(original, restored) != "passed"


# Batch 6 part A fix 1. F3: a listed pair clears a gate cue only when the cue is the pair's
# first word or no word follows the pair; the real negation after the pair is not swallowed.
@pytest.mark.parametrize(
    "text",
    [
        "phở tái chân không có hành",
        "bát phở trên không có hành",
        "phở tái hàng không hành",
        "phở tái hàng không Việt Nam",  # accepted over-refusal (decision 393 family)
        "pho tai chan khong co hanh",  # the unmarked forms are no listed pair
        "pho tai hang khong hanh",
        "pho tai tren khong co hanh",
    ],
)
def test_a1_a_listed_pair_ending_in_a_cue_does_not_swallow_the_negation_after_it(
    text: str,
) -> None:
    assert _a1(text) == "failed"


@pytest.mark.parametrize("pair", ["hàng không", "trên không", "chân không", "bún chả"])
def test_a1_a_pair_with_no_word_after_it_still_clears(pair: str) -> None:
    assert _a1(f"phở tái {pair}") == "passed"
    assert _a1(f"phở tái {pair}.") == "passed"


@pytest.mark.parametrize(
    "text",
    [
        "phở bò trong không gian",
        "thiếu nữ mặc áo dài",
        "cung cấm thành đẹp",
        "không khí trong lành",
    ],
)
def test_a1_a_pair_whose_cue_is_its_first_word_still_clears(text: str) -> None:
    assert _a1(text) == "passed"


def test_a2_the_pair_rule_also_binds_the_restored_text() -> None:
    # "chan khong co hanh" restored to the pair "chân không" plus a following word.
    assert _a2("pho tai chan khong co hanh", "phở tái chân không có hành") == "failed"


# F4 (decision 393): cha is never cleared; chua, cho, tranh and cha never reach passed.
def test_cha_has_no_positive_reading_and_is_never_cleared() -> None:
    assert "cha" not in checks.POSITIVE_READINGS
    assert {"chua", "cho", "tranh", "cha"} <= checks.NEVER_CLEARED


@pytest.mark.parametrize("reading", ["chà", "chá", "chả", "chạ", "chã", "chả"])
def test_a2_cha_readings_never_pass(reading: str) -> None:
    assert _a2("pho tai cha hanh", f"phở tái {reading} hành") == "failed"
    assert _a2("pho tai cha", f"phở tái {reading}") == "failed"


@pytest.mark.parametrize(
    ("original", "restored"),
    [
        ("bun cha ha noi", "bún chả hà nội"),  # a listed restored pair does not clear cha
        ("pho tai tranh hanh", "phở tái tránh hành"),
        ("pho tai tranh hanh", "phở tái tranh hành"),
        ("buc tranh son dau", "bức tranh sơn dầu"),  # unchanged tranh is failed, not unresolved
        ("pho tai cho hanh", "phở tái chợ hành"),
        ("chua mot cot", "chùa một cột"),
    ],
)
def test_a2_the_decision_393_words_do_not_pass_by_reading_or_pair(
    original: str, restored: str
) -> None:
    assert _a2(original, restored) == "failed"


@given(
    st.sampled_from(["chua", "cho", "tranh", "cha"]),
    st.sampled_from(["", "bun ", "pho tai ", "ngon "]),
    st.sampled_from(["", " ca", " gio", " hanh", " thanh"]),
    st.data(),
)
def test_property_chua_cho_tranh_cha_never_pass_a2_through_any_reading(
    negator: str, before: str, after: str, data: st.DataObject
) -> None:
    original = f"{before}{negator}{after}"
    marked = "".join(
        character + (data.draw(st.sampled_from(("", *_MARKS))) if character.isalpha() else "")
        for character in original
    )
    assert _a2(original, unicodedata.normalize("NFC", marked)) != "passed"


# F2: the closed lists are extended to the reproduced leak classes. Each entry is a word of
# a source language list; real negation next to it still refuses.
_FRAMES = ("phở tái {} hành", "pho tai {} hanh", "a cat {} a hat", "{} phở bò", "mèo {} chó")


def _passes_in_no_frame(word: str) -> None:
    for frame in _FRAMES:
        for variant in (word, word.upper(), unicodedata.normalize("NFD", word)):
            assert _a1(frame.format(variant)) == "failed", (frame, variant)


# Unambiguous removal and exclusion forms (Vietnamese: huỷ/hủy cancel, dẹp clear away, bớt
# reduce, ngừng/ngưng stop, từ chối refuse, loại bỏ/loại trừ eliminate/exclude).
@pytest.mark.parametrize(
    "word",
    [
        *("hủy", "huỷ", "dẹp", "bớt", "ngừng", "ngưng", "từ chối", "loại bỏ", "loại trừ"),
        *("ngung", "tu choi", "loai bo", "loai tru"),
        # Content-sense words whose fit-row cost was measured small (marked spelling only).
        *("hết", "mất", "tắt", "thôi", "dừng", "ngăn", "gạt"),
    ],
)
def test_a1_vietnamese_removal_and_exclusion_forms_fail(word: str) -> None:
    _passes_in_no_frame(word)


# Left out on purpose (measured cost or content sense, see ``_MARKED_REMOVAL``): the plain
# spellings and "loại", "cắt", "dùng" alone are no cue; a real negation next to them refuses.
@pytest.mark.parametrize("word", ["loại", "cắt", "dùng", "cat", "mat", "het", "thoi"])
def test_a1_the_left_out_content_words_are_no_cue_but_a_negation_beside_them_refuses(
    word: str,
) -> None:
    assert _a1(f"phở tái {word} hành") == "passed"
    assert _a1(f"phở tái {word} không hành") == "failed"


@pytest.mark.parametrize(
    "word", ["wo", "w/o", "wthout", "with out", "barring", "nope", "nah", "w/out"]
)
def test_a1_english_removal_and_exclusion_forms_fail(word: str) -> None:
    _passes_in_no_frame(word)


@pytest.mark.parametrize(
    "text",
    [
        "a dog -hat",
        "-hat a dog",
        "a dog, -hat, -sofa",
        "a dog --hat",
        "a dog " + chr(0x2212) + "hat",  # minus sign
        "a dog " + chr(0x2013) + "hat",  # en dash
        "a dog " + chr(0x2011) + "hat",  # non-breaking hyphen
        "pho tai -hanh",
        "phở tái -hành",
    ],
)
def test_a1_a_leading_dash_word_is_a_negative_prompt_token(text: str) -> None:
    assert _a1(text) == "failed"


@pytest.mark.parametrize(
    "text",
    ["a well-known dog", "a dog - a cat", "a dog 5-10 years", "phở tái - bò", "a dog -", "a dog-"],
)
def test_a1_a_dash_that_is_no_negative_token_is_not_refused(text: str) -> None:
    assert _a1(text) == "passed"


# Edit and replacement markers (decision 393 counts "thay thế ... bằng" as negation).
@pytest.mark.parametrize(
    "text",
    [
        "change the hat to a cap",
        "changing a dog into a cat",
        "turn the dog into a cat",
        "turns a dog to a cat",
        "switch the dog to a cat",
        "switched the dog into a cat",
        "exchange the dog to a cat",
        "exchange the dog for a cat",
        "swop the dog for a cat",
        "swopped a dog for a cat",
        "thay áo thành váy",
        "thay ao thanh vay",
        "chuyển áo sang váy",
        "chuyển áo thành váy",
        "chuyen ao sang vay",
        "thay hành, bằng bún",
        "thay hành, thành bún",
        "thay hanh; bang bun",
        "đổi hành, thành bún",
        "change the hat, to a cap",
    ],
)
def test_a1_edit_and_replacement_markers_fail(text: str) -> None:
    assert _a1(text) == "failed"


# Glued typings: the table skeletons of four or more letters inside a word that is no
# Vietnamese syllable.
@pytest.mark.parametrize(
    "text",
    [
        "photaikhonghanh",
        "phởtáikhônghành",
        "PHOTAIKHONGHANH",
        "withoutadog",
        "photaithayvihanh",
        "photaichuahanh",
        "photaichanghanh",
        "pho tai khonghanh",
        "a cat neverahat",
    ],
)
def test_a1_glued_negators_fail(text: str) -> None:
    assert _a1(text) == "failed"
    assert _a1(unicodedata.normalize("NFD", text)) == "failed"


@pytest.mark.parametrize("text", ["photaihanh", "tieu chuan", "phở tái chuẩn", "hanoi pho"])
def test_a1_a_glued_word_check_leaves_plain_words_alone(text: str) -> None:
    assert _a1(text) == "passed"


# Batch 6 part B (review G1): the glued scan is generated from every gate-cue skeleton and
# every closed-list word of four or more letters, not from a hand list.
_GENERATED = sorted(
    {skeleton for skeleton in cue_skeletons() if len(skeleton) >= 4}
    | {"".join(run) for run in checks._REPLACEMENT_RUNS if len("".join(run)) >= 4}
    | {"".join(run) for run in checks._REMOVAL_RUNS if len("".join(run)) >= 4}
)


def test_the_glued_scan_holds_every_cue_skeleton_of_four_or_more_letters() -> None:
    # Every gate table feeds it: an English cue, a marked cue folded, a bigram joined.
    assert {"except", "ninguem", "otherthan", "nothing", "khong"} <= cue_skeletons()
    assert all(skeleton.isascii() and skeleton.isalpha() for skeleton in cue_skeletons())
    assert set(_GENERATED) <= checks._GLUED_SKELETONS
    assert all(len(skeleton) >= 4 for skeleton in checks._GLUED_SKELETONS)
    # The review's G1 members are inside it.
    assert {"except", "minus", "remove", "excluding", "missing", "instead", "replace"} <= set(
        checks._GLUED_SKELETONS
    )


def _table_skeletons(name: str) -> set[str]:
    """The ASCII-letter skeletons of four or more letters of one gate table, read from the
    table itself (not from ``cue_skeletons``, which is the function under test)."""

    table = getattr(gate_tables, name)
    if name == "_ACCENTED_CUES":
        words = {gate_tables.skeleton_text(cue).replace(" ", "") for cue in table}
    elif name == "_CUE_BIGRAMS":
        words = {"".join(bigram) for bigram in table}
    else:
        words = set(table)
    return {word for word in words if len(word) >= 4 and word.isascii() and word.isalpha()}


# Review F2: every gate table is named here, so dropping one from ``cue_skeletons`` fails.
@pytest.mark.parametrize(
    "table",
    [
        "_ENGLISH_NEGATION",
        "_LIFTABLE_CUES",
        "_ZERO_WORDS",
        "_FOREIGN_PLAIN",
        "_FOREIGN_NEVER_LIFTED",
        "_ACCENTED_CUES",
        "_CUE_BIGRAMS",
    ],
)
def test_the_glued_scan_holds_every_member_of_each_gate_table(table: str) -> None:
    members = _table_skeletons(table)
    assert members, table
    assert members <= checks._GLUED_SKELETONS, sorted(members - checks._GLUED_SKELETONS)
    assert members <= cue_skeletons(), sorted(members - cue_skeletons())


@pytest.mark.parametrize("skeleton", _GENERATED)
def test_a1_every_generated_glued_skeleton_fails_inside_a_glued_word(skeleton: str) -> None:
    assert _a1(f"a cat zq{skeleton}zq") == "failed"


@pytest.mark.parametrize(
    "text",
    [
        "a cat exceptadog",
        "a cat minusadog",
        "a cat removeadog",
        "a cat excludingadog",
        "a cat missingadog",
        "a cat insteadofadog",
        "a cat replacethedog",
        "pho tai thaythehanh",
        "a cat avoidingdogs",
    ],
)
def test_a1_the_review_g1_glued_forms_fail(text: str) -> None:
    assert _a1(text) == "failed"


# Mistoned khong: a marked token with the skeleton of khong refuses unless it is a real word
# (khổng: Confucius, giant; khống: fabricated).
@pytest.mark.parametrize("word", ["khỏng", "khóng", "khòng", "khõng", "khọng", "không", "khồng"])
def test_a1_a_mistoned_khong_fails(word: str) -> None:
    assert _a1(f"phở tái {word} hành") == "failed"
    assert _a1(unicodedata.normalize("NFD", f"phở tái {word} hành")) == "failed"


@pytest.mark.parametrize("text", ["con voi khổng lồ", "tin khống", "đức khổng tử"])
def test_a1_the_real_khong_words_still_pass(text: str) -> None:
    assert _a1(text) == "passed"
    assert _a1("không " + text) == "failed"  # a real negation next to it still refuses


@pytest.mark.parametrize(("plain", "marked"), [("huy", "hủy"), ("dep", "dẹp"), ("bot", "bớt")])
def test_a2_a_restorer_introduced_closed_list_word_fails(plain: str, marked: str) -> None:
    # The original word is no cue in its plain spelling; the restored text carries one.
    assert _a2(f"pho tai {plain} hanh", f"phở tái {marked} hành") == "failed"


@pytest.mark.parametrize(
    ("original", "restored"),
    [
        ("pho tai ngung hanh", "phở tái ngừng hành"),
        ("pho tai ngung hanh", "phở tái ngung hành"),
        ("pho tai tu choi hanh", "phở tái từ chối hành"),
        ("thay hanh thanh bun", "thay hành thành bún"),
        ("pho tai khonghanh", "phở tái khônghành"),
    ],
)
def test_a2_the_new_closed_list_words_of_the_original_never_pass(
    original: str, restored: str
) -> None:
    assert _a2(original, restored) != "passed"


_NEW_WORDS = (
    *("hủy", "huỷ", "dẹp", "bớt", "ngừng", "ngưng", "từ chối", "ngung", "tu choi"),
    *("hết", "mất", "tắt", "thôi", "dừng", "ngăn", "gạt"),
    *("wo", "wthout", "with out", "barring", "nope", "nah", "-hat", "khỏng", "khóng"),
    *("thay áo thành", "chuyển áo sang", "change a to", "turn a into", "photaikhonghanh"),
)


@given(
    st.sampled_from(_NEW_WORDS),
    st.sampled_from(_CONTEXTS),
    st.integers(0, 3),
    st.sampled_from([" ", ", ", ". "]),
)
def test_property_new_closed_list_words_never_pass_whatever_follows(
    word: str, context: str, variant: int, joiner: str
) -> None:
    text = context.format([word, word.upper(), unicodedata.normalize("NFD", word), word][variant])
    assert _a1(text) == "failed"
    assert _a1(joiner.join([text, "phở", "Hà Nội"])) == "failed"

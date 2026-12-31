# ruff: noqa: RUF001 (lookalike letters, digits and quotes are the fixtures under test)
"""Structural shape alone grants no authority; Reader 2 consumers are tested separately.

Numbers, compatibility glyphs and mixed scripts are data. These pure checks reject invisible
characters and malformed wire shapes; model-text receipt tests cover semantic promotion.
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_safety import (
    free_text_is_safe,
    subject_is_safe,
    transfer_text_is_safe,
)
from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT

# The 23 forms of the A1 F1 sweep, verbatim (non-ASCII as escapes). Those with a digit of any
# script, or an index the compiler reads, are refused; the words-only forms are limit L4.
A1_SWEEP_FORMS = (
    "image 2",
    "‹image2›",
    "ＩＭＡＧＥ ２",
    "image-2",
    "image (2)",
    "image: 2",
    "image_2",
    "<image_2>",
    "image⑴",
    "image no. 2",
    "image number 2",
    "photo 2",
    "pic 2",
    "input 2",
    "the second image",
    "the 2nd image",
    "image two",
    "IMAGE TWO",
    "İMAGE 2",
    "ımage 2",
    "іmage 2",
    "imagе 2",
    "i̇mage 2",
)
WORDS_ONLY_FORMS = ("the second image", "image two", "IMAGE TWO")


def test_the_a1_sweep_has_23_forms() -> None:
    assert len(A1_SWEEP_FORMS) == 23
    assert len(set(A1_SWEEP_FORMS)) == 23


@pytest.mark.parametrize("form", [form for form in A1_SWEEP_FORMS if form not in WORDS_ONLY_FORMS])
def test_image_like_text_is_data_until_reader_two_decides_its_meaning(form: str) -> None:
    assert free_text_is_safe(form)
    assert free_text_is_safe(f"match the colour of {form} exactly")
    assert free_text_is_safe(f"keep it\n{form}\nplease")


@pytest.mark.parametrize("form", WORDS_ONLY_FORMS)
def test_word_pointers_also_require_a_model_reading(form: str) -> None:
    # Limit L4: no word list decides this. The planner's ``image_index`` and
    # ``plain_noun_phrase`` fields are the only authority, so a user text no planner item
    # spans earns no automatic reference authority (``user_span_refusal``).
    assert free_text_is_safe(form)


@pytest.mark.parametrize(
    "text",
    [
        "red hat",
        "chapeau rouge",
        "mũ đỏ",
        "红色帽子",
        "красная шляпа",
        "قبعة حمراء",
        "Hut ohne Federn",
        "a cat, a lamp",
    ],
)
def test_a_one_script_text_without_a_number_is_safe_in_every_language(text: str) -> None:
    assert free_text_is_safe(text)


@pytest.mark.parametrize("digit", ["2", "٣", "२", "Ⅷ", "²", "½", "２", "๓"])
def test_numeric_characters_are_data_in_every_script(digit: str) -> None:
    assert free_text_is_safe(f"hat {digit}")
    assert free_text_is_safe(f"{digit}")


@pytest.mark.parametrize(
    "text",
    ["", "   ", "\n", "red​hat", "red‮hat", "red\x00hat"],
)
def test_a_blank_or_invisible_text_is_refused(text: str) -> None:
    assert not free_text_is_safe(text)


@pytest.mark.parametrize("text", ["red⠀hat", "⠀", "redㅤhat", "ﾠ"])
def test_a_blank_glyph_symbol_is_data_for_the_structural_gate(text: str) -> None:
    # ``eba0ce82`` (audit fix A1, Step 10 "remove the remaining assignment/glyph veto",
    # ``tasks/archive/closed-20261231/R3_AUDIT_FIX_A1_TASK.md:328-333``; decisions 628-630, 589):
    # the gate refuses only controls, format characters, surrogates and empty text; the braille
    # blank and the Hangul fillers (category So and Lo) are no longer vetoed by a hardcoded glyph
    # set. What such text means is Reader 2's reading, covered by the model-text receipt tests.
    assert free_text_is_safe(text)


def test_mixed_scripts_and_compatibility_glyphs_use_the_same_reader_contract() -> None:
    assert free_text_is_safe("red шляпа")
    assert free_text_is_safe("red 帽子")
    assert free_text_is_safe("ﬁsh")
    assert free_text_is_safe("шляпа")


@pytest.mark.parametrize("bad", [None, 3, b"red", ["red"]])
def test_a_non_string_is_never_safe(bad: object) -> None:
    assert not free_text_is_safe(bad)  # type: ignore[arg-type]
    assert not subject_is_safe(bad)  # type: ignore[arg-type]
    assert not transfer_text_is_safe(bad)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "subject",
    ["hat", "Hut ohne Federn", "O'Neil", "Anne-Marie", "mũ đỏ", "x" * MAX_REFERENCE_SUBJECT],
)
def test_a_letter_subject_is_safe(subject: str) -> None:
    assert subject_is_safe(subject)


@pytest.mark.parametrize(
    "subject",
    [
        "hat 2",
        "Landmark 81",
        "B52",
        "東京 101",
        "Tower ٢",
        "hat ２",
        "tower २",
        "gate ๓",
        "81",
        "2",
        unicodedata.normalize("NFC", "Phở 81"),
        unicodedata.normalize("NFD", "Phở 81"),
        unicodedata.normalize("NFD", "mũ ２"),
    ],
)
def test_a_subject_with_unicode_decimal_digits_is_safe(subject: str) -> None:
    assert subject_is_safe(subject)


@pytest.mark.parametrize("subject", ["fig Ⅷ", "hat ²", "hat ½", "image⑴"])
def test_a_subject_with_non_decimal_numeric_glyphs_is_not_safe(subject: str) -> None:
    assert not subject_is_safe(subject)


@pytest.mark.parametrize(
    "subject",
    [
        None,
        "",
        "   ",
        "\n",
        "hat.",
        "hat/cap",
        "hat:2",
        "<image2>",
        "hat_2",
        "hat(2)",
        "hat+2",
        "hat\n2",
        "hat\t2",
        "hat\r2",
        "hat\x002",
        "hat\u200b2",
        "hat\u202e2",
        "hat\u00a02",
        "hat\u28002",
        "x" * (MAX_REFERENCE_SUBJECT + 1),
    ],
)
def test_a_subject_with_punctuation_symbols_controls_blank_or_excess_length_is_not_safe(
    subject: str | None,
) -> None:
    assert not subject_is_safe(subject)


@pytest.mark.parametrize("text", ["warm tone", "ton chaud", "ấm áp", "暖色"])
def test_a_transfer_phrase_without_punctuation_or_number_is_safe(text: str) -> None:
    assert transfer_text_is_safe(text)


@pytest.mark.parametrize(
    "text",
    ["warm tone.", "warm; cool", "warm: cool", "what?", "<warm>", "a\nb", "a\tb"],
)
def test_a_transfer_phrase_with_punctuation_a_line_break_or_a_number_is_refused(
    text: str,
) -> None:
    assert not transfer_text_is_safe(text)


def test_a_transfer_phrase_beyond_the_subject_bound_is_refused() -> None:
    assert transfer_text_is_safe("x" * MAX_REFERENCE_SUBJECT)
    assert not transfer_text_is_safe("x" * (MAX_REFERENCE_SUBJECT + 1))


@given(
    st.text(alphabet=st.characters(categories=("Nd", "Nl", "No")), min_size=1, max_size=4),
    st.sampled_from(["red hat", "mũ đỏ", "红色帽子", "красная шляпа", ""]),
    st.integers(min_value=0, max_value=1),
)
def test_numbers_never_become_a_language_dependent_semantic_checker(
    digits: str, base: str, side: int
) -> None:
    text = f"{digits} {base}" if side else f"{base} {digits}"
    assert free_text_is_safe(text)


@given(
    st.text(alphabet=st.characters(categories=("Nd",)), min_size=1, max_size=4),
    st.sampled_from(["hat", "Landmark", "mũ đỏ", "Tower", "東京", "шляпа", ""]),
    st.integers(min_value=0, max_value=1),
)
def test_decimal_digits_never_require_language_specific_subject_rules(
    digits: str, base: str, side: int
) -> None:
    assert all(unicodedata.category(char) == "Nd" for char in digits)
    subject = f"{digits} {base}".strip() if side else f"{base} {digits}".strip()
    assert subject_is_safe(subject)
    assert subject_is_safe(unicodedata.normalize("NFC", subject))
    assert subject_is_safe(unicodedata.normalize("NFD", subject))

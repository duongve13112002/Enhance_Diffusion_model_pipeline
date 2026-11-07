# ruff: noqa: RUF001 (lookalike letters, digits and quotes are the fixtures under test)
"""R3-A3 structural prompt-safety check (invariant I3; decisions 576, 577, 589).

``auto_reference_safety`` reads no word, vocabulary or number table. Its invariant is
structural: an editor-bound variable text is non-blank, free of control, invisible and
compatibility characters, free of a numeric character of any script and of any image index the
prompt compiler reads, and written in at most one letter-script family. Whether a user text is
a plain thing name or points at an image is the planner's statement, tested in
``test_polarity_authority.py``. Pure functions only; no doubles are needed.
"""

from __future__ import annotations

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
def test_a_form_with_a_digit_or_an_index_is_refused_in_every_position(form: str) -> None:
    assert not free_text_is_safe(form)
    assert not free_text_is_safe(f"match the colour of {form} exactly")
    assert not free_text_is_safe(f"keep it\n{form}\nplease")


@pytest.mark.parametrize("form", WORDS_ONLY_FORMS)
def test_a_words_only_pointer_is_the_named_limit_l4_not_refused_here(form: str) -> None:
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
def test_a_numeric_character_of_any_script_is_refused(digit: str) -> None:
    assert not free_text_is_safe(f"hat {digit}")
    assert not free_text_is_safe(f"{digit}")


@pytest.mark.parametrize(
    "text",
    ["", "   ", "\n", "red​hat", "red‮hat", "red\x00hat", "red⠀hat", "ﬁsh"],
)
def test_a_blank_invisible_or_compatibility_text_is_refused(text: str) -> None:
    assert not free_text_is_safe(text)


def test_a_mixed_script_text_is_refused_and_a_single_script_is_not() -> None:
    assert not free_text_is_safe("red шляпа")
    assert not free_text_is_safe("red 帽子")
    assert free_text_is_safe("шляпа")


@pytest.mark.parametrize("bad", [None, 3, b"red", ["red"]])
def test_a_non_string_is_never_safe(bad: object) -> None:
    assert not free_text_is_safe(bad)  # type: ignore[arg-type]
    assert not subject_is_safe(bad)  # type: ignore[arg-type]
    assert not transfer_text_is_safe(bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("subject", ["hat", "Hut ohne Federn", "O'Neil", "Anne-Marie", "mũ đỏ"])
def test_a_letter_subject_is_safe(subject: str) -> None:
    assert subject_is_safe(subject)


@pytest.mark.parametrize(
    "subject", [None, "", "hat 2", "hat.", "hat/cap", "x" * (MAX_REFERENCE_SUBJECT + 1)]
)
def test_a_subject_with_a_digit_punctuation_or_excess_length_is_not_safe(
    subject: str | None,
) -> None:
    assert not subject_is_safe(subject)


@pytest.mark.parametrize("text", ["warm tone", "ton chaud", "ấm áp", "暖色"])
def test_a_transfer_phrase_without_punctuation_or_number_is_safe(text: str) -> None:
    assert transfer_text_is_safe(text)


@pytest.mark.parametrize(
    "text",
    ["warm tone.", "warm; cool", "warm: cool", "what?", "<warm>", "a\nb", "a\tb", "warm 2"],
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
def test_a_numeric_character_refuses_wherever_it_sits_and_whatever_the_language(
    digits: str, base: str, side: int
) -> None:
    text = f"{digits} {base}" if side else f"{base} {digits}"
    assert not free_text_is_safe(text)

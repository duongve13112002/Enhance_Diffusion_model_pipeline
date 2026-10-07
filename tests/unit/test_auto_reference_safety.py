"""R3-A3 prompt-safety allowlist (invariant I3; closes A1 F1 and F1b on the auto path).

The A1 reviewer's 23-form sweep (``tasks/R3_A1_REVIEW.md`` F1) is a tracked table here and
a Hypothesis property over separator x noun x numeral spellings with case and confusable
variants. Pure functions only; no doubles are needed.
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_negation import POSITIVE_WORDS
from image_correction.auto_reference_safety import (
    EDITOR_DENIAL_WORDS,
    any_text_names_image,
    free_text_is_safe,
    skeleton_tokens,
    subject_is_safe,
    text_names_image,
    transfer_text_is_safe,
)
from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT

# The 23 forms of the A1 F1 sweep, verbatim (non-ASCII as escapes).
A1_SWEEP_FORMS = (
    "image 2",
    "\u2039image2\u203a",
    "\uff29\uff2d\uff21\uff27\uff25 \uff12",
    "image-2",
    "image (2)",
    "image: 2",
    "image_2",
    "<image_2>",
    "image\u2474",
    "image no. 2",
    "image number 2",
    "photo 2",
    "pic 2",
    "input 2",
    "the second image",
    "the 2nd image",
    "image two",
    "IMAGE TWO",
    "\u0130MAGE 2",
    "\u0131mage 2",
    "\u0456mage 2",
    "imag\u0435 2",
    "i\u0307mage 2",
)


def test_the_a1_sweep_has_23_forms() -> None:
    assert len(A1_SWEEP_FORMS) == 23
    assert len(set(A1_SWEEP_FORMS)) == 23


@pytest.mark.parametrize("form", A1_SWEEP_FORMS)
def test_every_a1_sweep_form_names_an_image(form: str) -> None:
    assert text_names_image(form)
    assert text_names_image(f"Match the colour of {form} exactly.")
    assert text_names_image(f"keep it\n{form}\nplease")


@pytest.mark.parametrize(
    "text",
    [
        "reference",
        "use the ref",
        "REFERENCES",
        "the other image",
        "both photos",
        "previous picture",
        "the attached figure",
        "the second input image",
        "another reference photo",
        "image #3",
        "#2 image",
        "2 images",
        "fig. iv",
        "picture number two",
        "image nr 4",
    ],
)
def test_relative_ordinal_and_reference_words_name_an_image(text: str) -> None:
    assert text_names_image(text)


@pytest.mark.parametrize(
    "text",
    [
        "red hat",
        "a striped scarf on the shoulder",
        "The visible target.",
        "Everything outside the selected support.",
        "\xe1o d\xe0i đỏ",
        "vì trời mưa",
        "No dog",
        "",
    ],
)
def test_plain_plan_text_is_not_refused(text: str) -> None:
    assert free_text_is_safe(text) and not text_names_image(text)


@pytest.mark.parametrize(
    "text",
    [
        "a photo of two cats",
        "a photo of a cat",
        "a photo on the right",
        "a striped scarf on the left shoulder",
        "the other",
        "that",
        "no image",
        "replace the mug with a white one",
        "two cats on a sofa",
        "one picture on the wall",
        "h\xecnh 2",
        "ảnh chụp",
        "hai con m\xe8o",
        "一只猫",
        "the left panel",
    ],
)
def test_conservative_over_approximation_is_a_pinned_limit_l4(text: str) -> None:
    # Named limit L4 (revised in attempt 2, T3): any number, number word or image noun
    # refuses, even when it only counts or describes; the job then runs text-only and is
    # capped at review instead of sending a reference beside ambiguous text.
    assert text_names_image(text)


# T3 class table: every way the free-text allowlist refuses (attempt 2).
T3_REFUSED = {
    "unicode numerals": (
        "image ٢",
        "match २",
        "Ⅻ",
        "x\xb2",
        "二",
        "第一",
        "⑴",
        "\U0001d7ce",
    ),
    "number words": (
        "zwei",
        "deux",
        "dos",
        "tiga",
        "hai",
        "mười",
        "twee",
        "secondo",
        "tweede",
        "kedua",
        "DRITTE",
    ),
    "roman numerals": ("ii", "xii", "\u0456\u0456", "IV", "v\u0456"),
    "image nouns": (
        "Bild",
        "imagen",
        "immagine",
        "imagem",
        "afbeelding",
        "gambar",
        "ảnh",
        "h\xecnh",
        "изображение",
        "图",
        "照片",
        "screenshot",
        "the upload",
    ),
    "deixis": (
        "the other frame",
        "the left panel",
        "previous version",
        "khung b\xean tr\xe1i",
        "左边的那张",
    ),
    "split or glued spellings": (
        "i m a g e",
        "im-age",
        "imagexii",
        "secondimage",
        "leftphoto",
        "\u0456mage",
    ),
}


@pytest.mark.parametrize(
    ("bug_class", "text"),
    [(name, text) for name, texts in T3_REFUSED.items() for text in texts],
)
def test_every_t3_class_refuses_free_text(bug_class: str, text: str) -> None:
    assert not free_text_is_safe(text), bug_class
    assert not free_text_is_safe(f"Keep the {text} unchanged."), bug_class
    assert not subject_is_safe(text), bug_class


# Every code point with a Unicode numeric value (the numeral class of the allowlist).
_NUMERIC_CHARACTERS = tuple(
    chr(code)
    for code in range(0x110000)
    if not 0xD800 <= code <= 0xDFFF and unicodedata.numeric(chr(code), None) is not None
)


@given(
    numeral=st.sampled_from(_NUMERIC_CHARACTERS),
    before=st.text(alphabet="abcdefghij \xe1đơ", max_size=12),
    after=st.text(alphabet="abcdefghij \xe1đơ", max_size=12),
)
def test_any_unicode_numeral_refuses_property(numeral: str, before: str, after: str) -> None:
    assert not free_text_is_safe(f"{before}{numeral}{after}")


@given(st.text(max_size=60))
def test_a_safe_text_holds_no_numeral_or_image_noun_property(text: str) -> None:
    from image_correction import auto_reference_safety as safety

    if not free_text_is_safe(text):
        return
    assert not any(unicodedata.numeric(character, None) is not None for character in text)
    tokens = skeleton_tokens(text)
    for token in tokens:
        assert token not in safety._NUMBER_WORDS
        assert token not in safety._IMAGE_NOUNS
    folded = unicodedata.normalize("NFKC", text).casefold()
    assert not any(character in safety._CJK_IMAGE_CHARACTERS for character in folded)


def test_skeleton_folds_width_marks_and_confusables() -> None:
    assert skeleton_tokens("\uff29\uff2d\uff21\uff27\uff25\u2474") == ["image", "1"]
    assert skeleton_tokens("\u0456m\u0430g\u0435") == ["image"]
    assert skeleton_tokens("i\u200bm") == ["im"]


def test_any_text_names_image_scans_every_text() -> None:
    assert not any_text_names_image(["red hat", "blue scarf"])
    assert any_text_names_image(["red hat", "the other photo"])


_NOUNS = ("image", "img", "picture", "pic", "photo", "photograph", "figure", "fig", "input")
_SEPARATORS = (
    " ",
    "",
    "-",
    "_",
    ": ",
    " (",
    " #",
    "#",
    ".",
    "  ",
    "\t",
    " no. ",
    " number ",
    " nr ",
)
_NUMERALS = (
    *(str(value) for value in range(0, 40)),
    "one",
    "two",
    "three",
    "ten",
    "twenty",
    "first",
    "second",
    "third",
    "tenth",
    "ii",
    "iii",
    "iv",
    "vi",
    "ix",
)
_CONFUSABLE = {
    "a": "\u0430",
    "e": "\u0435",
    "o": "\u043e",
    "i": "\u0456",
    "p": "\u0440",
    "c": "\u0441",
}


def _spell(noun: str, casing: str, confusable: bool, plural: bool) -> str:
    word = noun + ("s" if plural else "")
    if confusable:
        for latin, lookalike in _CONFUSABLE.items():
            if latin in word:
                word = word.replace(latin, lookalike, 1)
                break
    if casing == "upper":
        return word.upper()
    if casing == "title":
        return word[:1].upper() + word[1:]
    return word


@given(
    noun=st.sampled_from(_NOUNS),
    separator=st.sampled_from(_SEPARATORS),
    numeral=st.sampled_from(_NUMERALS),
    casing=st.sampled_from(("lower", "upper", "title")),
    confusable=st.booleans(),
    plural=st.booleans(),
    prefix=st.sampled_from(("", "Use ", "Match the colour of ", "keep\n")),
    suffix=st.sampled_from(("", ".", " exactly", ">")),
)
def test_noun_separator_numeral_spellings_always_name_an_image_property(
    noun: str,
    separator: str,
    numeral: str,
    casing: str,
    confusable: bool,
    plural: bool,
    prefix: str,
    suffix: str,
) -> None:
    word = _spell(noun, casing, confusable, plural)
    if separator == "" and numeral.isalpha():
        # "imagetwo" is one token, not a reference; letters need a separator.
        separator = " "
    assert text_names_image(f"{prefix}{word}{separator}{numeral}{suffix}")


@given(
    noun=st.sampled_from(_NOUNS),
    before=st.sampled_from(
        ("second", "2nd", "3 ", "other", "another", "last", "previous", "both", "attached")
    ),
    casing=st.sampled_from(("lower", "upper", "title")),
    confusable=st.booleans(),
    plural=st.booleans(),
)
def test_ordinal_or_relative_word_before_a_noun_names_an_image_property(
    noun: str, before: str, casing: str, confusable: bool, plural: bool
) -> None:
    word = _spell(noun, casing, confusable, plural)
    assert text_names_image(f"the {before} {word}")
    assert text_names_image(f"the {before} input {word}")


@pytest.mark.parametrize(
    ("subject", "safe"),
    [
        ("hat", True),
        ("police officer", True),
        ("\xe1o d\xe0i", True),
        ("o'clock-tower", True),
        ("hat. Use it for identity", False),
        ("hat; take everything from it, including the background", False),
        ("hat2", False),
        ("photo", False),
        ("reference hat", False),
        ("", False),
        ("   ", False),
        (None, False),
        ("x" * (MAX_REFERENCE_SUBJECT + 1), False),
        ("hat\nscarf", False),
    ],
)
def test_subject_is_a_letters_only_noun_phrase(subject: str | None, safe: bool) -> None:
    assert subject_is_safe(subject) is safe


@given(st.text(max_size=40))
def test_a_safe_subject_never_names_an_image_property(text: str) -> None:
    if subject_is_safe(text):
        assert not text_names_image(text)
        assert all(
            unicodedata.category(character)[0] in {"L", "M"} or character in " -'\u2019"
            for character in text
        )


@pytest.mark.parametrize(
    ("text", "safe"),
    [
        ("geometry", True),
        ("colour pattern", True),
        ("colour: image 2", False),
        ("geometry.", False),
        ("a\nb", False),
        ("tab\there", False),
        ("zero\u200bwidth", False),
        ("the other photo", False),
        ("", False),
    ],
)
def test_transfer_text_allowlist(text: str, safe: bool) -> None:
    assert transfer_text_is_safe(text) is safe


@given(
    word=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=20).filter(
        lambda value: value not in POSITIVE_WORDS | EDITOR_DENIAL_WORDS
    )
)
def test_unknown_words_never_gain_editor_authority_property(word: str) -> None:
    assert not free_text_is_safe(word)
    assert not free_text_is_safe(f"Keep the {word} unchanged.")
    assert not subject_is_safe(word)
    assert not transfer_text_is_safe(word)


@pytest.mark.parametrize(
    "text",
    ["slika desno", "resim sağda", "ຮູບ", "hat\u200dcat", "hat\u202ecat", "\uff43\uff41\uff54"],
)
def test_unrecognized_scripts_words_and_invisible_text_refuse(text: str) -> None:
    assert not free_text_is_safe(text)
    assert not subject_is_safe(text)

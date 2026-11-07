# ruff: noqa: RUF001 (a fullwidth letter is the compatibility-form fixture under test)
"""Surface gate of open-vocabulary generation keywords (decisions 235, 576, 577).

Invariant under test (``generation_keyword_gate``): the gate reads surface properties only. A
text is admitted when it holds no control or invisible character, is not blank, is NFKC-stable,
fits the configured length and is written in exactly one configured script. It reads no word
of any language: polarity, image references and numbers are the model's statements and are
checked in ``polarity_authority`` (see ``test_polarity_authority.py``).
"""

from __future__ import annotations

from typing import Any

import pytest

from image_correction.generation_keyword_gate import (
    COMPATIBILITY_FORM,
    CONTROL_CHARACTER,
    EMPTY_TEXT,
    KEYWORD_SCRIPTS,
    SCRIPT_MIXED,
    SCRIPT_UNSUPPORTED,
    SUBJECT_CHARACTER,
    TEXT_TOO_LONG,
    KeywordGate,
    generation_subject_is_safe,
    generation_subject_refusal,
    has_invisible,
    keyword_refusal,
    surface_refusal,
)

GATE = KeywordGate(max_characters=40, scripts=frozenset({"latin", "cyrillic", "han", "arabic"}))


@pytest.mark.parametrize(
    "text",
    [
        "red hat",
        "chapeau rouge",
        "roter Hut",
        "mũ đỏ",
        "красная шляпа",
        "红色帽子",
        "قبعة حمراء",
        "a cat, no more words needed",
    ],
)
def test_a_single_script_text_passes_whatever_its_words(text: str) -> None:
    assert keyword_refusal([text], text, GATE) is None
    assert surface_refusal(text, GATE) is None


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("red​hat", CONTROL_CHARACTER),
        ("red‮hat", CONTROL_CHARACTER),
        ("red\x00hat", CONTROL_CHARACTER),
        ("red⠀hat", CONTROL_CHARACTER),
        ("redㅤhat", CONTROL_CHARACTER),
        ("redhat", CONTROL_CHARACTER),
        ("", EMPTY_TEXT),
        ("   ", EMPTY_TEXT),
        ("ｈat", COMPATIBILITY_FORM),
        ("ﬁsh", COMPATIBILITY_FORM),
        ("x" * 41, TEXT_TOO_LONG),
        ("12345", SCRIPT_UNSUPPORTED),
        ("កំពូល", SCRIPT_UNSUPPORTED),
        ("red шляпа", SCRIPT_MIXED),
        ("red 帽子", SCRIPT_MIXED),
    ],
)
def test_a_surface_defect_is_refused_with_its_named_code(text: str, code: str) -> None:
    assert keyword_refusal([text], text, GATE) == code


def test_the_length_limit_is_the_configured_value() -> None:
    assert keyword_refusal(["x" * 10], "x" * 10, KeywordGate(10, frozenset({"latin"}))) is None
    assert (
        keyword_refusal(["x" * 11], "x" * 11, KeywordGate(10, frozenset({"latin"})))
        == TEXT_TOO_LONG
    )
    assert keyword_refusal(["x" * 41], "x" * 41, KeywordGate(80, frozenset({"latin"}))) is None


def test_the_script_set_is_the_configured_value() -> None:
    latin_only = KeywordGate(40, frozenset({"latin"}))
    assert keyword_refusal(["шляпа"], "шляпа", latin_only) == SCRIPT_UNSUPPORTED
    assert keyword_refusal(["шляпа"], "шляпа", GATE) is None


def test_a_raw_span_with_an_invisible_character_refuses_a_clean_query() -> None:
    assert keyword_refusal(["red​hat"], "red hat", GATE) == CONTROL_CHARACTER


@pytest.mark.parametrize("bad", [None, 3, b"red", ["red"]])
def test_a_non_string_query_is_a_type_error(bad: Any) -> None:
    with pytest.raises(TypeError):
        keyword_refusal(["red"], bad, GATE)
    with pytest.raises(TypeError):
        surface_refusal(bad, GATE)


def test_raw_texts_must_be_a_sequence_of_strings() -> None:
    with pytest.raises(TypeError):
        keyword_refusal("red", "red", GATE)
    with pytest.raises(TypeError):
        keyword_refusal([1], "red", GATE)  # type: ignore[list-item]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_characters": 0, "scripts": frozenset({"latin"})},
        {"max_characters": True, "scripts": frozenset({"latin"})},
        {"max_characters": 5, "scripts": frozenset()},
        {"max_characters": 5, "scripts": {"latin"}},
        {"max_characters": 5, "scripts": frozenset({"klingon"})},
    ],
)
def test_an_invalid_gate_configuration_is_refused(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        KeywordGate(**kwargs)


def test_a_gate_over_every_admitted_script_is_valid() -> None:
    assert KeywordGate(5, frozenset(KEYWORD_SCRIPTS)).scripts == KEYWORD_SCRIPTS


def test_has_invisible_accepts_whitespace_and_letters() -> None:
    assert not has_invisible("a b\tc\nd")
    assert has_invisible("a​b")
    assert has_invisible("aㅤb")


@pytest.mark.parametrize("subject", ["hat", "Hut ohne Federn", "O'Neil", "Anne-Marie", "mũ đỏ"])
def test_a_plain_letter_subject_is_safe(subject: str) -> None:
    assert generation_subject_is_safe(subject)


@pytest.mark.parametrize(
    ("subject", "code"),
    [
        ("", EMPTY_TEXT),
        (None, EMPTY_TEXT),
        ("hat 2", SUBJECT_CHARACTER),
        ("hat.", SUBJECT_CHARACTER),
        ("hat/cap", SUBJECT_CHARACTER),
        ("hat​", SUBJECT_CHARACTER),
        ("x" * 500, TEXT_TOO_LONG),
    ],
)
def test_a_subject_with_a_non_letter_character_or_excess_length_is_refused(
    subject: Any, code: str
) -> None:
    assert generation_subject_refusal(subject) == code
    assert not generation_subject_is_safe(subject)

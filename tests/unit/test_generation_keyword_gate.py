"""Structural keyword bounds; model subjects are not classified by script or shape."""

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_keyword_gate import (
    CONTROL_CHARACTER,
    EMPTY_TEXT,
    TEXT_TOO_LONG,
    KeywordGate,
    generation_subject_is_safe,
    generation_subject_refusal,
    has_invisible,
    keyword_refusal,
    surface_refusal,
)

GATE = KeywordGate(max_characters=40)


@pytest.mark.parametrize(
    "text",
    [
        "red hat",
        "mũ đỏ",
        "красная шляпа",
        "红色帽子",
        "قبعة حمراء",
        "F-16 aircraft",
        "iPhone 15",
        "東京タワー tower",
        "\uff48at",
        "ﬁsh",
        "12345",
        "កំពូល",
        "red 帽子",
    ],
)
def test_model_proposals_are_not_vetoed_by_script_or_spelling(text: str) -> None:
    assert keyword_refusal([text], text, GATE) is None
    assert surface_refusal(text, GATE) is None
    assert generation_subject_is_safe(text)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("red\u200bhat", CONTROL_CHARACTER),
        ("red\u202ehat", CONTROL_CHARACTER),
        ("red\x00hat", CONTROL_CHARACTER),
        ("", EMPTY_TEXT),
        ("   ", EMPTY_TEXT),
        ("x" * 41, TEXT_TOO_LONG),
    ],
)
def test_structural_defects_are_refused(text: str, code: str) -> None:
    assert keyword_refusal([text], text, GATE) == code


def test_nondefault_length_controls_the_actual_gate() -> None:
    assert keyword_refusal(["x" * 10], "x" * 10, KeywordGate(10)) is None
    assert keyword_refusal(["x" * 11], "x" * 11, KeywordGate(10)) == TEXT_TOO_LONG
    assert keyword_refusal(["x" * 41], "x" * 41, KeywordGate(80)) is None


def test_raw_control_characters_cannot_be_hidden_by_a_clean_query() -> None:
    assert keyword_refusal(["red\u200bhat"], "red hat", GATE) == CONTROL_CHARACTER


@pytest.mark.parametrize("bad", [None, 3, b"red", ["red"]])
def test_nonstring_queries_are_refused(bad: Any) -> None:
    with pytest.raises(TypeError):
        keyword_refusal(["red"], bad, GATE)
    with pytest.raises(TypeError):
        surface_refusal(bad, GATE)


def test_raw_spans_must_be_a_sequence_of_strings() -> None:
    with pytest.raises(TypeError):
        keyword_refusal("red", "red", GATE)
    with pytest.raises(TypeError):
        keyword_refusal([1], "red", GATE)  # type: ignore[list-item]


@pytest.mark.parametrize("limit", [0, -1, True, 2.5])
def test_invalid_limits_are_refused(limit: Any) -> None:
    with pytest.raises(ValueError):
        KeywordGate(limit)


def test_missing_limit_and_retired_script_setting_are_refused() -> None:
    with pytest.raises(TypeError):
        KeywordGate()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        KeywordGate(40, scripts=frozenset({"latin"}))  # type: ignore[call-arg]


def test_whitespace_is_not_an_invisible_control() -> None:
    assert not has_invisible("a b\tc\nd")
    assert has_invisible("a\u200bb")


@pytest.mark.parametrize(
    "character", ["\ue000", "\U000f0000", "\u0378", "\u2800", "\u3164", "\ufe0f"]
)
def test_model_subject_is_not_vetoed_by_assignment_or_glyph_shape(character: str) -> None:
    subject = f"model subject {character}"
    assert keyword_refusal([subject], subject, GATE) is None
    assert generation_subject_refusal(subject) is None
    assert not has_invisible(subject)


@given(st.characters(exclude_categories=("Cc", "Cf", "Cs")))
def test_any_noncontrol_scalar_can_belong_to_a_model_subject(character: str) -> None:
    subject = f"subject {character}"
    assert keyword_refusal([subject], subject, GATE) is None
    assert generation_subject_refusal(subject) is None


@pytest.mark.parametrize(
    ("subject", "code"),
    [
        ("", EMPTY_TEXT),
        (None, EMPTY_TEXT),
        ("hat\u200b", CONTROL_CHARACTER),
        ("x" * 500, TEXT_TOO_LONG),
    ],
)
def test_subjects_obey_control_and_transport_bounds(subject: Any, code: str) -> None:
    assert generation_subject_refusal(subject) == code
    assert not generation_subject_is_safe(subject)

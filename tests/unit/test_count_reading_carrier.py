# ruff: noqa: RUF001
"""T-LANG-MODEL-FIRST G2: counts typed from the model's checked reading, not from words.

The text of every case below is data in several languages; the code under test reads none of it
(only decimal and Han numerals, by Unicode numeric value). Labelled double: the reply's
``(form, number)`` stands for the verifier's independent reading of the same requirement text.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.count_observation import (
    CountBound,
    CountDirection,
    count_check_status,
    digits_contradict,
    observe_count,
    reading_agrees,
    reading_change,
    reading_claim,
)
from image_correction.language_fields import CountReading
from image_correction.visual_verifier import VerificationCountReading, VerificationRequirementInput


def reading(basis: str = "total", value: int = 3, **extra: object) -> CountReading:
    fields: dict[str, object] = {
        "value_high": None,
        "unit": "single",
        "digit_bound": True,
        **extra,
    }
    return CountReading(basis=basis, value=value, **fields)  # type: ignore[arg-type]


_TEXTS = [
    "Có 3 con mèo",
    "桌上有3只猫",
    "Masada 3 kedi var",
    "На столе 3 кошки",
    "3 chats et 3 猫",
]


@pytest.mark.parametrize("text", _TEXTS)
def test_a_digit_bound_total_is_typed_when_the_reply_agrees(text: str) -> None:
    observation = observe_count(text, CountBound.EXACT, 3, 3, fields=True, reading=reading())
    assert observation.typed
    status = count_check_status(
        RequirementStatus.SATISFIED, text, observation, fields=True, reading=reading()
    )
    assert status is RequirementStatus.SATISFIED


@pytest.mark.parametrize("text", ["Có ba con mèo", "三只猫", "Üç kedi var", "Три кошки"])
def test_a_word_bound_total_needs_the_reply_and_stays_unverifiable_without_it(text: str) -> None:
    word = reading(digit_bound=False)
    agreed = observe_count(text, CountBound.EXACT, 3, 3, fields=True, reading=word)
    assert agreed.typed
    disagreed = observe_count(text, CountBound.EXACT, 4, 3, fields=True, reading=word)
    assert not disagreed.typed
    assert (
        count_check_status(RequirementStatus.SATISFIED, text, disagreed, fields=True, reading=word)
        is RequirementStatus.UNVERIFIABLE
    )


def test_no_reading_in_fields_mode_is_never_typed_and_never_read_from_words() -> None:
    for text in ("three cats", "Có 3 con mèo"):
        observation = observe_count(text, CountBound.EXACT, 3, 3, fields=True, reading=None)
        assert not observation.typed
        status = count_check_status(
            RequirementStatus.SATISFIED, text, observation, fields=True, reading=None
        )
        assert status is RequirementStatus.UNVERIFIABLE


@pytest.mark.parametrize("unit", ["pair", "dozen", "set", "group", "other"])
def test_a_non_single_unit_never_reads_as_a_total(unit: str) -> None:
    assert reading_claim(reading(unit=unit)) is None


@pytest.mark.parametrize("basis", ["added", "removed", "ordinal"])
def test_a_change_or_position_is_no_total(basis: str) -> None:
    assert reading_claim(reading(basis=basis)) is None


def test_changes_are_signed_and_only_for_single_things() -> None:
    assert reading_change(reading("added", 2)) == 2
    assert reading_change(reading("removed", 2)) == -2
    assert reading_change(reading("removed", 2, unit="pair")) is None
    assert reading_change(reading("total", 2)) is None
    assert reading_change(reading("added", 0)) is None


def test_a_digit_in_the_text_that_is_not_the_claim_demotes_whatever_the_script() -> None:
    claim = reading_claim(reading(value=3))
    assert claim is not None
    assert not digits_contradict("3 mèo", claim) and not digits_contradict("٣ قطط", claim)
    assert digits_contradict("3 mèo, 4 chó", claim) and digits_contradict("٤ قطط", claim)
    assert reading_agrees(reading(), "3 mèo, 4 chó", CountBound.EXACT, 3) is None


def test_a_range_never_types_a_single_number() -> None:
    ranged = reading("range", 2, value_high=4)
    assert reading_claim(ranged) is not None
    observation = observe_count("2-4 mèo", CountBound.AT_LEAST, 2, 3, fields=True, reading=ranged)
    assert not observation.typed


def test_a_relative_edit_uses_the_readings_change() -> None:
    observation = observe_count(
        "thêm hai con mèo",
        CountBound.RELATIVE,
        2,
        5,
        source=3,
        fields=True,
        reading=reading("added", 2, digit_bound=False),
    )
    assert observation.change == 2 and observation.typed
    wrong = observe_count(
        "thêm hai con mèo",
        CountBound.RELATIVE,
        2,
        5,
        source=3,
        fields=True,
        reading=reading("removed", 2, digit_bound=False),
    )
    assert wrong.change == -2 and wrong.direction is CountDirection.SURPLUS


@given(
    st.sampled_from(["total", "at_least", "at_most"]),
    st.integers(1, 50),
    st.sampled_from([CountBound.EXACT, CountBound.AT_LEAST, CountBound.AT_MOST]),
    st.integers(1, 50),
)
def test_property_typed_means_the_reply_form_and_number_are_the_readings(
    basis: str, value: int, form: CountBound, requested: int
) -> None:
    observation = observe_count(
        "x", form, requested, requested, fields=True, reading=reading(basis, value)
    )
    wanted = {"total": CountBound.EXACT, "at_least": CountBound.AT_LEAST}.get(
        basis, CountBound.AT_MOST
    )
    if observation.typed:
        assert form is wanted and requested == value


def test_the_wire_requires_fields_for_a_reading_and_a_count_row() -> None:
    wire = VerificationCountReading(basis="total", value=3, unit="single", digit_bound=True)
    ok = VerificationRequirementInput(
        requirement_id="r1",
        kind=RequirementKind.COUNT,
        text="3 cats",
        mandatory=True,
        count_text="3 cats",
        count_entities=("cats",),
        count_fields=True,
        count_reading=wire,
    )
    assert ok.count_reading is not None and ok.count_reading.as_reading().value == 3
    with pytest.raises(ValueError, match="count_fields"):
        VerificationRequirementInput(
            requirement_id="r1",
            kind=RequirementKind.COUNT,
            text="3 cats",
            mandatory=True,
            count_text="3 cats",
            count_entities=("cats",),
            count_reading=wire,
        )
    with pytest.raises(ValueError, match="count"):
        VerificationRequirementInput(
            requirement_id="r1",
            kind=RequirementKind.ENTITY,
            text="cats",
            mandatory=True,
            count_fields=True,
        )
    plain = VerificationRequirementInput(
        requirement_id="r1", kind=RequirementKind.ENTITY, text="cats", mandatory=True
    )
    assert "count_fields" not in plain.model_dump(mode="json")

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
    attested_change,
    attested_match,
    attested_total,
    count_check_status,
    digits_contradict,
    observe_count,
    reading_agrees,
    reading_change,
    reading_claim,
    target_read,
)
from image_correction.count_removal import _bindings
from image_correction.language_fields import CountReading, ledger_count_readings
from image_correction.requirement_ledger import (
    LanguageCountRecord,
    LanguageFieldsRecord,
    LanguageItemRecord,
    RequirementLedger,
)
from image_correction.visual_composition import _count_fields
from image_correction.visual_verifier import VerificationCountReading, VerificationRequirementInput
from tests.unit.test_language_fields_runtime import BASE_LEDGER


def reading(basis: str = "total", value: int = 3, **extra: object) -> CountReading:
    fields: dict[str, object] = {
        "value_high": None,
        "unit": "single",
        "digit_bound": True,
        **extra,
    }
    return CountReading(basis=basis, value=value, **fields)  # type: ignore[arg-type]


# Each text with the noun quote a planner reports for it: what the number counts is bound by quote.
_TEXTS = [
    ("Có 3 con mèo", "con mèo"),
    ("桌上有3只猫", "猫"),
    ("Masada 3 kedi var", "kedi"),
    ("На столе 3 кошки", "кошки"),
    ("3 chats et 3 猫", "猫"),
]


@pytest.mark.parametrize(("text", "noun"), _TEXTS)
def test_a_digit_bound_total_is_typed_when_the_reply_agrees(text: str, noun: str) -> None:
    counted = reading(noun=noun)
    observation = observe_count(text, CountBound.EXACT, 3, 3, fields=True, reading=counted)
    assert observation.typed
    status = count_check_status(
        RequirementStatus.SATISFIED, text, observation, fields=True, reading=counted
    )
    assert status is RequirementStatus.SATISFIED


@pytest.mark.parametrize(
    ("text", "noun"),
    [
        ("Có ba con mèo", "con mèo"),
        ("三只猫", "猫"),
        ("Üç kedi var", "kedi"),
        ("Три кошки", "кошки"),
    ],
)
def test_a_word_bound_total_needs_the_reply_and_stays_unverifiable_without_it(
    text: str, noun: str
) -> None:
    word = reading(digit_bound=False, noun=noun)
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
    ranged = reading("range", 2, value_high=4, noun="mèo")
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
        reading=reading("added", 2, digit_bound=False, noun="con mèo"),
    )
    assert observation.change == 2 and observation.typed
    wrong = observe_count(
        "thêm hai con mèo",
        CountBound.RELATIVE,
        2,
        5,
        source=3,
        fields=True,
        reading=reading("removed", 2, digit_bound=False, noun="con mèo"),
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
        "x", form, requested, requested, fields=True, reading=reading(basis, value, noun="x")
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


def _counted_ledger(
    spans: list[tuple[int, int]], items: list[tuple[int, int, int]]
) -> RequirementLedger:
    """BASE_LEDGER with COUNT requirements at ``spans`` and counted items (start, end, value)."""

    template = BASE_LEDGER.requirements[0]
    requirements = tuple(
        template.model_copy(
            update={
                "id": f"count-{index}",
                "kind": RequirementKind.COUNT,
                "source": template.source.model_copy(update={"start": start, "end": end}),
            }
        )
        for index, (start, end) in enumerate(spans)
    )
    record = LanguageFieldsRecord(
        max_quote_characters=64,
        items=tuple(
            LanguageItemRecord(
                item=index,
                segment=0,
                status="ok",
                count=LanguageCountRecord(
                    basis="total", value=value, unit="single", digit_bound=True, start=a, end=b
                ),
            )
            for index, (a, b, value) in enumerate(items)
        ),
        shapes=(),
    )
    return BASE_LEDGER.model_copy(update={"requirements": requirements, "language_fields": record})


def test_a_reading_binds_to_a_requirement_only_when_exactly_one_item_overlaps_it() -> None:
    one = _counted_ledger([(10, 20)], [(12, 18, 3), (30, 40, 9)])
    assert ledger_count_readings(one) == {"count-0": reading(value=3)}
    two = _counted_ledger([(10, 20)], [(12, 18, 3), (15, 25, 4)])
    assert ledger_count_readings(two) == {}
    none = _counted_ledger([(10, 20)], [(20, 25, 3), (0, 10, 4)])
    assert ledger_count_readings(none) == {}


def test_a_reading_is_never_bound_without_a_record_or_a_placed_requirement() -> None:
    placed = _counted_ledger([(10, 20)], [(12, 18, 3)])
    assert ledger_count_readings(placed.model_copy(update={"language_fields": None})) == {}
    unplaced = placed.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(
                    update={"source": item.source.model_copy(update={"start": None, "end": None})}
                )
                for item in placed.requirements
            )
        }
    )
    assert ledger_count_readings(unplaced) == {}
    # A counted removal is not a COUNT requirement; position alone binds its reading.
    entity = placed.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(update={"kind": RequirementKind.ENTITY})
                for item in placed.requirements
            )
        }
    )
    assert set(ledger_count_readings(entity)) == {"count-0"}


# ---- the edit side: a binding carries the reading, never the words -------------------------------

_REQUIREMENTS = [
    ("e1", "entity", "cats", ()),
    ("c1", "count", "thêm hai con mèo", ("e1",)),
]


def test_a_count_binding_reads_its_change_from_the_reading_only() -> None:
    added = reading("added", 2, digit_bound=False, noun="con mèo")
    bound = _bindings(_REQUIREMENTS, [], [], {"c1": added})["c1"]
    assert bound.fields and bound.reading == added and bound.source
    # The same words with no bound reading: still a fields binding, never read from the words.
    unread = _bindings(_REQUIREMENTS, [], [], {})["c1"]
    assert unread.fields and unread.reading is None and not unread.source
    # A plain total is no change: no SOURCE count is asked for.
    total = _bindings(_REQUIREMENTS, [], [], {"c1": reading()})["c1"]
    assert total.fields and total.reading is not None and not total.source


_REMOVAL_REQUIREMENTS = [("a1", "attribute", "retirer une tasse", ())]
_REMOVAL_REGIONS = [("r1", "count", "cup", 1, ("tasse",))]
_REMOVAL_EDITS = [("remove", ("r1",), ("a1",))]


def test_a_counted_removal_binds_when_the_reading_is_that_removal() -> None:
    removed = _bindings(
        _REMOVAL_REQUIREMENTS,
        _REMOVAL_REGIONS,
        _REMOVAL_EDITS,
        {"a1": reading("removed", 1, digit_bound=False, noun="tasse")},
    )
    assert removed["a1"].removed == 1 and removed["a1"].reading is not None
    for wrong in (
        reading("added", 1, noun="tasse"),
        reading("removed", 2, noun="tasse"),
        reading("total", 1, noun="tasse"),
    ):
        assert (
            _bindings(_REMOVAL_REQUIREMENTS, _REMOVAL_REGIONS, _REMOVAL_EDITS, {"a1": wrong}) == {}
        )
    assert _bindings(_REMOVAL_REQUIREMENTS, _REMOVAL_REGIONS, _REMOVAL_EDITS, {}) == {}


@pytest.mark.parametrize("quotes", [None, ("assiette",), ("tasse", "tasse")])
def test_an_english_removal_target_needs_the_record_of_the_counted_quote(
    quotes: tuple[str, ...] | None,
) -> None:
    # "cup" is the audit reply's English noun: only its record ties it to the planner's "tasse".
    regions = [("r1", "count", "cup", 1, quotes)]
    readings = {"a1": reading("removed", 1, digit_bound=False, noun="tasse")}
    assert _bindings(_REMOVAL_REQUIREMENTS, regions, _REMOVAL_EDITS, readings) == {}


def test_attestation_helpers_use_the_reading_with_fields() -> None:
    total = reading(value=3)
    bound = ("anything",)
    assert attested_total("anything", bound, fields=True, reading=total) == 3
    assert attested_total("anything", (), fields=True, reading=total) is None  # counts nothing
    assert attested_total("anything", bound, fields=True, reading=None) is None
    assert attested_total("anything", bound, fields=True, reading=reading("at_least", 3)) is None
    assert attested_total("anything", bound, fields=True, reading=reading(unit="pair")) is None
    assert target_read("x", "x", fields=True, reading=reading("added", 1))
    assert target_read("x", "x", fields=True, reading=total)
    assert not target_read("x", "y", fields=True, reading=total)
    assert not target_read("x", "x", fields=True, reading=reading("ordinal", 1))
    assert not target_read("x", "x", fields=True, reading=None)
    entities = ("mèo",)
    observation = observe_count(
        "3 mèo", CountBound.EXACT, 3, 3, entities, fields=True, reading=total
    )
    assert attested_match("3 mèo", observation, entities, fields=True, reading=total)
    assert not attested_match("3 mèo", observation, entities, fields=True, reading=None)
    added = reading("added", 2)
    relative = observe_count(
        "x", CountBound.RELATIVE, 2, 5, ("x",), source=3, fields=True, reading=added
    )
    assert attested_change("x", relative, ("x",), fields=True, reading=added) == 2
    assert attested_change("x", relative, ("x",), fields=True, reading=None) is None


def test_the_edit_verification_row_carries_the_checked_reading() -> None:
    bound = _bindings(_REQUIREMENTS, [], [], {"c1": reading("added", 2)})
    row = _count_fields(bound, {"c1": "thêm hai con mèo"}, "c1", "thêm hai con mèo")
    assert row["count_fields"] is True and row["count_reading"].as_reading().value == 2
    unread = _count_fields(_bindings(_REQUIREMENTS, [], [], {}), {"c1": "x"}, "c1", "x")
    assert unread["count_fields"] is True and "count_reading" not in unread

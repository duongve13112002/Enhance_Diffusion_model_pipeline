"""Decision 295 F1: count observation, the application comparison and the verifier wiring.

CPU only. Verifier replies are hand-written dictionaries or the labelled
``ScriptedTransport`` double; nothing here is live inference. The count is read from the planner's
checked reading (T-LANG-MODEL-FIRST G2k, decisions 576, 577): no test here reads a requirement's
words through a grammar, because ``src`` has none.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.count_observation import (
    ClaimKind,
    CountBound,
    CountDirection,
    CountObservation,
    attested_match,
    attested_total,
    change_of,
    compare_count,
    count_check_status,
    noun_without_numeral,
    observe_count,
    reading_agrees,
    reading_change,
    reading_claim,
)
from image_correction.generation_acceptance import build_generation_verification_request
from image_correction.language_fields import CountReading
from image_correction.observation_verify import (
    COUNT_REVISIONS,
    COUNT_SYSTEM_TEXT,
    GEN_COUNT_SYSTEM_TEXT,
    GEN_OBSERVATION_VERIFY_REVISION,
    OBSERVATION_VERIFY_REVISION,
    SOURCE_COUNT_SYSTEM_TEXT,
    STRUCTURAL_VERIFY_REVISION,
    VERIFY_SYSTEM_TEXT,
    ObservationVerifyError,
    assemble_generation_verification_payload,
    assemble_verification_payload,
    edit_revision,
    generation_revision,
    verification_schema,
)
from image_correction.verification_contracts import RequirementCheck
from tests.support.count_wire import typed_count_fields
from tests.support.field_readings import change_reading, total_reading
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    ScriptedTransport,
    count_ledger,
    generation_candidate,
    real_verifier,
    tags_ledger,
)

YES = "yes - clearly shown"
DIFFERENT = "no - shown but different"
UNCLEAR = "cannot tell - hidden or unclear"
_STATUS_RANK = {
    RequirementStatus.SATISFIED: 0,
    RequirementStatus.UNVERIFIABLE: 1,
    RequirementStatus.VIOLATED: 2,
}

counts = st.integers(min_value=0, max_value=COUNT_VALUE_MAX)
maybe_counts = st.none() | counts
any_ints = st.none() | st.integers(min_value=-5, max_value=COUNT_VALUE_MAX + 5)
bounds = st.sampled_from(list(CountBound))
answers = st.sampled_from(
    [RequirementStatus.SATISFIED, RequirementStatus.VIOLATED, RequirementStatus.UNVERIFIABLE]
)
# Test-only fixture texts of a count requirement; the reading is registered separately.
texts = st.sampled_from(
    [
        "5 apples",
        "three apples",
        "twenty one apples",
        "3-4 apples",
        "5 or 6 apples",
        "五 apples",
        "0 apples",
        "apples",
        "two dozen apples",
    ]
)


def _at_least(value: int) -> CountReading:
    return CountReading("at_least", value, None, "single", True, "apples")


def _at_most(value: int) -> CountReading:
    return CountReading("at_most", value, None, "single", True, "apples")


readings = st.one_of(
    st.none(),
    st.builds(total_reading, st.integers(0, 12)),
    st.builds(_at_least, st.integers(0, 12)),
    st.builds(_at_most, st.integers(0, 12)),
)


# --- the application comparison ----------------------------------------------------------


@pytest.mark.parametrize(
    ("bound", "requested", "observed", "expected"),
    [
        (CountBound.EXACT, 5, 7, (CountDirection.SURPLUS, 2)),
        (CountBound.EXACT, 5, 3, (CountDirection.DEFICIT, -2)),
        (CountBound.EXACT, 5, 5, (CountDirection.MATCH, 0)),
        (CountBound.AT_LEAST, 5, 9, (CountDirection.MATCH, 0)),
        (CountBound.AT_LEAST, 5, 4, (CountDirection.DEFICIT, -1)),
        (CountBound.AT_MOST, 5, 2, (CountDirection.MATCH, 0)),
        (CountBound.AT_MOST, 5, 6, (CountDirection.SURPLUS, 1)),
        (CountBound.EXACT, 0, 0, (CountDirection.MATCH, 0)),
        (CountBound.RELATIVE, 2, 2, (CountDirection.UNKNOWN, None)),
        (CountBound.UNQUANTIFIED, None, 3, (CountDirection.UNKNOWN, None)),
        (CountBound.EXACT, None, 3, (CountDirection.UNKNOWN, None)),
        (CountBound.EXACT, 3, None, (CountDirection.UNKNOWN, None)),
        (CountBound.EXACT, 3, COUNT_VALUE_MAX + 1, (CountDirection.UNKNOWN, None)),
        (CountBound.EXACT, -1, 3, (CountDirection.UNKNOWN, None)),
    ],
)
def test_compare_count_table(
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    expected: tuple[CountDirection, int | None],
) -> None:
    assert compare_count(bound, requested, observed) == expected


@given(bound=bounds, requested=any_ints, observed=any_ints)
def test_property_comparison_is_the_bound_and_never_matches_without_two_numbers(
    bound: CountBound, requested: int | None, observed: int | None
) -> None:
    direction, delta = compare_count(bound, requested, observed)
    in_range = all(
        value is not None and 0 <= value <= COUNT_VALUE_MAX for value in (requested, observed)
    )
    comparable = bound in {CountBound.EXACT, CountBound.AT_LEAST, CountBound.AT_MOST}
    if not (comparable and in_range):
        assert (direction, delta) == (CountDirection.UNKNOWN, None)
        return
    assert requested is not None and observed is not None
    holds = {
        CountBound.EXACT: observed == requested,
        CountBound.AT_LEAST: observed >= requested,
        CountBound.AT_MOST: observed <= requested,
    }[bound]
    assert (direction is CountDirection.MATCH) is holds
    if holds:
        assert delta == 0
    else:
        assert delta == observed - requested != 0
        assert direction is (CountDirection.SURPLUS if delta > 0 else CountDirection.DEFICIT)


# --- the planner's checked reading ----------------------------------------------------------


def test_the_reading_states_the_claim_and_the_change() -> None:
    assert reading_claim(total_reading(3)).kind is ClaimKind.EXACT  # type: ignore[union-attr]
    assert reading_claim(_at_least(2)).kind is ClaimKind.AT_LEAST  # type: ignore[union-attr]
    assert reading_claim(_at_most(2)).kind is ClaimKind.AT_MOST  # type: ignore[union-attr]
    # A pair, a dozen, a change, a zero or no reading is no total.
    assert reading_claim(CountReading("total", 2, None, "dozen", False)) is None
    assert reading_claim(change_reading(2)) is None
    assert reading_claim(total_reading(0)) is None
    assert reading_claim(None) is None
    assert reading_change(change_reading(2)) == 2
    assert reading_change(change_reading(-3)) == -3
    assert reading_change(total_reading(2)) is None
    assert reading_change(None) is None


@pytest.mark.parametrize(
    ("text", "entity", "bound", "requested", "reading", "typed"),
    [
        ("5 apples", "apples", CountBound.EXACT, 5, replace(total_reading(5), noun="apples"), True),
        # A number written as a word types through the reading and the reply's agreement.
        (
            "five apples",
            "apples",
            CountBound.EXACT,
            5,
            replace(total_reading(5, digit_bound=False), noun="apples"),
            True,
        ),
        ("5 apples", "apples", CountBound.EXACT, 4, total_reading(5), False),
        ("5 apples", "apples", CountBound.UNQUANTIFIED, None, total_reading(5), False),
        ("5 apples", "apples", CountBound.AT_MOST, 5, total_reading(5), False),
        ("at least 5 apples", "apples", CountBound.AT_LEAST, 5, _at_least(5), True),
        # Code executes the model fields; prose numerals never veto their reading.
        ("5 apples", "apples", CountBound.EXACT, 6, replace(total_reading(6), noun="apples"), True),
        (
            "1000 apples",
            "apples",
            CountBound.EXACT,
            999,
            replace(total_reading(999), noun="apples"),
            True,
        ),
        (
            "3-4 apples",
            "apples",
            CountBound.EXACT,
            3,
            replace(total_reading(3), noun="apples"),
            True,
        ),
        # A range is never typed; a dozen or a change is no total; no reading is no typing.
        (
            "3-4 apples",
            "apples",
            CountBound.AT_LEAST,
            3,
            CountReading("range", 3, 4, "single", True),
            False,
        ),
        (
            "2 dozen apples",
            "apples",
            CountBound.EXACT,
            2,
            CountReading("total", 2, None, "dozen", True),
            False,
        ),
        ("5 apples", "apples", CountBound.EXACT, 5, change_reading(5), False),
        ("5 apples", "apples", CountBound.EXACT, 5, None, False),
        ("5 apples", "apples", CountBound.RELATIVE, 5, total_reading(5), False),
        # I3: the counted noun must occur in the text.
        ("5 pears", "apples", CountBound.EXACT, 5, total_reading(5), False),
    ],
)
def test_typing_needs_the_reading_and_the_replys_agreement(
    text: str,
    entity: str,
    bound: CountBound,
    requested: int | None,
    reading: CountReading | None,
    typed: bool,
) -> None:
    observed = requested
    record = observe_count(
        text, bound, requested, observed, (entity,), fields=True, reading=reading
    )
    assert record.typed is typed
    # No noun evidence means no count authority, even if an execution label is present.
    assert not observe_count(
        text,
        bound,
        requested,
        observed,
        (entity,),
        fields=True,
        reading=None if reading is None else replace(reading, noun=None),
    ).typed
    # Without planner fields nothing is read from the words (the grammar is gone).
    assert not observe_count(text, bound, requested, observed, (entity,), reading=reading).typed
    if typed:
        assert reading_agrees(reading, text, bound, requested) is not None


@given(
    answer=answers,
    text=texts,
    entities=st.sampled_from([(), ("apples",), ("apples", "mugs")]),
    bound=bounds,
    requested=maybe_counts,
    observed=maybe_counts,
    reading=readings,
    fields=st.booleans(),
)
def test_property_the_count_reading_only_ever_demotes_a_satisfied_answer(
    answer: RequirementStatus,
    text: str,
    entities: tuple[str, ...],
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    reading: CountReading | None,
    fields: bool,
) -> None:
    observation = observe_count(
        text, bound, requested, observed, entities, fields=fields, reading=reading
    )
    status = count_check_status(answer, text, observation, entities, fields=fields, reading=reading)
    assert status in {answer, RequirementStatus.UNVERIFIABLE}
    assert _STATUS_RANK[status] >= _STATUS_RANK[answer]
    if status is RequirementStatus.SATISFIED:
        # A pass needs planner fields, a reading whose claim the reply agrees with, no
        # contradicting digit, a bound noun and an observed count the claim admits.
        claim = reading_agrees(reading, text, bound, requested)
        assert fields and claim is not None and observed is not None
        assert claim.admits(observed) and observation.direction is CountDirection.MATCH
    if attested_match(text, observation, entities, fields=fields, reading=reading):
        assert fields and observation.typed and observation.direction is CountDirection.MATCH
        total = attested_total(text, entities, fields=fields, reading=reading)
        assert bound is CountBound.EXACT and requested == observed == total


def test_attested_match_needs_a_typed_exact_match() -> None:
    entities = ("apples",)
    reading = replace(total_reading(2), noun="apples")

    def attests(observed: int, *, fields: bool = True, got: CountReading | None = reading) -> bool:
        record = observe_count(
            "2 apples", CountBound.EXACT, 2, observed, entities, fields=fields, reading=got
        )
        return attested_match("2 apples", record, entities, fields=fields, reading=got)

    assert attests(2)
    assert not attests(3)
    assert not attests(2, fields=False)
    assert not attests(2, got=None)
    # A lenient reading states no exact total, so it never attests.
    assert not attests(2, got=_at_least(2))
    assert not attested_match("2 apples", None, entities, fields=True, reading=reading)


def test_a_counted_noun_outside_the_bound_entity_never_attests() -> None:
    reading = total_reading(2)
    record = observe_count(
        "2 pears", CountBound.EXACT, 2, 2, ("apples",), fields=True, reading=reading
    )
    assert not record.typed
    assert not attested_match("2 pears", record, ("apples",), fields=True, reading=reading)
    assert attested_total("2 pears", ("apples",), fields=True, reading=reading) is None


def test_a_relative_change_comes_from_the_reading_only() -> None:
    reading = replace(change_reading(2), noun="cups")
    assert change_of("add two more cups", ("cups",), fields=True, reading=reading) == 2
    assert change_of("add two more cups", ("cups",), fields=False, reading=reading) is None
    assert change_of("add two more cups", ("cups",), fields=True, reading=None) is None
    assert change_of("add two more mugs", ("cups",), fields=True, reading=reading) is None


@pytest.mark.parametrize(
    ("text", "plain", "expected"),
    [
        ("cups", True, True),
        ("cups", None, False),
        ("cups", False, False),
        ("", True, False),
        ("cups 15", True, True),
        ("٣ cups", True, True),
        ("三杯", True, True),
    ],
)
def test_a_noun_phrase_uses_the_model_statement_even_for_numeric_names(
    text: str, plain: bool | None, expected: bool
) -> None:
    assert noun_without_numeral(text, plain_noun_phrase=plain) is expected


def _observation(**update: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "form": "exact",
        "requested": 5,
        "observed": 7,
        "typed": True,
        "direction": "surplus",
        "delta": 2,
    }
    values.update(update)
    return values


@pytest.mark.parametrize(
    "update",
    [
        {"direction": "match", "delta": 0},
        {"delta": 3},
        {"direction": "deficit", "delta": -2},
        {"typed": True, "form": "unquantified", "requested": None, "direction": "unknown"},
        {"observed": True},
        {"observed": 7.0},
        {"observed": "7"},
        {"requested": COUNT_VALUE_MAX + 1},
        {"observed": -1},
        {"typed": 1},
        {"extra": "field"},
    ],
)
def test_a_forged_or_malformed_observation_is_refused(update: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CountObservation.model_validate(_observation(**update))


def test_the_observation_round_trips_through_json() -> None:
    observation = observe_count(
        "5 foxes",
        CountBound.EXACT,
        5,
        7,
        ("foxes",),
        fields=True,
        reading=replace(total_reading(5), noun="foxes"),
    )
    dumped = observation.model_dump(mode="json")
    assert dumped == _observation()
    assert CountObservation.model_validate(dumped) == observation


def test_a_check_cannot_pass_a_surplus_or_an_uncounted_reading() -> None:
    def check(status: str, observation: dict[str, Any]) -> RequirementCheck:
        return RequirementCheck.model_validate(
            {"requirement_id": "req_a", "status": status, "evidence": "e", "count": observation}
        )

    with pytest.raises(ValidationError, match="count"):
        check("satisfied", _observation())
    unknown = _observation(observed=None, direction="unknown", delta=None)
    with pytest.raises(ValidationError, match="count"):
        check("satisfied", unknown)
    # F-01: a comparable form with no number compares as unknown and cannot be satisfied.
    unstated = _observation(
        requested=None, observed=3, typed=False, direction="unknown", delta=None
    )
    with pytest.raises(ValidationError, match="count"):
        check("satisfied", unstated)
    unquantified = {**unstated, "form": "unquantified"}
    assert check("satisfied", unquantified).count is not None
    assert check("violated", _observation()).count is not None
    assert check("unverifiable", unknown).count is not None
    plain = RequirementCheck.model_validate(
        {"requirement_id": "req_a", "status": "satisfied", "evidence": "e"}
    )
    assert "count" not in plain.model_dump(mode="json")


# --- schema, revisions and assembly ------------------------------------------------------

_COUNT_ROWS = (
    ("req_a", "a fox", True, True, RequirementKind.ENTITY),
    ("req_b", "5 foxes", True, True, RequirementKind.COUNT),
)


def _rows(rows: tuple[tuple[str, str, bool, bool, RequirementKind], ...]) -> Any:
    return tuple((text, applicable, kind) for _, text, _, applicable, kind in rows)


def _reply(**count: Any) -> dict[str, Any]:
    item = {"requirement": "5 foxes", "evidence": "Seven foxes are visible.", "counted": 5}
    item.update(count)
    item = typed_count_fields(item)
    return {
        "r0": {"requirement": "a fox", "evidence": "A fox is visible.", "answer": YES},
        "r1": item,
        "other": {"evidence": "Nothing else.", "answer": "no other damage"},
    }


# The COUNT row is bound to the counted noun, and the planner's reading of it is total 5 (I3).
_COUNT_ENTITIES = {"req_b": ("foxes",)}
_COUNT_READINGS = {"req_b": replace(total_reading(5), noun="foxes")}


def _assemble(
    reply: dict[str, Any], *, generation: bool = False, bound: bool = True, read: bool = True
) -> dict[str, Any]:
    entities = _COUNT_ENTITIES if bound else None
    fielded = _COUNT_READINGS if read else None
    if generation:
        return assemble_generation_verification_payload(
            reply, requirements=_COUNT_ROWS, count_entities=entities, count_readings=fielded
        )
    return assemble_verification_payload(
        reply,
        requirements=_COUNT_ROWS,
        preservation_goals=(),
        count_entities=entities,
        count_readings=fielded,
    )


def test_count_items_carry_only_what_the_verifier_counted() -> None:
    edit = verification_schema(_rows(_COUNT_ROWS), ())["properties"]
    generation = verification_schema(_rows(_COUNT_ROWS), (), generation=True)["properties"]
    # Decision 940: no requested form, no requested number and no answer on a count item.
    assert edit["r1"]["required"] == ["requirement", "evidence", "counted", "count_status"]
    assert generation["r1"] == edit["r1"]
    assert set(edit["r0"]["properties"]) == {"requirement", "evidence", "answer"}
    with pytest.raises(ObservationVerifyError, match="SOURCE"):
        verification_schema(_rows(_COUNT_ROWS), (), generation=True, sources=frozenset({1}))


def test_only_a_call_that_asks_a_count_changes_revision() -> None:
    plain = (("a fox", True, RequirementKind.ENTITY),)
    skipped = (*plain, ("5", False, RequirementKind.COUNT))
    for rows in (plain, skipped):
        assert edit_revision(rows, structural=False) == OBSERVATION_VERIFY_REVISION
        assert edit_revision(rows, structural=True) == STRUCTURAL_VERIFY_REVISION
        assert generation_revision(rows) == GEN_OBSERVATION_VERIFY_REVISION
    counted = _rows(_COUNT_ROWS)
    # Decision 940: the blind count protocol is V12-V15 / GEN V04; V08-V11 / GEN V03 are retired.
    assert edit_revision(counted, structural=False) == "OBSERVATION_VERIFY_V12"
    assert edit_revision(counted, structural=True) == "OBSERVATION_VERIFY_V13"
    assert generation_revision(counted) == "GEN_OBSERVATION_VERIFY_V05"
    # Decision 302c: only a call that also asks a SOURCE count takes V14/V15.
    sourced = frozenset({1})
    assert edit_revision(counted, structural=False, sources=sourced) == "OBSERVATION_VERIFY_V14"
    assert edit_revision(counted, structural=True, sources=sourced) == "OBSERVATION_VERIFY_V15"
    # The same count variants with a bound preservation constraint (decision 1040).
    assert (
        edit_revision(counted, structural=False, bound_constraints=True) == "OBSERVATION_VERIFY_V18"
    )
    assert (
        edit_revision(counted, structural=True, bound_constraints=True) == "OBSERVATION_VERIFY_V19"
    )
    assert (
        edit_revision(counted, structural=False, sources=sourced, bound_constraints=True)
        == "OBSERVATION_VERIFY_V20"
    )
    assert (
        edit_revision(counted, structural=True, sources=sourced, bound_constraints=True)
        == "OBSERVATION_VERIFY_V21"
    )
    assert {
        "OBSERVATION_VERIFY_V12",
        "OBSERVATION_VERIFY_V13",
        "OBSERVATION_VERIFY_V14",
        "OBSERVATION_VERIFY_V15",
        "OBSERVATION_VERIFY_V18",
        "OBSERVATION_VERIFY_V19",
        "OBSERVATION_VERIFY_V20",
        "OBSERVATION_VERIFY_V21",
        "GEN_OBSERVATION_VERIFY_V04",
        "GEN_OBSERVATION_VERIFY_V05",
        "GEN_OBSERVATION_VERIFY_V06",
        "GEN_OBSERVATION_VERIFY_V08",
        "GEN_OBSERVATION_VERIFY_V09",
    } == COUNT_REVISIONS


@pytest.mark.parametrize(
    ("count", "status", "direction", "delta"),
    [
        ({}, "satisfied", "match", 0),
        # Decision 940: the application decides met / not_met from the reading's number (5).
        ({"counted": 7}, "violated", "surplus", 2),
        ({"counted": 3}, "violated", "deficit", -2),
        ({"counted": 4}, "violated", "deficit", -1),
        ({"counted": 0}, "violated", "deficit", -5),
        ({"counted": "unknown"}, "unverifiable", "unknown", None),
        ({"counted": COUNT_VALUE_MAX + 1}, "unverifiable", "unknown", None),
        # The reply cannot carry a lenient form, a number or an answer: they are dropped by the
        # helper here and refused on the wire (test_count_status_wire).
        ({"requested_form": "at least", "counted": 9}, "violated", "surplus", 4),
    ],
)
def test_the_application_compares_and_records_the_count(
    count: dict[str, Any], status: str, direction: str, delta: int | None
) -> None:
    check = _assemble(_reply(**count))["checks"][1]
    assert check["status"] == status
    assert check["count"]["direction"] == direction
    assert check["count"]["delta"] == delta


@pytest.mark.parametrize("generation", [False, True])
def test_a_missing_model_reading_never_stands_and_execution_labels_do_not_supply_it(
    generation: bool,
) -> None:
    assert _assemble(_reply(), generation=generation)["checks"][1]["status"] == "satisfied"
    # The model noun quote supplies the counted subject; execution labels do not read intent.
    without_labels = _assemble(_reply(), generation=generation, bound=False)["checks"][1]
    assert without_labels["status"] == "satisfied"
    assert without_labels["count"]["typed"] is True
    missing = _assemble(_reply(), generation=generation, read=False)["checks"][1]
    assert missing["status"] == "unverifiable"
    assert missing["count"]["typed"] is False


def test_a_surplus_never_accepts() -> None:
    assembled = _assemble(_reply(counted=7))
    assert assembled["recommendation"] == "reject"
    # An uncountable reply is unverifiable, so it asks for review and never accepts either.
    unknown = _assemble(_reply(counted="unknown"))
    assert unknown["recommendation"] == "review"
    assert unknown["uncertainties"]


@pytest.mark.parametrize(
    "count", [{"counted": True}, {"counted": 5.0}, {"counted": "5"}, {"counted": "none"}]
)
def test_a_malformed_count_refuses_the_reply(count: dict[str, Any]) -> None:
    with pytest.raises(ObservationVerifyError):
        _assemble(_reply(**count))


def test_a_count_item_without_its_count_fields_refuses_the_reply() -> None:
    reply = _reply()
    for key in ("counted", "count_status"):
        partial = json.loads(json.dumps(reply))
        partial["r1"].pop(key)
        with pytest.raises(ObservationVerifyError, match="malformed"):
            _assemble(partial)


def test_count_texts_type_against_the_ledger_text_not_the_label() -> None:
    # The judged label adds a subject whose numeral must not type or contradict the count.
    rows = (("req_b", "three (about: 2 litre bottle)", True, True, RequirementKind.COUNT),)
    item = {
        "requirement": "three (about: 2 litre bottle)",
        "evidence": "Three bottles.",
        "counted": 3,
        "count_status": "counted one by one",
    }
    reply = {"r0": item, "other": {"evidence": "Nothing.", "answer": "no other damage"}}
    bound = {"req_b": ("bottles",)}
    fielded = {"req_b": replace(total_reading(3, digit_bound=False), noun="bottles")}
    by_label = assemble_generation_verification_payload(
        reply, requirements=rows, count_entities=bound, count_readings=fielded
    )
    assert by_label["checks"][0]["status"] == "unverifiable"
    by_text = assemble_generation_verification_payload(
        reply,
        requirements=rows,
        count_texts={"req_b": "three bottles"},
        count_entities=bound,
        count_readings=fielded,
    )
    assert by_text["checks"][0]["status"] == "satisfied"


# --- verifier call wiring ----------------------------------------------------------------


def _generation_request(source: tuple[str, Any]) -> Any:
    prompt, ledger = source
    return build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0, "red"),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )


def test_generation_request_types_counts_against_the_raw_ledger_text() -> None:
    request = _generation_request(tags_ledger("entity:horse, count:5 horses"))
    counted = [item for item in request.requirements if item.kind is RequirementKind.COUNT]
    assert counted and all(item.count_text for item in counted)
    _prompt, ledger = tags_ledger("entity:horse, count:5 horses")
    raw = {item.id: item.text for item in ledger.requirements}
    assert all(item.count_text == raw[item.requirement_id] for item in counted)
    assert all(
        item.count_text is None
        for item in request.requirements
        if item.kind is not RequirementKind.COUNT
    )


def test_count_free_generation_call_is_unchanged() -> None:
    request = _generation_request(tags_ledger("entity:horse, attribute:black fur"))
    call = real_verifier(ScriptedTransport()).build_generation_call(request)
    assert call.prompt_revision == GEN_OBSERVATION_VERIFY_REVISION
    assert GEN_COUNT_SYSTEM_TEXT not in call.system_text
    assert all(
        "counted" not in item["properties"] for item in call.response_schema["properties"].values()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("read", [True, False])
async def test_a_live_generation_surplus_is_recorded_and_never_passes(read: bool) -> None:
    # With the planner's checked reading (total 5) the application records the surplus and the
    # row is violated; a ledger without one has no number to compare, so it is unverifiable.
    source = count_ledger(
        "Five horses.",
        (("entity", "horses"), ("count", "Five horses")),
        readings={1: replace(total_reading(5), noun="horses")} if read else None,
        tags=("en",),
    )
    request = _generation_request(source)
    index = next(
        i for i, item in enumerate(request.requirements) if item.kind is RequirementKind.COUNT
    )
    transport = ScriptedTransport(counts={f"r{index}": {"counted": 7}})
    report = await real_verifier(transport).verify_generation_live(request)
    assert report.provenance.prompt_revision == "GEN_OBSERVATION_VERIFY_V05"
    assert transport.calls[0].system_text.endswith(GEN_COUNT_SYSTEM_TEXT)
    check = report.payload.checks[index]
    assert check.count is not None
    if read:
        assert check.status is RequirementStatus.VIOLATED
        assert (check.count.direction, check.count.delta, check.count.typed) == (
            CountDirection.SURPLUS,
            2,
            True,
        )
    else:
        assert check.status is RequirementStatus.UNVERIFIABLE
        assert check.count.typed is False
    assert report.payload.recommendation.value != "accept"


def test_edit_system_text_gains_the_count_text_only_for_counts() -> None:
    assert COUNT_SYSTEM_TEXT not in VERIFY_SYSTEM_TEXT
    # The generation-only rule does not change the edit or SOURCE instructions.
    assert GEN_COUNT_SYSTEM_TEXT != COUNT_SYSTEM_TEXT
    assert (
        "Count only the instances the named requirement refers to: the main subject or subjects "
        "of the picture. Do not count small, unrelated figures far in the background, unless "
        "the requirement is about the whole scene."
    ) in GEN_COUNT_SYSTEM_TEXT
    assert COUNT_SYSTEM_TEXT == (
        "Every rN item that has a counted field names a kind of thing to count; it states no "
        "number and asks no yes or no question. For it write evidence (one short English sentence "
        "describing the things you counted), then counted (how many of the named things "
        'CANDIDATE shows, counted one by one, as digits) and count_status ("counted one by '
        'one" when you counted them, or "cannot count" when you cannot (the number beside '
        "it is then ignored)). Report only what you see; the application compares your count "
        "with the request."
    )
    assert SOURCE_COUNT_SYSTEM_TEXT == (
        "Every rN item that has a source_counted field also counts the same named things in "
        "SOURCE. Before counted, write source_counted (how many of the named things SOURCE shows, "
        'counted one by one, as digits) and source_count_status ("counted one by one" when '
        'you counted them, or "cannot count" when you cannot (the number beside it is then '
        "ignored))."
    )
    assert "requested" not in COUNT_SYSTEM_TEXT
    assert "SOURCE" not in COUNT_SYSTEM_TEXT

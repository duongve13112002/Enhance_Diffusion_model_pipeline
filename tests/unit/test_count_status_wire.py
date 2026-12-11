"""The V08 count wire: plain integers, a typed status, and a fail-closed reader (cgram).

The local Qwen 2B route took the string branch of ``anyOf [integer, "none"/"unknown"]`` in 184 of
184 qualification rows although its evidence named the right count. Every count is now a plain
bounded integer followed by a ``count_status``; a count is read only from a real integer whose
status is ``counted one by one``. The probe replies of 2026-12-11 are replayed here (sanitized).
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementKind
from image_correction.count_observation import (
    CANNOT_COUNT,
    COUNT_STATUSES,
    COUNTED_STATUS,
    CountObservation,
    attested_match,
)
from image_correction.observation_verify import (
    ObservationVerifyError,
    _wire_count,
    assemble_generation_verification_payload,
    assemble_verification_payload,
    verification_schema,
)
from tests.support.count_wire import typed_count_fields
from tests.support.field_readings import total_reading


def _probe_cases() -> list[dict[str, Any]]:
    path = Path(__file__).parent.parent / "fixtures" / "count_probe_qwen2b_20261211.json"
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = document["cases"]
    return cases


def _other_damage() -> dict[str, str]:
    return {"evidence": "Nothing else.", "answer": "no other damage"}


CASES = _probe_cases()
OTHER = _other_damage()


def _rows(text: str) -> tuple[tuple[str, str, bool, bool, RequirementKind], ...]:
    return (("req_a", text, True, True, RequirementKind.COUNT),)


def _assemble(
    item: dict[str, Any], text: str, noun: str, number: int, *, generation: bool = False
) -> dict[str, Any]:
    reply = {"r0": item, "other": OTHER}
    kwargs: dict[str, Any] = {
        "requirements": _rows(text),
        "count_entities": {"req_a": (noun,)},
        "count_readings": {"req_a": replace(total_reading(number), noun=noun)},
    }
    if generation:
        return assemble_generation_verification_payload(reply, **kwargs)
    return assemble_verification_payload(reply, preservation_goals=(), **kwargs)


def _schema_nodes(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        for child in node.values():
            yield from _schema_nodes(child)
    elif isinstance(node, list):
        for child in node:
            yield from _schema_nodes(child)


# --- schema shape ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("generation", "sources"), [(False, frozenset()), (True, frozenset()), (False, frozenset({0}))]
)
def test_count_fields_are_plain_integers_with_a_typed_status(
    generation: bool, sources: frozenset[int]
) -> None:
    rows = (("5 foxes", True, RequirementKind.COUNT),)
    item = verification_schema(rows, (), generation=generation, sources=sources)["properties"]["r0"]
    properties = item["properties"]
    numbers = ("requested_number", "counted", *(("source_counted",) if sources else ()))
    for name in numbers:
        # No anyOf and no string branch: the number is the only branch the grammar offers.
        assert properties[name] == {"type": "integer", "minimum": 0, "maximum": COUNT_VALUE_MAX}
    statuses = ("count_status", *(("source_count_status",) if sources else ()))
    for name in statuses:
        assert properties[name] == {"type": "string", "enum": [COUNTED_STATUS, CANNOT_COUNT]}
    assert not any("anyOf" in node for node in _schema_nodes(item))
    expected = [
        "requirement",
        "evidence",
        "requested_form",
        "requested_number",
        *(["source_counted", "source_count_status"] if sources else []),
        "counted",
        "count_status",
        "answer",
    ]
    assert item["required"] == expected
    assert set(properties) == set(expected)


def test_the_status_follows_its_number_and_the_answer_follows_both() -> None:
    required = verification_schema((("5 foxes", True, RequirementKind.COUNT),), ())["properties"][
        "r0"
    ]["required"]
    assert required.index("counted") + 1 == required.index("count_status")
    assert required.index("count_status") < required.index("answer")


# --- the probe replies of 2026-12-11 --------------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=[row["case"] for row in CASES])
@pytest.mark.parametrize("generation", [False, True])
def test_the_integer_replies_the_model_wrote_are_typed_and_satisfied(
    case: dict[str, Any], generation: bool
) -> None:
    item = dict(case["integer"], count_status=COUNTED_STATUS)
    check = _assemble(
        item, item["requirement"], case["noun"], case["true_count"], generation=generation
    )["checks"][0]
    assert check["status"] == "satisfied"
    assert check["count"]["typed"] is True
    assert check["count"]["observed"] == check["count"]["requested"] == case["true_count"]


@pytest.mark.parametrize("case", CASES, ids=[row["case"] for row in CASES])
def test_the_old_string_escape_replies_are_refused_never_read(case: dict[str, Any]) -> None:
    # The pre-V08 reply ("none"/"unknown", no status) is a different shape: refused, never coerced.
    for old in (case["anyof"], dict(case["anyof"], count_status=COUNTED_STATUS)):
        with pytest.raises(ObservationVerifyError):
            _assemble(old, old["requirement"], case["noun"], case["true_count"])
    # Integer-only without a status is the probe's variant: not the contract either.
    with pytest.raises(ObservationVerifyError, match="malformed"):
        _assemble(case["integer"], case["integer"]["requirement"], case["noun"], case["true_count"])


@pytest.mark.parametrize("case", CASES, ids=[row["case"] for row in CASES])
def test_cannot_count_stays_honest_and_unverifiable_even_beside_the_right_number(
    case: dict[str, Any],
) -> None:
    item = dict(case["integer"], count_status=CANNOT_COUNT)
    reply = _assemble(item, item["requirement"], case["noun"], case["true_count"])
    check = reply["checks"][0]
    assert check["status"] == "unverifiable"
    assert check["count"]["observed"] is None
    assert check["count"]["typed"] is True  # the requested number still reads; the count does not
    assert reply["recommendation"] != "accept"


# --- attack classes (decision 130) ------------------------------------------------------------


def _item(**changes: Any) -> dict[str, Any]:
    base = {
        "requirement": "5 foxes",
        "evidence": "Five foxes are visible.",
        "requested_form": "exactly",
        "requested_number": 5,
        "counted": 5,
        "count_status": COUNTED_STATUS,
        "answer": "yes - clearly shown",
    }
    return base | changes


@pytest.mark.parametrize(
    "changes",
    [
        {"counted": True},
        {"counted": False},
        {"counted": 5.0},
        {"counted": "5"},
        {"counted": "unknown"},
        {"counted": "none"},
        {"counted": None},
        {"counted": [5]},
        {"requested_number": True},
        {"requested_number": 5.0},
        {"requested_number": "5"},
        {"requested_number": "none"},
        {"requested_number": None},
        {"count_status": "unknown"},
        {"count_status": "counted"},
        {"count_status": "Counted one by one"},
        {"count_status": None},
        {"count_status": True},
        {"count_status": 1},
        {"count_status": ["counted one by one"]},
    ],
)
def test_a_wrongly_typed_count_or_status_refuses_the_reply(changes: dict[str, Any]) -> None:
    with pytest.raises(ObservationVerifyError) as raised:
        _assemble(_item(**changes), "5 foxes", "foxes", 5)
    assert raised.value.code == "count_malformed"


@pytest.mark.parametrize("missing", ["count_status", "counted", "requested_number"])
def test_a_missing_count_field_refuses_the_reply(missing: str) -> None:
    item = _item()
    del item[missing]
    with pytest.raises(ObservationVerifyError, match="malformed"):
        _assemble(item, "5 foxes", "foxes", 5)


@pytest.mark.parametrize("extra", ["countable", "source_counted", "source_count_status"])
def test_an_extra_count_field_refuses_the_reply(extra: str) -> None:
    with pytest.raises(ObservationVerifyError, match="malformed"):
        _assemble(_item(**{extra: 1}), "5 foxes", "foxes", 5)


@pytest.mark.parametrize("value", [-1, COUNT_VALUE_MAX + 1, 10**12, -(10**12)])
def test_an_out_of_range_integer_is_no_count_and_never_passes(value: int) -> None:
    check = _assemble(_item(counted=value), "5 foxes", "foxes", 5)["checks"][0]
    assert check["status"] == "unverifiable"
    assert check["count"]["observed"] is None


def test_a_cannot_count_status_voids_a_number_that_would_match() -> None:
    check = _assemble(_item(count_status=CANNOT_COUNT), "5 foxes", "foxes", 5)["checks"][0]
    assert check["status"] == "unverifiable"
    assert check["count"]["observed"] is None
    assert check["count"]["direction"] == "unknown"


def test_the_form_no_number_never_reads_its_placeholder_integer() -> None:
    check = _assemble(_item(requested_form="no number", requested_number=5), "5 foxes", "foxes", 5)[
        "checks"
    ][0]
    assert check["status"] == "unverifiable"
    assert check["count"]["requested"] is None
    assert check["count"]["typed"] is False


def test_a_count_attests_only_from_an_integer_with_the_counted_status() -> None:
    reading = replace(total_reading(5), noun="foxes")
    attested = _assemble(_item(), "5 foxes", "foxes", 5)["checks"][0]
    voided = _assemble(_item(count_status=CANNOT_COUNT), "5 foxes", "foxes", 5)["checks"][0]
    assert attested_match(
        "5 foxes",
        CountObservation.model_validate(attested["count"]),
        ("foxes",),
        fields=True,
        reading=reading,
    )
    assert not attested_match(
        "5 foxes",
        CountObservation.model_validate(voided["count"]),
        ("foxes",),
        fields=True,
        reading=reading,
    )


@pytest.mark.parametrize("status", [COUNTED_STATUS, CANNOT_COUNT])
def test_the_source_count_has_its_own_status(status: str) -> None:
    rows = (("add two more mugs", True, RequirementKind.COUNT),)
    item = {
        "requirement": "add two more mugs",
        "evidence": "Five mugs are visible now.",
        "requested_form": "more or fewer than in SOURCE",
        "requested_number": 2,
        "source_counted": 3,
        "source_count_status": status,
        "counted": 5,
        "count_status": COUNTED_STATUS,
        "answer": "yes - clearly shown",
    }
    reply = assemble_verification_payload(
        {"r0": item, "other": OTHER},
        requirements=(("req_a", rows[0][0], True, True, RequirementKind.COUNT),),
        preservation_goals=(),
        count_sources=frozenset({"req_a"}),
    )
    count = reply["checks"][0]["count"]
    # A voided SOURCE count is left off the record (it is None), never read from its number.
    assert count.get("source") == (3 if status == COUNTED_STATUS else None)
    assert reply["checks"][0]["status"] == "unverifiable"
    for bad in (None, "unknown", "none", 3):
        with pytest.raises(ObservationVerifyError) as raised:
            assemble_verification_payload(
                {"r0": item | {"source_count_status": bad}, "other": OTHER},
                requirements=(("req_a", rows[0][0], True, True, RequirementKind.COUNT),),
                preservation_goals=(),
                count_sources=frozenset({"req_a"}),
            )
        assert raised.value.field == "r0.source_count_status"


def test_the_test_helper_maps_the_old_spellings_to_the_new_wire() -> None:
    fields = typed_count_fields({"requested_number": "none", "counted": "unknown"})
    assert fields == {
        "requested_number": 0,
        "counted": 0,
        "count_status": CANNOT_COUNT,
    }
    assert typed_count_fields({"counted": 4})["count_status"] == COUNTED_STATUS


# --- property: the reader's fail-closed invariant ------------------------------------------------


def _values() -> st.SearchStrategy[object]:
    return st.one_of(
        st.integers(min_value=-(10**15), max_value=10**15),
        st.integers(min_value=0, max_value=COUNT_VALUE_MAX),
        st.floats(allow_nan=True, allow_infinity=True),
        st.booleans(),
        st.none(),
        st.text(max_size=12),
        st.just("unknown"),
        st.just("none"),
        st.lists(st.integers(), max_size=2),
    )


_VALUES = _values()
_STATUSES = st.one_of(
    st.sampled_from(COUNT_STATUSES), st.text(max_size=20), st.none(), st.integers(), st.booleans()
)


@given(value=_VALUES, status=_STATUSES)
def test_property_a_count_is_read_only_from_a_real_integer_under_the_counted_status(
    value: object, status: object
) -> None:
    try:
        read = _wire_count(value, status, "r0.counted", "r0.count_status")
    except ObservationVerifyError as error:
        assert error.code == "count_malformed"
        return
    if read is not None:
        assert type(value) is int
        assert status == COUNTED_STATUS
        assert value in range(COUNT_VALUE_MAX + 1)
        assert read == value
    else:
        # No count: the status voided it, or the number is out of range (never a coerced text).
        assert type(value) is int
        assert status == CANNOT_COUNT or value not in range(COUNT_VALUE_MAX + 1)


@given(value=_VALUES)
def test_property_a_requested_number_is_a_real_in_range_integer_or_the_reply_is_refused(
    value: object,
) -> None:
    try:
        read = _wire_count(value, None, "r0.requested_number")
    except ObservationVerifyError as error:
        assert error.code == "count_malformed"
        assert type(value) is not int
        return
    assert type(value) is int
    assert read == (value if value in range(COUNT_VALUE_MAX + 1) else None)

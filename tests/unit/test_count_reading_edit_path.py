"""Edit-path count readings (T-LANG-MODEL-FIRST G2d): the risk table as tests and the property.

The reading an edit path uses is the one the ledger held, carried in the authorization's support
evidence and bound by digest; anything else refuses. The coordinator rows run labelled doubles of
the verifier and the stored authorization (no live evidence); the carrier rows are pure.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_claude_count_attestation import assert_passed
from test_count_attestation import assert_g17, count_plan, counted_result, run
from test_count_reading_carrier import _counted_ledger

from image_correction.count_observation import CountBound, observe_count
from image_correction.count_reading_carrier import (
    CountReadingApproval,
    CountReadingCarrier,
    carrier_from_ledger,
    stored_carrier,
)
from image_correction.count_removal import CountRemovalError, _t2_removed
from image_correction.language_fields import CountReading, ledger_count_readings
from image_correction.requirement_ledger import RequirementLedger

WIDGETS = "2 widgets"  # a text no fixture registered: the planner read no count for it
SPANS = [(0, 3), (10, 13), (20, 23)]
CAP = 100


def _plan() -> dict[str, Any]:
    """The coordinator suite's ADD plan of "2 widgets" bound to the entity "widgets"."""

    return count_plan(text=WIDGETS, entity="widgets")


def _result() -> Any:
    """A passed result whose verifier typed an exact 2 of "widgets" (the double's own typing)."""

    return counted_result(
        "j",
        model_reading=None,
        text=WIDGETS,
        entities=("widgets",),
        count=observe_count(
            WIDGETS,
            CountBound.EXACT,
            2,
            2,
            ("widgets",),
            fields=True,
            reading=CountReading("total", 2, None, "single", True, "widgets"),
        ),
    )


def _dump(carrier: CountReadingCarrier) -> dict[str, Any]:
    return {
        "count_readings": [item.model_dump(mode="json") for item in carrier.readings],
        "count_languages": list(carrier.languages),
        "count_readings_sha256": carrier.digest(),
    }


def _registered_widgets(value: int) -> dict[str, Any]:
    """ID-bound synthetic model evidence; no prose-keyed fixture registry."""
    return _dump(
        CountReadingCarrier(
            (
                CountReadingApproval(
                    requirement_id="q1",
                    basis="total",
                    value=value,
                    unit="single",
                    digit_bound=True,
                    noun_quote="widgets",
                ),
            ),
            ("en",),
        )
    )


def _ledger(values: list[int], tags: tuple[str, ...]) -> RequirementLedger:
    """A ledger whose planner checked one count per value (disjoint spans) and tagged ``tags``."""

    spans = SPANS[: len(values)]
    ledger = _counted_ledger(spans, [(a, b, v) for (a, b), v in zip(spans, values, strict=True)])
    record = ledger.language_fields
    assert record is not None
    return ledger.model_copy(
        update={"language_fields": record.model_copy(update={"language": tags})}
    )


# --- risk 1: a plan never attests itself ---------------------------------------------------------


@pytest.mark.asyncio
async def test_a_reading_in_the_carrier_attests_and_the_same_plan_without_one_never_does(
    project_tmp: Path,
) -> None:
    plan = _plan()
    registered = _registered_widgets(2)
    store, final = await run(
        project_tmp,
        "g2d-control",
        _result(),
        plan=plan,
        evidence=registered,
        readings={},
    )
    assert_passed(store, final)
    # No reading for the requirement (the planner read none): nothing is read from its words.
    store, final = await run(project_tmp, "g2d-none", _result(), plan=plan, readings={})
    assert_g17(store, final)


@pytest.mark.asyncio
async def test_reading_fields_inside_the_plan_have_no_authority(project_tmp: Path) -> None:
    plan = _plan()
    reading = {"basis": "total", "value": 2, "unit": "single", "digit_bound": True}
    for requirement in plan["requirements"]:
        requirement.update(
            {"count_reading": dict(reading), "count_basis": "total", "count_value": 2}
        )
    plan["count_readings"] = {"q1": dict(reading)}
    store, final = await run(project_tmp, "g2d-forged", _result(), plan=plan, readings={})
    assert_g17(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [1, 3])
async def test_a_stored_reading_that_differs_from_the_checked_count_keeps_g17(
    project_tmp: Path, value: int
) -> None:
    plan = _plan()
    other = _registered_widgets(value)
    store, final = await run(
        project_tmp,
        f"g2d-other-{value}",
        _result(),
        plan=plan,
        evidence=other,
        readings={},
    )
    assert_g17(store, final)


@pytest.mark.asyncio
async def test_a_carrier_with_a_wrong_digest_or_a_foreign_id_keeps_g17(project_tmp: Path) -> None:
    plan = _plan()
    good = _registered_widgets(2)
    wrong_digest = dict(good, count_readings_sha256="0" * 64)
    foreign = copy.deepcopy(good)
    foreign["count_readings"][0]["requirement_id"] = "q99"
    for name, evidence in (("digest", wrong_digest), ("foreign", foreign)):
        store, final = await run(
            project_tmp,
            f"g2d-bad-{name}",
            _result(),
            plan=plan,
            evidence=evidence,
            readings={},
        )
        assert_g17(store, final)


# --- risk 4: the reading, not the words, gives a removal's k -------------------------------------


def _removal(
    basis: str, value: int, requirement_id: str = "q1", *, noun: str | None
) -> dict[str, CountReading]:
    return {requirement_id: CountReading(basis, value, None, "single", False, noun)}


def test_a_removal_takes_its_k_from_the_reading_and_never_from_the_words() -> None:
    # A word grammar would read "one"; the checked reading says 2 and is the only source.
    text, readings = "Remove one of the cups", _removal("removed", 2, noun="cups")
    assert _t2_removed(text, "cups", readings, "q1") == 2


@pytest.mark.parametrize(
    "readings",
    [
        {},
        _removal("added", 1, noun="cups"),
        _removal("total", 2, noun="cups"),
        _removal("removed", 1, "q2", noun="cups"),
    ],
)
def test_a_removal_without_its_own_removed_reading_refuses(
    readings: dict[str, CountReading],
) -> None:
    with pytest.raises(CountRemovalError) as caught:
        _t2_removed("Remove one of the cups", "cups", readings, "q1")
    assert caught.value.code == "count_removal_count_untyped"


# --- the property: a reading used on the edit path equals the ledger's, else refusal -------------


def _mutants(stored: dict[str, Any], values: list[int]) -> list[dict[str, Any]]:
    """Every single-field change of ``stored`` (a reading field, an id, the tags, the digest)."""

    found: list[dict[str, Any]] = []
    for index, value in enumerate(values):
        for field, new in (
            ("value", value + 1),
            ("basis", "added"),
            ("unit", "pair"),
            ("digit_bound", False),
            ("requirement_id", "count-9"),
        ):
            mutant = copy.deepcopy(stored)
            mutant["count_readings"][index][field] = new
            found.append(mutant)
    dropped = copy.deepcopy(stored)
    dropped["count_readings"] = dropped["count_readings"][1:]
    found.append(dropped)
    found.append(dict(stored, count_readings_sha256="f" * 64))
    found.append(dict(stored, count_languages=[*stored["count_languages"], "de"]))
    found.append(dict(stored, count_languages=[]))
    return found


@settings(max_examples=CAP, deadline=None)
@given(
    values=st.lists(st.integers(min_value=1, max_value=40), min_size=1, max_size=3),
    tags=st.lists(st.sampled_from(["en", "vi", "zh-Hans", "pt-BR", "und"]), max_size=3).map(tuple),
)
def test_property_the_stored_reading_is_the_ledgers_and_any_single_change_refuses(
    values: list[int], tags: tuple[str, ...]
) -> None:
    ledger = _ledger(values, tags)
    carrier = carrier_from_ledger(ledger)
    ids = {f"count-{index}" for index in range(len(values))}
    expected = dict(ledger_count_readings(ledger))
    assert carrier.present and dict(carrier.by_requirement()) == expected
    stored = _dump(carrier)
    back = stored_carrier(stored, ids)
    assert back == carrier and dict(back.by_requirement()) == expected
    for mutant in _mutants(stored, values):
        unchanged = all(mutant[name] == stored[name] for name in stored)
        # Only a no-op (an already-empty tag list set to empty) may still read back unchanged.
        assert unchanged or stored_carrier(mutant, ids) is None

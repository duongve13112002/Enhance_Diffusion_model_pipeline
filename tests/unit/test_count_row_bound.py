"""G2m: a stored COUNT row is bound to the plan's text, entity, source count and checked reading.

Test-only construction: the plan is the real ``_FinalCountPlan`` with the fields the binding does
not read left empty; the readings are hand-written data, nothing is read from words.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from image_correction.candidate_coordinator import CandidateCoordinator, _FinalCountPlan
from image_correction.count_route_reading import CountRouteRow
from image_correction.language_fields import CountReading

KEY = "count_0"
TEXT = "two cups"
TWO = CountReading("total", 2, None, "single", True)
THREE = CountReading("total", 3, None, "single", True)


def _plan(readings: dict[str, CountReading] | None, *, relative: bool = False) -> _FinalCountPlan:
    return _FinalCountPlan(
        decision_candidate_sha256="0" * 64,
        visual=None,  # type: ignore[arg-type]
        chained=False,
        requirements=(),
        evidence=None,
        bindings={},
        texts={} if relative else {KEY: TEXT},
        relatives={KEY: TEXT} if relative else {},
        bound={KEY: ("cups",)},
        references={KEY: 3 if relative else None},
        removals=frozenset(),
        removal_texts={},
        readings=readings,
    )


def _row(reading: CountReading | None, **changes: Any) -> CountRouteRow:
    row = CountRouteRow(KEY, "total", TEXT, "cups", None, ("en",), reading)
    return dataclasses.replace(row, **changes)


def test_the_row_of_the_plan_is_bound_to_its_stored_text() -> None:
    assert CandidateCoordinator._row_bound(_plan({KEY: TWO}), _row(TWO)) == TEXT


def test_a_row_without_a_carrier_is_bound_only_when_the_plan_has_none() -> None:
    assert CandidateCoordinator._row_bound(_plan(None), _row(None)) == TEXT
    assert CandidateCoordinator._row_bound(_plan(None), _row(TWO)) is None
    assert CandidateCoordinator._row_bound(_plan({KEY: TWO}), _row(None)) is None


def test_a_row_carrying_another_reading_is_not_bound() -> None:
    assert CandidateCoordinator._row_bound(_plan({KEY: TWO}), _row(THREE)) is None


@pytest.mark.parametrize(
    "changes", [{"text": "three cups"}, {"entity": "mugs"}, {"requirement_id": "count_1"}]
)
def test_a_row_off_the_plan_text_entity_or_id_is_not_bound(changes: dict[str, Any]) -> None:
    assert CandidateCoordinator._row_bound(_plan({KEY: TWO}), _row(TWO, **changes)) is None


def test_a_total_row_against_a_relative_plan_is_not_bound() -> None:
    assert CandidateCoordinator._row_bound(_plan({KEY: TWO}, relative=True), _row(TWO)) is None


def test_a_relative_row_keeps_its_source_count() -> None:
    plan = _plan({KEY: TWO}, relative=True)
    good = _row(TWO, kind="relative", source_total=3)
    assert CandidateCoordinator._row_bound(plan, good) == TEXT
    assert CandidateCoordinator._row_bound(plan, dataclasses.replace(good, source_total=4)) is None

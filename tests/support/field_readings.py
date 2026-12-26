"""Labelled model-field doubles and production-carrier wrappers for count tests.

Callers supply checked CountReading values by structured requirement ID, never by prompt prose.
These CPU doubles are not live model evidence.
No tokenizer, numeral parser or language rule supplies a missing model reading.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Final

import pytest

from image_correction import count_observation as _observation
from image_correction import count_removal as _removal
from image_correction import count_source as _source
from image_correction.contracts import CountRemovalTieBreakPolicy
from image_correction.count_observation import CountBound, CountObservation
from image_correction.count_removal import CountBinding
from image_correction.language_fields import CountReading


def total_reading(value: int, *, digit_bound: bool = True) -> CountReading:
    """A total of ``value`` single things."""

    return CountReading("total", value, None, "single", digit_bound)


def change_reading(change: int) -> CountReading:
    """A signed change: ``added`` for a positive amount, ``removed`` for a negative one."""

    return CountReading("added" if change > 0 else "removed", abs(change), None, "single", False)


def reading_for(*, reading: CountReading | None) -> CountReading | None:
    """Labelled model-field double: accepts explicit fields, never interprets text."""
    if reading is not None and not isinstance(reading, CountReading):
        raise TypeError("an explicit CountReading or None is required")
    return reading


def _fielded(_text: str, reading: CountReading | None) -> dict[str, Any]:
    return {"fields": True, "reading": reading_for(reading=reading)}


def observe_count(
    text: str,
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    bound_entities: tuple[str, ...] = (),
    source: int | None = None,
    merged_change: int | None = None,
    *,
    reading: CountReading | None = None,
) -> CountObservation:
    """``count_observation.observe_count`` with the explicit model reading."""

    return _observation.observe_count(
        text,
        bound,
        requested,
        observed,
        bound_entities,
        source,
        merged_change,
        **_fielded(text, reading),
    )


def attested_total(
    text: str,
    bound_entities: tuple[str, ...],
    *,
    reading: CountReading | None = None,
) -> int | None:
    return _observation.attested_total(text, bound_entities, **_fielded(text, reading))


def attested_match(
    text: str,
    observation: CountObservation | None,
    bound_entities: tuple[str, ...],
    *,
    reading: CountReading | None = None,
) -> bool:
    return _observation.attested_match(text, observation, bound_entities, **_fielded(text, reading))


def attested_change(
    text: str,
    observation: CountObservation | None,
    bound_entities: tuple[str, ...],
    merged_change: int | None = None,
    *,
    reading: CountReading | None = None,
) -> int | None:
    return _observation.attested_change(
        text, observation, bound_entities, merged_change, **_fielded(text, reading)
    )


def change_of(
    text: str, bound_entities: tuple[str, ...], *, reading: CountReading | None = None
) -> int | None:
    return _observation.change_of(text, bound_entities, **_fielded(text, reading))


def application_change(
    text: str, bound_entities: tuple[str, ...], *, reading: CountReading | None
) -> int | None:
    """The explicit model change for this fixture."""

    return change_of(text, bound_entities, reading=reading)


def count_check_status(
    answer: Any,
    text: str,
    observation: CountObservation,
    bound_entities: tuple[str, ...] = (),
    merged_change: int | None = None,
    *,
    reading: CountReading | None = None,
) -> Any:
    return _observation.count_check_status(
        answer, text, observation, bound_entities, merged_change, **_fielded(text, reading)
    )


def fielded_binding(binding: CountBinding, _text: str) -> CountBinding:
    """An absent explicit reading stays unverifiable, never reconstructed from text."""
    return replace(binding, fields=True, reading=binding.reading)


def plan_readings(plan: Any, readings: Mapping[str, CountReading]) -> dict[str, CountReading]:
    """Bind explicit labelled model fields to requirement IDs; no text lookup."""
    items = plan["requirements"] if isinstance(plan, dict) else plan.requirements
    ids = {item["id"] if isinstance(item, dict) else item.id for item in items}
    if not set(readings) <= ids or any(
        not isinstance(value, CountReading) for value in readings.values()
    ):
        raise ValueError("model reading IDs or values are invalid")
    return dict(readings)


def fielded_ledger(
    ledger: Any,
    tags: tuple[str, ...],
    *,
    readings: Mapping[str, CountReading],
    max_quote_characters: int,
) -> Any:
    """``ledger`` carrying the explicitly supplied model counts (test-only).

    Explicit model counts are placed on the requirement's source span as a planner reply.
    No record is manufactured for an ID missing from the supplied reading map.
    """

    from image_correction.requirement_ledger import (
        LanguageCountRecord,
        LanguageFieldsRecord,
        LanguageItemRecord,
    )

    if type(max_quote_characters) is not int or max_quote_characters <= 0:
        raise ValueError("max_quote_characters must be a positive integer")
    items = []
    for index, requirement in enumerate(ledger.requirements):
        found = plan_readings(ledger, readings).get(requirement.id)
        start, end = requirement.source.start, requirement.source.end
        if found is None or start is None or end is None:
            continue
        count = LanguageCountRecord(
            basis=found.basis,  # type: ignore[arg-type]
            value=found.value,
            value_high=found.value_high,
            unit=found.unit,  # type: ignore[arg-type]
            digit_bound=found.digit_bound,
            scope=found.scope,
            noun_quote=found.noun,
            start=start,
            end=end,
        )
        items.append(
            LanguageItemRecord(
                item=index, segment=0, status="ok", count=count, start=start, end=end
            )
        )
    record = LanguageFieldsRecord(
        max_quote_characters=max_quote_characters, language=tags, items=tuple(items), shapes=()
    )
    return ledger.model_copy(update={"language_fields": record})


# The production function, captured before any test double replaces it.
_PRODUCTION_REMOVAL_TASK: Final = _removal.removal_task


@pytest.fixture
def plan_oracle_readings(monkeypatch: pytest.MonkeyPatch) -> dict[str, CountReading]:
    """Labelled model double: the test registers explicit readings by requirement ID.

    Stands for a ledger that carried the planner's checked counts through the mint and the support
    assembly: the removal logic under test is production, only where its readings come from is
    doubled. Never live evidence; the carrier plumbing itself is tested in
    ``test_count_reading_carrier``.
    """

    import image_correction.correction_review_operator as operator_module

    registered: dict[str, CountReading] = {}

    def task(
        plan: Any,
        region_id: str,
        candidates: Any,
        *,
        width: int,
        height: int,
        readings: Mapping[str, CountReading] | None = None,
        tie_break_policy: CountRemovalTieBreakPolicy,
    ) -> Any:
        return _PRODUCTION_REMOVAL_TASK(
            plan,
            region_id,
            candidates,
            width=width,
            height=height,
            readings=plan_readings(plan, registered if readings is None else readings),
            tie_break_policy=tie_break_policy,
        )

    monkeypatch.setattr(_removal, "removal_task", task)
    monkeypatch.setattr(operator_module, "removal_task", task)
    return registered


def removal_task(
    plan: Any,
    region_id: str,
    candidates: Any,
    *,
    width: int,
    height: int,
    readings: Mapping[str, CountReading] | None = None,
    tie_break_policy: CountRemovalTieBreakPolicy,
) -> Any:
    return _PRODUCTION_REMOVAL_TASK(
        plan,
        region_id,
        candidates,
        width=width,
        height=height,
        readings=plan_readings(plan, {} if readings is None else readings),
        tie_break_policy=tie_break_policy,
    )


def count_bindings(
    plan: Any, readings: Mapping[str, CountReading] | None = None
) -> dict[str, CountBinding]:
    return _removal.count_bindings(plan, plan_readings(plan, {} if readings is None else readings))


def bare(bindings: Mapping[str, CountBinding]) -> dict[str, CountBinding]:
    """``bindings`` without the carried reading, to compare their structure only."""

    return {key: replace(value, fields=False, reading=None) for key, value in bindings.items()}


def stored_count_bindings(
    plan: Any, readings: Mapping[str, CountReading] | None = None
) -> dict[str, CountBinding]:
    return _removal.stored_count_bindings(
        plan, plan_readings(plan, {} if readings is None else readings)
    )


def relative_attested(
    method: str,
    text: str,
    observation: CountObservation | None,
    binding: CountBinding,
    reference: int | None,
) -> bool:
    return _source.relative_attested(
        method, text, observation, fielded_binding(binding, text), reference
    )


def removal_attested(
    text: str, count: CountObservation | None, binding: CountBinding, stored: int | None
) -> bool:
    return _removal.removal_attested(text, count, fielded_binding(binding, text), stored)

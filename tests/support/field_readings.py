"""Test-only checked count readings for fixture texts (T-LANG-MODEL-FIRST G2k).

The per-language count grammar is gone from ``src`` (decisions 576, 577): a count is read from the
planner's checked ``CountReading`` and never from the words of the requirement. This module stands
for the planner in tests: ``reading_for`` gives the reading a planner would have registered for a
fixture text (a tiny English oracle of this test support, labelled test-only; nothing in ``src``
reads it), and the wrappers below call the real production functions with that reading and
``fields=True``, so a test still drives the real fields path. A text the oracle cannot read has no
reading, which stands for a count the model could not read: the production function then returns
its unverifiable result.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Final

import pytest

from image_correction import count_observation as _observation
from image_correction import count_removal as _removal
from image_correction import count_source as _source
from image_correction.count_observation import CountBound, CountObservation
from image_correction.count_removal import CountBinding
from image_correction.language_fields import CountReading

# Test-only: the spelled numbers the fixture count texts use.
FIXTURE_WORDS: Final[dict[str, int]] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


def total_reading(value: int, *, digit_bound: bool = True) -> CountReading:
    """A total of ``value`` single things."""

    return CountReading("total", value, None, "single", digit_bound)


def change_reading(change: int) -> CountReading:
    """A signed change: ``added`` for a positive amount, ``removed`` for a negative one."""

    return CountReading("added" if change > 0 else "removed", abs(change), None, "single", False)


def reading_for(text: str) -> CountReading | None:
    """The registered reading of a fixture ``text`` (test-only oracle), else ``None``.

    The first numeral (a digit run or a spelled number of ``FIXTURE_WORDS``) is the amount; a text
    that starts with ``add`` or ``remove`` states a change, any other a total; ``dozen`` after the
    numeral is the unit. No numeral, no reading.
    """

    tokens = re.findall(r"\w+", text.casefold())
    for index, token in enumerate(tokens):
        if token.isascii() and token.isdigit():
            value, digit_bound = int(token), True
        elif token in FIXTURE_WORDS:
            value, digit_bound = FIXTURE_WORDS[token], False
        else:
            continue
        unit = "dozen" if tokens[index + 1 : index + 2] == ["dozen"] else "single"
        basis = {"add": "added", "remove": "removed"}.get(tokens[0], "total")
        return CountReading(basis, value, None, unit, digit_bound)
    return None


def _fielded(text: str, reading: CountReading | None) -> dict[str, Any]:
    found = reading if reading is not None else reading_for(text)
    return {"fields": found is not None, "reading": found}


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
    """``count_observation.observe_count`` with the fixture text's registered reading."""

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


def application_change(text: str, bound_entities: tuple[str, ...]) -> int | None:
    """The signed change a fixture text states (the old grammar's name for ``change_of``)."""

    return change_of(text, bound_entities)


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


def fielded_binding(binding: CountBinding, text: str) -> CountBinding:
    """``binding`` carrying the fixture text's registered reading (kept if it has one)."""

    if binding.reading is not None:
        return binding
    found = reading_for(text)
    return replace(binding, fields=found is not None, reading=found)


def plan_readings(plan: Any) -> dict[str, CountReading]:
    """The registered readings of an audit plan (or its stored dump) by requirement id.

    Stands for the ledger's checked counts the production callers pass as ``readings``; a
    requirement whose text the oracle cannot read has none.
    """

    items = plan["requirements"] if isinstance(plan, dict) else plan.requirements
    found: dict[str, CountReading] = {}
    for item in items:
        key, text = (item["id"], item["text"]) if isinstance(item, dict) else (item.id, item.text)
        # A malformed stored text has no reading; the production binding refuses it.
        reading = reading_for(text) if isinstance(text, str) else None
        if reading is not None:
            found[key] = reading
    return found


def fielded_ledger(
    ledger: Any,
    tags: tuple[str, ...] = ("en",),
    *,
    overrides: Mapping[str, CountReading] | None = None,
) -> Any:
    """``ledger`` carrying the oracle's checked count of every requirement it can read (test-only).

    Stands for a ``language_fields: required`` ledger: one counted item per readable requirement,
    placed on the requirement's own source span, so ``ledger_count_readings`` binds it exactly as
    for a planner reply. A requirement the oracle cannot read has no item (no reading).
    ``overrides`` names the reading of a requirement text the oracle does not express (a bound
    such as ``at_least``).
    """

    from image_correction.requirement_ledger import (
        LanguageCountRecord,
        LanguageFieldsRecord,
        LanguageItemRecord,
    )

    items = []
    for index, requirement in enumerate(ledger.requirements):
        found = (overrides or {}).get(requirement.text) or reading_for(requirement.text)
        start, end = requirement.source.start, requirement.source.end
        if found is None or start is None or end is None:
            continue
        count = LanguageCountRecord(
            basis=found.basis,  # type: ignore[arg-type]
            value=found.value,
            value_high=found.value_high,
            unit=found.unit,  # type: ignore[arg-type]
            digit_bound=found.digit_bound,
            start=start,
            end=end,
        )
        items.append(
            LanguageItemRecord(
                item=index, segment=0, status="ok", count=count, start=start, end=end
            )
        )
    record = LanguageFieldsRecord(
        max_quote_characters=64, language=tags, items=tuple(items), shapes=()
    )
    return ledger.model_copy(update={"language_fields": record})


# The production function, captured before any test double replaces it.
_PRODUCTION_REMOVAL_TASK: Final = _removal.removal_task


@pytest.fixture
def plan_oracle_readings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Labelled test double: removal tasks read the plan's fixture oracle readings.

    Stands for a ledger that carried the planner's checked counts through the mint and the support
    assembly: the removal logic under test is production, only where its readings come from is
    doubled. Never live evidence; the carrier plumbing itself is tested in
    ``test_count_reading_carrier``.
    """

    import image_correction.correction_review_operator as operator_module

    def task(
        plan: Any,
        region_id: str,
        candidates: Any,
        *,
        width: int,
        height: int,
        readings: Mapping[str, CountReading] | None = None,
    ) -> Any:
        return _PRODUCTION_REMOVAL_TASK(
            plan,
            region_id,
            candidates,
            width=width,
            height=height,
            readings=plan_readings(plan) if readings is None else readings,
        )

    monkeypatch.setattr(_removal, "removal_task", task)
    monkeypatch.setattr(operator_module, "removal_task", task)


def removal_task(
    plan: Any,
    region_id: str,
    candidates: Any,
    *,
    width: int,
    height: int,
    readings: Mapping[str, CountReading] | None = None,
) -> Any:
    return _PRODUCTION_REMOVAL_TASK(
        plan,
        region_id,
        candidates,
        width=width,
        height=height,
        readings=plan_readings(plan) if readings is None else readings,
    )


def count_bindings(
    plan: Any, readings: Mapping[str, CountReading] | None = None
) -> dict[str, CountBinding]:
    return _removal.count_bindings(plan, plan_readings(plan) if readings is None else readings)


def bare(bindings: Mapping[str, CountBinding]) -> dict[str, CountBinding]:
    """``bindings`` without the carried reading, to compare their structure only."""

    return {key: replace(value, fields=False, reading=None) for key, value in bindings.items()}


def stored_count_bindings(
    plan: Any, readings: Mapping[str, CountReading] | None = None
) -> dict[str, CountBinding]:
    return _removal.stored_count_bindings(
        plan, plan_readings(plan) if readings is None else readings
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

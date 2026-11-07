"""T-LANG-MODEL-FIRST G2: the count agreement rule on model fields (decisions 576, 588).

A count a model reports (``count_basis``/``count_value``/``count_unit``/``count_quote``) attests an
equality with an observed count only when it is a ``total`` of ``single`` things with a value of at
least one, and then alone only when digits in the quote bind the value (read by Unicode numeric
value, never a script list); a word-bound count needs the second reader's agreement and without it
stays ``unquantified`` (review). The module under test holds no word list: every language below is
test data. Labelled double: ``reader_agrees`` stands in for the verifier reply that reads the same
requirement text independently.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.language_fields import CountReading, count_status, evaluate_fields
from image_correction.requirement_ledger import RequirementPlannerPayload

_BASES = ["total", "added", "removed", "at_least", "at_most", "range", "ordinal"]
_UNITS = ["single", "pair", "dozen", "set", "group", "other"]
# Zero code points of decimal-digit blocks (category Nd): Latin, Arabic-Indic, Extended
# Arabic-Indic, Devanagari, Bengali, Thai, Lao, Tibetan, Myanmar, fullwidth.
_ZEROS = [0x30, 0x660, 0x6F0, 0x966, 0x9E6, 0xE50, 0xED0, 0xF20, 0x1040, 0xFF10]
# Number words in several languages, in test data only (the module has no such table).
_WORDS = [
    ("three", 3),
    ("ba", 3),
    ("drei", 3),
    ("три", 3),
    ("üç", 3),
    ("สาม", 3),
    ("trois", 3),
]


def _reading(**overrides: Any) -> CountReading:
    values: dict[str, Any] = {
        "basis": "total",
        "value": 3,
        "value_high": None,
        "unit": "single",
        "digit_bound": True,
        **overrides,
    }
    return CountReading(**values)


readings = st.builds(
    CountReading,
    basis=st.sampled_from(_BASES),
    value=st.integers(min_value=-2, max_value=1000),
    value_high=st.one_of(st.none(), st.integers(min_value=0, max_value=1000)),
    unit=st.sampled_from(_UNITS),
    digit_bound=st.booleans(),
)


@given(readings, st.booleans())
def test_property_attests_exactly_for_a_single_total_bound_by_digits_or_a_reader(
    reading: CountReading, reader_agrees: bool
) -> None:
    status = count_status(reading, reader_agrees=reader_agrees)
    eligible = reading.basis == "total" and reading.unit == "single" and reading.value >= 1
    if not eligible:
        assert status == "never"
    elif reading.digit_bound or reader_agrees:
        assert status == "attests"
    else:
        assert status == "unquantified"


@given(readings)
def test_property_a_word_bound_count_never_attests_alone(reading: CountReading) -> None:
    assert count_status(_with(reading, digit_bound=False), reader_agrees=False) != "attests"


@given(readings, st.booleans())
def test_property_the_reader_never_lifts_a_count_that_is_not_a_single_total(
    reading: CountReading, reader_agrees: bool
) -> None:
    if reading.basis != "total" or reading.unit != "single":
        assert count_status(reading, reader_agrees=reader_agrees) == "never"


def _with(reading: CountReading, **changes: Any) -> CountReading:
    values = {
        "basis": reading.basis,
        "value": reading.value,
        "value_high": reading.value_high,
        "unit": reading.unit,
        "digit_bound": reading.digit_bound,
        **changes,
    }
    return CountReading(**values)


def test_no_reading_never_attests() -> None:
    assert count_status(None, reader_agrees=True) == "never"
    assert count_status(None, reader_agrees=False) == "never"


def _evaluate(text: str, **fields: Any) -> Any:
    item = {"segment": 0, "kind": "count", "excerpt": text, **fields}
    payload = RequirementPlannerPayload.model_validate(
        {"contract_version": "3", "requirements": [item]}
    )
    return evaluate_fields(payload, {0: text}, max_quote_characters=64).items[0]


def _numeral(value: int, zero: int) -> str:
    return "".join(chr(zero + int(digit)) for digit in str(value))


@given(st.integers(min_value=1, max_value=999), st.sampled_from(_ZEROS))
def test_property_digits_of_any_decimal_script_bind_the_stated_value(value: int, zero: int) -> None:
    quote = _numeral(value, zero)
    verdict = _evaluate(
        f"Draw {quote} cats",
        count_basis="total",
        count_value=value,
        count_unit="single",
        count_quote=quote,
    )
    assert verdict.count is not None and verdict.count.digit_bound
    assert count_status(verdict.count, reader_agrees=False) == "attests"


@given(
    st.integers(min_value=1, max_value=999),
    st.integers(min_value=1, max_value=999),
    st.sampled_from(_ZEROS),
)
def test_property_digits_that_disagree_with_the_stated_value_are_refused(
    value: int, stated: int, zero: int
) -> None:
    if value == stated:
        return
    quote = _numeral(value, zero)
    verdict = _evaluate(
        f"Draw {quote} cats",
        count_basis="total",
        count_value=stated,
        count_unit="single",
        count_quote=quote,
    )
    assert verdict.count is None and "digits_mismatch" in verdict.reasons


@pytest.mark.parametrize(("word", "value"), _WORDS)
def test_a_number_word_in_any_language_is_never_digit_bound(word: str, value: int) -> None:
    verdict = _evaluate(
        f"Draw {word} cats",
        count_basis="total",
        count_value=value,
        count_unit="single",
        count_quote=word,
    )
    assert verdict.count is not None and not verdict.count.digit_bound
    assert count_status(verdict.count, reader_agrees=False) == "unquantified"
    assert count_status(verdict.count, reader_agrees=True) == "attests"


def test_a_han_numeral_is_bound_by_its_unicode_numeric_value_not_a_script_list() -> None:
    # The deterministic digit reader (``add_counts.numeral_values``) reads Han numerals by value,
    # so they bind like digits; a wrong stated value is refused like a wrong digit.
    verdict = _evaluate(
        "Draw 三 cats",
        count_basis="total",
        count_value=3,
        count_unit="single",
        count_quote="三",
    )
    assert verdict.count is not None and verdict.count.digit_bound
    wrong = _evaluate(
        "Draw 三 cats",
        count_basis="total",
        count_value=4,
        count_unit="single",
        count_quote="三",
    )
    assert wrong.count is None and "digits_mismatch" in wrong.reasons


@pytest.mark.parametrize("unit", ["pair", "dozen", "set", "group", "other"])
def test_a_non_single_unit_never_attests_even_with_digits_and_a_reader(unit: str) -> None:
    verdict = _evaluate(
        "Draw 2 pairs of shoes",
        count_basis="total",
        count_value=2,
        count_unit=unit,
        count_quote="2",
    )
    assert verdict.count is not None
    assert count_status(verdict.count, reader_agrees=True) == "never"

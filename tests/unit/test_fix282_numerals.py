"""Model-declared counts in arbitrary scripts; legacy numeral parsing was removed (R-261)."""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.add_counts import CountForm, CountReading, reading_supported


@pytest.mark.parametrize(
    "quote", ["three mugs", "ba cốc", "三只杯子", "ثلاثة أكواب", "3 iPhone 15"]
)
@pytest.mark.parametrize("form", list(CountForm))
def test_model_values_are_not_reinterpreted_from_characters(quote: str, form: CountForm) -> None:
    assert reading_supported(CountReading(form, 3, quote), quote)


@given(st.text(min_size=1).filter(lambda value: bool(value.strip()) and len(value) <= 256))
def test_exact_nfc_evidence_is_required(quote: str) -> None:
    reading = CountReading(CountForm.TOTAL, 3, quote)
    if any(
        character not in "\t\n\r" and unicodedata.category(character) in {"Cc", "Cf", "Cs"}
        for character in quote
    ):
        assert not reading_supported(reading, quote)
    else:
        assert reading_supported(reading, unicodedata.normalize("NFD", quote))


def test_missing_or_fabricated_quote_is_unverified() -> None:
    assert not reading_supported(CountReading(CountForm.TOTAL, 3, ""), "three mugs")
    assert not reading_supported(CountReading(CountForm.TOTAL, 3, "dogs"), "three mugs")

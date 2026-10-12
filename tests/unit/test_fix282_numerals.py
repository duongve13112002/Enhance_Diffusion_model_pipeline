"""Language-neutral count cross-check and count rules for automatic ADD (decisions 281d-282e)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.add_counts import (
    COUNT_VALUE_MAX,
    MAX_COUNT_SPAN_CHARACTERS,
    AddCount,
    CountForm,
    CountReading,
    CountUnreadableError,
    numeral_values,
    objects_to_add,
    reading_supported,
)

# Digit zeros of decimal-digit (Nd) scripts: ASCII, Arabic-Indic, Extended Arabic-Indic,
# Devanagari, Bengali, Thai, Myanmar, Khmer, fullwidth.
ZEROS = (0x30, 0x660, 0x6F0, 0x966, 0x9E6, 0xE50, 0x1040, 0x17E0, 0xFF10)
WORDS = st.text(alphabet=st.characters(categories=("Ll", "Lu", "Zs")), max_size=12)


def render(value: int, zero: int) -> str:
    return "".join(chr(zero + int(digit)) for digit in str(value))


@given(value=st.integers(1, COUNT_VALUE_MAX), zero=st.sampled_from(ZEROS), lead=WORDS, tail=WORDS)
def test_every_decimal_script_reads_as_its_value(
    value: int, zero: int, lead: str, tail: str
) -> None:
    assert numeral_values(f"{lead} {render(value, zero)} {tail}") == (value,)


@given(value=st.integers(1, COUNT_VALUE_MAX), zero=st.sampled_from(ZEROS))
def test_a_cited_digit_must_equal_the_reading(value: int, zero: int) -> None:
    span = f"add {render(value, zero)} mugs"
    prompt = f"Please {span} on the table."
    for form in (CountForm.DELTA, CountForm.TOTAL, CountForm.ORDINAL):
        assert reading_supported(CountReading(form, value, span), prompt)
        other = value + 1 if value < COUNT_VALUE_MAX else value - 1
        assert not reading_supported(CountReading(form, other, span), prompt)
    # An unquantified reading never cites a numeral.
    assert not reading_supported(CountReading(CountForm.UNQUANTIFIED, value, span), prompt)


@given(
    first=st.sampled_from(ZEROS),
    second=st.sampled_from(ZEROS),
    digits=st.tuples(st.integers(0, 9), st.integers(0, 9)),
)
def test_a_digit_run_never_mixes_numeral_systems(
    first: int, second: int, digits: tuple[int, int]
) -> None:
    run = chr(first + digits[0]) + chr(second + digits[1])
    if first == second:
        assert numeral_values(run) == (int(f"{digits[0]}{digits[1]}"),)
    else:
        with pytest.raises(CountUnreadableError):
            numeral_values(run)


@given(visible=st.integers(0, 70), ordinal=st.integers(1, COUNT_VALUE_MAX))
def test_ordinal_adds_one_nothing_or_reviews(visible: int, ordinal: int) -> None:
    result = objects_to_add(CountReading(CountForm.ORDINAL, ordinal, "x"), visible)
    if visible == ordinal - 1:
        assert result == AddCount("add", 1)
    elif visible >= ordinal:
        assert result == AddCount("nothing")
    else:
        assert result == AddCount("review")


@given(visible=st.integers(0, 70), value=st.integers(1, COUNT_VALUE_MAX))
def test_delta_adds_more_and_total_tops_up(visible: int, value: int) -> None:
    assert objects_to_add(CountReading(CountForm.DELTA, value, "x"), visible) == AddCount(
        "add", value
    )
    assert objects_to_add(CountReading(CountForm.UNQUANTIFIED, value, "x"), visible) == AddCount(
        "add", value
    )
    total = objects_to_add(CountReading(CountForm.TOTAL, value, "x"), visible)
    assert total == (AddCount("add", value - visible) if value > visible else AddCount("review"))


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        ("十二个杯子", (12,)),
        ("二十", (20,)),
        ("一百零五", (105,)),
        ("两个", (2,)),
        ("兩隻貓", (2,)),
        ("第二个杯子", (2,)),
        ("十", (10,)),
        ("三千", (COUNT_VALUE_MAX + 1,)),
        ("三万", (COUNT_VALUE_MAX + 1,)),
        ("thêm 3 cái cốc", (3,)),
        ("أضف ٣ أكواب", (3,)),
        ("तीन ३ कप", (3,)),
        ("add 3-4 mugs", (3, 4)),
        ("1,000 grains", (1, 0)),
        ("add three mugs", ()),
        ("thêm ba cái cốc", ()),
        ("0003", (3,)),
    ],
)
def test_supported_numerals_read_structurally(span: str, expected: tuple[int, ...]) -> None:
    assert numeral_values(span) == expected


@pytest.mark.parametrize(
    "span",
    ["二三", "五零", "十十", "百", "千百", "万", "三万万", "①", "x²", "Ⅻ", "½", "廿", "一亿", "௰"],
)
def test_numerals_outside_the_allowlist_are_unreadable(span: str) -> None:
    with pytest.raises(CountUnreadableError):
        numeral_values(span)


def test_a_huge_digit_run_is_over_the_bound_without_conversion() -> None:
    assert numeral_values("9" * 50_000) == (COUNT_VALUE_MAX + 1,)
    assert numeral_values("0" * 50_000 + "7") == (7,)


@pytest.mark.parametrize(
    ("form", "value", "span", "accepted"),
    [
        (CountForm.DELTA, 3, "Add  THREE mugs", True),
        (CountForm.DELTA, 3, "ba cái cốc", True),
        (CountForm.DELTA, 3, "add 3-4 mugs", False),
        (CountForm.TOTAL, 1, "1,000 grains", False),
        (CountForm.DELTA, 3, "five plates", False),
        (CountForm.DELTA, 3, "", False),
        (CountForm.DELTA, 0, "add three mugs", False),
        (CountForm.DELTA, COUNT_VALUE_MAX + 1, "add three mugs", False),
        (CountForm.ORDINAL, 2, "第二个杯子", True),
        (CountForm.ORDINAL, 3, "第二个杯子", False),
        (CountForm.UNQUANTIFIED, 4, "một vài cái cốc", True),
        (CountForm.UNQUANTIFIED, 4, "一些杯子", False),
        (CountForm.DELTA, 2, "x²", False),
    ],
)
def test_reading_cross_check(form: CountForm, value: int, span: str, accepted: bool) -> None:
    prompt = (
        "Add three mugs, add 3-4 mugs, 1,000 grains, ba cái cốc, 第二个杯子, "
        "một vài cái cốc, 一些杯子, x²."
    )
    assert reading_supported(CountReading(form, value, span), prompt) is accepted


def test_reading_cross_check_rejects_bool_and_oversized_spans() -> None:
    prompt = "add a mug " + "a" * MAX_COUNT_SPAN_CHARACTERS
    assert not reading_supported(CountReading(CountForm.DELTA, True, "add a mug"), prompt)
    long_span = prompt[: MAX_COUNT_SPAN_CHARACTERS + 1]
    assert not reading_supported(CountReading(CountForm.DELTA, 1, long_span), prompt)
    assert objects_to_add(CountReading(CountForm.DELTA, 1, "x"), -1) == AddCount("review")

"""Language-neutral count reading for automatic ADD (decisions 281d, 281e, 282d, 282e).

The placement VLM reads the original prompt and the image in one call and states how the
prompt counts the object (``CountForm``), the number and the verbatim prompt span it read
it from. Nothing here parses a language. The deterministic part is a cross-check over
every numeral system Unicode encodes: every numeral in the cited span must be one value,
equal to the reading. Word numerals ("three", "ba", "drei") carry no digit, so a
digit-free span is accepted and final verification decides.

Fail-closed allowlist: a numeral character is read only as a decimal digit (``Nd``, any
script, one script per run) or as a structural Han numeral from ``_HAN_DIGITS`` and
``_HAN_UNITS``. Any other character with a Unicode numeric value (circled, superscript,
Roman, fractions, other ideographs) makes the span unreadable, so it cannot hide a value.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

# Protocol-bound: the reply's count field and the C2 count grammar share this ceiling.
COUNT_VALUE_MAX: Final = 999
# Protocol-bound: a cited span is a phrase of the prompt, not the prompt itself.
MAX_COUNT_SPAN_CHARACTERS: Final = 256

_HAN_DIGITS: Final[dict[str, int]] = {
    "零": 0,
    "\u3007": 0,  # IDEOGRAPHIC NUMBER ZERO, escaped so it is not read as a Latin O
    "一": 1,
    "二": 2,
    "两": 2,
    "兩": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_HAN_UNITS: Final[dict[str, int]] = {"十": 10, "百": 100, "千": 1000}
_HAN_MYRIAD: Final[dict[str, int]] = {"万": 10_000, "萬": 10_000}
_HAN_NUMERALS: Final = frozenset((*_HAN_DIGITS, *_HAN_UNITS, *_HAN_MYRIAD))
# A run longer than this already exceeds ``COUNT_VALUE_MAX``; it is never converted, so a
# hostile span cannot reach the interpreter's integer-conversion limit.
_MAX_SIGNIFICANT_DIGITS: Final = len(str(COUNT_VALUE_MAX))


class CountForm(StrEnum):
    """How the original prompt counts the object (decisions 281d, 281e, 282e)."""

    # "add 3 mugs": 3 more, whatever is visible.
    DELTA = "delta"
    # "make it 3 mugs", "there are 3 mugs": the image ends with 3.
    TOTAL = "total"
    # "a second mug": the M-th instance.
    ORDINAL = "ordinal"
    # "add some mugs": the VLM chooses how many and the choice is recorded.
    UNQUANTIFIED = "unquantified"


class CountUnreadableError(ValueError):
    """The cited span holds a numeral this module cannot read; the reading refuses."""


def numeral_values(span: str) -> tuple[int, ...]:
    """Every numeral value in ``span``, in order; raises ``CountUnreadableError`` on doubt.

    A value above ``COUNT_VALUE_MAX`` is returned as ``COUNT_VALUE_MAX + 1``.
    """

    values: list[int] = []
    position = 0
    while position < len(span):
        character = span[position]
        if unicodedata.decimal(character, None) is not None:
            end = position
            while end < len(span) and unicodedata.decimal(span[end], None) is not None:
                end += 1
            values.append(_decimal_run(span[position:end]))
            position = end
        elif character in _HAN_NUMERALS:
            end = position
            while end < len(span) and span[end] in _HAN_NUMERALS:
                end += 1
            values.append(_han_run(span[position:end]))
            position = end
        elif unicodedata.numeric(character, None) is not None:
            raise CountUnreadableError("the span holds a numeral outside the supported systems")
        else:
            position += 1
    return tuple(values)


def _decimal_run(run: str) -> int:
    # One script per run: the digit zero of every character must be the same code point,
    # so "1" followed by an Arabic-Indic digit is not silently read as one number.
    zeros = {ord(character) - unicodedata.decimal(character) for character in run}
    if len(zeros) != 1:
        raise CountUnreadableError("a digit run mixes numeral systems")
    significant = run.lstrip(chr(next(iter(zeros))))
    if len(significant) > _MAX_SIGNIFICANT_DIGITS:
        return COUNT_VALUE_MAX + 1
    value = 0
    for character in significant:
        value = value * 10 + unicodedata.decimal(character)
    return min(value, COUNT_VALUE_MAX + 1)


def _han_run(run: str) -> int:
    """A structural Han numeral (十二 = 12, 一百零五 = 105, 两 = 2); doubt raises."""

    total = 0
    section = 0
    digit: int | None = None
    last_unit = 10_000
    myriad_seen = False
    for character in run:
        if character in _HAN_DIGITS:
            value = _HAN_DIGITS[character]
            if digit is not None and digit != 0:
                # "二三" or "五零" lists digits ("2 or 3", a year); it is not one count.
                # Only the zero placeholder may precede a digit ("一百零五").
                raise CountUnreadableError("a Han numeral run lists digits")
            digit = value
        elif character in _HAN_UNITS:
            unit = _HAN_UNITS[character]
            if unit >= last_unit:
                raise CountUnreadableError("a Han numeral run repeats or raises a unit")
            if digit is None:
                if unit != 10 or section or total:
                    raise CountUnreadableError("a Han unit has no digit")
                digit = 1
            if digit == 0:
                raise CountUnreadableError("a Han unit follows zero")
            section += digit * unit
            digit = None
            last_unit = unit
        else:
            if myriad_seen or (section == 0 and not digit):
                raise CountUnreadableError("a Han myriad is repeated or empty")
            total += (section + (digit or 0)) * _HAN_MYRIAD[character]
            section, digit, last_unit, myriad_seen = 0, None, 10_000, True
    return min(total + section + (digit or 0), COUNT_VALUE_MAX + 1)


def _comparable(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


@dataclass(frozen=True, slots=True)
class CountReading:
    """The VLM's reading of how many objects the prompt asks for."""

    form: CountForm
    value: int
    span: str


def reading_supported(reading: CountReading, original_prompt: str) -> bool:
    """The deterministic cross-check of one reading against the original prompt.

    The span must occur in the original prompt (NFC, case and whitespace insensitive) and
    every numeral in it must be the one stated value. An unquantified reading cites no
    numeral; a quantified one may cite a digit-free span (a word numeral in any language).
    """

    if type(reading.value) is not int or not 1 <= reading.value <= COUNT_VALUE_MAX:
        return False
    span = _comparable(reading.span)
    if len(reading.span) > MAX_COUNT_SPAN_CHARACTERS or not span:
        return False
    if span not in _comparable(original_prompt):
        return False
    try:
        values = numeral_values(span)
    except CountUnreadableError:
        return False
    if reading.form is CountForm.UNQUANTIFIED:
        return not values
    return all(value == reading.value for value in values)


@dataclass(frozen=True, slots=True)
class AddCount:
    """How many objects one kind adds, or why it adds none.

    ``outcome`` is ``add`` with ``count >= 1``; ``nothing`` when the image already shows
    the requested instance (decision 282e); ``review`` when the reading and the image
    disagree so no count can be trusted.
    """

    outcome: Literal["add", "nothing", "review"]
    count: int = 0


def objects_to_add(reading: CountReading, visible: int) -> AddCount:
    """Decisions 281d/281e/282e: delta adds N; total tops up; ordinal adds one at most."""

    if type(visible) is not int or visible < 0:
        return AddCount("review")
    value = reading.value
    if reading.form in {CountForm.DELTA, CountForm.UNQUANTIFIED}:
        return AddCount("add", value)
    if reading.form is CountForm.TOTAL:
        missing = value - visible
        return AddCount("add", missing) if missing >= 1 else AddCount("review")
    if visible == value - 1:
        return AddCount("add", 1)
    if visible >= value:
        return AddCount("nothing")
    return AddCount("review")


def spans_overlap(left: str, right: str) -> bool:
    """Whether one cited count span contains the other after comparison normalization.

    Two object kinds that cite the same phrase (or one inside the other) read one count
    twice; the multi-kind check refuses that instead of guessing which kind it names.
    """

    first, second = _comparable(left), _comparable(right)
    return bool(first) and bool(second) and (first in second or second in first)


__all__ = [
    "COUNT_VALUE_MAX",
    "MAX_COUNT_SPAN_CHARACTERS",
    "AddCount",
    "CountForm",
    "CountReading",
    "CountUnreadableError",
    "numeral_values",
    "objects_to_add",
    "reading_supported",
    "spans_overlap",
]

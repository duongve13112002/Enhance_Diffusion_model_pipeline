"""Language-neutral count reading for automatic ADD (decisions 281d, 281e, 282d, 282e).

The placement VLM reads the original prompt and the image in one call and states how the
prompt counts the object (``CountForm``), the number and the verbatim prompt span it read
it from. Nothing here parses a language. The deterministic part is a cross-check over
every numeral system Unicode encodes, and it fails closed:

- A cited span must occur in the prompt on whole numeral tokens: it never starts or ends
  inside one, so "2" cannot be read out of "12" nor "十" out of "十一".
- A ``delta`` or ``total`` reading must cite at least one numeral, and every numeral it
  cites must be the stated value. A word numeral ("three", "ba", "drei") is not a numeral
  here: such a count is read as ``unquantified`` (the VLM's choice, recorded) and final
  verification decides. A digit-free span supports only ``unquantified`` and ``ordinal``
  (which adds at most one, decision 282e).
- ``prompt_numerals_covered``: a digit-free reading stands only when every numeral token
  of the prompt lies inside a numeral-bearing span of the same plan, so "add 3 mugs" can
  never be read as "mugs" with a count of the VLM's choosing.

Fail-closed allowlist: a numeral token is read only as a run of decimal digits (``Nd``,
any script, one script per run) or as a structural Han numeral from ``_HAN_DIGITS``,
``_HAN_UNITS`` and ``_HAN_MYRIAD``. Any other character with a Unicode numeric value
(circled, superscript, Roman, fractions, other ideographs), a mix of systems, or a token
whose numerals are joined by punctuation or a space ("1,200", "3-4", "1 000") makes the
span unreadable, so it cannot hide a value.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

# Protocol-bound parser bound, not a product limit: the reply's count field, the digit
# reader below reads 1 to this value, so a hostile span is never
# converted into an unbounded integer. A cited numeral above it is refused by name
# (``count_above_bound``, ``REPLY_BOUNDS``) instead of being clamped or ignored.
COUNT_VALUE_MAX: Final = 999
# Protocol-bound: a cited span is a phrase of the prompt, not the prompt itself.
MAX_COUNT_SPAN_CHARACTERS: Final = 256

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


def _numeral_character(character: str) -> bool:
    return unicodedata.numeric(character, None) is not None


def _numeric_letter(character: str) -> int | None:
    """An integral Unicode numeric letter, or a letter-number zero, without a script table."""

    number = unicodedata.numeric(character, None)
    if (
        number is None
        or number < 0
        or not number.is_integer()
        or not (character.isalpha() or (number == 0 and unicodedata.category(character) == "Nl"))
    ):
        return None
    return int(number)


def _joiner(character: str) -> bool:
    # Punctuation, a math symbol or a space between two numeral characters makes them one
    # token: digit groups ("1,200", "1 000", "1٬200"), decimals, ranges ("3-4"), dates.
    category = unicodedata.category(character)
    return category[0] == "P" or category in {"Zs", "Sm"}


def numeral_tokens(text: str) -> tuple[tuple[int, int], ...]:
    """The ``(start, end)`` of every numeral token of ``text``, in order.

    A token is a maximal run of numeral characters (decimal digits of any script, Han
    numerals, any other character with a Unicode numeric value), where one joining
    character between two numeral characters continues the run.
    """

    tokens: list[tuple[int, int]] = []
    position = 0
    while position < len(text):
        if not _numeral_character(text[position]):
            position += 1
            continue
        end = position + 1
        while end < len(text):
            if _numeral_character(text[end]):
                end += 1
            elif end + 1 < len(text) and _joiner(text[end]) and _numeral_character(text[end + 1]):
                end += 2
            else:
                break
        tokens.append((position, end))
        position = end
    return tuple(tokens)


def numeral_values(span: str) -> tuple[int, ...]:
    """The value of every numeral token in ``span``, in order; raises on doubt.

    A value above ``COUNT_VALUE_MAX`` is returned as ``COUNT_VALUE_MAX + 1``.
    """

    values: list[int] = []
    for start, end in numeral_tokens(span):
        token = span[start:end]
        if all(unicodedata.decimal(character, None) is not None for character in token):
            values.append(_decimal_run(token))
        elif all(_numeric_letter(character) is not None for character in token):
            values.append(_numeric_letter_run(token))
        else:
            raise CountUnreadableError(
                "a numeral token joins numbers, mixes systems or uses an unsupported numeral"
            )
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


def _numeric_letter_run(run: str) -> int:
    """Decimal digit/unit arithmetic over Unicode numeric values; doubtful sequences refuse.

    A scalar's Unicode numeric value is authoritative. A sequence accepts decimal digits
    and decreasing powers of ten; no natural-language numeral word is interpreted.
    """

    section = 0
    digit: int | None = None
    last_unit: int | None = None
    if len(run) == 1:
        return min(int(unicodedata.numeric(run)), COUNT_VALUE_MAX + 1)
    for character in run:
        value = _numeric_letter(character)
        assert value is not None
        if value < 10:
            if digit is not None and digit != 0:
                # "二三" or "五零" lists digits ("2 or 3", a year); it is not one count.
                # Only the zero placeholder may precede a digit ("一百零五").
                raise CountUnreadableError("a numeric-letter run lists digits")
            digit = value
        else:
            unit = value
            # Decimal place units are powers of ten, not a hand-written symbol vocabulary.
            place = unit
            while place > 1 and place % 10 == 0:
                place //= 10
            if place != 1 or (last_unit is not None and unit >= last_unit):
                raise CountUnreadableError("a numeric-letter run repeats or raises a unit")
            if digit is None:
                if unit != 10 or section:
                    raise CountUnreadableError("a numeric unit has no digit")
                digit = 1
            if digit == 0:
                raise CountUnreadableError("a numeric unit follows zero")
            section += digit * unit
            digit = None
            last_unit = unit
    return min(section + (digit or 0), COUNT_VALUE_MAX + 1)


def _comparable(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


@dataclass(frozen=True, slots=True)
class CountReading:
    """The VLM's reading of how many objects the prompt asks for."""

    form: CountForm
    value: int
    span: str


def _anchored_starts(span: str, prompt: str) -> tuple[int, ...]:
    """Where ``span`` occurs in ``prompt`` without cutting a numeral token (both comparable)."""

    interior = {
        boundary for start, end in numeral_tokens(prompt) for boundary in range(start + 1, end)
    }
    starts: list[int] = []
    index = prompt.find(span)
    while index != -1:
        if index not in interior and index + len(span) not in interior:
            starts.append(index)
        index = prompt.find(span, index + 1)
    return tuple(starts)


def reading_supported(reading: CountReading, original_prompt: str) -> bool:
    """The deterministic cross-check of one reading against the original prompt.

    The span must occur in the original prompt (NFC, case and whitespace insensitive) on
    whole numeral tokens. ``delta`` and ``total`` need at least one cited numeral and every
    cited numeral equal to the value; ``unquantified`` cites none; ``ordinal`` cites none
    or only its value.
    """

    if type(reading.value) is not int or not 1 <= reading.value <= COUNT_VALUE_MAX:
        return False
    span = _comparable(reading.span)
    if len(reading.span) > MAX_COUNT_SPAN_CHARACTERS or not span:
        return False
    if not _anchored_starts(span, _comparable(original_prompt)):
        return False
    try:
        values = numeral_values(span)
    except CountUnreadableError:
        return False
    if reading.form is CountForm.UNQUANTIFIED:
        return not values
    if not values:
        return reading.form is CountForm.ORDINAL
    return all(value == reading.value for value in values)


def count_above_bound(reading: CountReading) -> bool:
    """Whether the cited span states a count above the parser bound ``COUNT_VALUE_MAX``."""

    if len(reading.span) > MAX_COUNT_SPAN_CHARACTERS:
        return False
    try:
        values = numeral_values(_comparable(reading.span))
    except CountUnreadableError:
        return False
    return any(value > COUNT_VALUE_MAX for value in values)


def prompt_numerals_covered(readings: Iterable[CountReading], original_prompt: str) -> bool:
    """Whether the plan's digit-free readings may stand next to the prompt's numerals.

    A reading that cites no numeral (``unquantified`` or ``ordinal``) is accepted only
    when every numeral token of the prompt lies inside an anchored occurrence of a span
    that a reading of the same plan cites with numerals. Otherwise the VLM could cite
    "mugs" for "add 3 mugs" and choose its own count.
    """

    prompt = _comparable(original_prompt)
    numeral_spans: list[str] = []
    digit_free = False
    for reading in readings:
        span = _comparable(reading.span)
        try:
            cited = numeral_values(span)
        except CountUnreadableError:
            return False
        if cited:
            numeral_spans.append(span)
        else:
            digit_free = True
    if not digit_free:
        return True
    covered = [
        (start, start + len(span))
        for span in numeral_spans
        for start in _anchored_starts(span, prompt)
    ]
    return all(
        any(left <= start and end <= right for left, right in covered)
        for start, end in numeral_tokens(prompt)
    )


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
    "count_above_bound",
    "numeral_tokens",
    "numeral_values",
    "objects_to_add",
    "prompt_numerals_covered",
    "reading_supported",
    "spans_overlap",
]

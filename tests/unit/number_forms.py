"""Independent spelling oracle for 1..999 used by the R-195 quantity tests (test-only).

Written separately from ``observation_audit`` so a table or arithmetic error in the parser
cannot make the expected spelling wrong in the same way.
"""

from __future__ import annotations

_UNITS = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
    "nineteen",
]  # fmt: skip
_TENS = [
    "zero", "ten", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
]  # fmt: skip
_IRREGULAR_ORDINAL = {
    "one": "first",
    "two": "second",
    "three": "third",
    "five": "fifth",
    "eight": "eighth",
    "nine": "ninth",
    "twelve": "twelfth",
}


def _below_hundred(n: int, *, hyphen: bool) -> str:
    if n < 20:
        return _UNITS[n]
    tens, unit = divmod(n, 10)
    if unit == 0:
        return _TENS[tens]
    return f"{_TENS[tens]}{'-' if hyphen else ' '}{_UNITS[unit]}"


def cardinal_words(
    n: int, *, hyphen: bool = False, article: bool = False, joiner: bool = True
) -> str:
    """Spell n; ``article`` writes 100..199 as "a hundred ...", ``joiner`` the "and"."""

    assert 1 <= n <= 999
    hundreds, rest = divmod(n, 100)
    if hundreds == 0:
        return _below_hundred(rest, hyphen=hyphen)
    head = "a hundred" if article and hundreds == 1 else f"{_UNITS[hundreds]} hundred"
    if rest == 0:
        return head
    return f"{head} {'and ' if joiner else ''}{_below_hundred(rest, hyphen=hyphen)}"


def _ordinal_of_word(word: str) -> str:
    if word in _IRREGULAR_ORDINAL:
        return _IRREGULAR_ORDINAL[word]
    if word.endswith("y"):
        return word[:-1] + "ieth"
    return word + "th"


def ordinal_words(
    n: int, *, hyphen: bool = False, article: bool = False, joiner: bool = True
) -> str:
    """ "twenty first", "a hundred and first"; n from 2."""

    assert 2 <= n <= 999
    text = cardinal_words(n, hyphen=hyphen, article=article, joiner=joiner)
    head, separator, last = text.rpartition("-" if hyphen and "-" in text else " ")
    return f"{head}{separator}{_ordinal_of_word(last)}"


def digit_ordinal(n: int) -> str:
    """ "21st", "22nd", "23rd", "11th", "111th"."""

    assert 2 <= n <= 999
    if n % 100 in (11, 12, 13):
        return f"{n}th"
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def cardinal_forms(n: int) -> list[str]:
    """Every accepted spelling of the cardinal n."""

    forms = [str(n), cardinal_words(n), cardinal_words(n, hyphen=True)]
    if n >= 100:
        forms.append(cardinal_words(n, joiner=False))
        forms.append(cardinal_words(n, hyphen=True, joiner=False))
        if n < 200:
            forms.append(cardinal_words(n, article=True))
            forms.append(cardinal_words(n, article=True, hyphen=True))
    return sorted(set(forms))


def duration_ambiguous(n: int) -> bool:
    """Whether the ordinal's words end in "<tens> second" ("thirty-second timer")."""

    return n % 100 in range(22, 93, 10)


def ordinal_forms(n: int) -> list[str]:
    """Every accepted spelling of the ordinal n (n from 2).

    The words of a "<tens> second" ordinal (22, 32, ..., 92, 122, ...) are a possible duration,
    so only its digit form ("32nd") is accepted.
    """

    if duration_ambiguous(n):
        return [digit_ordinal(n)]
    forms = [digit_ordinal(n), ordinal_words(n), ordinal_words(n, hyphen=True)]
    if n >= 100:
        forms.append(ordinal_words(n, joiner=False))
        if n < 200:
            forms.append(ordinal_words(n, article=True))
    return sorted(set(forms))

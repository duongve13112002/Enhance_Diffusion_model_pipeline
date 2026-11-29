"""Text carriers: the pieces of expected text a planner reply binds to the prompt (T-E2d).

A carrier is a requirement the planner tagged with the ``text`` change kind: an identity item
(the text must appear) or a flagged negative item (the old text must go). The expected text is
never a string the model typed: it is the prompt's own bytes at a span the application bound, so
the model can choose a span but cannot invent or translate content. A planner splits a long quote
into consecutive short items (the atomic-excerpt limit), so adjacent pieces are joined back into
``raw[first.start:last.end]`` here.

Everything is pure and script-neutral: whitespace, Unicode categories and the quote pairs of
``text_check`` decide, never a word list. The join is fail closed: a doubtful gap leaves two
pieces apart, and ``text_expectations`` turns an unjoined or overlapping pair into a refusal
instead of a guess.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.text_check import QUOTE_CHARACTERS, QUOTE_PAIRS, strict_key

Polarity = Literal["present", "absent"]
CarrierRole = Literal["present", "absent", "invalid", "not_text"]

# Protocol-bound: an apostrophe between two letters or digits is part of a word, not a delimiter.
_APOSTROPHES: Final = frozenset({"'", "\u2019"})
_CLOSERS: Final[dict[str, tuple[str, ...]]] = {
    opener: tuple(sorted({closer for o, closer in QUOTE_PAIRS if o == opener}))
    for opener in sorted({o for o, _ in QUOTE_PAIRS})
}


@dataclass(frozen=True, slots=True)
class CarrierPiece:
    """One bound requirement span: where it lies, which segment and which way it points."""

    segment: str
    start: int
    end: int
    polarity: Polarity
    requirement_id: str | None = None


@dataclass(frozen=True, slots=True)
class JoinedCarrier:
    """One expected text: ``raw[start:end]`` and the requirements whose pieces it joins."""

    segment: str
    start: int
    end: int
    polarity: Polarity
    requirement_ids: tuple[str, ...]


def carrier_role(
    *,
    kind: RequirementKind,
    change_kind: ChangeKind | None,
    requested_edit: bool,
    negative_target: str | None = None,
) -> CarrierRole:
    """``present`` (identity), ``absent`` (flagged negative), ``invalid`` or ``not_text``.

    ``not_text`` is any requirement the planner did not tag ``text``. A ``text`` tag anywhere
    else is ``invalid``: such a requirement would send a sign's words, a colour or a count to an
    OCR reader, or silently lose the user's text, so the caller refuses the job's text result.
    """

    if kind is RequirementKind.NEGATIVE and negative_target == "text":
        return "absent"
    if change_kind is not ChangeKind.TEXT:
        return "not_text"
    if kind is RequirementKind.IDENTITY and not requested_edit:
        return "present"
    if kind is RequirementKind.NEGATIVE and requested_edit:
        return "absent"
    return "invalid"


def _is_word(char: str) -> bool:
    return char.isalnum() or unicodedata.category(char).startswith("M")


def _is_wide(char: str) -> bool:
    return unicodedata.east_asian_width(char) in ("W", "F")


def _splits_word(left: str, right: str) -> bool:
    # Wide scripts count a unit per two characters (``excerpt_units``), so a cut between two of
    # them is a unit boundary; any other cut between word characters falls inside a word.
    return _is_word(left) and _is_word(right) and not (_is_wide(left) and _is_wide(right))


def on_unit_boundary(raw: str, start: int, end: int) -> bool:
    """True when ``raw[start:end]`` is non-empty and neither edge cuts a word in half."""

    if not 0 <= start < end <= len(raw):
        return False
    if start > 0 and _splits_word(raw[start - 1], raw[start]):
        return False
    return not (end < len(raw) and _splits_word(raw[end - 1], raw[end]))


def occurs_on_unit_boundary(prompt: str, text: str) -> bool:
    """True when ``text`` occurs in ``prompt`` (compared in NFC) at a place that cuts no word.

    The request field's check: ``OPEN`` is not a text of ``The shop REOPENED today``, as the
    planner path refuses a span that cuts a word (``text_carrier_span_invalid``).
    """

    raw = strict_key(prompt)
    start = raw.find(text) if text else -1
    while start >= 0:
        if on_unit_boundary(raw, start, start + len(text)):
            return True
        start = raw.find(text, start + 1)
    return False


def _is_word_apostrophe(raw: str, index: int) -> bool:
    return (
        raw[index] in _APOSTROPHES
        and 0 < index < len(raw) - 1
        and raw[index - 1].isalnum()
        and raw[index + 1].isalnum()
    )


def quoted_spans(raw: str) -> tuple[tuple[int, int], ...]:
    """The text between each opening delimiter and its closing pair, outermost first.

    A word apostrophe is no delimiter; an unclosed opener opens nothing.
    """

    spans: list[tuple[int, int]] = []
    index = 0
    while index < len(raw):
        closers = _CLOSERS.get(raw[index])
        if closers is not None and not _is_word_apostrophe(raw, index):
            close = next(
                (
                    at
                    for at in range(index + 1, len(raw))
                    if raw[at] in closers and not _is_word_apostrophe(raw, at)
                ),
                -1,
            )
            if close >= 0:
                spans.append((index + 1, close))
                index = close + 1
                continue
        index += 1
    return tuple(spans)


def negative_display_span(raw: str, start: int, end: int) -> tuple[int, int] | None:
    """Return the one complete quoted string a negative binds, excluding delimiters."""
    overlaps = [
        (left, right) for left, right in quoted_spans(raw) if left - 1 < end and start < right + 1
    ]
    if len(overlaps) != 1:
        return None
    left, right = overlaps[0]
    if not raw[left:right].strip():
        return None
    if (start, end) == (left, right) or (start < left and right < end):
        return left, right
    return None


def _gap_joins(
    raw: str, gap: str, start: int, end: int, quoted: tuple[tuple[int, int], ...]
) -> bool:
    if gap == "" or gap.isspace():
        return True
    if any(char in QUOTE_CHARACTERS for char in gap):
        return False
    if not all(char.isspace() or unicodedata.category(char).startswith("P") for char in gap):
        return False
    # Punctuation joins only inside one quoted span: outside it, "STOP - LOOK" is not one text.
    return any(open_ <= start and end <= close for open_, close in quoted)


def join_carriers(raw: str, pieces: Iterable[CarrierPiece]) -> tuple[JoinedCarrier, ...]:
    """Join adjacent pieces of one segment and one polarity into prompt substrings.

    Pieces are sorted by ``(segment, start, end)`` first, so the result never depends on the order
    of the planner's items and the pieces of one segment are always next to each other, however
    segments interleave. Identical spans merge their requirement ids; overlapping spans stay apart.
    """

    ordered = sorted(
        set(pieces),
        key=lambda item: (
            item.segment,
            item.start,
            item.end,
            item.polarity,
            item.requirement_id or "",
        ),
    )
    quoted = quoted_spans(raw)
    result: list[JoinedCarrier] = []
    for item in ordered:
        ids = () if item.requirement_id is None else (item.requirement_id,)
        last = result[-1] if result else None
        if last is not None and (last.segment, last.polarity) == (item.segment, item.polarity):
            if (last.start, last.end) == (item.start, item.end):
                result[-1] = JoinedCarrier(
                    last.segment, last.start, last.end, last.polarity, (*last.requirement_ids, *ids)
                )
                continue
            if item.start >= last.end and _gap_joins(
                raw, raw[last.end : item.start], last.start, item.end, quoted
            ):
                result[-1] = JoinedCarrier(
                    last.segment, last.start, item.end, last.polarity, (*last.requirement_ids, *ids)
                )
                continue
        result.append(JoinedCarrier(item.segment, item.start, item.end, item.polarity, ids))
    return tuple(result)

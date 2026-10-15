"""Prompt normalisation and mention windows for automatic concept retrieval (R3-CONCEPT-RETRIEVAL).

The ``word_windows_v1`` mention route reads a free-form prompt in any language without a
model: every span of 1..N words (spaced scripts) or 1..N characters (unspaced scripts) is a
candidate mention; retrieval and the reranker later decide which mention names a concept.

Fail-closed rules:

1. Normalisation removes controls, format characters and every default-ignorable code
   point before NFC, so an invisible character can neither split a negation cue
   (``kh<ZWSP>ông``) nor change a window. Whitespace controls become a space, except the
   newline, which ends a clause.
2. A clause holding a negation, exclusion or zero-quantity cue of the existing cue tables
   (``generation_keyword_gate.denial_cue_spans``; language tables, never concept aliases)
   yields no window at all: the scope is the whole clause, so a postposed or contrastive
   negation is covered, at the cost of over-excluding affirmative words in that clause.
3. The cue tables cover Latin letters up to Vietnamese and the CJK unified ideographs only.
   A clause holding any other letter cannot be proven negation-free; the profile chooses
   ``exclude`` (no window) or ``keep_flagged`` (windows marked ``negation_unverifiable``).
4. Windows never cross a clause delimiter or a boundary between spaced and unspaced runs.
5. More windows than the profile limit refuse the prompt (``window_limit_exceeded``);
   windows are never truncated, which would silently drop the later mentions.

The trigram fold (``trigram_fold``) is the folded copy for the typo channel. It removes
combining marks only after a Latin base letter (plus ``đ``→``d`` and case folding), so
Thai, Lao, Khmer and Myanmar keep their vowel and tone signs (research finding F1); the
legacy ``fold_lexical_text`` is unchanged.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Final, Literal

from image_correction.generation_keyword_gate import denial_cue_spans
from image_correction.knowledge_unicode import is_default_ignorable, letter_script_family

UncoveredScriptNegation = Literal["exclude", "keep_flagged"]
WindowKind = Literal["words", "characters", "whole"]

# Protocol-bound reason codes of the mention stage.
NEGATED_SCOPE_EXCLUDED: Final = "negated_scope_excluded"
NEGATION_UNVERIFIABLE_SCRIPT: Final = "negation_unverifiable_script"
WINDOW_LIMIT_EXCEEDED: Final = "window_limit_exceeded"
NO_MENTIONS: Final = "no_mentions"

# Protocol-bound: characters that end a clause (ASCII and CJK/fullwidth punctuation, line
# and paragraph separators, brackets). A clause is the negation scope and the window bound.
_CLAUSE_DELIMITERS: Final = frozenset(
    ",;.!?:()[]{}\n\u2028\u2029"
    "\uff0c\u3001\u3002\uff1b\uff01\uff1f\uff1a\uff08\uff09"
    "\u3010\u3011\u300c\u300d\u300e\u300f\u2026"
)
# Safety-bound mirror of ``generation_keyword_gate._LATIN_RANGES`` and ``_CJK_RANGE``: the
# letters whose negation cues are listed. A parity test pins both copies equal.
_CUE_LATIN_RANGES: Final = (
    (0x41, 0x5A),
    (0x61, 0x7A),
    (0xC0, 0xD6),
    (0xD8, 0xF6),
    (0xF8, 0x24F),
    (0x1E00, 0x1EFF),
)
_CUE_CJK_RANGE: Final = (0x4E00, 0x9FFF)
# Protocol-bound (research row R9): Unicode character-name prefixes of the scripts written
# without word spaces. Names are stable under the Unicode name stability policy; the
# standard library has no Script property. Hangul is spaced and is read as words.
_UNSPACED_NAME_PREFIXES: Final = (
    "CJK UNIFIED IDEOGRAPH",
    "CJK COMPATIBILITY IDEOGRAPH",
    "IDEOGRAPHIC ITERATION MARK",
    "HIRAGANA",
    "KATAKANA",
    "HALFWIDTH KATAKANA",
    "BOPOMOFO",
    "THAI ",
    "LAO ",
    "KHMER ",
    "MYANMAR ",
)
# Letters with no canonical decomposition that the trigram fold maps explicitly.
_FOLD_LETTERS: Final = str.maketrans({"\N{LATIN SMALL LETTER D WITH STROKE}": "d"})


@dataclass(frozen=True)
class NormalizedQuery:
    """The prompt as retrieval reads it; ``folded`` is a separate copy for the trigram channel."""

    text: str
    folded: str
    removed_characters: int


@dataclass(frozen=True)
class MentionWindow:
    """One candidate mention: ``text`` is ``query.text[start:end]``."""

    start: int
    end: int
    text: str
    folded: str
    kind: WindowKind
    units: int
    negation_unverifiable: bool


@dataclass(frozen=True)
class ExcludedClause:
    start: int
    end: int
    reason: str


@dataclass(frozen=True)
class MentionPlan:
    query: NormalizedQuery
    windows: tuple[MentionWindow, ...]
    excluded: tuple[ExcludedClause, ...]
    refusal: str | None


def _removed(character: str) -> bool:
    category = unicodedata.category(character)
    if category == "Cc":
        return not character.isspace()
    return category in {"Cf", "Cs"} or is_default_ignorable(character)


def normalize_query(value: str) -> NormalizedQuery:
    """NFC text without invisible characters, and its trigram fold."""

    if not isinstance(value, str):
        raise TypeError("prompt must be a string")
    kept: list[str] = []
    removed = 0
    for character in value:
        if _removed(character):
            removed += 1
        elif character != "\n" and unicodedata.category(character) == "Cc":
            kept.append(" ")
        else:
            kept.append(character)
    text = unicodedata.normalize("NFC", "".join(kept))
    return NormalizedQuery(text=text, folded=trigram_fold(text), removed_characters=removed)


def trigram_fold(value: str) -> str:
    """Case-folded NFC text without the combining marks of Latin letters; ``đ``→``d``."""

    decomposed = unicodedata.normalize("NFD", value.casefold().translate(_FOLD_LETTERS))
    kept: list[str] = []
    latin_base = False
    for character in decomposed:
        if unicodedata.category(character).startswith("M"):
            if not latin_base:
                kept.append(character)
            continue
        latin_base = character.isalpha() and letter_script_family(character) == "LATIN"
        kept.append(character)
    return unicodedata.normalize("NFC", "".join(kept))


def _unspaced(character: str) -> bool:
    return unicodedata.name(character, "").startswith(_UNSPACED_NAME_PREFIXES)


def _cue_covered(character: str) -> bool:
    code = ord(character)
    return any(first <= code <= last for first, last in (*_CUE_LATIN_RANGES, _CUE_CJK_RANGE))


def _clauses(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    for position, character in enumerate(text):
        if character in _CLAUSE_DELIMITERS:
            if position > start:
                spans.append((start, position))
            start = position + 1
    if start < len(text):
        spans.append((start, len(text)))
    return spans


_RunKind = Literal["words", "characters"]


def _runs(text: str, start: int, end: int) -> list[tuple[_RunKind, list[tuple[int, int]]]]:
    """Runs of one clause as (kind, unit spans).

    A word is a maximal run of letters, digits and marks; an unspaced character is one
    unit with its marks. Separators join words of one run but end a character run.
    """

    runs: list[tuple[_RunKind, list[tuple[int, int]]]] = []
    kind: _RunKind | None = None
    units: list[tuple[int, int]] = []

    def close() -> None:
        nonlocal kind, units
        if kind is not None and units:
            runs.append((kind, units))
        kind, units = None, []

    position = start
    while position < end:
        character = text[position]
        mark = unicodedata.category(character).startswith("M")
        unit_kind: _RunKind
        if _unspaced(character) and not mark:
            unit_kind = "characters"
        elif character.isalnum() or mark:
            unit_kind = "words"
        else:
            if kind == "characters":
                close()
            position += 1
            continue
        stop = position + 1
        while stop < end:
            following = text[stop]
            if unicodedata.category(following).startswith("M") or (
                unit_kind == "words" and following.isalnum() and not _unspaced(following)
            ):
                stop += 1
            else:
                break
        if unit_kind != kind:
            close()
            kind = unit_kind
        units.append((position, stop))
        position = stop
    close()
    return runs


def _window_count(length: int, largest: int) -> int:
    return sum(length - size + 1 for size in range(1, min(largest, length) + 1))


def _positive(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def word_windows(
    query: NormalizedQuery,
    *,
    max_words: int,
    max_unspaced_characters: int,
    max_windows: int,
    include_whole_prompt: bool,
    uncovered_script_negation: UncoveredScriptNegation,
) -> MentionPlan:
    """The ``word_windows_v1`` mention plan of a normalised prompt (module rules 2-5)."""

    if not isinstance(query, NormalizedQuery):
        raise TypeError("query must be a NormalizedQuery")
    _positive("max_words", max_words)
    _positive("max_unspaced_characters", max_unspaced_characters)
    _positive("max_windows", max_windows)
    if not isinstance(include_whole_prompt, bool):
        raise ValueError("include_whole_prompt must be a boolean")
    if uncovered_script_negation not in ("exclude", "keep_flagged"):
        raise ValueError("uncovered_script_negation must be exclude or keep_flagged")
    text = query.text
    cues = denial_cue_spans(text)
    excluded: list[ExcludedClause] = []
    kept: list[tuple[int, int, bool]] = []
    for start, end in _clauses(text):
        if any(low < end and start < high for low, high in cues):
            excluded.append(ExcludedClause(start, end, NEGATED_SCOPE_EXCLUDED))
            continue
        uncovered = any(
            character.isalpha() and not _cue_covered(character) for character in text[start:end]
        )
        if uncovered and uncovered_script_negation == "exclude":
            excluded.append(ExcludedClause(start, end, NEGATION_UNVERIFIABLE_SCRIPT))
            continue
        kept.append((start, end, uncovered))
    planned: list[tuple[_RunKind, list[tuple[int, int]], bool]] = []
    total = 0
    for start, end, flagged in kept:
        for kind, units in _runs(text, start, end):
            largest = max_words if kind == "words" else max_unspaced_characters
            total += _window_count(len(units), largest)
            planned.append((kind, units, flagged))
    whole: tuple[int, int] | None = None
    stripped = text.strip()
    if include_whole_prompt and not excluded and stripped:
        low = len(text) - len(text.lstrip())
        whole = (low, low + len(stripped))
        # Skip it only when a planned window already equals it: one run spans the prompt
        # and fits its kind's limit (a longer run has no window of its full length).
        if any(
            units[0][0] == whole[0]
            and units[-1][1] == whole[1]
            and len(units) <= (max_words if kind == "words" else max_unspaced_characters)
            for kind, units, _ in planned
        ):
            whole = None
        else:
            total += 1
    if total > max_windows:
        return MentionPlan(query, (), tuple(excluded), WINDOW_LIMIT_EXCEEDED)
    windows: list[MentionWindow] = []
    for kind, units, flagged in planned:
        largest = max_words if kind == "words" else max_unspaced_characters
        for size in range(1, min(largest, len(units)) + 1):
            for first in range(len(units) - size + 1):
                low, high = units[first][0], units[first + size - 1][1]
                span = text[low:high]
                windows.append(
                    MentionWindow(low, high, span, trigram_fold(span), kind, size, flagged)
                )
    if whole is not None:
        span = text[whole[0] : whole[1]]
        unit_total = sum(len(units) for _, units, _ in planned)
        windows.append(
            MentionWindow(
                whole[0],
                whole[1],
                span,
                trigram_fold(span),
                "whole",
                unit_total,
                any(flagged for _, _, flagged in planned),
            )
        )
    windows.sort(key=lambda window: (window.start, window.end, window.kind))
    refusal = None if windows else NO_MENTIONS
    return MentionPlan(query, tuple(windows), tuple(excluded), refusal)


__all__ = [
    "NEGATED_SCOPE_EXCLUDED",
    "NEGATION_UNVERIFIABLE_SCRIPT",
    "NO_MENTIONS",
    "WINDOW_LIMIT_EXCEEDED",
    "ExcludedClause",
    "MentionPlan",
    "MentionWindow",
    "NormalizedQuery",
    "UncoveredScriptNegation",
    "WindowKind",
    "normalize_query",
    "trigram_fold",
    "word_windows",
]

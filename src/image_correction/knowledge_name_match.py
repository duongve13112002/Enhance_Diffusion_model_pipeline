"""Name keys of numeral-bearing proper names (R3-NAME-IDENTITY P3, decisions 355 and 380).

A numeral in a generation keyword ("Landmark 81", "Henry VIII", "Apollo Eleven") is lifted
only when the knowledge service holds an approved concept whose preferred label or alias has
the same name key as the ENTITY excerpt. ``name-key-v1`` (protocol-bound;
``auto-bundle-request-v2`` names it):

1. ``fold_lexical_text`` (the lexical shadow fold: ``đ``→``d``, NFD, drop nonspacing marks,
   casefold, NFC), then drop ASCII spaces and hyphens only, so "Landmark 81",
   "LANDMARK-81" and "landmark81" share the key ``landmark81``.
2. Allowlist: every remaining character is a letter with no numeric value, a spacing or
   nonspacing mark on a letter or mark, or an ASCII digit; the key holds at least one
   letter. Anything else (another space or punctuation character, a fullwidth,
   superscript, circled, Roman or non-ASCII digit, a numeric letter such as ``五``, an
   enclosing mark or a mark on a digit) has no key, so it never matches. The key proves no
   numeral by itself: the gate proved it on the prompt, the label side only needs equality.
3. Distinct numerals never share a key (invariant: a dropped separator never leaves a numeral
   boundary ambiguous). The ASCII digit runs of the text must equal those of the key ("Route
   1-10", "Area 5-1", "Boeing 7 47" and a mark between digits have no key); two numeral
   tokens (a digit run or a Roman token of I, V, X, L) never meet across a dropped space or
   hyphen ("Louis X IV", "Henry V III"); and a Roman numeral token never has a boundary that
   could sit one character elsewhere and read as another well-formed Roman numeral of any
   size, the adjacent characters being Roman letters (I V X L C D M): "Hari II" (read "Har
   III"), "Hal IV" (read "Hali V"), "Basil II" (read "Basi LII"), "Richard III" ("Richar
   DIII"), "Henry V Iron" (read "Henry VI Ron") have no key, while "Har III", "Louis XIV",
   "Alexander VI" and "Henry VIII Crown" keep theirs. Of any two texts that differ only by
   such a boundary shift at most one has a key. Letter-letter separators are dropped on
   purpose ("Land mark 81" is "Landmark 81"). Residual: a word that is itself glued to a
   Roman-looking tail ("Levi" against "Le VI") shares the key of the separated spelling;
   the key carries no boundary marker. A worded numeral cannot be checked here (no table):
   ``number_word_overlap`` lets the prompt side drop the key of "Apollo Fourteen" (read
   "Four Teen") and "Route Sixty Six"; the label side, which holds no table, cannot refuse.
4. Exact equality only: no fuzzy, prefix or containment match ("landmak81" and
   "Landmark 81 Tower" do not match "Landmark 81").

The module is pure; the label keys are read per record from the snapshot's frozen evidence
document, never cached across calls or snapshots.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Collection, Sequence
from typing import Final

from pydantic import ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.knowledge_text_projection import fold_lexical_text
from image_correction.references import LifecycleState, ReferenceConcept

NAME_KEY_VERSION: Final = "name-key-v1"
# Protocol-bound: a name key is at most the editor subject bound (the ENTITY excerpt it
# comes from is a roster subject).
MAX_NAME_KEY_CHARACTERS: Final = 256
# Protocol-bound: the only separators the key drops.
_DROPPED: Final = frozenset(" -")
# Safety-bound: the only numerals a key may hold. Other decimal digits are stable under
# NFKC but read as other numbers to a user of another script; they stay refused.
_DIGITS: Final = frozenset("0123456789")
# Safety-bound: the mark categories a key may hold, each only on a letter or another mark
# (spacing and nonspacing combining marks; never an enclosing mark, Me).
_KEY_MARKS: Final = frozenset({"Mn", "Mc"})
# Safety-bound: the maximal ASCII digit runs, the numerals a key must keep apart.
_DIGIT_RUN: Final = re.compile(r"[0-9]+", re.ASCII)
# Safety-bound: where a dropped separator may not join two numeral tokens (a digit run or a
# Roman numeral token of the gate's range, I V X L).
_SEPARATOR_RUN: Final = re.compile(r"[ \-]+")
_NUMERAL_TOKEN: Final = re.compile(r"[0-9]+|[ivxl]+")
# Safety-bound: the seven Roman letters and the shape of a well-formed Roman numeral of any
# size. A boundary shift is ambiguous only when the characters it moves are Roman letters and
# the result is such a numeral ("D" + "III", "L" + "II"); the gate's I-LXXXIX is no limit here
# because a label side is not gated.
_ROMAN_LETTERS: Final = frozenset("ivxlcdm")
_ROMAN_NUMERAL: Final = re.compile(r"m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})")


class NameMatchError(ValueError):
    """A snapshot evidence document has no readable concept list."""


def _folded(text: str) -> str:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return fold_lexical_text(text)


def compact_name_text(text: str) -> str:
    """``text`` folded like a name key, with spaces and hyphens dropped, and no allowlist."""

    return "".join(char for char in _folded(text) if char not in _DROPPED)


def _bare(token: str) -> str:
    return "".join(char for char in token if unicodedata.category(char)[0] != "M")


def _numeral_token(token: str) -> bool:
    return _NUMERAL_TOKEN.fullmatch(_bare(token)) is not None


def _boundary_shiftable(tokens: Sequence[str]) -> bool:
    """True when a Roman numeral token has a boundary that could read as another numeral.

    The separator beside the token is dropped, so characters of the adjacent token that are
    Roman letters may belong to the numeral ("Hari II" is "Har III"), and the numeral's own
    letters may belong to the name. A numeral token is any separator-delimited token that is
    a well-formed Roman numeral of any size ("Di" and "Mix" are, and are checked too). Only
    the grown reading is refused: the shrunk partner ("Har III") then keeps the only key, so
    no two readings share one.
    """

    bare = [_bare(token) for token in tokens]
    for index, token in enumerate(bare):
        if not token or not _ROMAN_LETTERS.issuperset(token) or not _ROMAN_NUMERAL.fullmatch(token):
            continue
        if index:
            left = bare[index - 1]
            for size in range(1, len(left) + 1):
                tail = left[-size:]
                if not _ROMAN_LETTERS.issuperset(tail):
                    break
                if _ROMAN_NUMERAL.fullmatch(tail + token):
                    return True
        if index + 1 < len(bare):
            right = bare[index + 1]
            for size in range(1, len(right) + 1):
                head = right[:size]
                if not _ROMAN_LETTERS.issuperset(head):
                    break
                if _ROMAN_NUMERAL.fullmatch(token + head):
                    return True
    return False


def name_key(text: str) -> str | None:
    """The ``name-key-v1`` key of ``text``, or None when it has none (see the module doc)."""

    folded = _folded(text)
    compact = "".join(char for char in folded if char not in _DROPPED)
    if not compact or len(compact) > MAX_NAME_KEY_CHARACTERS:
        return None
    letter = False
    previous = ""
    for char in compact:
        category = unicodedata.category(char)
        if char in _DIGITS:
            pass
        elif unicodedata.numeric(char, None) is not None:
            return None
        elif category[0] == "L":
            letter = True
        elif category not in _KEY_MARKS or previous in _DIGITS or not previous:
            # An enclosing mark, or a mark on a digit or at the start, changes what the
            # digit reads as ("8" in a circle); it is never part of a key.
            return None
        previous = char
    if not letter or _DIGIT_RUN.findall(text) != _DIGIT_RUN.findall(compact):
        # A separator or a removed mark between digits would merge two numbers ("1-10").
        return None
    tokens = [token for token in _SEPARATOR_RUN.split(folded) if token]
    if any(
        _numeral_token(left) and _numeral_token(right) for left, right in itertools.pairwise(tokens)
    ) or _boundary_shiftable(tokens):
        return None
    return compact


def number_word_overlap(text: str, words: Collection[str]) -> bool:
    """True when a number word of ``text`` shares letters with a different number word.

    ``words`` are the folded cardinal number words of the caller's tables. The compact form
    drops the separators, so "Fourteen" also reads "Four Teen" and "Su Nove" holds "uno": a
    worded numeral whose letters another number word overlaps, at any alignment, is
    ambiguous, and the caller sends no key for it. The label side holds no table, so only the
    prompt side can refuse. Number words that merely sit side by side do not overlap.
    """

    tokens = [token for token in _SEPARATOR_RUN.split(_folded(text)) if token]
    compact = "".join(tokens)
    spans: list[tuple[int, int]] = []
    offset = 0
    for token in tokens:
        if token in words:
            spans.append((offset, offset + len(token)))
        offset += len(token)
    for start, end in spans:
        for other in words:
            position = compact.find(other) if other else -1
            while position != -1:
                stop = position + len(other)
                if position < end and stop > start and (position, stop) != (start, end):
                    return True
                position = compact.find(other, position + 1)
    return False


def concept_name_keys(evidence_document: str) -> frozenset[str]:
    """Name keys of every active concept label and alias a snapshot record joined.

    ``evidence_document`` is ``RetrievalRecord.evidence_document`` (bound into the snapshot
    by ``records_sha256``): each ``evidence`` item's ``subject`` is the joined assertion
    subject, a concept or an asset. Only concepts count; a label with no key adds nothing.
    Raises ``NameMatchError`` when the document or a concept in it does not validate.
    """

    try:
        document = loads_bounded(evidence_document, max_depth=MAX_STORED_JSON_DEPTH)
        items = document["evidence"]
        if not isinstance(items, list):
            raise TypeError("evidence must be a list")
        keys: set[str] = set()
        for item in items:
            subject = item["subject"]
            if not isinstance(subject, dict):
                raise TypeError("subject must be an object")
            if "concept_id" not in subject:
                continue
            concept = ReferenceConcept.model_validate(subject)
            if concept.lifecycle_state is not LifecycleState.ACTIVE:
                continue
            for label in (concept.preferred_label, *concept.labels.values()):
                key = name_key(label)
                if key is not None:
                    keys.add(key)
    except (KeyError, TypeError, ValueError, ValidationError):
        raise NameMatchError("snapshot evidence has no readable concept list") from None
    return frozenset(keys)


__all__ = [
    "MAX_NAME_KEY_CHARACTERS",
    "NAME_KEY_VERSION",
    "NameMatchError",
    "compact_name_text",
    "concept_name_keys",
    "name_key",
    "number_word_overlap",
]

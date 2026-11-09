"""Surface gate for open-vocabulary generation keywords (R3-VOCAB-WIDEN, decisions 235, 576).

This module is structure only: it holds no word, cue or number table and no per-language
rule (decisions 576, 577, 589). What a keyword MEANS (wanted or denied, a plain thing name or
a count or an image reference) is stated by the model and checked by structure in
``generation_keywords``: the planner item's polarity, ``image_index`` and ``plain_noun_phrase``
(a trusted ledger), or the judge's verdicts (an untrusted ledger).

A keyword query, and a roster subject, must pass these fail-closed surface rules:

1. No non-whitespace control/format character or malformed Unicode surrogate.
2. The text is not empty and is within the configured length.
Digits, symbols, compatibility characters and mixed scripts do not establish intent and
are not grounds for rejecting the model's subject.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT

# Protocol-bound refusal codes: each makes the keyword ``query_unsupported``.
CONTROL_CHARACTER: Final = "control_character"
EMPTY_TEXT: Final = "empty_text"
TEXT_TOO_LONG: Final = "text_too_long"


@dataclass(frozen=True, slots=True)
class KeywordGate:
    """Configured limits of the gate (``generation_pipeline.retrieval``)."""

    max_characters: int

    def __post_init__(self) -> None:
        if type(self.max_characters) is not int or self.max_characters < 1:
            raise ValueError("max_characters must be a positive integer")


def has_invisible(text: str) -> bool:
    """Whether ``text`` holds a non-whitespace control/format character or surrogate.

    The compatibility API name does not authorize glyph or script classification.
    """

    return _control_refusal(text)


def _control_refusal(text: str) -> bool:
    for character in text:
        category = unicodedata.category(character)
        if category in {"Cc", "Cf", "Cs"} and not character.isspace():
            return True
    return False


def _refusal(raw_texts: Sequence[str], text: str, *, max_characters: int) -> str | None:
    if any(_control_refusal(candidate) for candidate in (*raw_texts, text)):
        return CONTROL_CHARACTER
    if not text.strip():
        return EMPTY_TEXT
    if len(text) > max_characters:
        return TEXT_TOO_LONG
    return None


def keyword_refusal(raw_texts: Sequence[str], query: str, gate: KeywordGate) -> str | None:
    """Why a normalized keyword ``query`` (from the prompt spans ``raw_texts``) is refused.

    ``None`` admits it; any code means the query is unsupported. The gate reads no word:
    polarity, image references and numbers are the model's statements, checked in
    ``generation_keywords`` (decision 576).
    """

    if not isinstance(query, str) or isinstance(raw_texts, str):
        raise TypeError("query must be a string and raw_texts a sequence of strings")
    if not all(isinstance(item, str) for item in raw_texts):
        raise TypeError("raw_texts must hold strings only")
    return _refusal(raw_texts, query, max_characters=gate.max_characters)


def surface_refusal(text: str, gate: KeywordGate) -> str | None:
    """Why ``text`` fails the surface rules alone, or ``None`` (the untrusted-ledger path)."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if not isinstance(gate, KeywordGate):
        raise TypeError("gate must be a KeywordGate")
    return _refusal((), text, max_characters=gate.max_characters)


def generation_subject_refusal(subject: object) -> str | None:
    """Why a roster subject (the ENTITY text the ledger bound) cannot name a reference.

    The subject respects the editor's length/control bounds. Whether it names a plain
    thing is the model's statement (``plain_noun_phrase``), checked before it gets here.
    """

    if not isinstance(subject, str) or not subject.strip():
        return EMPTY_TEXT
    if len(subject) > MAX_REFERENCE_SUBJECT:
        return TEXT_TOO_LONG
    return _refusal(
        (subject,),
        unicodedata.normalize("NFC", subject),
        max_characters=MAX_REFERENCE_SUBJECT,
    )


def generation_subject_is_safe(subject: object) -> bool:
    return generation_subject_refusal(subject) is None


__all__ = [
    "CONTROL_CHARACTER",
    "EMPTY_TEXT",
    "TEXT_TOO_LONG",
    "KeywordGate",
    "generation_subject_is_safe",
    "generation_subject_refusal",
    "has_invisible",
    "keyword_refusal",
    "surface_refusal",
]

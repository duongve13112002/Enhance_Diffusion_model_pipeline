"""Surface gate for open-vocabulary generation keywords (R3-VOCAB-WIDEN, decisions 235, 576).

This module is structure only: it holds no word, cue or number table and no per-language
rule (decisions 576, 577, 589). What a keyword MEANS (wanted or denied, a plain thing name or
a count or an image reference) is stated by the model and checked by structure in
``generation_keywords``: the planner item's polarity, ``image_index`` and ``plain_noun_phrase``
(a trusted ledger), or the judge's verdicts (an untrusted ledger).

A keyword query, and a roster subject, must pass these fail-closed surface rules:

1. No control, format, private-use, unassigned or default-ignorable character, and no
   blank-looking symbol (they would glue or split words invisibly).
2. The text is not empty, is stable under NFKC and is within the configured length.
3. Its letters belong to exactly one configured family of the ``KeywordScript`` allowlist.
4. A roster subject holds only letters, marks, spaces, hyphens and apostrophes: a digit or a
   symbol of any script refuses (the Unicode general category decides, never a word).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal, get_args

from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT
from image_correction.knowledge_auto_bundles import letter_script_families
from image_correction.knowledge_unicode import is_default_ignorable

# Safety-bound allowlist (R3-FIX-282 F2): letter-script families the local embedding
# tokenizers cover (docs/note/N083). Any other family is unsupported.
KeywordScript = Literal[
    "latin",
    "han",
    "cyrillic",
    "greek",
    "arabic",
    "hebrew",
    "devanagari",
    "bengali",
    "tamil",
    "thai",
    "malayalam",
    "telugu",
    "gujarati",
    "kannada",
    "georgian",
    "ethiopic",
    "khmer",
    "sinhala",
    "lao",
    "myanmar",
    "armenian",
    "gurmukhi",
]
KEYWORD_SCRIPTS: Final = frozenset(get_args(KeywordScript))
# Protocol-bound: the knowledge-table family name of each admitted script ("LAOO" is the
# table's name for Lao).
_FAMILY_SCRIPT: Final = {
    ("LAOO" if script == "lao" else script.upper()): script for script in KEYWORD_SCRIPTS
}

# Protocol-bound refusal codes: each makes the keyword ``query_unsupported``.
CONTROL_CHARACTER: Final = "control_character"
COMPATIBILITY_FORM: Final = "compatibility_form"
EMPTY_TEXT: Final = "empty_text"
TEXT_TOO_LONG: Final = "text_too_long"
SCRIPT_UNSUPPORTED: Final = "script_unsupported"
SCRIPT_MIXED: Final = "script_mixed"
SUBJECT_CHARACTER: Final = "subject_character"

# Safety-bound: visible-looking blanks that are not whitespace (braille blank, Hangul
# fillers); they would otherwise glue or split words invisibly.
_BLANK_SYMBOLS: Final = frozenset(
    "\N{BRAILLE PATTERN BLANK}"
    "\N{HANGUL FILLER}"
    "\N{HALFWIDTH HANGUL FILLER}"
    "\N{HANGUL CHOSEONG FILLER}"
    "\N{HANGUL JUNGSEONG FILLER}"
)
# Safety-bound: the non-letter characters a roster subject may hold.
_SUBJECT_PUNCTUATION: Final = frozenset(" -'\N{RIGHT SINGLE QUOTATION MARK}")


@dataclass(frozen=True, slots=True)
class KeywordGate:
    """Configured limits of the gate (``generation_pipeline.retrieval``)."""

    max_characters: int
    scripts: frozenset[str]

    def __post_init__(self) -> None:
        if type(self.max_characters) is not int or self.max_characters < 1:
            raise ValueError("max_characters must be a positive integer")
        if not isinstance(self.scripts, frozenset) or not self.scripts:
            raise ValueError("scripts must be a non-empty frozenset")
        if not self.scripts <= KEYWORD_SCRIPTS:
            raise ValueError("scripts must name admitted keyword scripts only")


def has_invisible(text: str) -> bool:
    """Whether ``text`` holds a control, format, private-use, unassigned, default-ignorable or
    blank-looking character (any whitespace passes)."""

    return _control_refusal(text)


def _control_refusal(text: str) -> bool:
    for character in text:
        category = unicodedata.category(character)
        if category in {"Cc", "Cf", "Co", "Cs", "Cn"} and not character.isspace():
            return True
        if is_default_ignorable(character) or character in _BLANK_SYMBOLS:
            return True
    return False


def _script_refusal(text: str, scripts: frozenset[str]) -> str | None:
    families = letter_script_families(text)
    if len(families) > 1:
        return SCRIPT_MIXED
    if len(families) != 1:
        return SCRIPT_UNSUPPORTED
    script = _FAMILY_SCRIPT.get(next(iter(families)))
    if script is None or script not in scripts:
        return SCRIPT_UNSUPPORTED
    return None


def _refusal(
    raw_texts: Sequence[str], text: str, *, max_characters: int, scripts: frozenset[str]
) -> str | None:
    if any(_control_refusal(candidate) for candidate in (*raw_texts, text)):
        return CONTROL_CHARACTER
    if not text.strip():
        return EMPTY_TEXT
    if unicodedata.normalize("NFKC", text) != text:
        return COMPATIBILITY_FORM
    if len(text) > max_characters:
        return TEXT_TOO_LONG
    return _script_refusal(text, scripts)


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
    return _refusal(raw_texts, query, max_characters=gate.max_characters, scripts=gate.scripts)


def surface_refusal(text: str, gate: KeywordGate) -> str | None:
    """Why ``text`` fails the surface rules alone, or ``None`` (the untrusted-ledger path)."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if not isinstance(gate, KeywordGate):
        raise TypeError("gate must be a KeywordGate")
    return _refusal((), text, max_characters=gate.max_characters, scripts=gate.scripts)


def generation_subject_refusal(subject: object) -> str | None:
    """Why a roster subject (the ENTITY text the ledger bound) cannot name a reference.

    The subject is letters, marks, spaces, hyphens and apostrophes within the editor subject
    bound and passes the surface rules; the admitted scripts are all listed ones, since the
    configured script set already bounded the keyword query that holds it. Whether it names a
    plain thing is the model's statement (``plain_noun_phrase``), checked before it gets here.
    """

    if not isinstance(subject, str) or not subject.strip():
        return EMPTY_TEXT
    if len(subject) > MAX_REFERENCE_SUBJECT:
        return TEXT_TOO_LONG
    for character in subject:
        if unicodedata.category(character)[0] in {"L", "M"} or character in _SUBJECT_PUNCTUATION:
            continue
        return SUBJECT_CHARACTER
    return _refusal(
        (subject,),
        unicodedata.normalize("NFC", subject),
        max_characters=MAX_REFERENCE_SUBJECT,
        scripts=KEYWORD_SCRIPTS,
    )


def generation_subject_is_safe(subject: object) -> bool:
    return generation_subject_refusal(subject) is None


__all__ = [
    "COMPATIBILITY_FORM",
    "CONTROL_CHARACTER",
    "EMPTY_TEXT",
    "KEYWORD_SCRIPTS",
    "SCRIPT_MIXED",
    "SCRIPT_UNSUPPORTED",
    "SUBJECT_CHARACTER",
    "TEXT_TOO_LONG",
    "KeywordGate",
    "KeywordScript",
    "generation_subject_is_safe",
    "generation_subject_refusal",
    "has_invisible",
    "keyword_refusal",
    "surface_refusal",
]

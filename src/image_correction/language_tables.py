"""Versioned language data of the keyword gates and numeral readers (R-255, decision 314).

The word tables and the window and compound sizes of the generation keyword gate, the
reference-safety window, the retrieval overlap minima and the set of numeral languages live
in the committed files under ``configs/languages/``, not in source. Both files are loaded
and validated once, when the first consumer asks for them (at import of those modules, so
at process start); a missing, malformed, unknown or out-of-range field fails with
``LanguageTablesError`` and nothing falls back to a built-in value.

``enabled_languages`` names the languages whose index-head and subject-preposition tables
the gate reads (keyword gate) and whose word-numeral readers run (numerals). A language
outside the set is not read at all: its numerals stay unread, so a text in it is never
typed, and its index heads add no veto. A consumer never reads a hidden default for a
language; adding a language needs a table row for every concept and a parity-test run.

``activate_*`` installs another validated set (tests, an operator override); the subscribed
consumers rebuild what they derived from the previous set.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

LANGUAGES_DIR: Final = Path(__file__).resolve().parents[2] / "configs" / "languages"
KEYWORD_GATE_FILE: Final = LANGUAGES_DIR / "keyword_gate.json"
NUMERALS_FILE: Final = LANGUAGES_DIR / "numerals.json"

# Artifact-bound: the schema names the committed files; a file of another schema is refused.
KEYWORD_GATE_SCHEMA: Final = "keyword-gate-language-tables-v1"
NUMERALS_SCHEMA: Final = "numeral-languages-v1"

# Protocol-bound: language codes are lowercase ISO 639 codes of two or three letters.
_LANGUAGE_CODE: Final = re.compile(r"^[a-z]{2,3}$")
# Protocol-bound: a table word is at most this many characters; longer text is no head.
_MAX_FORM_CHARACTERS: Final = 64
_MAX_CONCEPTS: Final = 256
# Parser bound: a data file larger than this is refused unread.
_MAX_FILE_BYTES: Final = 1_000_000

_GATE_KEYS: Final = frozenset(
    {
        "window",
        "head_reach",
        "head_after",
        "min_compound_tail",
        "min_compound_stem",
        "compound_languages",
    }
)
_TOP_KEYS: Final = frozenset(
    {
        "schema",
        "enabled_languages",
        "gate",
        "reference_safety",
        "retrieval",
        "index_concepts",
        "subject_prepositions",
    }
)


class LanguageTablesError(ValueError):
    """A language data file is missing, malformed, unknown-keyed or out of range."""


@dataclass(frozen=True)
class HeadForm:
    """One table word; ``ambiguous`` is the ``~`` flag (matched only as written, or never)."""

    text: str
    ambiguous: bool = False


def parse_word(raw: str) -> HeadForm:
    text = raw.strip()
    ambiguous = text.endswith("~")
    text = text.removesuffix("~").strip()
    if not text or len(text.split()) > 2 or len(text) > _MAX_FORM_CHARACTERS:
        raise LanguageTablesError(f"table forms are one or two words: {raw!r}")
    if ambiguous and len(text.split()) == 2:
        raise LanguageTablesError(f"only a single word can be flagged ambiguous: {raw!r}")
    return HeadForm(text, ambiguous)


def parse_forms(entry: str) -> tuple[tuple[HeadForm, ...], tuple[HeadForm, ...]]:
    """The singular and plural forms of one table entry (``=`` repeats the singular)."""

    parts = [part.strip() for part in entry.split("|")]
    if len(parts) != 2 or not all(parts):
        raise LanguageTablesError(f"index head entry needs 'singular | plural': {entry!r}")
    singular = tuple(parse_word(form) for form in parts[0].split(","))
    plural = singular if parts[1] == "=" else tuple(parse_word(f) for f in parts[1].split(","))
    return singular, plural


@dataclass(frozen=True, eq=False)
class KeywordGateTables:
    """The validated content of ``configs/languages/keyword_gate.json``."""

    enabled_languages: tuple[str, ...]
    window: int
    head_reach: int
    head_after: int
    min_compound_tail: int
    min_compound_stem: int
    compound_languages: tuple[str, ...]
    reference_window: int
    min_plural_word: int
    min_affix_word: int
    index_concepts: Mapping[str, Mapping[str, str]]
    subject_prepositions: Mapping[str, tuple[str, ...]]
    digest: str


@dataclass(frozen=True, eq=False)
class NumeralLanguages:
    """The validated content of ``configs/languages/numerals.json``."""

    enabled_languages: tuple[str, ...]
    digest: str


def _object(value: object, where: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise LanguageTablesError(f"{where} must be a JSON object")
    return value


def _exact_keys(value: dict[str, Any], expected: frozenset[str], where: str) -> None:
    missing = sorted(expected - set(value))
    unknown = sorted(set(value) - expected)
    if missing or unknown:
        raise LanguageTablesError(f"{where} keys: missing {missing}, unknown {unknown}")


def _bounded_int(value: object, where: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise LanguageTablesError(f"{where} must be an integer from {low} to {high}")
    return value


def _languages(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise LanguageTablesError(f"{where} must be a non-empty list of language codes")
    codes: list[str] = []
    for item in value:
        if not isinstance(item, str) or _LANGUAGE_CODE.fullmatch(item) is None:
            raise LanguageTablesError(f"{where} holds an invalid language code: {item!r}")
        if item in codes:
            raise LanguageTablesError(f"{where} repeats language {item!r}")
        codes.append(item)
    return tuple(codes)


def _read_json(path: Path) -> tuple[dict[str, Any], str]:
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise LanguageTablesError(f"language data file unreadable: {path.name}") from error
    if len(raw) > _MAX_FILE_BYTES:
        raise LanguageTablesError(f"language data file too large: {path.name}")

    def refuse_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [key for key, _ in pairs]
        if len(set(keys)) != len(keys):
            raise LanguageTablesError(f"language data file repeats a key: {path.name}")
        return dict(pairs)

    try:
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=refuse_duplicates)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise LanguageTablesError(f"language data file is not valid JSON: {path.name}") from error
    return _object(parsed, path.name), hashlib.sha256(raw).hexdigest()


def load_keyword_gate_tables(path: Path | None = None) -> KeywordGateTables:
    """Load and validate the gate tables (default: the committed file)."""

    data, digest = _read_json(KEYWORD_GATE_FILE if path is None else path)
    _exact_keys(data, _TOP_KEYS, "keyword gate tables")
    if data["schema"] != KEYWORD_GATE_SCHEMA:
        raise LanguageTablesError("keyword gate tables name another schema")
    enabled = _languages(data["enabled_languages"], "enabled_languages")
    gate = _object(data["gate"], "gate")
    _exact_keys(gate, _GATE_KEYS, "gate")
    reference = _object(data["reference_safety"], "reference_safety")
    _exact_keys(reference, frozenset({"window"}), "reference_safety")
    retrieval = _object(data["retrieval"], "retrieval")
    _exact_keys(retrieval, frozenset({"min_plural_word", "min_affix_word"}), "retrieval")
    compound = _languages(gate["compound_languages"], "gate.compound_languages")
    if not set(compound) <= set(enabled):
        raise LanguageTablesError("gate.compound_languages must be enabled languages")

    concepts_raw = _object(data["index_concepts"], "index_concepts")
    if not concepts_raw or len(concepts_raw) > _MAX_CONCEPTS:
        raise LanguageTablesError("index_concepts must hold one to 256 concepts")
    concepts: dict[str, Mapping[str, str]] = {}
    languages: set[str] | None = None
    for name, row_raw in concepts_raw.items():
        row = _object(row_raw, f"index_concepts.{name}")
        if languages is None:
            languages = set(row)
        elif set(row) != languages:
            raise LanguageTablesError(f"index_concepts.{name} languages differ from the others")
        for language, entry in row.items():
            if _LANGUAGE_CODE.fullmatch(language) is None or not isinstance(entry, str):
                raise LanguageTablesError(f"index_concepts.{name}.{language} is invalid")
            parse_forms(entry)
        concepts[name] = MappingProxyType(dict(row))
    assert languages is not None
    prepositions_raw = _object(data["subject_prepositions"], "subject_prepositions")
    if set(prepositions_raw) != languages:
        raise LanguageTablesError("subject_prepositions languages differ from index_concepts")
    prepositions: dict[str, tuple[str, ...]] = {}
    for language, words in prepositions_raw.items():
        if not isinstance(words, list) or not words:
            raise LanguageTablesError(f"subject_prepositions.{language} must be a word list")
        if not all(isinstance(word, str) for word in words):
            raise LanguageTablesError(f"subject_prepositions.{language} must hold words")
        for word in words:
            parse_word(word)
        # A language with only ambiguous prepositions would stop nothing; one plain word needed.
        if all(parse_word(word).ambiguous for word in words):
            raise LanguageTablesError(f"subject_prepositions.{language} needs an unflagged word")
        prepositions[language] = tuple(words)
    if not set(enabled) <= languages:
        raise LanguageTablesError("enabled_languages must all have table rows")

    return KeywordGateTables(
        enabled_languages=enabled,
        window=_bounded_int(gate["window"], "gate.window", 1, 16),
        head_reach=_bounded_int(gate["head_reach"], "gate.head_reach", 1, 16),
        head_after=_bounded_int(gate["head_after"], "gate.head_after", 0, 16),
        min_compound_tail=_bounded_int(gate["min_compound_tail"], "gate.min_compound_tail", 2, 16),
        min_compound_stem=_bounded_int(gate["min_compound_stem"], "gate.min_compound_stem", 1, 16),
        compound_languages=compound,
        reference_window=_bounded_int(reference["window"], "reference_safety.window", 1, 16),
        min_plural_word=_bounded_int(
            retrieval["min_plural_word"], "retrieval.min_plural_word", 2, 16
        ),
        min_affix_word=_bounded_int(retrieval["min_affix_word"], "retrieval.min_affix_word", 2, 16),
        index_concepts=MappingProxyType(concepts),
        subject_prepositions=MappingProxyType(prepositions),
        digest=digest,
    )


def load_numeral_languages(known: frozenset[str], path: Path | None = None) -> NumeralLanguages:
    """Load and validate the numeral languages; ``known`` are the readers the code has."""

    data, digest = _read_json(NUMERALS_FILE if path is None else path)
    _exact_keys(data, frozenset({"schema", "enabled_languages"}), "numeral languages")
    if data["schema"] != NUMERALS_SCHEMA:
        raise LanguageTablesError("numeral languages name another schema")
    enabled = _languages(data["enabled_languages"], "enabled_languages")
    unknown = sorted(set(enabled) - known)
    if unknown:
        raise LanguageTablesError(f"enabled numeral languages without a reader: {unknown}")
    return NumeralLanguages(enabled_languages=enabled, digest=digest)


_KEYWORD_GATE: KeywordGateTables | None = None
_NUMERALS: NumeralLanguages | None = None
_SUBSCRIBERS: list[Callable[[KeywordGateTables], None]] = []


def active_keyword_gate_tables() -> KeywordGateTables:
    global _KEYWORD_GATE
    if _KEYWORD_GATE is None:
        _KEYWORD_GATE = load_keyword_gate_tables()
    return _KEYWORD_GATE


def activate_keyword_gate_tables(tables: KeywordGateTables) -> None:
    """Install ``tables`` and let every subscribed consumer rebuild its derived data."""

    global _KEYWORD_GATE
    _KEYWORD_GATE = tables
    for callback in _SUBSCRIBERS:
        callback(tables)


def subscribe_keyword_gate_tables(callback: Callable[[KeywordGateTables], None]) -> None:
    """Call ``callback`` now with the active tables and again after every activation."""

    _SUBSCRIBERS.append(callback)
    callback(active_keyword_gate_tables())


def active_numeral_languages(known: frozenset[str]) -> NumeralLanguages:
    global _NUMERALS
    if _NUMERALS is None:
        _NUMERALS = load_numeral_languages(known)
    return _NUMERALS


def activate_numeral_languages(languages: NumeralLanguages) -> None:
    global _NUMERALS
    _NUMERALS = languages


__all__ = [
    "KEYWORD_GATE_FILE",
    "KEYWORD_GATE_SCHEMA",
    "LANGUAGES_DIR",
    "NUMERALS_FILE",
    "NUMERALS_SCHEMA",
    "HeadForm",
    "KeywordGateTables",
    "LanguageTablesError",
    "NumeralLanguages",
    "activate_keyword_gate_tables",
    "activate_numeral_languages",
    "active_keyword_gate_tables",
    "active_numeral_languages",
    "load_keyword_gate_tables",
    "load_numeral_languages",
    "parse_forms",
    "parse_word",
    "subscribe_keyword_gate_tables",
]

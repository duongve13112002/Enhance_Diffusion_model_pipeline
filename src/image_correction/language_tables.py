"""Versioned language data of the keyword gates and numeral readers (R-255, decision 314).

The word tables and the window and compound sizes of the generation keyword gate, the
reference-safety window, the retrieval overlap minima and the set of numeral languages live
in the committed files under ``configs/languages/``, not in source. Both files are loaded
and validated once, when the first consumer asks for them; a missing, malformed, unknown,
out-of-range or digest-mismatching field fails with ``LanguageTablesError`` and nothing falls
back to a built-in value.

The files resolve against the project root the process configured
(``configure_language_data_root``; ``load_runtime_settings`` and the CLI do it), never against
the import location or the working directory, and the resolved path must stay inside that
root (links and junctions followed). Each file carries its own ``digest``: the SHA-256 of the
canonical JSON of everything else, verified at load and bound into the implementation hashes
of the evidence that depends on the readers (``language_data_binding_bytes``).

Disabling a language only makes a check stricter (R-255, decision 314). The gate's vetoes
(index heads, adjacent pairs, compound tails, subject prepositions) are built from every
language that has a table row, because a switch on them is not monotone: a subject
preposition both stops an index reach and makes the word before a number "not a plain name",
so dropping one can admit text the full table refuses. The numeral readers keep reading
every language; ``enabled_languages`` of ``numerals.json`` names the languages whose numerals
may type a count, and a value found by a disabled reader leaves the reading incomplete
(``count_numerals.read_word_numerals``), so the count stays unverified.

Adding a language needs a table row for every concept and a parity-test run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.language_tag import require_canonical_language_tag
from image_correction.paths import ProjectPathError, resolve_project_path

_LOGGER = logging.getLogger(__name__)

# Artifact-bound: the committed data files, relative to the configured project root.
KEYWORD_GATE_RELATIVE_PATH: Final = Path("configs") / "languages" / "keyword_gate.json"
NUMERALS_RELATIVE_PATH: Final = Path("configs") / "languages" / "numerals.json"

# Artifact-bound: the schema names the committed files; a file of another schema is refused.
KEYWORD_GATE_SCHEMA: Final = "keyword-gate-language-tables-v2"
NUMERALS_SCHEMA: Final = "numeral-languages-v1"
# Artifact-bound: the gate rules compare against English words (compound tails), so the
# English rows must exist.
REQUIRED_GATE_LANGUAGE: Final = "en"

# Protocol-bound: language codes are lowercase ISO 639 codes of two or three letters.
_DIGEST: Final = re.compile(r"^[0-9a-f]{64}$")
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
        "digest",
        "gate",
        "reference_safety",
        "retrieval",
        "index_concepts",
        "subject_prepositions",
    }
)
# Artifact-bound: which table file each evidence-hashed module reads.
_MODULE_TABLES: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "count_numerals.py": ("numerals",),
        "auto_reference_safety.py": ("keyword_gate",),
        "generation_keyword_gate.py": ("keyword_gate",),
        "generation_index_heads.py": ("keyword_gate",),
        "generation_retrieval.py": ("keyword_gate",),
        "language_tables.py": ("keyword_gate", "numerals"),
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
    text = unicodedata.normalize("NFC", raw).strip()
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
    """The validated content of ``configs/languages/keyword_gate.json``.

    ``languages`` are the languages with table rows; every gate rule reads all of them.
    """

    languages: tuple[str, ...]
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
    """The validated content of ``configs/languages/numerals.json``.

    ``enabled_languages`` are the languages whose numerals may type a count.
    """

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


def _canonical_tag(value: object) -> bool:
    """Whether ``value`` is a well-formed language tag already written case-folded."""

    try:
        return isinstance(value, str) and require_canonical_language_tag(value) == value
    except ValueError:
        return False


def _languages(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise LanguageTablesError(f"{where} must be a non-empty list of language codes")
    codes: list[str] = []
    for item in value:
        if not _canonical_tag(item):
            raise LanguageTablesError(f"{where} holds an invalid language code: {item!r}")
        if item in codes:
            raise LanguageTablesError(f"{where} repeats language {item!r}")
        codes.append(item)
    return tuple(codes)


def content_digest(data: Mapping[str, Any]) -> str:
    """The SHA-256 of the canonical JSON of ``data`` without its ``digest`` member.

    Canonical JSON (sorted keys, no whitespace, UTF-8) makes the digest independent of line
    endings, indentation and platform.
    """

    body = {key: value for key, value in data.items() if key != "digest"}
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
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
        parsed = loads_bounded(
            raw.decode("utf-8"),
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=refuse_duplicates,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, JsonDepthError) as error:
        raise LanguageTablesError(f"language data file is not valid JSON: {path.name}") from error
    data = _object(parsed, path.name)
    declared = data.get("digest")
    if not isinstance(declared, str) or _DIGEST.fullmatch(declared) is None:
        raise LanguageTablesError(f"{path.name} must declare its content digest")
    if declared != content_digest(data):
        raise LanguageTablesError(f"{path.name} does not match its declared digest")
    return data


def _data_path(project_root: Path, relative: Path) -> Path:
    try:
        return resolve_project_path(project_root, relative, require_exists=True)
    except (ProjectPathError, OSError) as error:
        raise LanguageTablesError(
            f"language data file {relative.as_posix()} is missing or outside the project root"
        ) from error


def load_keyword_gate_tables(
    project_root: Path, relative_path: Path = KEYWORD_GATE_RELATIVE_PATH
) -> KeywordGateTables:
    """Load and validate the gate tables below ``project_root``."""

    data = _read_json(_data_path(project_root, relative_path))
    _exact_keys(data, _TOP_KEYS, "keyword gate tables")
    if data["schema"] != KEYWORD_GATE_SCHEMA:
        raise LanguageTablesError("keyword gate tables name another schema")
    gate = _object(data["gate"], "gate")
    _exact_keys(gate, _GATE_KEYS, "gate")
    reference = _object(data["reference_safety"], "reference_safety")
    _exact_keys(reference, frozenset({"window"}), "reference_safety")
    retrieval = _object(data["retrieval"], "retrieval")
    _exact_keys(retrieval, frozenset({"min_plural_word", "min_affix_word"}), "retrieval")
    compound = _languages(gate["compound_languages"], "gate.compound_languages")

    concepts_raw = _object(data["index_concepts"], "index_concepts")
    if not concepts_raw or len(concepts_raw) > _MAX_CONCEPTS:
        raise LanguageTablesError("index_concepts must hold one to 256 concepts")
    concepts: dict[str, Mapping[str, str]] = {}
    languages: tuple[str, ...] | None = None
    for name, row_raw in concepts_raw.items():
        row = _object(row_raw, f"index_concepts.{name}")
        if languages is None:
            languages = tuple(row)
        elif set(row) != set(languages):
            raise LanguageTablesError(f"index_concepts.{name} languages differ from the others")
        for language, entry in row.items():
            if not _canonical_tag(language) or not isinstance(entry, str):
                raise LanguageTablesError(f"index_concepts.{name}.{language} is invalid")
            parse_forms(entry)
        concepts[name] = MappingProxyType(dict(row))
    assert languages is not None
    if REQUIRED_GATE_LANGUAGE not in languages:
        raise LanguageTablesError(f"index_concepts must hold {REQUIRED_GATE_LANGUAGE!r} rows")
    if not set(compound) <= set(languages):
        raise LanguageTablesError("gate.compound_languages must be languages with table rows")
    prepositions_raw = _object(data["subject_prepositions"], "subject_prepositions")
    if set(prepositions_raw) != set(languages):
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

    return KeywordGateTables(
        languages=languages,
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
        digest=str(data["digest"]),
    )


def load_numeral_languages(
    known: frozenset[str],
    project_root: Path,
    relative_path: Path = NUMERALS_RELATIVE_PATH,
) -> NumeralLanguages:
    """Load and validate the numeral languages; ``known`` are the readers the code has."""

    data = _read_json(_data_path(project_root, relative_path))
    _exact_keys(data, frozenset({"schema", "digest", "enabled_languages"}), "numeral languages")
    if data["schema"] != NUMERALS_SCHEMA:
        raise LanguageTablesError("numeral languages name another schema")
    enabled = _languages(data["enabled_languages"], "enabled_languages")
    unknown = sorted(set(enabled) - known)
    if unknown:
        raise LanguageTablesError(f"enabled numeral languages without a reader: {unknown}")
    return NumeralLanguages(enabled_languages=enabled, digest=str(data["digest"]))


_ROOT: Path | None = None
_KEYWORD_GATE: KeywordGateTables | None = None
_NUMERALS: NumeralLanguages | None = None


def configure_language_data_root(project_root: str | Path) -> None:
    """Name the project root the language data files resolve against.

    Naming a different root than before drops the loaded tables, so the next consumer reads
    the files of the new root.
    """

    global _ROOT, _KEYWORD_GATE, _NUMERALS
    try:
        resolved = resolve_project_path(project_root, ".", allow_root=True)
    except (ProjectPathError, OSError) as error:
        raise LanguageTablesError("language data root is not a project directory") from error
    if resolved != _ROOT:
        _ROOT = resolved
        _KEYWORD_GATE = None
        _NUMERALS = None


def configure_language_data_root_if_present(project_root: str | Path) -> bool:
    """Configure ``project_root`` when it holds the language data files; say whether it did.

    The entry points (CLI, configuration loader) call this for the root they were given. A
    root without the files drops the configured root and the loaded tables, so a consumer
    that needs the tables then fails with ``LanguageTablesError`` instead of reading another
    root's tables; code that never reads them (profile loading) keeps working. The drop is
    logged with both roots.
    """

    global _ROOT, _KEYWORD_GATE, _NUMERALS
    try:
        _data_path(Path(project_root), KEYWORD_GATE_RELATIVE_PATH)
        _data_path(Path(project_root), NUMERALS_RELATIVE_PATH)
    except (LanguageTablesError, ProjectPathError, OSError):
        if _ROOT is not None:
            _LOGGER.warning(
                "language_data_root_dropped requested_root=%s configured_root=%s",
                Path(project_root),
                _ROOT,
            )
        _ROOT = None
        _KEYWORD_GATE = None
        _NUMERALS = None
        return False
    configure_language_data_root(project_root)
    return True


def language_data_root() -> Path:
    if _ROOT is None:
        raise LanguageTablesError(
            "language data root is not configured: call configure_language_data_root(project_root)"
        )
    return _ROOT


def language_data_root_configured() -> bool:
    return _ROOT is not None


def active_keyword_gate_tables() -> KeywordGateTables:
    global _KEYWORD_GATE
    if _KEYWORD_GATE is None:
        _KEYWORD_GATE = load_keyword_gate_tables(language_data_root())
    return _KEYWORD_GATE


def activate_keyword_gate_tables(tables: KeywordGateTables) -> None:
    """Install ``tables`` (tests, an operator override); consumers read them at next use."""

    global _KEYWORD_GATE
    _KEYWORD_GATE = tables


def active_numeral_languages(known: frozenset[str]) -> NumeralLanguages:
    global _NUMERALS
    if _NUMERALS is None:
        _NUMERALS = load_numeral_languages(known, language_data_root())
    return _NUMERALS


def activate_numeral_languages(languages: NumeralLanguages) -> None:
    global _NUMERALS
    _NUMERALS = languages


def language_data_bindings(module_names: Iterable[str]) -> dict[str, str]:
    """Table label to content digest for the tables the listed modules read (may be empty).

    ``module_names`` are file names or paths; only the base name is compared. An
    implementation hash that lists a consumer module also binds the digest of its table, so
    a table edit changes the evidence identity as an edit of the former in-code table did.
    """

    wanted = {table for name in module_names for table in _MODULE_TABLES.get(Path(name).name, ())}
    bindings: dict[str, str] = {}
    if "keyword_gate" in wanted:
        bindings["language-data/keyword_gate"] = active_keyword_gate_tables().digest
    if "numerals" in wanted:
        from image_correction.count_numerals import enabled_numeral_languages

        enabled_numeral_languages()
        if _NUMERALS is not None:
            bindings["language-data/numerals"] = _NUMERALS.digest
    return bindings


def language_data_binding_bytes(module_names: Iterable[str]) -> bytes:
    """The bytes an implementation hash appends for ``module_names`` (empty without a table)."""

    return b"".join(
        label.encode("ascii") + b"\0" + digest.encode("ascii") + b"\0"
        for label, digest in sorted(language_data_bindings(module_names).items())
    )


def seal_file(path: Path) -> str:
    """Rewrite the ``digest`` member of a language data file; return the new digest."""

    text = path.read_bytes().decode("utf-8")
    digest = content_digest(loads_bounded(text, max_depth=MAX_STORED_JSON_DEPTH))
    if '"digest"' in text:
        sealed = re.sub(r'("digest":\s*")[0-9a-f]*(")', rf"\g<1>{digest}\g<2>", text, count=1)
    else:
        sealed = re.sub(
            r'(\n\s*"schema":[^\n]*\n)', rf'\g<1>  "digest": "{digest}",\n', text, count=1
        )
    path.write_bytes(sealed.encode("utf-8"))
    return digest


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m image_correction.language_tables --project-root ROOT`` re-seals both files."""

    parser = argparse.ArgumentParser(description="Re-seal the language data digests.")
    parser.add_argument("--project-root", type=Path, required=True)
    args = parser.parse_args(argv)
    for relative in (KEYWORD_GATE_RELATIVE_PATH, NUMERALS_RELATIVE_PATH):
        print(relative.as_posix(), seal_file(_data_path(args.project_root, relative)))
    return 0


__all__ = [
    "KEYWORD_GATE_RELATIVE_PATH",
    "KEYWORD_GATE_SCHEMA",
    "NUMERALS_RELATIVE_PATH",
    "NUMERALS_SCHEMA",
    "REQUIRED_GATE_LANGUAGE",
    "HeadForm",
    "KeywordGateTables",
    "LanguageTablesError",
    "NumeralLanguages",
    "activate_keyword_gate_tables",
    "activate_numeral_languages",
    "active_keyword_gate_tables",
    "active_numeral_languages",
    "configure_language_data_root",
    "configure_language_data_root_if_present",
    "content_digest",
    "language_data_binding_bytes",
    "language_data_bindings",
    "language_data_root",
    "language_data_root_configured",
    "load_keyword_gate_tables",
    "load_numeral_languages",
    "main",
    "parse_forms",
    "parse_word",
    "seal_file",
]

if __name__ == "__main__":
    raise SystemExit(main())

"""The concept-retrieval evaluation store (R3-CONCEPT-RETRIEVAL; R-258, R-261).

Every written file lives under ``<root>/runs/retrieval-eval/``. Mock concepts and queries
are synthetic test data: they never enter ``data/knowledge/``, ``data/requirement_experiment/``
or the curator, and nothing here approves a record (decision 267). The real concepts are
read, never written, through the kb-import ``infor.txt`` parser. A data file is bound to its
``manifest.json`` by SHA-256 and line count, and a mismatch refuses the load.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from image_correction.concept_mentions import trigram_fold
from image_correction.knowledge_infor_import import InforParseError, parse_infor

# Protocol-bound store layout.
STORE_PARTS = ("runs", "retrieval-eval")
MANIFEST_NAME = "manifest.json"
CONCEPTS_NAME = "concepts.jsonl"
QUERIES_NAME = "queries.jsonl"
INFOR_NAME = "infor.txt"
# Protocol-bound: the Gemini base files (PM approval) and their group, mapped to a category.
GEMINI_BASE_FILES: Mapping[str, tuple[str, str]] = {
    "near.jsonl": ("near_neighbour", "near_neighbour"),
    "cultural.jsonl": ("cultural", "vn_cultural"),
    "generic.jsonl": ("generic", "generic"),
}
GEMINI_BASE_KEYS = frozenset({"slug", "keyword", "description", "group", "near_of", "why_distinct"})
# Protocol-bound: the query files and line schema of the tune-query spec, section 5.
GEMINI_QUERY_FILES = (
    "positives_real.jsonl",
    "positives_mock.jsonl",
    "multi_concept.jsonl",
    "negation.jsonl",
    "negatives.jsonl",
)
QUERY_KEYS = frozenset(
    {
        "query_id",
        "text",
        "language",
        "slice",
        "style",
        "mode",
        "gold",
        "optional",
        "forbid",
        "about",
        "none",
        "author",
    }
)
QUERY_MODES = frozenset({"generate", "edit"})
CONCEPT_KEYS = frozenset(
    {
        "concept_id",
        "keyword",
        "description",
        "category",
        "neighbour_of",
        "why_distinct",
        "synthetic_test_data",
        "author",
    }
)
MOCK_CATEGORIES = frozenset({"near_neighbour", "vn_cultural", "generic"})
REAL_CATEGORY = "real"
# Protocol-bound: the registry id grammar of the knowledge contracts, without ':'.
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class StoreError(ValueError):
    """The store refused a path, a file or a record."""


@dataclass(frozen=True)
class Concept:
    concept_id: str
    keyword: str
    description: str
    category: str
    neighbour_of: str | None
    synthetic_test_data: bool


@dataclass(frozen=True)
class Query:
    query_id: str
    text: str
    language: str
    slice: str
    style: str
    mode: str
    gold: tuple[str, ...]
    optional: tuple[str, ...]
    forbid: tuple[str, ...]
    about: tuple[str, ...]
    none: bool
    author: str

    def concept_ids(self) -> frozenset[str]:
        return frozenset((*self.gold, *self.optional, *self.forbid, *self.about))


def resolve_root(value: Path) -> Path:
    root = value.resolve(strict=True)
    if not root.is_dir():
        raise StoreError("the project root must be an existing directory")
    return root


def store_root(root: Path) -> Path:
    return root.joinpath(*STORE_PARTS)


def inside(root: Path, value: Path, *, base: Path | None = None) -> Path:
    """``value`` resolved (links and junctions followed) and contained in ``base`` or root."""

    candidate = value if value.is_absolute() else root / value
    resolved = candidate.resolve()
    limit = (base or root).resolve()
    if not resolved.is_relative_to(limit):
        raise StoreError(f"{value} resolves outside {limit}")
    return resolved


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StoreError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def parse_jsonl(data: bytes, label: str) -> list[dict[str, Any]]:
    """One JSON object per line; a blank line or trailing text is refused."""

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise StoreError(f"{label} is not UTF-8") from None
    if text.startswith("\N{BYTE ORDER MARK}"):
        raise StoreError(f"{label} starts with a byte-order mark")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(lines, start=1):
        try:
            row = json.loads(line.rstrip("\r"), object_pairs_hook=_unique_keys)
        except json.JSONDecodeError:
            raise StoreError(f"{label} line {number} is not one JSON value") from None
        if not isinstance(row, dict):
            raise StoreError(f"{label} line {number} is not a JSON object")
        rows.append(row)
    return rows


def _jsonl_bytes(rows: Sequence[Mapping[str, Any]]) -> bytes:
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows
    ).encode("utf-8")


def write_bound(
    directory: Path, file_name: str, rows: Sequence[Mapping[str, Any]], meta: Mapping[str, Any]
) -> dict[str, Any]:
    """Create ``directory`` (it must not exist) with the data file and its manifest."""

    data = _jsonl_bytes(rows)
    manifest = {**meta, "file": file_name, "sha256": sha256_bytes(data), "lines": len(rows)}
    directory.mkdir(parents=True, exist_ok=False)
    (directory / file_name).write_bytes(data)
    # Bytes, not write_text: Windows text mode would translate the newline into CRLF.
    (directory / MANIFEST_NAME).write_bytes(
        (json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
    )
    return manifest


def read_bound(directory: Path, file_name: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The rows of ``file_name`` after its manifest digest and line count match."""

    try:
        manifest = json.loads(
            (directory / MANIFEST_NAME).read_bytes().decode("utf-8"), object_pairs_hook=_unique_keys
        )
        data = (directory / file_name).read_bytes()
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise StoreError(f"{directory} has no readable {file_name} and manifest") from error
    if not isinstance(manifest, dict) or manifest.get("file") != file_name:
        raise StoreError(f"{directory}/{MANIFEST_NAME} does not describe {file_name}")
    if manifest.get("sha256") != sha256_bytes(data):
        raise StoreError(f"{directory}/{file_name} does not match its manifest digest")
    rows = parse_jsonl(data, f"{directory}/{file_name}")
    if manifest.get("lines") != len(rows):
        raise StoreError(f"{directory}/{file_name} does not match its manifest line count")
    return rows, manifest


def _text(row: Mapping[str, Any], key: str, label: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise StoreError(f"{label}: {key} must be a non-empty string")
    return unicodedata.normalize("NFC", value)


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise StoreError(f"{label}: {value!r} is not a valid concept or query id")
    return value


def _ids(row: Mapping[str, Any], key: str, label: str) -> tuple[str, ...]:
    value = row.get(key)
    if not isinstance(value, list):
        raise StoreError(f"{label}: {key} must be a list")
    ids = tuple(_identifier(item, f"{label} {key}") for item in value)
    if len(set(ids)) != len(ids):
        raise StoreError(f"{label}: {key} repeats an id")
    return ids


def _optional_text(value: object, label: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise StoreError(f"{label} must be a string or null")
    return unicodedata.normalize("NFC", value)


def convert_gemini_base(gemini_out: Path, *, author: str) -> list[dict[str, Any]]:
    """The Gemini base files as ``concepts.jsonl`` rows (``cultural`` -> ``vn_cultural``)."""

    rows: list[dict[str, Any]] = []
    for file_name, (group, category) in GEMINI_BASE_FILES.items():
        path = gemini_out / file_name
        try:
            data = path.read_bytes()
        except OSError as error:
            raise StoreError(f"{path} is not readable") from error
        for number, row in enumerate(parse_jsonl(data, str(path)), start=1):
            label = f"{file_name} line {number}"
            if set(row) != GEMINI_BASE_KEYS:
                raise StoreError(f"{label}: keys must be exactly {sorted(GEMINI_BASE_KEYS)}")
            if row["group"] != group:
                raise StoreError(f"{label}: group {row['group']!r} does not match the file")
            near_of = _optional_text(row["near_of"], f"{label} near_of")
            why_distinct = _optional_text(row["why_distinct"], f"{label} why_distinct")
            if category == "near_neighbour" and (near_of is None or why_distinct is None):
                raise StoreError(f"{label}: a near-neighbour needs near_of and why_distinct")
            if category != "near_neighbour" and near_of is not None:
                raise StoreError(f"{label}: only a near-neighbour may name near_of")
            rows.append(
                {
                    "concept_id": _identifier(row["slug"], label),
                    "keyword": _text(row, "keyword", label),
                    "description": _text(row, "description", label),
                    "category": category,
                    "neighbour_of": None if near_of is None else _identifier(near_of, label),
                    "why_distinct": why_distinct,
                    "synthetic_test_data": True,
                    "author": author,
                }
            )
    ids = [row["concept_id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise StoreError("the Gemini base repeats a slug")
    return rows


@dataclass(frozen=True)
class Screened:
    """Import rows that survived the PM id rules, the excluded records and the id map."""

    rows: list[dict[str, Any]]
    excluded: list[dict[str, str]]
    resolved: dict[str, str]


def matching_ids(value: str, known: Iterable[str]) -> list[str]:
    """Every known id equal to ``value`` ignoring case (ids are ASCII by ``ID_PATTERN``)."""

    folded = value.casefold()
    return sorted(item for item in known if item.casefold() == folded)


def screen_mock_base(rows: Sequence[Mapping[str, Any]], real_ids: Iterable[str]) -> Screened:
    """PM rules for a Gemini base (source files stay unedited).

    A slug equal to a real id, ignoring case, is excluded as ``collides_with_real_id``:
    a case-variant slug would make the case-insensitive resolution below ambiguous.
    ``neighbour_of`` resolves to the one real id equal to it ignoring case; no match or
    several matches exclude the record.
    """

    real = sorted(set(real_ids))
    kept: list[dict[str, Any]] = []
    excluded: list[dict[str, str]] = []
    resolved: dict[str, str] = {}
    for row in rows:
        concept_id = row["concept_id"]
        if matching_ids(concept_id, real):
            excluded.append({"concept_id": concept_id, "reason": "collides_with_real_id"})
            continue
        near = row["neighbour_of"]
        if near is not None:
            matches = matching_ids(near, real)
            if len(matches) != 1:
                reason = "near_of_unresolved" if not matches else "near_of_ambiguous"
                excluded.append({"concept_id": concept_id, "reason": reason, "near_of": near})
                continue
            if matches[0] != near:
                resolved[near] = matches[0]
            row = {**row, "neighbour_of": matches[0]}
        kept.append(dict(row))
    return Screened(rows=kept, excluded=excluded, resolved=resolved)


def screen_queries(rows: Sequence[Mapping[str, Any]], concept_ids: Iterable[str]) -> Screened:
    """The same rule for every concept id field of a query, against the base ids.

    A label resolves to the one base id equal to it ignoring case; a label with no match
    or several matches excludes the query. Malformed fields pass through unchanged so
    ``validate_queries`` refuses them.
    """

    known = sorted(set(concept_ids))
    kept: list[dict[str, Any]] = []
    excluded: list[dict[str, str]] = []
    resolved: dict[str, str] = {}
    for row in rows:
        updated = dict(row)
        refusal: dict[str, str] | None = None
        changed: dict[str, str] = {}
        for key in ("gold", "optional", "forbid", "about"):
            labels = row.get(key)
            if not isinstance(labels, list):
                continue
            mapped: list[Any] = []
            for label in labels:
                if not isinstance(label, str):
                    mapped.append(label)
                    continue
                matches = matching_ids(label, known)
                if len(matches) != 1:
                    reason = "unresolved_concept_id" if not matches else "ambiguous_concept_id"
                    refusal = {"query_id": str(row.get("query_id")), "reason": reason, key: label}
                    break
                if matches[0] != label:
                    changed[label] = matches[0]
                mapped.append(matches[0])
            if refusal is not None:
                break
            updated[key] = mapped
        if refusal is None:
            kept.append(updated)
            resolved.update(changed)
        else:
            excluded.append(refusal)
    return Screened(rows=kept, excluded=excluded, resolved=resolved)


def convert_gemini_queries(gemini_out: Path) -> list[dict[str, Any]]:
    """The Gemini query files in spec order, NFC text; labels are checked at load time."""

    rows: list[dict[str, Any]] = []
    for file_name in GEMINI_QUERY_FILES:
        path = gemini_out / file_name
        try:
            data = path.read_bytes()
        except OSError as error:
            raise StoreError(f"{path} is not readable") from error
        for number, row in enumerate(parse_jsonl(data, str(path)), start=1):
            if set(row) != QUERY_KEYS:
                raise StoreError(f"{file_name} line {number}: keys must be the spec line schema")
            rows.append({**row, "text": _text(row, "text", f"{file_name} line {number}")})
    ids = [row["query_id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise StoreError("the Gemini queries repeat a query_id")
    return rows


def _plain_child(entry: Path, parent: Path) -> bool:
    return (
        not entry.is_symlink()
        and not os.path.isjunction(entry)
        and entry.resolve().parent == parent.resolve()
    )


def load_real_concepts(
    database: Path, *, max_bytes: int, max_description_characters: int
) -> list[Concept]:
    """Each keyword folder's ``infor.txt`` through the kb-import parser; read-only."""

    if type(max_bytes) is not int or max_bytes < 1:
        raise StoreError("max_bytes must be a positive integer")
    concepts: list[Concept] = []
    for entry in sorted(database.iterdir(), key=lambda item: item.name):
        if not _plain_child(entry, database) or not entry.is_dir():
            raise StoreError(f"{entry.name}: only plain keyword folders are read")
        infor = entry / INFOR_NAME
        if not _plain_child(infor, entry) or not infor.is_file():
            raise StoreError(f"{entry.name}: {INFOR_NAME} must be a plain file")
        try:
            with infor.open("rb", buffering=0) as stream:
                data = stream.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise InforParseError(
                    "infor_too_large", "infor.txt exceeds the configured byte bound"
                )
            parsed = parse_infor(
                data,
                max_bytes=max_bytes,
                max_description_characters=max_description_characters,
            )
        except InforParseError as error:
            raise StoreError(f"{entry.name}: {error}") from error
        concepts.append(
            Concept(
                concept_id=_identifier(entry.name, "real folder"),
                keyword=parsed.keyword,
                description=parsed.description,
                category=REAL_CATEGORY,
                neighbour_of=None,
                synthetic_test_data=False,
            )
        )
    return concepts


def fold_key(text: str) -> str:
    return " ".join(trigram_fold(text).split())


def validate_base(
    rows: Sequence[Mapping[str, Any]], real: Sequence[Concept]
) -> tuple[Concept, ...]:
    """Real plus mock concepts, sorted by id; every base rule is checked."""

    concepts = list(real)
    for number, row in enumerate(rows, start=1):
        label = f"{CONCEPTS_NAME} line {number}"
        if set(row) != CONCEPT_KEYS:
            raise StoreError(f"{label}: keys must be exactly {sorted(CONCEPT_KEYS)}")
        if row["synthetic_test_data"] is not True:
            raise StoreError(f"{label}: a mock concept must carry synthetic_test_data true")
        if row["category"] not in MOCK_CATEGORIES:
            raise StoreError(f"{label}: unknown category {row['category']!r}")
        neighbour = row["neighbour_of"]
        concepts.append(
            Concept(
                concept_id=_identifier(row["concept_id"], label),
                keyword=_text(row, "keyword", label),
                description=_text(row, "description", label),
                category=row["category"],
                neighbour_of=None if neighbour is None else _identifier(neighbour, label),
                synthetic_test_data=True,
            )
        )
    known = {concept.concept_id for concept in concepts}
    if len(known) != len(concepts):
        raise StoreError("a concept id is used twice across the real and mock concepts")
    for concept in concepts:
        if concept.neighbour_of is not None and concept.neighbour_of not in known:
            raise StoreError(f"{concept.concept_id}: neighbour_of names an unknown concept")
    keys: dict[str, str] = {}
    for concept in concepts:
        key = fold_key(concept.keyword)
        if key in keys:
            raise StoreError(f"{concept.concept_id} and {keys[key]} have the same folded keyword")
        keys[key] = concept.concept_id
    return tuple(sorted(concepts, key=lambda item: item.concept_id))


def load_base(
    root: Path,
    base_dir: Path,
    real_database: Path,
    *,
    max_bytes: int,
    max_description_characters: int,
) -> tuple[tuple[Concept, ...], dict[str, Any]]:
    """Real plus mock concepts, sorted by id, with the base manifest."""

    base = inside(root, base_dir, base=store_root(root) / "base")
    database = inside(root, real_database)
    rows, manifest = read_bound(base, CONCEPTS_NAME)
    real = load_real_concepts(
        database, max_bytes=max_bytes, max_description_characters=max_description_characters
    )
    return validate_base(rows, real), manifest


def validate_queries(
    rows: Sequence[Mapping[str, Any]], concepts: Iterable[Concept]
) -> tuple[Query, ...]:
    """Every label names a known concept and the label sets are disjoint."""

    known = {concept.concept_id for concept in concepts}
    queries: list[Query] = []
    for number, row in enumerate(rows, start=1):
        label = f"{QUERIES_NAME} line {number}"
        if set(row) != QUERY_KEYS:
            raise StoreError(f"{label}: keys must be the spec line schema")
        gold, optional, forbid, about = (
            _ids(row, key, label) for key in ("gold", "optional", "forbid", "about")
        )
        named = set(gold) | set(optional) | set(forbid) | set(about)
        if not named <= known:
            raise StoreError(f"{label}: unknown concept ids {sorted(named - known)}")
        if set(gold) & set(optional) or set(gold) & set(forbid) or set(optional) & set(forbid):
            raise StoreError(f"{label}: gold, optional and forbid must be disjoint")
        none = row["none"]
        if not isinstance(none, bool) or none != (not gold):
            raise StoreError(f"{label}: none must be true exactly when gold is empty")
        mode = _text(row, "mode", label)
        if mode not in QUERY_MODES:
            raise StoreError(f"{label}: mode must be one of {sorted(QUERY_MODES)}")
        queries.append(
            Query(
                query_id=_identifier(row["query_id"], label),
                text=_text(row, "text", label),
                language=_text(row, "language", label),
                slice=_text(row, "slice", label),
                style=_text(row, "style", label),
                mode=mode,
                gold=gold,
                optional=optional,
                forbid=forbid,
                about=about,
                none=none,
                author=_text(row, "author", label),
            )
        )
    ids = [query.query_id for query in queries]
    if len(set(ids)) != len(ids):
        raise StoreError("a query_id is used twice")
    return tuple(queries)


def load_queries(
    root: Path, queries_dir: Path, concepts: Iterable[Concept]
) -> tuple[tuple[Query, ...], dict[str, Any]]:
    """Validated queries from a bound query set anywhere inside the store."""

    directory = inside(root, queries_dir, base=store_root(root))
    rows, manifest = read_bound(directory, QUERIES_NAME)
    return validate_queries(rows, concepts), manifest


def duplicate_text_groups(queries: Iterable[Query]) -> list[list[str]]:
    """Query ids whose texts are equal after folding and collapsing spaces (spec section 2)."""

    groups: dict[str, list[str]] = {}
    for query in queries:
        groups.setdefault(fold_key(query.text), []).append(query.query_id)
    return sorted(sorted(ids) for ids in groups.values() if len(ids) > 1)

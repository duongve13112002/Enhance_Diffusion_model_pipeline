"""The concept-retrieval evaluation store (R3-CONCEPT-RETRIEVAL; R-258, R-261).

Synthetic fixtures only: tiny keyword folders and Gemini-shaped files under ``project_tmp``.
"""

from __future__ import annotations

import json
import os
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.retrieval_eval.store import (
    CONCEPTS_NAME,
    QUERIES_NAME,
    StoreError,
    convert_gemini_base,
    convert_gemini_queries,
    duplicate_text_groups,
    inside,
    load_base,
    load_queries,
    load_real_concepts,
    parse_jsonl,
    read_bound,
    screen_mock_base,
    screen_queries,
    store_root,
    validate_base,
    validate_queries,
    write_bound,
)

LIMITS = {"max_bytes": 4096, "max_description_characters": 512}
REAL = {
    "pho_bo": ("Phở bò", "Món súp bò truyền thống."),
    "cau_vang": ("Cầu Vàng", "Cây cầu ở Bà Nà."),
}
BASE_ROWS: Mapping[str, list[dict[str, Any]]] = {
    "near.jsonl": [
        {
            "slug": "pho_ga",
            "keyword": "Phở gà",
            "description": "Súp gà.",
            "group": "near_neighbour",
            "near_of": "pho_bo",
            "why_distinct": "chicken, not beef",
        }
    ],
    "cultural.jsonl": [
        {
            "slug": "non_la",
            "keyword": "Nón lá",
            "description": "Mũ truyền thống.",
            "group": "cultural",
            "near_of": None,
            "why_distinct": None,
        }
    ],
    "generic.jsonl": [
        {
            "slug": "red_bicycle",
            "keyword": "red bicycle",
            "description": "A plain red bike.",
            "group": "generic",
            "near_of": None,
            "why_distinct": None,
        }
    ],
}


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )


def make_real(root: Path, folders: Mapping[str, tuple[str, str]] = REAL) -> Path:
    database = root / "realdb"
    for name, (keyword, description) in folders.items():
        (database / name).mkdir(parents=True)
        (database / name / "infor.txt").write_text(f"{keyword}\n{description}\n", encoding="utf-8")
    return database


def make_gemini_base(root: Path, rows: Mapping[str, list[dict[str, Any]]] = BASE_ROWS) -> Path:
    out = root / "gemini" / "out"
    for name, items in rows.items():
        write_jsonl(out / name, items)
    return out


def query_row(
    query_id: str,
    text: str,
    *,
    gold: tuple[str, ...] = (),
    optional: tuple[str, ...] = (),
    forbid: tuple[str, ...] = (),
    slice_name: str = "positives_mock",
    mode: str = "generate",
    none: bool | None = None,
) -> dict[str, Any]:
    return {
        "query_id": query_id,
        "text": text,
        "language": "vi",
        "slice": slice_name,
        "style": "plain",
        "mode": mode,
        "gold": list(gold),
        "optional": list(optional),
        "forbid": list(forbid),
        "about": [],
        "none": (not gold) if none is None else none,
        "author": "test",
    }


def bound_base(root: Path) -> tuple[Path, Path]:
    database = make_real(root)
    rows = convert_gemini_base(make_gemini_base(root), author="test")
    base = store_root(root) / "base" / "b1"
    write_bound(base, CONCEPTS_NAME, rows, {"base_id": "b1"})
    return base, database


def test_base_converts_categories_and_loads_with_the_real_concepts(project_tmp: Path) -> None:
    base, database = bound_base(project_tmp)
    concepts, manifest = load_base(project_tmp, base, database, **LIMITS)
    by_id = {concept.concept_id: concept for concept in concepts}
    assert [concept.concept_id for concept in concepts] == sorted(by_id)
    assert by_id["non_la"].category == "vn_cultural"
    assert by_id["pho_ga"].neighbour_of == "pho_bo"
    assert by_id["pho_bo"].category == "real" and not by_id["pho_bo"].synthetic_test_data
    assert all(by_id[name].synthetic_test_data for name in ("pho_ga", "non_la", "red_bicycle"))
    assert manifest["base_id"] == "b1" and manifest["lines"] == 3


def _base_variant(key: str, value: object, file_name: str = "generic.jsonl") -> dict[str, Any]:
    rows = {name: [dict(row) for row in items] for name, items in BASE_ROWS.items()}
    if value is _DROP:
        del rows[file_name][0][key]
    else:
        rows[file_name][0][key] = value
    return rows


_DROP = object()


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        (_base_variant("group", "cultural"), "does not match the file"),
        (_base_variant("near_of", "pho_bo"), "only a near-neighbour"),
        (_base_variant("why_distinct", None, "near.jsonl"), "needs near_of and why_distinct"),
        (_base_variant("extra", 1), "keys must be exactly"),
        (_base_variant("description", _DROP), "keys must be exactly"),
        (_base_variant("slug", "non_la"), "repeats a slug"),
        (_base_variant("slug", "bad id"), "not a valid concept"),
        (_base_variant("keyword", "   "), "non-empty string"),
    ],
)
def test_base_converter_refuses(project_tmp: Path, rows: Any, message: str) -> None:
    with pytest.raises(StoreError, match=message):
        convert_gemini_base(make_gemini_base(project_tmp, rows), author="test")


def _mock(**changes: Any) -> dict[str, Any]:
    row = {
        "concept_id": "red_bicycle",
        "keyword": "red bicycle",
        "description": "A plain red bike.",
        "category": "generic",
        "neighbour_of": None,
        "why_distinct": None,
        "synthetic_test_data": True,
        "author": "test",
    }
    row.update(changes)
    return row


@pytest.mark.parametrize(
    ("row", "message"),
    [
        # Decision 631 (``eba0ce82``): the key is exact NFC plus collapsed spaces, so only a
        # canonically equivalent spelling collides; case and accents no longer fold together.
        (_mock(keyword=unicodedata.normalize("NFD", "Phở bò")), "same folded keyword"),
        (_mock(keyword=unicodedata.normalize("NFD", "Phở  bò")), "same folded keyword"),
        (_mock(concept_id="pho_bo"), "used twice"),
        (_mock(neighbour_of="missing"), "unknown concept"),
        (_mock(synthetic_test_data=False), "synthetic_test_data true"),
        (_mock(synthetic_test_data=1), "synthetic_test_data true"),
        (_mock(category="real"), "unknown category"),
        ({**_mock(), "extra": 1}, "keys must be exactly"),
    ],
)
def test_base_validation_refuses(project_tmp: Path, row: dict[str, Any], message: str) -> None:
    real = load_real_concepts(make_real(project_tmp), **LIMITS)
    with pytest.raises(StoreError, match=message):
        validate_base([row], real)


@pytest.mark.parametrize("keyword", ["Pho Bo", "PHỞ  BÒ", "pho bo"])
def test_a_case_or_accent_variant_is_a_different_keyword_under_exact_nfc(
    project_tmp: Path, keyword: str
) -> None:
    # Decision 631: no case or accent folding manufactures a collision (``trigram_fold``).
    real = load_real_concepts(make_real(project_tmp), **LIMITS)
    concepts = validate_base([_mock(keyword=keyword)], real)
    assert {concept.concept_id for concept in concepts} >= {"pho_bo", "red_bicycle"}


def test_bound_file_refuses_a_changed_digest(project_tmp: Path) -> None:
    base, _ = bound_base(project_tmp)
    data = (base / CONCEPTS_NAME).read_bytes()
    (base / CONCEPTS_NAME).write_bytes(data.replace(b"red bicycle", b"red tricycle"))
    with pytest.raises(StoreError, match="digest"):
        read_bound(base, CONCEPTS_NAME)


def test_bound_directory_is_written_once(project_tmp: Path) -> None:
    base, _ = bound_base(project_tmp)
    with pytest.raises(FileExistsError):
        write_bound(base, CONCEPTS_NAME, [], {})


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ("\N{BYTE ORDER MARK}{}\n".encode(), "byte-order mark"),
        (b'{"a": 1, "a": 2}\n', "duplicate JSON key"),
        (b"[1]\n", "not a JSON object"),
        (b"{}\n\n{}\n", "not one JSON value"),
        (b"\xff\n", "not UTF-8"),
    ],
)
def test_jsonl_parser_refuses(data: bytes, message: str) -> None:
    with pytest.raises(StoreError, match=message):
        parse_jsonl(data, "fixture")


def test_jsonl_parser_accepts_crlf_lines() -> None:
    assert parse_jsonl(b'{"a": 1}\r\n{"b": 2}\r\n', "fixture") == [{"a": 1}, {"b": 2}]


def _known(project_tmp: Path) -> Any:
    base, database = bound_base(project_tmp)
    return load_base(project_tmp, base, database, **LIMITS)[0]


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (query_row("q1", "x", gold=("missing",)), "unknown concept ids"),
        (query_row("q1", "x", gold=("pho_bo",), forbid=("pho_bo",)), "disjoint"),
        (query_row("q1", "x", gold=("pho_bo",), optional=("pho_bo",)), "disjoint"),
        (query_row("q1", "x", gold=("pho_bo",), none=True), "none must be true"),
        (query_row("q1", "x", none=False), "none must be true"),
        (query_row("q1", "x", gold=("pho_bo",), mode="inpaint"), "mode must be"),
        (query_row("q1", "x", gold=("pho_bo", "pho_bo")), "repeats an id"),
        ({**query_row("q1", "x"), "extra": 1}, "spec line schema"),
    ],
)
def test_query_validation_refuses(project_tmp: Path, row: dict[str, Any], message: str) -> None:
    with pytest.raises(StoreError, match=message):
        validate_queries([row], _known(project_tmp))


def test_query_ids_are_unique(project_tmp: Path) -> None:
    rows = [query_row("q1", "a", gold=("pho_bo",)), query_row("q1", "b")]
    with pytest.raises(StoreError, match="used twice"):
        validate_queries(rows, _known(project_tmp))


def test_queries_round_trip_and_duplicate_groups(project_tmp: Path) -> None:
    concepts = _known(project_tmp)
    out = project_tmp / "gemini" / "queries"
    write_jsonl(out / "positives_real.jsonl", [query_row("q1", "Phở bò", gold=("pho_bo",))])
    write_jsonl(
        out / "positives_mock.jsonl",
        [query_row("q2", unicodedata.normalize("NFD", "Phở  bò"), gold=("pho_bo",))],
    )
    for name in ("multi_concept.jsonl", "negation.jsonl"):
        write_jsonl(out / name, [])
    write_jsonl(out / "negatives.jsonl", [query_row("q3", "a cat", slice_name="negatives")])
    rows = convert_gemini_queries(out)
    target = store_root(project_tmp) / "queries" / "s1"
    write_bound(target, QUERIES_NAME, rows, {"set_id": "s1"})
    queries, manifest = load_queries(project_tmp, target, concepts)
    assert [query.query_id for query in queries] == ["q1", "q2", "q3"]
    assert queries[2].none and manifest["lines"] == 3
    assert duplicate_text_groups(queries) == [["q1", "q2"]]


def _near(slug: str, near_of: str | None, category: str = "near_neighbour") -> dict[str, Any]:
    return _mock(concept_id=slug, keyword=slug, category=category, neighbour_of=near_of)


def test_mock_base_screen_excludes_real_id_collisions_and_resolves_near_of() -> None:
    rows = [
        _near("pho_bo", None, "vn_cultural"),
        _near("PHO_BO", None, "generic"),
        _near("bun_bo", "Pho_Bo"),
        _near("pho_ga", "pho_bo"),
        _near("pho_cuon", "missing"),
        _near("red_bicycle", None, "generic"),
    ]
    screened = screen_mock_base(rows, ["pho_bo", "cau_vang"])
    assert screened.excluded == [
        {"concept_id": "pho_bo", "reason": "collides_with_real_id"},
        {"concept_id": "PHO_BO", "reason": "collides_with_real_id"},
        {"concept_id": "pho_cuon", "reason": "near_of_unresolved", "near_of": "missing"},
    ]
    assert screened.resolved == {"Pho_Bo": "pho_bo"}
    by_id = {row["concept_id"]: row for row in screened.rows}
    assert list(by_id) == ["bun_bo", "pho_ga", "red_bicycle"]
    assert by_id["bun_bo"]["neighbour_of"] == by_id["pho_ga"]["neighbour_of"] == "pho_bo"
    assert rows[2]["neighbour_of"] == "Pho_Bo"


def test_mock_base_screen_refuses_an_ambiguous_near_of() -> None:
    screened = screen_mock_base([_near("bun_bo", "pho_bo")], ["Pho_bo", "pho_BO"])
    assert screened.rows == [] and screened.resolved == {}
    assert screened.excluded == [
        {"concept_id": "bun_bo", "reason": "near_of_ambiguous", "near_of": "pho_bo"}
    ]


def test_query_screen_resolves_every_label_field_or_excludes_the_query() -> None:
    known = ["Vinh_ha_long", "pho_bo", "non_la", "Non_la"]
    rows = [
        {**query_row("q1", "a", gold=("vinh_ha_long",), forbid=("PHO_BO",)), "about": ["pho_bo"]},
        query_row("q2", "b", gold=("pho_bo",), optional=("VINH_HA_LONG", "missing")),
        query_row("q3", "c", forbid=("non_la",)),
        {**query_row("q4", "d"), "gold": "pho_bo", "about": [7]},
    ]
    screened = screen_queries(rows, known)
    assert screened.excluded == [
        {"query_id": "q2", "reason": "unresolved_concept_id", "optional": "missing"},
        {"query_id": "q3", "reason": "ambiguous_concept_id", "forbid": "non_la"},
    ]
    # q2's resolution is not recorded: only kept queries contribute to the map.
    assert screened.resolved == {"vinh_ha_long": "Vinh_ha_long", "PHO_BO": "pho_bo"}
    first, malformed = screened.rows
    assert (first["gold"], first["forbid"], first["about"]) == (
        ["Vinh_ha_long"],
        ["pho_bo"],
        ["pho_bo"],
    )
    assert (malformed["gold"], malformed["about"]) == ("pho_bo", [7])
    assert rows[0]["gold"] == ["vinh_ha_long"]


ASCII_ID = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_]{0,8}", fullmatch=True)


@given(
    known=st.lists(ASCII_ID, min_size=1, max_size=6, unique=True),
    labels=st.lists(st.tuples(st.integers(0, 5), st.booleans()), min_size=1, max_size=6),
    stray=ASCII_ID,
)
def test_query_screen_keeps_only_unique_case_insensitive_matches(
    known: list[str], labels: list[tuple[int, bool]], stray: str
) -> None:
    gold = [
        stray if index >= len(known) else (known[index].swapcase() if swap else known[index])
        for index, swap in labels
    ]
    screened = screen_queries([{**query_row("q", "t"), "gold": gold}], known)
    folds = [item.casefold() for item in known]
    unique = all(folds.count(label.casefold()) == 1 for label in gold)
    assert len(screened.rows) == int(unique) and len(screened.excluded) == int(not unique)
    if unique:
        kept = screened.rows[0]["gold"]
        assert all(item in known for item in kept)
        assert [item.casefold() for item in kept] == [label.casefold() for label in gold]
        assert all(known_id in known for known_id in screened.resolved.values())
    else:
        assert screened.resolved == {}


def test_paths_outside_the_root_or_store_are_refused(project_tmp: Path) -> None:
    with pytest.raises(StoreError, match="outside"):
        inside(project_tmp, project_tmp / ".." / "elsewhere")
    with pytest.raises(StoreError, match="outside"):
        load_queries(project_tmp, project_tmp / "queries", ())
    with pytest.raises(StoreError, match="outside"):
        load_base(project_tmp, store_root(project_tmp) / "queries", project_tmp, **LIMITS)


def test_real_database_refuses_links_and_stray_files(project_tmp: Path) -> None:
    database = make_real(project_tmp)
    (database / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(StoreError, match="plain keyword folders"):
        load_real_concepts(database, **LIMITS)
    (database / "notes.txt").unlink()
    elsewhere = make_real(project_tmp / "other", {"x": ("X", "Y")}) / "x"
    try:
        os.symlink(elsewhere, database / "linked", target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi

        # Accounts without the symlink privilege still create junctions.
        _winapi.CreateJunction(str(elsewhere), str(database / "linked"))
    with pytest.raises(StoreError, match="plain keyword folders"):
        load_real_concepts(database, **LIMITS)


def test_real_concept_parse_errors_name_the_folder(project_tmp: Path) -> None:
    database = make_real(project_tmp, {"broken": ("Keyword", "")})
    (database / "broken" / "infor.txt").write_text("Keyword only\n", encoding="utf-8")
    with pytest.raises(StoreError, match="broken"):
        load_real_concepts(database, **LIMITS)

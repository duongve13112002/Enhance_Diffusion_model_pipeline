"""Ratchet on natural-language word tables in source (T-LANG-MODEL-FIRST, decisions 576/577).

Every detected alphabetic table must be in the registry with a class.
Only the ``residual-*`` rows and the ``configs/languages`` data files are language lists; their
count (and their entry count) may only go down. A list moved into JSON stays counted, so deleting a
table from source without removing its registry row, or adding a new list anywhere, fails here.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import STANDALONE_SECTIONS, RuntimeSettings
from tests.support.language_table_scan import (
    FoundTable,
    TableOccurrence,
    scan_language_occurrences,
    scan_module,
)
from tests.support.ratchet_witnesses import (
    assert_source_witnesses,
    load_manifest,
    manifest_witnesses,
    table_witnesses,
)
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "tests" / "fixtures" / "language_table_registry.json"

# The ceilings: the counts at the end of S2 (c0a6e701 plus this task). They may only be LOWERED,
# in the change that deletes the lists (S4); a raise is refused below and needs the user.
# G1 (reviewed authority) deleted 4 lists / 72 entries: 93 -> 89, 2060 -> 1988.
# B6 (the enhancer states its image references) deleted 3 lists / 34 entries:
# 89 -> 86, 1988 -> 1954.
# G5g (negation-blind concept route) deleted 10 lists / 221 entries: 86 -> 76, 1954 -> 1733.
# G5h (gate tables, auto reference, image nouns) deleted 14 source lists / 196 entries and the
# keyword_gate.json data file (its removal needs the PM ``git rm``): the counts are now measured.
# G5i (name key retired, structure-name list deleted) deleted 2 lists / 60 entries: 59 -> 57,
# 1518 -> 1458 (measured from the registry).
# G2k (count grammar and numeral tables deleted) deleted 42 lists / 839 entries: 57 -> 15,
# 1458 -> 619 (measured from the registry).
# G2m (the dead multiplier list of the removed English numeral reader) deleted 1 list / 15
# entries: 15 -> 14, 619 -> 604 (measured from the registry; the PM ``git rm`` of
# ``numerals.json`` and its ``data_files`` row lowers the lists to 13).
# G7d (``closed_grammar`` and the placement and count grammar deleted, ``numerals.json`` row
# removed) deleted the last 14 lists / 604 entries: 14 -> 0, 604 -> 0 (measured from the registry).
MAX_LANGUAGE_LISTS = 0
MAX_LANGUAGE_ENTRIES = 0
JUSTIFIED = {"protocol-bound", "artifact-bound", "safety-bound", "test-only"}
RESIDUAL_PREFIX = "residual-"


def registry() -> dict[str, list[dict[str, Any]]]:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def found_tables() -> list[TableOccurrence]:
    return scan_language_occurrences(ROOT)


@pytest.mark.parametrize(
    ("literal", "entries"),
    [
        ("sáng|tối", 2),
        ("một cụm từ được viết dài hơn giới hạn cũ của bộ kiểm tra", 1),
    ],
)
def test_short_alternations_and_long_phrases_are_checked(literal: str, entries: int) -> None:
    for expression in (repr(literal), repr([literal])):
        assert scan_module(f"WORDS = {expression}\n", "fixture.py") == [
            FoundTable("fixture.py", "WORDS", entries)
        ]


def test_every_table_in_source_is_registered_and_every_row_is_real(
    found_tables: list[TableOccurrence],
) -> None:
    rows = {(row["file"], row["name"]): row for row in registry()["tables"]}
    found = {(hit.table.file, hit.table.name) for hit in found_tables}
    assert found - rows.keys() == set(), "unregistered language table: add a row or delete it"
    assert rows.keys() - found == set(), "stale registry row: delete it and lower the ceiling"


def test_no_table_grew_beyond_its_registered_entry_count(
    found_tables: list[TableOccurrence],
) -> None:
    rows = {(row["file"], row["name"]): row for row in registry()["tables"]}
    grown = [
        f"{table.file}::{table.name} {table.entries} > {rows[(table.file, table.name)]['entries']}"
        for table in (hit.table for hit in found_tables)
        if (table.file, table.name) in rows
        and table.entries > int(rows[(table.file, table.name)]["entries"])
    ]
    assert not grown, grown


def test_every_table_occurrence_has_a_matching_full_expression_witness(
    found_tables: list[TableOccurrence],
) -> None:
    assert_source_witnesses(
        table_witnesses(found_tables), manifest_witnesses(load_manifest(), "C25")
    )


def test_standalone_optional_sections_match_the_reviewed_members_and_admission() -> None:
    name = "STANDALONE_OPTIONAL_SECTIONS"
    file = "src/image_correction/config.py"
    row = next(row for row in registry()["tables"] if (row["file"], row["name"]) == (file, name))
    expected = {role: frozenset(sections) for role, sections in row["schema_members"].items()}
    tree = ast.parse((ROOT / file).read_text(encoding="utf-8"), filename=file)
    declaration = next(
        node
        for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == name
    )
    match declaration.value:
        case ast.Call(
            func=ast.Name(id="MappingProxyType"), args=[ast.Dict() as roles], keywords=[]
        ):
            pass
        case _:
            pytest.fail(f"{name} changed its mapping representation")
    actual: dict[str, frozenset[str]] = {}
    for key, sections in zip(roles.keys, roles.values, strict=True):
        role = ast.literal_eval(key)
        assert isinstance(role, str) and role not in actual
        match sections:
            case ast.Call(func=ast.Name(id="frozenset"), args=[ast.Set() as members], keywords=[]):
                names = [ast.literal_eval(member) for member in members.elts]
                assert len(set(names)) == len(names)
                actual[role] = frozenset(names)
            case _:
                pytest.fail(f"{name}.{role} changed its section representation")
    assert actual == expected

    for role, sections in expected.items():
        base = {"service_profile": role, **dict.fromkeys(STANDALONE_SECTIONS[role], object())}
        assert RuntimeSettings.restrict_standalone_sections(base) == base
        allowed = {**base, **dict.fromkeys(sections, object())}
        assert RuntimeSettings.restrict_standalone_sections(allowed) == allowed
        for foreign in set().union(*expected.values()) - sections - set(base):
            with pytest.raises(ValueError, match=f"unrelated sections.*{foreign}"):
                RuntimeSettings.restrict_standalone_sections({**allowed, foreign: object()})


def test_every_row_has_a_known_class_and_a_reason() -> None:
    reasons = registry().get("reasons", {})
    for row in registry()["tables"]:
        cls = str(row["class"])
        assert cls in JUSTIFIED or cls.startswith(RESIDUAL_PREFIX), row
        assert str(row["reason"]).strip(), row
        if row["reason"] in reasons:
            assert len(reasons[row["reason"]]) >= 40, row
    for row in registry()["data_files"]:
        assert row["class"] == "data-file" and str(row["reason"]).strip(), row


def test_the_data_files_are_exactly_the_language_data_in_configs() -> None:
    listed = {str(row["path"]) for row in registry()["data_files"]}
    actual = {
        path.relative_to(ROOT).as_posix()
        for path in tracked_configs(ROOT, "*", subdir="configs/languages")
    }
    assert actual == listed


def test_the_language_list_count_never_rises() -> None:
    document = registry()
    residual = [row for row in document["tables"] if str(row["class"]).startswith(RESIDUAL_PREFIX)]
    lists = len(residual) + len(document["data_files"])
    entries = sum(int(row["entries"]) for row in residual)
    assert lists <= MAX_LANGUAGE_LISTS
    assert entries <= MAX_LANGUAGE_ENTRIES

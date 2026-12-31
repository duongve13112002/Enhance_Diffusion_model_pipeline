"""Ratchet on natural-language word tables in source (T-LANG-MODEL-FIRST, decisions 576/577).

Every detected alphabetic table must be in the registry with a class. A row is keyed by file and
symbol name (decision 1230, D2): no line and no source digest, so an edit elsewhere in the file
never fails here, while a new symbol, a second table under a registered name or a table
whose entry count changed does.
Only the ``residual-*`` rows and the ``configs/languages`` data files are language lists; their
count (and their entry count) may only go down. A list moved into JSON stays counted, so deleting a
table from source without removing its registry row, or adding a new list anywhere, fails here.
"""

from __future__ import annotations

import ast
import json
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import STANDALONE_SECTIONS, RuntimeSettings
from tests.support.language_table_scan import FoundTable, scan_language_tables, scan_module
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
def found_tables() -> list[FoundTable]:
    return scan_language_tables(ROOT)


def table_failures(
    found: Iterable[FoundTable], rows: Iterable[dict[str, Any]]
) -> tuple[list[str], list[str], list[str]]:
    """Unregistered tables, stale rows and tables of another size than their row, by symbol name.

    ``occurrences`` (default 1) is how often a file assigns the same name in the same scope.
    The size is exact: a row that states more entries than its table has would hide a later growth.
    """

    registered: Counter[tuple[str, str]] = Counter()
    entries: dict[tuple[str, str], int] = {}
    for row in rows:
        key = str(row["file"]), str(row["name"])
        registered[key] += int(row.get("occurrences", 1))
        entries[key] = int(row["entries"])
    tables = list(found)
    actual = Counter((table.file, table.name) for table in tables)
    return (
        sorted("::".join(key) for key in actual - registered),
        sorted("::".join(key) for key in registered - actual),
        sorted(
            f"{table.file}::{table.name} {table.entries} != {entries[table.file, table.name]}"
            for table in tables
            if table.entries != entries.get((table.file, table.name), table.entries)
        ),
    )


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
    found_tables: list[FoundTable],
) -> None:
    unregistered, stale, resized = table_failures(found_tables, registry()["tables"])
    assert not unregistered, f"unregistered language table: add a row or delete it: {unregistered}"
    assert not stale, f"stale registry row: delete it and lower the ceiling: {stale}"
    assert not resized, f"a table has another entry count than its reviewed row: {resized}"


def test_row_names_are_unique_and_only_repeated_names_count_occurrences() -> None:
    rows = registry()["tables"]
    names = [(row["file"], row["name"]) for row in rows]
    assert len(names) == len(set(names))
    assert all(type(row.get("occurrences", 2)) is int for row in rows)
    assert all(row.get("occurrences", 2) >= 2 for row in rows)


TABLE_FILE = "src/image_correction/config.py"


def _real_module_failures(edit: Callable[[str], str]) -> tuple[list[str], list[str], list[str]]:
    """The gate's answer for one real registered module after ``edit`` changed its text."""

    text = (ROOT / TABLE_FILE).read_text(encoding="utf-8")
    rows = [row for row in registry()["tables"] if row["file"] == TABLE_FILE]
    assert rows
    return table_failures(scan_module(edit(text), TABLE_FILE), rows)


def test_moved_lines_and_unrelated_edits_of_a_registered_file_never_fail() -> None:
    assert _real_module_failures(lambda text: text) == ([], [], [])
    assert _real_module_failures(
        lambda text: "# note\n" * 7 + text + "\n\ndef unrelated() -> int:\n    return 3\n"
    ) == ([], [], [])


@pytest.mark.parametrize(
    ("planted", "expected"),
    [
        ('PLANTED_WORDS = {"red", "blue"}', "PLANTED_WORDS"),
        ('class Planted:\n    WORDS = ("red",)', "Planted.WORDS"),
        # A second table under a registered name is a new table, not a reviewed one.
        (
            'STANDALONE_OPTIONAL_SECTIONS = {"red": ("blue",)}',
            "STANDALONE_OPTIONAL_SECTIONS",
        ),
    ],
)
def test_a_new_table_in_a_registered_file_is_refused(planted: str, expected: str) -> None:
    unregistered, stale, _ = _real_module_failures(lambda text: f"{text}\n{planted}\n")
    assert (unregistered, stale) == ([f"{TABLE_FILE}::{expected}"], [])


def test_a_removed_or_resized_table_is_refused() -> None:
    row = {"file": "m.py", "name": "WORDS", "entries": 1}
    assert table_failures(scan_module("OTHER = 1\n", "m.py"), [row]) == ([], ["m.py::WORDS"], [])
    assert table_failures(scan_module('WORDS = {"red", "blue"}\n', "m.py"), [row]) == (
        [],
        [],
        ["m.py::WORDS 2 != 1"],
    )
    # A row with slack is refused too: it would hide a later addition.
    assert table_failures(scan_module('WORDS = {"red"}\n', "m.py"), [{**row, "entries": 2}]) == (
        [],
        [],
        ["m.py::WORDS 1 != 2"],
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

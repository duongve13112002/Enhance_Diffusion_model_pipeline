"""Ratchet on natural-language word tables in source (T-LANG-MODEL-FIRST, decisions 576/577).

Every module-level table with eight or more alphabetic entries must be in the registry with a class.
Only the ``residual-*`` rows and the ``configs/languages`` data files are language lists; their
count (and their entry count) may only go down. A list moved into JSON stays counted, so deleting a
table from source without removing its registry row, or adding a new list anywhere, fails here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.support.language_table_scan import scan_language_tables
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "tests" / "fixtures" / "language_table_registry.json"

# The ceilings: the counts at the end of S2 (c0a6e701 plus this task). They may only be LOWERED,
# in the change that deletes the lists (S4); a raise is refused below and needs the user.
# G1 (reviewed authority) deleted 4 lists / 72 entries: 93 -> 89, 2060 -> 1988.
# B6 (the enhancer states its image references) deleted 3 lists / 34 entries:
# 89 -> 86, 1988 -> 1954.
# G5g (negation-blind concept route) deleted 10 lists / 221 entries: 86 -> 76, 1954 -> 1733.
MAX_LANGUAGE_LISTS = 76
MAX_LANGUAGE_ENTRIES = 1733
JUSTIFIED = {"protocol-bound", "artifact-bound", "safety-bound", "non-language"}
RESIDUAL_PREFIX = "residual-"


def registry() -> dict[str, list[dict[str, Any]]]:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def test_every_table_in_source_is_registered_and_every_row_is_real() -> None:
    rows = {(row["file"], row["name"]): row for row in registry()["tables"]}
    found = {(table.file, table.name): table for table in scan_language_tables(ROOT)}
    assert set(found) - set(rows) == set(), "unregistered language table: add a row or delete it"
    assert set(rows) - set(found) == set(), "stale registry row: delete it and lower the ceiling"


def test_no_table_grew_beyond_its_registered_entry_count() -> None:
    rows = {(row["file"], row["name"]): row for row in registry()["tables"]}
    grown = [
        f"{table.file}::{table.name} {table.entries} > {rows[(table.file, table.name)]['entries']}"
        for table in scan_language_tables(ROOT)
        if (table.file, table.name) in rows
        and table.entries > int(rows[(table.file, table.name)]["entries"])
    ]
    assert not grown, grown


def test_every_row_has_a_known_class_and_a_reason() -> None:
    for row in registry()["tables"]:
        cls = str(row["class"])
        assert cls in JUSTIFIED or cls.startswith(RESIDUAL_PREFIX), row
        assert str(row["reason"]).strip(), row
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

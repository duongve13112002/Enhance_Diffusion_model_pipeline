"""Ratchet on literal grant/permission tables in the runtime source.

T-AUDIT-GATES G3; S23, decisions 315, 457.

``LEGACY_ARM_GRANTS`` kept per-window Claude spend grants (keys 412, 429, 439, 451) in
``src/image_correction/claude_settings.py`` after the grant had become a profile value, and nothing
noticed. Every dict literal keyed by a decision/window id, every set of such ids, and every
module- or class-level dict keyed by a provider or model name must carry a reviewed row in
``tests/support/literal_table_inventory.json`` (class and reason). A new table fails until a
reviewer reads its row; a row whose table is gone fails (stale), so a fix deletes its row; and the
count of ``defect-pending`` rows may only fall.

Decision 660 narrowed the blocking gate to that scope (``image_correction/``, decision and name
kinds); the other literal candidates are a report that never fails.

Decision 530 moved ``LEGACY_ARM_GRANTS`` into a sha-pinned data file, so its ``defect-pending`` row
is gone and the ceiling is 0; the test below keeps it from coming back.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import pytest

from tests.support import literal_table_scan as scan
from tests.support.source_root import source_root

MIN_MODULES = 300  # coverage guard: a wrong source root must not pass with zero tables
LEGACY_GRANTS_KEY = "image_correction/claude_settings.py::<module>::decision-table::412,429,439,451"


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    return scan.load()


@pytest.fixture(scope="module")
def rows(document: dict[str, Any]) -> list[dict[str, Any]]:
    value = document["rows"]
    assert isinstance(value, list)
    return value


@pytest.fixture(scope="module")
def found(document: dict[str, Any]) -> list[scan.Table]:
    return scan.scan(source_root(), document["patterns"])


def test_the_scan_reads_the_runtime_source() -> None:
    assert len(scan.source_files(source_root())) >= MIN_MODULES


def test_every_literal_table_has_a_reviewed_row(
    found: list[scan.Table], rows: list[dict[str, Any]]
) -> None:
    unclassified, _ = scan.compare(scan.gate_scope(found), rows)
    assert not unclassified, (
        f"{len(unclassified)} literal table(s) without a row. A table keyed by decision/window ids "
        "or by provider/model names bakes a user or deployment choice into source (decisions 315, "
        "457): move the data into a validated profile value, or add a row with its class and "
        f"reason to tests/support/literal_table_inventory.json: {unclassified[:5]}"
    )


def test_the_gate_covers_runtime_decision_and_name_tables_only(
    found: list[scan.Table],
) -> None:
    scope = scan.gate_scope(found)
    assert scope, "the gate scope must not be empty"
    assert all(t.file.startswith("image_correction/") and t.kind in scan.GATE_KINDS for t in scope)
    assert len(scope) < len(found)


def test_the_wide_scan_is_a_report_that_never_fails(
    found: list[scan.Table], record_property: Any
) -> None:
    # Decision 660: every candidate outside the gate scope is informational; only the sums are
    # checked, never how many candidates lack a row.
    summary = scan.report(found)
    assert summary["candidates"] == len(found) == sum(summary["by_kind"].values())
    assert summary["gate_scope"] + summary["outside_gate"] == len(found)
    record_property("wide_scan_candidates", summary["candidates"])
    record_property("gate_scope_tables", summary["gate_scope"])


def test_no_row_outlives_its_table(found: list[scan.Table], rows: list[dict[str, Any]]) -> None:
    # Checked against the wide scan: a reviewed row outside the gate scope (the scripts row)
    # stays valid while its table exists with the same bytes.
    _, stale = scan.compare(found, rows)
    assert not stale, (
        f"{len(stale)} inventory row(s) without a table in the source (the table was fixed or "
        f"moved: delete its row and lower defect_pending_ceiling): {stale[:5]}"
    )


def test_row_keys_are_unique(rows: list[dict[str, Any]]) -> None:
    keys = [row["key"] for row in rows]
    assert len(keys) == len(set(keys))


def test_rows_are_complete_and_their_reasons_are_real(
    document: dict[str, Any], rows: list[dict[str, Any]]
) -> None:
    assert document["schema"] == scan.SCHEMA
    reason_class: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        assert set(row) == set(scan.ROW_FIELDS), row["key"]
        assert len(row["source_sha256"]) == 64 and all(
            char in "0123456789abcdef" for char in row["source_sha256"]
        ), row["key"]
        assert row["class"] in scan.ACTIONS, row["key"]
        assert row["action"] in scan.ACTIONS[row["class"]], row["key"]
        assert len(row["reason"]) >= scan.MIN_REASON_LENGTH, row["key"]
        # Only a defect names the task that removes it; an allowed literal has no owner.
        assert bool(row["owner"]) == (row["class"] == "defect-pending"), row["key"]
        reason_class[row["reason"]].add(row["class"])
    assert all(len(classes) == 1 for classes in reason_class.values())
    assert len({row["reason"] for row in rows}) == len(rows), "one reason copied across rows"


def test_defect_pending_rows_only_fall(
    document: dict[str, Any], rows: list[dict[str, Any]]
) -> None:
    pending = [row for row in rows if row["class"] == "defect-pending"]
    # Test-only integrity invariant: a new defect cannot authorize its own raised allowance.
    assert not pending, "literal-table defects must be fixed, never budgeted by their own inventory"
    assert document["defect_pending_ceiling"] == 0


def test_legacy_arm_grants_left_the_source_and_the_inventory(
    found: list[scan.Table], rows: list[dict[str, Any]]
) -> None:
    # Decision 530 moved LEGACY_ARM_GRANTS to a sha-pinned data file; neither the table nor its
    # former defect-pending row may come back.
    assert all(table.key != LEGACY_GRANTS_KEY for table in found)
    assert all(row["key"] != LEGACY_GRANTS_KEY for row in rows)


def test_the_patterns_find_what_they_are_for(
    found: list[scan.Table], document: dict[str, Any]
) -> None:
    # Today's src holds no decision-keyed table (530 removed the last); the synthetic trees in
    # test_literal_table_scan.py prove that kind is still found.
    kinds = {table.kind for table in found}
    assert {scan.KIND_DECISION_SET, scan.KIND_NAME_TABLE} <= kinds
    assert document["patterns"]["decision_key"] and document["patterns"]["name_key"]

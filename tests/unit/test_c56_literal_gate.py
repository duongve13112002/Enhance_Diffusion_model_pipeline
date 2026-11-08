"""A literal-table defect cannot grant itself permission by raising its inventory ceiling."""

from __future__ import annotations

import pytest

from tests.unit.test_src_no_literal_tables import test_defect_pending_rows_only_fall as gate


def test_raising_the_inventory_ceiling_cannot_admit_a_defect() -> None:
    with pytest.raises(AssertionError):
        gate({"defect_pending_ceiling": 1}, [{"class": "defect-pending"}])


def test_a_raised_allowance_with_no_defects_is_still_refused() -> None:
    with pytest.raises(AssertionError):
        gate({"defect_pending_ceiling": 1}, [])


def test_a_class_label_cannot_approve_changed_source_values() -> None:
    import hashlib

    from tests.support import literal_table_scan as scan

    patterns = scan.load()["patterns"]
    old_source = 'CHOICES = {"gemini": "a"}'
    old = scan.scan_modules([("scripts/example.py", old_source)], **patterns)
    row = {
        "key": old[0].key,
        "class": "protocol-bound",
        "source_sha256": hashlib.sha256(old_source.encode()).hexdigest(),
    }
    assert scan.compare(old, [row]) == ([], [])
    new = scan.scan_modules([("scripts/example.py", 'CHOICES = {"gemini": "b"}')], **patterns)
    assert new[0].key == old[0].key
    assert scan.compare(new, [row]) == ([new[0].key], [old[0].key])
    row.pop("source_sha256")
    assert scan.compare(old, [row])[0] == [old[0].key]


def test_data_policy_changes_require_a_new_bound_review() -> None:
    from tests.support import literal_table_scan as scan

    old = scan.scan_data("configs/example.yaml", "limit: 1\n")
    row = {"key": old[0].key, "class": "safety-bound", "source_sha256": old[0].source_sha256}
    assert scan.compare(old, [row]) == ([], [])
    new = scan.scan_data("configs/example.yaml", "limit: 9\n")
    assert scan.compare(new, [row])[0] == [new[0].key]

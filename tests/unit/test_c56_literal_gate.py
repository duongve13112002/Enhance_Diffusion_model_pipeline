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


def test_a_class_label_cannot_approve_an_added_choice() -> None:
    from tests.support import literal_table_scan as scan

    patterns = scan.load()["patterns"]
    old = scan.scan_modules([("scripts/example.py", 'CHOICES = {"gemini": "a"}')], **patterns)
    row = {"key": old[0].key, "class": "protocol-bound"}
    assert scan.compare(old, [row]) == ([], [])
    new_source = 'CHOICES = {"gemini": "a", "claude": "b"}'
    new = scan.scan_modules([("scripts/example.py", new_source)], **patterns)
    assert scan.compare(new, [row]) == ([new[0].key], [old[0].key])


def test_a_new_data_document_requires_its_own_review() -> None:
    from tests.support import literal_table_scan as scan

    old = scan.scan_data("configs/example.yaml", "limit: 1\n")
    row = {"key": old[0].key, "class": "safety-bound"}
    assert scan.compare(old, [row]) == ([], [])
    new = scan.scan_data("configs/other.yaml", "limit: 1\n")
    assert scan.compare([*old, *new], [row]) == ([new[0].key], [])

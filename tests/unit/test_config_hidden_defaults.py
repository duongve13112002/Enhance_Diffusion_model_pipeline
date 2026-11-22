"""Gate 3: no hidden material default in the profile models (G9a, decision 315, section 5).

A profile that leaves a user or deployment choice out is refused; the source never completes it.
``tests/support/config_default_scan.py`` finds the three shapes that hide such a value (a
``DEFAULT_*`` constant, an ``exclude_if`` that is not a pure absence test, a non-absent field
default in ``config.py`` or a literal field default that carries a choice in any other module
of the package, G9b); each needs a reviewed row in
``tests/fixtures/config_default_registry.json``.
The allowed classes are real limits (protocol-bound, artifact-bound, safety-bound fail-closed
denies); ``defect`` rows are hidden defaults still to move into the profiles and may only fall.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.support import config_default_scan as scan
from tests.support.source_root import source_root

REGISTRY = Path(__file__).resolve().parents[1] / "fixtures" / "config_default_registry.json"
SCHEMA = "config-default-registry-v1"
CLASSES = frozenset({"protocol-bound", "artifact-bound", "safety-bound", "test-only", "defect"})
MIN_REASON_LENGTH = 40
# Lower in the change that moves a default into the profiles; a rise means a new hidden default:
# make the field required instead.
# G9b: the 8 profile-model defects and 14 of the 20 the widened scan found outside ``config.py``
# are cleared (required keys); what stays is the bootstrap tool (3, needs ``model_setup`` keys)
# and the local-vision verifier (3, needs a vision key), counted and still to clear.
DEFECT_CEILING = 0


@pytest.fixture(scope="module")
def found() -> list[scan.Finding]:
    return scan.scan(source_root())


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    loaded = json.loads(REGISTRY.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_the_scan_reads_the_profile_models(found: list[scan.Finding]) -> None:
    assert any(row.file == "image_correction/config.py" for row in found)


def test_every_hidden_default_is_registered(
    found: list[scan.Finding], document: dict[str, Any]
) -> None:
    rows = {row["key"] for row in document["rows"]}
    missing = [row.key for row in found if row.key not in rows]
    assert not missing, (
        f"{len(missing)} hidden default(s) without a row. A user or deployment choice must be a "
        "required profile value (decision 315): drop the default and add the key to every "
        f"committed profile. Found: {missing[:6]}"
    )


def test_no_row_outlives_its_default(found: list[scan.Finding], document: dict[str, Any]) -> None:
    present = {row.key for row in found}
    stale = [row["key"] for row in document["rows"] if row["key"] not in present]
    assert not stale, f"{len(stale)} registry row(s) without a default in the source: {stale[:6]}"


def test_a_row_records_the_default_it_reviewed(
    found: list[scan.Finding], document: dict[str, Any]
) -> None:
    by_key = {row.key: row for row in found}
    changed = [
        f"{row['key']}: reviewed {row['default']!r}, source has {by_key[row['key']].default!r}"
        for row in document["rows"]
        if row["key"] in by_key and by_key[row["key"]].default != row["default"]
    ]
    assert not changed, f"a reviewed default changed, review it again: {changed[:4]}"


def test_classes_and_reasons_are_valid(document: dict[str, Any]) -> None:
    assert document["schema"] == SCHEMA
    reasons = document["reasons"]
    keys = [row["key"] for row in document["rows"]]
    assert len(keys) == len(set(keys))
    for row in document["rows"]:
        assert set(row) == {"key", "class", "reason", "default"}, row["key"]
        assert row["class"] in CLASSES, row["key"]
        assert row["reason"] in reasons, row["key"]
        assert len(reasons[row["reason"]]) >= MIN_REASON_LENGTH, row["reason"]
    assert {row["reason"] for row in document["rows"]} == set(reasons), "unused or missing reason"


def test_a_reason_belongs_to_one_class(document: dict[str, Any]) -> None:
    classes: dict[str, set[str]] = {}
    for row in document["rows"]:
        classes.setdefault(row["reason"], set()).add(row["class"])
    split = {reason: found for reason, found in classes.items() if len(found) > 1}
    assert not split, f"one reason under two classes: {sorted(split)}"


def test_the_defect_count_only_falls(document: dict[str, Any]) -> None:
    defects = sum(1 for row in document["rows"] if row["class"] == "defect")
    assert defects == DEFECT_CEILING, (
        "lower DEFECT_CEILING with the change that moves a default into the profiles (a rise "
        "means a new hidden default: make the field required instead)"
    )

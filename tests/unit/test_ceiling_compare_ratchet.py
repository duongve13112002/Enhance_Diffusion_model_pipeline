"""Gate 4: every literal numeric limit written as code carries a reviewed class and reason (G9a).

``test_le_cap_ratchet`` covers ``le=`` in field declarations. This gate covers the other spelling of
a ceiling: a comparison with a chosen literal (``if value > 600``, ``2 <= slots <= 16``,
``len(images) > 66``). Each one in ``src/image_correction`` needs a row in
``tests/fixtures/ceiling_compare_registry.json``: ``protocol-bound``, ``artifact-bound`` or
``safety-bound`` with the reason it is a real limit, or ``defect`` (a chosen limit that is not yet
a profile value). The defect count may only fall. A limit on a user or deployment value is not
added by adding a row: the literal is dropped and the profile value is validated (decision 315).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from tests.support import ceiling_compare_scan as scan
from tests.support.source_root import source_root

REGISTRY = Path(__file__).resolve().parents[1] / "fixtures" / "ceiling_compare_registry.json"
SCHEMA = "ceiling-compare-registry-v1"
JUSTIFIED = frozenset({"protocol-bound", "artifact-bound", "safety-bound"})
CLASSES = JUSTIFIED | {"defect"}
MIN_REASON_LENGTH = 40
MIN_MODULES = 300  # coverage guard: a wrong source root must not pass with nothing scanned
# Lower in the change that clears defects; a rise means a new limit on a chosen value: drop it.
# G9b: the six English stem sites, the SAM smoke cadence and the resume bound are gone from the
# source; what stays are the smoke thresholds (flux2, editor, qwen21, images-edit qualification,
# cold start) and MIN_HOST_SUPPORT_FRACTION (held by w-lmf-g7d), counted and to clear.
DEFECT_CEILING = 19


@pytest.fixture(scope="module")
def found() -> Counter[tuple[str, str]]:
    return scan.scan(source_root())


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    loaded = json.loads(REGISTRY.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def registered(document: dict[str, Any]) -> Counter[tuple[str, str]]:
    sites: Counter[tuple[str, str]] = Counter()
    for group in document["groups"]:
        for file, expressions in group["sites"].items():
            sites.update((file, expression) for expression in expressions)
    return sites


def test_scan_reads_the_runtime_source() -> None:
    assert len(scan.source_files(source_root())) >= MIN_MODULES


def test_every_limit_is_registered(
    found: Counter[tuple[str, str]], document: dict[str, Any]
) -> None:
    missing = sorted((found - registered(document)).elements())
    assert not missing, (
        f"{len(missing)} comparison(s) with a literal limit have no row. A limit on a user or "
        "deployment value must become a validated profile value (decision 315); a real wire, "
        "artifact or safety limit gets a row with its reason in "
        f"tests/fixtures/ceiling_compare_registry.json: {missing[:6]}"
    )


def test_no_row_outlives_its_limit(
    found: Counter[tuple[str, str]], document: dict[str, Any]
) -> None:
    stale = sorted((registered(document) - found).elements())
    assert not stale, f"{len(stale)} registry site(s) not in the source: {stale[:6]}"


def test_classes_and_reasons_are_valid(document: dict[str, Any]) -> None:
    assert document["schema"] == SCHEMA
    reasons = document["reasons"]
    used: set[str] = set()
    owner: dict[str, str] = {}
    for group in document["groups"]:
        assert group["class"] in CLASSES, group
        assert group["reason"] in reasons, group["reason"]
        assert len(reasons[group["reason"]]) >= MIN_REASON_LENGTH, group["reason"]
        assert owner.setdefault(group["reason"], group["class"]) == group["class"], (
            f"reason {group['reason']} is used under two classes"
        )
        assert group["sites"], group
        used.add(group["reason"])
    assert used == set(reasons), f"unused reasons: {sorted(set(reasons) - used)}"


def test_a_site_has_one_class(document: dict[str, Any]) -> None:
    classes: dict[tuple[str, str], set[str]] = {}
    for group in document["groups"]:
        for file, expressions in group["sites"].items():
            for expression in expressions:
                classes.setdefault((file, expression), set()).add(group["class"])
    split = [site for site, found_classes in classes.items() if len(found_classes) > 1]
    assert not split, f"one comparison under two classes: {split[:5]}"


def test_the_defect_count_only_falls(document: dict[str, Any]) -> None:
    defects = sum(
        len(expressions)
        for group in document["groups"]
        if group["class"] == "defect"
        for expressions in group["sites"].values()
    )
    assert defects == DEFECT_CEILING, (
        "lower DEFECT_CEILING with the change that clears defects (a rise means a new limit on "
        "a chosen value: remove the literal instead)"
    )

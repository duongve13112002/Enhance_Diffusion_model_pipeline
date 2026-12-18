"""Gate 4: every literal numeric limit written as code carries a reviewed class and reason (G9a).

``test_le_cap_ratchet`` covers ``le=`` in field declarations. This gate covers the other spelling of
a ceiling: a comparison with a chosen literal (``if value > 600``, ``2 <= slots <= 16``,
``len(images) > 66``). Each occurrence in the scanner scope needs a reviewed row. The supplement
binds each row to its statements (enclosing scope plus expression text, never a line or column)
and permits ``test-only`` for fixture and test machinery.
Limits on user or deployment values require validated profile fields (decision 315).
"""

from __future__ import annotations

import ast
import json
from collections import Counter
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from tests.support import ceiling_compare_scan as scan
from tests.support.source_root import source_root

REGISTRY = Path(__file__).resolve().parents[1] / "fixtures" / "ceiling_compare_registry.json"
REVIEW = REGISTRY.with_name("ceiling_compare_review.json")
SCHEMA = "ceiling-compare-registry-v1"
CLASSES = frozenset({"protocol-bound", "artifact-bound", "safety-bound", "defect"})
REVIEW_CLASSES = CLASSES | {"test-only"}
MIN_REASON_LENGTH = 40
MIN_MODULES = 300  # coverage guard: a wrong source root must not pass with nothing scanned
# A deployment choice gets a required profile value. A registry entry cannot approve it.
DEFECT_CEILING = 0


@pytest.fixture(scope="module")
def found() -> Counter[tuple[str, str]]:
    return scan.scan(source_root())


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    loaded = json.loads(REGISTRY.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


@pytest.fixture(scope="module")
def review() -> list[dict[str, Any]]:
    loaded = json.loads(REVIEW.read_text(encoding="utf-8"))
    assert loaded["schema"] == "ceiling-compare-review-v1"
    rows = loaded["rows"]
    assert isinstance(rows, list)
    return rows


def registered(document: dict[str, Any], review: list[dict[str, Any]]) -> Counter[tuple[str, str]]:
    sites: Counter[tuple[str, str]] = Counter()
    for group in document["groups"]:
        for file, expressions in group["sites"].items():
            sites.update((file, expression) for expression in expressions)
    for row in review:
        sites[row["file"], row["site"]] += row["count"]
    return sites


def test_scan_reads_the_runtime_source() -> None:
    assert len(scan.source_files(source_root())) >= MIN_MODULES


def test_every_limit_is_registered(
    found: Counter[tuple[str, str]], document: dict[str, Any], review: list[dict[str, Any]]
) -> None:
    missing = sorted((found - registered(document, review)).elements())
    assert not missing, (
        f"{len(missing)} comparison(s) with a literal limit have no row. A limit on a user or "
        "deployment value must become a validated profile value (decision 315); each supported "
        f"limit needs its reason in tests/fixtures/ceiling_compare_review.json: {missing[:6]}"
    )


def test_no_row_outlives_its_limit(
    found: Counter[tuple[str, str]], document: dict[str, Any], review: list[dict[str, Any]]
) -> None:
    stale = sorted((registered(document, review) - found).elements())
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


def test_a_site_has_one_class(document: dict[str, Any], review: list[dict[str, Any]]) -> None:
    classes: dict[tuple[str, str], set[str]] = {}
    for group in document["groups"]:
        for file, expressions in group["sites"].items():
            for expression in expressions:
                classes.setdefault((file, expression), set()).add(group["class"])
    for row in review:
        classes.setdefault((row["file"], row["site"]), set()).add(row["class"])
    split = [site for site, found_classes in classes.items() if len(found_classes) > 1]
    assert not split, f"one comparison under two classes: {split[:5]}"


@cache
def _source_expressions(path: Path) -> dict[tuple[str, str], list[ast.Compare | ast.Call]]:
    return scan.scoped_expressions(path.read_text(encoding="utf-8"), str(path))


def _matches_named_operand(node: ast.Compare | ast.Call, name: str) -> bool:
    parts = (node.left, *node.comparators) if isinstance(node, ast.Compare) else node.args
    return any(name in scan._mentioned_names(part) for part in parts)


def test_review_rows_bind_their_source_expressions(review: list[dict[str, Any]]) -> None:
    source = source_root()
    files = {scan.relative_name(path, source): path for path in scan.source_files(source)}
    keys = set()
    for row in review:
        assert set(row) == {"file", "site", "class", "reason", "count", "anchors"}, row
        key = row["file"], row["site"]
        assert key not in keys, key
        keys.add(key)
        assert row["class"] in REVIEW_CLASSES, key
        if row["class"] == "test-only":
            path = Path(row["file"])
            assert path.is_relative_to("tests") or path.is_relative_to(
                "tools/agent-workflow/tests"
            ), key
        assert len(row["reason"]) >= MIN_REASON_LENGTH, key
        assert type(row["count"]) is int and row["count"] > 0, key
        failures = anchor_failures(row, _source_expressions(files[row["file"]]))
        assert not failures, (key, failures)


def anchor_failures(
    row: dict[str, Any], expressions: dict[tuple[str, str], list[ast.Compare | ast.Call]]
) -> list[str]:
    """Why a review row no longer binds its statements; empty while every anchor still matches.

    An anchor is ``[enclosing scope, expression text]``: the statement itself, never a line or a
    column, so an edit elsewhere in the file keeps the row valid, while a changed expression or one
    moved to another scope fails until a reviewer re-reads it.
    """

    anchors = [tuple(anchor) for anchor in row["anchors"]]
    if not anchors or not all(len(anchor) == 2 for anchor in anchors):
        return ["anchors must be [scope, expression] pairs"]
    name, separator, value = row["site"].partition("=")
    named = bool(separator and name.isidentifier() and scan.is_constant_name(name) and value)
    failures = []
    if row["count"] != (1 if named else len(anchors)):
        failures.append("count differs from the anchors")
    for anchor, wanted in Counter(anchors).items():
        nodes = expressions.get(anchor, [])
        if len(nodes) < wanted:
            failures.append(f"anchor {anchor} found {len(nodes)} time(s), reviewed {wanted}")
        elif named:
            if not any(_matches_named_operand(node, name) for node in nodes):
                failures.append(f"anchor {anchor} no longer mentions {name}")
        elif row["site"] != anchor[1]:
            failures.append(f"anchor {anchor} is not the reviewed site")
    return failures


LIMIT_SOURCE = "def f(n):\n    return n > 600\n"
LIMIT_FILE = "image_correction/m.py"


def _limit_row() -> dict[str, Any]:
    return {
        "file": LIMIT_FILE,
        "site": "n > 600",
        "class": "protocol-bound",
        "reason": "A synthetic limit that proves the row binding, over forty characters long.",
        "count": 1,
        "anchors": [["f", "n > 600"]],
    }


def _limit_state(text: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[str]]:
    """Unregistered sites, stale sites and anchor failures of the synthetic row against ``text``."""

    found = scan.scan_modules([(LIMIT_FILE, text)])
    row = _limit_row()
    sites = registered({"groups": []}, [row])
    return (
        sorted((found - sites).elements()),
        sorted((sites - found).elements()),
        anchor_failures(row, scan.scoped_expressions(text)),
    )


def test_a_reviewed_limit_survives_edits_that_move_its_lines() -> None:
    assert _limit_state(LIMIT_SOURCE) == ([], [], [])
    shifted = "# unrelated line\n" * 63 + LIMIT_SOURCE + "\nOTHER = 5\n"
    assert _limit_state(shifted) == ([], [], [])


def test_a_changed_or_moved_limit_statement_needs_a_new_review() -> None:
    changed = _limit_state(LIMIT_SOURCE.replace("600", "601"))
    assert changed[0] == [(LIMIT_FILE, "n > 601")]
    assert changed[1] == [(LIMIT_FILE, "n > 600")]
    assert changed[2]
    # The same text under another function is a moved statement: the counts agree, the anchor not.
    moved = _limit_state(LIMIT_SOURCE.replace("def f", "def g"))
    assert moved[:2] == ([], []) and moved[2]


def test_a_new_literal_limit_beside_a_reviewed_one_is_unregistered() -> None:
    added = _limit_state(LIMIT_SOURCE + "\n\ndef h(n):\n    return n < 77\n")
    assert added == ([(LIMIT_FILE, "n < 77")], [], [])


def test_the_defect_count_only_falls(
    document: dict[str, Any], review: list[dict[str, Any]]
) -> None:
    defects = sum(
        len(expressions)
        for group in document["groups"]
        if group["class"] == "defect"
        for expressions in group["sites"].values()
    )
    defects += sum(row["count"] for row in review if row["class"] == "defect")
    assert defects == DEFECT_CEILING, (
        "lower DEFECT_CEILING with the change that clears defects (a rise means a new limit on "
        "a chosen value: remove the literal instead)"
    )

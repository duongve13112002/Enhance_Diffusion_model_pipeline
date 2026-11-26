"""Ratchet on the other numeric bounds and defaults (decisions 315, 457; CLAUDE.md s.5).

Every ``lt=`` of the runtime source, every ``le=``/``lt=`` of ``scripts/`` and every numeric
``Field(default=N)`` must carry a reviewed row in ``tests/support/bound_scope_inventory.json``;
``tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md`` is the rendering of that original A4 inventory. The
supplementary review of later scanner forms binds each classification to the full call. A fixed
deployment choice remains a failure. A pass-through requires a declared profile value and a
witness for its validation and forwarding. The tie tests pin defaults that mirror a contract.
"""

from __future__ import annotations

import ast
import hashlib
from collections import defaultdict
from functools import cache
from typing import Any

import pytest

from tests.support import bound_scan as scan
from tests.support import bound_scope_inventory as inventory
from tests.support.le_cap_inventory import CLASSES

DEFECT_CEILING = 0
MIN_SCANNED = 50  # coverage guard: a wrong root must not pass with an empty scan

# (module, class) -> fields every src/scripts call must pass; the default is a test fixture value.
EXPLICIT_AT_EVERY_CALL = {
    "CorrectionStoreLimits": ("handoff_max_attempts", "handoff_retry_backoff_seconds"),
    "VisualVerifierSettings": ("max_response_bytes",),
}


@pytest.fixture(scope="module")
def found() -> list[scan.Bound]:
    return scan.scan(inventory.REPOSITORY)


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    return inventory.load()


@pytest.fixture(scope="module")
def review() -> list[dict[str, Any]]:
    document = inventory.load(inventory.REVIEW_PATH)
    assert document["schema"] == "bound-scope-review-v1"
    rows = document["rows"]
    assert isinstance(rows, list)
    return rows


def _rows(document: dict[str, Any]) -> list[dict[str, Any]]:
    rows = document["rows"]
    assert isinstance(rows, list)
    return rows


def test_scan_reads_the_runtime_source_and_scripts(found: list[scan.Bound]) -> None:
    assert len(found) >= MIN_SCANNED
    assert {bound.kind for bound in found} == set(scan.KINDS)


def test_every_bound_is_classified(
    found: list[scan.Bound], document: dict[str, Any], review: list[dict[str, Any]]
) -> None:
    classified = {row["key"] for row in [*_rows(document), *review]}
    missing = [bound.key for bound in found if bound.key not in classified]
    assert not missing, (
        f"{len(missing)} unclassified bound(s) or numeric default(s); a bound on a user or "
        f"deployment value is a defect (decision 457): make it a required profile value, or add "
        f"a row with its wire/artifact/safety reason to tests/support/bound_scope_inventory.json: "
        f"{missing[:5]}"
    )


def test_no_row_outlives_its_bound(
    found: list[scan.Bound], document: dict[str, Any], review: list[dict[str, Any]]
) -> None:
    present = {bound.key for bound in found}
    stale = [row["key"] for row in [*_rows(document), *review] if row["key"] not in present]
    assert not stale, f"{len(stale)} inventory row(s) without a bound in the source: {stale[:5]}"


def test_row_keys_are_unique(document: dict[str, Any], review: list[dict[str, Any]]) -> None:
    keys = [row["key"] for row in [*_rows(document), *review]]
    assert len(keys) == len(set(keys))


def test_classes_and_reasons_are_valid(document: dict[str, Any]) -> None:
    reasons: dict[str, str] = document["reasons"]
    assert document["schema"] == inventory.SCHEMA
    reason_class: dict[str, set[str]] = defaultdict(set)
    used: set[str] = set()
    for row in _rows(document):
        assert set(row) == set(inventory.ROW_FIELDS), row["key"]
        assert row["class"] in CLASSES, row["key"]
        assert row["reason"] in reasons, row["key"]
        used.add(row["reason"])
        reason_class[row["reason"]].add(row["class"])
    for name, text in reasons.items():
        assert len(text) >= inventory.MIN_REASON_LENGTH, name
    unused = set(reasons) - used
    assert not unused, f"reasons without a row: {sorted(unused)}"
    inconsistent = {name for name, classes in reason_class.items() if len(classes) > 1}
    assert not inconsistent, f"one reason under two classes: {sorted(inconsistent)}"


def test_no_configurable_or_defect_row(
    document: dict[str, Any], review: list[dict[str, Any]]
) -> None:
    by_class = inventory.counts_by_class(_rows(document))
    assert "configurable" not in by_class, "a configurable bound is dropped, not inventoried"
    defects = by_class.get("defect", 0) + sum(row["class"] == "defect" for row in review)
    assert defects == DEFECT_CEILING, "lower DEFECT_CEILING with the fix"


def test_reviewed_bounds_match_their_call_and_have_a_reason(
    found: list[scan.Bound], review: list[dict[str, Any]]
) -> None:
    by_key = {bound.key: bound for bound in found}
    for row in review:
        expected_fields = {"key", "class", "reason", "call_sha256"}
        if row["class"] == "configurable":
            expected_fields.add("profile_value")
        assert set(row) == expected_fields, row["key"]
        assert row["class"] in CLASSES, row["key"]
        assert len(row["reason"]) >= inventory.MIN_REASON_LENGTH, row["key"]
        bound = by_key.get(row["key"])
        assert bound is not None, row["key"]
        digest = hashlib.sha256(bound.call.encode("utf-8")).hexdigest()
        assert digest == row["call_sha256"], row["key"]


@cache
def _producer_tree(file: str) -> ast.Module:
    parent = inventory.REPOSITORY
    path = (parent / file).resolve()
    # The agent-workflow tools are scanned like scripts, so their argparse declarations may produce.
    assert any(
        path.is_relative_to(parent / root) for root in ("src", "scripts", "tools/agent-workflow")
    )
    return ast.parse(path.read_text(encoding="utf-8"), filename=file)


def test_configurable_review_rows_forward_required_values(
    found: list[scan.Bound], review: list[dict[str, Any]]
) -> None:
    by_key = {bound.key: bound for bound in found}
    for row in review:
        if row["class"] != "configurable":
            continue
        producer = row["profile_value"]
        assert set(producer) == {"name", "producer", "anchors"}, row["key"]
        owner, separator, field = producer["name"].partition(".")
        tree = _producer_tree(producer["producer"])
        if separator:
            scope = next(
                node
                for node in tree.body
                if isinstance(node, ast.ClassDef | ast.FunctionDef) and node.name == owner
            )
        else:
            scope = tree
            field = owner.removeprefix("--").replace("-", "_")
        nodes = (ast.Call, ast.AnnAssign, ast.arg)
        declarations = {ast.unparse(node) for node in ast.walk(scope) if isinstance(node, nodes)}
        assert producer["anchors"] and set(producer["anchors"]) <= declarations, row["key"]
        operand = ast.parse(by_key[row["key"]].value, mode="eval").body
        match operand:
            case ast.BinOp(left=left, op=ast.Mult(), right=ast.Constant(value=4)):
                # UTF-8 transport sizing of the same configured character budget.
                operand = left
        assert (isinstance(operand, ast.Attribute) and operand.attr == field) or (
            isinstance(operand, ast.Name) and operand.id == field
        ), row["key"]


def test_markdown_table_is_the_rendered_inventory(document: dict[str, Any]) -> None:
    rendered = inventory.render_markdown(document)
    assert inventory.MARKDOWN_PATH.read_text(encoding="utf-8") == rendered, (
        "tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md is stale: regenerate it from the JSON with "
        "tests.support.bound_scope_inventory.render_markdown"
    )


def _calls(class_name: str) -> list[tuple[str, ast.Call]]:
    repository = inventory.REPOSITORY
    found: list[tuple[str, ast.Call]] = []
    for base in (repository / "src" / "image_correction", repository / "scripts"):
        for path in sorted(base.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if ast.unparse(node.func).rsplit(".", 1)[-1] == class_name:
                    found.append((f"{path.relative_to(repository).as_posix()}:{node.lineno}", node))
    return found


@pytest.mark.parametrize("class_name", sorted(EXPLICIT_AT_EVERY_CALL))
def test_test_only_defaults_are_never_used_by_runtime_calls(class_name: str) -> None:
    """The ``test-only`` default rows: no runtime constructor may rely on the default."""

    calls = _calls(class_name)
    assert calls, f"{class_name} is constructed nowhere in the runtime source"
    for where, call in calls:
        passed = {kw.arg for kw in call.keywords}
        assert None not in passed, f"{where}: ** expansion hides whether the fields are passed"
        missing = [name for name in EXPLICIT_AT_EVERY_CALL[class_name] if name not in passed]
        assert not missing, f"{where}: {class_name} relies on the default of {missing}"

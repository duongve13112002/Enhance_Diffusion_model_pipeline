"""Ratchet on the numeric ``le=`` caps of the runtime source (decisions 315, 457; CLAUDE.md s.5).

Every ``le=``, ``maximum=`` or positional ``Le(x)`` in ``src/image_correction`` must carry a
reviewed row in ``tests/support/le_cap_inventory.json`` (class, action, reason), the committed
table in ``tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md`` must be its rendering, and the count of
``configurable`` and ``defect`` rows may only fall. Dropping a cap therefore means: remove the
``le=``, remove its row, regenerate the table and lower the ceiling below in the same change.
A new cap on a user value cannot be added by adding a row, because it raises the count.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from typing import Any

import pytest

from tests.support import le_cap_inventory as inventory
from tests.support import le_cap_scan as scan
from tests.support.ratchet_witnesses import (
    assert_source_witnesses,
    cap_witnesses,
    load_manifest,
    manifest_witnesses,
)
from tests.support.source_root import source_root

# Lower these in the change that drops caps (A3/A4); the tests below fail when a ceiling is stale.
CONFIGURABLE_CEILING = 0
DEFECT_CEILING = 0
MIN_MODULES = 300  # coverage guard: a wrong source root must not pass with zero caps


@pytest.fixture(scope="module")
def found() -> list[scan.Cap]:
    return scan.scan(source_root())


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    return inventory.load()


def _rows(document: dict[str, Any]) -> list[dict[str, Any]]:
    rows = document["rows"]
    assert isinstance(rows, list)
    return rows


@pytest.fixture(scope="module")
def forwarded() -> list[dict[str, Any]]:
    document = inventory.load(inventory.FORWARDING_PATH)
    assert document["schema"] == "le-cap-forwarding-v1"
    return _rows(document)


def test_scan_reads_the_runtime_source() -> None:
    assert len(scan.source_files(source_root())) >= MIN_MODULES


def test_every_cap_is_classified(
    found: list[scan.Cap], document: dict[str, Any], forwarded: list[dict[str, Any]]
) -> None:
    classified = {row["key"] for row in [*_rows(document), *forwarded]}
    missing = [cap.key for cap in found if cap.key not in classified]
    assert not missing, (
        f"{len(missing)} unclassified le= cap(s); a cap on a user or deployment value is a "
        f"defect (decision 457), a wire/storage/safety limit needs a row with its reason in "
        f"tests/support/le_cap_inventory.json: {missing[:5]}"
    )


def test_no_row_outlives_its_cap(found: list[scan.Cap], document: dict[str, Any]) -> None:
    present = {cap.key for cap in found}
    stale = [row["key"] for row in _rows(document) if row["key"] not in present]
    assert not stale, f"{len(stale)} inventory row(s) without a cap in the source: {stale[:5]}"


def test_every_cap_has_a_matching_full_call_witness(found: list[scan.Cap]) -> None:
    assert_source_witnesses(cap_witnesses(found), manifest_witnesses(load_manifest(), "C13"))


def test_row_keys_are_unique(document: dict[str, Any]) -> None:
    keys = [row["key"] for row in _rows(document)]
    assert len(keys) == len(set(keys))


def test_counts_match(
    found: list[scan.Cap], document: dict[str, Any], forwarded: list[dict[str, Any]]
) -> None:
    rows = _rows(document)
    assert document["schema"] == inventory.SCHEMA
    assert document["total"] == len(rows)
    assert len(rows) + len(forwarded) == len(found)
    assert document["by_class"] == inventory.counts_by_class(rows)


def test_rows_describe_the_scanned_caps(found: list[scan.Cap], document: dict[str, Any]) -> None:
    by_key = {cap.key: cap for cap in found}
    for row in _rows(document):
        cap = by_key.get(row["key"])
        if cap is None:
            continue  # reported by test_no_row_outlives_its_cap
        described = (row["file"], row["scope"], row["field"], row["value"], row["bounds"])
        assert described == (cap.file, cap.scope, cap.field, cap.value, cap.bounds), row["key"]


def test_classes_actions_and_reasons_are_valid(document: dict[str, Any]) -> None:
    reason_class: dict[str, set[str]] = defaultdict(set)
    for row in _rows(document):
        assert set(row) == set(inventory.ROW_FIELDS), row["key"]
        assert row["class"] in inventory.CLASSES, row["key"]
        assert row["action"] in inventory.ACTIONS[row["class"]], row["key"]
        assert len(row["reason"]) >= inventory.MIN_REASON_LENGTH, row["key"]
        reason_class[row["reason"]].add(row["class"])
    inconsistent = {reason for reason, classes in reason_class.items() if len(classes) > 1}
    assert not inconsistent, f"one reason under two classes: {sorted(inconsistent)}"


def test_ratchet_ceilings_match_the_inventory(document: dict[str, Any]) -> None:
    by_class = document["by_class"]
    assert by_class.get("configurable", 0) == CONFIGURABLE_CEILING, (
        "configurable caps may only fall; lower CONFIGURABLE_CEILING with the change that drops "
        "them (a rise means a new cap on a user value: remove it instead)"
    )
    assert by_class.get("defect", 0) == DEFECT_CEILING, "lower DEFECT_CEILING with the fix"


def test_markdown_table_is_the_rendered_inventory(document: dict[str, Any]) -> None:
    rendered = inventory.render_markdown(document)
    assert inventory.MARKDOWN_PATH.read_text(encoding="utf-8") == rendered, (
        "tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md is stale: regenerate it from the JSON with "
        "tests.support.le_cap_inventory.render_markdown"
    )


def _declaration(file: str, scope: str, field: str) -> ast.AnnAssign:
    tree = ast.parse((source_root() / file).read_text(encoding="utf-8"), filename=file)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == scope:
            for statement in node.body:
                if (
                    isinstance(statement, ast.AnnAssign)
                    and isinstance(statement.target, ast.Name)
                    and statement.target.id == field
                ):
                    return statement
    raise AssertionError(f"{file}: {scope}.{field} is not declared")


def _assert_required_argument(cap: scan.Cap, name: str) -> None:
    source = source_root() / cap.file
    scope: ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef = ast.parse(
        source.read_text(encoding="utf-8")
    )
    for part in cap.scope.split("."):
        [scope] = [
            node
            for node in scope.body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            and node.name == part
        ]
    assert isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef)
    positional = [*scope.args.posonlyargs, *scope.args.args]
    required = positional[: len(positional) - len(scope.args.defaults)]
    required.extend(
        arg
        for arg, default in zip(scope.args.kwonlyargs, scope.args.kw_defaults, strict=True)
        if default is None
    )
    [argument] = [arg for arg in required if arg.arg == name]
    assert isinstance(argument.annotation, ast.Name)
    assert argument.annotation.id == "int"
    assert not any(
        isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load)
        for node in ast.walk(scope)
    )


def test_forwarding_calls_use_a_required_profile_value_and_have_full_witnesses(
    found: list[scan.Cap], document: dict[str, Any], forwarded: list[dict[str, Any]]
) -> None:
    """Verify the explicit forwarding sites separately from source clamp counts."""
    keys = {row["key"] for row in forwarded}
    assert len(keys) == len(forwarded)
    classified = {row["key"]: row for row in _rows(document)}
    assert keys.isdisjoint(classified)
    actual = {cap.key: cap for cap in found if cap.key in keys}
    assert set(actual) == keys
    for row in forwarded:
        cap = actual[row["key"]]
        keyword = row.get("keyword", "max_bytes")
        operand = row["operand"]
        if keyword == "le":
            assert cap.callee == "Query" and cap.value == operand
        else:
            assert keyword in {"max_bytes", "max_length"} and cap.value == f"{keyword}={operand}"
        assert isinstance(ast.parse(operand, mode="eval").body, ast.Name | ast.Attribute)
        assert len(row["reason"]) >= inventory.MIN_REASON_LENGTH
        if "required_argument" in row:
            assert "profile_value" not in row and row["required_argument"] == operand
            _assert_required_argument(cap, operand)
            continue
        producer = row["profile_value"]
        owner, field = producer["name"].split(".")
        declaration = _declaration(producer["file"], owner, field)
        assert ast.unparse(declaration) == producer["declaration"]
        assert isinstance(declaration.value, ast.Call)
        assert ast.unparse(declaration.value.func) == "Field"
        assert not declaration.value.args
        bounds = {bound.arg: ast.unparse(bound.value) for bound in declaration.value.keywords}
        if keyword == "le":
            storage_bound = bounds.pop("le")
            owner_key = f"{producer['file']}::{owner}::{field}::{storage_bound}"
            assert classified[owner_key]["class"] == "artifact-bound"
        assert set(bounds) == {"ge"} or (
            bounds == {"gt": "0"} and ast.unparse(declaration.annotation) == "StrictInt"
        ), row["key"]
    assert_source_witnesses(
        cap_witnesses(actual.values()),
        (row for row in manifest_witnesses(load_manifest(), "C13") if row.key in keys),
    )


def test_ceiling_free_fields_have_no_cap_and_no_hidden_default(
    found: list[scan.Cap], document: dict[str, Any]
) -> None:
    """PM rulings on the merge: the configured value is the guard, the field is required."""

    sites = document["ceiling_free"]
    assert sites, "the ruling table must not be empty"
    capped = {(cap.file, cap.scope, cap.field) for cap in found}
    for site in sites:
        where = (site["file"], site["scope"], site["field"])
        assert where not in capped, f"{where} gained an le= cap"
        assert site["class"] in inventory.CLASSES
        assert len(site["reason"]) >= inventory.MIN_REASON_LENGTH
        declaration = _declaration(*where)
        calls = [node for node in ast.walk(declaration) if isinstance(node, ast.Call)]
        keywords = {kw.arg for call in calls for kw in call.keywords}
        assert not keywords & {"le", "lt"}, f"{where} gained an upper bound"
        has_default = declaration.value is not None and (
            not calls or "default" in keywords or "default_factory" in keywords
        )
        if site["required"]:
            assert not has_default, f"{where} gained a source default"

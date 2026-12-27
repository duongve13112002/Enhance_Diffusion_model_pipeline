"""Offline limits of the final OpenAI planner schema family."""

from __future__ import annotations

from itertools import product
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.contracts import PlannerWireRevision
from image_correction.openai_planner_schema import (
    planner_payload_from_wire,
    project_openai_planner_schema,
    schema_measurements,
)
from image_correction.openai_vlm_settings import PLANNER_STAGE, strict_format
from image_correction.planner_wire_schema import (
    EXCERPT_CHARACTER_PATTERN,
    project_requirement_planner_wire_schema,
    require_generation_count_scopes,
    require_negation_inventories,
)
from image_correction.reader_judges import _validate_reader_payload
from image_correction.requirement_ledger import MAX_LEDGER_REQUIREMENTS


def _objects_are_closed(node: dict[str, Any]) -> None:
    if node.get("type") == "object":
        assert node["additionalProperties"] is False
        assert set(node["required"]) == set(node["properties"])
        for property_schema in node["properties"].values():
            _objects_are_closed(property_schema)
    if "anyOf" in node:
        for alternative in node["anyOf"]:
            _objects_are_closed(alternative)
    if "items" in node:
        _objects_are_closed(node["items"])


def test_maximum_planner_schema_matrix() -> None:
    # Normal, repair and fresh use the renderer's same schema for a given mode and feature set.
    # Both SDK wires carry the same strict_format result.
    maxima = {
        "properties": 0,
        "depth": 0,
        "enum_values": 0,
        "string_characters": 0,
        "large_enum_characters": 0,
    }
    inventory_maxima = dict.fromkeys(maxima, 0)
    inventory_shapes = 0
    shapes = 0
    revisions: tuple[PlannerWireRevision, ...] = ("v15", "v16")
    for revision, edit, fields, scoped, inventories, anchors, size in product(
        revisions,
        (False, True),
        (False, True),
        (False, True),
        (False, True),
        (False, True),
        (1, MAX_LEDGER_REQUIREMENTS),
    ):
        if (scoped or inventories) and (edit or not fields):
            continue
        if anchors and (not edit or not fields):
            continue
        original = project_requirement_planner_wire_schema(
            range(size),
            EXCERPT_CHARACTER_PATTERN,
            wire_revision=revision,
            language_fields=fields,
            count_noun=fields,
            relation=fields,
            edit_instruction=edit,
            anchor_roles=anchors,
        )
        if scoped:
            require_generation_count_scopes(original)
        if inventories:
            require_negation_inventories(original)
        projection = strict_format(project_openai_planner_schema(original), PLANNER_STAGE)
        measured = schema_measurements(projection["schema"])
        assert projection["strict"] is True
        assert projection["name"] == PLANNER_STAGE
        assert projection["schema"]["type"] == "object"
        assert measured["properties"] <= 5_000
        assert measured["depth"] <= 10
        assert measured["enum_values"] <= 1_000
        assert measured["string_characters"] <= 120_000
        assert measured["large_enum_characters"] <= 15_000
        _objects_are_closed(projection["schema"])
        for name, value in measured.items():
            maxima[name] = max(maxima[name], value)
        branches = projection["schema"]["properties"]["requirements"]["items"]["anyOf"]
        if inventories:
            for row in branches:
                assert {"negation_complete", "negation_count", "negation_quotes"} <= set(
                    row["required"]
                )
                assert row["properties"]["negation_complete"] == {"type": "boolean"}
                assert row["properties"]["negation_count"] == {"type": "integer"}
                assert row["properties"]["negation_quotes"] == {
                    "type": "array",
                    "items": {"type": "string"},
                }
                assert "negation_evidence" not in row["properties"]
            inventory_shapes += 1
            for name, value in measured.items():
                inventory_maxima[name] = max(inventory_maxima[name], value)
        if anchors:
            assert any("relation_anchor_role" in row["properties"] for row in branches)
        shapes += 1
    print(f"{shapes} final planner schemas, five maxima {maxima}")
    print(f"{inventory_shapes} flat inventory schemas, five maxima {inventory_maxima}")


@pytest.mark.parametrize("revision", ["v15", "v16"])
def test_real_planner_wire_distinguishes_required_and_optional_nulls(
    revision: PlannerWireRevision,
) -> None:
    original = project_requirement_planner_wire_schema(
        range(1),
        EXCERPT_CHARACTER_PATTERN,
        wire_revision=revision,
        language_fields=True,
        count_noun=True,
        relation=True,
        edit_instruction=True,
    )
    fields = original["properties"]
    branches = fields["requirements"]["items"]["anyOf"]
    count = next(row for row in branches if "count" in row["properties"]["kind"]["enum"])
    row = {
        "segment": 0,
        "atomic": True,
        "kind": "count",
        "excerpt": "three",
        "change_kind": "count",
        "requested_edit": False,
        "depends_on": [],
        "polarity": "affirmative",
        "negative_target": "none",
    }
    selector = {
        "segment": 0,
        "excerpt": "red vase",
        "edit_carrier": 0,
        "source_target": 0,
        "retained_anchors": [],
    }
    if revision == "v16":
        contexts = {"left_context": "", "right_context": ""}
        selector.update(contexts)
        row.update(contexts, role=count["properties"]["role"]["enum"][0])
    selector_schema = fields["source_selectors"]["items"]
    wire_row = dict.fromkeys(count["properties"]) | row
    wire = project_openai_planner_schema(count)
    _validate_reader_payload(row, count)
    _validate_reader_payload(wire_row, wire)
    _validate_reader_payload(selector, selector_schema)
    assert planner_payload_from_wire(wire_row, count) == row
    for name in ("count_basis", "count_noun_quote", "count_value"):
        assert wire_row[name] is None and name not in row
    assert planner_payload_from_wire(wire_row | {"count_value": 3}, count) == row | {
        "count_value": 3
    }
    with pytest.raises(ValueError):
        _validate_reader_payload(wire_row | {"negative_target": None}, wire)
    with pytest.raises(ValueError):
        _validate_reader_payload(
            selector | {"source_target": None}, project_openai_planner_schema(selector_schema)
        )
    require_generation_count_scopes(original)
    scoped = dict(wire_row, count_scope="main_subject")
    scoped_wire = project_openai_planner_schema(count)
    _validate_reader_payload(scoped, scoped_wire)
    with pytest.raises(ValueError):
        _validate_reader_payload(scoped | {"count_scope": None}, scoped_wire)


@given(
    quote=st.text(min_size=1).filter(lambda value: value.strip() != ""),
    optional=st.one_of(st.none(), st.sampled_from(["seen", "unknown"])),
)
def test_only_projected_optional_keys_can_be_null(quote: str, optional: str | None) -> None:
    original = {
        "type": "object",
        "properties": {
            "quote": {"type": "string", "pattern": EXCERPT_CHARACTER_PATTERN},
            "status": {"type": "string", "enum": ["seen", "unknown"]},
        },
        "required": ["quote"],
        "additionalProperties": False,
    }
    wire = strict_format(project_openai_planner_schema(original), PLANNER_STAGE)["schema"]
    valid = {"quote": quote, "status": optional}
    _validate_reader_payload(valid, wire)
    normalized = planner_payload_from_wire(valid, original)
    assert normalized == (valid if optional is not None else {"quote": quote})
    _validate_reader_payload(normalized, original)
    for invalid in ({"quote": quote}, {"quote": None, "status": optional}, valid | {"extra": None}):
        with pytest.raises(ValueError):
            _validate_reader_payload(invalid, wire)


def test_projection_preserves_local_sparse_index_and_refuses_unreviewed_keywords() -> None:
    original: dict[str, Any] = {
        "type": "object",
        "properties": {"segment": {"type": "integer", "enum": [2, 5]}},
        "required": ["segment"],
        "additionalProperties": False,
    }
    wire = strict_format(project_openai_planner_schema(original), PLANNER_STAGE)["schema"]
    _validate_reader_payload({"segment": 3}, wire)
    with pytest.raises(ValueError, match="enum"):
        _validate_reader_payload({"segment": 3}, original)
    for wrong in (True, 2.0, "2"):
        with pytest.raises(ValueError):
            _validate_reader_payload({"segment": wrong}, wire)
    original["properties"]["segment"] = {"type": "string", "pattern": "unreviewed"}
    with pytest.raises(ValueError, match="pattern"):
        strict_format(project_openai_planner_schema(original), PLANNER_STAGE)

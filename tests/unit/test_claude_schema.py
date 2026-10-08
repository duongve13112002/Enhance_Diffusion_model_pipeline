"""Projection invariants: semantic constants/enums survive; strict local bounds remain."""

from __future__ import annotations

from copy import deepcopy

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.claude_schema import project_claude_response_schema
from image_correction.planner_wire_schema import (
    excerpt_character_pattern,
    project_requirement_planner_wire_schema,
)
from image_correction.requirement_ledger import RequirementPlannerPayload


@given(
    st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=64),
    st.integers(min_value=0, max_value=100),
)
@settings(max_examples=50, derandomize=True)
def test_projection_preserves_negative_quantity_constants_and_field_names(
    text: str, quantity: int
) -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["minimum", "negative", "count"],
        "properties": {
            "minimum": {"type": "string", "const": text, "maxLength": 8},
            "negative": {"type": "string", "enum": ["negative", "count"]},
            "count": {"type": "integer", "const": quantity, "maximum": 2, "minimum": 0},
        },
    }
    original = deepcopy(schema)
    projected = project_claude_response_schema(schema)
    assert schema == original
    assert projected["required"] == original["required"]
    assert projected["properties"]["minimum"]["const"] == text
    assert projected["properties"]["negative"]["enum"] == ["negative", "count"]
    assert projected["properties"]["count"]["const"] == quantity
    assert "maximum" not in projected["properties"]["count"]


def test_planner_kind_binding_and_indices_survive_projection() -> None:
    schema = project_requirement_planner_wire_schema(
        [2, 4], excerpt_character_pattern(["No hats and exactly two cats"])
    )
    projected = project_claude_response_schema(schema)
    branches = projected["properties"]["requirements"]["items"]["anyOf"]
    kinds = {kind for branch in branches for kind in branch["properties"]["kind"]["enum"]}
    assert kinds == {kind.value for kind in RequirementKind}
    assert {"negative", "count"}.issubset(kinds)
    assert all(branch["properties"]["segment"]["enum"] == [2, 4] for branch in branches)
    dependent = next(branch for branch in branches if "depends_on" in branch["properties"])
    assert "negative" in dependent["properties"]["kind"]["enum"]
    assert dependent["properties"]["depends_on"]["items"] == {"type": "integer"}
    for dependency in (-1, 99):
        with pytest.raises(ValidationError):
            RequirementPlannerPayload.model_validate(
                {
                    "contract_version": "3",
                    "requirements": [
                        {"segment": 2, "excerpt": "hats", "kind": "entity"},
                        {
                            "segment": 2,
                            "excerpt": "No hats",
                            "kind": "negative",
                            "depends_on": [dependency],
                        },
                    ],
                    "non_visual": [],
                }
            )


@pytest.mark.parametrize(
    "keyword,value",
    [
        ("minimum", 2),
        ("maximum", 4),
        ("minLength", 3),
        ("maxLength", 8),
        ("maxItems", 4),
        ("minItems", 2),
        ("pattern", r"\bword\b"),
        ("default", "default"),
    ],
)
def test_rejected_or_unconfirmed_keywords_omitted(keyword: str, value: object) -> None:
    assert keyword not in project_claude_response_schema({"type": "string", keyword: value})


@pytest.mark.parametrize(
    "schema",
    [
        {"unknown": True},
        {"type": "object", "additionalProperties": True},
        {"oneOf": [{"type": "string"}]},
    ],
)
def test_unknown_schema_constructs_fail_closed(schema: dict) -> None:
    with pytest.raises(ValueError):
        project_claude_response_schema(schema)

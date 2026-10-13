"""R3-COUNT-REMOVE: the schema 0.7 ``count`` selection is a fail-closed allowlist.

Requirements: R-050, R-195, R-246; decision 295 (F2). Every rule of
``_validate_count_regions`` and ``RegionProposal.validate_kind_shape`` is exercised on a
valid application-assembled plan with exactly one field changed; pre-0.7 plans keep
their canonical bytes and the model-facing schema never offers the selection.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    PlacementPlanData,
    RegionSelection,
)
from image_correction.observation_audit import EditProposal, assemble_audit_plan
from tests.unit.test_count_removal import COUNT_REGION, T1_PROMPT, count_plan, t1_ledger
from tests.unit.test_missing_object_placement import SAT, WRONG, approved, validate_plan, verdicts


def payload() -> dict[str, Any]:
    return count_plan(t1_ledger(), T1_PROMPT).model_dump(mode="json")


def region(data: dict[str, Any]) -> dict[str, Any]:
    return next(item for item in data["regions"] if item["id"] == COUNT_REGION)


def edit(data: dict[str, Any]) -> dict[str, Any]:
    return next(item for item in data["edits"] if COUNT_REGION in item["region_ids"])


def refuse(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        validate_plan(data, T1_PROMPT)


def test_the_assembled_plan_is_schema_07_with_one_count_region() -> None:
    plan = count_plan(t1_ledger(), T1_PROMPT)
    assert plan.schema_version == "0.7"
    counted = [item for item in plan.regions if item.selection is RegionSelection.COUNT]
    assert [(item.id, item.selection_count) for item in counted] == [(COUNT_REGION, 1)]


@pytest.mark.parametrize("version", ["0.5", "0.6"])
def test_a_count_selection_requires_schema_07(version: str) -> None:
    data = payload()
    data["schema_version"] = version
    # 0.6 is refused first by its own editor_placed rule; either way no count plan validates.
    refuse(data, "a count selection requires schema 0.7|schema 0.6 requires editor_placed")


def test_schema_07_requires_a_count_selection() -> None:
    data = payload()
    target = region(data)
    target["selection"] = "all"
    del target["selection_count"]
    refuse(data, "schema 0.7 requires a count selection")


def test_the_count_field_is_required_exactly_for_a_count_selection() -> None:
    missing = payload()
    del region(missing)["selection_count"]
    refuse(missing, "selection_count is required exactly for a count selection")
    stray = payload()
    region(stray)["selection"] = "all"
    refuse(stray, "selection_count is required exactly for a count selection")


@pytest.mark.parametrize("value", [0, -1, COUNT_VALUE_MAX + 1, True, 1.0, "1"])
def test_the_count_value_is_a_strict_bounded_integer(value: object) -> None:
    data = payload()
    region(data)["selection_count"] = value
    with pytest.raises(ValidationError):
        validate_plan(data, T1_PROMPT)


def test_a_count_selection_carries_no_selector_box() -> None:
    data = payload()
    region(data)["selector_box_xyxy_norm"] = [0.1, 0.1, 0.5, 0.5]
    refuse(data, "a count selection targets one entity without a selector box")


def test_a_count_selection_is_the_only_region_of_its_own_remove_edit() -> None:
    other = payload()
    edit(other)["operation"] = "attribute"
    refuse(other, "a count selection is the only region of its own REMOVE edit")
    twice = payload()
    second = copy.deepcopy(region(twice)) | {"id": "region_count_1"}
    twice["regions"].append(second)
    edit(twice)["region_ids"].append("region_count_1")
    with pytest.raises(ValidationError, match="at most one count selection"):
        validate_plan(twice, T1_PROMPT)


def test_a_count_removal_addresses_one_non_negative_requirement() -> None:
    # Review F-03: the negative-requirement refusal is tracked.
    negative = payload()
    negative["requirements"][0]["kind"] = "negative"
    refuse(negative, "a count removal addresses exactly one non-negative requirement")
    two = payload()
    two["requirements"][2]["status"] = "violated"
    edit(two)["requirement_ids"].append(two["requirements"][2]["id"])
    refuse(two, "a count removal addresses exactly one non-negative requirement")


def mixed_payload() -> dict[str, Any]:
    """The count plan plus a local edit of another violated requirement on the same kind."""

    data = payload()
    other = data["requirements"][2]
    other["status"] = "violated"
    data["entities"].append(
        {
            "id": "entity_target_0",
            "description": "red cup",
            "visibility": "visible",
            "box_xyxy_norm": None,
        }
    )
    data["regions"].append(
        {
            "id": "region_target_0",
            "kind": "existing",
            "target_entity_ids": ["entity_target_0"],
            "sam_text": "red cup",
            "selection": "all",
            "selector_box_xyxy_norm": None,
            "parent_region_id": None,
            "box_xyxy_norm": None,
            "purpose": "Visible red cup selected for the edit.",
        }
    )
    data["edits"].append(
        {
            "id": "edit_other",
            "requirement_ids": [other["id"]],
            "operation": "attribute",
            "target_entity_ids": ["entity_target_0"],
            "region_ids": ["region_target_0"],
            "reference_ids": [],
            "change_instruction": "Make the red cup blue.",
            "preserve_content": list(edit(data)["preserve_content"]),
        }
    )
    return data


def test_a_count_removal_shares_the_plan_with_other_edits() -> None:
    # Decision 302b (replaces review F-01): the counted removal is one plan edit; the
    # plan may carry other edits and regions, while the count rules above still hold.
    plan = validate_plan(mixed_payload(), T1_PROMPT)
    assert [item.id for item in plan.edits] == [edit(payload())["id"], "edit_other"]
    assert [item.selection for item in plan.regions].count(RegionSelection.COUNT) == 1


def test_a_count_selection_belongs_only_to_an_executable_plan() -> None:
    with pytest.raises(ValidationError, match="belongs only to an executable AuditPlan"):
        PlacementPlanData.validate_payload(
            payload(),
            context=AuditPlanValidationContext(original_prompt=T1_PROMPT, policy=approved()),
        )


def test_the_model_facing_schema_never_offers_a_count_selection() -> None:
    schema = AuditPlan.model_json_schema()
    assert "count" not in schema["$defs"]["RegionSelection"]["enum"]
    assert "selection_count" not in schema["$defs"]["RegionProposal"]["properties"]
    assert "0.7" not in json.dumps(schema["properties"]["schema_version"])


def test_a_pre_07_plan_keeps_its_canonical_bytes() -> None:
    # The same removal without ``remove_count`` is a plain 0.5 plan.
    ledger = t1_ledger()
    states = (WRONG, *([SAT] * (len(ledger.requirements) - 1)))
    proposal = EditProposal(
        "existing_object", "cups", EditOperationKind.REMOVE, "Remove the extra cup."
    )
    plan = validate_plan(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts(*states), proposals={0: proposal}),
        T1_PROMPT,
    )
    assert plan.schema_version == "0.5"
    dumped = plan.model_dump(mode="json")
    assert all("selection_count" not in item for item in dumped["regions"])
    assert "selection_count" not in plan.model_dump_json()

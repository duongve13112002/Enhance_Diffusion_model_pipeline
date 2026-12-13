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
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import (
    COUNT_REMOVAL_SAME_ENTITY,
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    PlacementPlanData,
    RegionSelection,
    count_removal_names,
)
from image_correction.observation_audit import EditProposal, assemble_audit_plan
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.unit.test_count_removal import (
    COUNT_REGION,
    PAIR_PROMPT,
    T1_PROMPT,
    count_plan,
    pair_plan,
    t1_ledger,
)
from tests.unit.test_edit_batching import examples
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
    # Decision 303b: a second count region is its own edit, never a second region of one.
    twice = payload()
    second = copy.deepcopy(region(twice)) | {"id": "region_count_1", "sam_text": "plates"}
    twice["regions"].append(second)
    edit(twice)["region_ids"].append("region_count_1")
    refuse(twice, "a count selection is the only region of its own REMOVE edit")


def pair_payload() -> dict[str, Any]:
    return pair_plan().model_dump(mode="json")


def second_count(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The second counted removal's region and edit."""

    found = next(item for item in data["regions"] if item["id"] == "region_count_2")
    owner = next(item for item in data["edits"] if "region_count_2" in item["region_ids"])
    return found, owner


def test_two_counted_removals_of_different_targets_validate() -> None:
    plan = validate_plan(pair_payload(), PAIR_PROMPT)
    assert [item.id for item in plan.regions if item.selection is RegionSelection.COUNT] == [
        COUNT_REGION,
        "region_count_2",
    ]


def _same_text(data: dict[str, Any]) -> None:
    second_count(data)[0]["sam_text"] = " \uff23\uff35\uff30\uff33 "


def _same_dependency(data: dict[str, Any]) -> None:
    # The plates count now depends on the cups ENTITY item, as the cups count does.
    data["requirements"][2]["depends_on"] = [data["requirements"][1]["id"]]


def _same_requirement(data: dict[str, Any]) -> None:
    second_count(data)[1]["requirement_ids"] = [data["requirements"][0]["id"]]


def _same_entity(data: dict[str, Any]) -> None:
    found, owner = second_count(data)
    found["target_entity_ids"] = owner["target_entity_ids"] = ["entity_count_0"]


@pytest.mark.parametrize("change", [_same_text, _same_dependency, _same_requirement, _same_entity])
def test_two_counted_removals_of_one_target_refuse_by_name(change: Any) -> None:
    # Decision 303b (PM choice pending user review): refused by name, never coupled.
    data = pair_payload()
    change(data)
    with pytest.raises(ValidationError, match=COUNT_REMOVAL_SAME_ENTITY):
        validate_plan(data, PAIR_PROMPT)


_LOWER = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=10)


@settings(max_examples=examples(100), deadline=None)
@given(words=st.lists(_LOWER, min_size=1, max_size=3), suffix=_LOWER, variant=st.integers(0, 2))
def test_count_removal_names_fold_spelling_but_not_targets_property(
    words: list[str], suffix: str, variant: int
) -> None:
    # Decision 130 invariant: one target under case, width or spacing variants always
    # shares a name; distinct items with distinct folded texts never do.
    text = " ".join(words)
    spelled = (
        text.upper(),
        "".join(chr(ord(char) + 0xFEE0) if char != " " else char for char in text),
        f"  {'   '.join(words)} ",
    )[variant]
    assert count_removal_names("q-1", ("q-3",), text) & count_removal_names(
        "q-2", ("q-4",), spelled
    )
    other = f"{text} {suffix}"
    first = count_removal_names("q-1", ("q-3",), text, ("entity-1",))
    assert not first & count_removal_names("q-2", ("q-4",), other, ("entity-2",))
    assert first & count_removal_names("q-2", ("q-3",), other, ("entity-2",))
    assert first & count_removal_names("q-2", ("q-4",), other, ("entity-1",))
    assert first & count_removal_names("q-3", (), other)


def test_a_count_removal_addresses_one_non_negative_requirement() -> None:
    # Review F-03: the negative-requirement refusal is tracked.
    negative = payload()
    negative["requirements"][0]["kind"] = "negative"
    refuse(negative, "a count removal addresses one non-negative requirement or merges removals")
    two = payload()
    two["requirements"][2]["status"] = "violated"
    edit(two)["requirement_ids"].append(two["requirements"][2]["id"])
    refuse(two, "a count removal addresses one non-negative requirement or merges removals")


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
        "existing_object",
        "cups",
        EditOperationKind.REMOVE,
        "Remove the extra cup.",
        selection=RegionSelection.ONE,
    )
    plan = validate_plan(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts(*states), proposals={0: proposal}),
        T1_PROMPT,
    )
    assert plan.schema_version == "0.5"
    dumped = plan.model_dump(mode="json")
    assert all("selection_count" not in item for item in dumped["regions"])
    assert "selection_count" not in plan.model_dump_json()


# The synthetic ledger builder registers explicit model fields by requirement ID.
pytestmark = pytest.mark.usefixtures("explicit_count_models")

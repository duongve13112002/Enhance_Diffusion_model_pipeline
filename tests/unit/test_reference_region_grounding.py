"""CPU contracts for source-bound reference attributes and actual SAM query construction."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import support_assembly
from image_correction.audit_plan import (
    ObservationType,
    RegionProposal,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from image_correction.observation_audit import (
    ObservationAuditError,
    ObservationVerdict,
    ObservedTarget,
    assemble_audit_plan,
    edit_schema,
    parse_edit_proposals,
)
from image_correction.requirement_ledger import RequirementLedger
from tests.support.planner_payload import model_item, model_ledger
from tests.unit.test_observation_audit import policy
from tests.unit.test_support_assembly import _request

BOX = [0.6, 0.2, 0.95, 0.84]


def _example(
    target: str = "chiếc ghế bên phải", *, twice: bool = False
) -> tuple[RequirementLedger, tuple[int, ...], dict[str, dict[str, Any]]]:
    attributes = ["green", "silk"] if twice else ["green"]
    prompt = "Change " + target + " to " + " ".join(attributes)
    ledger = model_ledger(
        prompt,
        [
            model_item(prompt, target, "entity", change_kind="attribute"),
            *(
                model_item(prompt, word, "attribute", change_kind="attribute", depends_on=[0])
                for word in attributes
            ),
        ],
        edit_instruction=True,
    )
    indices = tuple(
        i for i, r in enumerate(ledger.requirements) if r.kind is RequirementKind.ATTRIBUTE
    )
    assert len(indices) == len(attributes)
    schema = edit_schema(ledger, indices, policy(), reference_comparison=True)
    reply: dict[str, dict[str, Any]] = {}
    for i in indices:
        key = f"r{i}"
        fields = schema["properties"][key]["properties"]
        reply[key] = {
            "requirement": fields["requirement"]["const"],
            "instruction": "Apply only the sampled attribute to this instance.",
            "action": "existing_object:attribute",
            "target": fields["target"]["const"],
            "target_requirement_id": fields["target_requirement_id"]["const"],
            "source_concept": "chair",
            "source_selector_box_xyxy_norm": list(BOX),
            "selection": "one",
        }
        assert set(reply[key]) == set(schema["properties"][key]["required"])
    return ledger, indices, reply


@pytest.mark.parametrize(
    ("target", "concept"),
    [("chiếc ghế bên phải", "chair"), ("门框", "door frame"), ("el jarrón", "vase")],
)
def test_localized_target_stays_bound_but_sam_sees_source_concept_and_box(
    target: str, concept: str
) -> None:
    ledger, indices, reply = _example(target)
    reply[f"r{indices[0]}"]["source_concept"] = concept
    proposals = parse_edit_proposals(ledger, reply, indices, policy(), reference_comparison=True)
    assert proposals[indices[0]].target == target
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in indices else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Visible in the controlled source.",
            source_target=ObservedTarget(
                ledger.requirements[i].id, RegionSelection.ONE, concept, (0.6, 0.2, 0.95, 0.84)
            )
            if i not in indices
            else None,
        )
        for i in range(len(ledger.requirements))
    )
    payload = assemble_audit_plan(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy()
    )
    assert payload["entities"][0]["description"] == target
    region = RegionProposal.model_validate(payload["regions"][0])
    assert region.source_selector_box_xyxy_norm == tuple(BOX)
    assert region.selection is not None and region.selection.value == "roi"
    request = _request()
    source = support_assembly._source_payload(request)
    work = support_assembly._sam_work_item(request, source, (region,))
    (query,) = work.request.queries
    assert query.text == concept and query.selection == "one"
    assert query.box_labels == (1,)
    assert list(query.boxes[0].model_dump().values()) == BOX
    with pytest.raises(ObservationAuditError):
        parse_edit_proposals(ledger, reply, indices, policy())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_concept", ""),
        ("source_concept", " \n "),
        ("source_concept", "chair\u200d"),
        ("source_concept", "a" * 81),
        ("source_selector_box_xyxy_norm", []),
        ("source_selector_box_xyxy_norm", [0, 0, 1, 1]),
        ("source_selector_box_xyxy_norm", [False, 0, 0.7, 0.6]),
        ("source_selector_box_xyxy_norm", [0, 0, float("nan"), 0.6]),
        ("target", "other chair"),
        ("target_requirement_id", "unrelated"),
        ("selection", "all"),
        ("action", "needs_human"),
    ],
)
def test_invalid_grounding_cannot_authorize_a_region(field: str, value: object) -> None:
    ledger, indices, reply = _example()
    reply[f"r{indices[0]}"][field] = value
    with pytest.raises(ObservationAuditError):
        parse_edit_proposals(ledger, reply, indices, policy(), reference_comparison=True)


@pytest.mark.parametrize("review", [True, False])
def test_review_and_plural_do_not_borrow_a_single_box(review: bool) -> None:
    ledger, indices, reply = _example()
    row = reply[f"r{indices[0]}"]
    row.update(source_concept="", source_selector_box_xyxy_norm=[])
    if review:
        row["action"] = "needs_human"
    else:
        row["selection"] = "all"
    result = parse_edit_proposals(ledger, reply, indices, policy(), reference_comparison=True)
    proposal = result[indices[0]]
    assert proposal.source_concept is None
    assert proposal.source_selector_box is None
    if review:
        assert proposal.scope == "needs_human"
    else:
        assert proposal.selection is not None and proposal.selection.value == "all"


@given(st.lists(st.floats(allow_infinity=True, allow_nan=True), max_size=5))
def test_only_ordered_normalized_instance_boxes_survive(coords: list[float]) -> None:
    ledger, indices, reply = _example()
    reply[f"r{indices[0]}"]["source_selector_box_xyxy_norm"] = coords
    valid = (
        len(coords) == 4
        and 0 <= coords[0] < coords[2] <= 1
        and 0 <= coords[1] < coords[3] <= 1
        and coords != [0, 0, 1, 1]
    )
    try:
        result = parse_edit_proposals(ledger, reply, indices, policy(), reference_comparison=True)
    except ObservationAuditError:
        assert not valid
    else:
        assert valid and result[indices[0]].source_selector_box == tuple(coords)


@pytest.mark.parametrize(
    ("key", "value"),
    [("source_concept", "vase"), ("source_selector_box_xyxy_norm", [0.1, 0.1, 0.3, 0.4])],
)
def test_same_target_cannot_receive_inconsistent_grounding(key: str, value: object) -> None:
    ledger, indices, reply = _example(twice=True)
    reply[f"r{indices[-1]}"][key] = value
    with pytest.raises(ObservationAuditError, match="inconsistent grounding"):
        parse_edit_proposals(ledger, reply, indices, policy(), reference_comparison=True)

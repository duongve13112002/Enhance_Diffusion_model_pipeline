"""R-259 / R-262, decision 514: how an explicit removal request meets the change-kind gate.

The ledgers are hand-built stand-ins for what a planner reply binds (labelled doubles, never
live planner evidence). They pin what the application does with each typing: a removal request
typed as an affirmative item tagged ``object_remove`` (or ``text``) is authorised under a ceiling
that allows it, a removal typed ``negative`` is refused whatever its tag unless the planner flagged
it ``requested_edit`` (F-REMOVAL, see ``test_removal_requested_edit.py``), and a mixed binding is
refused as the gate's rules say. English and Vietnamese, no keyword table anywhere.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    RegionSelection,
    RequirementStatus,
)
from image_correction.change_kinds import (
    SCOPES_BY_KIND,
    ChangeKind,
    ChangeKindGate,
    ChangeScope,
    grants_from_pairs,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.observation_audit import (
    EditProposal,
    ObservationVerdict,
    assemble_audit_plan,
)
from image_correction.requirement_ledger import LedgerStatus, RequirementLedger
from tests.support.planner_payload import model_item, model_ledger

T = ChangeScope.TARGET
EVERYTHING = frozenset((kind, scope) for kind in ChangeKind for scope in SCOPES_BY_KIND[kind])
SAT = (RequirementStatus.SATISFIED, ObservationType.VISIBLE)
WRONG = (RequirementStatus.VIOLATED, ObservationType.VISIBLE)
ABSENT = (RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED)

# (excerpt, kind, change_kind) plus, for a dependent kind, the reply positions of its entities.
Item = (
    tuple[str, str, str]
    | tuple[str, str, str, tuple[int, ...]]
    | tuple[str, str, str, tuple[int, ...], int | str]
)


def build(prompt: str, items: list[Item], flagged: tuple[str, ...] = ()) -> RequirementLedger:
    """A trusted ledger: one model-authored atomic item per row, in reply order.

    ``flagged`` names the excerpts whose item carries the planner's ``requested_edit`` flag. A
    dependent row states its entity positions itself; the builder refuses a row that does not.
    """

    rows = [
        model_item(
            prompt,
            row[0],
            row[1],
            change_kind=row[2],
            requested_edit=row[0] in flagged,
            **({"depends_on": row[3]} if len(row) >= 4 else {}),
            **({"negative_target": row[4]} if len(row) == 5 else {}),
        )
        for row in items
    ]
    result = model_ledger(
        prompt, rows, edit_instruction=bool(flagged) and any(len(row) == 5 for row in items)
    )
    assert result.status is LedgerStatus.COMPLETE
    return result


def gate(trusted: RequirementLedger, ceiling: Any = EVERYTHING, requested: Any = EVERYTHING) -> Any:
    return ChangeKindGate(
        requested=grants_from_pairs(requested),
        ceiling=grants_from_pairs(ceiling),
        requirement_kinds={item.id: item.change_kind for item in trusted.requirements},
        negative_requirement_ids=frozenset(
            item.id for item in trusted.requirements if item.kind.value == "negative"
        ),
        requested_edit_requirement_ids=frozenset(
            item.id for item in trusted.requirements if item.requested_edit
        ),
    )


def raw_plan(
    trusted: RequirementLedger,
    proposals: dict[int, EditProposal],
    states: tuple[tuple[RequirementStatus, ObservationType], ...],
) -> dict[str, Any]:
    verdicts = tuple(ObservationVerdict(status, seen, "Seen.") for status, seen in states)
    return assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals)


def validate_payload(payload: dict[str, Any], prompt: str, change_gate: Any) -> AuditPlan:
    return AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(
            original_prompt=prompt,
            policy=CorrectionPolicy(max_extra_vlm_calls=0, change_kinds=()),
            change_kind_gate=change_gate,
        ),
    )


def forged_edit_plan(
    reviewed: dict[str, Any],
    *,
    requirement_id: str,
    proposal: EditProposal,
    change_kind: str,
) -> dict[str, Any]:
    """Verify early assemble_audit_plan refusal, then forge a raw EDIT payload for gate tests."""
    assert reviewed["recommendation"] == "review" and not reviewed["edits"]
    assert proposal.operation is not None
    preserve: dict[str, list[str]] = {}
    for row in reviewed["requirements"]:
        if row["status"] == "satisfied" and row["kind"] != "negative":
            preserve.setdefault(row["text"], []).append(row["id"])
    if not preserve:
        preserve = {"No unrelated requirement specified.": []}
    entity_id = "entity_target_0"
    region_id = "region_target_0"
    return {
        **reviewed,
        "recommendation": "edit",
        "open_questions": [],
        "entities": [
            {
                "id": entity_id,
                "description": proposal.target,
                "visibility": "visible",
                "box_xyxy_norm": None,
            }
        ],
        "regions": [
            {
                "id": region_id,
                "kind": "existing",
                "target_entity_ids": [entity_id],
                "sam_text": proposal.target,
                "selection": (proposal.selection or RegionSelection.ONE).value,
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": f"Visible {proposal.target} selected for the edit.",
            }
        ],
        "edits": [
            {
                "id": "edit_requirement_forged",
                "requirement_ids": [requirement_id],
                "operation": proposal.operation.value,
                "target_entity_ids": [entity_id],
                "region_ids": [region_id],
                "reference_ids": [],
                "change_instruction": proposal.instruction,
                "preserve_content": list(preserve),
                "preserve_requirement_ids": list(preserve.values()),
                "change_kind": change_kind,
            }
        ],
    }


def plan(
    trusted: RequirementLedger,
    prompt: str,
    proposals: dict[int, EditProposal],
    states: tuple[tuple[RequirementStatus, ObservationType], ...],
    change_gate: Any,
) -> AuditPlan:
    return validate_payload(raw_plan(trusted, proposals, states), prompt, change_gate)


def remove(target: str, instruction: str) -> EditProposal:
    return EditProposal(
        "existing_object",
        target,
        EditOperationKind.REMOVE,
        instruction,
        selection=RegionSelection.ONE,
    )


def exclusion_items(entity: str, clause: str, target: str, change: str) -> list[Item]:
    """An explicitly named entity exclusion or a negative for a quoted display string."""
    if change == "text":
        return [(entity, "entity", "object_add"), (clause, "negative", change, (0,), "text")]
    return [
        (entity, "entity", "object_add"),
        (target, "entity", "object_remove"),
        (clause, "negative", change, (1, 0), 1),
    ]


# (prompt, entity excerpt, removal excerpt, removal target); one row per language and object.
HAT = [
    ("A cat, remove the hat", "A cat", "remove the hat", "hat"),
    ("Một con mèo, xóa cái mũ", "Một con mèo", "xóa cái mũ", "mũ"),
]
WATERMARK = [
    ("A beach, remove the watermark", "A beach", "remove the watermark", "watermark"),
    ("Một bãi biển, xóa hình mờ", "Một bãi biển", "xóa hình mờ", "hình mờ"),
]


@pytest.mark.parametrize(("prompt", "entity", "ask", "target"), [*HAT, *WATERMARK])
@pytest.mark.parametrize("change", ["object_remove", "text"])
def test_an_affirmative_removal_item_is_authorised_under_its_own_kind(
    prompt: str, entity: str, ask: str, target: str, change: str
) -> None:
    # The removal request is its own affirmative item; the edit is stamped with its kind and the
    # gate allows it when the ceiling and the request hold that kind at target scope.
    trusted = build(prompt, [(entity, "entity", "object_add"), (ask, "event", change, (0,))])
    allowed = {(ChangeKind(change), T)}
    validated = plan(
        trusted, prompt, {1: remove(target, ask)}, (SAT, WRONG), gate(trusted, allowed, allowed)
    )
    assert [edit.change_kind for edit in validated.edits] == [ChangeKind(change)]
    assert [edit.operation for edit in validated.edits] == [EditOperationKind.REMOVE]


@pytest.mark.parametrize(("prompt", "entity", "ask", "target"), [*HAT, *WATERMARK])
def test_a_removal_is_refused_when_the_ceiling_does_not_hold_its_kind(
    prompt: str, entity: str, ask: str, target: str
) -> None:
    trusted = build(
        prompt, [(entity, "entity", "object_add"), (ask, "event", "object_remove", (0,))]
    )
    ceiling = EVERYTHING - {(ChangeKind.OBJECT_REMOVE, T)}
    with pytest.raises(ValidationError, match="change_kind_above_ceiling"):
        plan(trusted, prompt, {1: remove(target, ask)}, (SAT, WRONG), gate(trusted, ceiling))


@pytest.mark.parametrize(
    ("prompt", "entity", "constraint", "target"),
    [
        ("A cat, no hat", "A cat", "no hat", "hat"),
        ("Một con mèo, không có mũ", "Một con mèo", "không có mũ", "mũ"),
    ],
)
@pytest.mark.parametrize("change", ["object_remove", "object_replace", "text"])
def test_a_no_x_constraint_bound_to_an_edit_is_still_refused(
    prompt: str, entity: str, constraint: str, target: str, change: str
) -> None:
    # Decision 514: a negative item authorises nothing, whatever tag the planner gave it.
    if change == "text":
        target, constraint = "OPEN", f'{constraint} reading "OPEN"'
        prompt = f"{entity}, {constraint}"
    trusted = build(prompt, exclusion_items(entity, constraint, target, change))
    where = next(i for i, item in enumerate(trusted.requirements) if item.text == constraint)
    states = tuple(WRONG if i == where else SAT for i in range(len(trusted.requirements)))
    proposal = remove(target, "Remove it.")
    reviewed = raw_plan(trusted, {where: proposal}, states)
    forged = forged_edit_plan(
        reviewed,
        requirement_id=trusted.requirements[where].id,
        proposal=proposal,
        change_kind=change,
    )
    with pytest.raises(ValidationError, match="change_kind_not_permitted"):
        validate_payload(forged, prompt, gate(trusted))


@pytest.mark.parametrize(
    ("prompt", "entity", "ask", "target", "constraint", "excluded"),
    [
        ("A cat, remove the hat, no dog", "A cat", "remove the hat", "hat", "no dog", "dog"),
        (
            "Một con mèo, xóa cái mũ, không chó",
            "Một con mèo",
            "xóa cái mũ",
            "mũ",
            "không chó",
            "chó",
        ),
    ],
)
def test_an_unrelated_no_x_beside_a_removal_does_not_block_it(
    prompt: str, entity: str, ask: str, target: str, constraint: str, excluded: str
) -> None:
    # The obeyed "no dog" is in the ledger but bound to no edit: only the removal item is bound.
    trusted = build(
        prompt,
        [
            (entity, "entity", "object_add"),
            (ask, "event", "object_remove", (0,)),
            (excluded, "entity", "object_remove"),
            (constraint, "negative", "object_remove", (2, 0), 2),
        ],
    )
    where = next(i for i, item in enumerate(trusted.requirements) if item.text == ask)
    answers = {ask: WRONG, constraint: ABSENT}
    states = tuple(answers.get(item.text, SAT) for item in trusted.requirements)
    validated = plan(trusted, prompt, {where: remove(target, ask)}, states, gate(trusted))
    assert [edit.change_kind for edit in validated.edits] == [ChangeKind.OBJECT_REMOVE]


def test_a_removal_and_a_no_x_bound_to_one_edit_are_refused() -> None:
    # The gate's rule (514): one negative among the bound requirements refuses the whole edit.
    prompt = "A cat, remove the hat, no dog"
    trusted = build(
        prompt,
        [
            ("A cat", "entity", "object_add"),
            ("remove the hat", "event", "object_remove", (0,)),
            ("dog", "entity", "object_remove"),
            ("no dog", "negative", "object_remove", (2, 0), 2),
        ],
    )
    pairs = [item.id for item in trusted.requirements[1:]]
    refused = gate(trusted).decide(
        edit_kind=ChangeKind.OBJECT_REMOVE, scope=T, requirement_ids=tuple(pairs)
    )
    assert not refused.allowed and refused.code == "change_kind_not_permitted"
    alone = gate(trusted).decide(
        edit_kind=ChangeKind.OBJECT_REMOVE, scope=T, requirement_ids=(pairs[0],)
    )
    assert alone.allowed


@pytest.mark.parametrize("count_kind", ["count"])
def test_a_counted_removal_binds_the_affirmative_count_requirement(count_kind: str) -> None:
    # The count-removal path (remove_count, decision 295 F2) is bound to the prompt's count item,
    # which is affirmative: it is authorised under the count kind at target scope.
    prompt = "Two cups on a table."
    trusted = build(
        prompt,
        [
            ("cups", "entity", "object_add"),
            ("Two", "count", count_kind, (0,)),
            ("on a table", "global", "layout"),
        ],
    )
    # The ledger is ordered by source position, so find the count item rather than assume it.
    where = next(i for i, item in enumerate(trusted.requirements) if item.text == "Two")
    proposals = {
        where: EditProposal(
            "existing_object", "cup", EditOperationKind.REMOVE, "Remove one cup.", 1
        )
    }
    states = tuple(WRONG if i == where else SAT for i in range(len(trusted.requirements)))
    count_ceiling = {(ChangeKind.COUNT, T)}
    validated = plan(
        trusted, prompt, proposals, states, gate(trusted, count_ceiling, count_ceiling)
    )
    assert [edit.change_kind for edit in validated.edits] == [ChangeKind.COUNT]
    other = {(ChangeKind.OBJECT_REMOVE, T)}
    with pytest.raises(ValidationError, match="change_kind_above_ceiling"):
        plan(trusted, prompt, proposals, states, gate(trusted, other, other))

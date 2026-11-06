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
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LedgerStatus,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)

T = ChangeScope.TARGET
EVERYTHING = frozenset((kind, scope) for kind in ChangeKind for scope in SCOPES_BY_KIND[kind])
SAT = (RequirementStatus.SATISFIED, ObservationType.VISIBLE)
WRONG = (RequirementStatus.VIOLATED, ObservationType.VISIBLE)
ABSENT = (RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED)

Item = tuple[str, str, str]


def build(prompt: str, items: list[Item], flagged: tuple[str, ...] = ()) -> RequirementLedger:
    """A trusted ledger: (excerpt, kind, change_kind) per item, in reply order.

    ``flagged`` names the excerpts whose item carries the planner's ``requested_edit`` flag.
    """

    body = {
        "contract_version": "2",
        "stage": "requirement_planning",
        "requirements": [
            {
                "segment": 0,
                "kind": kind,
                "excerpt": excerpt,
                "change_kind": change,
                **({"requested_edit": True} if excerpt in flagged else {}),
            }
            for excerpt, kind, change in items
        ],
    }
    result = ledger_from_planner_payload(
        edit_instruction=False,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.5,
        original=build_prompt_envelope(
            prompt_id="original_prompt",
            role=PromptRole.ORIGINAL,
            raw_content=prompt,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(body),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        max_atomic_excerpt_units=4,
        order_verdicts=None,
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


def plan(
    trusted: RequirementLedger,
    prompt: str,
    proposals: dict[int, EditProposal],
    states: tuple[tuple[RequirementStatus, ObservationType], ...],
    change_gate: Any,
) -> AuditPlan:
    verdicts = tuple(ObservationVerdict(status, seen, "Seen.") for status, seen in states)
    payload = assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals)
    return AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(
            original_prompt=prompt,
            policy=CorrectionPolicy(max_extra_vlm_calls=0, change_kinds=()),
            change_kind_gate=change_gate,
        ),
    )


def remove(target: str, instruction: str) -> EditProposal:
    return EditProposal("existing_object", target, EditOperationKind.REMOVE, instruction)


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
    trusted = build(prompt, [(entity, "entity", "object_add"), (ask, "event", change)])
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
    trusted = build(prompt, [(entity, "entity", "object_add"), (ask, "event", "object_remove")])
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
    trusted = build(prompt, [(entity, "entity", "object_add"), (constraint, "negative", change)])
    with pytest.raises(ValidationError, match="change_kind_not_permitted"):
        plan(trusted, prompt, {1: remove(target, "Remove it.")}, (SAT, WRONG), gate(trusted))


@pytest.mark.parametrize(
    ("prompt", "entity", "ask", "target", "constraint"),
    [
        ("A cat, remove the hat, no dog", "A cat", "remove the hat", "hat", "no dog"),
        ("Một con mèo, xóa cái mũ, không chó", "Một con mèo", "xóa cái mũ", "mũ", "không chó"),
    ],
)
def test_an_unrelated_no_x_beside_a_removal_does_not_block_it(
    prompt: str, entity: str, ask: str, target: str, constraint: str
) -> None:
    # The obeyed "no dog" is in the ledger but bound to no edit: only the removal item is bound.
    trusted = build(
        prompt,
        [
            (entity, "entity", "object_add"),
            (ask, "event", "object_remove"),
            (constraint, "negative", "object_remove"),
        ],
    )
    validated = plan(trusted, prompt, {1: remove(target, ask)}, (SAT, WRONG, ABSENT), gate(trusted))
    assert [edit.change_kind for edit in validated.edits] == [ChangeKind.OBJECT_REMOVE]


def test_a_removal_and_a_no_x_bound_to_one_edit_are_refused() -> None:
    # The gate's rule (514): one negative among the bound requirements refuses the whole edit.
    prompt = "A cat, remove the hat, no hat"
    trusted = build(
        prompt,
        [
            ("A cat", "entity", "object_add"),
            ("remove the hat", "event", "object_remove"),
            ("no hat", "negative", "object_remove"),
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
            ("Two", "count", count_kind),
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

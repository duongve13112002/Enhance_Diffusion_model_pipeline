"""CPU audit replays using labelled planner and visual reply doubles."""

from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    RequirementStatus,
)
from image_correction.change_kinds import ChangeKind, ChangeKindGate, ChangeScope, grants_from_pairs
from image_correction.contracts import CorrectionPolicy
from image_correction.observation_audit import (
    EditProposal,
    ObservationAuditError,
    ObservationVerdict,
    PlacementCode,
    PlacementDecision,
    PlacementOutcome,
    assemble_audit_plan,
    edit_schema,
    parse_edit_proposals,
    placement_groups,
    placement_proposal_groups,
)
from image_correction.requirement_ledger import (
    RequirementLedger,
    RequirementPlannerPayload,
    replacement_sources,
)
from image_correction.requirement_reconciliation import (
    plan_inapplicable_requirement_ids,
    reconcile_audit_plan,
)
from tests.unit import ledger_fold_shapes as shapes
from tests.unit.test_missing_object_placement import LIMITS


def _stored_before_operation_admission(
    prompt: str, rows: tuple[shapes.Row, ...], **kwargs: Any
) -> RequirementLedger:
    """Read a ledger carrying the trust stamp an older planner could have issued."""
    ledger = shapes.ledger(prompt, rows, edit_instruction=True, **kwargs)
    if ledger.diagnostics:
        assert all(item.code.startswith("planner_operation_") for item in ledger.diagnostics)
        ledger = RequirementLedger.model_validate(
            ledger.model_dump(mode="python")
            | {"status": "complete", "coverage_verdict": "trusted", "diagnostics": ()}
        )
    return ledger


def _placement_reply(
    ledger: RequirementLedger, policy: CorrectionPolicy, add_rows: dict[str, str]
) -> tuple[tuple[ObservationVerdict, ...], dict[int, EditProposal]]:
    """A visual double picks the leaky ADD answer whenever the schema allows it."""
    assert ledger.status.value == "complete" and ledger.coverage_verdict.value == "trusted"
    indices = tuple(range(len(ledger.requirements)))
    schema = edit_schema(ledger, indices, policy)
    wire: dict[str, Any] = {}
    verdicts = []
    for index, row in enumerate(ledger.requirements):
        fields = schema["properties"][f"r{index}"]["properties"]
        preferred = "add_missing_object" if row.text in add_rows else "existing_object:replace"
        action = preferred if preferred in fields["action"]["enum"] else "needs_human"
        wire[f"r{index}"] = {
            "requirement": fields["requirement"]["const"],
            "instruction": "Apply the requested change",
            "action": action,
            "target": add_rows.get(row.text, "dog"),
        }
        if "target_requirement_id" in fields:
            wire[f"r{index}"]["target_requirement_id"] = fields["target_requirement_id"]["const"]
        if "selection" in fields:
            wire[f"r{index}"]["selection"] = "one"
        verdicts.append(
            ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Visible")
        )
    return tuple(verdicts), parse_edit_proposals(ledger, wire, indices, policy)


@pytest.mark.parametrize("shape", ["source_only", "destination_count"])
@pytest.mark.parametrize("proposal_only", [False, True])
def test_reviewer_graph_leaks_are_blocked_before_placement(shape: str, proposal_only: bool) -> None:
    prompt = "dog into two cat" if shape == "destination_count" else "dog into cat"
    bound = (0, 1) if shape == "destination_count" else (0,)
    rows: list[tuple[str, str, str, tuple[int, ...] | None]] = [
        ("dog", "entity", "object_replace", None),
        ("cat", "entity", "object_add", None),
        ("into", "relation", "object_replace", bound),
    ]
    if shape == "destination_count":
        rows.append(("two", "count", "count", (1,)))
    ledger = _stored_before_operation_admission(prompt, shapes.spans(prompt, *rows))
    policy = CorrectionPolicy(
        placement_approval="review_required" if proposal_only else "approved_scope"
    )
    add_rows = {"two": "cat"} if shape == "destination_count" else {"cat": "cat"}
    verdicts, proposals = _placement_reply(ledger, policy, add_rows)
    grouper = placement_proposal_groups if proposal_only else placement_groups
    placement = grouper(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        policy=policy,
        limits=replace(LIMITS, automatic=True),
    )
    assert not placement.groups
    for editor_placed in (False, True):
        assembled = assemble_audit_plan(
            ledger=ledger, verdicts=verdicts, proposals=proposals, editor_placed=editor_placed
        )
        assert assembled["recommendation"] == "review"
        assert not assembled["edits"]
        assert len(assembled["open_questions"]) == 1


@pytest.mark.parametrize("storage", ["retained", "folded"])
@pytest.mark.parametrize("edge", ["source_to_destination", "destination_to_source", "missing"])
def test_partial_connector_requires_a_typed_edge_to_finish_the_pair(
    storage: str, edge: str
) -> None:
    prompt = "dog becomes cat tree"
    rows = (
        *shapes.spans(
            prompt,
            ("dog", "entity", "object_replace", None),
            ("cat", "entity", "object_add", None),
            ("tree", "entity", "object_add", None),
        ),
        ("event", 4, 11, "object_replace", storage == "folded", (0,)),
    )
    ledger = _stored_before_operation_admission(prompt, rows)
    stored = ledger.model_dump(mode="python")
    by_text = {row["text"]: row for row in stored["requirements"]}
    source, destination = by_text["dog"], by_text["cat"]
    if storage == "folded":
        stored["folded_fragments"][0]["model_carriers"] = (source["id"],)
    if edge == "source_to_destination":
        source["depends_on"] = (destination["id"],)
    elif edge == "destination_to_source":
        destination["depends_on"] = (source["id"],)
    ledger = RequirementLedger.model_validate(stored)
    policy = CorrectionPolicy(placement_approval="approved_scope")
    additions = {"tree": "tree", **({"cat": "cat"} if edge == "missing" else {})}
    verdicts, proposals = _placement_reply(ledger, policy, additions)
    placed = placement_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=LIMITS
    )
    if edge == "missing":
        assert not placed.groups
        assert set(placed.failures.values()) == {PlacementCode.NOT_ATTEMPTED}
    else:
        assert [group.target for group in placed.groups] == ["tree"]
        assert replacement_sources(ledger)[destination["id"]] == source["id"]
        mixed = assemble_audit_plan(
            ledger=ledger, verdicts=verdicts, proposals=proposals, editor_placed=True
        )
        assert mixed["recommendation"] == "review" and not mixed["edits"]


@pytest.mark.parametrize("storage", ["retained", "folded"])
@pytest.mark.parametrize("endpoint", ["destination", "no_typed_endpoint"])
def test_unresolved_connector_cannot_pass_without_an_edit_proposal(
    storage: str, endpoint: str
) -> None:
    prompt = "dog becomes cat table"
    rows = (
        *shapes.spans(
            prompt,
            (
                "dog",
                "entity",
                "layout" if endpoint == "no_typed_endpoint" else "object_replace",
                None,
            ),
            ("cat", "entity", "object_add", None),
            ("table", "entity", "layout", None),
        ),
        (
            "event",
            4,
            11,
            "object_replace",
            storage == "folded",
            (1 if endpoint == "destination" else 2,),
        ),
    )
    ledger = _stored_before_operation_admission(prompt, rows)
    if storage == "folded":
        stored = ledger.model_dump(mode="python")
        carrier = "cat" if endpoint == "destination" else "table"
        stored["folded_fragments"][0]["model_carriers"] = (
            next(row.id for row in ledger.requirements if row.text == carrier),
        )
        ledger = RequirementLedger.model_validate(stored)
    verdicts = tuple(
        ObservationVerdict(RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Visible")
        for _ in ledger.requirements
    )
    payload = assemble_audit_plan(ledger=ledger, verdicts=verdicts)
    assert payload["recommendation"] == "review"
    replay = AuditPlan.validate_payload(
        payload | {"recommendation": "unchanged", "open_questions": []},
        context=AuditPlanValidationContext(original_prompt=prompt, policy=CorrectionPolicy()),
    )
    assert reconcile_audit_plan(ledger, replay).reason_codes == (
        "audit_replacement_binding_changed",
    )


@pytest.mark.parametrize(
    ("kind", "change", "depends_on"),
    [
        ("attribute", "attribute", (0,)),
        ("attribute", "attribute", (1, 3)),
        ("count", "count", (0,)),
        ("count", "attribute", (1,)),
        ("identity", "identity", (1,)),
        ("relation", "layout", (1,)),
        ("event", "object_add", (1,)),
    ],
)
def test_unsupported_obligation_refuses_even_a_direct_add_proposal(
    kind: str, change: str, depends_on: tuple[int, ...]
) -> None:
    prompt = "dog becomes cat plus tree with detail"
    rows = shapes.spans(
        prompt,
        ("dog", "entity", "object_replace", None),
        ("cat", "entity", "object_add", None),
        ("becomes", "relation", "object_replace", (0, 1)),
        ("plus tree", "entity", "object_add", None),
        ("with detail", kind, change, depends_on),
    )
    ledger = _stored_before_operation_admission(prompt, rows)
    policy = CorrectionPolicy(placement_approval="approved_scope")
    verdicts, proposals = _placement_reply(ledger, policy, {"plus tree": "tree"})
    index = next(i for i, row in enumerate(ledger.requirements) if row.text == "with detail")
    proposals[index] = EditProposal(
        scope="add_missing_object", target="cat", operation=None, instruction="Add the object"
    )
    placement = placement_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=LIMITS
    )
    assert not placement.groups and placement.failures[index] is PlacementCode.NOT_ATTEMPTED
    schema = edit_schema(ledger, (index,), policy)
    assert schema["properties"][f"r{index}"]["properties"]["action"]["enum"] == ["needs_human"]
    for editor_placed in (False, True):
        assert (
            assemble_audit_plan(
                ledger=ledger, verdicts=verdicts, proposals=proposals, editor_placed=editor_placed
            )["recommendation"]
            == "review"
        )


def test_disjoint_replacements_keep_an_independent_count_in_placement() -> None:
    prompt = "dog becomes cat, fox becomes owl, two cups"
    rows = shapes.spans(
        prompt,
        ("dog", "entity", "object_replace", None),
        ("cat", "entity", "object_add", None),
        ("becomes cat", "relation", "object_replace", (0, 1)),
        ("fox", "entity", "object_replace", None),
        ("owl", "entity", "object_add", None),
        ("becomes owl", "relation", "object_replace", (3, 4)),
        ("cups", "entity", "object_add", None),
        ("two", "count", "count", (6,)),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    policy = CorrectionPolicy(placement_approval="approved_scope")
    verdicts, proposals = _placement_reply(ledger, policy, {"two": "cups", "cups": "cups"})
    placement = placement_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=LIMITS
    )
    (group,) = placement.groups
    assert group.target == "cups"
    assert {ledger.requirements[index].text for index in group.indices} == {"two", "cups"}
    assert set(replacement_sources(ledger).values()) == {
        row.id for row in ledger.requirements if row.text in {"dog", "fox"}
    }
    placement_indices = set(group.indices)
    satisfied = tuple(
        replace(verdict, status=RequirementStatus.SATISFIED) if i in placement_indices else verdict
        for i, verdict in enumerate(verdicts)
    )
    plan = AuditPlan.validate_payload(
        assemble_audit_plan(
            ledger=ledger,
            verdicts=satisfied,
            proposals={
                i: proposal for i, proposal in proposals.items() if i not in placement_indices
            },
        ),
        context=AuditPlanValidationContext(original_prompt=prompt, policy=policy),
    )
    assert reconcile_audit_plan(ledger, plan).edit_authorized
    assert {edit.replacement_source_id for edit in plan.edits} == set(
        replacement_sources(ledger).values()
    )
    assert len(plan.edits) == 2

    stored = ledger.model_dump(mode="python")
    by_text = {row["text"]: row for row in stored["requirements"]}
    by_text["dog"]["depends_on"] = (by_text["fox"]["id"],)
    mixed = RequirementLedger.model_validate(stored)
    blocked = placement_groups(
        ledger=mixed, verdicts=verdicts, proposals=proposals, policy=policy, limits=LIMITS
    )
    assert not blocked.groups
    assert set(blocked.failures.values()) == {PlacementCode.NOT_ATTEMPTED}


@given(
    order=st.permutations(("source", "destination", "connector", "obligation", "independent")),
    connector_kind=st.sampled_from(("relation", "event")),
    marker=st.sampled_from(("with", "thành", "إلى", "東京→")),
    kind=st.sampled_from(("attribute", "count", "relation")),
    attachment=st.sampled_from((("source",), ("destination",), ("destination", "independent"))),
)
@settings(max_examples=60, database=None)
def test_typed_dependents_never_form_add_groups(
    order: list[str], connector_kind: str, marker: str, kind: str, attachment: tuple[str, ...]
) -> None:
    prompt = f"dog {marker} detail cat, tree"
    rows = {
        "source": ("dog", "entity", "object_replace", None),
        "destination": ("cat", "entity", "object_add", None),
        "connector": (
            marker,
            connector_kind,
            "object_replace",
            tuple(sorted((order.index("source"), order.index("destination")))),
        ),
        "obligation": (
            "detail",
            kind,
            "layout" if kind == "relation" else kind,
            tuple(sorted(order.index(part) for part in attachment)),
        ),
        "independent": ("tree", "entity", "object_add", None),
    }
    ledger = _stored_before_operation_admission(
        prompt, shapes.spans(prompt, *(rows[role] for role in order))
    )
    policy = CorrectionPolicy(placement_approval="approved_scope")
    verdicts, proposals = _placement_reply(ledger, policy, {"tree": "tree"})
    placed = placement_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=LIMITS
    )
    supported = kind in {"attribute", "count"} and attachment == ("destination",)
    if supported:
        assert [group.target for group in placed.groups] == ["tree"]
    else:
        assert not placed.groups
    index = next(i for i, row in enumerate(ledger.requirements) if row.text == "detail")
    expected = ["existing_object:replace", "needs_human"] if supported else ["needs_human"]
    assert (
        edit_schema(ledger, (index,), policy)["properties"][f"r{index}"]["properties"]["action"][
            "enum"
        ]
        == expected
    )
    proposals[index] = EditProposal(
        scope="add_missing_object", target="cat", operation=None, instruction="Add the object"
    )
    attempted = placement_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=LIMITS
    )
    assert not attempted.groups
    assert attempted.failures[index] is PlacementCode.NOT_ATTEMPTED


def test_placement_replay_rejects_stale_indices_on_resolved_replacement() -> None:
    prompt = "dog becomes cat, tree"
    rows = shapes.spans(
        prompt,
        ("dog", "entity", "object_replace", None),
        ("cat", "entity", "object_add", None),
        ("becomes", "relation", "object_replace", (0, 1)),
        ("tree", "entity", "object_add", None),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    policy = CorrectionPolicy(placement_approval="approved_scope")
    verdicts, proposals = _placement_reply(ledger, policy, {"tree": "tree"})
    (group,) = placement_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=LIMITS
    ).groups
    index = next(i for i, row in enumerate(ledger.requirements) if row.text == "cat")
    (tree,) = group.indices
    del proposals[tree]
    verdicts = tuple(
        replace(verdict, status=RequirementStatus.SATISFIED) if i == tree else verdict
        for i, verdict in enumerate(verdicts)
    )
    assert (
        assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals)["recommendation"]
        == "edit"
    )
    stale = PlacementOutcome(
        decisions=(
            PlacementDecision(
                replace(group, indices=(index,)), None, new_boxes=((0.2, 0.2, 0.4, 0.4),)
            ),
        )
    )
    payload = assemble_audit_plan(
        ledger=ledger, verdicts=verdicts, proposals=proposals, placements=stale
    )
    assert payload["recommendation"] == "review" and not payload["edits"]


def test_reverse_stored_edge_through_an_attachment_is_review_only() -> None:
    prompt = "dog becomes red cat, tree"
    rows = shapes.spans(
        prompt,
        ("dog", "entity", "object_replace", None),
        ("cat", "entity", "object_add", None),
        ("becomes", "relation", "object_replace", (0, 1)),
        ("red", "attribute", "attribute", (1,)),
        ("tree", "entity", "object_add", None),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    stored = ledger.model_dump(mode="python")
    by_text = {row["text"]: row for row in stored["requirements"]}
    by_text["tree"]["depends_on"] = (by_text["red"]["id"],)
    ledger = RequirementLedger.model_validate(stored)
    policy = CorrectionPolicy(placement_approval="approved_scope")
    verdicts, proposals = _placement_reply(ledger, policy, {"tree": "tree"})
    assert replacement_sources(ledger)[by_text["tree"]["id"]] is None
    assert not placement_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=LIMITS
    ).groups


@pytest.mark.parametrize("proven_pair", [False, True])
def test_explicit_replacement_negative_needs_a_proven_pair(proven_pair: bool) -> None:
    prompt = "erase dog becomes cat, tree"
    rows = shapes.spans(
        prompt,
        ("dog", "entity", "object_replace" if proven_pair else "object_remove", None),
        ("cat", "entity", "object_add", None),
        ("tree", "entity", "object_add", None),
        ("erase dog", "negative", "object_replace", (0,)),
        (
            "becomes",
            "event" if proven_pair else "relation",
            "object_replace" if proven_pair else "layout",
            (0, 1) if proven_pair else (),
        ),
    )
    rows = (
        *rows[:3],
        (*rows[3][:4], True, rows[3][5]),
        (*rows[4][:4], proven_pair, rows[4][5]),
    )
    wire = shapes.payload(prompt, rows, negative_targets={3: 0}).model_dump(mode="python")
    if proven_pair:
        # Cover the consumed source, the incoming entity and the exact removal evidence.
        wire["requirements"][4]["covered_by"] = (0, 1, 3)
    ledger = _stored_before_operation_admission(
        prompt,
        rows,
        negative_targets={3: 0},
        payload=RequirementPlannerPayload.model_validate(wire),
    )
    assert ledger.status.value == "complete", ledger.diagnostics
    assert ledger.coverage_verdict.value == "trusted", ledger.diagnostics
    (negative,) = (row for row in ledger.requirements if row.kind.value == "negative")
    bindings = replacement_sources(ledger)
    if proven_pair:
        assert len(ledger.folded_fragments) == 1
        assert negative.negative_target is not None
        assert bindings[negative.id] == negative.negative_target
    else:
        assert bindings[negative.id] is None
        policy = CorrectionPolicy(placement_approval="approved_scope")
        verdicts, proposals = _placement_reply(ledger, policy, {"cat": "cat", "tree": "tree"})
        assert not placement_groups(
            ledger=ledger,
            verdicts=verdicts,
            proposals=proposals,
            policy=policy,
            limits=replace(LIMITS, automatic=True),
        ).groups


def test_stored_counted_operation_cannot_ride_on_a_replacement() -> None:
    prompt = "dog becomes cat, tree"
    rows = shapes.spans(
        prompt,
        ("dog", "entity", "object_replace", None),
        ("cat", "entity", "object_add", None),
        ("becomes", "relation", "object_replace", (0, 1)),
        ("tree", "entity", "object_add", None),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    policy = CorrectionPolicy(placement_approval="approved_scope")
    verdicts, proposals = _placement_reply(ledger, policy, {"tree": "tree"})
    (index,) = (index for index, row in enumerate(ledger.requirements) if row.text == "cat")
    proposals[index] = replace(
        proposals[index], operation=EditOperationKind.REPLACE, remove_count=1
    )
    assert not placement_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=LIMITS
    ).groups
    payload = assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals)
    assert payload["recommendation"] == "review" and not payload["edits"]


@pytest.mark.parametrize("with_attribute", [False, True])
@pytest.mark.parametrize("editor_placed", [False, True])
def test_replace_graph_produces_one_edit_without_placement(
    with_attribute: bool, editor_placed: bool
) -> None:
    prompt = "Replace the dog with a red cat" if with_attribute else "Replace the dog with a cat"
    rows: list[tuple[str, str, str, tuple[int, ...] | None]] = [
        ("dog", "entity", "object_replace", None),
        ("cat", "entity", "object_add", None),
        ("with", "relation", "object_replace", (0, 1)),
    ]
    if with_attribute:
        rows.append(("red", "attribute", "attribute", (1,)))
    ledger = shapes.ledger(prompt, shapes.spans(prompt, *rows), edit_instruction=True)
    assert ledger.status.value == "complete"
    assert ledger.coverage_verdict.value == "trusted"
    source = next(item for item in ledger.requirements if item.text == "dog")
    violated = tuple(i for i, item in enumerate(ledger.requirements) if item.id != source.id)
    policy = CorrectionPolicy()
    schema = edit_schema(ledger, violated, policy)
    reply: dict[str, Any] = {}
    for index in violated:
        key = f"r{index}"
        fields = schema["properties"][key]["properties"]
        assert fields["action"]["enum"] == ["existing_object:replace", "needs_human"]
        assert fields["target_requirement_id"]["const"] == source.id
        reply[key] = {
            "requirement": fields["requirement"]["const"],
            "instruction": "Replace the dog with a red cat" if with_attribute else prompt,
            "target": "dog",
            "action": "existing_object:replace",
            "target_requirement_id": source.id,
        }
        if "selection" in fields:
            reply[key]["selection"] = "one"
    proposals = parse_edit_proposals(ledger, reply, violated, policy)
    verdicts = tuple(
        ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "Missing")
        if index in violated
        else ObservationVerdict(RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Visible")
        for index in range(len(ledger.requirements))
    )
    placement = placement_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=None
    )
    assert not placement.groups and not placement.failures
    absent_source = tuple(
        replace(verdict, observation_type=ObservationType.NOT_OBSERVED)
        if item.id == source.id
        else verdict
        for item, verdict in zip(ledger.requirements, verdicts, strict=True)
    )
    assert (
        assemble_audit_plan(ledger=ledger, verdicts=absent_source, proposals=proposals)[
            "recommendation"
        ]
        == "review"
    )
    payload = assemble_audit_plan(
        ledger=ledger, verdicts=verdicts, proposals=proposals, editor_placed=editor_placed
    )
    grants = grants_from_pairs({(ChangeKind.OBJECT_REPLACE, ChangeScope.TARGET)})
    gate = ChangeKindGate(
        requested=grants,
        ceiling=grants,
        requirement_kinds={item.id: item.change_kind for item in ledger.requirements},
        replacement_source_ids={
            key: value for key, value in replacement_sources(ledger).items() if value is not None
        },
    )
    context = AuditPlanValidationContext(
        original_prompt=prompt, policy=policy, change_kind_gate=gate
    )
    plan = AuditPlan.validate_payload(payload, context=context)
    assert reconcile_audit_plan(ledger, plan).edit_authorized
    (edit,) = plan.edits
    assert edit.operation.value == "replace"
    assert set(edit.requirement_ids) == {ledger.requirements[i].id for i in violated}
    assert "dog" not in edit.preserve_content
    assert plan_inapplicable_requirement_ids(plan) == (source.id,)
    denied = context.model_copy(
        update={"change_kind_gate": gate.model_copy(update={"requested": ()})}
    )
    with pytest.raises(ValueError, match="change_kind_not_permitted"):
        AuditPlan.validate_payload(payload, context=denied)


@given(
    order=st.permutations(("source", "destination", "connector", "attribute", "independent")),
    kind=st.sampled_from(("relation", "event")),
    marker=st.sampled_from(("with", "thành", "إلى", "東京15→")),
    contested=st.booleans(),
)
@settings(max_examples=40, database=None)
def test_replace_graph_action_and_binding_property(
    order: list[str], kind: str, marker: str, contested: bool
) -> None:
    prompt = f"dog {marker} red cat, tree"
    rows = {
        "source": ("dog", "entity", "object_replace", None),
        "destination": ("cat", "entity", "object_add", None),
        "connector": (
            marker,
            kind,
            "object_replace",
            tuple(
                sorted(
                    order.index(role)
                    for role in (
                        ("source", "destination", "independent")
                        if contested
                        else ("source", "destination")
                    )
                )
            ),
        ),
        "attribute": ("red", "attribute", "attribute", (order.index("destination"),)),
        "independent": ("tree", "entity", "object_add", None),
    }
    ledger = _stored_before_operation_admission(
        prompt, shapes.spans(prompt, *(rows[role] for role in order))
    )
    source_id = next(row.id for row in ledger.requirements if row.text == "dog")
    policy = CorrectionPolicy()
    schema = edit_schema(ledger, tuple(range(len(ledger.requirements))), policy)
    for index, row in enumerate(ledger.requirements):
        fields = schema["properties"][f"r{index}"]["properties"]
        actions = fields["action"]["enum"]
        if contested:
            assert actions == ["needs_human"]
            assert "target_requirement_id" not in fields
        elif row.text == "tree":
            assert actions == ["add_missing_object", "needs_human"]
            assert fields["target_requirement_id"]["const"] == row.id
        else:
            assert actions == ["existing_object:replace", "needs_human"]
            assert fields["target_requirement_id"]["const"] == source_id
            bad_reply = {
                f"r{index}": {
                    "requirement": fields["requirement"]["const"],
                    "target_requirement_id": row.id,
                    "target": "tree",
                    "instruction": "Add a tree",
                    "action": "add_missing_object",
                }
            }
            if "selection" in fields:
                bad_reply[f"r{index}"]["selection"] = "one"
            with pytest.raises(ObservationAuditError, match="conflicts with trusted"):
                parse_edit_proposals(ledger, bad_reply, (index,), policy)


@pytest.mark.parametrize(
    "direction", ["folded", "source_depends", "destination_depends", "missing_source"]
)
def test_alternate_replace_bindings(direction: str) -> None:
    prompt = "dog into cat" if direction in {"folded", "missing_source"} else "dog cat"
    rows = shapes.spans(
        prompt, ("dog", "entity", "object_replace", None), ("cat", "entity", "object_add", None)
    )
    if direction == "folded":
        rows = (*rows, ("event", 4, 8, "object_replace", True, (0, 1)))
    elif direction == "missing_source":
        rows = (*rows, ("relation", 4, 8, "object_replace", False, (1,)))
    ledger = _stored_before_operation_admission(prompt, rows)
    payload = ledger.model_dump(mode="python")
    source = next(row for row in payload["requirements"] if row["text"] == "dog")
    destination = next(row for row in payload["requirements"] if row["text"] == "cat")
    if direction == "source_depends":
        source["depends_on"] = (destination["id"],)
    elif direction == "destination_depends":
        destination["depends_on"] = (source["id"],)
    # Labelled stored-ledger shapes cover both edge directions independently of planner wire rules.
    ledger = type(ledger).model_validate(payload)
    if direction == "folded":
        assert len(ledger.folded_fragments) == 1
    assert replacement_sources(ledger)[destination["id"]] == (
        None if direction == "missing_source" else source["id"]
    )


@pytest.mark.parametrize(
    ("prompt", "rows", "focus", "expected"),
    [
        (
            "move cup",
            (("cup", "entity", "layout", None), ("move", "event", "layout", (0,))),
            "move",
            "local",
        ),
        (
            "two cups",
            (("cups", "entity", "object_add", None), ("two", "count", "count", (0,))),
            "two",
            "local",
        ),
        (
            "take cup",
            (
                ("cup", "entity", "object_remove", None),
                ("take cup", "negative", "object_remove", (0,)),
            ),
            "take cup",
            "remove",
        ),
        ("night", (("night", "global", "lighting_or_time", None),), "night", "global"),
        (
            "red cup",
            (("cup", "entity", "object_add", None), ("red", "attribute", "attribute", (0,))),
            "red",
            "add",
        ),
    ],
)
def test_neighboring_action_sets_keep_their_own_policy(
    prompt: str,
    rows: tuple[tuple[str, str, str, tuple[int, ...] | None], ...],
    focus: str,
    expected: str,
) -> None:
    span_rows = shapes.spans(prompt, *rows)
    if expected == "remove":
        span_rows = (span_rows[0], (*span_rows[1][:4], True, span_rows[1][5]))
    ledger = shapes.ledger(
        prompt,
        span_rows,
        edit_instruction=True,
        negative_targets={1: 0} if expected == "remove" else None,
    )
    assert not replacement_sources(ledger)
    (index,) = (index for index, row in enumerate(ledger.requirements) if row.text == focus)
    schema = edit_schema(ledger, (index,), CorrectionPolicy(allow_global_edit=True))
    fields = schema["properties"][f"r{index}"]["properties"]
    local = {
        "existing_object:attribute",
        "existing_object:replace",
        "existing_object:remove",
        "add_missing_object",
        "needs_human",
        "already_ok",
    }
    assert (
        set(fields["action"]["enum"])
        == {
            "local": local,
            # shapes.ledger(edit_instruction=True) sets edit_job="edit-v1"; GLOBAL excludes add.
            "global": (local - {"add_missing_object"}) | {"whole_image"},
            "remove": {"existing_object:remove", "needs_human"},
            "add": {"add_missing_object", "needs_human"},
        }[expected]
    )

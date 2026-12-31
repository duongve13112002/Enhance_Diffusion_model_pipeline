"""R-259 in the planner, the ledger and the audit plan (the pre-mortem attack classes).

Bug classes covered: Unicode and spelling of kinds and excerpts, negation, identity and binding
(a tag on one requirement cannot authorise another edit, a mis-tag never grants), scope, and
protocol (production builders always set the ceiling). Every refusal is a code, never a grant.
"""

from __future__ import annotations

import ast
import json
import unicodedata
from pathlib import Path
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
from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
from image_correction.change_kinds import (
    SCOPES_BY_KIND,
    ChangeKind,
    ChangeKindGate,
    ChangeScope,
    grants_from_pairs,
    legacy_pairs,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.observation_audit import (
    EditProposal,
    ObservationVerdict,
    assemble_audit_plan,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    LedgerRequirement,
    LedgerStatus,
    RequirementLedger,
    RequirementPlannerPayload,
    resolve_planner_payload,
)
from tests.integration.test_qwen_audit_service import request_and_source
from tests.support.planner_payload import model_item, model_ledger, model_payload

ROOT = Path(__file__).resolve().parents[2]
T, W = ChangeScope.TARGET, ChangeScope.WHOLE_IMAGE
PROMPT = "a red fox, no hat, twilight, watercolor"
EVERYTHING = frozenset((kind, scope) for kind in ChangeKind for scope in SCOPES_BY_KIND[kind])


def envelope(raw: str = PROMPT) -> Any:
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def payload(items: list[dict[str, Any]]) -> RequirementPlannerPayload:
    return RequirementPlannerPayload.model_validate(
        {"contract_version": "2", "stage": "requirement_planning", "requirements": items}
    )


def ledger(
    *,
    fox: str | None = "attribute",
    hat: str | None = "object_remove",
    twilight: str | None = "lighting_or_time",
    watercolor: str | None = "style",
) -> RequirementLedger:
    def item(kind: str, excerpt: str, change_kind: str | None, **edges: Any) -> dict[str, Any]:
        return model_item(PROMPT, excerpt, kind, change_kind=change_kind, **edges)

    # The fox is retained. The separate hat entity is the excluded target.
    result = model_ledger(
        PROMPT,
        [
            item("entity", "fox", "object_add"),
            item("attribute", "a red fox", fox, depends_on=[0]),
            item("negative", "no hat", hat, depends_on=[5], negative_target=5),
            item("global", "twilight", twilight),
            item("global", "watercolor", watercolor),
            item("entity", "hat", None),
        ],
    )
    assert result.status is LedgerStatus.COMPLETE
    return result


def by_text(trusted: RequirementLedger) -> dict[str, LedgerRequirement]:
    return {item.text: item for item in trusted.requirements}


def test_the_planner_tag_reaches_the_ledger_and_a_negative_item_drops_it() -> None:
    items = by_text(ledger(hat="background"))
    assert items["fox"].change_kind is ChangeKind.OBJECT_ADD
    assert items["a red fox"].change_kind is ChangeKind.ATTRIBUTE
    assert items["twilight"].change_kind is ChangeKind.LIGHTING_OR_TIME
    assert items["watercolor"].change_kind is ChangeKind.STYLE
    # Attack: "no hat" tagged background must not authorise a background edit (pre-mortem 3).
    assert items["no hat"].change_kind is None


def test_an_untagged_ledger_keeps_its_serialised_bytes() -> None:
    untagged = ledger(fox=None, hat=None, twilight=None, watercolor=None)
    dumped = untagged.model_dump(mode="json")
    entity = by_text(untagged)["fox"]
    # The entity item still carries its tag; strip every tag to prove the omission rule.
    assert entity.change_kind is ChangeKind.OBJECT_ADD
    assert all(
        "change_kind" not in item for item in dumped["requirements"] if item["text"] != "fox"
    )


def test_a_ledger_requirement_without_a_tag_dumps_no_key() -> None:
    first = ledger().requirements[0]
    stripped = first.model_copy(update={"change_kind": None}).model_dump(mode="json")
    assert "change_kind" not in stripped


@pytest.mark.parametrize("bad", ["alter_face", "Pose", "pose ", "p\u043ese", "*", 5, ""])
def test_an_invented_or_misspelled_tag_in_a_planner_reply_is_refused(bad: object) -> None:
    with pytest.raises(ValidationError):
        payload([{"segment": 0, "kind": "entity", "excerpt": "fox", "change_kind": bad}])


def test_a_negative_ledger_requirement_cannot_carry_a_tag() -> None:
    negative = by_text(ledger())["no hat"]
    data = negative.model_dump(mode="json") | {"change_kind": "object_remove"}
    with pytest.raises(ValidationError, match="negative requirement"):
        LedgerRequirement.model_validate(data)


def test_two_different_tags_for_one_excerpt_block_the_ledger() -> None:
    # Since A2 (cbebd5be) the binder reports a disagreeing duplicate as
    # ``binding_duplicate_conflict`` (it no longer emits ``change_kind_conflict``).
    reply = RequirementPlannerPayload.model_validate(
        model_payload(
            PROMPT,
            [
                model_item(PROMPT, "fox", "entity", change_kind="object_add"),
                model_item(PROMPT, "fox", "entity", change_kind="age_or_gender"),
            ],
            coverage_complete=None,
        )
    )
    bound, issues = resolve_planner_payload(envelope(), reply)
    assert any(issue.code == "binding_duplicate_conflict" and issue.blocking for issue in issues)
    start = PROMPT.index("fox")
    assert [item.change_kind for item in bound if item.start == start] == [ChangeKind.OBJECT_ADD]


def test_an_identical_duplicate_is_merged_with_its_tag() -> None:
    reply = RequirementPlannerPayload.model_validate(
        model_payload(
            PROMPT,
            [
                model_item(PROMPT, "fox", "entity", change_kind="object_add"),
                model_item(PROMPT, "fox", "entity", change_kind="object_add"),
            ],
        )
    )
    bound, issues = resolve_planner_payload(envelope(), reply)
    assert not any(issue.code == "binding_duplicate_conflict" for issue in issues)
    start = PROMPT.index("fox")
    assert [item.change_kind for item in bound if item.start == start] == [ChangeKind.OBJECT_ADD]


def test_an_excerpt_in_another_unicode_form_binds_the_same_span() -> None:
    # Decision 631 / option A (see test_planner_contract_v3): a quote binds by its NFC text, so
    # the decomposed spelling of the same characters is the same quote and binds the same span.
    raw = "đổi nền"  # precomposed Vietnamese
    decomposed = unicodedata.normalize("NFD", raw)
    assert decomposed != raw
    reply = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "stage": "requirement_planning",
            "coverage_complete": True,
            "requirements": [
                {
                    "segment": 0,
                    "atomic": True,
                    "kind": "global",
                    "excerpt": decomposed,
                    "change_kind": "background",
                }
            ],
        }
    )
    bound, issues = resolve_planner_payload(envelope(raw), reply)
    assert [(item.start, item.end) for item in bound if item.provider_authored] == [(0, len(raw))]
    assert not [issue for issue in issues if issue.blocking]


@pytest.mark.parametrize("spelling", ["ĐỔI NỀN", "đổi  nền", "doi nen"])
def test_an_excerpt_that_is_not_the_same_nfc_text_binds_no_tag(spelling: str) -> None:
    # tasks/archive/closed-20261231/R3_AUDIT_FIX_A2_TASK.md:167, decision 631: check the exact NFC
    # quote before atomicity.
    raw = "đổi nền"
    wire = model_payload(
        raw, [model_item(raw, raw, "global", atomic=True, change_kind="background")]
    )
    original = envelope(raw)
    exact, exact_issues = resolve_planner_payload(
        original, RequirementPlannerPayload.model_validate(wire)
    )
    assert sum(item.provider_authored for item in exact) == 1
    assert exact_issues == ()

    # The fixture builder rejects unbound atomic quotes. Send the hostile quote on the wire.
    wire["requirements"][0]["excerpt"] = spelling
    bound, issues = resolve_planner_payload(
        original, RequirementPlannerPayload.model_validate(wire)
    )
    assert [(issue.item, issue.code) for issue in issues if issue.item == 0] == [
        (0, "excerpt_not_found"),
        (0, "binding_unbound"),
    ]
    assert not any(item.provider_authored for item in bound)


def verdicts(*pairs: tuple[RequirementStatus, ObservationType]) -> tuple[ObservationVerdict, ...]:
    return tuple(ObservationVerdict(status, seen, "Seen.") for status, seen in pairs)


SAT = (RequirementStatus.SATISFIED, ObservationType.VISIBLE)
WRONG = (RequirementStatus.VIOLATED, ObservationType.VISIBLE)
ABSENT = (RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED)
CARRIER = (RequirementStatus.NOT_APPLICABLE, ObservationType.NOT_APPLICABLE)


def make_plan(
    trusted: RequirementLedger, proposals: dict[int, EditProposal], states: tuple[Any, ...]
) -> dict[str, Any]:
    carriers = trusted.negative_carrier_ids()
    judged_indexes = [
        index for index, item in enumerate(trusted.requirements) if item.id not in carriers
    ]
    observations = dict(zip(judged_indexes, states, strict=True))
    return assemble_audit_plan(
        ledger=trusted,
        verdicts=verdicts(
            *(observations.get(i, CARRIER) for i in range(len(trusted.requirements)))
        ),
        proposals={judged_indexes[index]: proposal for index, proposal in proposals.items()},
    )


def gate_for(
    trusted: RequirementLedger,
    *,
    requested: Any = EVERYTHING,
    ceiling: Any = EVERYTHING,
) -> ChangeKindGate:
    return ChangeKindGate(
        requested=grants_from_pairs(requested),
        ceiling=grants_from_pairs(ceiling),
        requirement_kinds={item.id: item.change_kind for item in trusted.requirements},
        negative_requirement_ids=frozenset(
            item.id for item in trusted.requirements if item.kind.value == "negative"
        ),
    )


def validate(plan: dict[str, Any], gate: ChangeKindGate | None) -> AuditPlan:
    return AuditPlan.validate_payload(
        plan,
        context=AuditPlanValidationContext(
            original_prompt=PROMPT,
            policy=CorrectionPolicy(
                allow_global_edit=True, allow_pose_change=True, allow_layout_change=True
            ),
            change_kind_gate=gate,
        ),
    )


def forged_existing_edit_plan(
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


def fox_edit(operation: str = "attribute") -> dict[int, EditProposal]:
    return {
        0: EditProposal(
            "existing_object",
            "fox",
            EditOperationKind(operation),
            "Make it red.",
            selection=RegionSelection.ONE,
        )
    }


def test_assembly_stamps_the_common_kind_of_the_bound_requirements() -> None:
    trusted = ledger()
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    assert [edit["change_kind"] for edit in plan["edits"]] == ["attribute"]
    assert validate(plan, gate_for(trusted)).edits[0].change_kind is ChangeKind.ATTRIBUTE


def test_the_plan_gate_passes_an_edit_inside_request_and_ceiling() -> None:
    trusted = ledger()
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    gate = gate_for(
        trusted,
        requested=legacy_pairs(pose=False, layout=False, global_edit=False),
        ceiling=legacy_pairs(pose=False, layout=False, global_edit=False),
    )
    assert validate(plan, gate).edits


def test_a_kind_above_the_ceiling_is_refused_by_name() -> None:
    trusted = ledger(fox="age_or_gender")
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    ceiling = legacy_pairs(pose=False, layout=False, global_edit=False)
    with pytest.raises(ValidationError, match="change_kind_above_ceiling"):
        validate(plan, gate_for(trusted, ceiling=ceiling))


def test_a_kind_the_request_did_not_ask_for_is_not_permitted() -> None:
    trusted = ledger(fox="age_or_gender")
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    requested = legacy_pairs(pose=False, layout=False, global_edit=False)
    with pytest.raises(ValidationError, match="change_kind_not_permitted"):
        validate(plan, gate_for(trusted, requested=requested))


def test_an_edit_tag_moved_to_a_looser_kind_is_a_mismatch() -> None:
    # Attack: the proposal says "attribute" for what the prompt tagged age_or_gender.
    trusted = ledger(fox="age_or_gender")
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    plan["edits"][0]["change_kind"] = "attribute"
    with pytest.raises(ValidationError, match="change_kind_mismatch"):
        validate(plan, gate_for(trusted))


def test_an_untagged_ledger_requirement_authorises_nothing() -> None:
    trusted = ledger(fox=None)
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    # No kind is stamped (the key is left out), so the gate sees an untagged edit.
    assert "change_kind" not in plan["edits"][0]
    with pytest.raises(ValidationError, match="change_kind_untagged"):
        validate(plan, gate_for(trusted))


def test_an_edit_without_a_tag_is_untagged_even_when_the_ledger_is_tagged() -> None:
    trusted = ledger()
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    plan["edits"][0].pop("change_kind")
    with pytest.raises(ValidationError, match="change_kind_untagged"):
        validate(plan, gate_for(trusted))


def test_a_whole_image_edit_for_two_kinds_is_ambiguous() -> None:
    trusted = ledger()
    proposals = {
        3: EditProposal("whole_image", "scene", None, "Make it twilight."),
        4: EditProposal("whole_image", "scene", None, "Make it a watercolor."),
    }
    plan = make_plan(trusted, proposals, (SAT, SAT, ABSENT, WRONG, WRONG))
    assert "change_kind" not in plan["edits"][0]
    with pytest.raises(ValidationError, match="change_kind_binding_ambiguous"):
        validate(plan, gate_for(trusted))


def test_each_global_kind_alone_is_allowed_at_whole_image_scope() -> None:
    trusted = ledger()
    plan = make_plan(
        trusted,
        {3: EditProposal("whole_image", "scene", None, "Make it twilight.")},
        (SAT, SAT, ABSENT, WRONG, SAT),
    )
    assert plan["edits"][0]["change_kind"] == "lighting_or_time"
    assert validate(plan, gate_for(trusted)).edits


def test_a_whole_image_permission_is_not_a_target_permission_and_back() -> None:
    trusted = ledger(fox="style")
    proposals = fox_edit()
    reviewed = make_plan(trusted, proposals, (WRONG, SAT, ABSENT, SAT, SAT))
    judged = [
        item for item in trusted.requirements if item.id not in trusted.negative_carrier_ids()
    ]
    forged = forged_existing_edit_plan(
        reviewed,
        requirement_id=judged[0].id,
        proposal=proposals[0],
        change_kind="style",
    )
    only_whole = {(ChangeKind.STYLE, W)}
    with pytest.raises(ValidationError, match="change_kind_scope_not_permitted"):
        validate(forged, gate_for(trusted, requested=only_whole, ceiling=only_whole))
    trusted = ledger()
    plan = make_plan(
        trusted,
        {3: EditProposal("whole_image", "scene", None, "Make it twilight.")},
        (SAT, SAT, ABSENT, WRONG, SAT),
    )
    only_target = {(ChangeKind.LIGHTING_OR_TIME, T)} if False else {(ChangeKind.ATTRIBUTE, T)}
    with pytest.raises(ValidationError, match="change_kind_above_ceiling"):
        validate(plan, gate_for(trusted, requested=only_target, ceiling=only_target))


def test_a_violated_negative_requirement_authorises_no_kind() -> None:
    trusted = ledger(hat="object_remove")
    proposals = {
        2: EditProposal(
            "existing_object",
            "hat",
            EditOperationKind.REMOVE,
            "Remove it.",
            selection=RegionSelection.ONE,
        )
    }
    reviewed = make_plan(trusted, proposals, (SAT, SAT, WRONG, SAT, SAT))
    judged = [
        item for item in trusted.requirements if item.id not in trusted.negative_carrier_ids()
    ]
    forged = forged_existing_edit_plan(
        reviewed,
        requirement_id=judged[2].id,
        proposal=proposals[2],
        change_kind="object_remove",
    )
    with pytest.raises(ValidationError, match="change_kind_not_permitted"):
        validate(forged, gate_for(trusted))


def test_an_obeyed_negative_requirement_does_not_block_a_positive_attribute_edit() -> None:
    # Decision 514, the obeyed "no X": "no hat" is satisfied (nothing to edit), the fox edit
    # binds only the positive requirement, so the gate and the validator allow it.
    trusted = ledger()
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    assert [edit["change_kind"] for edit in plan["edits"]] == ["attribute"]
    validated = validate(plan, gate_for(trusted))
    assert [edit.change_kind for edit in validated.edits] == [ChangeKind.ATTRIBUTE]


def test_without_a_gate_the_validator_keeps_its_flag_only_behaviour() -> None:
    trusted = ledger(fox=None)
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    assert validate(plan, None).edits


def test_the_gate_is_left_out_of_a_context_dump_while_absent() -> None:
    context = AuditPlanValidationContext(original_prompt=PROMPT, policy=CorrectionPolicy())
    assert "change_kind_gate" not in context.model_dump(mode="json")


def test_the_model_facing_plan_schema_never_offers_the_edit_kind() -> None:
    # The application stamps the kind from the ledger; the model-facing schema stays as it was.
    assert "change_kind" not in json.dumps(AuditPlan.model_json_schema())


def _invocation(root: Path, trusted: RequirementLedger, ceiling: Any) -> AuditInvocation:
    request, source = request_and_source(root, "change-kind")
    request = request.model_copy(
        update={
            "original_prompt": PROMPT,
            "policy": CorrectionPolicy(max_extra_vlm_calls=0, change_kinds=()),
        }
    )
    return AuditInvocation(
        request=request,
        source_image=source,
        trusted_requirement_ledger=trusted,
        change_kind_ceiling=ceiling,
    )


def test_the_invocation_builds_the_gate_from_ledger_policy_and_ceiling(project_tmp: Path) -> None:
    trusted = ledger()
    ceiling = grants_from_pairs(legacy_pairs(pose=False, layout=False, global_edit=False))
    invocation = _invocation(project_tmp, trusted, ceiling)
    gate = invocation.change_kind_gate()
    assert gate is not None
    assert gate.ceiling == ceiling
    # A wire 0.5 policy carries no kinds: the flag-implied set is requested.
    assert {item.pair for item in gate.requested} == legacy_pairs(
        pose=False, layout=False, global_edit=False
    )
    assert gate.requirement_kinds == {item.id: item.change_kind for item in trusted.requirements}
    assert gate.negative_requirement_ids == {by_text(trusted)["no hat"].id}
    assert invocation.validation_context().change_kind_gate == gate


def test_an_invocation_with_the_named_opt_out_builds_no_gate(project_tmp: Path) -> None:
    invocation = _invocation(project_tmp, ledger(), UNGATED_CHANGE_KINDS)
    assert invocation.change_kind_gate() is None
    assert invocation.validation_context().change_kind_gate is None


@pytest.mark.parametrize("bad", [None, (), [], "pose", ("pose",), 5, frozenset(), object()])
def test_an_invocation_refuses_a_ceiling_that_is_neither_grants_nor_the_opt_out(
    project_tmp: Path, bad: Any
) -> None:
    # Finding 2: the gate cannot be switched off by passing None or anything that is not a
    # tuple of grants; an empty tuple is a ceiling that permits nothing, not an opt-out.
    if bad == ():
        invocation = _invocation(project_tmp, ledger(), bad)
        gate = invocation.change_kind_gate()
        assert gate is not None and gate.ceiling == ()
        return
    with pytest.raises(TypeError, match="change_kind_ceiling"):
        _invocation(project_tmp, ledger(), bad)


def test_an_invocation_cannot_be_built_without_naming_the_ceiling(project_tmp: Path) -> None:
    request, source = request_and_source(project_tmp, "change-kind")
    with pytest.raises(TypeError, match="change_kind_ceiling"):
        AuditInvocation(request=request, source_image=source)  # type: ignore[call-arg]


def test_a_request_narrower_than_the_ceiling_refuses_what_it_did_not_ask_for(
    project_tmp: Path,
) -> None:
    # Finding 3: the gate's "requested" side is the request policy, never the ceiling. The
    # ceiling allows an age or gender change; this request (flags off, no kinds) did not ask.
    trusted = ledger(fox="age_or_gender")
    invocation = _invocation(project_tmp, trusted, grants_from_pairs(EVERYTHING))
    gate = invocation.change_kind_gate()
    assert gate is not None
    assert {item.pair for item in gate.requested} < {item.pair for item in gate.ceiling}
    plan = make_plan(trusted, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    with pytest.raises(ValidationError, match="change_kind_not_permitted"):
        AuditPlan.validate_payload(plan, context=invocation.validation_context())
    # The same ceiling lets an edit the request did ask for through.
    allowed = ledger()
    permitted = make_plan(allowed, fox_edit(), (WRONG, SAT, ABSENT, SAT, SAT))
    invocation = _invocation(project_tmp, allowed, grants_from_pairs(EVERYTHING))
    assert AuditPlan.validate_payload(permitted, context=invocation.validation_context()).edits


def test_a_gated_invocation_without_a_ledger_authorises_no_edit(project_tmp: Path) -> None:
    trusted = ledger()
    invocation = _invocation(project_tmp, trusted, grants_from_pairs(EVERYTHING))
    bare = AuditInvocation(
        request=invocation.request,
        source_image=invocation.source_image,
        change_kind_ceiling=grants_from_pairs(EVERYTHING),
    )
    gate = bare.change_kind_gate()
    assert gate is not None and not gate.requirement_kinds
    assert not gate.decide(
        edit_kind=ChangeKind.ATTRIBUTE, scope=T, requirement_ids=(trusted.requirements[0].id,)
    ).allowed


def _audit_invocation_calls(path: Path) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "AuditInvocation")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "AuditInvocation")
        )
    ]


# The only module outside tests that may build an invocation without a deployment profile.
UNGATED_BUILDERS = {"evaluation_cases.py"}


def test_every_audit_invocation_builder_names_its_deployment_ceiling() -> None:
    # Finding 2: every module that builds an invocation (all of src and scripts) passes the
    # ceiling by keyword, never None and never through ``**``; only the Sprint 4 evaluation
    # harness may pass the named opt-out.
    sources = [*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]
    built = 0
    for path in sources:
        calls = _audit_invocation_calls(path)
        built += len(calls)
        for call in calls:
            where = f"{path.name}:{call.lineno}"
            keywords = {keyword.arg: keyword.value for keyword in call.keywords}
            assert None not in keywords, where
            assert "change_kind_ceiling" in keywords, where
            value = keywords["change_kind_ceiling"]
            assert not (isinstance(value, ast.Constant) and value.value is None), where
            opt_out = isinstance(value, ast.Name) and value.id == "UNGATED_CHANGE_KINDS"
            assert not opt_out or path.name in UNGATED_BUILDERS, where
    assert built >= 6


def test_the_named_opt_out_is_used_only_by_the_allowed_builders() -> None:
    users = {
        path.name
        for path in [*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]
        if "UNGATED_CHANGE_KINDS" in path.read_text(encoding="utf-8")
    }
    assert users == {"audit_service.py", *UNGATED_BUILDERS}

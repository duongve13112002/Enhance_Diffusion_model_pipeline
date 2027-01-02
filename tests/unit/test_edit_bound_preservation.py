"""CPU evidence for source-bound preservation, exclusions, and removed subjects."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from out_of_region_fixtures import TwoRegionSam
from pydantic import ValidationError

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    ObservationType,
    Recommendation,
    RequirementKind,
    RequirementStatus,
)
from image_correction.correction_pipeline import _request_binding_problem
from image_correction.editor_contracts import ReferenceSupport
from image_correction.editor_projection import preservation_bindings
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.flux_reference_prompt import compile_flux_reference_instruction
from image_correction.observation_audit import (
    _BOUND_CONSTRAINT_ANSWERS,
    _NEGATIVE_ANSWERS,
    _POSITIVE_ANSWERS,
    BOUND_CONSTRAINT_EDIT_REVISION,
    REFERENCE_AMBIGUOUS_ANSWER,
    REFERENCE_REGION_EDIT_REVISION,
    AttestedViolation,
    AuditComparisonReference,
    EditProposal,
    ObservationAuditError,
    apply_attested_violations,
    assemble_audit_plan,
    observation_schema,
    parse_edit_proposals,
    parse_observations,
    removable_negative,
    render_edit_prompt,
    violated_indices,
)
from image_correction.observation_verify import (
    ObservationVerifyError,
    assemble_verification_payload,
)
from image_correction.requirement_ledger import (
    CoverageVerdict,
    PlannerWireRevision,
    RequirementLedger,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import PlannerProviderKind
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.user_supplied_references import UserSuppliedReference
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_out_of_region_pipeline import run
from tests.unit.test_planner_v16_binding import _on_wire, preserve, reply, row
from tests.unit.test_requirement_planner import ScriptedProvider, invocation
from tests.unit.test_support_assembly import (
    _approved,
    _capabilities,
    _png,
    _request,
    _selector_preview_settings,
)

CASES = (
    (
        "Paint the bicycle blue, keep its shape, leave its wheels unchanged, "
        "retain the lantern, no sparks.",
        "Paint the bicycle blue",
        "bicycle",
        "wheels",
        "leave its wheels unchanged",
        "lantern",
        "retain the lantern",
        "sparks",
        "no sparks",
        "keep its shape",
    ),
    (
        "Đổi ghế thành màu xanh, giữ kiểu dáng, giữ chân gỗ, để nguyên cửa sổ, không có nến.",
        "Đổi ghế thành màu xanh",
        "ghế",
        "chân gỗ",
        "giữ chân gỗ",
        "cửa sổ",
        "để nguyên cửa sổ",
        "nến",
        "không có nến",
        "giữ kiểu dáng",
    ),
)


def _body(case: tuple[str, ...]) -> dict[str, Any]:
    (
        _,
        change,
        target,
        component,
        keep_component,
        other,
        keep_other,
        forbidden,
        exclusion,
        keep_shape,
    ) = case
    return reply(
        row(target, "entity", "retained"),
        row(change, "attribute", depends_on=[0], negative_target="none"),
        row(component, "entity", "retained"),
        preserve(keep_component, 2),
        row(other, "entity", "retained"),
        preserve(keep_other, 4),
        row(forbidden, "entity"),
        row(exclusion, "negative", "negative", depends_on=[6], negative_target=6),
        preserve(keep_shape, 0),
    )


async def _ledger(case: tuple[str, ...], wire: PlannerWireRevision) -> RequirementLedger:
    transport = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(_on_wire(_body(case), wire), ensure_ascii=False)]
    )
    service = make_requirement_planner_service(
        qwen=transport,
        wire_revision=wire,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=1,
    )
    work = invocation(raw=case[0]).model_copy(update={"edit_instruction": True})
    result = await service.plan(work)
    assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED, result.ledger.diagnostics
    return result.ledger


def _observations(
    ledger: RequirementLedger,
    *,
    change: str,
    unconfirmed: tuple[str, str] | None = None,
) -> dict[str, Any]:
    schema = observation_schema(ledger, not_applicable_kinds=(), reference_comparison=True)
    replies: dict[str, Any] = {}
    for index, item in enumerate(ledger.requirements):
        key = f"r{index}"
        if key not in schema["properties"]:
            continue
        properties = schema["properties"][key]["properties"]
        answer = properties["answer"]["enum"][0]
        if item.text == change:
            answer = "no - shown but different"
        if unconfirmed is not None and item.text == unconfirmed[0]:
            answer = unconfirmed[1]
        replies[key] = {
            "requirement": properties["requirement"]["const"],
            "evidence": "The CPU observation double reports the fixture state.",
            "answer": answer,
        }
    return replies


_VISIBLE_SOURCE_ANSWERS = {
    "yes - clearly shown": RequirementStatus.SATISFIED,
    "no - shown but different": RequirementStatus.VIOLATED,
    REFERENCE_AMBIGUOUS_ANSWER: RequirementStatus.UNVERIFIABLE,
}
_SOURCE_ANSWERS = sorted(
    {
        *_POSITIVE_ANSWERS,
        *_NEGATIVE_ANSWERS,
        *_BOUND_CONSTRAINT_ANSWERS,
        REFERENCE_AMBIGUOUS_ANSWER,
    }
)


@pytest.mark.parametrize("answer", _SOURCE_ANSWERS)
@pytest.mark.parametrize("with_box", [False, True])
@given(
    left=st.integers(0, 499),
    top=st.integers(0, 499),
    right=st.integers(500, 999),
    bottom=st.integers(500, 999),
)
@pytest.mark.asyncio
async def test_source_localization_uses_visible_answer_meaning(
    answer: str, with_box: bool, left: int, top: int, right: int, bottom: int
) -> None:
    case = CASES[0]
    ledger = await _ledger(case, "v16")
    rows = _observations(ledger, change=case[1])
    target_index = next(i for i, row in enumerate(ledger.requirements) if row.text == case[2])
    target_key = f"r{target_index}"
    schema = observation_schema(ledger, not_applicable_kinds=(), reference_comparison=True)
    change_index = next(i for i, row in enumerate(ledger.requirements) if row.text == case[1])
    rows[f"r{change_index}"]["constraint_compatibility"] = "compatible"
    box = [coordinate / 1000 for coordinate in (left, top, right, bottom)] if with_box else []
    rows[target_key].update(
        answer=answer,
        source_selection="one" if with_box else "uncertain",
        source_concept="bicycle" if with_box else "",
        source_selector_box_xyxy_norm=box,
    )
    allowed = schema["properties"][target_key]["properties"]["answer"]["enum"]
    if answer not in allowed or (with_box and answer not in _VISIBLE_SOURCE_ANSWERS):
        expected = "not allowed for this kind" if answer not in allowed else "visible source target"
        with pytest.raises(ObservationAuditError, match=expected):
            parse_observations(ledger, rows, not_applicable_kinds=(), reference_comparison=True)
        return

    verdicts = parse_observations(ledger, rows, not_applicable_kinds=(), reference_comparison=True)
    verdict = verdicts[target_index]
    assert verdict.source_target is not None
    assert verdict.source_target.box == (tuple(box) if with_box else None)
    assert verdict.reference_ambiguous is (answer == REFERENCE_AMBIGUOUS_ANSWER)
    if answer in _VISIBLE_SOURCE_ANSWERS:
        assert verdict.observation_type is ObservationType.VISIBLE
        assert verdict.status is _VISIBLE_SOURCE_ANSWERS[answer]
    if answer == "no - shown but different":
        policy = _request().policy
        proposals = (
            {target_index: EditProposal("already_ok", case[2], None, "The bicycle is fine.")}
            if with_box
            else {}
        )
        plan = AuditPlan.validate_payload(
            assemble_audit_plan(
                ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy
            ),
            context=AuditPlanValidationContext(original_prompt=case[0], policy=policy),
        )
        assert plan.requirements[target_index].status is RequirementStatus.VIOLATED
        assert plan.recommendation is Recommendation.REVIEW
        result = reconcile_audit_plan(ledger, plan, reference_comparison=True)
        assert not result.edit_authorized


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES, ids=["english-bicycle", "vietnamese-chair"])
@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize(
    ("participant_answer", "property_conflict"),
    [
        (None, False),
        ("no - missing", False),
        ("cannot tell - hidden", False),
        (REFERENCE_AMBIGUOUS_ANSWER, False),
        (None, True),
    ],
    ids=["visible", "missing", "hidden", "ambiguous", "conflict"],
)
async def test_scoped_attribute_dispatch_keeps_bound_preservation(
    case: tuple[str, ...],
    wire: PlannerWireRevision,
    participant_answer: str | None,
    property_conflict: bool,
) -> None:
    if property_conflict:
        constraint = "keep its color" if case is CASES[0] else "giữ màu gốc"
        case = (case[0].replace(case[-1], constraint), *case[1:-1], constraint)
    raw, change, target, component, keep_component, other, keep_other, _, exclusion, keep_shape = (
        case
    )
    ledger = await _ledger(case, wire)
    lookup = {item.text: index for index, item in enumerate(ledger.requirements)}
    target_id = ledger.requirements[lookup[target]].id
    change_id = ledger.requirements[lookup[change]].id
    for text in (keep_component, keep_other):
        item = ledger.requirements[lookup[text]]
        assert item.negative_target == "predicate"
        assert not removable_negative(item)
    assert removable_negative(ledger.requirements[lookup[exclusion]])
    participant_visible = participant_answer is None
    reply_rows = _observations(
        ledger,
        change=change,
        unconfirmed=None if participant_answer is None else (component, participant_answer),
    )
    concept = "bike" if target == CASES[0][2] else "chair"
    reply_rows[f"r{lookup[target]}"].update(
        source_concept=concept,
        source_selection="one",
        source_selector_box_xyxy_norm=[0, 0, 0.5, 0.5],
    )
    change_row = reply_rows[f"r{lookup[change]}"]
    change_row["constraint_compatibility"] = "conflict" if property_conflict else "compatible"
    verdicts = parse_observations(
        ledger, reply_rows, not_applicable_kinds=(), reference_comparison=True
    )
    original_compatibility = verdicts[lookup[change]].compatible_change
    assert (original_compatibility is not None) is (not property_conflict)
    prior = apply_attested_violations(
        ledger, verdicts, (AttestedViolation(change_id, "test-verifier", "direct"),)
    )
    assert prior[lookup[change]].compatible_change == original_compatibility
    assert prior[lookup[target]].source_target is not None
    invalidated = apply_attested_violations(
        ledger, verdicts, (AttestedViolation(target_id, "test-verifier", "direct"),)
    )
    assert invalidated[lookup[target]].source_target is None
    if wire == "v16":
        verdicts = prior
    assert verdicts[lookup[keep_component]].status is (
        RequirementStatus.SATISFIED if participant_visible else RequirementStatus.UNVERIFIABLE
    )
    base = _request(capabilities=_capabilities(references=ReferenceSupport.MULTIPLE))
    samples = tuple(
        UserSuppliedReference(hashlib.sha256(data).hexdigest(), "image/png", subject, data)
        for subject, color in (("first sample", (15, 30, 80)), ("second sample", (50, 80, 90)))
        for data in (_png(color),)
    )
    interesting = violated_indices(verdicts)
    prompt, _ = render_edit_prompt(
        ledger=ledger,
        verdicts=verdicts,
        violated_indices=interesting,
        original_prompt=raw,
        policy=base.policy,
        comparisons=tuple(
            AuditComparisonReference(
                ImageManifestEntry(f"REFERENCE:r{i}", f"r{i}", sample.sha256, 8, 8),
                sample.subject,
            )
            for i, sample in enumerate(samples)
        ),
        source=ImageManifestEntry(
            label="SOURCE",
            image_id="source-1",
            sha256=hashlib.sha256(base.source_bytes).hexdigest(),
            width=8,
            height=8,
        ),
    )
    rendered = json.loads(prompt.user_text)
    assert rendered["protocol_revision"] == REFERENCE_REGION_EDIT_REVISION
    assert rendered["base_protocol_revision"] == BOUND_CONSTRAINT_EDIT_REVISION
    assert rendered["observed_targets"][target_id]["source_concept"] == concept
    assert rendered["bound_constraints"][0]["depends_on"] == [target_id]
    assert keep_shape in rendered["bound_constraints"][0]["requirement"]
    assert "conflicts with an explicit constraint on the same property" in prompt.system_text
    proposals = parse_edit_proposals(
        ledger,
        {
            f"r{index}": {
                "requirement": ledger.requirements[index].text,
                "instruction": "Apply the requested color to this existing subject only.",
                "action": "existing_object:attribute" if index == lookup[change] else "needs_human",
                "target": target if index == lookup[change] else component,
                **(
                    {
                        "target_requirement_id": target_id,
                        "selection": "one",
                        "source_concept": concept,
                        "source_selector_box_xyxy_norm": [0, 0, 0.5, 0.5],
                    }
                    if index == lookup[change]
                    else {}
                ),
            }
            for index in interesting
        },
        interesting,
        base.policy,
        reference_comparison=True,
    )
    if participant_visible and not property_conflict:
        idx = lookup[change]
        original = proposals[idx]
        # A valid mask and action for the distractor must never reach SAM or the editor.
        for wrong in (
            replace(original, source_concept="lantern"),
            replace(original, source_selector_box=(0.5, 0.5, 1.0, 1.0)),
            replace(original, source_concept="lantern", source_selector_box=(0.5, 0.5, 1.0, 1.0)),
        ):
            codes: list[str] = []
            refused = assemble_audit_plan(
                ledger=ledger,
                verdicts=verdicts,
                proposals={**proposals, idx: wrong},
                policy=base.policy,
                review_codes=codes,
            )
            assert "attribute_grounding_mismatch" in codes
            assert not refused["edits"] and not refused["regions"]
        proof = verdicts[idx].compatible_change
        assert proof is not None
        for stale in (
            replace(proof, target_id=ledger.requirements[lookup[other]].id),
            replace(proof, constraint_ids=()),
            replace(proof, change_id=target_id),
        ):
            changed = list(verdicts)
            changed[idx] = replace(changed[idx], compatible_change=stale)
            refused = assemble_audit_plan(
                ledger=ledger, verdicts=tuple(changed), proposals=proposals, policy=base.policy
            )
            assert not refused["edits"] and not refused["regions"]
        for state in ("uncertain", None):
            changed = list(verdicts)
            if state is None:
                changed[idx] = replace(changed[idx], compatible_change=None)
            else:
                changed = list(
                    parse_observations(
                        ledger,
                        {
                            **reply_rows,
                            f"r{idx}": {**change_row, "constraint_compatibility": state},
                        },
                        not_applicable_kinds=(),
                        reference_comparison=True,
                    )
                )
            refused = assemble_audit_plan(
                ledger=ledger, verdicts=tuple(changed), proposals=proposals, policy=base.policy
            )
            assert not refused["edits"] and not refused["regions"]
    payload = assemble_audit_plan(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=base.policy
    )
    plan = AuditPlan.validate_payload(
        payload, context=AuditPlanValidationContext(original_prompt=raw, policy=base.policy)
    )
    reconciliation = reconcile_audit_plan(ledger, plan, reference_comparison=True)
    expected_dispatch = participant_visible and not property_conflict
    assert reconciliation.edit_authorized is expected_dispatch
    assert plan.recommendation is (
        Recommendation.EDIT if expected_dispatch else Recommendation.REVIEW
    )
    if expected_dispatch:
        inferred = plan.model_copy(
            update={
                "requirements": tuple(
                    item.model_copy(update={"observation_type": ObservationType.INFERRED_RELATION})
                    if item.text == component
                    else item
                    for item in plan.requirements
                )
            }
        )
        assert (
            "predicate_participant_missing"
            in reconcile_audit_plan(ledger, inferred, reference_comparison=True).reason_codes
        )
    digest = canonical_plan_sha256(plan)
    provenance = base.reviewed_plan.provenance.model_copy(
        update={"plan_sha256": digest, "prompt_sha256": hashlib.sha256(raw.encode()).hexdigest()}
    )
    assert base.evidence is not None
    request = replace(
        base,
        support_preview_settings=_selector_preview_settings(),
        reviewed_plan=ReviewedPlanReplay(plan=plan, provenance=provenance),
        evidence=replace(base.evidence, plan_sha256=digest),
        user_references=samples,
    )
    sam = TwoRegionSam({item.id: (0, 0, 4, 4) for item in plan.regions})
    if expected_dispatch:
        request = _approved(request, sam, candidate_id=f"candidate-{plan.regions[0].id}")
    statuses = {
        item.id: item.status.value if item.id != change_id else RequirementStatus.SATISFIED.value
        for item in plan.requirements
    }
    result, seen = run(request, sam, statuses)
    if not expected_dispatch:
        assert not seen.editor_requests
        assert sam.calls == 0
        return
    assert len(seen.editor_requests) == sam.calls == 1, (
        result.reason_codes,
        seen.binding.work.support_status,
        seen.binding.work.support_reason_code,
    )
    (sent,) = seen.editor_requests
    assert sent.source.descriptor.sha256 == base.reviewed_plan.provenance.source_sha256
    assert sent.plan_sha256 == digest
    assert tuple(item.image.descriptor.sha256 for item in sent.references) == tuple(
        item.sha256 for item in samples
    )
    compiled = compile_flux_reference_instruction(sent)
    assert compiled.index("first sample") < compiled.index("second sample")
    assert f"\n- {target}\n" not in compiled
    assert f"Keep the same subject and placement: {target}." in compiled
    assert tuple(sent.edits[0].requirement_ids) == (change_id,)
    goals = {item.text for item in sent.preservation}
    assert target not in goals
    assert {component, other} <= goals
    binding = next(item for item in sent.requirements if item.requirement_id == target_id)
    assert "Apply only the requested attribute change." in binding.text
    assert keep_component in {item.text for item in sent.requirements}
    all_goals, by_text = preservation_bindings(plan.edits)
    assert by_text[target] in seen.visual_kwargs[0]["withheld_preservation_ids"]
    tampered = sent.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(update={"text": target}) if item == binding else item
                for item in sent.requirements
            )
        }
    )
    assert (
        _request_binding_problem(seen.binding.work, tampered)
        == "edit_request_requirement_text_mismatch"
    )
    unconditional_keep = next(item for item in all_goals if item.text == target)
    tampered = sent.model_copy(update={"preservation": (*sent.preservation, unconditional_keep)})
    assert (
        _request_binding_problem(seen.binding.work, tampered)
        == "edit_request_preservation_mismatch"
    )


@given(entity_target=st.sampled_from((0, 2, 4, 6)))
def test_typed_preservation_cannot_lower_to_an_entity_exclusion(entity_target: int) -> None:
    body = _body(CASES[0])
    preservation = body["requirements"][3]
    preservation.update(negative_target=entity_target, depends_on=[entity_target])
    with pytest.raises(ValidationError, match="negative_target"):
        RequirementPlannerPayload.model_validate(body)


def test_constraint_reply_needs_the_exact_participant_not_a_same_named_subject() -> None:
    requirements = (
        ("subject-a", "lily", True, True, RequirementKind.ENTITY),
        ("subject-b", "lily", True, True, RequirementKind.ENTITY),
        ("preserve-petal", "Leave its petals intact.", True, True, RequirementKind.NEGATIVE),
        ("exclude-deer", "No deer grazing on the lilies.", True, True, RequirementKind.NEGATIVE),
        ("exclude-nets", "The nets must be absent.", True, True, RequirementKind.NEGATIVE),
    )
    evidence = "The verifier double reports its fixture observation."
    replies = {
        f"r{index}": {"requirement": row[1], "answer": answer, "evidence": evidence}
        for index, (row, answer) in enumerate(
            zip(
                requirements,
                (
                    "no - missing",
                    "yes - clearly shown",
                    "yes - constraint respected",
                    "no - constraint violated",
                    "yes - forbidden item absent",
                ),
                strict=True,
            )
        )
    }
    replies["other"] = {"answer": "no other damage", "evidence": evidence}
    constraints = {"preserve-petal": ("subject-a",), "exclude-deer": ("subject-b",)}
    output = assemble_verification_payload(
        replies, requirements=requirements, preservation_goals=(), bound_constraints=constraints
    )
    assert output["recommendation"] == "reject"
    assert [row["status"] for row in output["checks"][2:]] == [
        "unverifiable",
        "violated",
        "satisfied",
    ]
    replies["r2"]["answer"] = "yes - forbidden item absent"
    with pytest.raises(ObservationVerifyError):
        assemble_verification_payload(
            replies, requirements=requirements, preservation_goals=(), bound_constraints=constraints
        )

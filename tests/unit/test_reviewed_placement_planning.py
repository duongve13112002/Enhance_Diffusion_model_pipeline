"""F4 proposal-only planning using labeled scripted Qwen transport doubles.

No model, service, SAM or editor executes. These tests prove data and refusal paths.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import AuditPlan, Recommendation
from image_correction.audit_service import AuditExecution
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.immutables import deep_thaw
from image_correction.observation_audit import (
    PlacementCode,
    PlacementLimits,
    parse_placement_reply,
    placement_groups,
    placement_proposal_groups,
    validate_placement,
)
from tests.unit import test_missing_object_placement as fixture
from tests.unit.test_observation_audit import ScriptedTransport


@pytest.fixture
def project_tmp(tmp_path: Path) -> Path:
    return tmp_path


def test_review_required_proposal_is_data_and_receipt_binds_stopped_plan(project_tmp: Path) -> None:
    transport = ScriptedTransport([*fixture._scripted_cat_calls(), json.dumps(fixture.cat_reply())])
    invocation = fixture._invocation(
        project_tmp, fixture.approved(placement_approval="review_required")
    )
    execution: AuditExecution = fixture._service(project_tmp, transport, fixture.LIMITS).audit(
        invocation
    )

    assert len(transport.calls) == 3
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.plan.edits == ()
    assert invocation.request.policy.placement_approval == "review_required"
    assert execution.review_reason_codes == (PlacementCode.NOT_PERMITTED.value,)
    evidence = execution.placement_proposal
    assert evidence is not None
    assert deep_thaw(evidence.placement_reply_payloads) == [fixture.cat_reply()]
    assert evidence.verdicts[2].status.value == "violated"
    assert evidence.proposals[2].target == "cat"
    candidate = deep_thaw(evidence.candidate_plan_payload)
    assert candidate["recommendation"] == "edit"
    assert [edit["operation"] for edit in candidate["edits"]] == ["add"]
    assert candidate["requirements"][-1]["text"] == "no dog"
    assert execution.qwen_live_receipt is not None
    assert execution.qwen_live_receipt.plan_sha256 == canonical_plan_sha256(execution.plan)
    with pytest.raises(ValidationError):
        AuditPlan.validate_payload(candidate, context=invocation.validation_context())
    with pytest.raises(TypeError):
        evidence.candidate_plan_payload["recommendation"] = "unchanged"  # type: ignore[index]
    with pytest.raises(TypeError):
        evidence.placement_reply_payloads[0]["object"] = "dog"  # type: ignore[index]
    for call in transport.calls:
        images = [
            item
            for message in call["messages"]
            if isinstance(message["content"], list)
            for item in message["content"]
            if item["type"] == "image_url"
        ]
        assert len(images) == 1


def test_proposal_group_entrypoint_does_not_relax_executable_grouping() -> None:
    ledger, verdicts, proposals = fixture.cat_case()
    arguments: dict[str, Any] = {
        "ledger": ledger,
        "verdicts": verdicts,
        "proposals": proposals,
        "policy": fixture.approved(placement_approval="review_required"),
        "limits": fixture.LIMITS,
    }
    executable = placement_groups(**arguments)
    proposed = placement_proposal_groups(**arguments)
    assert not executable.groups
    assert executable.failures == {2: PlacementCode.NOT_PERMITTED}
    assert len(proposed.groups) == 1
    assert not proposed.failures


@pytest.mark.parametrize("reason", ["unbound", "unconfigured", "unverifiable"])
def test_refused_eligibility_never_spends_a_placement_call(project_tmp: Path, reason: str) -> None:
    replies = fixture._scripted_cat_calls(target="dog" if reason == "unbound" else "cat")
    if reason == "unverifiable":
        observed = json.loads(replies[0])
        observed["r0"]["answer"] = "cannot tell - hidden"
        replies[0] = json.dumps(observed)
    transport = ScriptedTransport(replies)
    execution = fixture._service(
        project_tmp, transport, None if reason == "unconfigured" else fixture.LIMITS
    ).audit(
        fixture._invocation(project_tmp, fixture.approved(placement_approval="review_required"))
    )
    assert len(transport.calls) == 2
    assert execution.placement_proposal is None
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert not execution.plan.edits


@pytest.mark.parametrize(
    "patch,code",
    [
        ({"status": "unresolved"}, PlacementCode.UNRESOLVED),
        ({"new_boxes": [[600, 550, 600, 800]]}, PlacementCode.BOX_INVALID),
        ({"forbidden_conflict": "n0"}, PlacementCode.CONFLICTS_WITH_NEGATION),
        ({"keep": {"k0": {"item": "a bench", "boxes": []}}}, PlacementCode.KEEP_EVIDENCE_MISSING),
    ],
)
def test_invalid_placement_never_emits_proposal(
    project_tmp: Path, patch: dict[str, Any], code: PlacementCode
) -> None:
    transport = ScriptedTransport(
        [*fixture._scripted_cat_calls(), json.dumps(fixture.cat_reply(**patch))]
    )
    execution = fixture._service(project_tmp, transport, fixture.LIMITS).audit(
        fixture._invocation(project_tmp, fixture.approved(placement_approval="review_required"))
    )
    assert len(transport.calls) == 3
    assert execution.placement_proposal is None
    assert execution.review_reason_codes == (code.value,)
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert not execution.plan.edits


def test_repaired_proposal_retains_only_the_validated_wire_payload(project_tmp: Path) -> None:
    broken = fixture.cat_reply()
    del broken["scene_objects"]
    transport = ScriptedTransport(
        [
            *fixture._scripted_cat_calls(),
            json.dumps(broken),
            fixture._repair_envelope(fixture.cat_reply()),
        ]
    )
    execution = fixture._service(project_tmp, transport, fixture.LIMITS).audit(
        fixture._invocation(
            project_tmp,
            fixture.approved(placement_approval="review_required", max_extra_vlm_calls=1),
        )
    )
    assert len(transport.calls) == 4
    assert execution.placement_proposal is not None
    assert deep_thaw(execution.placement_proposal.placement_reply_payloads) == [fixture.cat_reply()]
    assert len(execution.raw_response_artifacts) == 4
    assert execution.plan.recommendation is Recommendation.REVIEW


def test_mixed_existing_edit_cannot_inherit_placement_acceptance(project_tmp: Path) -> None:
    replies = fixture._scripted_cat_calls()
    observed = json.loads(replies[0])
    observed["r0"]["answer"] = "no - shown but different"
    proposed = json.loads(replies[1])
    proposed["r0"] = {
        "requirement": "a bench",
        "instruction": "Correct the bench.",
        "scope": "existing_object",
        "target": "bench",
        "operation": "attribute",
    }
    transport = ScriptedTransport(
        [json.dumps(observed), json.dumps(proposed), json.dumps(fixture.cat_reply())]
    )
    execution = fixture._service(project_tmp, transport, fixture.LIMITS).audit(
        fixture._invocation(project_tmp, fixture.approved(placement_approval="review_required"))
    )
    assert len(transport.calls) == 3
    assert execution.placement_proposal is None
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert not execution.plan.edits


@pytest.mark.parametrize("negation", ["no cat", "no cats", "NO CAT", "no \uff43\uff41\uff54"])
def test_g5_revalidates_all_negatives_even_with_forged_empty_forbidden_indices(
    negation: str,
) -> None:
    ledger, verdicts, proposals = fixture.cat_case()
    (group,) = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        policy=fixture.approved(placement_approval="review_required"),
        limits=fixture.LIMITS,
    ).groups
    reply = parse_placement_reply(ledger, group, fixture.LIMITS, fixture.cat_reply())
    # Labeled hostile data: bypass ledger construction to isolate the revalidation boundary.
    negative = ledger.requirements[-1].model_copy(update={"text": negation})
    changed = ledger.model_copy(update={"requirements": (*ledger.requirements[:-1], negative)})
    decision = validate_placement(
        changed, replace(group, forbidden_indices=()), reply, fixture.LIMITS
    )
    assert decision.code is PlacementCode.CONFLICTS_WITH_NEGATION


@pytest.mark.parametrize("cap,accepted", [(2, False), (3, True)])
def test_three_additions_need_explicit_nondefault_cap(cap: int, accepted: bool) -> None:
    ledger = fixture.count_ledger("a intact table, three cups on the table", count="three cups")
    ledger, verdicts, proposals = fixture.count_case(ledger)
    limits: PlacementLimits = replace(fixture.LIMITS, max_added_instances=cap)
    (group,) = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        policy=fixture.approved(placement_approval="review_required"),
        limits=limits,
    ).groups
    # The strict wire parser and semantic validator both enforce the configured cap.
    reply = fixture.count_reply(
        required_total=3,
        visible_count=0,
        existing_boxes=[],
        new_boxes=[[100, 480, 200, 580], [400, 480, 500, 580], [700, 480, 800, 580]],
    )
    if not accepted:
        with pytest.raises(ValidationError):
            parse_placement_reply(ledger, group, limits, reply)
    parsed = parse_placement_reply(ledger, group, replace(limits, max_added_instances=3), reply)
    decision = validate_placement(ledger, group, parsed, limits)
    assert (decision.code is None) is accepted
    if accepted:
        assert len(decision.new_boxes) == 3
    else:
        assert decision.code is PlacementCode.COUNT_EXCEEDS_LIMIT

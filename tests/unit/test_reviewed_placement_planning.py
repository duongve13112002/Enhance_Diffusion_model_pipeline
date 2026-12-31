"""F4 proposal-only planning using labeled scripted Qwen transport doubles.

No model, service, SAM or editor executes. These tests prove data and refusal paths.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import AuditPlan, Recommendation
from image_correction.audit_service import AuditExecution
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.immutables import deep_thaw
from image_correction.observation_audit import (
    PlacementCode,
    PlacementGroup,
    PlacementLimits,
    PlacementSession,
    _bind_group,
    parse_placement_reply,
    placement_groups,
    placement_proposal_groups,
    validate_placement,
)
from image_correction.requirement_ledger import RequirementLedger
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


@pytest.mark.parametrize(
    ("conflict", "reason"),
    [
        ("none", PlacementCode.NOT_PERMITTED),
        ("n0", PlacementCode.CONFLICTS_WITH_NEGATION),
    ],
    ids=["clear-proposal", "reported-conflict"],
)
def test_placement_uses_the_model_label_and_checks_the_reported_conflict(
    project_tmp: Path, conflict: str, reason: PlacementCode
) -> None:
    # tasks/archive/closed-20261231/R3_AUDIT_FIX_A2_TASK.md:163-164,185, decision 630: the model
    # supplies label and conflict.
    transport = ScriptedTransport(
        [
            *fixture._scripted_cat_calls(target="dog"),
            json.dumps(fixture.cat_reply(object="dog", forbidden_conflict=conflict)),
        ]
    )
    execution = fixture._service(project_tmp, transport, fixture.LIMITS).audit(
        fixture._invocation(project_tmp, fixture.approved(placement_approval="review_required"))
    )
    assert execution.review_reason_codes == (reason.value,)
    if conflict == "n0":
        assert execution.placement_proposal is None
    else:
        assert execution.placement_proposal is not None
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert not execution.plan.edits
    assert len(transport.calls) == 3


@pytest.mark.parametrize("indices", [(), (4,)], ids=["empty", "out-of-range"])
def test_unbound_placement_requirement_indices_are_refused(indices: tuple[int, ...]) -> None:
    ledger, _, _ = fixture.cat_case()
    assert _bind_group(ledger, indices, "dog") is PlacementCode.TARGET_UNBOUND
    assert not isinstance(_bind_group(ledger, (2,), "dog"), PlacementCode)


@pytest.mark.parametrize("reason", ["unconfigured", "unverifiable"])
def test_refused_eligibility_never_spends_a_placement_call(project_tmp: Path, reason: str) -> None:
    replies = fixture._scripted_cat_calls(target="cat")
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
    if reason == "unconfigured":
        assert execution.review_reason_codes == (PlacementCode.NOT_CONFIGURED.value,)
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
    from image_correction.audit_service import AuditInvocation
    from tests.support.model_ledger_fixtures import (
        audit_proposal_row,
        declare_standalone_exclusions,
    )

    prompt = "a brown bench, a cat, no dog"
    ledger = declare_standalone_exclusions(
        fixture.make_ledger(
            prompt,
            [
                ("entity", "bench"),
                ("attribute", "brown"),
                ("entity", "a cat"),
                ("negative", "no dog"),
            ],
            negation_quotes={3: "no dog"},
            participants={1: (0,)},
            change_kinds={0: "attribute", 1: "attribute", 2: "object_add", 3: "object_remove"},
        )
    )
    by_text = {row.text: (idx, row) for idx, row in enumerate(ledger.requirements)}
    _, bench_row = by_text["bench"]
    brown_idx, _ = by_text["brown"]
    cat_idx, cat_row = by_text["a cat"]
    answers = {
        "bench": ("bench", "Bench is visible.", "yes - clearly shown"),
        "brown": ("brown", "Bench is white, not brown.", "no - shown but different"),
        "a cat": ("a cat", "Cat is absent.", "no - missing"),
        "no dog": ("must NOT appear: no dog", "Dog is absent.", "yes - it is absent"),
    }
    observed = {
        f"r{idx}": {"requirement": req, "evidence": ev, "answer": ans}
        for idx, row in enumerate(ledger.requirements)
        for req, ev, ans in (answers[row.text],)
    }
    proposed = {
        f"r{brown_idx}": {
            **audit_proposal_row(
                requirement="brown",
                instruction="Make the bench brown.",
                action="existing_object:attribute",
                target="bench",
            ),
            "target_requirement_id": bench_row.id,
            "selection": "one",
        },
        f"r{cat_idx}": {
            **audit_proposal_row(
                requirement="a cat",
                instruction="Add a cat.",
                action="add_missing_object",
                target="cat",
            ),
            "target_requirement_id": cat_row.id,
        },
    }
    keep_rows = [row for row in ledger.requirements if row.text not in {"a cat", "no dog"}]
    place_reply = fixture.cat_reply(
        keep={
            f"k{pos}": {"item": row.text, "boxes": [fixture.BENCH]}
            for pos, row in enumerate(keep_rows)
        }
    )
    transport = ScriptedTransport(
        [json.dumps(observed), json.dumps(proposed), json.dumps(place_reply)]
    )
    base_inv = fixture._invocation(
        project_tmp, fixture.approved(placement_approval="review_required")
    )
    invocation = AuditInvocation(
        request=base_inv.request.model_copy(update={"original_prompt": prompt}),
        source_image=base_inv.source_image,
        change_kind_ceiling=base_inv.change_kind_ceiling,
        trusted_requirement_ledger=ledger,
    )
    execution = fixture._service(project_tmp, transport, fixture.LIMITS).audit(invocation)
    assert len(transport.calls) == 3
    assert execution.placement_proposal is None
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert not execution.plan.edits


@pytest.fixture
def placement_negative_context() -> tuple[RequirementLedger, PlacementGroup, str]:
    return placement_context(("no dog", "no fox"))


def placement_context(negatives: tuple[str, ...]) -> tuple[RequirementLedger, PlacementGroup, str]:
    prompt = ", ".join(("a bench in a park", "a cat", *negatives))
    ledger = fixture.make_ledger(
        prompt,
        [
            ("entity", "a bench"),
            ("global", "in a park"),
            ("entity", "a cat"),
            *(("negative", negative) for negative in negatives),
        ],
    )
    (group,) = placement_proposal_groups(
        ledger=ledger,
        verdicts=fixture.verdicts(
            fixture.SAT, fixture.SAT, fixture.MISSING, *(fixture.ABSENT for _ in negatives)
        ),
        proposals={2: fixture.add("cat")},
        policy=fixture.approved(placement_approval="review_required"),
        limits=fixture.LIMITS,
    ).groups
    return ledger, group, prompt


@pytest.mark.parametrize(
    ("conflict", "code"),
    [
        ("none", None),
        ("n0", PlacementCode.CONFLICTS_WITH_NEGATION),
        ("n1", PlacementCode.CONFLICTS_WITH_NEGATION),
    ],
)
def test_placement_with_intact_negative_context_uses_the_model_report(
    placement_negative_context: tuple[RequirementLedger, PlacementGroup, str],
    conflict: str,
    code: PlacementCode | None,
) -> None:
    # tasks/archive/closed-20261231/R3_AUDIT_FIX_A2_TASK.md:163-164,185, decision 630: check the
    # model's typed conflict.
    ledger, group, prompt = placement_negative_context
    assert group.forbidden_indices == (3, 4)
    reply = parse_placement_reply(
        ledger, group, fixture.LIMITS, fixture.cat_reply(forbidden_conflict=conflict)
    )
    decision = validate_placement(ledger, group, reply, fixture.LIMITS, original_prompt=prompt)
    assert decision.code is code


@pytest.mark.parametrize("indices", [(), (3,)], ids=["empty", "partial"])
def test_placement_rejects_dropped_typed_negative_context(
    placement_negative_context: tuple[RequirementLedger, PlacementGroup, str],
    indices: tuple[int, ...],
) -> None:
    ledger, group, prompt = placement_negative_context
    reply = parse_placement_reply(ledger, group, fixture.LIMITS, fixture.cat_reply())
    decision = validate_placement(
        ledger,
        replace(group, forbidden_indices=indices),
        reply,
        fixture.LIMITS,
        original_prompt=prompt,
    )
    assert decision.code is PlacementCode.RESPONSE_INVALID


@pytest.mark.parametrize("indices", [(4, 3), (3, 3), (2, 3), (3, 99), (3.0, 4)])
def test_placement_rejects_wrong_typed_negative_identity(
    placement_negative_context: tuple[RequirementLedger, PlacementGroup, str],
    indices: tuple[int, ...],
) -> None:
    ledger, group, prompt = placement_negative_context
    reply = parse_placement_reply(ledger, group, fixture.LIMITS, fixture.cat_reply())
    forged = replace(group, forbidden_indices=indices)
    decision = validate_placement(ledger, forged, reply, fixture.LIMITS, original_prompt=prompt)
    assert decision.code is PlacementCode.RESPONSE_INVALID


def test_placement_rejects_dropped_typed_keep_context(
    placement_negative_context: tuple[RequirementLedger, PlacementGroup, str],
) -> None:
    ledger, group, prompt = placement_negative_context
    reply = parse_placement_reply(ledger, group, fixture.LIMITS, fixture.cat_reply())
    forged = replace(group, keep_indices=(), visible_keep_indices=())
    decision = validate_placement(ledger, forged, reply, fixture.LIMITS, original_prompt=prompt)
    assert decision.code is PlacementCode.RESPONSE_INVALID


@pytest.mark.parametrize(
    ("visible", "code"),
    [
        ((0, 1), None),
        ((1,), None),
        ((1, 0), PlacementCode.RESPONSE_INVALID),
        ((0, 0), PlacementCode.RESPONSE_INVALID),
        ((0, 2), PlacementCode.RESPONSE_INVALID),
        ((0.0, 1), PlacementCode.RESPONSE_INVALID),
        ((0, True), PlacementCode.RESPONSE_INVALID),
    ],
)
def test_placement_requires_an_ordered_subset_for_visible_keep_context(
    visible: tuple[int, ...], code: PlacementCode | None
) -> None:
    prompt = "a bench, a tree, a cat"
    ledger = fixture.make_ledger(
        prompt, [("entity", "a bench"), ("entity", "a tree"), ("entity", "a cat")]
    )
    (group,) = placement_proposal_groups(
        ledger=ledger,
        verdicts=fixture.verdicts(fixture.SAT, fixture.SAT, fixture.MISSING),
        proposals={2: fixture.add("cat")},
        policy=fixture.approved(placement_approval="review_required"),
        limits=fixture.LIMITS,
    ).groups
    assert group.keep_indices == group.visible_keep_indices == (0, 1)
    raw = fixture.cat_reply(
        keep={
            "k0": {"item": "a bench", "boxes": [fixture.BENCH]},
            "k1": {"item": "a tree", "boxes": [[50, 50, 100, 100]]},
        }
    )
    del raw["forbidden_conflict"]
    reply = parse_placement_reply(ledger, group, fixture.LIMITS, raw)
    candidate = replace(group, visible_keep_indices=visible)
    decision = validate_placement(ledger, candidate, reply, fixture.LIMITS, original_prompt=prompt)
    assert decision.code is code


@pytest.mark.parametrize(
    "diff",
    [
        {"forbidden_conflict": None},
        {"forbidden_conflict": "n99"},
        {"forbidden_conflict": 0},
        {"extra": True},
        {},
    ],
)
def test_placement_requires_strict_forbidden_conflict_evidence(
    placement_negative_context: tuple[RequirementLedger, PlacementGroup, str],
    diff: dict[str, Any],
) -> None:
    ledger, group, _ = placement_negative_context
    raw = fixture.cat_reply(**diff)
    if not diff:
        del raw["forbidden_conflict"]
    with pytest.raises(ValidationError):
        parse_placement_reply(ledger, group, fixture.LIMITS, raw)


def test_placement_with_zero_negatives_accepts_empty_context() -> None:
    ledger, group, prompt = placement_context(())
    raw = fixture.cat_reply()
    del raw["forbidden_conflict"]
    assert group.forbidden_indices == ()
    reply = parse_placement_reply(ledger, group, fixture.LIMITS, raw)
    assert (
        validate_placement(ledger, group, reply, fixture.LIMITS, original_prompt=prompt).code
        is None
    )


def test_placement_retry_keeps_the_session_visible_and_negative_context(
    placement_negative_context: tuple[RequirementLedger, PlacementGroup, str],
) -> None:
    ledger, group, prompt = placement_negative_context
    plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=fixture.verdicts(
            fixture.SAT, fixture.SAT, fixture.MISSING, fixture.ABSENT, fixture.ABSENT
        ),
        proposals={2: fixture.add("cat")},
        policy=fixture.approved(placement_approval="review_required"),
        limits=fixture.LIMITS,
    )
    session = PlacementSession(
        ledger=ledger, plan=plan, limits=fixture.LIMITS, original_prompt=prompt
    )
    call = session.next_call()
    assert call is not None and call.groups == (group,) and group.visible_keep_indices == (0,)
    with pytest.raises(ValidationError):
        session.parse(call, fixture.cat_reply(forbidden_conflict=None))
    assert session.next_call() == call and session.calls == 0
    raw = fixture.cat_reply(keep={"k0": {"item": "a bench", "boxes": []}})
    replies = session.parse(call, raw)
    for dropped in (
        replace(group, visible_keep_indices=()),
        replace(group, forbidden_indices=(3,)),
    ):
        forged = replace(call, groups=(dropped,))
        with pytest.raises(ValueError, match="not the session's next call"):
            session.parse(forged, raw)
        with pytest.raises(ValueError, match="not the session's next call"):
            session.record(forged, replies)
    session.record(call, replies)
    assert session.outcome().review_reason_codes() == (PlacementCode.KEEP_EVIDENCE_MISSING.value,)


@given(
    st.lists(
        st.sampled_from(("犬なし", "sans renard", "không có chó", "no fox")),
        unique=True,
        max_size=4,
    ),
    st.data(),
)
def test_placement_property_admits_only_the_canonical_typed_negative_context(
    negatives: list[str], data: st.DataObject
) -> None:
    ledger, group, prompt = placement_context(tuple(negatives))
    canonical = tuple(range(3, 3 + len(negatives)))
    candidate = data.draw(
        st.one_of(st.just(canonical), st.lists(st.integers(-1, 8), max_size=5).map(tuple))
    )
    raw = fixture.cat_reply()
    if not canonical:
        del raw["forbidden_conflict"]
    reply = parse_placement_reply(ledger, group, fixture.LIMITS, raw)
    decision = validate_placement(
        ledger,
        replace(group, forbidden_indices=candidate),
        reply,
        fixture.LIMITS,
        original_prompt=prompt,
    )
    assert (decision.code is None) == (candidate == canonical)


def test_three_additions_need_no_configured_count_limit() -> None:
    prompt = "a intact table, 3 cups on the table"
    ledger, verdicts, proposals = fixture.count_case(fixture.count_ledger(prompt, count="3 cups"))
    limits: PlacementLimits = fixture.LIMITS
    (group,) = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        policy=fixture.approved(placement_approval="review_required"),
        limits=limits,
    ).groups
    reply = fixture.count_reply(
        count_value=3,
        count_span="3 cups",
        visible_count=0,
        existing_boxes=[],
        new_boxes=[[100, 480, 200, 580], [400, 480, 500, 580], [700, 480, 800, 580]],
    )
    parsed = parse_placement_reply(ledger, group, limits, reply)
    decision = validate_placement(ledger, group, parsed, limits, original_prompt=prompt)
    assert decision.code is None
    assert len(decision.new_boxes) == 3

"""Replay of the recorded laptop add jobs through the real placement binder (R-261, addrel).

The ledgers and the raw audit replies come from the recorded run (decisions 951/952; fixture
``tests/fixtures/addrel_recorded_ledgers.json``). The 2B observer wrote the host's name as the
target of every row and judged the host row ``violated``; the planner ledger and the checked
relation reading are the trusted structure. Replies for the placement call are labelled
hand-written doubles: no model was called and none of this is live evidence.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.audit_plan import RegionSelection
from image_correction.automatic_placement import (
    AutomaticPlacementError,
    _raise_refusal,
    automatic_reason_for_codes,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.language_fields import ledger_plain_noun_entities
from image_correction.observation_audit import (
    EditProposal,
    ObservationAuditError,
    ObservationType,
    ObservationVerdict,
    ObservedTarget,
    PlacementCode,
    PlacementSession,
    RequirementStatus,
    assemble_audit_plan,
    edit_schema,
    finalize_placements,
    parse_edit_proposals,
    parse_observations,
    parse_placement_reply,
    placement_proposal_groups,
    relation_hosts,
    validate_placement,
    violated_indices,
)
from image_correction.requirement_ledger import RequirementLedger
from tests.unit import test_missing_object_placement as c2

_FIXTURE = Path(__file__).resolve().parents[1].joinpath("fixtures/addrel_recorded_ledgers.json")
_LIMITS = replace(c2.LIMITS, automatic=True, ordinal_requests=True)


def _case(name: str) -> dict[str, Any]:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))[name]


def _replay(
    name: str,
    *,
    host_type: ObservationType | None = None,
    plain: bool | None = None,
    count_removal: bool = False,
) -> tuple[RequirementLedger, tuple[ObservationVerdict, ...], dict[int, Any], Any]:
    case = copy.deepcopy(_case(name))
    if plain is not None:
        for item in case["ledger"]["language_fields"]["items"]:
            if "plain_noun_phrase" in item:
                item["plain_noun_phrase"] = plain
    ledger = RequirementLedger.model_validate(case["ledger"])
    policy = CorrectionPolicy.model_validate(case["policy"])
    verdicts = parse_observations(
        ledger, case["observation_reply"], not_applicable_kinds=("global",)
    )
    if host_type is not None:
        # The anchor entity row is the one the relation reading names; its verdict type is varied.
        host = next(
            i
            for i, r in enumerate(ledger.requirements)
            if r.kind.value == "entity" and r.change_kind.value == "layout"
        )
        verdicts = tuple(
            ObservationVerdict(v.status, host_type, v.evidence) if i == host else v
            for i, v in enumerate(verdicts)
        )
    violated = violated_indices(verdicts)
    edit_reply = copy.deepcopy(case["edit_reply"])
    schema_props = edit_schema(ledger, violated, policy, count_removal=count_removal)["properties"]
    allowed_indices: list[int] = []
    allowed_reply: dict[str, Any] = {}
    proposals: dict[int, EditProposal] = {}
    for index in violated:
        key = f"r{index}"
        if key not in schema_props or key not in edit_reply:
            continue
        row = copy.deepcopy(edit_reply[key])
        if "selection" in schema_props[key]["required"] and "selection" not in row:
            row["selection"] = "one"
        pinned_target_id = (
            schema_props[key]["properties"].get("target_requirement_id", {}).get("const")
        )
        if pinned_target_id is not None:
            row["target_requirement_id"] = pinned_target_id
        pinned_target = schema_props[key]["properties"]["target"].get("const")
        if pinned_target is not None:
            row["target"] = pinned_target
        if row["action"] in schema_props[key]["properties"]["action"]["enum"]:
            allowed_indices.append(index)
            allowed_reply[key] = row
        else:
            # 00986d45 hardened parse_edit_proposals to reject add_missing_object on non-add
            # rows; keep the recorded raw proposal directly so placement-binder tests stay intact.
            with pytest.raises(ObservationAuditError):
                parse_edit_proposals(
                    ledger, {key: row}, (index,), policy, count_removal=count_removal
                )
            proposals[index] = EditProposal(
                scope="add_missing_object",
                target=row["target"],
                operation=None,
                instruction=row["instruction"],
            )
    if allowed_indices:
        proposals.update(
            parse_edit_proposals(
                ledger,
                allowed_reply,
                tuple(allowed_indices),
                policy,
                count_removal=count_removal,
            )
        )
    proposals = dict(sorted(proposals.items()))
    plan = placement_proposal_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=_LIMITS
    )
    return ledger, verdicts, proposals, plan


@pytest.mark.parametrize("name", ["obj01_r9", "obj01_r4"])
def test_recorded_windowsill_ledgers_reach_a_placement_group(name: str) -> None:
    """Recorded: every row proposed ``add_missing_object`` with the host's name as target and the
    host row ``violated``/``visible``; the binder refused ``placement_relation_unestablished``."""
    case = _case(name)
    assert "placement_relation_unestablished" in case["recorded_reason_codes"]
    ledger, _verdicts, _proposals, plan = _replay(name)
    assert not plan.failures
    (group,) = plan.groups
    by_id = {item.id: item for item in ledger.requirements}
    host_rows = [
        i
        for i, r in enumerate(ledger.requirements)
        if r.change_kind.value == "layout" and r.kind.value == "entity"
    ]
    assert len(host_rows) == 1 and host_rows[0] not in group.indices
    relation = next(r for r in ledger.requirements if r.kind.value == "relation")
    assert group.relation == "on" and group.anchor_name == ledger.requirements[host_rows[0]].text
    # The label is the ledger's name of the object to add, never the host's name.
    subject = next(
        by_id[d]
        for d in relation.depends_on
        if by_id[d].kind.value == "entity" and d != ledger.requirements[host_rows[0]].id
    )
    assert group.target == subject.text and group.target != group.anchor_name
    # The host is kept context: its box is mandatory placement evidence.
    assert host_rows[0] in group.keep_indices and host_rows[0] in group.visible_keep_indices


@pytest.mark.parametrize("localized_mismatch", [False, True])
def test_accepted_placement_preserves_an_independent_host_mismatch(
    localized_mismatch: bool,
) -> None:
    ledger, verdicts, proposals, plan = _replay("obj01_r9")
    (group,) = plan.groups
    prompt = _case("obj01_r9")["prompt"]
    host_box = [215, 450, 890, 495]
    reply = {
        "object": group.target,
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "a",
        "existing_boxes": [],
        "visible_count": 0,
        "anchor": {"name": "windowsill", "relation": "on", "keep_item": "k0", "box": host_box},
        "keep": {"k0": {"item": "windowsill", "boxes": [host_box]}},
        "scene_objects": [],
        "new_boxes": [[520, 400, 580, 470]],
        "status": "proposed",
    }
    decision = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, _LIMITS, reply),
        _LIMITS,
        original_prompt=prompt,
    )
    outcome = finalize_placements(plan, (decision,), _LIMITS, original_prompt=prompt)
    assert outcome.review_reason_codes() == ()
    host = next(r for r in ledger.requirements if r.change_kind.value == "layout")
    if localized_mismatch:
        # Synthetic source grounding distinguishes a host mismatch from an inherited relation.
        witness = ObservedTarget(host.id, RegionSelection.ONE, "windowsill", (0.2, 0.4, 0.9, 0.5))
        verdicts = tuple(
            replace(verdict, source_target=witness) if row.id == host.id else verdict
            for row, verdict in zip(ledger.requirements, verdicts, strict=True)
        )
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        placements=outcome,
        original_prompt=prompt,
    )
    statuses = {item["id"]: item["status"] for item in payload["requirements"]}
    if localized_mismatch:
        assert statuses[host.id] == "violated"
        assert payload["recommendation"] == "review"
        return
    assert payload["recommendation"] == "edit"
    # The plan validator (statuses, change kinds, placement regions) accepts the assembled plan.
    # (placement approval is the trusted review step, so the validation context approves scope).
    c2.validate_plan(payload, prompt, c2.approved())
    assert statuses[host.id] == "satisfied"
    (edit,) = payload["edits"]
    assert set(edit["requirement_ids"]) == {r.id for r in ledger.requirements if r.id != host.id}


@pytest.mark.parametrize(
    "host_type",
    [ObservationType.NOT_OBSERVED, ObservationType.OCCLUDED, ObservationType.NOT_APPLICABLE],
)
def test_a_host_the_checker_did_not_see_is_still_refused(host_type: ObservationType) -> None:
    """The correctness gate stays: a missing host is an add candidate, and an anchor inside the
    group is refused as before."""
    _, _, _, plan = _replay("obj01_r9", host_type=host_type)
    assert not plan.groups
    assert PlacementCode.RELATION_UNESTABLISHED in set(plan.failures.values())
    assert set(plan.failures.values()) <= {
        PlacementCode.RELATION_UNESTABLISHED,
        PlacementCode.NOT_ATTEMPTED,
    }
    assert plan.failures[2] is PlacementCode.RELATION_UNESTABLISHED
    assert (
        automatic_reason_for_codes(tuple(code.value for code in plan.failures.values()))
        == "automatic_add_relation_unestablished"
    )


def test_a_label_that_names_the_host_without_a_stated_subject_is_ambiguous() -> None:
    """No planner statement that the subject is a plain noun phrase: the name is not guessed."""
    _, _, _, plan = _replay("obj01_r9", plain=False)
    assert not plan.groups
    assert PlacementCode.TARGET_AMBIGUOUS in set(plan.failures.values())


def test_recorded_unsupported_relation_stays_refused() -> None:
    """cnt-01: the relation of "to the plate" was read as ``other``, outside the closed set."""
    case = _case("cnt01_r3")
    assert case["recorded_reason_codes"][1] == "placement_relation_unsupported"
    _, _, _, plan = _replay("cnt01_r3", count_removal=True)
    assert not plan.groups
    assert PlacementCode.RELATION_UNSUPPORTED in set(plan.failures.values())


def test_recorded_global_location_row_is_refused_by_its_own_cause() -> None:
    """vn-03: the location was typed ``global``, which no placement can anchor. The refusal was
    reported as ``automatic_add_proposal_invalid`` because a sibling's ``not_attempted`` came
    first."""
    case = _case("vn03")
    assert case["recorded_job_reason"] == "automatic_add_proposal_invalid"
    _, _, _, plan = _replay("vn03")
    assert PlacementCode.KIND_UNSUPPORTED in set(plan.failures.values())
    assert automatic_reason_for_codes(tuple(case["recorded_reason_codes"])) == (
        "automatic_add_kind_unsupported"
    )


@settings(max_examples=60, deadline=None)
@given(st.permutations(["placement_not_attempted", "placement_kind_unsupported", "x_other"]))
def test_a_root_cause_is_reported_before_its_unplaced_siblings(order: list[str]) -> None:
    assert automatic_reason_for_codes(tuple(order)) == "automatic_add_kind_unsupported"


@pytest.mark.parametrize(
    "codes",
    [
        ("placement_not_attempted",),
        ("observation_dependency_conflict", "placement_not_attempted"),
        ("placement_not_attempted", "placement_not_attempted"),
    ],
)
def test_placement_not_attempted_has_its_own_reason(codes: tuple[str, ...]) -> None:
    assert automatic_reason_for_codes(codes) == "automatic_add_not_attempted"


def test_an_invalid_reply_still_outranks_a_placement_not_attempted() -> None:
    assert (
        automatic_reason_for_codes(
            (PlacementCode.NOT_ATTEMPTED.value, PlacementCode.RESPONSE_INVALID.value)
        )
        == "automatic_add_proposal_invalid"
    )


def test_placement_replay_without_a_call_refuses_as_not_attempted() -> None:
    ledger, _, _, plan = _replay("obj01_r9")
    session = PlacementSession(
        ledger=ledger, plan=plan, limits=_LIMITS, original_prompt=_case("obj01_r9")["prompt"]
    )
    with pytest.raises(AutomaticPlacementError) as caught:
        _raise_refusal(session, session.outcome().decisions)
    assert caught.value.reason_code == "automatic_add_not_attempted"


@settings(max_examples=40, deadline=None)
@given(
    st.sampled_from(list(ObservationType)),
    st.sampled_from([RequirementStatus.VIOLATED, RequirementStatus.SATISFIED]),
)
def test_property_a_host_leaves_the_add_set_only_when_seen(
    seen: ObservationType, status: RequirementStatus
) -> None:
    """Invariant: relation_hosts names the anchor row exactly when its verdict type is VISIBLE, and
    a host is never a member of a placement group."""
    case = _case("obj01_r9")
    ledger = RequirementLedger.model_validate(case["ledger"])
    host = next(i for i, r in enumerate(ledger.requirements) if r.change_kind.value == "layout")
    verdicts = tuple(
        ObservationVerdict(
            status if i == host else RequirementStatus.VIOLATED,
            seen if i == host else ObservationType.VISIBLE,
            "Seen.",
        )
        for i in range(len(ledger.requirements))
    )
    found = relation_hosts(ledger, verdicts, range(len(ledger.requirements)))
    assert (host in found) == (seen is ObservationType.VISIBLE)


def test_plain_noun_entities_need_a_checked_item_on_the_exact_span() -> None:
    ledger = RequirementLedger.model_validate(_case("obj01_r9")["ledger"])
    names = {r.text for r in ledger.requirements if r.id in ledger_plain_noun_entities(ledger)}
    assert names == {"small potted plant", "windowsill"}
    case = copy.deepcopy(_case("obj01_r9"))
    case["ledger"]["language_fields"] = None
    assert (
        ledger_plain_noun_entities(RequirementLedger.model_validate(case["ledger"])) == frozenset()
    )


def _recorded_edit_inputs(
    name: str, *, count_removal: bool = False
) -> tuple[
    RequirementLedger,
    CorrectionPolicy,
    tuple[int, ...],
    dict[str, Any],
    dict[str, Any],
]:
    case = copy.deepcopy(_case(name))
    ledger = RequirementLedger.model_validate(case["ledger"])
    policy = CorrectionPolicy.model_validate(case["policy"])
    verdicts = parse_observations(
        ledger, case["observation_reply"], not_applicable_kinds=("global",)
    )
    violated = violated_indices(verdicts)
    edit_reply = copy.deepcopy(case["edit_reply"])
    schema_props = edit_schema(ledger, violated, policy, count_removal=count_removal)["properties"]
    for key, row in edit_reply.items():
        if key not in schema_props:
            continue
        if "selection" in schema_props[key]["required"] and "selection" not in row:
            row["selection"] = "one"
        pinned_target_id = (
            schema_props[key]["properties"].get("target_requirement_id", {}).get("const")
        )
        if pinned_target_id is not None and "target_requirement_id" not in row:
            row["target_requirement_id"] = pinned_target_id
        if row["action"] not in schema_props[key]["properties"]["action"]["enum"]:
            row["action"] = "needs_human"
            row.pop("remove_count", None)
    return ledger, policy, violated, schema_props, edit_reply


@pytest.mark.parametrize("name", ["obj01_r9", "obj01_r4"])
def test_recorded_drifted_targets_are_rejected_when_plain_noun_object_add_is_pinned(
    name: str,
) -> None:
    """Raw pre-T10 replies that drifted to the host fail parse_edit_proposals directly."""
    ledger, policy, violated, _schema_props, edit_reply = _recorded_edit_inputs(name)
    with pytest.raises(ObservationAuditError, match="different target entity"):
        parse_edit_proposals(ledger, edit_reply, violated, policy)


def test_recorded_vn03_shared_entity_identity_span_is_left_unpinned() -> None:
    """When entity and identity share one span, ledger_plain_noun_entities withholds pinning."""
    ledger, policy, violated, schema_props, edit_reply = _recorded_edit_inputs("vn03")
    assert ledger_plain_noun_entities(ledger) == frozenset()
    assert "const" not in schema_props["r0"]["properties"]["target"]
    proposals = parse_edit_proposals(ledger, edit_reply, violated, policy)
    assert proposals[0].target == "background"


def test_recorded_cnt01_matching_target_passes_without_target_override() -> None:
    """Recorded cnt01_r3 already emitted the pinned entity text ``oranges`` on add rows."""
    ledger, policy, violated, _schema_props, edit_reply = _recorded_edit_inputs(
        "cnt01_r3", count_removal=True
    )
    proposals = parse_edit_proposals(ledger, edit_reply, violated, policy, count_removal=True)
    assert proposals[0].target == "oranges" and proposals[2].target == "oranges"

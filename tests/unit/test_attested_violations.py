"""Corfix (R-261, R-260): the correction acts on rows the generation verifier attested violated.

Fail-closed allowlist invariant under test: a row is *attested* only when a report that is
trusted AND listed in ``verification.attesting_providers`` judged it VIOLATED (decision 537);
an attested mandatory row can never end the correction as no-op or satisfied: the plan either
carries it as a violated requirement or the gate settles ``verifier_violation_unplanned``.
An attested ordinary negative may authorise ``object_remove`` over every instance of its one
typed carrier, only below a profile ceiling that lists ``object_remove``. Unattested rows,
COUNT rows (decision 930) and the edit flow keep their behaviour. Ids and typed ledger
structure only: no row text is ever matched (decision 576).

Labelled doubles only: scripted local verdict transport and a scripted auditor; the audit
prompt rendering, parsing, assembly, authorisation and the gate are the real code.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
from image_correction.change_kinds import (
    CHANGE_KIND_ABOVE_CEILING,
    CHANGE_KIND_NOT_PERMITTED,
    ChangeKind,
    ChangeKindGate,
    ChangeScope,
    RequirementTag,
    authorize_change,
    grants_from_pairs,
)
from image_correction.correction_gate import (
    PreEditorStatus,
    PriorGenerationMaterial,
    _unplanned_attested_violations,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.deliverable_label import REASON_VERIFIER_VIOLATION_UNPLANNED
from image_correction.generation_acceptance import attested_violation_rows
from image_correction.generation_pipeline import CorrectionHandoff
from image_correction.observation_audit import (
    ATTESTED_REMOVAL_EDIT_REVISION,
    ATTESTED_VIOLATION_EVIDENCE,
    AttestedViolation,
    ObservationAuditError,
    ObservationVerdict,
    apply_attested_violations,
    attested_removal_ids,
    attested_removal_scopes,
    check_attested_violations,
    removable_negative,
    render_edit_prompt,
    violated_indices,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.integration.test_qwen_audit_service import request_and_source
from tests.unit.test_auto_reference_stage import (
    _auditable_gate_invocation,
    _gate_stage,
    _served_ledger,
)
from tests.unit.test_correction_gate import ScriptedAuditor
from tests.unit.test_correction_gate_prior import (
    NO_BUNDLE,
    FailingPlanner,
    coordinator,
    frozen_for,
    generation_ledger,
    with_prior,
)
from tests.unit.test_count_n_and_repair import HORSES, _judged, _judged_no_fewer
from tests.unit.test_generation_correction_stage import (
    StubCorrector,
    _handoff,
    corrected,
    run_job,
)
from tests.unit.test_negative_verification_carrier import (
    _english_ledger,
    observation_schema,
    parse_observations,
)
from tests.unit.test_observation_audit import ScriptedTransport, _service, policy

T = ChangeScope.TARGET
REMOVE_ONLY = frozenset({(ChangeKind.OBJECT_REMOVE, T)})
NO_REMOVE = frozenset({(ChangeKind.ATTRIBUTE, T)})


def hat_ledger() -> tuple[str, Any, str, str]:
    """An ordinary (unflagged) prompt negative with one typed entity carrier."""

    prompt, ledger = _english_ledger("hat", independent=False)
    negative = next(r.id for r in ledger.requirements if r.kind is RequirementKind.NEGATIVE)
    carrier = next(iter(ledger.negative_carrier_ids()))
    return prompt, ledger, negative, carrier


def fact(requirement_id: str, route: str = "direct") -> AttestedViolation:
    return AttestedViolation(requirement_id, "claude", route)  # type: ignore[arg-type]


def source() -> ImageManifestEntry:
    return ImageManifestEntry(label="SOURCE", image_id="s", sha256="a" * 64, width=8, height=8)


def local_reading(ledger: Any) -> tuple[ObservationVerdict, ...]:
    """The 2B stub: it answers the first (satisfied) option of every judged row."""

    schema = observation_schema(ledger)
    reply = {
        key: {
            "requirement": body["properties"]["requirement"]["const"],
            "evidence": "Seen.",
            "answer": body["properties"]["answer"]["enum"][0],
        }
        for key, body in schema["properties"].items()
    }
    return parse_observations(ledger, reply)


# --- the carrier value object and its refusals ---------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        ("", "claude", "direct"),
        ("r", "", "direct"),
        ("r", "claude", "other"),
        (1, "claude", "direct"),
    ],
)
def test_an_attested_violation_refuses_an_invalid_field(bad: tuple[Any, ...]) -> None:
    with pytest.raises(ValueError, match="invalid"):
        AttestedViolation(*bad)


def test_the_document_carries_ids_verdict_provider_and_route_only() -> None:
    assert fact("req-1", "escalated").document() == {
        "requirement_id": "req-1",
        "verdict": "violated",
        "provider_id": "claude",
        "route": "escalated",
    }


def test_facts_must_name_distinct_judged_non_count_rows() -> None:
    _, ledger, negative, carrier = hat_ledger()
    check_attested_violations(ledger, ())
    check_attested_violations(ledger, (fact(negative),))
    for facts in (
        (fact("missing-id"),),  # unknown row
        (fact(negative), fact(negative)),  # duplicate
        (fact(carrier),),  # a carrier row is folded into its negative and never judged
    ):
        with pytest.raises(ObservationAuditError, match="do not match"):
            check_attested_violations(ledger, facts)
    with pytest.raises(ObservationAuditError, match="invalid"):
        check_attested_violations(ledger, [fact(negative)])  # type: ignore[arg-type]


def test_a_count_row_is_never_an_attested_fact() -> None:
    from tests.unit.generation_acceptance_doubles import count_ledger

    _, ledger = count_ledger(readings=None, tags=("en",))
    count = next(r.id for r in ledger.requirements if r.kind is RequirementKind.COUNT)
    with pytest.raises(ObservationAuditError, match="do not match"):
        check_attested_violations(ledger, (fact(count),))


# --- the verdict override and the removable-negative structure -----------------------------


def test_the_local_reading_cannot_overrule_an_attested_row() -> None:
    _, ledger, negative, _ = hat_ledger()
    local = local_reading(ledger)
    assert violated_indices(local) == ()  # the 2B stub says everything is satisfied
    applied = apply_attested_violations(ledger, local, (fact(negative),))
    index = next(i for i, r in enumerate(ledger.requirements) if r.id == negative)
    assert applied[index] == ObservationVerdict(
        RequirementStatus.VIOLATED,
        applied[index].observation_type,
        ATTESTED_VIOLATION_EVIDENCE,
    )
    assert violated_indices(applied) == (index,)
    assert [v for i, v in enumerate(applied) if i != index] == [
        v for i, v in enumerate(local) if i != index
    ]
    assert apply_attested_violations(ledger, local, ()) is local


def test_only_an_unflagged_single_carrier_negative_is_removable() -> None:
    _, ledger, negative, _ = hat_ledger()
    row = next(r for r in ledger.requirements if r.id == negative)
    assert removable_negative(row)
    assert not removable_negative(row.model_copy(update={"requested_edit": True}))
    assert not removable_negative(row.model_copy(update={"change_kind": ChangeKind.OBJECT_REMOVE}))
    assert not removable_negative(row.model_copy(update={"negative_target": None}))
    assert not removable_negative(row.model_copy(update={"negative_target": "predicate"}))
    assert not removable_negative(row.model_copy(update={"negative_target": "text"}))
    assert not removable_negative(row.model_copy(update={"depends_on": ()}))
    entity = next(r for r in ledger.requirements if r.kind is RequirementKind.ENTITY)
    assert not removable_negative(entity)


def test_removal_ids_hold_only_attested_removable_negatives() -> None:
    _, ledger, negative, _ = hat_ledger()
    portrait = next(
        r.id
        for r in ledger.requirements
        if r.kind is RequirementKind.ENTITY and r.id not in ledger.negative_carrier_ids()
    )
    assert attested_removal_ids(ledger, ()) == frozenset()
    assert attested_removal_ids(ledger, (fact(negative),)) == {negative}
    # An attested non-negative row is planned as an ordinary violated row, never as a removal.
    assert attested_removal_ids(ledger, (fact(portrait),)) == frozenset()


# --- the edit prompt: V15 only when an attested negative is marked --------------------------


def _edit_prompt(ledger: Any, facts: tuple[AttestedViolation, ...]) -> tuple[Any, Any]:
    verdicts = apply_attested_violations(ledger, local_reading(ledger), facts)
    return render_edit_prompt(
        ledger=ledger,
        verdicts=verdicts,
        violated_indices=violated_indices(verdicts),
        original_prompt="portrait without any hat",
        policy=policy(),
        source=source(),
        attested_removals=attested_removal_scopes(ledger, facts, "sam_mask"),
    )


def test_a_marked_negative_gets_the_removal_prompt_and_only_remove_or_review() -> None:
    _, ledger, negative, carrier = hat_ledger()
    prompt, schema = _edit_prompt(ledger, (fact(negative),))
    payload = json.loads(prompt.user_text)
    assert payload["protocol_revision"] == ATTESTED_REMOVAL_EDIT_REVISION
    (row,) = [r for r in payload["violated_requirements"] if r["requirement_id"] == negative]
    assert row["attested_violation"] is True
    (key,) = schema["required"]
    assert schema["properties"][key]["properties"]["action"]["enum"] == [
        "existing_object:remove",
        "needs_human",
    ]
    assert schema["properties"][key]["properties"]["target_requirement_id"]["const"] == carrier


def test_an_unmarked_or_non_negative_attested_row_keeps_the_prompt_bytes() -> None:
    _, ledger, negative, _ = hat_ledger()
    portrait = next(
        r.id
        for r in ledger.requirements
        if r.kind is RequirementKind.ENTITY and r.id not in ledger.negative_carrier_ids()
    )
    plain, _ = _edit_prompt(ledger, (fact(portrait),))
    assert ATTESTED_REMOVAL_EDIT_REVISION not in plain.user_text
    assert "attested_violation" not in plain.user_text
    assert "attested_violation" not in plain.system_text
    # No fact at all: byte-identical to the pre-corfix render (digest pins stay put).
    verdicts = local_reading(ledger)
    none, _ = render_edit_prompt(
        ledger=ledger,
        verdicts=tuple(
            ObservationVerdict(RequirementStatus.VIOLATED, v.observation_type, v.evidence)
            if r.id == negative
            else v
            for r, v in zip(ledger.requirements, verdicts, strict=True)
        ),
        violated_indices=(1,),
        original_prompt="portrait without any hat",
        policy=policy(),
        source=source(),
    )
    assert ATTESTED_REMOVAL_EDIT_REVISION not in none.user_text


# --- the audit service end to end (scripted local verdict + edit transport) ------------------


def _invocation_for(
    root: Path,
    ledger: Any,
    prompt: str,
    *,
    facts: Any = (),
    ceiling: Any = None,
    removal: Any = "sam_mask",
) -> Any:
    request, image = request_and_source(root, "attested-audit")
    request = request.model_copy(
        update={"original_prompt": prompt, "policy": policy(max_extra_vlm_calls=0)}
    )
    return AuditInvocation(
        request=request,
        source_image=image,
        change_kind_ceiling=UNGATED_CHANGE_KINDS if ceiling is None else ceiling,
        trusted_requirement_ledger=ledger,
        attested_violations=facts,
        attested_removal=removal,
    )


def _verdict_reply(ledger: Any) -> str:
    schema = observation_schema(ledger)
    return json.dumps(
        {
            key: {
                "requirement": body["properties"]["requirement"]["const"],
                "evidence": "Seen.",
                "answer": body["properties"]["answer"]["enum"][0],
            }
            for key, body in schema["properties"].items()
        }
    )


def _removal_reply(carrier: str, action: str = "existing_object:remove") -> str:
    # The edit call asks one row (r1: the negative, whose carrier row r2 is folded into it).
    return json.dumps(
        {
            "r1": {
                "requirement": "without any hat (excluded: any hat)",
                "instruction": "Remove every visible hat.",
                "action": action,
                "target": "hat",
                "target_requirement_id": carrier,
            }
        }
    )


def test_a_satisfied_2b_reading_cannot_settle_an_attested_negative_as_no_op(
    project_tmp: Path,
) -> None:
    prompt, ledger, negative, carrier = hat_ledger()
    transport = ScriptedTransport([_verdict_reply(ledger), _removal_reply(carrier)])
    execution = _service(project_tmp, transport, "observation_first_v1").audit(
        _invocation_for(project_tmp, ledger, prompt, facts=(fact(negative),))
    )
    assert len(transport.calls) == 2  # the edit call ran although the 2B reading said satisfied
    plan = execution.plan
    assert plan.recommendation.value == "edit"
    statuses = {item.id: item.status for item in plan.requirements}
    assert statuses[negative] is RequirementStatus.VIOLATED
    (edit,) = plan.edits
    assert edit.operation.value == "remove" and tuple(edit.requirement_ids) == (negative,)
    assert edit.change_kind is ChangeKind.OBJECT_REMOVE
    (region,) = [r for r in plan.regions if r.id in edit.region_ids]
    assert region.selection is not None and region.selection.value == "all"
    assert execution.reconciliation is not None and execution.reconciliation.edit_authorized


def test_a_route_that_cannot_serve_the_removal_plans_none_for_the_attested_negative(
    project_tmp: Path,
) -> None:
    from image_correction.audit_service import AuditExecutionError

    prompt, ledger, negative, carrier = hat_ledger()
    transport = ScriptedTransport([_verdict_reply(ledger), _removal_reply(carrier)])
    invocation = _invocation_for(project_tmp, ledger, prompt, facts=(fact(negative),), removal=None)
    gated = _invocation_for(
        project_tmp,
        ledger,
        prompt,
        facts=(fact(negative),),
        ceiling=grants_from_pairs(REMOVE_ONLY),
    )
    assert gated.change_kind_gate().attested_violation_requirement_ids == {negative}
    off = replace(gated, attested_removal=None)
    assert off.change_kind_gate().attested_violation_requirement_ids == frozenset()
    # The removal action is not offered for the row, so the scripted removal reply is refused
    # and no removal edit is ever planned (the correction gate then settles the row unplanned).
    with pytest.raises(AuditExecutionError):
        _service(project_tmp, transport, "observation_first_v1").audit(invocation)


def test_an_unattested_negative_with_a_satisfied_reading_stays_a_no_op(project_tmp: Path) -> None:
    prompt, ledger, _, _ = hat_ledger()
    transport = ScriptedTransport([_verdict_reply(ledger)])
    execution = _service(project_tmp, transport, "observation_first_v1").audit(
        _invocation_for(project_tmp, ledger, prompt)
    )
    assert len(transport.calls) == 1 and execution.plan.recommendation.value == "unchanged"


def test_a_ceiling_without_object_remove_refuses_the_attested_removal_plan(
    project_tmp: Path,
) -> None:
    from image_correction.audit_service import AuditExecutionError

    prompt, ledger, negative, carrier = hat_ledger()
    transport = ScriptedTransport([_verdict_reply(ledger), _removal_reply(carrier)])
    invocation = _invocation_for(
        project_tmp,
        ledger,
        prompt,
        facts=(fact(negative),),
        ceiling=grants_from_pairs(NO_REMOVE),
    )
    with pytest.raises(AuditExecutionError) as refused:
        _service(project_tmp, transport, "observation_first_v1").audit(invocation)
    assert refused.value.code == "response_validation_failed"
    review_transport = ScriptedTransport(
        [_verdict_reply(ledger), _removal_reply(carrier, "needs_human")]
    )
    review_exec = _service(project_tmp, review_transport, "observation_first_v1").audit(
        replace(
            invocation,
            request=invocation.request.model_copy(update={"request_id": "attested-audit-review"}),
        )
    )
    assert review_exec.plan.recommendation.value == "review" and not review_exec.plan.edits


def test_an_attested_negative_only_removes_or_asks_a_human(project_tmp: Path) -> None:
    from image_correction.audit_service import AuditExecutionError

    prompt, ledger, negative, carrier = hat_ledger()
    transport = ScriptedTransport(
        [_verdict_reply(ledger), _removal_reply(carrier, "existing_object:replace")]
    )
    with pytest.raises(AuditExecutionError):
        _service(project_tmp, transport, "observation_first_v1").audit(
            _invocation_for(project_tmp, ledger, prompt, facts=(fact(negative),))
        )


# --- the permission model (fix 2) -----------------------------------------------------------


def authorize(
    *,
    ceiling: Any = REMOVE_ONLY,
    requested: Any = REMOVE_ONLY,
    tag: RequirementTag | None = None,
    operation: str | None = "remove",
    edit_kind: ChangeKind | None = ChangeKind.OBJECT_REMOVE,
) -> Any:
    attested = RequirementTag(ChangeKind.OBJECT_REMOVE, negative=True, attested_violation=True)
    return authorize_change(
        requested=requested,
        ceiling=ceiling,
        edit_kind=edit_kind,
        scope=T,
        bound=(tag or attested,),
        operation=operation,
    )


def test_an_attested_ordinary_negative_authorises_a_removal_below_a_listing_ceiling() -> None:
    assert authorize().allowed


def test_an_unattested_ordinary_negative_stays_refused() -> None:
    result = authorize(tag=RequirementTag(None, negative=True))
    assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


def test_a_ceiling_without_object_remove_refuses_the_attested_removal() -> None:
    result = authorize(ceiling=NO_REMOVE)
    assert not result.allowed and result.code == CHANGE_KIND_ABOVE_CEILING


@pytest.mark.parametrize("operation", ["replace", "attribute", "add", None])
def test_an_attested_negative_authorises_a_remove_operation_only(operation: str | None) -> None:
    result = authorize(operation=operation)
    assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


def test_the_attested_mark_needs_the_object_remove_tag() -> None:
    untagged = RequirementTag(None, negative=True, attested_violation=True)
    result = authorize(tag=untagged)
    assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED
    other = RequirementTag(ChangeKind.ATTRIBUTE, negative=True, attested_violation=True)
    assert not authorize(tag=other, edit_kind=ChangeKind.ATTRIBUTE).allowed


def test_an_attested_negative_cannot_carry_another_edit_kind() -> None:
    result = authorize(edit_kind=ChangeKind.ATTRIBUTE, ceiling=REMOVE_ONLY | NO_REMOVE)
    assert not result.allowed


def test_an_edit_flow_negative_is_unchanged() -> None:
    flagged = RequirementTag(ChangeKind.OBJECT_REMOVE, negative=True, requested_edit=True)
    assert authorize(tag=flagged).allowed
    # An attested mark never widens an edit-flow negative's allowlist.
    forged = RequirementTag(None, negative=True, requested_edit=True, attested_violation=True)
    assert not authorize(tag=forged).allowed


def test_an_attested_mark_never_narrows_an_edit_flow_replace() -> None:
    both = {(ChangeKind.OBJECT_REMOVE, T), (ChangeKind.OBJECT_REPLACE, T)}
    flagged = RequirementTag(
        ChangeKind.OBJECT_REPLACE, negative=True, requested_edit=True, attested_violation=True
    )
    result = authorize_change(
        requested=both,
        ceiling=both,
        edit_kind=ChangeKind.OBJECT_REPLACE,
        scope=T,
        bound=(flagged,),
        operation="replace",
    )
    assert result.allowed


def _gate(
    *,
    attested: set[str],
    negatives: set[str] = frozenset(),  # type: ignore[assignment]
    flagged: set[str] = frozenset(),  # type: ignore[assignment]
    ceiling: Any = REMOVE_ONLY,
) -> ChangeKindGate:
    return ChangeKindGate(
        requested=grants_from_pairs(REMOVE_ONLY),
        ceiling=grants_from_pairs(ceiling),
        requirement_kinds={"n1": None, "e1": None, "n2": None},
        negative_requirement_ids=frozenset(negatives),
        requested_edit_requirement_ids=frozenset(flagged),
        attested_violation_requirement_ids=frozenset(attested),
    )


def test_the_gate_declares_attested_ids_only_over_unflagged_negatives() -> None:
    for bad in (
        {"attested": {"e1"}, "negatives": {"n1"}},  # not a negative
        {"attested": {"n1"}, "negatives": set()},  # unknown negative
        {"attested": {"n1"}, "negatives": {"n1"}, "flagged": {"n1"}},  # an edit-flow negative
    ):
        with pytest.raises(ValueError, match="attested"):
            _gate(**bad)
    gate = _gate(attested={"n1"}, negatives={"n1", "n2"})
    assert gate.attested_violation_requirement_ids == {"n1"}


def test_the_gate_tags_an_attested_negative_as_a_removal_and_a_plain_one_stays_refused() -> None:
    gate = _gate(attested={"n1"}, negatives={"n1", "n2"})
    allowed = gate.decide(
        edit_kind=ChangeKind.OBJECT_REMOVE, scope=T, requirement_ids=("n1",), operation="remove"
    )
    assert allowed.allowed
    unattested = gate.decide(
        edit_kind=ChangeKind.OBJECT_REMOVE, scope=T, requirement_ids=("n2",), operation="remove"
    )
    assert not unattested.allowed and unattested.code == CHANGE_KIND_NOT_PERMITTED
    # A gate whose ceiling lacks object_remove refuses even the attested row.
    capped = _gate(attested={"n1"}, negatives={"n1"}, ceiling=NO_REMOVE)
    result = capped.decide(
        edit_kind=ChangeKind.OBJECT_REMOVE, scope=T, requirement_ids=("n1",), operation="remove"
    )
    assert not result.allowed and result.code == CHANGE_KIND_ABOVE_CEILING


def test_an_attested_gate_dumps_its_ids_and_an_empty_one_keeps_its_old_bytes() -> None:
    assert "attested_violation_requirement_ids" not in _gate(attested=set()).model_dump(mode="json")
    dumped = _gate(attested={"n1"}, negatives={"n1"}).model_dump(mode="json")
    assert dumped["attested_violation_requirement_ids"] == ["n1"]


# --- the gate: an attested row never settles as a no-op ------------------------------------


class RecordingAuditor(ScriptedAuditor):
    def __init__(self, *, mode: str) -> None:
        super().__init__(mode=mode)
        self.attested: list[tuple[AttestedViolation, ...]] = []

    def audit(self, invocation: AuditInvocation) -> Any:
        self.attested.append(invocation.attested_violations)
        return super().audit(invocation)


def _first_id() -> str:
    return generation_ledger().requirements[0].id


@pytest.fixture(autouse=True)
def reset_planner_calls() -> None:
    FailingPlanner.calls = 0


@pytest.mark.asyncio
@pytest.mark.parametrize("attested", [True, False])
async def test_the_gate_never_settles_a_no_op_over_an_attested_row(
    tmp_path: Path, attested: bool
) -> None:
    from tests.unit.test_correction_gate import _gate_invocation

    facts = (fact(_first_id()),) if attested else ()
    auditor = RecordingAuditor(mode="no_op")  # the planner stub answers "satisfied"
    outcome = await coordinator(auditor).run(
        with_prior(_gate_invocation(tmp_path), attested_violations=facts)
    )
    assert auditor.attested == [facts]  # the auditor is bound to the handoff's facts
    if attested:
        assert outcome.status is PreEditorStatus.NEEDS_REVIEW
        assert outcome.reason_codes == (REASON_VERIFIER_VIOLATION_UNPLANNED,)
        assert outcome.audit_plan_sha256 is not None
    else:
        assert outcome.status is PreEditorStatus.NO_OP  # unattested rows keep today's behaviour


@pytest.mark.asyncio
@pytest.mark.parametrize("attested", [True, False])
async def test_a_plan_that_carries_the_attested_row_violated_is_not_blocked(
    tmp_path: Path, attested: bool
) -> None:
    invocation = _auditable_gate_invocation(tmp_path)
    ledger = _served_ledger(invocation.planning.original_prompt)
    harness = _gate_stage(tmp_path, trigger="always", ledger=ledger)
    facts = (fact(ledger.requirements[0].id),) if attested else ()
    invocation = replace(
        invocation,
        prior=PriorGenerationMaterial(
            ledger=ledger,
            ledger_sha256=ledger.sha256,
            frozen_bundle=frozen_for(harness),
            attested_violations=facts,
        ),
    )
    auditor = RecordingAuditor(mode="edit")  # the plan marks the first row violated
    outcome = await coordinator(auditor, harness.stage).run(invocation)
    assert auditor.attested == [facts]
    assert REASON_VERIFIER_VIOLATION_UNPLANNED not in outcome.reason_codes
    assert outcome.status is not PreEditorStatus.NO_OP


def test_prior_material_refuses_invalid_attested_facts() -> None:
    ledger = generation_ledger()
    base = {"ledger": ledger, "ledger_sha256": ledger.sha256, "frozen_bundle": NO_BUNDLE}
    PriorGenerationMaterial(**base, attested_violations=(fact(_first_id()),))
    for bad in (
        [fact(_first_id())],  # not a tuple
        (fact("missing-id"),),  # not a ledger row
        (fact(_first_id()), fact(_first_id())),  # duplicate
        ("req",),  # not a fact
    ):
        with pytest.raises((TypeError, ValueError, ObservationAuditError)):
            PriorGenerationMaterial(**base, attested_violations=bad)  # type: ignore[arg-type]


def test_an_audit_invocation_cannot_carry_facts_without_a_ledger(tmp_path: Path) -> None:
    from tests.unit.test_correction_gate import _gate_invocation

    audit = _gate_invocation(tmp_path).audit
    with pytest.raises(ValueError, match="attested"):
        replace(audit, attested_violations=(fact("req-1"),))


STATUSES = list(RequirementStatus)


@given(
    data=st.lists(st.tuples(st.sampled_from(STATUSES), st.booleans()), min_size=1, max_size=8),
    unknown=st.booleans(),
)
def test_property_a_plan_settles_only_when_it_carries_every_attested_row(
    data: list[tuple[RequirementStatus, bool]], unknown: bool
) -> None:
    """Disposition table: (plan status of the row) x (attested or not) for every row."""

    plan = SimpleNamespace(
        requirements=[
            SimpleNamespace(id=f"r{index}", status=status) for index, (status, _) in enumerate(data)
        ]
    )
    facts = tuple(fact(f"r{index}") for index, (_, flag) in enumerate(data) if flag)
    if unknown:
        facts = (*facts, fact("not-in-plan"))
    missing = _unplanned_attested_violations(facts, plan)  # type: ignore[arg-type]
    expected = tuple(
        f"r{index}"
        for index, (status, flag) in enumerate(data)
        if flag and status is not RequirementStatus.VIOLATED
    ) + (("not-in-plan",) if unknown else ())
    assert missing == expected


# --- the handoff: only a trusted, listed report attests, never a COUNT row ------------------


def _view(verdict: Any, **changes: Any) -> SimpleNamespace:
    """A field-for-field view of a verdict (its constructor refuses the inconsistent variants)."""

    fields = {
        name: getattr(verdict, name)
        for name in (
            "verification",
            "verifier_listed",
            "ledger_sha256",
            "count_linked_ids",
            "primary_verifier",
        )
    }
    return SimpleNamespace(**(fields | changes))


def _judged_entity_violation(*, counted: int = 2) -> tuple[Any, Any, str]:
    from image_correction.generation_acceptance import judge_candidate
    from tests.unit.generation_acceptance_doubles import (
        DIFFERENT,
        JOB_ID,
        LISTED_GATE,
        UNCLEAR,
        count_ledger,
        generation_candidate,
        make_report,
    )

    # This direct local report tests non-count evidence and retains the unclear attribute.
    prompt, ledger = count_ledger(readings={1: HORSES}, tags=("en",))
    index = next(
        i for i, item in enumerate(ledger.requirements) if item.kind is RequirementKind.ENTITY
    )
    # Correv F1: every other judged non-count row is unclear next to the violated one, so the
    # report also carries UNVERIFIABLE rows that must never be attested.
    unclear = {
        f"r{i}": UNCLEAR
        for i, item in enumerate(ledger.requirements)
        if i != index and item.kind not in {RequirementKind.COUNT, RequirementKind.ENTITY}
    }
    candidate = generation_candidate()
    report = make_report(
        ledger,
        candidate,
        original_prompt=prompt,
        statuses={f"r{index}": DIFFERENT} | unclear,
        counts={
            f"r{i}": {"counted": counted}
            for i, item in enumerate(ledger.requirements)
            if item.kind is RequirementKind.COUNT
        },
    )
    verdict = judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=ledger, report=report, count_gate=LISTED_GATE
    )
    return verdict, ledger, ledger.requirements[index].id


def test_a_trusted_listed_report_attests_its_violated_non_count_rows() -> None:
    verdict, ledger, entity = _judged_entity_violation()
    provider = verdict.verification.provenance.verifier_provider_id
    statuses = {item.requirement_id: item.status for item in verdict.verification.payload.checks}
    # The unclear rows stay UNVERIFIABLE (or NOT_APPLICABLE) beside the violated one and are not
    # attested: only a VIOLATED judgement is.
    unverifiable = {
        key for key, value in statuses.items() if value is RequirementStatus.UNVERIFIABLE
    }
    assert unverifiable and entity not in unverifiable
    attested = attested_violation_rows(verdict, ledger)
    assert attested == ((entity, provider, "direct"),)
    assert unverifiable.isdisjoint(row[0] for row in attested)
    arm = _view(verdict, primary_verifier=True)
    assert attested_violation_rows(arm, ledger) == ((entity, provider, "primary_arm"),)


def test_an_unlisted_untrusted_absent_or_foreign_report_attests_nothing() -> None:
    verdict, ledger, _ = _judged_entity_violation()
    assert attested_violation_rows(verdict, ledger)
    provenance = verdict.verification.provenance.model_copy(
        update={"independence_scope": "provider"}
    )
    untrusted = verdict.verification.model_copy(update={"provenance": provenance})
    assert not untrusted.provenance.is_trusted_verifier
    assert attested_violation_rows(replace(verdict, verifier_listed=False), ledger) == ()
    assert attested_violation_rows(replace(verdict, verification=untrusted), ledger) == ()
    assert attested_violation_rows(_view(verdict, verification=None), ledger) == ()
    assert attested_violation_rows(_view(verdict, ledger_sha256="0" * 64), ledger) == ()


def test_a_wrong_count_row_and_its_linked_negative_stay_with_the_count_repair() -> None:
    verdict, ledger = _judged(counted=3)
    assert verdict.count_wrong  # an attested wrong total, a violated COUNT row
    assert attested_violation_rows(verdict, ledger) == ()
    linked, linked_ledger, counted, forbidden = _judged_no_fewer(counted=3)
    assert forbidden in linked.count_linked_ids
    assert {counted, forbidden}.isdisjoint(
        row[0] for row in attested_violation_rows(linked, linked_ledger)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("facts", [(), (("req-1", "claude", "direct"),)])
async def test_the_handoff_carries_what_acceptance_attested(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, facts: tuple[tuple[str, str, str], ...]
) -> None:
    import image_correction.generation_pipeline as pipeline_module
    from tests.unit.generation_acceptance_doubles import MISSING, ScriptedTransport
    from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service

    settings = corrected()
    stages = ScriptedStages(settings, transport=ScriptedTransport({"r0": MISSING}))

    # Labelled double of the attesting report: the real function is covered above.
    def attested(
        verdict: Any, ledger: Any, *, required_samples: tuple[Any, ...], references: tuple[Any, ...]
    ) -> tuple[tuple[str, str, str], ...]:
        assert not required_samples and not references
        return facts

    monkeypatch.setattr(pipeline_module, "attested_violation_rows", attested)
    corrector = StubCorrector(state="not_completed")
    service, _, _ = make_service(tmp_path, stages, settings=settings, corrector=corrector)
    await run_job(service)
    await service.aclose()
    (handoff,) = corrector.calls
    expected = tuple(AttestedViolation(*row) for row in facts)  # type: ignore[arg-type]
    assert handoff.attested_violations == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("with_sample", [True, False])
async def test_source_only_report_cannot_force_a_sample_edit(
    project_tmp: Path, with_sample: bool
) -> None:
    from image_correction.generation_pipeline import GenerationSubmission
    from tests.unit.generation_acceptance_doubles import MISSING, PROMPT_TAGS, ScriptedTransport
    from tests.unit.generation_pipeline_doubles import make_service
    from tests.unit.test_generation_batch_e1_pipeline import (
        INPUT,
        USER,
        edit_settings,
        finish,
        image,
        self_hosted,
    )

    settings = edit_settings()
    stages = self_hosted(settings)
    # This transport deliberately judges only the canvas even when a sample exists.
    stages.transport = ScriptedTransport({"r0": MISSING})
    corrector = StubCorrector(state="not_completed")
    service, _, _ = make_service(project_tmp, stages, settings=settings, corrector=corrector)
    try:
        await finish(
            service,
            GenerationSubmission(
                PROMPT_TAGS,
                input_image=image(INPUT),
                user_references=(image(USER),) if with_sample else None,
            ),
            (INPUT, USER) if with_sample else (INPUT,),
        )
        (call,) = stages.transport.calls
        assert len(call.images) == 1
        (handoff,) = corrector.calls
        assert bool(handoff.user_references) is with_sample
        assert bool(handoff.attested_violations) is not with_sample
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_the_correction_request_binds_the_attested_rows_by_digest() -> None:
    from tests.unit.test_generation_correction_adapter import (
        FakeDispatcher,
        FakeStore,
        adapter,
        handoff,
    )

    ledger_id = generation_ledger().requirements[0].id
    facts = (fact(ledger_id, "escalated"),)
    sent: list[Any] = []
    for attested in ((), facts):
        store = FakeStore()
        dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
        await adapter(dispatcher, store).correct(handoff(attested_violations=attested))
        envelope, _, _, prior = dispatcher.submitted[0]
        sent.append((envelope.request.upstream_metadata, prior))
    (plain_meta, plain_prior), (bound_meta, bound_prior) = sent
    assert "attested_violations_sha256" not in plain_meta and plain_prior.attested_violations == ()
    expected = hashlib.sha256(
        json.dumps(
            [item.document() for item in facts], sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()
    assert bound_meta["attested_violations_sha256"] == expected
    assert bound_prior.attested_violations == facts
    # The committed route (sam_mask) lets the audit plan the removal.
    assert bound_prior.attested_removal == "sam_mask"
    # It writes the digest only: the removal text is for route prompt_only (decision 943).
    assert "attested_violations_json" not in bound_meta


@pytest.mark.asyncio
async def test_route_prompt_only_also_binds_the_attestation_text_the_digest_covers() -> None:
    from image_correction.observation_audit import bound_attested_violations
    from tests.unit.test_generation_correction_adapter import (
        FakeDispatcher,
        FakeStore,
        adapter,
        handoff,
    )

    facts = (fact(generation_ledger().requirements[0].id, "escalated"),)
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    from tests.config_factories import change_kind_ceiling_payload

    permissions = {
        "pose_change": False,
        "layout_change": False,
        "global_edit": True,
        "partial_result": False,
        "change_kind_ceiling": change_kind_ceiling_payload(global_edit=True),
    }
    await adapter(
        dispatcher,
        store,
        attested_removal={"route": "prompt_only"},
        permissions=permissions,
    ).correct(handoff(attested_violations=facts))
    envelope, _, _, prior = dispatcher.submitted[0]
    metadata = envelope.request.upstream_metadata
    assert prior.attested_removal == "prompt_only"
    # The re-validation sites read the facts only through the digest-checked text.
    assert bound_attested_violations(metadata) == facts
    assert envelope.request.policy.attested_global_removal is True


# --- the runtime: a named automatic stop, never a best-effort answer or a human exit --------


@pytest.mark.asyncio
async def test_an_unplanned_attested_violation_settles_as_its_own_automatic_stop(
    project_tmp: Path,
) -> None:
    from test_automatic_mode import disposition, visited_states
    from test_best_effort_flow import assert_no_image, effort_runtime, run_dispatched
    from test_clarification_flow import HUMAN_STATES, swap_gate

    from image_correction.correction_gate import PreEditorOutcome, RequirementAuditCoordinator
    from image_correction.correction_jobs import CorrectionJobState as State

    class UnplannedGate(RequirementAuditCoordinator):
        async def run(self, invocation: Any) -> PreEditorOutcome:
            return PreEditorOutcome(
                status=PreEditorStatus.NEEDS_REVIEW,
                reason_codes=(REASON_VERIFIER_VIOLATION_UNPLANNED,),
                request_id=invocation.request.request_id,
            )

    auditor = ScriptedAuditor(mode="edit")
    runtime, _ = effort_runtime(project_tmp, auditor=auditor)
    base = runtime._requirements.coordinator
    swap_gate(runtime, UnplannedGate(planner=base._planner, auditor=auditor))
    final = await run_dispatched(runtime, project_tmp, "unplanned-attested")
    assert (final.state, final.reason_code) == (State.FAILED, REASON_VERIFIER_VIOLATION_UNPLANNED)
    record = disposition(runtime.store, "unplanned-attested")
    assert record["gate_id"] == "G01" and record["reason_codes"] == [
        REASON_VERIFIER_VIOLATION_UNPLANNED
    ]
    assert_no_image(runtime.store, "unplanned-attested")
    assert not HUMAN_STATES & set(visited_states(runtime.store, "unplanned-attested"))
    await runtime.close()


def test_a_handoff_without_or_with_invalid_attested_facts_is_refused() -> None:

    good = _handoff(None)
    assert good.attested_violations == ()
    values = {name: getattr(good, name) for name in good.__dataclass_fields__}
    del values["attested_violations"]
    with pytest.raises(TypeError):
        CorrectionHandoff(**values)  # the field is required: no default
    for bad in ([fact("r")], ("r",), (fact("r"), fact("r"))):
        with pytest.raises((TypeError, ValueError)):
            replace(good, attested_violations=bad)  # type: ignore[arg-type]


# --- configuration: the removal route of an attested prompt negative (decision 943) ------------


def _correction_payload(**route: Any) -> dict[str, Any]:
    from tests.config_factories import generation_correction_payload

    payload: dict[str, Any] = generation_correction_payload()
    payload["attested_removal"] = route
    return payload


def test_attested_removal_route_sam_mask_loads_and_every_key_is_required() -> None:
    from pydantic import ValidationError

    from image_correction.config import (
        GenerationAttestedRemovalSettings,
        GenerationCorrectionSettings,
    )

    loaded = GenerationCorrectionSettings.model_validate(_correction_payload(route="sam_mask"))
    assert loaded.attested_removal == GenerationAttestedRemovalSettings(route="sam_mask")
    # No source default: a missing block, a missing key, an unknown value and an extra key refuse.
    without = _correction_payload(route="sam_mask")
    del without["attested_removal"]
    broken_profiles = (
        without,
        _correction_payload(),
        _correction_payload(route="mask"),
        _correction_payload(route="sam_mask", extra=1),
    )
    for broken in broken_profiles:
        with pytest.raises(ValidationError):
            GenerationCorrectionSettings.model_validate(broken)


def test_attested_removal_prompt_only_without_the_global_edit_capability_is_refused() -> None:
    from pydantic import ValidationError

    from image_correction.config import GenerationCorrectionSettings

    with pytest.raises(ValidationError, match=r"needs permissions\.global_edit"):
        GenerationCorrectionSettings.model_validate(_correction_payload(route="prompt_only"))


def test_attested_removal_prompt_only_loads_with_global_edit_and_an_object_remove_grant() -> None:
    from image_correction.config import (
        GenerationAttestedRemovalSettings,
        GenerationCorrectionSettings,
    )
    from tests.config_factories import change_kind_ceiling_payload

    payload = _correction_payload(route="prompt_only")
    payload["mode"] = "after_generation"
    payload["provider_profile_id"] = "profile"
    payload["permissions"] = {
        "pose_change": False,
        "layout_change": False,
        "global_edit": True,
        "partial_result": False,
        "change_kind_ceiling": change_kind_ceiling_payload(global_edit=True),
    }
    loaded = GenerationCorrectionSettings.model_validate(payload)
    assert loaded.attested_removal == GenerationAttestedRemovalSettings(route="prompt_only")

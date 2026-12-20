"""Operation graph and routing tests with reconstructed or labelled fixture replies."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    RegionSelection,
    RequirementStatus,
)
from image_correction.change_kinds import ChangeKind, ChangeScope, grants_from_pairs
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_gate import PreEditorStatus, RequirementAuditCoordinator
from image_correction.correction_pipeline import SupportStatus
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.global_edits import approved_global_regions
from image_correction.masking import combine_masks
from image_correction.merged_vlm_service import CLAUDE_BUDGET_EXHAUSTED, MergedEscalationError
from image_correction.observation_audit import (
    ObservationAuditError,
    ObservationVerdict,
    assemble_audit_plan,
    edit_schema,
    parse_edit_proposals,
    render_edit_prompt,
    render_observation_prompt,
)
from image_correction.planner_attribution import untrusted_reason_code
from image_correction.requirement_ledger import (
    OPERATION_REPAIR_CHANGED,
    CoverageVerdict,
    ExtractionMethod,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    RequirementLedger,
    RequirementPlannerPayload,
    analyse_planner_reply,
    ledger_from_planner_payload,
    operation_facts,
    repair_changes_operation_declarations,
)
from image_correction.requirement_planner import PlannerProviderError, PlannerProviderKind
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.support_assembly import (
    CandidateApproval,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from image_correction.support_preview import (
    FrozenSupportPreview,
    PluralCandidateApproval,
    create_support_preview,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import make_requirement_planner_service
from tests.support.planner_payload import prompt_envelope
from tests.unit.merged_vlm_escalation_doubles import RouteCall, RouteDouble, oracle_reply
from tests.unit.test_correction_gate import ScriptedAuditor, _gate_invocation
from tests.unit.test_correction_gate_prior import coordinator, with_prior
from tests.unit.test_count_removal import T1_PROMPT as _T1_PROMPT
from tests.unit.test_count_removal import t1_ledger as _t1_ledger
from tests.unit.test_merged_vlm_escalation_service import execute, outage, run
from tests.unit.test_requirement_planner import ScriptedProvider, invocation
from tests.unit.test_source_selectors import _count_reply, _replacement_reply, _reply, _row
from tests.unit.test_support_assembly import (
    NATIVE_ONLY_PRESERVATION,
    SamExecutor,
    _mask,
)
from tests.unit.test_support_assembly import (
    _request as support_request,
)
from tests.unit.test_support_preview import settings as preview_settings

ATTR_02 = "Change her jacket from blue to dark green."


def _payload(*rows: dict[str, Any]) -> dict[str, Any]:
    return {
        "contract_version": "5",
        "coverage_complete": True,
        "requirements": list(rows),
        "non_visual": [],
        "source_selectors": [],
    }


def _jacket(change_kind: str = "object_replace") -> dict[str, Any]:
    # Reconstructed from the saved first attempt's two tagged coordinates, not the raw reply.
    assert (ATTR_02[7:17], ATTR_02[31:41]) == ("her jacket", "dark green")
    return _payload(
        _row(ATTR_02[7:17], "entity", change_kind),
        _row(ATTR_02[31:41], "attribute", "attribute", depends_on=[0], negative_target="none"),
    )


def _bind(prompt: str, body: dict[str, Any], *, edit: bool = True) -> RequirementLedger:
    original = prompt_envelope(prompt)
    payload = RequirementPlannerPayload.model_validate(body)
    analysis = analyse_planner_reply(original, payload, edit_instruction=edit)
    return ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=edit,
        order_verdicts=None,
        analysis=analysis,
    )


def _diagnostics(ledger: RequirementLedger) -> set[str]:
    return {issue.code for issue in ledger.diagnostics}


def test_reconstructed_attr_02_stops_before_trust_with_exact_operation_coordinate() -> None:
    original = prompt_envelope(ATTR_02)
    payload = RequirementPlannerPayload.model_validate(_jacket())
    analysis = analyse_planner_reply(original, payload, edit_instruction=True)
    assert analysis.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    (issue,) = analysis.detail.issues
    assert (issue.code, issue.item, issue.role, issue.start, issue.end) == (
        "operation_missing_destination",
        0,
        "operation_source",
        7,
        17,
    )
    assert "her jacket" not in analysis.detail.model_dump_json()
    ledger = _bind(ATTR_02, _jacket())
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert _diagnostics(ledger) == {"planner_operation_missing_destination"}
    assert _bind(ATTR_02, _jacket(), edit=False).coverage_verdict is CoverageVerdict.TRUSTED


@pytest.mark.parametrize("endpoints", ["same_span", "overlap", "multiple", "owners"])
def test_swap_endpoints_and_operation_owners_must_be_distinct(endpoints: str) -> None:
    rows = [
        _row("fox", "entity", "object_replace"),
        _row("wolf", "entity", "object_add"),
        _row("with", "relation", "object_replace", depends_on=[0, 1], negative_target="none"),
    ]
    prompt = "fox with wolf and lynx"
    if endpoints == "same_span":
        rows[1]["excerpt"] = "fox"
    elif endpoints == "overlap":
        prompt = "red fox with lynx"
        rows[0]["excerpt"] = "red fox"
        rows[1]["excerpt"] = "fox"
    else:
        rows += [
            _row("lynx", "entity", "object_add" if endpoints == "multiple" else "object_replace")
        ]
        rows[2]["depends_on"].append(3)
    assert "planner_operation_endpoint_conflict" in _diagnostics(_bind(prompt, _payload(*rows)))


@pytest.mark.parametrize(
    "raw,source_text,destination_text,second_segment",
    [
        ("fox with FOX", "fox", "FOX", False),
        ("café with CAFE\u0301", "café", "CAFE\u0301", False),
        ("Remove the fox. Replace it with a fox.", "fox", "fox", True),
    ],
)
def test_same_word_swap_endpoints_are_distinct_by_bound_span(
    raw: str, source_text: str, destination_text: str, second_segment: bool
) -> None:
    dest_segment = int(second_segment)
    body = _payload(
        _row(source_text, "entity", "object_replace"),
        {**_row(destination_text, "entity", "object_add"), "segment": dest_segment},
        {
            **_row("with", "relation", "object_replace", depends_on=[0, 1], negative_target="none"),
            "segment": dest_segment,
        },
    )
    ledger = _bind(raw, body)
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED, ledger.diagnostics
    source = next(
        row
        for row in ledger.requirements
        if row.change_kind is ChangeKind.OBJECT_REPLACE and row.kind.value == "entity"
    )
    dest = next(row for row in ledger.requirements if row.change_kind is ChangeKind.OBJECT_ADD)
    assert source.id != dest.id and source.source.start == raw.find(source_text)
    assert dest.source.start == raw.rfind(destination_text)
    assert operation_facts(ledger).replacements.sources[dest.id] == source.id


@pytest.mark.parametrize("target", [0, 1, None])
def test_property_stays_on_the_destination_of_a_true_swap(target: int | None) -> None:
    prompt = "fox with blue wolf"
    body = _payload(
        _row("fox", "entity", "object_replace"),
        _row("wolf", "entity", "object_add"),
        _row("with", "relation", "object_replace", depends_on=[0, 1], negative_target="none"),
        _row(
            "blue",
            "attribute",
            "attribute",
            depends_on=[] if target is None else [target],
            negative_target="none",
        ),
    )
    ledger = _bind(prompt, body)
    if target == 1:
        assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
        assert not operation_facts(ledger).attribute_targets
    else:
        assert "planner_operation_attachment_conflict" in _diagnostics(ledger)


@pytest.mark.parametrize(
    "case,prompt,entity,rest",
    [
        ("cnt-01", "three pears on plate", "plate", ("three pears", "count", "count", [0])),
        ("obj-01", "plant beside sill", "sill", ("plant", "entity", "object_add", None)),
        ("vn-03", "Landmark 81 sau cô ấy", "cô ấy", ("Landmark 81", "entity", "object_add", None)),
        ("vn-04", "đổi nền sau bàn", "bàn", ("đổi nền", "global", "background", None)),
    ],
)
def test_retained_context_cannot_seed_a_swap(
    case: str, prompt: str, entity: str, rest: tuple[str, str, str, list[int] | None]
) -> None:
    excerpt, kind, change, depends = rest
    dependent = {} if depends is None else {"depends_on": depends, "negative_target": "none"}
    body = _payload(
        _row(entity, "entity", "object_replace"), _row(excerpt, kind, change, **dependent)
    )
    assert "planner_operation_missing_destination" in _diagnostics(_bind(prompt, body)), case
    body["requirements"][0]["change_kind"] = "layout"
    assert _bind(prompt, body).coverage_verdict is CoverageVerdict.TRUSTED, case


@given(
    roles=st.sampled_from([(0, 1), (0,), (1,), (0, 1, 3)]),
    order=st.permutations((0, 1, 2, 3)),
    prompt_parts=st.sampled_from(
        [
            ("mì", "thành", "phở", "bàn"),
            ("mi", "thanh", "pho", "ban"),
            ("fox", "thành", "wolf", "desk"),
        ]
    ),
)
def test_unique_typed_swap_roles_are_invariant_under_permutation(
    roles: tuple[int, ...], order: list[int], prompt_parts: tuple[str, str, str, str]
) -> None:
    source, link, destination, other = prompt_parts
    prompt = " ".join(prompt_parts)
    rows = [
        _row(source, "entity", "object_replace"),
        _row(destination, "entity", "object_add"),
        _row(link, "relation", "object_replace", depends_on=list(roles), negative_target="none"),
        _row(other, "entity", "object_add"),
    ]
    expected = _bind(prompt, _payload(*rows))
    index = {item: position for position, item in enumerate(order)}
    rows[2]["depends_on"] = [index[item] for item in roles]
    permuted = _bind(prompt, _payload(*(rows[item] for item in order)))
    assert _diagnostics(expected) == _diagnostics(permuted)
    assert (permuted.coverage_verdict is CoverageVerdict.TRUSTED) == (roles == (0, 1))


@pytest.mark.parametrize("delta", ["same", "permute", "retag", "bad_index", "edge", "destination"])
def test_operation_repair_compares_declared_roles_and_edges(delta: str) -> None:
    before = RequirementPlannerPayload.model_validate(_jacket())
    body = _jacket()
    rows = body["requirements"]
    if delta == "permute":
        rows.reverse()
        rows[0]["depends_on"] = [1]
    elif delta == "retag":
        rows[0]["change_kind"] = "attribute"
    elif delta == "bad_index":
        rows[1]["depends_on"] = [2]
        with pytest.raises(ValidationError, match="planner_binding_range"):
            RequirementPlannerPayload.model_validate(body)
        return
    elif delta == "edge":
        rows[1]["depends_on"] = []
    elif delta == "destination":
        rows.append(_row("blue", "entity", "object_add"))
        rows[1]["depends_on"] = [2]
    assert repair_changes_operation_declarations(
        prompt_envelope(ATTR_02), before, RequirementPlannerPayload.model_validate(body)
    ) == (delta not in {"same", "permute"})


def test_vn_02_and_counted_and_contextual_selector_controls() -> None:
    prompt, swap = _replacement_reply([1, 2])
    assert _bind(prompt, swap).source_selectors
    assert _bind("Remove one of the birds from the wire.", _count_reply()).source_selectors
    assert _bind("Remove the bicycle leaning against the wall.", _reply()).source_selectors
    for text in ("Take away the hat.", "Leave out the logo."):
        entity = text.split()[-1].rstrip(".")
        body = _payload(
            _row(entity, "entity", "object_remove"),
            _row(
                text,
                "negative",
                "object_remove",
                requested_edit=True,
                depends_on=[0],
                negative_target=0,
            ),
        )
        assert _bind(text, body).coverage_verdict is CoverageVerdict.TRUSTED


@pytest.mark.asyncio
@pytest.mark.parametrize("repair_cap", [1, 2, 3])
async def test_standalone_operation_refusal_preserves_lineage_and_cap(
    repair_cap: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(_jacket()), json.dumps(_jacket("layout"))]
    )
    prompts = []
    complete = provider.complete

    async def record(**kwargs: Any) -> Any:
        prompts.append(kwargs["prompt"])
        return await complete(**kwargs)

    monkeypatch.setattr(provider, "complete", record)
    # Decision 1011: the service has one backend, so no other provider can answer after the
    # refusal; the refusal ends in review on that backend's own reply.
    service = make_requirement_planner_service(
        qwen=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=repair_cap,
    )
    result = await service.plan(
        invocation(raw=ATTR_02, allow_cloud=True).model_copy(update={"edit_instruction": True})
    )
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert untrusted_reason_code(result.ledger) == "planner_operation_missing_destination"
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR][:repair_cap]
    if repair_cap >= 2:
        assert OPERATION_REPAIR_CHANGED in _diagnostics(result.ledger)
        assert result.ledger.planner_attempts[-1].outcome is PlannerAttemptOutcome.DOMAIN_FAILURE
        assert "operation_missing_destination" in prompts[-1].user_text


@pytest.mark.asyncio
async def test_standalone_operation_reason_survives_repair_deadline() -> None:
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL,
        [json.dumps(_jacket()), PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)],
    )
    planner = make_requirement_planner_service(
        qwen=provider, include_source_image=False, primary_repair_attempts=0, max_attempts=2
    )
    result = await planner.plan(
        invocation(raw=ATTR_02).model_copy(update={"edit_instruction": True})
    )
    assert untrusted_reason_code(result.ledger) == "planner_operation_missing_destination"
    assert [attempt.outcome for attempt in result.ledger.planner_attempts] == [
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        PlannerAttemptOutcome.DEADLINE_EXCEEDED,
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("repairs", [0, 1])
async def test_cloud_first_standalone_uses_existing_operation_repair_allowance(
    repairs: int,
) -> None:
    primary = ScriptedProvider(
        PlannerProviderKind.GEMINI, [json.dumps(_jacket()), json.dumps(_jacket("layout"))]
    )
    planner = make_requirement_planner_service(
        qwen=primary, include_source_image=False, primary_repair_attempts=repairs, max_attempts=3
    )
    result = await planner.plan(
        invocation(raw=ATTR_02, allow_cloud=True).model_copy(update={"edit_instruction": True})
    )
    assert untrusted_reason_code(result.ledger) == "planner_operation_missing_destination"
    assert primary.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR][: 1 + repairs]
    assert (OPERATION_REPAIR_CHANGED in _diagnostics(result.ledger)) is bool(repairs)


def _hosted_jacket_reply(call: RouteCall) -> str:
    root = json.loads(oracle_reply(call, {}))
    body = _jacket("layout" if call.repair else "object_replace")
    del body["contract_version"]
    root["plan"] = body
    return json.dumps(root)


@pytest.mark.parametrize("repair_attempts", [0, 1])
def test_hosted_merged_operation_refusal_sends_typed_feedback_and_rejects_retag(
    repair_attempts: int,
) -> None:
    route = RouteDouble(default=_hosted_jacket_reply, repair_attempts=repair_attempts, primary=True)
    result = run(
        execute(
            outage(),
            route,
            ATTR_02,
            mode="edit",
            edit_instruction=True,
            concepts=(),
            local_attempts=None,
            local_timeout_seconds=None,
        )
    )
    assert not result.ledger_trusted
    assert untrusted_reason_code(result.ledger) == "planner_operation_missing_destination"
    assert [call.repair for call in route.calls] == [False, True][: 1 + repair_attempts]
    if repair_attempts:
        assert result.failure == OPERATION_REPAIR_CHANGED
        assert json.loads(route.calls[-1].user_text)["issues"] == ["operation_missing_destination"]
    else:
        assert result.failure == "operation_missing_destination"


@pytest.mark.parametrize("repair_sent", [False, True], ids=["budget", "deadline"])
def test_hosted_operation_reason_survives_budget_or_repair_deadline(repair_sent: bool) -> None:
    refused = (
        MergedEscalationError(
            "claude_deadline_exceeded", PlannerAttemptOutcome.DEADLINE_EXCEEDED, sent=True
        )
        if repair_sent
        else MergedEscalationError(
            CLAUDE_BUDGET_EXHAUSTED,
            PlannerAttemptOutcome.RATE_LIMITED,
            sent=False,
            escalation_failure_code=PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        )
    )
    route = RouteDouble(steps=(_hosted_jacket_reply, refused), primary=True)
    result = run(
        execute(
            outage(),
            route,
            ATTR_02,
            mode="edit",
            edit_instruction=True,
            concepts=(),
            local_attempts=None,
            local_timeout_seconds=None,
        )
    )
    assert untrusted_reason_code(result.ledger) == "planner_operation_missing_destination"
    assert result.attempts[-1].outcome is refused.outcome
    assert result.call.escalation.claude_calls == 1 + repair_sent


def test_merged_edit_transport_uses_typed_instruction_for_operation_guidance() -> None:
    route = RouteDouble(default=_hosted_jacket_reply, repair_attempts=0)
    result = run(
        execute(outage(), route, ATTR_02, mode="edit", edit_instruction=False, concepts=())
    )
    assert result.ledger_trusted
    assert "An in-place attribute binds" not in route.calls[0].system_text


@pytest.mark.asyncio
@pytest.mark.parametrize("reuse", [False, True])
async def test_current_and_reused_operation_failures_stop_before_audit(
    project_tmp: Path, reuse: bool
) -> None:
    gate_input = _gate_invocation(project_tmp)
    request = gate_input.request.model_copy(
        update={"original_prompt": ATTR_02, "edit_job": "edit-v1"}
    )
    gate_input = replace(
        gate_input,
        request=request,
        audit=replace(gate_input.audit, request=request),
        planning=gate_input.planning.model_copy(
            update={"edit_instruction": True, "original_prompt": prompt_envelope(ATTR_02)}
        ),
    )
    auditor = ScriptedAuditor(mode="fail")
    if reuse:
        untyped_ledger = _bind(ATTR_02, _jacket(), edit=False)
        with pytest.raises(ValueError, match="gate prior edit intent does not match"):
            with_prior(gate_input, ledger=untyped_ledger)
        # The stored document claims trust for an incomplete replacement. Keep the graph
        # and stamp the typed wire marker so the gate must recheck the operation itself.
        ledger = RequirementLedger.model_validate(
            untyped_ledger.model_dump() | {"edit_job": request.edit_job}
        )
        assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
        digest = ledger.sha256
        result = await coordinator(auditor).run(with_prior(gate_input, ledger=ledger))
        assert result.ledger_sha256 == digest == ledger.sha256
    else:
        provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(_jacket())])
        service = make_requirement_planner_service(
            qwen=provider, include_source_image=False, primary_repair_attempts=0, max_attempts=1
        )
        result = await RequirementAuditCoordinator(planner=service, auditor=auditor).run(gate_input)
    assert result.status is PreEditorStatus.NEEDS_REVIEW
    assert result.reason_codes == ("operation_missing_destination",)
    assert auditor.calls == 0


@pytest.mark.parametrize(
    "candidates", [None, 0, 1, 2], ids=["absent", "no-mask", "one", "ambiguous"]
)
def test_bound_attribute_offer_and_assembly_use_the_retained_entity(candidates: int | None) -> None:
    source_visible = candidates is not None
    ledger = _bind(ATTR_02, _jacket("attribute"))
    index = next(i for i, row in enumerate(ledger.requirements) if row.kind.value == "attribute")
    (target,) = ledger.requirements[index].depends_on
    policy = CorrectionPolicy()
    fields = edit_schema(ledger, (index,), policy)["properties"][f"r{index}"]["properties"]
    assert fields["action"]["enum"] == ["existing_object:attribute", "needs_human"]
    assert fields["target_requirement_id"]["const"] == target
    assert fields["target"]["const"] == "her jacket"
    denied = CorrectionPolicy(
        change_kinds=grants_from_pairs({(ChangeKind.OBJECT_ADD, ChangeScope.TARGET)})
    )
    assert edit_schema(ledger, (index,), denied)["properties"][f"r{index}"]["properties"]["action"][
        "enum"
    ] == ["needs_human"]
    reply = {
        "requirement": "dark green",
        "instruction": "Make the jacket dark green.",
        "action": "existing_object:attribute",
        "target": "her jacket",
        "target_requirement_id": target,
        "selection": "one",
    }
    for wrong in (
        {"target": "a shirt"},
        {"target_requirement_id": "otro"},
        {"action": "whole_image"},
    ):
        with pytest.raises(ObservationAuditError):
            parse_edit_proposals(ledger, {f"r{index}": {**reply, **wrong}}, (index,), policy)
    proposals = parse_edit_proposals(ledger, {f"r{index}": reply}, (index,), policy)
    verdicts = tuple(
        ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Blue")
        if i == index
        else ObservationVerdict(
            RequirementStatus.SATISFIED if source_visible else RequirementStatus.VIOLATED,
            ObservationType.VISIBLE if source_visible else ObservationType.NOT_OBSERVED,
            "Source presence",
        )
        for i in range(len(ledger.requirements))
    )
    payload = assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals)
    if not source_visible:
        assert payload["recommendation"] == "review" and not payload["edits"]
        return
    request = support_request()
    context = AuditPlanValidationContext(original_prompt=ATTR_02, policy=request.policy)
    attachment = ImageManifestEntry(
        label="SOURCE",
        image_id="source-1",
        sha256=request.reviewed_plan.provenance.source_sha256,
        width=8,
        height=8,
    )
    observation, _ = render_observation_prompt(
        ledger=ledger,
        original_prompt=ATTR_02,
        source=attachment,
        not_applicable_kinds=("attribute", "identity", "event", "global"),
    )
    proposal_prompt, _ = render_edit_prompt(
        ledger=ledger,
        verdicts=verdicts,
        violated_indices=(index,),
        original_prompt=ATTR_02,
        policy=request.policy,
        source=attachment,
    )
    assert json.loads(observation.user_text)["protocol_revision"] == "OBSERVATION_AUDIT_OBSERVE_V08"
    assert (
        json.loads(proposal_prompt.user_text)["protocol_revision"] == "OBSERVATION_AUDIT_EDIT_V26"
    )
    plan = AuditPlan.validate_payload(payload, context=context)
    (edit,) = plan.edits
    (region,) = plan.regions
    assert edit.operation is EditOperationKind.ATTRIBUTE
    assert (region.selection, region.sam_text) == (RegionSelection.ONE, "her jacket")
    assert reconcile_audit_plan(ledger, plan).edit_authorized

    forged = plan.model_copy(update={"regions": (region.model_copy(update={"sam_text": "shirt"}),)})
    assert reconcile_audit_plan(ledger, forged).reason_codes == ("audit_attribute_binding_changed",)

    digest = canonical_plan_sha256(plan)
    provenance = request.reviewed_plan.provenance.model_copy(
        update={
            "plan_sha256": digest,
            "prompt_sha256": hashlib.sha256(ATTR_02.encode()).hexdigest(),
        }
    )
    assert request.evidence is not None and candidates is not None
    request = replace(
        request,
        reviewed_plan=ReviewedPlanReplay(plan=plan, provenance=provenance),
        evidence=replace(request.evidence, plan_sha256=digest),
    )
    masks = (_mask((0, 0, 3, 8)), _mask((5, 0, 8, 8)))[:candidates]
    sam = SamExecutor(masks, status="detected" if masks else "not_detected")
    if candidates == 1:
        sam_response = sam.response_for(
            type(
                "Work",
                (),
                {
                    "request": type(
                        "Req",
                        (),
                        {
                            "request_id": f"support-{digest[:24]}",
                            "image_id": request.source_image_id,
                            "queries": [type("Q", (), {"query_id": region.id})()],
                        },
                    )()
                },
            )()
        )
        from image_correction.support_assembly import _sam_response_sha256

        request = replace(
            request,
            evidence=replace(
                request.evidence,
                accepted_candidates={
                    region.id: CandidateApproval(
                        candidate_id="candidate-1",
                        sam_response_sha256=_sam_response_sha256(sam_response),
                    )
                },
            ),
        )
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    if candidates == 1:
        assert sam.calls == 1
        assert work.support_status is SupportStatus.READY
        assert work.edit_request is not None and work.edit_request.native_mask is not None
        assert work.edit_request.native_mask.image.data == masks[0]
    else:
        assert sam.calls == 0
        assert work.support_status is SupportStatus.NEEDS_REVIEW
        assert work.support_reason_code == "candidate_approval_incomplete"
        assert work.edit_request is None


def _with_plural_approval(
    request: SupportAssemblyRequest, sam: SamExecutor
) -> SupportAssemblyRequest:
    assert request.evidence is not None
    request = replace(request, support_preview_settings=preview_settings())
    frozen = create_support_preview(request, sam, max_bytes=1_000_000)
    preview = FrozenSupportPreview.model_validate_json(frozen, strict=True)
    assert preview.sam_response_sha256 is not None
    (preview_region,) = preview.regions
    assert len(preview_region.candidate_ids) == len(sam.masks)
    approval = PluralCandidateApproval(
        region_id=preview_region.region_id,
        candidate_ids=preview_region.candidate_ids,
        sam_response_sha256=preview.sam_response_sha256,
        approve_envelope=False,
    )
    return replace(
        request,
        frozen_support_preview=frozen,
        evidence=replace(
            request.evidence,
            preview_artifact_id="preview-1",
            preview_sha256=hashlib.sha256(frozen).hexdigest(),
            plural_candidates={preview_region.region_id: approval},
        ),
    )


def _attribute_payload(
    ledger: RequirementLedger,
    *,
    box: tuple[float, float, float, float] | None = None,
    selection: str = "one",
) -> dict[str, Any]:
    (attribute, target) = next(iter(operation_facts(ledger).attribute_targets.items()))
    by_id = {row.id: row for row in ledger.requirements}
    index = ledger.requirements.index(by_id[attribute])
    proposal = {
        "requirement": by_id[attribute].text,
        "instruction": "Apply the property to the bound target.",
        "action": "existing_object:attribute",
        "target": by_id[target].text,
        "target_requirement_id": target,
        "selection": selection,
    }
    proposals = parse_edit_proposals(ledger, {f"r{index}": proposal}, (index,), CorrectionPolicy())
    if box is not None:
        proposals[index] = replace(proposals[index], source_selector_box=box)
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if row.id == attribute else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Observed in the source image",
        )
        for row in ledger.requirements
    )
    return assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals)


@pytest.mark.parametrize(
    "raw,target,property_name,count,roi,expected_selection",
    [
        (ATTR_02, "her jacket", "dark green", None, False, RegionSelection.ONE),
        ("Make all red cars blue.", "red cars", "blue", None, False, RegionSelection.ALL),
        (
            "Make the three red cars blue.",
            "three red cars",
            "blue",
            "three",
            False,
            RegionSelection.ALL,
        ),
        (
            "Make the two red cars in front blue.",
            "red cars in front",
            "blue",
            "two",
            False,
            RegionSelection.ALL,
        ),
        ("Doi ca ba xe do sang xanh.", "ba xe do", "xanh", "ba", False, RegionSelection.ALL),
        (ATTR_02, "her jacket", "dark green", None, True, RegionSelection.ROI),
    ],
    ids=["singular", "all", "three-car-replay", "bound-subgroup", "vietnamese", "roi"],
)
def test_bound_attribute_region_preserves_grounded_scope(
    raw: str,
    target: str,
    property_name: str,
    count: str | None,
    roi: bool,
    expected_selection: RegionSelection,
) -> None:
    rows = [
        _row(target, "entity", "attribute"),
        _row(property_name, "attribute", "attribute", depends_on=[0], negative_target="none"),
    ]
    if count is not None:
        rows.append(_row(count, "count", "count", depends_on=[0], negative_target="none"))
    ledger = _bind(raw, _payload(*rows))
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED, ledger.diagnostics
    box = (0.0, 0.0, 0.375, 1.0) if roi else None
    payload = _attribute_payload(
        ledger,
        box=box,
        selection="one" if expected_selection is RegionSelection.ONE else "all",
    )
    request = support_request()
    context = AuditPlanValidationContext(original_prompt=raw, policy=request.policy)
    plan = AuditPlan.validate_payload(payload, context=context)
    (region,) = plan.regions
    assert region.sam_text == target
    assert region.selection is expected_selection
    assert region.selector_box_xyxy_norm == region.source_selector_box_xyxy_norm == box
    assert reconcile_audit_plan(ledger, plan).edit_authorized
    if roi:
        payload["regions"][0]["selector_box_xyxy_norm"] = None
        payload["regions"][0]["source_selector_box_xyxy_norm"] = None
        ungrounded = AuditPlan.validate_payload(payload, context=context)
        assert not reconcile_audit_plan(ledger, ungrounded).edit_authorized
    if count != "three":
        return

    masks = (_mask((0, 0, 2, 8)), _mask((3, 0, 5, 8)), _mask((6, 0, 8, 8)))
    sam = SamExecutor(masks)
    digest = canonical_plan_sha256(plan)
    assert request.evidence is not None
    request = replace(
        request,
        reviewed_plan=ReviewedPlanReplay(
            plan=plan,
            provenance=request.reviewed_plan.provenance.model_copy(
                update={
                    "plan_sha256": digest,
                    "prompt_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                }
            ),
        ),
        evidence=replace(request.evidence, plan_sha256=digest),
    )
    request = _with_plural_approval(request, sam)
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    assert work.edit_request.native_mask.image.data == combine_masks(masks, width=8, height=8).png


def test_bound_attribute_cannot_change_grounding_or_use_removal_count() -> None:
    raw = "Make two of the three red cars blue."
    unbound_subset = _bind(
        raw,
        _payload(
            _row("three red cars", "entity", "attribute"),
            _row("two of", "count", "attribute", depends_on=[0], negative_target="none"),
            _row("blue", "attribute", "attribute", depends_on=[0], negative_target="none"),
        ),
    )
    assert unbound_subset.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_operation_attachment_conflict" in _diagnostics(unbound_subset)

    ledger = _bind(ATTR_02, _jacket("attribute"))
    payload = _attribute_payload(ledger)
    context = AuditPlanValidationContext(original_prompt=ATTR_02, policy=CorrectionPolicy())
    plan = AuditPlan.validate_payload(payload, context=context)
    (region,) = plan.regions
    for changes in (
        {"target_entity_ids": ("other",)},
        {"sam_text": "shirt"},
        {"selection": RegionSelection.COUNT},
    ):
        tampered = plan.model_copy(update={"regions": (region.model_copy(update=changes),)})
        assert reconcile_audit_plan(ledger, tampered).reason_codes == (
            "audit_attribute_binding_changed",
        )
    payload["schema_version"] = "0.7"
    payload["regions"][0].update(selection="count", selection_count=2)
    with pytest.raises(ValidationError, match="own REMOVE edit"):
        AuditPlan.validate_payload(payload, context=context)


def test_global_attribute_uses_global_requirement_and_policy() -> None:
    raw = "Make the whole image dark green."
    local = _bind(
        raw, _payload(_row(raw, "attribute", "attribute", depends_on=[], negative_target="none"))
    )
    assert local.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_operation_attachment_conflict" in _diagnostics(local)
    trusted = _bind(raw, _payload(_row(raw, "global", "attribute")))
    assert trusted.coverage_verdict is CoverageVerdict.TRUSTED
    assert not operation_facts(trusted).attribute_targets
    grant = grants_from_pairs({(ChangeKind.ATTRIBUTE, ChangeScope.WHOLE_IMAGE)})
    allowed = CorrectionPolicy(allow_global_edit=True, change_kinds=grant)
    reply = {
        "r0": {
            "requirement": raw,
            "target": "scene",
            "instruction": raw,
            "action": "whole_image",
        }
    }
    denied = CorrectionPolicy(allow_global_edit=False)
    with pytest.raises(ObservationAuditError, match="global_edit_not_permitted"):
        parse_edit_proposals(trusted, reply, (0,), denied)
    proposals = parse_edit_proposals(trusted, reply, (0,), allowed)
    result = assemble_audit_plan(
        ledger=trusted,
        verdicts=(
            ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Old color"),
        ),
        proposals=proposals,
    )
    plan = AuditPlan.validate_payload(
        result, context=AuditPlanValidationContext(original_prompt=raw, policy=allowed)
    )
    (edit,) = plan.edits
    assert edit.operation is EditOperationKind.GLOBAL
    assert edit.change_kind is ChangeKind.ATTRIBUTE
    assert approved_global_regions(plan, request_permission=True, deployment_permission=True)
    with pytest.raises(ValueError, match="global_edit_not_permitted"):
        approved_global_regions(plan, request_permission=True, deployment_permission=False)


@pytest.mark.parametrize("swap", [False, True], ids=["add", "selector-swap"])
def test_attribute_owned_by_add_or_swap_keeps_its_action(swap: bool) -> None:
    if swap:
        raw, body = _replacement_reply([1, 2])
        raw = raw.replace("bát phở bò", "bát phở bò nóng")
        body["requirements"].append(
            _row("nóng", "attribute", "attribute", depends_on=[1], negative_target="none")
        )
    else:
        raw = "Add a blue bowl."
        body = _payload(
            _row("bowl", "entity", "object_add"),
            _row("blue", "attribute", "attribute", depends_on=[0], negative_target="none"),
        )
    ledger = _bind(raw, body)
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED, ledger.diagnostics
    assert not operation_facts(ledger).attribute_targets
    attr = next(row for row in ledger.requirements if row.kind.value == "attribute")
    index = ledger.requirements.index(attr)
    schema = edit_schema(ledger, (index,), CorrectionPolicy())["properties"][f"r{index}"]
    action = "existing_object:replace" if swap else "add_missing_object"
    target = attr.depends_on[0]
    if swap:
        (selector,) = ledger.source_selectors
        target = selector.source_target
        assert "source_selector_box_xyxy_norm" in schema["required"]
        assert operation_facts(ledger).replacements.sources[attr.id] == target
        reply = {"source_selector_box_xyxy_norm": [0.0, 0.0, 0.375, 1.0]}
    else:
        reply = {}
    assert schema["properties"]["action"]["enum"] == [action, "needs_human"]
    assert schema["properties"]["target_requirement_id"]["const"] == target
    reply.update(
        requirement=attr.text,
        instruction=raw,
        action=action,
        target=next(row.text for row in ledger.requirements if row.id == target),
        target_requirement_id=target,
    )
    proposals = parse_edit_proposals(ledger, {f"r{index}": reply}, (index,), CorrectionPolicy())
    assert proposals[index].attribute_target_id is None


_ATTR_02_R4_LEDGER: dict[str, Any] = {
    "contract_version": "3",
    "planner_payload_version": "6",
    "stage": "requirement_ledger",
    "ledger_id": "ledger_027f0d0d5a32907003ed45c0",
    "original_prompt_id": "lr779-edit-attr-02-r4-edit-attr-02-original",
    "original_prompt_sha256": "027f0d0d5a32907003ed45c005eb68a9ed8a2830ea75134bcd1943dcd4465c3a",
    "enhanced_prompt_id": None,
    "enhanced_prompt_sha256": None,
    "status": "complete",
    "coverage_verdict": "trusted",
    "model_coverage_complete": True,
    "upgraded_from_version": None,
    "requirements": [
        {
            "model_atomic": True,
            "id": "req_135fdf3ef008ca8cb76dbbe5",
            "kind": "entity",
            "text": "jacket",
            "mandatory": True,
            "source": {
                "prompt_id": "lr779-edit-attr-02-r4-edit-attr-02-original",
                "prompt_sha256": "027f0d0d5a32907003ed45c005eb68a9ed8a2830ea75134bcd1943dcd4465c3a",
                "locator": "sentence[1][11:17]",
                "start": 11,
                "end": 17,
                "excerpt": "jacket",
                "excerpt_sha256": (
                    "554f4d3dafc80844871aa1654e0a7af8c15ff07f5b6a53b5a7de79324747c6dc"
                ),
                "extraction_method": "claude",
                "provider_id": "claude",
            },
            "depends_on": [],
            "change_kind": "attribute",
        },
        {
            "model_atomic": True,
            "id": "req_4b9af749048fdd47958ca13a",
            "kind": "attribute",
            "text": "dark green",
            "mandatory": True,
            "source": {
                "prompt_id": "lr779-edit-attr-02-r4-edit-attr-02-original",
                "prompt_sha256": "027f0d0d5a32907003ed45c005eb68a9ed8a2830ea75134bcd1943dcd4465c3a",
                "locator": "sentence[1][31:41]",
                "start": 31,
                "end": 41,
                "excerpt": "dark green",
                "excerpt_sha256": (
                    "bacd15b55be48339ef074e8c3431d4b1968516dc97351dac44387c5d36a82ed9"
                ),
                "extraction_method": "claude",
                "provider_id": "claude",
            },
            "depends_on": ["req_135fdf3ef008ca8cb76dbbe5"],
            "binding_evidence": "explicit_no_inference",
            "change_kind": "attribute",
        },
    ],
    "diagnostics": [],
    "folded_fragments": [
        {
            "reason": "edit_verb_event",
            "kind": "event",
            "start": 0,
            "end": 6,
            "change_kind": "attribute",
            "model_carriers": ["req_135fdf3ef008ca8cb76dbbe5"],
        }
    ],
    "edit_job": "edit-v1",
}


def test_recorded_attr_02_r4_replay_selects_one_and_refuses_v13_without_selection() -> None:
    ledger = RequirementLedger.model_validate(_ATTR_02_R4_LEDGER)
    verdicts = (
        ObservationVerdict(
            RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "A woman wears a blue hooded rain jacket with a zip front.",
        ),
        ObservationVerdict(
            RequirementStatus.VIOLATED,
            ObservationType.VISIBLE,
            "The jacket is a bright-to-medium navy blue, not a dark green color.",
        ),
    )
    legacy_reply = {
        "r1": {
            "action": "existing_object:attribute",
            "instruction": (
                "Change the color of the woman's jacket from navy blue to dark green, "
                "leaving everything else unchanged."
            ),
            "requirement": "dark green",
            "target": "jacket",
            "target_requirement_id": "req_135fdf3ef008ca8cb76dbbe5",
        }
    }
    with pytest.raises(ObservationAuditError, match="edit proposal shape is invalid"):
        parse_edit_proposals(ledger, legacy_reply, (1,), CorrectionPolicy())

    v20_reply = {"r1": {**legacy_reply["r1"], "selection": "one"}}
    proposals = parse_edit_proposals(ledger, v20_reply, (1,), CorrectionPolicy())
    assert proposals[1].selection is RegionSelection.ONE
    plan = AuditPlan.validate_payload(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals),
        context=AuditPlanValidationContext(
            original_prompt="Change her jacket from blue to dark green.",
            policy=CorrectionPolicy(),
        ),
    )
    assert len(plan.regions) == 1
    assert plan.regions[0].selection is RegionSelection.ONE


def test_plural_removal_proposal_selects_all() -> None:
    raw = "Remove the people."
    ledger = _bind(
        raw,
        _payload(
            _row("people", "entity", "object_remove"),
            _row(
                "Remove the people",
                "negative",
                "object_remove",
                depends_on=[0],
                requested_edit=True,
                negative_target=0,
            ),
            _row(
                "Remove",
                "event",
                "object_remove",
                depends_on=[0],
                requested_edit=True,
                negative_target="none",
                covered_by=[1],
            ),
        ),
    )
    fields = edit_schema(ledger, (0,), CorrectionPolicy())["properties"]["r0"]["properties"]
    required_fields = edit_schema(ledger, (0,), CorrectionPolicy())["properties"]["r0"]["required"]
    row: dict[str, Any] = {
        "requirement": fields["requirement"]["const"],
        "action": "existing_object:remove",
        "target": "people",
        "selection": "all",
        "instruction": "Remove all visible people cleanly.",
    }
    if "target_requirement_id" in required_fields:
        row["target_requirement_id"] = fields["target_requirement_id"]["const"]
    proposals = parse_edit_proposals(ledger, {"r0": row}, (0,), CorrectionPolicy())
    assert proposals[0].selection is RegionSelection.ALL
    verdicts = (
        ObservationVerdict(
            RequirementStatus.VIOLATED,
            ObservationType.VISIBLE,
            "Several people are visible in the image.",
        ),
        ObservationVerdict(
            RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "People entity observed.",
        ),
    )
    plan = AuditPlan.validate_payload(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals),
        context=AuditPlanValidationContext(original_prompt=raw, policy=CorrectionPolicy()),
    )
    assert plan.regions[0].selection is RegionSelection.ALL


def test_counted_removal_keeps_count_selection() -> None:
    from image_correction.observation_audit import EditProposal

    ledger = _t1_ledger()
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == 0 else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Three cups are on the table.",
        )
        for i in range(len(ledger.requirements))
    )
    proposals = {
        0: EditProposal(
            "existing_object",
            "cups",
            EditOperationKind.REMOVE,
            "Remove one extra cup.",
            remove_count=1,
            selection=RegionSelection.ALL,
        )
    }
    plan = AuditPlan.validate_payload(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals),
        context=AuditPlanValidationContext(original_prompt=_T1_PROMPT, policy=CorrectionPolicy()),
    )
    assert plan.regions[0].selection is RegionSelection.COUNT


def _count_selection_for_property(remove_count: int, selection: str) -> RegionSelection:
    from image_correction.observation_audit import EditProposal

    ledger = _t1_ledger()
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == 0 else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Four cups are on the table.",
        )
        for i in range(len(ledger.requirements))
    )
    proposals = {
        0: EditProposal(
            "existing_object",
            "cups",
            EditOperationKind.REMOVE,
            "Remove two extra cups.",
            remove_count=remove_count,
            selection=RegionSelection(selection),
        )
    }
    plan = AuditPlan.validate_payload(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals),
        context=AuditPlanValidationContext(original_prompt=_T1_PROMPT, policy=CorrectionPolicy()),
    )
    return plan.regions[0].selection


@given(
    selection=st.sampled_from(["one", "all"]),
    has_box=st.booleans(),
    attested_target=st.booleans(),
)
def test_selection_mapping_property(selection: str, has_box: bool, attested_target: bool) -> None:
    if attested_target:
        raw = "A table with no hat."
        ledger = _bind(
            raw,
            _payload(
                _row("hat", "entity", None),
                _row("no hat", "negative", None, depends_on=[0], negative_target=0),
            ),
            edit=False,
        )
        hat_id = next(row.id for row in ledger.requirements if row.text == "hat")
        target_index = next(
            i for i, row in enumerate(ledger.requirements) if row.kind.value == "negative"
        )
        policy = CorrectionPolicy(
            change_kinds=grants_from_pairs({(ChangeKind.OBJECT_REMOVE, ChangeScope.TARGET)})
        )
        action = "existing_object:remove"
        attested_removals = {ledger.requirements[target_index].id: ChangeScope.TARGET}
        verdicts = tuple(
            ObservationVerdict(
                RequirementStatus.VIOLATED if i == target_index else RequirementStatus.SATISFIED,
                ObservationType.VISIBLE,
                "A hat is visible.",
            )
            for i in range(len(ledger.requirements))
        )
    else:
        raw = "Change the hat to blue."
        ledger = _bind(
            raw,
            _payload(
                _row("hat", "entity", "attribute"),
                _row("blue", "attribute", "attribute", depends_on=[0], negative_target="none"),
            ),
        )
        hat_id = next(row.id for row in ledger.requirements if row.text == "hat")
        target_index = next(
            i for i, row in enumerate(ledger.requirements) if row.kind.value == "attribute"
        )
        policy = CorrectionPolicy()
        action = "existing_object:attribute"
        attested_removals = {}
        verdicts = tuple(
            ObservationVerdict(
                RequirementStatus.VIOLATED if i == target_index else RequirementStatus.SATISFIED,
                ObservationType.VISIBLE,
                "The hat is red.",
            )
            for i in range(len(ledger.requirements))
        )
    target_req_id = ledger.requirements[target_index].id
    if has_box:
        from image_correction.requirement_ledger import BoundSourceSelector

        start = raw.index("hat")
        ledger = ledger.model_copy(
            update={
                "source_selectors": (
                    BoundSourceSelector(
                        segment=0,
                        start=start,
                        end=start + 3,
                        excerpt="hat",
                        edit_carrier=target_req_id,
                        source_target=hat_id,
                        retained_anchors=(),
                    ),
                )
            }
        )
    fields = edit_schema(ledger, (target_index,), policy, attested_removals=attested_removals)[
        "properties"
    ][f"r{target_index}"]["properties"]
    required_fields = edit_schema(
        ledger, (target_index,), policy, attested_removals=attested_removals
    )["properties"][f"r{target_index}"]["required"]
    row: dict[str, Any] = {
        "requirement": fields["requirement"]["const"],
        "action": action,
        "target": "hat",
        "instruction": "Apply edit to the hat.",
    }
    if "target_requirement_id" in required_fields:
        row["target_requirement_id"] = hat_id
    if "source_selector_box_xyxy_norm" in required_fields:
        row["source_selector_box_xyxy_norm"] = [0.1, 0.1, 0.5, 0.5]
    if "selection" in required_fields:
        row["selection"] = selection
    proposals = parse_edit_proposals(
        ledger,
        {f"r{target_index}": row},
        (target_index,),
        policy,
        attested_removals=attested_removals,
    )
    plan = AuditPlan.validate_payload(
        assemble_audit_plan(
            ledger=ledger,
            verdicts=verdicts,
            proposals=proposals,
            attested_removals=attested_removals,
        ),
        context=AuditPlanValidationContext(
            original_prompt=raw,
            policy=policy,
            attested_requirement_ids=frozenset(attested_removals),
        ),
    )
    if has_box:
        assert plan.regions[0].selection is RegionSelection.ROI
    elif attested_target:
        assert plan.regions[0].selection is RegionSelection.ALL
    else:
        assert plan.regions[0].selection is RegionSelection(selection)
    assert _count_selection_for_property(2, selection) is RegionSelection.COUNT

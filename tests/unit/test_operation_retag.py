"""Decision 856, with reconstructed graph evidence and labelled provider doubles."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import unicodedata
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import ObservationType, RequirementStatus
from image_correction.change_kinds import ChangeKind, ChangeScope, grants_from_pairs
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_gate import PreEditorStatus, RequirementAuditCoordinator
from image_correction.merged_vlm_repair import (
    MERGED_VLM_RETAG_REPAIR_TEMPLATE_ID,
    MERGED_VLM_RETAG_REPAIR_TEMPLATE_SHA256,
)
from image_correction.merged_vlm_service import (
    CLAUDE_BUDGET_EXHAUSTED,
    MergedEscalationError,
)
from image_correction.observation_audit import (
    ObservationAuditError,
    ObservationVerdict,
    assemble_audit_plan,
    edit_schema,
    parse_edit_proposals,
)
from image_correction.requirement_ledger import (
    OPERATION_REPAIR_CHANGED,
    OPERATION_RETAG_GRANT_REFUSED,
    CoverageVerdict,
    ExtractionMethod,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerDetailIssue,
    PlannerEscalationFailureCode,
    RequirementLedger,
    RequirementPlannerPayload,
    admit_operation_retag,
    analyse_planner_reply,
    operation_retag_baseline,
    replacement_bindings,
)
from image_correction.requirement_planner import (
    PLANNER_RETAG_REPAIR_REVISION,
    PlannerProviderKind,
    _OperationPlanningStoppedError,
    _PlanningAttempts,
    merged_repair_drops_bindings,
    render_requirement_planner_prompt,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.planner_payload import prompt_envelope
from tests.unit.merged_vlm_escalation_doubles import RouteCall, RouteDouble, oracle_reply
from tests.unit.merged_vlm_service_doubles import TransportDouble, oracle
from tests.unit.test_correction_gate import ScriptedAuditor, _gate_invocation
from tests.unit.test_correction_gate_prior import coordinator, with_prior
from tests.unit.test_merged_vlm_escalation_service import execute, outage, run
from tests.unit.test_operation_completeness import ATTR_02, _bind, _jacket, _payload
from tests.unit.test_requirement_planner import ScriptedProvider, invocation
from tests.unit.test_source_selectors import PROMPT, _count_reply, _reply, _row


def _replay(raw: str, body: dict[str, Any], *, edit: bool = True) -> tuple[RequirementLedger, Any]:
    ledger = _bind(raw, body, edit=edit)
    analysis = analyse_planner_reply(
        prompt_envelope(raw), RequirementPlannerPayload.model_validate(body), edit_instruction=edit
    )
    return ledger, analysis


def _baseline(raw: str, body: dict[str, Any], *, edit: bool = True) -> Any:
    ledger, analysis = _replay(raw, body, edit=edit)
    attempt = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="test-double",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=analysis.outcome,
        response_sha256=hashlib.sha256(json.dumps(body).encode()).hexdigest(),
        **analysis.evidence_fields(),
    )
    return operation_retag_baseline(analysis, ledger, (attempt,))


def _canonical_reply(repaired: dict[str, Any]) -> Callable[[RouteCall], str]:
    def reply(call: RouteCall) -> str:
        root = json.loads(oracle_reply(call, {}))
        root["plan"] = {key: value for key, value in repaired.items() if key != "contract_version"}
        return json.dumps(root)

    return reply


def _providers(
    first: dict[str, Any], later: dict[str, Any], *, cap: int = 4
) -> tuple[Any, ScriptedProvider, ScriptedProvider]:
    # Extra clean replies would turn the test into an unexpected success if a third call slipped in.
    accepted = json.dumps(_jacket("attribute"))
    qwen = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(first), json.dumps(later), accepted]
    )
    fallback = ScriptedProvider(PlannerProviderKind.GEMINI, [accepted])
    planner = make_requirement_planner_service(
        qwen=qwen,
        fallback=fallback,
        fallback_enabled=True,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=cap,
    )
    return planner, qwen, fallback


def _standalone(raw: str, first: dict[str, Any], later: dict[str, Any], *, cap: int = 4):
    planner, qwen, fallback = _providers(first, later, cap=cap)
    result = run(
        planner.plan(
            invocation(raw=raw, allow_cloud=True).model_copy(update={"edit_instruction": True})
        )
    )
    assert fallback.calls == []
    return result.ledger, qwen.calls


def _hosted(raw: str, first: dict[str, Any], later: dict[str, Any], *, repairs: int = 1):
    route = RouteDouble(
        steps=(_canonical_reply(first), _canonical_reply(later)),
        repair_attempts=repairs,
        primary=True,
    )
    return _hosted_primary(raw, route), route


def _hosted_primary(raw: str, route: RouteDouble):
    local = outage()
    outcome = run(
        execute(
            local,
            route,
            raw,
            mode="edit",
            edit_instruction=True,
            concepts=(),
            local_attempts=None,
            local_timeout_seconds=None,
        )
    )
    assert local.attempts == []
    return outcome


@pytest.mark.parametrize("required", [False, True])
def test_retag_uses_its_own_prompt_pins_and_the_same_wire_schema(required: bool) -> None:
    work = invocation(raw="Make her jacket green.").model_copy(update={"edit_instruction": True})
    common = {
        "attempt": PlannerAttemptKind.REPAIR,
        "previous_content": "{}",
        "include_source_image": False,
        "language_fields": required,
        "count_noun": required,
        "relation": required,
    }
    base = render_requirement_planner_prompt(work, **common)
    retag = render_requirement_planner_prompt(work, operation_retag_allowed=True, **common)
    assert retag.prompt_revision == PLANNER_RETAG_REPAIR_REVISION
    assert retag.response_schema == base.response_schema and retag.user_text == base.user_text
    assert (
        retag.sha256
        == {
            False: "aa0b256dc97427d6aa6a405feed19248265984ef01bd6a07180d7ab74b2bb561",
            True: "b91637a5fb86c6b6bad53a3a347d725f34a2d63f38f2d4e26168fdaccc94540b",
        }[required]
    )
    assert MERGED_VLM_RETAG_REPAIR_TEMPLATE_SHA256 == (
        "8ad9d590e17947f30f9946dcc14d23aa477a41bcf7c16834424c73646a55a78d"
    )


@pytest.mark.parametrize("route_name", ["standalone", "hosted"])
@pytest.mark.parametrize(
    "delta", ["exact", "permute", "wrong_tag", "moved", "duplicate", "drop", "edge"]
)
def test_both_repairs_enforce_the_same_first_graph(route_name: str, delta: str) -> None:
    raw = "Change her jacket from blue to dark green, preserve his jacket."
    first = _jacket()
    first["requirements"].append(_row("his jacket", "entity", "layout"))
    after = _jacket("attribute")
    rows = after["requirements"]
    rows.append(_row("his jacket", "entity", "layout"))
    if delta == "permute":
        rows[:] = [rows[2], rows[1], rows[0]]
        rows[1]["depends_on"] = [2]
    elif delta == "wrong_tag":
        rows[0]["change_kind"] = "layout"
    elif delta == "moved":
        rows[0]["excerpt"], rows[2]["excerpt"] = rows[2]["excerpt"], rows[0]["excerpt"]
    elif delta == "duplicate":
        rows.append(rows[0])
    elif delta == "drop":
        rows.pop()
    elif delta == "edge":
        rows[1]["depends_on"] = [2]
    allowed = delta in {"exact", "permute"}
    if route_name == "standalone":
        ledger, attempts = _standalone(raw, first, after)
        assert attempts == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
        if not allowed:
            assert OPERATION_REPAIR_CHANGED in {item.code for item in ledger.diagnostics}
    else:
        outcome, route = _hosted(raw, first, after)
        assert [call.repair for call in route.calls] == [False, True]
        assert route.calls[-1].prompt_revision == MERGED_VLM_RETAG_REPAIR_TEMPLATE_ID
        assert "Reread the original request independently." in route.calls[-1].system_text
        ledger = outcome.ledger
        assert outcome.failure == (None if allowed else OPERATION_REPAIR_CHANGED)
    assert (ledger.coverage_verdict is CoverageVerdict.TRUSTED) is allowed
    if allowed:
        assert ledger.operation_retag is not None
        assert ledger.operation_retag.first_item == 0
        assert not replacement_bindings(ledger).sources
    else:
        assert ledger.operation_retag is None


@given(
    first_order=st.permutations((0, 1)),
    repaired_order=st.permutations((0, 1)),
    spelling=st.sampled_from(("nfc", "nfd", "unresolving")),
    delta=st.sampled_from(("exact", "layout", "duplicate", "atomic", "add", "different_property")),
)
def test_retag_allowlist_is_equivariant_under_nfc_and_index_permutations(
    first_order: list[int], repaired_order: list[int], spelling: str, delta: str
) -> None:
    raw = "Đổi áo khoác của cô ấy sang dark green hoặc xanh lá."
    source = "áo khoác"

    def plan(order: list[int], *, edited: bool) -> dict[str, Any]:
        quote = (
            unicodedata.normalize("NFD", source)
            if edited and spelling == "nfd"
            else "ao khoac"
            if edited and spelling == "unresolving"
            else source
        )
        tag = "layout" if edited and delta == "layout" else "attribute"
        rows = (
            _row(quote, "entity", tag if edited else "object_replace"),
            _row(
                "xanh lá" if edited and delta == "different_property" else "dark green",
                "attribute",
                "attribute",
                depends_on=[order.index(0)],
                negative_target="none",
            ),
        )
        body = _payload(*(rows[item] for item in order))
        if edited and delta == "duplicate":
            body["requirements"].append(rows[0])
        if edited and delta == "add":
            body["requirements"].append(_row("cô ấy", "entity", "layout"))
        if edited and delta == "atomic":
            rows[0]["atomic"] = False
        return body

    baseline = _baseline(raw, plan(first_order, edited=False))
    assert baseline is not None
    ledger, analysis = _replay(raw, plan(repaired_order, edited=True))
    proof = admit_operation_retag(baseline, analysis, ledger)
    assert (proof is not None) == (delta == "exact" and spelling != "unresolving")
    if proof is not None:
        assert proof.first_item == first_order.index(0)


@pytest.mark.parametrize(
    "delta", ["none", "count_value", "count_basis", "selector", "selector_anchor"]
)
def test_retag_keeps_an_independent_count_and_selector_unchanged(delta: str) -> None:
    raw = "Remove one of the birds from the wire. " + ATTR_02
    first = _count_reply()
    rows = first["requirements"]
    source_index = len(rows)
    rows.extend(
        (
            {**_jacket()["requirements"][0], "segment": 1},
            {**_jacket()["requirements"][1], "segment": 1, "depends_on": [source_index]},
        )
    )
    baseline = _baseline(raw, first)
    assert baseline is not None
    after = copy.deepcopy(first)
    after["requirements"][source_index]["change_kind"] = "attribute"
    carrier = after["source_selectors"][0]["edit_carrier"]
    if delta == "count_value":
        after["requirements"][carrier]["count_value"] = 2
    elif delta == "count_basis":
        after["requirements"][carrier]["count_basis"] = "total"
    elif delta == "selector":
        after["source_selectors"].clear()
    elif delta == "selector_anchor":
        after["source_selectors"][0]["retained_anchors"] = []
    ledger, analysis = _replay(raw, after)
    assert (admit_operation_retag(baseline, analysis, ledger) is not None) == (delta == "none")


def test_retag_preserves_disjoint_source_selector_on_both_routes() -> None:
    raw = PROMPT + " " + ATTR_02
    first = _reply()
    source_index = len(first["requirements"])
    rows = _jacket()["requirements"]
    first["requirements"].extend(
        ({**rows[0], "segment": 1}, {**rows[1], "segment": 1, "depends_on": [source_index]})
    )
    after = copy.deepcopy(first)
    after["requirements"][source_index]["change_kind"] = "attribute"
    replayed, _ = _standalone(raw, first, after)
    hosted, _ = _hosted(raw, first, after)
    assert replayed.operation_retag is not None, replayed.diagnostics
    assert hosted.ledger.operation_retag is not None, hosted.failure
    assert replayed.source_selectors == hosted.ledger.source_selectors
    assert len(replayed.source_selectors) == 1


@pytest.mark.parametrize(
    "delta", ["edit_flag", "negative_scope", "text", "property_kind", "added_property"]
)
def test_retag_refuses_an_extra_polarity_text_or_property_delta(delta: str) -> None:
    raw = 'Change her jacket from blue to dark green without a logo. Keep "OPEN".'
    first = _jacket()
    first["requirements"].extend(
        [
            _row("logo", "entity", "object_remove"),
            _row("without a logo", "negative", "object_remove", depends_on=[2], negative_target=2),
            {**_row('Keep "OPEN"', "global", "layout"), "segment": 1},
        ]
    )
    baseline = _baseline(raw, first)
    assert baseline is not None
    after = copy.deepcopy(first)
    rows = after["requirements"]
    rows[0]["change_kind"] = "attribute"
    if delta == "edit_flag":
        rows[3]["requested_edit"] = True
    elif delta == "negative_scope":
        rows[3]["negative_target"] = "predicate"
    elif delta == "text":
        rows.append(
            {
                **_row('"OPEN"', "identity", "text", depends_on=[], negative_target="none"),
                "segment": 1,
            }
        )
    elif delta == "property_kind":
        rows[1]["change_kind"] = "layout"
    elif delta == "added_property":
        rows.append(_row("blue", "attribute", "attribute", depends_on=[0], negative_target="none"))
    ledger, analysis = _replay(raw, after)
    assert admit_operation_retag(baseline, analysis, ledger) is None


@pytest.mark.parametrize("drop_destination", [False, True])
def test_retag_preserves_a_disjoint_complete_swap(drop_destination: bool) -> None:
    raw = "Change her jacket from blue to dark green and replace his hat with a cap."
    first = _jacket()
    first["requirements"].extend(
        [
            _row("his hat", "entity", "object_replace"),
            _row("with", "relation", "object_replace", depends_on=[2, 4], negative_target="none"),
            _row("cap", "entity", "object_add"),
        ]
    )
    after = copy.deepcopy(first)
    after["requirements"][0]["change_kind"] = "attribute"
    if drop_destination:
        after["requirements"].pop()
        after["requirements"][-1]["depends_on"] = [2]
    ledger, calls = _standalone(raw, first, after)
    assert len(calls) == 2
    assert (ledger.operation_retag is None) == drop_destination
    if not drop_destination:
        assert ledger.operation_retag is not None
        assert ledger.operation_retag.entity_id not in replacement_bindings(ledger).sources
        assert len(set(replacement_bindings(ledger).sources.values())) == 1


@pytest.mark.parametrize(
    "raw,source,property_name,accepted",
    [
        ("Doi ao khoac cua co ay sang mau xanh dam", "ao khoac", "xanh dam", True),
        ("Đổi áo khoác hoặc áo sơ mi sang xanh đậm", "áo", "xanh đậm", False),
        ("Make q\u0301 green", "q", "green", False),
    ],
)
def test_retag_needs_an_unambiguous_whole_nfc_span(
    raw: str, source: str, property_name: str, accepted: bool
) -> None:
    first = _payload(
        _row(source, "entity", "object_replace"),
        _row(property_name, "attribute", "attribute", depends_on=[0], negative_target="none"),
    )
    assert (_baseline(raw, first) is not None) is accepted


def test_missing_and_advisory_first_evidence_cannot_grant_a_retag() -> None:
    ledger, analysis = _replay(ATTR_02, _jacket("attribute"))
    assert admit_operation_retag(None, analysis, ledger) is None
    first, initial = _replay(ATTR_02, _jacket())
    advisory = replace(initial.issues[0], code="words_uncovered")
    initial = replace(
        initial,
        issues=(*initial.issues, advisory),
        _admission=replace(initial._admission, issues=(*initial.issues, advisory)),
    )
    previous = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="test-double",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        response_sha256="a" * 64,
    )
    assert operation_retag_baseline(initial, first, (previous,)) is None
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", json.dumps(_jacket("attribute"))])
    planner = make_requirement_planner_service(
        qwen=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=2,
    )
    result = run(
        planner.plan(invocation(raw=ATTR_02).model_copy(update={"edit_instruction": True}))
    )
    assert result.ledger.operation_retag is None


@pytest.mark.parametrize("claim", ["event", "relation", "negative", "folded"])
def test_another_claim_on_the_retagged_source_cannot_be_consumed(claim: str) -> None:
    raw = "Change her jacket from blue to dark green, remove the jacket."
    first = _jacket()
    if claim == "negative":
        first["requirements"].append(
            _row(
                "remove the jacket",
                "negative",
                "object_replace",
                requested_edit=True,
                depends_on=[0],
                negative_target=0,
            )
        )
    else:
        first["requirements"].append(
            _row(
                "remove",
                "event" if claim == "folded" else claim,
                "object_replace",
                depends_on=[0],
                negative_target="none",
                **({"requested_edit": True, "covered_by": [0]} if claim == "folded" else {}),
            )
        )
    assert _baseline(raw, first) is None


@pytest.mark.parametrize(
    "damage",
    [
        "two_sources",
        "two_properties",
        "wrong_target",
        "two_targets",
        "coverage",
        "unknown",
        "unbound_text",
        "negative_scope",
    ],
)
def test_an_ineligible_operation_cannot_spend_a_second_call(damage: str) -> None:
    raw = "Change her jacket from blue to dark green, keep his hat."
    first = _jacket()
    rows = first["requirements"]
    rows.append(_row("his hat", "entity", "layout"))
    if damage == "two_sources":
        rows[2]["change_kind"] = "object_replace"
    elif damage == "two_properties":
        rows.append(_row("blue", "attribute", "attribute", depends_on=[0], negative_target="none"))
    elif damage == "wrong_target":
        rows[1]["depends_on"] = [2]
    elif damage == "two_targets":
        rows[1]["depends_on"] = [0, 2]
    elif damage == "coverage":
        first["coverage_complete"] = False
    elif damage == "unknown":
        rows.append(_row("unbound", "entity", "layout"))
    elif damage == "unbound_text":
        rows.append(_row("unbound", "identity", "text", depends_on=[], negative_target="none"))
    elif damage == "negative_scope":
        rows.append(
            _row(
                "keep his hat",
                "negative",
                "object_replace",
                negative_target=2,
                depends_on=[2],
                requested_edit=True,
            )
        )
        rows.append(_row("hat", "attribute", "attribute", depends_on=[2], negative_target="none"))
    assert _baseline(raw, first) is None
    ledger, calls = _standalone(raw, first, _jacket("attribute"))
    assert ledger.operation_retag is None
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    # Structurally unbound replies have no operation baseline at all. Their ordinary
    # repair can run, but the first reply's bound objects and tags still hold.
    ordinary = damage in {"unknown", "unbound_text"}
    assert calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR][: 1 + ordinary]
    outcome, route = _hosted(raw, first, _jacket("attribute"))
    assert len(route.calls) == 1 + ordinary
    assert not outcome.ledger_trusted and outcome.ledger.operation_retag is None


def test_generation_and_local_merged_reevaluation_have_no_retag() -> None:
    assert _baseline(ATTR_02, _jacket(), edit=False) is None
    first = _jacket()
    first["coverage_complete"] = False
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(first), json.dumps(_jacket("attribute"))]
    )
    planner = make_requirement_planner_service(
        qwen=provider, include_source_image=False, primary_repair_attempts=0, max_attempts=2
    )
    outcome = run(planner.plan(invocation(raw=ATTR_02)))
    assert outcome.ledger.operation_retag is None
    assert outcome.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    local_plan = {key: value for key, value in _jacket().items() if key != "contract_version"}
    transport = TransportDouble(default=oracle({}, plan=local_plan))
    hosted = RouteDouble(default=_canonical_reply(_jacket("attribute")))
    outcome = run(
        execute(
            transport,
            hosted,
            ATTR_02,
            mode="edit",
            edit_instruction=True,
            concepts=(),
            local_attempts=2,
        )
    )
    assert transport.attempts == [PlannerAttemptKind.NORMAL]
    assert hosted.calls == [] and outcome.failure == "operation_missing_destination"


def test_generation_cannot_apply_even_a_valid_edit_retag_proof() -> None:
    ledger, _ = _standalone(ATTR_02, _jacket(), _jacket("attribute"))
    assert ledger.operation_retag is not None
    first = RequirementPlannerPayload.model_validate(_jacket())
    assert merged_repair_drops_bindings(
        prompt_envelope(ATTR_02), first, ledger, ledger.operation_retag, edit_instruction=False
    )


def test_hosted_ordinary_repair_cannot_retag_or_drop_an_obligation() -> None:
    first = _jacket()
    first["coverage_complete"] = False
    route = RouteDouble(steps=(_canonical_reply(first), _canonical_reply(_jacket("attribute"))))
    outcome = run(execute(outage(), route, ATTR_02, mode="generate", concepts=()))
    assert len(route.calls) == 2
    assert outcome.failure == "repair_dropped_requirement"
    assert not outcome.ledger_trusted and outcome.ledger.operation_retag is None


def test_retag_uses_existing_budget_and_fails_closed_on_window_refusal() -> None:
    for cap in (1, 2):
        ledger, calls = _standalone(ATTR_02, _jacket(), _jacket("attribute"), cap=cap)
        assert len(calls) == cap
        assert (ledger.operation_retag is not None) == (cap == 2)
    outcome, route = _hosted(ATTR_02, _jacket(), _jacket("attribute"), repairs=0)
    assert len(route.calls) == 1 and outcome.failure == "operation_missing_destination"
    refused = MergedEscalationError(
        CLAUDE_BUDGET_EXHAUSTED,
        PlannerAttemptOutcome.RATE_LIMITED,
        sent=False,
        escalation_failure_code=PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
    )
    route = RouteDouble(steps=(_canonical_reply(_jacket()), refused), primary=True)
    outcome = _hosted_primary(ATTR_02, route)
    assert outcome.call.escalation.claude_calls == 1
    assert outcome.failure == "operation_missing_destination"
    assert outcome.ledger.operation_retag is None


def test_existing_window_route_cannot_fall_back_after_an_operation_refusal() -> None:
    transport = outage()
    route = RouteDouble(default=_canonical_reply(_jacket()), window=True)
    outcome = run(
        execute(transport, route, ATTR_02, mode="edit", edit_instruction=True, concepts=())
    )
    assert len(route.calls) == 1 and not transport.attempts
    assert outcome.failure == "operation_missing_destination"


def test_first_hosted_fallback_does_not_replace_the_earlier_local_attempt() -> None:
    local = outage()
    route = RouteDouble(steps=(_canonical_reply(_jacket()), _canonical_reply(_jacket("attribute"))))
    result = run(execute(local, route, ATTR_02, mode="edit", edit_instruction=True, concepts=()))
    assert local.attempts == [PlannerAttemptKind.NORMAL]
    assert len(route.calls) == 1 and not route.calls[0].repair
    assert result.failure == "operation_missing_destination"
    assert result.ledger.operation_retag is None


def test_untrusted_repair_cannot_replace_its_own_baseline() -> None:
    untrusted = {**_jacket("attribute"), "coverage_complete": False}
    ledger, calls = _standalone(ATTR_02, _jacket(), untrusted)
    assert calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert ledger.operation_retag is None
    assert OPERATION_REPAIR_CHANGED in {item.code for item in ledger.diagnostics}
    result, route = _hosted(ATTR_02, _jacket(), untrusted)
    assert len(route.calls) == 2
    assert result.failure == OPERATION_REPAIR_CHANGED and result.ledger.operation_retag is None


@pytest.mark.asyncio
@pytest.mark.parametrize("mismatch", ["provider_id", "model_id"])
async def test_retag_never_dispatches_to_different_provider_or_model(mismatch: str) -> None:
    first = _jacket()
    after = _jacket("attribute")
    planner, first_provider, _ = _providers(first, after)
    ledger, analysis = _replay(ATTR_02, first)
    content = json.dumps(first)
    descriptor = first_provider.descriptor
    attempts = _PlanningAttempts(
        [
            PlannerAttemptEvidence(
                provider_id=descriptor.provider_id,
                model_id=descriptor.model_id,
                attempt=PlannerAttemptKind.NORMAL,
                outcome=analysis.outcome,
                response_sha256=hashlib.sha256(content.encode()).hexdigest(),
                **analysis.evidence_fields(),
            )
        ]
    )
    baseline = operation_retag_baseline(analysis, ledger, attempts)
    assert baseline is not None and baseline.replays(content, attempts)
    attempts.retag = baseline
    other_provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(after)])
    other_provider.descriptor = descriptor.model_copy(update={mismatch: "other-test-double"})
    work = invocation(raw=ATTR_02).model_copy(update={"edit_instruction": True})
    deadline = asyncio.get_running_loop().time() + 2
    with pytest.raises(_OperationPlanningStoppedError, match="operation_missing_destination"):
        await planner._attempt(
            provider=other_provider,
            invocation=work,
            attempt=PlannerAttemptKind.REPAIR,
            extraction_method=ExtractionMethod(PlannerProviderKind.LOCAL.value),
            previous_content=content,
            feedback=analysis.issues,
            attempts=attempts,
            deadline=deadline,
            work_deadline=deadline,
        )
    assert other_provider.calls == []
    assert len(attempts) == 1


@pytest.mark.parametrize("route_name", ["standalone", "hosted"])
@pytest.mark.parametrize("permuted", [False, True])
def test_repair_that_keeps_incomplete_swap_retains_operation_issue(
    route_name: str, permuted: bool
) -> None:
    raw = "Replace her jacket with a dark green coat."
    first = _payload(
        _row("her jacket", "entity", "object_replace"),
        _row("dark green coat", "attribute", "attribute", depends_on=[0], negative_target="none"),
    )
    after = copy.deepcopy(first)
    if permuted:
        after["requirements"].reverse()
        after["requirements"][0]["depends_on"] = [1]
    if route_name == "standalone":
        ledger, calls = _standalone(raw, first, after)
        assert calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
        codes = {item.code for item in ledger.diagnostics}
        assert "operation_missing_destination" in codes and OPERATION_REPAIR_CHANGED not in codes
    else:
        result, route = _hosted(raw, first, after)
        assert [call.repair for call in route.calls] == [False, True]
        assert result.failure == "operation_missing_destination"
        ledger = result.ledger
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert ledger.operation_retag is None
    assert ledger.planner_attempts[-1].outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE


def test_retag_retains_the_ordinary_visual_and_target_scope_checks() -> None:
    ledger, _ = _standalone(ATTR_02, _jacket(), _jacket("attribute"))
    proof = ledger.operation_retag
    assert proof is not None
    index = next(i for i, row in enumerate(ledger.requirements) if row.kind.value == "attribute")
    policy = CorrectionPolicy()
    row = {
        "requirement": "dark green",
        "target": "her jacket",
        "target_requirement_id": proof.entity_id,
        "instruction": "Make the jacket dark green.",
        "action": "existing_object:attribute",
        "selection": "one",
    }
    for change in (
        {"target": "his shirt"},
        {"action": "whole_image"},
        {"action": "existing_object:replace"},
    ):
        with pytest.raises(ObservationAuditError):
            parse_edit_proposals(ledger, {f"r{index}": {**row, **change}}, (index,), policy)
    proposals = parse_edit_proposals(ledger, {f"r{index}": row}, (index,), policy)
    for status in (RequirementStatus.VIOLATED, RequirementStatus.UNVERIFIABLE):
        verdicts = tuple(
            ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Blue")
            if i == index
            else ObservationVerdict(status, ObservationType.NOT_OBSERVED, "Unresolved")
            for i in range(len(ledger.requirements))
        )
        payload = assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals)
        assert payload["recommendation"] == "review" and payload["edits"] == []


@pytest.mark.parametrize(
    "forgery",
    [
        "first",
        "non_repair",
        "missing",
        "hash",
        "id",
        "item",
        "double",
        "prior_outage",
        "two_issues",
    ],
)
def test_durable_retag_proof_requires_its_actual_first_reply_and_entity(forgery: str) -> None:
    ledger, _ = _standalone(ATTR_02, _jacket(), _jacket("attribute"))
    assert ledger.operation_retag is not None
    assert RequirementLedger.model_validate_json(ledger.model_dump_json()).sha256 == ledger.sha256
    plain = _bind(ATTR_02, _jacket("attribute"))
    assert plain.requirements[0].id == ledger.operation_retag.entity_id
    assert plain.operation_retag is None and '"operation_retag"' not in plain.model_dump_json()
    without_proof = ledger.model_dump(mode="json")
    del without_proof["planner_attempts"][1]["operation_retag"]
    assert RequirementLedger.model_validate(without_proof).sha256 != ledger.sha256

    document = ledger.model_dump(mode="json")
    first, second = document["planner_attempts"]
    proof = second["operation_retag"]
    if forgery == "first":
        document["planner_attempts"] = [second]
    elif forgery == "prior_outage":
        document["planner_attempts"] = [
            PlannerAttemptEvidence(
                provider_id="other-provider",
                model_id="test-double",
                attempt=PlannerAttemptKind.NORMAL,
                outcome=PlannerAttemptOutcome.PROVIDER_FAILURE,
            ).model_dump(mode="json"),
            first,
            second,
        ]
    elif forgery == "non_repair":
        second["attempt"] = "reevaluation"
        second.pop("negative_repair_baseline", None)
    elif forgery == "missing":
        first["response_sha256"] = None
    elif forgery == "hash":
        proof["previous_reply_sha256"] = "f" * 64
    elif forgery == "id":
        proof["entity_id"] = "foreign"
    elif forgery == "item":
        proof["first_item"] = 1
    elif forgery == "double":
        document["planner_attempts"].append({**second, "provider_id": "other-provider"})
    elif forgery == "two_issues":
        detail = first["detail"]
        extra = PlannerDetailIssue(
            code="operation_attachment_conflict",
            blocking=True,
            item=1,
            segment=0,
            role="operation_attachment",
            target_item=0,
        )
        detail["issues"].append(extra.model_dump(mode="json"))
        detail["issue_count"] += 1
        detail["blocking_issue_count"] += 1
    with pytest.raises(
        ValidationError, match=r"operation retag|operation repair|successful, bound repair"
    ):
        RequirementLedger.model_validate(document)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "request_kinds,ceiling_kinds",
    [
        (("attribute",), ("attribute", "object_replace")),
        (("object_replace",), ("attribute", "object_replace")),
        (("attribute", "object_replace"), ("attribute",)),
        (("attribute", "object_replace"), ("object_replace",)),
        (("attribute", "object_replace"), ("attribute", "object_replace")),
    ],
)
async def test_retag_preserves_both_request_and_profile_permission(
    project_tmp: Path, request_kinds: tuple[str, ...], ceiling_kinds: tuple[str, ...]
) -> None:
    raw = "Change her jacket into a dark green coat."
    first = _payload(
        _row("her jacket", "entity", "object_replace"),
        _row("dark green coat", "attribute", "attribute", depends_on=[0], negative_target="none"),
    )
    after = _payload(
        _row("her jacket", "entity", "attribute"),
        first["requirements"][1],
    )

    class ProposalDouble(ScriptedAuditor):
        def audit(self, invocation: Any) -> Any:
            ledger = invocation.trusted_requirement_ledger
            assert ledger.operation_retag is not None
            index = next(
                i for i, row in enumerate(ledger.requirements) if row.kind.value == "attribute"
            )
            fields = edit_schema(ledger, (index,), invocation.request.policy)["properties"][
                f"r{index}"
            ]["properties"]
            assert fields["action"]["enum"] == ["existing_object:attribute", "needs_human"]
            return super().audit(invocation)

    def grants(kinds: tuple[str, ...]):
        return grants_from_pairs((ChangeKind(kind), ChangeScope.TARGET) for kind in kinds)

    gate_input = _gate_invocation(project_tmp)
    policy = gate_input.request.policy.model_copy(update={"change_kinds": grants(request_kinds)})
    request = gate_input.request.model_copy(update={"original_prompt": raw, "policy": policy})
    gate_input = replace(
        gate_input,
        request=request,
        planning=gate_input.planning.model_copy(
            update={"original_prompt": prompt_envelope(raw), "edit_instruction": True},
        ),
        audit=replace(gate_input.audit, request=request, change_kind_ceiling=grants(ceiling_kinds)),
    )
    planner, provider, _ = _providers(first, after)
    auditor = ProposalDouble(mode="fail")
    outcome = await RequirementAuditCoordinator(planner=planner, auditor=auditor).run(gate_input)
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert outcome.ledger is not None and outcome.ledger.operation_retag is not None
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    permitted = len(request_kinds) == len(ceiling_kinds) == 2
    assert auditor.calls == int(permitted)
    assert (OPERATION_RETAG_GRANT_REFUSED in outcome.reason_codes) is not permitted
    if not permitted:
        replay = await coordinator(auditor).run(with_prior(gate_input, ledger=outcome.ledger))
        assert replay.reason_codes == (OPERATION_RETAG_GRANT_REFUSED,)
        assert auditor.calls == 0

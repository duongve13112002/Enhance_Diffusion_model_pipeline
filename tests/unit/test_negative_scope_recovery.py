"""First-reply recovery through the standalone and merged planner entry points."""

import asyncio
import hashlib
import json
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import qwen_client
from image_correction.change_kinds import ChangeKind
from image_correction.claude_requirement_provider import ClaudePlannerEscalation
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, require_json_depth
from image_correction.merged_vlm_service import MergedTransportReply
from image_correction.requirement_ledger import (
    CoverageVerdict,
    NegativeScopeBaseline,
    PlannerAttemptKind,
    RequirementKind,
    repair_supplied_negative_targets,
)
from image_correction.requirement_planner import (
    REPAIR_CHANGED_NEGATIVE_SCOPE_CODE,
    PlannerProviderKind,
    PlannerServiceDecision,
    _reply_negative_scopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import message
from tests.unit.merged_vlm_escalation_doubles import oracle_reply
from tests.unit.merged_vlm_service_doubles import DESCRIPTOR, fast_planning
from tests.unit.test_claude_escalation import (
    PLAN_JOB,
    controller_for,
    planner_service,
)
from tests.unit.test_merged_vlm_escalation_service import RouteDouble, execute, outage
from tests.unit.test_requirement_planner import ScriptedProvider, invocation
from tests.unit.test_typed_negative_scope import bind, dependent, entity, reply

pytestmark = pytest.mark.usefixtures("no_network")

CASES = [
    ("non_json", "absent"),
    ("missing_list", "absent"),
    ("null_list", "absent"),
    ("wrong_type", "absent"),
    ("unrelated_defect", "recoverable"),
    ("unbound_negative", "unsafe"),
    ("invalid_declared_negative", "unsafe"),
    ("omitted_target", "recoverable"),
]
ROUTES = ("standalone_repair", "standalone_escalation", "merged_repair")
MAX_REPLY_BYTES = 8192
# These tests check which repairs run, not a deadline. The shared merged doubles default to a 0.2 s
# local and escalation budget (``FAST``), and a stall of that size between the first reply and its
# repair (a GC pause or a loaded CI runner) skips the repair and fails the call-count assertion
# with ``[False]`` instead of ``[False, True]`` (CI 50041285768); the budgets of the example
# profile keep the repair path independent of timing.
ROOMY_BUDGETS = {"local_timeout_seconds": 6.0, "escalation_timeout_seconds": 9.0}


def repaired_payload():
    body = json.loads(
        reply(entity("hat"), dependent("no hat", "negative", 0, 0)).model_dump_json(
            exclude_unset=True
        )
    )
    return {**body, "contract_version": "5", "non_visual": [], "source_selectors": []}


def first_payload(case):
    body = repaired_payload()
    if case == "non_json":
        return "{"
    if case == "missing_list":
        del body["requirements"]
    elif case == "null_list":
        body["requirements"] = None
    elif case == "wrong_type":
        body["requirements"] = {"excerpt": "no hat"}
    elif case == "unrelated_defect":
        body["coverage_complete"] = False
    elif case == "unbound_negative":
        body["requirements"][1]["excerpt"] = "no crown"
    elif case == "invalid_declared_negative":
        body["requirements"][1]["negative_target"] = 99
    elif case == "omitted_target":
        del body["requirements"][1]["negative_target"]
    return body


def encode(body):
    return body if isinstance(body, str) else json.dumps(body)


def merged_content(call, body):
    if isinstance(body, str):
        return body
    response = json.loads(oracle_reply(call, {}))
    response["plan"] = {"non_visual": []} | {
        key: value for key, value in body.items() if key not in {"contract_version", "stage"}
    }
    return json.dumps(response)


class UnboundNegativeTransport:
    descriptor = DESCRIPTOR

    async def complete(self, rendered, **_kwargs):
        request = SimpleNamespace(request=json.loads(rendered.user_text))
        content = merged_content(request, first_payload("unbound_negative"))
        return MergedTransportReply(
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            model_id=self.descriptor.model_id,
        )


def test_unbound_merged_qwen_negative_can_still_escalate_to_independent_claude():
    cloud = RouteDouble(steps=[lambda call: merged_content(call, repaired_payload())])
    result = asyncio.run(
        execute(UnboundNegativeTransport(), cloud, "no hat", concepts=(), **ROOMY_BUDGETS)
    )
    assert result.ledger_trusted and [call.repair for call in cloud.calls] == [False]
    first, fallback = result.attempts
    assert first.detail is not None
    assert "binding_unbound" in {issue.code for issue in first.detail.issues}
    assert fallback.attempt is PlannerAttemptKind.FALLBACK
    assert fallback.escalation_trigger == "per_request"


@pytest.mark.parametrize(("case", "baseline"), CASES)
@pytest.mark.parametrize("route", ROUTES)
def test_first_reply_negative_scope_controls_recovery(tmp_path, case, baseline, route):
    first = first_payload(case)
    repaired = repaired_payload()
    if route == "merged_repair":
        cloud = RouteDouble(
            steps=[
                lambda call: merged_content(call, first),
                lambda call: merged_content(call, repaired),
            ]
        )
        result = asyncio.run(execute(outage(), cloud, "no hat", concepts=(), **ROOMY_BUDGETS))
        ledger = result.ledger
        assert [call.repair for call in cloud.calls] == (
            [False] if baseline == "unsafe" else [False, True]
        )
        assert all(call.trigger == "per_request" for call in cloud.calls)
    else:
        escalates = route == "standalone_escalation" and baseline != "unsafe"
        if escalates:
            repaired["coverage_complete"] = False
        local = ScriptedProvider(PlannerProviderKind.LOCAL, [encode(first), encode(repaired)])
        controller, _, factory = controller_for(tmp_path, message(encode(repaired_payload())))
        work = invocation(raw="no hat", allow_cloud=True).model_copy(
            update={"enhanced_prompt": None, "escalation_job_id": PLAN_JOB}
        )
        outcome = asyncio.run(planner_service(controller, local).plan(work))
        ledger = outcome.ledger
        assert local.calls == (
            [PlannerAttemptKind.NORMAL]
            if baseline == "unsafe"
            else [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
        )
        assert len(factory.client.calls) == int(escalates)
        if escalates:
            assert ledger.planner_attempts[-1].escalation_trigger == "per_request"

    repairs = [a for a in ledger.planner_attempts if a.attempt is PlannerAttemptKind.REPAIR]
    if baseline == "unsafe":
        assert not repairs
        assert ledger.coverage_verdict.value == "needs_review"
        assert ledger.planner_attempts[-1].repair_skip_reason is not None
    else:
        (repair,) = repairs
        assert ledger.coverage_verdict.value == "trusted", ledger.diagnostics
        assert [item.text for item in ledger.requirements if item.kind.value == "negative"] == [
            "no hat"
        ]
        assert repair.model_dump()["negative_repair_baseline"] == baseline
        if case == "omitted_target":
            assert repair.detail is not None
            assert repair.detail.negative_target_from_repair == (1,)


def run_scope_route(
    tmp_path,
    route,
    prompt,
    first,
    candidate,
    *,
    trusted=False,
    blocked=False,
    oversized=False,
    held=False,
):
    """Exercise Qwen repair with and without decision 236, and merged Claude repair."""
    if route == "merged_repair":
        cloud = RouteDouble(
            steps=[
                lambda call: merged_content(call, first),
                lambda call: merged_content(call, candidate),
            ],
            repair_attempts=1,
        )
        result = asyncio.run(
            execute(
                outage(),
                cloud,
                prompt,
                concepts=(),
                planning=fast_planning(max_response_bytes=MAX_REPLY_BYTES),
                **ROOMY_BUDGETS,
            )
        )
        assert [call.repair for call in cloud.calls] == ([False] if blocked else [False, True])
        assert all(call.trigger == "per_request" for call in cloud.calls)
        return result.ledger

    escalated = route == "standalone_escalation"
    controller, factory = None, None
    if escalated:
        # Preserve the local verdict if the independently eligible fallback also fails.
        controller, _, factory = controller_for(tmp_path, message("{"))
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [encode(first), encode(first if oversized else candidate)]
    )
    service = make_requirement_planner_service(
        qwen=provider,
        include_source_image=False,
        escalation=ClaudePlannerEscalation(controller) if controller else None,
        primary_repair_attempts=0,
        max_attempts=4,
        max_response_bytes=MAX_REPLY_BYTES,
    )
    work = invocation(raw=prompt, allow_cloud=escalated).model_copy(
        update={"enhanced_prompt": None, "escalation_job_id": PLAN_JOB}
    )
    outcome = asyncio.run(service.plan(work))
    ledger = outcome.ledger
    expected = [PlannerAttemptKind.NORMAL]
    if oversized:
        expected.append(PlannerAttemptKind.REEVALUATION)
    elif not blocked:
        expected.append(PlannerAttemptKind.REPAIR)
    assert provider.calls == expected
    if factory is not None:
        escalates = not trusted and not held and (not blocked or oversized)
        assert len(factory.client.calls) == int(escalates)
        if escalates:
            assert ledger.planner_attempts[-1].escalation_trigger == "per_request"
        if held:
            assert outcome.decision is PlannerServiceDecision.NEEDS_REVIEW
            assert not outcome.fallback_used
            assert REPAIR_CHANGED_NEGATIVE_SCOPE_CODE in {item.code for item in ledger.diagnostics}
            normal, repair = ledger.planner_attempts
            assert [normal.attempt, repair.attempt] == expected
            assert normal.response_sha256 == hashlib.sha256(encode(first).encode()).hexdigest()
            assert repair.response_sha256 == hashlib.sha256(encode(candidate).encode()).hexdigest()
    return ledger


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("first_kind", ["absent", "empty", "omitted"])
@pytest.mark.parametrize("outcome", ["restore", "unbound", "untyped", "flagged", "still_omitted"])
def test_repair_admits_only_a_prompt_bound_fresh_negative(tmp_path, route, first_kind, outcome):
    candidate = repaired_payload()
    if first_kind == "absent":
        first = first_payload("null_list")
    else:
        first = {**candidate, "coverage_complete": False}
        first["requirements"] = [] if first_kind == "empty" else candidate["requirements"][:1]
    negative = candidate["requirements"][-1]
    if outcome == "unbound":
        negative["excerpt"] = "no crown"
    elif outcome == "untyped":
        del negative["negative_target"]
    elif outcome == "flagged":
        negative.update(requested_edit=True, change_kind="object_remove")
    elif outcome == "still_omitted":
        candidate["requirements"] = candidate["requirements"][:1]
    trusted = outcome in {"restore", "still_omitted"}
    ledger = run_scope_route(
        tmp_path, route, "no hat", first, candidate, trusted=trusted, held=outcome == "flagged"
    )
    (repair,) = [a for a in ledger.planner_attempts if a.attempt is PlannerAttemptKind.REPAIR]
    assert repair.negative_repair_baseline == (
        "absent" if first_kind == "absent" else "recoverable"
    )
    assert (ledger.coverage_verdict is CoverageVerdict.TRUSTED) == trusted, ledger.diagnostics
    if outcome == "flagged" and route == "standalone_escalation":
        assert repair.detail is not None
        (new_negative,) = (
            item for item in repair.detail.items if item.kind is RequirementKind.NEGATIVE
        )
        assert new_negative.requested_edit and new_negative.change_kind is ChangeKind.OBJECT_REMOVE
    if outcome == "restore":
        (bound,) = [item for item in ledger.requirements if item.kind.value == "negative"]
        assert bound.text == "no hat" and bound.negative_target == bound.depends_on[0]
        assert repair.detail is not None and not repair.detail.negative_target_from_repair


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("outcome", ["drop", "reflag"])
def test_repair_must_keep_a_declared_negative(tmp_path, route, outcome):
    first = {**repaired_payload(), "coverage_complete": False}
    candidate = repaired_payload()
    if outcome == "drop":
        candidate["requirements"].pop()
    else:
        candidate["requirements"][-1].update(requested_edit=True, change_kind="object_remove")
    ledger = run_scope_route(tmp_path, route, "no hat", first, candidate, held=True)
    assert ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    (repair,) = [a for a in ledger.planner_attempts if a.attempt is PlannerAttemptKind.REPAIR]
    assert repair.negative_repair_baseline == "recoverable"
    if route == "standalone_escalation":
        normal = ledger.planner_attempts[0]
        assert normal.detail is not None and repair.detail is not None
        (original,) = (
            item for item in normal.detail.items if item.kind is RequirementKind.NEGATIVE
        )
        assert not original.requested_edit and original.negative_target is not None
        repaired = [item for item in repair.detail.items if item.kind is RequirementKind.NEGATIVE]
        if outcome == "drop":
            assert repaired == []
        else:
            (changed,) = repaired
            assert changed.requested_edit and changed.change_kind is ChangeKind.OBJECT_REMOVE


@pytest.mark.parametrize("route", ROUTES)
def test_repair_keeps_795_lineage_when_it_also_restores_a_fresh_negative(tmp_path, route):
    prompt = "no hat and no scarf"
    candidate = repaired_payload()
    candidate["requirements"].extend([entity("scarf"), dependent("no scarf", "negative", 2, 2)])
    candidate["non_visual"] = [{"segment": 0, "excerpt": "and"}]
    first = repaired_payload()
    del first["requirements"][-1]["negative_target"]
    first["coverage_complete"] = False
    ledger = run_scope_route(tmp_path, route, prompt, first, candidate, trusted=True)
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED, ledger.diagnostics
    assert [row.text for row in ledger.requirements if row.kind.value == "negative"] == [
        "no hat",
        "no scarf",
    ]
    (repair,) = [a for a in ledger.planner_attempts if a.attempt is PlannerAttemptKind.REPAIR]
    assert repair.detail is not None and repair.detail.negative_target_from_repair == (1,)


@pytest.mark.parametrize("route", ROUTES)
def test_repair_can_restore_a_bound_negative_display_string(tmp_path, route):
    prompt = 'without "OPEN"'
    candidate = repaired_payload()
    candidate["requirements"] = [dependent(prompt, "negative", "text", change_kind="text")]
    first = {**candidate, "requirements": [], "coverage_complete": False}
    ledger = run_scope_route(tmp_path, route, prompt, first, candidate, trusted=True)
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED, ledger.diagnostics
    (negative,) = ledger.requirements
    assert negative.negative_target == "text"


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("guard", ["duplicate", "nan", "depth", "encoding", "oversize"])
def test_parser_guards_never_authorize_strict_repair(tmp_path, monkeypatch, route, guard):
    first = {
        "duplicate": '{"value":0,"value":1}',
        "nan": '{"value":NaN}',
        "depth": "[" * (MAX_STORED_JSON_DEPTH + 1) + "]" * (MAX_STORED_JSON_DEPTH + 1),
        "encoding": '{"encoding_test":true}',
        "oversize": "x" * (MAX_REPLY_BYTES + 1),
    }[guard]
    if guard == "encoding":
        loads = qwen_client.loads_bounded

        def rejected_encoding_double(payload, **kwargs):
            # Providers hand over str. Inject a real byte-decoding refusal below the parser seam.
            if payload == first:
                require_json_depth(b'"\xff"', max_depth=MAX_STORED_JSON_DEPTH)
            return loads(payload, **kwargs)

        monkeypatch.setattr(qwen_client, "loads_bounded", rejected_encoding_double)

    ledger = run_scope_route(
        tmp_path,
        route,
        "no hat",
        first,
        repaired_payload(),
        blocked=True,
        oversized=guard == "oversize",
    )
    assert ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    assert all(a.attempt is not PlannerAttemptKind.REPAIR for a in ledger.planner_attempts)
    # Oversize replies have a separate route-level no-replay exit before a scope hold is added.
    work = invocation(raw="no hat")
    assert (
        _reply_negative_scopes(
            work.original_prompt, first, MAX_REPLY_BYTES, merged=route == "merged_repair"
        ).state
        == "unsafe"
    )
    if guard != "oversize":
        assert ledger.planner_attempts[-1].repair_skip_reason is not None


@given(
    declared=st.sets(st.integers(0, 1)),
    kept=st.sets(st.integers(0, 1)),
    flagged=st.sets(st.integers(0, 1)),
)
def test_repair_scope_preserves_declared_rows_and_only_adds_unflagged_rows(declared, kept, flagged):
    ledger = bind(
        "no hat no scarf",
        reply(
            entity("hat"),
            dependent("no hat", "negative", 0, 0),
            entity("scarf"),
            dependent("no scarf", "negative", 2, 2),
        ),
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    rows = [row for row in ledger.requirements if row.kind.value == "negative"]
    first = NegativeScopeBaseline(
        frozenset(
            (row.id, row.negative_target, tuple(sorted(row.depends_on)), False, None)
            for index, row in enumerate(rows)
            if index in declared
        )
    )
    candidate = [
        row.model_copy(update={"requested_edit": True, "change_kind": ChangeKind.OBJECT_REMOVE})
        if index in flagged
        else row
        for index, row in enumerate(rows)
        if index in kept
    ]
    supplied = repair_supplied_negative_targets(first, candidate)
    if declared <= kept and not flagged & kept:
        assert supplied == {rows[index].id: () for index in kept - declared}
    else:
        assert supplied is None

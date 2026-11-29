"""First-reply recovery through the standalone and merged planner entry points."""

import asyncio
import hashlib
import json
from types import SimpleNamespace

import pytest

from image_correction.merged_vlm_service import MergedTransportReply
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import PlannerProviderKind
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import message
from tests.unit.merged_vlm_escalation_doubles import oracle_reply
from tests.unit.merged_vlm_service_doubles import DESCRIPTOR
from tests.unit.test_claude_escalation import PLAN_JOB, controller_for, planner_service
from tests.unit.test_merged_vlm_escalation_service import RouteDouble, execute, outage
from tests.unit.test_requirement_planner import ScriptedProvider, invocation
from tests.unit.test_typed_negative_scope import dependent, entity, reply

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


def repaired_payload():
    return json.loads(
        reply(entity("hat"), dependent("no hat", "negative", 0, 0)).model_dump_json(
            exclude_unset=True
        )
    )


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
    result = asyncio.run(execute(UnboundNegativeTransport(), cloud, "no hat", concepts=()))
    assert result.ledger_trusted and [call.repair for call in cloud.calls] == [False]
    first, fallback = result.attempts
    assert first.detail is not None
    assert "binding_unbound" in {issue.code for issue in first.detail.issues}
    assert fallback.attempt is PlannerAttemptKind.FALLBACK
    assert fallback.escalation_trigger == "per_request"


@pytest.mark.parametrize(("case", "baseline"), CASES)
@pytest.mark.parametrize("route", ["standalone_repair", "standalone_escalation", "merged_repair"])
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
        result = asyncio.run(execute(outage(), cloud, "no hat", concepts=()))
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

"""Regression cases for decision 789's first review, with labelled provider doubles."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from image_correction.generation_acceptance import build_generation_verification_request
from image_correction.requirement_ledger import (
    LedgerStatus,
    PlannerAttemptKind,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import PlannerProviderKind, PlannerServiceDecision
from image_correction.text_expectations import plan_text_expectations
from tests.config_factories import make_requirement_planner_service
from tests.support.planner_payload import current_planner_reply
from tests.unit.test_merged_vlm_escalation_service import GOLD, RouteDouble, execute, outage
from tests.unit.test_requirement_planner import ScriptedProvider, invocation
from tests.unit.test_typed_negative_scope import (
    bind,
    dependent,
    entity,
    generation_candidate,
    reply,
)


@pytest.mark.parametrize("damage", ["unrelated_field", "undeclared"])
def test_merged_negative_repair_admission(damage):
    import asyncio

    from tests.unit.merged_vlm_escalation_doubles import oracle_reply

    def response(call):
        body = json.loads(oracle_reply(call, GOLD))
        rows = [entity("hat"), dependent("no hat", "negative", 0, 0)]
        if not call.repair:
            if damage == "undeclared":
                del rows[1]["negative_target"]
            else:
                body["plan"]["coverage_complete"] = "yes"
        body["plan"]["requirements"] = rows
        return json.dumps(body)

    route = RouteDouble(default=response)
    result = asyncio.run(execute(outage(), route, "no hat"))
    assert len(route.calls) == 2
    assert result.reply is not None
    assert result.ledger.planner_attempts[-1].detail is not None
    assert result.ledger.planner_attempts[-1].detail.model_dump().get(
        "negative_target_from_repair"
    ) == ((1,) if damage == "undeclared" else None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "text", "subject"),
    [
        ("consistent", "no hat", "hat"),
        ("inconsistent", "cat without a hat", "cat"),
        ("declared", "no hat", "hat"),
        ("multilingual", "không có mũ", "mũ"),
        ("quoted_text", 'without the word "STOP"', None),
        ("no_bindable_type", "no hat", None),
        ("explicit_null", "no hat", "hat"),
    ],
)
async def test_decision_795_allows_one_repair_of_a_missing_target(case, text, subject):
    if case == "quoted_text":
        rows = [dependent("STOP", "negative", "text", change_kind="text")]
    elif subject is None:
        rows = [dependent(text, "negative", "text", change_kind="text")]
    else:
        rows = [entity(subject), dependent(text, "negative", 0, 0)]
    index = len(rows) - 1
    payload = cast(Callable[..., RequirementPlannerPayload], reply)(*rows)
    first = current_planner_reply(payload.model_dump(mode="json", exclude_unset=True))
    repaired = json.loads(json.dumps(first))
    if case == "declared":
        first["coverage_complete"] = "yes"
        repaired["requirements"][index]["negative_target"] = "predicate"
    elif case == "explicit_null":
        first["requirements"][index]["negative_target"] = None
    else:
        del first["requirements"][index]["negative_target"]
        if case in {"quoted_text", "no_bindable_type"}:
            del first["requirements"][index]["change_kind"]
        if case == "inconsistent":
            # The first reply's participant is outside its exclusion and cannot fold.
            first["requirements"][index]["excerpt"] = "without a hat"
            repaired["requirements"][index]["excerpt"] = "without a hat"
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(first), json.dumps(repaired)]
    )
    service = make_requirement_planner_service(
        include_source_image=False, qwen=provider, primary_repair_attempts=0, max_attempts=4
    )
    result = await service.plan(invocation(raw=text))

    if case in {"explicit_null", "no_bindable_type"}:
        assert provider.calls == [PlannerAttemptKind.NORMAL]
    else:
        assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    if case in {"consistent", "multilingual", "quoted_text"}:
        assert result.decision is PlannerServiceDecision.COMPLETE
        detail = result.ledger.planner_attempts[-1].detail
        assert detail is not None
        assert detail.model_dump().get("negative_target_from_repair") == (index,)
    else:
        assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
        detail = result.ledger.planner_attempts[-1].detail
        assert detail is None or not detail.model_dump().get("negative_target_from_repair")


@pytest.mark.parametrize("text", ["no text", "không có chữ", "without a watermark"])
def test_generic_writing_cannot_be_an_ocr_absence_carrier(text):
    ledger = bind(text, reply(dependent(text, "negative", "text", change_kind="text")))
    assert ledger.status is LedgerStatus.NEEDS_REVIEW
    assert ledger.unbound_text_items == 1


def test_generic_writing_entity_routes_to_visual_absence_instead_of_ocr():
    text = "không có chữ"
    ledger = bind(text, reply(entity("chữ"), dependent(text, "negative", 0, 0)))
    assert ledger.status is LedgerStatus.COMPLETE
    plan = plan_text_expectations(
        ledger=ledger, prompt=text, max_expected_texts=8, max_expected_text_characters=200
    )
    assert not plan.expectations
    request = build_generation_verification_request(
        job_id="job-text",
        candidate=generation_candidate(0),
        ledger=ledger,
        original_prompt=text,
        references=(),
        planner_provider_id="qwen-requirement-planner",
        planner_model_id="qwen35-2b",
    )
    assert "Excluded entity:" in request.requirements[0].text
    assert "(chữ)" in request.requirements[0].text


@pytest.mark.parametrize(
    ("clause", "expected"),
    [('without the word "STOP"', "STOP"), ("không có chữ \u2018ĐỎ\u2019", "ĐỎ")],
)
def test_quoted_clause_verifies_only_the_concrete_forbidden_string(clause, expected):
    ledger = bind(clause, reply(dependent(clause, "negative", "text", change_kind="text")))
    assert ledger.status is LedgerStatus.COMPLETE
    plan = plan_text_expectations(
        ledger=ledger, prompt=clause, max_expected_texts=8, max_expected_text_characters=200
    )
    assert [(row.expectation.kind, row.expectation.text) for row in plan.expectations] == [
        ("absent", expected)
    ]
    request = build_generation_verification_request(
        job_id="job-text",
        candidate=generation_candidate(0),
        ledger=ledger,
        original_prompt=clause,
        references=(),
        planner_provider_id="qwen-requirement-planner",
        planner_model_id="qwen35-2b",
    )
    assert f"Forbidden display string: {expected}" in request.requirements[0].text


def test_contract_describes_plain_typed_text_negative():
    root = Path(__file__).resolve().parents[2]
    document = (root / "contracts/REQUIREMENT_PLANNER.md").read_text(encoding="utf-8")
    assert "a plain negative never carries the tag" not in document
    assert 'negative_target: "text"' in document

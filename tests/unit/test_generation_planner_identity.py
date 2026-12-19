"""R3-PLANNER-DIAG attempt 2: the recorded planner is the producer of the returned plan.

The planner is the real ``RequirementPlannerService`` over a labelled scripted double of its one
bound backend (decision 1011: no second provider, so the producer is always that backend);
nothing here is live inference or a provider call. Each case plans, then asks the runtime which
attempt names the planner, and compares it with the ``provider_id`` the planner stamped on the
plan's own requirements.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from image_correction.generation_pipeline import StageFailureError
from image_correction.generation_pipeline_runtime import _planner_identity
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import PlannerProviderKind
from tests.unit.test_claude_escalation import dropped_negation_payload, plain, planner_service
from tests.unit.test_requirement_planner import ScriptedProvider, valid_payload


def incomplete_model_payload() -> str:
    """An explicit incomplete model declaration, without a prose omission detector."""
    payload = json.loads(dropped_negation_payload())
    payload["coverage_complete"] = False
    return json.dumps(payload)


def producers_of(ledger: Any) -> set[str]:
    return {item.source.provider_id for item in ledger.requirements if item.source.provider_id}


def assert_names_the_producer(ledger: Any, expected: tuple[str, str]) -> None:
    identity = _planner_identity(ledger)
    assert identity == expected
    # The invariant itself: the named provider authored every provider-written requirement.
    assert producers_of(ledger) == {identity[0]}


def local_identity(qwen: ScriptedProvider) -> tuple[str, str]:
    return qwen.descriptor.provider_id, qwen.descriptor.model_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("replies", "calls"),
    [
        pytest.param([valid_payload()], 1, id="trusted"),
        pytest.param([valid_payload(complete=False)] * 2, 2, id="incomplete-twice"),
        pytest.param([valid_payload(complete=False), valid_payload()], 2, id="repaired"),
        pytest.param([incomplete_model_payload()] * 2, 2, id="model-declared-incomplete"),
    ],
)
async def test_a_plain_local_plan_names_the_local_provider(replies: list[str], calls: int) -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, replies)
    result = await planner_service(None, qwen).plan(plain())
    assert len(qwen.calls) == calls
    assert_names_the_producer(result.ledger, local_identity(qwen))


@pytest.mark.asyncio
async def test_a_plain_local_sequence_without_any_reply_fails_closed_with_evidence() -> None:
    """No model reply built the ledger, so there is no producer to name (open question)."""

    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await planner_service(None, qwen).plan(plain())
    assert producers_of(result.ledger) == set()
    with pytest.raises(StageFailureError) as raised:
        _planner_identity(result.ledger)
    assert raised.value.code == "planner_identity_missing"
    evidence = raised.value.evidence
    assert evidence is not None and len(evidence["attempts"]) == 2
    assert PlannerAttemptKind.NORMAL.value == evidence["attempts"][0]["attempt"]

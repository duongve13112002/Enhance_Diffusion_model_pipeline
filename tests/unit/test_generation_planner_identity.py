"""R3-PLANNER-DIAG attempt 2: the recorded planner is the producer of the returned plan.

The planner is the real ``RequirementPlannerService`` over labelled scripted doubles (a local
Qwen provider and a Claude Messages double); nothing here is live inference or a provider call.
Each case plans, then asks the runtime which attempt names the planner, and compares it with the
``provider_id`` the planner stamped on the plan's own requirements.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.generation_pipeline import StageFailureError
from image_correction.generation_pipeline_runtime import _planner_identity
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.requirement_ledger import PlannerAttemptKind, PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderKind, PlannerServiceDecision
from tests.unit.test_claude_escalation import (
    controller_for,
    dropped_negation_payload,
    message,
    plain,
    planner_service,
    record_window,
)
from tests.unit.test_requirement_planner import ScriptedProvider, valid_payload

CLAUDE = ("claude", "claude-haiku-5-5")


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
async def test_per_request_claude_incomplete_keeps_the_local_incomplete_ledger_and_names_local(
    tmp_path: Path,
) -> None:
    controller, _store, _ = controller_for(tmp_path, message(valid_payload(complete=False)))
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [valid_payload(complete=False)] * 2)
    result = await planner_service(controller, qwen).plan(plain())
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW and result.fallback_used
    assert not is_trusted_generation_ledger(result.ledger)
    last = result.ledger.planner_attempts[-1]
    assert (last.provider_id, last.model_id) == CLAUDE  # the last attempt is not the producer
    assert last.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    assert_names_the_producer(result.ledger, local_identity(qwen))


@pytest.mark.asyncio
async def test_per_request_claude_incomplete_after_model_declares_local_coverage_incomplete(
    tmp_path: Path,
) -> None:
    controller, _store, _ = controller_for(tmp_path, message(valid_payload(complete=False)))
    qwen = ScriptedProvider(
        PlannerProviderKind.LOCAL, [incomplete_model_payload(), incomplete_model_payload()]
    )
    result = await planner_service(controller, qwen).plan(plain())
    assert result.ledger.planner_attempts[-1].provider_id == CLAUDE[0]
    assert_names_the_producer(result.ledger, local_identity(qwen))


@pytest.mark.asyncio
async def test_per_request_claude_incomplete_after_local_schema_failures_names_claude(
    tmp_path: Path,
) -> None:
    controller, _store, _ = controller_for(tmp_path, message(valid_payload(complete=False)))
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await planner_service(controller, qwen).plan(plain())
    assert not is_trusted_generation_ledger(result.ledger)
    assert_names_the_producer(result.ledger, CLAUDE)


@pytest.mark.asyncio
async def test_a_window_routed_claude_attempt_that_is_untrusted_does_not_name_the_local_plan(
    tmp_path: Path,
) -> None:
    controller, store, _ = controller_for(tmp_path, message(incomplete_model_payload()))
    record_window(store, failed=5)
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [valid_payload(complete=False)] * 2)
    result = await planner_service(controller, qwen).plan(plain())
    claude, *local = result.ledger.planner_attempts
    assert (claude.provider_id, claude.outcome) == (
        CLAUDE[0],
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
    )
    assert all(item.provider_id != CLAUDE[0] for item in local)
    assert not is_trusted_generation_ledger(result.ledger)
    assert_names_the_producer(result.ledger, local_identity(qwen))


@pytest.mark.asyncio
async def test_a_trusted_window_routed_claude_plan_names_claude(tmp_path: Path) -> None:
    controller, store, _ = controller_for(tmp_path, message(valid_payload()))
    record_window(store, failed=5)
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [])
    result = await planner_service(controller, qwen).plan(plain())
    assert is_trusted_generation_ledger(result.ledger)
    assert_names_the_producer(result.ledger, CLAUDE)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("replies", "calls"),
    [
        pytest.param([valid_payload()], 1, id="trusted"),
        pytest.param([valid_payload(complete=False)] * 2, 2, id="incomplete-twice"),
        pytest.param([valid_payload(complete=False), valid_payload()], 2, id="repaired"),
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

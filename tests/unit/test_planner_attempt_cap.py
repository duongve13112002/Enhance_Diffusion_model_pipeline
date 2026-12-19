"""R3-TOKEN-CONFIG: ``requirement_planner.max_attempts`` caps the planner attempt sequence.

The cap is enforced before every non-first provider call of the planner's one bound backend
(decision 1011: there is no second provider to reach). A blocked call records nothing, so the
ledger holds only attempts that really ran and the sequence ends in the existing
``trusted_ledger_incomplete`` review ledger (never a success, never a new outcome).
"""

from __future__ import annotations

from typing import Any

import pytest

from image_correction.contracts import PLANNER_ATTEMPT_PROTOCOL_LIMIT
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.requirement_planner import (
    PlannerAttemptKind,
    PlannerProviderKind,
    PlannerServiceDecision,
    RequirementPlannerService,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_claude_escalation import plain
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload


def capped_service(qwen: ScriptedProvider, max_attempts: int) -> RequirementPlannerService:
    return make_requirement_planner_service(
        qwen=qwen,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=max_attempts,
    )


def assert_review_without_success(result: Any, expected_attempts: int) -> None:
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not is_trusted_generation_ledger(result.ledger)
    assert len(result.ledger.planner_attempts) == expected_attempts


@pytest.mark.asyncio
async def test_cap_of_one_allows_only_the_first_local_attempt() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", valid_payload()])
    result = await capped_service(qwen, 1).plan(plain())
    assert qwen.calls == [PlannerAttemptKind.NORMAL]
    assert_review_without_success(result, 1)


@pytest.mark.asyncio
async def test_cap_of_two_allows_the_local_retry_and_nothing_after_it() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await capped_service(qwen, 2).plan(plain())
    assert qwen.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    # No second provider exists: the failed sequence ends in review, never in another backend.
    assert not result.fallback_used
    assert_review_without_success(result, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("cap", [3, PLANNER_ATTEMPT_PROTOCOL_LIMIT])
async def test_a_higher_cap_never_adds_an_attempt_after_the_local_retry(cap: int) -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await capped_service(qwen, cap).plan(plain())
    assert qwen.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not result.fallback_used
    assert_review_without_success(result, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize(("cap", "repairs"), [(1, 0), (2, 1)])
async def test_cap_gates_the_claude_primary_repair(cap: int, repairs: int) -> None:
    claude = ScriptedProvider(PlannerProviderKind.CLAUDE, ["{", valid_payload()])
    service = make_requirement_planner_service(
        qwen=claude,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        primary_repair_attempts=1,
        max_attempts=cap,
    )
    result = await service.plan(invocation(allow_cloud=True))
    assert claude.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR][: 1 + repairs]
    assert len(result.ledger.planner_attempts) == 1 + repairs
    if repairs == 0:
        assert_review_without_success(result, 1)
    else:
        assert is_trusted_generation_ledger(result.ledger)


@pytest.mark.parametrize("bad", [0, -1, PLANNER_ATTEMPT_PROTOCOL_LIMIT + 1, True, 4.0, "4", None])
def test_service_refuses_an_unbounded_or_mistyped_cap(bad: Any) -> None:
    with pytest.raises(ValueError, match="attempt cap"):
        capped_service(ScriptedProvider(PlannerProviderKind.LOCAL, []), bad)


def test_service_requires_the_cap_keyword() -> None:
    with pytest.raises(TypeError, match="max_attempts"):
        make_requirement_planner_service(  # type: ignore[call-arg]
            qwen=ScriptedProvider(PlannerProviderKind.LOCAL, []),
            timeout_seconds=180.0,
            cleanup_timeout_seconds=25.0,
            include_source_image=False,
            primary_repair_attempts=0,
        )

"""R3-TOKEN-CONFIG: ``requirement_planner.max_attempts`` caps the planner attempt sequence.

The cap is enforced before every non-first provider call. A blocked call records nothing, so the
ledger holds only attempts that really ran and the sequence ends in the existing
``trusted_ledger_incomplete`` review ledger (never a success, never a new outcome).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_requirement_provider import ClaudePlannerEscalation
from image_correction.claude_settings import ClaudeSettings
from image_correction.contracts import PLANNER_ATTEMPT_PROTOCOL_LIMIT
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.requirement_planner import (
    PlannerAttemptKind,
    PlannerProviderKind,
    PlannerServiceDecision,
    RequirementPlannerService,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.claude_fixtures import message
from tests.unit.test_claude_escalation import (
    PLAN_JOB,
    controller_for,
    dropped_negation_payload,
    escalation_raw,
    outcomes,
    plain,
    record_window,
)
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload


def capped_service(
    controller: ClaudeEscalationController | None,
    qwen: ScriptedProvider,
    max_attempts: int,
) -> RequirementPlannerService:
    return make_requirement_planner_service(
        qwen=qwen,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=2,
        max_uncovered_unit_fraction=0.34,
        escalation=None if controller is None else ClaudePlannerEscalation(controller),
        primary_repair_attempts=0,
        max_attempts=max_attempts,
    )


def repair_settings() -> ClaudeSettings:
    raw = escalation_raw()
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 1
    return ClaudeSettings.model_validate(raw)


def assert_review_without_success(result: Any, expected_attempts: int) -> None:
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not is_trusted_generation_ledger(result.ledger)
    assert len(result.ledger.planner_attempts) == expected_attempts


@pytest.mark.asyncio
async def test_cap_of_one_allows_only_the_first_local_attempt(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message(valid_payload()))
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, ["{", "{"])
    result = await capped_service(controller, qwen, 1).plan(plain())
    assert qwen.calls == [PlannerAttemptKind.NORMAL]
    # The real local failure is still counted; no Claude call was made.
    assert factory.calls == [] and outcomes(store) == [(PLAN_JOB, "planner", 1)]
    assert_review_without_success(result, 1)


@pytest.mark.asyncio
async def test_cap_of_two_skips_the_escalation_after_the_local_retry(tmp_path: Path) -> None:
    controller, _, factory = controller_for(tmp_path, message(valid_payload()))
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, ["{", "{"])
    result = await capped_service(controller, qwen, 2).plan(plain())
    assert qwen.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert factory.calls == [] and not result.fallback_used
    assert_review_without_success(result, 2)


@pytest.mark.asyncio
async def test_cap_of_three_runs_the_escalation_but_not_its_repair(tmp_path: Path) -> None:
    controller, _, factory = controller_for(
        tmp_path,
        message(dropped_negation_payload()),
        message(valid_payload()),
        configured=repair_settings(),
    )
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, ["{", "{"])
    result = await capped_service(controller, qwen, 3).plan(plain())
    assert len(factory.client.calls) == 1 and result.fallback_used
    # A readable but incomplete Claude plan stays untrusted; the cap skips its one repair.
    assert not is_trusted_generation_ledger(result.ledger)
    assert len(result.ledger.planner_attempts) == 3


@pytest.mark.asyncio
async def test_cap_of_four_runs_the_escalation_and_its_repair(tmp_path: Path) -> None:
    controller, _, factory = controller_for(
        tmp_path,
        message(dropped_negation_payload()),
        message(valid_payload()),
        configured=repair_settings(),
    )
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, ["{", "{"])
    result = await capped_service(controller, qwen, PLANNER_ATTEMPT_PROTOCOL_LIMIT).plan(plain())
    assert len(factory.client.calls) == 2
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert is_trusted_generation_ledger(result.ledger)
    assert len(result.ledger.planner_attempts) == 4


@pytest.mark.asyncio
async def test_cap_of_one_ends_a_window_routed_claude_call_in_review(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message("{"))
    record_window(store, failed=5)
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, [valid_payload()])
    result = await capped_service(controller, qwen, 1).plan(plain())
    # The one allowed attempt was Claude's; the local path never runs past the cap.
    assert qwen.calls == []
    assert len(factory.client.calls) == 1
    assert_review_without_success(result, 1)


@pytest.mark.asyncio
async def test_cap_of_two_still_lets_the_local_path_follow_a_window_failure(
    tmp_path: Path,
) -> None:
    controller, store, _ = controller_for(tmp_path, message("{"))
    record_window(store, failed=5)
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, [valid_payload()])
    result = await capped_service(controller, qwen, 2).plan(plain())
    assert qwen.calls == [PlannerAttemptKind.NORMAL]
    assert is_trusted_generation_ledger(result.ledger)
    assert len(result.ledger.planner_attempts) == 2


def fallback_service(
    qwen: ScriptedProvider, fallback: ScriptedProvider, max_attempts: int
) -> RequirementPlannerService:
    return make_requirement_planner_service(
        qwen=qwen,
        fallback=fallback,
        fallback_enabled=True,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=2,
        max_uncovered_unit_fraction=0.34,
        primary_repair_attempts=0,
        max_attempts=max_attempts,
    )


@pytest.mark.asyncio
async def test_cap_of_two_blocks_the_gemini_fallback_after_the_local_retry() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, ["{", "{"])
    gemini = ScriptedProvider(PlannerProviderKind.GEMINI_FLASH_LITE, [valid_payload()])
    result = await fallback_service(qwen, gemini, 2).plan(invocation(allow_cloud=True))
    assert qwen.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    # A paid cloud call over the cap never happens, and none is recorded.
    assert gemini.calls == [] and not result.fallback_used
    assert_review_without_success(result, 2)


@pytest.mark.asyncio
async def test_cap_of_three_runs_the_gemini_fallback_once() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, ["{", "{"])
    gemini = ScriptedProvider(PlannerProviderKind.GEMINI_FLASH_LITE, [valid_payload()])
    result = await fallback_service(qwen, gemini, 3).plan(invocation(allow_cloud=True))
    assert gemini.calls == [PlannerAttemptKind.FALLBACK] and result.fallback_used
    assert len(result.ledger.planner_attempts) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(("cap", "repairs"), [(1, 0), (2, 1)])
async def test_cap_gates_the_claude_primary_repair(cap: int, repairs: int) -> None:
    claude = ScriptedProvider(PlannerProviderKind.CLAUDE, ["{", valid_payload()])
    service = make_requirement_planner_service(
        qwen=claude,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=2,
        max_uncovered_unit_fraction=0.34,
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
        capped_service(None, ScriptedProvider(PlannerProviderKind.QWEN, []), bad)


def test_service_requires_the_cap_keyword() -> None:
    with pytest.raises(TypeError, match="max_attempts"):
        make_requirement_planner_service(  # type: ignore[call-arg]
            qwen=ScriptedProvider(PlannerProviderKind.QWEN, []),
            timeout_seconds=180.0,
            cleanup_timeout_seconds=25.0,
            include_source_image=False,
            max_atomic_excerpt_units=4,
            min_blocking_uncovered_run_units=2,
            max_uncovered_unit_fraction=0.34,
            primary_repair_attempts=0,
        )

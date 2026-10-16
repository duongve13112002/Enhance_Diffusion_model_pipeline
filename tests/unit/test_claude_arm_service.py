"""Merged VLM service: the decision-412 primary Haiku route (R3-HAIKU-ARM).

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), classes 1 (no
fallback), 2 (job registration), 5 (evidence labels) and 6 (lifecycle), at the service seam. The
local VLM is the labelled ``TransportDouble`` (it must stay untouched) and the Claude route the
labelled ``RouteDouble``; nothing here is live evidence and no socket is opened (``no_network``).

Fail-closed invariant under test: on the primary route no local call, window routing or local
outcome exists; a Claude failure, a spent window, an unregistered job or a missing cloud
permission ends the job as a failed arm job with its closed ``claude_*`` code, never as a pass.
"""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.merged_vlm_service import (
    CLAUDE_ARM_WINDOW_EXHAUSTED,
    CLAUDE_BUDGET_EXHAUSTED,
    CLAUDE_JOB_NOT_REGISTERED,
    CLAUDE_PROVIDER_FAILURE,
    CLAUDE_SETUP_REFUSED,
    MergedEscalationError,
    MergedStepOutcome,
    MergedVlmService,
)
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.merged_vlm_escalation_doubles import (
    CLAUDE_MODEL,
    RouteDouble,
    answering,
)
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    GEN_PROMPT,
    TransportDouble,
    fast_planning,
    natural,
    oracle,
    service_for,
    settings,
    step_for,
)
from tests.unit.test_merged_vlm_escalation_service import (
    CAT,
    GOLD,
    HAT,
    SOURCE_IMAGE,
)

pytestmark = pytest.mark.usefixtures("no_network")

JOB = "arm-job-1"
# The local attempt keys are null exactly under the primary arm (nothing local runs).
ARM = {"local_attempts": None, "local_timeout_seconds": None, "escalation_timeout_seconds": 0.2}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def arm_service(local: TransportDouble, route: RouteDouble | None, **updates: Any) -> Any:
    return service_for(local, planning=fast_planning(), escalation=route, **{**ARM, **updates})


async def execute(
    local: TransportDouble,
    route: RouteDouble | None,
    text: str = GEN_PROMPT,
    *,
    mode: Any = "generate",
    allow_cloud: bool = True,
    **updates: Any,
) -> MergedStepOutcome:
    return await arm_service(local, route, **updates).run(
        step_for(
            text,
            mode=mode,
            concepts=(CAT, HAT),
            allow_cloud=allow_cloud,
            escalation_job_id=JOB,
            source_image=SOURCE_IMAGE if mode == "edit" else None,
        )
    )


def untouched() -> TransportDouble:
    """A local VLM that would answer perfectly: any use of it is a fallback or a local call."""

    return TransportDouble(default=oracle(GOLD))


def primary(*steps: Any, **updates: Any) -> RouteDouble:
    return RouteDouble(steps=steps, default=answering(GOLD), primary=True, **updates)


def claude_error(code: str = CLAUDE_PROVIDER_FAILURE, *, sent: bool = True) -> Any:
    return MergedEscalationError(code, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=sent)


# ----------------------------------------------------------------------------- the route


def test_the_arm_answers_from_claude_alone_and_the_reply_is_labelled() -> None:
    local, route = untouched(), primary()

    outcome = run(execute(local, route))

    assert outcome.failure is None and outcome.ledger_trusted
    call = outcome.call
    assert (call.route, call.model) == ("claude", CLAUDE_MODEL)
    label = call.escalation
    assert label is not None and label.trigger == "primary_vlm_route"
    assert (label.claude_calls, label.repaired, label.claude_failure) == (1, False, None)
    assert label.local_failure is None
    assert local.attempts == [] and local.open_calls == 0
    assert route.locals_ == [] and route.window_asks == []
    (sent,) = route.calls
    assert (sent.trigger, sent.job_id, sent.repair) == ("primary_vlm_route", JOB, False)
    assert [(item.attempt, item.escalation_trigger) for item in outcome.attempts] == [
        (PlannerAttemptKind.FALLBACK, "primary_vlm_route")
    ]
    assert not outcome.planning.fallback_used


def test_the_planner_identity_of_the_plan_is_the_claude_route() -> None:
    # The plan was authored by Claude; it must never be attributed to the local VLM.
    local, route = untouched(), primary()

    outcome = run(execute(local, route))

    assert outcome.call.model == CLAUDE_MODEL and outcome.call.route == "claude"
    assert all(item.model_id == CLAUDE_MODEL for item in outcome.attempts)
    assert outcome.planning.ledger is not None and outcome.ledger_trusted


def test_the_job_is_checked_against_the_manifest_by_mode_and_original_digest() -> None:
    route = primary()

    run(execute(untouched(), route, mode="edit"))

    expected = hashlib.sha256(natural(GEN_PROMPT).raw_content.encode("utf-8")).hexdigest()
    assert route.admission_asks == [("edit", expected)]
    (sent,) = route.calls
    assert sent.image == SOURCE_IMAGE


def test_generation_mode_sends_no_image() -> None:
    route = primary()

    run(execute(untouched(), route))

    assert route.admission_asks[0][0] == "generate" and route.calls[0].image is None


def test_a_job_outside_the_manifest_is_refused_before_any_claude_call() -> None:
    local, route = untouched(), primary(registered=False)

    outcome = run(execute(local, route))

    assert outcome.failure == CLAUDE_JOB_NOT_REGISTERED and not outcome.ledger_trusted
    assert outcome.reply is None and outcome.call.route is None
    assert route.calls == [] and local.attempts == []
    label = outcome.call.escalation
    assert label is not None and (label.trigger, label.claude_calls) == ("primary_vlm_route", 0)
    assert label.claude_failure == CLAUDE_JOB_NOT_REGISTERED
    (attempt,) = outcome.attempts
    assert attempt.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE


def test_a_request_without_cloud_permission_is_refused_and_never_run_locally() -> None:
    local, route = untouched(), primary()

    outcome = run(execute(local, route, allow_cloud=False))

    assert outcome.failure == CLAUDE_SETUP_REFUSED and outcome.reply is None
    assert route.calls == [] and route.admission_asks == [] and local.attempts == []


# ----------------------------------------------------------------------------- no fallback


@pytest.mark.parametrize(
    "error",
    [
        claude_error(),
        claude_error("claude_deadline_exceeded"),
        claude_error(CLAUDE_SETUP_REFUSED, sent=False),
        MergedEscalationError(
            CLAUDE_BUDGET_EXHAUSTED,
            PlannerAttemptOutcome.RATE_LIMITED,
            sent=False,
            escalation_failure_code=PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        ),
        MergedEscalationError(
            CLAUDE_ARM_WINDOW_EXHAUSTED,
            PlannerAttemptOutcome.RATE_LIMITED,
            sent=False,
            escalation_failure_code=PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
        ),
    ],
    ids=["provider", "deadline", "setup", "budget", "window"],
)
def test_a_claude_failure_ends_the_job_and_never_falls_back_to_the_local_vlm(
    error: MergedEscalationError,
) -> None:
    local, route = untouched(), primary(error)

    outcome = run(execute(local, route))

    assert outcome.failure == error.code and not outcome.ledger_trusted
    assert outcome.reply is None and outcome.call.route is None
    assert local.attempts == [] and local.open_calls == 0
    assert route.locals_ == [] and route.window_asks == []
    assert not outcome.planning.fallback_used
    assert outcome.call.calls == (1 if error.sent else 0)


def test_a_spent_window_is_its_own_closed_code_with_the_budget_label() -> None:
    error = MergedEscalationError(
        CLAUDE_ARM_WINDOW_EXHAUSTED,
        PlannerAttemptOutcome.RATE_LIMITED,
        sent=False,
        escalation_failure_code=PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
    )

    outcome = run(execute(untouched(), primary(error)))

    assert CLAUDE_ARM_WINDOW_EXHAUSTED == "claude_arm_window_exhausted"
    last = outcome.attempts[-1]
    assert last.escalation_failure_code is PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED
    assert last.outcome is PlannerAttemptOutcome.RATE_LIMITED


@given(failures=st.integers(min_value=1, max_value=6))
def test_no_number_of_failed_jobs_ever_reaches_the_local_vlm(failures: int) -> None:
    local = untouched()
    route = RouteDouble(default=claude_error(), primary=True)

    async def many() -> list[MergedStepOutcome]:
        service = arm_service(local, route)
        return [
            await service.run(
                step_for(
                    GEN_PROMPT,
                    concepts=(CAT, HAT),
                    allow_cloud=True,
                    escalation_job_id=f"job-{index}",
                )
            )
            for index in range(failures)
        ]

    outcomes = run(many())

    assert all(item.failure == CLAUDE_PROVIDER_FAILURE for item in outcomes)
    assert local.attempts == [] and route.locals_ == [] and route.window_asks == []


# ----------------------------------------------------------------------------- repair


def test_a_repair_is_a_second_claude_call_under_the_same_label() -> None:
    route = primary(answering(GOLD, bad_plan=True), answering(GOLD))

    outcome = run(execute(untouched(), route))

    assert outcome.failure is None and outcome.call.route == "claude"
    label = outcome.call.escalation
    assert label is not None and (label.claude_calls, label.repaired) == (2, True)
    assert label.trigger == "primary_vlm_route"
    first, repaired = route.calls
    assert (first.repair, repaired.repair) == (False, True)
    assert (first.trigger, repaired.trigger) == ("primary_vlm_route", "primary_vlm_route")
    assert [item.attempt for item in outcome.attempts] == [
        PlannerAttemptKind.FALLBACK,
        PlannerAttemptKind.REPAIR,
    ]


def test_no_repair_when_the_profile_allows_none() -> None:
    route = RouteDouble(default=answering(GOLD, bad_plan=True), primary=True, repair_attempts=0)

    outcome = run(execute(untouched(), route))

    assert len(route.calls) == 1 and outcome.reply is None
    label = outcome.call.escalation
    assert label is not None and not label.repaired and label.claude_calls == 1


def test_the_repair_is_the_last_call_even_if_it_is_refused_too() -> None:
    route = RouteDouble(default=answering(GOLD, bad_plan=True), primary=True)

    outcome = run(execute(untouched(), route))

    assert len(route.calls) == 2 and outcome.reply is None and not outcome.ledger_trusted


# ----------------------------------------------------------------------------- construction


def test_a_primary_route_needs_null_local_attempt_settings() -> None:
    with pytest.raises(ValueError, match="primary"):
        service_for(untouched(), escalation=primary(), **FAST)


def test_a_non_primary_route_needs_the_local_attempt_settings() -> None:
    with pytest.raises(ValueError):
        service_for(untouched(), escalation=RouteDouble(default=answering(GOLD)), **{**FAST, **ARM})


def test_null_local_settings_without_any_route_are_refused() -> None:
    with pytest.raises(ValueError):
        service_for(untouched(), escalation=None, **ARM)


def test_the_stage_budget_of_the_arm_has_no_local_share() -> None:
    arm = arm_service(untouched(), primary())

    assert isinstance(arm, MergedVlmService)
    assert arm.stage_seconds == pytest.approx(0.2 + fast_planning().cleanup_timeout_seconds)
    assert settings(**ARM).local_calls == 0


def test_a_hanging_claude_call_ends_inside_the_stage_with_a_closed_code() -> None:
    local, route = untouched(), RouteDouble(steps=("hang",), primary=True)

    outcome = run(execute(local, route))

    assert outcome.failure is not None and outcome.reply is None
    assert local.attempts == [] and route.open_calls == 0

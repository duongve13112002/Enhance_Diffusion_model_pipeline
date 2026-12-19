"""Merged VLM service: the one cloud route of a step (R3-MERGED-VLM M4; decisions 412, 1011).

Decision 1011 removed the local-first fallback: a step with a cloud route makes no local call and
never falls back, so the tests of the retired decision-236 escalation (local failure then Claude,
window routing, per-request repair triggers) are gone. What stays are the closed failure codes
and the authorization seam of the route. The local VLM is the labelled ``TransportDouble`` (never
called here) and the Claude route the labelled ``RouteDouble``; nothing here is live evidence and
no socket is opened (``no_network``).
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any

import pytest

from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_service import (
    CLAUDE_BUDGET_EXHAUSTED,
    CLAUDE_PROVIDER_FAILURE,
    CLAUDE_USD_BUDGET_EXHAUSTED,
    MODEL_MISMATCH,
    STAGE_DEADLINE,
    MergedEscalationError,
    MergedStepOutcome,
)
from image_correction.requirement_ledger import (
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
)
from image_correction.requirement_planner import PlannerImage
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.merged_vlm_escalation_doubles import RouteDouble, answering
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    GEN_PROMPT,
    TransportDouble,
    fast_planning,
    oracle,
    service_for,
    step_for,
)

pytestmark = pytest.mark.usefixtures("no_network")

CAT = RetrievedConcept("cat_c", "Cat", "A domestic cat.")
HAT = RetrievedConcept("hat_c", "Hat", "A felt hat.")
GOLD = {"cat_c": "wanted", "hat_c": "excluded"}
ESCALATION_JOB = "esc-job-1"
IMAGE_DATA = b"\x89PNG\r\n\x1a\nmerged-escalation-image"
SOURCE_IMAGE = PlannerImage(
    image_id="source-image",
    sha256=hashlib.sha256(IMAGE_DATA).hexdigest(),
    media_type="image/png",
    width=8,
    height=8,
    data=IMAGE_DATA,
)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def outage() -> TransportDouble:
    """The local transport of a cloud-route step: it must never be called (an outage if it is)."""

    return TransportDouble(default=MergedVlmDouble.outage())


unused_local = outage


async def execute(
    local: TransportDouble,
    route: RouteDouble | None,
    text: str = GEN_PROMPT,
    *,
    concepts: tuple[RetrievedConcept, ...] = (CAT, HAT),
    mode: Any = "generate",
    edit_instruction: bool = False,
    allow_cloud: bool = True,
    job_id: str | None = ESCALATION_JOB,
    **updates: Any,
) -> MergedStepOutcome:
    planning = updates.pop("planning", None) or fast_planning()
    service = service_for(local, planning=planning, escalation=route, **{**FAST, **updates})
    return await service.run(
        step_for(
            text,
            mode=mode,
            edit_instruction=edit_instruction,
            concepts=concepts,
            allow_cloud=allow_cloud,
            escalation_job_id=job_id,
            source_image=SOURCE_IMAGE if mode == "edit" else None,
        )
    )


def test_the_cloud_route_answers_alone_and_the_local_vlm_is_never_called() -> None:
    local, route = unused_local(), RouteDouble(default=answering(GOLD))

    outcome = run(execute(local, route))

    assert outcome.failure is None and outcome.ledger_trusted
    assert outcome.call.route == "claude" and local.attempts == []
    assert len(route.calls) == 1 and route.open_calls == 0


def test_edit_mode_sends_the_source_image_to_claude() -> None:
    route = RouteDouble(default=answering(GOLD))

    outcome = run(execute(unused_local(), route, mode="edit"))

    assert outcome.call.route == "claude"
    (sent,) = route.calls
    assert sent.image == SOURCE_IMAGE and sent.request["source_image"]["sha256"]


def test_generation_mode_sends_no_image_to_claude() -> None:
    route = RouteDouble(default=answering(GOLD))

    run(execute(unused_local(), route))

    assert route.calls[0].image is None


def test_a_request_without_cloud_permission_never_reaches_claude() -> None:
    route = RouteDouble(default=answering(GOLD))
    local = TransportDouble(default=oracle(GOLD))

    outcome = run(execute(local, route, allow_cloud=False))

    assert route.calls == [] and local.attempts == []
    assert outcome.failure == "claude_setup_refused" and not outcome.ledger_trusted


def test_a_job_the_manifest_did_not_register_is_refused_before_any_call() -> None:
    route = RouteDouble(default=answering(GOLD), registered=False)

    outcome = run(execute(unused_local(), route))

    assert route.calls == [] and outcome.failure == "claude_job_not_registered"


def test_a_service_without_a_route_keeps_the_local_failure() -> None:
    outcome = run(execute(unused_local(), None))

    assert outcome.failure == "provider_failure" and not outcome.ledger_trusted


@pytest.mark.parametrize(
    ("code", "failure", "failure_code"),
    [
        (
            CLAUDE_BUDGET_EXHAUSTED,
            CLAUDE_BUDGET_EXHAUSTED,
            PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        ),
        (
            CLAUDE_USD_BUDGET_EXHAUSTED,
            CLAUDE_USD_BUDGET_EXHAUSTED,
            PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
        ),
    ],
    ids=["budget", "usd"],
)
def test_budget_exhaustion_fails_closed_and_is_not_counted_as_a_call(
    code: str, failure: str, failure_code: PlannerEscalationFailureCode
) -> None:
    error = MergedEscalationError(
        code, PlannerAttemptOutcome.RATE_LIMITED, sent=False, escalation_failure_code=failure_code
    )
    route = RouteDouble(steps=(error,))

    outcome = run(execute(unused_local(), route))

    assert outcome.failure == failure and not outcome.ledger_trusted
    assert outcome.reply is None and outcome.call.route is None
    label = outcome.call.escalation
    assert label is not None and (label.claude_calls, label.claude_failure) == (0, failure)
    assert outcome.attempts[-1].escalation_failure_code is failure_code


def test_a_sent_call_that_failed_is_counted() -> None:
    error = MergedEscalationError(
        "claude_response_failure", PlannerAttemptOutcome.RESPONSE_FAILURE, sent=True
    )

    outcome = run(execute(unused_local(), RouteDouble(steps=(error,))))

    label = outcome.call.escalation
    assert label is not None and label.claude_calls == 1
    assert outcome.failure == "claude_response_failure"


def test_a_foreign_route_failure_becomes_the_closed_provider_failure_without_its_text() -> None:
    secret = "sk-ant-secret-should-never-appear"
    route = RouteDouble(steps=(RuntimeError(secret),))

    outcome = run(execute(unused_local(), route))

    assert outcome.failure == CLAUDE_PROVIDER_FAILURE
    assert secret not in repr(outcome.attempts) and secret not in repr(outcome.call.escalation)


def test_a_claude_reply_naming_another_model_is_a_model_mismatch() -> None:
    route = RouteDouble(default=answering(GOLD), model_id="claude-3-haiku-20240307")

    outcome = run(execute(unused_local(), route))

    assert outcome.failure == MODEL_MISMATCH and outcome.reply is None
    assert [item.stage for item in outcome.call.replies] == ["merged_vlm"]
    assert outcome.attempts[-1].outcome is PlannerAttemptOutcome.RESPONSE_FAILURE


def test_a_hanging_claude_call_ends_at_the_stage_deadline_with_a_closed_code() -> None:
    route = RouteDouble(default="hang")
    service = service_for(unused_local(), planning=fast_planning(), escalation=route, **FAST)

    started = time.monotonic()
    outcome = run(
        service.run(
            step_for(concepts=(CAT, HAT), allow_cloud=True, escalation_job_id=ESCALATION_JOB)
        )
    )

    assert time.monotonic() - started < service.stage_seconds + 0.5
    assert outcome.failure in {"claude_deadline_exceeded", STAGE_DEADLINE}
    assert outcome.reply is None and route.open_calls == 0

"""F-REMOVAL QA round 1, F1/F2: a Claude strict repair of a merged reply cannot raise the edit flag.

The Claude route is the labelled ``RouteDouble``. A repair must keep the exact typed negative
scope, including the edit flag and its span. An unreadable first reply supplies no edit authority.
Both rules apply to ``per_request`` and the ``primary_vlm_route`` arm.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from image_correction.merged_vlm_service import MergedStepOutcome
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.planner_payload import require_authored
from tests.unit.merged_vlm_escalation_doubles import RouteCall, RouteDouble, oracle_reply
from tests.unit.test_claude_arm_service import execute as arm_execute
from tests.unit.test_claude_arm_service import untouched
from tests.unit.test_merged_vlm_escalation_service import GOLD, execute, outage, run

pytestmark = pytest.mark.usefixtures("no_network")

Runner = Callable[[RouteDouble, str], Awaitable[MergedStepOutcome]]
REMOVE = "object_remove"
SCOPE_CHANGED = "repair_changed_negative_scope"
NO_ENTITY: tuple[int, ...] = ()


async def per_request(route: RouteDouble, text: str) -> MergedStepOutcome:
    return await execute(outage(), route, text)


async def arm(route: RouteDouble, text: str) -> MergedStepOutcome:
    return await arm_execute(untouched(), route, text)


def route_for(runner: Runner, *steps: Any) -> RouteDouble:
    assert runner in {per_request, arm}  # both are the one cloud route (decision 1011)
    return RouteDouble(steps=steps)


RUNNERS = pytest.mark.parametrize("runner", [per_request, arm], ids=["per_request", "arm"])


def item(excerpt: str, kind: str, *, flag: bool | None = None, **extra: Any) -> dict[str, Any]:
    """A plan item; ``flag`` None leaves the tag out, False tags without the flag, True flags."""

    body: dict[str, Any] = {"atomic": True, "excerpt": excerpt, "kind": kind, **extra}
    if "depends_on" in body:
        body["depends_on"] = list(body["depends_on"])
    if flag is not None:
        body["change_kind"] = REMOVE
    if flag:
        body["requested_edit"] = True
    return body


def reply(
    *items: dict[str, Any],
    authored: bool = True,
    schema_invalid: bool = False,
    complete: bool = True,
) -> Callable[[RouteCall], str]:
    """A scripted merged reply; ``authored=False`` skips the quote check for a refusal test.

    A test that sends a quote the prompt does not place once (translated, repeated) passes
    ``authored=False`` and asserts the bound or unbound outcome it was written for.
    """

    def step(call: RouteCall) -> str:
        body = json.loads(oracle_reply(call, GOLD))
        segment = call.request["segments"][0]["segment"]
        text = call.request["segments"][0]["text"]
        for entry in items if authored else ():
            require_authored(text, {"segment": 0, **entry})
        body["plan"] = {
            "coverage_complete": "yes" if schema_invalid else complete,
            "requirements": [{"segment": segment, **entry} for entry in items],
            "non_visual": [],
            "source_selectors": [],
        }
        return json.dumps(body)

    return step


CONFLICT = (
    item("hat", "entity", change_kind="attribute"),
    item("hat", "entity", change_kind="text"),
)


def hat_scope(excerpt: str = "no hat", *, flag: bool | None = None) -> tuple[dict[str, Any], ...]:
    return (
        item("hat", "entity"),
        item(excerpt, "negative", flag=flag, depends_on=(0,), negative_target=0),
    )


def negatives(outcome: MergedStepOutcome) -> list[tuple[str, bool]]:
    return [
        (entry.text, entry.requested_edit)
        for entry in outcome.ledger.requirements
        if entry.kind.value == "negative"
    ]


@RUNNERS
def test_f1_a_repair_cannot_turn_the_flag_on(runner: Runner) -> None:
    # The first reply called "no hat" plain absence and its plan was refused; the repair flags it.
    route = route_for(
        runner,
        reply(*hat_scope(flag=False), schema_invalid=True),
        reply(*hat_scope(flag=True)),
    )

    outcome = run(runner(route, "no hat"))

    assert outcome.failure == SCOPE_CHANGED and not outcome.ledger_trusted
    assert outcome.reply is None and outcome.call.route is None and len(route.calls) == 2
    label = outcome.call.escalation
    assert label is not None and label.repaired and label.claude_failure == SCOPE_CHANGED
    assert (outcome.attempts[-1].attempt, outcome.attempts[-1].outcome) == (
        PlannerAttemptKind.REPAIR,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
    )
    assert all(not flagged for _text, flagged in negatives(outcome))


@RUNNERS
@pytest.mark.parametrize(
    ("first", "baseline"),
    [
        ("not json at all", "absent"),
        (reply(item("hat", "entity"), schema_invalid=True), "recoverable"),
    ],
    ids=["junk", "no_negative"],
)
def test_f1_a_first_reply_without_a_negative_cannot_authorize_a_flag(
    runner: Runner, first: Any, baseline: str
) -> None:
    route = route_for(runner, first, reply(*hat_scope(flag=True)))

    outcome = run(runner(route, "no hat"))

    assert outcome.failure == SCOPE_CHANGED and outcome.reply is None
    assert len(route.calls) == 2
    assert outcome.attempts[-1].negative_repair_baseline == baseline


@RUNNERS
def test_a_repair_that_keeps_the_flag_is_accepted(runner: Runner) -> None:
    route = route_for(
        runner,
        reply(*hat_scope(flag=True), schema_invalid=True),
        reply(*hat_scope(flag=True)),
    )

    outcome = run(runner(route, "no hat"))

    assert outcome.failure is None and outcome.ledger_trusted
    assert negatives(outcome) == [("no hat", True)]


@RUNNERS
def test_a_repair_that_leaves_the_negative_plain_is_accepted(runner: Runner) -> None:
    route = route_for(
        runner,
        reply(*hat_scope(flag=False), schema_invalid=True),
        reply(*hat_scope()),
    )

    outcome = run(runner(route, "no hat"))

    assert outcome.failure is None and outcome.ledger_trusted
    assert negatives(outcome) == [("no hat", False)]


@RUNNERS
def test_f2_a_repair_cannot_flag_a_span_broader_than_the_first_replys(runner: Runner) -> None:
    first = reply(*hat_scope("remove the hat", flag=True), schema_invalid=True)
    wider = reply(*hat_scope("remove the hat now", flag=True))

    outcome = run(runner(route_for(runner, first, wider), "remove the hat now"))

    assert outcome.failure == SCOPE_CHANGED and outcome.reply is None


@RUNNERS
def test_f2_a_repair_cannot_narrow_a_declared_typed_exclusion(runner: Runner) -> None:
    first = reply(*hat_scope("remove the hat now", flag=True), schema_invalid=True)
    narrower = reply(*hat_scope("remove the hat", flag=True), item("now", "global"))

    outcome = run(runner(route_for(runner, first, narrower), "remove the hat now"))

    assert outcome.failure == SCOPE_CHANGED and outcome.reply is None


@RUNNERS
def test_a_flag_in_a_first_reply_is_not_held_against_it(runner: Runner) -> None:
    # No repair is involved: a first reply is judged by the binding alone (flag kept as sent).
    route = route_for(runner)
    route.default = reply(*hat_scope(flag=True))

    outcome = run(runner(route, "no hat"))

    assert outcome.failure is None and negatives(outcome) == [("no hat", True)]
    assert len(route.calls) == 1

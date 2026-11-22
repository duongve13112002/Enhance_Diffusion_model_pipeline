"""F-REMOVAL QA round 1, F1/F2: a Claude strict repair of a merged reply cannot raise the edit flag.

The Claude route is the labelled ``RouteDouble``; nothing here is live evidence. Invariant under
test: a repaired plan may keep an edit flag (``requested_edit``) the first reply set, on the same
span or one inside it, and may never turn one on, including after an unreadable first reply. The
check is the one shared hold (``repair_raises_edit_flag``) the planner service also uses, on both
Claude triggers that can repair: ``per_request`` and the ``primary_vlm_route`` arm.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from image_correction.merged_vlm_repair import REPAIR_RAISED_EDIT_FLAG
from image_correction.merged_vlm_service import MergedStepOutcome
from image_correction.requirement_ledger import PlannerAttemptKind, PlannerAttemptOutcome
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.planner_payload import require_authored
from tests.unit.merged_vlm_escalation_doubles import RouteCall, RouteDouble, oracle_reply
from tests.unit.test_claude_arm_service import execute as arm_execute
from tests.unit.test_claude_arm_service import untouched
from tests.unit.test_merged_vlm_escalation_service import GOLD, execute, outage, run

pytestmark = pytest.mark.usefixtures("no_network")

Runner = Callable[[RouteDouble, str], Awaitable[MergedStepOutcome]]
REMOVE = "object_remove"
# The prompts here are bare phrases ("no hat"): they name no entity item, so a negative states
# an explicit empty entity list rather than a participant the model never read.
NO_ENTITY: tuple[int, ...] = ()


async def per_request(route: RouteDouble, text: str) -> MergedStepOutcome:
    return await execute(outage(), route, text)


async def arm(route: RouteDouble, text: str) -> MergedStepOutcome:
    return await arm_execute(untouched(), route, text)


def route_for(runner: Runner, *steps: Any) -> RouteDouble:
    return RouteDouble(steps=steps, primary=runner is arm)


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


def reply(*items: dict[str, Any], authored: bool = True) -> Callable[[RouteCall], str]:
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
            "coverage_complete": True,
            "requirements": [{"segment": segment, **entry} for entry in items],
            "non_visual": [],
        }
        return json.dumps(body)

    return step


# Two items on one span with different change kinds block (binding_duplicate_conflict),
# so a first reply that holds them is readable but its plan is untrusted and gets a repair.
CONFLICT = (
    item("hat", "entity", change_kind="attribute"),
    item("hat", "entity", change_kind="text"),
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
        reply(item("no hat", "negative", flag=False, depends_on=NO_ENTITY), *CONFLICT),
        reply(item("no hat", "negative", flag=True, depends_on=NO_ENTITY)),
    )

    outcome = run(runner(route, "no hat"))

    assert outcome.failure == REPAIR_RAISED_EDIT_FLAG and not outcome.ledger_trusted
    assert outcome.reply is None and outcome.call.route is None and len(route.calls) == 2
    label = outcome.call.escalation
    assert label is not None and label.repaired and label.claude_failure == REPAIR_RAISED_EDIT_FLAG
    assert (outcome.attempts[-1].attempt, outcome.attempts[-1].outcome) == (
        PlannerAttemptKind.REPAIR,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
    )
    assert all(not flagged for _text, flagged in negatives(outcome))


@RUNNERS
@pytest.mark.parametrize(
    "first",
    ["not json at all", reply(item("no hat", "negative", depends_on=NO_ENTITY), *CONFLICT)],
    ids=["junk", "plain"],
)
def test_f1_a_repair_after_an_unreadable_or_planless_first_reply_cannot_flag(
    runner: Runner, first: Any
) -> None:
    # An unreadable first reply binds no span; one with no flag leaves none to keep.
    route = route_for(
        runner, first, reply(item("no hat", "negative", flag=True, depends_on=NO_ENTITY))
    )

    outcome = run(runner(route, "no hat"))

    assert outcome.failure == REPAIR_RAISED_EDIT_FLAG and outcome.reply is None
    assert len(route.calls) == 2


@RUNNERS
def test_a_repair_that_keeps_the_flag_is_accepted(runner: Runner) -> None:
    route = route_for(
        runner,
        reply(item("no hat", "negative", flag=True, depends_on=NO_ENTITY), *CONFLICT),
        reply(item("no hat", "negative", flag=True, depends_on=NO_ENTITY)),
    )

    outcome = run(runner(route, "no hat"))

    assert outcome.failure is None and outcome.ledger_trusted
    assert negatives(outcome) == [("no hat", True)]


@RUNNERS
def test_a_repair_that_leaves_the_negative_plain_is_accepted(runner: Runner) -> None:
    route = route_for(
        runner,
        reply(item("no hat", "negative", flag=False, depends_on=NO_ENTITY), *CONFLICT),
        reply(item("no hat", "negative", depends_on=NO_ENTITY)),
    )

    outcome = run(runner(route, "no hat"))

    assert outcome.failure is None and outcome.ledger_trusted
    assert negatives(outcome) == [("no hat", False)]


@RUNNERS
def test_f2_a_repair_cannot_flag_a_span_broader_than_the_first_replys(runner: Runner) -> None:
    # The first reply flagged "remove the hat"; the repair keeps it and also flags the wider
    # "remove the hat now", which overlaps but is not inside the first span.
    first = reply(item("remove the hat", "negative", flag=True, depends_on=NO_ENTITY), *CONFLICT)
    wider = reply(
        item("remove the hat", "negative", flag=True, depends_on=NO_ENTITY),
        item("remove the hat now", "negative", flag=True, depends_on=NO_ENTITY),
    )

    outcome = run(runner(route_for(runner, first, wider), "remove the hat now"))

    assert outcome.failure == REPAIR_RAISED_EDIT_FLAG and outcome.reply is None


@RUNNERS
def test_f2_a_repair_may_flag_a_span_inside_the_first_replys(runner: Runner) -> None:
    first = reply(
        item("remove the hat now", "negative", flag=True, depends_on=NO_ENTITY), *CONFLICT
    )
    narrower = reply(
        item("remove the hat", "negative", flag=True, depends_on=NO_ENTITY),
        item("now", "global"),
    )

    outcome = run(runner(route_for(runner, first, narrower), "remove the hat now"))

    assert outcome.failure is None and outcome.ledger_trusted
    assert negatives(outcome) == [("remove the hat", True)]


@RUNNERS
def test_a_flag_in_a_first_reply_is_not_held_against_it(runner: Runner) -> None:
    # No repair is involved: a first reply is judged by the binding alone (flag kept as sent).
    route = RouteDouble(
        default=reply(item("no hat", "negative", flag=True, depends_on=NO_ENTITY)),
        primary=runner is arm,
    )

    outcome = run(runner(route, "no hat"))

    assert outcome.failure is None and negatives(outcome) == [("no hat", True)]
    assert len(route.calls) == 1

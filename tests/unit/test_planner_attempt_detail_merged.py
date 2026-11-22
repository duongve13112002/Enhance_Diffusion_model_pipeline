"""T-PLANNER-OBS: the merged service records the same detail on every parsed attempt (Gap 4).

The two direct refusal seams of ``merged_vlm_service`` (a repair that loosens a verdict, a repair
that raises an edit flag) used to mint a bare domain failure. Both now carry the refused reply's
detail, and every attempt of a merged outcome passes the write-time evidence check.

Labelled ``RouteDouble`` and ``TransportDouble`` doubles only; no provider, network or GPU.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from image_correction.merged_vlm_repair import REPAIR_LOOSENED_VERDICT, REPAIR_RAISED_EDIT_FLAG
from image_correction.requirement_ledger import (
    PlannerAttemptOutcome,
    require_attempt_evidence,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.planner_payload import require_authored
from tests.unit.merged_vlm_escalation_doubles import RouteCall, RouteDouble, oracle_reply
from tests.unit.test_merged_vlm_escalation_service import GOLD, execute, outage, run
from tests.unit.test_merged_vlm_repair_edit_flag import CONFLICT, NO_ENTITY, item, reply

pytestmark = pytest.mark.usefixtures("no_network")


def with_verdicts(verdicts: dict[str, str], *items: dict[str, Any]) -> Callable[[RouteCall], str]:
    def step(call: RouteCall) -> str:
        body = json.loads(oracle_reply(call, GOLD, verdicts=verdicts))
        (shown,) = call.request["segments"]  # one segment, so one atomic item covers it
        segment = shown["segment"]
        for entry in items:
            require_authored(shown["text"], {"segment": 0, **entry})
        body["plan"] = {
            "coverage_complete": True,
            "requirements": [{"segment": segment, **entry} for entry in items],
            "non_visual": [],
        }
        return json.dumps(body)

    return step


def test_the_edit_flag_refusal_seam_keeps_the_refused_repairs_detail() -> None:
    route = RouteDouble(
        steps=(
            reply(item("no hat", "negative", flag=False, depends_on=NO_ENTITY), *CONFLICT),
            reply(item("no hat", "negative", flag=True, depends_on=NO_ENTITY)),
        )
    )
    outcome = run(execute(outage(), route, "no hat"))
    assert outcome.failure == REPAIR_RAISED_EDIT_FLAG
    refused = outcome.attempts[-1]
    assert refused.outcome is PlannerAttemptOutcome.DOMAIN_FAILURE
    assert refused.detail is not None and refused.detail.item_count == 1
    assert refused.detail.items[0].requested_edit is True
    for attempt in outcome.attempts:
        require_attempt_evidence(attempt)


# The default prompt of ``execute`` is "a red cat": a quote must be in it, so the two conflicting
# tags sit on "cat" (two atomic items, one span, two change kinds: binding_duplicate_conflict).
CAT_CONFLICT = (
    item("cat", "entity", change_kind="attribute"),
    item("cat", "entity", change_kind="text"),
)


def test_the_verdict_refusal_seam_keeps_the_refused_repairs_detail() -> None:
    route = RouteDouble(
        steps=(
            with_verdicts({"hat_c": "excluded"}, *CAT_CONFLICT),
            with_verdicts({"hat_c": "wanted"}, item("cat", "entity")),
        )
    )
    outcome = run(execute(outage(), route))
    assert outcome.failure == REPAIR_LOOSENED_VERDICT
    refused = outcome.attempts[-1]
    assert refused.outcome is PlannerAttemptOutcome.DOMAIN_FAILURE
    assert refused.detail is not None and refused.detail.item_count == 1
    assert refused.detail.items[0].kind.value == "entity"
    for attempt in outcome.attempts:
        require_attempt_evidence(attempt)
    assert any(
        attempt.detail is not None and attempt.detail.blocking_issue_count > 0
        for attempt in outcome.attempts[:-1]
    )

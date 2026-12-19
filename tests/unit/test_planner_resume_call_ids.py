"""R3-HAIKU-ESCALATION attempt 2: a resumed job never collides or pays a Claude call twice.

Fail-closed invariant: a resume exempts only the calls the dead process left in flight
(decision 246 (b)); such an attempt is retried under a deterministic replacement call id, and
an attempt whose call already settled (or is still live) is refused, never paid a second time.

Decision 1011 retired the planner escalation, the one caller that re-planned a resumed job
through this rule; the ledger rule itself and the controller hook remain for the other roles.

CPU only; the Claude client is the labelled in-process double of the escalation tests.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from image_correction.claude_call_ledger import (
    ClaudeCallLedger,
    ClaudeLedgerError,
    ClaudeReservation,
)
from tests.unit.test_claude_escalation import PLAN_JOB, controller_for, ledger_at, reserve


def test_the_ledger_resolves_unused_exempt_and_settled_ids(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    assert store.resumed_escalation_call_id("call-a") == "call-a"
    reserve(store, "call-a", job=PLAN_JOB)
    store.dispatch(_reservation(store, "call-a"))
    # Live and not exempt: unchanged, so reserving it is refused.
    assert store.resumed_escalation_call_id("call-a") == "call-a"
    store.exempt_interrupted_escalation_calls(PLAN_JOB)
    assert store.resumed_escalation_call_id("call-a") == "call-a.r1"
    reserve(store, "call-a.r1", job=PLAN_JOB)
    store.dispatch(_reservation(store, "call-a.r1"))
    store.exempt_interrupted_escalation_calls(PLAN_JOB)
    assert store.resumed_escalation_call_id("call-a") == "call-a.r2"


@pytest.mark.asyncio
async def test_the_controller_keeps_a_refused_id_so_the_reservation_fails_closed(
    tmp_path: Path,
) -> None:
    controller, _, _ = controller_for(tmp_path)
    assert await controller.resumed_call_id("../x") == "../x"


def test_the_ledger_refuses_a_malformed_id(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    for bad in ("", " x", "a" * 300, "../x"):
        with pytest.raises(ClaudeLedgerError):
            store.resumed_escalation_call_id(bad)


def _reservation(store: ClaudeCallLedger, call_id: str) -> ClaudeReservation:
    with closing(sqlite3.connect(store._path)) as connection:
        digest, role, token = connection.execute(
            "SELECT request_sha256, role, commit_token FROM claude_call_reservations "
            "WHERE call_id=?",
            (call_id,),
        ).fetchone()
    return ClaudeReservation(call_id, digest, role, token)

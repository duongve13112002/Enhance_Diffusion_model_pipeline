"""R3-HAIKU-ESCALATION attempt 2: a resumed job that re-plans never collides or pays twice.

Fail-closed invariant: a resume exempts only the calls the dead process left in flight
(decision 246 (b)); such an attempt is retried under a deterministic replacement call id, and
an attempt whose call already settled (or is still live) is refused, never paid a second time.
A refused or colliding id ends the attempt as ``provider_failure`` (untrusted) and never raises
out of the planner stage.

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
from image_correction.generation_planning import is_trusted_generation_ledger, planner_evidence
from tests.unit.claude_fixtures import message
from tests.unit.test_claude_escalation import PLAN_JOB, ledger_at, reserve
from tests.unit.test_haiku_escalation import plan, repair_controller, reservations
from tests.unit.test_requirement_planner import valid_payload


def interrupt(store: ClaudeCallLedger, *, exempt: bool = True) -> None:
    """What a crash leaves behind: the settled row stays in flight; a resume exempts it."""

    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute("UPDATE claude_call_reservations SET state='dispatch_started'")
        connection.commit()
    if exempt:
        assert store.exempt_interrupted_escalation_calls(PLAN_JOB) >= 1


@pytest.mark.asyncio
async def test_a_resumed_replan_retries_an_interrupted_attempt_under_a_replacement_id(
    tmp_path: Path,
) -> None:
    controller, store, factory = repair_controller(
        tmp_path, message(valid_payload()), message(valid_payload())
    )
    await plan(controller)
    (original,) = (call_id for call_id, _ in reservations(store))
    interrupt(store)

    second, _ = await plan(controller)

    assert is_trusted_generation_ledger(second.ledger)
    assert len(factory.client.calls) == 2
    ids = [call_id for call_id, _ in reservations(store)]
    assert ids == [original, f"{original}.r1"]
    # The interrupted call is exempt from the job cap but still counts toward the day cap.
    counts = store.escalation_counts(PLAN_JOB)
    assert counts["job_consumed_or_held"] == 1
    assert counts["consumed_or_held_24h"] == 2


@pytest.mark.asyncio
async def test_a_second_resume_takes_the_next_replacement_id(tmp_path: Path) -> None:
    controller, store, _ = repair_controller(
        tmp_path, message(valid_payload()), message(valid_payload()), message(valid_payload())
    )
    await plan(controller)
    interrupt(store)
    await plan(controller)
    interrupt(store)
    await plan(controller)
    ids = [call_id for call_id, _ in reservations(store)]
    base = ids[0]
    assert ids == [base, f"{base}.r1", f"{base}.r2"]


@pytest.mark.asyncio
async def test_a_settled_attempt_is_never_paid_twice_and_never_raises(tmp_path: Path) -> None:
    controller, store, factory = repair_controller(
        tmp_path, message(valid_payload()), message(valid_payload())
    )
    await plan(controller)
    before = reservations(store)
    assert [state for _, state in before] == ["succeeded"]

    second, _ = await plan(controller)

    assert reservations(store) == before and len(factory.client.calls) == 1
    assert not is_trusted_generation_ledger(second.ledger)
    record = planner_evidence(second.ledger)["attribution"]
    assert record["untrusted_reason"] == "escalation_provider_failure", record
    assert record["untrusted_cause"] == "prompt_or_system"


@pytest.mark.asyncio
async def test_a_live_unexempted_attempt_is_never_duplicated(tmp_path: Path) -> None:
    controller, store, factory = repair_controller(
        tmp_path, message(valid_payload()), message(valid_payload())
    )
    await plan(controller)
    interrupt(store, exempt=False)

    second, _ = await plan(controller)

    assert len(reservations(store)) == 1 and len(factory.client.calls) == 1
    assert not is_trusted_generation_ledger(second.ledger)


@pytest.mark.asyncio
async def test_a_replacement_call_still_obeys_the_job_cap(tmp_path: Path) -> None:
    controller, store, factory = repair_controller(tmp_path, message(valid_payload()))
    await plan(controller)
    interrupt(store)
    # Three more settled calls fill the cap of three; the exempt original is not counted.
    others = ("other-1", "other-2", "other-3")
    for call_id in others:
        reserve(store, call_id, job=PLAN_JOB)
    for call_id in others:
        with closing(sqlite3.connect(store._path)) as connection:
            connection.execute(
                "UPDATE claude_call_reservations SET state='succeeded' WHERE call_id=?",
                (call_id,),
            )
            connection.commit()
    second, _ = await plan(controller)
    assert len(factory.client.calls) == 1  # capped: no replacement call is made
    assert not is_trusted_generation_ledger(second.ledger)
    record = planner_evidence(second.ledger)["attribution"]
    assert record["untrusted_reason"] == "escalation_budget_exhausted", record


# The ledger rule itself.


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
    controller, _, _ = repair_controller(tmp_path)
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

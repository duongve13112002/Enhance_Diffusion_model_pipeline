"""Claude call accounting across a generation restart (R-241, decision 246 b).

A Claude call in flight when the process died stays in the rolling day count (decision 241) but
does not count against the per-job cap of the resumed job. Pre-mortem rows RU-01 and RU-02:
a restart never resets the durable counters and never re-sends or silently re-charges a call.
Real SQLite ledger; no HTTP, no credential.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from image_correction.claude_call_ledger import ClaudeBudgetExhaustedError, ClaudeLedgerError
from image_correction.claude_settings import ClaudeEscalationBudget
from tests.unit.test_claude_escalation import BUDGET, ledger_at, reserve, settle


def test_a_call_in_flight_at_the_crash_leaves_the_per_job_count_only(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    first = reserve(store, "reserved-only")
    second = reserve(store, "dispatched")
    store.dispatch(second)
    assert store.escalation_counts("job-1")["job_consumed_or_held"] == 2
    assert first is not None
    assert store.exempt_interrupted_escalation_calls("job-1") == 2
    counts = store.escalation_counts("job-1")
    assert counts["job_consumed_or_held"] == 0
    # The day-share ledger (decision 241) still counts both calls.
    assert counts["consumed_or_held_24h"] == 2 and counts["in_flight"] == 2


def test_the_resumed_job_may_use_its_three_calls_and_no_more(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    for index in range(2):
        store.dispatch(reserve(store, f"crashed-{index}"))
    store.exempt_interrupted_escalation_calls("job-1")
    for index in range(BUDGET.max_calls_per_job):
        settle(store, reserve(store, f"after-{index}"), "succeeded")
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "after-over")
    counts = store.escalation_counts("job-1")
    assert counts["job_consumed_or_held"] == 3 and counts["consumed_or_held_24h"] == 5


def test_a_settled_call_is_never_exempted(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    settle(store, reserve(store, "done-1"), "succeeded")
    settle(store, reserve(store, "done-2"), "ambiguous")
    settle(store, reserve(store, "done-3"), "api_error")
    assert store.exempt_interrupted_escalation_calls("job-1") == 0
    assert store.escalation_counts("job-1")["job_consumed_or_held"] == 2


def test_the_exemption_is_per_job_and_idempotent(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    store.dispatch(reserve(store, "mine"))
    store.dispatch(reserve(store, "theirs", job="job-2"))
    assert store.exempt_interrupted_escalation_calls("job-1") == 1
    assert store.exempt_interrupted_escalation_calls("job-1") == 0
    assert store.escalation_counts("job-2")["job_consumed_or_held"] == 1
    assert store.exempt_interrupted_escalation_calls("job-3") == 0


def test_the_day_cap_still_counts_an_exempted_call(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    tight = ClaudeEscalationBudget(max_calls_per_job=2, max_calls_per_day=2, max_api_errors=20)
    for index in range(2):
        store.dispatch(
            store.reserve_escalation(
                f"c{index}",
                f"{index:064x}",
                "planner",
                "job-1",
                tight,  # type: ignore[arg-type]
            )
        )
    store.exempt_interrupted_escalation_calls("job-1")
    with pytest.raises(ClaudeBudgetExhaustedError):
        store.reserve_escalation("c-new", "f" * 64, "planner", "job-1", tight)  # type: ignore[arg-type]


def test_a_call_that_settles_after_the_exemption_does_not_double_count(tmp_path: Path) -> None:
    """A late settle of an exempted row (a zombie process) leaves the job count at zero."""

    store = ledger_at(tmp_path)
    slot = reserve(store, "late")
    store.dispatch(slot)
    store.exempt_interrupted_escalation_calls("job-1")
    store.settle(slot, "succeeded", {"escalation_trigger": "per_request"})  # type: ignore[arg-type]
    counts = store.escalation_counts("job-1")
    assert counts["job_consumed_or_held"] == 0 and counts["successful_24h"] == 1


def test_the_exemption_survives_reopening_the_ledger(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    store.dispatch(reserve(store, "crashed"))
    store.exempt_interrupted_escalation_calls("job-1")
    reopened = ledger_at(tmp_path)
    assert reopened.escalation_counts("job-1")["job_consumed_or_held"] == 0
    assert reopened.exempt_interrupted_escalation_calls("job-1") == 0


@pytest.mark.parametrize("job_id", ["", "bad id", None, 3, "x" * 500])
def test_a_malformed_job_id_is_refused(tmp_path: Path, job_id: object) -> None:
    store = ledger_at(tmp_path)
    with pytest.raises(ClaudeLedgerError):
        store.exempt_interrupted_escalation_calls(job_id)  # type: ignore[arg-type]


def test_the_async_exemption_matches_the_sync_one(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    store.dispatch(reserve(store, "crashed"))
    assert asyncio.run(store.aexempt_interrupted_escalation_calls("job-1")) == 1
    assert store.escalation_counts("job-1")["job_consumed_or_held"] == 0

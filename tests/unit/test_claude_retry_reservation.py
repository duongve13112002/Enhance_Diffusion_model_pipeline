"""Decision 321(2): Claude SDK retries are a profile value and every call reserves them.

Slice 2a review findings F-01 (P2), F-02 (P3) and N1 (P3). Fail-closed invariant under test: a
logical call admitted with ``a = 1 + claude.sdk_max_retries`` attempts weighs ``a`` against every
call cap (rolling day, per job, per role, evaluation caps) and ``a`` worst cases against the USD
guard, before it is sent; a settled call keeps ``a - 1`` worst cases held for invisible retries.

CPU only: the real SQLite ledger and USD guard; no client, credential or network.
"""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction import claude_usd_budget as usd_module
from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeUsdBudgetExhaustedError,
)
from image_correction.claude_settings import ClaudeEscalationBudget, ClaudeSettings
from image_correction.claude_usd_budget import (
    ClaudeUsdCall,
    attempt_worst_case,
    price_for,
    retry_reserve_cost,
    worst_case_cost,
)
from tests.unit.claude_fixtures import client
from tests.unit.test_claude_escalation import Clock, escalation_raw, ledger_at
from tests.unit.test_claude_usd_budget import DOLLAR, MODEL, ZONE, at, budget_for


@pytest.fixture
def fixed_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Labelled stand-in: the ledger resolves every configured zone to +07:00."""

    monkeypatch.setattr(usd_module, "resolve_time_zone", lambda name: ZONE)


def call(attempts: int, base: ClaudeUsdCall = DOLLAR) -> ClaudeUsdCall:
    return ClaudeUsdCall(
        base.model_id, base.input_tokens_upper, base.max_output_tokens, base.us_inference, attempts
    )


def escalate(
    store: ClaudeCallLedger,
    budget: ClaudeEscalationBudget,
    name: str,
    attempts: int,
    *,
    job: str | None = None,
    role: str = "planner",
    cap: int | None = None,
) -> Any:
    digest = hashlib.sha256(name.encode()).hexdigest()
    return store.reserve_escalation(
        name,
        digest,
        role,  # type: ignore[arg-type]
        job or f"job-{name}",
        budget,
        call(attempts),
        cap,
    )


def settle(store: ClaudeCallLedger, slot: Any, state: str = "succeeded") -> None:
    store.dispatch(slot)
    store.settle(slot, state, {"escalation_trigger": "primary_vlm_route"})  # type: ignore[arg-type]


def spend_rows(store: ClaudeCallLedger) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(store._path)) as connection:
        return connection.execute(
            "SELECT call_id, attempts FROM claude_escalation_spend ORDER BY call_id"
        ).fetchall()


# --- the call: attempts are validated and priced ----------------------------------------------


@pytest.mark.parametrize("attempts", [0, -1, True, 1.0, "2"])
def test_a_call_refuses_an_invalid_attempt_count(attempts: Any) -> None:
    with pytest.raises(usd_module.ClaudeUsdSetupError):
        call(attempts)


@pytest.mark.parametrize("attempts", [1, 2, 4])
def test_the_worst_case_is_one_attempt_times_the_attempts(attempts: int, fixed_zone: None) -> None:
    price = price_for(budget_for().usd, MODEL)
    one = attempt_worst_case(price, DOLLAR)
    assert one == 1  # USD 1 per MTok on 500k input + 500k output tokens
    assert worst_case_cost(price, call(attempts)) == attempts * one
    assert retry_reserve_cost(price, call(attempts)) == (attempts - 1) * one


# --- F-01: the batch preflight at the decision-321 boundary (190 trials, 195 left) -------------


@pytest.mark.parametrize(
    ("retries", "trials", "refusal"),
    [
        (0, 190, None),
        (0, 195, None),
        (0, 196, "day_calls_short"),
        (1, 190, "day_calls_short"),
        (1, 97, None),
        (1, 98, "day_calls_short"),
    ],
)
def test_the_batch_reserves_one_plus_retries_per_trial(
    project_tmp: Path, retries: int, trials: int, refusal: str | None
) -> None:
    store = ledger_at(project_tmp, Clock(at(10)))
    budget = budget_for(
        {"2026-10": 1e6, "2026-11": 1e6},
        max_calls_per_job=3,
        max_calls_per_day=270,
        max_calls_per_key_per_day=270,
    )
    for index in range(75):
        settle(store, escalate(store, budget, f"earlier-{index}", 1))
    capacity = store.escalation_batch_capacity(budget, [call(1 + retries)] * trials)
    assert (capacity.calls, capacity.day_calls_left) == (trials * (1 + retries), 195)
    assert capacity.refusal == refusal
    assert capacity.usd_worst_case == trials * (1 + retries)


# --- F-01: every reservation cap weighs the admitted attempts ---------------------------------


def test_the_rolling_day_cap_weighs_attempts(project_tmp: Path) -> None:
    store = ledger_at(project_tmp, Clock(at(10)))
    budget = budget_for(max_calls_per_job=3, max_calls_per_day=5, max_calls_per_key_per_day=5)
    settle(store, escalate(store, budget, "a", 2))
    settle(store, escalate(store, budget, "b", 2), "ambiguous")
    with pytest.raises(ClaudeBudgetExhaustedError):
        escalate(store, budget, "c", 2)
    escalate(store, budget, "d", 1)
    with pytest.raises(ClaudeBudgetExhaustedError):
        escalate(store, budget, "e", 1)
    assert store.escalation_batch_capacity(budget, [call(1)]).day_calls_left == 0
    # Read-outs stay logical calls; only the caps weigh attempts.
    counts = store.escalation_counts()
    assert (counts["successful_24h"], counts["consumed_or_held_24h"]) == (1, 3)
    assert spend_rows(store) == [("a", 2), ("b", 2), ("d", 1)]


def test_the_job_and_role_caps_weigh_attempts(project_tmp: Path) -> None:
    store = ledger_at(project_tmp, Clock(at(10)))
    budget = budget_for(max_calls_per_job=3, max_calls_per_day=25)
    settle(store, escalate(store, budget, "j1", 2, job="job-a"))
    with pytest.raises(ClaudeBudgetExhaustedError):
        escalate(store, budget, "j2", 2, job="job-a")
    escalate(store, budget, "j3", 1, job="job-a")
    # The role cap (count_verification.claude.max_calls_per_job) counts attempts too; the
    # job cap is wide here, so only the role cap can refuse.
    wide = budget_for(max_calls_per_job=6, max_calls_per_day=25)
    escalate(store, wide, "r1", 2, job="job-b", role="count", cap=3)
    assert store.escalation_role_calls("job-b", "count") == 2
    with pytest.raises(ClaudeBudgetExhaustedError):
        escalate(store, wide, "r2", 2, job="job-b", role="count", cap=3)
    escalate(store, wide, "r3", 1, job="job-b", role="count", cap=3)
    with pytest.raises(ClaudeBudgetExhaustedError):
        escalate(store, wide, "r4", 1, job="job-b", role="count", cap=3)


def test_an_evaluation_reservation_weighs_attempts_against_its_caps(
    project_tmp: Path, fixed_zone: None
) -> None:
    budget = budget_for()

    def evaluate(store: ClaudeCallLedger, name: str, role: str, attempts: int) -> Any:
        return store.reserve(
            name,
            hashlib.sha256(name.encode()).hexdigest(),
            role,  # type: ignore[arg-type]
            budget.usd,
            call(attempts),
        )

    # The total cap alone refuses: another role's calls fill it.
    limits = {"planner": 3, "audit": 3, "verification": 3, "reader": 0}
    total = ledger_at(project_tmp, Clock(at(10)), max_successful_calls=3, role_limits=limits)
    evaluate(total, "e1", "planner", 2)
    with pytest.raises(ClaudeBudgetExhaustedError):
        evaluate(total, "e2", "audit", 2)
    evaluate(total, "e3", "audit", 1)
    # The role cap alone refuses: the total has room.
    wide = {"planner": 3, "audit": 6, "verification": 6, "reader": 0}
    role = ledger_at(project_tmp / "role", Clock(at(10)), max_successful_calls=6, role_limits=wide)
    evaluate(role, "p1", "planner", 2)
    with pytest.raises(ClaudeBudgetExhaustedError):
        evaluate(role, "p2", "planner", 2)
    evaluate(role, "p3", "planner", 1)


# --- F-01: USD -----------------------------------------------------------------------------


def test_a_settled_call_keeps_its_retry_worst_cases_held(
    project_tmp: Path, fixed_zone: None
) -> None:
    store = ledger_at(project_tmp, Clock(at(10)))
    budget = budget_for({"2026-10": 100.0})
    for name, attempts in (("once", 1), ("twice", 2)):
        slot = store.reserve(
            name,
            f"{len(name):064x}",
            "planner",
            budget.usd,
            call(attempts),  # type: ignore[arg-type]
        )
        store.dispatch(slot)
        store.settle(
            slot, "succeeded", {"model_id": MODEL, "input_tokens": 1_000, "output_tokens": 1_000}
        )
    # Each settled call costs its usage (USD 0.002); the retried one also holds one attempt.
    assert store.usd_status(budget).month_spend == 2 * Fraction(2_000, 10**6) + 1


def test_the_usd_guard_refuses_a_call_whose_retries_do_not_fit(
    project_tmp: Path, fixed_zone: None
) -> None:
    store = ledger_at(project_tmp, Clock(at(10)))
    budget = budget_for({"2026-10": 2.5}, max_calls_per_job=3)
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        escalate(store, budget, "three", 3)
    escalate(store, budget, "two", 2)
    assert spend_rows(store) == [("two", 2)]


# --- N1: a pre-guard escalation row is priced as one call, not the whole batch ---------------


def test_a_pre_guard_row_is_priced_as_the_dearest_single_call(
    project_tmp: Path, fixed_zone: None
) -> None:
    store = ledger_at(project_tmp, Clock(at(10)))
    budget = budget_for({"2026-10": 5.0}, max_calls_per_job=3)
    escalate(store, budget, "legacy", 1)
    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute("DELETE FROM claude_escalation_spend")
        connection.commit()
    # USD 1 held for the pre-guard row + 3 x USD 1 for the batch fits a USD 5 credit; priced at
    # the batch total (3) it would need 6.
    capacity = store.escalation_batch_capacity(budget, [call(1)] * 3)
    assert (capacity.usd_worst_case, capacity.refusal) == (3, None)
    assert store.escalation_batch_capacity(budget, [call(1)] * 5).refusal is not None


# --- migration: a spend table written before the attempts column ------------------------------


def test_a_spend_table_without_attempts_reopens_as_one_attempt_per_row(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp, Clock(at(10)))
    budget = budget_for(max_calls_per_job=3, max_calls_per_day=4, max_calls_per_key_per_day=4)
    settle(store, escalate(store, budget, "old", 1))
    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute("ALTER TABLE claude_escalation_spend DROP COLUMN attempts")
        connection.commit()
    reopened = ledger_at(project_tmp, Clock(at(10)))
    assert spend_rows(reopened) == [("old", 1)]
    assert reopened.escalation_batch_capacity(budget, [call(1)]).day_calls_left == 3
    escalate(reopened, budget, "new", 2)
    assert reopened.escalation_batch_capacity(budget, [call(1)]).day_calls_left == 1
    # Idempotent: a third open adds nothing.
    assert spend_rows(ledger_at(project_tmp, Clock(at(10)))) == [("new", 2), ("old", 1)]


# --- configuration: the retry count is a profile value with a coherent per-job cap ------------


def test_a_per_job_cap_below_one_call_with_its_retries_is_refused() -> None:
    raw = escalation_raw(max_calls_per_job=2)
    raw["sdk_max_retries"] = 1
    assert ClaudeSettings.model_validate(raw).attempts_per_call == 2
    raw["sdk_max_retries"] = 2
    with pytest.raises(ValidationError, match="cannot hold one call"):
        ClaudeSettings.model_validate(raw)


def test_the_client_prices_and_configures_the_profile_retries(project_tmp: Path) -> None:
    raw = escalation_raw(max_calls_per_job=3)
    raw["sdk_max_retries"] = 2
    stage, _ledger, _factory = client(project_tmp, configured=ClaudeSettings.model_validate(raw))
    priced = stage.usd_call(1_234)
    assert (priced.input_tokens_upper, priced.attempts) == (1_234, 3)
    assert priced.max_output_tokens == stage.settings.max_output_tokens


# --- F-02: the per-key day cap can never be below the host's day cap -------------------------


def test_the_host_day_cap_is_the_binding_one_for_a_single_key(project_tmp: Path) -> None:
    # The validator keeps max_calls_per_day <= max_calls_per_key_per_day, so the batch capacity
    # (which reads max_calls_per_day) already equals min(per day, per key per day).
    with pytest.raises(ValidationError):
        budget_for(max_calls_per_day=270, max_calls_per_key_per_day=200)
    tight = budget_for(max_calls_per_day=200, max_calls_per_key_per_day=270)
    capacity = ledger_at(project_tmp).escalation_batch_capacity(tight, [call(1)] * 201)
    assert (capacity.day_calls_left, capacity.refusal) == (200, "day_calls_short")

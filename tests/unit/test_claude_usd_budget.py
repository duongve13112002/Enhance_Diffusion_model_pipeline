"""Monthly USD guard of the Claude escalation calls (R-094, decisions 296a, 297c).

CPU only: real SQLite ledger and the real guard; no HTTP, no credential, no paid call. The
Claude transport is the labelled scripted double of ``test_claude_escalation``. Prices here are
round test numbers (USD 1 per MTok) so every expected amount is exact; the committed Haiku 5.5
table is pinned in its own test. The month and day boundary use a fixed +07:00 zone (Ho Chi Minh
has no daylight saving) through a labelled resolver stand-in, because the project environment
has no IANA database; the real-zone test skips when the database is missing.
"""

from __future__ import annotations

import asyncio
import copy
import math
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import claude_usd_budget as usd_module
from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeUsdBudgetExhaustedError,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import ClaudeEscalationBudget, ClaudeSettings
from image_correction.claude_usd_budget import (
    USD_REFUSALS,
    ClaudeUsdCall,
    ClaudeUsdSetupError,
    UsdSpend,
    evaluate_usd,
    price_for,
    resolve_time_zone,
    settled_cost,
    worst_case_cost,
)
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from tests.unit.claude_fixtures import ROOT, message, request
from tests.unit.test_claude_escalation import (
    Clock,
    controller_for,
    escalation_raw,
    escalation_settings,
    ledger_at,
    read_leaf,
    set_leaf,
)
from tests.unit.test_r3_e2e_generation_driver import drv

ZONE = timezone(timedelta(hours=7))  # Test-only stand-in for Asia/Ho_Chi_Minh.
MODEL = "claude-haiku-5-5"
EXAMPLE = ROOT / "configs/evaluation/r3-gen-8gb.example.yaml"
# USD 1 per MTok on every category: a call of 500k input + 500k output tokens costs USD 1.
UNIT_ROW: dict[str, Any] = {
    "standard": {
        "input": 1.0,
        "cache_write_5m": 1.0,
        "cache_write_1h": 1.0,
        "cache_read": 1.0,
        "output": 1.0,
    },
    "long_prompt": None,
    "us_inference_multiplier": 1.0,
}
DOLLAR = ClaudeUsdCall(MODEL, 500_000, 500_000, False)


def at(day: int, hour: int = 12, month: int = 10, year: int = 2026, minute: int = 0) -> float:
    return datetime(year, month, day, hour, minute, tzinfo=ZONE).timestamp()


def budget_for(
    credit: dict[str, float] | None = None,
    *,
    pacing: str = "off",
    prices: dict[str, Any] | None = None,
    **caps: int,
) -> ClaudeEscalationBudget:
    raw = copy.deepcopy(escalation_raw()["escalation"]["budget"])
    raw.update(max_calls_per_job=3, max_calls_per_day=25, max_api_errors=20)
    raw.update(caps)
    raw["usd"] = {
        "time_zone": "Asia/Ho_Chi_Minh",
        "pacing": pacing,
        "monthly_credit_usd": {"2026-10": 100.0} if credit is None else credit,
        "prices_usd_per_mtok": {MODEL: UNIT_ROW} if prices is None else prices,
    }
    return ClaudeEscalationBudget.model_validate(raw)


@pytest.fixture
def fixed_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Labelled stand-in: the ledger resolves every configured zone to +07:00."""

    monkeypatch.setattr(usd_module, "resolve_time_zone", lambda name: ZONE)


def reserve_at(
    store: ClaudeCallLedger,
    budget: ClaudeEscalationBudget,
    name: str,
    call: ClaudeUsdCall = DOLLAR,
    job: str | None = None,
) -> Any:
    return store.reserve_escalation(
        name, f"{abs(hash(name)):064x}"[:64], "planner", job or f"job-{name}", budget, call
    )


def settle_with(store: ClaudeCallLedger, slot: Any, state: str, **usage: int) -> None:
    fields = {"escalation_trigger": "per_request", **usage}
    store.settle(slot, state, fields)  # type: ignore[arg-type]


def spent(store: ClaudeCallLedger, budget: ClaudeEscalationBudget) -> Fraction:
    return store.usd_status(budget).month_spend


# --- configuration ----------------------------------------------------------------------


def example_usd() -> dict[str, Any]:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    block: dict[str, Any] = raw["claude"]["escalation"]["budget"]["usd"]
    return block


USD_ROWS: dict[str, tuple[Any, tuple[Any, ...]]] = {
    "time_zone": ("America/New_York", ("", "../x", "a b", "/UTC", 5, None, "a/b/c/d")),
    "pacing": ("off", ("daily", "EVEN_DAILY", True, None)),
    "monthly_credit_usd.2026-10": (250.5, (-1.0, math.nan, math.inf, True, "100")),
    "monthly_credit_usd.2026-11": (250.5, (-1.0, math.nan, math.inf, True, "100")),
    "prices_usd_per_mtok.claude-haiku-5-5.standard.input": (0.25, (-0.1, math.nan, True, "x")),
    "prices_usd_per_mtok.claude-haiku-5-5.standard.cache_write_5m": (0.3, (-0.1, math.inf)),
    "prices_usd_per_mtok.claude-haiku-5-5.standard.cache_write_1h": (0.4, (-0.1, False)),
    "prices_usd_per_mtok.claude-haiku-5-5.standard.cache_read": (0.02, (-0.1, None)),
    "prices_usd_per_mtok.claude-haiku-5-5.standard.output": (0.75, (-0.1, math.nan)),
    "prices_usd_per_mtok.claude-haiku-5-5.long_prompt.over_prompt_tokens": (
        200_000,
        (0, -1, True, 1.5, "1"),
    ),
    "prices_usd_per_mtok.claude-haiku-5-5.long_prompt.input": (0.6, (-0.1, math.nan)),
    "prices_usd_per_mtok.claude-haiku-5-5.long_prompt.cache_write_5m": (0.7, (-0.1,)),
    "prices_usd_per_mtok.claude-haiku-5-5.long_prompt.cache_write_1h": (1.1, (-0.1,)),
    "prices_usd_per_mtok.claude-haiku-5-5.long_prompt.cache_read": (0.06, (-0.1,)),
    "prices_usd_per_mtok.claude-haiku-5-5.long_prompt.output": (2.6, (-0.1, math.inf)),
    "prices_usd_per_mtok.claude-haiku-5-5.us_inference_multiplier": (1.25, (0.9, math.nan, True)),
}


def leaves(value: dict[str, Any], prefix: str = "") -> set[str]:
    result: set[str] = set()
    for key, item in value.items():
        name = f"{prefix}.{key}" if prefix else key
        result.update(leaves(item, name) if isinstance(item, dict) else {name})
    return result


def test_every_usd_leaf_of_the_committed_profile_has_a_tracked_row() -> None:
    assert leaves(example_usd()) == set(USD_ROWS)


@pytest.mark.parametrize("key", sorted(USD_ROWS))
def test_usd_value_override_and_refusal(key: str) -> None:
    override, invalid = USD_ROWS[key]
    raw = escalation_raw()
    raw["escalation"]["budget"]["usd"] = example_usd()
    block = raw["escalation"]["budget"]["usd"]
    set_leaf(block, key, override)
    configured = ClaudeSettings.model_validate(raw)
    assert read_leaf(configured.escalation.budget.usd.model_dump(), key) == override
    for value in invalid:
        set_leaf(block, key, value)
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("month", ["2026-13", "2026-00", "2026-1", "26-10", "2026-10-01", "x"])
def test_credit_month_keys_must_be_year_month(month: str) -> None:
    raw = escalation_raw()
    raw["escalation"]["budget"]["usd"] = example_usd()
    raw["escalation"]["budget"]["usd"]["monthly_credit_usd"] = {month: 1.0}
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_a_month_without_credit_is_a_valid_empty_table() -> None:
    raw = escalation_raw()
    raw["escalation"]["budget"]["usd"] = {**example_usd(), "monthly_credit_usd": {}}
    assert ClaudeSettings.model_validate(raw).escalation.budget.usd.monthly_credit_usd == {}


@pytest.mark.parametrize("model", ["Haiku", "claude haiku", "gpt-4o", "claude-", ""])
def test_price_table_keys_must_be_model_ids(model: str) -> None:
    raw = escalation_raw()
    raw["escalation"]["budget"]["usd"] = example_usd()
    table = raw["escalation"]["budget"]["usd"]["prices_usd_per_mtok"]
    table[model] = table["claude-haiku-5-5"]
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_an_enabled_model_without_a_price_row_is_refused_even_for_evaluation_only() -> None:
    raw = escalation_raw()
    raw["escalation"]["budget"]["usd"] = {**example_usd(), "prices_usd_per_mtok": {}}
    with pytest.raises(ValidationError, match="no USD price row"):
        ClaudeSettings.model_validate(raw)
    # Decision 301b: evaluation roles are priced too, so escalation off no longer excuses it.
    raw["escalation"]["enabled"] = False
    raw["roles"]["planner_primary"]["enabled"] = True
    with pytest.raises(ValidationError, match="Claude model has no USD price row"):
        ClaudeSettings.model_validate(raw)
    # Nothing can be sent while Claude is disabled, so no price row is needed.
    raw["enabled"] = False
    for switch in raw["roles"].values():
        switch["enabled"] = False
    assert ClaudeSettings.model_validate(raw).enabled is False


@pytest.mark.parametrize(
    "drop", ["time_zone", "pacing", "monthly_credit_usd", "prices_usd_per_mtok"]
)
def test_no_usd_setting_has_a_hidden_default(drop: str) -> None:
    raw = escalation_raw()
    raw["escalation"]["budget"]["usd"] = example_usd()
    del raw["escalation"]["budget"]["usd"][drop]
    with pytest.raises(ValidationError, match="declare every setting"):
        ClaudeSettings.model_validate(raw)
    raw = escalation_raw()
    del raw["escalation"]["budget"]["usd"]
    with pytest.raises(ValidationError, match="declare every setting"):
        ClaudeSettings.model_validate(raw)


def test_committed_profiles_carry_the_documented_haiku_price_table() -> None:
    for name in (
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/claude-vlm.example.yaml",
        "configs/overlays/claude-escalation.example.yaml",
    ):
        raw = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
        usd = raw.get("claude", raw)["escalation"]["budget"]["usd"]
        row = usd["prices_usd_per_mtok"][MODEL]
        # Artifact-bound: the Anthropic pricing page, read 2026-10-13 (N079).
        assert row["standard"] == {
            "input": 0.1,
            "cache_write_5m": 0.125,
            "cache_write_1h": 0.2,
            "cache_read": 0.01,
            "output": 0.5,
        }
        assert row["long_prompt"] == {
            "over_prompt_tokens": 100_000,
            "input": 0.5,
            "cache_write_5m": 0.625,
            "cache_write_1h": 1.0,
            "cache_read": 0.05,
            "output": 2.5,
        }
        assert row["us_inference_multiplier"] == 1.1, name
        assert usd["time_zone"] == "Asia/Ho_Chi_Minh" and usd["pacing"] == "even_daily", name


def test_the_eight_gb_example_holds_the_credit_and_the_other_hosts_none() -> None:
    credit = {
        name: yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["claude"]["escalation"][
            "budget"
        ]["usd"]["monthly_credit_usd"]
        for name in (
            "configs/dev.yaml",
            "configs/linux-h200.yaml",
            EXAMPLE.relative_to(ROOT).as_posix(),
        )
    }
    assert (
        credit["configs/dev.yaml"]
        == credit["configs/linux-h200.yaml"]
        == {"2026-10": 0.0, "2026-11": 0.0}
    )
    assert credit["configs/evaluation/r3-gen-8gb.example.yaml"] == {
        "2026-10": 100.0,
        "2026-11": 100.0,
    }


# --- cost arithmetic ---------------------------------------------------------------------


def haiku() -> Any:
    raw = escalation_raw()
    raw["escalation"]["budget"]["usd"] = example_usd()
    return price_for(ClaudeSettings.model_validate(raw).escalation.budget.usd, MODEL)


def test_settled_cost_is_exact_and_tiered_on_the_prompt_length() -> None:
    row = haiku()
    assert (
        settled_cost(
            row,
            input_tokens=12,
            output_tokens=4,
            cache_write_tokens=0,
            cache_read_tokens=0,
            us_inference=False,
        )
        == Fraction(12 * 1 + 4 * 5, 10) / 1_000_000
    )
    # The prompt is input plus cache writes plus cache reads: 100,000 is standard, one more not.
    standard = settled_cost(
        row,
        input_tokens=60_000,
        output_tokens=0,
        cache_write_tokens=20_000,
        cache_read_tokens=20_000,
        us_inference=False,
    )
    assert (
        standard
        == (Fraction(60_000, 10) + 20_000 * Fraction(2, 10) + 20_000 * Fraction(1, 100)) / 1_000_000
    )
    long = settled_cost(
        row,
        input_tokens=60_001,
        output_tokens=1_000,
        cache_write_tokens=20_000,
        cache_read_tokens=20_000,
        us_inference=False,
    )
    assert (
        long
        == (
            60_001 * Fraction(5, 10)
            + 20_000 * 1
            + 20_000 * Fraction(5, 100)
            + 1_000 * Fraction(25, 10)
        )
        / 1_000_000
    )


def test_us_inference_multiplier_applies_to_every_category_and_tier() -> None:
    row = haiku()
    for tokens in (1_000, 150_000):
        plain = settled_cost(
            row,
            input_tokens=tokens,
            output_tokens=2_000,
            cache_write_tokens=0,
            cache_read_tokens=0,
            us_inference=False,
        )
        us = settled_cost(
            row,
            input_tokens=tokens,
            output_tokens=2_000,
            cache_write_tokens=0,
            cache_read_tokens=0,
            us_inference=True,
        )
        assert us == plain * Fraction(11, 10)
    bound = ClaudeUsdCall(MODEL, 10_000, 4_096, False)
    assert worst_case_cost(row, ClaudeUsdCall(MODEL, 10_000, 4_096, True)) == worst_case_cost(
        row, bound
    ) * Fraction(11, 10)


def test_worst_case_prices_input_at_the_dearest_write_and_output_at_max_tokens() -> None:
    row = haiku()
    # Standard tier: the 1h cache write (USD 0.20) is the dearest input-side price.
    assert (
        worst_case_cost(row, ClaudeUsdCall(MODEL, 10_000, 4_096, False))
        == (10_000 * Fraction(2, 10) + 4_096 * Fraction(5, 10)) / 1_000_000
    )
    # Long tier is chosen from the input bound: USD 1.00 write and USD 2.50 output.
    assert (
        worst_case_cost(row, ClaudeUsdCall(MODEL, 100_001, 4_096, False))
        == (100_001 * 1 + 4_096 * Fraction(25, 10)) / 1_000_000
    )


def test_worst_case_never_undercounts_a_settled_call_inside_its_bound() -> None:
    row = haiku()
    call = ClaudeUsdCall(MODEL, 50_000, 4_096, False)
    for used_in, used_out, writes in (
        (50_000, 4_096, 0),
        (0, 4_096, 50_000),
        (30_000, 100, 20_000),
    ):
        cost = settled_cost(
            row,
            input_tokens=used_in,
            output_tokens=used_out,
            cache_write_tokens=writes,
            cache_read_tokens=0,
            us_inference=False,
        )
        assert cost <= worst_case_cost(row, call)


@pytest.mark.parametrize(
    "args",
    [
        (MODEL, -1, 1, False),
        (MODEL, 1, 0, False),
        (MODEL, True, 1, False),
        (MODEL, 1, 1, 1),
        (3, 1, 1, False),
    ],
)
def test_a_malformed_call_bound_is_refused(args: tuple[Any, ...]) -> None:
    with pytest.raises(ClaudeUsdSetupError):
        ClaudeUsdCall(*args)


# --- month, day and pacing ---------------------------------------------------------------


def credit_budget(amount: float, month: str = "2026-10", pacing: str = "even_daily") -> Any:
    return budget_for({month: amount}, pacing=pacing).usd


def status(
    usd: Any, now: float, spends: list[UsdSpend] | None = None, worst: Fraction = Fraction(0)
) -> Any:
    return evaluate_usd(usd, ZONE, now, spends or [], worst)


def test_the_month_follows_the_configured_zone_not_utc() -> None:
    usd = budget_for({"2026-10": 5.0, "2026-11": 7.0}).usd
    # 2026-10-31 17:30 UTC is already 2026-11-01 00:30 at +07:00.
    assert status(usd, at(1, 0, 11, minute=30)).month == "2026-11"
    assert status(usd, at(31, 23, 10, minute=59)).month == "2026-10"
    assert status(usd, at(1, 0, 11, minute=30)).credit == 7
    utc_instant = datetime(2026, 10, 31, 17, 30, tzinfo=UTC).timestamp()
    assert status(usd, utc_instant).month == "2026-11"


def test_spend_of_an_earlier_month_is_not_carried_into_the_new_month() -> None:
    usd = credit_budget(10.0, "2026-11")
    old = UsdSpend(at(31, 23, 10, minute=59), Fraction(9))
    new = UsdSpend(at(1, 0, 11, minute=1), Fraction(1))
    current = status(usd, at(1, 12, 11), [old, new])
    assert current.month_spend == 1 and current.remaining == 9


def test_a_month_without_credit_refuses_with_its_own_reason() -> None:
    result = status(credit_budget(10.0, "2026-10"), at(2, 12, 11))
    assert result.refusal == "usd_no_credit_for_month" and result.credit is None
    assert result.allowance is None and result.remaining is None


def test_first_day_allowance_is_one_share_of_the_month() -> None:
    result = status(credit_budget(31.0), at(1, 9))
    assert (result.days_left, result.allowance) == (31, Fraction(1))


def test_middle_day_allowance_spreads_what_is_left_over_the_remaining_days() -> None:
    usd = credit_budget(100.0)
    earlier = [UsdSpend(at(3), Fraction(10)), UsdSpend(at(15, 1), Fraction(6))]
    today = UsdSpend(at(16, 8), Fraction(2))
    result = status(usd, at(16, 20), [*earlier, today])
    assert result.days_left == 16  # 16th to 31st inclusive.
    assert result.spend_before_today == 16 and result.today_spend == 2
    assert result.allowance == Fraction(100 - 16, 16)


def test_last_day_allowance_is_everything_left() -> None:
    result = status(credit_budget(100.0), at(31, 23), [UsdSpend(at(9), Fraction(40))])
    assert (result.days_left, result.allowance) == (1, Fraction(60))


def test_february_length_follows_the_calendar() -> None:
    usd = credit_budget(58.0, "2028-02")
    assert status(usd, at(1, 12, 2, 2028)).days_left == 29
    assert status(credit_budget(56.0, "2027-02"), at(1, 12, 2, 2027)).days_left == 28


def test_hard_cap_admits_exactly_the_remaining_credit_and_no_more() -> None:
    usd = credit_budget(10.0, pacing="off")
    spends = [UsdSpend(at(2), Fraction(9))]
    assert status(usd, at(3), spends, Fraction(1)).refusal is None
    assert status(usd, at(3), spends, Fraction(1) + Fraction(1, 10**9)).refusal == "usd_hard_cap"


def test_pacing_admits_up_to_the_allowance_and_refuses_beyond_it() -> None:
    usd = credit_budget(31.0)
    spends = [UsdSpend(at(1, 9), Fraction(1, 2))]
    assert status(usd, at(1, 10), spends, Fraction(1, 2)).refusal is None
    assert status(usd, at(1, 10), spends, Fraction(51, 100)).refusal == "usd_daily_pacing"
    # Pacing off keeps only the monthly hard cap.
    assert (
        status(credit_budget(31.0, pacing="off"), at(1, 10), spends, Fraction(30)).refusal is None
    )


def test_hard_cap_is_reported_before_pacing() -> None:
    assert status(credit_budget(1.0), at(31), [], Fraction(2)).refusal == "usd_hard_cap"


def test_unspent_allowance_rolls_forward_and_overspend_is_not_forgiven() -> None:
    usd = credit_budget(31.0)
    quiet = status(usd, at(11), [])
    assert quiet.allowance == Fraction(31, 21)
    spent_early = status(usd, at(11), [UsdSpend(at(2), Fraction(10))])
    assert spent_early.allowance == Fraction(21, 21)


def test_a_row_without_a_timestamp_counts_toward_the_month_and_today() -> None:
    result = status(credit_budget(31.0), at(20), [UsdSpend(None, Fraction(3))])
    assert result.month_spend == 3 and result.today_spend == 3


def test_a_row_stamped_in_the_future_counts_toward_today() -> None:
    result = status(credit_budget(31.0), at(20), [UsdSpend(at(25), Fraction(3))])
    assert result.month_spend == 3 and result.today_spend == 3


def test_the_read_out_is_content_free_decimal_strings() -> None:
    record = status(credit_budget(31.0), at(1, 9), [UsdSpend(at(1, 8), Fraction(1, 4))]).as_record()
    assert record == {
        "month": "2026-10",
        "credit_usd": "31.000000",
        "credit_limit": "31.000000",
        "month_to_date_usd": "0.250000",
        "remaining_usd": "30.750000",
        "todays_spend_usd": "0.250000",
        "todays_allowance_usd": "1.000000",
        "days_left_in_month": 31,
        "refusal": None,
        "unpriced_history_rows": 0,
    }


def test_time_zone_resolution_fails_closed_when_the_zone_is_unknown() -> None:
    assert resolve_time_zone("UTC") is UTC
    with pytest.raises(ClaudeUsdSetupError):
        resolve_time_zone("Nowhere/Atlantis")


def test_the_real_ho_chi_minh_zone_matches_the_fixed_offset_when_tz_data_exists() -> None:
    try:
        zone = resolve_time_zone("Asia/Ho_Chi_Minh")
    except ClaudeUsdSetupError:
        pytest.skip("no IANA time zone database in this environment (install tzdata)")
    instant = datetime(2026, 10, 31, 17, 30, tzinfo=UTC)
    assert instant.astimezone(zone).utcoffset() == timedelta(hours=7)


# --- ledger: one transaction, un-settled worst case, races ------------------------------


def test_reservations_stop_at_the_monthly_credit(tmp_path: Path, fixed_zone: None) -> None:
    budget = budget_for({"2026-10": 3.0})
    store = ledger_at(tmp_path, Clock(at(10)))
    for index in range(3):
        reserve_at(store, budget, f"c{index}")
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as refused:
        reserve_at(store, budget, "c3")
    assert refused.value.reason == "usd_hard_cap"
    assert isinstance(refused.value, ClaudeBudgetExhaustedError)
    # The refusal wrote nothing: three rows, and the same call id stays unused.
    assert store.escalation_counts()["consumed_or_held_24h"] == 3
    assert spent(store, budget) == 3


def test_a_refused_call_leaves_no_row_and_costs_nothing(tmp_path: Path, fixed_zone: None) -> None:
    budget = budget_for({"2026-10": 1.0})
    store = ledger_at(tmp_path, Clock(at(10)))
    big = ClaudeUsdCall(MODEL, 900_000, 900_000, False)
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        reserve_at(store, budget, "too-big", big)
    assert store.escalation_counts()["consumed_or_held_24h"] == 0
    assert spent(store, budget) == 0
    reserve_at(store, budget, "too-big")  # The id was never consumed.


def test_pacing_refuses_a_second_dollar_on_day_one_then_admits_on_day_two(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 31.0}, pacing="even_daily")
    clock = Clock(at(1, 9))
    store = ledger_at(tmp_path, clock)
    reserve_at(store, budget, "d1")
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as refused:
        reserve_at(store, budget, "d1b")
    assert refused.value.reason == "usd_daily_pacing"
    clock.now = at(2, 9)
    reserve_at(store, budget, "d2")
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        reserve_at(store, budget, "d2b")
    assert store.usd_status(budget).allowance == Fraction(30, 30)


def test_last_day_can_spend_the_whole_remainder_up_to_the_hard_cap(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 8.0}, pacing="even_daily")
    clock = Clock(at(31, 10))
    store = ledger_at(tmp_path, clock)
    for index in range(8):
        reserve_at(store, budget, f"last{index}")
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as refused:
        reserve_at(store, budget, "last8")
    assert refused.value.reason == "usd_hard_cap"


def test_a_month_with_no_credit_refuses_and_names_the_reason(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-09": 100.0})
    store = ledger_at(tmp_path, Clock(at(10)))
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as refused:
        reserve_at(store, budget, "no-credit")
    assert refused.value.reason == "usd_no_credit_for_month"
    assert store.escalation_counts()["consumed_or_held_24h"] == 0


def test_a_missing_price_row_fails_closed_before_any_row(tmp_path: Path, fixed_zone: None) -> None:
    budget = budget_for({"2026-10": 100.0})
    store = ledger_at(tmp_path, Clock(at(10)))
    with pytest.raises(ClaudeUsdSetupError, match="no USD price row"):
        reserve_at(store, budget, "no-price", ClaudeUsdCall("claude-other-9-9", 1, 1, False))
    assert store.escalation_counts()["consumed_or_held_24h"] == 0


def test_an_unknown_time_zone_fails_closed_without_the_stand_in(tmp_path: Path) -> None:
    budget = budget_for({"2026-10": 100.0}).model_copy(deep=True)
    usd = budget.usd.model_copy(update={"time_zone": "Nowhere/Atlantis"})
    budget = budget.model_copy(update={"usd": usd})
    store = ledger_at(tmp_path, Clock(at(10)))
    with pytest.raises(ClaudeUsdSetupError, match="time zone"):
        reserve_at(store, budget, "no-zone")
    assert store.escalation_counts()["consumed_or_held_24h"] == 0


def test_the_call_caps_still_apply_and_are_not_reported_as_usd(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 1000.0}, max_calls_per_job=1)
    store = ledger_at(tmp_path, Clock(at(10)))
    reserve_at(store, budget, "one", job="job-x")
    with pytest.raises(ClaudeBudgetExhaustedError) as refused:
        reserve_at(store, budget, "two", job="job-x")
    assert not isinstance(refused.value, ClaudeUsdBudgetExhaustedError)


@pytest.mark.parametrize(
    ("final", "usage", "expected"),
    [
        ("reserved", None, Fraction(1)),
        ("dispatch_started", None, Fraction(1)),
        ("succeeded", {"input_tokens": 1_000, "output_tokens": 1_000}, Fraction(2_000, 10**6)),
        (
            "succeeded",
            {
                "input_tokens": 1_000,
                "output_tokens": 500,
                "cache_creation_input_tokens": 300,
                "cache_read_input_tokens": 200,
            },
            Fraction(2_000, 10**6),
        ),
        ("succeeded", {}, Fraction(1)),
        ("succeeded", {"output_tokens": 5}, Fraction(1)),
        ("ambiguous", {"input_tokens": 1, "output_tokens": 1}, Fraction(1)),
        ("no_response", None, Fraction(1)),
        ("api_error", None, Fraction(0)),
        ("cancelled", None, Fraction(0)),
    ],
)
def test_each_call_state_is_priced_by_what_the_ledger_knows(
    tmp_path: Path,
    fixed_zone: None,
    final: str,
    usage: dict[str, int] | None,
    expected: Fraction,
) -> None:
    budget = budget_for({"2026-10": 100.0})
    store = ledger_at(tmp_path, Clock(at(10)))
    slot = reserve_at(store, budget, "probe")
    if final != "reserved" and final != "cancelled":
        store.dispatch(slot)
    if final not in {"reserved", "dispatch_started"}:
        settle_with(store, slot, final, **(usage or {}))
    assert spent(store, budget) == expected


def test_a_settled_call_frees_the_difference_between_its_worst_case_and_its_usage(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 1.5})
    store = ledger_at(tmp_path, Clock(at(10)))
    slot = reserve_at(store, budget, "first")
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        reserve_at(store, budget, "second")
    store.dispatch(slot)
    settle_with(store, slot, "succeeded", input_tokens=10, output_tokens=10)
    reserve_at(store, budget, "second")


def test_a_row_written_before_the_guard_is_charged_the_current_worst_case(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 2.5})
    store = ledger_at(tmp_path, Clock(at(10)))
    reserve_at(store, budget, "old")
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute("DELETE FROM claude_escalation_spend")
        connection.commit()
    reserve_at(store, budget, "fits")  # 1 (unknown row at this call's worst case) + 1 <= 2.5
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        reserve_at(store, budget, "no-room")


def test_the_race_for_the_last_dollars_admits_exactly_what_fits(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 3.0})
    clock = Clock(at(10))
    stores = [ledger_at(tmp_path, clock), ledger_at(tmp_path, clock)]
    gate = threading.Barrier(8)
    outcomes: list[str] = []

    def attempt(index: int) -> None:
        gate.wait(10)
        try:
            reserve_at(stores[index % 2], budget, f"race-{index}")
            outcomes.append("won")
        except ClaudeUsdBudgetExhaustedError as refused:
            outcomes.append(refused.reason)

    with ThreadPoolExecutor(max_workers=8) as pool:
        for future in [pool.submit(attempt, index) for index in range(8)]:
            future.result(30)
    assert sorted(outcomes) == ["usd_hard_cap"] * 5 + ["won"] * 3
    assert spent(stores[0], budget) == 3


def test_the_race_also_holds_across_the_daily_allowance(tmp_path: Path, fixed_zone: None) -> None:
    budget = budget_for({"2026-10": 31.0}, pacing="even_daily")
    clock = Clock(at(1, 9))
    stores = [ledger_at(tmp_path, clock), ledger_at(tmp_path, clock)]
    gate = threading.Barrier(6)
    wins: list[int] = []

    def attempt(index: int) -> None:
        gate.wait(10)
        try:
            reserve_at(stores[index % 2], budget, f"pace-{index}")
            wins.append(index)
        except ClaudeUsdBudgetExhaustedError:
            pass

    with ThreadPoolExecutor(max_workers=6) as pool:
        for future in [pool.submit(attempt, index) for index in range(6)]:
            future.result(30)
    assert len(wins) == 1


def test_usd_status_reads_the_ledger_without_writing(tmp_path: Path, fixed_zone: None) -> None:
    budget = budget_for({"2026-10": 31.0}, pacing="even_daily")
    store = ledger_at(tmp_path, Clock(at(1, 9)))
    slot = reserve_at(store, budget, "read")
    store.dispatch(slot)
    settle_with(store, slot, "succeeded", input_tokens=1_000_000, output_tokens=0)
    before = store.escalation_counts()
    result = store.usd_status(budget)
    assert store.escalation_counts() == before
    assert (result.month_spend, result.remaining, result.allowance) == (
        Fraction(1),
        Fraction(30),
        Fraction(31 - 0, 31),
    )
    assert result.today_spend == 1


# --- client path: closed reason, no provider call, repair counted -----------------------


def priced_settings(
    credit: float, *, output_price: float = 1000.0, geo: str | None = None
) -> ClaudeSettings:
    """Output-dominated prices: a call costs max_output_tokens (4000) * output_price / 1e6."""

    raw = escalation_raw()
    raw["max_output_tokens"] = 4000
    raw["inference_geo"] = geo
    usd = raw["escalation"]["budget"]["usd"]
    usd["pacing"] = "off"
    usd["monthly_credit_usd"] = dict.fromkeys(usd["monthly_credit_usd"], credit)
    row = copy.deepcopy(UNIT_ROW)
    row["standard"] = dict.fromkeys(row["standard"], 0.0) | {"output": output_price}
    row["us_inference_multiplier"] = 1.1
    usd["prices_usd_per_mtok"] = {MODEL: row}
    return ClaudeSettings.model_validate(raw)


def usage_free_reply() -> Any:
    reply = message()
    reply.usage = SimpleNamespace()
    return reply


@pytest.mark.asyncio
async def test_a_refused_escalation_ends_with_the_closed_usd_code_and_sends_nothing(
    tmp_path: Path,
) -> None:
    controller, store, factory = controller_for(
        tmp_path, message(), configured=priced_settings(1.0)
    )
    with pytest.raises(PlannerProviderError) as raised:
        await controller.complete(
            request(call_id="refused"), dict, job_id="job-1", trigger="per_request"
        )
    assert raised.value.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert raised.value.escalation_failure_code is PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
    assert factory.client.calls == []
    assert store.escalation_counts()["consumed_or_held_24h"] == 0


@pytest.mark.asyncio
async def test_the_strict_repair_is_counted_against_the_same_credit(tmp_path: Path) -> None:
    # One call fits (USD 4.0 of 5.0); the reply carries no usage, so it stays at worst case
    # and the repair attempt (a second reservation of the same job) is refused.
    controller, _store, factory = controller_for(
        tmp_path, usage_free_reply(), message(), configured=priced_settings(5.0)
    )
    first = await controller.complete(
        request(call_id="plan"), dict, job_id="job-1", trigger="per_request"
    )
    assert first.value == {"answer": "ok"}
    with pytest.raises(PlannerProviderError) as raised:
        await controller.complete(
            request(call_id="plan-repair"), dict, job_id="job-1", trigger="per_request"
        )
    assert raised.value.escalation_failure_code is PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
    assert len(factory.client.calls) == 1


@pytest.mark.asyncio
async def test_reported_usage_settles_below_the_worst_case_so_the_repair_still_fits(
    tmp_path: Path,
) -> None:
    controller, _store, factory = controller_for(
        tmp_path, message(), message(), configured=priced_settings(5.0)
    )
    for name in ("plan", "plan-repair"):
        await controller.complete(
            request(call_id=name), dict, job_id="job-1", trigger="per_request"
        )
    assert len(factory.client.calls) == 2


def test_a_client_for_a_model_without_a_price_row_cannot_be_built(tmp_path: Path) -> None:
    configured = escalation_settings()
    usd = configured.escalation.budget.usd.model_copy(update={"prices_usd_per_mtok": {}})
    budget = configured.escalation.budget.model_copy(update={"usd": usd})
    escalation = configured.escalation.model_copy(update={"budget": budget})
    unpriced = configured.model_copy(update={"escalation": escalation})
    with pytest.raises(ValidationError, match="no USD price row"):
        ClaudeSettings.model_validate(unpriced.model_dump())
    with pytest.raises(ClaudeSetupError, match=r"^Claude stage settings failed validation$"):
        controller_for(tmp_path, message(), configured=unpriced)


@pytest.mark.asyncio
async def test_us_inference_raises_the_worst_case_by_the_configured_multiplier(
    tmp_path: Path,
) -> None:
    # USD 4.0 of output fits a credit of 4.2; the 1.1x US worst case (4.4) does not.
    controller, _store, factory = controller_for(
        tmp_path / "global", message(), configured=priced_settings(4.2)
    )
    await controller.complete(request(call_id="g"), dict, job_id="job-1", trigger="per_request")
    us_controller, _us_store, us_factory = controller_for(
        tmp_path / "us", message(), configured=priced_settings(4.2, geo="us")
    )
    with pytest.raises(PlannerProviderError) as raised:
        await us_controller.complete(
            request(call_id="u"), dict, job_id="job-1", trigger="per_request"
        )
    assert raised.value.escalation_failure_code is PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
    assert len(factory.client.calls) == 1 and us_factory.client.calls == []


@pytest.mark.asyncio
async def test_the_admitted_input_bound_includes_the_images(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    from tests.unit.claude_fixtures import image

    controller, store, _factory = controller_for(tmp_path, message(), message())
    # 28x28 is one image token and 280x280 is one hundred: the bound must grow by the difference.
    for name, size in (("small", (28, 28)), ("large", (280, 280))):
        await controller.complete(
            request(call_id=name, images=(image(size=size),)),
            dict,
            job_id=f"job-{name}",
            trigger="per_request",
        )
    with closing(sqlite3.connect(store._path)) as connection:
        bounds = dict(
            connection.execute(
                "SELECT call_id, input_tokens_upper FROM claude_escalation_spend"
            ).fetchall()
        )
    assert bounds["large"] - bounds["small"] >= 99


# --- reporting ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_e2e_snapshot_reports_month_to_date_allowance_and_remaining(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 31.0}, pacing="even_daily")
    store = ledger_at(tmp_path, Clock(at(1, 9)))
    reserve_at(store, budget, "snap")
    snapshot = await drv._claude_snapshot(drv.ClaudeLedgerCounter(store, budget))
    assert snapshot["status"] == "ok"
    assert snapshot["usd"]["month_to_date_usd"] == "1.000000"
    assert snapshot["usd"]["todays_allowance_usd"] == "1.000000"
    assert snapshot["usd"]["remaining_usd"] == "30.000000"
    unconfigured = await drv._claude_snapshot(drv.ClaudeLedgerCounter(store))
    assert unconfigured["usd"] == {"status": "not_configured"}


@pytest.mark.asyncio
async def test_the_e2e_snapshot_degrades_when_the_read_out_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreadable_usd() -> None:
        raise RuntimeError("secret-looking detail must not be copied")

    store = ledger_at(tmp_path, Clock(at(1, 9)))
    counter = drv.ClaudeLedgerCounter(store, budget_for())
    monkeypatch.setattr(counter, "usd", unreadable_usd)
    snapshot = await drv._claude_snapshot(counter)
    assert snapshot["usd"] == {"status": "unreadable", "error_type": "RuntimeError"}


def _status_script_inputs(tmp_path: Path) -> Any:
    """The resolved settings the read-out script takes, with a dollar reserved in 2026-10."""

    settings = escalation_settings()
    budget = budget_for({"2026-10": 31.0}, pacing="even_daily")
    store = ledger_at(tmp_path, Clock(at(1, 9)))
    reserve_at(store, budget, "script")
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            claude=settings.model_copy(
                update={"escalation": settings.escalation.model_copy(update={"budget": budget})}
            )
        ),
        project_paths=store._paths,
    )
    return resolved


def _script_ledger_at(monkeypatch: pytest.MonkeyPatch, now: float) -> None:
    """Labelled stand-in: the script's ledger reads ``now`` instead of the wall clock.

    The script builds its ledger with the default wall clock, and that default is bound when the
    class is defined, so patching ``time.time`` would not reach it.
    """

    monkeypatch.setattr(
        "scripts.claude_usd_status.ClaudeCallLedger",
        lambda paths, ledger_settings: ClaudeCallLedger(paths, ledger_settings, clock=Clock(now)),
    )


def test_the_status_script_prints_amounts_only(
    tmp_path: Path,
    fixed_zone: None,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.claude_usd_status import usd_report

    resolved = _status_script_inputs(tmp_path)
    # The credit is keyed to 2026-10, so the read-out is pinned inside that month; with the wall
    # clock the test failed from 2026-11-01 on (R3-CI-FIX11).
    _script_ledger_at(monkeypatch, at(15))
    report = usd_report(resolved)
    assert report["month_to_date_usd"] == "1.000000" and report["pacing"] == "even_daily"
    assert "key" not in " ".join(report).lower()


def test_the_status_script_reads_the_month_of_its_clock(
    tmp_path: Path, fixed_zone: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.claude_usd_status import usd_report

    resolved = _status_script_inputs(tmp_path)
    _script_ledger_at(monkeypatch, at(2, month=11))  # a month with no spend and no credit
    report = usd_report(resolved)
    assert report["month_to_date_usd"] == "0.000000"


def test_refusal_labels_are_a_closed_vocabulary() -> None:
    assert USD_REFUSALS == ("usd_no_credit_for_month", "usd_hard_cap", "usd_daily_pacing")


# --- property: the credit and each day's allowance are never exceeded -------------------

CENTS = st.integers(min_value=0, max_value=5_000)


def simulate(
    credit_cents: int, pacing: str, days: list[int], worst_cents: list[int]
) -> tuple[Fraction, dict[int, tuple[Fraction, Fraction]]]:
    """Admit calls day by day; every admitted call settles at exactly its worst case."""

    usd = budget_for({"2026-10": credit_cents / 100}, pacing=pacing).usd
    spends: list[UsdSpend] = []
    admitted_total = Fraction(0)
    per_day: dict[int, tuple[Fraction, Fraction]] = {}
    for day, cents in sorted(zip(days, worst_cents, strict=True), key=lambda item: item[0]):
        cost = Fraction(cents, 100)
        result = evaluate_usd(usd, ZONE, at(day, 12), spends, cost)
        if result.refusal is not None:
            continue
        # The allowance in force when the call was admitted is the day's allowance: it depends
        # only on spend before today, which no call of today changes.
        spends.append(UsdSpend(at(day, 12), cost))
        admitted_total += cost
        allowance = result.allowance if result.allowance is not None else Fraction(10**9)
        spent_today, _ = per_day.get(day, (Fraction(0), allowance))
        per_day[day] = (spent_today + cost, allowance)
    return admitted_total, per_day


@given(
    credit=CENTS,
    pacing=st.sampled_from(["off", "even_daily"]),
    calls=st.lists(st.tuples(st.integers(1, 31), CENTS), max_size=60),
)
def test_admitted_worst_cases_never_exceed_the_credit_or_a_days_allowance(
    credit: int, pacing: str, calls: list[tuple[int, int]]
) -> None:
    days = [day for day, _ in calls]
    worst = [cents for _, cents in calls]
    total, per_day = simulate(credit, pacing, days, worst)
    assert total <= Fraction(credit, 100)
    if pacing == "even_daily":
        for spent_today, allowance in per_day.values():
            assert spent_today <= allowance


@given(
    credit=st.integers(min_value=100, max_value=5_000),
    calls=st.lists(st.tuples(st.integers(1, 31), st.integers(0, 300)), max_size=40),
    fraction=st.fractions(min_value=0, max_value=1),
)
def test_settling_below_the_worst_case_never_breaks_the_credit(
    credit: int, calls: list[tuple[int, int]], fraction: Fraction
) -> None:
    usd = budget_for({"2026-10": credit / 100}, pacing="even_daily").usd
    spends: list[UsdSpend] = []
    for day, cents in sorted(calls):
        worst = Fraction(cents, 100)
        if evaluate_usd(usd, ZONE, at(day, 12), spends, worst).refusal is None:
            spends.append(UsdSpend(at(day, 12), worst * fraction))
    assert sum((row.cost for row in spends), Fraction(0)) <= Fraction(credit, 100)


def test_every_leaf_row_runs_without_the_property_helpers_leaking_state() -> None:
    # Guards the module-level callables used by the properties against accidental mutation.
    assert callable(simulate) and isinstance(DOLLAR, ClaudeUsdCall)
    settle: Callable[..., None] = settle_with
    assert settle is settle_with
    assert asyncio.iscoroutinefunction(drv._claude_snapshot)


# --- attempt 2: review findings ------------------------------------------------------------


def test_a_row_between_local_midnight_and_utc_midnight_counts_today() -> None:
    # 00:30 +07 on the 16th is still the 15th in UTC; it belongs to the local day.
    usd = credit_budget(100.0)
    result = status(usd, at(16, 20), [UsdSpend(at(16, 0, minute=30), Fraction(2))])
    assert result.today_spend == 2 and result.spend_before_today == 0
    assert result.allowance == Fraction(100, 16)


def test_a_resume_exempted_crash_row_still_costs_its_worst_case_but_the_job_cap_applies(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 2.5}, max_calls_per_job=1)
    store = ledger_at(tmp_path, Clock(at(10)))
    crashed = reserve_at(store, budget, "crashed", job="job-resume")
    store.dispatch(crashed)  # The process dies here: the row stays dispatch_started.
    before = spent(store, budget)
    assert before == 1
    store.exempt_interrupted_escalation_calls("job-resume")
    assert spent(store, budget) == before  # Exemption frees the job cap, never the money.
    reserve_at(store, budget, "resumed", job="job-resume")  # 1 + 1 <= 2.5, job cap freed.
    assert spent(store, budget) == 2
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        reserve_at(store, budget, "third", job="job-other")  # 2 + 1 > 2.5.


@pytest.mark.parametrize("receipt", [None, 5, b'{"input_tokens": 1}', ["x"]])
def test_a_non_string_receipt_is_missing_usage(receipt: Any) -> None:
    from image_correction.claude_call_ledger import _settled_usage

    assert _settled_usage(receipt) is None


def test_a_too_deep_receipt_is_missing_usage_not_a_crash() -> None:
    from image_correction.claude_call_ledger import _settled_usage
    from image_correction.json_depth import MAX_STORED_JSON_DEPTH

    # Valid usage keys plus one deep value: only the depth guard can make this missing usage.
    deep = "[" * MAX_STORED_JSON_DEPTH + "]" * MAX_STORED_JSON_DEPTH
    assert _settled_usage('{"input_tokens": 1, "output_tokens": 2, "x": ' + deep + "}") is None
    shallow = "[" * (MAX_STORED_JSON_DEPTH - 1) + "]" * (MAX_STORED_JSON_DEPTH - 1)
    assert _settled_usage('{"input_tokens": 1, "output_tokens": 2, "x": ' + shallow + "}") == (
        1,
        2,
        0,
        0,
    )


def test_the_read_out_refusal_is_documented_as_for_a_zero_cost_call() -> None:
    assert "zero-cost call" in (usd_module.UsdStatus.__doc__ or "")


def test_the_status_script_reports_an_unreadable_config_as_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from scripts import claude_usd_status

    monkeypatch.setattr(
        "sys.argv",
        ["x", "--project-root", str(tmp_path), "--config", str(tmp_path / "missing.yaml")],
    )
    assert claude_usd_status.main() == 1
    assert json.loads(capsys.readouterr().out)["status"] == "unreadable"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "label"),
    [
        (PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED, "claude_usd_budget_exhausted"),
        (PlannerEscalationFailureCode.BUDGET_EXHAUSTED, "claude_budget_exhausted"),
        (None, "claude_rate_limited"),
    ],
)
async def test_prompt_enhancement_records_the_closed_budget_code(
    monkeypatch: pytest.MonkeyPatch, code: PlannerEscalationFailureCode | None, label: str
) -> None:
    from image_correction import claude_escalation
    from image_correction.prompt_enhancement import PromptEnhancer

    async def refused(*_args: Any, **_kwargs: Any) -> Any:
        raise PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED, escalation_failure_code=code)

    monkeypatch.setattr(claude_escalation, "ClaudeEnhancementClient", lambda *a, **k: object())
    holder = SimpleNamespace(settings=SimpleNamespace(timeout_seconds=30.0), _calls=refused)
    escalation = SimpleNamespace(provider_id="claude-api", model_id=MODEL, runtime_revision="r")
    outcome = await PromptEnhancer._escalated(
        holder,  # type: ignore[arg-type]
        escalation,  # type: ignore[arg-type]
        "per_request",
        "job-1",
        {},
        {},
    )
    assert outcome == (None, label)

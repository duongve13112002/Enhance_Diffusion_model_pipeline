"""Every Claude call, evaluation purposes included, is priced into the monthly USD credit.

R-094, R-095, decisions 297c and 301b. CPU only: the real SQLite ledger and the real guard; the
Claude transport is the labelled scripted double of ``test_claude_escalation`` and the Models
request is a labelled stand-in; no HTTP, no credential, no paid call.
"""

from __future__ import annotations

import ast
import asyncio
import copy
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from image_correction import claude_usd_budget as usd_module
from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    ClaudeUsdBudgetExhaustedError,
)
from image_correction.claude_settings import ClaudeSettings
from image_correction.claude_usd_budget import ClaudeUsdCall, ClaudeUsdSetupError
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.secrets import LoadedSecret
from scripts import claude_vlm_smoke
from tests.unit.claude_fixtures import ROOT, client, message, paths, profile, request
from tests.unit.test_claude_escalation import (
    Clock,
    ScriptedClaude,
    controller_for,
    escalation_raw,
    escalation_settings,
    ledger_at,
)
from tests.unit.test_claude_usd_budget import (
    DOLLAR,
    MODEL,
    UNIT_ROW,
    ZONE,
    at,
    budget_for,
)

CODE = PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED


@pytest.fixture
def fixed_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Labelled stand-in: the ledger resolves every configured zone to +07:00."""

    monkeypatch.setattr(usd_module, "resolve_time_zone", lambda name: ZONE)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def evaluate(
    store: ClaudeCallLedger,
    budget: Any,
    name: str,
    call: ClaudeUsdCall = DOLLAR,
    role: str = "planner",
) -> Any:
    return store.reserve(name, digest(name), role, budget.usd, call)  # type: ignore[arg-type]


def escalate(store: ClaudeCallLedger, budget: Any, name: str, call: ClaudeUsdCall = DOLLAR) -> Any:
    return store.reserve_escalation(
        name,
        digest(name),
        "count",
        f"job-{name}",
        budget,
        call,  # type: ignore[arg-type]
    )


def settle_evaluation(store: ClaudeCallLedger, slot: Any, **usage: int) -> None:
    store.dispatch(slot)
    store.settle(slot, "succeeded", {"model_id": MODEL, **usage})


def rows(store: ClaudeCallLedger, query: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(store._path)) as connection:
        return connection.execute(query).fetchall()


# --- the ledger prices an evaluation reservation like an escalation one -------------------


def test_an_evaluation_reservation_stops_at_the_monthly_credit(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 2.0})
    store = ledger_at(tmp_path, Clock(at(10)))
    evaluate(store, budget, "one")
    evaluate(store, budget, "two")
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as refused:
        evaluate(store, budget, "three")
    assert refused.value.reason == "usd_hard_cap"
    assert len(rows(store, "SELECT 1 FROM claude_call_reservations")) == 2


def test_an_evaluation_refusal_leaves_no_row_and_costs_nothing(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 0.5})
    store = ledger_at(tmp_path, Clock(at(10)))
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        evaluate(store, budget, "too-dear")
    assert rows(store, "SELECT 1 FROM claude_call_reservations") == []
    assert rows(store, "SELECT 1 FROM claude_escalation_spend") == []
    assert store.usd_status(budget).month_spend == 0


def test_a_month_without_credit_refuses_an_evaluation_call(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-09": 100.0})
    store = ledger_at(tmp_path, Clock(at(10)))
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as refused:
        evaluate(store, budget, "no-credit")
    assert refused.value.reason == "usd_no_credit_for_month"


def test_pacing_limits_evaluation_calls_to_the_days_allowance(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 31.0}, pacing="even_daily")
    clock = Clock(at(1, 9))
    store = ledger_at(tmp_path, clock)
    evaluate(store, budget, "day-one")
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as refused:
        evaluate(store, budget, "day-one-again")
    assert refused.value.reason == "usd_daily_pacing"
    clock.now = at(2, 9)
    evaluate(store, budget, "day-two")


def test_an_evaluation_row_is_stamped_and_carries_its_admission_bound(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for()
    store = ledger_at(tmp_path, Clock(at(10)))
    evaluate(store, budget, "stamped", ClaudeUsdCall(MODEL, 7, 9, True))
    assert rows(store, "SELECT purpose, job_id, reserved_at FROM claude_call_reservations") == [
        ("evaluation", None, at(10))
    ]
    assert rows(store, "SELECT * FROM claude_escalation_spend") == [("stamped", MODEL, 7, 9, 1, 1)]


def test_a_settled_evaluation_call_costs_its_usage_and_frees_the_rest(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 1.5})
    store = ledger_at(tmp_path, Clock(at(10)))
    slot = evaluate(store, budget, "first")
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        evaluate(store, budget, "second")
    settle_evaluation(store, slot, input_tokens=1_000, output_tokens=1_000)
    assert store.usd_status(budget).month_spend == Fraction(2_000, 10**6)
    evaluate(store, budget, "second")


@pytest.mark.parametrize("state", ["api_error", "cancelled"])
def test_an_unbilled_evaluation_call_frees_its_reserve(
    tmp_path: Path, fixed_zone: None, state: str
) -> None:
    budget = budget_for({"2026-10": 1.0})
    store = ledger_at(tmp_path, Clock(at(10)))
    slot = evaluate(store, budget, "unbilled")
    if state == "api_error":
        store.dispatch(slot)
    store.settle(slot, state)  # type: ignore[arg-type]
    assert store.usd_status(budget).month_spend == 0


def test_the_two_purposes_draw_on_one_credit(tmp_path: Path, fixed_zone: None) -> None:
    budget = budget_for({"2026-10": 2.5})
    store = ledger_at(tmp_path, Clock(at(10)))
    evaluate(store, budget, "evaluation")
    escalate(store, budget, "escalation")
    for refused in (
        lambda: evaluate(store, budget, "evaluation-2"),
        lambda: escalate(store, budget, "escalation-2"),
    ):
        with pytest.raises(ClaudeUsdBudgetExhaustedError):
            refused()
    assert store.counts()["consumed_or_held"] == 1
    assert store.escalation_counts()["consumed_or_held_24h"] == 1


def test_the_call_caps_are_checked_before_the_credit_and_stay_distinct(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for({"2026-10": 1.0})
    store = ledger_at(
        tmp_path,
        Clock(at(10)),
        max_successful_calls=1,
        role_limits={"planner": 1, "audit": 1, "verification": 1, "reader": 0},
    )
    slot = evaluate(store, budget, "only")
    settle_evaluation(store, slot, input_tokens=500_000, output_tokens=500_000)
    # Both the lifetime cap and the credit are exhausted: the cap is reported, not the USD label.
    with pytest.raises(ClaudeBudgetExhaustedError) as refused:
        evaluate(store, budget, "second")
    assert not isinstance(refused.value, ClaudeUsdBudgetExhaustedError)


def test_an_evaluation_call_for_a_model_without_a_price_row_fails_before_any_row(
    tmp_path: Path, fixed_zone: None
) -> None:
    budget = budget_for()
    store = ledger_at(tmp_path, Clock(at(10)))
    with pytest.raises(ClaudeUsdSetupError, match="no USD price row"):
        evaluate(store, budget, "unpriced", ClaudeUsdCall("claude-sonnet-5-5", 1, 1, False))
    assert rows(store, "SELECT 1 FROM claude_call_reservations") == []


@pytest.mark.parametrize("usd", [None, "usd", 5])
def test_an_unpriced_evaluation_reserve_is_not_representable(tmp_path: Path, usd: Any) -> None:
    store = ledger_at(tmp_path, Clock(at(10)))
    with pytest.raises(ClaudeLedgerError):
        store.reserve("x", digest("x"), "planner", usd, DOLLAR)
    with pytest.raises(ClaudeLedgerError):
        store.reserve("x", digest("x"), "planner", budget_for().usd, None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        store.reserve("x", digest("x"), "planner")  # type: ignore[call-arg]


def test_the_models_request_costs_nothing_but_needs_credit(
    tmp_path: Path, fixed_zone: None
) -> None:
    models = ClaudeUsdCall.models_request(MODEL)
    assert models == ClaudeUsdCall(MODEL, 0, 0, False)
    funded = ledger_at(tmp_path / "funded", Clock(at(10)))
    evaluate(funded, budget_for(), "models", models)
    assert funded.usd_status(budget_for()).month_spend == 0
    empty = ledger_at(tmp_path / "empty", Clock(at(10)))
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as refused:
        evaluate(empty, budget_for({"2026-09": 1.0}), "models", models)
    assert refused.value.reason == "usd_no_credit_for_month"


# --- ledger migration: history keeps its meaning, nothing is invented ----------------------


def v1_ledger(root: Path, history: list[tuple[str, ...]], *, upgraded: bool) -> ClaudeCallLedger:
    """A ledger file built the way a previous schema wrote it, then opened by this code.

    ``upgraded=False``: a v1 file (no purpose or timestamp columns) holds the history.
    ``upgraded=True``: a v2 file written before evaluation rows were priced; its evaluation rows
    have no timestamp and no admission record.
    """

    configured = escalation_settings().ledger
    probe = ClaudeCallLedger(paths(root / "probe"), configured)
    target = root / configured.path.replace("\\", "/").removeprefix("./")
    target.parent.mkdir(parents=True)
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("CREATE TABLE claude_ledger_meta (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute(
            "CREATE TABLE claude_call_reservations (call_id TEXT PRIMARY KEY, request_sha256 TEXT "
            "NOT NULL, role TEXT NOT NULL, commit_token TEXT NOT NULL UNIQUE, state TEXT NOT "
            "NULL, receipt_json TEXT NOT NULL DEFAULT '{}')"
        )
        connection.executemany(
            "INSERT INTO claude_ledger_meta VALUES (?, ?)",
            [("instance_id", "old-instance"), ("budget_sha256", probe._budget_hash())],
        )
        if not upgraded:
            connection.executemany(
                "INSERT INTO claude_call_reservations VALUES (?, ?, ?, ?, ?, ?)", history
            )
        connection.commit()
    if upgraded:
        ClaudeCallLedger(paths(root), configured, clock=Clock(at(10)))  # The v1 -> v2 migration.
        with closing(sqlite3.connect(target)) as connection:
            connection.executemany(
                "INSERT INTO claude_call_reservations (call_id, request_sha256, role, "
                "commit_token, state, receipt_json, purpose) "
                "VALUES (?, ?, ?, ?, ?, ?, 'evaluation')",
                history,
            )
            connection.commit()
    return ClaudeCallLedger(paths(root), configured, clock=Clock(at(10)))


USAGE = f'{{"model_id":"{MODEL}","input_tokens":1000,"output_tokens":1000}}'
HISTORY = [
    # Priced from the recorded usage: 2 000 tokens at USD 1 per MTok, times a 1.0 multiplier.
    ("priced", digest("a"), "planner", "token-a", "succeeded", USAGE),
    # No usage recorded, in flight, ambiguous, unknown model: the cost cannot be known.
    ("no-usage", digest("b"), "planner", "token-b", "succeeded", f'{{"model_id":"{MODEL}"}}'),
    ("in-flight", digest("c"), "planner", "token-c", "dispatch_started", "{}"),
    ("ambiguous", digest("d"), "verification", "token-d", "ambiguous", USAGE),
    (
        "other-model",
        digest("e"),
        "planner",
        "token-e",
        "succeeded",
        '{"model_id":"claude-other","input_tokens":5,"output_tokens":5}',
    ),
    ("garbled", digest("f"), "planner", "token-f", "succeeded", "not json"),
    # Never billed: a rejected request and a never-sent reservation cost nothing and are no gap.
    ("billed-never", digest("g"), "planner", "token-g", "api_error", USAGE),
]


@pytest.mark.parametrize("upgraded", [False, True], ids=["v1-file", "v2-file-before-pricing"])
def test_history_is_priced_from_usage_or_reported_unpriced_never_invented(
    tmp_path: Path, fixed_zone: None, upgraded: bool
) -> None:
    store = v1_ledger(tmp_path, HISTORY, upgraded=upgraded)
    budget = budget_for({"2026-10": 100.0})
    kept = "SELECT call_id, request_sha256, role, commit_token, state, receipt_json, purpose "
    kept += "FROM claude_call_reservations ORDER BY call_id"
    before = rows(store, kept)
    assert before == sorted((*row, "evaluation") for row in HISTORY)
    status = store.usd_status(budget)
    assert status.month_spend == Fraction(2_000, 10**6)
    assert status.unpriced_history_rows == 5
    assert status.as_record()["unpriced_history_rows"] == 5
    # Old rows keep their meaning: neither reading nor a new reservation rewrites them.
    evaluate(store, budget, "new-call")
    assert [row for row in rows(store, kept) if row[0] != "new-call"] == before
    assert store.counts()["successful"] == 4


def test_priced_history_uses_the_us_multiplier_because_the_receipt_has_no_geography(
    tmp_path: Path, fixed_zone: None
) -> None:
    row = ("priced", digest("a"), "planner", "token-a", "succeeded", USAGE)
    store = v1_ledger(tmp_path, [row], upgraded=False)
    prices = copy.deepcopy(UNIT_ROW)
    prices["us_inference_multiplier"] = 1.1
    budget = budget_for({"2026-10": 100.0}, prices={MODEL: prices})
    assert store.usd_status(budget).month_spend == Fraction(2_000, 10**6) * Fraction("1.1")


def test_history_without_a_timestamp_counts_toward_the_month_and_today(
    tmp_path: Path, fixed_zone: None
) -> None:
    row = ("priced", digest("a"), "planner", "token-a", "succeeded", USAGE)
    store = v1_ledger(tmp_path, [row], upgraded=False)
    budget = budget_for({"2026-10": 100.0})
    status = store.usd_status(budget)
    assert status.today_spend == status.month_spend == Fraction(2_000, 10**6)


def test_a_legacy_row_cannot_hide_the_credit_it_already_used(
    tmp_path: Path, fixed_zone: None
) -> None:
    expensive = f'{{"model_id":"{MODEL}","input_tokens":900000,"output_tokens":900000}}'
    row = ("heavy", digest("a"), "planner", "token-a", "succeeded", expensive)
    store = v1_ledger(tmp_path, [row], upgraded=False)
    budget = budget_for({"2026-10": 2.0})
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        evaluate(store, budget, "after-history")


def test_a_previous_ledger_opens_and_accepts_both_purposes(
    tmp_path: Path, fixed_zone: None
) -> None:
    store = v1_ledger(tmp_path, HISTORY[:1], upgraded=False)
    budget = budget_for({"2026-10": 100.0})
    evaluate(store, budget, "evaluation")
    escalate(store, budget, "escalation")
    assert dict(rows(store, "SELECT key, value FROM claude_ledger_meta"))["schema_version"] == "2"


# --- client path: refusal before any network request ---------------------------------------


# USD per MTok on every category: the 16 384-token output bound alone costs > USD 16 (decision 540
# doubled the committed cap from 8192, so the admitting credits below doubled from 12 to 24).
PRICE = 1000.0


def evaluation_settings(credit: float | None, *, escalation: bool = False) -> ClaudeSettings:
    """The test profile priced at ``PRICE``; ``credit`` None leaves the current month unfunded.

    The credit covers this and the next UTC month so a run over midnight cannot change the result.
    """

    raw = escalation_raw() if escalation else profile()
    raw["roles"]["planner_primary"]["enabled"] = True  # The evaluation role.
    now = datetime.now(UTC)
    following = datetime(now.year + now.month // 12, now.month % 12 + 1, 1)
    months = (now.strftime("%Y-%m"), following.strftime("%Y-%m"))
    usd = raw["escalation"]["budget"]["usd"]
    usd["monthly_credit_usd"] = (
        {"1999-01": 1.0} if credit is None else dict.fromkeys(months, credit)
    )
    row = copy.deepcopy(UNIT_ROW)
    row["standard"] = dict.fromkeys(row["standard"], PRICE)
    usd["prices_usd_per_mtok"] = {MODEL: row}
    return ClaudeSettings.model_validate(raw)


def usage_free_reply() -> Any:
    reply = message()
    reply.usage = None
    return reply


@pytest.mark.asyncio
@pytest.mark.parametrize("credit", [None, 1.0], ids=["no-credit-for-month", "below-worst-case"])
async def test_a_refused_evaluation_call_sends_nothing_and_ends_with_the_closed_code(
    tmp_path: Path, credit: float | None
) -> None:
    transport, store, factory = client(
        tmp_path, configured=evaluation_settings(credit), fake=ScriptedClaude(message())
    )
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(call_id="refused"), dict)
    assert raised.value.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert raised.value.escalation_failure_code is CODE
    assert factory.client.calls == []
    assert store.counts()["consumed_or_held"] == 0
    assert rows(store, "SELECT 1 FROM claude_call_reservations") == []


@pytest.mark.asyncio
async def test_an_admitted_evaluation_call_is_priced_and_settled_at_its_usage(
    tmp_path: Path,
) -> None:
    configured = evaluation_settings(24.0)
    transport, store, factory = client(
        tmp_path, configured=configured, fake=ScriptedClaude(message(), message())
    )
    for name in ("plan", "plan-again"):
        await transport.complete(request(call_id=name), dict)
    assert len(factory.client.calls) == 2
    # Each reply reports 12 input and 4 output tokens at USD 1 000 per MTok.
    assert store.usd_status(configured.escalation.budget).month_spend == Fraction(2 * 16, 1000)
    admitted = rows(
        store,
        "SELECT s.model_id, s.input_tokens_upper, s.max_output_tokens, s.us_inference, "
        "r.receipt_json FROM claude_escalation_spend s JOIN claude_call_reservations r "
        "ON r.call_id = s.call_id",
    )
    assert len(admitted) == 2
    for model_id, upper, max_output, us_inference, receipt in admitted:
        # The admission bound is the one the request was prepared with, never a guess.
        bound = json.loads(receipt)["input_tokens_upper_bound"]
        assert (model_id, upper, max_output, us_inference) == (
            configured.model_id,
            bound,
            configured.max_output_tokens,
            0,
        )
        assert bound > 0


@pytest.mark.asyncio
async def test_an_evaluation_reply_without_usage_stays_at_its_worst_case(tmp_path: Path) -> None:
    configured = evaluation_settings(24.0)
    transport, store, factory = client(
        tmp_path, configured=configured, fake=ScriptedClaude(usage_free_reply(), message())
    )
    await transport.complete(request(call_id="plan"), dict)
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(call_id="plan-repair"), dict)
    assert raised.value.escalation_failure_code is CODE
    assert len(factory.client.calls) == 1
    # The first call settled without usage, so it stays at its worst case: more than USD 16.
    assert store.usd_status(configured.escalation.budget).month_spend > 16


# --- the Models request of the live smoke is priced too -----------------------------------


class ModelsDouble:
    """Labelled stand-in for the SDK Models client; it records instead of connecting."""

    http_200_received = False

    def __init__(self) -> None:
        self.retrieved: list[str] = []
        self.closed = False

    async def retrieve_model(self, model_id: str) -> Any:
        self.retrieved.append(model_id)
        raise RuntimeError("the labelled Models double never answers")

    async def close(self) -> None:
        self.closed = True


SMOKE_ENDPOINT = "https://claude-smoke.invalid"  # test-only; no request is ever sent


def smoke_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configured: ClaudeSettings
) -> tuple[Any, ModelsDouble]:
    double = ModelsDouble()

    async def factory(**_: Any) -> ModelsDouble:
        return double

    class Loader:
        def __init__(self, *_: Any) -> None:
            pass

        def load(self, _path: str) -> LoadedSecret:
            return LoadedSecret("test-owned-dummy-credential-claude")

    monkeypatch.setattr(claude_vlm_smoke, "official_claude_client", factory)
    monkeypatch.setattr(claude_vlm_smoke, "SecretLoader", Loader)
    # The smoke refuses a profile without an explicit endpoint; the labelled double never connects.
    smoke_settings = configured.model_copy(update={"base_url": SMOKE_ENDPOINT})
    resolved = SimpleNamespace(
        settings=SimpleNamespace(claude=smoke_settings, policy=SimpleNamespace(allow_cloud=True)),
        project_paths=paths(tmp_path),
    )
    return resolved, double


@pytest.mark.asyncio
async def test_a_smoke_models_request_is_refused_without_credit_before_any_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved, double = smoke_environment(tmp_path, monkeypatch, evaluation_settings(None))
    with pytest.raises(ClaudeUsdBudgetExhaustedError) as refused:
        await claude_vlm_smoke.run_live(resolved, "planner", 1)
    assert refused.value.reason == "usd_no_credit_for_month"
    assert double.retrieved == [] and double.closed is True


@pytest.mark.asyncio
async def test_a_smoke_models_request_is_gated_then_recorded_at_zero_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = evaluation_settings(12.0)
    resolved, double = smoke_environment(tmp_path, monkeypatch, configured)
    with pytest.raises(RuntimeError, match="never answers"):
        await claude_vlm_smoke.run_live(resolved, "planner", 1)
    assert double.retrieved == [configured.model_id]
    store = ClaudeCallLedger(resolved.project_paths, configured.ledger)
    assert store.usd_status(configured.escalation.budget).month_spend == 0
    assert len(rows(store, "SELECT 1 FROM claude_escalation_spend")) == 1


# --- inventory regression: no unpriced reserve, no transport outside the chokepoint ---------

SOURCE_ROOTS = ("src", "scripts", "tools", "deploy")
SDK_TRANSPORT_FILES = {"src/image_correction/claude_client.py", "scripts/claude_vlm_smoke.py"}


def python_files() -> list[Path]:
    return [
        path
        for root in SOURCE_ROOTS
        if (ROOT / root).exists()
        for path in sorted((ROOT / root).rglob("*.py"))
    ]


def test_every_ledger_reserve_call_in_the_product_carries_a_usd_budget() -> None:
    sites: list[str] = []
    for path in python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"reserve", "areserve"}
                and "claude" in ast.unparse(node.func.value).lower() + path.name
            ):
                sites.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
                assert len(node.args) + len(node.keywords) >= 5, sites[-1]
    # The chokepoint reserves through asyncio.to_thread(self._ledger.reserve, ...) instead.
    client = (ROOT / "src/image_correction/claude_client.py").read_text(encoding="utf-8")
    assert "self._ledger.reserve,\n" in client and "self.settings.escalation.budget.usd" in client
    assert any(site.startswith("scripts/claude_vlm_smoke.py") for site in sites)


def test_only_the_chokepoint_and_the_smoke_models_request_touch_the_sdk() -> None:
    touching = {
        path.relative_to(ROOT).as_posix()
        for path in python_files()
        if any(
            token in path.read_text(encoding="utf-8")
            for token in ("messages.create", "retrieve_model(", "official_claude_client(")
        )
    }
    assert touching <= SDK_TRANSPORT_FILES, sorted(touching - SDK_TRANSPORT_FILES)
    assert "src/image_correction/claude_client.py" in touching


# --- property: any interleaving of purposes keeps the credit and the no-I/O promise --------

PROPERTY_SETTINGS = hypothesis_settings(
    deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)


@given(
    credit_cents=st.integers(min_value=50, max_value=600),
    steps=st.lists(
        st.tuples(
            st.sampled_from(["evaluation", "escalation"]),
            st.integers(min_value=1, max_value=250),
            st.sampled_from(["leave", "usage", "half", "unbilled"]),
        ),
        max_size=14,
    ),
)
@PROPERTY_SETTINGS
def test_reserved_plus_settled_never_exceeds_the_credit_across_any_interleaving(
    tmp_path_factory: pytest.TempPathFactory,
    fixed_zone: None,
    credit_cents: int,
    steps: list[tuple[str, int, str]],
) -> None:
    credit = Fraction(credit_cents, 100)
    budget = budget_for({"2026-10": credit_cents / 100})
    store = ledger_at(tmp_path_factory.mktemp("usd-all"), Clock(at(10)))
    priced: dict[str, Fraction] = {}
    sends = 0  # The chokepoint sends only after a successful reserve.
    for index, (purpose, cents, fate) in enumerate(steps):
        name = f"call-{index}"
        worst = Fraction(cents, 100)  # cents * 5 000 tokens in and out at USD 1 per MTok
        bound = ClaudeUsdCall(MODEL, cents * 5_000, cents * 5_000, False)
        before = store.usd_status(budget).month_spend
        try:
            slot = (evaluate if purpose == "evaluation" else escalate)(store, budget, name, bound)
        except ClaudeUsdBudgetExhaustedError:
            # Typed refusal: the credit really cannot cover it, and the ledger is unchanged.
            assert before + worst > credit
            assert store.usd_status(budget).month_spend == before
            continue
        sends += 1
        assert before + worst <= credit
        priced[name] = worst
        if fate == "leave":
            continue
        store.dispatch(slot)
        if fate == "unbilled":
            store.settle(
                slot,
                "api_error",
                {"escalation_trigger": "primary_count_route"} if purpose == "escalation" else None,
            )
            priced[name] = Fraction(0)
        else:
            tokens = cents * (5_000 if fate == "usage" else 2_500)
            receipt: dict[str, object] = {
                "model_id": MODEL,
                "input_tokens": tokens,
                "output_tokens": tokens,
            }
            if purpose == "escalation":
                receipt["escalation_trigger"] = "primary_count_route"
            store.settle(slot, "succeeded", receipt)
            priced[name] = Fraction(2 * tokens, 10**6)
            assert priced[name] <= worst
        assert store.usd_status(budget).month_spend <= credit
    assert store.usd_status(budget).month_spend == sum(priced.values(), Fraction(0))
    assert sends == len(priced)


@given(
    purposes=st.lists(st.sampled_from(["evaluation", "escalation"]), min_size=1, max_size=6),
    credit_dollars=st.integers(min_value=1, max_value=40),
    reports_usage=st.booleans(),
)
@hypothesis_settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
def test_a_refused_call_makes_no_network_request_whatever_the_purpose(
    tmp_path_factory: pytest.TempPathFactory,
    purposes: list[str],
    credit_dollars: int,
    reports_usage: bool,
) -> None:
    configured = evaluation_settings(float(credit_dollars), escalation=True)
    replies = [message() if reports_usage else usage_free_reply() for _ in purposes]
    controller, store, factory = controller_for(
        tmp_path_factory.mktemp("usd-all-client"), *replies, configured=configured
    )

    async def drive() -> None:
        for index, purpose in enumerate(purposes):
            sent = len(factory.client.calls)
            before = store.usd_status(configured.escalation.budget).month_spend
            # The evaluation role is ``planner``; the escalation role that still exists is
            # ``prompt_enhancement`` (decision 1011 removed the planner escalation).
            call = request(
                call_id=f"call-{index}",
                role="planner" if purpose == "evaluation" else "count",
            )
            try:
                if purpose == "evaluation":
                    await controller.client.complete(call, dict)
                else:
                    await controller.complete(
                        call, dict, job_id=f"job-{index}", trigger="primary_count_route"
                    )
            except PlannerProviderError as refused:
                assert refused.escalation_failure_code is CODE
                assert len(factory.client.calls) == sent  # Refused before any network request.
                assert store.usd_status(configured.escalation.budget).month_spend == before
                continue
            assert len(factory.client.calls) == sent + 1
            assert store.usd_status(configured.escalation.budget).month_spend <= credit_dollars

    asyncio.run(drive())


def test_the_example_profiles_price_the_evaluation_model() -> None:
    import yaml

    for name in (
        "configs/claude-vlm.example.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
    ):
        raw = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["claude"]
        prices = raw["escalation"]["budget"]["usd"]["prices_usd_per_mtok"]
        assert raw.get("model_id", "claude-haiku-5-5") in prices, name


def test_escalation_settings_fixture_is_unaffected_by_the_wider_validator() -> None:
    assert (
        escalation_raw()["model_id"]
        in escalation_raw()["escalation"]["budget"]["usd"]["prices_usd_per_mtok"]
    )

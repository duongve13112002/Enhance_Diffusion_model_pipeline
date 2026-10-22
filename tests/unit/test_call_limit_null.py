"""Call limits are profile values and an explicit ``null`` is unlimited (decisions 315, 457, 461).

R3-CONFIG-CLEANUP A1. Fail-closed invariant: an absent or invalid limit is refused at the
settings layer; only an explicit ``null`` means no limit, and then the ledger still counts every
call and records the limit it was counted under. CPU only: the real settings models and the real
SQLite ledger under the test's project directory; no client, network or paid call.

Rows below cover every call limit the profile carries: ``ledger.max_successful_calls``,
``ledger.role_limits.*``, ``escalation.budget.max_calls_per_job`` / ``_per_key_per_day`` /
``_per_day`` and the USD month credit. The window limit rows are in ``test_claude_arm_config`` and
the count route's cap in ``test_count_routes``.
"""

from __future__ import annotations

import hashlib
import itertools
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.call_limits import admits, fits_within, limit_label, remaining, valid_limit
from image_correction.claude_call_ledger import (
    ArmWindowStatus,
    ClaudeArmWindowExhaustedError,
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    ClaudeUsdBudgetExhaustedError,
)
from image_correction.claude_settings import ClaudeSettings
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import USD_CALL, escalation_budget, reserve_evaluation
from tests.unit.test_claude_arm_ledger import (
    admission,
    arm_rows,
    reservation_count,
    reserve,
    settle,
    window_used,
)
from tests.unit.test_claude_escalation import Clock, escalation_raw, ledger_at, read_leaf, set_leaf
from tests.unit.test_claude_usd_budget import DOLLAR, at, budget_for, fixed_zone  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_network")

EXAMPLE = itertools.count()
BAD = (0, -1, True, 1.5, "3", [])
UNLIMITED_LEDGER: dict[str, Any] = {
    "max_successful_calls": None,
    "role_limits": {"planner": None, "audit": None, "verification": None},
    # Unsettled reservations count toward the API-error stop; this test only reserves.
    "max_api_errors": 1000,
}

# key -> (override, the key's section in the raw profile). ``escalation`` keys live under
# ``budget``; ledger keys under ``ledger``.
LIMIT_ROWS: dict[str, int] = {
    "ledger.max_successful_calls": 1000,
    "ledger.role_limits.planner": 7,
    "ledger.role_limits.audit": 8,
    "ledger.role_limits.verification": 9,
    "escalation.budget.max_calls_per_job": 2,
    "escalation.budget.max_calls_per_key_per_day": 30,
    "escalation.budget.max_calls_per_day": 25,
}


def raw_profile() -> dict[str, Any]:
    return escalation_raw()


def with_limit(key: str, value: Any) -> dict[str, Any]:
    raw = raw_profile()
    set_leaf(raw, key, value)
    return raw


def test_the_rows_cover_every_call_limit_field_of_the_profile() -> None:
    raw = raw_profile()
    committed = {
        "ledger.max_successful_calls",
        *(f"ledger.role_limits.{name}" for name in raw["ledger"]["role_limits"]),
        "escalation.budget.max_calls_per_job",
        "escalation.budget.max_calls_per_key_per_day",
        "escalation.budget.max_calls_per_day",
    }
    assert committed == set(LIMIT_ROWS)


# --- settings: override, refusal, null


@pytest.mark.parametrize("key", sorted(LIMIT_ROWS))
def test_a_call_limit_is_the_profiles_value(key: str) -> None:
    configured = ClaudeSettings.model_validate(with_limit(key, LIMIT_ROWS[key]))

    assert read_leaf(configured.model_dump(), key) == LIMIT_ROWS[key]


@pytest.mark.parametrize("key", sorted(LIMIT_ROWS))
@pytest.mark.parametrize("bad", BAD, ids=repr)
def test_an_invalid_call_limit_is_refused(key: str, bad: Any) -> None:
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(with_limit(key, bad))


@pytest.mark.parametrize("key", sorted(LIMIT_ROWS))
def test_an_absent_call_limit_is_refused_not_read_as_unlimited(key: str) -> None:
    raw = raw_profile()
    *path, leaf = key.split(".")
    section: Any = raw
    for part in path:
        section = section[part]
    del section[leaf]

    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def unlimited_profile() -> dict[str, Any]:
    raw = raw_profile()
    raw["ledger"]["max_successful_calls"] = None
    raw["ledger"]["role_limits"] = dict.fromkeys(raw["ledger"]["role_limits"])
    raw["escalation"]["budget"].update(
        max_calls_per_job=None, max_calls_per_key_per_day=None, max_calls_per_day=None
    )
    return raw


@pytest.mark.parametrize("key", sorted(LIMIT_ROWS))
def test_an_explicit_null_call_limit_is_unlimited(key: str) -> None:
    raw = unlimited_profile()
    # Every other limit stays unlimited too: a finite global limit would refuse a null role.
    configured = ClaudeSettings.model_validate(raw)

    assert read_leaf(configured.model_dump(), key) is None


def test_a_null_limit_beside_a_finite_enclosing_limit_is_refused() -> None:
    raw = raw_profile()
    raw["ledger"]["role_limits"]["planner"] = None
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)

    raw = raw_profile()
    raw["escalation"]["budget"]["max_calls_per_job"] = None
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_an_unlimited_enclosing_limit_holds_a_finite_inner_one() -> None:
    raw = raw_profile()
    raw["ledger"]["max_successful_calls"] = None
    raw["escalation"]["budget"]["max_calls_per_day"] = None
    raw["escalation"]["budget"]["max_calls_per_key_per_day"] = None

    configured = ClaudeSettings.model_validate(raw)

    assert configured.ledger.max_successful_calls is None
    assert configured.ledger.role_limits.planner == 60


# --- the shared helpers


@given(st.one_of(st.none(), st.integers(min_value=-5, max_value=2**64)), st.integers(0, 2**40))
def test_admits_is_the_cap_comparison_and_none_admits_everything(
    limit: int | None, used_after: int
) -> None:
    assert admits(used_after, limit) is (limit is None or used_after <= limit)


@given(
    st.one_of(st.none(), st.integers(1, 100)),
    st.one_of(st.none(), st.integers(1, 100)),
)
def test_none_is_the_largest_limit(inner: int | None, outer: int | None) -> None:
    assert fits_within(inner, outer) is (outer is None or (inner is not None and inner <= outer))


def test_the_helpers_label_and_validate_limits() -> None:
    assert (limit_label(None), limit_label(60)) == ("unlimited", "60")
    assert remaining(5, None) is None and remaining(5, 7) == 2 and remaining(5, 3) == 0
    assert valid_limit(None) and valid_limit(1)
    assert not any(valid_limit(value) for value in (0, -1, True, False, 1.0, "1"))


# --- the ledger counts without a limit


def test_an_unlimited_window_counts_every_call_and_records_the_limit(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    arm = admission(ceiling=None)

    for index in range(70):
        reserve(store, index, arm)

    assert window_used(store) == 70 and reservation_count(store) == 70
    status = store.arm_window_status("412")
    assert status == ArmWindowStatus("412", "arm-one", None, 70)
    assert status is not None and status.remaining is None and status.limit_label == "unlimited"
    assert [row["limit"] for row in store.arm_limit_history("412")] == ["unlimited"]
    record = store.call_limits("claude-primary-merged:69")
    assert record is not None and record["window"] == "unlimited"


def test_a_finite_window_records_its_number_on_every_call(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    reserve(store, 0, admission(ceiling=60))

    record = store.call_limits("claude-primary-merged:0")

    assert record is not None
    assert (record["window"], record["limits_sha256"]) == ("60", admission().limits_sha256)
    assert record["manifest_sha256"] == admission().manifest_sha256
    assert store.call_limits("claude-primary-merged:unknown") is None
    with pytest.raises(ClaudeLedgerError):
        store.call_limits("not a call id")


def test_moving_a_window_between_a_number_and_unlimited_keeps_its_count(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)
    for index in range(3):
        reserve(store, index, admission(ceiling=3))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 3, admission(ceiling=3))

    reserve(store, 3, admission(ceiling=None))
    reserve(store, 4, admission(ceiling=None))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 5, admission(ceiling=5))

    assert window_used(store) == 5 and arm_rows(store) == 5
    assert [
        (row["event"], row["limit"], row["previous"], row["used_calls"])
        for row in store.arm_limit_history("412")
    ] == [
        ("opened", "3", None, 0),
        ("changed", "unlimited", "3", 3),
    ]


@hypothesis_settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    plan=st.lists(
        st.tuples(st.one_of(st.none(), st.integers(1, 6)), st.booleans()), min_size=1, max_size=16
    )
)
def test_the_window_count_is_monotone_and_never_skipped_whatever_the_limit(
    project_tmp: Path, plan: list[tuple[int | None, bool]]
) -> None:
    # Invariant (decision 457): the count is the number of admitted, non-cancelled calls; it only
    # grows, advances by exactly one per admission, and a limit decides admission, never counting.
    store = ledger_at(project_tmp / f"count-{next(EXAMPLE)}")
    expected = 0
    for index, (limit, cancel) in enumerate(plan):
        before = window_used(store) if expected else 0
        try:
            slot = reserve(store, index, admission(ceiling=limit))
        except ClaudeArmWindowExhaustedError:
            assert limit is not None and expected + 1 > limit
            assert (window_used(store) if expected else 0) == before == expected
            continue
        assert limit is None or expected + 1 <= limit
        expected += 1
        if cancel:
            settle(store, slot, "cancelled")
            expected -= 1
        assert expected >= before - 1
        assert (window_used(store) if expected else 0) == expected


def test_a_null_window_race_counts_every_admission_exactly_once(project_tmp: Path) -> None:
    arm = admission(ceiling=None)
    ledger_at(project_tmp)
    ledgers = [ledger_at(project_tmp) for _ in range(8)]

    def attempt(index: int) -> bool:
        reserve(ledgers[index], index, arm)
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        admitted = sum(pool.map(attempt, range(8)))

    assert admitted == 8 and window_used(ledgers[0]) == 8
    assert reservation_count(ledgers[0]) == 8 and arm_rows(ledgers[0]) == 8


def test_two_reservations_race_for_the_last_job_call_and_one_wins(project_tmp: Path) -> None:
    budget = escalation_budget(
        max_calls_per_job=3, max_calls_per_day=100, max_calls_per_key_per_day=100
    )
    seed = ledger_at(project_tmp)
    for index in range(2):
        seed.reserve_escalation(
            f"claude-race:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            "job-1", budget, USD_CALL,
        )  # fmt: skip
    ledgers = [ledger_at(project_tmp) for _ in range(2)]

    def attempt(index: int) -> str:
        try:
            ledgers[index].reserve_escalation(
                f"claude-race:last-{index}", hashlib.sha256(b"last%d" % index).hexdigest(),
                "planner", "job-1", budget, USD_CALL,
            )  # fmt: skip
        except ClaudeBudgetExhaustedError:
            return "refused"
        return "admitted"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(attempt, range(2)))

    assert results == ["admitted", "refused"]
    assert reservation_count(seed) == 3


def test_unlimited_job_day_and_key_caps_admit_and_record_every_call(project_tmp: Path) -> None:
    budget = escalation_budget(
        max_calls_per_job=None, max_calls_per_day=None, max_calls_per_key_per_day=None
    )
    store = ledger_at(project_tmp)

    for index in range(15):
        store.reserve_escalation(
            f"claude-open:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            "job-1", budget, USD_CALL,
        )  # fmt: skip

    assert reservation_count(store) == 15
    record = store.call_limits("claude-open:14")
    assert record is not None
    assert (record["job"], record["day"]) == ("unlimited", "unlimited")


def test_finite_caps_refuse_past_the_number_and_record_it(project_tmp: Path) -> None:
    budget = escalation_budget(
        max_calls_per_job=2, max_calls_per_day=30, max_calls_per_key_per_day=30
    )
    store = ledger_at(project_tmp)
    for index in range(2):
        store.reserve_escalation(
            f"claude-cap:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            "job-1", budget, USD_CALL,
        )  # fmt: skip

    with pytest.raises(ClaudeBudgetExhaustedError):
        store.reserve_escalation(
            "claude-cap:2", hashlib.sha256(b"2").hexdigest(), "planner", "job-1", budget, USD_CALL
        )

    record = store.call_limits("claude-cap:1")
    assert record is not None and (record["job"], record["day"]) == ("2", "30")
    assert reservation_count(store) == 2


def test_an_unlimited_lifetime_ledger_counts_and_records_the_limits(project_tmp: Path) -> None:
    store = ledger_at(project_tmp, **UNLIMITED_LEDGER)

    for index in range(25):
        reserve_evaluation(store, f"eval-{index}")

    assert reservation_count(store) == 25
    record = store.call_limits("eval-24")
    assert record is not None and (record["total"], record["role"]) == ("unlimited", "unlimited")


def test_a_finite_lifetime_ledger_refuses_past_its_number_and_records_it(
    project_tmp: Path,
) -> None:
    store = ledger_at(
        project_tmp,
        max_successful_calls=2,
        role_limits={"planner": 2, "audit": 1, "verification": 1},
    )
    reserve_evaluation(store, "eval-0")
    reserve_evaluation(store, "eval-1")

    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve_evaluation(store, "eval-2")

    record = store.call_limits("eval-1")
    assert record is not None and (record["total"], record["role"]) == ("2", "2")


def test_a_role_limit_refuses_its_own_role_only_while_the_total_has_room(
    project_tmp: Path,
) -> None:
    store = ledger_at(
        project_tmp,
        max_successful_calls=5,
        role_limits={"planner": 1, "audit": 2, "verification": 2},
    )
    reserve_evaluation(store, "eval-0", "planner")

    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve_evaluation(store, "eval-1", "planner")
    reserve_evaluation(store, "eval-2", "audit")

    assert reservation_count(store) == 2


def test_the_lifetime_limits_are_bound_to_the_ledger_file(project_tmp: Path) -> None:
    unlimited = UNLIMITED_LEDGER
    first = ledger_at(project_tmp, **unlimited)
    reserve_evaluation(first, "eval-0")

    again = ledger_at(project_tmp, **unlimited)
    reserve_evaluation(again, "eval-1")
    assert reservation_count(again) == 2
    with pytest.raises(ClaudeLedgerError):
        ledger_at(project_tmp, max_successful_calls=1000)


# --- USD credit


def test_an_explicit_null_month_is_unlimited_and_an_absent_month_is_refused(
    project_tmp: Path,
    fixed_zone: None,  # noqa: F811
) -> None:
    unlimited = budget_for({"2026-10": None})  # type: ignore[dict-item]
    store = ledger_at(project_tmp, Clock(at(10)))

    for index in range(5):
        store.reserve_escalation(
            f"claude-usd:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            f"job-{index}", unlimited, DOLLAR,
        )  # fmt: skip

    status = store.usd_status(unlimited)
    assert status.unlimited and status.refusal is None and status.credit is None
    assert status.credit_label == "unlimited" and status.as_record()["credit_limit"] == "unlimited"
    record = store.call_limits("claude-usd:4")
    assert record is not None and record["usd_credit"] == "unlimited"
    # Another month is not named by the profile: refused, never read as unlimited.
    other = budget_for({"2026-11": None})  # type: ignore[dict-item]
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        store.reserve_escalation(
            "claude-usd:other", hashlib.sha256(b"other").hexdigest(), "planner", "job-x",
            other, DOLLAR,
        )  # fmt: skip
    assert store.usd_status(other).refusal == "usd_no_credit_for_month"
    assert reservation_count(store) == 5


def test_a_null_month_beside_a_finite_one_leaves_the_finite_cap_in_force(
    project_tmp: Path,
    fixed_zone: None,  # noqa: F811
) -> None:
    budget = budget_for({"2026-10": 2.0, "2026-11": None})  # type: ignore[dict-item]
    store = ledger_at(project_tmp, Clock(at(10)))
    for index in range(2):
        store.reserve_escalation(
            f"claude-usd:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            f"job-{index}", budget, DOLLAR,
        )  # fmt: skip

    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        store.reserve_escalation(
            "claude-usd:2", hashlib.sha256(b"2").hexdigest(), "planner", "job-2", budget, DOLLAR
        )

    record = store.call_limits("claude-usd:1")
    assert record is not None and record["usd_credit"] == "2.000000"


# --- additive migration

NEW_TABLES = ("claude_arm_window_limits", "claude_call_limits")


def downgrade_to_the_old_schema(store: ClaudeCallLedger) -> None:
    """Drop the two additive tables: the old schema is the new one without them.

    The remaining DDL is byte-identical to the schema before decisions 315/457 (the migration
    adds those two tables only), so this is the shape of a ledger written by the old code.
    """

    with closing(sqlite3.connect(store._path)) as connection:
        for table in NEW_TABLES:
            connection.execute(f"DROP TABLE {table}")
        connection.commit()


def table_names(path: Path) -> set[str]:
    with closing(sqlite3.connect(path)) as connection:
        return {
            str(name)
            for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }


def old_ledger(root: Path, calls: int = 4, ceiling: int = 6) -> ClaudeCallLedger:
    store = ledger_at(root)
    for index in range(calls):
        reserve(store, index, admission(ceiling=ceiling))
    downgrade_to_the_old_schema(store)
    return store


def test_an_old_ledger_opens_additively_and_keeps_its_rows(project_tmp: Path) -> None:
    old = old_ledger(project_tmp)
    assert not set(NEW_TABLES) & table_names(old._path)
    with closing(sqlite3.connect(old._path)) as connection:
        before = connection.execute(
            "SELECT call_id, state FROM claude_call_reservations ORDER BY call_id"
        ).fetchall()
        window = connection.execute("SELECT * FROM claude_arm_windows").fetchall()

    migrated = ledger_at(project_tmp)

    assert set(NEW_TABLES) <= table_names(migrated._path)
    with closing(sqlite3.connect(migrated._path)) as connection:
        assert (
            connection.execute(
                "SELECT call_id, state FROM claude_call_reservations ORDER BY call_id"
            ).fetchall()
            == before
        )
        assert connection.execute("SELECT * FROM claude_arm_windows").fetchall() == window
    # The old window reads with its opening ceiling and its count; no history yet, no limit
    # record for calls booked before the migration.
    assert migrated.arm_window_status("412") == ArmWindowStatus("412", "arm-one", 6, 4)
    assert migrated.arm_limit_history("412") == []
    assert migrated.call_limits("claude-primary-merged:0") is None


def test_an_old_window_continues_its_count_under_the_same_limit_without_a_history_row(
    project_tmp: Path,
) -> None:
    old_ledger(project_tmp)
    migrated = ledger_at(project_tmp)

    reserve(migrated, 4, admission(ceiling=6))
    reserve(migrated, 5, admission(ceiling=6))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(migrated, 6, admission(ceiling=6))

    assert window_used(migrated) == 6 and arm_rows(migrated) == 6
    assert migrated.arm_limit_history("412") == []
    record = migrated.call_limits("claude-primary-merged:5")
    assert record is not None and record["window"] == "6"


@pytest.mark.parametrize("new_limit", [9, None, 5])
def test_an_old_window_changed_by_the_profile_is_appended_to_the_history(
    project_tmp: Path, new_limit: int | None
) -> None:
    old_ledger(project_tmp)
    migrated = ledger_at(project_tmp)

    reserve(migrated, 4, admission(ceiling=new_limit))

    assert window_used(migrated) == 5
    history = migrated.arm_limit_history("412")
    assert [
        (row["event"], row["limit"], row["previous"], row["used_calls"]) for row in history
    ] == [("changed", limit_label(new_limit), "6", 4)]
    status = migrated.arm_window_status("412")
    assert status is not None and status.ceiling == new_limit


def test_an_old_reservation_settles_after_the_migration(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    slot = reserve(store, 0, admission(ceiling=6))
    downgrade_to_the_old_schema(store)

    migrated = ledger_at(project_tmp)
    settle(migrated, slot, "succeeded")

    assert window_used(migrated) == 1
    with closing(sqlite3.connect(migrated._path)) as connection:
        assert connection.execute("SELECT state FROM claude_call_reservations").fetchall() == [
            ("succeeded",)
        ]


def test_the_witness_check_is_unchanged_by_the_migration(project_tmp: Path) -> None:
    old = old_ledger(project_tmp)
    backup = project_tmp / "old-ledger-backup.sqlite3"
    shutil.copyfile(old._path, backup)
    migrated = ledger_at(project_tmp)
    reserve(migrated, 4, admission(ceiling=6))
    reserve(migrated, 5, admission(ceiling=6))
    for suffix in ("", "-wal", "-shm"):
        Path(f"{migrated._path}{suffix}").unlink(missing_ok=True)
    shutil.copyfile(backup, migrated._path)

    restored = ledger_at(project_tmp)

    # An older, pre-migration copy is consistent but behind the witness: no call is admitted.
    assert window_used(restored) == 4
    with pytest.raises(ClaudeLedgerError):
        reserve(restored, 6, admission(ceiling=6))
    assert reservation_count(restored) == 4


def test_the_migration_is_idempotent(project_tmp: Path) -> None:
    old_ledger(project_tmp)
    for _ in range(3):
        ledger_at(project_tmp)

    assert window_used(ledger_at(project_tmp)) == 4


# --- profiles keep today's numbers


def test_the_committed_profile_keeps_finite_numbers_and_no_shared_profile_is_unlimited() -> None:
    root = Path(__file__).resolve().parents[2]
    for name in sorted((root / "configs").glob("*.y*ml")):
        text = name.read_text(encoding="utf-8")
        for key in (
            "max_successful_calls",
            "max_calls_per_job",
            "max_calls_per_day",
            "max_calls_per_key_per_day",
        ):
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith(f"{key}:"):
                    assert stripped.split(":", 1)[1].split("#")[0].strip() not in {
                        "null",
                        "~",
                        "",
                    }, (
                        name.name,
                        stripped,
                    )


# --- byte-identity of today's arm overlays and manifests (decisions 412, 429, 439, 451)

ROOT = Path(__file__).resolve().parents[2]
PINNED_FILES: dict[str, str] = {
    "configs/overlays/claude-haiku-primary-arm.example.yaml": (
        "621d8b14d50051d6b42dd50dd73cece651285a8df8c10c8ac4be90090a14b477"
    ),
    "configs/overlays/claude-haiku-primary-verifier.example.yaml": (
        "ff9cf0bb32cc769411bc63bc04d78ffe14f617e9c726ff518bf3e7a009a8cf25"
    ),
    "configs/overlays/route-a-measurement.example.yaml": (
        "2bf96f83549f2e52e21fb2a434c7f18ef7b848507e500779c65a01e7f70b51aa"
    ),
    "configs/overlays/route-a-generation.example.yaml": (
        "7faebaf0e777ba12e7d7e1667248436a04e046fd89b1476bde9d7d4720fa00ae"
    ),
    "configs/overlays/merged-concepts.example.yaml": (
        "da6d3e99ae56d2c874e529fdb8e2fb6f954a4d0bb7488f6168ea4813b2de93b0"
    ),
    "configs/evaluation/haiku-arm-jobs.example.json": (
        "ac87de1234710ddf20d520313756ce7d4159ff59d6b23b275192b409e4611158"
    ),
    "configs/evaluation/haiku-arm-jobs-20261017.json": (
        "b3c229f02c69db965844ed1227cbd5e191cba76851c6c1d80f7ab36aa05685c8"
    ),
    "configs/evaluation/haiku-arm-jobs-439-20261021.json": (
        "10f1d5c1d443450541aa7bdb3ebb217abd41823102a1c9e5bf92bb3e1e312981"
    ),
    "configs/evaluation/pcr2-measure-jobs-451.json": (
        "4ece2bf98cbc10acf88b89120e10f531510516f8e95a14ccccf4e0599f2318ae"
    ),
}


@pytest.mark.parametrize("name", sorted(PINNED_FILES))
def test_the_committed_arm_overlays_and_manifests_are_byte_identical(name: str) -> None:
    # The shipped bytes (and so every digest bound to them) did not move with the limit move.
    data = (ROOT / name).read_bytes()

    assert hashlib.sha256(data).hexdigest() == PINNED_FILES[name]


# overlay -> (decision, window limit) as the committed overlay resolves today.
TODAYS_WINDOWS: dict[str, tuple[str, int]] = {
    "configs/overlays/claude-haiku-primary-arm.example.yaml": ("412", 60),
    "configs/overlays/claude-haiku-primary-verifier.example.yaml": ("439", 300),
    "configs/overlays/route-a-measurement.example.yaml": ("451", 1000),
}


@pytest.mark.parametrize("name", sorted(TODAYS_WINDOWS))
def test_each_committed_overlay_declares_todays_window_in_the_profile(name: str) -> None:
    overlay = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
    arm = overlay["claude"]["escalation"]["primary_vlm_arm"]

    assert (arm["authorizing_decision"], arm["max_window_calls"]) == TODAYS_WINDOWS[name]

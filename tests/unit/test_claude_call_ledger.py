"""Real SQLite reservation accounting, concurrency and Hypothesis sequences."""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    read_ledger_state_counts,
)
from image_correction.sqlite_driver import SqliteDriver, SqliteSetupError
from tests.unit.claude_fixtures import (
    evaluation_usd_budget,
    paths,
    profile,
    reserve_evaluation,
    settings,
)


def ledger(root: Path, *, limit: int = 3, errors: int = 20) -> ClaudeCallLedger:
    configured = settings().ledger.model_dump()
    configured.update(
        max_successful_calls=limit,
        max_api_errors=errors,
        role_limits={"planner": limit, "audit": limit, "verification": limit, "reader": 0},
    )
    return ClaudeCallLedger(paths(root), settings(ledger=configured).ledger)


def reserve(store: ClaudeCallLedger, identifier: str, role: str = "planner"):
    return reserve_evaluation(store, identifier, role)


def test_single_dispatch_identity_binding_idempotent_settlement(tmp_path: Path) -> None:
    store = ledger(tmp_path)
    reservation = reserve(store, "one")
    with pytest.raises(ClaudeLedgerError):
        reserve(store, "one")
    with pytest.raises(ClaudeLedgerError):
        store.dispatch(replace(reservation, request_sha256="b" * 64))
    with pytest.raises(ClaudeLedgerError):
        store.dispatch(replace(reservation, commit_token=uuid4().hex))
    store.dispatch(reservation)
    with pytest.raises(ClaudeLedgerError):
        store.dispatch(reservation)
    store.settle(reservation, "succeeded")
    store.settle(reservation, "succeeded")
    with pytest.raises(ClaudeLedgerError):
        store.settle(reservation, "api_error")
    assert store.counts()["successful"] == 1


def test_crash_after_dispatch_and_before_dispatch_remain_charged(tmp_path: Path) -> None:
    store = ledger(tmp_path, limit=2)
    first = reserve(store, "dispatch-crash")
    store.dispatch(first)
    reserve(store, "reservation-crash")
    reopened = ledger(tmp_path, limit=2)
    assert reopened.counts()["in_flight"] == 2
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(reopened, "third")


def test_errors_do_not_consume_success_but_stop_at_configured_ceiling(tmp_path: Path) -> None:
    store = ledger(tmp_path, limit=1, errors=2)
    for index in range(2):
        item = reserve(store, f"error-{index}")
        store.dispatch(item)
        store.settle(item, "api_error")
    assert store.counts()["consumed_or_held"] == 0 and store.counts()["api_errors"] == 2
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "after-stop")


def test_ambiguous_consumes_success_and_cancelled_cannot_undo_dispatch(tmp_path: Path) -> None:
    store = ledger(tmp_path, limit=1)
    item = reserve(store, "ambiguous")
    store.dispatch(item)
    with pytest.raises(ClaudeLedgerError):
        store.settle(item, "cancelled")
    store.settle(item, "ambiguous")
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "second")
    assert store.counts()["ambiguous"] == 1


def test_pre_dispatch_cancel_releases_both_holds(tmp_path: Path) -> None:
    store = ledger(tmp_path, limit=1, errors=1)
    store.settle(reserve(store, "cancel"), "cancelled")
    store.dispatch(reserve(store, "replacement"))
    assert store.counts()["cancelled"] == 1 and store.counts()["in_flight"] == 1


def test_concurrent_last_slot_reservation_is_atomic(tmp_path: Path) -> None:
    store = ledger(tmp_path, limit=1)

    def enter(identifier: str) -> bool:
        try:
            reserve(store, identifier)
        except ClaudeBudgetExhaustedError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as workers:
        accepted = list(workers.map(enter, ("one", "two")))
    assert sum(accepted) == 1 and store.counts()["consumed_or_held"] == 1


def test_global_budget_shared_across_roles_and_role_limit_independent(tmp_path: Path) -> None:
    store = ledger(tmp_path, limit=2)
    for index, role in enumerate(("audit", "verification")):
        item = reserve(store, f"role-{index}", role)
        store.dispatch(item)
        store.settle(item, "succeeded")
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "planner")
    configured = settings().ledger.model_dump()
    configured.update(
        max_successful_calls=3,
        role_limits={"planner": 1, "audit": 3, "verification": 3, "reader": 0},
    )
    other = ClaudeCallLedger(paths(tmp_path / "role-only"), settings(ledger=configured).ledger)
    item = reserve(other, "p")
    other.dispatch(item)
    other.settle(item, "succeeded")
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(other, "p2")
    other.dispatch(reserve(other, "audit", "audit"))


def test_budget_changes_cannot_reset_history(tmp_path: Path) -> None:
    store = ledger(tmp_path, limit=2)
    reserve(store, "one")
    with pytest.raises(ClaudeLedgerError):
        ledger(tmp_path, limit=3)


# The budget hash of the limits below, computed from the code BEFORE the ``reader`` role existed
# (the head the role was added on): a ledger opened then must keep opening unchanged.
HASH_BEFORE_THE_READER_ROLE = "cb99b3a45551c9ae01987fe795ccdf0f394558401d85273ad3a9659d29f52eb4"


def reader_ledger(root: Path, *, reader: int, total: int = 7) -> ClaudeCallLedger:
    """A ledger whose reader window is ``reader`` (``0``: none); the role switch follows it."""

    configured = settings().ledger.model_dump()
    configured.update(
        max_successful_calls=total,
        max_api_errors=9,
        role_limits={"planner": 5, "audit": 4, "verification": 3, "reader": reader},
    )
    roles = profile()["roles"]
    roles["reader"] = {"enabled": reader != 0}
    return ClaudeCallLedger(paths(root), settings(ledger=configured, roles=roles).ledger)


def stored_budget_hash(store: ClaudeCallLedger) -> str:
    import sqlite3

    with closing(sqlite3.connect(store._path)) as connection:
        row = connection.execute(
            "SELECT value FROM claude_ledger_meta WHERE key='budget_sha256'"
        ).fetchone()
    return str(row[0])


def test_a_ledger_without_a_reader_window_keeps_its_hash_byte_for_byte(tmp_path: Path) -> None:
    store = reader_ledger(tmp_path, reader=0)
    assert store._budget_hash() == HASH_BEFORE_THE_READER_ROLE
    assert stored_budget_hash(store) == HASH_BEFORE_THE_READER_ROLE
    # Reopening the same file with the same profile is the existing-window case: it opens.
    assert reader_ledger(tmp_path, reader=0)._budget_hash() == HASH_BEFORE_THE_READER_ROLE


def test_a_reader_window_is_hashed_and_an_old_ledger_path_refuses_it(tmp_path: Path) -> None:
    old = reader_ledger(tmp_path / "old", reader=0)
    reserve(old, "before")
    with pytest.raises(ClaudeLedgerError):
        reader_ledger(tmp_path / "old", reader=2)
    fresh = reader_ledger(tmp_path / "fresh", reader=2)
    assert fresh._budget_hash() != HASH_BEFORE_THE_READER_ROLE
    assert stored_budget_hash(fresh) == fresh._budget_hash()
    # A different reader window is a different budget, so it cannot reset a spent one either.
    with pytest.raises(ClaudeLedgerError):
        reader_ledger(tmp_path / "fresh", reader=3)


def test_the_reader_window_counts_only_reader_calls(tmp_path: Path) -> None:
    store = reader_ledger(tmp_path, reader=2)
    for index in range(2):
        item = reserve(store, f"reader-{index}", "reader")
        store.dispatch(item)
        store.settle(item, "succeeded")
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "reader-over", "reader")
    # The audit window is its own: two reader calls took none of it.
    audit = reserve(store, "audit-after", "audit")
    store.dispatch(audit)
    store.settle(audit, "succeeded")
    assert store.counts()["successful"] == 3


def test_a_ledger_without_a_reader_window_admits_no_reader_call(tmp_path: Path) -> None:
    store = reader_ledger(tmp_path, reader=0)
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "reader-none", "reader")


@given(
    st.lists(
        st.sampled_from(["succeeded", "api_error", "ambiguous", "cancelled"]),
        min_size=1,
        max_size=12,
    )
)
@hypothesis_settings(
    max_examples=30, derandomize=True, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
def test_accounting_property(tmp_path: Path, outcomes: list[str]) -> None:
    store = ledger(tmp_path / uuid4().hex, limit=12)
    for index, outcome in enumerate(outcomes):
        item = reserve(store, f"call-{index}")
        if outcome != "cancelled":
            store.dispatch(item)
        store.settle(item, outcome)
    counts = store.counts()
    assert counts["consumed_or_held"] == sum(
        outcome in {"succeeded", "ambiguous"} for outcome in outcomes
    )
    assert counts["api_errors"] == outcomes.count("api_error") and counts["in_flight"] == 0


def test_global_sixty_success_and_twenty_api_error_ceilings(tmp_path: Path) -> None:
    store = ledger(tmp_path, limit=60, errors=20)
    for index in range(60):
        item = reserve(store, f"success-{index}")
        store.dispatch(item)
        store.settle(item, "succeeded")
    assert store.counts()["successful"] == 60
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "sixty-one")
    errors = ledger(tmp_path / "errors", limit=60, errors=20)
    for index in range(20):
        item = reserve(errors, f"error-{index}")
        errors.dispatch(item)
        errors.settle(item, "api_error")
    assert errors.counts()["consumed_or_held"] == 0
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(errors, "twenty-one")


@pytest.mark.parametrize("driver", ["stdlib", "pysqlite3"])
def test_selected_driver_owns_connections_and_errors(tmp_path: Path, driver: str) -> None:
    raw = settings().ledger.model_dump()
    raw.update(
        sqlite_driver=driver,
        sqlite_minimum_version="3.0.0",
        sqlite_accepted_risk="CPU test explicitly accepts old SQLite",
    )
    store = ClaudeCallLedger(paths(tmp_path), settings(ledger=raw).ledger)
    with store._transaction() as connection:
        assert type(connection) is store._sqlite.Connection
        assert store._sqlite.connection_identity(connection).driver == driver
    with pytest.raises(ClaudeLedgerError), store._transaction() as connection:
        connection.execute("INSERT INTO absent_test_only_table VALUES (1)")
    assert store.counts()["consumed_or_held"] == 0


def test_driver_switch_preserves_pre_selection_budget_hash_and_history(tmp_path: Path) -> None:
    import json

    store = ledger(tmp_path)
    reserved = reserve(store, "held")
    store.dispatch(reserved)
    errored = reserve(store, "error")
    store.dispatch(errored)
    store.settle(errored, "api_error")
    raw = store._settings.model_dump()
    legacy = {
        key: value
        for key, value in raw.items()
        if key
        not in {
            "path",
            "escalation_window_seconds",
            "busy_timeout_ms",
            "sqlite_driver",
            "sqlite_minimum_version",
            "sqlite_accepted_risk",
        }
    }
    # The pre-selection shape has no reader window (decision 589: 0 is "no window").
    assert raw["role_limits"]["reader"] == 0
    legacy["role_limits"] = {
        role: limit for role, limit in raw["role_limits"].items() if role != "reader"
    }
    expected = hashlib.sha256(json.dumps(legacy, sort_keys=True).encode()).hexdigest()
    assert store._budget_hash() == expected
    raw.update(
        sqlite_driver="stdlib",
        sqlite_minimum_version="3.0.0",
        sqlite_accepted_risk="CPU test explicitly accepts old SQLite",
        busy_timeout_ms=1200,
    )
    reopened = ClaudeCallLedger(paths(tmp_path), settings(ledger=raw).ledger)
    assert reopened._budget_hash() == expected
    assert reopened.counts() == store.counts()
    assert reopened.counts()["in_flight"] == 1 and reopened.counts()["api_errors"] == 1


def test_unavailable_selected_driver_refuses_before_ledger_files(
    tmp_path: Path, monkeypatch
) -> None:
    import image_correction.sqlite_driver as module

    original = module.importlib.import_module
    seen = []

    def unavailable(name):
        seen.append(name)
        if name == "pysqlite3.dbapi2":
            raise ImportError("test-owned missing driver")
        return original(name)

    monkeypatch.setattr(module.importlib, "import_module", unavailable)
    with pytest.raises(SqliteSetupError, match="unavailable"):
        ClaudeCallLedger(paths(tmp_path), settings().ledger)
    assert seen == ["pysqlite3.dbapi2"]
    assert not (tmp_path / "runs").exists()


def test_child_exit_after_dispatch_claim_is_durably_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import os
    import subprocess
    import sys

    # The child must bind this test's source even when inherited configuration is wrong.
    monkeypatch.setenv("PYTHONPATH", (tmp_path / "unrelated-source").as_posix())
    store = ledger(tmp_path, limit=1)
    configured = settings().ledger.model_dump()
    configured.update(
        max_successful_calls=1,
        role_limits={"planner": 1, "audit": 1, "verification": 1, "reader": 0},
    )
    script = """
import faulthandler, hashlib, json, os, sys
from pathlib import Path
import image_correction
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_settings import ClaudeLedgerSettings, ClaudeUsdBudget
from image_correction.claude_usd_budget import ClaudeUsdCall
from image_correction.paths import ProjectPaths
faulthandler.enable()
assert (Path(image_correction.__file__).resolve().parent.parent
        == Path(os.environ['PYTHONPATH']).resolve())
store = ClaudeCallLedger(
    ProjectPaths(Path(sys.argv[1])),
    ClaudeLedgerSettings.model_validate(json.loads(sys.argv[2])))
slot = store.reserve('child-crash', hashlib.sha256(b'child-crash').hexdigest(), 'planner',
    ClaudeUsdBudget.model_validate(json.loads(sys.argv[3])),
    ClaudeUsdCall('claude-haiku-5-5', 1000, 4096, False))
store.dispatch(slot)
os._exit(7)
"""
    environment = os.environ.copy()
    environment.pop("ANTHROPIC_BASE_URL", None)
    environment.update(
        PYTHONPATH=(Path(__file__).resolve().parents[2] / "src").as_posix(),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONFAULTHANDLER="1",
    )
    result = subprocess.run(
        [
            sys.executable,
            "-s",
            "-B",
            "-X",
            "faulthandler",
            "-c",
            script,
            str(tmp_path),
            json.dumps(configured),
            evaluation_usd_budget().model_dump_json(),
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 7, result.stderr
    assert store.counts()["in_flight"] == 1
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(ledger(tmp_path, limit=1), "after-crash")


def test_state_counts_are_read_through_a_read_only_qualified_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ledger(tmp_path)
    first = reserve(store, "counted-one")
    store.dispatch(first)
    store.settle(first, "succeeded")
    reserve(store, "counted-two", "audit")
    path = store._path
    before = path.read_bytes()
    opened: list[str] = []
    write_refused: list[bool] = []
    connect = SqliteDriver.connect

    def spy(self: SqliteDriver, *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        connection = connect(self, *args, **kwargs)
        opened.append(str(args[0]))
        try:
            connection.execute("CREATE TABLE probe (value INTEGER)")
        except Exception:
            write_refused.append(True)
        return connection

    monkeypatch.setattr(SqliteDriver, "connect", spy)
    counts = read_ledger_state_counts(path, settings().ledger)
    assert counts == {("planner", "succeeded"): 1, ("audit", "reserved"): 1}
    assert len(opened) == 1 and opened[0].endswith("?mode=ro") and write_refused == [True]
    assert path.read_bytes() == before
    path.unlink()
    assert read_ledger_state_counts(path, settings().ledger) == {}
    assert not path.exists()

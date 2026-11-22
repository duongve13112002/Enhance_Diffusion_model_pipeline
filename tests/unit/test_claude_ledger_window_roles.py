"""Decision 658: a named Claude ledger window hosts several roles, each under its own ceiling."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    StoreTransferWindowError,
    require_store_transfer_window,
)
from image_correction.claude_settings import ClaudeLedgerSettings, ClaudeSettings
from image_correction.claude_usd_budget import ClaudeUsdCall
from tests.unit.claude_fixtures import (
    USD_CALL,
    evaluation_usd_budget,
    paths,
    profile,
    reserve_evaluation,
)

NAME = "window-roles"
# A ceiling left to the helper: the role's test default when it is on, ``0`` when it is off.
AUTO: Any = object()
ENABLED_DEFAULT = {"planner": 1, "audit": 1, "verification": 5, "reader": 5000}


def window_profile(
    *,
    reader: int | None = AUTO,
    verification: int | None = AUTO,
    total: int | None = 5000,
    planner: int | None = AUTO,
    audit: int | None = AUTO,
    on: tuple[str, ...] = ("reader", "verification"),
    errors: int = 9,
) -> dict[str, Any]:
    """The example Claude profile with a named window and ``on`` as its enabled roles."""

    value = profile()
    roles = value["roles"]
    roles["planner_primary"] = {"enabled": "planner" in on, "repair_attempts": 0}
    roles["planner_fallback"] = {"enabled": "planner_fallback" in on}
    roles["audit"] = {"enabled": "audit" in on}
    roles["verification"] = {"enabled": "verification" in on}
    roles["reader"] = {"enabled": "reader" in on}
    ledger = value["ledger"]
    ledger.update(
        path=f"runs/{NAME}.sqlite3",
        reader_window=NAME,
        max_successful_calls=total,
        max_api_errors=errors,
    )
    given = {"planner": planner, "audit": audit, "verification": verification, "reader": reader}
    enabled = {
        "planner": bool({"planner", "planner_fallback"} & set(on)),
        "audit": "audit" in on,
        "verification": "verification" in on,
        "reader": "reader" in on,
    }
    ledger["role_limits"] = {
        role: (ENABLED_DEFAULT[role] if enabled[role] else 0)
        if given[role] is AUTO
        else given[role]
        for role in given
    }
    return value


def window_ledger(root: Path, **options: Any) -> ClaudeCallLedger:
    claude = ClaudeSettings.model_validate(window_profile(**options))
    return ClaudeCallLedger(paths(root), claude.ledger)


def spend(store: ClaudeCallLedger, call_id: str, role: str, outcome: str = "succeeded") -> None:
    reservation = reserve_evaluation(store, call_id, role)
    store.dispatch(reservation)
    store.settle(reservation, outcome)  # type: ignore[arg-type]


def refused(store: ClaudeCallLedger, call_id: str, role: str) -> bool:
    try:
        reserve_evaluation(store, call_id, role)
    except ClaudeBudgetExhaustedError:
        return True
    return False


def test_a_named_window_loads_with_the_reader_and_a_verification_ceiling() -> None:
    claude = ClaudeSettings.model_validate(window_profile(reader=5000, verification=5))

    assert claude.ledger.reader_window == NAME
    assert claude.ledger.max_successful_calls == 5000
    assert (claude.ledger.role_limits.reader, claude.ledger.role_limits.verification) == (5000, 5)
    assert claude.roles.reader.enabled and claude.roles.verification.enabled


def test_a_non_default_ceiling_per_role_is_a_profile_value() -> None:
    claude = ClaudeSettings.model_validate(
        window_profile(
            reader=40, verification=7, planner=2, on=("reader", "verification", "planner")
        )
    )

    limits = claude.ledger.role_limits
    assert (limits.reader, limits.verification, limits.planner) == (40, 7, 2)


@pytest.mark.parametrize("role", ["verification", "planner", "audit"])
def test_an_enabled_role_needs_a_finite_ceiling_in_a_named_window(role: str) -> None:
    options: dict[str, Any] = {role: None, "total": None, "on": ("reader", role)}

    with pytest.raises(ValidationError, match=rf"role_limits\.{role} must be a finite ceiling"):
        ClaudeSettings.model_validate(window_profile(**options))


def test_a_planner_fallback_with_a_null_ceiling_is_refused_in_a_named_window() -> None:
    options: dict[str, Any] = {"planner": None, "total": None, "on": ("reader", "planner_fallback")}

    with pytest.raises(ValidationError, match=r"role_limits\.planner must be a finite ceiling"):
        ClaudeSettings.model_validate(window_profile(**options))


def test_a_role_that_is_off_has_a_zero_ceiling_in_a_named_window() -> None:
    claude = ClaudeSettings.model_validate(window_profile())

    limits = claude.ledger.role_limits
    assert (limits.planner, limits.audit) == (0, 0) and not claude.roles.audit.enabled


@pytest.mark.parametrize("role", ["verification", "planner", "audit"])
@pytest.mark.parametrize("ceiling", [None, 3])
def test_a_role_that_is_off_needs_a_zero_ceiling_in_a_named_window(
    role: str, ceiling: int | None
) -> None:
    options: dict[str, Any] = {role: ceiling, "total": None, "on": ("reader",)}

    with pytest.raises(ValidationError, match=rf"role_limits\.{role} must be 0"):
        ClaudeSettings.model_validate(window_profile(**options))


@pytest.mark.parametrize("role", ["verification", "planner", "audit"])
@pytest.mark.parametrize("named", [True, False])
def test_an_enabled_role_with_a_zero_ceiling_is_refused(role: str, named: bool) -> None:
    options: dict[str, Any] = {role: 0, "on": ("reader", role)}
    value = window_profile(**options)
    if not named:
        del value["ledger"]["reader_window"]
        value["ledger"]["role_limits"]["reader"] = 0
        value["roles"]["reader"]["enabled"] = False

    with pytest.raises(ValidationError, match=rf"role_limits\.{role} is 0 while the {role} role"):
        ClaudeSettings.model_validate(value)


def test_outside_a_named_window_a_role_that_is_off_keeps_any_ceiling() -> None:
    value = window_profile()
    del value["ledger"]["reader_window"]
    value["ledger"]["role_limits"].update(reader=0, planner=7, audit=0)
    value["roles"]["reader"]["enabled"] = False

    limits = ClaudeSettings.model_validate(value).ledger.role_limits
    assert (limits.planner, limits.audit) == (7, 0)


def test_a_null_role_ceiling_under_a_finite_window_cap_is_refused() -> None:
    with pytest.raises(ValidationError, match="role limits must fit the global ceiling"):
        ClaudeSettings.model_validate(window_profile(total=5000, verification=None))


def test_a_role_ceiling_above_the_window_cap_is_refused() -> None:
    with pytest.raises(ValidationError, match="role limits must fit the global ceiling"):
        ClaudeSettings.model_validate(window_profile(total=5, verification=6))


def test_the_sum_of_the_role_ceilings_may_exceed_the_window_cap() -> None:
    claude = ClaudeSettings.model_validate(window_profile(total=5000, reader=5000, verification=5))

    limits = claude.ledger.role_limits
    # 5000 + 5 ceilings under one 5000 window: the sum is 5005, the window cap wins at spend time.
    assert (limits.reader, limits.verification) == (5000, 5)
    assert claude.ledger.max_successful_calls == 5000


def test_the_escalation_budget_is_refused_in_a_named_window() -> None:
    value = window_profile()
    value["escalation"]["enabled"] = True
    value["escalation"]["roles"]["planner"]["enabled"] = True
    value["escalation"]["triggers"]["per_request"]["enabled"] = True

    with pytest.raises(ValidationError, match="reader_window cannot host the escalation budget"):
        ClaudeSettings.model_validate(value)


@pytest.mark.parametrize("missing", ["verification", "reader"])
def test_an_absent_role_limit_key_is_refused(missing: str) -> None:
    value = window_profile()
    del value["ledger"]["role_limits"][missing]

    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(value)


def test_the_sixth_verification_call_is_refused_while_reader_calls_continue(tmp_path: Path) -> None:
    store = window_ledger(tmp_path, total=12, reader=10, verification=5)
    for index in range(5):
        spend(store, f"verify-{index}", "verification")

    assert refused(store, "verify-5", "verification")
    spend(store, "reader-0", "reader")
    spend(store, "reader-1", "reader")
    assert store.counts()["successful"] == 7


def test_the_window_cap_is_reached_before_the_reader_ceiling(tmp_path: Path) -> None:
    store = window_ledger(tmp_path, total=12, reader=10, verification=5)
    for index in range(5):
        spend(store, f"verify-{index}", "verification")
    for index in range(7):
        spend(store, f"reader-{index}", "reader")

    # 7 reader calls are below the reader's own ceiling of 10; the window total (12) is spent.
    assert refused(store, "reader-over", "reader")
    assert refused(store, "verify-over", "verification")


def test_a_role_ceiling_is_reached_before_the_window_cap(tmp_path: Path) -> None:
    store = window_ledger(tmp_path, total=12, reader=10, verification=2)
    spend(store, "verify-0", "verification")
    spend(store, "verify-1", "verification")

    assert refused(store, "verify-2", "verification")
    for index in range(10):
        spend(store, f"reader-{index}", "reader")
    assert refused(store, "reader-over", "reader")


def test_api_error_spends_the_window_for_the_reader_only(tmp_path: Path) -> None:
    store = window_ledger(tmp_path, total=2, reader=2, verification=2)
    for index in range(3):
        spend(store, f"verify-error-{index}", "verification", "api_error")
    # Verification errors consumed neither its ceiling (2) nor the window (2): a third was admitted.
    assert store.counts()["consumed_or_held"] == 0

    spend(store, "reader-error-0", "reader", "api_error")
    spend(store, "reader-error-1", "reader", "api_error")
    # Reader errors are spend in a named window (decision 589): the reader ceiling and the window
    # total are both reached, so neither role can reserve another call.
    assert refused(store, "reader-after", "reader")
    assert refused(store, "verify-after", "verification")


def test_the_ledger_refuses_a_role_with_a_null_ceiling_in_a_named_window(tmp_path: Path) -> None:
    # The ledger holds ceilings only: it must not trust the load-time role gate (decision 658).
    raw = window_profile(total=None, verification=None)["ledger"]
    store = ClaudeCallLedger(paths(tmp_path), ClaudeLedgerSettings.model_validate(raw))

    assert refused(store, "verify-null", "verification")
    spend(store, "reader-0", "reader")


def test_the_ledger_refuses_every_call_of_a_role_that_is_off(tmp_path: Path) -> None:
    store = window_ledger(tmp_path, total=None)

    assert refused(store, "planner-off", "planner")
    assert refused(store, "audit-off", "audit")
    spend(store, "verify-0", "verification")


def test_the_error_stop_is_shared_by_every_role_of_the_window(tmp_path: Path) -> None:
    store = window_ledger(tmp_path, errors=3)
    for index in range(3):
        spend(store, f"verify-error-{index}", "verification", "api_error")

    assert refused(store, "verify-after", "verification")
    assert refused(store, "reader-after", "reader")


def test_a_retrying_call_weighs_its_attempts_against_the_role_ceiling(tmp_path: Path) -> None:
    store = window_ledger(tmp_path, total=20, reader=10, verification=3)
    retrying = ClaudeUsdCall(USD_CALL.model_id, 1_000, 4_096, False, attempts=2)

    def reserve_weighted(call_id: str) -> None:
        store.reserve(call_id, "a" * 64, "verification", evaluation_usd_budget(), retrying)

    reserve_weighted("weighted-0")
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve_weighted("weighted-1")  # 2 + 2 attempts > 3, although 1 call < 3


def test_the_audit_trail_keeps_the_role_and_both_limits_of_every_call(tmp_path: Path) -> None:
    store = window_ledger(tmp_path, total=12, reader=10, verification=5)
    spend(store, "verify-0", "verification")
    spend(store, "reader-0", "reader")

    with closing(sqlite3.connect(store._path)) as connection:
        rows = connection.execute(
            "SELECT r.call_id, r.role, l.role_limit, l.total_limit FROM claude_call_reservations r "
            "JOIN claude_call_limits l ON l.call_id = r.call_id ORDER BY r.call_id"
        ).fetchall()
    assert rows == [
        ("reader-0", "reader", "10", "12"),
        ("verify-0", "verification", "5", "12"),
    ]


@pytest.mark.parametrize("stored_role", ["", "not-a-role", "escalation_only"])
def test_a_ledger_row_without_a_valid_role_refuses_the_ledger(
    tmp_path: Path, stored_role: str
) -> None:
    store = window_ledger(tmp_path, total=12, reader=10, verification=5)
    spend(store, "verify-0", "verification")
    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute(
            "INSERT INTO claude_call_reservations (call_id, request_sha256, role, commit_token, "
            "state, reserved_at) VALUES ('forged', ?, ?, 'token', 'succeeded', 1.0)",
            ("a" * 64, stored_role),
        )
        connection.commit()

    with pytest.raises(ClaudeLedgerError):
        reserve_evaluation(store, "after-forged", "verification")


def test_the_store_transfer_check_sees_the_spend_of_the_other_roles(tmp_path: Path) -> None:
    claude = ClaudeSettings.model_validate(window_profile(total=3, reader=3, verification=3))
    store = ClaudeCallLedger(paths(tmp_path), claude.ledger)
    project_paths = paths(tmp_path)
    require_store_transfer_window(project_paths, claude.ledger, attempts=1)
    for index in range(3):
        spend(store, f"verify-{index}", "verification")

    with pytest.raises(StoreTransferWindowError) as spent:
        require_store_transfer_window(project_paths, claude.ledger, attempts=1)
    assert spent.value.code == "store_transfer_window_spent"


ROLE_LIMITS = {"reader": 4, "verification": 3}
WINDOW_TOTAL = 6


@given(
    st.lists(
        st.tuples(
            st.sampled_from(sorted(ROLE_LIMITS)),
            st.sampled_from(["succeeded", "api_error", "ambiguous", "cancelled"]),
        ),
        min_size=1,
        max_size=14,
    )
)
@hypothesis_settings(
    max_examples=25, derandomize=True, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
def test_property_no_role_and_no_window_exceeds_its_limit(
    tmp_path: Path, calls: list[tuple[str, str]]
) -> None:
    store = window_ledger(
        tmp_path / uuid4().hex,
        total=WINDOW_TOTAL,
        reader=ROLE_LIMITS["reader"],
        verification=ROLE_LIMITS["verification"],
        errors=50,
    )
    spent = dict.fromkeys(ROLE_LIMITS, 0)
    for index, (role, outcome) in enumerate(calls):
        fits = sum(spent.values()) < WINDOW_TOTAL and spent[role] < ROLE_LIMITS[role]
        try:
            reservation = reserve_evaluation(store, f"call-{index}", role)
        except ClaudeBudgetExhaustedError:
            assert not fits, (role, spent)
            continue
        assert fits, (role, spent)
        if outcome == "cancelled":
            store.settle(reservation, "cancelled")  # released before dispatch
            continue
        store.dispatch(reservation)
        store.settle(reservation, outcome)  # type: ignore[arg-type]
        # The reader's api_error is spend in a named window, a verification one is not.
        if outcome != "api_error" or role == "reader":
            spent[role] += 1
        assert sum(spent.values()) <= WINDOW_TOTAL
        assert all(spent[name] <= ROLE_LIMITS[name] for name in ROLE_LIMITS)

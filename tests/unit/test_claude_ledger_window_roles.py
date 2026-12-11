"""Decision 658: a named Claude ledger window hosts several roles, each under its own ceiling."""

from __future__ import annotations

import ast
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, assume, given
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
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import ClaudeLedgerSettings, ClaudeSettings
from image_correction.claude_usd_budget import ClaudeUsdCall
from tests.unit.claude_fixtures import (
    USD_CALL,
    client,
    evaluation_usd_budget,
    paths,
    profile,
    request,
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
    roles["planner_primary"] = {
        "enabled": "planner" in on,
        "repair_attempts": 0,
        "max_fresh_attempts_after_unusable_reply": 0,
    }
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


@pytest.mark.parametrize("role", ["verification", "planner", "audit"])
@pytest.mark.parametrize("ceiling", [0, 3, 5000])
def test_a_role_that_is_off_may_carry_zero_or_a_finite_ceiling_in_a_named_window(
    role: Any, ceiling: int
) -> None:
    options: dict[str, Any] = {role: ceiling, "on": ("reader",)}

    claude = ClaudeSettings.model_validate(window_profile(**options))

    assert getattr(claude.ledger.role_limits, role) == ceiling
    assert not claude.roles.allows(role)


@pytest.mark.parametrize("role", ["verification", "planner", "audit"])
def test_a_role_that_is_off_with_a_null_ceiling_is_refused_in_a_named_window(role: str) -> None:
    options: dict[str, Any] = {role: None, "total": None, "on": ("reader",)}

    with pytest.raises(ValidationError, match=rf"role_limits\.{role} must be a finite ceiling"):
        ClaudeSettings.model_validate(window_profile(**options))


def test_the_reader_ceiling_is_finite_and_not_zero_in_a_named_window() -> None:
    for reader in (None, 0):
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(window_profile(reader=reader, total=None))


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


SHARED_LIMITS = {"planner": 0, "audit": 0, "verification": 5, "reader": 5000}
SRC = Path(__file__).resolve().parents[2] / "src/image_correction"


def shared_profile(*, on: tuple[str, ...], **limits: Any) -> dict[str, Any]:
    """One sharer of the window: the committed ceilings, its own enabled roles."""

    options: dict[str, Any] = {**SHARED_LIMITS, **limits}
    return window_profile(**options, on=on)


def _row_count(store: ClaudeCallLedger) -> int:
    with closing(sqlite3.connect(store._path)) as connection:
        return int(
            connection.execute("SELECT COUNT(*) FROM claude_call_reservations").fetchone()[0]
        )


def test_profiles_with_different_enabled_roles_and_the_same_ceilings_share_one_window(
    tmp_path: Path,
) -> None:
    reader_only = ClaudeSettings.model_validate(shared_profile(on=("reader",)))
    verified = ClaudeSettings.model_validate(shared_profile(on=("reader", "verification")))
    assert not reader_only.roles.verification.enabled and verified.roles.verification.enabled

    first = ClaudeCallLedger(paths(tmp_path), reader_only.ledger)
    second = ClaudeCallLedger(paths(tmp_path), verified.ledger)  # the same file, the same hash

    spend(first, "reader-0", "reader")
    spend(second, "verify-0", "verification")
    assert first.counts()["successful"] == second.counts()["successful"] == 2
    require_store_transfer_window(paths(tmp_path), reader_only.ledger, attempts=1)
    require_store_transfer_window(paths(tmp_path), verified.ledger, attempts=1)


async def test_each_sharer_admits_only_its_own_enabled_roles_through_the_client(
    tmp_path: Path,
) -> None:
    reader_only = ClaudeSettings.model_validate(shared_profile(on=("reader",)))
    verified = ClaudeSettings.model_validate(shared_profile(on=("reader", "verification")))
    off_client, off_ledger, off_factory = client(tmp_path, configured=reader_only)
    on_client, on_ledger, on_factory = client(tmp_path, configured=verified)

    # The role that is off carries the shared finite ceiling 5, so only the client gate refuses it:
    # before any reservation, so no ledger row and no SDK client.
    with pytest.raises(ClaudeSetupError, match="not admitted by the profile"):
        await off_client.complete(request(role="verification", call_id="off-role"), dict)
    assert off_ledger.counts()["successful"] == 0 and not off_factory.calls
    assert _row_count(off_ledger) == 0

    await on_client.complete(request(role="verification", call_id="on-role"), dict)
    assert on_ledger.counts()["successful"] == 1 and len(on_factory.client.calls) == 1
    # Both sharers see the same window: the other profile's call is in the shared count.
    assert off_ledger.counts()["successful"] == 1
    assert _row_count(off_ledger) == 1


@pytest.mark.parametrize("role", ["planner", "audit", "verification", "reader"])
def test_a_sharer_with_another_ceiling_is_refused_by_the_window_hash(
    tmp_path: Path, role: str
) -> None:
    # No finite window total, so a ceiling above 5000 still fits (the total is hashed as well).
    base = ClaudeSettings.model_validate(shared_profile(on=("reader", "verification"), total=None))
    other = ClaudeSettings.model_validate(
        shared_profile(on=("reader", "verification"), total=None, **{role: SHARED_LIMITS[role] + 1})
    )
    ClaudeCallLedger(paths(tmp_path), base.ledger)

    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(paths(tmp_path), other.ledger)
    with pytest.raises(StoreTransferWindowError) as unreadable:
        require_store_transfer_window(paths(tmp_path), other.ledger, attempts=1)
    assert unreadable.value.code == "store_transfer_window_unreadable"
    require_store_transfer_window(paths(tmp_path), base.ledger, attempts=1)


def test_the_window_total_bounds_the_sum_of_the_finite_ceilings() -> None:
    claude = ClaudeSettings.model_validate(
        shared_profile(on=("reader", "verification"), total=None)
    )
    limits = claude.ledger.role_limits

    # An explicit null total stays allowed; the spend is then bounded by the sum of the ceilings.
    assert claude.ledger.max_successful_calls is None
    assert sum(getattr(limits, role) for role in SHARED_LIMITS) == 5005


def test_the_client_is_the_only_reserve_path_of_the_claude_ledger() -> None:
    callers = set()
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if path.name == "claude_call_ledger.py" or "ClaudeCallLedger" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Attribute)
                and node.attr in {"reserve", "reserve_escalation"}
                and "ledger" in ast.unparse(node.value)
            ):
                callers.add((path.name, node.attr))
    # The ledger's own ceilings no longer refuse a role that is off with a finite ceiling, so the
    # role gate of the client (``prepare``) must stay the only way to reserve a call.
    assert callers == {("claude_client.py", "reserve"), ("claude_client.py", "reserve_escalation")}


@given(
    st.sampled_from(["verification", "planner", "audit"]),
    st.sampled_from([None, 0, 1, 5, 5000]),
    st.booleans(),
    st.booleans(),
)
@hypothesis_settings(max_examples=60, derandomize=True)
def test_property_a_named_window_needs_finite_ceilings_and_a_non_zero_enabled_one(
    role: str, ceiling: int | None, enabled: bool, named: bool
) -> None:
    assume(named or enabled)  # a profile with no enabled role at all is a different refusal
    on = ("reader", role) if enabled else ("reader",)
    options: dict[str, Any] = {role: ceiling, "total": None, "on": on}
    value = window_profile(**options)
    if not named:
        del value["ledger"]["reader_window"]
        value["ledger"]["role_limits"]["reader"] = 0
        value["roles"]["reader"]["enabled"] = False
    valid = not (ceiling == 0 and enabled) and not (ceiling is None and named)

    if valid:
        ClaudeSettings.model_validate(value)
    else:
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(value)

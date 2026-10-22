"""R3-ROUTE-A-W2: the read-only reservation count the route-A job record compares with its sends.

The real SQLite ledger under the test's project directory; no network, no Claude client.
Invariant under test: ``escalation_role_reservations(job, role)`` equals the admitted, not
cancelled escalation rows of that job and role, whatever their state, and reading it changes
nothing (no row, no window slot).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeLedgerError
from image_correction.claude_settings import (
    ARM_ROLE_WINDOWS,
    AUTHORIZED_ARM_WINDOWS,
    CLAUDE_ARM_ROLES,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import USD_CALL
from tests.unit.test_claude_arm_ledger import (
    TRIGGER,
    WIDE,
    admission,
    arm_rows,
    reservation_count,
)
from tests.unit.test_claude_escalation import ledger_at

pytestmark = pytest.mark.usefixtures("no_network")

ROUTE_A = "concept_select_primary"
MERGED = "merged_vlm_primary"


def book(store: ClaudeCallLedger, index: int, role: str, job: str) -> Any:
    call_id = f"route-a-test:{role}:{job}:{index}"
    return store.reserve_escalation(
        call_id,
        hashlib.sha256(call_id.encode()).hexdigest(),
        role,
        job,
        WIDE,
        USD_CALL,
        arm=admission(ceiling=300, decision="439"),
    )


def test_the_role_window_map_covers_exactly_the_arm_roles_and_only_granted_windows() -> None:
    assert set(ARM_ROLE_WINDOWS) == set(CLAUDE_ARM_ROLES)
    assert all(windows <= set(AUTHORIZED_ARM_WINDOWS) for windows in ARM_ROLE_WINDOWS.values())
    # Decision 451 adds the pc_r2 measurement window (ceiling 1000) beside 439 for route A.
    assert ARM_ROLE_WINDOWS[ROUTE_A] == {"439", "451"}
    # The merged call and the verification keep every window they were granted and gain 451
    # (the measurement overlay applies to the same stack).
    assert (
        ARM_ROLE_WINDOWS[MERGED]
        == ARM_ROLE_WINDOWS["verification_primary"]
        == {
            "412",
            "429",
            "439",
            "451",
        }
    )


@pytest.mark.parametrize("decision", ["412", "429"])
def test_route_a_is_refused_at_admission_in_a_window_not_granted_to_it(
    project_tmp: Path, decision: str
) -> None:
    store = ledger_at(project_tmp)
    call_id = f"route-a-test:{decision}"

    with pytest.raises(ClaudeLedgerError):
        store.reserve_escalation(
            call_id,
            hashlib.sha256(call_id.encode()).hexdigest(),
            ROUTE_A,
            "job-1",
            WIDE,
            USD_CALL,
            arm=admission(ceiling=60, decision=decision),
        )

    assert reservation_count(store) == 0 and arm_rows(store) == 0


@pytest.mark.parametrize("decision", ["412", "429", "439"])
def test_the_sibling_roles_are_still_admitted_in_every_authorized_window(
    project_tmp: Path, decision: str
) -> None:
    store = ledger_at(project_tmp)
    for index, role in enumerate((MERGED, "verification_primary")):
        call_id = f"sibling:{decision}:{index}"
        slot = store.reserve_escalation(
            call_id,
            hashlib.sha256(call_id.encode()).hexdigest(),
            role,
            f"job-{index}",
            WIDE,
            USD_CALL,
            arm=admission(ceiling=300 if decision == "439" else 60, decision=decision),
        )
        assert slot is not None

    assert reservation_count(store) == 2


def test_the_count_is_per_job_and_per_role(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    for index in range(3):
        book(store, index, ROUTE_A, "job-a")
    book(store, 0, MERGED, "job-a")
    book(store, 0, ROUTE_A, "job-b")

    assert store.escalation_role_reservations("job-a", ROUTE_A) == 3
    assert store.escalation_role_reservations("job-a", MERGED) == 1
    assert store.escalation_role_reservations("job-b", ROUTE_A) == 1
    assert store.escalation_role_reservations("job-c", ROUTE_A) == 0


@pytest.mark.parametrize("state", ["succeeded", "api_error", "no_response", "ambiguous"])
def test_a_settled_call_of_any_billable_state_is_counted(project_tmp: Path, state: str) -> None:
    store = ledger_at(project_tmp)
    slot = book(store, 0, ROUTE_A, "job-a")
    store.dispatch(slot)
    store.settle(slot, state, {"escalation_trigger": TRIGGER})  # type: ignore[arg-type]

    assert store.escalation_role_reservations("job-a", ROUTE_A) == 1


def test_an_unsettled_call_is_counted_and_a_cancelled_one_is_not(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    book(store, 0, ROUTE_A, "job-a")
    never_sent = book(store, 1, ROUTE_A, "job-a")
    store.settle(never_sent, "cancelled", {"escalation_trigger": TRIGGER})

    assert store.escalation_role_reservations("job-a", ROUTE_A) == 1


def test_reading_the_count_changes_neither_the_rows_nor_the_window(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    book(store, 0, ROUTE_A, "job-a")
    rows, arm, used = reservation_count(store), arm_rows(store), window_used_439(store)

    for _ in range(3):
        store.escalation_role_reservations("job-a", ROUTE_A)
        store.escalation_role_reservations("job-new", ROUTE_A)

    assert (reservation_count(store), arm_rows(store), window_used_439(store)) == (rows, arm, used)


def window_used_439(store: ClaudeCallLedger) -> int:
    status = store.arm_window_status("439")
    assert status is not None
    return status.used


@pytest.mark.parametrize(
    ("job", "role"),
    [
        ("", ROUTE_A),
        ("job a", ROUTE_A),
        ("job-a;drop", ROUTE_A),
        ("x" * 4096, ROUTE_A),
        ("job-a", "not_a_role"),
        ("job-a", ""),
        ("job-a", "CONCEPT_SELECT_PRIMARY"),
        (None, ROUTE_A),
        ("job-a", None),
    ],
)
def test_an_invalid_job_or_role_is_refused_before_the_database(
    project_tmp: Path, job: Any, role: Any
) -> None:
    store = ledger_at(project_tmp)

    with pytest.raises(ClaudeLedgerError):
        store.escalation_role_reservations(job, role)


def test_the_count_agrees_with_the_window_slots_when_it_is_the_only_job(project_tmp: Path) -> None:
    # The route-A rows of one job are exactly the window slots it took when it is the only job.
    store = ledger_at(project_tmp)
    for index in range(2):
        book(store, index, ROUTE_A, "job-a")

    assert store.escalation_role_reservations("job-a", ROUTE_A) == window_used_439(store) == 2

"""The decision-412 arm window in the real Claude call ledger (R3-HAIKU-ARM).

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), classes 1 (the
ceiling), 2 (the window identity), 3 (concurrency) and 4 (clock). CPU only: the ledger is the real
SQLite ledger under the test's project directory, no client or network is involved.

Fail-closed invariant under test: no reservation of role ``merged_vlm_primary`` exists unless, in
the same ``BEGIN IMMEDIATE`` transaction, the ledger found the decision's window bound to this
arm id and ceiling and counted fewer than the ceiling of non-cancelled arm calls.
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any, Final

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from image_correction.claude_call_ledger import (
    ArmWindowStatus,
    ClaudeArmAdmission,
    ClaudeArmWindowExhaustedError,
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeCallState,
    ClaudeLedgerError,
)
from image_correction.claude_settings import AUTHORIZED_ARM_CEILINGS, arm_ledger_path_pinned
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import USD_CALL, escalation_budget
from tests.unit.test_claude_escalation import Clock, ledger_at

pytestmark = pytest.mark.usefixtures("no_network")

ROLE: Final = "merged_vlm_primary"
TRIGGER: Final = "primary_vlm_route"
EXAMPLE = itertools.count()
WIDE = escalation_budget(
    max_calls_per_job=100, max_calls_per_day=100, max_calls_per_key_per_day=100, max_api_errors=100
)


def admission(arm_id: str = "arm-one", ceiling: int = 60, decision: str = "412") -> Any:
    return ClaudeArmAdmission(decision, arm_id, ceiling)


def reserve(
    store: ClaudeCallLedger,
    index: int,
    arm: Any = None,
    *,
    budget: Any = WIDE,
    call: Any = USD_CALL,
    job: str | None = None,
) -> Any:
    call_id = f"claude-primary-merged:{index}"
    return store.reserve_escalation(
        call_id,
        hashlib.sha256(call_id.encode()).hexdigest(),
        ROLE,
        job or f"job-{index}",
        budget,
        call,
        arm=arm or admission(),
    )


def settle(store: ClaudeCallLedger, slot: Any, state: ClaudeCallState) -> None:
    if state != "cancelled":
        store.dispatch(slot)
    store.settle(slot, state, {"escalation_trigger": TRIGGER})


def reservation_count(store: ClaudeCallLedger) -> int:
    with closing(sqlite3.connect(store._path)) as connection:
        return int(
            connection.execute("SELECT COUNT(*) FROM claude_call_reservations").fetchone()[0]
        )


def window(store: ClaudeCallLedger, decision: str = "412") -> ArmWindowStatus:
    status = store.arm_window_status(decision)
    assert status is not None, "the window is not open"
    return status


def window_used(store: ClaudeCallLedger) -> int:
    return window(store).used


def window_remaining(store: ClaudeCallLedger) -> int:
    return window(store).remaining


def window_arm_id(store: ClaudeCallLedger) -> str:
    return window(store).arm_id


def arm_rows(store: ClaudeCallLedger) -> int:
    with closing(sqlite3.connect(store._path)) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM claude_arm_calls").fetchone()[0])


# ----------------------------------------------------------------------------- the ceiling


def test_the_registry_grants_exactly_the_windows_of_decisions_412_429_439_and_451() -> None:
    # Decision 423 widened the decision-412 window from 40 to 60 calls; decisions 429 (60), 439
    # (300) and 451 (1000, the pc_r2 measurement) are separate windows (an opened window cannot
    # be widened).
    assert dict(AUTHORIZED_ARM_CEILINGS) == {"412": 60, "429": 60, "439": 300, "451": 1000}


def test_sixty_calls_are_admitted_and_the_sixty_first_leaves_no_row(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    for index in range(60):
        reserve(store, index)

    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 60)

    assert reservation_count(store) == 60 and arm_rows(store) == 60
    assert store.arm_window_status("412") == ArmWindowStatus("412", "arm-one", 60, 60)
    assert window_remaining(store) == 0


def test_a_spent_window_is_a_budget_refusal_for_every_caller(project_tmp: Path) -> None:
    # The window error is a budget error, so any caller that handles budgets refuses it too.
    store = ledger_at(project_tmp)
    arm = admission(ceiling=1)
    reserve(store, 0, arm)

    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, 1, arm)


def test_the_window_is_opened_by_the_first_call_and_not_before(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    assert store.arm_window_status("412") is None

    reserve(store, 0)

    assert store.arm_window_status("412") == ArmWindowStatus("412", "arm-one", 60, 1)


@pytest.mark.parametrize("state", ["succeeded", "api_error", "no_response", "ambiguous"])
def test_every_settled_state_but_cancelled_stays_charged_to_the_window(
    project_tmp: Path, state: ClaudeCallState
) -> None:
    # An SDK-failed or unanswered call may have been billed: it must not reopen a slot.
    store = ledger_at(project_tmp)
    arm = admission(ceiling=2)
    first = reserve(store, 0, arm)
    settle(store, first, state)
    reserve(store, 1, arm)

    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 2, arm)
    assert window_used(store) == 2


def test_a_cancelled_reservation_never_sent_gives_its_slot_back(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    arm = admission(ceiling=1)
    settle(store, reserve(store, 0, arm), "cancelled")

    reserve(store, 1, arm)

    assert window_used(store) == 1


def test_a_reserved_but_unsettled_call_counts_against_the_window(project_tmp: Path) -> None:
    # A crash between reservation and dispatch leaves the call charged, not forgotten.
    store = ledger_at(project_tmp)
    arm = admission(ceiling=1)
    reserve(store, 0, arm)

    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 1, arm)


def test_a_repair_call_is_a_call_of_the_window(project_tmp: Path) -> None:
    # PM reading: a strict repair counts toward the 60; the ledger cannot tell it from any call.
    store = ledger_at(project_tmp)
    arm = admission(ceiling=2)
    reserve(store, 0, arm, job="job-a")
    reserve(store, 1, arm, job="job-a")

    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 2, arm, job="job-b")


# ----------------------------------------------------------------------------- SDK retries


def test_sdk_attempts_are_not_calls_of_the_window_but_weigh_the_day_cap(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    arm = admission(ceiling=60)
    retrying = replace(USD_CALL, attempts=3)
    budget = escalation_budget(
        max_calls_per_job=6, max_calls_per_day=6, max_calls_per_key_per_day=6, max_api_errors=20
    )
    reserve(store, 0, arm, budget=budget, call=retrying)
    reserve(store, 1, arm, budget=budget, call=retrying)

    # Two calls used six day-units, but the window counts two calls.
    assert window_used(store) == 2
    with pytest.raises(ClaudeBudgetExhaustedError) as raised:
        reserve(store, 2, arm, budget=budget, call=retrying)
    assert not isinstance(raised.value, ClaudeArmWindowExhaustedError)


def test_a_refused_day_cap_leaves_the_window_unchanged(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    budget = escalation_budget(
        max_calls_per_job=1, max_calls_per_day=1, max_calls_per_key_per_day=1, max_api_errors=20
    )
    reserve(store, 0, budget=budget)

    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, 1, budget=budget)

    assert window_used(store) == 1
    assert reservation_count(store) == 1 and arm_rows(store) == 1


def test_the_job_cap_still_binds_inside_the_window(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    budget = escalation_budget(
        max_calls_per_job=1, max_calls_per_day=50, max_calls_per_key_per_day=50, max_api_errors=20
    )
    reserve(store, 0, budget=budget, job="same-job")

    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, 1, budget=budget, job="same-job")


# ----------------------------------------------------------------------------- identity


def test_a_second_arm_id_under_the_same_decision_grants_no_calls(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    reserve(store, 0, admission("arm-one", 60))

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 1, admission("arm-two", 60))

    assert window_used(store) == 1
    assert reservation_count(store) == 1


def test_changing_the_arm_id_after_the_window_is_spent_does_not_reopen_it(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)
    arm = admission("arm-one", 3)
    for index in range(3):
        reserve(store, index, arm)

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 3, admission("arm-fresh", 3))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 4, arm)

    assert reservation_count(store) == 3


def test_a_changed_ceiling_for_an_open_window_is_refused(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    reserve(store, 0, admission("arm-one", 5))

    for ceiling in (4, 6, 40, 60):
        with pytest.raises(ClaudeLedgerError):
            reserve(store, 1, admission("arm-one", ceiling))

    assert reservation_count(store) == 1


def test_an_arm_id_bound_to_one_window_cannot_open_another_decision_window(
    project_tmp: Path,
) -> None:
    # The table is UNIQUE on arm_id too; only a registered decision can open a window at all.
    store = ledger_at(project_tmp)
    reserve(store, 0)
    with closing(sqlite3.connect(store._path)) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO claude_arm_windows VALUES ('999', 'arm-one', 1, 0.0)")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO claude_arm_windows VALUES ('412', 'other-arm', 60, 0.0)"
            )


@pytest.mark.parametrize("decision", ["411", "413", "", "0412", "412 ", "decision-412", "٤١٢"])
def test_an_unregistered_decision_has_no_admission(decision: str) -> None:
    with pytest.raises(ClaudeLedgerError):
        ClaudeArmAdmission(decision, "arm-one", 1)


@pytest.mark.parametrize("ceiling", [0, -1, 61, 1000, True, 1.0, "60", None])
def test_a_ceiling_beyond_the_registry_or_not_an_int_has_no_admission(ceiling: Any) -> None:
    with pytest.raises(ClaudeLedgerError):
        ClaudeArmAdmission("412", "arm-one", ceiling)


def test_the_decision_412_ceiling_admits_sixty_and_refuses_sixty_one() -> None:
    assert ClaudeArmAdmission("412", "arm-one", 60).ceiling == 60
    with pytest.raises(ClaudeLedgerError):
        ClaudeArmAdmission("412", "arm-one", 61)


@pytest.mark.parametrize(
    "arm_id", ["", "ab", "A" * 8, "arm one", "../x", "arm\x00id", "a" * 65, "arm/id", None, 7]
)
def test_a_malformed_arm_id_has_no_admission(arm_id: Any) -> None:
    with pytest.raises(ClaudeLedgerError):
        ClaudeArmAdmission("412", arm_id, 1)


def test_the_window_status_refuses_a_malformed_decision(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    for decision in ("", "abc", "4 12", None):
        with pytest.raises(ClaudeLedgerError):
            store.arm_window_status(decision)  # type: ignore[arg-type]


def test_a_primary_reservation_without_a_window_or_a_window_without_the_role_is_refused(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)
    digest = hashlib.sha256(b"x").hexdigest()

    with pytest.raises(ClaudeLedgerError):
        store.reserve_escalation("call-1", digest, ROLE, "job-1", WIDE, USD_CALL)
    with pytest.raises(ClaudeLedgerError):
        store.reserve_escalation(
            "call-2",
            digest,
            "merged_vlm",
            "job-1",
            WIDE,
            USD_CALL,
            arm=admission(),  # type: ignore[arg-type]
        )

    assert reservation_count(store) == 0 and store.arm_window_status("412") is None


def test_a_primary_row_without_its_window_row_makes_the_ledger_unreadable(
    project_tmp: Path,
) -> None:
    # A hand-edited ledger cannot hide a primary call from the window count.
    store = ledger_at(project_tmp)
    reserve(store, 0)
    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute("DELETE FROM claude_arm_calls")
        connection.commit()

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 1)
    with pytest.raises(ClaudeLedgerError):
        store.arm_window_status("412")


def test_the_arm_label_settles_only_the_primary_role(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    slot = reserve(store, 0)
    store.dispatch(slot)

    with pytest.raises(ClaudeLedgerError):
        store.settle(slot, "succeeded", {"escalation_trigger": "per_request"})
    with pytest.raises(ClaudeLedgerError):
        store.settle(slot, "succeeded", {"escalation_trigger": "failure_rate_window"})
    store.settle(slot, "succeeded", {"escalation_trigger": TRIGGER})


# ----------------------------------------------------------------------------- clock and files


def test_a_clock_that_jumps_changes_nothing_about_the_window(project_tmp: Path) -> None:
    # The window has no time clause: a forward step past the rolling day or a step back keeps it.
    clock = Clock()
    store = ledger_at(project_tmp, clock)
    arm = admission(ceiling=2)
    reserve(store, 0, arm)
    clock.now += 3 * 86_400.0
    reserve(store, 1, arm)
    clock.now -= 30 * 86_400.0

    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 2, arm)
    clock.now += 400 * 86_400.0
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 3, arm)
    assert window_used(store) == 2


def test_a_second_ledger_object_on_the_same_file_sees_the_same_window(project_tmp: Path) -> None:
    first = ledger_at(project_tmp)
    second = ledger_at(project_tmp)
    arm = admission(ceiling=2)
    reserve(first, 0, arm)
    reserve(second, 1, arm)

    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(first, 2, arm)
    assert window_used(second) == 2


def test_the_window_survives_a_restart_of_the_process(project_tmp: Path) -> None:
    arm = admission(ceiling=1)
    reserve(ledger_at(project_tmp), 0, arm)

    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(ledger_at(project_tmp), 1, arm)


# One window, one ledger.
# F1 (bug class: a second place to count the same grant). Invariant: calls of the decision are
# counted only in the ledger file the registry names, and a ledger that was deleted, replaced or
# rolled back is refused by the witness instead of opening a fresh window. Sibling forms swept:
# another path, another spelling of the path, a redirected directory, a copy of the ledger, a
# deleted or restored ledger, a tampered or unwritable witness. No setting or environment value
# selects a window table or file: the table names and the path are source constants.

PINNED = "runs/claude-provider/call-ledger.sqlite3"


def witness_of(store: ClaudeCallLedger) -> Path:
    return store._arm_witness_path("412")


def wipe(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        sibling = path.with_name(path.name + suffix)
        if sibling.exists():
            sibling.unlink()


@pytest.mark.parametrize(
    "path",
    [
        "./runs/claude-provider/other-ledger.sqlite3",
        "runs/other/call-ledger.sqlite3",
        "runs/call-ledger.sqlite3",
        "Runs/claude-provider/call-ledger.sqlite3",
        "runs/claude-provider/Call-Ledger.sqlite3",
        "runs/claude-provider/call-ledger.sqlite3.",
        "runs/claude-provider/call-ledger.sqlite3 ",
        "runs/claude-provider/../claude-provider/call-ledger.sqlite3",
    ],
)
def test_a_ledger_at_another_path_cannot_open_a_window_for_the_decision(
    project_tmp: Path, path: str
) -> None:
    try:
        store = ledger_at(project_tmp, path=path)
    except Exception:  # the settings or the path check refused the spelling outright
        return

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 0)
    assert reservation_count(store) == 0 and arm_rows(store) == 0
    with contextlib.suppress(ClaudeLedgerError):  # a path the ledger itself cannot keep stable
        assert store.arm_window_status("412") is None


def test_a_second_ledger_path_does_not_grant_a_second_window(project_tmp: Path) -> None:
    # The Sonnet probe of the first review: 40 calls on the default ledger, then another path.
    first = ledger_at(project_tmp)
    for index in range(3):
        reserve(first, index, admission(ceiling=3))
    other = ledger_at(project_tmp, path="./runs/claude-provider/other-ledger.sqlite3")

    with pytest.raises(ClaudeLedgerError):
        reserve(other, 3, admission(ceiling=3))
    assert reservation_count(other) == 0 and window_used(first) == 3


@pytest.mark.parametrize(
    ("path", "pinned"),
    [
        ("runs/claude-provider/call-ledger.sqlite3", True),
        ("./runs/claude-provider/call-ledger.sqlite3", True),
        ("runs//claude-provider/./call-ledger.sqlite3", True),
        ("runs\\claude-provider\\call-ledger.sqlite3", True),
        ("runs/claude-provider/call-ledger.sqlite3/", True),
        ("RUNS/claude-provider/call-ledger.sqlite3", False),
        ("runs/claude-provider/call-ledger.sqlite3.", False),
        ("runs/claude-provider/call-ledger.sqlite3:stream", False),
        ("runs/claude-provider/other.sqlite3", False),
        ("", False),
    ],
)
def test_only_the_registered_ledger_path_is_the_pinned_one(path: str, pinned: bool) -> None:
    assert arm_ledger_path_pinned("412", path) is pinned


def test_an_unregistered_decision_pins_no_ledger() -> None:
    assert not arm_ledger_path_pinned("413", PINNED)
    assert not arm_ledger_path_pinned("", PINNED)
    assert not arm_ledger_path_pinned("412", None)  # type: ignore[arg-type]


def test_a_redirected_ledger_directory_is_refused(project_tmp: Path) -> None:
    # The path string is the pinned one, but the directory is a link elsewhere: another file,
    # hence another window. The ledger must be the pinned path under the root, link-free.
    target = project_tmp / "runs" / "elsewhere"
    target.mkdir(parents=True)
    link = project_tmp / "runs" / "claude-provider"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        # Windows without the symlink privilege: a junction redirects a directory the same way.
        junction = (
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True,
                check=False,
            )
            if sys.platform == "win32"
            else None
        )
        if junction is None or junction.returncode != 0:
            pytest.skip("this host cannot create a directory link")
    try:
        store = ledger_at(project_tmp)
    except Exception:  # the project path check may refuse the link first; both are refusals
        return

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 0)
    assert not (target / "call-ledger.sqlite3").exists() or arm_rows(store) == 0


def test_the_file_really_opened_must_be_the_pinned_path_under_the_root(project_tmp: Path) -> None:
    # Defence in depth behind the path checks of the project: even with the settings string
    # pinned, a ledger whose resolved file is anywhere else (a link target) admits nothing.
    store = ledger_at(project_tmp)
    pinned = store._path
    store._require_pinned_ledger(admission())

    store._path = project_tmp / "runs" / "elsewhere" / "call-ledger.sqlite3"
    with pytest.raises(ClaudeLedgerError):
        store._require_pinned_ledger(admission())
    store._path = pinned
    store._require_pinned_ledger(admission())


def test_the_witness_records_every_admission_beside_the_ledger(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    assert not witness_of(store).exists()
    for index in range(3):
        reserve(store, index)
        record = json.loads(witness_of(store).read_text(encoding="utf-8"))
        assert record == {
            "authorizing_decision": "412",
            "arm_id": "arm-one",
            "ledger_instance_id": store._instance_id,
            "admitted": index + 1,
        }
    assert witness_of(store).parent == store._path.parent


def test_a_refused_admission_does_not_move_the_witness(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    arm = admission(ceiling=1)
    reserve(store, 0, arm)
    before = witness_of(store).read_text(encoding="utf-8")

    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 1, arm)
    assert witness_of(store).read_text(encoding="utf-8") == before


def test_a_deleted_ledger_does_not_reopen_a_spent_window(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    arm = admission(ceiling=3)
    for index in range(3):
        reserve(store, index, arm)
    wipe(store._path)

    fresh = ledger_at(project_tmp)

    assert fresh.arm_window_status("412") is None
    with pytest.raises(ClaudeLedgerError):
        reserve(fresh, 3, arm)
    assert reservation_count(fresh) == 0 and arm_rows(fresh) == 0


def test_an_older_copy_restored_over_the_ledger_is_refused(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    arm = admission(ceiling=5)
    reserve(store, 0, arm)
    reserve(store, 1, arm)
    backup = project_tmp / "ledger-backup.sqlite3"
    shutil.copyfile(store._path, backup)
    for index in range(2, 5):
        reserve(store, index, arm)
    wipe(store._path)
    shutil.copyfile(backup, store._path)

    restored = ledger_at(project_tmp)

    assert window_used(restored) == 2  # the old file is internally consistent...
    with pytest.raises(ClaudeLedgerError):  # ...but behind the witness, so no call is admitted
        reserve(restored, 5, arm)
    assert reservation_count(restored) == 2


def test_a_missing_witness_is_rebuilt_from_the_ledger_which_stays_the_authority(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)
    arm = admission(ceiling=3)
    reserve(store, 0, arm)
    witness_of(store).unlink()

    reserve(store, 1, arm)

    assert json.loads(witness_of(store).read_text(encoding="utf-8"))["admitted"] == 2
    assert window_used(store) == 2


def test_deleting_the_ledger_and_its_witness_together_is_the_named_residual(
    project_tmp: Path,
) -> None:
    # What code cannot see: both files gone looks like a first use. Named in the task report and
    # the note; the day and USD caps live in the same ledger and reset with it.
    store = ledger_at(project_tmp)
    arm = admission(ceiling=1)
    reserve(store, 0, arm)
    witness = witness_of(store)
    wipe(store._path)
    witness.unlink()

    reserve(ledger_at(project_tmp), 1, arm)


@pytest.mark.parametrize(
    "content",
    [
        "",
        "{",
        "[]",
        '{"authorizing_decision": "412"}',
        '{"authorizing_decision": "412", "arm_id": "arm-one", "ledger_instance_id": "x", '
        '"admitted": 1, "extra": 1}',
        '{"authorizing_decision": "413", "arm_id": "arm-one", "ledger_instance_id": "{id}", '
        '"admitted": 1}',
        '{"authorizing_decision": "412", "arm_id": "other-arm", "ledger_instance_id": "{id}", '
        '"admitted": 1}',
        '{"authorizing_decision": "412", "arm_id": "arm-one", "ledger_instance_id": "other", '
        '"admitted": 1}',
        '{"authorizing_decision": "412", "arm_id": "arm-one", "ledger_instance_id": "{id}", '
        '"admitted": true}',
        '{"authorizing_decision": "412", "arm_id": "arm-one", "ledger_instance_id": "{id}", '
        '"admitted": "1"}',
        '{"authorizing_decision": "412", "arm_id": "arm-one", "ledger_instance_id": "{id}", '
        '"admitted": 2}',
    ],
)
def test_a_tampered_or_ahead_witness_refuses_the_next_call(project_tmp: Path, content: str) -> None:
    store = ledger_at(project_tmp)
    reserve(store, 0)
    witness_of(store).write_text(content.replace("{id}", str(store._instance_id)), encoding="utf-8")

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 1)
    assert reservation_count(store) == 1


def test_a_witness_larger_than_ours_is_refused_before_it_is_read(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    reserve(store, 0)
    witness_of(store).write_text(" " * 5000, encoding="utf-8")

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 1)
    assert reservation_count(store) == 1


def test_a_witness_that_cannot_be_read_or_written_refuses_the_call(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    witness_of(store).mkdir()

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 0)
    assert reservation_count(store) == 0 and arm_rows(store) == 0


def test_a_witness_that_cannot_be_written_rolls_the_reservation_back(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ledger_at(project_tmp)

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise OSError("read-only")

    monkeypatch.setattr("image_correction.claude_call_ledger.os.replace", refuse)

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 0)
    assert reservation_count(store) == 0 and arm_rows(store) == 0


# ----------------------------------------------------------------------------- concurrency


def test_concurrent_admission_at_the_last_slot_admits_exactly_one(project_tmp: Path) -> None:
    arm = admission(ceiling=3)
    seed = ledger_at(project_tmp)
    reserve(seed, 0, arm)
    reserve(seed, 1, arm)
    ledgers = [ledger_at(project_tmp) for _ in range(6)]

    def attempt(index: int) -> str:
        try:
            reserve(ledgers[index], 100 + index, arm)
        except ClaudeArmWindowExhaustedError:
            return "window"
        return "admitted"

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(attempt, range(6)))

    assert sorted(results) == ["admitted"] + ["window"] * 5
    assert window_used(seed) == 3
    assert reservation_count(seed) == 3 and arm_rows(seed) == 3


def test_concurrent_first_use_opens_one_window(project_tmp: Path) -> None:
    arm = admission(ceiling=4)
    ledger_at(project_tmp)
    ledgers = [ledger_at(project_tmp) for _ in range(8)]

    def attempt(index: int) -> bool:
        try:
            reserve(ledgers[index], index, arm)
        except ClaudeArmWindowExhaustedError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        admitted = sum(pool.map(attempt, range(8)))

    assert admitted == 4
    with closing(sqlite3.connect(ledgers[0]._path)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM claude_arm_windows").fetchone()[0] == 1


# ----------------------------------------------------------------------------- property


@hypothesis_settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    ceiling=st.integers(min_value=1, max_value=6),
    plan=st.lists(st.sampled_from(["keep", "cancel", "fail"]), min_size=1, max_size=14),
)
def test_admissions_never_exceed_the_ceiling_whatever_the_settlement_order(
    project_tmp: Path, ceiling: int, plan: list[str]
) -> None:
    # Invariant: the charged calls are admissions minus cancelled slots and never pass the ceiling.
    root = project_tmp / f"prop-{next(EXAMPLE)}"
    store = ledger_at(root)
    arm = admission(ceiling=ceiling)
    charged = 0
    for index, action in enumerate(plan):
        try:
            slot = reserve(store, index, arm)
        except ClaudeArmWindowExhaustedError:
            assert charged == ceiling
            continue
        charged += 1
        if action == "cancel":
            settle(store, slot, "cancelled")
            charged -= 1
        elif action == "fail":
            settle(store, slot, "api_error")
        assert charged <= ceiling
        status = store.arm_window_status("412")
        assert status is not None and status.used == charged

"""The decision-412 arm window in the real Claude call ledger (R3-HAIKU-ARM).

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), classes 1 (the
ceiling), 2 (the window identity), 3 (concurrency) and 4 (clock). CPU only: the ledger is the real
SQLite ledger under the test's project directory, no client or network is involved.

Fail-closed invariant under test: no reservation of role ``merged_vlm_primary`` exists unless, in
the same ``BEGIN IMMEDIATE`` transaction, the ledger found the decision's window bound to this
arm id and counted fewer than the window's limit of non-cancelled arm calls. The limit is the
profile's (decisions 315, 457): an integer, or ``None`` for no limit, and every call is counted
either way; a change of an open window keeps its id and count and is appended to the history.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import shutil
import sqlite3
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


LIMITS_SHA: Final = hashlib.sha256(b"limits").hexdigest()
MANIFEST_SHA: Final = hashlib.sha256(b"manifest").hexdigest()
# The tests' ledger path (``configs/claude-vlm.example.yaml``) and the roles a window may grant.
LEDGER_PATH: Final = "runs/claude-provider/call-ledger.sqlite3"
ALL_ARM_ROLES: Final = ("merged_vlm_primary", "verification_primary", "concept_select_primary")


def admission(
    arm_id: str = "arm-one",
    ceiling: int | None = 60,
    decision: str = "412",
    *,
    limits_sha: str = LIMITS_SHA,
    manifest_sha: str = MANIFEST_SHA,
    ledger_path: str = LEDGER_PATH,
    granted_roles: tuple[str, ...] = ALL_ARM_ROLES,
) -> Any:
    return ClaudeArmAdmission(
        decision, arm_id, ceiling, limits_sha, manifest_sha, ledger_path, granted_roles
    )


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


def window_remaining(store: ClaudeCallLedger) -> int | None:
    return window(store).remaining


def window_arm_id(store: ClaudeCallLedger) -> str:
    return window(store).arm_id


def arm_rows(store: ClaudeCallLedger) -> int:
    with closing(sqlite3.connect(store._path)) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM claude_arm_calls").fetchone()[0])


# ----------------------------------------------------------------------------- the ceiling


def test_no_source_table_grants_or_caps_a_window() -> None:
    # Decisions 315, 457: the windows and their numbers are profile values, not a source table.
    import image_correction.claude_settings as claude_settings

    for name in (
        "AUTHORIZED_ARM_WINDOWS",
        "AUTHORIZED_ARM_CEILINGS",
        "ARM_ROLE_WINDOWS",
        "ArmAuthorization",
        "arm_ledger_path_pinned",
    ):
        assert not hasattr(claude_settings, name)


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


def test_a_changed_limit_keeps_the_window_and_its_count_and_is_appended_to_the_history(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)
    for index in range(7):
        reserve(store, index, admission("arm-one", 7))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 7, admission("arm-one", 7))

    raised = admission("arm-one", 9, limits_sha=hashlib.sha256(b"raised").hexdigest())
    reserve(store, 7, raised)

    assert store.arm_window_status("412") == ArmWindowStatus("412", "arm-one", 9, 8)
    assert [
        (row["event"], row["limit"], row["previous"]) for row in store.arm_limit_history("412")
    ] == [
        ("opened", "7", None),
        ("changed", "9", "7"),
    ]
    changed = store.arm_limit_history("412")[1]
    assert changed["used_calls"] == 7
    assert changed["profile_limits_sha256"] == raised.limits_sha256
    assert changed["manifest_sha256"] == MANIFEST_SHA
    assert reservation_count(store) == 8 and arm_rows(store) == 8


def test_a_lowered_limit_below_the_count_refuses_the_next_call_and_changes_no_count(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)
    for index in range(5):
        reserve(store, index, admission("arm-one", 10))

    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 5, admission("arm-one", 3))

    # The refusal rolled back with its transaction: nothing was admitted and the count is intact.
    assert window_used(store) == 5 and reservation_count(store) == 5


def test_a_changed_limit_cannot_change_the_window_identity(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    reserve(store, 0, admission("arm-one", 5))

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 1, admission("arm-two", 9))

    assert reservation_count(store) == 1 and len(store.arm_limit_history("412")) == 1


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


@pytest.mark.parametrize(
    "decision", ["", "412 ", "decision-412", "٤١٢", "1234567", "-1", "4.1", None, 412]
)
def test_a_malformed_decision_has_no_admission(decision: Any) -> None:
    with pytest.raises(ClaudeLedgerError):
        admission(decision=decision)


@pytest.mark.parametrize("decision", ["1", "411", "413", "0412", "999999"])
def test_any_well_formed_decision_number_is_a_window_label(decision: str) -> None:
    # The grant is the profile's, not a source registry: the label only has to be well formed.
    assert admission(decision=decision).authorizing_decision == decision


@pytest.mark.parametrize(
    "ceiling", [0, -1, True, False, 1.0, 60.5, "60", "unlimited", "none", float("nan"), [60]]
)
def test_a_ceiling_that_is_not_an_integer_of_at_least_one_or_null_has_no_admission(
    ceiling: Any,
) -> None:
    # Zero is never "unlimited": it is refused, so no call can be admitted under it.
    with pytest.raises(ClaudeLedgerError):
        admission(ceiling=ceiling)


@pytest.mark.parametrize("ceiling", [1, 60, 61, 1000, 10**12, None])
def test_a_ceiling_is_a_positive_integer_or_an_explicit_null(ceiling: int | None) -> None:
    assert admission(ceiling=ceiling).ceiling == ceiling


@pytest.mark.parametrize("digest", ["", "x" * 64, "A" * 64, "a" * 63, None, 7])
def test_the_limit_table_and_manifest_digests_are_required(digest: Any) -> None:
    with pytest.raises(ClaudeLedgerError):
        admission(limits_sha=digest)
    with pytest.raises(ClaudeLedgerError):
        admission(manifest_sha=digest)


@pytest.mark.parametrize(
    "arm_id", ["", "ab", "A" * 8, "arm one", "../x", "arm\x00id", "a" * 65, "arm/id", None, 7]
)
def test_a_malformed_arm_id_has_no_admission(arm_id: Any) -> None:
    with pytest.raises(ClaudeLedgerError):
        admission(arm_id=arm_id)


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


# One window, one ledger file (decisions 315, 457). The ledger path is the profile's
# ``claude.ledger.path`` and no source registry pins it any more: the window is the file's, and a
# deleted, replaced or rolled-back ledger is still refused by the witness instead of opening a fresh
# window. Residual (named in the task report): a profile that names another ledger path opens a
# window of its own, which only the run report and the history of the original file can show.


def witness_of(store: ClaudeCallLedger) -> Path:
    return store._arm_witness_path("412")


def wipe(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        sibling = path.with_name(path.name + suffix)
        if sibling.exists():
            sibling.unlink()


OTHER_LEDGER: Final = "runs/claude-provider/other-ledger.sqlite3"


def test_a_second_ledger_file_cannot_open_a_fresh_window_for_a_decision_already_counted(
    project_tmp: Path,
) -> None:
    # Fix round 1, item 1: the pin on the ledger path is gone, so the window is bound to its
    # ledger file another way. A profile naming a second file beside the first (finite limit 3
    # spent there) opens no window: the first file's witness for the decision refuses it.
    first = ledger_at(project_tmp)
    for index in range(3):
        reserve(first, index, admission(ceiling=3))
    other = ledger_at(project_tmp, path=f"./{OTHER_LEDGER}")

    with pytest.raises(ClaudeLedgerError):
        reserve(other, 3, admission(ceiling=3, ledger_path=OTHER_LEDGER))

    assert reservation_count(other) == 0 and other.arm_window_status("412") is None
    assert window_used(first) == 3
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(first, 4, admission(ceiling=3))


def test_the_foreign_witness_guard_still_lets_the_first_ledger_keep_its_own_witness(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)
    reserve(store, 0)
    # Reopening the same file (a restart) finds only its own witness beside it.
    reserve(ledger_at(project_tmp), 1)

    assert window_used(store) == 2


def test_a_different_decision_may_open_its_window_in_the_other_file(project_tmp: Path) -> None:
    first = ledger_at(project_tmp)
    reserve(first, 0)
    other = ledger_at(project_tmp, path=f"./{OTHER_LEDGER}")

    reserve(other, 1, admission(decision="413", arm_id="arm-413", ledger_path=OTHER_LEDGER))

    assert other.arm_window_status("413") is not None


def test_an_admission_for_another_ledger_path_than_the_ledgers_own_is_refused(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)

    with pytest.raises(ClaudeLedgerError):
        reserve(store, 0, admission(ledger_path=OTHER_LEDGER))

    assert reservation_count(store) == 0


def test_a_ledger_file_opened_under_another_profile_path_is_refused(project_tmp: Path) -> None:
    # The ledger stores the profile path it was created for (beside the budget hash).
    first = ledger_at(project_tmp)
    reserve(first, 0)
    copy = project_tmp / "runs/claude-provider/copied-ledger.sqlite3"
    shutil.copyfile(first._path, copy)

    with pytest.raises(ClaudeLedgerError):
        ledger_at(project_tmp, path=f"./{OTHER_LEDGER.replace('other', 'copied')}")


def test_a_ledger_written_before_the_path_pin_adopts_its_path_on_first_open(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)
    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute("DELETE FROM claude_ledger_meta WHERE key='ledger_path'")
        connection.commit()

    reopened = ledger_at(project_tmp)

    with closing(sqlite3.connect(reopened._path)) as connection:
        assert connection.execute(
            "SELECT value FROM claude_ledger_meta WHERE key='ledger_path'"
        ).fetchall() == [(LEDGER_PATH,)]


def test_the_day_cap_and_the_lifetime_budget_are_per_ledger_file_by_design(
    project_tmp: Path,
) -> None:
    # Documented residual (fix round 1, item 1): the rolling day count and the lifetime evaluation
    # budget are kept in one ledger file. A second file starts its own counts; only the arm window
    # (the decision's grant) is guarded across files. The per-key cap is planned across hosts.
    first = ledger_at(project_tmp)
    tight = escalation_budget(
        max_calls_per_job=2, max_calls_per_day=2, max_calls_per_key_per_day=2, max_api_errors=100
    )
    for index in range(2):
        reserve(first, index, budget=tight)
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(first, 2, budget=tight)

    other = ledger_at(project_tmp, path=f"./{OTHER_LEDGER}")
    plain = other.reserve_escalation(
        "plain-call:0",
        hashlib.sha256(b"plain-call:0").hexdigest(),
        "planner",
        "job-plain",
        tight,
        USD_CALL,
    )

    assert plain.call_id == "plain-call:0"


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


def test_deleting_only_the_witness_lets_a_second_ledger_open_the_window_the_named_residual(
    project_tmp: Path,
) -> None:
    # Fix round 2, item 3 (the reviewer's WITNESS-DELETED probe). The foreign-witness guard needs
    # the first file's witness; with it deleted, a second ledger file beside the first opens a
    # fresh window for the same decision, and the second file's own rows cannot show the first
    # window, so no in-ledger check closes this (the ledger docstrings say so). A v2 manifest
    # binds the ledger file; the four v1 windows have no other guard. The first file keeps its
    # own count, so the history of both files shows the second window.
    first = ledger_at(project_tmp)
    arm = admission(ceiling=3)
    for index in range(3):
        reserve(first, index, arm)
    witness_of(first).unlink()
    other = ledger_at(project_tmp, path=f"./{OTHER_LEDGER}")

    reserve(other, 3, admission(ceiling=3, ledger_path=OTHER_LEDGER))

    assert window_used(first) == 3 and window_used(other) == 1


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


# ----------------------------------------------------------------------------- role grants


def reserve_role(store: ClaudeCallLedger, role: str, arm: Any, name: str = "grant-call") -> Any:
    return store.reserve_escalation(
        f"{name}:0",
        hashlib.sha256(name.encode()).hexdigest(),
        role,  # type: ignore[arg-type]
        f"job-{name}",
        WIDE,
        USD_CALL,
        arm=arm,
    )


@pytest.mark.parametrize("role", ["verification_primary", "concept_select_primary"])
def test_the_ledger_refuses_a_role_the_window_does_not_grant(project_tmp: Path, role: str) -> None:
    # Fix round 1, item 4: the grant is the profile's ``granted_roles`` carried by the admission;
    # a window that grants only the merged call books nothing for another arm role.
    store = ledger_at(project_tmp)
    arm = admission(granted_roles=("merged_vlm_primary",))

    with pytest.raises(ClaudeLedgerError):
        reserve_role(store, role, arm)

    assert reservation_count(store) == 0 and store.arm_window_status("412") is None
    assert reserve_role(store, "merged_vlm_primary", arm, "granted-call").role == (
        "merged_vlm_primary"
    )


def test_each_granted_role_books_the_window(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    for index, role in enumerate(ALL_ARM_ROLES):
        reserve_role(store, role, admission(), f"each-{index}")

    assert window_used(store) == 3


@pytest.mark.parametrize(
    "roles",
    [(), ("merged_vlm_primary", "merged_vlm_primary"), ("planner",), ["merged_vlm_primary"], None],
    ids=repr,
)
def test_an_admission_needs_a_closed_unique_tuple_of_arm_roles(roles: Any) -> None:
    with pytest.raises(ClaudeLedgerError):
        admission(granted_roles=roles)


@pytest.mark.parametrize(
    "path", ["", "./runs/x.sqlite3", "runs//x.sqlite3", "runs\\x.sqlite3", None]
)
def test_an_admission_needs_the_normalized_ledger_path(path: Any) -> None:
    with pytest.raises(ClaudeLedgerError):
        admission(ledger_path=path)


# ----------------------------------------------------------------------------- caps at admission


def test_the_per_key_day_cap_is_enforced_at_admission_against_this_hosts_own_rows(
    project_tmp: Path,
) -> None:
    # Fix round 1, item 7: a host ledger sees only its own rows, so its count can never exceed the
    # key's cap; a budget that was not validated (the model copy skips the validator) is refused.
    store = ledger_at(project_tmp)
    low_key = WIDE.model_copy(update={"max_calls_per_key_per_day": 2})
    reserve(store, 0, budget=low_key)
    reserve(store, 1, budget=low_key)

    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, 2, budget=low_key)

    assert reservation_count(store) == 2
    reserve(store, 2, budget=WIDE.model_copy(update={"max_calls_per_key_per_day": None}))


@pytest.mark.parametrize("ceiling", [2**63, 2**70, 10**30])
def test_a_window_limit_above_the_storage_bound_has_no_admission(ceiling: int) -> None:
    # Fix round 1, item 6: the SQLite INTEGER maximum is the protocol-bound upper limit of a limit,
    # so an oversized value is a typed refusal and never a raw OverflowError.
    with pytest.raises(ClaudeLedgerError):
        admission(ceiling=ceiling)


def test_a_window_limit_at_the_storage_bound_books_and_counts(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)

    reserve(store, 0, admission(ceiling=2**63 - 1))

    status = store.arm_window_status("412")
    assert status is not None and (status.ceiling, status.used) == (2**63 - 1, 1)

"""CPU tests for durable, role-scoped Gemini call accounting."""

from __future__ import annotations

import asyncio
import hashlib
import multiprocessing
import os
import sqlite3
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from image_correction.commit_identity import commit_token_table_statements
from image_correction.gemini_call_ledger import (
    GEMINI_CALL_LIMIT_STORAGE_BOUND,
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallReservation,
    GeminiCallRole,
)
from tests.sqlite_support import TEST_SQLITE_POLICY

# Test-only: the limits the ledger tests configure (formerly the source constants 5 and 6).
IMAGE_EDIT_LIMIT = 5
PLANNER_LIMIT = 6


@pytest.mark.asyncio
async def test_ledger_thread_mutation_drains_before_repeated_cancellation(
    project_root,
    project_tmp,
    monkeypatch,
) -> None:
    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "gemini-cancel.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "cancelled-settlement")
    assert await ledger.claim_transport_attempt(reservation)
    started = threading.Event()
    release = threading.Event()
    original = ledger._settle_sync

    def delayed_settle(*args):  # type: ignore[no-untyped-def]
        started.set()
        assert release.wait(timeout=1.0)
        original(*args)

    monkeypatch.setattr(ledger, "_settle_sync", delayed_settle)
    task = asyncio.create_task(ledger.settle(reservation, "cancelled"))
    assert await asyncio.to_thread(started.wait, 1.0)
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0.02)
    assert not task.done()

    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    replay = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "cancelled-settlement")
    assert replay.state == "cancelled"


def _cold_start_reserve_worker(
    project_root: str,
    ledger_path: str,
    logical_call_id: str,
    queue: multiprocessing.queues.Queue,
    role: str = "image_edit",
    start_barrier: Any | None = None,
) -> None:
    """Spawn-safe child entry point used on Windows and Linux."""

    async def reserve() -> str:
        if start_barrier is not None:
            start_barrier.wait(timeout=10)
        ledger = GeminiCallLedger(
            project_root,
            ledger_path,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
        try:
            await ledger.reserve(GeminiCallRole(role), logical_call_id)
        except GeminiBudgetExhaustedError:
            return "exhausted"
        return "reserved"

    try:
        queue.put(asyncio.run(reserve()))
    except BaseException as error:
        frames = traceback.extract_tb(error.__traceback__)
        origin = next(
            (
                frame
                for frame in reversed(frames)
                if Path(frame.filename).name == "gemini_call_ledger.py"
            ),
            frames[-1] if frames else None,
        )
        queue.put(
            f"error:{type(error).__name__}:{str(error)[:200]}:{origin.name}:{origin.lineno}"
            if origin is not None
            else f"error:{type(error).__name__}"
        )


def _claim_then_crash_worker(project_root: str, ledger_path: str, logical_call_id: str) -> None:
    """Exit after the durable dispatch claim, as a process crash would."""

    async def claim() -> None:
        ledger = GeminiCallLedger(
            project_root,
            ledger_path,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
        reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, logical_call_id)
        assert await ledger.claim_transport_attempt(reservation)

    asyncio.run(claim())
    os._exit(0)


def _seed_legacy_three_planner_four_image_calls(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE gemini_call_reservations ("
            "role TEXT NOT NULL, logical_call_sha256 TEXT NOT NULL, "
            "sequence_number INTEGER NOT NULL, state TEXT NOT NULL, "
            "PRIMARY KEY (role, logical_call_sha256), UNIQUE (role, sequence_number))"
        )
        connection.execute(
            "CREATE TABLE gemini_call_ledger_meta (schema_version INTEGER PRIMARY KEY)"
        )
        connection.execute("INSERT INTO gemini_call_ledger_meta VALUES (1)")
        for role, count, state in (
            (GeminiCallRole.PLANNER, 3, "failed"),
            (GeminiCallRole.IMAGE_EDIT, 4, "completed"),
        ):
            connection.executemany(
                "INSERT INTO gemini_call_reservations VALUES (?, ?, ?, ?)",
                (
                    (
                        role.value,
                        hashlib.sha256(f"legacy-{role.value}-{index}".encode()).hexdigest(),
                        index,
                        state,
                    )
                    for index in range(1, count + 1)
                ),
            )


def test_role_limits_are_required_keywords_without_source_defaults(
    project_root, project_tmp
) -> None:
    """Decision 314(1): the image-edit and planner limits are the caller's configured values."""

    with pytest.raises(TypeError, match="image_edit_limit"):
        GeminiCallLedger(  # type: ignore[call-arg]
            project_root,
            project_tmp / "missing.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    with pytest.raises(TypeError, match="planner_limit"):
        GeminiCallLedger(  # type: ignore[call-arg]
            project_root,
            project_tmp / "missing.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            busy_timeout_ms=5_000,
        )


@pytest.mark.parametrize("role_keyword", ["image_edit_limit", "planner_limit"])
@pytest.mark.parametrize("value", [0, -1, GEMINI_CALL_LIMIT_STORAGE_BOUND + 1, True, 5.0, "5"])
def test_role_limits_refuse_invalid_values(project_root, project_tmp, role_keyword, value) -> None:
    limits: dict[str, Any] = {"image_edit_limit": 5, "planner_limit": 6}
    limits[role_keyword] = value
    with pytest.raises(
        ValueError, match=f"limit must be between one and {GEMINI_CALL_LIMIT_STORAGE_BOUND}"
    ):
        GeminiCallLedger(
            project_root,
            project_tmp / "invalid.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            busy_timeout_ms=5_000,
            **limits,
        )


@pytest.mark.asyncio
async def test_limits_above_the_former_source_ceilings_are_honoured(
    project_root, project_tmp
) -> None:
    """Non-default override: 40 image-edit, 20 planner and 60 diagnostic calls were refused."""

    path = project_tmp / "raised.sqlite3"
    ledger = GeminiCallLedger(
        project_root,
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=40,
        planner_limit=20,
        diagnostic_limit=60,
        reference_evidence_limit=9,
        busy_timeout_ms=5_000,
    )
    assert [ledger.limit_for(role) for role in GeminiCallRole if role.value != "generation"] == [
        40,
        20,
        60,
        9,
    ]
    for index in range(7):
        await ledger.reserve(GeminiCallRole.IMAGE_EDIT, f"image-{index}")
    for index in range(9):
        await ledger.reserve(GeminiCallRole.REFERENCE_EVIDENCE, f"reference-{index}")
    with pytest.raises(GeminiBudgetExhaustedError):
        await ledger.reserve(GeminiCallRole.REFERENCE_EVIDENCE, "reference-over")


@pytest.mark.asyncio
async def test_limits_up_to_the_storage_bound_are_accepted(project_root, project_tmp) -> None:
    """F1: no policy ceiling; 5000 and the signed 64-bit maximum bind and admit calls."""

    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "wide.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5_000,
        planner_limit=GEMINI_CALL_LIMIT_STORAGE_BOUND,
        busy_timeout_ms=5_000,
    )
    assert ledger.limit_for(GeminiCallRole.IMAGE_EDIT) == 5_000
    assert ledger.limit_for(GeminiCallRole.PLANNER) == GEMINI_CALL_LIMIT_STORAGE_BOUND
    for role, key in ((GeminiCallRole.IMAGE_EDIT, "edit"), (GeminiCallRole.PLANNER, "plan")):
        reservation = await ledger.reserve(role, key)
        assert await ledger.claim_transport_attempt(reservation)


@pytest.mark.asyncio
async def test_a_role_without_a_limit_is_refused(project_root, project_tmp) -> None:
    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "no-edit.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=None,
        planner_limit=None,
        generation_limit=2,
        busy_timeout_ms=5_000,
    )
    for role in (GeminiCallRole.IMAGE_EDIT, GeminiCallRole.PLANNER):
        with pytest.raises(GeminiCallLedgerError, match="no configured limit"):
            await ledger.reserve(role, "call")
    await ledger.reserve(GeminiCallRole.GENERATION, "generation")


@pytest.mark.asyncio
async def test_inactive_planner_history_is_unbounded_but_never_reusable(
    project_root, project_tmp
) -> None:
    """With the fallback off, any recorded planner count reopens; a lowered limit still refuses."""

    path = project_tmp / "history.sqlite3"
    ledger = GeminiCallLedger(
        project_root,
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=14,
        busy_timeout_ms=5_000,
    )
    for index in range(14):
        await ledger.reserve(GeminiCallRole.PLANNER, f"planner-{index}")
    with pytest.raises(GeminiBudgetExhaustedError):
        GeminiCallLedger(
            project_root,
            path,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    inactive = GeminiCallLedger(
        project_root,
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        allow_inactive_planner_history=True,
        busy_timeout_ms=5_000,
    )
    assert await inactive.used(GeminiCallRole.PLANNER) == 14
    with pytest.raises(GeminiBudgetExhaustedError):
        await inactive.reserve(GeminiCallRole.PLANNER, "planner-over")


@pytest.mark.asyncio
async def test_ledger_has_separate_durable_hard_role_ceilings(project_root, project_tmp) -> None:
    path = project_tmp / "gemini-call-ledger.sqlite3"
    ledger = GeminiCallLedger(
        project_root,
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )

    for index in range(IMAGE_EDIT_LIMIT):
        await ledger.reserve(GeminiCallRole.IMAGE_EDIT, f"image-logical-call-{index}")
    for index in range(PLANNER_LIMIT):
        await ledger.reserve(GeminiCallRole.PLANNER, f"planner-logical-call-{index}")

    with pytest.raises(GeminiBudgetExhaustedError):
        await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "image-over-limit")
    with pytest.raises(GeminiBudgetExhaustedError):
        await ledger.reserve(GeminiCallRole.PLANNER, "planner-over-limit")

    restarted = GeminiCallLedger(
        project_root,
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    assert await restarted.used(GeminiCallRole.IMAGE_EDIT) == IMAGE_EDIT_LIMIT
    assert await restarted.used(GeminiCallRole.PLANNER) == PLANNER_LIMIT
    raw = path.read_bytes()
    assert b"image-logical-call" not in raw
    assert b"planner-logical-call" not in raw


@pytest.mark.asyncio
async def test_explicit_eleven_planner_limit_preserves_nine_call_history_and_image_cap(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-sprint5-two-extra.sqlite3"
    initial = GeminiCallLedger(
        project_root,
        path,
        planner_limit=9,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    for index in range(1, 10):
        reservation = await initial.reserve(GeminiCallRole.PLANNER, f"sprint5-planner-{index}")
        assert reservation.sequence_number == index
    for index in range(1, 5):
        await initial.reserve(GeminiCallRole.IMAGE_EDIT, f"sprint5-image-{index}")
    with closing(sqlite3.connect(path)) as connection, connection:
        original_planner_rows = connection.execute(
            "SELECT logical_call_sha256, sequence_number, state, attempt_count "
            "FROM gemini_call_reservations WHERE role = 'planner' "
            "ORDER BY sequence_number"
        ).fetchall()
    with pytest.raises(GeminiBudgetExhaustedError):
        await initial.reserve(GeminiCallRole.PLANNER, "sprint5-planner-10")

    extended = GeminiCallLedger(
        project_root,
        path,
        planner_limit=11,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    old = await extended.reserve(GeminiCallRole.PLANNER, "sprint5-planner-9")
    assert not old.created and old.sequence_number == 9
    for index in range(10, 12):
        reservation = await extended.reserve(GeminiCallRole.PLANNER, f"sprint5-planner-{index}")
        assert reservation.created and reservation.sequence_number == index
        replay = await extended.reserve(GeminiCallRole.PLANNER, f"sprint5-planner-{index}")
        assert not replay.created and replay.sequence_number == index
        assert await extended.claim_transport_attempt(reservation)
        assert not await extended.claim_transport_attempt(replay)
    with pytest.raises(GeminiBudgetExhaustedError):
        await extended.reserve(GeminiCallRole.PLANNER, "sprint5-planner-12")
    fifth_image = await extended.reserve(GeminiCallRole.IMAGE_EDIT, "sprint5-image-5")
    assert fifth_image.sequence_number == 5
    with pytest.raises(GeminiBudgetExhaustedError):
        await extended.reserve(GeminiCallRole.IMAGE_EDIT, "sprint5-image-6")

    reopened = GeminiCallLedger(
        project_root,
        path,
        planner_limit=11,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    assert await reopened.used(GeminiCallRole.PLANNER) == 11
    assert await reopened.used(GeminiCallRole.IMAGE_EDIT) == 5
    with closing(sqlite3.connect(path)) as connection, connection:
        final_planner_rows = connection.execute(
            "SELECT logical_call_sha256, sequence_number, state, attempt_count "
            "FROM gemini_call_reservations WHERE role = 'planner' "
            "ORDER BY sequence_number"
        ).fetchall()
        new_attempts = connection.execute(
            "SELECT sequence_number, attempt_count FROM gemini_call_reservations "
            "WHERE role = 'planner' AND sequence_number >= 10 ORDER BY sequence_number"
        ).fetchall()
    assert final_planner_rows[:9] == original_planner_rows
    assert new_attempts == [(10, 1), (11, 1)]
    with pytest.raises(GeminiCallLedgerError, match="planner durable usage"):
        GeminiCallLedger(
            project_root,
            path,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    assert await reopened.used(GeminiCallRole.PLANNER) == 11


@pytest.mark.asyncio
async def test_two_extra_planner_slots_are_atomic_under_three_concurrent_reservations(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-sprint5-concurrent-extension.sqlite3"
    initial = GeminiCallLedger(
        project_root,
        path,
        planner_limit=9,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    for index in range(9):
        await initial.reserve(GeminiCallRole.PLANNER, f"existing-{index}")
    extended = GeminiCallLedger(
        project_root,
        path,
        planner_limit=11,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    outcomes = await asyncio.gather(
        *(extended.reserve(GeminiCallRole.PLANNER, f"concurrent-{index}") for index in range(3)),
        return_exceptions=True,
    )
    created = [item for item in outcomes if isinstance(item, GeminiCallReservation)]
    rejected = [item for item in outcomes if isinstance(item, GeminiBudgetExhaustedError)]
    assert len(created) == 2
    assert {item.sequence_number for item in created} == {10, 11}
    assert len(rejected) == 1
    assert await extended.used(GeminiCallRole.PLANNER) == 11


@pytest.mark.asyncio
async def test_one_approved_twelfth_planner_slot_preserves_eleven_call_history(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-sprint5-one-extra.sqlite3"
    initial = GeminiCallLedger(
        project_root,
        path,
        planner_limit=11,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    for index in range(1, 12):
        prior = await initial.reserve(GeminiCallRole.PLANNER, f"prior-planner-{index}")
        assert await initial.claim_transport_attempt(prior)
        await initial.settle(prior, "completed" if index in {8, 10, 11} else "failed")
    for index in range(1, 5):
        image = await initial.reserve(GeminiCallRole.IMAGE_EDIT, f"prior-image-{index}")
        assert await initial.claim_transport_attempt(image)
        await initial.settle(image, "completed")
    with closing(sqlite3.connect(path)) as connection, connection:
        old_rows = connection.execute(
            "SELECT logical_call_sha256, sequence_number, state, attempt_count "
            "FROM gemini_call_reservations WHERE role = 'planner' ORDER BY sequence_number"
        ).fetchall()

    extended = GeminiCallLedger(
        project_root,
        path,
        planner_limit=12,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    outcomes = await asyncio.gather(
        *(extended.reserve(GeminiCallRole.PLANNER, f"final-{index}") for index in range(2)),
        return_exceptions=True,
    )
    created = [item for item in outcomes if isinstance(item, GeminiCallReservation)]
    rejected = [item for item in outcomes if isinstance(item, GeminiBudgetExhaustedError)]
    assert len(created) == 1 and created[0].sequence_number == 12
    assert len(rejected) == 1
    twelfth = created[0]
    assert await extended.claim_transport_attempt(twelfth)
    winning_id = "final-0" if outcomes[0] is twelfth else "final-1"
    replay = await extended.reserve(GeminiCallRole.PLANNER, winning_id)
    assert not replay.created and replay.sequence_number == 12
    assert not await extended.claim_transport_attempt(replay)
    await extended.settle(twelfth, "completed")
    with pytest.raises(GeminiBudgetExhaustedError):
        await extended.reserve(GeminiCallRole.PLANNER, "thirteenth")
    reopened = GeminiCallLedger(
        project_root,
        path,
        planner_limit=12,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    assert await reopened.used(GeminiCallRole.PLANNER) == 12
    assert await reopened.used(GeminiCallRole.IMAGE_EDIT) == 4
    with closing(sqlite3.connect(path)) as connection, connection:
        final_rows = connection.execute(
            "SELECT logical_call_sha256, sequence_number, state, attempt_count "
            "FROM gemini_call_reservations WHERE role = 'planner' ORDER BY sequence_number"
        ).fetchall()
    assert final_rows[:11] == old_rows
    assert final_rows[11][1:] == (12, "completed", 1)
    with pytest.raises(GeminiCallLedgerError, match="planner durable usage"):
        GeminiCallLedger(
            project_root,
            path,
            planner_limit=11,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            busy_timeout_ms=5_000,
        )
    inactive = GeminiCallLedger(
        project_root,
        path,
        planner_limit=6,
        allow_inactive_planner_history=True,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    assert await inactive.used(GeminiCallRole.PLANNER) == 12
    with pytest.raises(GeminiBudgetExhaustedError):
        await inactive.reserve(GeminiCallRole.PLANNER, "unauthorized")


@pytest.mark.asyncio
async def test_inactive_planner_history_opens_but_cannot_dispatch_over_local_limit(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-inactive-history.sqlite3"
    extended = GeminiCallLedger(
        project_root,
        path,
        planner_limit=12,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    for index in range(1, 13):
        await extended.reserve(GeminiCallRole.PLANNER, f"history-{index}")
    twelfth = await extended.reserve(GeminiCallRole.PLANNER, "history-12")
    assert twelfth.sequence_number == 12 and twelfth.state == "reserved"

    with pytest.raises(GeminiCallLedgerError, match="planner durable usage"):
        GeminiCallLedger(
            project_root,
            path,
            planner_limit=6,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            busy_timeout_ms=5_000,
        )
    inactive = GeminiCallLedger(
        project_root,
        path,
        planner_limit=6,
        allow_inactive_planner_history=True,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    assert await inactive.used(GeminiCallRole.PLANNER) == 12
    old = await inactive.reserve(GeminiCallRole.PLANNER, "history-12")
    assert not old.created and old.sequence_number == 12
    assert not await inactive.claim_transport_attempt(old)
    with pytest.raises(GeminiBudgetExhaustedError):
        await inactive.reserve(GeminiCallRole.PLANNER, "unauthorized-13")


def test_inactive_history_mode_rejects_non_boolean_values(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-inactive-history-invalid.sqlite3"
    with pytest.raises(ValueError, match="boolean"):
        GeminiCallLedger(
            project_root,
            path,
            allow_inactive_planner_history=1,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,  # type: ignore[arg-type]
            busy_timeout_ms=5_000,
        )


@pytest.mark.asyncio
async def test_ledger_idempotency_and_crash_resume_fail_closed_after_dispatch(
    project_root,
    project_tmp,
) -> None:
    path = project_tmp / "gemini-call-ledger.sqlite3"
    first = GeminiCallLedger(
        project_root,
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    reservation = await first.reserve(GeminiCallRole.IMAGE_EDIT, "stable-logical-call")
    assert reservation.created
    assert await first.claim_transport_attempt(reservation)

    restarted = GeminiCallLedger(
        project_root,
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    replay = await restarted.reserve(GeminiCallRole.IMAGE_EDIT, "stable-logical-call")
    assert not replay.created
    assert replay.sequence_number == reservation.sequence_number
    assert not await restarted.claim_transport_attempt(replay)
    assert await restarted.used(GeminiCallRole.IMAGE_EDIT) == 1


@pytest.mark.asyncio
async def test_ledger_counts_each_safe_retry_attempt_and_still_fails_closed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "gemini-safe-retry.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    reservation = await ledger.reserve(GeminiCallRole.PLANNER, "safe-retry")

    assert await ledger.claim_transport_attempt(reservation, max_attempts=3)
    assert await ledger.attempts_used(reservation) == 1
    assert await ledger.mark_retryable_failure(reservation, "rate_limited")
    assert await ledger.claim_transport_attempt(reservation, max_attempts=3)
    assert await ledger.attempts_used(reservation) == 2
    await ledger.settle(reservation, "failed")

    replay = await ledger.reserve(GeminiCallRole.PLANNER, "safe-retry")
    assert not await ledger.claim_transport_attempt(replay, max_attempts=3)
    assert await ledger.attempts_used(replay) == 2


@pytest.mark.asyncio
async def test_ledger_rejects_ambiguous_retry_and_attempt_limits(
    project_root: Path,
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "gemini-ambiguous.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "ambiguous")
    assert await ledger.claim_transport_attempt(reservation, max_attempts=3)
    assert not await ledger.claim_transport_attempt(reservation, max_attempts=3)
    with pytest.raises(ValueError, match="retryable outcome"):
        await ledger.mark_retryable_failure(reservation, "timed_out")
    with pytest.raises(ValueError, match="at least one"):
        await ledger.claim_transport_attempt(reservation, max_attempts=0)


@pytest.mark.asyncio
async def test_schema_one_ledger_migrates_without_reopening_ambiguous_dispatch(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-schema-one.sqlite3"
    digest = "a" * 64
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE gemini_call_reservations (
                role TEXT NOT NULL,
                logical_call_sha256 TEXT NOT NULL,
                sequence_number INTEGER NOT NULL,
                state TEXT NOT NULL,
                PRIMARY KEY (role, logical_call_sha256),
                UNIQUE (role, sequence_number)
            )
            """
        )
        connection.execute(
            "CREATE TABLE gemini_call_ledger_meta (schema_version INTEGER PRIMARY KEY)"
        )
        connection.execute("INSERT INTO gemini_call_ledger_meta VALUES (1)")
        connection.execute(
            "INSERT INTO gemini_call_reservations VALUES (?, ?, 1, 'dispatch_started')",
            (GeminiCallRole.IMAGE_EDIT.value, digest),
        )

    ledger = GeminiCallLedger(
        project_root,
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    reservation = GeminiCallReservation(
        role=GeminiCallRole.IMAGE_EDIT,
        logical_call_sha256=digest,
        sequence_number=1,
        state="dispatch_started",
        created=False,
    )

    assert await ledger.attempts_used(reservation) == 1
    assert not await ledger.claim_transport_attempt(reservation, max_attempts=3)
    with closing(sqlite3.connect(path)) as connection, connection:
        meta = connection.execute(
            "SELECT schema_version, store_instance_id, commit_generation "
            "FROM gemini_call_ledger_meta"
        ).fetchone()
    assert meta is not None
    assert meta[0] == 4
    assert isinstance(meta[1], str) and len(meta[1]) == 32
    assert type(meta[2]) is int and meta[2] >= 1


@pytest.mark.asyncio
async def test_legacy_three_plus_four_history_survives_six_planner_ceiling(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-legacy-expanded.sqlite3"
    _seed_legacy_three_planner_four_image_calls(path)

    ledger = GeminiCallLedger(
        project_root,
        path,
        planner_limit=6,
        image_edit_limit=5,
        sqlite_policy=TEST_SQLITE_POLICY,
        busy_timeout_ms=5_000,
    )
    assert await ledger.used(GeminiCallRole.PLANNER) == 3
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 4
    old = await ledger.reserve(GeminiCallRole.PLANNER, "legacy-planner-1")
    assert not old.created and old.sequence_number == 1 and old.state == "failed"
    assert not await ledger.claim_transport_attempt(old)
    assert await ledger.attempts_used(old) == 1

    new = [
        await ledger.reserve(GeminiCallRole.PLANNER, f"new-planner-{index}")
        for index in range(4, 7)
    ]
    assert [item.sequence_number for item in new] == [4, 5, 6]
    with pytest.raises(GeminiBudgetExhaustedError):
        await ledger.reserve(GeminiCallRole.PLANNER, "new-planner-7")
    assert (await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "new-image-5")).sequence_number == 5
    with pytest.raises(GeminiBudgetExhaustedError):
        await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "new-image-6")

    with closing(sqlite3.connect(path)) as connection, connection:
        meta = connection.execute(
            "SELECT schema_version, store_instance_id, commit_generation "
            "FROM gemini_call_ledger_meta"
        ).fetchone()
        summary = connection.execute(
            "SELECT role, COUNT(*), MIN(sequence_number), MAX(sequence_number), "
            "SUM(attempt_count) FROM gemini_call_reservations GROUP BY role ORDER BY role"
        ).fetchall()
    assert meta is not None and meta[0] == 4 and meta[2] >= 1
    assert summary == [
        (GeminiCallRole.IMAGE_EDIT.value, 5, 1, 5, 4),
        (GeminiCallRole.PLANNER.value, 6, 1, 6, 3),
    ]


def test_legacy_usage_above_configured_limit_rejects_without_migration(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-legacy-lower-limit.sqlite3"
    _seed_legacy_three_planner_four_image_calls(path)

    with pytest.raises(GeminiCallLedgerError, match="planner durable usage"):
        GeminiCallLedger(
            project_root,
            path,
            planner_limit=2,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            busy_timeout_ms=5_000,
        )
    with closing(sqlite3.connect(path)) as connection, connection:
        assert connection.execute(
            "SELECT schema_version FROM gemini_call_ledger_meta"
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT COUNT(*) FROM gemini_call_reservations WHERE role = 'planner'"
        ).fetchone() == (3,)


def test_legacy_wal_bootstrap_respects_nondefault_busy_deadline(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-legacy-busy-timeout.sqlite3"
    _seed_legacy_three_planner_four_image_calls(path)
    blocker = sqlite3.connect(path)
    try:
        blocker.execute("BEGIN EXCLUSIVE")
        started = time.monotonic()
        with pytest.raises(GeminiCallLedgerError, match="bootstrap is busy"):
            GeminiCallLedger(
                project_root,
                path,
                planner_limit=6,
                busy_timeout_ms=80,
                sqlite_policy=TEST_SQLITE_POLICY,
                image_edit_limit=5,
            )
        elapsed = time.monotonic() - started
        assert elapsed < 0.5
    finally:
        blocker.rollback()
        blocker.close()
    with closing(sqlite3.connect(path)) as connection, connection:
        assert connection.execute(
            "SELECT schema_version FROM gemini_call_ledger_meta"
        ).fetchone() == (1,)
        assert connection.execute("SELECT COUNT(*) FROM gemini_call_reservations").fetchone() == (
            7,
        )


def test_legacy_wal_bootstrap_waits_only_within_configured_budget(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-legacy-busy-release.sqlite3"
    _seed_legacy_three_planner_four_image_calls(path)
    blocker = sqlite3.connect(path)
    try:
        blocker.execute("BEGIN EXCLUSIVE")
        started = threading.Event()

        def open_ledger() -> GeminiCallLedger:
            started.set()
            return GeminiCallLedger(
                project_root,
                path,
                planner_limit=6,
                # The blocker is released after about 50 ms; the rest of the budget must cover
                # the bootstrap on a slow runner (R3-CI-FIX15).
                busy_timeout_ms=5_000,
                sqlite_policy=TEST_SQLITE_POLICY,
                image_edit_limit=5,
            )

        with ThreadPoolExecutor(max_workers=1) as pool:
            ready = pool.submit(open_ledger)
            assert started.wait(timeout=1)
            time.sleep(0.05)
            assert not ready.done()
            blocker.rollback()
            ledger = ready.result(timeout=2)
    finally:
        blocker.close()
    assert ledger.limit_for(GeminiCallRole.PLANNER) == 6
    assert ledger._used_sync(GeminiCallRole.PLANNER) == 3
    assert ledger._used_sync(GeminiCallRole.IMAGE_EDIT) == 4


def test_wal_bootstrap_does_not_retry_non_busy_sqlite_failure(
    project_root: Path,
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "gemini-nonbusy.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    calls = 0

    def reject(_statement: str) -> None:
        nonlocal calls
        calls += 1
        raise sqlite3.OperationalError("unsupported journal mode")

    connection = SimpleNamespace(execute=reject)
    with pytest.raises(sqlite3.OperationalError, match="unsupported journal mode"):
        ledger._enable_wal_before_deadline(
            cast(sqlite3.Connection, connection), time.monotonic() + 1
        )
    assert calls == 1


@pytest.mark.asyncio
async def test_expanded_planner_slot_remains_charged_after_ambiguous_dispatch(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-legacy-crash.sqlite3"
    _seed_legacy_three_planner_four_image_calls(path)
    first = GeminiCallLedger(
        project_root,
        path,
        planner_limit=6,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    fourth = await first.reserve(GeminiCallRole.PLANNER, "new-planner-4")
    assert fourth.sequence_number == 4
    assert await first.claim_transport_attempt(fourth)

    restarted = GeminiCallLedger(
        project_root,
        path,
        planner_limit=6,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    replay = await restarted.reserve(GeminiCallRole.PLANNER, "new-planner-4")
    assert not replay.created and replay.state == "dispatch_started"
    assert not await restarted.claim_transport_attempt(replay)
    assert await restarted.used(GeminiCallRole.PLANNER) == 4


@pytest.mark.parametrize("invalid", [0, GEMINI_CALL_LIMIT_STORAGE_BOUND + 1, True, 4.0])
def test_planner_limit_rejects_invalid_direct_limit(
    project_root: Path,
    project_tmp: Path,
    invalid: object,
) -> None:
    path = project_tmp / "gemini-invalid-planner-limit.sqlite3"
    with pytest.raises(ValueError, match="planner limit"):
        GeminiCallLedger(
            project_root,
            path,
            planner_limit=invalid,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            busy_timeout_ms=5_000,
        )  # type: ignore[arg-type]
    assert not path.exists()


@pytest.mark.asyncio
async def test_schema_two_ledger_migrates_instance_without_resetting_budget(
    project_tmp,
) -> None:
    path = project_tmp / "gemini-schema-two.sqlite3"
    ledger = GeminiCallLedger(
        Path(__file__).resolve().parents[2],
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    await ledger.reserve(GeminiCallRole.PLANNER, "schema-two-budget")
    with closing(sqlite3.connect(path)) as connection, connection:
        _drop_commit_tokens(connection)
        connection.execute(
            "UPDATE gemini_call_ledger_meta "
            "SET schema_version = 2, store_instance_id = NULL, commit_generation = NULL"
        )

    migrated = GeminiCallLedger(
        Path(__file__).resolve().parents[2],
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    assert await migrated.used(GeminiCallRole.PLANNER) == 1
    with closing(sqlite3.connect(path)) as connection, connection:
        meta = connection.execute(
            "SELECT schema_version, store_instance_id, commit_generation "
            "FROM gemini_call_ledger_meta"
        ).fetchone()
    assert meta is not None
    assert meta[0] == 4
    assert isinstance(meta[1], str) and len(meta[1]) == 32
    assert type(meta[2]) is int and meta[2] >= 1


@pytest.mark.asyncio
async def test_concurrent_ledgers_cannot_exceed_one_role_ceiling(project_root, project_tmp) -> None:
    path = project_tmp / "gemini-call-ledger.sqlite3"
    ledgers = [
        GeminiCallLedger(
            project_root,
            path,
            image_edit_limit=2,
            sqlite_policy=TEST_SQLITE_POLICY,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
        for _ in range(4)
    ]

    results = await asyncio.gather(
        *(
            ledger.reserve(GeminiCallRole.IMAGE_EDIT, f"concurrent-{index}")
            for index, ledger in enumerate(ledgers)
        ),
        return_exceptions=True,
    )

    assert sum(isinstance(item, GeminiBudgetExhaustedError) for item in results) == 2
    assert sum(not isinstance(item, BaseException) for item in results) == 2
    assert (
        await GeminiCallLedger(
            project_root,
            path,
            image_edit_limit=2,
            sqlite_policy=TEST_SQLITE_POLICY,
            planner_limit=6,
            busy_timeout_ms=5_000,
        ).used(GeminiCallRole.IMAGE_EDIT)
        == 2
    )


def test_spawned_processes_cold_start_and_contend_without_exceeding_hard_ceiling(
    project_root: Path,
    project_tmp: Path,
) -> None:
    """Exercise SQLite initialization and atomic reservation across processes."""

    path = project_tmp / "multiprocess-ledger.sqlite3"
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    workers = [
        context.Process(
            target=_cold_start_reserve_worker,
            args=(str(project_root), str(path), f"spawned-{index}", queue),
        )
        for index in range(IMAGE_EDIT_LIMIT + 2)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
        assert worker.exitcode == 0
    outcomes = [queue.get(timeout=5) for _ in workers]

    assert outcomes.count("reserved") == IMAGE_EDIT_LIMIT
    assert outcomes.count("exhausted") == 2, outcomes
    assert not any(outcome.startswith("error:") for outcome in outcomes), outcomes


def test_spawned_processes_migrate_legacy_budget_and_fill_only_three_new_slots(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-legacy-multiprocess.sqlite3"
    _seed_legacy_three_planner_four_image_calls(path)
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    barrier = context.Barrier(5)
    workers = [
        context.Process(
            target=_cold_start_reserve_worker,
            args=(str(project_root), str(path), f"new-planner-{index}", queue, "planner", barrier),
        )
        for index in range(5)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
        assert worker.exitcode == 0
    outcomes = [queue.get(timeout=5) for _ in workers]
    assert outcomes.count("reserved") == 3
    assert outcomes.count("exhausted") == 2
    assert not any(outcome.startswith("error:") for outcome in outcomes), outcomes
    with closing(sqlite3.connect(path)) as connection, connection:
        assert connection.execute(
            "SELECT schema_version FROM gemini_call_ledger_meta"
        ).fetchone() == (4,)
        assert connection.execute(
            "SELECT COUNT(*), MIN(sequence_number), MAX(sequence_number) "
            "FROM gemini_call_reservations WHERE role = 'planner'"
        ).fetchone() == (6, 1, 6)
        assert connection.execute(
            "SELECT COUNT(*) FROM gemini_call_reservations WHERE role = 'image_edit'"
        ).fetchone() == (4,)


@pytest.mark.asyncio
async def test_spawned_crash_after_dispatch_claim_stays_fail_closed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "crash-ledger.sqlite3"
    context = multiprocessing.get_context("spawn")
    worker = context.Process(
        target=_claim_then_crash_worker,
        args=(str(project_root), str(path), "crash-after-claim"),
    )
    worker.start()
    worker.join(timeout=30)
    assert worker.exitcode == 0

    restarted = GeminiCallLedger(
        project_root,
        path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    reservation = await restarted.reserve(GeminiCallRole.IMAGE_EDIT, "crash-after-claim")
    assert not reservation.created
    assert not await restarted.claim_transport_attempt(reservation)
    assert await restarted.used(GeminiCallRole.IMAGE_EDIT) == 1


def test_ledger_rejects_outside_root_before_creating_storage(project_tmp) -> None:
    root = project_tmp / "ledger-root"
    root.mkdir()
    outside = project_tmp / "outside" / "gemini-call-ledger.sqlite3"

    with pytest.raises(GeminiCallLedgerError, match="outside project storage"):
        GeminiCallLedger(
            root,
            outside,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    assert not outside.parent.exists()


def test_ledger_rejects_symlink_escape_before_sqlite_creation(project_tmp) -> None:
    root = project_tmp / "ledger-root"
    runs = root / "runs"
    runs.mkdir(parents=True)
    outside = project_tmp / "outside"
    outside.mkdir()
    link = runs / "escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("directory symlinks are unavailable on this test host")

    with pytest.raises(GeminiCallLedgerError, match="outside project storage"):
        GeminiCallLedger(
            root,
            link / "gemini-call-ledger.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    assert not (outside / "gemini-call-ledger.sqlite3").exists()


@pytest.mark.asyncio
async def test_ledger_rejects_parent_replacement_after_startup(project_tmp) -> None:
    root = project_tmp / "ledger-root"
    live = root / "runs" / "live"
    live.mkdir(parents=True)
    ledger = GeminiCallLedger(
        root,
        live / "gemini-call-ledger.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    moved = root / "runs" / "moved"
    live.rename(moved)
    live.mkdir()

    with pytest.raises(GeminiCallLedgerError, match="parent changed after startup"):
        await ledger.used(GeminiCallRole.IMAGE_EDIT)
    assert not (live / "gemini-call-ledger.sqlite3").exists()


@pytest.mark.asyncio
async def test_ledger_atomic_replacement_cannot_reset_budget(project_tmp) -> None:
    root = project_tmp / "ledger-root"
    root.mkdir()
    live_path = root / "runs" / "gemini-live.sqlite3"
    empty_path = root / "runs" / "gemini-empty.sqlite3"
    ledger = GeminiCallLedger(
        root,
        live_path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "budgeted-call")
    replacement = GeminiCallLedger(
        root,
        empty_path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    assert await replacement.used(GeminiCallRole.IMAGE_EDIT) == 0

    os.replace(empty_path, live_path)
    with pytest.raises(GeminiCallLedgerError, match="changed after startup"):
        await ledger.used(GeminiCallRole.IMAGE_EDIT)

    current = live_path.lstat()
    ledger._database_identity = (current.st_dev, current.st_ino)
    with pytest.raises(GeminiCallLedgerError, match="instance changed"):
        await ledger.used(GeminiCallRole.IMAGE_EDIT)


def test_ledger_rejects_newer_schema_and_missing_live_database(project_tmp) -> None:
    root = project_tmp / "ledger-root"
    root.mkdir()
    newer_path = root / "runs" / "gemini-newer.sqlite3"
    newer = GeminiCallLedger(
        root,
        newer_path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    with closing(sqlite3.connect(newer.path)) as connection, connection:
        connection.execute("UPDATE gemini_call_ledger_meta SET schema_version = 5")
    with pytest.raises(GeminiCallLedgerError, match="schema is incompatible"):
        GeminiCallLedger(
            root,
            newer_path,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )

    missing_path = root / "runs" / "gemini-missing.sqlite3"
    missing = GeminiCallLedger(
        root,
        missing_path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    missing_path.unlink()
    with pytest.raises(GeminiCallLedgerError, match="changed after startup"):
        missing._used_sync(GeminiCallRole.IMAGE_EDIT)
    assert not missing_path.exists()


def test_ledger_rejects_non_regular_database_path(project_tmp) -> None:
    root = project_tmp / "ledger-root"
    database_directory = root / "runs" / "not-a-database.sqlite3"
    database_directory.mkdir(parents=True)

    with pytest.raises(GeminiCallLedgerError, match="regular file"):
        GeminiCallLedger(
            root,
            database_directory,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )


def test_ledger_open_race_is_mapped_to_store_error(project_tmp, monkeypatch) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-open-race.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )

    def fail_connect(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise OSError("simulated replacement race")

    monkeypatch.setattr(sqlite3, "connect", fail_connect)
    with pytest.raises(GeminiCallLedgerError, match="opened safely"):
        ledger._used_sync(GeminiCallRole.IMAGE_EDIT)


def test_ledger_instance_is_revalidated_after_each_use(project_tmp) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-at-use.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )

    with (
        pytest.raises(GeminiCallLedgerError, match="instance changed"),
        ledger._connection(),
        closing(sqlite3.connect(ledger.path)) as external,
        external,
    ):
        external.execute(
            "UPDATE gemini_call_ledger_meta SET store_instance_id = ?",
            ("f" * 32,),
        )


@pytest.mark.asyncio
async def test_same_inode_same_instance_ledger_snapshot_rollback_is_rejected(
    project_tmp,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-generation-live.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "generation-budget")
    snapshot = project_tmp / "gemini-generation-snapshot.sqlite3"
    with (
        closing(sqlite3.connect(ledger.path)) as source,
        source,
        closing(sqlite3.connect(snapshot)) as destination,
        destination,
    ):
        source.backup(destination)
    assert await ledger.claim_transport_attempt(reservation)
    identity_before = ledger.path.lstat()

    with (
        closing(sqlite3.connect(snapshot)) as source,
        source,
        closing(sqlite3.connect(ledger.path)) as destination,
        destination,
    ):
        source.backup(destination)
    identity_after = ledger.path.lstat()
    assert (identity_after.st_dev, identity_after.st_ino) == (
        identity_before.st_dev,
        identity_before.st_ino,
    )

    with pytest.raises(GeminiCallLedgerError, match="generation moved backwards"):
        await ledger.used(GeminiCallRole.IMAGE_EDIT)


def _drop_commit_tokens(connection: sqlite3.Connection) -> None:
    """Return a current ledger to the pre-token layout, as an old file would have."""

    connection.execute("DROP TRIGGER gemini_call_ledger_commit_tokens_no_update")
    connection.execute("DROP TRIGGER gemini_call_ledger_commit_tokens_no_delete")
    connection.execute("DROP TABLE gemini_call_ledger_commit_tokens")


@pytest.mark.asyncio
async def test_schema_three_ledger_migrates_additively_and_keeps_its_budget(
    project_tmp,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-schema-three.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    await ledger.reserve(GeminiCallRole.PLANNER, "schema-three-budget")
    with closing(sqlite3.connect(ledger.path)) as connection, connection:
        _drop_commit_tokens(connection)
        connection.execute("UPDATE gemini_call_ledger_meta SET schema_version = 3")
        before = connection.execute(
            "SELECT store_instance_id, commit_generation FROM gemini_call_ledger_meta"
        ).fetchone()

    migrated = GeminiCallLedger(
        project_tmp,
        ledger.path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    assert await migrated.used(GeminiCallRole.PLANNER) == 1
    with closing(sqlite3.connect(ledger.path)) as connection, connection:
        meta = connection.execute(
            "SELECT schema_version, store_instance_id, commit_generation "
            "FROM gemini_call_ledger_meta"
        ).fetchone()
        tokens = connection.execute(
            "SELECT generation FROM gemini_call_ledger_commit_tokens ORDER BY generation"
        ).fetchall()
    # The instance and the counter are kept; the migrating startup commit is the
    # first one that carries a token.
    assert meta is not None and meta[0] == 4
    assert (meta[1], meta[2]) == (before[0], before[1] + 1)
    assert tokens == [(before[1] + 1,)]
    await migrated.reserve(GeminiCallRole.PLANNER, "schema-three-next")
    with closing(sqlite3.connect(ledger.path)) as connection, connection:
        tokens = connection.execute(
            "SELECT generation FROM gemini_call_ledger_commit_tokens ORDER BY generation"
        ).fetchall()
    assert tokens == [(before[1] + 1,), (before[1] + 2,)]


@pytest.mark.asyncio
async def test_schema_four_ledger_without_its_current_token_fails_closed(project_tmp) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-token-missing.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    await ledger.reserve(GeminiCallRole.PLANNER, "token-missing")
    with closing(sqlite3.connect(ledger.path)) as connection, connection:
        _drop_commit_tokens(connection)
        for statement in commit_token_table_statements("gemini_call_ledger_commit_tokens"):
            connection.execute(statement)

    with pytest.raises(GeminiCallLedgerError, match="commit token is missing"):
        GeminiCallLedger(
            project_tmp,
            ledger.path,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )


def test_older_build_ledger_write_without_a_token_is_named_by_generation(project_tmp) -> None:
    """QA P3-2: a build without tokens writing after the upgrade is reported precisely."""

    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-older-writer.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    asyncio.run(ledger.reserve(GeminiCallRole.PLANNER, "older-writer"))
    with closing(sqlite3.connect(ledger.path)) as connection, connection:
        # What a schema-3 process still running after the upgrade does on each commit.
        generation = connection.execute(
            "UPDATE gemini_call_ledger_meta SET commit_generation = commit_generation + 1 "
            "RETURNING commit_generation"
        ).fetchone()[0]

    expected = rf"commit token is missing at generation {generation};.*older build"
    with pytest.raises(GeminiCallLedgerError, match=expected):
        asyncio.run(ledger.used(GeminiCallRole.PLANNER))
    with pytest.raises(GeminiCallLedgerError, match=expected):
        GeminiCallLedger(
            project_tmp,
            ledger.path,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )


def test_ledger_commit_tokens_are_immutable(project_tmp) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-token-immutable.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    asyncio.run(ledger.reserve(GeminiCallRole.PLANNER, "token-immutable"))
    with closing(sqlite3.connect(ledger.path)) as connection, connection:
        for statement in (
            "UPDATE gemini_call_ledger_commit_tokens SET token = token",
            "DELETE FROM gemini_call_ledger_commit_tokens",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                connection.execute(statement)


def _copy_database(source_path: Path, destination_path: Path) -> None:
    with (
        closing(sqlite3.connect(source_path)) as source,
        closing(sqlite3.connect(destination_path)) as destination,
    ):
        source.backup(destination)


@pytest.mark.parametrize("lost_commits", [1, 2])
def test_restored_generation_reached_again_by_another_ledger_is_detected(
    project_tmp,
    lost_commits: int,
) -> None:
    # Regression for R2 WP12-A0 P3-1 (ABA). The file is restored to a snapshot and
    # another ledger instance commits until the lost generation number is reached
    # again. The counter alone cannot see the lost commits; the token at the
    # generation this process already observed differs, so the ledger fails closed.
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-generation-aba.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    asyncio.run(ledger.reserve(GeminiCallRole.IMAGE_EDIT, "aba-baseline"))
    snapshot = project_tmp / f"gemini-generation-aba-{lost_commits}.sqlite3"
    _copy_database(ledger.path, snapshot)
    for index in range(lost_commits):
        asyncio.run(ledger.reserve(GeminiCallRole.IMAGE_EDIT, f"aba-lost-{index}"))
    seen = ledger._max_seen_generation

    _copy_database(snapshot, ledger.path)
    # Opening a ledger is itself a commit, so the other instance commits until it
    # reaches the generation the first ledger has already seen.
    other = GeminiCallLedger(
        project_tmp,
        ledger.path,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    index = 0
    while other._max_seen_generation < seen:
        asyncio.run(other.reserve(GeminiCallRole.IMAGE_EDIT, f"aba-other-{index}"))
        index += 1
    assert other._max_seen_generation == seen

    with pytest.raises(
        GeminiCallLedgerError,
        match=r"commit generation was reused \(generation \d+\)",
    ):
        asyncio.run(ledger.used(GeminiCallRole.IMAGE_EDIT))


@pytest.mark.asyncio
async def test_concurrent_commits_may_record_own_generations_out_of_order(
    project_tmp,
    monkeypatch,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-generation-concurrent.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    baseline = ledger._max_seen_generation
    first_commit_waiting = threading.Event()
    release_first_commit = threading.Event()
    original_record = ledger._record_committed_generation

    def record_out_of_order(generation: int, **kwargs: Any) -> None:
        if generation == baseline + 1:
            first_commit_waiting.set()
            assert release_first_commit.wait(timeout=2)
        original_record(generation, **kwargs)

    monkeypatch.setattr(ledger, "_record_committed_generation", record_out_of_order)
    first = asyncio.create_task(ledger.reserve(GeminiCallRole.IMAGE_EDIT, "generation-first"))
    assert await asyncio.to_thread(first_commit_waiting.wait, 2)
    try:
        await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "generation-second")
    finally:
        release_first_commit.set()
    await first

    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 2
    assert ledger._max_seen_generation >= baseline + 2


def test_claim_validation_older_than_a_concurrent_commit_is_not_a_rollback(
    project_tmp,
    monkeypatch,
) -> None:
    # Regression for the R2 sibling-store race (P1-A). The claim commits
    # ``dispatch_started``, and its post-commit validation read then races another
    # thread's commit. A false rollback error there consumed the attempt without dispatch.
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-generation-claim.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    reservation = asyncio.run(ledger.reserve(GeminiCallRole.IMAGE_EDIT, "claim-race"))
    claim_scope = threading.local()
    claim_committed = threading.Event()
    sibling_recorded = threading.Event()
    observed: list[int] = []
    original_claim = ledger._claim_transport_attempt_sync
    original_observe = ledger._observe_generation

    def marked_claim(*args: Any) -> bool:
        claim_scope.active = True
        try:
            return original_claim(*args)
        finally:
            claim_scope.active = False

    def observe_after_concurrent_commit(generation: int, **kwargs: Any) -> None:
        if getattr(claim_scope, "active", False):
            observed.append(generation)
            # The first read validates the new connection; the second runs after COMMIT.
            if len(observed) == 2:
                claim_committed.set()
                assert sibling_recorded.wait(timeout=5)
        original_observe(generation, **kwargs)

    monkeypatch.setattr(ledger, "_claim_transport_attempt_sync", marked_claim)
    monkeypatch.setattr(ledger, "_observe_generation", observe_after_concurrent_commit)
    outcome: list[object] = []

    def claim() -> None:
        try:
            outcome.append(asyncio.run(ledger.claim_transport_attempt(reservation)))
        except BaseException as error:
            outcome.append(error)

    claimer = threading.Thread(target=claim, name="gemini-claimer")
    claimer.start()
    try:
        assert claim_committed.wait(timeout=5)
        asyncio.run(ledger.reserve(GeminiCallRole.IMAGE_EDIT, "claim-race-sibling"))
        assert ledger._max_seen_generation > observed[1]
    finally:
        sibling_recorded.set()
        claimer.join(timeout=5)
    assert not claimer.is_alive()
    assert outcome == [True]
    assert asyncio.run(ledger.attempts_used(reservation)) == 1
    assert asyncio.run(ledger.used(GeminiCallRole.IMAGE_EDIT)) == 2


def test_ledger_consumes_nondefault_busy_timeout(project_root, project_tmp) -> None:
    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "gemini-timeout.sqlite3",
        # Non-default, yet far above the first bootstrap's wall time: the bootstrap shares this
        # one deadline (R3-CI-FIX15).
        busy_timeout_ms=4_321,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
    )
    with closing(ledger._connect()) as connection:
        row = connection.execute("PRAGMA busy_timeout").fetchone()
    assert row == (4_321,)

    with pytest.raises(ValueError, match="busy timeout"):
        GeminiCallLedger(
            project_root,
            project_tmp / "gemini-timeout-invalid.sqlite3",
            busy_timeout_ms=0,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
        )

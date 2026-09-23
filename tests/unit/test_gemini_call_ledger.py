"""CPU tests for durable, role-scoped Gemini call accounting."""

from __future__ import annotations

import asyncio
import multiprocessing
import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest

from image_correction.gemini_call_ledger import (
    GEMINI_IMAGE_EDIT_CALL_LIMIT,
    GEMINI_PLANNER_CALL_LIMIT,
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallReservation,
    GeminiCallRole,
)


@pytest.mark.asyncio
async def test_ledger_thread_mutation_drains_before_repeated_cancellation(
    project_root,
    project_tmp,
    monkeypatch,
) -> None:
    ledger = GeminiCallLedger(project_root, project_tmp / "gemini-cancel.sqlite3")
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
) -> None:
    """Spawn-safe child entry point used on Windows and Linux."""

    async def reserve() -> str:
        ledger = GeminiCallLedger(project_root, ledger_path)
        try:
            await ledger.reserve(GeminiCallRole.IMAGE_EDIT, logical_call_id)
        except GeminiBudgetExhaustedError:
            return "exhausted"
        return "reserved"

    try:
        queue.put(asyncio.run(reserve()))
    except BaseException as error:
        queue.put(f"error:{type(error).__name__}:{str(error)[:200]}")


def _claim_then_crash_worker(project_root: str, ledger_path: str, logical_call_id: str) -> None:
    """Exit after the durable dispatch claim, as a process crash would."""

    async def claim() -> None:
        ledger = GeminiCallLedger(project_root, ledger_path)
        reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, logical_call_id)
        assert await ledger.claim_transport_attempt(reservation)

    asyncio.run(claim())
    os._exit(0)


@pytest.mark.asyncio
async def test_ledger_has_separate_durable_hard_role_ceilings(project_root, project_tmp) -> None:
    path = project_tmp / "gemini-call-ledger.sqlite3"
    ledger = GeminiCallLedger(project_root, path)

    for index in range(GEMINI_IMAGE_EDIT_CALL_LIMIT):
        await ledger.reserve(GeminiCallRole.IMAGE_EDIT, f"image-logical-call-{index}")
    for index in range(GEMINI_PLANNER_CALL_LIMIT):
        await ledger.reserve(GeminiCallRole.PLANNER, f"planner-logical-call-{index}")

    with pytest.raises(GeminiBudgetExhaustedError):
        await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "image-over-limit")
    with pytest.raises(GeminiBudgetExhaustedError):
        await ledger.reserve(GeminiCallRole.PLANNER, "planner-over-limit")

    restarted = GeminiCallLedger(project_root, path)
    assert await restarted.used(GeminiCallRole.IMAGE_EDIT) == GEMINI_IMAGE_EDIT_CALL_LIMIT
    assert await restarted.used(GeminiCallRole.PLANNER) == GEMINI_PLANNER_CALL_LIMIT
    raw = path.read_bytes()
    assert b"image-logical-call" not in raw
    assert b"planner-logical-call" not in raw


@pytest.mark.asyncio
async def test_ledger_idempotency_and_crash_resume_fail_closed_after_dispatch(
    project_root,
    project_tmp,
) -> None:
    path = project_tmp / "gemini-call-ledger.sqlite3"
    first = GeminiCallLedger(project_root, path)
    reservation = await first.reserve(GeminiCallRole.IMAGE_EDIT, "stable-logical-call")
    assert reservation.created
    assert await first.claim_transport_attempt(reservation)

    restarted = GeminiCallLedger(project_root, path)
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
    ledger = GeminiCallLedger(project_root, project_tmp / "gemini-safe-retry.sqlite3")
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
    ledger = GeminiCallLedger(project_root, project_tmp / "gemini-ambiguous.sqlite3")
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "ambiguous")
    assert await ledger.claim_transport_attempt(reservation, max_attempts=3)
    assert not await ledger.claim_transport_attempt(reservation, max_attempts=3)
    with pytest.raises(ValueError, match="retryable outcome"):
        await ledger.mark_retryable_failure(reservation, "timed_out")
    with pytest.raises(ValueError, match="between one and three"):
        await ledger.claim_transport_attempt(reservation, max_attempts=4)


@pytest.mark.asyncio
async def test_schema_one_ledger_migrates_without_reopening_ambiguous_dispatch(
    project_root: Path,
    project_tmp: Path,
) -> None:
    path = project_tmp / "gemini-schema-one.sqlite3"
    digest = "a" * 64
    with sqlite3.connect(path) as connection:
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

    ledger = GeminiCallLedger(project_root, path)
    reservation = GeminiCallReservation(
        role=GeminiCallRole.IMAGE_EDIT,
        logical_call_sha256=digest,
        sequence_number=1,
        state="dispatch_started",
        created=False,
    )

    assert await ledger.attempts_used(reservation) == 1
    assert not await ledger.claim_transport_attempt(reservation, max_attempts=3)
    with sqlite3.connect(path) as connection:
        meta = connection.execute(
            "SELECT schema_version, store_instance_id, commit_generation "
            "FROM gemini_call_ledger_meta"
        ).fetchone()
    assert meta is not None
    assert meta[0] == 3
    assert isinstance(meta[1], str) and len(meta[1]) == 32
    assert type(meta[2]) is int and meta[2] >= 1


@pytest.mark.asyncio
async def test_schema_two_ledger_migrates_instance_without_resetting_budget(
    project_tmp,
) -> None:
    path = project_tmp / "gemini-schema-two.sqlite3"
    ledger = GeminiCallLedger(project_tmp.parents[2], path)
    await ledger.reserve(GeminiCallRole.PLANNER, "schema-two-budget")
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE gemini_call_ledger_meta "
            "SET schema_version = 2, store_instance_id = NULL, commit_generation = NULL"
        )

    migrated = GeminiCallLedger(project_tmp.parents[2], path)
    assert await migrated.used(GeminiCallRole.PLANNER) == 1
    with sqlite3.connect(path) as connection:
        meta = connection.execute(
            "SELECT schema_version, store_instance_id, commit_generation "
            "FROM gemini_call_ledger_meta"
        ).fetchone()
    assert meta is not None
    assert meta[0] == 3
    assert isinstance(meta[1], str) and len(meta[1]) == 32
    assert type(meta[2]) is int and meta[2] >= 1


@pytest.mark.asyncio
async def test_concurrent_ledgers_cannot_exceed_one_role_ceiling(project_root, project_tmp) -> None:
    path = project_tmp / "gemini-call-ledger.sqlite3"
    ledgers = [GeminiCallLedger(project_root, path, image_edit_limit=2) for _ in range(4)]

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
        for index in range(GEMINI_IMAGE_EDIT_CALL_LIMIT + 2)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
        assert worker.exitcode == 0
    outcomes = [queue.get(timeout=5) for _ in workers]

    assert outcomes.count("reserved") == GEMINI_IMAGE_EDIT_CALL_LIMIT
    assert outcomes.count("exhausted") == 2, outcomes
    assert not any(outcome.startswith("error:") for outcome in outcomes), outcomes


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

    restarted = GeminiCallLedger(project_root, path)
    reservation = await restarted.reserve(GeminiCallRole.IMAGE_EDIT, "crash-after-claim")
    assert not reservation.created
    assert not await restarted.claim_transport_attempt(reservation)
    assert await restarted.used(GeminiCallRole.IMAGE_EDIT) == 1


def test_ledger_rejects_outside_root_before_creating_storage(project_tmp) -> None:
    root = project_tmp / "ledger-root"
    root.mkdir()
    outside = project_tmp / "outside" / "gemini-call-ledger.sqlite3"

    with pytest.raises(GeminiCallLedgerError, match="outside project storage"):
        GeminiCallLedger(root, outside)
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
        GeminiCallLedger(root, link / "gemini-call-ledger.sqlite3")
    assert not (outside / "gemini-call-ledger.sqlite3").exists()


@pytest.mark.asyncio
async def test_ledger_rejects_parent_replacement_after_startup(project_tmp) -> None:
    root = project_tmp / "ledger-root"
    live = root / "runs" / "live"
    live.mkdir(parents=True)
    ledger = GeminiCallLedger(root, live / "gemini-call-ledger.sqlite3")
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
    ledger = GeminiCallLedger(root, live_path)
    await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "budgeted-call")
    replacement = GeminiCallLedger(root, empty_path)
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
    newer = GeminiCallLedger(root, newer_path)
    with sqlite3.connect(newer.path) as connection:
        connection.execute("UPDATE gemini_call_ledger_meta SET schema_version = 4")
    with pytest.raises(GeminiCallLedgerError, match="schema is incompatible"):
        GeminiCallLedger(root, newer_path)

    missing_path = root / "runs" / "gemini-missing.sqlite3"
    missing = GeminiCallLedger(root, missing_path)
    missing_path.unlink()
    with pytest.raises(GeminiCallLedgerError, match="changed after startup"):
        missing._used_sync(GeminiCallRole.IMAGE_EDIT)
    assert not missing_path.exists()


def test_ledger_rejects_non_regular_database_path(project_tmp) -> None:
    root = project_tmp / "ledger-root"
    database_directory = root / "runs" / "not-a-database.sqlite3"
    database_directory.mkdir(parents=True)

    with pytest.raises(GeminiCallLedgerError, match="regular file"):
        GeminiCallLedger(root, database_directory)


def test_ledger_open_race_is_mapped_to_store_error(project_tmp, monkeypatch) -> None:
    ledger = GeminiCallLedger(project_tmp, ".tmp/gemini-open-race.sqlite3")

    def fail_connect(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise OSError("simulated replacement race")

    monkeypatch.setattr(sqlite3, "connect", fail_connect)
    with pytest.raises(GeminiCallLedgerError, match="opened safely"):
        ledger._used_sync(GeminiCallRole.IMAGE_EDIT)


def test_ledger_instance_is_revalidated_after_each_use(project_tmp) -> None:
    ledger = GeminiCallLedger(project_tmp, ".tmp/gemini-at-use.sqlite3")

    with (
        pytest.raises(GeminiCallLedgerError, match="instance changed"),
        ledger._connection(),
        sqlite3.connect(ledger.path) as external,
    ):
        external.execute(
            "UPDATE gemini_call_ledger_meta SET store_instance_id = ?",
            ("f" * 32,),
        )


@pytest.mark.asyncio
async def test_same_inode_same_instance_ledger_snapshot_rollback_is_rejected(
    project_tmp,
) -> None:
    ledger = GeminiCallLedger(project_tmp, ".tmp/gemini-generation-live.sqlite3")
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "generation-budget")
    snapshot = project_tmp / "gemini-generation-snapshot.sqlite3"
    with (
        sqlite3.connect(ledger.path) as source,
        sqlite3.connect(snapshot) as destination,
    ):
        source.backup(destination)
    assert await ledger.claim_transport_attempt(reservation)
    identity_before = ledger.path.lstat()

    with (
        sqlite3.connect(snapshot) as source,
        sqlite3.connect(ledger.path) as destination,
    ):
        source.backup(destination)
    identity_after = ledger.path.lstat()
    assert (identity_after.st_dev, identity_after.st_ino) == (
        identity_before.st_dev,
        identity_before.st_ino,
    )

    with pytest.raises(GeminiCallLedgerError, match="generation moved backwards"):
        await ledger.used(GeminiCallRole.IMAGE_EDIT)


@pytest.mark.asyncio
async def test_concurrent_commits_may_record_own_generations_out_of_order(
    project_tmp,
    monkeypatch,
) -> None:
    ledger = GeminiCallLedger(project_tmp, ".tmp/gemini-generation-concurrent.sqlite3")
    baseline = ledger._max_seen_generation
    first_commit_waiting = threading.Event()
    release_first_commit = threading.Event()
    original_record = ledger._record_committed_generation

    def record_out_of_order(generation: int) -> None:
        if generation == baseline + 1:
            first_commit_waiting.set()
            assert release_first_commit.wait(timeout=2)
        original_record(generation)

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


def test_ledger_consumes_nondefault_busy_timeout(project_root, project_tmp) -> None:
    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "gemini-timeout.sqlite3",
        busy_timeout_ms=321,
    )
    with closing(ledger._connect()) as connection:
        row = connection.execute("PRAGMA busy_timeout").fetchone()
    assert row == (321,)

    with pytest.raises(ValueError, match="busy timeout"):
        GeminiCallLedger(
            project_root,
            project_tmp / "gemini-timeout-invalid.sqlite3",
            busy_timeout_ms=0,
        )

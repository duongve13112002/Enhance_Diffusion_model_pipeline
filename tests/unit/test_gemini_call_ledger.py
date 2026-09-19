"""CPU tests for durable, role-scoped Gemini call accounting."""

from __future__ import annotations

import asyncio
import multiprocessing
import os
from pathlib import Path

import pytest

from image_correction.gemini_call_ledger import (
    GEMINI_IMAGE_EDIT_CALL_LIMIT,
    GEMINI_PLANNER_CALL_LIMIT,
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallRole,
)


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
    except BaseException:
        queue.put("error")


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
    assert outcomes.count("exhausted") == 2
    assert "error" not in outcomes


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

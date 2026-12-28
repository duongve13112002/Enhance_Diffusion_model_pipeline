"""The image window: one durable debit per wire image, never shared and never returned."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from image_correction.openai_image_ledger import (
    DispatchDeadlineError,
    DuplicateAttemptError,
    JobCapError,
    LedgerError,
    OpenAIImageLedger,
    WindowExhaustedError,
)
from image_correction.openai_image_settings import OpenAIImageSettings
from image_correction.paths import ProjectPaths
from tests.unit.test_openai_image_settings import approve, block, grant

FAR = float("inf")


def opened(
    root: Path, jobs: list[dict[str, Any]], **changes: Any
) -> tuple[OpenAIImageLedger, OpenAIImageSettings]:
    settings = approve(root, block(**changes), jobs)
    return OpenAIImageLedger(ProjectPaths(root), settings), settings


def debit(ledger: OpenAIImageLedger, job: str, call: str, ordinal: int = 0) -> None:
    item = next(g for g in ledger.jobs.values() if g.job_id == job)
    ledger.debit(call, item, ordinal=ordinal, request_sha256="1" * 64, deadline=FAR)


def jobs(count: int) -> list[dict[str, Any]]:
    return [grant(f"prompt {n}", f"job-{n}") for n in range(count)]


def test_debit_is_durable_and_survives_restart_and_failure(tmp_path: Path) -> None:
    ledger, settings = opened(tmp_path, jobs(2))
    assert ledger.remaining() == 30
    debit(ledger, "job-0", "a")
    ledger.close_attempt("a", "timed_out")
    again = OpenAIImageLedger(ProjectPaths(tmp_path), settings)
    assert (again.remaining(), again.attempts("job-0")) == (29, 1)
    with pytest.raises(LedgerError):
        again.close_attempt("a", "completed")
    # The same job after a restart is a replay, not a fresh attempt.
    with pytest.raises(DuplicateAttemptError):
        debit(again, "job-0", "b")
    assert again.remaining() == 29


def test_openai_image_concurrent_last_credit(tmp_path: Path) -> None:
    ledger, settings = opened(tmp_path, jobs(3), window__max_calls=3)
    debit(ledger, "job-0", "a")
    debit(ledger, "job-0", "b", 1)
    barrier = threading.Barrier(2)
    ledgers = [ledger, OpenAIImageLedger(ProjectPaths(tmp_path), settings)]

    def spend(index: int) -> str:
        barrier.wait(timeout=30)
        try:
            debit(ledgers[index], f"job-{index + 1}", f"last-{index}")
        except WindowExhaustedError:
            return "refused"
        return "debited"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(spend, range(2))) == ["debited", "refused"]
    assert ledger.remaining() == 0


def test_parent_cap_covers_every_linked_leg_and_retry(tmp_path: Path) -> None:
    linked = [grant("one", "leg-a"), grant("two", "leg-b", parent_id="leg-a")]
    ledger, _ = opened(tmp_path, linked)
    debit(ledger, "leg-a", "a")
    debit(ledger, "leg-a", "b", 1)
    with pytest.raises(JobCapError):
        debit(ledger, "leg-b", "c")
    assert ledger.remaining() == 28


def test_window_and_job_caps_come_from_the_profile(tmp_path: Path) -> None:
    ledger, _ = opened(tmp_path, jobs(2), window__max_calls=2, window__max_calls_per_job=1)
    debit(ledger, "job-0", "a")
    with pytest.raises(JobCapError):
        debit(ledger, "job-0", "b", 1)
    debit(ledger, "job-1", "c")
    assert ledger.remaining() == 0


def test_lock_wait_past_the_deadline_debits_nothing(tmp_path: Path) -> None:
    ledger, _ = opened(tmp_path, jobs(1))
    item = next(iter(ledger.jobs.values()))
    with pytest.raises(DispatchDeadlineError):
        ledger.debit("a", item, ordinal=0, request_sha256="1" * 64, deadline=time.monotonic() - 1)
    assert ledger.remaining() == 30


def test_busy_timeout_comes_from_the_profile(tmp_path: Path) -> None:
    ledger, _ = opened(tmp_path, jobs(1), ledger__busy_timeout_ms=1)
    with ledger._transaction(), pytest.raises(LedgerError, match="busy"):
        debit(ledger, "job-0", "a")
    assert ledger.remaining() == 30


def test_foreign_grant_is_refused(tmp_path: Path) -> None:
    ledger, _ = opened(tmp_path, jobs(1))
    item = next(iter(ledger.jobs.values())).model_copy(update={"parent_id": "other"})
    with pytest.raises(LedgerError):
        ledger.debit("a", item, ordinal=0, request_sha256="1" * 64, deadline=FAR)
    assert ledger.remaining() == 30


@pytest.mark.parametrize(
    "changes",
    [
        {"window__max_calls": 31},
        {"window__max_calls_per_job": 3},
        {"window__arm_id": "another_arm"},
        # Another file for the same decision would start a second window.
        {"ledger__path": "runs/elsewhere/image.sqlite3"},
    ],
)
def test_open_window_is_immutable(tmp_path: Path, changes: dict[str, Any]) -> None:
    ledger, _ = opened(tmp_path, jobs(1))
    debit(ledger, "job-0", "a")
    with pytest.raises(LedgerError):
        opened(tmp_path, jobs(1), **changes)


def test_open_window_refuses_another_manifest(tmp_path: Path) -> None:
    opened(tmp_path, jobs(1))
    with pytest.raises(LedgerError, match="other terms"):
        opened(tmp_path, jobs(2))


def test_another_decision_and_path_open_their_own_window(tmp_path: Path) -> None:
    first, _ = opened(tmp_path, jobs(1))
    debit(first, "job-0", "a")
    second, settings = opened(
        tmp_path,
        jobs(1),
        window__authorizing_decision="1200",
        ledger__path="runs/second.sqlite3",
        window__job_manifest_path="configs/second.json",
    )
    assert second.path == tmp_path / settings.ledger.path
    assert (first.remaining(), second.remaining()) == (29, 30)


def test_deleted_or_foreign_ledger_file_is_refused(tmp_path: Path) -> None:
    ledger, settings = opened(tmp_path, jobs(1))
    debit(ledger, "job-0", "a")
    ledger.path.unlink()
    with pytest.raises(LedgerError):
        OpenAIImageLedger(ProjectPaths(tmp_path), settings)

    other = tmp_path / "second"
    other.mkdir()
    settings = approve(other, block(), jobs(1))
    path = other / settings.ledger.path
    path.parent.mkdir(parents=True)
    with ledger._driver.connect(path) as db:
        db.execute("CREATE TABLE openai_attempts (call_id TEXT)")
    with pytest.raises(LedgerError):
        OpenAIImageLedger(ProjectPaths(other), settings)


def test_linked_worktree_cannot_open_the_window(tmp_path: Path) -> None:
    settings = approve(tmp_path, block(), jobs(1))
    (tmp_path / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    with pytest.raises(LedgerError, match="main checkout"):
        OpenAIImageLedger(ProjectPaths(tmp_path), settings)

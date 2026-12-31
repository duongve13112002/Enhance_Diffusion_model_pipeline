"""Real SQLite and local files, with labelled clock, disk and interruption doubles."""

from __future__ import annotations

import errno
import hashlib
import multiprocessing
import os
import sqlite3
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import job_queue
from image_correction.config import (
    GenerationAdmissionSettings,
    QueueSettings,
)
from image_correction.correction_jobs import (
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionStoreLimits,
)
from image_correction.generation_jobs import (
    GenerationJobState,
    GenerationJobStore,
    GenerationStoreLimits,
)
from image_correction.job_queue import DurableJobQueue, QueueClaim, QueueError, QueueReceipt
from tests.sqlite_support import TEST_SQLITE_POLICY

REQUEST = hashlib.sha256(b"labelled queue request").hexdigest()
PARTS = (b"labelled metadata", b"first synthetic picture", b"second synthetic picture")
SPOOL_BYTES = sum(8 + len(part) for part in PARTS)
QUEUE_PROFILE = {
    "disk_budget_bytes": 8_000_000,
    "min_free_bytes": 1,
    "max_wait_seconds": None,
    "input_read_retry_seconds": 30.0,
    "scan_interval_seconds": 5.0,
    "max_concurrent_uploads": 2,
    "fairness": "tenant_fifo",
}
CONFIG = "c" * 64
THREAD_LIMIT = 30


@dataclass
class ClockDouble:
    now: datetime = datetime(2026, 12, 30, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class CrashDouble(BaseException):
    """Cut control flow at a storage boundary without introducing a production hook."""


def profile(**overrides: object) -> QueueSettings:
    return QueueSettings.model_validate(QUEUE_PROFILE | overrides)


def open_store(
    root: Path, clock: ClockDouble, kind: str, *, ttl: int = 120
) -> GenerationJobStore | CorrectionJobStore:
    if kind == "generation":
        return GenerationJobStore(
            root,
            "generation.sqlite",
            "generation-artifacts",
            GenerationStoreLimits(20_000, ttl, 60, 4, "resume", 4, 4),
            TEST_SQLITE_POLICY,
            clock,
        )
    return CorrectionJobStore(
        root,
        "store/correction.sqlite",
        "correction-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=20_000,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=5,
            max_recovery_jobs=5,
            retention_seconds=60,
        ),
    )


def open_queue(
    store: GenerationJobStore | CorrectionJobStore, clock: ClockDouble, **overrides: object
) -> DurableJobQueue:
    config = profile(**overrides)
    if isinstance(store, GenerationJobStore):
        return store.waiting_queue(GenerationAdmissionSettings.model_construct(queue=config))
    return store.waiting_queue(config, clock=clock)


def job(index: int) -> str:
    return f"gen-{index:024x}"


def submit(queue: DurableJobQueue, index: int, *, tenant: str = "first", **overrides: Any):
    arguments = {
        "job_id": job(index),
        "actor_id": tenant,
        "idempotency_key": f"key-{index}",
        "request_sha256": REQUEST,
        "config_sha256": CONFIG,
        "parts": PARTS,
    }
    return queue.accept(**(arguments | overrides))


def claim_one(queue: DurableJobQueue, seconds: float = 12) -> QueueClaim:
    result = queue.claim_next(execution_seconds=seconds)
    assert isinstance(result, QueueClaim)
    return result


@pytest.mark.parametrize("kind", ["generation", "correction"])
@pytest.mark.parametrize("answers", [[False], [True, False]])
def test_a_stop_inside_the_claim_or_the_handover_keeps_the_job(
    project_tmp: Path, kind: str, answers: list[bool]
) -> None:
    """``may_start`` is read in the transaction: before a read and right before the write."""

    clock = ClockDouble()
    store = open_store(project_tmp, clock, kind)
    queue = open_queue(store, clock)
    submit(queue, 1)
    left = list(answers)
    assert queue.claim_next(execution_seconds=12, may_start=lambda: left.pop(0)) is None
    assert left == []
    receipt = queue.receipt(job(1))
    assert receipt is not None and receipt.started_at is None and receipt.finished_at is None
    claim = claim_one(queue)
    # The hand-over of a correction needs a full submission: ``test_queue_handover.py`` has it.
    if kind == "generation":
        store.create_job(
            actor_id="first",
            idempotency_key="key-1",
            request_sha256=REQUEST,
            config_sha256=CONFIG,
            deadline_at=claim.receipt.deadline_at,
            now=clock(),
            job_id=job(1),
            queue_claim=(queue, claim),
        )
        assert not queue.release_inputs(claim, may_start=lambda: False)
        assert not queue.inputs_released(job(1))
        restored = queue.restore_claim(job(1), token=claim.token)
        assert isinstance(restored, QueueClaim) and restored.parts == PARTS
        assert queue.release_inputs(restored, may_start=lambda: True)
        assert queue.inputs_released(job(1))


@pytest.mark.parametrize(
    "error",
    [
        PermissionError(errno.EACCES, "read denied"),
        OSError(errno.EIO, "device read failed"),
        BlockingIOError(errno.EAGAIN, "would block"),
    ],
)
def test_unreadable_head_yields_to_other_tenants(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)
    submit(queue, 2)
    submit(queue, 3, tenant="second")
    submit(queue, 4, tenant="third")
    original = queue._read_parts

    def read(row):
        if row.job_id == job(1):
            raise error
        return original(row)

    with monkeypatch.context() as faults:
        faults.setattr(queue, "_read_parts", read)
        assert claim_one(queue).receipt.job_id == job(3)
        assert claim_one(queue).receipt.job_id == job(4)
        assert queue.claim_next(execution_seconds=12) is None
        waiting = queue.position(job(1), actor_id="first")
        assert waiting is not None and waiting.position == 1
        assert waiting.receipt.reason == "queue_input_unreadable"
    recovered = claim_one(queue).receipt
    assert recovered.job_id == job(1) and recovered.reason is None
    assert claim_one(queue).receipt.job_id == job(2)


def test_recovered_head_does_not_rewind_the_dispatch_round(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)
    for index in range(2, 6):
        submit(queue, index, tenant="second")
    original = queue._read_parts

    def read(row):
        if row.job_id == job(1):
            raise PermissionError(errno.EACCES, "sharing violation")
        return original(row)

    with monkeypatch.context() as faults:
        faults.setattr(queue, "_read_parts", read)
        for index in range(2, 5):
            assert claim_one(queue).receipt.job_id == job(index)
    assert claim_one(queue).receipt.job_id == job(1)
    submit(queue, 6, tenant="third")
    assert claim_one(queue).receipt.job_id == job(5)
    assert claim_one(queue).receipt.job_id == job(6)


@pytest.mark.parametrize("state", ["cancelled", "finished", "waiting"])
def test_generation_queue_key_expires_at_the_store_ttl(project_tmp: Path, state: str) -> None:
    clock = ClockDouble()
    ttl = 11
    store = open_store(project_tmp, clock, "generation", ttl=ttl)
    queue = open_queue(store, clock)
    original, _ = submit(queue, 1)
    if state == "cancelled":
        original = queue.cancel_waiting(job(1), actor_id="first")
    elif state == "finished":
        original = queue.finish(
            claim_one(queue), state=GenerationJobState.COMPLETED_UNVERIFIED, reason="finished"
        )
    clock.advance(ttl - 0.000001)
    assert submit(queue, 2, idempotency_key="key-1") == (original, False)
    with pytest.raises(QueueError, match="queue_idempotency_conflict"):
        submit(queue, 2, idempotency_key="key-1", parts=(b"new request",))
    clock.advance(0.000001)
    new, created = submit(queue, 2, idempotency_key="key-1", parts=(b"new request",))
    assert created and new.job_id == job(2)
    previous = queue.position(job(1), actor_id="first")
    assert previous is not None and previous.receipt == original


@pytest.mark.parametrize("by_claim", [False, True])
@pytest.mark.parametrize("kind", ["generation", "correction"])
def test_permanent_input_error_expires_at_the_first_retry_deadline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, kind: str, by_claim: bool
) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, kind)
    queue = open_queue(store, clock, input_read_retry_seconds=2.0)
    submit(queue, 1)
    clock.advance(60)

    def unreadable(_row):
        raise OSError(errno.EIO, "device read failed")

    # The class keeps the fault active in the reopened queue.
    monkeypatch.setattr(DurableJobQueue, "_read_parts", lambda _self, row: unreadable(row))
    assert queue.claim_next(execution_seconds=12) is None
    assert queue.expire_next() is None
    clock.advance(1)
    assert queue.claim_next(execution_seconds=12) is None
    queue = open_queue(open_store(project_tmp, clock, kind), clock, input_read_retry_seconds=2.0)
    clock.advance(0.999999)
    assert queue.expire_next() is None
    assert queue.claim_next(execution_seconds=12) is None
    clock.advance(0.000001)
    terminal = queue.claim_next(execution_seconds=12) if by_claim else queue.expire_next()
    assert isinstance(terminal, QueueReceipt) and terminal.state == "failed"
    assert terminal.reason == "queue_input_read_expired" and terminal.finished_at == clock()
    assert terminal.started_at is None
    check_bytes(queue, 0)


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("kind", ["generation", "correction"])
def test_released_input_runs_after_the_worker_was_busy_past_the_read_deadline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, kind: str, restart: bool
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, kind), clock)
    submit(queue, 1)
    submit(queue, 2, tenant="second")
    original = queue._read_parts

    def read(row):
        if row.job_id == job(1):
            raise PermissionError(errno.EACCES, "sharing violation")
        return original(row)

    with monkeypatch.context() as faults:
        faults.setattr(queue, "_read_parts", read)
        busy = claim_one(queue, seconds=60)
        assert busy.receipt.job_id == job(2)
    clock.advance(40)
    if restart:
        queue = open_queue(open_store(project_tmp, clock, kind), clock)
        assert queue.recover() == job_queue.QueueRecovery(0, 0, 0)
    else:
        failed = GenerationJobState.FAILED if kind == "generation" else CorrectionJobState.FAILED
        queue.finish(busy, state=failed, reason="test_finished")
    claim = claim_one(queue)
    assert claim.receipt.job_id == job(1) and claim.parts == PARTS
    assert claim.receipt.reason is None


@pytest.mark.parametrize("paid", [False, True])
@pytest.mark.parametrize("kind", ["generation", "correction"])
def test_expiry_pass_rereads_and_restores_the_original_expiry(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, kind: str, paid: bool
) -> None:
    clock = ClockDouble()
    queue = open_queue(
        open_store(project_tmp, clock, kind),
        clock,
        input_read_retry_seconds=2.0,
        max_wait_seconds=None if paid else 9.0,
    )
    expires = clock() + timedelta(seconds=9)
    # Two readable due jobs, then a permanently unreadable one behind them.
    for index in (1, 2, 3):
        submit(queue, index, tenant=f"tenant-{index}", paid_until=expires if paid else None)
    original = queue._read_parts
    locked = {job(1), job(2), job(3)}

    def read(row):
        if row.job_id in locked:
            raise PermissionError(errno.EACCES, "sharing violation")
        return original(row)

    monkeypatch.setattr(queue, "_read_parts", read)
    assert queue.claim_next(execution_seconds=12) is None
    locked = {job(3)}
    clock.advance(5)
    terminal = queue.expire_next()
    assert terminal is not None and terminal.job_id == job(3)
    assert terminal.reason == "queue_input_read_expired"
    assert queue.expire_next() is None
    for index in (1, 2):
        waiting = queue.position(job(index), actor_id=f"tenant-{index}")
        assert waiting is not None and waiting.position == index
        assert waiting.receipt.reason is None and waiting.receipt.expires_at == expires
    # A later fault starts a new retry period instead of reusing the cleared deadline.
    locked = {job(1), job(2)}
    assert queue.claim_next(execution_seconds=12) is None
    locked = set()
    assert claim_one(queue).receipt.job_id == job(1)
    clock.advance(4)
    terminal = queue.expire_next()
    assert terminal is not None and terminal.job_id == job(2)
    assert terminal.reason == ("queue_paid_permission_expired" if paid else "queue_wait_expired")


def test_fault_after_a_good_read_gets_its_own_deadline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    queue = open_queue(
        open_store(project_tmp, clock, "generation"), clock, input_read_retry_seconds=2.0
    )
    submit(queue, 1)

    def unreadable(_row):
        raise PermissionError(errno.EACCES, "sharing violation")

    with monkeypatch.context() as faults:
        faults.setattr(queue, "_read_parts", unreadable)
        assert queue.claim_next(execution_seconds=12) is None
    clock.advance(5)
    assert queue.expire_next() is None  # This pass reads the input successfully.
    monkeypatch.setattr(queue, "_read_parts", unreadable)
    assert queue.claim_next(execution_seconds=12) is None
    clock.advance(1.999999)
    assert queue.claim_next(execution_seconds=12) is None
    clock.advance(0.000001)
    terminal = queue.expire_next()
    assert terminal is not None and terminal.reason == "queue_input_read_expired"


def test_read_that_began_before_the_deadline_does_not_settle_the_job(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    queue = open_queue(
        open_store(project_tmp, clock, "generation"), clock, input_read_retry_seconds=2.0
    )
    submit(queue, 1)

    def slow_failure(_row):
        clock.advance(1.5)
        raise OSError(errno.EIO, "device read failed")

    with monkeypatch.context() as faults:
        faults.setattr(queue, "_read_parts", slow_failure)
        for _ in range(3):  # Fails at 1.5 s (deadline 3.5 s), 3.0 s and 4.5 s.
            assert queue.claim_next(execution_seconds=12) is None
    assert claim_one(queue).receipt.job_id == job(1)


def test_expiry_pass_fails_a_due_input_that_went_missing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)

    def unreadable(_row):
        raise PermissionError(errno.EACCES, "sharing violation")

    with monkeypatch.context() as faults:
        faults.setattr(queue, "_read_parts", unreadable)
        assert queue.claim_next(execution_seconds=12) is None
    next(queue.spool_path.iterdir()).unlink()
    clock.advance(30)
    terminal = queue.expire_next()
    assert terminal is not None and terminal.reason == "queue_input_invalid"
    check_bytes(queue, 0)


@pytest.mark.parametrize("kind", ["generation", "correction"])
def test_store_without_the_read_deadline_column_is_extended(project_tmp: Path, kind: str) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, kind)
    receipt, _ = submit(open_queue(store, clock), 1)
    with closing(sqlite3.connect(store.database_path)) as db, db:
        db.execute("DROP INDEX job_queue_read_expiry")
        db.execute("ALTER TABLE job_queue_entries DROP COLUMN read_expires")
    queue = open_queue(open_store(project_tmp, clock, kind), clock)
    assert queue.expire_next() is None
    claim = claim_one(queue)
    assert claim.receipt.job_id == receipt.job_id and claim.parts == PARTS


def test_recovery_keeps_a_job_whose_file_metadata_is_unreadable(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)

    def unreadable(_spool_id, *, must_exist):
        raise PermissionError(errno.EACCES, "metadata read denied")

    with monkeypatch.context() as faults:
        faults.setattr(queue, "_path", unreadable)
        assert queue.recover() == job_queue.QueueRecovery(0, 0, 0)
    check_bytes(queue, SPOOL_BYTES)
    assert claim_one(queue).receipt.job_id == job(1)


@settings(max_examples=60)
@given(
    steps=st.lists(
        st.tuples(st.sampled_from(["claim", "expire"]), st.booleans(), st.integers(0, 3)),
        max_size=12,
    )
)
def test_read_deadline_needs_a_failed_read_at_or_after_it(
    tmp_path_factory, steps: list[tuple[str, bool, int]]
) -> None:
    clock = ClockDouble()
    queue = open_queue(
        open_store(tmp_path_factory.mktemp("read-deadline"), clock, "generation"),
        clock,
        input_read_retry_seconds=2.0,
    )
    submit(queue, 1)
    original = queue._read_parts
    locked = False

    def read(row):
        if locked:
            raise PermissionError(errno.EACCES, "sharing violation")
        return original(row)

    queue._read_parts = read
    due: datetime | None = None
    for action, locked, seconds in steps:
        clock.advance(seconds)
        overdue = due is not None and clock() >= due
        if action == "claim":
            outcome = queue.claim_next(execution_seconds=12)
            if not locked:
                assert isinstance(outcome, QueueClaim)
                return
            if due is None:
                due = clock() + timedelta(seconds=2)
        else:
            outcome = queue.expire_next()
            if overdue and not locked:
                due = None
        if overdue and locked:
            assert isinstance(outcome, QueueReceipt)
            assert outcome.reason == "queue_input_read_expired"
            return
        assert outcome is None


@pytest.mark.parametrize("paid", [False, True])
def test_unreadable_job_retains_earlier_expiry(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, paid: bool
) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, "generation")
    queue = open_queue(store, clock, max_wait_seconds=3.0)
    submit(queue, 1, paid_until=clock() + timedelta(seconds=2) if paid else None)

    def unreadable(_row):
        raise PermissionError(errno.EACCES, "read denied")

    monkeypatch.setattr(queue, "_read_parts", unreadable)
    assert queue.claim_next(execution_seconds=12) is None
    clock.advance(2 if paid else 3)
    terminal = queue.claim_next(execution_seconds=12)
    assert isinstance(terminal, QueueReceipt)
    assert terminal.reason == ("queue_paid_permission_expired" if paid else "queue_wait_expired")


@pytest.mark.parametrize("release", [False, True])
def test_unreadable_interrupted_claim_keeps_its_token_and_deadline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, release: bool
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)
    claim = claim_one(queue, seconds=5)

    def unreadable(_row):
        raise PermissionError(errno.EACCES, "sharing violation")

    with monkeypatch.context() as faults:
        faults.setattr(queue, "_read_parts", unreadable)
        assert queue.restore_claim(job(1), token=claim.token) is None
        position = queue.position(job(1), actor_id="first")
        assert position is not None and position.receipt.reason == "queue_input_unreadable"
        pending = queue.pending_claim()
        assert pending is not None and pending[2] == claim.token
    clock.advance(1 if release else 5)
    recovered = queue.restore_claim(job(1), token=claim.token)
    if release:
        assert isinstance(recovered, QueueClaim)
        assert recovered.receipt == claim.receipt and recovered.token != claim.token
    else:
        assert isinstance(recovered, QueueReceipt)
        assert recovered.reason == "deadline_exceeded"


@pytest.mark.parametrize("newer_first", [False, True])
def test_reused_key_keeps_each_generation_claim_bound(project_tmp: Path, newer_first: bool) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, "generation", ttl=3)
    assert isinstance(store, GenerationJobStore)
    queue = open_queue(store, clock)
    submit(queue, 1)
    first = claim_one(queue)
    clock.advance(3)
    second_request = hashlib.sha256(b"second generation request").hexdigest()
    submit(queue, 2, idempotency_key="key-1", request_sha256=second_request)
    second = claim_one(queue)
    for claim in (second, first) if newer_first else (first, second):
        args = {
            "job_id": claim.receipt.job_id,
            "actor_id": "first",
            "idempotency_key": "key-1",
            "request_sha256": claim.receipt.request_sha256,
            "config_sha256": REQUEST,
            "deadline_at": claim.receipt.deadline_at,
            "now": clock(),
            "queue_claim": (queue, claim),
        }
        with pytest.raises(QueueError, match="queue_claim_mismatch"):
            store.create_job(**(args | {"idempotency_key": "wrong"}))
        registered, created = store.create_job(**args)
        assert created and registered.job_id == claim.receipt.job_id
        assert store.create_job(**args) == (registered, False)
    assert submit(queue, 3, idempotency_key="key-1", request_sha256=second_request) == (
        second.receipt,
        False,
    )


def test_generation_legacy_replay_and_queued_key_share_the_expiry_boundary(
    project_tmp: Path,
) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, "generation", ttl=3)
    assert isinstance(store, GenerationJobStore)
    queue = open_queue(store, clock)
    submit(queue, 1)
    clock.advance(2)
    first = claim_one(queue)
    store.create_job(
        actor_id="first",
        idempotency_key="key-1",
        request_sha256=REQUEST,
        config_sha256=REQUEST,
        deadline_at=first.receipt.deadline_at,
        now=clock(),
        job_id=job(1),
        queue_claim=(queue, first),
    )
    key_hash = hashlib.sha256(b"first\x00key-1").hexdigest()
    # Model the pre-fix mirror, which used registration time instead of acceptance time.
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        connection.execute(
            "INSERT INTO generation_idempotency "
            "SELECT ?,actor_id,request_sha256,job_id,updated_at "
            "FROM generation_jobs WHERE job_id=?",
            (key_hash, job(1)),
        )
    legacy = {
        "actor_id": "first",
        "idempotency_key": "key-1",
        "request_sha256": REQUEST,
        "config_sha256": REQUEST,
        "deadline_at": clock() + timedelta(seconds=10),
        "job_id": job(2),
    }
    with pytest.raises(QueueError, match="queue_use_receipt"):
        store.create_job(**legacy, now=clock())
    replay = store.lookup_replay(
        actor_id="first", idempotency_key="key-1", request_sha256=REQUEST, now=clock()
    )
    assert replay is not None and replay.job_id == job(1)
    clock.advance(1)
    assert (
        store.lookup_replay(
            actor_id="first", idempotency_key="key-1", request_sha256=REQUEST, now=clock()
        )
        is None
    )
    created, fresh = store.create_job(**legacy, now=clock())
    assert fresh and created.job_id == job(2)
    with pytest.raises(QueueError, match="queue_legacy_job_exists"):
        submit(queue, 3, idempotency_key="key-1")
    clock.advance(3)
    assert submit(queue, 3, idempotency_key="key-1")[1]
    # The expired pre-queue row of job 2 must not hide the queued job that reused its key.
    third = claim_one(queue)
    store.create_job(
        actor_id="first",
        idempotency_key="key-1",
        request_sha256=REQUEST,
        config_sha256=REQUEST,
        deadline_at=third.receipt.deadline_at,
        now=clock(),
        job_id=job(3),
        queue_claim=(queue, third),
    )
    replay = store.lookup_replay(
        actor_id="first", idempotency_key="key-1", request_sha256=REQUEST, now=clock()
    )
    assert replay is not None and replay.job_id == job(3)


def check_bytes(queue: DurableJobQueue, expected: int) -> None:
    assert queue.bytes_used() == expected
    assert sum(path.stat().st_size for path in queue.spool_path.iterdir()) == expected


@pytest.mark.parametrize("kind", ["generation", "correction"])
def test_waiting_clocks_and_same_database_handoff(project_tmp: Path, kind: str) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, kind)
    queue = open_queue(store, clock)
    receipt, created = submit(queue, 7)
    assert created and receipt.deadline_at is None and receipt.started_at is None
    assert store.get_job(job(7)) is None
    assert queue.position(job(7), actor_id="other") is None
    clock.advance(90)
    reopened = open_store(project_tmp, clock, kind)
    queue = open_queue(reopened, clock)
    assert queue.recover() == job_queue.QueueRecovery(0, 0, 0)
    assert queue.pending_claim() is None
    claim = claim_one(queue)
    assert claim.parts == PARTS
    assert claim.receipt.waiting_seconds(clock()) == 90
    assert claim.receipt.started_at == clock()
    assert claim.receipt.deadline_at == clock() + timedelta(seconds=12)
    pending = queue.pending_claim()
    assert pending is not None and pending[1:] == (job(7), claim.token)
    assert queue.pending_claim(after=pending[0]) is None
    clock.advance(1)
    restored = queue.restore_claim(job(7), token=claim.token)
    assert isinstance(restored, QueueClaim)
    assert restored.receipt == claim.receipt
    args = {
        "job_id": job(7),
        "actor_id": "first",
        "idempotency_key": "key-7",
        "request_sha256": REQUEST,
        "deadline_at": restored.receipt.deadline_at,
    }

    def activate(current: QueueClaim):
        if isinstance(reopened, GenerationJobStore):
            return reopened.create_job(
                **args, now=clock(), config_sha256=REQUEST, queue_claim=(queue, current)
            )
        return reopened.create_job(**args, queue_claim=(queue, current))

    with pytest.raises(QueueError, match="queue_claim_stale"):
        activate(claim)
    with pytest.raises(QueueError, match="queue_claim_stale"):
        queue.release_inputs(claim)
    with pytest.raises(QueueError, match="queue_inputs_unregistered"):
        queue.release_inputs(restored)
    with pytest.raises(QueueError, match="queue_claim_mismatch"):
        activate(replace(restored, parts=tuple(reversed(PARTS))))
    durable, fresh = activate(restored)
    assert fresh and durable.deadline_at == restored.receipt.deadline_at
    assert durable.created_at == receipt.accepted_at
    assert activate(restored) == (durable, False)
    check_bytes(queue, SPOOL_BYTES)
    queue.release_inputs(restored)
    assert queue.pending_claim() is not None
    running = queue.restore_claim(job(7), token=restored.token)
    assert isinstance(running, QueueClaim) and running.parts == ()
    assert running.receipt == claim.receipt
    clock.advance(3)
    if kind == "generation":
        state = GenerationJobState.COMPLETED_UNVERIFIED
    else:
        state = CorrectionJobState.COMPLETED_UNVERIFIED
    with pytest.raises(QueueError, match="queue_claim_stale"):
        queue.finish(restored, state=state, reason="verified_cpu_double")
    terminal = queue.finish(running, state=state, reason="verified_cpu_double")
    assert queue.pending_claim() is None
    assert terminal.waiting_seconds(clock()) == 90
    assert terminal.working_seconds(clock()) == 4
    check_bytes(queue, 0)
    assert submit(queue, 7) == (terminal, False)


@pytest.mark.parametrize("kind", ["generation", "correction"])
def test_opens_previous_schema_and_keeps_legacy_deadline(project_tmp: Path, kind: str) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, kind)
    deadline = clock() + timedelta(seconds=5)
    if isinstance(store, GenerationJobStore):
        original, _ = store.create_job(
            job_id=job(1),
            actor_id="first",
            idempotency_key="legacy",
            request_sha256=REQUEST,
            config_sha256=REQUEST,
            deadline_at=deadline,
            now=clock(),
        )
        previous = 1
    else:
        original, _ = store.create_job(
            job(1),
            actor_id="first",
            idempotency_key="legacy",
            request_sha256=REQUEST,
            deadline_at=deadline,
        )
        previous = 9
    # Model the exact previous additive layout. The legacy job rows and commit marks stay real.
    with closing(sqlite3.connect(store.database_path)) as db, db:
        assert kind in {"generation", "correction"}
        db.execute(f"UPDATE {kind}_store_meta SET schema_version=?", (previous,))
        for table in ("rank", "tenants", "entries", "meta"):
            db.execute(f"DROP TABLE job_queue_{table}")
    clock.advance(60)
    migrated = open_store(project_tmp, clock, kind)
    assert migrated.get_job(job(1)) == original
    queue = open_queue(migrated, clock)
    assert queue.claim_next(execution_seconds=12) is None
    with pytest.raises(QueueError, match="queue_legacy_job_exists"):
        submit(queue, 1)
    submit(queue, 2)
    assert claim_one(queue).receipt.job_id == job(2)


@pytest.mark.parametrize("field", QUEUE_PROFILE)
def test_required_queue_settings(field: str) -> None:
    with pytest.raises(ValidationError, match=field):
        QueueSettings.model_validate(
            {key: value for key, value in QUEUE_PROFILE.items() if key != field}
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("disk_budget_bytes", 0),
        ("disk_budget_bytes", True),
        ("min_free_bytes", -1),
        ("min_free_bytes", "4"),
        ("max_wait_seconds", float("inf")),
        ("max_wait_seconds", 1e-9),
        ("max_wait_seconds", 1e20),
        ("max_wait_seconds", True),
        ("max_wait_seconds", 1e12),
        ("max_wait_seconds", 300e9),
        ("input_read_retry_seconds", None),
        ("input_read_retry_seconds", 0),
        ("input_read_retry_seconds", -1),
        ("input_read_retry_seconds", True),
        ("input_read_retry_seconds", "2.0"),
        ("input_read_retry_seconds", float("inf")),
        ("input_read_retry_seconds", float("nan")),
        ("input_read_retry_seconds", 1e-9),
        ("input_read_retry_seconds", 1e12),
        ("scan_interval_seconds", None),
        ("scan_interval_seconds", 0.0),
        ("scan_interval_seconds", True),
        ("scan_interval_seconds", float("inf")),
        ("scan_interval_seconds", float("nan")),
        ("max_concurrent_uploads", None),
        ("max_concurrent_uploads", 1),
        ("max_concurrent_uploads", True),
        ("max_concurrent_uploads", 2.0),
        ("fairness", "shortest_first"),
    ],
)
def test_invalid_queue_settings(field: str, value: object) -> None:
    with pytest.raises(ValidationError, match=field):
        profile(**{field: value})


def test_exact_disk_budget_and_free_reserve(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, "generation")
    queue = open_queue(store, clock, disk_budget_bytes=SPOOL_BYTES, min_free_bytes=10)
    free = SPOOL_BYTES + 9
    monkeypatch.setattr(job_queue.shutil, "disk_usage", lambda path: SimpleNamespace(free=free))
    with pytest.raises(QueueError, match="queue_disk_reserve") as low_space:
        submit(queue, 1)
    assert low_space.value.details == {
        "setting": "min_free_bytes",
        "limit": 10,
        "usage": free,
        "requested": SPOOL_BYTES,
    }
    check_bytes(queue, 0)
    free += 1
    assert submit(queue, 1)[1]
    assert submit(queue, 1)[1] is False
    with pytest.raises(QueueError, match="queue_storage_budget") as over_budget:
        submit(queue, 2, parts=(b"a",))
    assert over_budget.value.details == {
        "setting": "disk_budget_bytes",
        "limit": SPOOL_BYTES,
        "usage": SPOOL_BYTES,
        "requested": 9,
    }
    check_bytes(queue, SPOOL_BYTES)
    queue.cancel_waiting(job(1), actor_id="first")
    check_bytes(queue, 0)
    assert submit(queue, 2)[1]


def test_spool_parent_is_synced_once_on_posix_creation(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, "generation")
    synced: list[Path] = []
    monkeypatch.setattr(job_queue, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(job_queue, "_fsync_directory", synced.append)
    queue = open_queue(store, clock)
    assert synced == [queue.spool_path.parent]
    open_queue(store, clock)
    assert synced == [queue.spool_path.parent]


def test_disk_reserve_refusal_reports_post_write_free_bytes(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock, min_free_bytes=10)
    observations = iter((SPOOL_BYTES + 10, 9))
    monkeypatch.setattr(
        job_queue.shutil, "disk_usage", lambda _path: SimpleNamespace(free=next(observations))
    )
    with pytest.raises(QueueError, match="queue_disk_reserve") as below_reserve:
        submit(queue, 1)
    assert below_reserve.value.details == {
        "setting": "min_free_bytes",
        "limit": 10,
        "usage": 9,
        "requested": SPOOL_BYTES,
    }
    check_bytes(queue, 0)


@pytest.mark.parametrize(
    "code", [sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_BUSY_SNAPSHOT]
)
def test_finish_survives_cleanup_database_lock(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)
    claim = claim_one(queue)

    def busy(_job_id):
        error = sqlite3.OperationalError("database is locked")
        error.sqlite_errorcode = code
        raise error

    with monkeypatch.context() as faults:
        faults.setattr(queue, "_reap", busy)
        receipt = queue.finish(claim, state=GenerationJobState.FAILED, reason="finished")
        assert receipt.state == "failed" and receipt.reason == "finished"
        check_bytes(queue, SPOOL_BYTES)
        assert queue.recover().retired_removed == 0
    assert queue.recover().retired_removed == 1
    check_bytes(queue, 0)


def test_execution_budget_refusal_leaves_job_waiting(project_tmp: Path) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)
    for invalid in (0, -1, True, float("inf"), float("nan"), 1e-9, 0.5e-6):
        with pytest.raises(ValueError, match="queue execution budget"):
            queue.claim_next(execution_seconds=invalid)
    check_bytes(queue, SPOOL_BYTES)
    receipt = claim_one(queue, seconds=27).receipt
    assert receipt.deadline_at == clock() + timedelta(seconds=27)


@pytest.mark.parametrize("seconds", [10**20, 1e300])
def test_queue_clock_saturates_at_the_utc_representation_limit(
    project_tmp: Path, seconds: float
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)
    claim = queue.claim_next(execution_seconds=seconds, monotonic=lambda: 123.0)
    assert isinstance(claim, QueueClaim)
    deadline = datetime.max.replace(tzinfo=UTC)
    assert claim.receipt.deadline_at == deadline
    assert claim.deadline_monotonic == 123.0 + (deadline - clock()).total_seconds()


@pytest.mark.parametrize("kind", ["generation", "correction"])
def test_idempotency_binds_order_owner_and_terminal_result(project_tmp: Path, kind: str) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, kind, ttl=2_000), clock)
    original, _ = submit(queue, 1)
    assert submit(queue, 2, idempotency_key="key-1") == (original, False)
    with pytest.raises(QueueError, match="queue_idempotency_conflict"):
        submit(queue, 1, parts=(PARTS[0], PARTS[2], PARTS[1]))
    assert submit(queue, 2, tenant="other", idempotency_key="key-1")[1]
    assert queue.cancel_waiting(job(1), actor_id="other") is None
    terminal = queue.cancel_waiting(job(1), actor_id="first")
    assert terminal is not None and terminal.state == "cancelled"
    clock.advance(1_000)
    assert submit(queue, 1, paid_until=clock()) == (terminal, False)
    with pytest.raises(QueueError, match="queue_idempotency_conflict"):
        submit(queue, 1, request_sha256="b" * 64)
    assert claim_one(queue).receipt.job_id == job(2)


def test_expiry_equality_and_paid_reason(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock, max_wait_seconds=4.0)
    with pytest.raises(QueueError, match="queue_paid_permission_expired"):
        submit(queue, 1, paid_until=clock())
    submit(queue, 1)
    submit(queue, 2, paid_until=clock() + timedelta(seconds=3))
    clock.advance(3)
    expired = queue.expire_next()
    assert expired is not None and expired.reason == "queue_paid_permission_expired"
    assert expired.state == "failed" and expired.started_at is None
    assert queue.expire_next() is None
    read = queue._read_parts

    def cross_deadline(row):
        data = read(row)
        clock.advance(1)
        return data

    monkeypatch.setattr(queue, "_read_parts", cross_deadline)
    waited = queue.claim_next(execution_seconds=12)
    assert isinstance(waited, QueueReceipt) and waited.reason == "queue_wait_expired"
    assert waited.state == "timed_out" and waited.started_at is None
    check_bytes(queue, 0)


@pytest.mark.parametrize("kind", ["generation", "correction"])
def test_a_commit_during_a_position_read_is_not_a_rollback(
    project_tmp: Path, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The store's closing check must not read through the finished position snapshot."""

    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, kind), clock)
    submit(queue, 1)
    before = queue.position(job(1), actor_id="first")
    rank, others = job_queue._rank_before, iter((2,))

    def commit_first(*args: Any) -> int:
        for index in others:
            submit(queue, index)
        return rank(*args)

    monkeypatch.setattr(job_queue, "_rank_before", commit_first)
    during = queue.position(job(1), actor_id="first")
    assert before is not None and during == before
    after = queue.position(job(2), actor_id="first")
    assert after is not None and after.snapshot_version > before.snapshot_version


@pytest.mark.parametrize("due", [False, True])
def test_claim_cancel_expire_race(project_tmp: Path, due: bool) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock, max_wait_seconds=2.0)
    submit(queue, 1)
    if due:
        clock.advance(2)
    actions = (
        lambda: queue.claim_next(execution_seconds=12),
        lambda: queue.cancel_waiting(job(1), actor_id="first"),
        queue.expire_next,
    )
    gate = threading.Barrier(len(actions), timeout=THREAD_LIMIT)

    def compete(action: Callable[[], object]) -> object:
        gate.wait()
        return action()

    with ThreadPoolExecutor(max_workers=len(actions)) as pool:
        futures = [pool.submit(compete, action) for action in actions]
        outcome = [future.result(timeout=THREAD_LIMIT) for future in futures]
    snapshot = queue.position(job(1), actor_id="first")
    assert snapshot is not None and snapshot.position is None
    if isinstance(outcome[0], QueueClaim):
        assert not due and snapshot.receipt == outcome[0].receipt
        check_bytes(queue, SPOOL_BYTES)
    else:
        assert snapshot.receipt.state in ("cancelled", "timed_out")
        assert snapshot.receipt.started_at is None
        check_bytes(queue, 0)
    assert queue.claim_next(execution_seconds=12) is None


@pytest.mark.parametrize("step", ["publish", "turn", "receipt"])
def test_accept_crash_cuts(project_tmp: Path, monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    clock = ClockDouble()
    store = open_store(project_tmp, clock, "generation")
    queue = open_queue(store, clock)
    target, name = {
        "publish": (queue, "_store_parts"),
        "turn": (job_queue, "_append_turn"),
        "receipt": (queue, "_require_entry"),
    }[step]
    real = getattr(target, name)

    def cut(*args):
        real(*args)
        raise CrashDouble

    def crash_before_cleanup(_spool_id):
        raise CrashDouble

    with monkeypatch.context() as patch:
        patch.setattr(target, name, cut)
        patch.setattr(queue, "_remove_orphan", crash_before_cleanup)
        with pytest.raises(CrashDouble):
            submit(queue, 1)
    restarted = open_queue(open_store(project_tmp, clock, "generation"), clock)
    assert restarted.position(job(1), actor_id="first") is None
    assert restarted.recover().orphans_removed == 1
    check_bytes(restarted, 0)
    assert submit(restarted, 1)[1]


@pytest.mark.parametrize("step", ["read", "turn", "receipt"])
def test_claim_crash_cuts(project_tmp: Path, monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)
    target, name = {
        "read": (queue, "_read_parts"),
        "turn": (job_queue, "_remove_turn"),
        "receipt": (queue, "_require_entry"),
    }[step]
    real = getattr(target, name)

    def cut(*args, **kwargs):
        real(*args, **kwargs)
        raise CrashDouble

    with monkeypatch.context() as patch:
        patch.setattr(target, name, cut)
        with pytest.raises(CrashDouble):
            claim_one(queue)
    restarted = open_queue(open_store(project_tmp, clock, "generation"), clock)
    assert restarted.recover() == job_queue.QueueRecovery(0, 0, 0)
    position = restarted.position(job(1), actor_id="first")
    assert position is not None and position.position == 1 and position.receipt.started_at is None
    assert claim_one(restarted).parts == PARTS


def test_missing_and_same_size_corrupt_files_fail_closed(project_tmp: Path) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)
    next(queue.spool_path.iterdir()).unlink()
    assert queue.recover().missing_settled == 1
    check_bytes(queue, 0)
    submit(queue, 2)
    path = next(queue.spool_path.iterdir())
    data = path.read_bytes()
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    assert queue.recover().missing_settled == 0
    refused = queue.claim_next(execution_seconds=12)
    assert isinstance(refused, QueueReceipt) and refused.reason == "queue_input_invalid"
    assert refused.started_at is None
    check_bytes(queue, 0)


def _crash_child(root: Path, point: str) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(root, clock, "generation"), clock)
    if point == "published":
        publish = queue._store_parts

        def crash_after_publish(spool_id, parts):
            publish(spool_id, parts)
            os._exit(91)

        queue._store_parts = crash_after_publish
        submit(queue, 1)
    else:
        claim_one(queue)
        os._exit(92)


@pytest.mark.parametrize("point", ["published", "claimed"])
def test_process_loss_and_restart(project_tmp: Path, point: str) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    if point == "claimed":
        submit(queue, 1)
    # The subprocess has no external resources. It exits immediately at the named durable cut.
    child = multiprocessing.get_context("spawn").Process(
        target=_crash_child, args=(project_tmp, point)
    )
    child.start()
    try:
        child.join(THREAD_LIMIT)
        assert child.exitcode == (91 if point == "published" else 92)
    finally:
        if child.is_alive():
            child.kill()
            child.join(THREAD_LIMIT)
        child.close()
    reopened = open_queue(open_store(project_tmp, clock, "generation"), clock)
    recovery = reopened.recover()
    if point == "published":
        assert recovery.orphans_removed == 1
        check_bytes(reopened, 0)
        assert submit(reopened, 1)[1]
    else:
        assert recovery == job_queue.QueueRecovery(0, 0, 0)
        assert reopened.claim_next(execution_seconds=12) is None
        pending = reopened.pending_claim()
        assert pending is not None and pending[1] == job(1)
        restored = reopened.restore_claim(pending[1], token=pending[2])
        assert isinstance(restored, QueueClaim) and restored.parts == PARTS
        assert restored.receipt.deadline_at == clock() + timedelta(seconds=12)


def test_partial_file_on_disk_full_is_not_accepted(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)

    def disk_full(_descriptor):
        raise OSError(errno.ENOSPC, "labelled disk double")

    with monkeypatch.context() as patch:
        patch.setattr(job_queue.os, "fsync", disk_full)
        with pytest.raises(QueueError, match="queue_disk_reserve"):
            submit(queue, 1)
    check_bytes(queue, 0)
    assert submit(queue, 1)[1]


def test_retired_file_sharing_failure_keeps_its_reservation(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ClockDouble()
    queue = open_queue(
        open_store(project_tmp, clock, "generation"), clock, disk_budget_bytes=SPOOL_BYTES
    )
    submit(queue, 1)

    def sharing_violation(_spool_id):
        raise PermissionError("labelled sharing-violation double")

    with monkeypatch.context() as patch:
        patch.setattr(queue, "_unlink", sharing_violation)
        receipt = queue.cancel_waiting(job(1), actor_id="first")
        assert receipt is not None and receipt.state == "cancelled"
        check_bytes(queue, SPOOL_BYTES)
        with pytest.raises(QueueError, match="queue_storage_budget"):
            submit(queue, 2)
    assert queue.recover().retired_removed == 1
    check_bytes(queue, 0)
    assert submit(queue, 2)[1]


def test_queue_queries_use_bounded_index_ranges(project_tmp: Path) -> None:
    store = open_store(project_tmp, ClockDouble(), "generation")
    with closing(sqlite3.connect(store.database_path)) as connection:
        queries = {
            "job_queue_waiting_actor": (
                "SELECT seq FROM job_queue_entries WHERE actor='first' AND started IS NULL "
                "AND finished IS NULL ORDER BY seq LIMIT 1"
            ),
            "job_queue_expiry": (
                "SELECT seq FROM job_queue_entries WHERE started IS NULL AND finished IS NULL "
                "AND expires<='2026' ORDER BY expires,seq LIMIT 1"
            ),
            "job_queue_read_expiry": (
                "SELECT seq FROM job_queue_entries WHERE started IS NULL AND finished IS NULL "
                "AND read_expires<='2026' ORDER BY read_expires,seq LIMIT 1"
            ),
            "job_queue_turn": "SELECT actor FROM job_queue_tenants ORDER BY head,ticket",
            "PRIMARY KEY": (
                "SELECT SUM(count) FROM job_queue_rank WHERE scope=0 AND depth=1 "
                "AND prefix>=X'00' AND prefix<X'ff'"
            ),
        }
        for index, sql in queries.items():
            details = [plan[3] for plan in connection.execute(f"EXPLAIN QUERY PLAN {sql}")]
            assert any(index in detail for detail in details), details


def test_fair_turn_and_fifo_with_thousand_jobs(project_tmp: Path) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    for index in range(1_000):
        submit(queue, index)
    submit(queue, 1_000, tenant="second")
    position = queue.position(job(1_000), actor_id="second")
    assert position is not None and position.position == 2
    assert claim_one(queue).receipt.job_id == job(0)
    assert claim_one(queue).receipt.job_id == job(1_000)
    assert claim_one(queue).receipt.job_id == job(1)
    queue.cancel_waiting(job(2), actor_id="first")
    assert claim_one(queue).receipt.job_id == job(3)


@settings(max_examples=24)
@given(actions=st.lists(st.tuples(st.integers(0, 4), st.integers(0, 6)), max_size=30))
def test_queue_operation_sequences(tmp_path_factory, actions: list[tuple[int, int]]) -> None:
    root = tmp_path_factory.mktemp("queue-property")
    clock = ClockDouble()
    queue = open_queue(open_store(root, clock, "generation"), clock, max_wait_seconds=2.0)
    seen: dict[int, str] = {}
    waiting: set[int] = set()
    running: dict[int, QueueClaim] = {}
    tenant_jobs: dict[str, list[int]] = {}
    turns: dict[str, tuple[int, int]] = {}
    last_round = 0

    def remove(item: int) -> None:
        waiting.remove(item)
        tenant = seen[item]
        tenant_jobs[tenant].remove(item)
        if not tenant_jobs[tenant]:
            del tenant_jobs[tenant]
            del turns[tenant]

    for op, index in actions:
        actor = f"tenant-{index % 3}"
        if op == 0:
            _, created = submit(queue, index, tenant=actor)
            assert created is (index not in seen)
            if created:
                waiting.add(index)
                seen[index] = actor
                if actor not in tenant_jobs:
                    tenant_jobs[actor] = []
                    turns[actor] = (last_round + 1, len(seen))
                tenant_jobs[actor].append(index)
        elif op == 1:
            receipt = queue.cancel_waiting(job(index), actor_id=actor)
            assert (receipt is not None) == (index in seen)
            if index in waiting:
                remove(index)
        elif op == 2:
            if waiting:
                tenant = min(turns, key=turns.__getitem__)
                expected = tenant_jobs[tenant][0]
                head, ticket = turns[tenant]
                outcome = queue.claim_next(execution_seconds=12)
                assert outcome is not None
                receipt = outcome.receipt if isinstance(outcome, QueueClaim) else outcome
                assert receipt.job_id == job(expected)
                remove(expected)
                if isinstance(outcome, QueueClaim):
                    assert expected not in running
                    running[expected] = outcome
                    last_round = head
                    if tenant in turns:
                        turns[tenant] = (head + 1, ticket)
            else:
                assert queue.claim_next(execution_seconds=12) is None
        elif op == 3:
            clock.advance(1)
            receipt = queue.expire_next()
            if receipt is not None:
                remove(int(receipt.job_id[4:], 16))
        elif index in running:
            queue.finish(
                running.pop(index), state=GenerationJobState.FAILED, reason="test_finished"
            )
        assert all(queue.position(job(item), actor_id=seen[item]) is not None for item in seen)
        order = sorted(
            (head + offset, ticket, item)
            for tenant, (head, ticket) in turns.items()
            for offset, item in enumerate(tenant_jobs[tenant])
        )
        for position, (_, _, item) in enumerate(order, start=1):
            snapshot = queue.position(job(item), actor_id=seen[item])
            assert snapshot is not None and snapshot.position == position
        check_bytes(queue, (len(waiting) + len(running)) * SPOOL_BYTES)

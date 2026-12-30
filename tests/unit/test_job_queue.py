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
    CorrectionServiceSettings,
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
    "fairness": "tenant_fifo",
}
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
    root: Path, clock: ClockDouble, kind: str
) -> GenerationJobStore | CorrectionJobStore:
    if kind == "generation":
        return GenerationJobStore(
            root,
            "generation.sqlite",
            "generation-artifacts",
            GenerationStoreLimits(20_000, 60, 60, 4, "resume", 4, 4),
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
    return store.waiting_queue(CorrectionServiceSettings.model_construct(queue=config), clock=clock)


def job(index: int) -> str:
    return f"gen-{index:024x}"


def submit(queue: DurableJobQueue, index: int, *, tenant: str = "first", **overrides: Any):
    arguments = {
        "job_id": job(index),
        "actor_id": tenant,
        "idempotency_key": f"key-{index}",
        "request_sha256": REQUEST,
        "parts": PARTS,
    }
    return queue.accept(**(arguments | overrides))


def claim_one(queue: DurableJobQueue, seconds: float = 12) -> QueueClaim:
    result = queue.claim_next(execution_seconds=seconds)
    assert isinstance(result, QueueClaim)
    return result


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
    with pytest.raises(QueueError, match="queue_disk_reserve"):
        submit(queue, 1)
    check_bytes(queue, 0)
    free += 1
    assert submit(queue, 1)[1]
    assert submit(queue, 1)[1] is False
    with pytest.raises(QueueError, match="queue_storage_budget"):
        submit(queue, 2, parts=(b"a",))
    check_bytes(queue, SPOOL_BYTES)
    queue.cancel_waiting(job(1), actor_id="first")
    check_bytes(queue, 0)
    assert submit(queue, 2)[1]


def test_execution_budget_refusal_leaves_job_waiting(project_tmp: Path) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
    submit(queue, 1)
    for invalid in (0, -1, True, float("inf"), float("nan"), 1e-9):
        with pytest.raises(ValueError, match="queue execution budget"):
            queue.claim_next(execution_seconds=invalid)
    check_bytes(queue, SPOOL_BYTES)
    receipt = claim_one(queue, seconds=27).receipt
    assert receipt.deadline_at == clock() + timedelta(seconds=27)


def test_idempotency_binds_order_owner_and_terminal_result(project_tmp: Path) -> None:
    clock = ClockDouble()
    queue = open_queue(open_store(project_tmp, clock, "generation"), clock)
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
            "job_queue_turn": "SELECT actor FROM job_queue_tenants ORDER BY head,ticket LIMIT 1",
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

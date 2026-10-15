"""S4: local stores, ``scaling.max_replicas`` and the per-host instance lock (decision 371).

Pre-mortem classes: 1 (a second replica's restart recovery fails the first one's live jobs),
3 (two processes against one SQLite store) and 12 (a store on a network filesystem, where
the lock gives no exclusion).
"""

from __future__ import annotations

import asyncio
import gc
import os
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml
from pydantic import ValidationError
from test_correction_runtime import composed_runtime
from test_generation_jobs_api import build_app as build_generation_app
from test_generation_jobs_api import limits as generation_api_limits

from image_correction import gpu_lease
from image_correction import store_instance as instance_module
from image_correction.candidate_coordinator import CandidateReviewDecision
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.config import ConfigurationError, RuntimeSettings, load_runtime_settings
from image_correction.correction_jobs import CorrectionJobState, CorrectionJobStore
from image_correction.correction_jobs_api import (
    DurableCorrectionDispatcher,
    create_correction_jobs_app,
)
from image_correction.correction_runtime import CorrectionRuntimeAdmissionError
from image_correction.gemini_call_ledger import GeminiCallLedger
from image_correction.generation_jobs import GenerationJobState, GenerationJobStore
from image_correction.generation_pipeline import GenerationPipelineError, GenerationSubmission
from image_correction.gpu_lease import GpuLeaseManager
from image_correction.knowledge_store import KnowledgeStore as SqliteKnowledgeStore
from image_correction.store_instance import (
    INSTANCE_LOCK_SUFFIX,
    ServiceInstanceConflictError,
    StoreLocalityError,
    ensure_store_instance,
    hold_store_instance,
    require_local_linux_mount,
    require_local_store_directory,
    require_local_windows_volume,
)
from image_correction.store_interfaces import (
    BudgetLedger,
    GpuLedger,
    IdempotencyStore,
    JobStore,
    KnowledgeStore,
)
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    build_store,
    make_service,
    pipeline_settings,
)

ROOT = Path(__file__).resolve().parents[2]

# Child process: hold the store's lock until a line arrives on stdin, then release it.
HOLDER = (
    "import sys\n"
    "from pathlib import Path\n"
    "from image_correction.store_instance import hold_store_instance\n"
    "hold = hold_store_instance(Path(sys.argv[1]))\n"
    "print('held', flush=True)\n"
    "sys.stdin.readline()\n"
    "hold.release()\n"
)
# Child process: try the lock once and report the outcome.
PROBE = (
    "import sys\n"
    "from pathlib import Path\n"
    "from image_correction.store_instance import ServiceInstanceConflictError\n"
    "from image_correction.store_instance import hold_store_instance\n"
    "try:\n"
    "    hold_store_instance(Path(sys.argv[1])).release()\n"
    "except ServiceInstanceConflictError:\n"
    "    print('conflict')\n"
    "else:\n"
    "    print('held')\n"
)


def _environment(scratch: Path) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "TEMP": str(scratch),
        "TMP": str(scratch),
    }


@contextmanager
def _holder(database: Path) -> Iterator[subprocess.Popen[bytes]]:
    child = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(database)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=_environment(database.parent),
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == b"held"
        yield child
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)
        for stream in (child.stdin, child.stdout):
            if stream is not None:
                stream.close()


def _release_holder(child: subprocess.Popen[bytes]) -> None:
    assert child.stdin is not None
    child.stdin.write(b"\n")
    child.stdin.flush()
    assert child.wait(timeout=10) == 0


def _probe(database: Path) -> str:
    completed = subprocess.run(
        [sys.executable, "-c", PROBE, str(database)],
        capture_output=True,
        env=_environment(database.parent),
        timeout=60,
        check=True,
    )
    return completed.stdout.decode().strip()


def _database(tmp_path: Path) -> Path:
    directory = tmp_path / "store"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "jobs.sqlite3"


# --- class 3: one process per store -------------------------------------------------------


def test_a_second_process_is_refused_until_the_holder_releases(tmp_path: Path) -> None:
    database = _database(tmp_path)
    with _holder(database) as child:
        with pytest.raises(ServiceInstanceConflictError, match="another process"):
            hold_store_instance(database)
        _release_holder(child)
    hold = hold_store_instance(database)
    assert hold.held
    hold.release()
    assert (database.parent / f"{database.name}{INSTANCE_LOCK_SUFFIX}").is_file()


def test_a_killed_holder_never_strands_the_store(tmp_path: Path) -> None:
    database = _database(tmp_path)
    with _holder(database) as child:
        child.kill()
        child.wait(timeout=10)
    # The OS drops the lock with the process; poll its (Windows) release latency, bounded.
    deadline = time.monotonic() + 10.0
    while True:
        try:
            hold_store_instance(database).release()
            return
        except ServiceInstanceConflictError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


def test_holders_in_one_process_share_the_lock_until_the_last_release(tmp_path: Path) -> None:
    database = _database(tmp_path)
    first, second = hold_store_instance(database), hold_store_instance(database)
    first.release()
    first.release()  # idempotent: never drops the other holder's share
    assert not first.held and second.held
    assert _probe(database) == "conflict"
    second.release()
    assert _probe(database) == "held"


def test_a_dropped_holder_releases_at_garbage_collection(tmp_path: Path) -> None:
    database = _database(tmp_path)
    hold = hold_store_instance(database)
    assert _probe(database) == "conflict"
    del hold
    gc.collect()
    assert _probe(database) == "held"


def test_two_store_paths_lock_independently(tmp_path: Path) -> None:
    one, other = _database(tmp_path), tmp_path / "store" / "other.sqlite3"
    with _holder(one):
        hold = hold_store_instance(other)
        hold.release()


@pytest.mark.skipif(sys.platform == "win32", reason="an open file cannot be replaced on Windows")
def test_a_replaced_lock_file_is_refused(tmp_path: Path) -> None:
    database = _database(tmp_path)
    hold = hold_store_instance(database)
    try:
        replacement = database.parent / "replacement"
        replacement.write_bytes(b"")
        os.replace(replacement, database.parent / f"{database.name}{INSTANCE_LOCK_SUFFIX}")
        with pytest.raises(ServiceInstanceConflictError, match="replaced"):
            hold_store_instance(database)
    finally:
        hold.release()


# --- class 1: refused before recovery, the live owner's jobs untouched -------------------


@pytest.mark.asyncio
async def test_generation_start_is_refused_before_recovery_touches_live_jobs(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path / "generation")
    job, created = store.create_job(
        actor_id="actor-a",
        idempotency_key="k",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    assert created and job.state is GenerationJobState.ACCEPTED
    service, _, _ = make_service(tmp_path, store=store, clock=lambda: NOW)
    with _holder(store.database_path) as child:
        with pytest.raises(ServiceInstanceConflictError):
            await service.start()
        live = store.get_job(job.job_id)
        assert live is not None and live.state is GenerationJobState.ACCEPTED
        _release_holder(child)
    # Once the other process has gone, this process owns recovery and ends the job.
    recovered = await service.start()
    assert [(job_id, state) for job_id, state, _ in recovered] == [
        (job.job_id, GenerationJobState.FAILED)
    ]
    await service.aclose()
    assert _probe(store.database_path) == "held"


class _RecordingStore:
    """Test double: a correction store that records whether recovery ran."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.recoveries = 0

    def recover_interrupted(self, **_: object) -> tuple[object, ...]:
        self.recoveries += 1
        raise _RecoveryReachedError


class _RecoveryReachedError(Exception):
    """Stops ``recover`` right after the store's recovery ran (test-only)."""


async def _closed() -> None:
    return None


@pytest.mark.asyncio
async def test_correction_recovery_is_refused_while_another_process_serves_the_store(
    tmp_path: Path,
) -> None:
    store = _RecordingStore(_database(tmp_path))
    runtime = SimpleNamespace(store=store, settle_recovered_automatic=None, close=_closed)
    dispatcher = DurableCorrectionDispatcher(
        runtime=cast(Any, runtime),
        planning_factory=cast(Any, None),
        max_concurrent_jobs=1,
        max_queue_jobs=1,
        shutdown_timeout_seconds=5.0,
    )
    with _holder(store.database_path) as child:
        with pytest.raises(ServiceInstanceConflictError):
            await dispatcher.recover()
        assert store.recoveries == 0
        _release_holder(child)
    with pytest.raises(_RecoveryReachedError):
        await dispatcher.recover()
    assert store.recoveries == 1
    assert _probe(store.database_path) == "conflict"
    await dispatcher.close()
    assert _probe(store.database_path) == "held"


def _dispatcher(store: _RecordingStore) -> DurableCorrectionDispatcher:
    runtime = SimpleNamespace(store=store, settle_recovered_automatic=None, close=_closed)
    return DurableCorrectionDispatcher(
        runtime=cast(Any, runtime),
        planning_factory=cast(Any, None),
        max_concurrent_jobs=1,
        max_queue_jobs=1,
        shutdown_timeout_seconds=5.0,
    )


# --- review S4 F1: a released hold is never trusted again --------------------------------


def test_the_lock_is_taken_again_after_the_last_release_in_one_process(tmp_path: Path) -> None:
    # Review S4 F9 (mutant R1): the last release must drop the registry entry, or a new hold
    # in this process would reuse a closed descriptor.
    database = _database(tmp_path)
    first = hold_store_instance(database)
    first.release()
    assert not first.held
    assert _probe(database) == "held"
    again = hold_store_instance(database)
    assert again.held and not first.held
    assert _probe(database) == "conflict"
    again.release()
    assert _probe(database) == "held"


def test_ensure_store_instance_keeps_a_valid_hold_and_replaces_a_released_one(
    tmp_path: Path,
) -> None:
    database = _database(tmp_path)
    hold = ensure_store_instance(None, database)
    assert ensure_store_instance(hold, database) is hold
    hold.release()
    with _holder(database), pytest.raises(ServiceInstanceConflictError):
        ensure_store_instance(hold, database)
    renewed = ensure_store_instance(hold, database)
    assert renewed is not hold and renewed.held
    renewed.release()


@pytest.mark.asyncio
async def test_a_restarted_generation_service_is_refused_while_another_process_holds_the_store(
    tmp_path: Path,
) -> None:
    # Review S4 F1 input: start, aclose, another process takes the store, start again.
    store = build_store(tmp_path / "generation")
    service, _, _ = make_service(tmp_path, store=store, clock=lambda: NOW)
    assert await service.start() == ()
    await service.aclose()
    job, created = store.create_job(
        actor_id="actor-a",
        idempotency_key="k",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    assert created
    with _holder(store.database_path):
        with pytest.raises(ServiceInstanceConflictError):
            await service.start()
        live = store.get_job(job.job_id)
        assert live is not None and live.state is GenerationJobState.ACCEPTED


@pytest.mark.asyncio
async def test_a_closed_correction_dispatcher_never_recovers_or_locks_again(
    tmp_path: Path,
) -> None:
    # Review S4 N1: a dispatcher is single-use, so another process may serve the store after
    # its close and this one never recovers over it.
    store = _RecordingStore(_database(tmp_path))
    dispatcher = _dispatcher(store)
    with pytest.raises(_RecoveryReachedError):
        await dispatcher.recover()
    await dispatcher.close()
    with (
        _holder(store.database_path),
        pytest.raises(CorrectionRuntimeAdmissionError, match="closing"),
    ):
        await dispatcher.recover()
    with pytest.raises(CorrectionRuntimeAdmissionError, match="closing"):
        await dispatcher.recover()
    assert store.recoveries == 1
    assert _probe(store.database_path) == "held"
    await dispatcher.close()
    assert _probe(store.database_path) == "held"


ACTOR = "actor-a"


class _RestartingStore:
    """Test double: recovery succeeds; every runnable snapshot after the first holds one
    automatic job that is queued for candidates (the review S4 N1 input)."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.recoveries = 0
        self.snapshots = 0
        self.job = SimpleNamespace(
            job_id="job-restarted",
            actor_id=ACTOR,
            state=CorrectionJobState.CANDIDATE_QUEUED,
            candidate_review_mode="automatic",
            etag="etag-1",
        )

    def recover_interrupted(self, **_: object) -> tuple[object, ...]:
        self.recoveries += 1
        return ()

    def auto_reference_purge_targets(self, **_: object) -> tuple[str, ...]:
        return ()

    def automatic_resting_jobs(self, **_: object) -> tuple[object, ...]:
        return ()

    def runnable_jobs(self) -> tuple[object, ...]:
        self.snapshots += 1
        return () if self.snapshots == 1 else (self.job,)

    def get_job(self, job_id: str) -> object:
        return self.job if job_id == self.job.job_id else None


class _BlockingRuntime:
    """Test double: candidates run until the test releases them; every store write and task
    start of the dispatcher is recorded."""

    def __init__(self, store: _RestartingStore) -> None:
        self.store = store
        self.settle_recovered_automatic = None
        self.started = asyncio.Event()
        self.finish = asyncio.Event()
        self.running = 0
        self.writes: list[str] = []

    async def run_candidates(self, job_id: str, *, expected_etag: str) -> None:
        self.running += 1
        self.started.set()
        try:
            await self.finish.wait()
        finally:
            self.running -= 1

    async def interrupt_cancelled(self, job_id: str) -> None:
        self.writes.append(f"interrupt:{job_id}")

    def record_background_failure(self, job_id: str) -> None:
        self.writes.append(f"failed:{job_id}")

    def request_cancel(self, job_id: str, **_: object) -> object:
        self.writes.append(f"cancel:{job_id}")
        return self.store.job

    def review_candidate(self, job_id: str, **_: object) -> object:
        self.writes.append(f"review:{job_id}")
        return self.store.job

    def authorize_registered_candidates(self, job_id: str, **_: object) -> object:
        self.writes.append(f"authorize:{job_id}")
        return self.store.job

    async def close(self) -> None:
        return None


def _restarting_dispatcher(tmp_path: Path) -> tuple[DurableCorrectionDispatcher, _BlockingRuntime]:
    runtime = _BlockingRuntime(_RestartingStore(_database(tmp_path)))
    dispatcher = DurableCorrectionDispatcher(
        runtime=cast(Any, runtime),
        planning_factory=cast(Any, None),
        max_concurrent_jobs=1,
        max_queue_jobs=1,
        shutdown_timeout_seconds=5.0,
    )
    return dispatcher, runtime


@pytest.mark.asyncio
async def test_a_recovery_after_close_starts_no_job_and_the_lock_never_outlives_one(
    tmp_path: Path,
) -> None:
    # Review S4 N1 input: recover, close, recover, close. On 28440724 the second recovery
    # took the lock again and started the queued job, and the second close released the lock
    # while that job still ran.
    dispatcher, runtime = _restarting_dispatcher(tmp_path)
    database = runtime.store.database_path
    await dispatcher.recover()
    assert _probe(database) == "conflict"
    await dispatcher.close()
    assert _probe(database) == "held"
    with pytest.raises(CorrectionRuntimeAdmissionError, match="closing"):
        await dispatcher.recover()
    await asyncio.sleep(0)
    assert (runtime.store.recoveries, runtime.store.snapshots) == (1, 1)
    assert not runtime.started.is_set() and runtime.running == 0
    await dispatcher.close()
    assert runtime.running == 0 and runtime.writes == []
    assert _probe(database) == "held"


@pytest.mark.asyncio
async def test_a_recovery_queued_ahead_of_the_close_drain_is_refused(tmp_path: Path) -> None:
    # Sibling of N1: close has begun but its drain waits for the dispatcher lock behind a
    # recovery; that recovery must not run (the drain would cancel its jobs mid-start).
    dispatcher, runtime = _restarting_dispatcher(tmp_path)
    runtime.store.snapshots = 1  # the first snapshot already holds the queued job
    async with dispatcher._lock:
        recovering = asyncio.create_task(dispatcher.recover())
        await asyncio.sleep(0)
        closing = asyncio.create_task(dispatcher.close())
        for _ in range(3):
            await asyncio.sleep(0)
    with pytest.raises(CorrectionRuntimeAdmissionError, match="closing"):
        await recovering
    await closing
    assert runtime.store.recoveries == 0 and not runtime.started.is_set()
    assert _probe(runtime.store.database_path) == "held"


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["cancel", "accept", "reject", "authorize"])
async def test_a_closed_correction_dispatcher_refuses_every_store_write_and_task_start(
    tmp_path: Path, entry: str
) -> None:
    # Sibling of N1: a cancel would start an interrupt task, a review or authorization would
    # write the store, after the drain and without the store's lock.
    dispatcher, runtime = _restarting_dispatcher(tmp_path)
    await dispatcher.recover()
    await dispatcher.close()
    job_id, etag = runtime.store.job.job_id, runtime.store.job.etag
    calls = {
        "cancel": lambda: dispatcher.cancel(job_id, expected_etag=etag, actor_id=ACTOR),
        "accept": lambda: dispatcher.review_candidate(
            job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=etag, actor_id=ACTOR
        ),
        "reject": lambda: dispatcher.review_candidate(
            job_id, decision=CandidateReviewDecision.REJECT, expected_etag=etag, actor_id=ACTOR
        ),
        "authorize": lambda: dispatcher.authorize_candidates(
            job_id,
            authorization=cast(Any, SimpleNamespace(authorization_id="authorization-1")),
            expected_etag=etag,
            actor_id=ACTOR,
        ),
    }
    with pytest.raises(CorrectionRuntimeAdmissionError, match="closing"):
        await calls[entry]()
    await asyncio.sleep(0)
    assert runtime.writes == [] and not runtime.started.is_set()
    assert _probe(runtime.store.database_path) == "held"


@pytest.mark.asyncio
async def test_a_restarted_generation_service_releases_the_lock_only_after_its_runners(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review S4 N1 sweep, the same sequence on generation: start, aclose with a running job,
    # start, aclose. The restart recovers under a lock taken again but starts no work (the
    # interrupted job stays open for the next process, admission stays closed), and the
    # second aclose releases only with no runner of this service alive.
    settings = pipeline_settings()
    stages = ScriptedStages(settings)
    entered = asyncio.Event()

    async def stall(_context: Any, _call: Any) -> None:
        entered.set()
        await asyncio.Event().wait()

    stages.on_generate = stall
    store = build_store(tmp_path / "generation", interruption_policy="resume")
    service, _, _ = make_service(
        tmp_path, stages, settings=settings, store=store, clock=lambda: NOW
    )
    await service.start()
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="restart-key",
        submission=GenerationSubmission(prompt=stages.plan_text, n=4),
    )
    await asyncio.wait_for(entered.wait(), timeout=30)
    await asyncio.wait_for(service.aclose(), timeout=30)
    assert _probe(store.database_path) == "held"
    live_at_release: list[int] = []
    release = instance_module._release

    def recording_release(key: str) -> None:
        live_at_release.append(sum(1 for task in service._runners if not task.done()))
        release(key)

    monkeypatch.setattr(instance_module, "_release", recording_release)
    assert await service.start() == ()
    assert _probe(store.database_path) == "conflict"
    with pytest.raises(GenerationPipelineError, match="service_closing"):
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="after-restart",
            submission=GenerationSubmission(prompt=stages.plan_text, n=4),
        )
    assert not any(not task.done() for task in service._runners)
    left = store.get_job(job.job_id)
    assert left is not None and left.state is GenerationJobState.GENERATING
    await asyncio.wait_for(service.aclose(), timeout=30)
    assert live_at_release == [0]
    assert _probe(store.database_path) == "held"


def test_a_collection_inside_the_registry_lock_cannot_deadlock(tmp_path: Path) -> None:
    # Sibling of F1: a dropped hold's finalizer can run on the same thread while the registry
    # lock is held (a collection during an allocation there); it must re-enter, not block.
    database = _database(tmp_path)
    keep = hold_store_instance(database)
    errors: list[BaseException] = []

    def drop_inside_the_lock() -> None:
        try:
            with instance_module._REGISTRY_LOCK:
                dropped = hold_store_instance(database)
                del dropped
                gc.collect()
        except BaseException as error:  # reported to the test thread
            errors.append(error)

    worker = threading.Thread(target=drop_inside_the_lock, daemon=True)
    worker.start()
    worker.join(timeout=30)
    assert not worker.is_alive(), "the finalizer deadlocked on the registry lock"
    assert not errors
    assert keep.held and _probe(database) == "conflict"
    keep.release()
    assert _probe(database) == "held"


def test_a_collection_while_a_new_share_is_taken_keeps_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review S4 N2: the new share is counted before the hold object is allocated, so a
    # collection that finalizes the only other (dropped) holder right then cannot unlock.
    database = _database(tmp_path)
    initialize = instance_module.StoreInstanceHold.__init__

    def collect_first(self: Any, *args: Any) -> None:
        gc.collect()
        initialize(self, *args)

    # No automatic collection may free the dropped holder before the new share is taken.
    gc.disable()
    try:
        dropped = hold_store_instance(database)
        cycle: list[object] = [dropped]
        cycle.append(cycle)  # only a collection frees it
        gone = weakref.ref(dropped)
        del dropped, cycle
        monkeypatch.setattr(instance_module.StoreInstanceHold, "__init__", collect_first)
        fresh = hold_store_instance(database)
    finally:
        gc.enable()
    assert gone() is None, "the dropped holder was collected inside the new share"
    assert fresh.held and _probe(database) == "conflict"
    fresh.release()
    assert _probe(database) == "held"


def test_a_released_hold_is_not_reused_while_another_holder_keeps_the_lock(
    tmp_path: Path,
) -> None:
    # The N3 reuse check still requires this hold's own share, not only a registered lock.
    database = _database(tmp_path)
    first, other = ensure_store_instance(None, database), hold_store_instance(database)
    first.release()
    renewed = ensure_store_instance(first, database)
    assert renewed is not first and renewed.held
    other.release()
    assert renewed.held and _probe(database) == "conflict"
    renewed.release()
    assert _probe(database) == "held"


@pytest.mark.skipif(sys.platform == "win32", reason="an open file cannot be replaced on Windows")
def test_a_kept_hold_on_a_replaced_lock_file_is_refused(tmp_path: Path) -> None:
    # Review S4 N3: a hold reused by a second recovery is checked like every new share.
    database = _database(tmp_path)
    hold = ensure_store_instance(None, database)
    try:
        replacement = database.parent / "replacement"
        replacement.write_bytes(b"")
        os.replace(replacement, database.parent / f"{database.name}{INSTANCE_LOCK_SUFFIX}")
        with pytest.raises(ServiceInstanceConflictError, match="replaced"):
            ensure_store_instance(hold, database)
    finally:
        hold.release()


def test_a_kept_hold_is_checked_against_its_lock_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review S4 N3 on every platform: reuse asks the same replaced-file question of the
    # kept descriptor and the lock path (simulated here; Windows cannot replace the file).
    database = _database(tmp_path)
    hold = ensure_store_instance(None, database)
    asked: list[Path] = []

    def replaced(_descriptor: int, path: Path) -> bool:
        asked.append(path)
        return False

    try:
        monkeypatch.setattr(gpu_lease, "_same_file", replaced)
        with pytest.raises(ServiceInstanceConflictError, match="replaced"):
            ensure_store_instance(hold, database)
        assert asked == [database.parent.resolve() / f"{database.name}{INSTANCE_LOCK_SUFFIX}"]
    finally:
        monkeypatch.undo()
        hold.release()
    assert _probe(database) == "held"


# --- review S4 F8: a failed startup releases the lock now -------------------------------


class _RecoveryFailedError(Exception):
    """A recovery failure injected by the test (test-only)."""


@pytest.mark.asyncio
async def test_a_failed_generation_startup_releases_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = build_store(tmp_path / "generation")
    service, _, _ = make_service(tmp_path, store=store, clock=lambda: NOW)

    def fail(**_: object) -> None:
        raise _RecoveryFailedError

    monkeypatch.setattr(store, "recover_interrupted", fail)
    app = build_generation_app(service)
    with pytest.raises(_RecoveryFailedError):
        async with app.router.lifespan_context(app):
            pass
    # The service is still referenced, so only a deterministic release frees the store.
    assert _probe(store.database_path) == "held"


@pytest.mark.asyncio
async def test_a_failed_correction_startup_releases_the_lock(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = composed_runtime(project_tmp)

    def fail(**_: object) -> None:
        raise _RecoveryFailedError

    monkeypatch.setattr(runtime.store, "recover_interrupted", fail)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=generation_api_limits(),
        planning_factory=cast(Any, lambda *_: None),
        review_resolver=lambda *_: None,
        review_importer=lambda *_: ("unused", False),
        authorize_request=lambda _request: "actor-a",
    )
    with pytest.raises(_RecoveryFailedError):
        async with app.router.lifespan_context(app):
            pass
    assert _probe(runtime.store.database_path) == "held"


@pytest.mark.asyncio
async def test_a_failed_stage_close_still_releases_the_generation_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Both services release after their drain even when a later close fails (S4 F8).
    store = build_store(tmp_path / "generation")
    service, stages, _ = make_service(tmp_path, store=store, clock=lambda: NOW)

    async def fail() -> None:
        raise _RecoveryFailedError

    monkeypatch.setattr(stages, "aclose", fail)
    await service.start()
    assert _probe(store.database_path) == "conflict"
    with pytest.raises(_RecoveryFailedError):
        await service.aclose()
    assert _probe(store.database_path) == "held"


# --- class 12: the store directory must be local ------------------------------------------

MOUNTINFO = "\n".join(
    [
        "22 1 8:1 / / rw - ext4 /dev/sda1 rw",
        "40 22 0:50 / /srv/project rw - ext4 /dev/sdb1 rw",
        "41 22 0:51 / /srv/project/runs rw - {kind} server:/export rw",
    ]
)


@pytest.mark.parametrize("kind", sorted(gpu_lease._NETWORK_FILESYSTEMS))
def test_every_network_filesystem_is_refused_for_a_store(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(gpu_lease, "_read_mountinfo", lambda: MOUNTINFO.format(kind=kind))
    with pytest.raises(StoreLocalityError, match=f"local filesystem, not {kind}"):
        require_local_linux_mount("/srv/project/runs/correction")
    require_local_linux_mount("/srv/project/.tmp/correction")


@pytest.mark.parametrize(
    "kind",
    [
        # Review S4 F3: FUSE, virtual and unknown types were admitted by the denylist.
        "fuse.rclone",
        "fuse.s3fs",
        "fuse.juicefs",
        "fuse.ceph-fuse",
        "fuse.gcsfuse",
        "fuse.sshfs",
        "fuse",
        "fuseblk",
        "virtiofs",
        "9p",
        "vboxsf",
        "lustre",
        "made-up-fs",
        "EXT4",
        "ext4.x",
    ],
)
def test_a_store_on_any_type_outside_the_local_allowlist_is_refused(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(gpu_lease, "_read_mountinfo", lambda: MOUNTINFO.format(kind=kind))
    with pytest.raises(StoreLocalityError, match="local filesystem, not "):
        require_local_linux_mount("/srv/project/runs/correction")


@pytest.mark.parametrize("kind", sorted(instance_module._LOCAL_LINUX_FILESYSTEMS))
def test_every_allowlisted_local_type_is_admitted(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(gpu_lease, "_read_mountinfo", lambda: MOUNTINFO.format(kind=kind))
    require_local_linux_mount("/srv/project/runs/correction")


def test_the_local_allowlist_shares_no_type_with_the_network_list() -> None:
    assert not instance_module._LOCAL_LINUX_FILESYSTEMS & gpu_lease._NETWORK_FILESYSTEMS
    assert not any(kind.startswith("fuse") for kind in instance_module._LOCAL_LINUX_FILESYSTEMS)


@pytest.mark.parametrize("failure", ["unreadable", "malformed", "empty"])
def test_unverifiable_linux_store_locality_fails_closed(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    def read() -> str:
        if failure == "unreadable":
            raise OSError("test-owned procfs denied")
        return "garbage" if failure == "malformed" else ""

    monkeypatch.setattr(gpu_lease, "_read_mountinfo", read)
    with pytest.raises(StoreLocalityError, match="cannot be verified"):
        require_local_linux_mount("/srv/project/runs")


@pytest.mark.parametrize(
    "target",
    [
        "\\\\server\\share\\runs",
        "\\\\?\\UNC\\server\\share\\runs",
        "\\\\?\\unc\\server\\share\\runs",
        "//server/share/runs",
        # Gemini review case B: mixed separators after the prefix are still a share.
        "\\\\?\\UNC/server/share/runs",
        "//?/UNC/server/share/runs",
        "\\\\.\\UNC\\server\\share\\runs",
    ],
)
def test_windows_network_share_is_refused_without_a_volume_lookup(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    def lookup(_: str) -> int:
        raise AssertionError("a share must be refused before any volume lookup")

    monkeypatch.setattr(instance_module, "windows_drive_type", lookup)
    with pytest.raises(StoreLocalityError, match="network share"):
        require_local_windows_volume(target)


@pytest.mark.parametrize(
    "drive_type, local",
    [(0, False), (1, False), (2, True), (3, True), (4, False), (5, False), (6, True)],
)
def test_windows_store_volume_must_be_local(
    monkeypatch: pytest.MonkeyPatch, drive_type: int, local: bool
) -> None:
    seen: list[str] = []

    def lookup(target: str) -> int:
        seen.append(target)
        return drive_type

    monkeypatch.setattr(instance_module, "windows_drive_type", lookup)
    if local:
        # Gemini review case A: the "\\?\" prefix reaches the Win32 call, which needs it
        # for a path longer than MAX_PATH.
        require_local_windows_volume("\\\\?\\D:\\project\\runs")
        require_local_windows_volume("D:/project/runs")
        assert seen == ["\\\\?\\D:\\project\\runs", "D:\\project\\runs"]
        return
    with pytest.raises(StoreLocalityError, match="local volume"):
        require_local_windows_volume("D:\\project\\runs")


def test_windows_volume_lookup_failure_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def lookup(_: str) -> int:
        raise OSError("test-owned lookup failure")

    monkeypatch.setattr(instance_module, "windows_drive_type", lookup)
    with pytest.raises(StoreLocalityError, match="cannot be verified"):
        require_local_windows_volume("D:\\project\\runs")


@pytest.mark.skipif(sys.platform != "win32", reason="real Win32 volume lookup")
def test_the_real_windows_volume_of_a_test_store_is_local(tmp_path: Path) -> None:
    assert instance_module.windows_drive_type(str(tmp_path)) in {2, 3, 6}
    require_local_store_directory(tmp_path)
    # Case A: a long path is only reachable with the prefix, which must survive the check.
    top = Path("\\\\?\\" + str(tmp_path)) / ("d" * 120)
    deep = top / ("e" * 120) / ("f" * 120)
    os.makedirs(deep)
    try:
        assert len(str(deep)) > 260
        assert instance_module.windows_drive_type(str(deep)) in {2, 3, 6}
        require_local_windows_volume(str(deep))
    finally:
        # Removed here: a cleanup without the prefix may not reach a path this long.
        for level in (deep, deep.parent, top):
            os.rmdir(level)


def test_the_lock_sits_next_to_the_resolved_database_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Gemini review P1: a symlinked database file locks where the data lives, so both of
    # its names exclude each other.
    data = _database(tmp_path)
    data.write_bytes(b"")
    links = tmp_path / "links"
    links.mkdir()
    alias = links / "alias.sqlite3"
    try:
        alias.symlink_to(data)
    except OSError as error:
        if getattr(error, "winerror", None) != 1314:  # no symlink privilege on Windows
            raise
        resolve = Path.resolve

        def resolved(path: Path, strict: bool = False) -> Path:
            return data if path == alias else resolve(path, strict=strict)

        monkeypatch.setattr(Path, "resolve", resolved)
    hold = hold_store_instance(alias)
    try:
        assert (data.parent / f"{data.name}{INSTANCE_LOCK_SUFFIX}").is_file()
        assert not (links / f"alias.sqlite3{INSTANCE_LOCK_SUFFIX}").exists()
        second = hold_store_instance(data)  # the same process lock, shared
        second.release()
        assert hold.held
    finally:
        hold.release()


def test_an_unsupported_platform_cannot_prove_locality(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(StoreLocalityError, match="this platform"):
        require_local_store_directory(Path("/srv/project/runs"))


def test_a_remote_store_is_refused_before_any_lock_file_exists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database = _database(tmp_path)
    if sys.platform == "win32":
        monkeypatch.setattr(instance_module, "windows_drive_type", lambda _: 4)
    else:
        monkeypatch.setattr(gpu_lease, "_read_mountinfo", lambda: "22 1 0:9 / / rw - nfs4 s:/ rw")
    with pytest.raises(StoreLocalityError):
        hold_store_instance(database)
    assert not (database.parent / f"{database.name}{INSTANCE_LOCK_SUFFIX}").exists()


# --- scaling.max_replicas -----------------------------------------------------------------

# Independent oracle (scaling note section 4 table): the stores each process kind keeps.
STATEFUL_PROFILES = {
    "configs/services/correction.example.yaml": ("JobStore", "IdempotencyStore", "BudgetLedger"),
    "configs/services/knowledge.example.yaml": ("KnowledgeStore",),
    "configs/evaluation/r3-gen-8gb.example.yaml": (
        "JobStore",
        "IdempotencyStore",
        "KnowledgeStore",
        "BudgetLedger",
    ),
}
STATELESS_PROFILES = (
    "configs/services/sam3.example.yaml",
    "configs/services/editor-sdxl.example.yaml",
    "configs/services/vlm.example.yaml",
    "configs/services/embedding.example.yaml",
    "configs/services/dino.example.yaml",
)


def _with_scaling(relative: str, scaling: object) -> RuntimeSettings:
    # The committed profile, revalidated with another ``scaling`` (the loader validates
    # the same model, and only accepts files below ``configs/``).
    payload = load_runtime_settings(relative, ROOT).settings.model_dump(mode="python")
    payload["scaling"] = scaling
    return RuntimeSettings.model_validate(payload)


def test_every_tracked_runtime_profile_declares_one_replica() -> None:
    swept = 0
    for path in sorted((ROOT / "configs").rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or "service_profile" not in raw:
            continue
        swept += 1
        assert raw.get("scaling") == {"max_replicas": 1}, path.name
    assert swept >= 41


@pytest.mark.parametrize("relative", sorted(STATEFUL_PROFILES))
def test_more_replicas_are_refused_naming_the_local_stores(relative: str) -> None:
    """``RuntimeSettings.validate_replicas_against_local_stores`` refuses the scaling bound."""
    settings = load_runtime_settings(relative, ROOT).settings
    assert settings.replication().local_stores == STATEFUL_PROFILES[relative]
    with pytest.raises(ValidationError) as refused:
        _with_scaling(relative, {"max_replicas": 2})
    assert ", ".join(STATEFUL_PROFILES[relative]) in str(refused.value)
    assert "needs a shared store" in str(refused.value)


@pytest.mark.parametrize("relative", STATELESS_PROFILES)
def test_a_stateless_service_accepts_a_non_default_replica_count(relative: str) -> None:
    settings = _with_scaling(relative, {"max_replicas": 3})
    assert settings.scaling.max_replicas == 3
    assert settings.replication().replicable


@pytest.mark.parametrize(
    "scaling",
    [
        None,
        {},
        {"max_replicas": 0},
        {"max_replicas": -1},
        {"max_replicas": True},
        {"max_replicas": "2"},
        {"max_replicas": 1.0},
        {"max_replicas": 1, "min_replicas": 1},
    ],
)
def test_an_invalid_replica_bound_is_refused(scaling: object) -> None:
    with pytest.raises(ValidationError):
        _with_scaling("configs/services/sam3.example.yaml", scaling)


@pytest.mark.parametrize("scaling", ["absent", None, {}, [1]])
def test_the_loader_refuses_a_profile_without_a_replica_bound(
    project_tmp: Path, scaling: object
) -> None:
    payload = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    if scaling == "absent":
        del payload["scaling"]
    else:
        payload["scaling"] = scaling
    configs = project_tmp / "configs"
    configs.mkdir()
    (configs / "no-scaling.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(ConfigurationError, match=r"scaling\.max_replicas explicitly"):
        load_runtime_settings("configs/no-scaling.yaml", project_tmp)


def test_each_component_declares_its_own_store() -> None:
    sam3 = load_runtime_settings(ROOT / "configs/services/sam3.example.yaml", ROOT).settings
    correction = load_runtime_settings(
        ROOT / "configs/services/correction.example.yaml", ROOT
    ).settings
    bare = correction.model_copy(
        update={
            "requirement_planner": None,
            "claude": None,
            "editor": correction.editor.model_copy(update={"gemini": None}),
        }
    )
    assert bare.replication().local_stores == ("JobStore", "IdempotencyStore")
    claude = bare.model_copy(update={"claude": SimpleNamespace(enabled=True)})
    assert claude.replication().local_stores[-1] == "BudgetLedger"
    disabled = bare.model_copy(update={"claude": SimpleNamespace(enabled=False)})
    assert "BudgetLedger" not in disabled.replication().local_stores
    gemini = bare.model_copy(update={"editor": correction.editor})
    assert correction.editor.gemini is not None
    assert gemini.replication().local_stores[-1] == "BudgetLedger"
    planner = bare.model_copy(update={"requirement_planner": correction.requirement_planner})
    assert planner.replication().local_stores[-1] == "BudgetLedger"
    # A non-correction kind only reads these blocks as a client.
    client = sam3.model_copy(
        update={"claude": SimpleNamespace(enabled=True), "editor": correction.editor}
    )
    assert client.replication().replicable


# --- store interfaces ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "interface, implementations",
    [
        (JobStore, (CorrectionJobStore, GenerationJobStore)),
        (IdempotencyStore, (CorrectionJobStore, GenerationJobStore)),
        (KnowledgeStore, (SqliteKnowledgeStore,)),
        (BudgetLedger, (ClaudeCallLedger, GeminiCallLedger)),
        (GpuLedger, (GpuLeaseManager,)),
    ],
)
def test_current_stores_provide_every_interface_member(
    interface: type, implementations: tuple[type, ...]
) -> None:
    members = interface.__protocol_attrs__  # type: ignore[attr-defined]
    assert members
    for implementation in implementations:
        assert all(hasattr(implementation, name) for name in members), implementation


def test_store_interfaces_have_no_behaviour_of_their_own() -> None:
    # Runtime checks are structural: an object with the members conforms, nothing more.
    assert isinstance(SimpleNamespace(acquire=lambda *_: None, snapshot=dict), GpuLedger)
    assert not isinstance(SimpleNamespace(acquire=lambda *_: None), GpuLedger)
    assert asyncio.iscoroutinefunction(GeminiCallLedger.reserve)
    assert not asyncio.iscoroutinefunction(ClaudeCallLedger.reserve)

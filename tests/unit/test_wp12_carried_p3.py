"""R2 WP12-A1 carried P3 items: duplicate-planning refusal and non-cancelling drains."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_correction_runtime import _submit_planning, composed_runtime

from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_jobs_api import DurableCorrectionDispatcher
from image_correction.correction_runtime import (
    CorrectionPlanningAlreadyActiveError,
    CorrectionRuntimeError,
    DurableCorrectionRuntime,
)
from tests.config_factories import EmptyQueue, queue_settings


@pytest.mark.asyncio
async def test_duplicate_planning_start_is_a_dedicated_refusal(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    submission, invocation = _submit_planning(runtime, project_tmp, "duplicate-planning")
    entered = asyncio.Event()

    async def wait_forever(_invocation: object) -> object:
        entered.set()
        await asyncio.Future()
        raise AssertionError("unreachable")

    runtime._requirements.coordinator.run = wait_forever  # type: ignore[method-assign]
    owner = asyncio.create_task(runtime.execute_planning(submission, invocation))
    try:
        await asyncio.wait_for(entered.wait(), timeout=10)
        with pytest.raises(CorrectionPlanningAlreadyActiveError, match="already planning"):
            await runtime.execute_planning(submission, invocation)
        # The refusal is a runtime error subtype and leaves the active owner in charge.
        assert issubclass(CorrectionPlanningAlreadyActiveError, CorrectionRuntimeError)
        current = runtime.store.get_job(submission.job.job_id)
        assert current is not None and current.state is CorrectionJobState.PLANNING
        assert runtime._planning_owners[submission.job.job_id] is owner
    finally:
        owner.cancel()
        await asyncio.wait({owner}, timeout=5)
        await asyncio.wait_for(runtime.close(), timeout=5)


class _RecordingRuntime:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.store = SimpleNamespace(
            get_job=lambda _job_id: None, waiting_queue=lambda _settings: EmptyQueue()
        )

    def record_background_failure(self, job_id: str) -> None:
        self.failures.append(job_id)


def _dispatcher(runtime: _RecordingRuntime) -> DurableCorrectionDispatcher:
    return DurableCorrectionDispatcher(
        runtime=runtime,  # type: ignore[arg-type]
        planning_factory=lambda *_args: None,  # type: ignore[arg-type,return-value]
        max_concurrent_jobs=2,
        queue=queue_settings(),
        shutdown_timeout_seconds=5.0,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "recorded"),
    [
        (CorrectionPlanningAlreadyActiveError("correction job is already planning"), False),
        (CorrectionRuntimeError("other runtime failure"), True),
    ],
)
async def test_dispatcher_records_only_real_background_failures(
    error: Exception, recorded: bool
) -> None:
    runtime = _RecordingRuntime()
    dispatcher = _dispatcher(runtime)

    async def start() -> object:
        raise error

    async with dispatcher._lock:
        dispatcher._start_locked("job-1", start, required_state=CorrectionJobState.QUEUED)
        task = dispatcher._tasks["job-1"]
    await asyncio.wait_for(asyncio.wait({task}), timeout=5)
    assert runtime.failures == (["job-1"] if recorded else [])
    assert "job-1" not in dispatcher._tasks


class _Owner:
    def __init__(self) -> None:
        self.release = asyncio.Event()

    async def run(self) -> str:
        await self.release.wait()
        return "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["interrupt_cancelled", "request_cancel_and_interrupt"])
async def test_cancelled_drain_caller_never_cancels_the_planning_owner(method: str) -> None:
    owner = _Owner()
    task = asyncio.create_task(owner.run())
    job = SimpleNamespace(job_id="job-1", state=CorrectionJobState.PLANNING)
    stub: Any = SimpleNamespace(
        _planning_owners={"job-1": task},
        _candidates=SimpleNamespace(),
        _store=SimpleNamespace(get_job=lambda _job_id: job),
        request_cancel=lambda _job_id, *, expected_etag: job,
    )
    if method == "interrupt_cancelled":
        drain = DurableCorrectionRuntime.interrupt_cancelled(stub, "job-1")
    else:
        drain = DurableCorrectionRuntime.request_cancel_and_interrupt(
            stub, "job-1", expected_etag="etag"
        )
    waiter = asyncio.create_task(drain)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    waiter.cancel()
    await asyncio.wait({waiter}, timeout=5)
    assert waiter.cancelled()
    # ``asyncio.gather`` would have cancelled the owner together with the caller.
    assert not task.cancelled() and not task.done()
    owner.release.set()
    assert await asyncio.wait_for(task, timeout=5) == "done"


@pytest.mark.asyncio
async def test_drain_waits_for_the_owner_to_finish() -> None:
    owner = _Owner()
    task = asyncio.create_task(owner.run())
    stub: Any = SimpleNamespace(_planning_owners={"job-1": task}, _candidates=SimpleNamespace())
    waiter = asyncio.create_task(DurableCorrectionRuntime.interrupt_cancelled(stub, "job-1"))
    await asyncio.sleep(0)
    assert not waiter.done()
    owner.release.set()
    await asyncio.wait_for(waiter, timeout=5)
    assert task.result() == "done"

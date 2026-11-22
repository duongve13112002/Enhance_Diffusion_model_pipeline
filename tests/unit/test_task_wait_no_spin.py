"""R3 CI hang (LIFE01): waits over task sets must never spin the event loop.

``asyncio.gather`` over tasks that are already done completes without yielding (CPython 3.12
``tasks.py``), and a finished task leaves its owner set through a done-callback that needs one
loop iteration. A ``while <set>: await gather(...)`` therefore spins the loop thread forever,
and no ``wait_for`` can end it (CI run 44978427151). These tests run each scenario on its own
loop in a helper thread joined with a bound, because a spin cannot be bounded from inside the
loop. Labelled doubles only (scripted stages, a stub corrector, a scripted pool); no live
inference.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from image_correction.config import load_runtime_settings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    GenerationPipelineService,
    GenerationSubmission,
    StageFailureError,
)
from image_correction.qwen_client import AsyncManagedQwenClientPool
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service, pipeline_settings
from tests.unit.test_generation_correction_stage import ACTOR, StubCorrector, corrected

BOUND_SECONDS = 60.0


def run_bounded(scenario: Callable[[], Coroutine[Any, Any, None]]) -> None:
    """Run ``scenario`` on a fresh loop in a daemon thread; fail when it does not return."""

    outcome: list[BaseException | None] = []

    def target() -> None:
        try:
            asyncio.run(scenario())
            outcome.append(None)
        except BaseException as error:  # handed to the test thread
            outcome.append(error)

    thread = threading.Thread(target=target, name="bounded-scenario", daemon=True)
    thread.start()
    thread.join(BOUND_SECONDS)
    assert not thread.is_alive(), "the scenario did not return: the event loop is spinning"
    if outcome[0] is not None:
        raise outcome[0]


async def register_a_finished_runner(service: GenerationPipelineService) -> None:
    """Leave a runner task that is done while its removal callback has not run yet."""

    async def quick() -> None:
        return None

    runner = asyncio.create_task(quick())
    service._runners.add(runner)
    runner.add_done_callback(service._runners.discard)
    await asyncio.sleep(0)  # the runner finishes here; its discard waits for the next turn
    assert runner.done() and runner in service._runners


def test_wait_idle_returns_when_a_finished_runner_is_still_registered(tmp_path: Path) -> None:
    async def scenario() -> None:
        service, _stages, _store = make_service(
            tmp_path, settings=corrected(), corrector=StubCorrector()
        )
        await register_a_finished_runner(service)
        await asyncio.wait_for(service.wait_idle(), timeout=30)
        await asyncio.sleep(0)  # the queued removal callback runs
        assert not service._runners
        await service.aclose()

    run_bounded(scenario)


@pytest.mark.parametrize("hops", range(0, 9))
def test_cancel_during_correction_ends_the_runner_before_it_returns(
    tmp_path: Path, hops: int
) -> None:
    """LIFE01 with every thread hop replaced by ``hops`` loop turns: whatever the alignment
    of the runner's last step and the caller's wake-up, ``cancel`` returns only after the
    runner ended, ``wait_idle`` returns, and the corrector is cancelled and released once."""

    async def fake_to_thread(function: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:
        for _ in range(hops):
            await asyncio.sleep(0)
        return function(*args, **kwargs)

    async def scenario() -> None:
        corrector = StubCorrector(mode="block")
        service, _stages, _store = make_service(
            tmp_path, settings=corrected(correct_when="always"), corrector=corrector
        )
        with mock.patch.object(asyncio, "to_thread", fake_to_thread):
            submitted, _ = await service.submit(
                actor_id=ACTOR,
                idempotency_key="key-1",
                submission=GenerationSubmission(prompt=PROMPT_TAGS),
            )
            await asyncio.wait_for(corrector.entered.wait(), timeout=30)
            await service.cancel(ACTOR, submitted.job_id)
            assert all(task.done() for task in service._runners), "cancel returned early"
            assert not service._tasks
            await asyncio.wait_for(service.wait_idle(), timeout=30)
            job = await service.get(ACTOR, submitted.job_id)
        assert job.state is GenerationJobState.COMPLETED
        assert job.record["correction"]["status"] == "cancelled"
        assert corrector.cancelled == 1 and corrector.released == [job.job_id]
        await service.aclose()

    run_bounded(scenario)


class GatedRelease(ScriptedStages):
    """Labelled double: the stage release of a job waits for the test."""

    def __init__(self, settings: Any) -> None:
        super().__init__(settings)
        self.in_release = asyncio.Event()
        self.gate = asyncio.Event()

    async def release(self, job_id: str) -> None:
        self.in_release.set()
        await self.gate.wait()
        await super().release(job_id)


def test_a_cancel_that_meets_the_runner_releasing_waits_for_its_terminal_write(
    tmp_path: Path,
) -> None:
    """A failing job is in its stage release when ``cancel`` arrives: the runner is not
    cancelled (that would skip its terminal write) and ``cancel`` returns the terminal job."""

    def fail(_context: Any) -> None:
        raise StageFailureError("test_failure")

    async def scenario() -> None:
        settings = pipeline_settings()
        stages = GatedRelease(settings)
        stages.on_plan = fail
        service, _stages, store = make_service(tmp_path, stages, settings=settings)
        submitted, _ = await service.submit(
            actor_id=ACTOR,
            idempotency_key="key-1",
            submission=GenerationSubmission(prompt=PROMPT_TAGS),
        )
        await asyncio.wait_for(stages.in_release.wait(), timeout=30)
        canceller = asyncio.ensure_future(service.cancel(ACTOR, submitted.job_id))
        async with asyncio.timeout(30):
            while not (stored := store.get_job(submitted.job_id)) or not stored.cancel_requested:
                await asyncio.sleep(0)
        for _ in range(50):  # the cancel reaches its branch before the release is let go
            await asyncio.sleep(0)
        assert not canceller.done(), "cancel returned while the runner was still releasing"
        stages.gate.set()
        returned = await asyncio.wait_for(canceller, timeout=30)
        assert returned.terminal, returned.state
        assert stages.released == [submitted.job_id]
        await service.aclose()

    run_bounded(scenario)


def a_failing_job_held_in_its_release(
    tmp_path: Path, body: Callable[[GenerationPipelineService, GatedRelease, Any, str], Any]
) -> None:
    """Run ``body`` while a failing job's runner waits in its stage release."""

    def fail(_context: Any) -> None:
        raise StageFailureError("test_failure")

    async def scenario() -> None:
        settings = pipeline_settings()
        stages = GatedRelease(settings)
        stages.on_plan = fail
        service, _stages, store = make_service(tmp_path, stages, settings=settings)
        submitted, _ = await service.submit(
            actor_id=ACTOR,
            idempotency_key="key-1",
            submission=GenerationSubmission(prompt=PROMPT_TAGS),
        )
        await asyncio.wait_for(stages.in_release.wait(), timeout=30)
        await body(service, stages, store, submitted.job_id)

    run_bounded(scenario)


def test_a_service_closing_while_the_runner_releases_lets_it_write_its_terminal(
    tmp_path: Path,
) -> None:
    async def body(
        service: GenerationPipelineService, stages: GatedRelease, store: Any, job_id: str
    ) -> None:
        closer = asyncio.ensure_future(service.aclose())
        for _ in range(50):
            await asyncio.sleep(0)
        assert not closer.done(), "aclose returned while the runner was still releasing"
        stages.gate.set()
        await asyncio.wait_for(closer, timeout=30)
        job = store.get_job(job_id)
        assert job is not None and job.terminal, "cancelled before its terminal write"

    a_failing_job_held_in_its_release(tmp_path, body)


def test_a_runner_cancelled_while_releasing_still_leaves_the_registry(tmp_path: Path) -> None:
    async def body(
        service: GenerationPipelineService, stages: GatedRelease, store: Any, job_id: str
    ) -> None:
        runner = service._tasks[job_id]
        assert job_id in service._finishing
        runner.cancel()
        await asyncio.wait({runner})
        assert job_id not in service._tasks and job_id not in service._finishing
        stages.gate.set()  # let the shielded release finish
        await asyncio.sleep(0)
        await service.aclose()

    a_failing_job_held_in_its_release(tmp_path, body)


def test_a_cancelled_cancel_caller_never_cancels_the_releasing_runner(tmp_path: Path) -> None:
    """Review F1: the caller of ``cancel`` is cancelled (a client disconnect, a ``wait_for``)
    while the runner releases; the runner must still write its terminal state."""

    async def body(
        service: GenerationPipelineService, stages: GatedRelease, store: Any, job_id: str
    ) -> None:
        canceller = asyncio.ensure_future(service.cancel(ACTOR, job_id))
        async with asyncio.timeout(30):
            while not (stored := store.get_job(job_id)) or not stored.cancel_requested:
                await asyncio.sleep(0)
        for _ in range(50):
            await asyncio.sleep(0)
        assert not canceller.done()
        runner = service._tasks[job_id]
        canceller.cancel()
        await asyncio.wait({canceller})
        assert not runner.done(), "the runner ended while it was held in its release"
        stages.gate.set()
        await asyncio.wait({runner})
        assert not runner.cancelled(), "the cancel caller's cancellation reached the runner"
        job = store.get_job(job_id)
        assert job is not None and job.terminal
        assert stages.released == [job_id]
        await service.aclose()

    a_failing_job_held_in_its_release(tmp_path, body)


def test_a_cancelled_aclose_never_cancels_the_releasing_runner(tmp_path: Path) -> None:
    """The same rule for ``aclose``: its caller being cancelled does not reach a runner."""

    async def body(
        service: GenerationPipelineService, stages: GatedRelease, store: Any, job_id: str
    ) -> None:
        closer = asyncio.ensure_future(service.aclose())
        for _ in range(50):
            await asyncio.sleep(0)
        assert not closer.done()
        runner = service._tasks[job_id]
        closer.cancel()
        await asyncio.wait({closer})
        assert not runner.done()
        stages.gate.set()
        await asyncio.wait({runner})
        assert not runner.cancelled(), "the cancelled aclose cancelled the runner"
        job = store.get_job(job_id)
        assert job is not None and job.terminal
        await service.aclose()

    a_failing_job_held_in_its_release(tmp_path, body)


def test_a_cancel_in_the_terminal_write_window_returns_the_terminal_job(tmp_path: Path) -> None:
    """Review F2: the runner has released and is writing its terminal state when ``cancel``
    arrives; ``cancel`` returns only after that write, never a stale non-terminal job."""

    real_to_thread = asyncio.to_thread

    def fail(_context: Any) -> None:
        raise StageFailureError("test_failure")

    async def scenario() -> None:
        write_entered, write_gate = asyncio.Event(), asyncio.Event()

        async def gated_to_thread(
            function: Callable[..., Any], /, *args: Any, **kwargs: Any
        ) -> Any:
            if getattr(function, "__name__", "") == "finalize":
                write_entered.set()
                await write_gate.wait()
            return await real_to_thread(function, *args, **kwargs)

        settings = pipeline_settings()
        stages = ScriptedStages(settings)
        stages.on_plan = fail
        with mock.patch.object(asyncio, "to_thread", gated_to_thread):
            service, _stages, store = make_service(tmp_path, stages, settings=settings)
            submitted, _ = await service.submit(
                actor_id=ACTOR,
                idempotency_key="key-1",
                submission=GenerationSubmission(prompt=PROMPT_TAGS),
            )
            await asyncio.wait_for(write_entered.wait(), timeout=30)
            assert stages.released == [submitted.job_id]
            canceller = asyncio.ensure_future(service.cancel(ACTOR, submitted.job_id))
            async with asyncio.timeout(30):
                while (
                    not (stored := store.get_job(submitted.job_id)) or not stored.cancel_requested
                ):
                    await asyncio.sleep(0)
            for _ in range(50):
                await asyncio.sleep(0)
            assert not canceller.done(), "cancel returned before the runner's terminal write"
            write_gate.set()
            returned = await asyncio.wait_for(canceller, timeout=30)
            assert returned.terminal, returned.state
            await service.aclose()

    run_bounded(scenario)


def test_the_qwen_cleanup_drain_retrieves_the_failure_of_a_finished_owner(
    project_root: Path,
) -> None:
    """A finished owner whose removal callback is still queued has its exception retrieved by
    the drain itself (review: no "Task exception was never retrieved" if the loop ends)."""

    resolved = load_runtime_settings("configs/dev.yaml", project_root)

    class Pool:
        maximum_stop_seconds = 0.05

    async def scenario() -> None:
        clients = AsyncManagedQwenClientPool(
            resolved,
            pool=Pool(),  # type: ignore[arg-type]
            stage="planner",
        )

        async def failing() -> None:
            raise RuntimeError("labelled cleanup failure")

        owner = asyncio.create_task(failing())
        clients._track_cleanup(owner)
        await asyncio.sleep(0)  # the owner failed; its callbacks wait for the next turn
        assert owner.done() and owner in clients._cleanup_tasks
        assert owner._log_traceback, "the failure is still unretrieved"
        await clients.drain_cleanup()
        assert not owner._log_traceback, "the drain left the failure unretrieved"

    run_bounded(scenario)


def test_the_qwen_cleanup_drain_returns_when_a_finished_owner_is_still_registered(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)

    class Pool:
        maximum_stop_seconds = 0.05

    async def scenario() -> None:
        clients = AsyncManagedQwenClientPool(
            resolved,
            pool=Pool(),  # type: ignore[arg-type]
            stage="planner",
        )

        async def quick() -> None:
            return None

        owner = asyncio.create_task(quick())
        clients._track_cleanup(owner)
        await asyncio.sleep(0)  # the owner finishes; its removal callback waits a turn
        assert owner.done() and owner in clients._cleanup_tasks
        await asyncio.wait_for(clients.drain_cleanup(), timeout=30)
        await asyncio.sleep(0)  # the queued removal callback runs
        assert not clients._cleanup_tasks

    run_bounded(scenario)

"""CPU tests for bounded concurrent service scheduling."""

from __future__ import annotations

import threading
from concurrent.futures import Future, TimeoutError
from math import inf, nan

import pytest

from image_correction.concurrency import (
    ConcurrentBatchScheduler,
    ServiceBusyError,
    ServiceDeadlineError,
)


def test_eligible_concurrent_calls_are_processed_as_one_batch() -> None:
    batches: list[tuple[int, ...]] = []
    scheduler = ConcurrentBatchScheduler[int, int, str](
        lambda items: batches.append(items) or tuple(value * 2 for value in items),
        max_queue_size=8,
        max_batch_size=4,
        batch_window_seconds=0.05,
    )
    barrier = threading.Barrier(5)
    results: list[int] = []

    def caller(value: int) -> None:
        barrier.wait(timeout=2)
        results.append(scheduler.submit(value, key="same", timeout_seconds=2))

    workers = [threading.Thread(target=caller, args=(value,)) for value in range(4)]
    for worker in workers:
        worker.start()
    barrier.wait(timeout=2)
    for worker in workers:
        worker.join(timeout=2)
        assert not worker.is_alive()

    assert sorted(results) == [0, 2, 4, 6]
    assert len(batches) == 1
    assert len(batches[0]) == 4
    assert scheduler.wait_until_idle(2)
    assert scheduler.snapshot().worker_count == 0
    assert scheduler.snapshot().max_batch_size == 4


def test_incompatible_keys_are_not_mixed() -> None:
    batches: list[tuple[int, ...]] = []
    scheduler = ConcurrentBatchScheduler[int, int, str](
        lambda items: batches.append(items) or items,
        max_queue_size=4,
        max_batch_size=4,
        batch_window_seconds=0.03,
    )
    barrier = threading.Barrier(3)

    def caller(value: int, key: str) -> None:
        barrier.wait(timeout=2)
        scheduler.submit(value, key=key, timeout_seconds=2)

    workers = [
        threading.Thread(target=caller, args=(1, "a")),
        threading.Thread(target=caller, args=(2, "b")),
    ]
    for worker in workers:
        worker.start()
    barrier.wait(timeout=2)
    for worker in workers:
        worker.join(timeout=2)
        assert not worker.is_alive()

    assert set(batches) == {(1,), (2,)}


def test_multiple_workers_execute_independent_batches_in_parallel() -> None:
    entered = threading.Barrier(3)
    release = threading.Event()

    def processor(items: tuple[int, ...]) -> tuple[int, ...]:
        entered.wait(timeout=2)
        assert release.wait(timeout=2)
        return items

    scheduler = ConcurrentBatchScheduler[int, int, int](
        processor,
        max_queue_size=4,
        max_batch_size=1,
        batch_window_seconds=0,
        worker_count=2,
    )
    callers = [
        threading.Thread(
            target=scheduler.submit, kwargs={"item": value, "key": value, "timeout_seconds": 2}
        )
        for value in (1, 2)
    ]
    for caller in callers:
        caller.start()
    entered.wait(timeout=2)
    assert scheduler.snapshot().max_active_batches == 2
    release.set()
    for caller in callers:
        caller.join(timeout=2)
        assert not caller.is_alive()
    assert scheduler.wait_until_idle(2)


def test_queued_deadline_is_explicit_and_frees_admission_capacity() -> None:
    processing = threading.Event()
    release = threading.Event()

    def processor(items: tuple[int, ...]) -> tuple[int, ...]:
        processing.set()
        assert release.wait(timeout=2)
        return items

    scheduler = ConcurrentBatchScheduler[int, int, str](
        processor,
        max_queue_size=2,
        max_batch_size=1,
        batch_window_seconds=0,
    )
    first = threading.Thread(
        target=scheduler.submit,
        kwargs={"item": 1, "key": "a", "timeout_seconds": 2},
    )
    first.start()
    assert processing.wait(timeout=2)
    with pytest.raises(ServiceDeadlineError):
        scheduler.submit(2, key="b", timeout_seconds=0.1)
    # The timed-out queued request is removed immediately, so its reservation
    # cannot keep rejecting later work until a worker happens to wake up.
    assert scheduler.snapshot().queue_depth == 0
    assert scheduler.snapshot().rejected == 1
    third_result: list[int] = []
    third = threading.Thread(
        target=lambda: third_result.append(scheduler.submit(3, key="c", timeout_seconds=2))
    )
    third.start()
    release.set()
    first.join(timeout=2)
    assert not first.is_alive()
    third.join(timeout=2)
    assert not third.is_alive()
    assert third_result == [3]
    assert scheduler.wait_until_idle(2)


def test_queue_capacity_rejects_work_before_the_active_batch_finishes() -> None:
    processing = threading.Event()
    queued = threading.Event()
    release = threading.Event()

    def processor(items: tuple[int, ...]) -> tuple[int, ...]:
        processing.set()
        assert release.wait(timeout=2)
        return items

    scheduler = ConcurrentBatchScheduler[int, int, str](
        processor,
        max_queue_size=1,
        max_batch_size=1,
        batch_window_seconds=0,
    )
    original_ensure_workers = scheduler._ensure_workers_locked
    ensure_calls = 0

    def observe_second_admission() -> None:
        nonlocal ensure_calls
        ensure_calls += 1
        if ensure_calls == 2:
            queued.set()
        original_ensure_workers()

    scheduler._ensure_workers_locked = observe_second_admission  # type: ignore[method-assign]
    first = threading.Thread(
        target=scheduler.submit,
        kwargs={"item": 1, "key": "first", "timeout_seconds": 2},
    )
    first.start()
    assert processing.wait(timeout=2)
    second_result: list[int] = []
    second = threading.Thread(
        target=lambda: second_result.append(scheduler.submit(2, key="second", timeout_seconds=2)),
    )
    second.start()
    assert queued.wait(timeout=2)
    with pytest.raises(ServiceBusyError):
        scheduler.submit(3, key="third", timeout_seconds=1)
    release.set()
    for caller in (first, second):
        caller.join(timeout=2)
        assert not caller.is_alive()
    assert second_result == [2]
    assert scheduler.snapshot().rejected == 1
    assert scheduler.wait_until_idle(2)


@pytest.mark.parametrize("timeout", (0, -1, inf, nan, True))
def test_scheduler_rejects_unbounded_or_invalid_request_timeouts(timeout: float) -> None:
    scheduler = ConcurrentBatchScheduler[int, int, str](
        lambda items: items,
        max_queue_size=1,
        max_batch_size=1,
        batch_window_seconds=0,
    )
    with pytest.raises(ValueError):
        scheduler.submit(1, key="key", timeout_seconds=timeout)


@pytest.mark.parametrize("timeout", (-1, inf, nan, True))
def test_scheduler_rejects_invalid_idle_and_close_timeouts(timeout: float) -> None:
    scheduler = ConcurrentBatchScheduler[int, int, str](
        lambda items: items,
        max_queue_size=1,
        max_batch_size=1,
        batch_window_seconds=0,
    )
    with pytest.raises(ValueError):
        scheduler.wait_until_idle(timeout)
    with pytest.raises(ValueError):
        scheduler.close(timeout_seconds=timeout)


def test_processor_failure_reaches_all_batch_callers_and_workers_stop() -> None:
    entered = threading.Barrier(2)
    callers_ready = threading.Barrier(3)

    def processor(_items: tuple[int, ...]) -> tuple[int, ...]:
        entered.wait(timeout=2)
        raise RuntimeError("processor failed")

    scheduler = ConcurrentBatchScheduler[int, int, str](
        processor,
        max_queue_size=2,
        max_batch_size=2,
        batch_window_seconds=0.1,
    )
    errors: list[BaseException] = []

    def caller(value: int) -> None:
        try:
            callers_ready.wait(timeout=2)
            scheduler.submit(value, key="same", timeout_seconds=2)
        except BaseException as error:
            errors.append(error)

    callers = [threading.Thread(target=caller, args=(value,)) for value in (1, 2)]
    for caller in callers:
        caller.start()
    callers_ready.wait(timeout=2)
    entered.wait(timeout=2)
    for caller in callers:
        caller.join(timeout=2)
        assert not caller.is_alive()
    assert [str(error) for error in errors] == ["processor failed", "processor failed"]
    assert scheduler.wait_until_idle(2)


def deadline_ordering(monkeypatch: pytest.MonkeyPatch, ordering: str) -> int:
    """Test-only Future seam: force each observer without host-clock timing."""
    import image_correction.concurrency as module

    waiting = threading.Event()
    finish_wait = threading.Event()
    clock = [0.0]
    completions: list[str] = []
    errors: list[BaseException] = []
    futures: list[Future[int]] = []
    drained = threading.Event()
    releases: list[str] = []

    class ControlledFuture(Future[int]):
        window_injected = False

        def cancelled(self) -> bool:
            cancelled = super().cancelled()
            if ordering == "cancel_window" and not cancelled and not self.window_injected:
                self.window_injected = True
                self.cancel()  # cancellation after the observation, before completion
            return cancelled

        def cancel(self) -> bool:
            # Test-only lock assertion: no caller may cancel in the expiry window.
            assert scheduler._condition._is_owned()
            return super().cancel()

        def result(self, timeout: float | None = None) -> int:
            waiting.set()
            assert finish_wait.wait(5)
            # Caller timeout is injected, independent of actual elapsed wall time.
            if not self.done() or self.cancelled():
                raise TimeoutError()
            return super().result(timeout=0)

    def factory() -> Future[int]:
        future = ControlledFuture() if not futures else Future()
        if not futures:
            future.add_done_callback(lambda _f: completions.append("done"))
        futures.append(future)
        return future

    monkeypatch.setattr(module, "Future", factory)
    scheduler = ConcurrentBatchScheduler[int, int, str](
        lambda items: items,
        max_queue_size=2,
        max_batch_size=1,
        batch_window_seconds=0,
        clock=lambda: clock[0],
    )
    ensure_workers = scheduler._ensure_workers_locked
    worker = scheduler._worker

    def observed_worker() -> None:
        try:
            worker()
        except BaseException as error:
            errors.append(error)
        finally:
            drained.set()

    monkeypatch.setattr(scheduler, "_worker", observed_worker)
    monkeypatch.setattr(scheduler, "_ensure_workers_locked", lambda: None)

    def caller() -> None:
        try:
            scheduler.submit(
                1, key="a", timeout_seconds=1, on_late_completion=lambda: completions.append("late")
            )
        except BaseException as error:
            errors.append(error)
            if isinstance(error, ServiceDeadlineError) and not error.work_continues:
                releases.append("caller release")

    thread = threading.Thread(target=caller)
    thread.start()
    try:
        assert waiting.wait(5)
        clock[0] = 2.0
        if ordering == "caller":
            finish_wait.set()
            thread.join(5)
            assert not thread.is_alive()
            with scheduler._condition:
                scheduler._discard_unrunnable_locked(clock[0])
        else:
            monkeypatch.setattr(scheduler, "_ensure_workers_locked", ensure_workers)
            if ordering == "sibling":
                assert scheduler.submit(2, key="b", timeout_seconds=5) == 2
            else:
                with scheduler._condition:
                    ensure_workers()
                assert drained.wait(5)
            finish_wait.set()
            thread.join(5)
            assert not thread.is_alive()
        assert len(errors) == 1 and isinstance(errors[0], ServiceDeadlineError)
        assert errors[0].work_continues is False
        assert completions == ["done"]
        assert releases == ["caller release"]
        assert scheduler.snapshot().queue_depth == 0
        assert scheduler.snapshot().rejected == 1
        assert scheduler.snapshot().completed == (1 if ordering == "sibling" else 0)
        return scheduler.snapshot().rejected
    finally:
        finish_wait.set()
        thread.join(5)
        scheduler.close()


@pytest.mark.parametrize("ordering", ["caller", "worker", "sibling", "cancel_window"])
def test_deadline_accounting_is_once_for_every_observer(
    monkeypatch: pytest.MonkeyPatch, ordering: str
) -> None:
    assert deadline_ordering(monkeypatch, ordering) == 1


@pytest.mark.parametrize("finished_first", [False, True])
def test_running_timeout_releases_on_late_completion_once(
    monkeypatch: pytest.MonkeyPatch,
    finished_first: bool,
) -> None:
    import image_correction.concurrency as module

    entered = threading.Event()
    release = threading.Event()
    callbacks: list[str] = []
    finished = threading.Event()

    class RunningTimeoutFuture(Future[int]):
        def __init__(self) -> None:
            super().__init__()
            self.add_done_callback(lambda _f: finished.set())

        def result(self, timeout: float | None = None) -> int:
            assert entered.wait(5)
            if finished_first:
                release.set()
                assert finished.wait(5)
            raise TimeoutError()

    monkeypatch.setattr(module, "Future", RunningTimeoutFuture)

    def processor(items: tuple[int, ...]) -> tuple[int, ...]:
        entered.set()
        assert release.wait(5)
        return items

    scheduler = ConcurrentBatchScheduler[int, int, str](
        processor, max_queue_size=1, max_batch_size=1, batch_window_seconds=0
    )
    try:
        with pytest.raises(ServiceDeadlineError) as caught:
            scheduler.submit(
                1,
                key="a",
                timeout_seconds=1,
                on_late_completion=lambda: callbacks.append("release"),
            )
        assert caught.value.work_continues is True
        assert callbacks == (["release"] if finished_first else [])
        assert scheduler.snapshot().rejected == 0
        release.set()
        assert scheduler.wait_until_idle(5)
        assert callbacks == ["release"]
        assert scheduler.snapshot().completed == 1
    finally:
        release.set()
        scheduler.close()


def test_close_cancelling_a_timed_out_queued_call_is_not_a_deadline_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.concurrency as module

    holder: dict[str, ConcurrentBatchScheduler[int, int, str]] = {}

    class CloseBeforeLockFuture(Future[int]):
        """Test double: close() cancels the queued call after its wait timed out."""

        def result(self, timeout: float | None = None) -> int:
            holder["scheduler"].close(timeout_seconds=5)
            assert self.cancelled()
            raise TimeoutError()

    monkeypatch.setattr(module, "Future", CloseBeforeLockFuture)
    # A frozen clock keeps the call queued: neither its batch window nor its deadline
    # can elapse before close() runs.
    scheduler = ConcurrentBatchScheduler[int, int, str](
        lambda items: items,
        max_queue_size=1,
        max_batch_size=1,
        batch_window_seconds=1,
        clock=lambda: 0.0,
    )
    holder["scheduler"] = scheduler
    try:
        with pytest.raises(ServiceDeadlineError) as caught:
            scheduler.submit(1, key="a", timeout_seconds=1)
        # Shutdown, not the deadline, removed the call, so it is not counted.
        assert caught.value.work_continues is False
        assert scheduler.snapshot().rejected == 0
    finally:
        scheduler.close()


def test_failure_check_codes_accept_only_the_protocol_enum() -> None:
    from image_correction.concurrency import (
        QualificationCheck,
        QualificationCheckError,
        qualification_failed_check,
    )

    for check in QualificationCheck:
        error = QualificationCheckError("private payload/path", failed_check=check)
        assert qualification_failed_check(error) == check.value
    error.failed_check = "private payload/path"  # type: ignore[assignment]
    assert qualification_failed_check(error) == "execution"
    foreign = RuntimeError("private payload/path")
    foreign.failed_check = "private payload/path"  # type: ignore[attr-defined]
    assert qualification_failed_check(foreign) == "execution"
    assert qualification_failed_check(None) == "teardown"

"""CPU tests for bounded concurrent service scheduling."""

from __future__ import annotations

import threading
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
    assert scheduler.snapshot().rejected == 0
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

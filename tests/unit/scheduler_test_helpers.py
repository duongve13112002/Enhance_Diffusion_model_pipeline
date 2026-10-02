"""Shared deterministic scheduler test seams; no model or provider work."""

from __future__ import annotations

import threading
from concurrent.futures import Future, TimeoutError

import pytest

from image_correction.concurrency import ConcurrentBatchScheduler, ServiceDeadlineError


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

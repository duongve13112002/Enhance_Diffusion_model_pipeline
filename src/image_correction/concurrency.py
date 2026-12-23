"""Bounded, burst-scoped concurrency for project-managed inference services."""

from __future__ import annotations

import errno
import math
import re
import threading
import time
from collections.abc import Callable, Hashable, Sequence
from concurrent.futures import Future, TimeoutError
from dataclasses import dataclass
from enum import StrEnum
from math import isfinite

from pydantic import ValidationError

from image_correction.wait_limits import bounded_wait


class QualificationCheck(StrEnum):
    """Protocol-bound, non-sensitive predicates in qualification failure records."""

    EXECUTION = "execution"
    REPORT_VALIDATION = "report_validation"
    TEARDOWN = "teardown"
    HEALTHY = "healthy"
    CLEANUP_VERIFIED = "cleanup_verified"
    SERVICE_CLOSED = "service_closed"
    MODEL_RESIDENT = "model_resident"
    RESOURCE_RETURNED = "resource_returned"
    ADMITTED = "admitted"
    COMPLETED = "completed"
    REJECTED = "rejected"
    MAX_ACTIVE_BATCHES = "max_active_batches"
    MAX_BATCH_SIZE = "max_batch_size"
    WORKER_COUNT = "worker_count"
    ACTIVE_BATCHES = "active_batches"
    QUEUE_DEPTH = "queue_depth"
    SERVICE_INFO_SHAPE = "service_info_shape"
    BATCH_COUNT = "batch_count"
    BATCH_REQUESTS = "batch_requests"
    BATCH_ADMISSION = "batch_admission"
    SERVICE_READINESS = "service_readiness"
    SERVER_EXITED = "server_exited"
    CALLER_DEADLINE = "caller_deadline"
    RESOURCE_SAMPLING = "resource_sampling"
    MEMORY_BUDGET = "memory_budget"


class QualificationCheckError(RuntimeError):
    """An evidence failure carrying a fixed predicate, never request/host data."""

    def __init__(
        self, message: str, *, failed_check: QualificationCheck = QualificationCheck.EXECUTION
    ) -> None:
        super().__init__(message)
        self.failed_check = failed_check


def qualification_failed_check(failure: BaseException | None) -> str:
    """Return only a trusted enum; arbitrary exceptions cannot supply payloads."""

    if isinstance(failure, QualificationCheckError) and isinstance(
        failure.failed_check, QualificationCheck
    ):
        return failure.failed_check.value
    return (
        QualificationCheck.TEARDOWN.value if failure is None else QualificationCheck.EXECUTION.value
    )


# Protocol-bound shape of the failure-cause line; none of these limits a run.
_MAX_CAUSE_LINKS = 6
_MAX_CAUSE_CODES = 6
_MAX_CAUSE_NAME_CHARACTERS = 64
# Lower-case words joined by underscores: the form of every project code. A key, token, path,
# digest or sentence does not fit it.
_CAUSE_CODE = re.compile(r"[a-z]{1,24}[0-9]{0,2}(?:_(?:[a-z]{1,24}[0-9]{0,2}|[0-9]{1,3}))*")
_CAUSE_ATTRIBUTES = ("code", "reason", "failed_check")
_PROJECT_PACKAGE = __name__.partition(".")[0]


def failure_cause(error: BaseException | None) -> tuple[str, ...]:
    """Name each error of a cause chain, outermost first, without any of its text.

    A link holds the class name, the error's own stable code and the project source line that
    raised it. Exception text, arguments, file names and input values can carry credentials,
    prompts, provider replies or outside paths, so they are never read here.
    """

    links: list[str] = []
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        links.append(_cause_link(error))
        if error.__cause__ is not None or error.__suppress_context__:
            error = error.__cause__
        else:
            error = error.__context__
    if len(links) > _MAX_CAUSE_LINKS:
        # The outermost error names the step and the innermost ones the root cause.
        links = [links[0], *links[1 - _MAX_CAUSE_LINKS :]]
    return tuple(links)


def _cause_link(error: BaseException) -> str:
    codes = ",".join(_cause_codes(error))
    place = _cause_place(error)
    return (
        _cause_name(type(error).__name__)
        + (f"({codes})" if codes else "")
        + (f" at {place}" if place else "")
    )


def _cause_name(name: str) -> str:
    """Return a source identifier, or a fixed word for anything that is not one."""

    plain = name.isascii() and name.isidentifier() and len(name) <= _MAX_CAUSE_NAME_CHARACTERS
    return name if plain else "unnamed"


def _cause_code(value: str) -> str:
    fits = len(value) <= _MAX_CAUSE_NAME_CHARACTERS and _CAUSE_CODE.fullmatch(value)
    return value if fits else "code_withheld"


def _cause_codes(error: BaseException) -> list[str]:
    codes: list[str] = []
    if isinstance(error, ValidationError):
        for issue in error.errors(include_url=False, include_context=False, include_input=False):
            code = _cause_code(issue["type"])
            location = issue["loc"]
            # Only a missing field's own name is always a schema literal; every other location
            # part can be a key the profile's author typed.
            if code == "missing" and location and isinstance(location[-1], str):
                code = f"missing:{_cause_name(location[-1])}"
            codes.append(code)
    if isinstance(error, OSError) and (number := error.errno) is not None:
        # An OSError keeps whatever object it was built with, also one that cannot be a key.
        known = errno.errorcode.get(number) if type(number) is int else None
        codes.append(known or "code_withheld")
    if type(error).__module__.partition(".")[0] == _PROJECT_PACKAGE:
        values = (getattr(error, name, None) for name in _CAUSE_ATTRIBUTES)
        codes.extend(_cause_code(value) for value in values if isinstance(value, str))
    return list(dict.fromkeys(codes))[:_MAX_CAUSE_CODES]


def _cause_place(error: BaseException) -> str | None:
    """Return ``module:line`` of the innermost project frame, or None when there is none."""

    place = None
    trace = error.__traceback__
    while trace is not None:
        module = trace.tb_frame.f_globals.get("__name__")
        if isinstance(module, str) and module.startswith(f"{_PROJECT_PACKAGE}."):
            place = f"{_cause_name(module.rpartition('.')[2])}:{trace.tb_lineno}"
        trace = trace.tb_next
    return place


class ServiceBusyError(RuntimeError):
    """Raised when bounded service admission cannot accept another request."""


def _first_interrupt(errors: Sequence[BaseException]) -> BaseException | None:
    """Return the first KeyboardInterrupt or SystemExit, in owner order, in any failure graph.

    The graph covers group members and both ``__cause__`` and ``__context__`` links, so a
    leaf that wraps an interrupt is still an interrupt owner. ``__suppress_context__`` only
    hides a link in tracebacks and never hides the interrupt here. Each exception object
    is visited once, so chains that form a cycle terminate.
    """

    seen: set[int] = set()
    for error in errors:
        pending = [error]
        while pending:
            current = pending.pop()
            if id(current) in seen:
                continue
            seen.add(id(current))
            if isinstance(current, (KeyboardInterrupt, SystemExit)):
                return current
            linked: list[BaseException] = []
            if isinstance(current, BaseExceptionGroup):
                linked.extend(current.exceptions)
            if current.__cause__ is not None:
                linked.append(current.__cause__)
            if current.__context__ is not None:
                linked.append(current.__context__)
            # Reversed so the pre-order walk visits members, then cause, then context.
            pending.extend(reversed(linked))
    return None


def raise_cleanup_failures(errors: Sequence[BaseException], failure: Exception) -> None:
    """Preserve every cleanup failure and the identity of the first interrupt."""

    if not errors:
        return

    interrupt = _first_interrupt(errors)
    if interrupt is not None:
        # Keep a prior nested aggregate when an outer cleanup adds more failures.
        others: list[BaseException] = []
        for error in errors:
            if isinstance(error, BaseExceptionGroup):
                remaining = error.subgroup(
                    lambda item: not isinstance(item, BaseExceptionGroup) and item is not interrupt
                )
                if remaining is not None:
                    others.append(remaining)
            elif error is not interrupt:
                others.append(error)
        if interrupt.__cause__ is not None:
            others.insert(0, interrupt.__cause__)
        if others:
            raise interrupt from BaseExceptionGroup(str(failure), others)
        raise interrupt
    cause = errors[0] if len(errors) == 1 else BaseExceptionGroup(str(failure), errors)
    raise failure from cause


class ServiceDeadlineError(TimeoutError):
    """Raised when a request expires before a result is available."""

    def __init__(self, message: str, *, work_continues: bool = False) -> None:
        super().__init__(message)
        self.work_continues = work_continues


class WorkerStartupTimeoutError(ServiceDeadlineError):
    """A transient compute worker did not become ready within its startup budget.

    It remains a deadline error for generic cleanup paths, but services report it
    with the distinct wire code ``startup_timed_out`` instead of ``deadline_exceeded``.
    """

    code = "startup_timed_out"


@dataclass(frozen=True, slots=True)
class ConcurrencySnapshot:
    """Scheduling evidence; rejected includes queue overflow, pre-execution expiry and
    admissions withdrawn because a worker failed to start.

    Every admitted request that expires before execution is rejected exactly once,
    including when its caller observes the deadline first. Running timeouts are not
    rejections, and scheduler shutdown cancellation is not deadline expiry.
    """

    admitted: int
    completed: int
    rejected: int
    active_batches: int
    queue_depth: int
    worker_count: int
    max_active_batches: int
    max_batch_size: int


@dataclass(slots=True)
class _Pending[InputT, OutputT, KeyT: Hashable]:
    item: InputT
    key: KeyT
    admitted_at: float
    deadline: float
    future: Future[OutputT]
    expired_before_execution: bool = False


type BatchProcessor[InputT, OutputT] = Callable[[tuple[InputT, ...]], Sequence[OutputT]]


class ConcurrentBatchScheduler[InputT, OutputT, KeyT: Hashable]:
    """Coalesce compatible concurrent calls and release workers after each burst."""

    def __init__(
        self,
        processor: BatchProcessor[InputT, OutputT],
        *,
        max_queue_size: int,
        max_batch_size: int,
        batch_window_seconds: float,
        worker_count: int = 1,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        for value in (max_queue_size, max_batch_size, worker_count):
            if type(value) is not int or value < 1:
                raise ValueError("scheduler integer settings must be positive")
        if max_batch_size > max_queue_size:
            raise ValueError("batch size cannot exceed queue capacity")
        if (
            not isinstance(batch_window_seconds, (int, float))
            or isinstance(batch_window_seconds, bool)
            or not math.isfinite(batch_window_seconds)
            or batch_window_seconds < 0
        ):
            raise ValueError("batch window must be finite and not negative")
        self._processor = processor
        self._max_queue_size = max_queue_size
        self._max_batch_size = max_batch_size
        self._batch_window_seconds = float(batch_window_seconds)
        self._configured_workers = worker_count
        self._clock = clock
        self._condition = threading.Condition(threading.RLock())
        self._pending: list[_Pending[InputT, OutputT, KeyT]] = []
        self._workers: set[threading.Thread] = set()
        self._unverified_workers: set[threading.Thread] = set()
        self._worker_done: dict[threading.Thread, threading.Event] = {}
        self._closed = False
        self._restart_required = False
        self._admitted = 0
        self._completed = 0
        self._rejected = 0
        self._active_batches = 0
        self._max_active_batches = 0
        self._max_batch_size_seen = 0

    def submit(
        self,
        item: InputT,
        *,
        key: KeyT,
        timeout_seconds: float,
        on_late_completion: Callable[[], None] | None = None,
    ) -> OutputT:
        """Submit one request and block only that caller until completion or deadline."""

        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("request timeout must be positive")
        admitted_at = self._clock()
        deadline = admitted_at + float(timeout_seconds)
        future: Future[OutputT] = Future()
        pending = _Pending(item, key, admitted_at, deadline, future)
        with self._condition:
            self._prune_workers_locked()
            self._discard_unrunnable_locked(admitted_at)
            if self._closed:
                raise ServiceBusyError("service scheduler is closed")
            if self._restart_required:
                raise ServiceBusyError("service scheduler requires a process restart")
            if len(self._pending) >= self._max_queue_size:
                self._rejected += 1
                raise ServiceBusyError("service queue capacity is exhausted")
            self._pending.append(pending)
            self._admitted += 1
            try:
                self._ensure_workers_locked()
            except BaseException:
                # The caller never waits for this request after the failure. Workers
                # cannot take it while this lock is held, so withdraw it before any
                # later worker could run it with nobody waiting.
                if any(request is pending for request in self._pending):
                    self._pending = [request for request in self._pending if request is not pending]
                    pending.future.cancel()
                    self._rejected += 1
                raise
            self._condition.notify_all()
        remaining = max(0.0, deadline - self._clock())
        try:
            return future.result(timeout=bounded_wait(remaining))
        except TimeoutError as error:
            with self._condition:
                # Future.result also raises the processor's own TimeoutError. Identity
                # distinguishes it from a wait timeout followed by late completion.
                if (
                    not pending.expired_before_execution
                    and future.done()
                    and not future.cancelled()
                    and future.exception() is error
                ):
                    raise
                if pending.expired_before_execution:
                    # Scheduler expiry has no continuing work or deferred release.
                    raise ServiceDeadlineError(
                        "service request expired before execution"
                    ) from error
                already_cancelled = future.cancelled()
                cancelled = future.cancel()
                if cancelled:
                    if not already_cancelled:
                        self._rejected += 1
                    self._discard_unrunnable_locked(self._clock())
                self._condition.notify_all()
            if not cancelled and on_late_completion is not None:
                future.add_done_callback(lambda _future: on_late_completion())
            raise ServiceDeadlineError(
                "service request exceeded its deadline",
                work_continues=not cancelled,
            ) from error

    @property
    def restart_required(self) -> bool:
        """True after a worker failed to start: the scheduler refuses work until restart.

        Read without the condition so service health snapshots taken under their own
        lifecycle locks add no lock-order edge; the flag only ever goes from False to True.
        """

        return self._restart_required

    def snapshot(self) -> ConcurrencySnapshot:
        """Return current and high-water scheduling counters."""

        with self._condition:
            self._prune_workers_locked()
            return ConcurrencySnapshot(
                admitted=self._admitted,
                completed=self._completed,
                rejected=self._rejected,
                active_batches=self._active_batches,
                queue_depth=len(self._pending),
                worker_count=len(self._workers),
                max_active_batches=self._max_active_batches,
                max_batch_size=self._max_batch_size_seen,
            )

    def wait_until_idle(self, timeout_seconds: float) -> bool:
        """Wait for the queue, active batches and burst workers to reach zero."""

        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not isfinite(timeout_seconds)
            or timeout_seconds < 0
        ):
            raise ValueError("idle wait timeout must be finite and non-negative")
        deadline = self._clock() + timeout_seconds
        with self._condition:
            while self._pending or self._active_batches or self._workers:
                remaining = deadline - self._clock()
                if remaining <= 0:
                    return False
                self._condition.wait(timeout=bounded_wait(remaining))
                self._prune_workers_locked()
            return True

    def close(self, *, timeout_seconds: float = 5.0) -> None:
        """Reject new work, cancel queued calls and join all owned workers."""

        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not isfinite(timeout_seconds)
            or timeout_seconds < 0
        ):
            raise ValueError("close timeout must be finite and non-negative")
        with self._condition:
            self._closed = True
            pending, self._pending = self._pending, []
            for request in pending:
                request.future.cancel()
            workers = tuple(
                (worker, self._worker_done.get(worker))
                for worker in self._workers | self._unverified_workers
            )
            self._condition.notify_all()
        deadline = self._clock() + timeout_seconds
        errors: list[BaseException] = []
        for worker, done in workers:
            try:
                worker.join(timeout=bounded_wait(max(0.0, deadline - self._clock())))
            except BaseException as error:
                errors.append(error)
            try:
                if done is None or not done.wait(
                    timeout=bounded_wait(max(0.0, deadline - self._clock()))
                ):
                    errors.append(RuntimeError("service workers did not stop before the deadline"))
            except BaseException as error:
                errors.append(error)
        with self._condition:
            self._prune_workers_locked()
        raise_cleanup_failures(errors, RuntimeError("service worker cleanup failed"))

    def _ensure_workers_locked(self) -> None:
        missing = self._configured_workers - len(self._workers)
        for index in range(missing):
            done = threading.Event()
            worker = threading.Thread(
                target=self._run_worker,
                args=(done,),
                name=f"inference-batch-{index}",
                daemon=False,
            )
            self._workers.add(worker)
            self._worker_done[worker] = done
            # A start() failure of any type keeps the record: a missing ident does not
            # prove that no native thread was launched. Only the worker's own completion
            # signal releases it, so close fails closed after an unproven start.
            try:
                worker.start()
            except Exception:
                # A start failure that is not an interrupt leaves a record no worker will
                # ever release, so capacity is no longer provable: refuse queued and new
                # work at once instead of letting each request wait out its deadline
                # (decision 168). An interrupt during the start wait is left to propagate:
                # its launched worker releases its own record and the scheduler recovers.
                self._restart_required = True
                self._refuse_pending_locked()
                raise

    def _refuse_pending_locked(self) -> None:
        refused, self._pending = self._pending, []
        for request in refused:
            if not request.future.done():
                request.future.set_exception(
                    ServiceBusyError("service scheduler requires a process restart")
                )
                self._rejected += 1

    def _prune_workers_locked(self) -> None:
        # Only the owned worker's final completion signal can release ownership.
        for worker in tuple(self._workers | self._unverified_workers):
            done = self._worker_done.get(worker)
            if done is not None and done.is_set():
                self._workers.discard(worker)
                self._unverified_workers.discard(worker)
                del self._worker_done[worker]
            else:
                self._workers.add(worker)
                self._unverified_workers.add(worker)

    def _run_worker(self, done: threading.Event) -> None:
        current = threading.current_thread()
        try:
            self._worker()
        finally:
            with self._condition:
                # No callback or resource release remains after this point.
                done.set()
                self._workers.discard(current)
                self._unverified_workers.discard(current)
                self._worker_done.pop(current, None)
                try:
                    if self._pending and not self._closed:
                        self._ensure_workers_locked()
                finally:
                    self._condition.notify_all()

    def _worker(self) -> None:
        while True:
            with self._condition:
                batch = self._take_batch_locked()
                if not batch:
                    return
                self._active_batches += 1
                self._max_active_batches = max(
                    self._max_active_batches,
                    self._active_batches,
                )
                self._max_batch_size_seen = max(self._max_batch_size_seen, len(batch))
            try:
                self._process_batch(batch)
            finally:
                with self._condition:
                    self._active_batches -= 1
                    self._condition.notify_all()

    def _take_batch_locked(self) -> list[_Pending[InputT, OutputT, KeyT]]:
        while True:
            now = self._clock()
            self._discard_unrunnable_locked(now)
            if self._closed or not self._pending:
                return []
            first = self._pending[0]
            batch_deadline = min(
                first.admitted_at + self._batch_window_seconds,
                first.deadline,
            )
            if now < batch_deadline:
                self._condition.wait(timeout=bounded_wait(batch_deadline - now))
                continue
            selected: list[_Pending[InputT, OutputT, KeyT]] = []
            remaining = []
            for request in self._pending:
                if request.key == first.key and len(selected) < self._max_batch_size:
                    selected.append(request)
                else:
                    remaining.append(request)
            self._pending = remaining
            return selected

    def _discard_unrunnable_locked(self, now: float) -> None:
        """Drop cancelled or expired queued work while holding ``_condition``."""

        retained: list[_Pending[InputT, OutputT, KeyT]] = []
        for request in self._pending:
            if request.future.cancelled():
                continue
            if request.deadline <= now:
                request.expired_before_execution = True
                # Atomically claim pending state before finishing it. Caller cancel
                # also holds _condition; the Future claim additionally tolerates a
                # cancellation injected between the check and completion in tests.
                if request.future.set_running_or_notify_cancel():
                    request.future.set_exception(
                        ServiceDeadlineError("service request expired before execution")
                    )
                self._rejected += 1
                continue
            retained.append(request)
        self._pending = retained

    def _process_batch(self, batch: list[_Pending[InputT, OutputT, KeyT]]) -> None:
        active = [request for request in batch if request.future.set_running_or_notify_cancel()]
        if not active:
            return
        try:
            results = tuple(self._processor(tuple(request.item for request in active)))
            if len(results) != len(active):
                raise RuntimeError("batch processor returned the wrong result count")
        except Exception as error:
            for request in active:
                if not request.future.done():
                    request.future.set_exception(error)
            return
        for request, result in zip(active, results, strict=True):
            request.future.set_result(result)
            with self._condition:
                self._completed += 1

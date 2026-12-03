"""On-demand ownership and deterministic cleanup for project resources."""

from __future__ import annotations

import asyncio
import inspect
import logging
import math
import os
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from threading import Condition, Event, Lock, RLock, Timer
from typing import Any, Protocol
from uuid import uuid4

from image_correction.wait_limits import bounded_wait

LifecycleCallback = Callable[[], Awaitable[None] | None]


async def wait_non_abandonable_task[R](task: asyncio.Task[R]) -> R:
    """Delay caller cancellation until an already-owned task has terminated."""

    cancellation: asyncio.CancelledError | None = None
    while True:
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError as error:
            if task.done():
                if cancellation is not None:
                    raise cancellation from None
                raise
            cancellation = error
            continue
        except BaseException:
            if cancellation is not None:
                raise cancellation from None
            raise
        if cancellation is not None:
            raise cancellation
        return result


async def run_non_abandonable_thread[**P, R](
    function: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs
) -> R:
    """Run blocking owned work and delay cancellation until its thread exits."""

    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    return await wait_non_abandonable_task(task)


class ResourceState(StrEnum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOP_FAILED = "stop_failed"


class ResourceLifecycleError(RuntimeError):
    """Raised for invalid resource registrations or cleanup failures."""


class ResourceWaitError(ResourceLifecycleError):
    """A caller's deadline or cancel signal ended its wait for another caller's transition."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"Resource wait ended: {reason}")
        self.reason = reason


_TRANSITIONS = frozenset({ResourceState.STARTING, ResourceState.STOPPING})


def _positive_int(value: object, name: str, *, allow_none: bool = False) -> None:
    if value is None and allow_none:
        return
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True, slots=True)
class ResourceFootprint:
    """What one loaded resource occupies; ``vram_bytes`` is ``None`` for a CPU-only resource."""

    ram_bytes: int
    vram_bytes: int | None
    cpu_threads: int

    def __post_init__(self) -> None:
        _positive_int(self.ram_bytes, "ram_bytes")
        _positive_int(self.vram_bytes, "vram_bytes", allow_none=True)
        _positive_int(self.cpu_threads, "cpu_threads")


@dataclass(frozen=True, slots=True)
class WarmBudgets:
    """The explicit RAM, VRAM and CPU budgets a warm pool must stay within (CLAUDE.md 8).

    ``vram_budget_bytes`` is ``None`` when no resident resource may hold GPU memory.
    """

    max_resident: int
    ram_budget_bytes: int
    vram_budget_bytes: int | None
    cpu_threads_budget: int

    def __post_init__(self) -> None:
        _positive_int(self.max_resident, "max_resident")
        _positive_int(self.ram_budget_bytes, "ram_budget_bytes")
        _positive_int(self.vram_budget_bytes, "vram_budget_bytes", allow_none=True)
        _positive_int(self.cpu_threads_budget, "cpu_threads_budget")

    def admits(self, resident: Collection[ResourceFootprint]) -> bool:
        """Whether this resident set fits every budget."""

        if len(resident) > self.max_resident:
            return False
        if sum(item.ram_bytes for item in resident) > self.ram_budget_bytes:
            return False
        if sum(item.cpu_threads for item in resident) > self.cpu_threads_budget:
            return False
        gpu = [item.vram_bytes for item in resident if item.vram_bytes is not None]
        if self.vram_budget_bytes is None:
            return not gpu
        return sum(gpu) <= self.vram_budget_bytes


class HostGpuLease(Protocol):
    """One held host lease on the shared GPUs; ``release`` is idempotent."""

    def release(self) -> None: ...


class SharedGpuLeases(Protocol):
    """What a warm pool needs from the host-lease protocol (decision 320(2)).

    ``acquire`` waits at most until ``deadline`` (``time.monotonic``) and never beyond the
    configured lease timeout.
    """

    def acquire(self, *, deadline: float | None = None) -> HostGpuLease: ...

    async def acquire_async(self) -> HostGpuLease: ...

    def peers_ready(self) -> bool: ...

    def contended(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class SharedGpu:
    """A warm pool that shares its GPUs with other services through a host lease.

    The pool holds the lease while any pooled resource is loaded, stays warm only while
    every peer writes lease waiter markers, and releases at once when a peer waits.
    """

    leases: SharedGpuLeases
    poll_seconds: float
    # The active pool owns the protocol declaration until every resource stops.
    on_close: Callable[[], None] | None = None
    on_start: Callable[[], None] | None = None

    def __post_init__(self) -> None:
        if (
            isinstance(self.poll_seconds, bool)
            or not isinstance(self.poll_seconds, (int, float))
            or not math.isfinite(self.poll_seconds)
            or self.poll_seconds <= 0
        ):
            raise ValueError("poll_seconds must be finite and positive")


def _validate_residency(
    allow_warm_pool: object,
    idle_grace_seconds: object,
    budgets: WarmBudgets | None,
    shared_gpu: SharedGpu | None = None,
) -> None:
    """Check that the three residency inputs describe one state."""

    if (
        type(allow_warm_pool) is not bool
        or not isinstance(idle_grace_seconds, (int, float))
        or isinstance(idle_grace_seconds, bool)
    ):
        raise TypeError("Resource residency settings must use exact boolean/numeric types.")
    if not math.isfinite(idle_grace_seconds) or idle_grace_seconds < 0:
        raise ValueError("idle_grace_seconds must be finite and non-negative")
    if allow_warm_pool != (idle_grace_seconds > 0):
        raise ValueError("A warm pool needs a positive idle_grace_seconds, and only a warm pool.")
    if allow_warm_pool != (budgets is not None):
        raise ValueError(
            "A warm pool needs explicit RAM, VRAM and CPU budgets, and only a warm pool."
        )
    if shared_gpu is not None and not allow_warm_pool:
        raise ValueError("A shared-GPU lease policy applies to a warm pool only.")


@dataclass(slots=True)
class _ResourceRecord:
    start: LifecycleCallback
    stop: LifecycleCallback
    footprint: ResourceFootprint | None = None
    state: ResourceState = ResourceState.STOPPED
    leases: int = 0
    # Warm pool: a pending idle stop. The generation invalidates a stop that fired late.
    idle_generation: int = 0
    idle_timer: Timer | None = None
    idle_task: asyncio.Task[None] | None = None


def _warm_may_stay(records: Mapping[str, _ResourceRecord], name: str, budgets: WarmBudgets) -> bool:
    """Whether ``name`` may stay resident beside every other running resource."""

    resident: list[ResourceFootprint] = []
    for other, record in records.items():
        if other != name and record.state is not ResourceState.RUNNING:
            continue
        if record.footprint is None:
            return False
        resident.append(record.footprint)
    return budgets.admits(resident)


def _shared_gpu_admits(shared: SharedGpu | None) -> bool:
    """Whether a drained resource may stay loaded beside the peers of a shared GPU."""

    if shared is None:
        return True
    try:
        return shared.leases.peers_ready() and not shared.leases.contended()
    except Exception:
        # An unreadable lease directory proves nothing: yield the GPU.
        logging.getLogger(__name__).exception("Shared GPU contention probe failed")
        return False


def _shared_gpu_contended(shared: SharedGpu | None) -> bool:
    if shared is None:
        return False
    try:
        return not shared.leases.peers_ready() or shared.leases.contended()
    except Exception:
        logging.getLogger(__name__).exception("Shared GPU contention probe failed")
        return True


def _all_stopped(records: Mapping[str, _ResourceRecord]) -> bool:
    return all(record.state is ResourceState.STOPPED for record in records.values())


def _require_footprint(footprint: ResourceFootprint | None, budgets: WarmBudgets | None) -> None:
    if budgets is not None and footprint is None:
        raise ResourceLifecycleError("A warm pool resource must declare its footprint.")
    if footprint is not None and not isinstance(footprint, ResourceFootprint):
        raise ResourceLifecycleError("Resource footprint has the wrong type.")


def _run_sync(callback: LifecycleCallback) -> None:
    result = callback()
    if inspect.isawaitable(result):
        if inspect.iscoroutine(result):
            result.close()
        raise ResourceLifecycleError("Synchronous resources cannot use asynchronous callbacks.")


async def _run_async(callback: LifecycleCallback) -> None:
    result = callback()
    if inspect.isawaitable(result):
        await result


async def _run_async_cleanup(callback: LifecycleCallback) -> None:
    """Finish cleanup even when the caller is already being cancelled."""

    cleanup = asyncio.create_task(_run_async(callback))
    cancellation: asyncio.CancelledError | None = None
    try:
        await asyncio.shield(cleanup)
    except asyncio.CancelledError as error:
        cancellation = error
        await cleanup
    if cancellation is not None:
        raise cancellation


class ResourceLease:
    """Idempotent synchronous lease that releases its resource exactly once."""

    def __init__(self, manager: ResourceManager, name: str) -> None:
        self._manager = manager
        self._name = name
        self._released = False

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._manager.release(self._name)

    def __enter__(self) -> ResourceLease:
        return self

    def __exit__(self, *_: object) -> None:
        self.release()


def _validate_wait(
    deadline: float | None, cancel: Event | None, poll_seconds: float | None
) -> None:
    for name, value in (("deadline", deadline), ("poll_seconds", poll_seconds)):
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"{name} must be finite")
    if (cancel is None) != (poll_seconds is None):
        raise ValueError("A cancel signal needs a poll interval, and only a cancel signal.")
    if poll_seconds is not None and poll_seconds <= 0:
        raise ValueError("poll_seconds must be positive")


class ResourceManager:
    """Synchronously start owned resources on demand and stop them at zero leases.

    With an approved warm pool (``allow_warm_pool``, a positive ``idle_grace_seconds`` and
    explicit ``budgets``) a resource whose last lease ends stays loaded for the idle grace
    when it fits the budgets, and is stopped by a timer; otherwise it stops at once.

    Starts and stops run outside the manager lock while the record is ``STARTING`` or
    ``STOPPING``: other resources stay leasable, and callers of the same resource wait for
    the transition within their own deadline and cancel signal.
    """

    def __init__(
        self,
        *,
        allow_warm_pool: bool = False,
        idle_grace_seconds: float = 0,
        budgets: WarmBudgets | None = None,
        shared_gpu: SharedGpu | None = None,
        acquire_shared_gpu: Callable[[float | None], HostGpuLease] | None = None,
    ) -> None:
        _validate_residency(allow_warm_pool, idle_grace_seconds, budgets, shared_gpu)
        self._warm = allow_warm_pool
        self._idle_grace = float(idle_grace_seconds)
        self._budgets = budgets
        self._shared = shared_gpu
        if acquire_shared_gpu is not None and shared_gpu is None:
            raise ResourceLifecycleError("A custody acquirer requires a shared GPU pool.")
        self._acquire_shared_gpu = acquire_shared_gpu
        self._gpu_lease: HostGpuLease | None = None
        self._records: dict[str, _ResourceRecord] = {}
        self._lock = RLock()
        self._settled = Condition(self._lock)
        # Serialises the host-lease wait of concurrent starts; never taken under ``_lock``.
        self._gpu_gate = Lock()

    def register(
        self,
        name: str,
        *,
        start: LifecycleCallback,
        stop: LifecycleCallback,
        footprint: ResourceFootprint | None = None,
    ) -> None:
        _require_footprint(footprint, self._budgets)
        with self._lock:
            if not name or name in self._records:
                raise ResourceLifecycleError("Resource name must be non-empty and unique.")
            self._records[name] = _ResourceRecord(start=start, stop=stop, footprint=footprint)

    def acquire(
        self,
        name: str,
        *,
        start: LifecycleCallback | None = None,
        deadline: float | None = None,
        cancel: Event | None = None,
        poll_seconds: float | None = None,
    ) -> ResourceLease:
        """Lease ``name``, starting it on demand with this caller's own ``start``.

        ``deadline`` (``time.monotonic``) and ``cancel`` (checked every ``poll_seconds``)
        bound the waits for another caller's transition and for the host lease; ``start``
        carries its own bounds. A ``STOP_FAILED`` resource is reaped again before it restarts.
        """

        _validate_wait(deadline, cancel, poll_seconds)
        while True:
            with self._lock:
                record = self._record(name)
                self._cancel_idle(record)
                state = record.state
                if state is ResourceState.RUNNING:
                    record.leases += 1
                    return ResourceLease(self, name)
                if state in _TRANSITIONS:
                    self._wait_transition(deadline, cancel, poll_seconds)
                    continue
                failed = state is ResourceState.STOP_FAILED
                record.state = ResourceState.STOPPING if failed else ResourceState.STARTING
            if failed:
                try:
                    self._finish_stop(record)
                except BaseException as error:
                    raise ResourceLifecycleError(
                        "Resource stop failed and the reap retry failed; it keeps its host lease."
                    ) from error
                continue
            self._start(record, record.start if start is None else start, deadline)
            return ResourceLease(self, name)

    def _wait_transition(
        self, deadline: float | None, cancel: Event | None, poll_seconds: float | None
    ) -> None:
        """Wait, with the lock held, for another caller's start or stop to settle."""

        if cancel is not None and cancel.is_set():
            raise ResourceWaitError("cancelled")
        timeout = poll_seconds
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ResourceWaitError("deadline")
            timeout = remaining if timeout is None else min(timeout, remaining)
        self._settled.wait(bounded_wait(timeout))

    def _start(
        self, record: _ResourceRecord, start: LifecycleCallback, deadline: float | None
    ) -> None:
        """Start a record this caller moved to ``STARTING``; settle it on every outcome."""

        try:
            if self._shared is not None:
                self._hold_gpu_lease(deadline)
        except BaseException:
            self._settle(record, ResourceState.STOPPED)
            raise
        try:
            _run_sync(start)
        except BaseException as start_error:
            try:
                _run_sync(record.stop)
            except BaseException as stop_error:
                self._settle(record, ResourceState.STOP_FAILED)
                raise ResourceLifecycleError(
                    "Resource start failed and cleanup also failed."
                ) from stop_error
            self._settle(record, ResourceState.STOPPED)
            raise start_error
        self._settle(record, ResourceState.RUNNING, lease=True)

    def start(self) -> None:
        """Activate the shared-GPU declaration without acquiring a model."""
        with self._lock:
            if self._shared is not None and self._shared.on_start is not None:
                self._shared.on_start()

    def _hold_gpu_lease(self, deadline: float | None) -> None:
        # A ``STARTING`` record keeps ``_drop_gpu_lease`` from releasing a lease taken here.
        assert self._shared is not None
        wait = -1.0 if deadline is None else max(0.0, deadline - time.monotonic())
        if not self._gpu_gate.acquire(timeout=bounded_wait(wait)):
            raise ResourceWaitError("deadline")
        try:
            with self._lock:
                if self._gpu_lease is not None:
                    return
            self.start()
            acquire = self._acquire_shared_gpu
            lease = (
                self._shared.leases.acquire(deadline=deadline)
                if acquire is None
                else acquire(deadline)
            )
            with self._lock:
                self._gpu_lease = lease
        finally:
            self._gpu_gate.release()

    def host_gpu_lease_during_start(self, name: str) -> HostGpuLease | None:
        """Borrow the stable pool lease for a resource's process-tree handoff."""

        with self._lock:
            if self._record(name).state is not ResourceState.STARTING:
                raise ResourceLifecycleError("GPU custody handoff requires a starting resource.")
            if self._shared is not None and self._gpu_lease is None:
                raise ResourceLifecycleError("Shared GPU lease was not acquired before start.")
            return self._gpu_lease

    def _finish_stop(self, record: _ResourceRecord) -> None:
        """Run the registered stop of a ``STOPPING`` record outside the lock, then settle it.

        A failed stop may leave GPU memory allocated, so it keeps the host lease
        (safety-bound); ``acquire`` and ``close`` retry the stop and release it on success.
        """

        try:
            _run_sync(record.stop)
        except BaseException:
            self._settle(record, ResourceState.STOP_FAILED)
            raise
        self._settle(record, ResourceState.STOPPED)

    def _settle(
        self, record: _ResourceRecord, state: ResourceState, *, lease: bool = False
    ) -> None:
        with self._lock:
            record.state = state
            if lease:
                record.leases += 1
            try:
                if state is ResourceState.STOPPED:
                    self._drop_gpu_lease()
            finally:
                self._settled.notify_all()

    def _retract_shared_protocol(self) -> None:
        """Withdraw the lease-protocol declaration once nothing is left loaded."""

        if (
            self._shared is not None
            and self._shared.on_close is not None
            and _all_stopped(self._records)
        ):
            self._shared.on_close()

    def _drop_gpu_lease(self) -> None:
        """Release the host lease once no pooled resource may still hold GPU memory."""

        if self._gpu_lease is not None and _all_stopped(self._records):
            self._gpu_lease.release()
            self._gpu_lease = None

    def release(self, name: str) -> None:
        with self._lock:
            record = self._record(name)
            if record.leases < 1:
                if record.state is ResourceState.STOPPED:
                    return
                raise ResourceLifecycleError("Resource has no active lease to release.")
            record.leases -= 1
            if record.leases:
                return
            if (
                self._warm
                and self._budgets is not None
                and record.state is ResourceState.RUNNING
                and _warm_may_stay(self._records, name, self._budgets)
                and _shared_gpu_admits(self._shared)
            ):
                self._arm_idle(name, record)
                return
            record.state = ResourceState.STOPPING
        self._finish_stop(record)

    def _arm_idle(self, name: str, record: _ResourceRecord) -> None:
        record.idle_generation += 1
        self._schedule_idle(
            name, record, record.idle_generation, time.monotonic() + self._idle_grace
        )

    def _schedule_idle(
        self, name: str, record: _ResourceRecord, generation: int, deadline: float
    ) -> None:
        # A shared GPU wakes every poll interval to look for a waiting peer.
        delay = max(0.0, deadline - time.monotonic())
        if self._shared is not None:
            delay = min(delay, self._shared.poll_seconds)
        timer = Timer(bounded_wait(delay), self._idle_expired, (name, generation, deadline))
        timer.daemon = True
        record.idle_timer = timer
        timer.start()

    @staticmethod
    def _cancel_idle(record: _ResourceRecord) -> None:
        record.idle_generation += 1
        timer, record.idle_timer = record.idle_timer, None
        if timer is not None:
            timer.cancel()

    def _idle_expired(self, name: str, generation: int, deadline: float) -> None:
        with self._lock:
            record = self._records.get(name)
            if (
                record is None
                or record.idle_generation != generation
                or record.state is not ResourceState.RUNNING
                or record.leases
            ):
                return
            due = self._shared is None or time.monotonic() >= deadline
            if not due and not _shared_gpu_contended(self._shared):
                self._schedule_idle(name, record, generation, deadline)
                return
            record.idle_timer = None
            record.state = ResourceState.STOPPING
        try:
            self._finish_stop(record)
        except BaseException:
            # No caller is waiting: the state shows it; the next acquire or ``close`` reaps it.
            logging.getLogger(__name__).exception("Idle resource stop failed: %s", name)

    @contextmanager
    def use(self, name: str) -> Iterator[ResourceLease]:
        lease = self.acquire(name)
        try:
            yield lease
        finally:
            lease.release()

    def close(self) -> None:
        """Release every owned resource, including leases abandoned by failed callers."""

        errors: list[BaseException] = []
        with self._lock:
            while any(record.state in _TRANSITIONS for record in self._records.values()):
                self._settled.wait()
            stopping: list[_ResourceRecord] = []
            for record in self._records.values():
                record.leases = 0
                self._cancel_idle(record)
                if record.state is not ResourceState.STOPPED:
                    # Marked together, so no caller restarts one while another stops.
                    record.state = ResourceState.STOPPING
                    stopping.append(record)
        for record in stopping:
            try:
                self._finish_stop(record)
            except BaseException as error:
                errors.append(error)
        with self._lock:
            try:
                self._drop_gpu_lease()
                self._retract_shared_protocol()
            except BaseException as error:
                errors.append(error)
        if errors:
            raise ResourceLifecycleError("One or more resources failed to stop.") from errors[0]

    def snapshot(self) -> dict[str, tuple[ResourceState, int]]:
        with self._lock:
            return {name: (item.state, item.leases) for name, item in self._records.items()}

    def _record(self, name: str) -> _ResourceRecord:
        try:
            return self._records[name]
        except KeyError as error:
            raise ResourceLifecycleError("Unknown project-owned resource.") from error

    def __enter__(self) -> ResourceManager:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class AsyncResourceLease:
    """Idempotent asynchronous lease that releases its resource exactly once."""

    def __init__(self, manager: AsyncResourceManager, name: str) -> None:
        self._manager = manager
        self._name = name
        self._released = False
        self._release_task: asyncio.Task[None] | None = None

    async def release(self) -> None:
        if self._released:
            return
        if self._release_task is None:
            self._release_task = asyncio.create_task(self._manager.release(self._name))
        release_task = self._release_task
        cancellation: asyncio.CancelledError | None = None
        try:
            await asyncio.shield(release_task)
        except asyncio.CancelledError as error:
            cancellation = error
            await release_task
        except BaseException:
            self._released = True
            raise
        else:
            self._released = True
        if cancellation is not None:
            self._released = True
            raise cancellation

    async def __aenter__(self) -> AsyncResourceLease:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.release()


class AsyncResourceManager:
    """Asynchronous counterpart with cancellation-safe lease cleanup and the same warm pool.

    Starts and stops run outside ``_lock``; a settled transition sets the current
    ``_settled`` event without awaiting, so a cancelled caller never leaves a record mid-way.
    """

    def __init__(
        self,
        *,
        allow_warm_pool: bool = False,
        idle_grace_seconds: float = 0,
        budgets: WarmBudgets | None = None,
        shared_gpu: SharedGpu | None = None,
    ) -> None:
        _validate_residency(allow_warm_pool, idle_grace_seconds, budgets, shared_gpu)
        self._warm = allow_warm_pool
        self._idle_grace = float(idle_grace_seconds)
        self._budgets = budgets
        self._shared = shared_gpu
        self._gpu_lease: HostGpuLease | None = None
        self._records: dict[str, _ResourceRecord] = {}
        self._lock = asyncio.Lock()
        self._settled = asyncio.Event()
        self._gpu_gate = asyncio.Lock()

    async def register(
        self,
        name: str,
        *,
        start: LifecycleCallback,
        stop: LifecycleCallback,
        footprint: ResourceFootprint | None = None,
    ) -> None:
        _require_footprint(footprint, self._budgets)
        async with self._lock:
            if not name or name in self._records:
                raise ResourceLifecycleError("Resource name must be non-empty and unique.")
            self._records[name] = _ResourceRecord(start=start, stop=stop, footprint=footprint)

    async def acquire(
        self, name: str, *, start: LifecycleCallback | None = None
    ) -> AsyncResourceLease:
        """Lease ``name``, starting it on demand with this caller's own ``start``."""

        while True:
            async with self._lock:
                record = self._record(name)
                self._cancel_idle(record)
                state = record.state
                settled = self._settled
                if state is ResourceState.RUNNING:
                    record.leases += 1
                    return AsyncResourceLease(self, name)
                failed = state is ResourceState.STOP_FAILED
                if state not in _TRANSITIONS:
                    record.state = ResourceState.STOPPING if failed else ResourceState.STARTING
            if state in _TRANSITIONS:
                await settled.wait()
                continue
            if failed:
                try:
                    await self._finish_stop(record)
                except asyncio.CancelledError:
                    raise
                except BaseException as error:
                    raise ResourceLifecycleError(
                        "Resource stop failed and the reap retry failed; it keeps its host lease."
                    ) from error
                continue
            await self._start(record, record.start if start is None else start)
            return AsyncResourceLease(self, name)

    async def acquire_running(self, name: str) -> AsyncResourceLease | None:
        """Lease ``name`` only if it is running now; None otherwise.

        Never starts, stops or waits for a transition, so a caller can serve a resident
        resource without queuing behind another resource's load.
        """

        async with self._lock:
            record = self._record(name)
            if record.state is not ResourceState.RUNNING:
                return None
            self._cancel_idle(record)
            record.leases += 1
            return AsyncResourceLease(self, name)

    async def _start(self, record: _ResourceRecord, start: LifecycleCallback) -> None:
        try:
            if self._shared is not None:
                await self._hold_gpu_lease()
        except BaseException:
            self._settle(record, ResourceState.STOPPED)
            raise
        try:
            await _run_async(start)
        except BaseException as start_error:
            try:
                await _run_async_cleanup(record.stop)
            except asyncio.CancelledError:
                # The shielded stop finished before the cancellation is re-raised.
                self._settle(record, ResourceState.STOPPED)
                raise
            except BaseException as stop_error:
                self._settle(record, ResourceState.STOP_FAILED)
                raise ResourceLifecycleError(
                    "Resource start failed and cleanup also failed."
                ) from stop_error
            self._settle(record, ResourceState.STOPPED)
            raise start_error
        self._settle(record, ResourceState.RUNNING, lease=True)

    async def _hold_gpu_lease(self) -> None:
        # A ``STARTING`` record keeps ``_drop_gpu_lease`` from releasing a lease taken here.
        assert self._shared is not None
        async with self._gpu_gate:
            if self._gpu_lease is None:
                if self._shared.on_start is not None:
                    self._shared.on_start()
                self._gpu_lease = await self._shared.leases.acquire_async()

    async def _finish_stop(self, record: _ResourceRecord) -> None:
        """Stop a ``STOPPING`` record outside the lock; a failed stop keeps the host lease."""

        try:
            await _run_async_cleanup(record.stop)
        except asyncio.CancelledError:
            # The shielded stop finished before the cancellation is re-raised.
            self._settle(record, ResourceState.STOPPED)
            raise
        except BaseException:
            self._settle(record, ResourceState.STOP_FAILED)
            raise
        self._settle(record, ResourceState.STOPPED)

    def _settle(
        self, record: _ResourceRecord, state: ResourceState, *, lease: bool = False
    ) -> None:
        # Never awaits, so it is atomic on the event loop and survives a cancelled caller.
        record.state = state
        if lease:
            record.leases += 1
        try:
            if state is ResourceState.STOPPED:
                self._drop_gpu_lease()
        finally:
            settled, self._settled = self._settled, asyncio.Event()
            settled.set()

    def _retract_shared_protocol(self) -> None:
        """Withdraw the lease-protocol declaration once nothing is left loaded."""

        if (
            self._shared is not None
            and self._shared.on_close is not None
            and _all_stopped(self._records)
        ):
            self._shared.on_close()

    def _drop_gpu_lease(self) -> None:
        """Release the host lease once no pooled resource may still hold GPU memory."""

        if self._gpu_lease is not None and _all_stopped(self._records):
            self._gpu_lease.release()
            self._gpu_lease = None

    async def release(self, name: str) -> None:
        async with self._lock:
            record = self._record(name)
            if record.leases < 1:
                if record.state is ResourceState.STOPPED:
                    return
                raise ResourceLifecycleError("Resource has no active lease to release.")
            record.leases -= 1
            if record.leases:
                return
            # The budget is read after the probe's await: another record may settle meanwhile.
            if (
                self._warm
                and self._budgets is not None
                and record.state is ResourceState.RUNNING
                and await asyncio.to_thread(_shared_gpu_admits, self._shared)
                and _warm_may_stay(self._records, name, self._budgets)
            ):
                self._arm_idle(name, record)
                return
            record.state = ResourceState.STOPPING
        await self._finish_stop(record)

    def _arm_idle(self, name: str, record: _ResourceRecord) -> None:
        record.idle_generation += 1
        record.idle_task = asyncio.get_running_loop().create_task(
            self._idle_stop(name, record.idle_generation)
        )

    @staticmethod
    def _cancel_idle(record: _ResourceRecord) -> None:
        record.idle_generation += 1
        task, record.idle_task = record.idle_task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def _idle_stop(self, name: str, generation: int) -> None:
        deadline = time.monotonic() + self._idle_grace
        while True:
            delay = max(0.0, deadline - time.monotonic())
            if self._shared is not None:
                # A shared GPU wakes every poll interval to look for a waiting peer.
                delay = min(delay, self._shared.poll_seconds)
            await asyncio.sleep(delay)
            async with self._lock:
                record = self._records.get(name)
                if (
                    record is None
                    or record.idle_generation != generation
                    or record.state is not ResourceState.RUNNING
                    or record.leases
                ):
                    return
                due = self._shared is None or time.monotonic() >= deadline
                if not due and not await asyncio.to_thread(_shared_gpu_contended, self._shared):
                    continue
                record.idle_task = None
                record.state = ResourceState.STOPPING
            try:
                await self._finish_stop(record)
            except asyncio.CancelledError:
                raise
            except BaseException:
                # No caller is waiting: the state shows it; the next acquire or ``aclose`` reaps it.
                logging.getLogger(__name__).exception("Idle resource stop failed: %s", name)
            return

    async def stop_idle(self, name: str) -> bool:
        """Stop ``name`` now if it is running with no lease; True when this call stopped it.

        A resource in use, stopped or failed to stop is left alone (False); one that is
        mid-transition is waited for first. The stop is the registered one, so a failure
        leaves ``STOP_FAILED`` and is raised, keeping the host lease like any other stop.
        """

        while True:
            async with self._lock:
                record = self._record(name)
                settled = self._settled
                if record.state not in _TRANSITIONS:
                    if record.state is not ResourceState.RUNNING or record.leases:
                        return False
                    self._cancel_idle(record)
                    record.state = ResourceState.STOPPING
                    break
            await settled.wait()
        await self._finish_stop(record)
        return True

    @asynccontextmanager
    async def use(self, name: str) -> AsyncIterator[AsyncResourceLease]:
        lease = await self.acquire(name)
        try:
            yield lease
        finally:
            await lease.release()

    async def aclose(self) -> None:
        """Stop all resources even if callers abandoned outstanding leases."""

        await self._close(wait_for_transitions=True)

    async def close_settled(self) -> tuple[str, ...]:
        """Stop every resource that is not mid-start or mid-stop, as ``aclose`` does, without
        waiting for the others; return the names left in a transition (still holding what they
        hold). For a close that must not wait on a start that ignores cancellation: calling it
        again after those settle finishes the rest.
        """

        return await self._close(wait_for_transitions=False)

    async def _close(self, *, wait_for_transitions: bool) -> tuple[str, ...]:
        errors: list[BaseException] = []
        pending = [item.idle_task for item in self._records.values() if item.idle_task]
        for record in self._records.values():
            self._cancel_idle(record)
        await asyncio.gather(*pending, return_exceptions=True)
        stopping: list[_ResourceRecord] = []
        busy: tuple[str, ...] = ()
        while True:
            async with self._lock:
                settled = self._settled
                busy = tuple(
                    name for name, item in self._records.items() if item.state in _TRANSITIONS
                )
                if not busy or not wait_for_transitions:
                    for record in self._records.values():
                        if record.state in _TRANSITIONS:
                            continue
                        record.leases = 0
                        self._cancel_idle(record)
                        if record.state is not ResourceState.STOPPED:
                            # Marked together, so no caller restarts one while another stops.
                            record.state = ResourceState.STOPPING
                            stopping.append(record)
                    break
            await settled.wait()
        cancellation: asyncio.CancelledError | None = None
        for record in stopping:
            try:
                await self._finish_stop(record)
            except asyncio.CancelledError as error:
                # Every marked record is still stopped and settled before cancelling.
                cancellation = error
            except BaseException as error:
                errors.append(error)
        try:
            self._drop_gpu_lease()
            self._retract_shared_protocol()
        except BaseException as error:
            errors.append(error)
        if cancellation is not None:
            raise cancellation
        if errors:
            raise ResourceLifecycleError("One or more resources failed to stop.") from errors[0]
        return busy

    async def snapshot(self) -> dict[str, tuple[ResourceState, int]]:
        async with self._lock:
            return {name: (item.state, item.leases) for name, item in self._records.items()}

    def lifecycle_state(self) -> tuple[tuple[ResourceState, ...], bool]:
        """Read member states and host-lease ownership on this manager's event loop."""
        return tuple(item.state for item in self._records.values()), self._gpu_lease is not None

    def _record(self, name: str) -> _ResourceRecord:
        try:
            return self._records[name]
        except KeyError as error:
            raise ResourceLifecycleError("Unknown project-owned resource.") from error

    async def __aenter__(self) -> AsyncResourceManager:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()


def residency_from_execution(
    execution: Any, project_paths: object = None, *, participant: str | None = None
) -> dict[str, Any]:
    """Manager keyword arguments for one validated ``ExecutionSettings`` residency choice.

    ``execution.warm_pool`` is the user-approved block: its budgets and the profile's
    ``idle_grace_seconds`` are the only source of a warm pool; an unload profile yields none.
    A pool that shares its GPUs (``shared_gpu_residency allow``) needs the resolved
    ``project_paths`` to place the host lease and read the declared peers.
    """

    pool = execution.warm_pool
    shared_gpu = None
    if pool is not None and pool.shared_gpu_residency == "allow":
        from .gpu_lease import (
            EXECUTION_LEASE_LABEL,
            ExecutionGpuLeases,
            gpu_lease_manager_from_settings,
        )
        from .host_service_set import peer_lease_protocols
        from .paths import ProjectPaths

        if not isinstance(project_paths, ProjectPaths) or pool.contention_poll_seconds is None:
            raise ResourceLifecycleError("A shared-GPU warm pool needs resolved project paths.")
        manager = gpu_lease_manager_from_settings(
            project_paths,
            execution.gpu_sharing,
            label=EXECUTION_LEASE_LABEL,
            participant=participant,
        )
        if manager is None:
            raise ResourceLifecycleError("A shared-GPU warm pool needs host-lease settings.")
        shared_gpu = SharedGpu(
            ExecutionGpuLeases(
                manager,
                execution.gpu_ids,
                peer_lease_protocols(
                    project_paths.root,
                    execution.gpu_sharing,
                    own_label=manager.participant,
                    gpu_ids=execution.gpu_ids,
                ),
            ),
            pool.contention_poll_seconds,
            on_close=manager.retract_protocol,
            on_start=manager.publish_protocol,
        )
    return {
        "shared_gpu": shared_gpu,
        # The residency choice drives the pool, as for the editor and SAM; the profile's
        # ``allow_warm_pool`` permission must already agree with it (320(2)).
        "allow_warm_pool": execution.resource_residency == "warm_pool",
        "idle_grace_seconds": execution.idle_grace_seconds,
        "budgets": None
        if pool is None
        else WarmBudgets(
            max_resident=pool.max_resident_workers,
            ram_budget_bytes=pool.ram_budget_bytes,
            vram_budget_bytes=pool.vram_budget_bytes,
            cpu_threads_budget=pool.cpu_threads_budget,
        ),
    }


# Process-global Torch flags are leased only across actual load/compute operations.
# Same-policy work may overlap; conflicting policies refuse rather than change live math.
_TF32_LOCK = RLock()
_TF32_USERS = 0
_TF32_POLICY: bool | None = None
_TF32_TORCH: Any = None
_TF32_BASELINE: _PrecisionSnapshot | None = None
_TF32_ACTIVE: _PrecisionSnapshot | None = None
_TF32_LEASES: set[object] = set()
_TF32_OWNER: _PrecisionOwner | None = None
_TF32_STARTED = False
_TF32_POISONED = False

# Protocol-bound entrypoint vocabulary; callers cannot invent ownership categories.
PRECISION_ENTRYPOINTS = frozenset(
    {
        "sam3_worker",
        "sam3_parity",
        "editor_worker",
        "embedding_server",
        "knowledge_server",
        "cli",
        "embedding_live_smoke",
        "editor_smoke",
        "flux2_smoke",
        "flux2_reference_smoke",
        "editor_server",
        "editor_qualification",
        "flux2_qualification",
        "qwen21_qualification",
    }
)
# Protocol-bound diagnostic of the inspected Torch 2.14 mixed legacy/new API.
LEGACY_MATMUL_MIXED_ERROR_PREFIX = (
    "PyTorch is checking the matmul precision without a specific backend name,"
)


class TorchPrecisionError(RuntimeError):
    code = "unsupported_precision_baseline"


class UnsupportedPrecisionTopologyError(ValueError):
    code = "unsupported_precision_topology"


def validate_inprocess_embedding_precision(policy: bool, worker_count: int) -> None:
    """Refuse a topology whose overlapping selector state cannot be observed."""
    if policy and worker_count != 1:
        raise UnsupportedPrecisionTopologyError(
            "unsupported_precision_topology: allow_tf32 true requires worker_count 1 "
            "for in-process managed embedding"
        )


@dataclass(frozen=True, slots=True)
class _PrecisionOwner:
    torch: Any
    process_id: int
    policy: bool
    owner_id: str
    entrypoint: str


def validate_precision_owner(observed: Mapping[str, object], policy: bool) -> None:
    """Closed wire marker, independent of configuration-derived expected identity."""
    if set(observed) != {"schema_version", "process_id", "policy", "owner_id", "entrypoint"}:
        raise ValueError("Precision ownership requires the complete closed marker")
    if (
        type(observed["schema_version"]) is not str
        or observed["schema_version"] != "torch-owned-cudnn-v1"
        or type(observed["process_id"]) is not int
        or observed["process_id"] <= 0
        or type(observed["policy"]) is not bool
        or observed["policy"] is not policy
        or not isinstance(observed["owner_id"], str)
        or re.fullmatch(r"[0-9a-f]{32}", str(observed["owner_id"])) is None
        or not isinstance(observed["entrypoint"], str)
        or observed["entrypoint"] not in PRECISION_ENTRYPOINTS
    ):
        raise ValueError("Precision ownership is inconsistent")


def precision_owner_in_tree(
    observed: Mapping[str, object], owned_process_ids: Collection[int]
) -> bool:
    """Accept a validated owner only when its PID was observed in the parent's owned tree.

    The Windows venv ``python.exe`` is a launcher, so the interpreter that reports its
    PID is not the Popen PID; the job object (or Linux process group) still owns it.
    """
    process_id = observed.get("process_id")
    return type(process_id) is int and process_id in owned_process_ids


def torch_precision_ownership(torch: Any, policy: bool) -> dict[str, object]:
    owner = _TF32_OWNER
    if (
        owner is None
        or owner.process_id != os.getpid()
        or owner.torch is not torch
        or owner.policy is not policy
        or _TF32_POISONED
    ):
        raise TorchPrecisionError(
            "unsupported_precision_baseline: process does not own this policy"
        )
    marker: dict[str, object] = {
        "schema_version": "torch-owned-cudnn-v1",
        "process_id": owner.process_id,
        "policy": owner.policy,
        "owner_id": owner.owner_id,
        "entrypoint": owner.entrypoint,
    }
    validate_precision_owner(marker, policy)
    return marker


def current_precision_ownership() -> dict[str, object] | None:
    """Explicitly unknown until this listener process has completed owned startup."""
    owner = _TF32_OWNER
    if owner is None:
        return None
    return torch_precision_ownership(owner.torch, owner.policy)


def require_owned_torch_precision(torch: Any, policy: bool | None = None) -> None:
    owner = _TF32_OWNER
    selected = (False if owner is None else owner.policy) if policy is None else policy
    torch_precision_ownership(torch, selected)


def initialize_owned_torch_precision(
    policies: tuple[bool, ...], entrypoint: str, *, torch: Any = None
) -> dict[str, object] | None:
    """Preflight before importing Torch; establish one verified process-lifetime baseline."""
    global _TF32_OWNER, _TF32_POISONED
    if entrypoint not in PRECISION_ENTRYPOINTS or any(type(p) is not bool for p in policies):
        raise TorchPrecisionError("unsupported_precision_baseline: invalid owned startup")
    if len(set(policies)) > 1:
        raise TorchPrecisionError("unsupported_precision_baseline: mixed policies in one process")
    if not policies:
        return None
    policy = policies[0]
    tf32_environment(policy)
    if torch is None:
        import importlib

        torch = importlib.import_module("torch")
    with _TF32_LOCK:
        if _TF32_OWNER is not None:
            marker = torch_precision_ownership(torch, policy)
            snapshot = _precision_snapshot(torch)
            if snapshot.cudnn != (("tf32", "tf32") if policy else ("ieee", "ieee")):
                raise TorchPrecisionError("unsupported_precision_baseline: owned baseline drifted")
            return marker
        if _TF32_STARTED or _TF32_LEASES or _TF32_POISONED:
            raise TorchPrecisionError("unsupported_precision_baseline: initialization is too late")
        before = _precision_snapshot(torch)
        if (
            before.parents_and_cpu[:3] != ("none", "none", "none")
            or before.legacy_matmul[0] != "value"
        ):
            raise TorchPrecisionError("unsupported_precision_baseline: non-neutral CUDA parents")
        # No attempt to restore DEFAULT. A failed startup poisons this owned process.
        try:
            selector = "tf32" if policy else "ieee"
            torch.backends.cudnn.conv.fp32_precision = selector
            torch.backends.cudnn.rnn.fp32_precision = selector
            after = _precision_snapshot(torch)
            if (
                after.cudnn != (selector, selector)
                or after.cuda_matmul != before.cuda_matmul
                or after.parents_and_cpu != before.parents_and_cpu
                or after.legacy_matmul != before.legacy_matmul
            ):
                raise TorchPrecisionError("unsupported_precision_baseline: startup readback failed")
            _TF32_OWNER = _PrecisionOwner(torch, os.getpid(), policy, uuid4().hex, entrypoint)
        except BaseException as error:
            _TF32_POISONED = True
            if isinstance(error, (KeyboardInterrupt, asyncio.CancelledError, TorchPrecisionError)):
                raise
            raise TorchPrecisionError(
                "unsupported_precision_baseline: owned startup failed"
            ) from error
        return torch_precision_ownership(torch, policy)


def tf32_environment(allow_tf32: bool) -> dict[str, str | None]:
    """Refuse ambiguous/contradictory driver overrides without changing the environment."""
    if type(allow_tf32) is not bool:
        raise ValueError("allow_tf32 must be a strict boolean")
    observed = {
        name: os.environ.get(name)
        for name in ("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "NVIDIA_TF32_OVERRIDE")
    }
    validate_tf32_environment(allow_tf32, observed)
    return observed


def validate_tf32_environment(allow_tf32: bool, observed: Mapping[str, str | None]) -> None:
    """Validate recorded observations without consulting a reader's ambient environment."""
    if type(allow_tf32) is not bool:
        raise ValueError("allow_tf32 must be a strict boolean")
    if set(observed) != {"TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "NVIDIA_TF32_OVERRIDE"}:
        raise RuntimeError("TF32 environment evidence requires both override observations")
    if any(value not in (None, "0", "1") for value in observed.values()):
        raise RuntimeError("Unknown TF32 environment override value")
    if not allow_tf32 and "1" in observed.values():
        raise RuntimeError("TF32 environment override conflicts with allow_tf32=false")
    if allow_tf32 and observed["NVIDIA_TF32_OVERRIDE"] == "0":
        raise RuntimeError("NVIDIA_TF32_OVERRIDE disables the requested TF32 policy")


def configured_tf32(allow_tf32: bool) -> dict[str, bool]:
    """Declared CUDA-only policy; CPU selectors remain outside the write set."""
    if type(allow_tf32) is not bool:
        raise ValueError("allow_tf32 must be a strict boolean")
    return {
        **dict.fromkeys(
            (
                "requested_allow_tf32",
                "cuda_matmul_allow_tf32",
                "cudnn_allow_tf32",
                "cuda_matmul_fp32_tf32",
            ),
            allow_tf32,
        ),
        "cpu_mkldnn_untouched": True,
    }


def validate_tf32_evidence(observed: Mapping[str, bool]) -> None:
    """Require every declared selector and the unchanged-CPU scope assertion."""
    requested = observed.get("requested_allow_tf32")
    if type(requested) is not bool or any(type(value) is not bool for value in observed.values()):
        raise ValueError("TF32 evidence requires strict boolean observations")
    if dict(observed) != configured_tf32(requested):
        raise ValueError("TF32 evidence differs from the declared CUDA-only policy")


def validate_device_dtype(torch: Any, device: str, dtype: str) -> None:
    """BF16 requires native support on the selected GPU, never implicit emulation."""
    if dtype != "bfloat16":
        return
    # CPU embeddings retain their existing Torch BF16 software route; native-only
    # admission applies to CUDA. SAM/editors independently require CPU float32.
    if device == "cpu":
        if getattr(torch, "bfloat16", None) is None:
            raise RuntimeError("Torch CPU bfloat16 dtype is unavailable")
        return
    if not device.startswith("cuda"):
        raise RuntimeError("bfloat16 requires a selected CUDA device with native BF16 support")
    try:
        with torch.cuda.device(device):
            supported = torch.cuda.is_bf16_supported(including_emulation=False)
    except Exception as error:
        raise RuntimeError(f"Native bfloat16 support cannot be verified on {device}") from error
    if supported is not True:
        raise RuntimeError(f"Selected device {device} does not support native bfloat16")


@dataclass(frozen=True, slots=True)
class _PrecisionSnapshot:
    cuda_matmul: str
    # Observed only: these selectors are never written by this scope.
    parents_and_cpu: tuple[str, ...]
    cudnn: tuple[str, str]
    legacy_matmul: tuple[str, str | None]


def _legacy_matmul_observation(torch: Any) -> tuple[str, str | None]:
    getter = getattr(torch, "get_float32_matmul_precision", None)
    if not callable(getter):
        raise TorchPrecisionError("unsupported_precision_baseline: legacy matmul getter missing")
    try:
        value = getter()
    except RuntimeError as error:
        # Expected mixed-API observation can occur only after the owned CUDA write.
        if not str(error).startswith(LEGACY_MATMUL_MIXED_ERROR_PREFIX):
            raise TorchPrecisionError(
                "unsupported_precision_baseline: legacy observation failed"
            ) from error
        return ("unreadable", None)
    if type(value) is not str or value not in ("highest", "high", "medium"):
        raise TorchPrecisionError("unsupported_precision_baseline: unknown legacy matmul mode")
    return ("value", value)


def _precision_snapshot(torch: Any) -> _PrecisionSnapshot:
    try:
        backends = torch.backends
        cpu = backends.mkldnn
        snapshot = _PrecisionSnapshot(
            cuda_matmul=backends.cuda.matmul.fp32_precision,
            parents_and_cpu=(
                backends.fp32_precision,
                backends.cudnn.fp32_precision,
                cpu.fp32_precision,
                cpu.matmul.fp32_precision,
                cpu.conv.fp32_precision,
                cpu.rnn.fp32_precision,
            ),
            cudnn=(backends.cudnn.conv.fp32_precision, backends.cudnn.rnn.fp32_precision),
            legacy_matmul=_legacy_matmul_observation(torch),
        )
    except Exception as error:
        raise TorchPrecisionError(
            "unsupported_precision_baseline: Torch precision selectors cannot be captured exactly"
        ) from error
    if (
        type(snapshot.cuda_matmul) is not str
        or any(type(value) is not str for value in snapshot.parents_and_cpu + snapshot.cudnn)
        or snapshot.cuda_matmul not in ("none", "ieee", "tf32")
        or any(value not in ("none", "ieee", "tf32", "bf16") for value in snapshot.parents_and_cpu)
        or any(value not in ("none", "ieee", "tf32") for value in snapshot.cudnn)
    ):
        raise TorchPrecisionError(
            "unsupported_precision_baseline: Unknown Torch precision selector"
        )
    return snapshot


def _restore_precision(torch: Any, baseline: _PrecisionSnapshot) -> None:
    # Only CUDA matmul is owned. Never normalize parents, DEFAULT, or CPU policy.
    torch.backends.cuda.matmul.fp32_precision = baseline.cuda_matmul
    if _precision_snapshot(torch) != baseline:
        raise RuntimeError("Torch did not restore the prior TF32 policy exactly")


def _active_precision(
    baseline: _PrecisionSnapshot,
    allow_tf32: bool,
    legacy: tuple[str, str | None] | None = None,
) -> _PrecisionSnapshot:
    return _PrecisionSnapshot(
        cuda_matmul="tf32" if allow_tf32 else "ieee",
        parents_and_cpu=baseline.parents_and_cpu,
        cudnn=baseline.cudnn,
        legacy_matmul=baseline.legacy_matmul if legacy is None else legacy,
    )


def _precision_evidence(observed: _PrecisionSnapshot, allow_tf32: bool) -> dict[str, bool]:
    evidence = configured_tf32(allow_tf32)
    evidence["cuda_matmul_allow_tf32"] = observed.cuda_matmul == "tf32"
    evidence["cudnn_allow_tf32"] = observed.cudnn == ("tf32", "tf32")
    evidence["cuda_matmul_fp32_tf32"] = observed.cuda_matmul == "tf32"
    return evidence


def read_tf32(torch: Any) -> tuple[bool, bool]:
    selector = torch.backends.cuda.matmul.fp32_precision
    if selector == "none":
        matmul = torch.backends.cuda.matmul.allow_tf32
    elif selector in ("ieee", "tf32"):
        matmul = selector == "tf32"
    else:
        raise RuntimeError("Unknown Torch CUDA matmul selector")
    values = (
        matmul,
        (torch.backends.cudnn.conv.fp32_precision, torch.backends.cudnn.rnn.fp32_precision)
        == ("tf32", "tf32"),
    )
    if any(type(value) is not bool for value in values):
        raise RuntimeError("Torch TF32 readback must contain booleans")
    return values


def _finish_precision_lease(
    torch: Any,
    token: object,
    unpublished: _PrecisionSnapshot | None,
    release_baseline: _PrecisionSnapshot | None,
) -> None:
    """Idempotent release: retain restoration authority until restoration finishes."""
    global _TF32_USERS, _TF32_BASELINE, _TF32_ACTIVE, _TF32_TORCH, _TF32_POLICY, _TF32_POISONED
    with _TF32_LOCK:
        if token not in _TF32_LEASES and unpublished is None:
            _TF32_USERS = len(_TF32_LEASES)
            if release_baseline is not None and not _TF32_LEASES:
                _TF32_BASELINE = None
                _TF32_ACTIVE = None
                _TF32_TORCH = None
                _TF32_POLICY = None
            return
        last = token in _TF32_LEASES and len(_TF32_LEASES) == 1
        baseline = release_baseline if last else unpublished
        if baseline is not None:
            try:
                _restore_precision(torch, baseline)
            except (KeyboardInterrupt, asyncio.CancelledError):
                # One supported interruption; retry the idempotent owned restoration.
                _restore_precision(torch, baseline)
                raise
            except BaseException:
                _TF32_POISONED = True
                _TF32_LEASES.discard(token)
                _TF32_USERS = len(_TF32_LEASES)
                raise
        if last or unpublished is not None:
            _TF32_BASELINE = None
            _TF32_ACTIVE = None
            _TF32_TORCH = None
            _TF32_POLICY = None
        _TF32_LEASES.discard(token)
        _TF32_USERS = len(_TF32_LEASES)


@contextmanager
def torch_tf32_scope(torch: Any, allow_tf32: bool) -> Iterator[dict[str, bool]]:
    """Lease only CUDA matmul; require matching, unchanged cuDNN and CPU state.

    This scope is for synchronous model loading/compute, never across an await.
    Process workers and shared library callers use the same restoring contract.
    """
    global _TF32_USERS, _TF32_POLICY, _TF32_TORCH, _TF32_BASELINE, _TF32_ACTIVE, _TF32_STARTED
    if type(allow_tf32) is not bool:
        raise ValueError("allow_tf32 must be a strict boolean")
    token = object()
    unpublished = None
    release_baseline = None
    admitted = False
    # This envelope starts before the first mutation and includes publication/yield/release.
    try:
        with _TF32_LOCK:
            environment = tf32_environment(allow_tf32)
            if _TF32_LEASES and (_TF32_POLICY is not allow_tf32 or _TF32_TORCH is not torch):
                raise RuntimeError("Concurrent Torch services require the same TF32 policy")
            marker = torch_precision_ownership(torch, allow_tf32)
            _TF32_STARTED = True
            if _TF32_LEASES:
                if _TF32_POLICY is not allow_tf32 or _TF32_TORCH is not torch:
                    raise RuntimeError("Concurrent Torch services require the same TF32 policy")
                assert _TF32_BASELINE is not None
                observed = _precision_snapshot(torch)
                if observed != _TF32_ACTIVE:
                    raise RuntimeError("Torch TF32 policy changed during active execution")
                if observed.legacy_matmul[0] != "value":
                    raise TorchPrecisionError(
                        "unsupported_precision_baseline: overlapping legacy state is unobservable"
                    )
                evidence = _precision_evidence(observed, allow_tf32)
            else:
                if _TF32_BASELINE is not None:
                    raise TorchPrecisionError(
                        "unsupported_precision_baseline: unfinished admission"
                    )
                baseline = _precision_snapshot(torch)
                # Effective getters cannot distinguish inherited from explicit selectors
                # under a parent override. cuDNN also hides an unrestorable DEFAULT.
                if baseline.parents_and_cpu[:3] != ("none", "none", "none"):
                    raise RuntimeError("Torch inherited CUDA precision cannot be captured exactly")
                if baseline.cudnn != (("tf32", "tf32") if allow_tf32 else ("ieee", "ieee")):
                    raise RuntimeError(
                        "Torch cuDNN baseline must already match the requested policy"
                    )
                if baseline.legacy_matmul[0] != "value":
                    raise TorchPrecisionError(
                        "unsupported_precision_baseline: uncapturable legacy mode"
                    )
                unpublished = baseline
                _TF32_BASELINE = baseline
                try:
                    torch.backends.cuda.matmul.fp32_precision = "tf32" if allow_tf32 else "ieee"
                    observed = _precision_snapshot(torch)
                    if observed.cuda_matmul != ("tf32" if allow_tf32 else "ieee"):
                        raise RuntimeError("Torch did not apply the requested TF32 policy")
                    expected = _active_precision(baseline, allow_tf32, observed.legacy_matmul)
                    if observed != expected:
                        raise RuntimeError("Torch changed undeclared precision selectors")
                    # Evidence construction is still part of unpublished admission:
                    # cancellation/failure here must roll back the already-owned write.
                    evidence = _precision_evidence(observed, allow_tf32)
                    _TF32_ACTIVE = expected
                except BaseException:
                    raise
                _TF32_POLICY = allow_tf32
                _TF32_TORCH = torch
            # All fallible backend reads finish before the lease is counted/published.
            release_baseline = _TF32_BASELINE
            _TF32_LEASES.add(token)
            unpublished = None
            _TF32_USERS = len(_TF32_LEASES)
            expected_evidence = dict(evidence)
            admitted = True
        logging.getLogger(__name__).info(
            "Torch precision applied",
            extra={
                "tf32": dict(evidence),
                "tf32_environment": dict(environment),
                "precision_owner": dict(marker),
            },
        )
        if evidence != expected_evidence:
            raise RuntimeError("Torch precision evidence changed before execution")
        yield evidence
    finally:
        try:
            if admitted:
                with _TF32_LOCK:
                    if tf32_environment(allow_tf32) != environment:
                        raise RuntimeError("TF32 environment changed during active execution")
                    if _precision_snapshot(torch) != _TF32_ACTIVE:
                        raise RuntimeError("Torch TF32 policy changed during active execution")
                    validate_tf32_evidence(evidence)
                    if evidence != expected_evidence:
                        raise RuntimeError("Torch precision evidence differs from execution")
                    if torch_precision_ownership(torch, allow_tf32) != marker:
                        raise RuntimeError("Torch precision ownership changed during execution")
        finally:
            try:
                _finish_precision_lease(torch, token, unpublished, release_baseline)
            except BaseException:
                # Also covers an interruption before entering the release helper.
                _finish_precision_lease(torch, token, unpublished, release_baseline)
                raise


def editor_compute_bytes(dtype: str) -> int:
    """Source-qualified FLUX/Qwen allowlist; no aliases or implicit substitution."""
    if dtype == "bfloat16":
        return 2
    if dtype == "float32":
        return 4
    raise ValueError(
        "FLUX.2/Qwen-Image-2.1 compute dtype must be bfloat16 or float32; "
        "float16 is not source-qualified"
    )


# Artifact-bound: the pinned WeeLLM RAM seeker holds safetensors shards; GGUF files are
# counted too, so the measured size is an upper bound.
_WEELLM_CACHED_WEIGHT_SUFFIXES = (".safetensors", ".gguf")


class WeeLLMRamCacheLinkError(ValueError):
    """A ``cache_to_ram`` artifact is a symlink or junction (docs/model-storage.md)."""


def _refuse_link(path: str | os.PathLike[str]) -> None:
    # A link's size is not its target's, and a junction is not a symlink to os.walk, so
    # either would make the measured RAM bound wrong or escape the artifact tree.
    if os.path.islink(path) or os.path.isjunction(path):
        raise WeeLLMRamCacheLinkError(f"WeeLLM cache_to_ram refuses a linked path: {path}")


def _weellm_weight_files(root: str | os.PathLike[str]) -> list[str]:
    _refuse_link(root)
    if os.path.isfile(root):
        return [os.fspath(root)]
    files: list[str] = []
    # Top-down: each directory's entries are refused before os.walk descends into them.
    for directory, dirs, names in os.walk(root, followlinks=False):
        for name in (*dirs, *names):
            _refuse_link(os.path.join(directory, name))
        files.extend(
            os.path.join(directory, name)
            for name in names
            if name.lower().endswith(_WEELLM_CACHED_WEIGHT_SUFFIXES)
        )
    return files


def weellm_ram_cache_bytes(paths: Collection[str | os.PathLike[str]]) -> int:
    """Bytes ``cache_to_ram`` may hold: each listed file, plus every weight file under each
    listed directory, counted once; a symlink or junction anywhere raises
    ``WeeLLMRamCacheLinkError``."""

    seen: set[str] = set()
    total = 0
    for root in paths:
        for candidate in _weellm_weight_files(root):
            key = os.path.normcase(os.path.abspath(candidate))
            if key in seen:
                continue
            seen.add(key)
            total += os.stat(candidate, follow_symlinks=False).st_size
    return total


def weellm_ram_cache_fits(paths: Collection[str | os.PathLike[str]], ram_budget_bytes: int) -> bool:
    """Whether the RSS budget WeeLLM is given covers the shards ``cache_to_ram`` keeps
    resident (decision 369). Raises ``WeeLLMRamCacheLinkError`` for a linked artifact."""

    return weellm_ram_cache_bytes(paths) <= ram_budget_bytes


# Unit of the pinned WeeLLM 0.1.0 budget arguments: the streamer multiplies them by 1024**3.
_WEELLM_BUDGET_UNIT_BYTES = 1 << 30


def weellm_budget_gb(value_bytes: int | None) -> float | None:
    """A byte budget as the GiB float WeeLLM reads; exact for every integer below 2**53."""

    return None if value_bytes is None else value_bytes / _WEELLM_BUDGET_UNIT_BYTES


def validate_weellm_budget_bytes(
    device: str, vram_budget_bytes: int | None, vram_reserve_bytes: int, ram_budget_bytes: int
) -> None:
    """Child-side check of the WeeLLM budgets (B3): integer bytes and no source ceiling.

    The floors equal the profile's: a CUDA streaming budget of at least 1 GiB (which excludes
    the reserve) and a positive reserve; the CPU has neither.
    """

    if type(ram_budget_bytes) is not int or ram_budget_bytes < 1:
        raise ValueError("WeeLLM RAM budget must be a positive integer byte count")
    if device == "cuda":
        if (
            type(vram_budget_bytes) is not int
            or type(vram_reserve_bytes) is not int
            or vram_budget_bytes < _WEELLM_BUDGET_UNIT_BYTES
            or vram_reserve_bytes < 1
        ):
            raise ValueError("WeeLLM VRAM budget or reserve is invalid")
    elif vram_budget_bytes is not None or vram_reserve_bytes != 0:
        raise ValueError("CPU WeeLLM execution has no VRAM budget or reserve")


def exact_weellm_dtype(base: Any, device: str, requested: Any, torch: Any) -> Any:
    """Refuse the pinned builder's automatic dtype substitution before weight load."""
    validate_device_dtype(torch, device, "bfloat16" if requested is torch.bfloat16 else "float32")
    resolver = getattr(base, "_resolve_dtype", None)
    if not callable(resolver):
        raise RuntimeError("Pinned WeeLLM dtype resolver is unavailable")
    # Torch device context restores the caller device and makes the support probe
    # examine the selected GPU rather than the process default GPU.
    with torch.cuda.device(device):
        resolved = resolver(device, requested)
    if resolved is not requested:
        raise RuntimeError(
            "Requested compute dtype is unsupported on this hardware; substitution is refused"
        )
    return requested

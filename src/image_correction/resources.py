"""On-demand ownership and deterministic cleanup for project resources."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from threading import RLock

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


@dataclass(slots=True)
class _ResourceRecord:
    start: LifecycleCallback
    stop: LifecycleCallback
    state: ResourceState = ResourceState.STOPPED
    leases: int = 0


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


class ResourceManager:
    """Synchronously start owned resources on demand and stop them at zero leases."""

    def __init__(self, *, allow_warm_pool: bool = False, idle_grace_seconds: float = 0) -> None:
        if (
            type(allow_warm_pool) is not bool
            or not isinstance(idle_grace_seconds, (int, float))
            or isinstance(idle_grace_seconds, bool)
        ):
            raise TypeError("Resource residency settings must use exact boolean/numeric types.")
        if allow_warm_pool or idle_grace_seconds != 0:
            raise ValueError("Warm resource residency is not enabled by the default profile.")
        self._records: dict[str, _ResourceRecord] = {}
        self._lock = RLock()

    def register(self, name: str, *, start: LifecycleCallback, stop: LifecycleCallback) -> None:
        with self._lock:
            if not name or name in self._records:
                raise ResourceLifecycleError("Resource name must be non-empty and unique.")
            self._records[name] = _ResourceRecord(start=start, stop=stop)

    def acquire(self, name: str) -> ResourceLease:
        with self._lock:
            record = self._record(name)
            if record.state is ResourceState.STOPPED:
                record.state = ResourceState.STARTING
                try:
                    _run_sync(record.start)
                except BaseException as start_error:
                    try:
                        _run_sync(record.stop)
                    except BaseException as stop_error:
                        record.state = ResourceState.STOP_FAILED
                        raise ResourceLifecycleError(
                            "Resource start failed and cleanup also failed."
                        ) from stop_error
                    else:
                        record.state = ResourceState.STOPPED
                    raise start_error
                record.state = ResourceState.RUNNING
            if record.state is not ResourceState.RUNNING:
                raise ResourceLifecycleError("Resource is not available for a new lease.")
            record.leases += 1
        return ResourceLease(self, name)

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
            record.state = ResourceState.STOPPING
            try:
                _run_sync(record.stop)
            except BaseException:
                record.state = ResourceState.STOP_FAILED
                raise
            else:
                record.state = ResourceState.STOPPED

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
            for record in self._records.values():
                record.leases = 0
                if record.state is ResourceState.STOPPED:
                    continue
                record.state = ResourceState.STOPPING
                try:
                    _run_sync(record.stop)
                except BaseException as error:
                    record.state = ResourceState.STOP_FAILED
                    errors.append(error)
                else:
                    record.state = ResourceState.STOPPED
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
    """Asynchronous counterpart with cancellation-safe lease cleanup."""

    def __init__(self, *, allow_warm_pool: bool = False, idle_grace_seconds: float = 0) -> None:
        if (
            type(allow_warm_pool) is not bool
            or not isinstance(idle_grace_seconds, (int, float))
            or isinstance(idle_grace_seconds, bool)
        ):
            raise TypeError("Resource residency settings must use exact boolean/numeric types.")
        if allow_warm_pool or idle_grace_seconds != 0:
            raise ValueError("Warm resource residency is not enabled by the default profile.")
        self._records: dict[str, _ResourceRecord] = {}
        self._lock = asyncio.Lock()

    async def register(
        self,
        name: str,
        *,
        start: LifecycleCallback,
        stop: LifecycleCallback,
    ) -> None:
        async with self._lock:
            if not name or name in self._records:
                raise ResourceLifecycleError("Resource name must be non-empty and unique.")
            self._records[name] = _ResourceRecord(start=start, stop=stop)

    async def acquire(self, name: str) -> AsyncResourceLease:
        async with self._lock:
            record = self._record(name)
            if record.state is ResourceState.STOPPED:
                record.state = ResourceState.STARTING
                try:
                    await _run_async(record.start)
                except BaseException as start_error:
                    try:
                        await _run_async_cleanup(record.stop)
                    except BaseException as stop_error:
                        record.state = ResourceState.STOP_FAILED
                        raise ResourceLifecycleError(
                            "Resource start failed and cleanup also failed."
                        ) from stop_error
                    else:
                        record.state = ResourceState.STOPPED
                    raise start_error
                record.state = ResourceState.RUNNING
            if record.state is not ResourceState.RUNNING:
                raise ResourceLifecycleError("Resource is not available for a new lease.")
            record.leases += 1
        return AsyncResourceLease(self, name)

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
            record.state = ResourceState.STOPPING
            try:
                await _run_async_cleanup(record.stop)
            except BaseException:
                record.state = ResourceState.STOP_FAILED
                raise
            else:
                record.state = ResourceState.STOPPED

    @asynccontextmanager
    async def use(self, name: str) -> AsyncIterator[AsyncResourceLease]:
        lease = await self.acquire(name)
        try:
            yield lease
        finally:
            await lease.release()

    async def aclose(self) -> None:
        """Stop all resources even if callers abandoned outstanding leases."""

        errors: list[BaseException] = []
        async with self._lock:
            for record in self._records.values():
                record.leases = 0
                if record.state is ResourceState.STOPPED:
                    continue
                record.state = ResourceState.STOPPING
                try:
                    await _run_async_cleanup(record.stop)
                except BaseException as error:
                    record.state = ResourceState.STOP_FAILED
                    errors.append(error)
                else:
                    record.state = ResourceState.STOPPED
        if errors:
            raise ResourceLifecycleError("One or more resources failed to stop.") from errors[0]

    async def snapshot(self) -> dict[str, tuple[ResourceState, int]]:
        async with self._lock:
            return {name: (item.state, item.leases) for name, item in self._records.items()}

    def _record(self, name: str) -> _ResourceRecord:
        try:
            return self._records[name]
        except KeyError as error:
            raise ResourceLifecycleError("Unknown project-owned resource.") from error

    async def __aenter__(self) -> AsyncResourceManager:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

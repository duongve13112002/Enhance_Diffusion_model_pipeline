"""Per-operation admission, its linearization lock and the owned operation seams.

The release gate in ``auto_reference_access`` admits exactly two execution contexts: the
dispatch thread itself, and an operation admitted through this module whose token is
still live. Every change of release authority is linearized by ``AUTHORITY_LOCK``: the
gate's local checks and handoff, token revocation and close, scope exit and lease
registration. SQLite writer exclusion separately orders durable revocation. A local
revocation that took the lock before the handoff refuses the
release; one that took it afterwards addresses a copy already handed to the transport,
which is the declared boundary. Nothing blocks on network I/O under the lock.

Cancelling the owner task that awaits an admitted operation revokes the token inside
``Task.cancel()`` itself: the waiter the owner blocks on is an ``asyncio.Future`` whose
``cancel`` revokes first (Python 3.12 ``tasks.py``, ``Task.cancel`` cancels
``_fut_waiter`` synchronously). Nothing depends on the owner resuming first.
"""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Callable, Coroutine, Generator, Iterator
from concurrent.futures import Future as ConcurrentFuture
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from typing import Any, Literal, Protocol

from image_correction.wait_limits import bounded_wait

AUTHORITY_LOCK = threading.RLock()
"""The single linearization point for automatic-reference release authority."""

_AUTHORITY_CHANGED = threading.Condition(AUTHORITY_LOCK)


class OwnedOperation(Protocol):
    """What an owner needs from a detached operation it no longer awaits."""

    def cancel(self, msg: str | None = None) -> bool: ...

    def done(self) -> bool: ...

    def result(self) -> Any: ...

    def add_done_callback(self, callback: Callable[[Any], object], /) -> None: ...


class OperationAdmission:
    """One operation's admission; revocation is irreversible and chains to parents."""

    __slots__ = ("_group", "_origin_pid", "_parent", "_state")

    def __init__(
        self, parent: OperationAdmission | None = None, *, group: OperationGroup | None = None
    ) -> None:
        self._origin_pid = os.getpid()
        self._group = group
        self._parent = parent
        self._state: Literal["live", "revoked", "closed"] = "live"

    def live(self) -> bool:
        if self._origin_pid != os.getpid():
            return False
        with AUTHORITY_LOCK:
            return self._live_locked(os.getpid())

    def wait_revoked(self, timeout: float) -> bool:
        """Wait at most the retry delay, waking on own, parent or group closure."""
        with _AUTHORITY_CHANGED:
            return _AUTHORITY_CHANGED.wait_for(
                lambda: not self._live_locked(os.getpid()), timeout=bounded_wait(timeout)
            )

    def _live_locked(self, process: int) -> bool:
        """Leaf check: caller holds L; no callbacks or nested lock acquisition."""
        admission: OperationAdmission | None = self
        while admission is not None:
            group = admission._group
            if (
                admission._origin_pid != process
                or admission._state != "live"
                or (group is not None and (group._origin_pid != process or group._closing))
            ):
                return False
            admission = admission._parent
        return True

    def revoke(self) -> None:
        with AUTHORITY_LOCK:
            self._state = "revoked"
            _AUTHORITY_CHANGED.notify_all()

    def close(self) -> None:
        """Mark a normally completed operation; a revoked one stays revoked."""
        with AUTHORITY_LOCK:
            if self._state == "live":
                self._state = "closed"
                _AUTHORITY_CHANGED.notify_all()


_ADMISSION: ContextVar[OperationAdmission | None] = ContextVar(
    "automatic_reference_admission", default=None
)


def current_admission() -> OperationAdmission | None:
    return _ADMISSION.get()


class OperationGroup:
    """A consumer's live operations; ``close()`` revokes them all before any drain.

    Each consumer operation that may release automatic bytes (an edit, an inline
    completion, a visual call) runs inside ``operation()``; its token is the parent of
    every worker or task the operation starts, so revoking it refuses them all.
    """

    __slots__ = ("_closing", "_live", "_origin_pid")

    def __init__(self) -> None:
        self._origin_pid = os.getpid()
        self._closing = False
        self._live: set[OperationAdmission] = set()

    @contextmanager
    def operation(self) -> Iterator[OperationAdmission]:
        admission = OperationAdmission(parent=_ADMISSION.get(), group=self)
        with AUTHORITY_LOCK:
            if self._closing or self._origin_pid != os.getpid():
                admission._state = "revoked"
            self._live.add(admission)
        token = _ADMISSION.set(admission)
        try:
            yield admission
        except BaseException:
            admission.revoke()
            raise
        else:
            admission.close()
        finally:
            _ADMISSION.reset(token)
            with AUTHORITY_LOCK:
                self._live.discard(admission)

    def revoke_all(self) -> None:
        with AUTHORITY_LOCK:
            for admission in list(self._live):
                admission.revoke()

    def begin_close(self) -> None:
        """Irreversibly close automatic admission before consumer draining starts."""
        with AUTHORITY_LOCK:
            self._closing = True
            for admission in self._live:
                admission._state = "revoked"
            _AUTHORITY_CHANGED.notify_all()


class _OperationWaiter(asyncio.Future[Any]):
    """The future an owner task blocks on; ``Task.cancel`` reaches ``cancel`` first."""

    def __init__(self, admission: OperationAdmission, *, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__(loop=loop)
        self._admission = admission

    def cancel(self, msg: str | None = None) -> bool:
        self._admission.revoke()
        return super().cancel(msg)


class _AdmittedOperation[ResultT]:
    """An awaitable owned operation whose owner-side cancellation revokes admission first."""

    __slots__ = ("_admission", "_loop", "_result")

    def __init__(self, admission: OperationAdmission, loop: asyncio.AbstractEventLoop) -> None:
        self._admission = admission
        self._loop = loop
        self._result: asyncio.Future[ResultT] = loop.create_future()

    @property
    def admission(self) -> OperationAdmission:
        return self._admission

    def _cancel_inner(self, msg: str | None) -> bool:
        raise NotImplementedError

    def cancel(self, msg: str | None = None) -> bool:
        """Revoke first, then cancel the backing work; the result settles per backing kind.

        Ownership settles only when backing work actually terminates. A cancelled
        thread proxy can report cancellation while ownership remains live.
        """
        self._admission.revoke()
        return self._cancel_inner(msg)

    def done(self) -> bool:
        return self._backing().done()

    def cancelled(self) -> bool:
        # Cancellation is the caller's outcome; done() separately tracks ownership.
        return self._result.cancelled()

    def result(self) -> ResultT:
        self._reconcile()
        return self._result.result()

    def exception(self) -> BaseException | None:
        self._reconcile()
        return self._result.exception()

    def _backing(self) -> asyncio.Future[ResultT] | ConcurrentFuture[ResultT]:
        raise NotImplementedError

    def _reconcile(self) -> None:
        raise NotImplementedError

    def add_done_callback(self, callback: Callable[[Any], object], /) -> None:
        context = copy_context()

        def terminal(_: object) -> None:
            try:
                self._loop.call_soon_threadsafe(callback, self, context=context)
            except RuntimeError:
                # A closed owner loop cannot consume a notification. Backing cleanup
                # (including executor shutdown) remains owned by the backing callback.
                return

        self._backing().add_done_callback(terminal)

    async def wait(self, timeout: float | None) -> bool:
        """Block the owner on an admission-bound waiter; ``False`` once ``timeout`` lapses.

        A lapsed timeout revokes the admission before the owner resumes, so an operation
        the owner stopped waiting for cannot release afterwards.
        """
        return await self._wait(timeout, terminal_only=True)

    async def _wait(self, timeout: float | None, *, terminal_only: bool) -> bool:
        self._reconcile()
        if self.done():
            return True
        waiter = _OperationWaiter(self._admission, loop=self._loop)

        def settle(_: object) -> None:
            if not waiter.done() and (self.done() or not terminal_only):
                waiter.set_result(True)

        def expire() -> None:
            if waiter.done():
                return
            # A result settled in this same loop iteration is done, not lapsed: its
            # ``settle`` callback is merely queued behind this due timer.
            self._reconcile()
            if not self.done():
                self._admission.revoke()
            waiter.set_result(self.done())

        self._result.add_done_callback(settle)
        # A cancelled caller proxy may settle long before its thread terminates.
        # Ownership waiters need a distinct notification from the backing object.
        self.add_done_callback(settle)
        handle = None if timeout is None else self._loop.call_later(timeout, expire)
        try:
            await waiter
            # Match asyncio.wait's observer semantics at owner resumption. A timer
            # may already have revoked admission; terminal reconciliation never revives it.
            self._reconcile()
            return self.done()
        finally:
            if handle is not None:
                handle.cancel()
            self._result.remove_done_callback(settle)

    def __await__(self) -> Generator[Any, None, ResultT]:
        return self._await().__await__()

    async def _await(self) -> ResultT:
        await self._wait(None, terminal_only=False)
        return self._result.result()


class AdmittedWork[ResultT](_AdmittedOperation[ResultT]):
    """Thread-backed admitted work; the thread runs to its end and is refused if revoked."""

    __slots__ = ("_inner",)

    def __init__(
        self,
        admission: OperationAdmission,
        inner: ConcurrentFuture[ResultT],
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        super().__init__(admission, loop)
        self._inner = inner
        inner.add_done_callback(self._settle)

    def _settle(self, _: ConcurrentFuture[ResultT]) -> None:
        if self._loop.is_closed():
            return
        try:
            self._loop.call_soon_threadsafe(self._copy_result)
        except RuntimeError:
            # The loop closed between the check and the call; nothing can observe it.
            return

    def _copy_result(self) -> None:
        if self._result.done():
            return
        if self._inner.cancelled():
            self._result.cancel()
            return
        error = self._inner.exception()
        if error is not None:
            self._result.set_exception(error)
        else:
            self._result.set_result(self._inner.result())

    def _backing(self) -> ConcurrentFuture[ResultT]:
        return self._inner

    def _reconcile(self) -> None:
        if asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("admitted result requires its owner loop")
        if self._inner.done():
            self._copy_result()

    def _cancel_inner(self, msg: str | None) -> bool:
        cancelled = self._inner.cancel()
        try:
            owner_loop = asyncio.get_running_loop() is self._loop
        except RuntimeError:
            owner_loop = False
        if owner_loop:
            self._reconcile()
            return self._result.cancel(msg) or cancelled
        # Only the owner loop mutates asyncio proxies, including explicit cancel.
        self._loop.call_soon_threadsafe(self._cancel_proxy, msg)
        return cancelled or (not self._inner.done() and not self._result.done())

    def _cancel_proxy(self, msg: str | None) -> None:
        self._reconcile()
        self._result.cancel(msg)


class AdmittedTask[ResultT](_AdmittedOperation[ResultT]):
    """Task-backed admitted work; the task's context carries its own child admission."""

    __slots__ = ("_task",)

    def __init__(
        self,
        admission: OperationAdmission,
        task: asyncio.Task[ResultT],
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        super().__init__(admission, loop)
        self._task = task
        task.add_done_callback(self._copy_result)

    def _copy_result(self, task: asyncio.Task[ResultT]) -> None:
        self._admission.close()
        if self._result.done():
            return
        if task.cancelled():
            self._result.cancel()
            return
        error = task.exception()
        if error is not None:
            self._result.set_exception(error)
        else:
            self._result.set_result(task.result())

    def _cancel_inner(self, msg: str | None) -> bool:
        return self._task.cancel(msg)

    def _backing(self) -> asyncio.Task[ResultT]:
        return self._task

    def _reconcile(self) -> None:
        if asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("admitted result requires its owner loop")
        if self._task.done():
            self._copy_result(self._task)


def submit_ephemeral_cpu_work[ResultT](
    function: Callable[..., ResultT],
    *args: Any,
    **kwargs: Any,
) -> AdmittedWork[ResultT]:
    """Run bounded CPU work in an admitted one-worker executor retained only until done."""

    loop = asyncio.get_running_loop()
    admission = OperationAdmission(parent=_ADMISSION.get())
    context = copy_context()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="admitted-cpu-work")

    def run() -> ResultT:
        token = _ADMISSION.set(admission)
        try:
            return function(*args, **kwargs)
        finally:
            _ADMISSION.reset(token)

    try:
        concurrent = executor.submit(context.run, run)
    except BaseException:
        admission.revoke()
        executor.shutdown(wait=False, cancel_futures=True)
        raise

    def release_executor(_: ConcurrentFuture[ResultT]) -> None:
        admission.close()
        executor.shutdown(wait=False, cancel_futures=True)

    concurrent.add_done_callback(release_executor)
    return AdmittedWork(admission, concurrent, loop)


def admit_task[ResultT](coroutine: Coroutine[Any, Any, ResultT]) -> AdmittedTask[ResultT]:
    """Start ``coroutine`` as a task under its own child admission of the current one."""

    loop = asyncio.get_running_loop()
    admission = OperationAdmission(parent=_ADMISSION.get())
    context = copy_context()
    context.run(_ADMISSION.set, admission)
    try:
        task = loop.create_task(coroutine, context=context)
    except BaseException:
        admission.revoke()
        raise
    return AdmittedTask(admission, task, loop)


async def run_admitted_thread[ResultT](
    function: Callable[..., ResultT], /, *args: Any, **kwargs: Any
) -> ResultT:
    """The owned replacement for ``asyncio.to_thread`` on paths that release bytes."""

    return await submit_ephemeral_cpu_work(function, *args, **kwargs)

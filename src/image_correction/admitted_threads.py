"""Per-operation admission for worker seams that may release automatic reference bytes.

The release gate in ``auto_reference_access`` admits exactly two execution contexts: the
dispatch thread itself, and a worker started through this module whose admission token
is still live. Cancelling an owned worker revokes its token synchronously, before any
drain or close, so a worker that resumes afterwards is refused at the gate. Nothing here
depends on the event loop noticing the cancellation first.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Generator
from concurrent.futures import Future as ConcurrentFuture
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from threading import Lock
from typing import Any, Literal, Protocol


class OwnedOperation(Protocol):
    """What an owner needs from a detached operation: asyncio futures and admitted work."""

    def cancel(self, msg: str | None = None) -> bool: ...

    def done(self) -> bool: ...

    def result(self) -> Any: ...

    def add_done_callback(self, callback: Callable[[Any], object], /) -> None: ...


class OperationAdmission:
    """One operation's admission; revocation is irreversible and chains to parents."""

    __slots__ = ("_lock", "_parent", "_state")

    def __init__(self, parent: OperationAdmission | None = None) -> None:
        self._lock = Lock()
        self._parent = parent
        self._state: Literal["live", "revoked", "closed"] = "live"

    def live(self) -> bool:
        with self._lock:
            if self._state != "live":
                return False
        return self._parent is None or self._parent.live()

    def revoke(self) -> None:
        with self._lock:
            self._state = "revoked"

    def close(self) -> None:
        """Mark a normally completed operation; a revoked one stays revoked."""
        with self._lock:
            if self._state == "live":
                self._state = "closed"


_ADMISSION: ContextVar[OperationAdmission | None] = ContextVar(
    "automatic_reference_admission", default=None
)


def current_admission() -> OperationAdmission | None:
    return _ADMISSION.get()


class AdmittedWork[ResultT]:
    """An awaitable owned worker result whose cancellation revokes admission first.

    Awaiting it is shielded: the caller's cancellation revokes the token and raises in
    the caller, while the worker thread runs to its end and is refused at the gate.
    ``cancel()`` revokes, then cancels the thread work if it has not started.
    """

    __slots__ = ("_admission", "_future", "_inner")

    def __init__(
        self,
        admission: OperationAdmission,
        inner: ConcurrentFuture[ResultT],
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        self._admission = admission
        self._inner = inner
        self._future: asyncio.Future[ResultT] = loop.create_future()
        inner.add_done_callback(self._settle)

    def _settle(self, _: ConcurrentFuture[ResultT]) -> None:
        loop = self._future.get_loop()
        if loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._copy_result)
        except RuntimeError:
            # The loop closed between the check and the call; nothing can observe it.
            return

    def _copy_result(self) -> None:
        if self._future.done():
            return
        if self._inner.cancelled():
            self._future.cancel()
            return
        error = self._inner.exception()
        if error is not None:
            self._future.set_exception(error)
        else:
            self._future.set_result(self._inner.result())

    @property
    def admission(self) -> OperationAdmission:
        return self._admission

    def cancel(self, msg: str | None = None) -> bool:
        self._admission.revoke()
        self._inner.cancel()
        return self._future.cancel(msg)

    def done(self) -> bool:
        return self._future.done()

    def cancelled(self) -> bool:
        return self._future.cancelled()

    def result(self) -> ResultT:
        return self._future.result()

    def exception(self) -> BaseException | None:
        return self._future.exception()

    def add_done_callback(self, callback: Callable[[Any], object], /) -> None:
        self._future.add_done_callback(lambda _: callback(self))

    def __await__(self) -> Generator[Any, None, ResultT]:
        return self._await().__await__()

    async def _await(self) -> ResultT:
        try:
            return await asyncio.shield(self._future)
        except BaseException:
            # Revoke before the caller can drain or close anything the worker still uses.
            self._admission.revoke()
            raise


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


async def run_admitted_thread[ResultT](
    function: Callable[..., ResultT], /, *args: Any, **kwargs: Any
) -> ResultT:
    """The owned replacement for ``asyncio.to_thread`` on paths that release bytes."""

    return await submit_ephemeral_cpu_work(function, *args, **kwargs)

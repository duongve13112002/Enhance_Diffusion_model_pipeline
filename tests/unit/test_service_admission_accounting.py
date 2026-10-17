"""The in-app request count never drifts (S1 fix round 1; class 13, decision 130; R-254, R-261).

The four boundary middlewares that count admitted requests (knowledge, managed embedding, DINO
and OCR) share one invariant: a slot is released exactly when it was taken, whatever ends the
request (completion, an error, a timeout, a cancelled caller) and whether or not it was a
signal request. The property below drives each middleware with a scripted app and real, tiny
deadlines; the examples pin the sibling forms the sweep found.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from test_knowledge_api import _api_settings

from image_correction.dino_server import DinoBoundary
from image_correction.embedding_server import _EmbeddingBoundaryMiddleware
from image_correction.knowledge_api import _KnowledgeBoundaryMiddleware
from image_correction.ocr_server import OcrBoundary
from image_correction.service_signal_front import ActiveRequests

CAP = 2
# Real deadlines, kept tiny: a timeout step costs about this long.
REQUEST_TIMEOUT = 0.1
CLEANUP_TIMEOUT = 0.04

Build = Callable[[ASGIApp, ActiveRequests, int], Any]


def _flat_settings(cap: int) -> SimpleNamespace:
    return SimpleNamespace(
        max_request_bytes=8_192,
        max_response_bytes=32_768,
        max_concurrent_requests=cap,
        request_timeout_seconds=REQUEST_TIMEOUT,
        cleanup_timeout_seconds=CLEANUP_TIMEOUT,
    )


def _embedding(app: ASGIApp, load: ActiveRequests, cap: int) -> Any:
    settings: Any = _flat_settings(cap)
    return _EmbeddingBoundaryMiddleware(app, settings=settings, active=load)


def _dino(app: ASGIApp, load: ActiveRequests, cap: int) -> Any:
    settings: Any = _flat_settings(cap)
    return DinoBoundary(app, settings=settings, active=load)


def _ocr(app: ASGIApp, load: ActiveRequests, cap: int) -> Any:
    api = SimpleNamespace(
        max_request_bytes=8_192,
        max_response_bytes=32_768,
        max_concurrent_requests=cap,
        cleanup_timeout_seconds=CLEANUP_TIMEOUT,
    )
    settings: Any = SimpleNamespace(api=api, request_timeout_seconds=REQUEST_TIMEOUT)
    return OcrBoundary(app, settings=settings, active=load)


def _knowledge(app: ASGIApp, load: ActiveRequests, cap: int) -> Any:
    settings = _api_settings(
        max_concurrent_requests=cap,
        request_timeout_seconds=REQUEST_TIMEOUT,
        cleanup_timeout_seconds=CLEANUP_TIMEOUT,
        public_request_timeout_ms=100,
    )
    return _KnowledgeBoundaryMiddleware(app, settings=settings, load=load)


BUILDERS: dict[str, Build] = {
    "knowledge": _knowledge,
    "embedding": _embedding,
    "dino": _dino,
    "ocr": _ocr,
}
# The attribute holding each middleware's admission lock (OCR has none: its count is synchronous).
LOCKS = {"knowledge": "_active_lock", "embedding": "_lock", "dino": "_lock"}


def _scope(signal: bool, index: int) -> Scope:
    path = "/health" if signal else "/work"
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET" if signal else "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": f"i={index}".encode(),
        "root_path": "",
        "headers": [],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 80),
        "state": {},
    }


async def _receive() -> Message:
    return {"type": "http.request", "body": b"", "more_body": False}


class Script:
    """Per-request behaviour of the scripted inner app, keyed by the index in the query."""

    def __init__(self) -> None:
        self.modes: list[str] = []
        self.gates: list[asyncio.Event] = []
        # Work requests whose inner app is running right now: the cap is about this, not about
        # how many handlers wait (signal requests are not counted).
        self.running = 0

    def add(self, mode: str) -> int:
        self.modes.append(mode)
        self.gates.append(asyncio.Event())
        return len(self.modes) - 1

    async def app(self, scope: Scope, receive: Receive, send: Send) -> None:
        _ = receive
        index = int(scope["query_string"].decode().split("=")[1])
        work = scope["path"] == "/work"
        self.running += work
        try:
            if self.modes[index] == "hang":
                await asyncio.sleep(3600)
            if self.modes[index] == "stubborn":
                # Ignores cancellation until its gate opens, like work stuck in a native call.
                while not self.gates[index].is_set():
                    with contextlib.suppress(asyncio.CancelledError):
                        await self.gates[index].wait()
            await self.gates[index].wait()
            if self.modes[index] == "error":
                raise RuntimeError("scripted failure")
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})
        finally:
            self.running -= work


async def _settle(middleware: Any, load: ActiveRequests) -> None:
    """Wait (bounded) until every timed-out request has finished its drain."""
    for _ in range(400):
        if load.count == 0 and not getattr(middleware, "_draining", None):
            return
        await asyncio.sleep(0.005)


async def _client(middleware: Any, scope: Scope, sent: list[Message]) -> None:
    async def send(message: Message) -> None:
        sent.append(message)

    with contextlib.suppress(RuntimeError):
        await middleware(scope, _receive, send)


def _in_bounds(load: ActiveRequests, script: Script) -> None:
    assert 0 <= load.count <= CAP, load.count
    # A slot is never free while the work it guarded still runs (S1 fix round 2).
    assert script.running <= load.count, (script.running, load.count)
    assert script.running <= CAP, script.running


Action = tuple[Any, ...]


async def _drive(name: str, actions: list[Action]) -> None:
    load = ActiveRequests()
    script = Script()
    middleware = BUILDERS[name](script.app, load, CAP)
    clients: list[asyncio.Task[None]] = []
    try:
        for action in actions:
            kind = action[0]
            if kind == "start":
                _, signal, mode = action
                index = script.add(mode)
                clients.append(asyncio.create_task(_client(middleware, _scope(signal, index), [])))
            elif kind == "finish" and clients:
                script.gates[action[1] % len(clients)].set()
            elif kind == "cancel" and clients:
                clients[action[1] % len(clients)].cancel()
            elif kind == "tick":
                await asyncio.sleep(REQUEST_TIMEOUT * 2)
            for _ in range(3):
                await asyncio.sleep(0)
            _in_bounds(load, script)
    finally:
        # Also after a failed bound: a stubborn request must not outlive the test loop.
        for gate in script.gates:
            gate.set()
    await asyncio.gather(*clients, return_exceptions=True)
    shutdown = getattr(middleware, "_shutdown_owned_requests", None)
    if shutdown is not None:
        await shutdown()
    await _settle(middleware, load)
    assert load.count == 0


_ACTIONS = st.lists(
    st.one_of(
        st.tuples(
            st.just("start"),
            st.booleans(),
            st.sampled_from(("finish", "error", "hang", "stubborn")),
        ),
        st.tuples(st.just("finish"), st.integers(0, 9)),
        st.tuples(st.just("cancel"), st.integers(0, 9)),
        st.tuples(st.just("tick")),
    ),
    max_size=7,
)


@pytest.mark.parametrize("name", sorted(BUILDERS))
@settings(max_examples=25)
@given(actions=_ACTIONS)
def test_the_count_stays_within_zero_and_the_cap_and_ends_at_zero(
    name: str, actions: list[Action]
) -> None:
    asyncio.run(_drive(name, actions))


@pytest.mark.parametrize("name", sorted(BUILDERS))
@pytest.mark.parametrize("signal", [True, False])
@pytest.mark.parametrize("mode", ["finish", "error", "hang"])
@pytest.mark.asyncio
async def test_every_ending_of_a_request_returns_the_count_to_zero(
    name: str, signal: bool, mode: str
) -> None:
    await _drive(name, [("start", signal, mode), ("tick",)])


@pytest.mark.parametrize("name", sorted(BUILDERS))
@pytest.mark.asyncio
async def test_a_timed_out_signal_request_is_answered_and_leaves_the_count_at_zero(
    name: str,
) -> None:
    load = ActiveRequests()
    script = Script()
    middleware = BUILDERS[name](script.app, load, CAP)
    sent: list[Message] = []
    await _client(middleware, _scope(True, script.add("hang")), sent)
    assert sent[0]["status"] == 504
    assert load.count == 0
    await _settle(middleware, load)
    assert load.count == 0
    # The next work request is admitted against a true count of zero.
    second: list[Message] = []
    index = script.add("finish")
    script.gates[index].set()
    await _client(middleware, _scope(False, index), second)
    assert second[0]["status"] == 200 and load.count == 0


@pytest.mark.parametrize("name", sorted(BUILDERS))
@pytest.mark.asyncio
async def test_a_timed_out_counted_request_returns_exactly_the_slot_it_took(name: str) -> None:
    load = ActiveRequests()
    script = Script()
    middleware = BUILDERS[name](script.app, load, CAP)
    sent: list[Message] = []
    task = asyncio.create_task(_client(middleware, _scope(False, script.add("hang")), sent))
    for _ in range(3):
        await asyncio.sleep(0)
    assert load.count == 1
    await task
    assert sent[0]["status"] == 504
    await _settle(middleware, load)
    assert load.count == 0


@pytest.mark.parametrize("name", sorted(LOCKS))
@pytest.mark.asyncio
async def test_a_second_cancellation_cannot_skip_the_release(name: str) -> None:
    """The release is synchronous: no lock wait in a ``finally`` can be cancelled away."""
    load = ActiveRequests()
    script = Script()
    middleware = BUILDERS[name](script.app, load, CAP)
    task = asyncio.create_task(_client(middleware, _scope(False, script.add("finish")), []))
    for _ in range(5):
        await asyncio.sleep(0)
    assert load.count == 1
    lock: asyncio.Lock = getattr(middleware, LOCKS[name])
    async with lock:
        task.cancel()
        for _ in range(5):
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    script.gates[0].set()
    await _settle(middleware, load)
    assert load.count == 0


@pytest.mark.parametrize("name", sorted(BUILDERS))
@pytest.mark.asyncio
async def test_a_cancelled_caller_is_still_cancelled_once_its_work_has_stopped(name: str) -> None:
    """The boundary waits for its work, then re-raises: swallowing it would hide the cancel
    from the server (a cancelled drain request must end as cancelled, S1 carry-over F5)."""
    load = ActiveRequests()
    script = Script()
    middleware = BUILDERS[name](script.app, load, CAP)
    client = asyncio.create_task(_client(middleware, _scope(False, script.add("hang")), []))
    for _ in range(5):
        await asyncio.sleep(0)
    assert (load.count, script.running) == (1, 1)
    client.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(client, 10)
    assert client.cancelled()
    await _settle(middleware, load)
    assert (load.count, script.running) == (0, 0)


@pytest.mark.parametrize("name", sorted(BUILDERS))
@pytest.mark.parametrize("mode", ["hang", "stubborn"])
@pytest.mark.asyncio
async def test_a_cancelled_caller_keeps_the_slot_until_its_work_has_stopped(
    name: str, mode: str
) -> None:
    """The shield outlives the caller, so the slot must outlive it too (class 13, outer cancel)."""
    load = ActiveRequests()
    script = Script()
    middleware = BUILDERS[name](script.app, load, CAP)
    client = asyncio.create_task(_client(middleware, _scope(False, script.add(mode)), []))
    try:
        for _ in range(5):
            await asyncio.sleep(0)
        assert (load.count, script.running) == (1, 1)
        client.cancel()
        # Past the cleanup deadline: a stubborn task is still running and still owns the slot.
        await asyncio.sleep(CLEANUP_TIMEOUT * 3)
        if mode == "stubborn":
            assert (load.count, script.running) == (1, 1)
    finally:
        script.gates[0].set()
    await asyncio.gather(client, return_exceptions=True)
    await _settle(middleware, load)
    assert (load.count, script.running) == (0, 0)


@pytest.mark.asyncio
async def test_a_failed_504_send_keeps_the_slot_until_the_request_is_drained() -> None:
    """Knowledge hands the slot to the drain before it sends, so a broken socket cannot free it."""
    load = ActiveRequests()
    script = Script()
    middleware = _knowledge(script.app, load, CAP)

    async def broken_send(message: Message) -> None:
        raise OSError("client gone")

    with pytest.raises(OSError, match="client gone"):
        await middleware(_scope(False, script.add("hang")), _receive, broken_send)
    assert load.count == 1
    await _settle(middleware, load)
    assert load.count == 0

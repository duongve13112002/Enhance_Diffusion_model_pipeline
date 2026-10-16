"""Test guard: a test that reaches a Claude path must not open a network connection.

``no_network`` replaces the connecting calls with a failure that records the address, so a test
fails when any code under it tries to connect. It covers the blocking socket calls, name lookup,
and the asyncio connect entry points: ``create_connection`` (hostname or IP literal),
``sock_connect`` on the selector and proactor loops, and the Windows proactor's own ``ConnectEx``
call, which never reaches ``socket.connect``. The loopback pair that an event loop opens for its
own wake-up on Windows (``socket.socketpair``) is the one allowed use, and so is
``create_connection(sock=...)`` over an already connected socket. Nothing here sends or receives
data; it only refuses.
"""

from __future__ import annotations

import asyncio.base_events
import asyncio.proactor_events
import asyncio.selector_events
import socket
import sys
from collections.abc import Callable, Generator
from typing import Any

import pytest

if sys.platform == "win32":
    import asyncio.windows_events

# The standard library's loopback pair (a Windows event loop's own wake-up channel).
_PAIR_FUNCTIONS = frozenset({"socketpair", "_fallback_socketpair"})


class NetworkAttemptError(AssertionError):
    """A test tried to open a network connection."""


def _inside_socketpair() -> bool:
    frame = sys._getframe(2)
    while frame is not None:
        if frame.f_code.co_name in _PAIR_FUNCTIONS and frame.f_code.co_filename.endswith(
            "socket.py"
        ):
            return True
        frame = frame.f_back  # type: ignore[assignment]
    return False


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> Generator[list[str], None, None]:
    """Fail on any connect or name lookup; yield the list of refused attempts."""

    attempts: list[str] = []

    def refused(label: str) -> NetworkAttemptError:
        attempts.append(label)
        return NetworkAttemptError(f"a test opened a network connection ({label})")

    def refuse(real: Callable[..., Any], label: str) -> Callable[..., Any]:
        def guarded(*args: Any, **kwargs: Any) -> Any:
            if _inside_socketpair():
                return real(*args, **kwargs)
            raise refused(label)

        return guarded

    def refuse_async(
        real: Callable[..., Any], label: str, *, allow_sock: bool = False
    ) -> Callable[..., Any]:
        async def guarded(*args: Any, **kwargs: Any) -> Any:
            if allow_sock and kwargs.get("sock") is not None:
                return await real(*args, **kwargs)
            raise refused(label)

        return guarded

    def refuse_sync(label: str) -> Callable[..., Any]:
        def guarded(*args: Any, **kwargs: Any) -> Any:
            raise refused(label)

        return guarded

    monkeypatch.setattr(socket.socket, "connect", refuse(socket.socket.connect, "connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", refuse(socket.socket.connect_ex, "connect_ex"))
    monkeypatch.setattr(
        socket, "create_connection", refuse(socket.create_connection, "create_connection")
    )
    monkeypatch.setattr(socket, "getaddrinfo", refuse(socket.getaddrinfo, "getaddrinfo"))
    # An IP literal skips name lookup, and the Windows proactor connects with ConnectEx, so the
    # blocking socket calls above cannot see either: guard the asyncio entry points themselves.
    base = asyncio.base_events.BaseEventLoop
    monkeypatch.setattr(
        base,
        "create_connection",
        refuse_async(base.create_connection, "loop.create_connection", allow_sock=True),
    )
    selector = asyncio.selector_events.BaseSelectorEventLoop
    monkeypatch.setattr(
        selector, "sock_connect", refuse_async(selector.sock_connect, "loop.sock_connect")
    )
    proactor = asyncio.proactor_events.BaseProactorEventLoop
    monkeypatch.setattr(
        proactor, "sock_connect", refuse_async(proactor.sock_connect, "loop.sock_connect")
    )
    if sys.platform == "win32":
        iocp = asyncio.windows_events.IocpProactor
        monkeypatch.setattr(iocp, "connect", refuse_sync("proactor.connect"))
    yield attempts
    assert attempts == []

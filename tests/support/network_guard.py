"""Test guard: a test that reaches a Claude path must not open a network connection.

``no_network`` replaces the connecting socket calls with a failure that records the address, so a
test fails when any code under it tries to connect. The loopback pair that an event loop opens for
its own wake-up on Windows (``socket.socketpair``) is the one allowed use. Nothing here sends or
receives data; it only refuses.
"""

from __future__ import annotations

import socket
import sys
from collections.abc import Callable, Generator
from typing import Any

import pytest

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

    def refuse(real: Callable[..., Any], label: str) -> Callable[..., Any]:
        def guarded(*args: Any, **kwargs: Any) -> Any:
            if _inside_socketpair():
                return real(*args, **kwargs)
            attempts.append(label)
            raise NetworkAttemptError(f"a test opened a network connection ({label})")

        return guarded

    monkeypatch.setattr(socket.socket, "connect", refuse(socket.socket.connect, "connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", refuse(socket.socket.connect_ex, "connect_ex"))
    monkeypatch.setattr(
        socket, "create_connection", refuse(socket.create_connection, "create_connection")
    )
    monkeypatch.setattr(socket, "getaddrinfo", refuse(socket.getaddrinfo, "getaddrinfo"))
    yield attempts
    assert attempts == []

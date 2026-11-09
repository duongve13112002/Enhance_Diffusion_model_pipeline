"""Opt-in A1 audit guard for listeners, complementing the existing connection guard."""

from __future__ import annotations

import socket

import pytest

from tests.support.network_guard import NetworkAttemptError, _inside_socketpair


@pytest.fixture(autouse=True)
def no_a1_network_listeners(monkeypatch):
    """Permit only stdlib event-loop wake-up pairs, never a test service listener."""
    attempts = []

    def guard(real, label):
        def guarded(*args, **kwargs):
            if _inside_socketpair():
                return real(*args, **kwargs)
            attempts.append(label)
            raise NetworkAttemptError(f"A1 forbids network listeners ({label})")

        return guarded

    monkeypatch.setattr(socket.socket, "bind", guard(socket.socket.bind, "bind"))
    monkeypatch.setattr(socket.socket, "listen", guard(socket.socket.listen, "listen"))
    yield
    assert not attempts, f"network-listener tests are not authorized in A1: {attempts}"

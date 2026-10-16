"""The ``no_network`` guard itself (R3-MERGED-VLM M4 fix round 1, Sonnet F3).

A guard that never fires proves nothing, so each way a test could reach the network must raise
``NetworkAttemptError`` and be recorded: the blocking socket, ``asyncio`` with a hostname and with
an IP literal (which skips name lookup), both event-loop families (the Windows proactor connects
with ``ConnectEx`` and never calls ``socket.connect``), and ``httpx`` (sync and async). Every
target is the loopback discard port, so even a missed guard would reach no other host.

``refused`` is the guard's own list of refused attempts: a test reads it and clears it, and the
guard fails any test that leaves an attempt in it.
"""

from __future__ import annotations

import asyncio
import socket
import sys
from typing import Any

import httpx
import pytest

from tests.support.network_guard import NetworkAttemptError, no_network  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_network")

LOOPBACK = "127.0.0.1"
DISCARD_PORT = 9


@pytest.fixture
def refused(request: pytest.FixtureRequest) -> list[str]:
    attempts: list[str] = request.getfixturevalue("no_network")
    return attempts


def test_a_blocking_socket_connect_is_refused_and_recorded(refused: list[str]) -> None:
    with socket.socket() as client, pytest.raises(NetworkAttemptError):
        client.connect((LOOPBACK, DISCARD_PORT))
    with socket.socket() as client, pytest.raises(NetworkAttemptError):
        client.connect_ex((LOOPBACK, DISCARD_PORT))
    with pytest.raises(NetworkAttemptError):
        socket.create_connection((LOOPBACK, DISCARD_PORT))
    with pytest.raises(NetworkAttemptError):
        socket.getaddrinfo("example.invalid", 80)

    assert refused == ["connect", "connect_ex", "create_connection", "getaddrinfo"]
    refused.clear()


@pytest.mark.parametrize("host", ["localhost", LOOPBACK], ids=["hostname", "ip_literal"])
def test_asyncio_open_connection_is_refused_for_a_hostname_and_an_ip_literal(
    host: str, refused: list[str]
) -> None:
    async def attempt() -> None:
        await asyncio.open_connection(host, DISCARD_PORT)

    with pytest.raises(NetworkAttemptError):
        asyncio.run(attempt())

    assert refused == ["loop.create_connection"]
    refused.clear()


def _loop_factories() -> list[Any]:
    factories: list[Any] = [asyncio.SelectorEventLoop]
    if sys.platform == "win32":
        factories.append(asyncio.ProactorEventLoop)
    return factories


@pytest.mark.parametrize("factory", _loop_factories(), ids=lambda item: item.__name__)
def test_a_raw_loop_connect_to_an_ip_literal_is_refused_on_each_loop_family(
    factory: Any, refused: list[str]
) -> None:
    loop = factory()
    client = socket.socket()
    client.setblocking(False)
    try:
        with pytest.raises(NetworkAttemptError):
            loop.run_until_complete(loop.sock_connect(client, (LOOPBACK, DISCARD_PORT)))
    finally:
        client.close()
        loop.close()

    assert refused == ["loop.sock_connect"]
    refused.clear()


@pytest.mark.skipif(sys.platform != "win32", reason="the IOCP proactor exists on Windows only")
def test_the_windows_proactor_connect_is_refused_before_connectex(refused: list[str]) -> None:
    loop = asyncio.ProactorEventLoop()
    client = socket.socket()
    client.setblocking(False)
    try:
        with pytest.raises(NetworkAttemptError):
            loop._proactor.connect(client, (LOOPBACK, DISCARD_PORT))  # type: ignore[attr-defined]
    finally:
        client.close()
        loop.close()

    assert refused == ["proactor.connect"]
    refused.clear()


def test_a_connected_socket_handed_to_asyncio_is_not_a_connection_attempt() -> None:
    # The loop's own wake-up pair and a caller's already connected socket open no new connection.
    left, right = socket.socketpair()

    async def attach() -> None:
        reader, writer = await asyncio.open_connection(sock=left)
        writer.close()
        await writer.wait_closed()
        del reader

    try:
        asyncio.run(attach())
    finally:
        right.close()
        left.close()


def test_httpx_clients_are_refused_sync_and_async(refused: list[str]) -> None:
    url = f"http://{LOOPBACK}:{DISCARD_PORT}/"
    # anyio wraps the refusal of its connect task in an exception group; the recorded attempt is
    # the proof that matters, and the loopback target keeps a missed guard harmless.
    failures = (NetworkAttemptError, httpx.TransportError, ExceptionGroup)

    with httpx.Client() as client, pytest.raises(failures):
        client.get(url)
    sync_attempts = len(refused)

    async def attempt() -> None:
        async with httpx.AsyncClient() as client:
            await client.get(url)

    with pytest.raises(failures):
        asyncio.run(attempt())

    assert sync_attempts >= 1 and len(refused) > sync_attempts
    refused.clear()

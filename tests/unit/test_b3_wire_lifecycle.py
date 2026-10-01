"""CPU-only B3 keyed wire: total deadline, connection lifecycle, decoded-body scan and charset.

Attempt 6 regressions for the Attempt 5 reviews (GPT-6.1 Sol F1-F3, Opus O1, O2 and note 7):

* a JSON-escaped (``\\uXXXX``, ``\\/``) reflection of the key is refused at the boundary, and the
  qualifier's own decode errors carry no cause or context (F1);
* one keyed exchange has one total deadline, so a listener that drips body bytes, interim
  responses or a slow handshake inside every phase timeout still fails in time, and at most
  ``_MAX_INFORMATIONAL_RESPONSES`` interim responses are accepted (F2);
* every owned connection is closed on success, on every error and on cancellation (F3, O2);
* a success ``Content-Type`` naming any charset other than ``utf-8`` is refused (O1);
* a keyed request runs over a real ``[::1]`` TLS listener (Opus note 7).

Every listener is test-owned, loopback-only and closed and joined on every exit; credentials are
generated dummy values and no test prints one.
"""

from __future__ import annotations

import base64
import codecs
import contextlib
import dataclasses
import datetime as dt
import ipaddress
import json
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import httpx2
import openai
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from test_b3_response_boundary import _chain, _real_info_bytes
from test_b3_tls_qualifier import _contexts
from test_b3_wire_ownership import (
    ANSWERS,
    ROUTES,
    _assert_everything_clean,
    _head,
    _raw_tls,
    _run,
    _sized,
)
from test_images_edit_qualification import _probe, _source
from test_images_edit_served_evidence import FLUX_ROUTE, _route
from wp12_tls_material import new_authority, pem_certificate

import image_correction.images_edit_qualification as driver
from image_correction.images_edit_qualification import (
    ImagesEditQualificationError,
    _call_edit,
    _openai_client,
)
from image_correction.outbound_tls import client_verify
from image_correction.service_boundary import load_inbound_security

pytestmark = pytest.mark.usefixtures("stub_served_runtime_metadata")

DUMMY_KEY = "b3-wire-lifecycle-dummy-credential-0123456789abcdef"
PHASES = {"connect": 5.0, "write": 5.0, "read": 5.0, "pool": 5.0}


def _escaped(text: str) -> str:
    return "".join(f"\\u{ord(char):04x}" for char in text)


def _success_payload() -> bytes:
    """A valid SDK success document: the source itself as the one base64 PNG."""

    encoded = base64.b64encode(_source()).decode("ascii")
    return json.dumps({"created": 0, "data": [{"b64_json": encoded}]}).encode()


def _payload(route: str) -> bytes:
    return _real_info_bytes() if route == "service-info" else _success_payload()


def _messages(error: BaseException | None) -> list[str]:
    return [] if error is None else [str(item) for item in _chain(error)]


# F1: JSON escapes and the qualifier's own decode errors.

ESCAPED_BODIES: dict[str, Callable[[str], str]] = {
    # Sol F1 repro: the SDK rebuilds the key, and ``b64decode`` of it plus a non-ASCII
    # character used to keep a ``UnicodeEncodeError`` holding the key as context.
    "escaped_value": lambda key: (
        '{"created":0,"data":[{"b64_json":"' + _escaped(key) + '\\u00e9"}]}'
    ),
    "escaped_object_key": lambda key: '{"' + _escaped(key) + '": 1}',
    "every_other_char": lambda key: json.dumps({"note": "x"}).replace(
        '"x"',
        '"'
        + "".join(_escaped(char) if index % 2 else char for index, char in enumerate(key))
        + '"',
    ),
    "escaped_base64": lambda key: (
        '{"note":"' + _escaped(base64.b64encode(key.encode()).decode()) + '"}'
    ),
    "shadowed_duplicate": lambda key: '{"note":"' + _escaped(key) + '","note":"x"}',
    "nested": lambda key: '[[[{"a":["' + _escaped(key) + '"]}]]]',
}


@pytest.mark.parametrize("kind", sorted(ESCAPED_BODIES))
@pytest.mark.parametrize("route", ROUTES)
def test_a_json_escaped_reflection_is_refused_before_any_client_parses_it(
    tmp_path: Path, project_root: Path, route: str, kind: str
) -> None:
    def answer(key: str) -> bytes:
        body = ESCAPED_BODIES[kind](key).encode("ascii")
        # The serialized bytes hold no raw spelling the Attempt 5 scan would find.
        assert not driver._carries_credential(body.decode(), driver._credential_forms((key,)))
        return _sized(200, body)

    with _raw_tls(tmp_path, project_root, answer) as (probe, key, authenticated):
        error, result = _run(route, probe)
    assert authenticated == [True]
    assert error is not None and result is None
    messages = _assert_everything_clean(key, error, result)
    assert driver._REFLECTED_RESPONSE in messages
    assert not any(isinstance(item, UnicodeError) for item in _chain(error))
    for item in _chain(error):
        assert key not in repr(item) and key not in repr(item.args)


def test_the_decoded_scan_catches_an_escaped_solidus_the_raw_scan_cannot() -> None:
    key = "dummy/solidus/credential-0123456789abcdef"
    forms = driver._credential_forms((key,))
    body = json.dumps({"note": key}).replace("/", "\\/").encode()
    assert not driver._carries_credential(body.decode(), forms)
    assert driver._success_body_problem(body, 1_024, forms) == driver._REFLECTED_RESPONSE


@pytest.mark.parametrize(
    ("body", "keyed", "expected"),
    [
        (b'{"created": 0, "data": []}', True, None),
        (b"not json", True, driver._MALFORMED_RESPONSE),
        (b'{"a": 1', True, driver._MALFORMED_RESPONSE),
        (b"[" * 100_000, True, driver._MALFORMED_RESPONSE),
        (b"\xef\xbb\xbf{}", True, driver._MALFORMED_RESPONSE),
        # A keyless body keeps the Attempt 5 checks only: no credential, no JSON requirement.
        (b"not json", False, None),
    ],
    ids=["json", "not_json", "truncated", "deep_nesting", "bom", "keyless_not_json"],
)
def test_a_keyed_success_body_must_be_one_json_document(
    body: bytes, keyed: bool, expected: str | None
) -> None:
    forms = driver._credential_forms((DUMMY_KEY,) if keyed else ())
    assert driver._success_body_problem(body, 1_000_000, forms) == expected


@pytest.mark.parametrize(
    ("encoded", "message"),
    [
        ("é" * 8, "endpoint response is not base64"),
        ("!!!!", "endpoint response is not base64"),
        (base64.b64encode(b"not an image at all").decode(), "endpoint candidate is not an image"),
    ],
)
def test_call_edit_decode_errors_carry_no_cause_or_context(
    tmp_path: Path, encoded: str, message: str
) -> None:
    probe = _probe(
        "https://127.0.0.1:8443", api_key=DUMMY_KEY, tls_ca_bundle=tmp_path / "unused-ca.pem"
    )

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={"content-type": "application/json"},
            content=json.dumps({"created": 0, "data": [{"b64_json": encoded}]}).encode(),
            request=request,
        )

    with (
        _openai_client(probe, _inner_transport=httpx2.MockTransport(handler)) as client,
        pytest.raises(ImagesEditQualificationError) as caught,
    ):
        _call_edit(client, probe, mask=None, model=probe.model, extension={})
    assert str(caught.value) == message
    assert caught.value.__cause__ is None and caught.value.__context__ is None


# O1: the success charset.


@pytest.mark.parametrize(
    ("content_type", "accepted"),
    [
        ("application/json", True),
        ("application/json; charset=utf-8", True),
        ("application/json;charset=UTF-8", True),
        ("application/json; charset=utf-7", False),
        ("text/plain; charset=unicode_escape", False),
        ("application/json; charset=utf-16", False),
        ("application/json; charset=latin-1", False),
        ("application/json; charset=utf8", False),
        ('application/json; charset="utf-8"', False),
    ],
)
def test_a_success_content_type_may_name_only_utf8(content_type: str, accepted: bool) -> None:
    headers = httpx.Headers({"content-type": content_type})
    kept = driver._forwarded_headers(headers, driver._credential_forms((DUMMY_KEY,)))
    assert (kept is not None) is accepted


def _utf7(key: str) -> bytes:
    body = ("+" + base64.b64encode(key.encode("utf-16-be")).decode().rstrip("=") + "-").encode()
    assert key.encode() not in body and codecs.decode(body, "utf-7") == key
    return body


@pytest.mark.parametrize("route", ROUTES)
def test_a_utf7_success_body_cannot_rebuild_the_key_above_the_boundary(
    tmp_path: Path, project_root: Path, route: str
) -> None:
    def answer(key: str) -> bytes:
        body = _utf7(key)
        head = (
            "HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-7\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        )
        return head.encode() + body

    with _raw_tls(tmp_path, project_root, answer) as (probe, key, authenticated):
        error, result = _run(route, probe)
    assert authenticated == [True]
    assert driver._MALFORMED_RESPONSE in _assert_everything_clean(key, error, result)


# F2: one total deadline per keyed exchange.


@contextlib.contextmanager
def _scripted_tls(
    tmp_path: Path, project_root: Path, script: Callable[[Any, str, threading.Event], None]
) -> Iterator[tuple[Any, list[bool]]]:
    """A test-owned verified TLS listener on 127.0.0.1 that runs ``script`` after the request."""

    producer, _, key = _contexts(tmp_path, project_root)
    binding, listener = _route(producer.settings.editor, FLUX_ROUTE)
    inbound = load_inbound_security(
        producer.project_paths,
        inbound_api_key_file=listener.service.inbound_api_key_file,
        tls=listener.service.tls,
        credential_context=producer,
    )
    config = inbound.uvicorn_kwargs()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(config["ssl_certfile"], config["ssl_keyfile"])
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    server.settimeout(10)
    port = server.getsockname()[1]
    stop = threading.Event()
    authenticated: list[bool] = []
    failures: list[str] = []

    def serve() -> None:
        try:
            accepted, _ = server.accept()
            with context.wrap_socket(accepted, server_side=True) as peer:
                peer.settimeout(5)
                received = b""
                while b"\r\n\r\n" not in received:
                    data = peer.recv(65_536)
                    if not data:
                        break
                    received += data
                head, _, body = received.partition(b"\r\n\r\n")
                lengths = [
                    line.split(b":", 1)[1].strip()
                    for line in head.split(b"\r\n")
                    if line.lower().startswith(b"content-length:")
                ]
                while len(body) < (int(lengths[0]) if lengths else 0):
                    body += peer.recv(65_536)
                authenticated.append(key.encode() in head)
                with contextlib.suppress(OSError):
                    script(peer, key, stop)
        except BaseException as error:
            failures.append(type(error).__name__)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield (
            _probe(
                f"https://127.0.0.1:{port}",
                api_key=key,
                tls_ca_bundle=(tmp_path / binding.tls_ca_bundle_file).resolve(),
            ),
            authenticated,
        )
    finally:
        stop.set()
        server.close()
        thread.join(timeout=15)
        assert not thread.is_alive(), "owned TLS listener thread retained"
        assert not failures, failures


def _drip(route: str, phase: str, count: int, interval: float) -> Callable[..., None]:
    """Each step arrives well inside every phase timeout; only the total deadline stops it."""

    def script(peer: Any, key: str, stop: threading.Event) -> None:
        payload = _payload(route)
        if phase == "informational":
            for _ in range(count):
                peer.sendall(b"HTTP/1.1 103 Early Hints\r\n\r\n")
                if stop.wait(interval):
                    return
            peer.sendall(_sized(200, payload))
            return
        peer.sendall(_head(200, "Transfer-Encoding: chunked"))
        for _ in range(count):
            peer.sendall(b"1\r\n \r\n")
            if stop.wait(interval):
                return
        peer.sendall(f"{len(payload):x}\r\n".encode() + payload + b"\r\n0\r\n\r\n")

    return script


# Each drip would take at least 2.4 s; an interim count of 8 stays inside the interim bound.
DRIPS = {"body": (40, 0.1), "informational": (8, 0.3)}


@pytest.mark.parametrize("phase", sorted(DRIPS))
@pytest.mark.parametrize("route", ROUTES)
def test_a_slow_drip_cannot_outlive_the_total_deadline(
    tmp_path: Path, project_root: Path, route: str, phase: str
) -> None:
    count, interval = DRIPS[phase]
    deadline = 0.8
    with _scripted_tls(tmp_path, project_root, _drip(route, phase, count, interval)) as (
        probe,
        authenticated,
    ):
        started = time.monotonic()
        error, result = _run(
            route, dataclasses.replace(probe, request_timeout_seconds=deadline), deadline
        )
        elapsed = time.monotonic() - started
    assert authenticated == [True]
    # Without the total deadline the drip completes after count * interval >= 2.4 s.
    assert result is None and elapsed < deadline + 1.2, elapsed
    assert driver._RESPONSE_TIMEOUT in _messages(error)
    expected = httpx.TimeoutException if route == "service-info" else openai.APITimeoutError
    assert isinstance(error, expected)


@pytest.mark.parametrize("phase", sorted(DRIPS))
@pytest.mark.parametrize("route", ROUTES)
def test_progress_inside_the_total_deadline_is_accepted(
    tmp_path: Path, project_root: Path, route: str, phase: str
) -> None:
    """Control: the same drips, shorter, finish inside a 10 s deadline."""

    with _scripted_tls(tmp_path, project_root, _drip(route, phase, 3, 0.05)) as (
        probe,
        authenticated,
    ):
        error, result = _run(route, probe, 10.0)
    assert authenticated == [True]
    assert error is None and result is not None


def test_a_silent_tls_handshake_ends_at_the_total_deadline() -> None:
    """A listener that accepts TCP and never speaks TLS: connect phase 5 s, deadline 0.5 s."""

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    transport = driver._owned_https_transport(
        httpx, ssl.create_default_context(), total_timeout_seconds=0.5
    )
    request = httpx.Request(
        "GET", f"https://127.0.0.1:{port}/v1/service-info", extensions={"timeout": PHASES}
    )
    try:
        started = time.monotonic()
        with pytest.raises(httpx.ConnectTimeout) as caught:
            transport.handle_request(request)
        elapsed = time.monotonic() - started
    finally:
        server.close()
    assert str(caught.value) == driver._CONNECT_TIMEOUT and elapsed < 2.0, elapsed
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_every_connect_attempt_takes_the_remaining_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    address = closed.getsockname()
    closed.close()
    monkeypatch.setattr(
        driver.socket,
        "getaddrinfo",
        lambda *_, **__: [(socket.AF_INET, socket.SOCK_STREAM, 0, "", address)] * 2,
    )
    calls: list[int] = []

    def expiring() -> float:
        calls.append(1)
        if len(calls) > 1:
            raise driver._TotalDeadlineError
        return 0.3

    with pytest.raises(driver._TotalDeadlineError):
        driver._open_connection("unused.invalid", address[1], expiring)
    assert len(calls) == 2
    # Control: with budget left, both refused attempts are made and a fixed error follows.
    calls.clear()
    with pytest.raises(OSError) as caught:
        driver._open_connection("unused.invalid", address[1], lambda: calls.append(1) or 0.3)
    assert len(calls) == 2 and not isinstance(caught.value, driver._TotalDeadlineError)


@pytest.mark.parametrize("value", [0, -1.0, float("nan"), float("inf"), True, "5", None])
def test_the_total_deadline_must_be_finite_and_positive(value: Any) -> None:
    with pytest.raises(ImagesEditQualificationError, match="finite positive deadline"):
        driver._owned_https_transport(
            httpx, ssl.create_default_context(), total_timeout_seconds=value
        )


class _Peer:
    """A scripted TLS socket double for the owned transport; it records every close."""

    def __init__(
        self,
        replies: tuple[bytes, ...] = (),
        *,
        interrupt: str | None = None,
        send_delay: float = 0.0,
        recv_delay: float = 0.0,
    ) -> None:
        self.replies = list(replies)
        self.interrupt = interrupt
        self.send_delay = send_delay
        self.recv_delay = recv_delay
        self.closed = 0
        self.timeouts: list[float | None] = []
        self.wire = bytearray()
        self.connected: list[tuple[str, int]] = []
        self.server_names: list[str] = []

    def settimeout(self, value: float | None) -> None:
        self.timeouts.append(value)

    def send(self, data: Any) -> int:
        if self.interrupt == "send":
            raise KeyboardInterrupt
        if self.send_delay:
            time.sleep(self.send_delay)
            self.wire.extend(bytes(data[:1]))
            return 1
        self.wire.extend(bytes(data))
        return len(data)

    def recv(self, limit: int) -> bytes:
        if self.interrupt == "head" or (self.interrupt == "body" and not self.replies):
            raise KeyboardInterrupt
        if self.recv_delay:
            time.sleep(self.recv_delay)
        return self.replies.pop(0) if self.replies else b""

    def close(self) -> None:
        self.closed += 1


def _fake_wire(
    monkeypatch: pytest.MonkeyPatch, peer: _Peer, *, total: float = 5.0, handshake: bool = True
) -> Any:
    context = ssl.create_default_context()

    def connect(host: str, port: int, budget: Callable[[], float]) -> _Peer:
        budget()
        peer.connected.append((host, port))
        return peer

    def wrap(sock: Any, server_hostname: str) -> _Peer:
        assert sock is peer
        if not handshake:
            raise KeyboardInterrupt
        peer.server_names.append(server_hostname)
        return peer

    monkeypatch.setattr(driver, "_open_connection", connect)
    monkeypatch.setattr(context, "wrap_socket", wrap)
    return driver._owned_https_transport(httpx, context, total_timeout_seconds=total)


def _request(content: bytes = b"") -> httpx.Request:
    return httpx.Request(
        "POST",
        "https://127.0.0.1:8443/v1/images/edits",
        headers={"Authorization": f"Bearer {DUMMY_KEY}"},
        content=content,
        extensions={"timeout": PHASES},
    )


@pytest.mark.parametrize("host", ["127.0.0.1", "[::1]", "localhost"])
def test_host_sni_default_port_and_phase_timeouts_on_the_wire(
    monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    """The URL without a port uses 443; Host, SNI and the request line are exact."""

    peer = _Peer((_sized(200, b"{}"),))
    transport = _fake_wire(monkeypatch, peer, total=60.0)
    request = httpx.Request(
        "GET",
        f"https://{host}/v1/service-info?x=1",
        headers={"Authorization": DUMMY_KEY},
        extensions={"timeout": {"connect": 0.3, "write": 0.4, "read": 0.5}},
    )
    response = transport.handle_request(request)
    assert b"".join(response.stream) == b"{}"
    bare = host.strip("[]")
    assert peer.connected == [(bare, 443)] and peer.server_names == [bare]
    # Connect, write and read each wait their phase while the 60 s deadline is far away.
    assert peer.timeouts == [0.3, 0.4, 0.5]
    assert f"Host: {host}\r\n".encode() in peer.wire
    assert b"GET /v1/service-info?x=1 HTTP/1.1\r\n" in peer.wire
    assert peer.wire.count(DUMMY_KEY.encode()) == 1
    assert peer.closed == 1


def test_a_header_injection_is_refused_before_anything_is_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    peer = _Peer()
    transport = _fake_wire(monkeypatch, peer)
    request = httpx.Request(
        "GET",
        "https://127.0.0.1:8443/v1/service-info",
        headers={"Authorization": f"{DUMMY_KEY}\r\nX-Injected: 1"},
        extensions={"timeout": PHASES},
    )
    with pytest.raises(httpx.WriteError) as caught:
        transport.handle_request(request)
    assert str(caught.value) == driver._SEND_FAILED
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert not peer.wire and peer.closed == 1


def test_a_slow_reader_cannot_stretch_the_upload_past_the_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    peer = _Peer(send_delay=0.05)
    transport = _fake_wire(monkeypatch, peer, total=0.3)
    started = time.monotonic()
    with pytest.raises(httpx.WriteTimeout) as caught:
        transport.handle_request(_request(b"x" * 200))
    elapsed = time.monotonic() - started
    assert str(caught.value) == driver._RESPONSE_TIMEOUT and elapsed < 1.5, elapsed
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert peer.closed == 1
    # Every write waited at most what was left of the deadline, never the 5 s phase.
    assert peer.timeouts
    assert all(value is not None and value <= 0.3 + 1e-6 for value in peer.timeouts)


def test_the_deadline_also_bounds_an_event_already_buffered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole response arrives in one late read; the deadline is checked before parsing."""

    peer = _Peer((_sized(200, b"{}"),), recv_delay=0.4)
    transport = _fake_wire(monkeypatch, peer, total=0.3)
    with pytest.raises(httpx.ReadTimeout) as caught:
        transport.handle_request(_request())
    assert str(caught.value) == driver._RESPONSE_TIMEOUT
    assert peer.closed == 1
    # The read also waited at most what was left of the 0.3 s deadline, not its 5 s phase.
    assert peer.timeouts
    assert all(value is not None and value <= 0.3 + 1e-6 for value in peer.timeouts)


@pytest.mark.parametrize("interim", [driver._MAX_INFORMATIONAL_RESPONSES, 9, 64])
def test_interim_responses_are_bounded(monkeypatch: pytest.MonkeyPatch, interim: int) -> None:
    reply = b"HTTP/1.1 103 Early Hints\r\n\r\n" * interim + _sized(200, b"{}")
    peer = _Peer((reply,))
    transport = _fake_wire(monkeypatch, peer)
    if interim <= driver._MAX_INFORMATIONAL_RESPONSES:
        response = transport.handle_request(_request())
        assert response.status_code == 200 and b"".join(response.stream) == b"{}"
    else:
        with pytest.raises(httpx.RemoteProtocolError) as caught:
            transport.handle_request(_request())
        assert str(caught.value) == driver._MALFORMED_RESPONSE
    assert peer.closed == 1


# F3 and O2: every owned connection is closed.


@pytest.mark.parametrize("stage", ["handshake", "send", "head", "body"])
def test_cancellation_closes_the_owned_connection_and_still_propagates(
    monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n"
    peer = _Peer(
        (head,) if stage == "body" else (),
        interrupt=None if stage == "handshake" else stage,
    )
    inner = _fake_wire(monkeypatch, peer, handshake=stage != "handshake")
    boundary = driver._boundary_transport(
        httpx, inner, (DUMMY_KEY,), error_bodies=False, max_body_bytes=1_024
    )
    with pytest.raises(KeyboardInterrupt):
        boundary.handle_request(_request(b"payload"))
    assert peer.closed == 1


class _RecordingStream(httpx.SyncByteStream):
    """A response stream double that raises ``KeyboardInterrupt`` while it is read."""

    def __init__(self) -> None:
        self.closed = 0

    def __iter__(self) -> Iterator[bytes]:
        yield b"{"
        raise KeyboardInterrupt

    def close(self) -> None:
        self.closed += 1


def test_drain_closes_any_stream_on_cancellation() -> None:
    stream = _RecordingStream()
    with pytest.raises(KeyboardInterrupt):
        driver._drain(httpx, stream, 1_024)
    assert stream.closed == 1


def test_the_boundary_closes_the_inner_stream_when_the_head_reduction_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = _RecordingStream()

    def interrupted(*_: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(driver, "_forwarded_headers", interrupted)
    inner = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
    boundary = driver._boundary_transport(
        httpx, inner, (DUMMY_KEY,), error_bodies=False, max_body_bytes=1_024
    )
    with pytest.raises(KeyboardInterrupt):
        boundary.handle_request(_request())
    assert stream.closed == 1


def test_an_abandoned_body_iteration_closes_the_owned_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\n"
    peer = _Peer((head, b"abcd", b"efgh"))
    response = _fake_wire(monkeypatch, peer).handle_request(_request())
    chunks = iter(response.stream)
    assert next(chunks) == b"abcd"
    assert peer.closed == 0
    chunks.close()
    assert peer.closed == 1


@pytest.fixture
def opened_tls(monkeypatch: pytest.MonkeyPatch) -> list[ssl.SSLSocket]:
    """Record every client TLS socket the qualifier's verifying contexts create."""

    sockets: list[ssl.SSLSocket] = []
    original = driver.client_verify

    def recording(bundle: Path | None) -> Any:
        context = original(bundle)
        if isinstance(context, ssl.SSLContext):
            wrap = context.wrap_socket

            def wrapped(*args: Any, **kwargs: Any) -> ssl.SSLSocket:
                sock = wrap(*args, **kwargs)
                sockets.append(sock)
                return sock

            context.wrap_socket = wrapped  # type: ignore[method-assign]
        return context

    monkeypatch.setattr(driver, "client_verify", recording)
    return sockets


def _closing_answer(route: str, case: str, key: str) -> bytes:
    if case == "success":
        return _sized(200, _payload(route))
    if case == "oversized":
        return _sized(200, json.dumps({"pad": "x" * 2_048}).encode())
    return ANSWERS[case](200, key)


CLOSING_CASES = ("success", "oversized", "malformed_head", "illegal_chunk", "truncated_length")


@pytest.mark.parametrize("case", CLOSING_CASES)
@pytest.mark.parametrize("route", ROUTES)
def test_every_owned_tls_connection_is_closed(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    opened_tls: list[ssl.SSLSocket],
    route: str,
    case: str,
) -> None:
    if case == "oversized":
        monkeypatch.setattr(driver, "MAX_SERVICE_INFO_BYTES", 256)
    with _raw_tls(tmp_path, project_root, lambda key: _closing_answer(route, case, key)) as (
        probe,
        key,
        authenticated,
    ):
        bound = 256 if case == "oversized" else probe.max_response_bytes
        error, result = _run(route, dataclasses.replace(probe, max_response_bytes=bound))
    assert authenticated == [True]
    assert (error is None) == (case == "success"), _messages(error)
    _assert_everything_clean(key, error, result)
    assert len(opened_tls) == 1
    assert opened_tls[0].fileno() == -1, "owned TLS connection left open"


@pytest.mark.parametrize("route", ROUTES)
def test_a_timed_out_owned_tls_connection_is_closed(
    tmp_path: Path, project_root: Path, opened_tls: list[ssl.SSLSocket], route: str
) -> None:
    with _scripted_tls(tmp_path, project_root, _drip(route, "body", 40, 0.1)) as (probe, _):
        error, _ = _run(route, dataclasses.replace(probe, request_timeout_seconds=0.5), 0.5)
    assert error is not None
    assert len(opened_tls) == 1 and opened_tls[0].fileno() == -1


# Opus note 7: a keyed request over IPv6 loopback.


def _ipv6_leaf(root: Path, address: str) -> tuple[Path, Path, Path]:
    authority = new_authority("B3 IPv6 generated CA")
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, address)]))
        .issuer_name(authority.certificate.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1))
        .not_valid_after(now + dt.timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(authority.key, hashes.SHA256())
    )
    root.mkdir(parents=True, exist_ok=True)
    paths = (root / "ca.pem", root / "leaf.pem", root / "leaf.key")
    paths[0].write_bytes(pem_certificate(authority))
    paths[1].write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    paths[2].write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return paths


@pytest.mark.parametrize("san", ["::1", "127.0.0.1"])
def test_a_keyed_request_runs_over_ipv6_loopback(tmp_path: Path, san: str) -> None:
    if not socket.has_ipv6:
        pytest.skip("this host has no IPv6 support")
    server = socket.socket(socket.AF_INET6)
    try:
        server.bind(("::1", 0))
    except OSError:
        server.close()
        pytest.skip("IPv6 loopback is unavailable on this host")
    ca, leaf, leaf_key = _ipv6_leaf(tmp_path / "ipv6", san)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(leaf), str(leaf_key))
    server.listen(1)
    server.settimeout(10)
    port = server.getsockname()[1]
    heads: list[bytes] = []
    body = json.dumps({"ok": True}).encode()

    def serve() -> None:
        with contextlib.suppress(OSError):
            accepted, _ = server.accept()
            with context.wrap_socket(accepted, server_side=True) as peer:
                peer.settimeout(5)
                received = b""
                while b"\r\n\r\n" not in received:
                    data = peer.recv(65_536)
                    if not data:
                        break
                    received += data
                heads.append(received)
                peer.sendall(_sized(200, body))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        inner = driver._owned_https_transport(httpx, client_verify(ca), total_timeout_seconds=5.0)
        boundary = driver._boundary_transport(
            httpx, inner, (DUMMY_KEY,), error_bodies=False, max_body_bytes=1_024
        )
        with httpx.Client(transport=boundary, timeout=5.0, trust_env=False) as client:
            try:
                response: Any = client.get(
                    f"https://[::1]:{port}/v1/service-info", headers={"Authorization": DUMMY_KEY}
                )
                error: Exception | None = None
            except httpx.HTTPError as caught:
                response, error = None, caught
    finally:
        server.close()
        thread.join(timeout=15)
        assert not thread.is_alive()
    if san == "::1":
        assert error is None and response.status_code == 200 and response.content == body
        assert len(heads) == 1
        assert f"host: [::1]:{port}\r\n".encode() in heads[0].lower()
        assert heads[0].count(DUMMY_KEY.encode()) == 1
    else:
        # Control: a leaf for 127.0.0.1 only is refused for [::1] with the fixed text.
        assert isinstance(error, httpx.ConnectError)
        assert str(error) == driver._TLS_VERIFICATION_FAILED

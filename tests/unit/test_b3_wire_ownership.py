"""CPU-only B3 keyed wire ownership: deferred body errors and pool-library tracing.

Attempt 5 regressions for the two GPT-6.1 Sol Attempt 4 findings, with dummy credentials only:

* a legal HTTPS response head followed by a hostile body (an illegal chunk-size line, a
  truncated or stalled body, a body that is not strict UTF-8, a compressed body, a body that
  reflects the key) must never put the key into an exception, its cause, context or args;
* an operator who enables ``httpcore``/``httpcore2`` DEBUG logging while a keyed request is in
  flight, or for the whole keyed operation, must never see a record of the raw response head,
  because keyed requests never pass through a pool library.

The raw listener is test-owned, binds only ``127.0.0.1``, uses the generated B3 CA and leaf, and
is closed and joined on every exit. No test prints a credential; records are kept in memory.
"""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import gzip
import json
import logging
import socket
import ssl
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import h11
import httpx
import httpx2
import openai
import pytest
from fastapi import FastAPI
from test_b3_response_boundary import (
    _assert_clean,
    _chain,
    _info_app,
    _real_info,
    _refusing_app,
    _tls_endpoint,
    run_b3_runner,
)
from test_b3_tls_qualifier import _contexts
from test_images_edit_qualification import _probe
from test_images_edit_served_evidence import FLUX_ROUTE, _route

import image_correction.images_edit_qualification as driver
from image_correction.images_edit_qualification import (
    EndpointProbe,
    ImagesEditQualificationError,
    _call_edit,
    _openai_client,
    fetch_service_info,
)
from image_correction.images_edit_served_evidence import REPORT_NAME
from image_correction.outbound_tls import client_verify
from image_correction.service_boundary import load_inbound_security

pytestmark = pytest.mark.usefixtures("stub_served_runtime_metadata")

POOL_LOGGERS = (
    "httpcore",
    "httpcore.http11",
    "httpcore.connection",
    "httpcore2",
    "httpcore2.http11",
    "httpcore2.connection",
)
ROUTES = ("service-info", "sdk")


def _head(status: int, *fields: str) -> bytes:
    lines = [f"HTTP/1.1 {status} Reply", "Content-Type: application/json", *fields]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")


def _sized(status: int, body: bytes, *fields: str) -> bytes:
    return _head(status, f"Content-Length: {len(body)}", "Connection: close", *fields) + body


def _illegal_chunk(status: int, key: str) -> bytes:
    # h11 formats an illegal chunk-size line with its byte repr (the Sol A4 P1-1 repro).
    return _head(status, "Transfer-Encoding: chunked", "Connection: close") + key.encode() + b"\r\n"


def _truncated_length(status: int, key: str) -> bytes:
    body = json.dumps({"note": key}).encode()
    return _head(status, f"Content-Length: {len(body) + 512}", "Connection: close") + body


def _truncated_chunk(status: int, key: str) -> bytes:
    part = json.dumps({"note": key}).encode()
    framing = f"{len(part) + 512:x}\r\n".encode()
    return _head(status, "Transfer-Encoding: chunked", "Connection: close") + framing + part


def _malformed_head(status: int, key: str) -> bytes:
    return f"HTTP/1.1 {status} Reply\r\nX-{key}\r\n\r\n".encode()


ANSWERS: dict[str, Callable[[int, str], bytes]] = {
    "illegal_chunk": _illegal_chunk,
    "truncated_length": _truncated_length,
    "truncated_chunk": _truncated_chunk,
    "malformed_head": _malformed_head,
    "invalid_utf8": lambda status, key: _sized(status, b'{"note": "' + key.encode() + b'\xff"}'),
    "utf16": lambda status, key: _sized(status, json.dumps({"note": key}).encode("utf-16-le")),
    "nul": lambda status, key: _sized(status, b'{"a": 1}\x00' + key.encode()),
    "gzip": lambda status, key: _sized(
        status, gzip.compress(json.dumps({"note": key}).encode()), "Content-Encoding: gzip"
    ),
    "reflected_json": lambda status, key: _sized(
        status,
        json.dumps(
            {"created": 0, "data": [{"b64_json": "AAAA", "revised_prompt": key}], "note": key}
        ).encode(),
    ),
}
# The fixed refusal each hostile 2xx answer must become (the error-status class differs below).
SUCCESS_REFUSAL = {
    "illegal_chunk": driver._MALFORMED_RESPONSE,
    "truncated_length": driver._MALFORMED_RESPONSE,
    "truncated_chunk": driver._MALFORMED_RESPONSE,
    "malformed_head": driver._MALFORMED_RESPONSE,
    "invalid_utf8": driver._MALFORMED_RESPONSE,
    "utf16": driver._MALFORMED_RESPONSE,
    "nul": driver._MALFORMED_RESPONSE,
    "gzip": driver._MALFORMED_RESPONSE,
    "reflected_json": driver._REFLECTED_RESPONSE,
}
# Wire failures stay refusals for an error status; a well-framed error body is replaced.
WIRE_FAILURES = {"illegal_chunk", "truncated_length", "truncated_chunk", "malformed_head"}


@contextlib.contextmanager
def _raw_tls(
    tmp_path: Path, project_root: Path, answer: Callable[[str], bytes], *, stall: float = 0.0
) -> Iterator[tuple[EndpointProbe, str, list[bool]]]:
    """One test-owned verified TLS connection on 127.0.0.1 that sends ``answer(key)``."""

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
                # The request carried the dummy key and asked for an identity-encoded body.
                authenticated.append(
                    key.encode() in head and b"\r\naccept-encoding: identity\r\n" in head.lower()
                )
                with contextlib.suppress(OSError):
                    peer.sendall(answer(key))
                    if stall:
                        time.sleep(stall)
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
            key,
            authenticated,
        )
    finally:
        server.close()
        thread.join(timeout=15)
        assert not thread.is_alive(), "owned TLS listener thread retained"
        assert not failures, failures


def _run(route: str, probe: EndpointProbe, timeout: float = 5.0) -> tuple[Any, Any]:
    """Return ``(error, result)`` of one keyed service-info read or SDK edit."""

    try:
        if route == "service-info":
            return None, fetch_service_info(probe.base_url, timeout, probe=probe)
        with _openai_client(probe) as client:
            return None, _call_edit(client, probe, mask=None, model=probe.model, extension={})
    except Exception as error:
        return error, None


def _assert_everything_clean(key: str, error: Any, result: Any) -> list[str]:
    _assert_clean(key, repr(result))
    if error is None:
        return []
    for item in _chain(error):
        _assert_clean(key, str(item), repr(item), item.args)
    return [str(item) for item in _chain(error)]


@pytest.mark.parametrize("status", [200, 503])
@pytest.mark.parametrize("kind", sorted(ANSWERS))
@pytest.mark.parametrize("route", ROUTES)
def test_a_hostile_body_never_puts_the_key_into_an_exception(
    tmp_path: Path, project_root: Path, route: str, kind: str, status: int
) -> None:
    with _raw_tls(tmp_path, project_root, lambda key: ANSWERS[kind](status, key)) as (
        probe,
        key,
        authenticated,
    ):
        error, result = _run(route, probe)
    assert authenticated == [True]
    messages = _assert_everything_clean(key, error, result)
    if status == 200 or kind in WIRE_FAILURES:
        assert error is not None
        expected = SUCCESS_REFUSAL[kind] if status == 200 else driver._MALFORMED_RESPONSE
        assert expected in messages
    elif route == "service-info":
        assert messages == ["the endpoint answered HTTP 503"]
    else:
        assert error is None and result[:3] == (503, "unrecognized_error_code", None)
    # The innermost error is always one of the module's fixed texts, never library text.
    if error is not None:
        innermost = _chain(error)[-1]
        assert str(innermost) in driver._FIXED_TRANSPORT_MESSAGES | {
            "the endpoint answered HTTP 503"
        }
        assert innermost.__cause__ is None and innermost.__context__ is None


@pytest.mark.parametrize("route", ROUTES)
def test_an_oversized_success_body_is_a_fixed_refusal(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    monkeypatch.setattr(driver, "MAX_SERVICE_INFO_BYTES", 256)

    def answer(key: str) -> bytes:
        return _sized(200, json.dumps({"pad": "x" * 2_048, "note": key}).encode())

    with _raw_tls(tmp_path, project_root, answer) as (probe, key, authenticated):
        error, result = _run(route, dataclasses.replace(probe, max_response_bytes=256))
    assert authenticated == [True]
    assert driver._OVERSIZED_RESPONSE in _assert_everything_clean(key, error, result)


@pytest.mark.parametrize("route", ROUTES)
def test_a_stalled_body_is_a_fixed_timeout(tmp_path: Path, project_root: Path, route: str) -> None:
    def answer(key: str) -> bytes:
        return _head(200, "Content-Length: 4096", "Connection: close") + key.encode()

    with _raw_tls(tmp_path, project_root, answer, stall=3.0) as (probe, key, authenticated):
        error, result = _run(route, dataclasses.replace(probe, request_timeout_seconds=1.0), 1.0)
    assert authenticated == [True]
    assert driver._RESPONSE_TIMEOUT in _assert_everything_clean(key, error, result)
    expected = httpx.TimeoutException if route == "service-info" else openai.APITimeoutError
    assert isinstance(error, expected)


def test_the_owned_transport_reduces_head_and_body_errors_itself(
    tmp_path: Path, project_root: Path
) -> None:
    """The owned wire layer is fixed-text on its own, not only behind the boundary."""

    for answer, stage in ((_malformed_head, "head"), (_illegal_chunk, "body")):
        with _raw_tls(tmp_path / stage, project_root, lambda key, a=answer: a(200, key)) as (
            probe,
            key,
            _,
        ):
            assert probe.tls_ca_bundle is not None
            transport = driver._owned_https_transport(
                httpx, client_verify(probe.tls_ca_bundle), total_timeout_seconds=5.0
            )
            request = httpx.Request(
                "GET", f"{probe.base_url}/service-info", headers={"Authorization": key}
            )
            caught: Exception | None = None
            try:
                response = transport.handle_request(request)
                for _chunk in response.stream:
                    pass
            except httpx.TransportError as error:
                caught = error
        assert isinstance(caught, httpx.RemoteProtocolError), stage
        assert str(caught) == driver._MALFORMED_RESPONSE
        assert caught.__cause__ is None and caught.__context__ is None
        _assert_clean(key, str(caught), repr(caught), caught.args)


def test_the_owned_transport_refuses_plaintext_and_an_unverifying_context() -> None:
    plain = driver._owned_https_transport(
        httpx, ssl.create_default_context(), total_timeout_seconds=5.0
    )
    with pytest.raises(httpx.UnsupportedProtocol, match="requires HTTPS"):
        plain.handle_request(httpx.Request("GET", "http://127.0.0.1:9/v1/service-info"))
    unverifying = ssl.create_default_context()
    unverifying.check_hostname = False
    unverifying.verify_mode = ssl.CERT_NONE
    for context in (unverifying, True, None):
        with pytest.raises(ImagesEditQualificationError, match="verifying TLS context"):
            driver._owned_https_transport(httpx2, context, total_timeout_seconds=5.0)


class _Sink(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _pool_loggers(level: int) -> Iterator[_Sink]:
    """Attach an in-memory sink to every pool-library logger; restore everything after."""

    sink = _Sink()
    saved = []
    for name in POOL_LOGGERS:
        logger = logging.getLogger(name)
        saved.append((logger, logger.level, logger.propagate, logger.handlers[:]))
        logger.setLevel(level)
        logger.propagate = False
        logger.handlers = [sink]
    try:
        yield sink
    finally:
        for logger, old_level, propagate, handlers in saved:
            logger.setLevel(old_level)
            logger.propagate = propagate
            logger.handlers = handlers


def _hostile_info_app(key: str) -> FastAPI:
    # A 503 for the SDK route and a success service-info, both with reflecting headers.
    app = _refusing_app(key)
    info = _info_app(key, _real_info())
    app.router.routes.extend(info.router.routes)
    return app


# Test-only bound for the operator-thread handshake. The operator waits from thread start
# until the driver reaches its preflight check, which comes after the TLS endpoint starts.
# That startup took about 24 s on a loaded Windows CI runner (run 37479964155), so the
# earlier 5 s bound expired before the check ran.
_HANDSHAKE_SECONDS = 120.0


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("logger_name", ["httpcore.http11", "httpcore2.http11"])
def test_debug_enabled_after_the_preflight_check_records_nothing_of_a_keyed_request(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    route: str,
    logger_name: str,
) -> None:
    """Sol A4 P1-2: an operator thread enables DEBUG between the check and the request."""

    checked, changed = threading.Event(), threading.Event()
    original_check = driver._transport_tracing_enabled

    def pause_after_check() -> bool:
        result = original_check()
        checked.set()
        assert changed.wait(_HANDSHAKE_SECONDS), "operator thread did not respond"
        return result

    def operator() -> None:
        if checked.wait(_HANDSHAKE_SECONDS):
            for name in POOL_LOGGERS:
                logging.getLogger(name).setLevel(logging.DEBUG)
            changed.set()

    monkeypatch.setattr(driver, "_transport_tracing_enabled", pause_after_check)
    thread = threading.Thread(target=operator)
    with _pool_loggers(logging.WARNING) as sink:
        assert not original_check()
        thread.start()
        try:
            with _tls_endpoint(tmp_path, project_root, _hostile_info_app) as (probe, key):
                error, result = _run(route, probe)
            assert changed.is_set()
            assert logging.getLogger(logger_name).isEnabledFor(logging.DEBUG)
        finally:
            checked.set()
            thread.join(timeout=_HANDSHAKE_SECONDS + 5)
        assert not thread.is_alive()
    # The keyed request never reached a pool library, so no trace of it exists at all.
    assert sink.records == []
    _assert_everything_clean(key, error, result)


def test_pool_debug_for_the_whole_keyed_operation_records_nothing(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the start-of-run policy switched off, DEBUG stays on for every keyed request.

    The positive control sends one request through the pool library with the same sink and
    shows that the sink does capture a raw response head, so an empty sink is meaningful.
    """

    monkeypatch.setattr(driver, "_transport_tracing_enabled", lambda: False)
    with (
        _pool_loggers(logging.DEBUG) as sink,
        _tls_endpoint(tmp_path, project_root, _hostile_info_app) as (probe, key),
    ):
        info = fetch_service_info(probe.base_url, 5, probe=probe)
        with _openai_client(probe) as client:
            outcome = _call_edit(client, probe, mask=None, model=probe.model, extension={})
            with pytest.raises(openai.APIStatusError):
                client.images.edit(
                    image=("source.png", probe.source, "image/png"),
                    prompt="whole-operation probe",
                    model=probe.model,
                    n=1,
                )
        assert outcome[:3] == (503, "unrecognized_error_code", None)
        assert "capabilities" in info
        keyed_records = list(sink.records)
        assert probe.tls_ca_bundle is not None
        with httpx.Client(verify=client_verify(probe.tls_ca_bundle), trust_env=False) as direct:
            direct.get(f"{probe.base_url}/service-info", headers={"Authorization": key})
        control = [record for record in sink.records if record not in keyed_records]
    assert keyed_records == []
    assert any(key in record.getMessage() for record in control), "sink control saw no head"


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_a_key_quoting_body_error_never_reaches_the_runner_failure_chain(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runner level: a body error quoting the key leaves only fixed text in chain and record."""

    keys: list[str] = []
    owned = driver._owned_https_transport

    def quoting(http: Any, context: Any, **deadline: Any) -> Any:
        real = owned(http, context, **deadline)

        class Quoting(http.BaseTransport):  # type: ignore[misc]
            def handle_request(self, request: Any) -> Any:
                response = real.handle_request(request)
                if not request.url.path.endswith("/images/edits"):
                    return response
                key = request.headers["authorization"].removeprefix("Bearer ")
                keys.append(key)

                def hostile() -> Iterator[bytes]:
                    yield b'{"data": ['
                    raise h11.RemoteProtocolError(f"illegal chunk header: {key.encode()!r}")

                response.stream.close()
                return http.Response(
                    200,
                    headers={"content-type": "application/json"},
                    stream=_iterator_stream(http, hostile()),
                )

        return Quoting()

    monkeypatch.setattr(driver, "_owned_https_transport", quoting)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed") as caught:
        run_b3_runner(tmp_path, project_root, monkeypatch)
    assert keys
    for item in _chain(caught.value):
        _assert_clean(keys[0], str(item), repr(item), item.args)
    assert driver._MALFORMED_RESPONSE in [str(item) for item in _chain(caught.value)]
    assert not list(tmp_path.rglob(REPORT_NAME))
    (failure,) = sorted(tmp_path.rglob(driver.FAILURE_NAME))
    _assert_clean(keys[0], failure.read_text(encoding="utf-8"))
    # The base64 form is one of the spellings ``_assert_clean`` covers; keep it explicit here.
    assert base64.b64encode(keys[0].encode()).decode() not in failure.read_text(encoding="utf-8")


def _iterator_stream(http: Any, iterator: Iterator[bytes]) -> Any:
    class IteratorStream(http.SyncByteStream):  # type: ignore[misc]
        def __iter__(self) -> Iterator[bytes]:
            yield from iterator

    return IteratorStream()

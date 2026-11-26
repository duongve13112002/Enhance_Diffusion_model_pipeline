"""R3-A3 knowledge-v1 automatic-bundle client (ATK-PRO-01/03/04/06, ATK-ID-01, ATK-CON-04).

The knowledge service is an ``httpx.MockTransport`` labelled double serving bundles that
the real R3-A2 freezing code built. No socket, credential or model is used; the bearer
value is a dummy test-owned token.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from auto_reference_doubles import (
    JOB_ID,
    LEDGER_SHA,
    NOW,
    BuiltBundle,
    Ref,
    build_bundle,
    png,
    request_sha256,
)

from image_correction.auto_reference_client import (
    BUNDLE_CONTRACT_VERSION_UNSUPPORTED,
    AutoReferenceClientError,
    AutoReferenceKnowledgeClient,
    knowledge_bearer_authorization,
    parse_stored_bundle,
)
from image_correction.config import CorrectionReferenceKnowledgeSettings
from image_correction.knowledge_auto_bundles import (
    AUTO_BUNDLE_CONTRACT_VERSION,
    AutoBundleFacet,
    AutoBundleKeyword,
    AutoBundleRequest,
)
from image_correction.secrets import LoadedSecret

DUMMY_KEY = "test-owned-dummy-key-0123456789"
AUTHORIZATION = f"Bearer {DUMMY_KEY}".encode("ascii")
PREFIX = "/knowledge-v1/auto-bundles"

Handler = Callable[[httpx.Request], httpx.Response]


def _settings(**updates: Any) -> CorrectionReferenceKnowledgeSettings:
    values: dict[str, Any] = {
        "base_url": "http://127.0.0.1:8092",
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/correction-retrieval.key",
        "tls_ca_bundle_file": None,
        "connect_timeout_seconds": 2.0,
        "read_timeout_seconds": 5.0,
        "total_deadline_seconds": 30.0,
        "max_attempts": 3,
        "retry_backoff_seconds": 0.5,
        "cancel_poll_interval_seconds": 0.05,
        "max_bundle_bytes": 1_048_576,
        "max_blob_bytes": 65_536,
        "max_total_blob_bytes": 262_144,
        "allowed_media_types": ("image/png", "image/jpeg", "image/webp"),
    }
    values.update(updates)
    return CorrectionReferenceKnowledgeSettings.model_validate(values)


def _request(*keywords: tuple[str, str]) -> AutoBundleRequest:
    return AutoBundleRequest(
        request_version="auto-bundle-request-v4",
        job_id=JOB_ID,
        ledger_sha256=LEDGER_SHA,
        destination="local",
        max_bundle_bytes=1_048_576,
        per_keyword_max_references=1,
        keywords=tuple(
            AutoBundleKeyword(
                requirement_id=requirement_id,
                requirement_kind="entity",
                polarity="positive",
                query=query,
                facets=(),
            )
            for requirement_id, query in keywords
        ),
    )


KEYWORDS = (("req-hat", "red hat"), ("req-cat", "cat"))
REQUEST = _request(("req-hat", "Red Hat"), ("req-cat", "cat"))


def _built(**kwargs: Any) -> BuiltBundle:
    queries = kwargs.pop("queries", dict(KEYWORDS))
    return build_bundle(
        [
            ("req-hat", queries["req-hat"], [Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)]),
            ("req-cat", queries["req-cat"], [Ref("cat-1", raw=0.2)]),
        ],
        **kwargs,
    )


class ClosingStream(httpx.SyncByteStream):
    """A response body that records how far it was read and whether it was closed."""

    def __init__(self, chunks: list[bytes], log: dict[str, Any]) -> None:
        self._chunks = chunks
        self._log = log

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self._chunks:
            self._log["read"] = self._log.get("read", 0) + 1
            yield chunk

    def close(self) -> None:
        self._log["closed"] = self._log.get("closed", 0) + 1


class Service:
    """Labelled knowledge-service double.

    ``queue`` holds one-shot handlers, each answering exactly one request; ``override``
    is consulted on every request and returns None to fall through to the bundle.
    """

    def __init__(self, built: BuiltBundle, *, bundle_bytes: bytes | None = None) -> None:
        self.built = built
        self.bundle_bytes = built.bundle_bytes if bundle_bytes is None else bundle_bytes
        self.requests: list[httpx.Request] = []
        self.queue: list[Handler] = []
        self.override: Callable[[httpx.Request], httpx.Response | None] | None = None
        self.streams: list[dict[str, Any]] = []

    def stream(self, chunks: list[bytes]) -> ClosingStream:
        log: dict[str, Any] = {}
        self.streams.append(log)
        return ClosingStream(chunks, log)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queue:
            return self.queue.pop(0)(request)
        if self.override is not None:
            response = self.override(request)
            if response is not None:
                return response
        if request.method == "POST" and request.url.path == PREFIX:
            return httpx.Response(
                200,
                headers={"content-type": "application/json"},
                stream=self.stream([self.bundle_bytes]),
            )
        blob_prefix = f"{PREFIX}/{self.built.bundle.bundle_id}/blobs/"
        if request.method == "GET" and request.url.path.startswith(blob_prefix):
            blob_id = request.url.path[len(blob_prefix) :]
            return httpx.Response(
                200,
                headers={"content-type": "image/png", "x-content-sha256": blob_id},
                stream=self.stream([self.built.blobs[blob_id]]),
            )
        return httpx.Response(404, json={"error": {"code": "bundle_not_found", "message": "x"}})


class Clock:
    def __init__(self, extra_per_sleep: float = 0.0) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []
        self._extra = extra_per_sleep

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds + self._extra


def _client(
    service: Service, clock: Clock | None = None, **settings: Any
) -> AutoReferenceKnowledgeClient:
    clock = clock or Clock()
    return AutoReferenceKnowledgeClient(
        _settings(**settings),
        authorization=AUTHORIZATION,
        ca_bundle=None,
        transport=httpx.MockTransport(service),
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )


def _code(
    client: AutoReferenceKnowledgeClient, request: AutoBundleRequest = REQUEST, **kwargs: Any
) -> str:
    with pytest.raises(AutoReferenceClientError) as raised:
        client.retrieve(request, now=NOW, **kwargs)
    assert DUMMY_KEY not in str(raised.value) and DUMMY_KEY not in repr(raised.value)
    return raised.value.code


def _raising(factory: Callable[[httpx.Request], Exception]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise factory(request)

    return handler


def test_retrieves_verifies_and_downloads_every_member_blob() -> None:
    built = _built()
    service = Service(built)
    result = _client(service).retrieve(REQUEST, now=NOW)

    assert result.bundle == built.bundle
    assert result.bundle_bytes == built.bundle_bytes
    assert dict(result.blobs) == dict(built.blobs)
    post, *gets = service.requests
    assert (post.method, post.url.path) == ("POST", PREFIX)
    assert json.loads(post.content) == REQUEST.model_dump(mode="json")
    assert post.headers["authorization"] == f"Bearer {DUMMY_KEY}"
    assert post.headers["accept-encoding"] == "identity"
    assert sorted(request.url.path for request in gets) == sorted(
        f"{PREFIX}/{built.bundle.bundle_id}/blobs/{blob_id}" for blob_id in built.blobs
    )
    # Every request stays on the versioned knowledge-v1 automatic routes (ATK-PRO-06).
    assert all(
        str(request.url).startswith(f"http://127.0.0.1:8092{PREFIX}")
        for request in service.requests
    )
    # Every response stream was closed (ATK-CON-04).
    assert service.streams and all(log.get("closed") == 1 for log in service.streams)


def test_parse_stored_bundle_uses_the_strict_wire_rules() -> None:
    built = _built()
    assert parse_stored_bundle(built.bundle_bytes) == built.bundle
    duplicated = built.bundle_bytes.replace(
        b'{"contract_version"', b'{"job_id":"x","contract_version"', 1
    )
    for data in (duplicated, b"[]", b"{", b'{"a": NaN}'):
        with pytest.raises(AutoReferenceClientError) as raised:
            parse_stored_bundle(data)
        assert raised.value.code == "bundle_invalid"


def _with_version(data: bytes, version: Any) -> bytes:
    document = json.loads(data)
    if version is None:
        document.pop("contract_version")
    else:
        document["contract_version"] = version
    return json.dumps(document, separators=(",", ":")).encode("utf-8")


def test_the_producer_and_the_client_agree_on_bundle_contract_v4() -> None:
    """F5 (GEN-PIPELINE attempt 2) made the wire bundle v3; decision 740 dedupes proofs (v4)."""

    assert AUTO_BUNDLE_CONTRACT_VERSION == "auto_reference_bundle_v4"
    assert _built().bundle.contract_version == "auto_reference_bundle_v4"


@pytest.mark.parametrize(
    "version",
    ["auto_reference_bundle_v1", "auto_reference_bundle_v2", "auto_reference_bundle_v3", "v9", ""],
)
def test_a_bundle_of_another_contract_version_is_refused_with_a_precise_code(
    version: str,
) -> None:
    """Correction and generation both read bundles through this client: an old peer (a
    stored or served v2 bundle) fails with an actionable code, not a generic schema error."""

    built = _built()
    data = _with_version(built.bundle_bytes, version)
    with pytest.raises(AutoReferenceClientError) as raised:
        parse_stored_bundle(data)
    assert raised.value.code == BUNDLE_CONTRACT_VERSION_UNSUPPORTED
    service = Service(built, bundle_bytes=data)
    assert _code(_client(service)) == "bundle_contract_version_unsupported"
    assert [request.method for request in service.requests] == ["POST"]  # no blob was fetched


def test_a_genuine_v2_shaped_bundle_gets_the_version_code_not_a_schema_error() -> None:
    built = _built()
    document = json.loads(built.bundle_bytes)
    document["contract_version"] = "auto_reference_bundle_v2"
    for keyword in document["keywords"]:  # the v2 rights block had no licence fields
        for entry in keyword["entries"]:
            for key in ("license_id", "rights_holder", "attribution_duties"):
                entry["rights"].pop(key)
    data = json.dumps(document, separators=(",", ":")).encode("utf-8")
    service = Service(built, bundle_bytes=data)
    assert _code(_client(service)) == "bundle_contract_version_unsupported"


@pytest.mark.parametrize("version", [None, 3, ["auto_reference_bundle_v4"], {"v": 4}])
def test_a_missing_or_non_string_contract_version_is_an_invalid_bundle(version: Any) -> None:
    built = _built()
    data = _with_version(built.bundle_bytes, version)
    with pytest.raises(AutoReferenceClientError) as raised:
        parse_stored_bundle(data)
    assert raised.value.code == "bundle_invalid"


@pytest.mark.parametrize(
    "tamper",
    [
        lambda data: data.replace(b'"snapshot-test"', b'"snapshot-evil"'),
        lambda data: data.replace(b'"status":"ready"', b'"status":"ready","x":1'),
        lambda data: data[:-1],
    ],
)
def test_a_tampered_bundle_is_an_integrity_failure(tamper: Callable[[bytes], bytes]) -> None:
    built = _built()
    service = Service(built, bundle_bytes=tamper(built.bundle_bytes))
    assert _code(_client(service)) == "bundle_invalid"
    assert len(service.requests) == 1


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"job_id": "other-job"}, "bundle_binding_mismatch"),
        ({"ledger_sha256": "e" * 64}, "bundle_binding_mismatch"),
        ({"request_digest": "d" * 64}, "bundle_request_mismatch"),
        (
            {"queries": {"req-hat": "red hat", "req-cat": "dog"}, "request_digest": "same"},
            "bundle_keyword_mismatch",
        ),
    ],
)
def test_the_bundle_is_bound_to_the_job_ledger_and_request_id_01(
    kwargs: dict[str, Any], code: str
) -> None:
    if kwargs.get("request_digest") == "same":
        kwargs["request_digest"] = _built().bundle.request_sha256
    service = Service(_built(**kwargs))
    assert _code(_client(service)) == code
    assert [request.method for request in service.requests] == ["POST"]


def test_an_expired_bundle_is_refused_con_02() -> None:
    built = _built()
    with pytest.raises(AutoReferenceClientError) as raised:
        _client(Service(built)).retrieve(REQUEST, now=built.bundle.expires_at)
    assert raised.value.code == "bundle_expired"
    later = built.bundle.expires_at - timedelta(seconds=1)
    assert _client(Service(built)).retrieve(REQUEST, now=later).bundle == built.bundle


def _blob_override(
    built: BuiltBundle, service: Service, *, header: str | None = None, data: bytes | None = None
) -> None:
    target = sorted(built.blobs)[0]

    def override(request: httpx.Request) -> httpx.Response | None:
        if not request.url.path.endswith(target):
            return None
        return httpx.Response(
            200,
            headers={"content-type": "image/png", "x-content-sha256": header or target},
            stream=service.stream([built.blobs[target] if data is None else data]),
        )

    service.override = override


def test_blob_header_and_content_digests_are_checked() -> None:
    built = _built()
    service = Service(built)
    _blob_override(built, service, header="f" * 64)
    assert _code(_client(service)) == "blob_header_digest_mismatch"

    flipped = bytearray(built.blobs[sorted(built.blobs)[0]])
    flipped[-5] ^= 0xFF
    service = Service(built)
    _blob_override(built, service, data=bytes(flipped))
    assert _code(_client(service)) == "blob_digest_mismatch"
    assert all(log.get("closed") == 1 for log in service.streams)


def test_a_blob_longer_than_its_frozen_size_is_refused_while_streaming() -> None:
    built = _built()
    service = Service(built)
    _blob_override(built, service, data=built.blobs[sorted(built.blobs)[0]] + b"x" * 5000)
    assert _code(_client(service)) == "response_too_large"
    assert all(log.get("closed") == 1 for log in service.streams)


def test_the_bundle_limit_is_enforced_while_streaming_pro_03() -> None:
    built = _built()
    service = Service(built)
    data = built.bundle_bytes
    chunks = [data[index : index + 512] for index in range(0, len(data), 512)]
    service.queue = [
        lambda _request: httpx.Response(
            200, headers={"content-type": "application/json"}, stream=service.stream(chunks)
        )
    ]
    small = REQUEST.model_copy(update={"max_bundle_bytes": 1_024})
    assert _code(_client(service, max_bundle_bytes=1_024), small) == "response_too_large"
    log = service.streams[0]
    # Refused at the chunk that crossed the bound, never after reading the whole body.
    assert log["read"] == 3 < len(chunks)
    assert log["closed"] == 1


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "blob_not_decodable"),
        (b"plain text that matches its own digest", "blob_not_decodable"),
        # Over the frozen pixel count: refused by the bounded header read.
        (png(3, 6, 6), "blob_not_decodable"),
        # Same pixel count, other shape: decodes, then fails the raster check.
        (png(3, 2, 8), "blob_raster_mismatch"),
    ],
    ids=["svg", "text", "too-many-pixels", "wrong-raster"],
)
def test_a_digest_matching_non_raster_blob_is_refused_pro_04(data: bytes, code: str) -> None:
    # The frozen blob claims a 4x4 PNG; the bytes match their digest but not the raster.
    built = build_bundle(
        [
            ("req-hat", "red hat", [Ref("hat-x", data=data)]),
            ("req-cat", "cat", [Ref("cat-1", raw=0.2)]),
        ]
    )
    service = Service(built)
    assert _code(_client(service)) == code
    assert all(log.get("closed") == 1 for log in service.streams)


def test_a_declared_oversized_length_is_refused_before_reading_pro_03() -> None:
    service = Service(_built())
    service.queue = [
        lambda _request: httpx.Response(
            200,
            headers={"content-type": "application/json", "content-length": "99999999"},
            stream=service.stream([b"{}"]),
        )
    ]
    assert _code(_client(service)) == "response_too_large"
    assert "read" not in service.streams[0] and service.streams[0]["closed"] == 1


def test_blob_bounds_are_checked_before_any_download() -> None:
    built = _built()
    sizes = sorted(len(data) for data in built.blobs.values())
    for settings, code in (
        ({"allowed_media_types": ("image/jpeg",)}, "blob_outside_client_bounds"),
        (
            {"max_blob_bytes": sizes[0] - 1, "max_total_blob_bytes": sizes[0]},
            "blob_outside_client_bounds",
        ),
        (
            {"max_blob_bytes": sizes[-1], "max_total_blob_bytes": sum(sizes) - 1},
            "blob_total_exceeds_bound",
        ),
    ):
        service = Service(built)
        assert _code(_client(service, **settings)) == code
        assert [request.method for request in service.requests] == ["POST"]


def test_bounded_retries_on_retryable_statuses_then_success_d15() -> None:
    built = _built()
    service = Service(built)
    # The 503 is the knowledge drain's refusal of /retrieval (S2): transient for this client.
    draining = httpx.Response(
        503,
        headers={"retry-after": "5"},
        json={"error": {"code": "service_draining", "message": "The service is draining."}},
    )
    service.queue = [lambda _request: draining, lambda _request: httpx.Response(429)]
    clock = Clock()
    result = _client(service, clock).retrieve(REQUEST, now=NOW)
    assert result.bundle == built.bundle
    assert [request.method for request in service.requests][:3] == ["POST", "POST", "POST"]
    assert clock.sleeps == [0.5, 0.5]


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (lambda _request: httpx.Response(502), "knowledge_http_502"),
        (lambda _request: httpx.Response(504), "knowledge_http_504"),
        (
            _raising(lambda request: httpx.ConnectError("refused", request=request)),
            "knowledge_transport_failed",
        ),
        (_raising(lambda request: httpx.ReadTimeout("slow", request=request)), "knowledge_timeout"),
    ],
)
def test_retries_stop_at_max_attempts(failure: Handler, code: str) -> None:
    service = Service(_built())
    service.queue = [failure] * 10
    assert _code(_client(service, max_attempts=2)) == code
    assert len(service.requests) == 2


@pytest.mark.parametrize(
    ("status", "headers", "body", "code"),
    [
        (410, {}, {"error": {"code": "whatever", "message": "x"}}, "bundle_expired"),
        (
            409,
            {},
            {"error": {"code": "idempotency_conflict", "message": "x"}},
            "idempotency_conflict",
        ),
        (403, {}, {"error": {"code": "service_identity_forbidden"}}, "service_identity_forbidden"),
        (422, {}, {"error": {"code": "Bad Code!", "message": "x"}}, "knowledge_http_422"),
        (422, {}, b"not json", "knowledge_http_422"),
        (404, {}, {"error": {"code": "bundle_not_found"}}, "bundle_not_found"),
        (302, {"location": "http://198.51.100.7/steal"}, b"", "redirect_refused"),
        (200, {"content-type": "text/html"}, b"{}", "response_media_type_mismatch"),
        (
            200,
            {"content-type": "application/json", "content-encoding": "gzip"},
            b"{}",
            "response_encoding_refused",
        ),
        (200, {"content-type": "application/json"}, b"", "response_empty"),
    ],
)
def test_non_retryable_answers_end_retrieval_at_once(
    status: int, headers: dict[str, str], body: object, code: str
) -> None:
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    service = Service(_built())
    service.queue = [
        lambda _request: httpx.Response(status, headers=headers, stream=service.stream([content]))
    ]
    assert _code(_client(service)) == code
    assert len(service.requests) == 1
    assert service.streams[0]["closed"] == 1


def test_deadline_is_checked_between_attempts() -> None:
    service = Service(_built())
    service.queue = [lambda _request: httpx.Response(503)] * 5
    clock = Clock(extra_per_sleep=0.3)
    client = _client(
        service, clock, total_deadline_seconds=0.45, max_attempts=5, retry_backoff_seconds=0.1
    )
    assert _code(client) == "deadline_exceeded"
    assert len(service.requests) == 2


def test_cancellation_is_checked_before_and_while_reading() -> None:
    service = Service(_built())
    assert _code(_client(service), cancelled=lambda: True) == "cancelled"
    assert service.requests == []

    flag = {"cancel": False}

    def cancel_on_post(request: httpx.Request) -> None:
        flag["cancel"] = True

    service = Service(_built())
    service.override = cancel_on_post
    assert _code(_client(service), cancelled=lambda: flag["cancel"]) == "cancelled"
    assert [request.method for request in service.requests] == ["POST"]
    assert all(log.get("closed") == 1 for log in service.streams)


class _RecordingSocket(socket.socket):
    """An unconnected socket that records shutdown calls (labelled double; no traffic)."""

    def __init__(self) -> None:
        super().__init__(socket.AF_INET, socket.SOCK_STREAM)
        self.shutdowns: list[int] = []

    def shutdown(self, how: int) -> None:
        self.shutdowns.append(how)


class _NetworkStream:
    """The httpcore ``network_stream`` extension surface the watcher uses."""

    def __init__(self, raw: object) -> None:
        self._raw = raw

    def get_extra_info(self, name: str) -> object:
        if name != "socket":
            raise AssertionError(f"unexpected extra info {name}")
        if isinstance(self._raw, Exception):
            raise self._raw
        return self._raw


class _BlockingStream(httpx.SyncByteStream):
    """A body whose first read blocks, like a stalled socket, until the stream is closed."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.released = threading.Event()
        self.woken_by_close: bool | None = None
        self.closes = 0

    def __iter__(self) -> Iterator[bytes]:
        self.started.set()
        # The bound only keeps a broken watcher from hanging the suite; the read timeout
        # of the client settings (5 s) is far above the time the watcher needs.
        self.woken_by_close = self.released.wait(10)
        yield from ()

    def close(self) -> None:
        self.closes += 1
        self.released.set()


def _watcher_threads() -> list[threading.Thread]:
    return [item for item in threading.enumerate() if item.name == "auto-reference-cancel"]


def test_a_cancel_during_a_blocked_read_shuts_the_socket_and_closes_the_response_t5() -> None:
    body = _BlockingStream()
    raw = _RecordingSocket()
    try:
        service = Service(_built())
        service.queue = [
            lambda _request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                stream=body,
                extensions={"network_stream": _NetworkStream(raw)},
            )
        ]
        started = time.monotonic()
        # The job is cancelled once the read is blocked; nothing in the reading thread
        # checks the flag until the watcher wakes it.
        assert _code(_client(service), cancelled=body.started.is_set) == "cancelled"
        elapsed = time.monotonic() - started
    finally:
        raw.close()
    assert body.woken_by_close is True and body.closes >= 1
    assert raw.shutdowns == [socket.SHUT_RDWR]
    assert elapsed < 3.0
    assert len(service.requests) == 1
    # The watcher thread is joined on every exit path.
    assert _watcher_threads() == []


def test_the_watcher_closes_without_a_socket_and_fails_closed_on_a_broken_flag_t5() -> None:
    from image_correction.auto_reference_client import _cancel_watcher, _interrupt

    for extension in (None, _NetworkStream(RuntimeError("no socket")), _NetworkStream("x")):
        log: dict[str, Any] = {}
        response = httpx.Response(
            200,
            stream=ClosingStream([b"{}"], log),
            extensions={} if extension is None else {"network_stream": extension},
        )
        _interrupt(response)
        assert response.is_closed and log["closed"] == 1

    def broken() -> bool:
        raise RuntimeError("test-owned broken cancel flag")

    log = {}
    response = httpx.Response(200, stream=ClosingStream([b"{}"], log))
    with _cancel_watcher(response, broken, 0.01):
        deadline = time.monotonic() + 5
        while not response.is_closed and time.monotonic() < deadline:
            time.sleep(0.01)
    assert response.is_closed and log["closed"] == 1
    assert _watcher_threads() == []

    # A response that finishes before any cancel is left alone.
    log = {}
    response = httpx.Response(200, stream=ClosingStream([b"{}"], log))
    with _cancel_watcher(response, lambda: False, 0.01):
        pass
    assert not response.is_closed and "closed" not in log


FACETED = {"req-hat": (("rank", "sergeant"),)}


def _faceted_request() -> AutoBundleRequest:
    return AutoBundleRequest(
        request_version="auto-bundle-request-v4",
        job_id=JOB_ID,
        ledger_sha256=LEDGER_SHA,
        destination="local",
        max_bundle_bytes=1_048_576,
        per_keyword_max_references=1,
        keywords=(
            AutoBundleKeyword(
                requirement_id="req-hat",
                requirement_kind="entity",
                polarity="positive",
                query="Red Hat",
                facets=(AutoBundleFacet(name="rank", value="Sergeant"),),
            ),
            AutoBundleKeyword(
                requirement_id="req-cat",
                requirement_kind="entity",
                polarity="positive",
                query="cat",
                facets=(),
            ),
        ),
    )


def test_the_bundle_must_echo_exactly_the_stated_facets_t2() -> None:
    built = _built(facets=FACETED)
    result = _client(Service(built)).retrieve(_faceted_request(), now=NOW)
    assert result.bundle == built.bundle
    assert dict(result.bundle.keywords[0].stated_facets) == {"rank": "sergeant"}
    # Keep the request digest of the faceted request, so only the keyword echo differs.
    digest = request_sha256(KEYWORDS, facets=FACETED)
    for facets in (
        {},
        {"req-hat": (("rank", "captain"),)},
        {"req-hat": (("rank", "sergeant"),), "req-cat": (("season", "winter"),)},
        {"req-cat": (("rank", "sergeant"),)},
    ):
        service = Service(_built(facets=facets, request_digest=digest))
        assert _code(_client(service), _faceted_request()) == "bundle_keyword_mismatch"
        assert [request.method for request in service.requests] == ["POST"]
    # A bundle stating any facet for an unfaceted request is refused the same way.
    unfaceted = request_sha256(KEYWORDS)
    service = Service(_built(facets=FACETED, request_digest=unfaceted))
    assert _code(_client(service)) == "bundle_keyword_mismatch"


def test_only_local_valid_requests_are_sent() -> None:
    service = Service(_built())
    # Decision 555 (1A): `cloud` is a valid destination (a cloud judge freezes its bundle for it),
    # so such a request is sent, but its reply is still bound to the request: a local bundle
    # answering a cloud request is refused. Anything else never leaves the client.
    unknown = REQUEST.model_copy(update={"destination": "remote"})
    assert _code(_client(service), unknown) == "request_invalid"
    mixed = _request(("req-hat", "red шляпа"))
    assert _code(_client(service), mixed) == "request_invalid"
    assert service.requests == []
    cloud = REQUEST.model_copy(update={"destination": "cloud"})
    assert _code(_client(service), cloud) == "bundle_binding_mismatch"
    assert len(service.requests) == 1


def test_the_key_is_never_in_repr_or_errors() -> None:
    client = _client(Service(_built()))
    assert repr(client) == (
        "AutoReferenceKnowledgeClient(base_url=<configured>, authorization=<redacted>)"
    )
    with pytest.raises(ValueError, match="Bearer value") as raised:
        AutoReferenceKnowledgeClient(_settings(), authorization=DUMMY_KEY.encode(), ca_bundle=None)
    assert DUMMY_KEY not in str(raised.value)
    with pytest.raises(TypeError):
        AutoReferenceKnowledgeClient(
            object(),  # type: ignore[arg-type]
            authorization=AUTHORIZATION,
            ca_bundle=None,
        )


def test_bearer_value_comes_only_from_a_loaded_secret() -> None:
    assert knowledge_bearer_authorization(LoadedSecret(DUMMY_KEY)) == AUTHORIZATION
    for bad in ("two words", "line\nbreak", "", "café"):
        with pytest.raises(AutoReferenceClientError) as raised:
            knowledge_bearer_authorization(LoadedSecret(bad))
        assert raised.value.code == "service_key_invalid"
        assert str(raised.value) == "service_key_invalid"
    with pytest.raises(AutoReferenceClientError):
        knowledge_bearer_authorization(DUMMY_KEY)  # type: ignore[arg-type]


def test_error_codes_are_sanitized() -> None:
    assert AutoReferenceClientError("Has Spaces and secrets").code == "knowledge_error"
    assert AutoReferenceClientError("bundle_expired").code == "bundle_expired"


def test_an_invalid_ca_bundle_fails_before_any_connection(project_tmp: Path) -> None:
    client = AutoReferenceKnowledgeClient(
        _settings(), authorization=AUTHORIZATION, ca_bundle=project_tmp / "missing.pem"
    )
    with pytest.raises(AutoReferenceClientError) as raised:
        client.retrieve(REQUEST, now=NOW)
    assert raised.value.code == "tls_configuration_invalid"


def test_cancel_interrupts_before_response_headers_t5() -> None:
    """Labelled transport double exposes the real httpcore trace shape; no network."""
    blocked = threading.Event()
    interrupted = threading.Event()

    class HeaderSocket(_RecordingSocket):
        def shutdown(self, how: int) -> None:
            super().shutdown(how)
            interrupted.set()

    raw = HeaderSocket()

    def handler(request: httpx.Request) -> httpx.Response:
        trace = request.extensions["trace"]
        trace("connection.connect_tcp.complete", {"return_value": _NetworkStream(raw)})
        blocked.set()
        assert interrupted.wait(30), "cancel did not interrupt response headers"
        raise httpx.ReadError("test-owned interrupted header read")

    client = AutoReferenceKnowledgeClient(
        _settings(),
        authorization=AUTHORIZATION,
        ca_bundle=None,
        transport=httpx.MockTransport(handler),
    )
    try:
        assert _code(client, cancelled=blocked.is_set) == "cancelled"
    finally:
        raw.close()
    assert raw.shutdowns
    assert not any(thread.name.startswith("auto-reference-") for thread in threading.enumerate())


def test_cancel_poll_override_reaches_both_connection_watchers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import contextlib

    import image_correction.auto_reference_client as module

    observed: list[float] = []
    real_pending = module._pending_cancel_watcher
    real_body = module._cancel_watcher

    @contextlib.contextmanager
    def pending(state: Any, cancelled: Any, interval: float) -> Any:
        observed.append(interval)
        with real_pending(state, cancelled, interval) as trace:
            yield trace

    @contextlib.contextmanager
    def body(response: Any, cancelled: Any, interval: float) -> Any:
        observed.append(interval)
        with real_body(response, cancelled, interval):
            yield

    monkeypatch.setattr(module, "_pending_cancel_watcher", pending)
    monkeypatch.setattr(module, "_cancel_watcher", body)
    service = Service(_built())
    _client(service, cancel_poll_interval_seconds=0.025).retrieve(REQUEST, now=NOW)
    assert observed and len(observed) == 2 * len(service.requests)
    assert set(observed) == {0.025}

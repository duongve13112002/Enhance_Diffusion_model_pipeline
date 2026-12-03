"""R3-FEATURES-E2b: the OCR reader client of the text check (decisions 347, 348).

The contract cases run the real ``create_ocr_app`` behind the real Bearer wrapper over a labelled
fake OCR backend (``tests/support/fake_ocr_backend``); retry, protocol and size cases use
``httpx.MockTransport`` doubles that stream like a real transport. Nothing here loads weights,
touches CUDA, reads a real key or opens a socket.

Invariant under test: the client returns a reading only for a strict ``ocr-v1`` reply to exactly
its request (model, configured reader, matching identity); every other state is a fixed,
non-sensitive error code, which the text check turns into an excluded reader, never a pass.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import io
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError

from image_correction import ocr_client as ocr_client_module
from image_correction.config import (
    ResolvedRuntimeSettings,
    TextReaderSettings,
    TextVerificationSettings,
    load_runtime_settings,
)
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH
from image_correction.ocr_client import (
    OCR_ROUTE,
    OcrClientError,
    OcrReaderClient,
    OcrTextReader,
    image_media_type,
    ocr_bearer_authorization,
    text_readers_from_settings,
)
from image_correction.ocr_contracts import OcrResponse, response_bytes
from image_correction.ocr_service import OcrService
from image_correction.paths import ProjectPaths
from image_correction.secrets import LoadedSecret, SecretLoadError
from image_correction.service_boundary import InboundSecurity, wrap_inbound_app
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication
from image_correction.text_check import (
    TEXT_MATCHED,
    TEXT_QUORUM_NOT_MET,
    TEXT_READER_UNAVAILABLE,
    TextExpectation,
    verify_text,
)
from tests.config_factories import (
    endpoint_dispatch_payload,
    text_reader_payload,
    text_verification_payload,
)
from tests.support.fake_ocr_backend import VLM, FakeBackend, settings_for, vlm_answer
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_text_check import ocr_line, ocr_response
from tests.unit.wp12_tls_material import new_authority, pem_certificate, write_owned

KEY = "TEST_ONLY_" * 8
MODEL = "ocr-test-model"
READER = "surya"
IDENTITY = "d" * 64


def png_bytes(
    color: tuple[int, int, int] = (200, 30, 30), size: tuple[int, int] = (64, 32)
) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


class _Chunked(httpx.AsyncByteStream):
    """A labelled streaming body: a real transport streams, so the doubles must too."""

    def __init__(self, data: bytes, chunk: int = 64) -> None:
        self._data, self._chunk = data, chunk

    async def __aiter__(self):  # type: ignore[no-untyped-def]
        for start in range(0, len(self._data), self._chunk):
            yield self._data[start : start + self._chunk]


def _resp(
    status: int,
    *,
    json: object | None = None,
    content: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    import json as jsonlib

    if json is not None:
        content = jsonlib.dumps(json).encode()
    return httpx.Response(status, headers=headers, stream=_Chunked(content or b""))


def _reply(reader: str = READER, model: str = MODEL, text: str = "SALE") -> OcrResponse:
    base = ocr_response(reader, lines=(ocr_line(text),))
    return OcrResponse(
        schema="ocr-v1",
        model=model,
        reader=reader,
        # Each reader has an identity of its own: two readers with one identity are one reader.
        identity_sha256=IDENTITY
        if reader == READER
        else hashlib.sha256(reader.encode()).hexdigest(),
        results=base.results,
    )


def _ok(reply: OcrResponse | None = None, **headers: str) -> httpx.Response:
    reply = reply or _reply()
    base = {"x-ocr-protocol": "ocr-v1", "x-ocr-identity": reply.identity_sha256}
    base.update(headers)
    return _resp(200, content=response_bytes(reply), headers=base)


def _mock(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def _settings(reader: str = READER, **overrides: object) -> TextReaderSettings:
    values: dict[str, object] = {"model": MODEL, **overrides}
    return TextReaderSettings.model_validate(text_reader_payload(reader, **values))


def _client(
    transport: httpx.AsyncBaseTransport,
    *,
    reader: str = READER,
    monotonic: Callable[[], float] | None = None,
    **overrides: object,
) -> OcrReaderClient:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    clock = {} if monotonic is None else {"monotonic": monotonic}
    client = OcrReaderClient(
        _settings(reader, **overrides),
        authorization=ocr_bearer_authorization(KEY),
        ca_bundle=None,
        transport=transport,
        sleep=sleep,
        **clock,
    )
    client.slept = slept  # type: ignore[attr-defined]
    return client


# contract against the real service app


def _app(delay: float = 0.0) -> tuple[Any, OcrService]:
    from image_correction.ocr_server import create_ocr_app

    settings = settings_for(VLM)
    service = OcrService(settings, FakeBackend(settings, vlm_answer, delay=delay))
    signals = SignalContext(SignalPolicy(5, False, False), Replication(True, ()))
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(KEY))
    return wrap_inbound_app(
        create_ocr_app(service, signals=signals), security, bearer=True
    ), service


@pytest.mark.asyncio
async def test_reads_through_the_real_app_with_the_bearer_key() -> None:
    app, service = _app()
    client = _client(httpx.ASGITransport(app=app), reader="vlm", model=service.settings.model)

    reply = await client.read(png_bytes())

    assert reply.reader == "vlm" and reply.model == service.settings.model
    assert reply.identity_sha256 == service.identity_sha256
    assert [line.text for line in reply.results[0].lines] == ["SALE"]
    await service.close()


@pytest.mark.asyncio
async def test_a_wrong_service_key_is_refused_without_leaking_it() -> None:
    app, service = _app()
    client = OcrReaderClient(
        _settings("vlm", model=service.settings.model),
        authorization=ocr_bearer_authorization("OTHER_KEY_" * 8),
        ca_bundle=None,
        transport=httpx.ASGITransport(app=app),
    )

    with pytest.raises(OcrClientError) as caught:
        await client.read(png_bytes())

    assert "OTHER_KEY_" not in str(caught.value) and KEY not in str(caught.value)
    assert "OTHER_KEY_" not in repr(client)
    await service.close()


@pytest.mark.asyncio
async def test_a_model_the_service_does_not_serve_is_a_non_retried_service_error() -> None:
    app, service = _app()
    client = _client(httpx.ASGITransport(app=app), reader="vlm", model="some-other-model")

    with pytest.raises(OcrClientError) as caught:
        await client.read(png_bytes())

    assert caught.value.code != "response_invalid"
    assert client.slept == []  # type: ignore[attr-defined]
    await service.close()


@pytest.mark.asyncio
async def test_a_service_that_reports_another_reader_is_refused() -> None:
    app, service = _app()
    # The profile names ``surya``; the service behind the URL is the ``vlm`` reader.
    client = _client(httpx.ASGITransport(app=app), reader="surya", model=service.settings.model)

    with pytest.raises(OcrClientError) as caught:
        await client.read(png_bytes())

    assert caught.value.code == "response_invalid"
    await service.close()


# the request


@pytest.mark.asyncio
async def test_request_is_the_ocr_v1_data_uri_contract_with_the_bearer_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok()

    image = png_bytes()
    await _client(_mock(handler)).read(image)

    request = seen[0]
    body = json.loads(request.content)
    assert request.method == "POST" and request.url.path == OCR_ROUTE
    assert request.headers["authorization"] == "Bearer " + KEY
    assert request.headers["accept-encoding"] == "identity"
    assert body["model"] == MODEL and list(body) == ["images", "model"]
    assert len(body["images"]) == 1
    prefix = "data:image/png;base64,"
    assert body["images"][0].startswith(prefix)
    assert base64.b64decode(body["images"][0][len(prefix) :]) == image


@pytest.mark.parametrize(
    ("data", "media_type"),
    [
        (b"\x89PNG\r\n\x1a\nrest", "image/png"),
        (b"\xff\xd8\xff\xe0rest", "image/jpeg"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
    ],
)
def test_the_media_type_follows_the_signature(data: bytes, media_type: str) -> None:
    assert image_media_type(data) == media_type


@pytest.mark.parametrize(
    "data",
    [b"", b"GIF89a....", b"BM......", b"RIFF\x00\x00\x00\x00WAVEfmt ", b"\x89PNG", b"%PDF-1.7"],
)
def test_an_unsupported_signature_is_refused(data: bytes) -> None:
    with pytest.raises(OcrClientError) as caught:
        image_media_type(data)

    assert caught.value.code == "image_invalid"


@pytest.mark.asyncio
async def test_an_unsupported_image_sends_no_request() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _ok()

    with pytest.raises(OcrClientError) as caught:
        await _client(_mock(handler)).read(b"GIF89a....")

    assert caught.value.code == "image_invalid" and calls["n"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("image", [b"", "text", None, bytearray(b"\x89PNG\r\n\x1a\n"), 7])
async def test_a_request_that_is_not_bytes_is_refused_before_any_request(image: object) -> None:
    client = _client(_mock(lambda request: _ok()))

    with pytest.raises(OcrClientError) as caught:
        await client.read(image)  # type: ignore[arg-type]

    assert caught.value.code == "request_invalid"


# retries, deadlines, statuses


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 429])
async def test_exhausted_reader_budget_is_terminal_even_on_legacy_status(status: int) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        return _resp(status, json={"error": {"code": "reader_budget_exhausted"}})

    client = _client(
        _mock(handler), monotonic=lambda: 1000.0, max_attempts=3, retry_backoff_seconds=0.25
    )
    with pytest.raises(OcrClientError, match="reader_budget_exhausted"):
        await client.read(png_bytes())
    assert len(calls) == 1
    assert client.slept == []  # type: ignore[attr-defined]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 503])
async def test_refusals_before_start_are_retried_within_max_attempts(status: int) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return _resp(status, json={"error": {"code": "service_busy"}})
        return _ok()

    # A frozen clock keeps the pause (backoff minus time since the failure) exact.
    client = _client(
        _mock(handler), monotonic=lambda: 1000.0, max_attempts=3, retry_backoff_seconds=0.25
    )

    assert (await client.read(png_bytes())).results[0].lines[0].text == "SALE"
    assert calls["n"] == 2 and client.slept == [0.25]  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_a_gpu_lease_conflict_refusal_is_a_fixed_code_not_a_reading() -> None:
    # Pre-mortem row 17: a service that cannot take the host GPU lease answers 503; the reader
    # is unavailable (and the text check excludes it), never silently empty.
    def handler(request: httpx.Request) -> httpx.Response:
        return _resp(503, json={"error": {"code": "gpu_lease_unavailable"}})

    with pytest.raises(OcrClientError) as caught:
        await _client(_mock(handler), max_attempts=2).read(png_bytes())

    assert caught.value.code == "gpu_lease_unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [502, 504])
async def test_a_gateway_answer_is_retried_on_a_lone_endpoint_up_to_the_profile_total(
    status: int,
) -> None:
    # An OCR read is idempotent, unpaid pure compute, so a lone endpoint is tried again until
    # dispatch.max_endpoint_attempts is used (no source cap: decision 315).
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(status, json={"error": {"code": "service_busy"}})

    with pytest.raises(OcrClientError) as caught:
        await _client(_mock(handler), max_attempts=4).read(png_bytes())

    assert caught.value.code == "service_busy" and calls["n"] == 4


@pytest.mark.asyncio
async def test_a_lost_reply_is_not_re_sent_when_the_profile_is_not_idempotent() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(504, json={"error": {"code": "service_busy"}})

    client = _client(
        _mock(handler),
        dispatch=endpoint_dispatch_payload(idempotent=False, max_endpoint_attempts=4),
    )

    with pytest.raises(OcrClientError):
        await client.read(png_bytes())

    assert calls["n"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 415, 422, 500])
async def test_other_statuses_are_not_retried(status: int) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(status, json={"error": {"code": "invalid_request"}})

    with pytest.raises(OcrClientError) as caught:
        await _client(_mock(handler), max_attempts=4).read(png_bytes())

    assert caught.value.code == "invalid_request" and calls["n"] == 1


@pytest.mark.asyncio
async def test_transport_errors_are_retried_then_reported_as_unavailable() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(OcrClientError) as caught:
        await _client(_mock(handler), max_attempts=3).read(png_bytes())

    assert caught.value.code == "ocr_unavailable" and calls["n"] == 3


@pytest.mark.asyncio
async def test_a_connect_timeout_proves_nothing_was_sent_and_frees_the_slot() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectTimeout("black hole", request=request)

    client = _client(_mock(handler), max_attempts=3)
    with pytest.raises(OcrClientError):
        await client.read(png_bytes())

    assert calls["n"] == 3
    slot = next(iter(client._pool._slots.values()))
    assert slot.in_flight == 0


@pytest.mark.asyncio
async def test_a_cancelled_backoff_pause_releases_the_endpoint_slot() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(502, json={"error": {"code": "service_busy"}})

    client = _client(_mock(handler), max_attempts=4, retry_backoff_seconds=0.5)

    async def cancelled(seconds: float) -> None:
        raise asyncio.CancelledError

    client._sleep = cancelled
    with pytest.raises(asyncio.CancelledError):
        await client.read(png_bytes())

    slot = next(iter(client._pool._slots.values()))
    assert calls["n"] == 1 and slot.in_flight == 0 and slot.sent_since_reading == 0


@pytest.mark.asyncio
async def test_a_cancelled_probe_frees_the_probe_slot_without_judging_the_endpoint() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError

    client = _client(
        _mock(handler),
        endpoints=[{"url": "https://a.example:8443"}, {"url": "https://b.example:8443"}],
        dispatch=endpoint_dispatch_payload(
            readings="service_signals", idempotent=True, max_endpoint_attempts=3
        ),
        allow_remote_endpoint=True,
    )

    with pytest.raises(asyncio.CancelledError):
        await client.read(png_bytes())

    slots = list(client._pool._slots.values())
    assert len(slots) == 2
    assert all(not s.probing and s.cooldown_until == 0.0 and s.in_flight == 0 for s in slots)


@pytest.mark.asyncio
async def test_total_deadline_stops_retrying() -> None:
    clock = {"now": 0.0}

    async def sleep(seconds: float) -> None:
        clock["now"] += 100.0

    def handler(request: httpx.Request) -> httpx.Response:
        clock["now"] += 1.0
        return _resp(503, json={"error": {"code": "service_busy"}})

    client = OcrReaderClient(
        _settings(max_attempts=5, total_deadline_seconds=30.0, retry_backoff_seconds=0.5),
        authorization=ocr_bearer_authorization(KEY),
        ca_bundle=None,
        transport=_mock(handler),
        monotonic=lambda: clock["now"],
        sleep=sleep,
    )

    with pytest.raises(OcrClientError) as caught:
        await client.read(png_bytes())

    assert caught.value.code == "deadline_exceeded"


@pytest.mark.asyncio
async def test_the_http_client_ignores_the_environment_and_has_no_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}
    real = httpx.AsyncClient

    class Spy(real):  # type: ignore[valid-type, misc]
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)
            super().__init__(**kwargs)

    monkeypatch.setattr(ocr_client_module.httpx, "AsyncClient", Spy)

    await _client(_mock(lambda request: _ok())).read(png_bytes())

    assert seen["trust_env"] is False and seen["follow_redirects"] is False


@pytest.mark.asyncio
async def test_redirects_are_never_followed() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(307, headers={"location": "http://evil.example/v1/ocr"})

    with pytest.raises(OcrClientError):
        await _client(_mock(handler)).read(png_bytes())

    assert calls["n"] == 1


@pytest.mark.asyncio
async def test_a_peer_that_trickles_its_body_cannot_outlive_the_total_deadline() -> None:
    class Trickle(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            while True:
                await asyncio.sleep(0.05)
                yield b" "

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"x-ocr-protocol": "ocr-v1", "x-ocr-identity": IDENTITY}, stream=Trickle()
        )

    started = time.monotonic()
    with pytest.raises(OcrClientError) as caught:
        await _client(
            _mock(handler),
            max_attempts=1,
            retry_backoff_seconds=0.0,
            total_deadline_seconds=0.3,
            read_timeout_seconds=5.0,
        ).read(png_bytes())

    assert caught.value.code == "deadline_exceeded" and time.monotonic() - started < 3.0


@pytest.mark.asyncio
async def test_the_job_deadline_ends_the_call_before_the_clients_own_deadline() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = _client(_mock(handler), max_attempts=5, retry_backoff_seconds=0.0)

    with pytest.raises(OcrClientError) as caught:
        await client.read(png_bytes(), deadline_monotonic=time.monotonic() - 1.0)

    assert caught.value.code == "deadline_exceeded"


@pytest.mark.asyncio
async def test_an_expired_job_deadline_sends_no_request() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _ok()

    with pytest.raises(OcrClientError):
        await _client(_mock(handler)).read(png_bytes(), deadline_monotonic=time.monotonic() - 5.0)

    assert calls["n"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("deadline", [float("nan"), float("inf"), "soon", True])
async def test_a_job_deadline_that_is_not_a_finite_number_is_refused(deadline: object) -> None:
    with pytest.raises(OcrClientError) as caught:
        await _client(_mock(lambda request: _ok())).read(
            png_bytes(),
            deadline_monotonic=deadline,  # type: ignore[arg-type]
        )

    assert caught.value.code == "request_invalid"


@pytest.mark.asyncio
async def test_a_fast_answer_inside_the_deadline_still_succeeds() -> None:
    reply = await _client(_mock(lambda request: _ok())).read(
        png_bytes(), deadline_monotonic=time.monotonic() + 60.0
    )

    assert reply.results[0].lines[0].text == "SALE"


@pytest.mark.asyncio
async def test_error_bodies_that_are_not_a_known_shape_become_a_fixed_code() -> None:
    bodies = [
        b"",
        b"not json",
        b'{"error": "text"}',
        b'{"error": {"code": 7}}',
        b'{"error": {"code": "Has Space"}}',
        b'{"error": {"code": "' + b"a" * 200 + b'"}}',
        b"[" * 5000,
        b"\xff\xfe",
        b'{"error":{"code":"ok_code"}',
    ]
    for raw in bodies:
        with pytest.raises(OcrClientError) as caught:
            await _client(_mock(lambda request, raw=raw: _resp(422, content=raw))).read(png_bytes())
        assert caught.value.code == "ocr_error", raw


@pytest.mark.asyncio
async def test_an_oversize_error_body_is_bounded_not_read_whole() -> None:
    raw = b'{"error":{"code":"service_busy"},"pad":"' + b"x" * 200_000 + b'"}'

    with pytest.raises(OcrClientError) as caught:
        await _client(_mock(lambda request: _resp(422, content=raw))).read(png_bytes())

    assert caught.value.code == "ocr_error"


# response validation


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({"x-ocr-protocol": "ocr-v2"}, "protocol_mismatch"),
        ({"x-ocr-protocol": ""}, "protocol_mismatch"),
        ({"x-ocr-identity": "short"}, "protocol_mismatch"),
        ({"x-ocr-identity": "D" * 64}, "protocol_mismatch"),
        ({"x-ocr-identity": "e" * 64}, "response_invalid"),
    ],
)
async def test_protocol_and_identity_headers_are_required(
    headers: dict[str, str], code: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _ok(**headers)

    with pytest.raises(OcrClientError) as caught:
        await _client(_mock(handler)).read(png_bytes())

    assert caught.value.code == code


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["x-ocr-protocol", "x-ocr-identity"])
async def test_a_missing_header_is_refused(missing: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        reply = _reply()
        headers = {"x-ocr-protocol": "ocr-v1", "x-ocr-identity": reply.identity_sha256}
        del headers[missing]
        return _resp(200, content=response_bytes(reply), headers=headers)

    with pytest.raises(OcrClientError) as caught:
        await _client(_mock(handler)).read(png_bytes())

    assert caught.value.code == "protocol_mismatch"


@pytest.mark.asyncio
async def test_an_oversize_response_is_refused_while_streaming_and_by_content_length() -> None:
    headers = {"x-ocr-protocol": "ocr-v1", "x-ocr-identity": IDENTITY}
    big = b" " * 5_000

    with pytest.raises(OcrClientError) as streamed:
        await _client(
            _mock(lambda request: _resp(200, content=big, headers=headers)),
            max_response_bytes=2_048,
        ).read(png_bytes())
    with pytest.raises(OcrClientError) as declared:
        await _client(
            _mock(
                lambda request: _resp(
                    200, content=b"{}", headers={**headers, "content-length": "999999"}
                )
            ),
            max_response_bytes=2_048,
        ).read(png_bytes())
    with pytest.raises(OcrClientError) as garbled:
        await _client(
            _mock(
                lambda request: _resp(
                    200, content=b"{}", headers={**headers, "content-length": "1e9"}
                )
            ),
            max_response_bytes=2_048,
        ).read(png_bytes())

    assert streamed.value.code == declared.value.code == garbled.value.code == "response_too_large"


def _body(reply: OcrResponse | None = None) -> dict[str, Any]:
    return json.loads(response_bytes(reply or _reply()))


def _mutated(mutate: Callable[[dict[str, Any]], None]) -> bytes:
    body = _body()
    mutate(body)
    return json.dumps(body).encode()


BAD_BODIES: dict[str, bytes] = {
    "empty": b"",
    "not_json": b"nope",
    "array": b"[]",
    "null": b"null",
    "non_utf8": b"\xff\xfe\x00",
    "nan": response_bytes(_reply()).replace(b'"malformed_rows":0', b'"malformed_rows":NaN'),
    "infinity": response_bytes(_reply()).replace(
        b'"malformed_rows":0', b'"malformed_rows":Infinity'
    ),
    "duplicate_key": response_bytes(_reply()).replace(
        b'"schema":"ocr-v1"', b'"schema":"ocr-v1","schema":"ocr-v1"'
    ),
    "deep": b"[" * (MAX_REQUEST_JSON_DEPTH + 50) + b"]" * (MAX_REQUEST_JSON_DEPTH + 50),
    "wrong_schema": _mutated(lambda b: b.update(schema="ocr-v2")),
    "extra_field": _mutated(lambda b: b.update(extra=1)),
    "no_results": _mutated(lambda b: b.update(results=[])),
    "two_results": _mutated(lambda b: b["results"].append(dict(b["results"][0], index=1))),
    "result_index_one": _mutated(lambda b: b["results"][0].update(index=1)),
    "string_complete": _mutated(lambda b: b["results"][0].update(complete="true")),
    "wrong_model": _mutated(lambda b: b.update(model="another-model")),
    "wrong_reader": _mutated(lambda b: b.update(reader="paddleocr_vl")),
    "wrong_body_identity": _mutated(lambda b: b.update(identity_sha256="e" * 64)),
    "negative_malformed_rows": _mutated(lambda b: b["results"][0].update(malformed_rows=-1)),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(BAD_BODIES))
async def test_malformed_or_foreign_response_bodies_are_refused(name: str) -> None:
    headers = {"x-ocr-protocol": "ocr-v1", "x-ocr-identity": IDENTITY}

    with pytest.raises(OcrClientError) as caught:
        await _client(
            _mock(lambda request: _resp(200, content=BAD_BODIES[name], headers=headers))
        ).read(png_bytes())

    assert caught.value.code == "response_invalid"


@pytest.mark.asyncio
async def test_an_incomplete_read_is_returned_faithfully_not_hidden() -> None:
    # Completeness is the judge's input (decision 348); the client must not turn it into text.
    base = _reply()
    cut = base.results[0].model_copy(update={"complete": False, "truncated": True})
    reply = base.model_copy(update={"results": (cut,)})

    got = await _client(_mock(lambda request: _ok(reply))).read(png_bytes())

    assert got.results[0].complete is False and got.results[0].truncated is True


# arguments, keys, redaction


@pytest.mark.parametrize("value", ["has space", "ünï", "a\nb", "Bearer x", "ab cd", "=x"])
def test_an_unusable_service_key_is_a_fixed_setup_error_that_never_echoes_it(value: str) -> None:
    with pytest.raises(OcrClientError) as caught:
        ocr_bearer_authorization(value)

    assert caught.value.code == "service_key_invalid" and value not in str(caught.value)


@pytest.mark.parametrize("value", ["", 7, None, b"bytes"])
def test_a_key_that_is_not_a_token_string_is_refused(value: object) -> None:
    with pytest.raises(OcrClientError) as caught:
        ocr_bearer_authorization(value)  # type: ignore[arg-type]

    assert caught.value.code == "service_key_invalid"


def test_a_usable_key_becomes_the_exact_bearer_value() -> None:
    assert ocr_bearer_authorization(KEY) == b"Bearer " + KEY.encode()


def test_the_client_validates_its_construction() -> None:
    with pytest.raises(TypeError):
        OcrReaderClient(
            object(),  # type: ignore[arg-type]
            authorization=b"Bearer x",
            ca_bundle=None,
        )
    for bad in (b"Basic x", "Bearer x", b""):
        with pytest.raises(ValueError):
            OcrReaderClient(
                _settings(),
                authorization=bad,  # type: ignore[arg-type]
                ca_bundle=None,
            )


def test_the_representations_never_show_the_key_or_the_endpoint() -> None:
    client = _client(_mock(lambda request: _ok()))
    reader = OcrTextReader(client)

    for text in (repr(client), str(client), repr(reader), str(reader)):
        assert KEY not in text and "127.0.0.1" not in text and ".secrets" not in text
    assert reader.reader_id == READER


def test_the_error_code_grammar_is_enforced() -> None:
    assert OcrClientError("Not A Code").code == "ocr_error"
    assert OcrClientError("service_busy").code == "service_busy"
    assert OcrClientError("").code == "ocr_error"


@pytest.mark.asyncio
async def test_a_tls_bundle_that_cannot_be_used_is_a_fixed_error_not_a_default_trust_store(
    tmp_path: Path,
) -> None:
    write_owned(tmp_path, ".cache/garbage.pem", b"not a certificate")
    client = OcrReaderClient(
        _settings(base_url="https://ocr.example.org:9443", allow_remote_endpoint=True),
        authorization=ocr_bearer_authorization(KEY),
        ca_bundle=tmp_path / ".cache" / "garbage.pem",
    )

    with pytest.raises(OcrClientError) as caught:
        await client.read(png_bytes())

    assert caught.value.code == "tls_configuration_invalid"


# concurrency


@pytest.mark.asyncio
async def test_concurrent_reads_use_independent_http_clients_and_overlap() -> None:
    active = {"now": 0, "peak": 0}

    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            active["now"] += 1
            active["peak"] = max(active["peak"], active["now"])
            await asyncio.sleep(0.05)
            active["now"] -= 1
            return _ok()

    client = _client(Slow())

    results = await asyncio.gather(*(client.read(png_bytes((n, 0, 0))) for n in range(6)))

    assert len(results) == 6 and active["peak"] >= 2


# the TextReader adapter and verify_text


def _text_readers(
    handlers: dict[str, Callable[[httpx.Request], httpx.Response]],
) -> list[OcrTextReader]:
    readers = []
    for reader_id, handler in handlers.items():
        readers.append(OcrTextReader(_client(_mock(handler), reader=reader_id)))
    return readers


def test_two_agreeing_readers_verify_the_text_through_the_blocking_adapter() -> None:
    readers = _text_readers(
        {
            "surya": lambda request: _ok(_reply("surya", text="PHỞ BÒ")),
            "paddleocr_vl": lambda request: _ok(_reply("paddleocr_vl", text="PHO BO")),
        }
    )

    result = verify_text(
        (TextExpectation("present", "Phở bò"),),
        png_bytes(),
        mode="lenient",
        min_agreeing_readers=2,
        readers=readers,
    )

    assert result.status == "matched" and result.verified, result
    assert TEXT_MATCHED in result.reason_codes


def test_a_refusing_reader_is_excluded_and_a_pass_needs_the_quorum() -> None:
    readers = _text_readers(
        {
            "surya": lambda request: _ok(_reply("surya", text="SALE")),
            "paddleocr_vl": lambda request: _resp(
                503, json={"error": {"code": "gpu_lease_unavailable"}}
            ),
        }
    )
    expectations = (TextExpectation("present", "SALE"),)

    needs_both = verify_text(
        expectations, png_bytes(), mode="strict", min_agreeing_readers=2, readers=readers
    )
    needs_one = verify_text(
        expectations, png_bytes(), mode="strict", min_agreeing_readers=1, readers=readers
    )

    assert needs_both.status == "unverified" and not needs_both.verified
    assert TEXT_QUORUM_NOT_MET in needs_both.reason_codes
    assert TEXT_READER_UNAVAILABLE in needs_both.reason_codes
    assert needs_one.status == "matched"
    assert {v.reader_id: v.outcome for v in needs_one.verdicts} == {
        "surya": "match",
        "paddleocr_vl": "excluded",
    }


def test_a_reader_with_a_forged_reply_is_excluded_not_trusted() -> None:
    # A service that answers with another model or reader must not be able to vote.
    readers = _text_readers(
        {
            "surya": lambda request: _ok(_reply("surya", model="another-model", text="SALE")),
            "paddleocr_vl": lambda request: _ok(_reply("surya", text="SALE")),
        }
    )

    result = verify_text(
        (TextExpectation("present", "SALE"),),
        png_bytes(),
        mode="strict",
        min_agreeing_readers=1,
        readers=readers,
    )

    assert result.status == "unverified"
    assert {v.outcome for v in result.verdicts} == {"excluded"}


def test_the_readers_are_asked_at_the_same_time() -> None:
    import threading

    barrier = threading.Barrier(2, timeout=10)

    def meeting(reader_id: str) -> Callable[[httpx.Request], httpx.Response]:
        def handler(request: httpx.Request) -> httpx.Response:
            barrier.wait()  # both requests must be in flight together, or this times out
            return _ok(_reply(reader_id, text="SALE"))

        return handler

    readers = _text_readers({"surya": meeting("surya"), "paddleocr_vl": meeting("paddleocr_vl")})

    result = verify_text(
        (TextExpectation("present", "SALE"),),
        png_bytes(),
        mode="strict",
        min_agreeing_readers=2,
        readers=readers,
    )

    assert result.status == "matched"


# the factory


def _resolved_with(tmp_path: Path, **block: object) -> ResolvedRuntimeSettings:
    base = load_runtime_settings("configs/dev.yaml", ROOT)
    verification = TextVerificationSettings.model_validate(text_verification_payload(**block))
    settings = base.settings.model_copy(update={"text_verification": verification})
    return dataclasses.replace(base, settings=settings, project_paths=ProjectPaths(tmp_path))


def test_no_text_verification_block_builds_no_reader() -> None:
    base = load_runtime_settings("configs/dev.yaml", ROOT)

    assert text_readers_from_settings(base) == ()


@pytest.mark.asyncio
async def test_the_factory_sends_each_readers_key_model_and_url(tmp_path: Path) -> None:
    resolved = _resolved_with(
        tmp_path,
        readers=[
            text_reader_payload(
                "surya",
                api_key_file=".secrets/a.key",
                model="model-a",
                base_url="http://127.0.0.1:9101",
            ),
            text_reader_payload(
                "paddleocr_vl",
                api_key_file=".secrets/b.key",
                model="model-b",
                base_url="http://127.0.0.1:9102",
            ),
        ],
    )
    asked: list[str] = []
    seen: list[httpx.Request] = []

    def read_service_key(path: str) -> str:
        asked.append(path)
        return "TEST_ONLY_" + path.rsplit("/", 1)[-1].replace(".", "_")

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        reader = "surya" if body["model"] == "model-a" else "paddleocr_vl"
        return _ok(_reply(reader, model=body["model"]))

    readers = text_readers_from_settings(
        resolved, read_service_key=read_service_key, transport=_mock(handler)
    )

    assert [reader.reader_id for reader in readers] == ["surya", "paddleocr_vl"]
    assert asked == [".secrets/a.key", ".secrets/b.key"]
    results = [await asyncio.to_thread(reader.read, png_bytes()) for reader in readers]
    assert [r.reader for r in results] == ["surya", "paddleocr_vl"]
    by_url = {str(r.url): r for r in seen}
    assert (
        by_url["http://127.0.0.1:9101/v1/ocr"].headers["authorization"] == "Bearer TEST_ONLY_a_key"
    )
    assert (
        by_url["http://127.0.0.1:9102/v1/ocr"].headers["authorization"] == "Bearer TEST_ONLY_b_key"
    )
    assert all("TEST_ONLY_a_key" not in repr(reader) for reader in readers)


def test_a_key_that_cannot_be_read_or_used_is_a_fixed_setup_error(tmp_path: Path) -> None:
    resolved = _resolved_with(tmp_path)

    def unreadable(path: str) -> str:
        raise SecretLoadError()

    with pytest.raises(OcrClientError) as missing:
        text_readers_from_settings(resolved, read_service_key=unreadable)
    assert missing.value.code == "service_key_unavailable"
    # The strict project loader, on a project that has no such key file.
    with pytest.raises(OcrClientError) as absent:
        text_readers_from_settings(resolved)
    assert absent.value.code == "service_key_unavailable"
    with pytest.raises(OcrClientError) as invalid:
        text_readers_from_settings(resolved, read_service_key=lambda path: "has space key")
    assert invalid.value.code == "service_key_invalid"
    assert "has space key" not in str(invalid.value)


def test_the_ca_bundle_is_resolved_inside_the_project_or_refused(tmp_path: Path) -> None:
    write_owned(tmp_path, ".cache/ocr-ca.pem", pem_certificate(new_authority("ocr test CA")))
    write_owned(tmp_path, ".cache/garbage.pem", b"not a certificate")

    def remote(bundle: str) -> list[object]:
        return [
            text_reader_payload(
                "surya",
                base_url="https://ocr.example.org:9443",
                allow_remote_endpoint=True,
                tls_ca_bundle_file=bundle,
            )
        ]

    good = text_readers_from_settings(
        _resolved_with(tmp_path, min_agreeing_readers=1, readers=remote("./.cache/ocr-ca.pem")),
        read_service_key=lambda path: "TEST_ONLY_factory_key",
    )
    assert good[0]._client._ca_bundle == (tmp_path / ".cache" / "ocr-ca.pem").resolve()
    for name in ("./.cache/garbage.pem", "./.cache/absent.pem"):
        with pytest.raises(OcrClientError) as caught:
            text_readers_from_settings(
                _resolved_with(tmp_path, min_agreeing_readers=1, readers=remote(name)),
                read_service_key=lambda path: "TEST_ONLY_factory_key",
            )
        assert caught.value.code == "tls_ca_bundle_unavailable"
    with pytest.raises(ValidationError):
        _resolved_with(tmp_path, min_agreeing_readers=1, readers=remote("../outside.pem"))


def test_a_reader_less_block_builds_no_reader(tmp_path: Path) -> None:
    resolved = _resolved_with(tmp_path, default_mode="off", min_agreeing_readers=None, readers=[])

    assert text_readers_from_settings(resolved, read_service_key=lambda path: KEY) == ()


def test_the_dispatch_identity_check_digests_the_ocr_service_info() -> None:
    from image_correction.endpoint_identity import ocr_identity_of

    info = {"schema": "ocr-v1", "reader": READER, "model": MODEL, "identity_sha256": IDENTITY}
    digest = ocr_identity_of(info)

    assert (
        digest
        == hashlib.sha256(
            json.dumps(
                {
                    "service": "ocr-v1",
                    "identity_sha256": IDENTITY,
                    "model": MODEL,
                    "reader": READER,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
    )
    assert ocr_identity_of({**info, "reader": "paddleocr_vl"}) != digest

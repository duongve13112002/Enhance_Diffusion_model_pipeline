"""``ocr-v1`` HTTP surface over a labelled fake backend: wire, bounds, signals, security."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from typing import Any

import httpx
import pytest

from image_correction import ocr_server
from image_correction.ocr_server import create_ocr_app
from image_correction.ocr_service import OcrService
from image_correction.ocr_settings import (
    OcrSettings,
    load_ocr_service_settings,
    require_ocr_service_settings,
)
from image_correction.ocr_supervisor import OcrSupervisor
from image_correction.ocr_vlm_reader import VlmReaderBackend
from image_correction.secrets import LoadedSecret
from image_correction.service_boundary import InboundSecurity, wrap_inbound_app
from image_correction.service_drain import DrainController
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication, parse_ready_reading
from tests.support.call_waits import wait_for_call
from tests.support.drain_checks import assert_draining_refusal, drain_finished
from tests.support.fake_ocr_backend import (
    ROOT,
    VLM,
    FakeBackend,
    paddle_answer,
    settings_for,
    surya_answer,
    until,
    uri,
    vlm_answer,
    with_api,
)

KEY = "TEST_ONLY_" * 8
SIGNALS = SignalContext(SignalPolicy(5, False, False), Replication(True, ()))


async def test_a_drained_ocr_service_finishes_held_work_then_closes_proven() -> None:
    """S2: the drain refuses new reads with Retry-After, waits for the held batch, closes."""
    settings = settings_for(VLM)
    backend = FakeBackend(settings, vlm_answer)
    backend.gate = asyncio.Event()
    service = OcrService(settings, backend)
    drain = DrainController(deadline_seconds=30)
    app = create_ocr_app(
        service, signals=SignalContext(SignalPolicy(5, False, False), Replication(True, ()), drain)
    )
    async with client(app) as http:
        held = asyncio.create_task(http.post("/v1/ocr", json=payload(settings, uri())))
        await until(lambda: backend.active == 1)
        assert (await http.post("/v1/drain")).status_code == 202
        assert_draining_refusal(await http.post("/v1/ocr", json=payload(settings, uri())), 5)
        assert (await http.get("/ready")).json()["reason"] == "service_draining"
        assert (await http.get("/health")).status_code == 200
        backend.gate.set()
        assert (await held).status_code == 200
        await drain_finished(drain)
    assert drain.state == "closed" and backend.stops == 1


def build(
    settings: OcrSettings | None = None,
    answer: Callable[[Any], Any] = vlm_answer,
    delay: float = 0.0,
) -> tuple[Any, OcrService, FakeBackend]:
    settings = settings or settings_for(VLM)
    backend = FakeBackend(settings, answer, delay=delay)
    service = OcrService(settings, backend)
    return create_ocr_app(service, signals=SIGNALS), service, backend


def client(app: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://ocr.test")


def payload(settings: OcrSettings, *images: str) -> dict[str, Any]:
    return {"model": settings.model, "images": list(images)}


@pytest.fixture
async def served() -> AsyncIterator[tuple[httpx.AsyncClient, OcrService, FakeBackend]]:
    app, service, backend = build()
    async with client(app) as http:
        yield http, service, backend
    await service.close()


# --- acceptance -------------------------------------------------------------------------


async def test_a_read_returns_the_ocr_v1_body_and_identity_headers(served: Any) -> None:
    http, service, _ = served
    response = await http.post("/v1/ocr", json=payload(service.settings, uri(64, 32), uri(32, 64)))
    assert response.status_code == 200
    body = response.json()
    assert body["schema"] == "ocr-v1" and body["reader"] == "vlm"
    assert body["model"] == service.settings.model
    assert body["identity_sha256"] == service.identity_sha256
    assert [r["index"] for r in body["results"]] == [0, 1]
    assert body["results"][0]["lines"][0]["text"] == "SALE"
    assert body["results"][0]["lines"][0]["box"] == [6.4, 3.2, 57.6, 28.8]
    assert response.headers["x-ocr-protocol"] == "ocr-v1"
    assert response.headers["x-ocr-identity"] == service.identity_sha256
    assert len(response.headers["x-request-id"]) == 32


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        (b"not json", 400, "invalid_request"),
        (b'{"model": "qwen35-2b"}', 400, "invalid_request"),
        (b'{"model": "qwen35-2b", "images": []}', 400, "invalid_request"),
        (b'{"model": "qwen35-2b", "images": ["x"], "extra": 1}', 400, "invalid_request"),
        (b'{"model": "other", "images": ["data:image/png;base64,AAAA"]}', 400, "invalid_request"),
        (b'{"model": "qwen35-2b", "model": "qwen35-2b", "images": ["x"]}', 400, "invalid_request"),
        (b'{"model": "qwen35-2b", "images": [[[[[1]]]]]}', 422, "json_depth_exceeded"),
        (b'{"model": "qwen35-2b", "images": ["http://x/y.png"]}', 400, "image_invalid"),
        (b'{"model": "qwen35-2b", "images": ["data:image/png;base64,AAAA"]}', 400, "image_invalid"),
    ],
)
async def test_a_bad_request_gets_the_fixed_error_body_only(
    served: Any, body: bytes, status: int, code: str
) -> None:
    http, _, backend = served
    response = await http.post("/v1/ocr", content=body)
    assert response.status_code == status
    assert response.json() == {"error": {"code": code}}
    assert backend.starts == 0


async def test_too_many_images_are_refused(served: Any) -> None:
    http, service, _ = served
    limit = service.settings.max_images_per_request
    response = await http.post("/v1/ocr", json=payload(service.settings, *([uri()] * (limit + 1))))
    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_request"


async def test_an_oversized_declared_body_is_refused_before_it_is_read() -> None:
    settings = with_api(settings_for(VLM), max_request_bytes=200)
    app, service, backend = build(settings)
    async with client(app) as http:
        response = await http.post("/v1/ocr", json=payload(settings, uri(64, 64)))
    assert response.status_code == 413 and response.json()["error"]["code"] == "request_too_large"
    assert backend.starts == 0
    await service.close()


async def test_an_oversized_streamed_body_is_refused_without_a_declared_length() -> None:
    settings = with_api(settings_for(VLM), max_request_bytes=200)
    app, service, _ = build(settings)

    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(10):
            yield b" " * 100

    async with client(app) as http:
        response = await http.post("/v1/ocr", content=chunks())
    assert response.status_code == 413 and response.json()["error"]["code"] == "request_too_large"
    await service.close()


async def test_the_request_byte_bound_is_exact_on_a_streamed_body() -> None:
    settings = with_api(settings_for(VLM), max_request_bytes=200)
    app, service, _ = build(settings)

    def spaces(total: int) -> AsyncIterator[bytes]:
        async def chunks() -> AsyncIterator[bytes]:
            for _ in range(total // 100):
                yield b" " * 100
            yield b" " * (total % 100)

        return chunks()

    async with client(app) as http:
        at_limit = await http.post("/v1/ocr", content=spaces(200))
        past_limit = await http.post("/v1/ocr", content=spaces(201))
    assert at_limit.json() == {"error": {"code": "invalid_request"}}
    assert past_limit.json() == {"error": {"code": "request_too_large"}}
    await service.close()


async def test_an_oversized_answer_is_a_clean_502() -> None:
    settings = with_api(settings_for(VLM), max_response_bytes=100)
    app, service, _ = build(settings)
    async with client(app) as http:
        response = await http.post("/v1/ocr", json=payload(settings, uri()))
    assert response.status_code == 502 and response.json()["error"]["code"] == "response_too_large"
    await service.close()


async def test_a_reader_failure_maps_to_its_status_without_detail() -> None:
    app, service, backend = build()
    backend.run_error = RuntimeError("secret upstream text")
    async with client(app) as http:
        response = await http.post("/v1/ocr", json=payload(service.settings, uri()))
    assert response.status_code == 502
    assert response.json() == {"error": {"code": "reader_failed"}}
    assert "secret" not in response.text
    await service.close()


async def test_the_request_deadline_is_a_504() -> None:
    settings = settings_for(VLM).model_copy(update={"request_timeout_seconds": 0.3})
    app, service, _ = build(settings, delay=1.0)
    async with client(app) as http:
        response = await http.post("/v1/ocr", json=payload(settings, uri()))
    assert response.status_code == 504 and response.json()["error"]["code"] == "request_timeout"
    await service.close()


async def test_a_client_that_leaves_before_sending_gets_nothing_and_frees_its_slot() -> None:
    app, service, backend = build()
    sent: list[Any] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/ocr",
        "headers": [],
        "query_string": b"",
        "http_version": "1.1",
        "scheme": "http",
        "server": ("ocr.test", 80),
    }
    await app(scope, receive, send)
    assert sent == [] and backend.starts == 0
    async with client(app) as http:
        assert (await http.get("/health")).status_code == 200
    await service.close()


# --- signals ----------------------------------------------------------------------------


async def test_health_ready_and_drain_signals(served: Any) -> None:
    http, service, _ = served
    assert (await http.get("/health")).json() == {
        "status": "ok",
        "service": "ocr",
        "protocol_version": "ocr-v1",
    }
    ready = await http.get("/ready")
    assert ready.status_code == 200 and ready.json()["ready"] is True
    assert ready.json()["queue_limit"] == service.settings.max_queue_depth
    service.begin_drain()
    drained = await http.get("/ready")
    assert drained.status_code == 503 and drained.json()["ready"] is False
    assert drained.json()["state"] == "draining" and drained.json()["accepting"] is False
    assert (await http.get("/health")).status_code == 200  # alive, only not ready
    refused = await http.post("/v1/ocr", json=payload(service.settings, uri()))
    assert refused.status_code == 503 and refused.json()["error"]["code"] == "service_closed"
    await service.close()
    closed = await http.get("/health")
    assert closed.status_code == 503 and closed.json() == {
        "status": "unavailable",
        "reason": "closed",
    }


async def test_health_names_a_stranded_reader_and_a_backend_that_gave_up() -> None:
    app, service, backend = build()
    async with client(app) as http:
        assert (await http.get("/health")).status_code == 200
        backend.stranded = 1
        stranded = await http.get("/health")
        assert stranded.status_code == 503
        assert stranded.json() == {"status": "unavailable", "reason": "cleanup_failed"}
        refused = await http.post("/v1/ocr", json=payload(service.settings, uri()))
        assert refused.status_code == 503 and refused.json()["error"]["code"] == "cleanup_failed"
        assert backend.starts == 0
        backend.stranded = 0
        backend.failure = "reader_failed"
        gave_up = await http.get("/health")
        assert gave_up.json() == {"status": "unavailable", "reason": "reader_failed"}
        assert (await http.get("/ready")).status_code == 503
        again = await http.post("/v1/ocr", json=payload(service.settings, uri()))
        assert again.status_code == 502 and again.json()["error"]["code"] == "reader_failed"
    await service.close()


async def test_a_failed_reader_start_makes_the_service_not_ready() -> None:
    from image_correction.ocr_contracts import OcrError

    app, service, backend = build()
    backend.start_error = OcrError("setup_refused")
    async with client(app) as http:
        failed = await http.post("/v1/ocr", json=payload(service.settings, uri()))
        assert failed.status_code == 503 and failed.json()["error"]["code"] == "setup_refused"
        assert (await http.get("/ready")).status_code == 503
        assert (await http.get("/health")).status_code == 503
    await service.close()


@pytest.mark.parametrize(
    ("name", "answer", "boxes", "polygon", "confidence"),
    [
        ("ocr", surya_answer, "supported", True, True),
        ("ocr-paddle-cpu", paddle_answer, "none", False, False),
        (VLM, vlm_answer, "unverified", False, False),
    ],
)
async def test_service_info_declares_the_reader_geometry_and_replicability(
    name: str, answer: Any, boxes: str, polygon: bool, confidence: bool
) -> None:
    settings = settings_for(name)
    app, service, _ = build(settings, answer)
    async with client(app) as http:
        info = (await http.get("/v1/service-info")).json()
    assert info["schema"] == "ocr-v1" and info["replicable"] is True
    assert info["reader"] == settings.reader and info["model"] == settings.model
    assert info["revision"] == settings.revision
    assert info["identity_sha256"] == settings.identity_digest()
    assert info["lines"] == {"boxes": boxes, "polygon": polygon, "confidence": confidence}
    assert info["coordinate_frame"] == "stored_pixels"
    assert info["limits"]["max_images_per_request"] == settings.max_images_per_request
    assert info["limits"]["allowed_image_media_types"] == list(settings.allowed_image_media_types)
    assert info["capacity"]["slots_total"] == settings.resources.worker_count
    assert info["lifecycle"]["backend"]["stranded_processes"] == 0
    await service.close()


async def test_service_info_follows_the_profile_values() -> None:
    settings = settings_for(
        "ocr-paddle-cpu", paddle__task="spotting", exif_orientation="apply", max_long_side=640
    )
    app, service, _ = build(settings, paddle_answer)
    async with client(app) as http:
        info = (await http.get("/v1/service-info")).json()
    assert info["task"] == "spotting" and info["lines"]["boxes"] == "unverified"
    assert info["lines"]["polygon"] is True
    assert info["coordinate_frame"] == "oriented_pixels"
    assert info["limits"]["max_long_side"] == 640
    assert info["licence_name"] == "Apache-2.0"
    await service.close()


async def test_saturation_is_visible_on_the_ready_route_and_a_full_service_answers_busy() -> None:
    settings = settings_for(VLM)
    app, service, backend = build(settings)
    backend.gate = asyncio.Event()
    limit = settings.api.max_concurrent_requests
    async with client(app) as http:
        held = [
            asyncio.create_task(http.post("/v1/ocr", json=payload(settings, uri())))
            for _ in range(limit)
        ]
        await until(lambda: service.capacity()["requests_active"] == limit and backend.active > 0)
        ready = await http.get("/ready")
        assert ready.status_code == 200 and ready.json()["saturated"] is True
        busy = await http.post("/v1/ocr", json=payload(settings, uri()))
        assert busy.status_code == 503 and busy.json()["error"]["code"] == "service_busy"
        backend.gate.set()
        assert all(r.status_code == 200 for r in await asyncio.gather(*held))
    await service.close()


async def test_ready_counts_a_request_whose_body_is_still_uploading() -> None:
    settings = with_api(settings_for(VLM), max_concurrent_requests=1)
    app, service, _ = build(settings)
    release = asyncio.Event()

    async def slow_body() -> AsyncIterator[bytes]:
        yield b'{"model": '
        await release.wait()
        yield json.dumps(settings.model).encode() + b', "images": ["x"]}'

    async with client(app) as http:
        upload = asyncio.create_task(http.post("/v1/ocr", content=slow_body()))
        await until(lambda: service.capacity()["requests_active"] == 1)
        ready = (await http.get("/ready")).json()
        assert ready["saturated"] is True and ready["requests_free"] == 0
        busy = await http.post("/v1/ocr", json=payload(settings, uri()))
        assert busy.status_code == 503 and busy.json()["error"]["code"] == "service_busy"
        release.set()
        assert (await upload).status_code == 400  # "x" is not an image
        await until(lambda: service.capacity()["requests_free"] == 1)
    await service.close()


async def test_the_lifespan_drains_and_stops_the_reader() -> None:
    app, service, backend = build()
    async with app.router.lifespan_context(app), client(app) as http:
        read = await http.post("/v1/ocr", json=payload(service.settings, uri()))
        assert read.status_code == 200
    assert service.state == "closed" and not backend.started and backend.active == 0


# --- inbound security -------------------------------------------------------------------


async def test_every_route_but_health_needs_the_inbound_key() -> None:
    app, service, _ = build()
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(KEY))
    guarded = wrap_inbound_app(app, security, bearer=True)
    async with client(guarded) as http:
        assert (await http.get("/health")).status_code == 200
        for method, path in (("GET", "/ready"), ("GET", "/v1/service-info"), ("POST", "/v1/ocr")):
            assert (await http.request(method, path)).status_code == 401
            wrong = await http.request(method, path, headers={"Authorization": "Bearer nope"})
            assert wrong.status_code == 401
        good = {"Authorization": f"Bearer {KEY}"}
        assert (await http.get("/ready", headers=good)).status_code == 200
        read = await http.post("/v1/ocr", json=payload(service.settings, uri()), headers=good)
        assert read.status_code == 200
    await service.close()


# --- composition and launcher -----------------------------------------------------------


@pytest.mark.parametrize("ready_public", [False, True])
async def test_the_composed_ocr_app_opens_ready_only_when_its_profile_says_so(
    monkeypatch: pytest.MonkeyPatch, ready_public: bool
) -> None:
    """S1 fix round 1 (F2): the key middleware's public set comes from the composed policy."""

    from image_correction.config import SignalsSettings

    monkeypatch.setattr(
        ocr_server,
        "load_inbound_security",
        lambda paths, **kwargs: InboundSecurity(tls_mode="none", api_key=LoadedSecret(KEY)),
    )
    base = resolved_for(VLM)
    signals = SignalsSettings(
        retry_after_seconds=5, metrics_enabled=False, ready_public=ready_public
    )
    resolved = replace(base, settings=base.settings.model_copy(update={"signals": signals}))
    settings = require_ocr_service_settings(resolved)
    app, service, _ = ocr_server.compose_ocr(resolved, FakeBackend(settings, vlm_answer))
    async with client(app) as http:
        assert (await http.get("/health")).status_code == 200
        anonymous = await http.get("/ready")
        assert anonymous.status_code == (200 if ready_public else 401)
        if ready_public:
            assert anonymous.json() == {"ready": True}
        assert (await http.get("/v1/service-info")).status_code == 401
        keyed = await http.get("/ready", headers={"Authorization": f"Bearer {KEY}"})
        assert keyed.status_code == 200
        # The keyed body is the capacity block, unless the profile made readiness public.
        assert ("requests_limit" in keyed.json()) is not ready_public
    await service.close()


def resolved_for(name: str, **changes: Any) -> Any:
    resolved = load_ocr_service_settings(ROOT / f"configs/services/{name}.example.yaml", ROOT)
    if not changes:
        return resolved
    settings = resolved.settings.model_copy(update={"ocr": settings_for(name, **changes)})
    return replace(resolved, settings=settings)


def test_the_backend_follows_the_reader_of_the_profile() -> None:
    vlm = resolved_for(VLM)
    assert isinstance(
        ocr_server.build_backend(vlm, require_ocr_service_settings(vlm)), VlmReaderBackend
    )
    surya = resolved_for("ocr")
    backend = ocr_server.build_backend(surya, require_ocr_service_settings(surya))
    assert isinstance(backend, OcrSupervisor) and not backend.started


async def test_compose_wires_the_service_the_app_and_the_boundary() -> None:
    resolved = resolved_for(VLM)
    settings = require_ocr_service_settings(resolved)
    backend = FakeBackend(settings)
    app, service, security = ocr_server.compose_ocr(resolved, backend)
    assert service.settings is settings and security.api_key is None
    async with client(app) as http:
        assert (await http.post("/v1/ocr", json=payload(settings, uri()))).status_code == 200
    await service.close()


def test_serve_hands_every_listener_value_of_the_profile_to_uvicorn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def run_listener(run: Any, app: Any, **kwargs: Any) -> None:
        captured.update(kwargs, run=run, app=app)

    monkeypatch.setattr(ocr_server, "run_listener", run_listener)
    base = settings_for(VLM)
    api = base.api.model_dump(mode="python")
    api.update(
        port=18097,
        server_backlog=32,
        keep_alive_timeout_seconds=3,
        server_graceful_shutdown_seconds=60,
        max_concurrent_requests=3,
        access_log_enabled=True,
        server_header_enabled=True,
    )
    resolved = resolved_for(VLM, api=api)
    ocr_server.serve(resolved)
    assert captured["host"] == "127.0.0.1" and captured["port"] == 18097
    assert captured["backlog"] == 32 and captured["timeout_keep_alive"] == 3
    assert captured["timeout_graceful_shutdown"] == 60
    assert "limit_concurrency" not in captured and captured["workers"] == 1
    assert captured["access_log"] is True and captured["server_header"] is True
    assert captured["proxy_headers"] is False and captured["ssl_certfile"] is None
    assert captured["reload"] is False and captured["ws"] == "none"


def test_signal_routes_answer_json_through_a_real_listener_under_idle_and_held_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from wp12_tls_material import loopback_server

    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        ocr_server, "run_listener", lambda run, app, **kwargs: captured.update(kwargs)
    )
    limit = 2
    base = settings_for(VLM)
    resolved = resolved_for(VLM, api={**base.api.model_dump(mode="python"), "port": 18098})
    ocr_server.serve(resolved)
    # The exact uvicorn values `serve` passes, minus those the test harness fixes itself.
    owned = {"host", "port", "workers", "reload", "factory", "ws"}
    kwargs = {key: value for key, value in captured.items() if key not in owned}
    kwargs["timeout_keep_alive"] = 60

    settings = with_api(base, max_concurrent_requests=limit)
    app, service, backend = build(settings)
    backend.gate = asyncio.Event()
    held: list[httpx.Response] = []
    # More open connections than any `cap + 1` connection guard would admit.
    idle = [httpx.Client(timeout=20) for _ in range(base.api.max_concurrent_requests + 3)]
    try:
        with loopback_server(app, **kwargs) as url:
            for connection in idle:  # each keeps its connection open after the answer
                assert connection.get(f"{url}/health").status_code == 200
            threads = [
                threading.Thread(
                    target=lambda: held.append(
                        httpx.post(f"{url}/v1/ocr", json=payload(settings, uri()), timeout=20)
                    )
                )
                for _ in range(limit)
            ]
            for thread in threads:
                thread.start()
            deadline = time.monotonic() + 10
            while service.capacity()["requests_active"] < limit and time.monotonic() < deadline:
                time.sleep(0.01)
            health = httpx.get(f"{url}/health")
            ready = httpx.get(f"{url}/ready")
            busy = httpx.post(f"{url}/v1/ocr", json=payload(settings, uri()))
            backend.gate.set()
            for thread in threads:
                thread.join(timeout=20)
    finally:
        for connection in idle:
            connection.close()
    assert health.status_code == 200 and health.json()["status"] == "ok"
    assert ready.status_code == 200 and ready.json()["saturated"] is True
    assert busy.status_code == 503 and busy.json() == {"error": {"code": "service_busy"}}
    assert [response.status_code for response in held] == [200] * limit


async def test_ocr_ready_is_the_shared_reading_and_keeps_its_own_limit_keys(served: Any) -> None:
    http, service, _ = served
    response = await http.get("/ready")
    reading = parse_ready_reading(response.status_code, response.json())
    assert reading is not None and reading.ready and reading.capacity.unit == "images"
    assert reading.capacity.retry_after_seconds == 5
    assert "images_per_request_limit" in response.json()
    info = (await http.get("/v1/service-info")).json()
    assert info["replicable"] is True
    assert info["signals"]["protocol"] == "service-signals/1"
    assert info["signals"]["capacity"]["requests_limit"] == service.capacity()["requests_limit"]


async def test_a_busy_ocr_service_refuses_with_retry_after_while_signals_answer() -> None:
    base = settings_for(VLM)
    limit = 2
    settings = with_api(base, max_concurrent_requests=limit)
    app, service, backend = build(settings)
    backend.gate = asyncio.Event()
    async with client(app) as http:
        held = [
            asyncio.create_task(http.post("/v1/ocr", json=payload(settings, uri())))
            for _ in range(limit)
        ]
        try:
            await wait_for_call(
                lambda: service.capacity()["requests_active"] >= limit,
                "held OCR requests were never admitted",
            )
            busy = await http.post("/v1/ocr", json=payload(settings, uri()))
            ready = await http.get("/ready")
            health = await http.get("/health")
        finally:
            backend.gate.set()
            responses = await asyncio.gather(*held)
            await service.close()
        assert [item.status_code for item in responses] == [200] * limit
    assert busy.status_code == 503 and busy.headers["retry-after"] == "5"
    assert ready.status_code == 200 and ready.json()["saturated"] is True
    assert health.status_code == 200


async def test_a_closed_ocr_service_is_not_ready() -> None:
    app, service, _ = build()
    await service.close()
    async with client(app) as http:
        ready = await http.get("/ready")
    assert ready.status_code == 503 and ready.json()["reason"] == "service_closed"
    # A closed service needs a restart: no advice to wait.
    assert "retry-after" not in ready.headers


def test_the_launcher_loads_the_profile_and_serves_it(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(ocr_server, "serve", seen.append)
    config = ROOT / "configs/services/ocr-vlm-8gb.example.yaml"
    assert ocr_server.main(["--config", str(config), "--project-root", str(ROOT)]) == 0
    assert require_ocr_service_settings(seen[0]).reader == "vlm"
    with pytest.raises(SystemExit):
        ocr_server.main(["--config", str(config)])


def test_the_example_response_body_is_json_with_an_ascii_wire(served: Any = None) -> None:
    from image_correction.ocr_contracts import OcrResponse, response_bytes

    body = response_bytes(
        OcrResponse.model_validate(
            {
                "schema": "ocr-v1",
                "model": "m",
                "reader": "vlm",
                "identity_sha256": "0" * 64,
                "results": (),
            }
        )
    )
    assert json.loads(body)["schema"] == "ocr-v1" and body.isascii()

"""ASGI wire and concurrency tests for the managed SAM 3 service boundary."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import struct
import tempfile
import threading
import time
import zlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image, ImageFile

import image_correction.sam3_service as service_module
from image_correction.concurrency import (
    ServiceBusyError,
    ServiceDeadlineError,
    WorkerStartupTimeoutError,
)
from image_correction.gpu_lease import (
    GPU_LEASE_CONFLICT_CODE,
    GPU_LEASE_CONFLICT_STATUS,
    GpuLeaseConflictError,
    GpuLeaseManager,
    GpuLeasePolicy,
    SlotGpuLeases,
)
from image_correction.sam3_adapter import Sam3AdapterError
from image_correction.sam3_client import (
    MultipartPart,
    MultipartResponse,
    Sam3ExternalClient,
)
from image_correction.sam3_contracts import (
    SamProvenance,
    SamQuery,
    SamQueryResult,
    SamRequest,
    SamResponse,
    SamWorkItem,
)
from image_correction.sam3_service import (
    Sam3ManagedService,
    Sam3ServiceConfig,
    create_sam3_app,
)
from tests.config_factories import make_sam3_external_client_config

AUTHORIZATION = "opaque-test-authorization"


def image_bytes() -> bytes:
    image = Image.new("RGB", (4, 3), "white")
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def request(index: int) -> SamRequest:
    data = image_bytes()
    return SamRequest(
        request_id=f"request-{index}",
        image_id=f"image-{index}",
        image_sha256=hashlib.sha256(data).hexdigest(),
        image_width=4,
        image_height=3,
        queries=(
            SamQuery(
                query_id=f"query-{index}",
                text="cup",
                max_candidates=32,
            ),
        ),
        timeout_seconds=2.0,
    )


PROVENANCE = SamProvenance(
    tf32={
        "requested_allow_tf32": False,
        "cuda_matmul_allow_tf32": False,
        "cudnn_allow_tf32": False,
        "cuda_matmul_fp32_tf32": False,
        "cpu_mkldnn_untouched": True,
    },
    model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
    transformers_version="5.17.0",
    device="cpu",
    dtype="float32",
)


def response(item: SamWorkItem) -> SamResponse:
    return SamResponse(
        request_id=item.request.request_id,
        image_id=item.request.image_id,
        results=tuple(
            SamQueryResult(query_id=query.query_id, status="not_detected")
            for query in item.request.queries
        ),
        provenance=PROVENANCE,
    )


class FakeAdapter:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.batches: list[tuple[str, ...]] = []
        self.unloads = 0
        self.loaded = False

    def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
        self.loaded = True
        self.batches.append(tuple(item.request.request_id for item in items))
        if self.fail:
            raise RuntimeError("private synthetic backend detail")
        return tuple(response(item) for item in items)

    def unload(self) -> None:
        self.unloads += 1
        self.loaded = False


def managed_service(adapter: FakeAdapter) -> Sam3ManagedService:
    return Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=1_000_000,
            max_request_body_bytes=1_100_000,
            max_queries_per_request=4,
            max_query_bytes=128,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0.05,
            request_deadline_seconds=2.0,
            worker_startup_timeout_seconds=2.0,
            max_image_pixels=16_777_216,
            shutdown_timeout_seconds=5.0,
        ),
        lambda _: adapter,
        provenance=PROVENANCE,
    )


def multipart(request_value: SamRequest) -> dict[str, tuple[str, bytes, str]]:
    return {
        "metadata": (
            "request.json",
            request_value.model_dump_json().encode("utf-8"),
            "application/json",
        ),
        "image": ("source.png", image_bytes(), "image/png"),
    }


@pytest.mark.asyncio
async def test_sam_depth_admission_maps_existing_422_without_backend() -> None:
    adapter = FakeAdapter()
    service = managed_service(adapter)
    app = create_sam3_app(service, authorization_value=AUTHORIZATION)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            files = multipart(request(1))
            files["metadata"] = ("request.json", b"[" * 33 + b"0" + b"]" * 33, "application/json")
            result = await client.post(
                "/v1/segment", files=files, headers={"Authorization": AUTHORIZATION}
            )
        assert result.status_code == 422
        assert result.json()["error"]["code"] == "invalid_request"
        assert adapter.batches == []
    finally:
        service.close()


def request_for_image(
    index: int,
    data: bytes,
    *,
    width: int,
    height: int,
) -> SamRequest:
    return SamRequest(
        request_id=f"request-{index}",
        image_id=f"image-{index}",
        image_sha256=hashlib.sha256(data).hexdigest(),
        image_width=width,
        image_height=height,
        queries=(
            SamQuery(
                query_id=f"query-{index}",
                text="cup",
                max_candidates=32,
            ),
        ),
        timeout_seconds=2.0,
    )


def multipart_image(
    request_value: SamRequest,
    data: bytes,
    *,
    content_type: str,
    filename: str,
) -> dict[str, tuple[str, bytes, str]]:
    return {
        "metadata": (
            "request.json",
            request_value.model_dump_json().encode("utf-8"),
            "application/json",
        ),
        "image": (filename, data, content_type),
    }


@pytest.mark.asyncio
async def test_service_info_auth_and_concurrent_endpoint_batching() -> None:
    adapter = FakeAdapter()
    service = managed_service(adapter)
    app = create_sam3_app(service, authorization_value=AUTHORIZATION)
    transport = httpx.ASGITransport(app=app)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://sam.example:443",
        ) as client:
            health = await client.get("/health")
            unauthorized = await client.get("/v1/service-info")
            info = await client.get(
                "/v1/service-info",
                headers={"Authorization": AUTHORIZATION},
            )
            first, second = await asyncio.gather(
                client.post(
                    "/v1/segment",
                    headers={"Authorization": AUTHORIZATION},
                    files=multipart(request(1)),
                ),
                client.post(
                    "/v1/segment",
                    headers={"Authorization": AUTHORIZATION},
                    files=multipart(request(2)),
                ),
            )
            after = await client.get(
                "/v1/service-info",
                headers={"Authorization": AUTHORIZATION},
            )

        assert health.status_code == 200
        assert health.json()["status"] == "alive"
        assert unauthorized.status_code == 401
        assert unauthorized.json()["error"]["code"] == "unauthorized"
        assert info.status_code == 200
        assert info.json()["status"] == "configured"
        assert info.json()["model_resident"] is False
        assert info.json()["protocol"]["segment_endpoint"] == "/v1/segment"
        assert info.json()["provenance"] == PROVENANCE.model_dump(mode="json")
        assert info.json()["capacity"]["max_concurrent_requests"] == 2
        assert first.status_code == second.status_code == 200
        assert {first.json()["request_id"], second.json()["request_id"]} == {
            "request-1",
            "request-2",
        }
        assert len(adapter.batches) == 1
        assert len(adapter.batches[0]) == 2
        assert after.json()["model_resident"] is False

    assert adapter.unloads == 1
    with pytest.raises(ServiceBusyError, match="closed"):
        service.segment(SamWorkItem(request=request(3), image_bytes=image_bytes()))


@pytest.mark.asyncio
async def test_duplicate_metadata_and_runtime_failure_are_redacted() -> None:
    adapter = FakeAdapter(fail=True)
    service = managed_service(adapter)
    app = create_sam3_app(service)
    transport = httpx.ASGITransport(app=app)
    valid = request(1).model_dump_json().encode("utf-8")
    duplicate = valid.replace(
        b'"schema_version":"0.1"',
        b'"schema_version":"0.1","schema_version":"0.1"',
        1,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="https://sam.example:443") as client,
    ):
        invalid = await client.post(
            "/v1/segment",
            files={
                "metadata": ("request.json", duplicate, "application/json"),
                "image": ("source.png", image_bytes(), "image/png"),
            },
        )
        failed = await client.post("/v1/segment", files=multipart(request(2)))

    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_request"
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "runtime_failed"
    assert "private synthetic" not in failed.text
    assert adapter.unloads == 1


class AsgiMultipartTransport:
    """Bridge the synchronous production client to an in-process ASGI service."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.closed = False

    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        files: Sequence[MultipartPart],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse:
        async def send() -> MultipartResponse:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="https://sam.example:443",
                timeout=timeout_seconds,
            ) as client:
                result = await client.post(url, headers=headers, files=list(files))
            assert len(result.content) <= max_response_bytes
            return MultipartResponse(
                status_code=result.status_code,
                content_type=result.headers.get("content-type", ""),
                body=result.content,
            )

        return asyncio.run(send())

    def close(self) -> None:
        self.closed = True


def test_external_client_interoperates_with_asgi_wire_contract() -> None:
    adapter = FakeAdapter()
    service = managed_service(adapter)
    app = create_sam3_app(service, authorization_value=AUTHORIZATION)
    bridge = AsgiMultipartTransport(app)
    client = Sam3ExternalClient(
        make_sam3_external_client_config(
            base_url="https://sam.example:443/v1",
            authorization_value=AUTHORIZATION,
            max_response_bytes=1_000_000,
        ),
        transport=bridge,
    )
    request_value = request(1)

    result = client.segment(SamWorkItem(request=request_value, image_bytes=image_bytes()))

    assert result.request_id == request_value.request_id
    assert result.provenance == PROVENANCE
    assert len(adapter.batches) == 1
    client.close()
    service.close()
    assert bridge.closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "expected_status", "expected_code"),
    [
        (ServiceBusyError("private"), 429, "overloaded"),
        (ServiceDeadlineError("private"), 504, "deadline_exceeded"),
        (Sam3AdapterError("setup_required", "private"), 503, "setup_required"),
        (Sam3AdapterError("out_of_memory", "private"), 507, "out_of_memory"),
        (GpuLeaseConflictError("private"), 503, "gpu_lease_conflict"),
    ],
)
async def test_endpoint_maps_operational_failures_without_private_details(
    failure: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    service = managed_service(FakeAdapter())

    def fail(_: SamWorkItem, *, timeout_seconds: float | None = None) -> SamResponse:
        assert timeout_seconds is not None
        raise failure

    service.segment = fail  # type: ignore[method-assign]
    app = create_sam3_app(service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://sam.example:443",
        ) as client,
    ):
        result = await client.post("/v1/segment", files=multipart(request(9)))

    assert result.status_code == expected_status
    assert result.json()["error"]["code"] == expected_code
    assert "private" not in result.text


@pytest.mark.asyncio
async def test_dedicated_gpu_conflict_is_a_documented_503_and_frees_the_slot(
    project_tmp: Path,
) -> None:
    """QA P3-5: a dedicated GPU held by another process is 503, never a 500."""

    policy = GpuLeasePolicy("dedicated", project_tmp / "gpu-leases", None)
    holder = GpuLeaseManager(policy).acquire((6,))
    adapter = FakeAdapter()
    service = managed_service(adapter)
    service.attach_gpu_leases(SlotGpuLeases(GpuLeaseManager(policy), {0: (6,), 1: (6,)}))
    app = create_sam3_app(service, authorization_value=AUTHORIZATION)
    headers = {"Authorization": AUTHORIZATION}
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="https://sam.example:443",
            ) as client,
        ):
            refused = await client.post("/v1/segment", headers=headers, files=multipart(request(1)))
            assert refused.status_code == GPU_LEASE_CONFLICT_STATUS == 503
            assert refused.json()["error"]["code"] == GPU_LEASE_CONFLICT_CODE
            assert adapter.batches == []
            holder.release()
            served = await client.post("/v1/segment", headers=headers, files=multipart(request(2)))
            assert served.status_code == 200, served.text
    finally:
        holder.release()
        service.close()


async def _raw_asgi_request(
    app: Any,
    *,
    headers: list[tuple[bytes, bytes]],
    chunks: list[bytes],
) -> tuple[int, int, bytes]:
    receive_calls = 0
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal receive_calls
        receive_calls += 1
        index = receive_calls - 1
        if index >= len(chunks):
            raise AssertionError("ASGI receive was consumed past the supplied body")
        return {
            "type": "http.request",
            "body": chunks[index],
            "more_body": index < len(chunks) - 1,
        }

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await app(_http_scope(headers), receive, send)
    status = next(message["status"] for message in sent if message["type"] == "http.response.start")
    body = b"".join(
        message.get("body", b"") for message in sent if message["type"] == "http.response.body"
    )
    return status, receive_calls, body


def _http_scope(headers: list[tuple[bytes, bytes]]) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": "/v1/segment",
        "raw_path": b"/v1/segment",
        "query_string": b"",
        "root_path": "",
        "server": ("sam.example", 443),
        "client": ("127.0.0.1", 50000),
        "headers": headers,
    }


@pytest.mark.asyncio
async def test_unauthorized_request_is_rejected_without_consuming_body() -> None:
    service = managed_service(FakeAdapter())
    app = create_sam3_app(service, authorization_value=AUTHORIZATION)
    status, receive_calls, body = await _raw_asgi_request(
        app,
        headers=[
            (b"content-type", b"multipart/form-data; boundary=safe-boundary"),
            (b"authorization", b"wrong"),
        ],
        chunks=[b"must-not-be-read"],
    )
    service.close()
    assert status == 401
    assert receive_calls == 0
    assert json.loads(body)["error"]["code"] == "unauthorized"


@pytest.mark.asyncio
async def test_oversized_content_length_is_rejected_without_consuming_body() -> None:
    service = managed_service(FakeAdapter())
    app = create_sam3_app(service)
    status, receive_calls, body = await _raw_asgi_request(
        app,
        headers=[
            (b"content-type", b"multipart/form-data; boundary=safe-boundary"),
            (b"content-length", str(service.config.max_request_body_bytes + 1).encode("ascii")),
        ],
        chunks=[b"must-not-be-read"],
    )
    service.close()
    assert status == 413
    assert receive_calls == 0
    assert json.loads(body)["error"]["code"] == "request_too_large"


@pytest.mark.asyncio
async def test_chunked_overflow_stops_receiving_at_total_bound() -> None:
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=256,
            max_request_body_bytes=512,
            max_queries_per_request=2,
            max_query_bytes=128,
            max_queue_size=2,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0.01,
            request_deadline_seconds=2.0,
            worker_startup_timeout_seconds=2.0,
            max_image_pixels=16_777_216,
            shutdown_timeout_seconds=5.0,
        ),
        lambda _: FakeAdapter(),
        provenance=PROVENANCE,
    )
    app = create_sam3_app(service)
    prefix = (
        b"--safe-boundary\r\n"
        b'Content-Disposition: form-data; name="metadata"; filename="request.json"\r\n'
        b"Content-Type: application/json\r\n\r\n"
    )
    status, receive_calls, body = await _raw_asgi_request(
        app,
        headers=[(b"content-type", b"multipart/form-data; boundary=safe-boundary")],
        chunks=[prefix + (b"x" * 250), b"y" * 200, b"must-not-be-read"],
    )
    service.close()
    assert status == 413
    assert receive_calls == 2
    assert json.loads(body)["error"]["code"] == "request_too_large"


@pytest.mark.asyncio
async def test_malformed_duplicate_and_unknown_parts_are_rejected() -> None:
    service = managed_service(FakeAdapter())
    app = create_sam3_app(service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
        ) as client,
    ):
        duplicate = await client.post(
            "/v1/segment",
            files=[
                ("metadata", ("request.json", request(1).model_dump_json(), "application/json")),
                ("metadata", ("request.json", request(1).model_dump_json(), "application/json")),
            ],
        )
        unknown = await client.post(
            "/v1/segment",
            files=[
                ("metadata", ("request.json", request(1).model_dump_json(), "application/json")),
                ("source", ("source.png", image_bytes(), "image/png")),
            ],
        )
        extra_header = await client.post(
            "/v1/segment",
            files=[
                (
                    "metadata",
                    (
                        "request.json",
                        request(1).model_dump_json(),
                        "application/json",
                        {"X-Untrusted": "value"},
                    ),
                ),
                ("image", ("source.png", image_bytes(), "image/png")),
            ],
        )
        wrong_media = await client.post(
            "/v1/segment",
            content=b"{}",
            headers={"Content-Type": "application/json"},
        )

    assert duplicate.status_code == 422
    assert unknown.status_code == 422
    assert wrong_media.status_code == 415
    assert extra_header.status_code == 422
    assert duplicate.json()["error"]["code"] == "invalid_request"
    assert unknown.json()["error"]["code"] == "invalid_request"
    assert wrong_media.json()["error"]["code"] == "invalid_media_type"

    malformed_service = managed_service(FakeAdapter())
    malformed_app = create_sam3_app(malformed_service)
    malformed_status, _, malformed_body = await _raw_asgi_request(
        malformed_app,
        headers=[(b"content-type", b"multipart/form-data; boundary=safe-boundary")],
        chunks=[b"--safe-boundary\r\nContent-Disposition: broken\r\n"],
    )
    malformed_service.close()
    assert malformed_status == 422
    assert json.loads(malformed_body)["error"]["code"] == "invalid_request"


@pytest.mark.asyncio
async def test_valid_multipart_never_uses_spooled_temporary_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reject_spool(*_: object, **__: object) -> object:
        raise AssertionError("multipart parser attempted to spool a file")

    monkeypatch.setattr(tempfile, "SpooledTemporaryFile", reject_spool)
    service = managed_service(FakeAdapter())
    app = create_sam3_app(service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
        ) as client,
    ):
        result = await client.post("/v1/segment", files=multipart(request(7)))
    assert result.status_code == 200


@pytest.mark.asyncio
async def test_exif_orientation_is_validated_without_loading_or_copying_pixels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exif = Image.Exif()
    exif[274] = 6
    with io.BytesIO() as output:
        Image.new("RGB", (4, 3), "white").save(output, format="JPEG", exif=exif)
        data = output.getvalue()
    request_value = request_for_image(20, data, width=3, height=4)

    def reject_pixels(*_: object, **__: object) -> object:
        raise AssertionError("API parent attempted to load or copy image pixels")

    monkeypatch.setattr(Image.Image, "load", reject_pixels)
    monkeypatch.setattr(Image.Image, "copy", reject_pixels)
    monkeypatch.setattr(Image.Image, "transpose", reject_pixels)
    monkeypatch.setattr(ImageFile.ImageFile, "load", reject_pixels)
    service = managed_service(FakeAdapter())
    app = create_sam3_app(service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
        ) as client,
    ):
        result = await client.post(
            "/v1/segment",
            files=multipart_image(
                request_value,
                data,
                content_type="image/jpeg",
                filename="source.jpg",
            ),
        )
    assert result.status_code == 200


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    checksum = zlib.crc32(kind)
    checksum = zlib.crc32(payload, checksum)
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", checksum)


@pytest.mark.asyncio
async def test_large_compressed_canvas_is_rejected_from_header_without_pixel_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dimensions = 5_000
    data = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", dimensions, dimensions, 8, 2, 0, 0, 0),
        )
        + _png_chunk(b"IDAT", zlib.compress(b""))
        + _png_chunk(b"IEND", b"")
    )
    request_value = request_for_image(
        21,
        data,
        width=dimensions,
        height=dimensions,
    )

    def reject_load(*_: object, **__: object) -> object:
        raise AssertionError("API parent attempted to decompress oversized pixels")

    monkeypatch.setattr(ImageFile.ImageFile, "load", reject_load)
    service = managed_service(FakeAdapter())
    app = create_sam3_app(service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
        ) as client,
    ):
        result = await client.post(
            "/v1/segment",
            files=multipart_image(
                request_value,
                data,
                content_type="image/png",
                filename="source.png",
            ),
        )
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "invalid_request"


@pytest.mark.asyncio
async def test_malformed_exif_is_rejected_without_pixel_decode() -> None:
    with io.BytesIO() as output:
        Image.new("RGB", (4, 3), "white").save(output, format="JPEG")
        jpeg = output.getvalue()
    malformed = b"Exif\x00\x00invalid"
    app1 = b"\xff\xe1" + (len(malformed) + 2).to_bytes(2, "big") + malformed
    data = jpeg[:2] + app1 + jpeg[2:]
    request_value = request_for_image(22, data, width=4, height=3)
    service = managed_service(FakeAdapter())
    app = create_sam3_app(service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
        ) as client,
    ):
        result = await client.post(
            "/v1/segment",
            files=multipart_image(
                request_value,
                data,
                content_type="image/jpeg",
                filename="source.jpg",
            ),
        )
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "invalid_request"


@pytest.mark.asyncio
async def test_header_validation_does_not_block_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = service_module._validate_wire_image
    entered = threading.Event()

    def slow_header_validation(*args: Any, **kwargs: Any) -> None:
        entered.set()
        time.sleep(0.2)
        original(*args, **kwargs)

    monkeypatch.setattr(service_module, "_validate_wire_image", slow_header_validation)
    service = _single_admission_service(FakeAdapter(), 0.5)
    app = create_sam3_app(service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
        ) as client,
    ):
        started = time.monotonic()
        pending = asyncio.create_task(client.post("/v1/segment", files=multipart(request(23))))
        while not entered.is_set():
            await asyncio.sleep(0)
        event_loop_delay = time.monotonic() - started
        result = await pending
    assert event_loop_delay < 0.1
    assert result.status_code == 200


# Test-only hang bound for awaiting a test's own task. It is not the deadline under test,
# which is the service's request_deadline_seconds, asserted through the response status.
# The earlier 0.2-1.0 s bounds expired on a loaded Windows CI runner (run 37479964155).
_HANG_BOUND_SECONDS = 30.0


def _single_admission_service(adapter: FakeAdapter, deadline: float) -> Sam3ManagedService:
    return Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=1_000_000,
            max_request_body_bytes=1_100_000,
            max_queries_per_request=4,
            max_query_bytes=128,
            max_queue_size=2,
            max_batch_size=1,
            max_concurrent_requests=1,
            batch_window_seconds=0.01,
            request_deadline_seconds=deadline,
            # Negligible startup share: the endpoint budget (startup + inference) ~= deadline.
            worker_startup_timeout_seconds=0.001,
            max_image_pixels=16_777_216,
            shutdown_timeout_seconds=5.0,
        ),
        lambda _: adapter,
        provenance=PROVENANCE,
    )


@pytest.mark.asyncio
async def test_simultaneous_slow_upload_is_backpressured_and_slot_is_released() -> None:
    service = _single_admission_service(FakeAdapter(), 0.5)
    app = create_sam3_app(service)
    entered = asyncio.Event()
    release = asyncio.Event()
    first_messages: list[dict[str, Any]] = []

    async def stalled_receive() -> dict[str, Any]:
        entered.set()
        await release.wait()
        return {"type": "http.request", "body": b"incomplete", "more_body": False}

    async def first_send(message: dict[str, Any]) -> None:
        first_messages.append(message)

    first = asyncio.create_task(
        app(
            _http_scope([(b"content-type", b"multipart/form-data; boundary=safe-boundary")]),
            stalled_receive,
            first_send,
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=_HANG_BOUND_SECONDS)
    second_status, second_reads, second_body = await _raw_asgi_request(
        app,
        headers=[(b"content-type", b"multipart/form-data; boundary=safe-boundary")],
        chunks=[b"must-not-be-read"],
    )
    assert second_status == 429
    assert second_reads == 0
    assert json.loads(second_body)["error"]["code"] == "overloaded"

    release.set()
    await asyncio.wait_for(first, timeout=_HANG_BOUND_SECONDS)
    assert any(message.get("status") == 422 for message in first_messages)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
    ) as client:
        recovered = await client.post("/v1/segment", files=multipart(request(8)))
    service.close()
    assert recovered.status_code == 200


@pytest.mark.asyncio
async def test_stalled_upload_times_out_and_does_not_leak_admission() -> None:
    service = _single_admission_service(FakeAdapter(), 0.5)
    app = create_sam3_app(service)
    receive_calls = 0
    messages: list[dict[str, Any]] = []
    never = asyncio.Event()

    async def stalled_receive() -> dict[str, Any]:
        nonlocal receive_calls
        receive_calls += 1
        await never.wait()
        raise AssertionError("unreachable")

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    await asyncio.wait_for(
        app(
            _http_scope([(b"content-type", b"multipart/form-data; boundary=safe-boundary")]),
            stalled_receive,
            send,
        ),
        timeout=_HANG_BOUND_SECONDS,
    )
    status = next(
        message["status"] for message in messages if message["type"] == "http.response.start"
    )
    assert status == 504
    assert receive_calls == 1
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
    ) as client:
        recovered = await client.post("/v1/segment", files=multipart(request(10)))
    service.close()
    assert recovered.status_code == 200, recovered.text


@pytest.mark.asyncio
async def test_disconnect_releases_upload_admission() -> None:
    service = _single_admission_service(FakeAdapter(), 0.5)
    app = create_sam3_app(service)
    messages: list[dict[str, Any]] = []

    async def disconnect() -> dict[str, Any]:
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    await app(
        _http_scope([(b"content-type", b"multipart/form-data; boundary=safe-boundary")]),
        disconnect,
        send,
    )
    status = next(
        message["status"] for message in messages if message["type"] == "http.response.start"
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
    ) as client:
        recovered = await client.post("/v1/segment", files=multipart(request(12)))
    service.close()
    assert status == 422
    assert recovered.status_code == 200


@pytest.mark.asyncio
async def test_rounding_above_the_endpoint_budget_is_clamped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A coarse clock with a large value can round the remaining time past the budget."""

    service = _single_admission_service(FakeAdapter(), 0.5)
    budget = service.config.end_to_end_deadline_seconds
    observed: list[float | None] = []
    segment = service.segment

    def capture(item: SamWorkItem, *, timeout_seconds: float | None = None) -> SamResponse:
        observed.append(timeout_seconds)
        return segment(item, timeout_seconds=timeout_seconds)

    monkeypatch.setattr(service, "segment", capture)
    # Simulate the Windows case: started_at == now, and (now + budget) - now > budget.
    monkeypatch.setattr(service_module, "_remaining_seconds", lambda _deadline: budget + 1e-12)
    app = create_sam3_app(service)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
    ) as client:
        response = await client.post("/v1/segment", files=multipart(request(13)))
    service.close()
    assert response.status_code == 200, response.text
    assert observed == [budget]


@pytest.mark.asyncio
async def test_inference_receives_only_remaining_endpoint_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _single_admission_service(FakeAdapter(), 0.5)
    observed: list[float] = []

    async def delayed_upload(
        _: Any,
        __: Sam3ServiceConfig,
    ) -> tuple[bytes, bytes, str]:
        await asyncio.sleep(0.1)
        request_value = request(11).model_copy(update={"timeout_seconds": 0.25})
        return (
            request_value.model_dump_json().encode("utf-8"),
            image_bytes(),
            "image/png",
        )

    def capture(
        item: SamWorkItem,
        *,
        timeout_seconds: float | None = None,
    ) -> SamResponse:
        assert timeout_seconds is not None
        observed.append(timeout_seconds)
        return response(item)

    service.segment = capture  # type: ignore[method-assign]
    monkeypatch.setattr(service_module, "_read_multipart_request", delayed_upload)
    app = create_sam3_app(service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
        ) as client,
    ):
        result = await client.post("/v1/segment", files=multipart(request(11)))
    assert result.status_code == 200
    assert len(observed) == 1
    assert 0 < observed[0] < 0.2


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (WorkerStartupTimeoutError("test-owned cold start"), "startup_timed_out"),
        (ServiceDeadlineError("test-owned inference deadline"), "deadline_exceeded"),
    ],
)
@pytest.mark.asyncio
async def test_endpoint_reports_worker_startup_timeout_separately(
    error: ServiceDeadlineError, code: str
) -> None:
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=1_000_000,
            max_request_body_bytes=1_100_000,
            max_queries_per_request=4,
            max_query_bytes=128,
            max_queue_size=2,
            max_batch_size=1,
            max_concurrent_requests=1,
            batch_window_seconds=0.01,
            request_deadline_seconds=3.0,
            worker_startup_timeout_seconds=4.0,
            max_image_pixels=16_777_216,
            shutdown_timeout_seconds=5.0,
        ),
        lambda _: FakeAdapter(),
        provenance=PROVENANCE,
    )
    observed: list[float] = []

    def failing_segment(item: SamWorkItem, *, timeout_seconds: float | None = None) -> SamResponse:
        assert timeout_seconds is not None
        observed.append(timeout_seconds)
        raise error

    service.segment = failing_segment  # type: ignore[method-assign]
    app = create_sam3_app(service)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
    ) as client:
        # The caller's own request budget exceeds the service's end-to-end budget.
        slow_caller = request(14).model_copy(update={"timeout_seconds": 10.0})
        result = await client.post("/v1/segment", files=multipart(slow_caller))
    service.close()
    assert result.status_code == 504
    assert result.json()["error"]["code"] == code
    # The endpoint budget covers startup plus inference.
    assert 3.0 < observed[0] <= 7.0


@pytest.mark.asyncio
async def test_endpoint_deadline_bounds_inference_wait() -> None:
    service = _single_admission_service(FakeAdapter(), 0.1)
    finished = threading.Event()

    def slow_inference(
        item: SamWorkItem,
        *,
        timeout_seconds: float | None = None,
    ) -> SamResponse:
        assert timeout_seconds is not None
        time.sleep(0.4)
        finished.set()
        return response(item)

    service.segment = slow_inference  # type: ignore[method-assign]
    app = create_sam3_app(service)
    started_at = time.monotonic()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://sam.example:443"
    ) as client:
        result = await client.post("/v1/segment", files=multipart(request(13)))
    elapsed = time.monotonic() - started_at
    await asyncio.wait_for(asyncio.to_thread(finished.wait), timeout=_HANG_BOUND_SECONDS)
    service.close()
    assert result.status_code == 504
    assert result.json()["error"]["code"] == "deadline_exceeded"
    assert elapsed < 0.3

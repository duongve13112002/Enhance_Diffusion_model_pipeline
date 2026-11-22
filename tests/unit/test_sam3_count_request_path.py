"""CPU proof that the runner's SAM count request crosses every real boundary (R-255).

The live R3 SAM run failed every call with HTTP 500 because the worker child imported
another source tree whose contract refused ``0.2``. This test pins the request itself:
what ``count_on_image`` builds goes through the external client, the server's multipart
and metadata parsing, the managed service's validation, the worker IPC frame and the
child's ``parse_batch``, and the adapter (fake runtime, labelled double), and comes back
as a typed count. The process boundary itself is ``test_sam3_process``'s.
"""

from __future__ import annotations

import hashlib
import io
import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import torch
from PIL import Image
from starlette.testclient import TestClient

from image_correction.correction_composition import adapt_external_sam_executor
from image_correction.sam3_adapter import Sam3Adapter, Sam3AdapterConfig, Sam3AdapterError
from image_correction.sam3_client import (
    MultipartResponse,
    Sam3ExternalClient,
    Sam3ExternalClientConfig,
)
from image_correction.sam3_contracts import (
    SamProvenance,
    SamRequest,
    SamResponse,
    SamThresholds,
    SamWorkItem,
)
from image_correction.sam3_service import Sam3ManagedService, Sam3ServiceConfig, create_sam3_app
from image_correction.sam3_worker_protocol import (
    batch_payload,
    encode_frame,
    parse_batch,
    read_frame,
)
from image_correction.sam_count_route import SamCountIdentity, count_on_image
from tests.support.precision import configured_cudnn
from tests.unit.test_sam3_adapter import FakeModel, FakeProcessor, mask

# Test-only: the live profile's bounds (r3-count-sam-run): max_count 127 asks for 128
# candidates, 16 queries per request, batches of 2.
MAX_COUNT = 127
FRAME_LIMIT = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 1_000_000


@pytest.fixture(autouse=True)
def explicit_cudnn_test_baseline() -> Any:
    """Test-only legacy baseline, as in test_sam3_adapter."""

    with configured_cudnn(torch, False):
        yield


def png(width: int = 6, height: int = 4) -> bytes:
    with io.BytesIO() as output:
        Image.new("RGB", (width, height), "white").save(output, format="PNG")
        return output.getvalue()


def processor() -> FakeProcessor:
    """Two detections for the first concept, none for the second."""

    return FakeProcessor(
        [
            {
                "scores": torch.tensor([0.9, 0.8]),
                "boxes": torch.tensor([[0.0, 0.0, 2.0, 2.0], [3.0, 0.0, 6.0, 2.0]]),
                "masks": torch.stack((mask((0, 0, 2, 2)), mask((3, 0, 6, 2)))),
            },
            {
                "scores": torch.empty((0,)),
                "boxes": torch.empty((0, 4)),
                "masks": torch.empty((0, 4, 6), dtype=torch.bool),
            },
        ]
    )


def sam_adapter(snapshot: Path) -> Sam3Adapter:
    return Sam3Adapter(
        Sam3AdapterConfig(
            allow_tf32=False,
            instance_threshold=0.5,
            mask_threshold=0.5,
            snapshot_path=snapshot,
            device="cpu",
            dtype="float32",
            attention_backend="eager",
            max_response_bytes=4 * 1024 * 1024,
            ram_budget_bytes=4 << 30,
        ),
        runtime_loader=lambda _: (processor(), FakeModel(), torch),
    )


class WorkerFrameAdapter:
    """The managed worker's IPC in process: the parent's batch frame, parsed as the child
    parses it, then the adapter."""

    def __init__(self, adapter: Sam3Adapter | None = None, failure: Exception | None = None):
        self.adapter = adapter
        self.failure = failure
        self.parsed: list[SamWorkItem] = []

    def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
        frame = encode_frame(batch_payload(tuple(items), 1), FRAME_LIMIT)
        parsed = parse_batch(read_frame(io.BytesIO(frame), FRAME_LIMIT), 1, MAX_IMAGE_BYTES)
        self.parsed.extend(parsed)
        if self.failure is not None:
            raise self.failure
        assert self.adapter is not None
        return self.adapter.process_batch(parsed)

    def unload(self) -> None:
        if self.adapter is not None:
            self.adapter.unload()


class AppTransport:
    """The client's multipart seam, served by the ASGI app in process."""

    def __init__(self, app: Any) -> None:
        self.client = TestClient(app)
        self.statuses: list[int] = []

    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        files: Sequence[Any],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse:
        response = self.client.post(url, headers=dict(headers), files=list(files))
        self.statuses.append(response.status_code)
        return MultipartResponse(
            status_code=response.status_code,
            content_type=response.headers.get("content-type", ""),
            body=response.content,
        )

    def close(self) -> None:
        self.client.close()


def service_config() -> Sam3ServiceConfig:
    return Sam3ServiceConfig(
        max_image_bytes=MAX_IMAGE_BYTES,
        max_request_body_bytes=MAX_IMAGE_BYTES + 100_000,
        max_queries_per_request=16,
        max_query_bytes=512,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0.01,
        request_deadline_seconds=5.0,
        worker_startup_timeout_seconds=5.0,
        max_image_pixels=16_777_216,
        shutdown_timeout_seconds=5.0,
    )


def client(transport: AppTransport) -> Sam3ExternalClient:
    return Sam3ExternalClient(
        Sam3ExternalClientConfig(
            base_url="http://127.0.0.1:8000/v1",
            authorization_value=None,
            timeout_seconds=5.0,
            max_image_bytes=MAX_IMAGE_BYTES,
            max_image_pixels=1_000_000,
            max_request_body_bytes=MAX_IMAGE_BYTES + 100_000,
            max_response_bytes=4 * 1024 * 1024,
            allow_loopback_http=True,
        ),
        transport=transport,
    )


def count(executor: Any, identity: SamCountIdentity, data: bytes) -> Any:
    return count_on_image(
        executor=executor,
        identity=identity,
        request_id="count-1",
        image_id="image-1",
        image_sha256=hashlib.sha256(data).hexdigest(),
        image_bytes=data,
        width=6,
        height=4,
        phrases=("red cup", "plate"),
        timeout_seconds=4.0,
    )


def runner_request(data: bytes) -> SamRequest:
    """The request ``count_on_image`` builds (any identity: it does not shape the request)."""

    captured: list[SamWorkItem] = []

    class Capture:
        def segment(self, work_item: SamWorkItem, *, timeout_seconds: float) -> SamResponse:
            captured.append(work_item)
            raise RuntimeError("captured")

    placeholder = SamCountIdentity(
        provenance=SamProvenance(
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
        ),
        thresholds=SamThresholds(instance_threshold=0.5, mask_threshold=0.5),
        max_count=MAX_COUNT,
    )
    records = count(Capture(), placeholder, data)
    assert len(captured) == 1 and {item.status for item in records} == {"sam_failed"}
    return captured[0].request


def adapter_identity(snapshot: Path, data: bytes) -> SamCountIdentity:
    """The provenance and thresholds this adapter reports, as a qualified identity."""

    response = sam_adapter(snapshot).process_batch((SamWorkItem(runner_request(data), data),))[0]
    assert response.thresholds is not None
    return SamCountIdentity(
        provenance=response.provenance, thresholds=response.thresholds, max_count=MAX_COUNT
    )


def test_runner_count_request_crosses_client_server_worker_frame_and_adapter(
    project_tmp: Path,
) -> None:
    data = png()
    request = runner_request(data)
    # The live run's request: contract 0.2, max_count + 1 candidates, every concept.
    assert request.schema_version == "0.2"
    assert [query.max_candidates for query in request.queries] == [MAX_COUNT + 1] * 2
    assert [query.text for query in request.queries] == ["red cup", "plate"]
    identity = adapter_identity(project_tmp, data)
    worker = WorkerFrameAdapter(sam_adapter(project_tmp))
    service = Sam3ManagedService(service_config(), lambda _: worker)
    transport = AppTransport(create_sam3_app(service, provenance=identity.provenance))
    try:
        records = count(adapt_external_sam_executor(client(transport).segment), identity, data)
    finally:
        transport.close()
        service.close()
    assert transport.statuses == [200]
    assert [item.request for item in worker.parsed] == [request]
    assert [(item.phrase, item.status, item.count) for item in records] == [
        ("red cup", "counted", 2),
        ("plate", "not_detected", 0),
    ]


def test_worker_failure_is_logged_by_name_without_payload(
    project_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A worker failure is still HTTP 500 ``runtime_failed`` (a ``sam_failed`` count), and
    the server log names the worker's diagnostic, never the request."""

    data = png()
    identity = adapter_identity(project_tmp, data)
    failure = Sam3AdapterError(
        "runtime_failed", "SAM 3 compute worker failed.", diagnostic="WorkerProtocolError<-X"
    )
    worker = WorkerFrameAdapter(failure=failure)
    service = Sam3ManagedService(service_config(), lambda _: worker)
    transport = AppTransport(create_sam3_app(service, provenance=identity.provenance))
    try:
        with caplog.at_level(logging.WARNING, logger="image_correction.sam3_service"):
            records = count(adapt_external_sam_executor(client(transport).segment), identity, data)
    finally:
        transport.close()
        service.close()
    assert transport.statuses == [500]
    assert {item.status for item in records} == {"sam_failed"}
    messages = [item.getMessage() for item in caplog.records]
    assert messages == [
        "sam3_segment_failed code=runtime_failed error=Sam3AdapterError:runtime_failed"
        " worker=WorkerProtocolError<-X"
    ]
    assert "red cup" not in messages[0] and "count-1" not in messages[0]

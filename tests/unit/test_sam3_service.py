"""CPU lifecycle and batching tests for the managed SAM 3 service."""

from __future__ import annotations

import hashlib
import io
import threading
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from PIL import Image

import image_correction.sam3_service as service_module
from image_correction.config import resolve_runtime_settings
from image_correction.sam3_artifacts import Sam3ArtifactError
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
    sam3_service_from_settings,
)
from tests.config_factories import (
    make_runtime_settings,
    managed_segmentation_settings,
    verification_settings,
)


def work_item(index: int) -> SamWorkItem:
    image = Image.new("RGB", (3, 2), "white")
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        data = output.getvalue()
    return SamWorkItem(
        request=SamRequest(
            request_id=f"request-{index}",
            image_id=f"image-{index}",
            image_sha256=hashlib.sha256(data).hexdigest(),
            image_width=3,
            image_height=2,
            queries=(SamQuery(query_id=f"query-{index}", text="cup"),),
            timeout_seconds=2.0,
        ),
        image_bytes=data,
    )


def response(item: SamWorkItem) -> SamResponse:
    return SamResponse(
        request_id=item.request.request_id,
        image_id=item.request.image_id,
        results=(
            SamQueryResult(
                query_id=item.request.queries[0].query_id,
                status="not_detected",
            ),
        ),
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
            raise RuntimeError("synthetic failure")
        return tuple(response(item) for item in items)

    def unload(self) -> None:
        self.unloads += 1
        self.loaded = False


def config() -> Sam3ServiceConfig:
    return Sam3ServiceConfig(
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
    )


def test_compatible_concurrent_requests_share_batch_then_unload() -> None:
    created: list[FakeAdapter] = []

    def factory(_: int) -> FakeAdapter:
        adapter = FakeAdapter()
        created.append(adapter)
        return adapter

    service = Sam3ManagedService(config(), factory)
    barrier = threading.Barrier(3)
    results: list[str] = []
    errors: list[BaseException] = []

    def caller(item: SamWorkItem) -> None:
        try:
            barrier.wait(timeout=2)
            results.append(service.segment(item).request_id)
        except BaseException as error:
            errors.append(error)

    callers = [threading.Thread(target=caller, args=(work_item(index),)) for index in (1, 2)]
    for caller_thread in callers:
        caller_thread.start()
    barrier.wait(timeout=2)
    for caller_thread in callers:
        caller_thread.join(timeout=3)

    assert not errors
    assert sorted(results) == ["request-1", "request-2"]
    assert len(created) == 1
    assert len(created[0].batches) == 1
    assert len(created[0].batches[0]) == 2
    assert created[0].unloads == 1
    service.close()
    assert service.snapshot().worker_count == 0


def test_multi_device_workers_use_every_configured_slot_and_overlap() -> None:
    state_lock = threading.Lock()
    active = 0
    max_active = 0
    slots: set[int] = set()

    class SlotAdapter(FakeAdapter):
        def __init__(self, slot: int) -> None:
            super().__init__()
            self.slot = slot

        def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
            nonlocal active, max_active
            with state_lock:
                active += 1
                max_active = max(max_active, active)
                slots.add(self.slot)
            try:
                time.sleep(0.05)
                return tuple(response(item) for item in items)
            finally:
                with state_lock:
                    active -= 1

    multi = replace(
        config(),
        max_batch_size=1,
        max_concurrent_requests=4,
        worker_count=2,
    )
    service = Sam3ManagedService(multi, SlotAdapter)
    barrier = threading.Barrier(5)
    results: list[str] = []
    errors: list[BaseException] = []

    def caller(item: SamWorkItem) -> None:
        try:
            barrier.wait(timeout=2)
            results.append(service.segment(item).request_id)
        except BaseException as error:
            errors.append(error)

    callers = [threading.Thread(target=caller, args=(work_item(index),)) for index in range(4)]
    try:
        for caller_thread in callers:
            caller_thread.start()
        barrier.wait(timeout=2)
        for caller_thread in callers:
            caller_thread.join(timeout=3)
        assert not any(caller_thread.is_alive() for caller_thread in callers)
        assert not errors
        assert len(results) == 4
        assert slots == {0, 1}
        assert max_active == 2
        assert service.snapshot().max_active_batches == 2
        assert not service.model_resident
    finally:
        service.close()


def test_adapter_failure_still_unloads_after_drain() -> None:
    adapter = FakeAdapter(fail=True)
    service = Sam3ManagedService(config(), lambda _: adapter)

    with pytest.raises(RuntimeError, match="synthetic failure"):
        service.segment(work_item(1))

    assert adapter.unloads == 1
    service.close()


def test_payload_limits_fail_before_adapter_creation() -> None:
    created = 0

    def factory(_: int) -> FakeAdapter:
        nonlocal created
        created += 1
        return FakeAdapter()

    bounded = config()
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=4,
            max_request_body_bytes=1_000,
            max_queries_per_request=bounded.max_queries_per_request,
            max_query_bytes=bounded.max_query_bytes,
            max_queue_size=bounded.max_queue_size,
            max_batch_size=bounded.max_batch_size,
            max_concurrent_requests=bounded.max_concurrent_requests,
            batch_window_seconds=bounded.batch_window_seconds,
            request_deadline_seconds=bounded.request_deadline_seconds,
            worker_startup_timeout_seconds=2.0,
        ),
        factory,
    )
    with pytest.raises(ValueError, match="image payload"):
        service.segment(work_item(1))
    assert created == 0
    service.close()


@pytest.mark.asyncio
async def test_endpoint_clamps_rounded_remaining_time_to_exact_service_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    item = work_item(1)
    selected: list[float] = []
    endpoint_config = replace(
        config(), request_deadline_seconds=1.0, worker_startup_timeout_seconds=1.0
    )
    service = Sam3ManagedService(endpoint_config, lambda _: FakeAdapter())

    def segment(work: SamWorkItem, *, timeout_seconds: float) -> SamResponse:
        selected.append(timeout_seconds)
        return response(work)

    monkeypatch.setattr(service, "segment", segment)
    monkeypatch.setattr(
        service_module,
        "_remaining_seconds",
        lambda _deadline: endpoint_config.end_to_end_deadline_seconds + 1e-9,
    )
    app = service_module.create_sam3_app(service, provenance=response(item).provenance)
    request_metadata = item.request.model_copy(update={"timeout_seconds": 600.0})
    files = {
        "metadata": (
            "metadata.json",
            request_metadata.model_dump_json().encode("utf-8"),
            "application/json",
        ),
        "image": ("source.png", item.image_bytes, "image/png"),
    }
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            result = await client.post("/v1/segment", files=files)
        assert result.status_code == 200
        assert selected == [endpoint_config.end_to_end_deadline_seconds]
    finally:
        service.close()


def test_direct_service_rejects_pixel_cap_and_digest_mismatch_before_adapter_creation() -> None:
    created = 0

    def factory(_: int) -> FakeAdapter:
        nonlocal created
        created += 1
        return FakeAdapter()

    item = work_item(1)
    pixel_bounded = Sam3ManagedService(replace(config(), max_image_pixels=5), factory)
    with pytest.raises(ValueError, match="pixel count"):
        pixel_bounded.segment(item)
    pixel_bounded.close()

    digest_bounded = Sam3ManagedService(config(), factory)
    mismatched = replace(item, image_bytes=item.image_bytes + b"different")
    with pytest.raises(ValueError, match="digest"):
        digest_bounded.segment(mismatched)
    digest_bounded.close()
    assert created == 0


def test_close_aggregates_failure_but_retries_all_retained_slots() -> None:
    class ClosingAdapter(FakeAdapter):
        def __init__(self, *, close_fails_once: bool = False) -> None:
            super().__init__()
            self.close_fails_once = close_fails_once
            self.close_calls = 0

        def close(self) -> None:
            self.close_calls += 1
            if self.close_fails_once:
                self.close_fails_once = False
                raise RuntimeError("synthetic transient close failure")
            self.unload()

    service_config = config()
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=service_config.max_image_bytes,
            max_request_body_bytes=service_config.max_request_body_bytes,
            max_queries_per_request=service_config.max_queries_per_request,
            max_query_bytes=service_config.max_query_bytes,
            max_queue_size=service_config.max_queue_size,
            max_batch_size=service_config.max_batch_size,
            max_concurrent_requests=service_config.max_concurrent_requests,
            batch_window_seconds=service_config.batch_window_seconds,
            request_deadline_seconds=service_config.request_deadline_seconds,
            worker_startup_timeout_seconds=2.0,
            worker_count=2,
        ),
        lambda _: FakeAdapter(),
    )
    first = ClosingAdapter(close_fails_once=True)
    second = ClosingAdapter()
    service._adapters.update({0: first, 1: second})  # type: ignore[attr-defined]
    service._adapter_dirty.update({0, 1})  # type: ignore[attr-defined]

    with pytest.raises(RuntimeError, match="one or more failures"):
        service.close()

    assert service.closed
    assert first.close_calls == 1
    assert second.close_calls == 1
    assert first.unloads == 1
    assert second.unloads >= 1
    assert not service._adapter_dirty  # type: ignore[attr-defined]
    snapshot = service.snapshot()
    assert snapshot.active_batches == 0
    assert snapshot.queue_depth == 0
    assert snapshot.worker_count == 0


def test_service_factory_rejects_missing_verified_snapshot_before_process_creation(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = project_tmp / "missing-snapshot-root"
    project_root.mkdir(exist_ok=True)
    resolved = resolve_runtime_settings(
        make_runtime_settings(
            verification=verification_settings("model"),
            profile="missing-sam3",
            segmentation=managed_segmentation_settings(),
        ),
        project_root,
    )
    process_constructions = 0

    class UnexpectedProcess:
        def __init__(self, *_: object, **__: object) -> None:
            nonlocal process_constructions
            process_constructions += 1

    monkeypatch.setattr(service_module, "Sam3ProcessAdapter", UnexpectedProcess)
    with pytest.raises(Sam3ArtifactError):
        sam3_service_from_settings(resolved)
    assert process_constructions == 0

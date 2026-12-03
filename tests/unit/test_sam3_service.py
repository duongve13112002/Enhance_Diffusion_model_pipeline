"""CPU lifecycle and batching tests for the managed SAM 3 service."""

from __future__ import annotations

import asyncio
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
from image_correction.sam3_process import Sam3ProcessAdapter, Sam3ProcessSnapshot
from image_correction.sam3_service import (
    Sam3ManagedService,
    Sam3ServiceConfig,
    sam3_service_from_settings,
)
from image_correction.service_cold_start import LoadReading
from image_correction.service_drain import DrainController
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication
from tests.config_factories import (
    make_runtime_settings,
    managed_segmentation_settings,
    verification_settings,
)
from tests.support.drain_checks import assert_draining_refusal, drain_finished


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
            queries=(
                SamQuery(
                    query_id=f"query-{index}",
                    text="cup",
                    max_candidates=32,
                ),
            ),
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
        max_image_pixels=16_777_216,
        shutdown_timeout_seconds=5.0,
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
            max_image_pixels=bounded.max_image_pixels,
            shutdown_timeout_seconds=bounded.shutdown_timeout_seconds,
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
            max_image_pixels=service_config.max_image_pixels,
            shutdown_timeout_seconds=service_config.shutdown_timeout_seconds,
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


SIGNAL_KEY = "TEST_ONLY_sam3_key"


def _segment_files(
    item: SamWorkItem, timeout_seconds: float = 20.0
) -> dict[str, tuple[str, bytes, str]]:
    # A long per-request deadline: the held requests must outlive the checks made meanwhile.
    request = item.request.model_copy(update={"timeout_seconds": timeout_seconds})
    return {
        "metadata": ("metadata.json", request.model_dump_json().encode(), "application/json"),
        "image": ("source.png", item.image_bytes, "image/png"),
    }


@pytest.mark.asyncio
async def test_sam3_signals_are_keyed_outside_the_cap_and_refusals_advise_retry() -> None:
    """S1 (class 8/11/20): in-handler key check, 429 + Retry-After, signals never counted."""

    gate = threading.Event()

    class HeldAdapter(FakeAdapter):
        def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
            assert gate.wait(timeout=10)
            return super().process_batch(items)

    capped = replace(config(), max_concurrent_requests=2, request_deadline_seconds=20.0)
    service = Sam3ManagedService(capped, lambda _: HeldAdapter())
    signals = SignalContext(SignalPolicy(13, True, False), Replication(True, ()))
    app = service_module.create_sam3_app(
        service,
        provenance=response(work_item(1)).provenance,
        authorization_value=SIGNAL_KEY,
        signals=signals,
    )
    auth = {"Authorization": SIGNAL_KEY}
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/ready")).status_code == 401
            assert (await client.get("/metrics")).status_code == 401
            assert (await client.get("/v1/service-info")).status_code == 401
            assert (await client.get("/health")).status_code == 200  # public liveness
            held = [
                asyncio.create_task(
                    client.post("/v1/segment", files=_segment_files(work_item(i)), headers=auth)
                )
                for i in (1, 2)
            ]
            deadline = time.monotonic() + 10
            while (await client.get("/ready", headers=auth)).json()["requests_active"] < 2:
                assert time.monotonic() < deadline, "held requests were never admitted"
                await asyncio.sleep(0.01)
            refused = await client.post(
                "/v1/segment", files=_segment_files(work_item(3)), headers=auth
            )
            ready = await client.get("/ready", headers=auth)
            metrics = await client.get("/metrics", headers=auth)
            info = await client.get("/v1/service-info", headers=auth)
            gate.set()
            results = await asyncio.gather(*held)
    finally:
        gate.set()
        service.close()
    assert refused.status_code == 429 and refused.headers["retry-after"] == "13"
    assert [item.status_code for item in results] == [200, 200]
    assert ready.status_code == 200 and ready.json()["saturated"] is True
    assert ready.json()["requests_limit"] == 2 and ready.json()["retry_after_seconds"] == 13
    assert 'service_saturated{service="sam3-segmentation"} 1' in metrics.text
    assert info.json()["signals"]["capacity"]["requests_limit"] == 2
    # The existing capacity key keeps its shape next to the new signals block.
    assert info.json()["capacity"]["max_concurrent_requests"] == 2


@pytest.mark.asyncio
async def test_a_drained_sam3_service_keeps_the_key_finishes_held_work_and_closes_proven() -> None:
    """S2: the drain is keyed; an unkeyed caller learns nothing; the close is proven."""

    gate = threading.Event()

    class HeldAdapter(FakeAdapter):
        def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
            assert gate.wait(timeout=10)
            return super().process_batch(items)

    service = Sam3ManagedService(
        replace(config(), request_deadline_seconds=20.0), lambda _: HeldAdapter()
    )
    drain = DrainController(deadline_seconds=30)
    app = service_module.create_sam3_app(
        service,
        provenance=response(work_item(1)).provenance,
        authorization_value=SIGNAL_KEY,
        signals=SignalContext(SignalPolicy(13, False, False), Replication(True, ()), drain),
    )
    auth = {"Authorization": SIGNAL_KEY}
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            held = asyncio.create_task(
                client.post("/v1/segment", files=_segment_files(work_item(1)), headers=auth)
            )
            deadline = time.monotonic() + 10
            while (await client.get("/ready", headers=auth)).json()["requests_active"] < 1:
                assert time.monotonic() < deadline, "held request was never admitted"
                await asyncio.sleep(0.01)
            assert (await client.post("/v1/drain")).status_code == 401
            assert (await client.post("/v1/drain", headers=auth)).status_code == 202
            files = _segment_files(work_item(2))
            assert_draining_refusal(await client.post("/v1/segment", files=files, headers=auth), 13)
            unkeyed = await client.post("/v1/segment", files=_segment_files(work_item(3)))
            assert unkeyed.status_code == 401
            gate.set()
            assert (await held).status_code == 200
            await drain_finished(drain)
    finally:
        gate.set()
        service.close()
    assert drain.state == "closed"


@pytest.mark.asyncio
async def test_sam3_admission_is_returned_by_every_ending_of_a_segment_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A timed-out request owns its slot until the synchronous offload exits."""

    gate = threading.Event()
    entered = threading.Event()
    calls = 0
    timed_out_item = work_item(2)

    class ScriptedAdapter(FakeAdapter):
        def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("synthetic failure")
            if calls == 2:
                assert gate.wait(timeout=10)
            return super().process_batch(items)

    capped = replace(
        config(), max_concurrent_requests=1, max_batch_size=1, request_deadline_seconds=20.0
    )
    service = Sam3ManagedService(capped, lambda _: ScriptedAdapter())
    segment = service.segment

    def held_segment(item: SamWorkItem, *, timeout_seconds: float) -> SamResponse:
        is_timed_out_request = item.request.request_id == timed_out_item.request.request_id
        if is_timed_out_request:
            entered.set()
        try:
            return segment(item, timeout_seconds=timeout_seconds)
        finally:
            if is_timed_out_request:
                assert gate.wait(timeout=10)

    monkeypatch.setattr(service, "segment", held_segment)
    signals = SignalContext(SignalPolicy(13, False, False), Replication(True, ()))
    app = service_module.create_sam3_app(
        service,
        provenance=response(work_item(1)).provenance,
        authorization_value=SIGNAL_KEY,
        signals=signals,
    )
    auth = {"Authorization": SIGNAL_KEY}

    async def active(client: httpx.AsyncClient) -> int:
        return int((await client.get("/ready", headers=auth)).json()["requests_active"])

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            invalid = await client.post(
                "/v1/segment",
                files={"metadata": ("metadata.json", b"{}", "application/json")},
                headers=auth,
            )
            assert 400 <= invalid.status_code < 500 and await active(client) == 0
            failed = await client.post(
                "/v1/segment", files=_segment_files(work_item(1)), headers=auth
            )
            assert failed.status_code == 500 and await active(client) == 0
            late = await client.post(
                "/v1/segment", files=_segment_files(timed_out_item, 0.3), headers=auth
            )
            assert late.status_code == 504 and late.json()["error"]["code"] == "deadline_exceeded"
            assert entered.is_set()
            assert await active(client) == 1
            busy = await client.post(
                "/v1/segment", files=_segment_files(work_item(3)), headers=auth
            )
            assert busy.status_code == 429
            gate.set()
            async with asyncio.timeout(5):
                while await active(client) != 0:
                    await asyncio.sleep(0.01)
            ok = await client.post("/v1/segment", files=_segment_files(work_item(3)), headers=auth)
            assert ok.status_code == 200 and await active(client) == 0
    finally:
        gate.set()
        service.close()


@pytest.mark.asyncio
async def test_a_closed_sam3_service_is_not_ready_and_not_live() -> None:
    service = Sam3ManagedService(config(), lambda _: FakeAdapter())
    signals = SignalContext(SignalPolicy(13, False, False), Replication(True, ()))
    app = service_module.create_sam3_app(
        service, provenance=response(work_item(1)).provenance, signals=signals
    )
    service.close()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        ready = await client.get("/ready")
        health = await client.get("/health")
    assert ready.status_code == 503 and ready.json()["reason"] == "service_closed"
    # A closed service needs a restart: no advice to wait.
    assert "retry-after" not in ready.headers
    assert health.status_code == 503 and health.json()["status"] == "unhealthy"


@pytest.mark.asyncio
async def test_sam3_ready_public_needs_no_key_and_exposes_no_capacity() -> None:
    service = Sam3ManagedService(config(), lambda _: FakeAdapter())
    signals = SignalContext(SignalPolicy(13, False, True), Replication(True, ()))
    app = service_module.create_sam3_app(
        service,
        provenance=response(work_item(1)).provenance,
        authorization_value=SIGNAL_KEY,
        signals=signals,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            ready = await client.get("/ready")
            info = await client.get("/v1/service-info")
    finally:
        service.close()
    assert (ready.status_code, ready.json()) == (200, {"ready": True})
    assert info.status_code == 401  # the capacity stays keyed


class CountingProcessAdapter(Sam3ProcessAdapter):
    """Labelled double: a process-adapter type with a scripted start count; no process starts.

    ``warm`` keeps the worker resident after ``unload`` (a persistent profile), ``fail`` raises
    after the start was counted, so the load count rises on a request that is not answered 2xx.
    """

    def __init__(self, *, warm: bool = False, fail: bool = False) -> None:
        self._warm = warm
        self._fail = fail
        self._starts = 0
        self._resident = False
        self._last_seconds: float | None = None

    @property
    def startups_total(self) -> int:
        return self._starts

    @property
    def loaded(self) -> bool:
        return self._resident

    def snapshot(self) -> Sam3ProcessSnapshot:
        return Sam3ProcessSnapshot(
            generation=self._starts,
            generations_reaped=self._starts - int(self._resident),
            compute_child_alive=self._resident,
            compute_child_exited=not self._resident,
            compute_child_reaped=not self._resident,
            cleanup_verified=True,
            healthy=True,
            ownership="test_double",
            exit_reason=None,
            exit_code=None,
            termination_escalated=False,
            io_worker_alive=False,
            last_startup_seconds=self._last_seconds,
            last_inference_seconds=None,
        )

    def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
        if not self._resident:
            self._resident = True
            self._starts += 1
            self._last_seconds = 0.25
        if self._fail:
            raise RuntimeError("synthetic failure")
        return tuple(response(item) for item in items)

    def unload(self) -> None:
        self._resident = self._warm

    def close(self) -> None:
        self._resident = False


def test_a_counting_service_reads_zero_loads_before_its_first_request() -> None:
    """R-254/R-255: the first cold period needs a reading before any adapter exists."""

    service = Sam3ManagedService(
        config(), lambda _: CountingProcessAdapter(), counts_worker_loads=True
    )
    try:
        assert service.load_reading() == LoadReading(0, None, "worker_spawn_to_ready")
        service.segment(work_item(1))
        assert service.load_reading() == LoadReading(1, 0.25, "worker_spawn_to_ready")
    finally:
        service.close()


def test_a_counting_service_keeps_the_pool_scope_before_and_after_the_first_request() -> None:
    pool = replace(config(), worker_count=2)
    service = Sam3ManagedService(pool, lambda _: CountingProcessAdapter(), counts_worker_loads=True)
    try:
        assert service.load_reading() == LoadReading(0, None, "worker_spawn_to_ready_slowest")
        service.segment(work_item(1))
        # One slot started, the other has no adapter yet and counts as zero.
        assert service.load_reading() == LoadReading(1, 0.25, "worker_spawn_to_ready_slowest")
    finally:
        service.close()


def test_a_service_that_does_not_count_worker_loads_stays_unmeasured() -> None:
    """The default pins today's rule: an injected factory is not assumed to count its loads."""

    service = Sam3ManagedService(config(), lambda _: CountingProcessAdapter())
    try:
        assert service.load_reading() is None
        service.segment(work_item(1))
        assert service.load_reading() == LoadReading(1, 0.25, "worker_spawn_to_ready")
    finally:
        service.close()
    in_process = Sam3ManagedService(config(), lambda _: FakeAdapter(), counts_worker_loads=True)
    try:
        in_process.segment(work_item(1))
        # Even a counting service never claims a count for an adapter that is not a process.
        assert in_process.load_reading() == LoadReading(0, None, "worker_spawn_to_ready")
    finally:
        in_process.close()


def test_the_settings_factory_builds_a_counting_service_without_creating_an_adapter(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bug site: only the settings factory knows its adapters are process-backed."""

    project_root = project_tmp / "counting-factory-root"
    project_root.mkdir(exist_ok=True)
    resolved = resolve_runtime_settings(
        make_runtime_settings(
            verification=verification_settings("model"),
            profile="counting-sam3",
            segmentation=managed_segmentation_settings(),
        ),
        project_root,
    )
    monkeypatch.setattr(service_module, "verify_sam3_snapshot", lambda _: project_root)
    service = sam3_service_from_settings(resolved)
    try:
        assert service.load_reading() == LoadReading(
            0,
            None,
            "worker_spawn_to_ready"
            if service.config.worker_count == 1
            else "worker_spawn_to_ready_slowest",
        )
        assert not service._adapters  # type: ignore[attr-defined]  # still lazy
    finally:
        service.close()


DIGEST = "a" * 64


async def _cold_start_block(
    adapter: CountingProcessAdapter, posts: int
) -> tuple[list[int], dict[str, object]]:
    """Post ``posts`` segment requests to a counting service behind the real app and front."""

    service = Sam3ManagedService(
        replace(config(), request_deadline_seconds=20.0),
        lambda _: adapter,
        counts_worker_loads=True,
    )
    app = service_module.create_sam3_app(
        service,
        provenance=response(work_item(1)).provenance,
        authorization_value=SIGNAL_KEY,
        signals=SignalContext(SignalPolicy(13, False, False), Replication(True, ()), None, DIGEST),
    )
    auth = {"Authorization": SIGNAL_KEY}
    statuses: list[int] = []
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            for index in range(posts):
                posted = await client.post(
                    "/v1/segment", files=_segment_files(work_item(index)), headers=auth
                )
                statuses.append(posted.status_code)
            info = await client.get("/v1/service-info", headers=auth)
    finally:
        service.close()
    block: dict[str, object] = info.json()["signals"]["cold_start"]
    return statuses, block


@pytest.mark.asyncio
async def test_the_first_sam3_request_records_a_cold_start_and_a_cold_one_after_unload_again() -> (
    None
):
    """S6 (double): the lazily created adapter's first start is measured, not lost."""

    statuses, block = await _cold_start_block(CountingProcessAdapter(), 1)
    assert statuses == [200]
    assert block["cold_starts_total"] == 1
    assert isinstance(block["seconds_last"], float) and block["seconds_last"] >= 0
    assert block["load_scope"] == "worker_spawn_to_ready" and block["load_seconds_last"] == 0.25
    # The adapter stays registered after its unload, so the next cold period records too.
    statuses, block = await _cold_start_block(CountingProcessAdapter(), 2)
    assert statuses == [200, 200] and block["cold_starts_total"] == 2


@pytest.mark.asyncio
async def test_a_warm_sam3_request_adds_no_cold_start() -> None:
    statuses, block = await _cold_start_block(CountingProcessAdapter(warm=True), 2)
    assert statuses == [200, 200]
    assert block["cold_starts_total"] == 1


@pytest.mark.asyncio
async def test_a_failed_first_sam3_request_records_no_cold_start() -> None:
    statuses, block = await _cold_start_block(CountingProcessAdapter(fail=True), 1)
    assert statuses == [500]
    assert block["cold_starts_total"] == 0 and block["seconds_last"] is None

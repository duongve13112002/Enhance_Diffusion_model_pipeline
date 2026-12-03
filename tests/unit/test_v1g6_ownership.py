"""Ownership regressions with gated decoders, workers and socket-free HTTP transports."""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any

import httpx
import pytest
import test_editor_warm_pool as editor
import test_embedding_server_gemma2 as embedding
import test_generation_jobs_api as jobs
import test_generation_request_images as images
import test_ocr_server as ocr
import test_sam3_warm_pool as sam
import test_vlm_backend_gateway as attached
import test_wp12_vlm as managed

from image_correction import (
    embedding_server,
    generation_jobs_api,
    ocr_service,
    sam3_service,
    vlm_gateway,
)
from image_correction.generation_pipeline import GenerationPipelineService
from image_correction.local_editor import EditorBackendRegistry
from image_correction.ocr_contracts import OcrError


def gated_decode(monkeypatch: pytest.MonkeyPatch) -> tuple[threading.Event, threading.Event]:
    entered = threading.Event()
    release = threading.Event()
    decode = ocr_service.prepare_images

    def held(*args: Any) -> Any:
        entered.set()
        assert release.wait(5)
        return decode(*args)

    monkeypatch.setattr(ocr_service, "prepare_images", held)
    return entered, release


async def test_embedding_cancelled_decode_keeps_admission(monkeypatch, project_root, project_tmp):
    entered = threading.Event()
    release = threading.Event()
    decode = embedding_server.decode_embedding_images

    def held(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return decode(*args, **kwargs)

    monkeypatch.setattr(embedding_server, "decode_embedding_images", held)
    composition, factory = embedding._compose(project_root, project_tmp)
    body = {
        "model": embedding._MODEL,
        "messages": embedding._image_message(embedding._data_uri(embedding._PNG)),
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=composition.app), base_url="http://embedding"
    ) as client:
        first = asyncio.create_task(client.post("/v1/embeddings", json=body))
        try:
            await ocr.until(entered.is_set)
            first.cancel()
            await asyncio.wait({first}, timeout=0.05)
            assert (await client.get("/ready")).json()["requests_active"] == 1
        finally:
            release.set()
            await asyncio.gather(first, return_exceptions=True)
            await composition.service.close()
    assert factory.calls == []


async def test_generation_blocking_join_survives_repeat_cancel():
    entered = threading.Event()
    release = threading.Event()
    stopping = threading.Event()

    def held():
        entered.set()
        assert release.wait(5)

    work = asyncio.create_task(GenerationPipelineService._blocking(stopping, held))
    try:
        await ocr.until(entered.is_set)
        work.cancel()
        await ocr.until(stopping.is_set)
        work.cancel()
        await asyncio.sleep(0)
        assert not work.done(), "repeat cancellation must leave the physical worker owned"
    finally:
        release.set()
        await asyncio.gather(work, return_exceptions=True)
    assert work.cancelled()


async def test_timed_out_multipart_preflight_is_owned_by_listener(monkeypatch, tmp_path):
    entered = threading.Event()
    release = threading.Event()
    inspect = generation_jobs_api.request_image_parts

    def held(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return inspect(*args, **kwargs)

    monkeypatch.setattr(generation_jobs_api, "request_image_parts", held)
    service, _, _ = images.images_service(tmp_path)
    submitted = images.capture(service)
    app = jobs.build_app(service, jobs.limits(request_timeout_seconds=0.3))
    parts = [
        images.metadata({"user_references": [images.declare(images.IMAGE_A)]}),
        ("user_reference-0", images.PNG, images.IMAGE_A),
    ]
    async with jobs.client_for(app) as client:
        submit = asyncio.create_task(images.send(client, parts))
        closed = None
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        try:
            await ocr.until(entered.is_set)
            assert (await asyncio.wait_for(submit, 2)).status_code == 408
            closed = asyncio.create_task(lifespan.__aexit__(None, None, None))
            await asyncio.wait({closed}, timeout=0.05)
            assert not closed.done(), "the listener still owns the timed-out multipart preflight"
        finally:
            release.set()
            await asyncio.gather(submit, return_exceptions=True)
            if closed is None:
                await lifespan.__aexit__(None, None, None)
            else:
                await closed
    assert submitted == []


async def test_double_cancel_keeps_decode_reservation_until_exit(monkeypatch):
    entered, release = gated_decode(monkeypatch)
    _, service, backend = ocr.build()
    task = asyncio.create_task(service.read([ocr.uri()]))
    try:
        await ocr.until(entered.is_set)
        for _ in range(2):
            task.cancel()
            await asyncio.sleep(0)
        assert service.capacity()["queue_depth"] == 1, "the running decoder owns its image slot"
        assert service.capacity()["requests_active"] == 1
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await service.close()
    assert backend.starts == 0
    assert service.capacity()["queue_depth"] == 0


async def test_timed_out_decode_keeps_request_capacity_and_drain_waits(monkeypatch):
    entered, release = gated_decode(monkeypatch)
    settings = ocr.with_api(ocr.settings_for(ocr.VLM), max_concurrent_requests=1)
    settings = settings.model_copy(update={"request_timeout_seconds": 0.3})
    app, service, backend = ocr.build(settings)
    async with ocr.client(app) as client:
        body = ocr.payload(settings, ocr.uri())
        first = asyncio.create_task(client.post("/v1/ocr", json=body))
        closing = None
        try:
            await ocr.until(entered.is_set)
            assert (await asyncio.wait_for(first, 2)).status_code == 504
            busy = await client.post("/v1/ocr", json=body)
            assert busy.status_code == 503, "a caller timing out must not return a live decode slot"
            assert busy.json()["error"]["code"] == "service_busy"
            closing = asyncio.create_task(service.close())
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            assert not closing.done()
        finally:
            release.set()
            await asyncio.gather(first, return_exceptions=True)
            await (closing if closing is not None else service.close())
    assert backend.starts == 0


@pytest.mark.parametrize("expires", [True, False], ids=["budget-expires", "decoder-exits"])
async def test_ocr_close_waits_for_preparing_decoder(monkeypatch, expires):
    entered, release = gated_decode(monkeypatch)
    settings = ocr.with_api(ocr.settings_for(ocr.VLM), cleanup_timeout_seconds=0.5)
    _, service, backend = ocr.build(settings)
    reader = asyncio.create_task(service.read([ocr.uri()]))
    closing = None
    try:
        await ocr.until(entered.is_set)
        loop = asyncio.get_running_loop()
        start = loop.time()
        closing = asyncio.create_task(service.close())
        if expires:
            with pytest.raises(OcrError) as caught:
                await asyncio.wait_for(asyncio.shield(closing), 5)
            assert caught.value.code == "cleanup_failed"
            elapsed = loop.time() - start
            assert (
                elapsed + time.get_clock_info("monotonic").resolution
                >= settings.api.cleanup_timeout_seconds
            )
            assert service.capacity()["queue_depth"] == 1
        else:
            await ocr.until(lambda: service.state == "closed")
            assert not closing.done()
            release.set()
            await asyncio.wait_for(asyncio.shield(closing), 5)
            assert service.fault_code is None
    finally:
        release.set()
        await asyncio.gather(reader, return_exceptions=True)
        if closing is not None:
            await asyncio.gather(closing, return_exceptions=True)
        else:
            await service.close()
    assert backend.starts == 0
    assert service.capacity()["queue_depth"] == 0


@pytest.mark.parametrize("kind", ["editor", "sam"])
@pytest.mark.parametrize("bound", ["workers", "cpu", "ram", "vram", "fits_both"])
def test_parallel_warm_admission_reserves_aggregate_budget(monkeypatch, kind, bound):
    service, backends, run = warm_pair(kind, bound)
    gate = threading.Barrier(2, timeout=4)
    refuse = service._warm_refusal

    def preflight(*args, **kwargs):
        reason = refuse(*args, **kwargs)
        gate.wait()
        return reason

    monkeypatch.setattr(service, "_warm_refusal", preflight)
    try:
        with ThreadPoolExecutor(2) as workers:
            calls = [workers.submit(run, slot) for slot in range(2)]
            for call in calls:
                call.result(timeout=6)
        expected = 2 if bound == "fits_both" else 1
        assert len(service._warm) == expected, f"parallel warm completions exceeded {bound} budget"
        assert sum(backend.events.count("unload") for backend in backends) == 2 - expected
    finally:
        service.close()


@pytest.mark.parametrize("kind", ["editor", "sam"])
def test_evicting_worker_counts_until_unload_proof(kind):
    service, backends, run = warm_pair(kind, "workers")
    unloading = threading.Event()
    release = threading.Event()

    def held():
        unloading.set()
        assert release.wait(5)

    try:
        run(0)
        slot, entry = next(iter(service._warm.items()))
        backends[slot].on_unload = held
        with ThreadPoolExecutor(1) as worker:
            eviction = worker.submit(service._evict, slot, entry, "idle")
            try:
                assert unloading.wait(4)
                run(1)
                assert backends[1 - slot].events.count("unload") == 1, (
                    "an evicting worker still consumes its warm budget until unload is proved"
                )
            finally:
                release.set()
            assert eviction.result(timeout=5)
        assert not service._warm
        run(2)
        assert len(service._warm) == 1
    finally:
        service.close()


def warm_pair(kind, bound):
    counts = {
        "idle_grace_seconds": 30.0,
        "max_resident_workers": 1 if bound == "workers" else 2,
        "cpu_threads_budget": 1 if bound == "cpu" else 2,
        "ram_budget_bytes": (150 if bound == "ram" else 512) * editor.MIB,
        "vram_budget_bytes": 150 if bound == "vram" else None,
    }
    reserved = 100 if bound == "vram" else None
    if kind == "editor":
        backends = [editor.WarmBackend(editor.report(reserved=reserved)) for _ in range(2)]
        service = editor.warm_service(backends[0], editor.policy(**counts), workers=2)
        registry = EditorBackendRegistry()
        registry.register(backends[1])
        service._registries[1] = registry
        return service, backends, lambda index: editor.edit(service, str(index))
    backends = [sam.WarmAdapter(report=sam.report(reserved=reserved)) for _ in range(2)]
    service = sam.Sam3ManagedService(
        replace(sam.config(), warm=sam.policy(**counts), worker_count=2, max_batch_size=1),
        backends.__getitem__,
    )
    return service, backends, lambda index: service.segment(sam.work_item(index))


def test_forwarding_deadline_closes_a_slow_post(monkeypatch):
    closed = []

    class SyncChunks(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(4):
                time.sleep(0.04)
                yield b"x"

        def close(self):
            closed.append(True)

    class AsyncChunks(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(4):
                await asyncio.sleep(0.04)
                yield b"x"

        async def aclose(self):
            closed.append(True)

    sync_client = httpx.Client
    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **opts: sync_client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=SyncChunks())),
            **opts,
        ),
    )
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **opts: async_client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=AsyncChunks())),
            **opts,
        ),
    )
    with pytest.raises(TimeoutError):
        vlm_gateway.post_to_replica(
            "http://replica.invalid/chat/completions",
            b"{}",
            timeout_seconds=0.1,
            max_response_bytes=5,
        )
    assert closed == [True]


@pytest.mark.parametrize("pool_kind", ["managed", "attached"])
@pytest.mark.parametrize("end", ["headers", "body", "disconnect", "success"])
async def test_forwarding_deadline_closes_slow_post_before_returning_capacity(
    monkeypatch, pool_kind, end
):
    entered = threading.Event()
    closing = threading.Event()
    release = threading.Event()
    closed = threading.Event()

    async def held():
        entered.set()
        await asyncio.sleep(3)

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"{"
            await held()
            yield b"}"

    async def handle(_request):
        if end == "success":
            reply = managed.reply() if pool_kind == "managed" else attached.chat_reply()
            return httpx.Response(200, content=reply)
        if end == "headers":
            await held()
        return httpx.Response(200, stream=Body())

    class Transport(httpx.MockTransport):
        async def aclose(self):
            closing.set()
            assert await asyncio.to_thread(release.wait, 5)
            closed.set()

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **opts: original(transport=Transport(handle), **opts)
    )
    limits = {
        "max_concurrent_requests": 1,
        "request_timeout_seconds": 5.0 if end == "success" else 0.35,
    }
    if pool_kind == "attached":
        gateway = attached.Attached(capacity=1)
        gateway.backend.poll_once()
        pool = gateway.pool
        app = vlm_gateway.create_vlm_gateway_app(
            pool, attached.settings(**limits), policy=attached.policy("vllm")
        )
        payload = attached.chat()
    else:
        pool = managed._FakePool()
        app = vlm_gateway.create_vlm_gateway_app(
            pool, managed.gateway_settings(**limits), policy=managed.request_policy()
        )
        payload = managed.chat()

    async with original(
        transport=httpx.ASGITransport(app=app), base_url="http://gateway"
    ) as client:
        call = asyncio.create_task(client.post("/v1/chat/completions", json=payload))
        try:
            if end != "success":
                await ocr.until(entered.is_set)
            if end == "disconnect":
                call.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await call
            elif end != "success":
                response = await asyncio.wait_for(call, 2)
                assert (response.status_code, response.json()["error"]["code"]) == (
                    504,
                    "deadline_exceeded",
                )
            await ocr.until(closing.is_set, seconds=1)
            assert not closed.is_set() and pool.busy_replicas == 1
            busy = await client.post("/v1/chat/completions", json=payload)
            assert busy.status_code == 429
            if end == "success":
                release.set()
                assert (await asyncio.wait_for(call, 2)).status_code == 200
        finally:
            release.set()
            await asyncio.gather(call, return_exceptions=True)
            await ocr.until(lambda: pool.busy_replicas == 0)
            pool.stop()
    assert closed.is_set()


async def test_sam_cancelled_validation_keeps_request_capacity(monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    validate = sam3_service._validate_wire_image

    def held(*args):
        entered.set()
        assert release.wait(5)
        validate(*args)

    monkeypatch.setattr(sam3_service, "_validate_wire_image", held)
    item = sam.work_item(1)
    service = sam.Sam3ManagedService(
        replace(sam.config(), max_concurrent_requests=1, max_batch_size=1),
        lambda _: sam.FakeAdapter(),
    )
    provenance = sam.response(item).provenance
    app = sam3_service.create_sam3_app(service, provenance=provenance)
    files = {
        "metadata": ("metadata.json", item.request.model_dump_json(), "application/json"),
        "image": ("source.png", item.image_bytes, "image/png"),
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://sam"
    ) as client:
        first = asyncio.create_task(client.post("/v1/segment", files=files))
        try:
            await ocr.until(entered.is_set)
            first.cancel()
            await asyncio.sleep(0)
            assert (await client.post("/v1/segment", files=files)).status_code == 429
        finally:
            release.set()
            await asyncio.gather(first, return_exceptions=True)
            service.close()

"""OCR service core with a labelled fake backend: admission, batching, lifecycle, drain.

The fake backend is a test double with the supervisor's surface; it proves scheduling and
state handling, never reader quality. Concurrency checks are separate from acceptance checks.
"""

from __future__ import annotations

import ast
import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from image_correction.ocr_contracts import OcrError
from image_correction.ocr_image import PreparedImage
from image_correction.ocr_service import OcrService
from tests.support.fake_ocr_backend import (
    VLM,
    FakeBackend,
    code_of,
    paddle_answer,
    settings_for,
    surya_answer,
    until,
    uri,
    vlm_answer,
)

ROOT = Path(__file__).resolve().parents[2]


def vlm_service(**changes: Any) -> tuple[OcrService, FakeBackend]:
    settings = settings_for(VLM, **changes)
    backend = FakeBackend(settings)
    return OcrService(settings, backend), backend


# --- acceptance -------------------------------------------------------------------------


async def test_a_request_is_read_in_order_with_the_reader_identity() -> None:
    service, backend = vlm_service()
    results = await service.read([uri(64, 32), uri(32, 64)])
    assert [r.index for r in results] == [0, 1]
    assert [(r.image_size.width, r.image_size.height) for r in results] == [(64, 32), (32, 64)]
    assert results[0].lines[0].text == "SALE" and results[0].complete
    assert service.identity_sha256 == service.settings.identity_digest()
    await until(lambda: not backend.started)
    await service.close()


@pytest.mark.parametrize(
    ("name", "answer", "text"),
    [
        ("ocr", surya_answer, "SALE"),
        ("ocr-paddle-cpu", paddle_answer, "SALE"),
        (VLM, vlm_answer, "SALE"),
    ],
)
async def test_every_reader_answer_is_mapped_to_the_same_shape(
    name: str, answer: Callable[[PreparedImage], Any], text: str
) -> None:
    settings = settings_for(name)
    service = OcrService(settings, FakeBackend(settings, answer))
    (result,) = await service.read([uri(300, 100)])
    assert result.lines[0].text == text and result.image_size.width == 300
    await service.close()


async def test_reader_input_is_shrunk_and_boxes_return_in_the_original_pixels() -> None:
    service, _ = vlm_service(max_long_side=100)
    (result,) = await service.read([uri(400, 200)])
    assert (result.reader_input_size.width, result.reader_input_size.height) == (100, 50)
    assert (result.image_size.width, result.image_size.height) == (400, 200)
    assert result.lines[0].box == (40.0, 20.0, 360.0, 180.0)
    await service.close()


async def test_a_bad_request_is_refused_before_any_reader_work() -> None:
    service, backend = vlm_service()
    assert await code_of(service.read([])) == "invalid_request"
    assert await code_of(service.read([uri()] * 5)) == "invalid_request"
    assert await code_of(service.read("data:image/png;base64,AAAA")) == "invalid_request"
    assert await code_of(service.read([uri(), "data:image/png;base64,AAAA"])) == "image_invalid"
    assert await code_of(service.read([42])) == "image_invalid"
    assert backend.starts == 0
    capacity = service.capacity()
    assert capacity["queue_depth"] == 0 and capacity["requests_active"] == 0
    await service.close()


async def test_a_reader_error_fails_the_request_and_the_service_keeps_serving() -> None:
    service, backend = vlm_service()
    backend.run_error = OcrError("reader_failed")
    assert await code_of(service.read([uri()])) == "reader_failed"
    backend.run_error = RuntimeError("secret upstream text")
    assert await code_of(service.read([uri()])) == "reader_failed"
    backend.run_error = None
    assert (await service.read([uri()]))[0].lines
    assert service.state == "serving"
    await service.close()


async def test_a_batch_of_the_wrong_length_is_a_protocol_error() -> None:
    service, backend = vlm_service()
    backend.wrong_count = True
    assert await code_of(service.read([uri(), uri()])) == "worker_protocol_error"
    await service.close()


async def test_a_bad_answer_for_one_image_fails_only_its_request() -> None:
    settings = settings_for(
        VLM, resources__workers_per_gpu=1, max_batch_images=2, batch_window_seconds=0.05
    )
    calls = {"n": 0}

    def answer(image: PreparedImage) -> dict[str, Any]:
        calls["n"] += 1
        return (
            {"text": "no json at all", "finish_reason": "stop"}
            if calls["n"] == 1
            else (vlm_answer(image))
        )

    backend = FakeBackend(settings, answer)
    service = OcrService(settings, backend)
    first, second = await asyncio.gather(
        service.read([uri()]), service.read([uri()]), return_exceptions=True
    )
    assert backend.batches == [2]
    failures = [x for x in (first, second) if isinstance(x, OcrError)]
    assert [f.code for f in failures] == ["reader_output_invalid"]
    assert sum(isinstance(x, list) for x in (first, second)) == 1
    await service.close()


async def test_a_request_past_its_deadline_times_out_and_its_queue_slots_return() -> None:
    settings = settings_for(VLM).model_copy(update={"request_timeout_seconds": 0.3})
    backend = FakeBackend(settings, delay=0.5)
    service = OcrService(settings, backend)
    assert await code_of(service.read([uri()])) == "request_timeout"
    await until(
        lambda: service.capacity()["queue_depth"] == service.capacity()["requests_active"] == 0
    )
    await service.close()


# --- lifecycle --------------------------------------------------------------------------


async def test_the_reader_loads_on_demand_and_stops_when_the_queue_drains() -> None:
    service, backend = vlm_service()
    assert not backend.started and backend.starts == 0
    await service.read([uri()])
    await until(lambda: backend.stops == 1)
    assert not backend.started and service.snapshot()["unload_count"] == 1
    await service.read([uri()])
    await until(lambda: backend.stops == 2)
    assert backend.starts == 2 and service.state == "serving"
    await service.close()


async def test_a_request_arriving_while_the_reader_stops_is_served_after_a_restart() -> None:
    service, _ = vlm_service()
    await service.read([uri()])
    results = await asyncio.gather(*(service.read([uri()]) for _ in range(3)))
    assert all(r[0].lines for r in results)
    await service.close()


@pytest.mark.parametrize("code", ["service_busy", "gpu_lease_conflict", "request_timeout"])
async def test_a_transient_start_failure_fails_only_the_waiting_requests(code: str) -> None:
    service, backend = vlm_service()
    backend.start_error = OcrError(code)
    assert await code_of(service.read([uri()])) == code
    assert service.state == "serving" and service.ready
    backend.start_error = None
    assert (await service.read([uri()]))[0].lines
    await service.close()


@pytest.mark.parametrize("code", ["setup_refused", "runtime_incompatible", "device_unavailable"])
async def test_a_setup_failure_is_sticky_and_readiness_drops(code: str) -> None:
    service, backend = vlm_service()
    backend.start_error = OcrError(code)
    assert await code_of(service.read([uri()])) == code
    assert service.state == "failed" and not service.ready
    backend.start_error = None
    assert await code_of(service.read([uri()])) == code
    assert backend.starts == 0
    await service.close()


async def test_a_failed_stop_refuses_all_further_work() -> None:
    service, backend = vlm_service()
    backend.stop_error = OcrError("cleanup_failed")
    await service.read([uri()])
    await until(lambda: service.state == "failed")
    assert not service.ready and service.snapshot()["fault_code"] == "cleanup_failed"
    assert await code_of(service.read([uri()])) == "cleanup_failed"
    assert await code_of(service.close()) == "cleanup_failed"


async def test_a_stranded_reader_makes_the_service_not_ready() -> None:
    service, backend = vlm_service()
    assert service.ready
    backend.stranded = 1
    assert not service.ready and service.state == "serving"
    await service.close()


async def test_a_stranded_reader_refuses_new_work_by_name_instead_of_queueing_it() -> None:
    service, backend = vlm_service()
    backend.stranded = 1
    assert await code_of(service.read([uri()])) == "cleanup_failed"
    assert backend.starts == 0 and service.capacity()["queue_depth"] == 0
    await service.close()


async def test_a_backend_that_gave_up_fails_the_service_by_the_backend_code() -> None:
    service, backend = vlm_service()
    assert service.ready
    backend.failure = "reader_failed"
    assert service.state == "failed" and not service.ready
    assert service.snapshot()["fault_code"] == "reader_failed"
    assert await code_of(service.read([uri()])) == "reader_failed"
    assert backend.starts == 0
    await service.close()


async def test_capacity_counts_requests_the_boundary_admitted_before_their_body_parsed() -> None:
    service, _ = vlm_service()
    limit = service.settings.api.max_concurrent_requests
    service.bind_boundary_load(lambda: limit)
    capacity = service.capacity()
    assert capacity["requests_active"] == limit and capacity["requests_free"] == 0
    assert capacity["saturated"] is True
    await service.close()


async def test_close_during_an_on_demand_load_is_bounded_by_the_cleanup_timeout() -> None:
    base = settings_for(VLM)
    settings = base.model_copy(
        update={"api": base.api.model_copy(update={"cleanup_timeout_seconds": 0.2})}
    )

    class SlowStart(FakeBackend):
        async def start(self, *, deadline: float | None = None) -> None:
            await asyncio.sleep(30)

    backend = SlowStart(settings)
    service = OcrService(settings, backend)
    reading = asyncio.create_task(service.read([uri()]))
    await until(lambda: service.capacity()["loading"])
    started = asyncio.get_running_loop().time()
    await asyncio.wait_for(service.close(), 5.0)
    assert asyncio.get_running_loop().time() - started < 3.0
    assert await code_of(reading) in {"service_closed", "request_timeout"}
    assert service.state == "closed" and service.fault_code is None


async def test_drain_stops_admission_and_finishes_queued_work() -> None:
    service, backend = vlm_service()
    backend.gate = asyncio.Event()
    running = asyncio.create_task(service.read([uri()]))
    await until(lambda: backend.active == 1)
    service.begin_drain()
    assert service.state == "draining" and not service.ready
    assert not service.capacity()["accepting"]
    assert await code_of(service.read([uri()])) == "service_closed"
    backend.gate.set()
    assert (await running)[0].lines
    await until(lambda: backend.stops == 1)
    await service.close()
    assert service.state == "closed"


async def test_close_fails_queued_work_and_ends_running_batches() -> None:
    base = settings_for(VLM, resources__workers_per_gpu=1)
    # A short cleanup wait keeps the test fast; the profile value is validated elsewhere.
    settings = base.model_copy(
        update={"api": base.api.model_copy(update={"cleanup_timeout_seconds": 0.1})}
    )
    backend = FakeBackend(settings)
    service = OcrService(settings, backend)
    backend.gate = asyncio.Event()
    running = asyncio.create_task(service.read([uri()]))
    await until(lambda: backend.active == 1)
    queued = asyncio.create_task(service.read([uri()]))
    await until(lambda: service.snapshot()["pending_images"] == 1)
    closing = asyncio.create_task(service.close())
    assert await code_of(queued) == "service_closed"
    assert await code_of(running) == "service_closed"
    await closing
    assert backend.stops == 1 and backend.active == 0 and not backend.started


async def test_a_cancelled_caller_frees_its_request_slot_but_not_the_running_batch() -> None:
    service, backend = vlm_service()
    backend.gate = asyncio.Event()
    caller = asyncio.create_task(service.read([uri()]))
    try:
        await until(lambda: backend.active == 1)
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        await until(lambda: service.capacity()["requests_active"] == 0)
        assert service.capacity()["queue_depth"] == 1  # the batch still owns its image
    finally:
        backend.gate.set()
        await asyncio.gather(caller, return_exceptions=True)
        await service.close()
    assert service.capacity()["queue_depth"] == 0


# --- admission and capacity signals -----------------------------------------------------


async def test_capacity_reports_limits_headroom_and_saturation() -> None:
    service, backend = vlm_service()
    settings = service.settings
    idle = service.capacity()
    assert idle["accepting"] and not idle["saturated"] and not idle["loaded"]
    assert idle["requests_limit"] == settings.api.max_concurrent_requests
    assert idle["queue_limit"] == settings.max_queue_depth
    assert idle["slots_total"] == settings.resources.worker_count
    assert idle["queue_free"] == settings.max_queue_depth
    backend.gate = asyncio.Event()
    held = [
        asyncio.create_task(service.read([uri()]))
        for _ in range(settings.api.max_concurrent_requests)
    ]
    await until(lambda: service.capacity()["requests_active"] == len(held) and backend.active > 0)
    full = service.capacity()
    assert full["saturated"] and full["requests_free"] == 0 and full["loaded"]
    assert service.ready  # saturated is headroom, not health
    assert await code_of(service.read([uri()])) == "service_busy"
    backend.gate.set()
    await asyncio.gather(*held)
    await service.close()


async def test_the_queue_depth_limit_is_effective() -> None:
    service, backend = vlm_service(max_queue_depth=4, max_images_per_request=2)
    backend.gate = asyncio.Event()
    first = asyncio.create_task(service.read([uri(), uri()]))
    second = asyncio.create_task(service.read([uri(), uri()]))
    await until(lambda: service.capacity()["queue_depth"] == 4)
    assert await code_of(service.read([uri()])) == "service_busy"
    backend.gate.set()
    await asyncio.gather(first, second)
    await service.close()


async def test_the_line_cap_of_the_profile_is_effective() -> None:
    settings = settings_for(VLM, max_lines_per_image=1)
    rows = [{"bbox_2d": [0, 0, 10 * (n + 1), 10], "text_content": str(n)} for n in range(1, 4)]

    def answer(_: PreparedImage) -> dict[str, Any]:
        return {"text": json.dumps(rows), "finish_reason": "stop"}

    service = OcrService(settings, FakeBackend(settings, answer))
    (result,) = await service.read([uri()])
    assert len(result.lines) == 1 and result.truncated and not result.complete
    await service.close()


# --- concurrency (separate from acceptance) ---------------------------------------------


async def test_independent_requests_coalesce_into_one_batch() -> None:
    service, backend = vlm_service(
        resources__workers_per_gpu=1, max_batch_images=4, batch_window_seconds=0.1
    )
    results = await asyncio.gather(*(service.read([uri()]) for _ in range(3)))
    assert backend.batches == [3]
    assert [r[0].index for r in results] == [0, 0, 0]
    assert service.snapshot()["max_observed_batch"] == 3
    await service.close()


async def test_batches_run_on_several_slots_at_once() -> None:
    settings = settings_for(VLM, max_batch_images=2, batch_window_seconds=0.05)
    assert settings.resources.worker_count == 2
    backend = FakeBackend(settings, delay=0.2)
    service = OcrService(settings, backend)
    await asyncio.gather(*(service.read([uri(), uri()]) for _ in range(2)))
    assert backend.peak == 2 and service.snapshot()["max_active_batches"] == 2
    await service.close()


async def test_a_queue_is_shared_out_across_the_free_slots_not_given_to_one() -> None:
    settings = settings_for(VLM, max_batch_images=4, batch_window_seconds=0.05)
    backend = FakeBackend(settings, delay=0.1)
    service = OcrService(settings, backend)
    results = await service.read([uri() for _ in range(4)])
    assert [r.index for r in results] == [0, 1, 2, 3]
    assert sorted(backend.batches) == [2, 2] and backend.peak == 2
    await service.close()


async def test_the_slot_count_of_the_profile_bounds_the_overlap() -> None:
    settings = settings_for(VLM, resources__workers_per_gpu=1, max_batch_images=1)
    backend = FakeBackend(settings, delay=0.05)
    service = OcrService(settings, backend)
    await asyncio.gather(*(service.read([uri()]) for _ in range(3)))
    assert backend.peak == 1 and service.snapshot()["max_active_batches"] == 1
    assert backend.batches == [1, 1, 1]
    await service.close()


async def test_a_waiting_image_does_not_wait_for_the_whole_queue_to_finish() -> None:
    service, backend = vlm_service(max_batch_images=1)
    backend.gate = asyncio.Event()
    tasks = [asyncio.create_task(service.read([uri()])) for _ in range(2)]
    await until(lambda: backend.active == 2)  # both slots busy before any finishes
    backend.gate.set()
    await asyncio.gather(*tasks)
    await service.close()


# --- replica fit (decision 371) ---------------------------------------------------------


async def test_two_instances_share_no_state() -> None:
    first, backend_a = vlm_service()
    second, backend_b = vlm_service()
    backend_a.gate = asyncio.Event()
    held = asyncio.create_task(first.read([uri()]))
    await until(lambda: backend_a.active == 1)
    assert second.capacity()["queue_depth"] == 0 and not second.capacity()["loaded"]
    assert (await second.read([uri()]))[0].lines
    assert backend_b.starts == 1 and backend_a.starts == 1
    backend_a.gate.set()
    await held
    await first.close()
    await second.close()


@pytest.mark.parametrize("module", ["ocr_service.py", "ocr_server.py"])
def test_the_service_modules_hold_no_module_level_mutable_state(module: str) -> None:
    tree = ast.parse((ROOT / "src" / "image_correction" / module).read_text("utf-8"))
    for node in tree.body:
        assert not isinstance(node, ast.Global)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            assert not isinstance(value, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp))

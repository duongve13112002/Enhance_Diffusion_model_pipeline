from __future__ import annotations

import asyncio
import hashlib
import io
import threading
import time

import httpx
import pytest
from PIL import Image
from test_flux2_editor import flux_capabilities
from test_local_editor import capabilities, completed_result, failed_result, make_request

from image_correction.concurrency import (
    ServiceBusyError,
    ServiceDeadlineError,
    WorkerStartupTimeoutError,
)
from image_correction.editor_client import _request_metadata
from image_correction.editor_contracts import (
    ConcurrencyMode,
    EditorCapabilities,
    EditorResult,
    EditRequest,
)
from image_correction.editor_service import (
    EditorBatchObservation,
    EditorManagedService,
    create_editor_app,
    editor_service_config_from_settings,
    editor_service_from_settings,
)
from image_correction.editor_source_media import EditSourceOrientation
from image_correction.local_editor import EditorBackendRegistry, EditorWorkItem, LocalEditorError
from tests.config_factories import gguf_package_identity, make_editor_service_config


class TrackingBackend:
    backend_id = "sdxl_inpaint"

    def __init__(self, slot: int, tracker: dict[str, object]) -> None:
        self.slot = slot
        self.tracker = tracker
        self.loaded = False

    def compatibility_key(self, request: EditRequest) -> tuple[str, str]:
        return self.backend_id, request.capabilities.capability_id

    def edit_batch(self, work_items: tuple[EditorWorkItem, ...]) -> tuple[EditorResult, ...]:
        with self.tracker["lock"]:  # type: ignore[attr-defined]
            self.tracker["active"] = int(self.tracker["active"]) + 1
            self.tracker["max_active"] = max(
                int(self.tracker["max_active"]), int(self.tracker["active"])
            )
            self.tracker["batches"].append(  # type: ignore[attr-defined]
                (self.slot, tuple(item.request.request_id for item in work_items))
            )
        self.loaded = True
        try:
            self._wait_for_every_worker()
            if any("fail" in item.request.request_id for item in work_items):
                raise LocalEditorError("runtime_failed", "simulated device failure")
            time.sleep(
                0.25 if any("slow" in item.request.request_id for item in work_items) else 0.02
            )
            return tuple(
                completed_result(item.request)
                if "complete" in item.request.request_id
                else failed_result(item.request, "test_completed")
                for item in work_items
            )
        finally:
            with self.tracker["lock"]:  # type: ignore[attr-defined]
                self.tracker["active"] = int(self.tracker["active"]) - 1

    def _wait_for_every_worker(self) -> None:
        """Hold the first batch of each slot until every slot holds one (an overlap proof).

        Only a test that sets ``tracker["overlap_gate"]`` waits. The gate is a barrier of one
        party per worker, so it opens only if the scheduler really runs one batch per worker at
        the same time; a scheduler that serialized the batches leaves the gate shut and the wait
        times out, which fails the test. This replaces a race between request arrival and the
        short backend sleep, which a loaded runner can lose without any scheduler fault.
        """

        gate = self.tracker.get("overlap_gate")
        if gate is None:
            return
        with self.tracker["lock"]:  # type: ignore[attr-defined]
            first = self.slot not in self.tracker["gated_slots"]  # type: ignore[operator]
            self.tracker["gated_slots"].add(self.slot)  # type: ignore[attr-defined]
        if first:
            gate.wait(timeout=1.0)  # type: ignore[attr-defined]

    def unload(self) -> None:
        self.loaded = False
        with self.tracker["lock"]:  # type: ignore[attr-defined]
            self.tracker["unloads"].append(self.slot)  # type: ignore[attr-defined]


def tracker() -> dict[str, object]:
    return {
        "lock": threading.Lock(),
        "active": 0,
        "max_active": 0,
        "batches": [],
        "unloads": [],
        "gated_slots": set(),
        "overlap_gate": None,
    }


def service(
    worker_count: int,
    state: dict[str, object],
    *,
    batch_size: int = 2,
    batch_window_seconds: float = 0.03,
    max_output_bytes: int = 1_000_000,
    request_deadline_seconds: float = 2,
    worker_startup_timeout_seconds: float = 2.0,
    edit_source_orientation: EditSourceOrientation = "preserve_bytes",
) -> EditorManagedService:
    def factory(slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(TrackingBackend(slot, state))
        return registry

    return EditorManagedService(
        make_editor_service_config(
            edit_source_orientation=edit_source_orientation,
            max_image_bytes=1_000_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=2_000_000,
            max_output_bytes=max_output_bytes,
            max_queue_size=16,
            max_batch_size=batch_size,
            max_concurrent_requests=max(2, worker_count * 2),
            batch_window_seconds=batch_window_seconds,
            request_deadline_seconds=request_deadline_seconds,
            worker_startup_timeout_seconds=worker_startup_timeout_seconds,
            worker_count=worker_count,
        ),
        capabilities(max_concurrent_requests=max(2, worker_count * 2)),
        factory,
    )


@pytest.mark.parametrize("policy", ["preserve_bytes", "upright"])
def test_native_editor_applies_profile_before_dispatch(policy: EditSourceOrientation) -> None:
    exif = Image.Exif()
    exif[274] = 3
    request = make_request("complete-orientation")
    width = request.source.descriptor.size.width
    height = request.source.descriptor.size.height
    with io.BytesIO() as target:
        Image.new("RGB", (width, height), "red").save(target, format="PNG", exif=exif)
        source = target.getvalue()
    request = make_request("complete-orientation", source_bytes=source)
    instance = service(1, tracker(), edit_source_orientation=policy)
    try:
        result = instance.edit(request)
    finally:
        instance.close()
    assert result.provenance is not None
    record = result.provenance.source_orientation
    assert record is not None
    assert record.original_sha256 == hashlib.sha256(source).hexdigest()
    assert (record.sent_sha256 != record.original_sha256) == (policy == "upright")
    assert record.sent_size == record.displayed_size == (width, height)


def _capacity_one() -> EditorCapabilities:
    payload = capabilities().model_dump(mode="python")
    payload.update(
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        concurrency_evidence=None,
    )
    return EditorCapabilities.model_validate(payload)


def test_capacity_one_evidence_derives_a_truthful_single_request_service_config(
    project_root,
) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    config = editor_service_config_from_settings(resolved, capabilities=_capacity_one())
    assert config.max_batch_size == 1
    assert config.max_concurrent_requests == 1
    assert config.worker_count == 1


def test_flux_service_rejects_capacity_one_and_selector_mismatch(project_root) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)
    payload = flux_capabilities().model_dump(mode="python")
    payload.update(
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        concurrency_evidence=None,
    )
    capacity_one = EditorCapabilities.model_validate(payload)

    package = gguf_package_identity("flux2_klein_native_mask")
    with pytest.raises(LocalEditorError, match="non-sequential concurrency") as caught:
        editor_service_from_settings(resolved, capabilities=capacity_one, package_identity=package)
    assert caught.value.code == "unsupported"

    with pytest.raises(LocalEditorError, match="identity differ") as mismatch:
        editor_service_from_settings(resolved, capabilities=capabilities())
    assert mismatch.value.code == "capability_mismatch"


def test_qualification_only_authority_is_not_asgi_exposable() -> None:
    state = tracker()
    observed: list[EditorBatchObservation] = []

    def factory(slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(TrackingBackend(slot, state))
        return registry

    managed = EditorManagedService.for_concurrency_qualification(
        make_editor_service_config(
            max_image_bytes=1_000_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=2_000_000,
            max_output_bytes=1_000_000,
            max_queue_size=2,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0.03,
            request_deadline_seconds=2,
            worker_startup_timeout_seconds=2.0,
            worker_count=1,
        ),
        _capacity_one(),
        factory,
        batch_observer=observed.append,
    )
    try:
        results, errors = _run_concurrently(
            managed,
            ("qualification-request-1", "qualification-request-2"),
        )
        assert not errors and len(results) == 2
        assert len(observed) == 1
        assert set(observed[0].request_ids) == {
            "qualification-request-1",
            "qualification-request-2",
        }
        # R2 P2-A: every caller's service admission time is recorded in request order,
        # and each precedes the batch start.
        admitted = observed[0].admitted_monotonic
        assert len(admitted) == 2
        assert all(0 < value <= observed[0].started_monotonic for value in admitted)
        assert managed.recent_batch_observations() == (observed[0],)
        with pytest.raises(ValueError, match="qualification-only"):
            create_editor_app(managed)
    finally:
        managed.close()


def test_active_timeout_keeps_admission_until_the_batch_really_drains() -> None:
    """A caller that times out while its item is in an active batch keeps its admission.

    Ordering is controlled rather than raced: the sibling is queued first, the short
    caller joins inside the sibling's batch window, and the backend blocks until the short
    caller has timed out. The short deadline exceeds the window by a wide margin, so the
    item is always active (never still queued) when it expires.
    """

    base = _capacity_one()
    started = threading.Event()
    release = threading.Event()
    batches: list[set[str]] = []

    class BlockingBackend(TrackingBackend):
        def edit_batch(self, work_items):
            batches.append({item.request.request_id for item in work_items})
            started.set()
            assert release.wait(timeout=5)
            return tuple(completed_result(item.request) for item in work_items)

    def factory(slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(BlockingBackend(slot, tracker()))
        return registry

    managed = EditorManagedService.for_concurrency_qualification(
        make_editor_service_config(
            max_image_bytes=1_000_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=2_000_000,
            max_output_bytes=1_000_000,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            # The window only has to cover the short caller joining the queued sibling.
            batch_window_seconds=0.2,
            request_deadline_seconds=2,
            worker_startup_timeout_seconds=2.0,
            worker_count=1,
        ),
        base,
        factory,
        batch_observer=lambda _batch: None,
    )
    outcomes: dict[str, tuple[str, bool | None]] = {}

    def call(request_id: str, timeout: float) -> None:
        # Record rather than assert here: an assertion in a thread would be lost.
        try:
            managed.edit(
                make_request(request_id, active_capabilities=base),
                timeout_seconds=timeout,
            )
            outcomes[request_id] = ("completed", None)
        except ServiceDeadlineError as error:
            outcomes[request_id] = ("deadline", error.work_continues)

    sibling = threading.Thread(target=call, args=("active-sibling", 3.0))
    # Expires about 0.8 s after the batch starts at the end of the sibling's 0.2 s window.
    short = threading.Thread(target=call, args=("active-short", 1.0))
    try:
        sibling.start()
        queued_by = time.monotonic() + 2
        while managed.snapshot().queue_depth != 1:
            assert time.monotonic() < queued_by, "the sibling was never queued"
            time.sleep(0.001)
        short.start()
        assert started.wait(timeout=2)
        assert batches == [{"active-short", "active-sibling"}]
        short.join(timeout=3)
        assert not short.is_alive()
        # The short caller expired while its item was active, so the work continues.
        assert outcomes["active-short"] == ("deadline", True)
        with pytest.raises(ServiceBusyError):
            managed.edit(make_request("over-admission", active_capabilities=base))
        release.set()
        sibling.join(timeout=3)
        assert not sibling.is_alive()
        assert outcomes["active-sibling"] == ("completed", None)
        recovered = managed.edit(make_request("after-drain", active_capabilities=base))
        assert recovered.request_id == "after-drain"
    finally:
        release.set()
        managed.close()


def _run_concurrently(
    managed: EditorManagedService, request_ids: tuple[str, ...]
) -> tuple[list[EditorResult], list[BaseException]]:
    barrier = threading.Barrier(len(request_ids))
    results: list[EditorResult] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def run(request_id: str) -> None:
        try:
            # Only a common start: a loaded runner can take seconds to start all the threads.
            barrier.wait(timeout=10)
            result = managed.edit(
                make_request(request_id, active_capabilities=managed.capabilities)
            )
            with lock:
                results.append(result)
        except BaseException as error:
            with lock:
                errors.append(error)

    threads = [threading.Thread(target=run, args=(request_id,)) for request_id in request_ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=4)
    assert not any(thread.is_alive() for thread in threads)
    return results, errors


def test_one_device_forms_one_real_two_request_micro_batch() -> None:
    state = tracker()
    managed = service(1, state)

    results, errors = _run_concurrently(managed, ("request-1", "request-2"))

    assert not errors and len(results) == 2
    assert state["batches"] == [(0, ("request-2", "request-1"))] or state["batches"] == [
        (0, ("request-1", "request-2"))
    ]
    assert managed.snapshot().max_batch_size == 2
    assert not managed.model_resident
    managed.close()


@pytest.mark.parametrize("worker_count", [2, 4])
def test_multi_device_dynamic_workers_overlap_uneven_jobs(worker_count: int) -> None:
    state = tracker()
    state["overlap_gate"] = threading.Barrier(worker_count)
    managed = service(worker_count, state)
    request_ids = tuple(
        "request-slow" if index == 0 else f"request-{index}" for index in range(worker_count * 2)
    )

    results, errors = _run_concurrently(managed, request_ids)

    assert not errors, errors
    assert len(results) == len(request_ids)
    # The gate held every worker's first batch until all workers were inside a batch at once.
    assert int(state["max_active"]) >= worker_count
    used_slots = {slot for slot, _batch in state["batches"]}  # type: ignore[union-attr]
    assert len(used_slots) == worker_count
    assert managed.snapshot().max_active_batches >= 2
    assert not managed.model_resident
    assert managed.lifecycle_snapshot()["healthy"] is True
    managed.close()


def test_health_reports_a_scheduler_that_needs_a_restart(monkeypatch) -> None:
    # A native worker start failure keeps an unreleasable record; the editor service
    # must stop reporting healthy and refuse work until the process restarts.
    managed = service(1, tracker())
    scheduler = managed._scheduler
    assert managed.lifecycle_snapshot()["healthy"] is True
    real_start = threading.Thread.start
    failure = RuntimeError("can't start new thread")

    def start(self: threading.Thread) -> None:
        if self.name.startswith("inference-batch"):
            raise failure  # CPython leaves a native failure's thread unstarted.
        real_start(self)

    monkeypatch.setattr(threading.Thread, "start", start)
    try:
        with pytest.raises(RuntimeError) as caught:
            scheduler.submit(object(), key="editor", timeout_seconds=2.0)  # type: ignore[arg-type]
        assert caught.value is failure
        assert managed.lifecycle_snapshot()["healthy"] is False
        with pytest.raises(ServiceBusyError, match="restart"):
            scheduler.submit(object(), key="editor", timeout_seconds=30.0)  # type: ignore[arg-type]
    finally:
        # Test-owned teardown of the never-started double record.
        with scheduler._condition:
            scheduler._workers.clear()
            scheduler._unverified_workers.clear()
            scheduler._worker_done.clear()
        managed.close()


def test_one_device_failure_isolated_and_every_worker_unloads() -> None:
    state = tracker()
    managed = service(2, state, batch_size=1)

    _results, errors = _run_concurrently(managed, ("request-fail", "request-ok"))

    assert len(errors) == 1
    assert isinstance(errors[0], LocalEditorError)
    assert len(state["unloads"]) >= 2  # type: ignore[arg-type]
    recovered = managed.edit(
        make_request("request-recovery", active_capabilities=managed.capabilities)
    )
    assert recovered.request_id == "request-recovery"
    managed.close()
    assert not managed.model_resident


def test_short_caller_deadline_does_not_cancel_compatible_sibling() -> None:
    state = tracker()
    managed = service(1, state, batch_window_seconds=0.1)
    barrier = threading.Barrier(3)
    outcomes: list[str] = []

    def run(request_id: str, timeout: float) -> None:
        barrier.wait(timeout=2)
        try:
            result = managed.edit(
                make_request(request_id, active_capabilities=managed.capabilities),
                timeout_seconds=timeout,
            )
            outcomes.append(result.request_id)
        except ServiceDeadlineError:
            outcomes.append("expired")

    callers = [
        threading.Thread(target=run, args=("request-short", 0.15)),
        threading.Thread(target=run, args=("request-slow", 1.0)),
    ]
    try:
        for caller in callers:
            caller.start()
        barrier.wait(timeout=2)
        for caller in callers:
            caller.join(timeout=2)
        assert sorted(outcomes) == ["expired", "request-slow"]
        assert managed.snapshot().max_batch_size == 2
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_asgi_and_external_client_share_bounded_multipart_contract() -> None:
    state = tracker()
    managed = service(1, state)
    app = create_editor_app(managed, authorization_value="Bearer service-test")
    request = make_request(active_capabilities=managed.capabilities)
    assert request.native_mask is not None
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/v1/edit",
                headers={"Authorization": "Bearer service-test"},
                files=(
                    (
                        "metadata",
                        ("request.json", _request_metadata(request), "application/json"),
                    ),
                    ("source", ("source.png", request.source.data, "image/png")),
                    ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
                ),
            )
            assert response.status_code == 200
            assert response.json()["request_id"] == request.request_id
            denied = await client.get("/v1/service-info")
            assert denied.status_code == 401
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_editor_depth_admission_maps_existing_422_without_backend() -> None:
    state = tracker()
    managed = service(1, state)
    app = create_editor_app(managed, authorization_value="Bearer service-test")
    request = make_request(active_capabilities=managed.capabilities)
    assert request.native_mask is not None
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            result = await client.post(
                "/v1/edit",
                headers={"Authorization": "Bearer service-test"},
                files=(
                    (
                        "metadata",
                        ("request.json", b"[" * 33 + b"0" + b"]" * 33, "application/json"),
                    ),
                    ("source", ("source.png", request.source.data, "image/png")),
                    ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
                ),
            )
        assert result.status_code == 422
        assert result.json()["error"]["code"] == "invalid_request"
        assert state["batches"] == []
    finally:
        managed.close()


def _deadline_rounding_clock_reading(budget: float) -> float:
    """Return a CPython 3.12 Windows monotonic reading where ``(t + budget) - t > budget``.

    That clock is GetTickCount64() milliseconds with a 15.625 ms tick, so a handler that
    reads it twice inside one tick gets the same value twice. Just below a power of two
    seconds, the float sum rounds up by one unit in the last place.
    """

    for milliseconds in range(2_043_000, 2_048_000):
        reading = milliseconds * 1_000_000 / 1e9
        if (reading + budget) - reading > budget:
            return reading
    raise AssertionError("no rounding clock reading exists below 2**11 seconds")


def _post_edit_at(app: object, request: EditRequest, reading: float, monkeypatch) -> httpx.Response:
    assert request.native_mask is not None
    mask = request.native_mask.image.data

    async def post() -> httpx.Response:
        # Both loop-clock reads in the handler fall inside one coarse Windows clock tick.
        # Only this test's running loop is frozen; no other event loop is affected.
        monkeypatch.setattr(asyncio.get_running_loop(), "time", lambda: reading)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/v1/edit",
                headers={"Authorization": "Bearer service-test"},
                files=(
                    (
                        "metadata",
                        ("request.json", _request_metadata(request), "application/json"),
                    ),
                    ("source", ("source.png", request.source.data, "image/png")),
                    ("mask", ("mask.png", mask, "image/png")),
                ),
            )

    return asyncio.run(post())


def test_asgi_same_tick_deadline_rounding_is_not_an_invalid_request(monkeypatch) -> None:
    # R2 P2-B: the handler clamps ``deadline - loop.time()`` to the configured budget.
    state = tracker()
    managed = service(1, state)
    budget = managed.config.end_to_end_deadline_seconds
    control_reading = 2_040.0
    rounding_reading = _deadline_rounding_clock_reading(budget)
    assert (control_reading + budget) - control_reading == budget
    assert (rounding_reading + budget) - rounding_reading > budget
    seen: list[float] = []
    original_edit = managed.edit

    def spy_edit(request, *, timeout_seconds):  # type: ignore[no-untyped-def]
        seen.append(timeout_seconds)
        return original_edit(request, timeout_seconds=timeout_seconds)

    monkeypatch.setattr(managed, "edit", spy_edit)
    app = create_editor_app(managed, authorization_value="Bearer service-test")
    try:
        control = _post_edit_at(
            app,
            make_request("control-complete", active_capabilities=managed.capabilities),
            control_reading,
            monkeypatch,
        )
        assert control.status_code == 200, control.text
        rounding = _post_edit_at(
            app,
            make_request("rounding-complete", active_capabilities=managed.capabilities),
            rounding_reading,
            monkeypatch,
        )
        assert rounding.status_code == 200, rounding.text
        assert rounding.json()["request_id"] == "rounding-complete"
        # QA P3-9: exact on the control, clamped to exactly the budget on rounding.
        assert seen == [budget, budget]
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_asgi_deadline_covers_slow_request_stream_and_releases_admission() -> None:
    state = tracker()
    managed = service(
        1,
        state,
        batch_window_seconds=0,
        request_deadline_seconds=0.05,
        worker_startup_timeout_seconds=0.01,
    )
    app = create_editor_app(managed, authorization_value="Bearer service-test")
    request = make_request(active_capabilities=managed.capabilities)
    assert request.native_mask is not None
    prepared = httpx.Request(
        "POST",
        "http://test/v1/edit",
        files=(
            ("metadata", ("request.json", _request_metadata(request), "application/json")),
            ("source", ("source.png", request.source.data, "image/png")),
            ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
        ),
    )
    body = prepared.read()
    content_type = prepared.headers["content-type"]

    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.sleep(0.1)
            yield body

    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            timed_out = await client.post(
                "/v1/edit",
                headers={
                    "Authorization": "Bearer service-test",
                    "Content-Type": content_type,
                },
                content=SlowBody(),
            )
            assert timed_out.status_code == 504
            assert timed_out.json()["error"]["code"] == "deadline_exceeded"

            recovered = await client.post(
                "/v1/edit",
                headers={"Authorization": "Bearer service-test"},
                content=b"invalid-follow-up",
            )
            assert recovered.status_code == 422
            info = await client.get(
                "/v1/service-info",
                headers={"Authorization": "Bearer service-test"},
            )
            assert info.json()["active_endpoint_requests"] == 0
            assert info.json()["edit_source_orientation"] == managed.config.edit_source_orientation
    finally:
        managed.close()


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (WorkerStartupTimeoutError("test-owned cold start"), "startup_timed_out"),
        (ServiceDeadlineError("test-owned inference deadline"), "deadline_exceeded"),
    ],
)
@pytest.mark.asyncio
async def test_asgi_reports_worker_startup_timeout_separately_from_deadline(
    error: ServiceDeadlineError, code: str
) -> None:
    state = tracker()
    managed = service(1, state, request_deadline_seconds=3.0, worker_startup_timeout_seconds=4.0)
    observed: list[float] = []

    def failing_edit(_request: object, *, timeout_seconds: float | None = None) -> None:
        assert timeout_seconds is not None
        observed.append(timeout_seconds)
        raise error

    managed.edit = failing_edit  # type: ignore[method-assign]
    app = create_editor_app(managed, authorization_value="Bearer service-test")
    request = make_request("request-startup", active_capabilities=managed.capabilities)
    assert request.native_mask is not None
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/v1/edit",
                headers={"Authorization": "Bearer service-test"},
                files=(
                    (
                        "metadata",
                        ("request.json", _request_metadata(request), "application/json"),
                    ),
                    ("source", ("source.png", request.source.data, "image/png")),
                    ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
                ),
            )
        assert response.status_code == 504
        assert response.json()["error"]["code"] == code
        # The endpoint budget is startup plus inference, not inference alone.
        assert 3.0 < observed[0] <= 7.0
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_asgi_rejects_backend_candidate_over_raw_output_bound() -> None:
    state = tracker()
    managed = service(1, state, max_output_bytes=1)
    app = create_editor_app(managed, authorization_value="Bearer service-test")
    request = make_request("request-complete", active_capabilities=managed.capabilities)
    assert request.native_mask is not None
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/v1/edit",
                headers={"Authorization": "Bearer service-test"},
                files=(
                    (
                        "metadata",
                        ("request.json", _request_metadata(request), "application/json"),
                    ),
                    ("source", ("source.png", request.source.data, "image/png")),
                    ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
                ),
            )
            assert response.status_code == 429
            assert response.json() == {
                "error": {
                    "code": "resource_limited",
                    "message": "Editor request failed.",
                    "retryable": False,
                }
            }
            # Waiting cannot help an output over its limit: no Retry-After advice.
            assert "retry-after" not in response.headers
    finally:
        managed.close()


def _edit_files(request: EditRequest) -> tuple[tuple[str, tuple[str, bytes, str]], ...]:
    assert request.native_mask is not None
    return (
        ("metadata", ("request.json", _request_metadata(request), "application/json")),
        ("source", ("source.png", request.source.data, "image/png")),
        ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
    )


def _gated_service(gate: threading.Event, *, concurrent: int) -> EditorManagedService:
    class GatedBackend(TrackingBackend):
        def edit_batch(self, work_items: tuple[EditorWorkItem, ...]) -> tuple[EditorResult, ...]:
            assert gate.wait(timeout=15)
            return super().edit_batch(work_items)

    state = tracker()

    def factory(slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(GatedBackend(slot, state))
        return registry

    return EditorManagedService(
        make_editor_service_config(
            max_image_bytes=1_000_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=2_000_000,
            max_output_bytes=1_000_000,
            max_queue_size=16,
            max_batch_size=1,
            max_concurrent_requests=concurrent,
            batch_window_seconds=0.0,
            request_deadline_seconds=30.0,
            worker_startup_timeout_seconds=5.0,
            worker_count=1,
        ),
        _capacity_one() if concurrent == 1 else capabilities(max_concurrent_requests=concurrent),
        factory,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrent", [2, 1])
async def test_editor_signals_are_keyed_outside_the_cap_and_the_cap_refuses_with_retry_after(
    concurrent: int,
) -> None:
    """S1 (class 8/11/20), including the capacity-one shape: the listener no longer helps."""

    from image_correction.service_signal_front import SignalContext, SignalPolicy
    from image_correction.service_signals import Replication

    gate = threading.Event()
    managed = _gated_service(gate, concurrent=concurrent)
    signals = SignalContext(SignalPolicy(19, False, False), Replication(True, ()))
    app = create_editor_app(managed, authorization_value="Bearer service-test", signals=signals)
    auth = {"Authorization": "Bearer service-test"}
    requests = [
        make_request(f"request-complete-{index}", active_capabilities=managed.capabilities)
        for index in range(concurrent + 1)
    ]
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/ready")).status_code == 401
            assert (await client.get("/health")).status_code == 200
            held = [
                asyncio.create_task(
                    client.post("/v1/edit", headers=auth, files=_edit_files(request))
                )
                for request in requests[:concurrent]
            ]
            deadline = time.monotonic() + 10
            while (await client.get("/ready", headers=auth)).json()["requests_active"] < concurrent:
                assert time.monotonic() < deadline, "held requests were never admitted"
                await asyncio.sleep(0.01)
            refused = await client.post(
                "/v1/edit", headers=auth, files=_edit_files(requests[concurrent])
            )
            ready = await client.get("/ready", headers=auth)
            info = await client.get("/v1/service-info", headers=auth)
            gate.set()
            results = await asyncio.gather(*held)
    finally:
        gate.set()
        managed.close()
    assert refused.status_code == 429 and refused.headers["retry-after"] == "19"
    assert [item.status_code for item in results] == [200] * concurrent
    assert ready.status_code == 200 and ready.json()["saturated"] is True
    assert ready.json()["requests_limit"] == concurrent
    assert info.json()["signals"]["capacity"]["requests_limit"] == concurrent
    # The existing capacity key (pinned by qualification evidence) is untouched.
    assert info.json()["capacity"]["max_concurrent_requests"] == concurrent


@pytest.mark.asyncio
async def test_a_drained_editor_keeps_the_key_finishes_held_work_and_closes_proven() -> None:
    """S2: the drain is keyed; an unkeyed caller learns nothing; the close is proven."""

    from image_correction.service_drain import DrainController
    from image_correction.service_signal_front import SignalContext, SignalPolicy
    from image_correction.service_signals import Replication
    from tests.support.drain_checks import assert_draining_refusal, drain_finished

    gate = threading.Event()
    managed = _gated_service(gate, concurrent=1)
    drain = DrainController(deadline_seconds=30)
    signals = SignalContext(SignalPolicy(19, False, False), Replication(True, ()), drain)
    app = create_editor_app(managed, authorization_value="Bearer service-test", signals=signals)
    auth = {"Authorization": "Bearer service-test"}
    first, second = (
        make_request(f"request-complete-{index}", active_capabilities=managed.capabilities)
        for index in range(2)
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            held = asyncio.create_task(
                client.post("/v1/edit", headers=auth, files=_edit_files(first))
            )
            deadline = time.monotonic() + 10
            while (await client.get("/ready", headers=auth)).json()["requests_active"] < 1:
                assert time.monotonic() < deadline, "held request was never admitted"
                await asyncio.sleep(0.01)
            assert (await client.post("/v1/drain")).status_code == 401
            assert (await client.post("/v1/drain", headers=auth)).status_code == 202
            refused = await client.post("/v1/edit", headers=auth, files=_edit_files(second))
            assert_draining_refusal(refused, 19)
            unkeyed = await client.post("/v1/edit", files=_edit_files(second))
            assert unkeyed.status_code == 401
            gate.set()
            assert (await held).status_code == 200
            await drain_finished(drain)
    finally:
        gate.set()
        managed.close()
    assert drain.state == "closed"


@pytest.mark.asyncio
async def test_editor_admission_is_returned_by_a_refusal_a_failure_and_a_success() -> None:
    """S1 fix round 1 (class 13): the one capacity-one slot is free after every ending."""

    from image_correction.service_signal_front import SignalContext, SignalPolicy
    from image_correction.service_signals import Replication

    managed = service(1, tracker())
    signals = SignalContext(SignalPolicy(19, False, False), Replication(True, ()))
    app = create_editor_app(managed, authorization_value="Bearer service-test", signals=signals)
    auth = {"Authorization": "Bearer service-test"}
    request = make_request("request-complete", active_capabilities=managed.capabilities)

    async def active(client: httpx.AsyncClient) -> int:
        return int((await client.get("/ready", headers=auth)).json()["requests_active"])

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            invalid = await client.post(
                "/v1/edit",
                headers=auth,
                files={"metadata": ("request.json", b"{}", "application/json")},
            )
            assert 400 <= invalid.status_code < 500 and await active(client) == 0
            unauthorized = await client.post("/v1/edit", files=_edit_files(request))
            assert unauthorized.status_code == 401 and await active(client) == 0
            served = await client.post("/v1/edit", headers=auth, files=_edit_files(request))
            assert served.status_code == 200 and await active(client) == 0
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_a_closed_editor_service_is_not_ready_and_not_live() -> None:
    from image_correction.service_signal_front import SignalContext, SignalPolicy
    from image_correction.service_signals import Replication

    managed = service(1, tracker())
    signals = SignalContext(SignalPolicy(19, False, False), Replication(True, ()))
    app = create_editor_app(managed, authorization_value="Bearer service-test", signals=signals)
    managed.close()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        ready = await client.get("/ready", headers={"Authorization": "Bearer service-test"})
        health = await client.get("/health")
    assert ready.status_code == 503 and ready.json()["reason"] == "service_closed"
    # A closed service needs a restart: no advice to wait.
    assert "retry-after" not in ready.headers
    assert health.status_code == 503 and health.json()["status"] == "unhealthy"

"""CPU contract tests of the editor denoising-step telemetry seam (R2-P7 WP8, W4).

The seam runs backend step callback -> worker progress frame -> parent step clock ->
authenticated ``/v1/step-telemetry``. Pipelines here are labelled test doubles; no model,
GPU or child process is used (the spawned-fixture path is covered in
``test_editor_process.py``).
"""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from PIL import Image
from test_flux2_editor import (
    FakeFiniteResult,
    FakeGenerator,
    FakeTensor,
    NativePipeline,
    flux_capabilities,
)
from test_flux2_editor import backend_config as flux_backend_config
from test_local_editor import (  # noqa: F401  (fixture re-export)
    backend_config,
    capabilities,
    injected_snapshot_verifier,
    make_request,
    png,
)
from test_qwen21_editor import FakeTensor as QwenFakeTensor
from test_qwen21_editor import fake_torch as qwen_fake_torch

import image_correction.editor_process as process_module
from image_correction.editor_process import (
    EditorProcessAdapter,
    EditorProcessConfig,
    _StepClock,
    read_generation_frames,
)
from image_correction.editor_progress import (
    EditPhase,
    pipeline_step_total,
    report_denoise_step,
    report_edit_phase,
    step_reporting,
)
from image_correction.editor_service import (
    PHASE_TELEMETRY_SCHEMA,
    STEP_TELEMETRY_SCHEMA,
    EditorManagedService,
    create_editor_app,
)
from image_correction.editor_worker import _phase_writer, _progress_writer
from image_correction.editor_worker_protocol import (
    MAX_PROGRESS_STEPS,
    EditorWorkerProtocolError,
    encode_frame,
    envelope,
    parse_progress,
    progress_payload,
    read_frame,
)
from image_correction.flux2_editor import Flux2KleinNativeMaskBackend, Flux2RawInferenceItem
from image_correction.local_editor import (
    EditorBackendRegistry,
    EditorWorkItem,
    LocalEditorError,
    SdxlDiffusersBackend,
)
from image_correction.qwen21_editor import _finite_denoise_callback as qwen_denoise_callback
from tests.config_factories import make_editor_service_config
from tests.support.precision import cuda_allocator_double, precision_backends

LIMIT = 1_048_576


def _stream(*payloads: dict[str, object]) -> io.BytesIO:
    return io.BytesIO(b"".join(encode_frame(payload, LIMIT) for payload in payloads))


def test_report_without_a_reporter_is_a_no_op_and_validates_nothing() -> None:
    report_denoise_step(0, None)  # no reporter installed: never raises, never records


def test_step_reporting_forwards_validates_and_refuses_nesting() -> None:
    seen: list[tuple[int, int | None]] = []
    with step_reporting(lambda step, total: seen.append((step, total))):
        report_denoise_step(1, 3)
        report_denoise_step(2, None)
        with pytest.raises(ValueError, match="positive integer"):
            report_denoise_step(0, 3)
        with pytest.raises(ValueError, match="positive integer"):
            report_denoise_step(True, 3)
        with pytest.raises(ValueError, match="total"):
            report_denoise_step(1, 0)
        with (
            pytest.raises(RuntimeError, match="already installed"),
            step_reporting(lambda _step, _total: None),
        ):
            pass
    assert seen == [(1, 3), (2, None)]
    report_denoise_step(3, 3)  # uninstalled again after the block
    assert seen == [(1, 3), (2, None)]
    with pytest.raises(TypeError), step_reporting(None):  # type: ignore[arg-type]
        pass


@pytest.mark.parametrize(
    ("value", "expected"), [(4, 4), (1, 1), (0, None), (True, None), (2.0, None), (None, None)]
)
def test_pipeline_step_total_accepts_only_positive_integers(
    value: object, expected: int | None
) -> None:
    assert pipeline_step_total(SimpleNamespace(num_timesteps=value)) == expected
    assert pipeline_step_total(object()) is None


def test_progress_payload_round_trips_and_parser_refuses_drift() -> None:
    payload = progress_payload(5, steps_completed=3, call_step=2, total_steps=4)
    assert parse_progress(payload, 5, previous_steps=2) == (3, 2, 4)
    assert parse_progress(
        progress_payload(5, steps_completed=1, call_step=1, total_steps=None), 5, previous_steps=0
    ) == (1, 1, None)
    invalid = [
        ({"steps_completed": 4}, 2),  # skips a step
        ({"steps_completed": 2}, 2),  # repeats a step
        ({"call_step": 0}, 2),
        ({"total_steps": 1}, 2),  # call step beyond its own total
        ({"total_steps": MAX_PROGRESS_STEPS + 1}, 2),
        ({"call_step": True}, 2),
        ({"total_steps": 4.0}, 2),
    ]
    for override, previous in invalid:
        assert isinstance(override, dict)
        tampered = {**payload, **override}
        with pytest.raises(EditorWorkerProtocolError):
            parse_progress(tampered, 5, previous_steps=previous)
    with pytest.raises(EditorWorkerProtocolError):
        parse_progress({**payload, "extra": 1}, 5, previous_steps=2)
    with pytest.raises(EditorWorkerProtocolError):
        parse_progress(payload, 6, previous_steps=2)  # another generation
    with pytest.raises(EditorWorkerProtocolError):
        progress_payload(5, steps_completed=1, call_step=3, total_steps=2)


def test_worker_progress_writer_emits_consecutive_frames_and_withholds_bad_totals() -> None:
    wire = io.BytesIO()
    report = _progress_writer(wire, 9, LIMIT)
    report(1, 2)
    report(2, 2)
    report(1, 2)  # a second pipeline call restarts its own step index
    report(3, 2)  # inconsistent total from a backend: withheld, never fatal
    wire.seek(0)
    frames = [read_frame(wire, LIMIT) for _ in range(4)]
    parsed = []
    previous = 0
    for frame in frames:
        parsed.append(parse_progress(frame, 9, previous_steps=previous))
        previous = parsed[-1][0]
    assert parsed == [(1, 1, 2), (2, 2, 2), (3, 1, 2), (4, 3, None)]
    assert wire.read() == b""


@pytest.mark.parametrize("resident", [False, True])
def test_native_edit_phase_frames_measure_cold_and_reused_batches(resident: bool) -> None:
    wire = io.BytesIO()
    if not resident:
        wire.write(encode_frame(envelope(4, "ready"), LIMIT))
    with step_reporting(lambda *_args: None, phase_reporter=_phase_writer(wire, 4, LIMIT)):
        report_edit_phase(EditPhase.DENOISE)
        report_edit_phase(EditPhase.DENOISE)
        report_edit_phase(EditPhase.DECODE)
        report_edit_phase(EditPhase.ENCODE)
    result = envelope(4, "result", results=[])
    wire.write(encode_frame(result, LIMIT))
    wire.seek(0)
    clock = _StepClock(10.0, reused_worker=resident)
    times = iter((13.0, 17.0, 19.0))
    assert (
        read_generation_frames(
            wire,
            generation=4,
            limit=LIMIT,
            resident=resident,
            on_ready=lambda: setattr(clock, "ready_at", 11.0),
            on_progress=lambda *_args: None,
            on_phase=lambda phase: clock.phase_starts.__setitem__(phase, next(times)),
        )
        == result
    )
    clock.result_at = 20.0
    timing = clock.phases()
    assert timing.reused_worker is resident
    assert timing.startup_seconds == (None if resident else 1.0)
    assert (timing.conditioning_seconds, timing.denoise_seconds) == (2.0, 4.0)
    assert (timing.decode_seconds, timing.output_seconds) == (2.0, 1.0)


@pytest.mark.parametrize(
    "frames",
    [
        (envelope(1, "phase", phase="encoding"),),
        (envelope(1, "ready"), envelope(2, "phase", phase="denoising")),
        (envelope(1, "ready"), envelope(1, "phase", phase="unknown")),
        (
            envelope(1, "ready"),
            envelope(1, "phase", phase="encoding"),
            envelope(1, "phase", phase="denoising"),
        ),
    ],
)
def test_phase_frames_refuse_unordered_unbound_or_unknown_boundaries(
    frames: tuple[dict[str, object], ...],
) -> None:
    with pytest.raises(EditorWorkerProtocolError):
        read_generation_frames(
            _stream(*frames),
            generation=1,
            limit=LIMIT,
            on_ready=lambda: None,
            on_progress=lambda *_args: None,
        )


def test_read_generation_frames_reports_ready_steps_then_returns_the_result() -> None:
    events: list[object] = []
    result = envelope(4, "result", results=[])
    stream = _stream(
        envelope(4, "ready"),
        progress_payload(4, steps_completed=1, call_step=1, total_steps=2),
        progress_payload(4, steps_completed=2, call_step=2, total_steps=2),
        result,
    )
    terminal = read_generation_frames(
        stream,
        generation=4,
        limit=LIMIT,
        on_ready=lambda: events.append("ready"),
        on_progress=lambda *values: events.append(values),
    )
    assert terminal == result
    assert events == ["ready", (1, 1, 2), (2, 2, 2)]


def test_read_generation_frames_returns_a_non_ready_first_frame_unread() -> None:
    events: list[object] = []
    early_progress = progress_payload(4, steps_completed=1, call_step=1, total_steps=None)
    # Progress before readiness is never accepted: it raises at once with its own cause.
    with pytest.raises(EditorWorkerProtocolError, match="progress before readiness"):
        read_generation_frames(
            _stream(early_progress),
            generation=4,
            limit=LIMIT,
            on_ready=lambda: events.append("ready"),
            on_progress=lambda *values: events.append(values),
        )
    assert events == []
    error = envelope(4, "error", code="out_of_memory")
    assert (
        read_generation_frames(
            _stream(error),
            generation=4,
            limit=LIMIT,
            on_ready=lambda: events.append("ready"),
            on_progress=lambda *values: events.append(values),
        )
        == error
    )
    assert events == []


def test_read_generation_frames_refuses_skipped_steps_wrong_ready_and_frame_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def read(stream: io.BytesIO) -> dict[str, object]:
        return read_generation_frames(
            stream,
            generation=4,
            limit=LIMIT,
            on_ready=lambda: None,
            on_progress=lambda *_values: None,
        )

    with pytest.raises(EditorWorkerProtocolError):
        read(
            _stream(
                envelope(4, "ready"),
                progress_payload(4, steps_completed=2, call_step=2, total_steps=None),
            )
        )
    with pytest.raises(EditorWorkerProtocolError):
        read(_stream(envelope(3, "ready")))
    with pytest.raises(EditorWorkerProtocolError):
        read(_stream(envelope(4, "ready", extra=1)))
    monkeypatch.setattr(process_module, "MAX_PROGRESS_FRAMES", 2)
    frames = [
        progress_payload(4, steps_completed=index, call_step=index, total_steps=None)
        for index in (1, 2, 3)
    ]
    with pytest.raises(EditorWorkerProtocolError, match="exceeds its bound"):
        read(_stream(envelope(4, "ready"), *frames, envelope(4, "result", results=[])))


def test_step_clock_phases_and_intervals() -> None:
    clock = _StepClock()
    idle = clock.snapshot(0, 50.0)
    assert idle.phase == "idle" and idle.seconds_since_start is None
    clock = _StepClock(100.0)
    starting = clock.snapshot(2, 101.0)
    assert (starting.phase, starting.generation, starting.seconds_since_start) == (
        "starting",
        2,
        1.0,
    )
    assert starting.seconds_in_phase == 1.0 and starting.startup_seconds is None
    clock.ready_at = 103.0
    loaded = clock.snapshot(2, 104.5)
    assert loaded.phase == "loaded" and loaded.seconds_in_phase == 1.5
    assert loaded.startup_seconds == 3.0 and loaded.first_step_seconds is None
    clock.step(105.0, 1, 1, 3)
    denoising = clock.snapshot(2, 105.25)
    assert denoising.phase == "denoising" and denoising.seconds_in_phase == 0.25
    assert denoising.first_step_seconds == 2.0 and denoising.max_step_seconds is None
    assert denoising.mean_step_seconds is None
    clock.step(107.0, 2, 2, 3)
    clock.step(108.0, 3, 3, 3)
    decoding = clock.snapshot(2, 111.0)
    assert decoding.phase == "decoding" and decoding.seconds_in_phase == 3.0
    assert decoding.max_step_seconds == 2.0 and decoding.mean_step_seconds == 1.5
    assert (decoding.steps_completed, decoding.call_step, decoding.total_steps) == (3, 3, 3)
    clock.result_at = 112.0
    clock.completed = True
    finishing = clock.snapshot(2, 112.5)
    assert finishing.phase == "finishing" and finishing.tail_seconds == 4.0
    assert finishing.completed and finishing.seconds_since_start == 12.0
    clock.active = False
    stopped = clock.snapshot(2, 120.0)
    assert stopped.phase == "idle" and stopped.seconds_since_start == finishing.seconds_since_start
    assert stopped.max_step_seconds == 2.0 and stopped.tail_seconds == 4.0


def test_step_clock_unknown_total_stays_denoising() -> None:
    clock = _StepClock(0.0)
    clock.ready_at = 1.0
    clock.step(2.0, 1, 1, None)
    assert clock.snapshot(1, 3.0).phase == "denoising"


def _process_config(root: Path) -> EditorProcessConfig:
    return EditorProcessConfig(
        project_root=root,
        backend=backend_config(root, max_output_bytes=100_000),
        max_image_bytes=1_000_000,
        max_request_body_bytes=2_000_000,
        max_frame_bytes=LIMIT,
        max_output_bytes=100_000,
        max_batch_size=2,
        startup_timeout_seconds=5.0,
        request_timeout_seconds=5.0,
        shutdown_seconds=0.1,
        kill_seconds=1.0,
        memory_poll_seconds=0.2,
        cpu_threads=1,
    )


def test_adapter_telemetry_events_update_the_live_snapshot(project_tmp: Path) -> None:
    adapter = EditorProcessAdapter(_process_config(project_tmp))
    assert adapter.step_telemetry().phase == "idle"
    adapter._step_clock = _StepClock(0.0)  # the state a spawn installs
    adapter._telemetry_generation = 1
    adapter._telemetry_ready()
    adapter._telemetry_step(1, 1, 2)
    assert adapter.step_telemetry().phase == "denoising"
    adapter._telemetry_step(2, 2, 2)
    assert adapter.step_telemetry().phase == "decoding"
    adapter._telemetry_result(True)
    finishing = adapter.step_telemetry()
    assert finishing.phase == "finishing" and finishing.completed
    assert finishing.generation == 1 and finishing.steps_completed == 2
    adapter._telemetry_stopped()
    assert adapter.step_telemetry().phase == "idle"


@pytest.mark.asyncio
async def test_step_telemetry_route_is_authenticated_and_lists_process_workers(
    project_tmp: Path,
) -> None:
    def factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(EditorProcessAdapter(_process_config(project_tmp)))
        return registry

    managed = EditorManagedService(
        make_editor_service_config(
            max_image_bytes=1_000_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=2_000_000,
            max_output_bytes=100_000,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0.03,
            request_deadline_seconds=2.0,
            worker_startup_timeout_seconds=2.0,
            worker_count=2,
        ),
        capabilities(max_concurrent_requests=2),
        factory,
    )
    app = create_editor_app(managed, authorization_value="Bearer service-test")
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            denied = await client.get("/v1/step-telemetry")
            assert denied.status_code == 401
            wrong = await client.get(
                "/v1/step-telemetry", headers={"Authorization": "Bearer other"}
            )
            assert wrong.status_code == 401
            response = await client.get(
                "/v1/step-telemetry", headers={"Authorization": "Bearer service-test"}
            )
            assert (await client.get("/v1/phase-telemetry")).status_code == 401
            phases = await client.get(
                "/v1/phase-telemetry", headers={"Authorization": "Bearer service-test"}
            )
            assert phases.json() == {"schema_version": PHASE_TELEMETRY_SCHEMA, "recent_batches": []}
        assert response.status_code == 200
        body = response.json()
        assert body["schema_version"] == STEP_TELEMETRY_SCHEMA
        assert [worker["slot"] for worker in body["workers"]] == [0, 1]
        assert all(worker["phase"] == "idle" for worker in body["workers"])
        assert set(body["workers"][0]) == {
            "slot",
            "generation",
            "phase",
            "steps_completed",
            "call_step",
            "total_steps",
            "seconds_since_start",
            "seconds_in_phase",
            "startup_seconds",
            "first_step_seconds",
            "max_step_seconds",
            "mean_step_seconds",
            "tail_seconds",
            "completed",
        }
    finally:
        managed.close()


def test_sdxl_step_callback_reports_each_step_with_the_pipeline_total(project_tmp: Path) -> None:
    class Pipeline:
        vae = SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None)
        num_timesteps = 3

        def enable_model_cpu_offload(self, **_kwargs: object) -> None:
            return None

        def __call__(self, **kwargs: object) -> object:
            callback = kwargs["callback_on_step_end"]
            assert kwargs["callback_on_step_end_tensor_inputs"] == ["latents"]
            for index in range(3):
                tensors = {"latents": object()}
                returned = callback(self, index, 999 - index, tensors)  # type: ignore[operator]
                assert returned is tensors
            return SimpleNamespace(images=[Image.new("RGB", (8, 6), (4, 5, 6))])

    torch = SimpleNamespace(
        backends=precision_backends(),
        get_float32_matmul_precision=lambda: "highest",
        float16="fp16",
        Generator=lambda **_kwargs: SimpleNamespace(manual_seed=lambda _seed: object()),
        cuda=cuda_allocator_double(),
    )
    backend = SdxlDiffusersBackend(
        backend_config(project_tmp),
        pipeline_loader=lambda *_args, **_kwargs: Pipeline(),
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )
    seen: list[tuple[int, int | None]] = []
    with step_reporting(lambda step, total: seen.append((step, total))):
        backend.edit_batch((EditorWorkItem(make_request("request-1")),))
    assert seen == [(1, 3), (2, 3), (3, 3)]
    # Without a reporter the same callback is inert.
    backend.edit_batch((EditorWorkItem(make_request("request-2")),))
    assert seen == [(1, 3), (2, 3), (3, 3)]


@pytest.mark.parametrize(("total", "expected"), [(5, 5), (None, None)])
def test_flux_finite_callback_reports_after_the_finite_check(
    project_tmp: Path, total: int | None, expected: int | None
) -> None:
    pipeline = NativePipeline()
    if total is not None:
        pipeline.num_timesteps = total  # type: ignore[attr-defined]
    torch = SimpleNamespace(
        backends=precision_backends(),
        get_float32_matmul_precision=lambda: "highest",
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        flux_backend_config(project_tmp),
        pipeline_loader=lambda _config: (pipeline, cast(Any, torch)),
    )
    request = make_request(
        "flux-1",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=255),
    )
    seen: list[tuple[int, int | None]] = []
    with step_reporting(lambda step, step_total: seen.append((step, step_total))):
        backend.edit_batch((EditorWorkItem(request),))
    assert seen == [(1, expected)]


def test_flux_non_finite_latents_are_never_reported_as_a_step(project_tmp: Path) -> None:
    pipeline = NativePipeline()
    pipeline.mask_blend_finite = False
    torch = SimpleNamespace(
        backends=precision_backends(),
        get_float32_matmul_precision=lambda: "highest",
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        flux_backend_config(project_tmp),
        pipeline_loader=lambda _config: (pipeline, cast(Any, torch)),
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )
    seen: list[tuple[int, int | None]] = []
    with (
        step_reporting(lambda step, step_total: seen.append((step, step_total))),
        pytest.raises(LocalEditorError) as caught,
    ):
        backend.infer_raw_batch((item,))
    assert caught.value.code == "flux_non_finite_mask_blend"
    assert seen == []


@pytest.mark.parametrize(("total", "expected"), [(4, 4), (0, None), (None, None)])
def test_qwen_denoise_callback_reports_after_the_finite_check(
    total: int | None, expected: int | None
) -> None:
    # Labelled test doubles: the Qwen pipeline is a namespace with ``num_timesteps`` only.
    callback = qwen_denoise_callback(qwen_fake_torch())  # type: ignore[arg-type]
    pipeline = SimpleNamespace(num_timesteps=total)
    seen: list[tuple[int, int | None]] = []
    with step_reporting(lambda step, step_total: seen.append((step, step_total))):
        for index in range(2):
            tensors = {"latents": QwenFakeTensor()}
            assert callback(pipeline, index, 999 - index, tensors) is tensors
    assert seen == [(1, expected), (2, expected)]


def test_qwen_non_finite_or_missing_latents_are_never_reported() -> None:
    callback = qwen_denoise_callback(qwen_fake_torch())  # type: ignore[arg-type]
    pipeline = SimpleNamespace(num_timesteps=4)
    seen: list[tuple[int, int | None]] = []
    with step_reporting(lambda step, step_total: seen.append((step, step_total))):
        with pytest.raises(LocalEditorError) as non_finite:
            callback(pipeline, 0, 999, {"latents": QwenFakeTensor(finite=False)})
        with pytest.raises(LocalEditorError) as missing:
            callback(pipeline, 0, 999, {})
    assert non_finite.value.code == missing.value.code
    assert seen == []

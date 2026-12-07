"""Private fixed-entrypoint editor child: one batch, one result, then exit.

A launch with ``persistent`` serves supported edit batches until its parent closes the
pipe and reports its own memory after each result.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any, BinaryIO, TextIO

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .editor_progress import EditPhase
from .process_origin import require_parent_origin
from .sam3_process_ownership import establish_linux_parent_death
from .wait_limits import bounded_int32

# Bounds for the stderr failure diagnostic. The log is project-local and never returned to
# callers; it still excludes prompts, image bytes and paths beyond a frame's file name.
DIAGNOSTIC_TEXT_CHARACTERS = 240
DIAGNOSTIC_CAUSE_DEPTH = 3
_REDACTED = "<redacted-request-text>"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parent-pid", type=int, required=True)
    parser.add_argument("--generation", type=int, required=True)
    parser.add_argument("--launch", required=True)
    arguments = parser.parse_args()
    if sys.platform == "linux":
        establish_linux_parent_death(arguments.parent_pid)
    elif sys.platform != "win32":
        return 2
    wire_fd = os.dup(sys.stdout.fileno())
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    with os.fdopen(wire_fd, "wb", buffering=0) as wire:
        return _run_generation(arguments.launch, arguments.generation, sys.stdin.buffer, wire)


def _bounded_text(value: object, secrets: tuple[str, ...]) -> str:
    text = str(value)
    for secret in secrets:
        text = text.replace(secret, _REDACTED)
    text = " ".join(text.split())
    return text[:DIAGNOSTIC_TEXT_CHARACTERS]


def _innermost_frame(error: BaseException) -> str | None:
    traceback = error.__traceback__
    if traceback is None:
        return None
    while traceback.tb_next is not None:
        traceback = traceback.tb_next
    code = traceback.tb_frame.f_code
    return f"{Path(code.co_filename).name}:{traceback.tb_lineno}:{code.co_name}"


def failure_diagnostic(error: BaseException, code: str, secrets: tuple[str, ...] = ()) -> str:
    """Return one bounded JSON line describing a failed generation without request content.

    It names the envelope code, the exception chain types, their truncated messages with
    any request text replaced, and the innermost frame (file name, line, function) of
    each link, so a collapsed ``runtime_failed`` can be diagnosed from the worker log.
    """

    chain: list[dict[str, str | None]] = []
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and len(chain) < DIAGNOSTIC_CAUSE_DEPTH and id(current) not in seen:
        seen.add(id(current))
        chain.append(
            {
                "type": type(current).__name__,
                "code": getattr(current, "code", None)
                if isinstance(getattr(current, "code", None), str)
                else None,
                "message": _bounded_text(current, secrets),
                "frame": _innermost_frame(current),
            }
        )
        current = current.__cause__ or current.__context__
    return json.dumps(
        {"event": "editor_worker_failure", "envelope_code": code, "chain": chain},
        sort_keys=True,
    )


def _edit_request_text(requests: Any) -> tuple[str, ...]:
    """Collect the request text that failure diagnostics must redact, longest first."""

    return tuple(
        sorted(
            {
                text
                for request in requests
                for text in (
                    *(item.text for item in request.requirements),
                    *(item.text for item in request.preservation),
                    *(item.change_instruction for item in request.edits),
                    *(item.role_description for item in request.references),
                    *(() if request.transport_prompt is None else (request.transport_prompt,)),
                )
                if text
            },
            key=len,
            reverse=True,
        )
    )


def _measure_residency(torch: Any, device: str) -> Any:
    """Measure this child's memory; a child that cannot reports nothing (fail closed)."""

    from .process_memory import ProcessMemoryError, cuda_memory_facts, process_resident_bytes
    from .sam3_worker_protocol import WorkerResidencyReport

    try:
        cuda = cuda_memory_facts(torch, device)
        rss = process_resident_bytes()
    except ProcessMemoryError:
        return None
    return WorkerResidencyReport(rss, *(cuda if cuda is not None else (None,) * 3))


def _cap_warm_flux_allocator(torch: Any, gpu_id: int, budget: int, reserve: int) -> None:
    from .local_editor import LocalEditorError
    from .resource_admission import AdmissionError, allocator_fraction

    cuda = torch.cuda
    if cuda.memory_allocated(gpu_id) != 0:
        raise LocalEditorError("resource_limited", "The FLUX GPU allocator is not empty.")
    total = cuda.get_device_properties(gpu_id).total_memory
    try:
        fraction = allocator_fraction(budget, reserve, total, device_total_bytes=total)
    except AdmissionError as error:
        raise LocalEditorError(
            "resource_limited", "The FLUX budget plus reserve exceeds the device."
        ) from error
    cuda.set_per_process_memory_fraction(fraction, gpu_id)


def _progress_writer(
    wire: BinaryIO, generation: int, frame_limit: int
) -> Callable[[int, int | None], None]:
    """Forward each backend denoising step as one ``progress`` frame to the parent."""

    from .editor_worker_protocol import progress_payload, write_frame

    lock = threading.Lock()
    completed = 0

    def report(call_step: int, total_steps: int | None) -> None:
        nonlocal completed
        if total_steps is not None and call_step > total_steps:
            # Telemetry never fails a generation: an inconsistent total is withheld.
            total_steps = None
        with lock:
            payload = progress_payload(
                generation,
                steps_completed=completed + 1,
                call_step=call_step,
                total_steps=total_steps,
            )
            write_frame(wire, payload, frame_limit)
            completed += 1

    return report


def _phase_writer(wire: BinaryIO, generation: int, frame_limit: int) -> Callable[[EditPhase], None]:
    from .editor_worker_protocol import envelope, write_frame

    sent: set[EditPhase] = set()

    def report(phase: EditPhase) -> None:
        if phase not in sent:
            write_frame(wire, envelope(generation, "phase", phase=phase.value), frame_limit)
            sent.add(phase)

    return report


def _run_generation(
    launch_json: str,
    generation: int,
    source: BinaryIO,
    wire: BinaryIO,
    diagnostics: TextIO | None = None,
) -> int:
    """Run one trusted generation with injectable streams for CPU contract tests."""

    from .editor_failure import EDITOR_FAILURE_STATUS
    from .editor_process import EditorProcessConfig, project_editor_python
    from .editor_progress import step_reporting
    from .editor_worker_protocol import (
        envelope,
        parse_requests,
        read_frame,
        read_frame_or_eof,
        report_frame,
        result_payload,
        write_frame,
    )
    from .flux2_editor import (
        FLUX2_BACKEND_ID,
        Flux2BackendConfig,
        Flux2KleinNativeMaskBackend,
    )
    from .flux2_image_backend import Flux2ImageBackend
    from .local_editor import (
        EditorBackendRegistry,
        EditorWorkItem,
        SdxlBackendConfig,
        SdxlDiffusersBackend,
    )
    from .qwen21_editor import (
        QWEN21_BACKEND_ID,
        Qwen21BackendConfig,
        Qwen21ReferenceEditBackend,
    )
    from .reference_generation import REFERENCE_RUN_KIND, ReferenceGenerationLimits

    registry = None
    frame_limit = 128 * 1024 * 1024
    request_text: tuple[str, ...] = ()
    try:
        launch = loads_bounded(launch_json, max_depth=MAX_STORED_JSON_DEPTH)
        if set(launch) - {"qwen_diagnostic", "reference_generation"} != {
            "project_root",
            "backend_id",
            "backend",
            "max_image_bytes",
            "max_request_body_bytes",
            "max_frame_bytes",
            "max_output_bytes",
            "max_batch_size",
            "startup_timeout_seconds",
            "request_timeout_seconds",
            "shutdown_seconds",
            "memory_poll_seconds",
            "kill_seconds",
            "cpu_threads",
            "max_process_rss_bytes",
            "persistent",
        }:
            raise ValueError("invalid trusted editor worker launch")
        diagnostic = launch.get("qwen_diagnostic", False)
        if type(diagnostic) is not bool:
            raise ValueError("invalid diagnostic launch")
        persistent = launch["persistent"]
        if type(persistent) is not bool or (
            persistent
            and (diagnostic or launch["backend_id"] not in {"sdxl_inpaint", FLUX2_BACKEND_ID})
        ):
            raise ValueError("invalid persistent editor launch")
        root = Path(launch["project_root"]).resolve(strict=True)
        if (
            Path(sys.prefix).resolve() != (root / ".venv").resolve()
            or sys.prefix == sys.base_prefix
        ):
            raise ValueError("editor worker interpreter is not the project virtual environment")
        project_editor_python(root)
        # The parent's code, not the venv's editable install of another tree.
        require_parent_origin()
        raw_backend = launch["backend"]
        raw_backend["project_root"] = root
        backend_id = launch["backend_id"]
        backend: SdxlBackendConfig | Flux2BackendConfig | Qwen21BackendConfig
        if backend_id == FLUX2_BACKEND_ID:
            for name in (
                "component_snapshot_path",
                "transformer_gguf_path",
                "text_encoder_gguf_path",
            ):
                raw_backend[name] = Path(raw_backend[name])
            backend = Flux2BackendConfig(**raw_backend)
        elif backend_id == QWEN21_BACKEND_ID:
            for name in (
                "official_snapshot_path",
                "transformer_gguf_path",
                "text_encoder_path",
                "vae_path",
            ):
                raw_backend[name] = Path(raw_backend[name])
            backend = Qwen21BackendConfig(**raw_backend)
        elif backend_id == "sdxl_inpaint":
            raw_backend["snapshot_path"] = Path(raw_backend["snapshot_path"])
            backend = SdxlBackendConfig(**raw_backend)
        else:
            raise ValueError("editor worker backend is unsupported")
        config = EditorProcessConfig(
            project_root=root,
            backend=backend,
            max_image_bytes=launch["max_image_bytes"],
            max_request_body_bytes=launch["max_request_body_bytes"],
            max_frame_bytes=launch["max_frame_bytes"],
            max_output_bytes=launch["max_output_bytes"],
            max_batch_size=launch["max_batch_size"],
            startup_timeout_seconds=launch["startup_timeout_seconds"],
            request_timeout_seconds=launch["request_timeout_seconds"],
            memory_poll_seconds=launch["memory_poll_seconds"],
            shutdown_seconds=launch["shutdown_seconds"],
            kill_seconds=launch["kill_seconds"],
            cpu_threads=launch["cpu_threads"],
            max_process_rss_bytes=launch["max_process_rss_bytes"],
            persistent=persistent,
            reference_generation=(
                ReferenceGenerationLimits.from_wire(launch["reference_generation"])
                if "reference_generation" in launch
                else None
            ),
        )
        frame_limit = config.max_frame_bytes
        payload = read_frame(source, frame_limit)
        kind = payload.get("kind")
        reference_generation_request = kind == REFERENCE_RUN_KIND
        if kind == "run_generation" or reference_generation_request:
            # Redact selected and negative prompts in all outer failure diagnostics. A
            # reference row nests the generation request under ``request``.
            rows = [
                row.get("request")
                if reference_generation_request and isinstance(row, dict)
                else row
                for row in payload.get("requests", [])
            ]
            request_text = tuple(
                sorted(
                    {
                        text
                        for row in rows
                        if isinstance(row, dict)
                        for text in (row.get("prompt"), row.get("negative_prompt"))
                        if isinstance(text, str) and text
                    },
                    key=len,
                    reverse=True,
                )
            )
            if diagnostic:
                raise ValueError("Edit diagnostics cannot launch text generation")
            if persistent:
                raise ValueError("Persistent editor workers cannot launch text generation")
            if reference_generation_request:
                return _run_reference_generation(config, payload, generation, wire, frame_limit)
            return _run_text_generation(config, payload, generation, wire, frame_limit)
        requests = parse_requests(
            payload,
            generation,
            max_image_bytes=config.max_image_bytes,
            max_request_body_bytes=config.max_request_body_bytes,
        )
        request_text = _edit_request_text(requests)
        if len(requests) > config.max_batch_size:
            raise ValueError("editor worker batch exceeds its trusted capacity")
        from .resources import initialize_owned_torch_precision

        initialize_owned_torch_precision((config.backend.allow_tf32,), "editor_worker")
        import torch

        torch.set_num_threads(bounded_int32(config.cpu_threads))
        torch.set_num_interop_threads(bounded_int32(config.cpu_threads))
        registry = EditorBackendRegistry()
        backend_instance: (
            Flux2KleinNativeMaskBackend | Qwen21ReferenceEditBackend | SdxlDiffusersBackend
        )
        if isinstance(config.backend, Flux2BackendConfig):
            if persistent:
                backend_instance = Flux2KleinNativeMaskBackend(
                    config.backend, persistent_edits=True
                )
                for request in requests:
                    backend_instance.compatibility_key(request)
                if config.backend.safetensors_package_json is not None:
                    assert config.backend.gpu_id is not None
                    assert config.backend.vram_budget_bytes is not None
                    assert config.backend.vram_reserve_bytes is not None
                    _cap_warm_flux_allocator(
                        torch,
                        config.backend.gpu_id,
                        config.backend.vram_budget_bytes,
                        config.backend.vram_reserve_bytes,
                    )
            else:
                backend_instance = Flux2ImageBackend(config.backend)
                backend_instance.prepare_edit(requests)
        elif isinstance(config.backend, Qwen21BackendConfig):
            backend_instance = Qwen21ReferenceEditBackend(config.backend)
        else:
            backend_instance = SdxlDiffusersBackend(config.backend)
        registry.register(backend_instance)
        if diagnostic:
            from .qwen_condition_diagnostic import diagnostic_inference, diagnostic_preflight

            if not isinstance(backend_instance, Qwen21ReferenceEditBackend) or len(requests) != 1:
                raise ValueError("diagnostic launch requires one Qwen request")
            diagnostic_preflight(backend_instance, requests[0])
        elif isinstance(backend_instance, Qwen21ReferenceEditBackend):
            # Check request geometry and dynamic RoPE before loading any weights,
            # including direct worker invocations that bypass parent admission.
            for request in requests:
                backend_instance.position_budget(request)
        # Import, pipeline load, component verification and device placement are
        # complete, and no denoising step has run: the parent's startup deadline ends
        # here and its inference deadline begins.
        backend_instance.load()
        write_frame(wire, envelope(generation, "ready"), frame_limit)
        while True:
            with step_reporting(
                _progress_writer(wire, generation, frame_limit),
                phase_reporter=_phase_writer(wire, generation, frame_limit),
            ):
                if diagnostic:
                    assert isinstance(backend_instance, Qwen21ReferenceEditBackend)
                    result = diagnostic_inference(backend_instance, requests[0])
                    write_frame(
                        wire,
                        envelope(
                            generation, "result", diagnostic_result=result.model_dump(mode="json")
                        ),
                        frame_limit,
                    )
                else:
                    results = registry.edit_batch(
                        tuple(EditorWorkItem(request) for request in requests)
                    )
                    write_frame(wire, result_payload(results, generation), frame_limit)
            if not persistent:
                return 0
            device = "cpu" if config.backend.device == "cpu" else f"cuda:{config.backend.gpu_id}"
            write_frame(
                wire,
                report_frame(generation, _measure_residency(torch, device)),
                frame_limit,
            )
            # A persistent child serves batches until its parent closes the pipe.
            follow_up = read_frame_or_eof(source, frame_limit)
            if follow_up is None:
                return 0
            requests = parse_requests(
                follow_up,
                generation,
                max_image_bytes=config.max_image_bytes,
                max_request_body_bytes=config.max_request_body_bytes,
            )
            request_text = _edit_request_text(requests)
            if len(requests) > config.max_batch_size:
                raise ValueError("editor worker batch exceeds its trusted capacity")
    except Exception as error:
        code = getattr(error, "code", "runtime_failed")
        if isinstance(error, MemoryError):
            code = "out_of_memory"
        if type(code) is not str or code not in EDITOR_FAILURE_STATUS:
            code = "runtime_failed"
        with suppress(Exception):
            stream = sys.stderr if diagnostics is None else diagnostics
            stream.write(failure_diagnostic(error, code, request_text) + "\n")
            stream.flush()
        with suppress(OSError, RuntimeError, ValueError):
            write_frame(wire, envelope(generation, "error", code=code), frame_limit)
        return 1
    finally:
        if registry is not None:
            with suppress(Exception):
                registry.unload()


def _run_text_generation(
    config: Any, payload: dict[str, Any], generation: int, wire: Any, frame_limit: int
) -> int:
    """Text-only work uses the same transient process owner and model loader as Edit."""
    import time

    from .editor_progress import step_reporting
    from .editor_worker_protocol import envelope, write_frame
    from .flux2_editor import Flux2BackendConfig
    from .flux2_image_backend import Flux2ImageBackend
    from .image_generation import GenerationError, GenerationWorkItem, parse_generation_requests
    from .qwen21_editor import Qwen21BackendConfig, Qwen21ReferenceEditBackend
    from .resources import initialize_owned_torch_precision

    if not isinstance(config.backend, (Qwen21BackendConfig, Flux2BackendConfig)):
        raise GenerationError("unsupported_runtime", 503)
    requests = parse_generation_requests(payload, generation)
    if sum(request.n for request in requests) > config.max_batch_size:
        raise GenerationError("generation_batch_capacity", 429)
    initialize_owned_torch_precision((config.backend.allow_tf32,), "editor_worker")
    import torch

    torch.set_num_threads(bounded_int32(config.cpu_threads))
    torch.set_num_interop_threads(bounded_int32(config.cpu_threads))
    backend: Qwen21ReferenceEditBackend | Flux2ImageBackend
    if isinstance(config.backend, Flux2BackendConfig):
        backend = Flux2ImageBackend(config.backend)
        backend.select_regular()
    else:
        backend = Qwen21ReferenceEditBackend(config.backend)
    try:
        for request in requests:
            backend.validate_generation(request)
        backend.load()
        write_frame(wire, envelope(generation, "ready"), frame_limit)
        with step_reporting(_progress_writer(wire, generation, frame_limit)):
            results = backend.generate_batch(
                tuple(
                    GenerationWorkItem(request, time.monotonic() + config.request_timeout_seconds)
                    for request in requests
                )
            )
        write_frame(
            wire,
            envelope(
                generation,
                "result",
                generation_results=[result.model_dump(mode="json") for result in results],
            ),
            frame_limit,
        )
        return 0
    finally:
        backend.unload()


def _run_reference_generation(
    config: Any, payload: dict[str, Any], generation: int, wire: Any, frame_limit: int
) -> int:
    """Generate from ordered references (``canvas=none``): one request, no source or mask."""
    import time

    from .editor_progress import step_reporting
    from .editor_worker_protocol import envelope, write_frame
    from .flux2_editor import Flux2BackendConfig
    from .flux2_image_backend import Flux2ImageBackend
    from .image_generation import GenerationError
    from .qwen21_editor import Qwen21BackendConfig, Qwen21ReferenceEditBackend
    from .reference_generation import ReferenceGenerationWorkItem, parse_reference_requests
    from .resources import initialize_owned_torch_precision

    if not isinstance(config.backend, (Qwen21BackendConfig, Flux2BackendConfig)):
        raise GenerationError("unsupported_runtime", 503)
    parsed = parse_reference_requests(
        payload,
        generation,
        max_image_bytes=config.max_image_bytes,
        max_request_body_bytes=config.max_request_body_bytes,
    )
    if len(parsed) != 1:
        # Pipeline conditioning is shared across a batch, so requests never share one.
        raise GenerationError("incompatible_batch")
    request, references = parsed[0]
    if request.n > config.max_batch_size:
        raise GenerationError("generation_batch_capacity", 429)
    initialize_owned_torch_precision((config.backend.allow_tf32,), "editor_worker")
    import torch

    torch.set_num_threads(bounded_int32(config.cpu_threads))
    torch.set_num_interop_threads(bounded_int32(config.cpu_threads))
    backend: Qwen21ReferenceEditBackend | Flux2ImageBackend
    if isinstance(config.backend, Flux2BackendConfig):
        backend = Flux2ImageBackend(
            config.backend, reference_generation=config.reference_generation
        )
        backend.select_regular()
    else:
        backend = Qwen21ReferenceEditBackend(
            config.backend, reference_generation=config.reference_generation
        )
    try:
        backend.validate_reference_generation(request)
        backend.load()
        write_frame(wire, envelope(generation, "ready"), frame_limit)
        with step_reporting(_progress_writer(wire, generation, frame_limit)):
            results = backend.reference_generate_batch(
                (
                    ReferenceGenerationWorkItem(
                        request, references, time.monotonic() + config.request_timeout_seconds
                    ),
                )
            )
        write_frame(
            wire,
            envelope(
                generation,
                "result",
                generation_results=[result.model_dump(mode="json") for result in results],
            ),
            frame_limit,
        )
        return 0
    finally:
        backend.unload()


if __name__ == "__main__":
    raise SystemExit(main())

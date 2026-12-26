"""Deadline-bounded ownership of transient local-editor compute children."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, BinaryIO, cast
from uuid import uuid4

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.wait_limits import bounded_wait

from .auto_reference_access import AutomaticReferenceImage
from .concurrency import ServiceDeadlineError, WorkerStartupTimeoutError
from .editor_contracts import (
    EditorResult,
    EditorResultStatus,
    EditRequest,
    MaskTransport,
    reference_input_manifest,
)
from .editor_failure import EDITOR_FAILURE_STATUS
from .editor_progress import EditPhase
from .editor_worker_protocol import (
    MAX_BATCH_ITEMS,
    MAX_PROGRESS_FRAMES,
    EditorWorkerProtocolError,
    batch_payload,
    check_envelope,
    encode_frame,
    minimum_result_frame_bytes,
    parse_phase,
    parse_progress,
    parse_report,
    parse_results,
    read_frame,
    validate_limit,
)
from .flux2_editor import (
    FLUX2_BACKEND_ID,
    Flux2BackendConfig,
    Flux2KleinNativeMaskBackend,
)
from .flux2_image_backend import Flux2ImageBackend
from .image_generation import (
    GenerationError,
    GenerationRequest,
    GenerationResult,
    GenerationWorkItem,
    generation_batch_payload,
)
from .linux_process_ownership import (
    FIRST_INHERITABLE_DESCRIPTOR,
    LinuxLaunchError,
    LinuxOwnedProcess,
)
from .local_editor import (
    BackendCompatibilityKey,
    EditorWorkItem,
    LocalEditorError,
    SdxlBackendConfig,
    SdxlDiffusersBackend,
)
from .owned_service_events import emit_timeline
from .paths import managed_worker_environment_paths, resolve_project_path, resolve_project_root
from .process_origin import child_origin_environment
from .qwen21_editor import (
    QWEN21_BACKEND_ID,
    Qwen21BackendConfig,
    Qwen21PositionBudget,
    Qwen21ReferenceEditBackend,
)
from .reference_generation import (
    ReferenceGenerationLimits,
    ReferenceGenerationRequest,
    ReferenceGenerationWorkItem,
    reference_batch_payload,
)
from .resource_envelope import validate_managed_cuda_environment
from .sam3_process_ownership import (
    ProcessOwnershipError,
    WindowsJob,
    WindowsOwnedProcess,
)
from .sam3_worker_protocol import WorkerResidencyReport


@dataclass(frozen=True, slots=True)
class EditorProcessConfig:
    """Trusted process settings; inference callers cannot alter them."""

    project_root: Path
    backend: SdxlBackendConfig | Flux2BackendConfig | Qwen21BackendConfig
    max_image_bytes: int
    max_request_body_bytes: int
    max_frame_bytes: int
    max_output_bytes: int
    max_batch_size: int
    # Spawn-to-ready budget; ``request_timeout_seconds`` then bounds ready-to-result.
    startup_timeout_seconds: float
    request_timeout_seconds: float
    memory_poll_seconds: float
    shutdown_seconds: float
    kill_seconds: float
    cpu_threads: int
    max_process_rss_bytes: int | None = None
    # R3 GEN-WIRE: limits of the ``canvas=none`` capability; ``None`` leaves it disabled in
    # the admission backend and the child. Outside the backend configuration on purpose.
    reference_generation: ReferenceGenerationLimits | None = None
    # Warm pool: the child serves further supported edit batches until it is
    # unloaded and reports its own memory after every result. Off: one child per batch.
    persistent: bool = False

    def __post_init__(self) -> None:
        if type(self.persistent) is not bool:
            raise ValueError("editor persistent flag must be a strict boolean")
        if self.persistent and not (
            isinstance(self.backend, SdxlBackendConfig)
            or (
                isinstance(self.backend, Flux2BackendConfig)
                and self.backend.device == "cuda"
                and self.reference_generation is None
            )
        ):
            raise ValueError("persistent editor requires SDXL or CUDA FLUX native-mask edit")
        root = resolve_project_root(self.project_root)
        object.__setattr__(self, "project_root", root)
        if self.backend.project_root != root:
            raise ValueError("editor backend and process roots differ")
        if self.reference_generation is not None and (
            not isinstance(self.reference_generation, ReferenceGenerationLimits)
            or isinstance(self.backend, SdxlBackendConfig)
        ):
            raise ValueError("editor reference generation limits are invalid")
        validate_limit(self.max_frame_bytes)
        for integer_value in (
            self.max_image_bytes,
            self.max_request_body_bytes,
            self.max_output_bytes,
            self.max_batch_size,
            self.cpu_threads,
        ):
            if type(integer_value) is not int or integer_value < 1:
                raise ValueError("editor process integer limits must be positive")
        if self.max_image_bytes > self.max_request_body_bytes:
            raise ValueError("editor image limit exceeds request-body capacity")
        if self.max_batch_size > MAX_BATCH_ITEMS:
            raise ValueError("editor process batch size exceeds protocol capacity")
        if (
            minimum_result_frame_bytes(
                max_output_bytes=self.max_output_bytes,
                max_batch_size=self.max_batch_size,
            )
            > self.max_frame_bytes
        ):
            raise ValueError("editor result batch exceeds frame capacity")
        if self.backend.max_output_bytes != self.max_output_bytes:
            raise ValueError("editor backend and process output bounds differ")
        for time_value in (
            self.startup_timeout_seconds,
            self.request_timeout_seconds,
            self.memory_poll_seconds,
            self.shutdown_seconds,
            self.kill_seconds,
        ):
            if (
                isinstance(time_value, bool)
                or not isinstance(time_value, (int, float))
                or not math.isfinite(time_value)
                or time_value <= 0
            ):
                raise ValueError("editor process time limits are invalid")
        # No source ceiling on a deadline or a thread count (decision 315): the profile chooses.
        if self.max_process_rss_bytes is not None and (
            type(self.max_process_rss_bytes) is not int or self.max_process_rss_bytes < 1 << 30
        ):
            raise ValueError("editor process RAM budget is invalid")


@dataclass(frozen=True, slots=True)
class EditorProcessSnapshot:
    generation: int
    generations_reaped: int
    compute_child_alive: bool
    compute_child_reaped: bool
    cleanup_verified: bool
    healthy: bool
    ownership: str
    exit_reason: str | None
    exit_code: int | None
    termination_escalated: bool
    io_worker_alive: bool
    last_startup_seconds: float | None
    last_inference_seconds: float | None


@dataclass(frozen=True, slots=True)
class EditorStepTelemetry:
    """Live denoising-step timing of the current (or last) compute generation.

    Times are parent-side receive times of the worker's frames, measured on this
    process's monotonic clock; ``seconds_since_start`` and ``seconds_in_phase`` are
    computed when the snapshot is taken, so a remote observer needs no clock sync.
    Phases: ``idle`` (no child), ``starting`` (spawned, model loading), ``loaded``
    (ready, before the first step), ``denoising``, ``decoding`` (the last step of a
    call is done, the result is not), ``finishing`` (result received, child stopping).
    """

    generation: int
    phase: str
    steps_completed: int
    call_step: int | None
    total_steps: int | None
    seconds_since_start: float | None
    seconds_in_phase: float | None
    startup_seconds: float | None
    first_step_seconds: float | None
    max_step_seconds: float | None
    mean_step_seconds: float | None
    tail_seconds: float | None
    completed: bool


@dataclass(frozen=True, slots=True)
class EditorPhaseTelemetry:
    """Parent-clock intervals for a batch. Missing boundaries remain unknown."""

    reused_worker: bool
    startup_seconds: float | None
    conditioning_seconds: float | None
    denoise_seconds: float | None
    decode_seconds: float | None
    output_seconds: float | None
    teardown_seconds: float | None


class _StepClock:
    """Mutable telemetry of one generation; guarded by the adapter's telemetry lock."""

    __slots__ = (
        "active",
        "call_step",
        "completed",
        "first_step_at",
        "last_step_at",
        "max_interval",
        "phase_starts",
        "ready_at",
        "result_at",
        "reused_worker",
        "started_at",
        "steps",
        "teardown_seconds",
        "total",
    )

    def __init__(self, started_at: float | None = None, *, reused_worker: bool = False) -> None:
        self.active = started_at is not None
        self.started_at = started_at
        self.ready_at: float | None = None
        self.first_step_at: float | None = None
        self.last_step_at: float | None = None
        self.result_at: float | None = None
        self.steps = 0
        self.call_step: int | None = None
        self.total: int | None = None
        self.max_interval: float | None = None
        self.completed = False
        self.reused_worker = reused_worker
        self.phase_starts: dict[EditPhase, float] = {}
        self.teardown_seconds: float | None = None

    def step(self, at: float, steps: int, call_step: int, total: int | None) -> None:
        if self.last_step_at is not None:
            interval = at - self.last_step_at
            self.max_interval = (
                interval if self.max_interval is None else max(self.max_interval, interval)
            )
        if self.first_step_at is None:
            self.first_step_at = at
        self.last_step_at = at
        self.steps = steps
        self.call_step = call_step
        self.total = total

    def snapshot(self, generation: int, now: float) -> EditorStepTelemetry:
        if not self.active:
            phase, since = "idle", None
        elif self.result_at is not None:
            phase, since = "finishing", self.result_at
        elif self.ready_at is None:
            phase, since = "starting", self.started_at
        elif self.last_step_at is None:
            phase, since = "loaded", self.ready_at
        elif self.total is not None and self.call_step == self.total:
            phase, since = "decoding", self.last_step_at
        else:
            phase, since = "denoising", self.last_step_at
        mean = None
        if self.steps >= 2 and self.first_step_at is not None and self.last_step_at is not None:
            mean = (self.last_step_at - self.first_step_at) / (self.steps - 1)
        return EditorStepTelemetry(
            generation=generation,
            phase=phase,
            steps_completed=self.steps,
            call_step=self.call_step,
            total_steps=self.total,
            seconds_since_start=(
                None
                if self.started_at is None
                else (self.result_at if self.result_at is not None else now) - self.started_at
            ),
            seconds_in_phase=None if since is None else now - since,
            startup_seconds=None
            if self.reused_worker
            else _interval(self.started_at, self.ready_at),
            first_step_seconds=_interval(self.ready_at, self.first_step_at),
            max_step_seconds=self.max_interval,
            mean_step_seconds=mean,
            tail_seconds=_interval(self.last_step_at, self.result_at),
            completed=self.completed,
        )

    def phases(self) -> EditorPhaseTelemetry:
        return EditorPhaseTelemetry(
            reused_worker=self.reused_worker,
            startup_seconds=None
            if self.reused_worker
            else _interval(self.started_at, self.ready_at),
            conditioning_seconds=_interval(self.ready_at, self.phase_starts.get(EditPhase.DENOISE)),
            denoise_seconds=_interval(
                self.phase_starts.get(EditPhase.DENOISE), self.phase_starts.get(EditPhase.DECODE)
            ),
            decode_seconds=_interval(
                self.phase_starts.get(EditPhase.DECODE), self.phase_starts.get(EditPhase.ENCODE)
            ),
            output_seconds=_interval(self.phase_starts.get(EditPhase.ENCODE), self.result_at),
            teardown_seconds=self.teardown_seconds,
        )


def _interval(start: float | None, end: float | None) -> float | None:
    return None if start is None or end is None else end - start


def read_generation_frames(
    stream: BinaryIO,
    *,
    generation: int,
    limit: int,
    on_ready: Callable[[], None],
    on_progress: Callable[[int, int, int | None], None],
    on_phase: Callable[[EditPhase], None] | None = None,
    resident: bool = False,
) -> dict[str, Any]:
    """Read ``ready``, any bounded ``progress`` frames, then return the terminal frame.

    A first frame other than ``ready`` (an early error, or a result without readiness)
    is returned unread so the caller applies its own checks. Progress before readiness
    is never accepted and raises a protocol error at once, before any trailing frame
    can mask the cause. A ``resident`` child is already ready and never repeats it.
    """

    if not resident:
        first = read_frame(stream, limit)
        if first.get("kind") in {"progress", "phase"}:
            raise EditorWorkerProtocolError("editor worker sent progress before readiness")
        if first.get("kind") != "ready":
            return first
        check_envelope(first, generation, "ready", set())
    on_ready()
    steps = 0
    phase_order = tuple(EditPhase)
    last_phase = -1
    while True:
        frame = read_frame(stream, limit)
        if frame.get("kind") == "phase":
            phase = parse_phase(frame, generation)
            index = phase_order.index(phase)
            if index <= last_phase:
                raise EditorWorkerProtocolError("editor worker phase order is invalid")
            last_phase = index
            if on_phase is not None:
                on_phase(phase)
            continue
        if frame.get("kind") != "progress":
            return frame
        if steps >= MAX_PROGRESS_FRAMES:
            raise EditorWorkerProtocolError("editor worker progress stream exceeds its bound")
        steps, call_step, total = parse_progress(frame, generation, previous_steps=steps)
        on_progress(steps, call_step, total)


def project_editor_python(root: Path) -> Path:
    """Resolve the isolated project interpreter used by editor children."""

    venv = resolve_project_path(root, ".venv", require_exists=True)
    directory_name = "Scripts" if sys.platform == "win32" else "bin"
    executable_name = "python.exe" if sys.platform == "win32" else "python"
    directory = resolve_project_path(root, venv / directory_name, require_exists=True)
    configuration = resolve_project_path(root, venv / "pyvenv.cfg", require_exists=True)
    values = dict(
        line.lower().strip().split("=", 1)
        for line in configuration.read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    values = {key.strip(): value.strip() for key, value in values.items()}
    executable = directory / executable_name
    if values.get("include-system-site-packages") != "false" or not executable.is_file():
        raise LocalEditorError(
            "setup_required",
            "Local editor requires the project .venv.",
        )
    return executable


def project_editor_environment(config: EditorProcessConfig) -> dict[str, str]:
    """Build a credential-free offline environment with project-local caches."""

    root = config.project_root
    if config.backend.device == "cuda":
        validate_managed_cuda_environment()
    system_environment_names = ["SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "LANG", "LC_ALL"]
    if sys.platform == "win32":
        # NVML initialization used by runtime/resource evidence needs the
        # Windows NVIDIA installation root while project caches remain local.
        system_environment_names.append("PROGRAMFILES")
    environment: dict[str, str] = {}
    for name in system_environment_names:
        if name in os.environ and name.casefold() not in {key.casefold() for key in environment}:
            environment[name] = os.environ[name]
    environment.update(
        managed_worker_environment_paths(
            root,
            os.environ.get("IMAGE_CORRECTION_MANAGED_CACHE_ROOT", ".cache/editor"),
            os.environ.get("IMAGE_CORRECTION_MANAGED_TEMP_ROOT", ".tmp/editor"),
            cache_leaves={
                "HF_HOME": "huggingface",
                "HF_HUB_CACHE": "huggingface/hub",
                "HF_XET_CACHE": "huggingface/xet",
                "TORCH_HOME": "torch",
                "XDG_CACHE_HOME": "xdg",
                "CUDA_CACHE_PATH": "cuda",
                "PYTHONPYCACHEPREFIX": "pycache",
                "USERPROFILE": "home",
                "APPDATA": "appdata",
                "LOCALAPPDATA": "localappdata",
                "TRITON_CACHE_DIR": "triton",
                "TORCHINDUCTOR_CACHE_DIR": "inductor",
            },
        )
    )
    executable = project_editor_python(root)
    search_path = [str(executable.parent)]
    if sys.platform == "win32" and environment.get("SystemRoot"):
        search_path.append(str(Path(environment["SystemRoot"]) / "System32"))
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi is not None:
        driver_directory = str(Path(nvidia_smi).resolve(strict=True).parent)
        if driver_directory not in search_path:
            search_path.append(driver_directory)
    environment.update(
        PATH=os.pathsep.join(search_path),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        **child_origin_environment(),
        PYTHONUNBUFFERED="1",
        PYTHONUTF8="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        DIFFUSERS_OFFLINE="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        DO_NOT_TRACK="1",
        OMP_NUM_THREADS=str(config.cpu_threads),
        MKL_NUM_THREADS=str(config.cpu_threads),
        OPENBLAS_NUM_THREADS=str(config.cpu_threads),
        CUDA_DEVICE_ORDER="PCI_BUS_ID",
    )
    return environment


def _creation_flags() -> int:
    if sys.platform != "win32":
        return 0
    value = getattr(subprocess, "CREATE_NO_WINDOW", None)
    if type(value) is not int:
        raise ProcessOwnershipError("Windows hidden-child launch capability is unavailable")
    return value


class EditorProcessAdapter:
    """One supervised child per compatible micro-batch and per device slot."""

    def __init__(self, config: EditorProcessConfig) -> None:
        self.config = config
        # The child's own backend validator, never loaded here. Admission runs it in the
        # parent so a deterministic request rejection (capability, geometry, references,
        # prompt budget) is reported with its real code before a compute child is
        # spawned, instead of surfacing from the child as a collapsed ``runtime_failed``.
        self._admission: (
            Flux2KleinNativeMaskBackend | Qwen21ReferenceEditBackend | SdxlDiffusersBackend
        )
        if isinstance(config.backend, Flux2BackendConfig):
            self.backend_id = FLUX2_BACKEND_ID
            self._admission = Flux2ImageBackend(
                config.backend, reference_generation=config.reference_generation
            )
        elif isinstance(config.backend, Qwen21BackendConfig):
            self.backend_id = QWEN21_BACKEND_ID
            self._admission = Qwen21ReferenceEditBackend(
                config.backend, reference_generation=config.reference_generation
            )
        else:
            self.backend_id = "sdxl_inpaint"
            self._admission = SdxlDiffusersBackend(config.backend)
        self._state_lock = threading.RLock()
        self._batch_lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess | None = (
            None
        )
        self._job: WindowsJob | None = None
        self._log: BinaryIO | None = None
        self._io_thread: threading.Thread | None = None
        self._generation = 0
        self._generations_reaped = 0
        self._healthy = True
        self._closed = False
        self._reaped = False
        self._cleanup_verified = True
        # Linux only: a guardian may exist that this adapter does not hold an owner for.
        self._launch_unverified = False
        # Host GPU lease descriptors the next Linux guardian inherits (see the setter).
        self._inherited_descriptors: tuple[int, ...] = ()
        self._exit_code: int | None = None
        self._exit_reason: str | None = None
        self._escalated = False
        self._ownership = "not_started"
        self._last_startup_seconds: float | None = None
        # Children that reached ``ready`` in this process (the cold-start evidence of S6); kept
        # out of the snapshot, whose keys the service-info qualifier matches exactly.
        self._startups_total = 0
        self._last_inference_seconds: float | None = None
        # Separate from the state lock, which a stopping child holds for its whole
        # bounded teardown: a telemetry read never waits for reaping.
        self._telemetry_lock = threading.Lock()
        self._step_clock = _StepClock()
        self._telemetry_generation = 0
        self._resident = False
        self._last_report: WorkerResidencyReport | None = None

    # Warm-pool capability: the only accepted proof that this worker released its memory
    # is the exit of its child process.
    releases_memory_by_process_exit = True

    def residency_report(self) -> WorkerResidencyReport | None:
        """Return the memory the resident child reported after its last clean batch."""

        with self._state_lock:
            return self._last_report if self._resident else None

    @property
    def resident(self) -> bool:
        """Return whether a live persistent child waits for its next batch."""

        with self._state_lock:
            return self._resident and self._process is not None and _owner_alive(self._process)

    def step_telemetry(self) -> EditorStepTelemetry:
        """Return the current or last generation's live step timing (never blocks on IPC)."""

        with self._telemetry_lock:
            return self._step_clock.snapshot(self._telemetry_generation, time.monotonic())

    def _telemetry_ready(self) -> None:
        now = time.monotonic()
        with self._telemetry_lock:
            self._step_clock.ready_at = now

    def phase_telemetry(self) -> EditorPhaseTelemetry:
        with self._telemetry_lock:
            return self._step_clock.phases()

    def _telemetry_step(self, steps: int, call_step: int, total: int | None) -> None:
        now = time.monotonic()
        with self._telemetry_lock:
            self._step_clock.step(now, steps, call_step, total)

    def _telemetry_result(self, completed: bool) -> None:
        now = time.monotonic()
        with self._telemetry_lock:
            self._step_clock.result_at = now
            self._step_clock.completed = completed

    def _telemetry_phase(self, phase: EditPhase) -> None:
        now = time.monotonic()
        with self._telemetry_lock:
            self._step_clock.phase_starts[phase] = now

    def _telemetry_stopped(self) -> None:
        with self._telemetry_lock:
            self._step_clock.active = False

    @property
    def loaded(self) -> bool:
        return self.snapshot().compute_child_alive

    @property
    def end_to_end_timeout_seconds(self) -> float:
        """Return the longest batch budget: worker startup plus inference."""

        return self.config.startup_timeout_seconds + self.config.request_timeout_seconds

    def bind_gpu_lease_descriptors(self, descriptors: Sequence[int]) -> None:
        """Hand the held host GPU lease descriptors to the next Linux guardians.

        The owning service calls this after it takes a slot's lease and clears it with an
        empty sequence after a verified release. The guardian inherits the lock, so a
        service that exits or is restarted before the tree is proven reaped cannot free
        the GPU for a replacement. Windows Job ownership kills the tree with the service
        and ignores the binding.
        """

        values = tuple(descriptors)
        # Descriptors 0-2 become standard streams in the guardian; a lock there
        # would silently stop being held, so it is refused at binding time.
        if any(type(value) is not int or value < FIRST_INHERITABLE_DESCRIPTOR for value in values):
            raise ValueError(
                "editor GPU lease descriptors must be integers above the standard streams (>= 3)"
            )
        with self._state_lock:
            self._inherited_descriptors = values

    def prepare_admission(self) -> None:
        """Load CPU-only admission state before the first request; spawns no child."""

        if isinstance(self._admission, Qwen21ReferenceEditBackend):
            self._admission.prepare_admission()

    def qwen_position_budget(self, request: EditRequest) -> Qwen21PositionBudget:
        """Return a Qwen request's counted RoPE budget from the parent admission state."""

        if not isinstance(self._admission, Qwen21ReferenceEditBackend):
            raise LocalEditorError("unsupported", "Only a Qwen editor counts a position budget.")
        return self._admission.position_budget(request)

    def compatibility_key(self, request: EditRequest) -> BackendCompatibilityKey:
        backend_key = self._admission.compatibility_key(request)
        if isinstance(self._admission, Qwen21ReferenceEditBackend):
            # One Qwen call shares its ordered condition images across every prompt,
            # so the backend key (which binds the source and references) is kept.
            assert isinstance(backend_key, BackendCompatibilityKey)
            return backend_key
        size = request.source.descriptor.size
        return BackendCompatibilityKey(
            self.backend_id,
            request.capabilities.capability_id,
            size.width,
            size.height,
            request.selected_mask_transport,
            request.prompt_revision,
            strength=request.strength,
        )

    @property
    def startups_total(self) -> int:
        with self._state_lock:
            return self._startups_total

    def snapshot(self) -> EditorProcessSnapshot:
        with self._state_lock:
            alive = self._process is not None and _owner_alive(self._process)
            return EditorProcessSnapshot(
                generation=self._generation,
                generations_reaped=self._generations_reaped,
                compute_child_alive=alive,
                compute_child_reaped=self._reaped,
                cleanup_verified=self._cleanup_verified,
                healthy=self._healthy,
                ownership=self._ownership,
                exit_reason=self._exit_reason,
                exit_code=self._exit_code,
                termination_escalated=self._escalated,
                io_worker_alive=self._io_thread is not None and self._io_thread.is_alive(),
                last_startup_seconds=self._last_startup_seconds,
                last_inference_seconds=self._last_inference_seconds,
            )

    def _owned_process_ids(self) -> tuple[int, ...]:
        with self._state_lock:
            if self._job is not None:
                return self._job.process_ids()
            if isinstance(self._process, LinuxOwnedProcess):
                return self._process.process_ids()
            if self._process is not None and sys.platform == "linux":
                raise ProcessOwnershipError("editor Linux child lacks subreaper ownership")
            return ()

    def _enforce_process_memory(self) -> int | None:
        limit = self.config.max_process_rss_bytes
        if limit is None:
            return None
        rss = _process_tree_rss_bytes(self._owned_process_ids())
        if rss is None:
            raise ProcessOwnershipError("editor process-tree RAM sampling is unavailable")
        if rss > limit:
            raise LocalEditorError(
                "resource_limited", "Editor compute child exceeded its RAM budget."
            )
        return rss

    def generate_batch(
        self, work_items: Sequence[GenerationWorkItem]
    ) -> tuple[GenerationResult, ...]:
        if not isinstance(self._admission, (Qwen21ReferenceEditBackend, Flux2ImageBackend)):
            raise GenerationError("unsupported_runtime", 503)
        results = self._execute_batch(cast(Sequence[EditorWorkItem], work_items))
        if any(not isinstance(result, GenerationResult) for result in results):
            raise GenerationError("invalid_output", 502)
        return cast(tuple[GenerationResult, ...], results)

    def validate_generation(self, request: GenerationRequest) -> None:
        if not isinstance(self._admission, (Qwen21ReferenceEditBackend, Flux2ImageBackend)):
            raise GenerationError("unsupported_runtime", 503)
        self._admission.validate_generation(request)

    def reference_generate_batch(
        self, work_items: Sequence[ReferenceGenerationWorkItem]
    ) -> tuple[GenerationResult, ...]:
        if not isinstance(self._admission, (Qwen21ReferenceEditBackend, Flux2ImageBackend)):
            raise GenerationError("unsupported_runtime", 503)
        results = self._execute_batch(cast(Sequence[EditorWorkItem], work_items))
        if any(not isinstance(result, GenerationResult) for result in results):
            raise GenerationError("invalid_output", 502)
        return cast(tuple[GenerationResult, ...], results)

    def validate_reference_generation(self, request: ReferenceGenerationRequest) -> None:
        if not isinstance(self._admission, (Qwen21ReferenceEditBackend, Flux2ImageBackend)):
            raise GenerationError("unsupported_runtime", 503)
        self._admission.validate_reference_generation(request)

    def _request_payload(self, items: Sequence[Any], generation: int) -> dict[str, Any]:
        # The reference work item is tested first: its request is also a GenerationRequest.
        if items and isinstance(items[0], ReferenceGenerationWorkItem):
            return reference_batch_payload(items, generation)
        requests = tuple(item.request for item in items)
        if requests and isinstance(requests[0], GenerationRequest):
            return generation_batch_payload(requests, generation)
        return batch_payload(requests, generation)

    def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
        results = self._execute_batch(work_items)
        if any(not isinstance(result, EditorResult) for result in results):
            raise EditorWorkerProtocolError("production editor result type is invalid")
        return cast(tuple[EditorResult, ...], results)

    def _decode_generation_result(
        self, payload: dict[str, Any], requests: Sequence[EditRequest]
    ) -> tuple[Any, ...]:
        if requests and isinstance(requests[0], GenerationRequest):
            if any(isinstance(item, ReferenceGenerationRequest) for item in requests) and (
                len(requests) != 1
            ):
                raise GenerationError("incompatible_batch")
            check_envelope(payload, self._generation, "result", {"generation_results"})
            raw = payload["generation_results"]
            if not isinstance(raw, list) or len(raw) != len(requests):
                raise GenerationError("invalid_output", 502)
            generated = tuple(
                validate_json_bounded(
                    GenerationResult, json.dumps(value), max_depth=MAX_STORED_JSON_DEPTH
                )
                for value in raw
            )
            if not isinstance(self._admission, (Flux2ImageBackend, Qwen21ReferenceEditBackend)):
                raise GenerationError("unsupported_runtime", 503)
            identity = self._admission.generation_identity()
            for request, result in zip(requests, generated, strict=True):
                generation_request = cast(GenerationRequest, request)
                if isinstance(
                    self._admission, Flux2ImageBackend
                ) and result.effective_seeds != tuple(
                    generation_request.seed + i for i in range(generation_request.n)
                ):
                    raise GenerationError("generation_binding_mismatch", 502)
                result.validate_for(
                    cast(GenerationRequest, request),
                    identity=identity,
                    max_bytes=self.config.max_output_bytes,
                )
            return generated
        results = parse_results(
            payload, self._generation, requests, max_output_bytes=self.config.max_output_bytes
        )
        if (
            isinstance(self._admission, Qwen21ReferenceEditBackend)
            and self._admission.config.condition_size_policy != "runtime_default"
        ):
            for request, result in zip(requests, results, strict=True):
                provenance = result.provenance
                if (
                    provenance is None
                    or provenance.qwen_geometry is None
                    or result.candidate is None
                ):
                    raise EditorWorkerProtocolError("missing_geometry_observations")
                record = provenance.qwen_geometry
                size = result.candidate.descriptor.size
                if (
                    record.plan != self._admission.sizing_plan(request)
                    or record.actual_output_size != (size.width, size.height)
                    or provenance.source_sha256 != request.source.descriptor.sha256
                    or provenance.reference_inputs != reference_input_manifest(request)
                ):
                    raise EditorWorkerProtocolError("geometry_record_digest_mismatch")
        return results

    def _execute_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[Any, ...]:
        items = tuple(work_items)
        self._validate_batch(items)
        now = time.monotonic()
        budget = self.end_to_end_timeout_seconds
        deadlines = [
            item.deadline_monotonic if item.deadline_monotonic is not None else now + budget
            for item in items
        ]
        deadline = max(deadlines)
        if deadline <= now or deadline > now + budget + 0.01:
            raise ServiceDeadlineError("editor batch deadline is invalid or expired")
        with self._batch_lock:
            persistent = self.config.persistent
            reuse = self._reusable_child()
            if reuse:
                assert self._process is not None
                process = self._process
                spawned_at = time.monotonic()
                with self._telemetry_lock:
                    self._step_clock = _StepClock(spawned_at, reused_worker=True)
                with self._state_lock:
                    self._last_startup_seconds = None
                emit_timeline("reused", generation=self._generation, cold=0)
            elif sys.platform == "linux":
                spawned_at = time.monotonic()
                process = self._start(
                    deadline=min(deadline, spawned_at + self.config.startup_timeout_seconds)
                )
            else:
                process = self._start()
                spawned_at = time.monotonic()
            ready = threading.Event()
            completed = threading.Event()
            progressed = threading.Event()
            ready_at: list[float] = []
            received: list[dict[str, Any]] = []
            reports: list[WorkerResidencyReport | None] = []
            failures: list[BaseException] = []
            graceful = False
            reusable = False
            reason = "completed"

            def exchange() -> None:
                try:
                    frame = encode_frame(
                        self._request_payload(items, self._generation),
                        self.config.max_frame_bytes,
                    )
                    assert process.stdin is not None and process.stdout is not None
                    remaining = memoryview(frame)
                    while remaining:
                        written = process.stdin.write(remaining)
                        if not written:
                            raise EditorWorkerProtocolError("editor worker input pipe closed")
                        remaining = remaining[written:]
                    if not persistent:
                        process.stdin.close()
                    stdout = cast(BinaryIO, process.stdout)

                    def on_ready() -> None:
                        ready_at.append(time.monotonic())
                        self._telemetry_ready()
                        ready.set()
                        progressed.set()
                        # After the signal: a stalled log write must not delay the start.
                        emit_timeline("ready", generation=self._generation, cold=int(not reuse))

                    first = read_generation_frames(
                        stdout,
                        generation=self._generation,
                        limit=self.config.max_frame_bytes,
                        on_ready=on_ready,
                        on_progress=self._telemetry_step,
                        on_phase=self._telemetry_phase,
                        resident=reuse,
                    )
                    self._telemetry_result(first.get("kind") == "result")
                    received.append(first)
                    if persistent and first.get("kind") == "result":
                        # The post-result report completes the batch; it is read first so a
                        # caller never sees a result whose residency is still unknown.
                        reports.append(
                            parse_report(
                                read_frame(stdout, self.config.max_frame_bytes), self._generation
                            )
                        )
                    completed.set()
                    progressed.set()
                    if not persistent and process.stdout.read(1):
                        raise EditorWorkerProtocolError("editor worker emitted trailing data")
                except BaseException as error:
                    failures.append(error)
                finally:
                    completed.set()
                    progressed.set()

            def wait_for(event: threading.Event, limit: float) -> bool:
                """Wait for ``event`` until ``limit`` while enforcing the child RAM budget."""

                nonlocal reason
                while not event.is_set():
                    remaining_seconds = limit - time.monotonic()
                    if remaining_seconds <= 0:
                        return False
                    # The polling cadence and the limit are profile values; the platform cap
                    # keeps a huge finite one from overflowing the OS wait.
                    event.wait(
                        bounded_wait(min(self.config.memory_poll_seconds, remaining_seconds))
                    )
                    if not event.is_set():
                        try:
                            self._enforce_process_memory()
                        except LocalEditorError:
                            reason = "resource_limited"
                            raise
                return True

            try:
                with self._state_lock:
                    self._io_thread = threading.Thread(
                        target=exchange, name="editor-worker-ipc", daemon=False
                    )
                    self._io_thread.start()
                # Spawn to ready: bounded by the startup budget and the caller deadline.
                startup_limit = spawned_at + self.config.startup_timeout_seconds
                if not wait_for(progressed, min(startup_limit, deadline)):
                    if startup_limit <= deadline:
                        reason = "startup_timed_out"
                        emit_timeline(reason, generation=self._generation, cold=int(not reuse))
                        raise WorkerStartupTimeoutError(
                            "editor compute child did not become ready within its startup budget"
                        )
                    reason = "deadline_exceeded"
                    emit_timeline(
                        "startup_deadline_exceeded",
                        generation=self._generation,
                        cold=int(not reuse),
                    )
                    raise ServiceDeadlineError(
                        "editor compute child exceeded its batch deadline during startup"
                    )
                if ready.is_set():
                    if not reuse:
                        with self._state_lock:
                            self._last_startup_seconds = ready_at[0] - spawned_at
                            self._startups_total += 1
                    # Ready to result: bounded by the inference budget and the caller deadline.
                    inference_limit = ready_at[0] + self.config.request_timeout_seconds
                    if not wait_for(completed, min(inference_limit, deadline)):
                        reason = "deadline_exceeded"
                        emit_timeline("batch_deadline_exceeded", generation=self._generation)
                        raise ServiceDeadlineError(
                            "editor compute child exceeded its batch deadline"
                        )
                completed.wait()
                if failures:
                    # A protocol error from the IPC thread keeps its precise cause; any
                    # other failure (I/O, decoding) is wrapped as a generic IPC failure.
                    if isinstance(failures[0], EditorWorkerProtocolError):
                        raise failures[0]
                    raise EditorWorkerProtocolError("editor worker IPC failed") from failures[0]
                payload = received[0]
                if payload.get("kind") == "error":
                    check_envelope(payload, self._generation, "error", {"code"})
                    code = payload["code"]
                    if type(code) is not str or code not in EDITOR_FAILURE_STATUS:
                        raise EditorWorkerProtocolError("editor worker error code is invalid")
                    reason = code
                    raise LocalEditorError(code, "Editor compute child failed.")
                if not ready.is_set():
                    raise EditorWorkerProtocolError(
                        "editor worker returned a result before readiness"
                    )
                results = self._decode_generation_result(
                    payload,
                    tuple(item.request for item in items),
                )
                with self._state_lock:
                    self._last_inference_seconds = time.monotonic() - ready_at[0]
                graceful = True
                reusable = not isinstance(self.config.backend, Flux2BackendConfig) or all(
                    isinstance(result, EditorResult)
                    and result.status is EditorResultStatus.COMPLETED
                    for result in results
                )
                return results
            except BaseException:
                if reason == "completed":
                    reason = "runtime_failed"
                raise
            finally:
                if persistent and reusable and not failures and reports and reports[-1] is not None:
                    self._keep_resident(reports[-1])
                else:
                    self._stop(reason, graceful=graceful)

    def _reusable_child(self) -> bool:
        """Return whether a resident child can serve this batch; stop a dead or unproven one."""

        with self._state_lock:
            if not self.config.persistent or self._process is None:
                return False
            if self._resident and _owner_alive(self._process):
                return True
        self._stop("stale_resident", graceful=False)
        return False

    def _keep_resident(self, report: WorkerResidencyReport | None) -> None:
        with self._state_lock:
            if self._io_thread is not None:
                self._io_thread.join(timeout=bounded_wait(self.config.kill_seconds))
                if self._io_thread.is_alive():
                    raise LocalEditorError("cleanup_failed", "Editor IPC worker did not exit.")
                self._io_thread = None
            self._resident = True
            self._last_report = report
            self._exit_reason = None
            self._telemetry_stopped()

    def unload(self) -> None:
        self._stop("closed", graceful=False)

    def close(self) -> None:
        with self._state_lock:
            self._closed = True
        self.unload()

    def _command(self, generation: int) -> list[str]:
        backend = asdict(self.config.backend)
        backend["project_root"] = str(self.config.project_root)
        for name, value in tuple(backend.items()):
            if isinstance(value, Path):
                backend[name] = str(value)
        launch = {
            "project_root": str(self.config.project_root),
            "backend_id": self.backend_id,
            "backend": backend,
            "max_image_bytes": self.config.max_image_bytes,
            "max_request_body_bytes": self.config.max_request_body_bytes,
            "max_frame_bytes": self.config.max_frame_bytes,
            "max_output_bytes": self.config.max_output_bytes,
            "max_batch_size": self.config.max_batch_size,
            "startup_timeout_seconds": self.config.startup_timeout_seconds,
            "request_timeout_seconds": self.config.request_timeout_seconds,
            "memory_poll_seconds": self.config.memory_poll_seconds,
            "shutdown_seconds": self.config.shutdown_seconds,
            "kill_seconds": self.config.kill_seconds,
            "cpu_threads": self.config.cpu_threads,
            "max_process_rss_bytes": self.config.max_process_rss_bytes,
            "persistent": self.config.persistent,
        }
        if self.config.reference_generation is not None:
            # Absent from every launch of a listener without the capability.
            launch["reference_generation"] = self.config.reference_generation.to_wire()
        return [
            str(project_editor_python(self.config.project_root)),
            "-m",
            "image_correction.editor_worker",
            "--parent-pid",
            str(os.getpid()),
            "--generation",
            str(generation),
            "--launch",
            json.dumps(launch, separators=(",", ":")),
        ]

    def _start(
        self, *, deadline: float | None = None
    ) -> subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess:
        with self._state_lock:
            if self._closed or not self._healthy or self._process is not None:
                raise LocalEditorError("cleanup_failed", "Editor worker ownership is unhealthy.")
            if sys.platform not in {"win32", "linux"}:
                raise ProcessOwnershipError("editor process ownership supports Windows and Linux")
            environment = project_editor_environment(self.config)
            log_directory = resolve_project_path(
                self.config.project_root, "runs/editor-worker-logs"
            )
            log_directory.mkdir(parents=True, exist_ok=True)
            log_path = resolve_project_path(
                self.config.project_root, log_directory / f"worker-{uuid4().hex}.log"
            )
            self._generation += 1
            with self._telemetry_lock:
                self._step_clock = _StepClock(time.monotonic())
                self._telemetry_generation = self._generation
            self._last_startup_seconds = None
            self._last_inference_seconds = None
            self._resident = False
            self._last_report = None
            self._reaped = False
            self._cleanup_verified = False
            self._exit_code = None
            self._exit_reason = None
            self._escalated = False
            # Linux: set only once every argument is built and spawn is about to run.
            spawn_entered = False
            emit_timeline("spawn_started", generation=self._generation, cold=1)
            try:
                if sys.platform == "win32":
                    self._job = WindowsJob()
                self._log = log_path.open("xb")
                if self._job is not None:
                    self._process = self._job.spawn_project_python(
                        project_root=self.config.project_root,
                        argv=self._command(self._generation),
                        cwd=self.config.project_root,
                        env=environment,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=self._log,
                        creationflags=_creation_flags(),
                        cleanup_timeout_seconds=self.config.kill_seconds,
                    )
                    self._ownership = "windows_job_kill_on_close"
                else:
                    startup_bound = self.config.startup_timeout_seconds
                    if deadline is not None:
                        startup_bound = min(startup_bound, deadline - time.monotonic())
                        if startup_bound <= 0:
                            raise ServiceDeadlineError(
                                "editor batch deadline expired before Linux launch"
                            )
                    argv = self._command(self._generation)
                    spawn_entered = True
                    self._process = LinuxOwnedProcess.spawn(
                        argv=argv,
                        cwd=self.config.project_root,
                        env=environment,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=self._log,
                        startup_timeout_seconds=startup_bound,
                        shutdown_seconds=self.config.shutdown_seconds,
                        kill_seconds=self.config.kill_seconds,
                        inherit_fds=self._inherited_descriptors,
                    )
                    self._ownership = "linux_subreaper_guardian"
                emit_timeline("spawned", generation=self._generation, cold=1)
                return self._process
            except BaseException as error:
                emit_timeline("spawn_failed", generation=self._generation, cold=1)
                if sys.platform == "linux":
                    self._ownership = "linux_subreaper_guardian"
                    if isinstance(error, LinuxLaunchError):
                        # spawn reports every failure, even before a guardian exists,
                        # as a LinuxLaunchError whose owner says what must be retained.
                        guardian_may_exist = error.owner is not None and not error.cleanup_verified
                        self._process = error.owner if guardian_may_exist else None
                    else:
                        # An error before spawn cannot leave a guardian and recovers like
                        # the Windows path. spawn lets only an interrupt escape unchanged,
                        # and only once cleanup is verified; any other exception escaping
                        # it is unexpected, so a guardian may exist that is not held.
                        guardian_may_exist = spawn_entered and not isinstance(
                            error, (KeyboardInterrupt, SystemExit)
                        )
                    if guardian_may_exist:
                        self._healthy = False
                        self._cleanup_verified = False
                        self._exit_reason = "startup_failed"
                        self._launch_unverified = self._process is None
                        raise
                self._stop("startup_failed", graceful=False)
                raise

    def _validate_batch(self, items: tuple[EditorWorkItem, ...]) -> None:
        if not 1 <= len(items) <= self.config.max_batch_size:
            raise EditorWorkerProtocolError("editor worker batch size is invalid")
        identities = [item.request.request_id for item in items]
        if len(identities) != len(set(identities)):
            raise EditorWorkerProtocolError("editor worker request identities are duplicated")
        if (
            self.config.persistent
            and isinstance(self.config.backend, Flux2BackendConfig)
            and any(
                not isinstance(item.request, EditRequest)
                or item.request.selected_mask_transport is not MaskTransport.NATIVE_MASK
                for item in items
            )
        ):
            raise LocalEditorError("unsupported", "Persistent FLUX requires native-mask edit.")
        if any(isinstance(item, ReferenceGenerationWorkItem) for item in items):
            # Pipeline conditioning is shared across a batch: exactly one reference request.
            if len(items) != 1 or not isinstance(items[0], ReferenceGenerationWorkItem):
                raise GenerationError("incompatible_batch")
            reference_item = items[0]
            if reference_item.request.n > self.config.max_batch_size:
                raise GenerationError("generation_batch_capacity", 429)
            self.validate_reference_generation(reference_item.request)
            if (
                any(len(p.data) > self.config.max_image_bytes for p in reference_item.references)
                or sum(len(p.data) for p in reference_item.references)
                > self.config.max_request_body_bytes
            ):
                raise GenerationError("request_too_large", 413)
            encode_frame(reference_batch_payload(items, 1), self.config.max_frame_bytes)
            return
        if isinstance(items[0], GenerationWorkItem):
            generated = cast(tuple[GenerationWorkItem, ...], items)
            if (
                any(not isinstance(item, GenerationWorkItem) for item in items)
                or sum(item.request.n for item in generated) > self.config.max_batch_size
            ):
                raise GenerationError("generation_batch_capacity", 429)
            if len({item.request.compatibility_key() for item in generated}) != 1:
                raise GenerationError("incompatible_batch")
            for item in generated:
                self.validate_generation(item.request)
            encode_frame(
                generation_batch_payload(tuple(item.request for item in generated), 1),
                self.config.max_frame_bytes,
            )
            return
        total = 0
        keys = {self.compatibility_key(item.request) for item in items}
        if len(keys) != 1:
            raise LocalEditorError("incompatible_batch", "Editor worker batch is incompatible.")
        for item in items:
            request = item.request
            references: list[bytes] = []
            for ref in request.references:
                if isinstance(ref.image, AutomaticReferenceImage):
                    # The worker boundary carries bytes only; a carrier has none to send.
                    raise LocalEditorError("unsupported", "Editor worker cannot read a reference.")
                references.append(ref.image.data)
            images = [request.source.data, *references]
            if request.native_mask is not None:
                images.append(request.native_mask.image.data)
            elif self.backend_id not in {QWEN21_BACKEND_ID, FLUX2_BACKEND_ID}:
                raise LocalEditorError("unsupported", "Editor worker requires a native mask.")
            total += sum(len(data) for data in images)
            if any(len(data) > self.config.max_image_bytes for data in images):
                raise LocalEditorError("request_too_large", "Editor source exceeds its bound.")
        if total > self.config.max_request_body_bytes * len(items):
            raise LocalEditorError("request_too_large", "Editor batch exceeds its bound.")
        try:
            encode_frame(
                batch_payload(tuple(item.request for item in items), 1),
                self.config.max_frame_bytes,
            )
        except EditorWorkerProtocolError as error:
            raise LocalEditorError(
                "resource_limited", "Editor batch cannot fit the worker capacity."
            ) from error

    def _stop(self, reason: str, *, graceful: bool) -> None:
        teardown_started = time.monotonic()
        with self._state_lock:
            process = self._process
            self._resident = False
            self._last_report = None
            if process is None and self._cleanup_verified:
                return
            if process is None and self._launch_unverified:
                raise LocalEditorError(
                    "cleanup_failed", "Editor failed launch has no verified cleanup proof."
                )
            self._exit_reason = reason
            try:
                if process is not None:
                    if graceful:
                        # A resident child exits when its input closes.
                        if process.stdin is not None:
                            with suppress(OSError, ValueError):
                                process.stdin.close()
                        with suppress(subprocess.TimeoutExpired):
                            process.wait(timeout=bounded_wait(self.config.shutdown_seconds))
                    if isinstance(process, LinuxOwnedProcess):
                        self._escalated = process.poll() is None
                        process.stop()
                    if process.poll() is None:
                        self._escalated = True
                        if self._job is not None:
                            self._job.terminate()
                        elif sys.platform == "linux":
                            raise ProcessOwnershipError(
                                "editor Linux child lacks subreaper ownership"
                            )
                        else:
                            process.terminate()
                        try:
                            process.wait(timeout=bounded_wait(self.config.kill_seconds))
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=bounded_wait(self.config.kill_seconds))
                    self._exit_code = process.wait(timeout=bounded_wait(self.config.kill_seconds))
                    emit_timeline("exited", generation=self._generation, exit_code=self._exit_code)
                    if not self._reaped:
                        self._generations_reaped += 1
                    self._reaped = True
                if isinstance(process, (WindowsOwnedProcess, LinuxOwnedProcess)):
                    process.close()
                if self._job is not None:
                    self._job.close()
                    self._job = None
                if self._io_thread is not None:
                    self._io_thread.join(timeout=bounded_wait(self.config.kill_seconds))
                    if self._io_thread.is_alive():
                        raise RuntimeError("editor IPC thread did not stop")
                    self._io_thread = None
                if process is not None and not isinstance(process, WindowsOwnedProcess):
                    for pipe in (process.stdin, process.stdout):
                        if pipe is not None:
                            pipe.close()
                if self._log is not None:
                    self._log.close()
                    self._log = None
                self._process = None
                self._cleanup_verified = True
                self._healthy = True
                with self._telemetry_lock:
                    self._step_clock.teardown_seconds = time.monotonic() - teardown_started
                self._telemetry_stopped()
            except BaseException as error:
                self._healthy = False
                self._cleanup_verified = False
                emit_timeline("exit_unverified", generation=self._generation)
                raise LocalEditorError(
                    "cleanup_failed", "Editor compute cleanup is unverified."
                ) from error
            if reason == "completed" and self._exit_code != 0 and not self._escalated:
                raise LocalEditorError("runtime_failed", "Editor child exited abnormally.")


def _owner_alive(
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess,
) -> bool:
    """Report liveness; a Linux owner that refuses to certify is never reported dead.

    Only the Linux guardian has a permanent unverified state to report conservatively.
    Every other owner, including a Windows Job process, propagates its polling errors
    exactly as before.
    """

    if not isinstance(process, LinuxOwnedProcess):
        return process.poll() is None
    try:
        return process.poll() is None
    except ProcessOwnershipError:
        return True


def _process_tree_rss_bytes(process_ids: Sequence[int]) -> int | None:
    """Return summed working-set RSS for an explicitly owned process tree."""

    from .qwen_smoke import _process_rss_bytes

    readings = [reading for pid in process_ids if (reading := _process_rss_bytes(pid)) is not None]
    return sum(readings) if readings else None

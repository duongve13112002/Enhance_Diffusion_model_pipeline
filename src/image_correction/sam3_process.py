"""Lightweight, deadline-bounded ownership of transient SAM compute processes."""

from __future__ import annotations

import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, BinaryIO, cast
from uuid import uuid4

from image_correction.wait_limits import bounded_wait

from .concurrency import ServiceDeadlineError, WorkerStartupTimeoutError
from .paths import resolve_project_path, resolve_project_root
from .process_origin import child_origin_environment, package_root
from .sam3_adapter import Sam3AdapterConfig, Sam3AdapterError
from .sam3_contracts import SamResponse, SamWorkItem
from .sam3_process_ownership import (
    ProcessOwnershipError,
    WindowsJob,
    WindowsOwnedProcess,
    linux_process_group_ids,
)
from .sam3_worker_protocol import (
    MAX_BATCH_ITEMS,
    WorkerProtocolError,
    WorkerResidencyReport,
    batch_payload,
    check_diagnostic,
    check_envelope,
    encode_frame,
    parse_report,
    parse_responses,
    read_frame,
    validate_limit,
)


@dataclass(frozen=True, slots=True)
class Sam3ProcessConfig:
    """Trusted launcher settings; inference callers cannot change these values."""

    project_root: Path
    adapter: Sam3AdapterConfig
    # Spawn-to-ready budget; ``request_timeout_seconds`` then bounds ready-to-result.
    startup_timeout_seconds: float
    request_timeout_seconds: float
    # Every field is a profile value (``segmentation.*``) with no source default (decision 315);
    # the child rebuilds the same config from the launch frame (``from_launch``).
    max_image_bytes: int
    max_frame_bytes: int
    max_response_bytes: int
    shutdown_seconds: float
    kill_seconds: float
    cpu_threads: int
    # Warm pool (decision 320): the child serves further batches until it is unloaded and
    # reports its own memory after every result. Off: one child per micro-batch.
    persistent: bool

    def __post_init__(self) -> None:
        if type(self.persistent) is not bool:
            raise ValueError("worker persistent flag must be a strict boolean")
        root = resolve_project_root(self.project_root)
        object.__setattr__(self, "project_root", root)
        resolve_project_path(root, self.adapter.snapshot_path, approved_directories={"models"})
        validate_limit(self.max_frame_bytes)
        response_budget = self.max_response_bytes
        validate_limit(response_budget)
        if response_budget > self.max_frame_bytes:
            raise ValueError("worker response budget cannot exceed its frame budget")
        if (
            type(self.max_image_bytes) is not int
            or not 1 <= self.max_image_bytes <= self.max_frame_bytes
        ):
            raise ValueError("worker image limit must fit the frame budget")
        for value in (
            self.startup_timeout_seconds,
            self.request_timeout_seconds,
            self.shutdown_seconds,
            self.kill_seconds,
        ):
            # No source ceiling: a deployment chooses how long a worker may take (decision 315).
            if type(value) not in {float, int} or not math.isfinite(value) or not value > 0:
                raise ValueError("worker time budgets must be finite and positive")
        # ``segmentation.resources.cpu_threads`` has no source ceiling (decision 315, B3).
        if type(self.cpu_threads) is not int or self.cpu_threads < 1:
            raise ValueError("worker CPU thread count is invalid")

    @classmethod
    def from_launch(cls, launch: Mapping[str, Any], project_root: Path) -> Sam3ProcessConfig:
        """Rebuild the parent's config from its launch frame; nothing is filled from a default."""

        raw_adapter = dict(launch["adapter"])
        raw_adapter["snapshot_path"] = Path(raw_adapter["snapshot_path"])
        return cls(
            project_root=project_root,
            adapter=Sam3AdapterConfig(**raw_adapter),
            startup_timeout_seconds=launch["startup_timeout_seconds"],
            request_timeout_seconds=launch["request_timeout_seconds"],
            max_image_bytes=launch["max_image_bytes"],
            max_frame_bytes=launch["max_frame_bytes"],
            max_response_bytes=launch["max_response_bytes"],
            shutdown_seconds=launch["shutdown_seconds"],
            kill_seconds=launch["kill_seconds"],
            cpu_threads=launch["cpu_threads"],
            persistent=launch["persistent"],
        )


@dataclass(frozen=True, slots=True)
class Sam3ProcessSnapshot:
    """Lifecycle facts without PIDs, paths, payloads or environment contents."""

    generation: int
    generations_reaped: int
    compute_child_alive: bool
    compute_child_exited: bool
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

    @property
    def end_to_end_seconds(self) -> float | None:
        if self.last_startup_seconds is None or self.last_inference_seconds is None:
            return None
        return self.last_startup_seconds + self.last_inference_seconds


def worker_package_root() -> Path:
    """The directory this parent imported ``image_correction`` from.

    The child runs the parent's code: without this, a parent started from another source
    tree (a worktree on ``PYTHONPATH``) spawns a child that imports the venv's editable
    install instead, and any contract difference fails every batch as ``runtime_failed``.
    """

    return package_root()


def project_worker_environment(config: Sam3ProcessConfig) -> dict[str, str]:
    """Build an allowlisted, offline environment with no inherited credentials."""

    root = config.project_root
    environment: dict[str, str] = {}
    for name in ("SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "LANG", "LC_ALL"):
        if name in os.environ and name.casefold() not in {key.casefold() for key in environment}:
            environment[name] = os.environ[name]
    cache_root = _managed_runtime_root(root, "IMAGE_CORRECTION_MANAGED_CACHE_ROOT", ".cache/sam3")
    temp_root = _managed_runtime_root(root, "IMAGE_CORRECTION_MANAGED_TEMP_ROOT", ".tmp/sam3")
    directories = {
        "TEMP": temp_root,
        "TMP": temp_root,
        "TMPDIR": temp_root,
        "HF_HOME": cache_root / "huggingface",
        "HF_HUB_CACHE": cache_root / "huggingface" / "hub",
        "HF_XET_CACHE": cache_root / "huggingface" / "xet",
        "TORCH_HOME": cache_root / "torch",
        "XDG_CACHE_HOME": cache_root / "xdg",
        "CUDA_CACHE_PATH": cache_root / "cuda",
        "PYTHONPYCACHEPREFIX": cache_root / "pycache",
        "HOME": cache_root / "home",
        "USERPROFILE": cache_root / "home",
        "APPDATA": cache_root / "appdata",
        "LOCALAPPDATA": cache_root / "localappdata",
        "TRITON_CACHE_DIR": cache_root / "triton",
        "TORCHINDUCTOR_CACHE_DIR": cache_root / "inductor",
    }
    for name, configured in directories.items():
        path = resolve_project_path(root, configured)
        path.mkdir(parents=True, exist_ok=True)
        environment[name] = str(resolve_project_path(root, path, require_exists=True))
    executable = project_python(root)
    search_path = [str(executable.parent)]
    if sys.platform == "win32" and environment.get("SystemRoot"):
        search_path.append(str(Path(environment["SystemRoot"]) / "System32"))
    environment.update(
        PATH=os.pathsep.join(search_path),
        PYTHONNOUSERSITE="1",
        **child_origin_environment(),
        PYTHONUNBUFFERED="1",
        PYTHONUTF8="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        DO_NOT_TRACK="1",
        TOKENIZERS_PARALLELISM="false",
        OMP_NUM_THREADS=str(config.cpu_threads),
        MKL_NUM_THREADS=str(config.cpu_threads),
        OPENBLAS_NUM_THREADS=str(config.cpu_threads),
    )
    return environment


def _managed_runtime_root(root: Path, variable: str, fallback: str) -> Path:
    """Read a service-scoped root injected by the configured parent runner."""

    return resolve_project_path(root, os.environ.get(variable, fallback))


def project_python(root: Path) -> Path:
    """Select the exact root venv; Linux interpreter symlinks are OS prerequisites."""

    venv = resolve_project_path(root, ".venv", require_exists=True)
    executable_directory = "Scripts" if sys.platform == "win32" else "bin"
    executable_name = "python.exe" if sys.platform == "win32" else "python"
    directory = resolve_project_path(root, venv / executable_directory, require_exists=True)
    executable = directory / executable_name
    configuration = resolve_project_path(root, venv / "pyvenv.cfg", require_exists=True)
    values = dict(
        line.lower().strip().split("=", 1)
        for line in configuration.read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    values = {key.strip(): value.strip() for key, value in values.items()}
    if values.get("include-system-site-packages") != "false" or not executable.is_file():
        raise Sam3AdapterError("setup_required", "SAM 3 requires an isolated project .venv.")
    return executable


def _worker_creation_flags() -> int:
    """Require hidden managed children on Windows without affecting Linux launches."""

    if sys.platform != "win32":
        return 0
    flag = getattr(subprocess, "CREATE_NO_WINDOW", None)
    if type(flag) is not int:
        raise ProcessOwnershipError("Windows hidden-child launch capability is unavailable")
    return flag


class Sam3ProcessAdapter:
    """One child per atomic micro-batch; every generation exits before returning.

    With ``persistent`` configured the child instead stays resident after a clean batch
    (its parent decides when to unload it) and re-reports its memory after every result.

    The last sibling deadline bounds a shared batch. An earlier caller can time
    out independently, but may not kill a sibling that still owns useful work.
    Termination/reaping has a separate finite cleanup budget after that deadline.
    """

    def __init__(self, config: Sam3ProcessConfig) -> None:
        self.config = config
        self._state_lock = threading.RLock()
        self._batch_lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | WindowsOwnedProcess | None = None
        self._job: WindowsJob | None = None
        self._log: BinaryIO | None = None
        self._io_thread: threading.Thread | None = None
        self._generation = 0
        self._generations_reaped = 0
        self._healthy = True
        self._closed = False
        self._reaped = False
        self._cleanup_verified = True
        self._exit_code: int | None = None
        self._exit_reason: str | None = None
        self._escalated = False
        self._ownership = "not_started"
        self._last_startup_seconds: float | None = None
        # Workers that reached ``ready`` in this process (the cold-start evidence of S6); kept
        # out of the snapshot, whose keys the service-info qualifier matches exactly.
        self._startups_total = 0
        self._last_inference_seconds: float | None = None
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
    def loaded(self) -> bool:
        return self.snapshot().compute_child_alive

    @property
    def end_to_end_timeout_seconds(self) -> float:
        """Return the longest batch budget: worker startup plus inference."""

        return self.config.startup_timeout_seconds + self.config.request_timeout_seconds

    def _owned_process_id(self) -> int | None:
        """Private resource sampling only; public lifecycle evidence omits PIDs."""

        with self._state_lock:
            if self._process is not None and self._process.poll() is None:
                return self._process.pid
            return None

    def _owned_process_ids(self) -> tuple[int, ...]:
        """Private complete Windows job/group sampling, never public PID evidence."""

        with self._state_lock:
            if self._job is not None:
                return self._job.process_ids()
            if self._process is not None and self._process.poll() is None:
                return linux_process_group_ids(self._process.pid)
            return ()

    @property
    def startups_total(self) -> int:
        with self._state_lock:
            return self._startups_total

    def snapshot(self) -> Sam3ProcessSnapshot:
        with self._state_lock:
            alive = self._process is not None and self._process.poll() is None
            return Sam3ProcessSnapshot(
                generation=self._generation,
                generations_reaped=self._generations_reaped,
                compute_child_alive=alive,
                compute_child_exited=self._generation > 0
                and not alive
                and self._exit_code is not None,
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

    def _command(self, generation: int) -> list[str]:
        """Trusted fixed production entrypoint; tests override this method explicitly."""

        adapter = asdict(self.config.adapter)
        adapter["snapshot_path"] = str(self.config.adapter.snapshot_path)
        launch = {
            "project_root": str(self.config.project_root),
            "package_root": str(worker_package_root()),
            "adapter": adapter,
            "max_image_bytes": self.config.max_image_bytes,
            "max_frame_bytes": self.config.max_frame_bytes,
            "max_response_bytes": self.response_budget_bytes,
            "cpu_threads": self.config.cpu_threads,
            "startup_timeout_seconds": self.config.startup_timeout_seconds,
            "request_timeout_seconds": self.config.request_timeout_seconds,
            "shutdown_seconds": self.config.shutdown_seconds,
            "kill_seconds": self.config.kill_seconds,
            "persistent": self.config.persistent,
        }
        return [
            str(project_python(self.config.project_root)),
            "-m",
            "image_correction.sam3_worker",
            "--parent-pid",
            str(os.getpid()),
            "--generation",
            str(generation),
            "--launch",
            json.dumps(launch, separators=(",", ":")),
        ]

    @property
    def response_budget_bytes(self) -> int:
        """Return the normalized child response limit after constructor validation."""

        return self.config.max_response_bytes

    def _start(self) -> subprocess.Popen[bytes] | WindowsOwnedProcess:
        with self._state_lock:
            if self._closed or not self._healthy or self._process is not None:
                raise Sam3AdapterError("cleanup_failed", "SAM 3 worker ownership is unhealthy.")
            if sys.platform not in {"win32", "linux"}:
                raise ProcessOwnershipError("SAM 3 process ownership supports Windows and Linux")
            environment = project_worker_environment(self.config)
            log_directory = resolve_project_path(self.config.project_root, "runs/sam3-worker-logs")
            log_directory.mkdir(parents=True, exist_ok=True)
            log_path = resolve_project_path(
                self.config.project_root, log_directory / f"worker-{uuid4().hex}.log"
            )
            self._generation += 1
            self._resident = False
            self._last_report = None
            self._last_startup_seconds = None
            self._last_inference_seconds = None
            self._reaped = False
            self._cleanup_verified = False
            self._exit_code = None
            self._exit_reason = None
            self._escalated = False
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
                        creationflags=_worker_creation_flags(),
                        cleanup_timeout_seconds=self.config.kill_seconds,
                    )
                    self._ownership = "windows_job_kill_on_close"
                else:
                    self._process = subprocess.Popen(
                        self._command(self._generation),
                        cwd=self.config.project_root,
                        env=environment,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=self._log,
                        shell=False,
                        bufsize=0,
                        close_fds=True,
                        start_new_session=True,
                    )
                    self._ownership = "linux_session_parent_death"
                return self._process
            except BaseException:
                self._stop("startup_failed", graceful=False)
                raise

    def process_batch(self, work_items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
        items = tuple(work_items)
        self._validate_batch_budget(items)
        now = time.monotonic()
        if not items:
            raise WorkerProtocolError("worker batch is empty")
        budget = self.end_to_end_timeout_seconds
        deadlines = []
        for item in items:
            deadline = item.deadline_monotonic
            if deadline is None:
                deadline = now + min(item.request.timeout_seconds, budget)
            if (
                type(deadline) not in {float, int}
                or not math.isfinite(deadline)
                or deadline > now + budget + 0.01
            ):
                raise ValueError("internal SAM execution deadline is invalid")
            deadlines.append(deadline)
        deadline = max(deadlines)
        if deadline <= now:
            raise ServiceDeadlineError("SAM 3 batch expired before worker startup")
        with self._batch_lock:
            reuse = self._reusable_child()
            process = self._process if reuse else self._start()
            assert process is not None
            persistent = self.config.persistent
            spawned_at = time.monotonic()
            reason = "completed"
            graceful = False
            ready = threading.Event()
            completed = threading.Event()
            progressed = threading.Event()
            ready_at: list[float] = []
            received: list[dict[str, Any]] = []
            reports: list[WorkerResidencyReport | None] = []
            failures: list[BaseException] = []
            if reuse:
                # A resident child is already loaded: no startup phase, only inference.
                ready_at.append(spawned_at)
                ready.set()
                progressed.set()

            def exchange() -> None:
                try:
                    frame = encode_frame(
                        batch_payload(items, self._generation), self.config.max_frame_bytes
                    )
                    assert process.stdin is not None and process.stdout is not None
                    remaining = memoryview(frame)
                    while remaining:
                        written = process.stdin.write(remaining)
                        if not written:
                            raise WorkerProtocolError("worker input pipe closed")
                        remaining = remaining[written:]
                    if not persistent:
                        process.stdin.close()
                    stdout = cast(BinaryIO, process.stdout)
                    first = read_frame(stdout, self.config.max_frame_bytes)
                    if first.get("kind") == "ready":
                        if reuse:
                            raise WorkerProtocolError("resident worker repeated its readiness")
                        check_envelope(first, self._generation, "ready", set())
                        ready_at.append(time.monotonic())
                        ready.set()
                        progressed.set()
                        if persistent:
                            reports.append(
                                parse_report(
                                    read_frame(stdout, self.config.max_frame_bytes),
                                    self._generation,
                                )
                            )
                        first = read_frame(stdout, self.config.max_frame_bytes)
                    received.append(first)
                    if persistent and first.get("kind") == "result":
                        # The post-result report completes the batch; it is read first so
                        # a caller never sees a result whose residency is still unknown.
                        reports.append(
                            parse_report(
                                read_frame(stdout, self.config.max_frame_bytes), self._generation
                            )
                        )
                    completed.set()
                    progressed.set()
                    if not persistent and process.stdout.read(1):
                        raise WorkerProtocolError("worker emitted trailing data after its frame")
                except BaseException as error:
                    failures.append(error)
                finally:
                    completed.set()
                    progressed.set()

            try:
                with self._state_lock:
                    self._io_thread = threading.Thread(
                        target=exchange, name="sam3-worker-ipc", daemon=False
                    )
                    self._io_thread.start()
                # Spawn to ready: bounded by the startup budget and the caller deadline.
                startup_limit = spawned_at + self.config.startup_timeout_seconds
                if not progressed.wait(
                    bounded_wait(max(0.0, min(startup_limit, deadline) - time.monotonic()))
                ):
                    if startup_limit <= deadline:
                        reason = "startup_timed_out"
                        raise WorkerStartupTimeoutError(
                            "SAM 3 compute worker did not become ready within its startup budget"
                        )
                    reason = "deadline_exceeded"
                    raise ServiceDeadlineError(
                        "SAM 3 compute worker exceeded the shared batch deadline during startup"
                    )
                if ready.is_set():
                    with self._state_lock:
                        self._last_startup_seconds = ready_at[0] - spawned_at
                        # A reused resident child loaded nothing for this request.
                        if not reuse:
                            self._startups_total += 1
                    # Ready to result: bounded by the inference budget and the caller deadline.
                    inference_limit = ready_at[0] + self.config.request_timeout_seconds
                    if not completed.wait(
                        bounded_wait(max(0.0, min(inference_limit, deadline) - time.monotonic()))
                    ):
                        reason = "deadline_exceeded"
                        raise ServiceDeadlineError(
                            "SAM 3 compute worker exceeded the shared batch deadline"
                        )
                completed.wait()
                if failures:
                    raise WorkerProtocolError("SAM 3 worker IPC failed") from failures[0]
                payload = received[0]
                if payload.get("kind") == "error":
                    check_envelope(payload, self._generation, "error", {"code", "diagnostic"})
                    code = payload["code"]
                    diagnostic = check_diagnostic(payload["diagnostic"])
                    if code not in {
                        "out_of_memory",
                        "setup_required",
                        "runtime_failed",
                        "unsupported_precision_baseline",
                    }:
                        raise WorkerProtocolError("SAM 3 worker error code is invalid")
                    reason = code
                    raise Sam3AdapterError(
                        code, "SAM 3 compute worker failed.", diagnostic=diagnostic
                    )
                if not ready.is_set():
                    raise WorkerProtocolError("SAM 3 worker returned a result before readiness")
                responses = parse_responses(payload, self._generation, items)
                with self._state_lock:
                    self._last_inference_seconds = time.monotonic() - ready_at[0]
                graceful = True
                return responses
            except BaseException:
                if reason == "completed":
                    reason = "runtime_failed"
                raise
            finally:
                if persistent and graceful and not failures and reports:
                    self._keep_resident(reports[-1])
                else:
                    self._stop(reason, graceful=graceful)
                if graceful and failures:
                    self._exit_reason = "protocol_failed"
                    raise WorkerProtocolError(
                        "SAM 3 worker emitted invalid trailing data"
                    ) from failures[0]

    def _reusable_child(self) -> bool:
        """Return whether a resident child can serve this batch; stop a dead or unproven one."""

        with self._state_lock:
            if not self.config.persistent or self._process is None:
                return False
            if self._resident and self._process.poll() is None:
                return True
        self._stop("stale_resident", graceful=False)
        return False

    def _keep_resident(self, report: WorkerResidencyReport | None) -> None:
        with self._state_lock:
            if self._io_thread is not None:
                self._io_thread.join(timeout=bounded_wait(self.config.kill_seconds))
                if self._io_thread.is_alive():
                    raise Sam3AdapterError("cleanup_failed", "SAM 3 IPC worker did not exit.")
                self._io_thread = None
            self._resident = True
            self._last_report = report
            self._exit_reason = None

    def _validate_batch_budget(self, items: tuple[SamWorkItem, ...]) -> None:
        if not 1 <= len(items) <= MAX_BATCH_ITEMS:
            raise WorkerProtocolError("worker batch size is invalid")
        identities: set[str] = set()
        estimated_bytes = 128
        for item in items:
            if (
                not isinstance(item, SamWorkItem)
                or not isinstance(item.image_bytes, bytes)
                or not 0 < len(item.image_bytes) <= self.config.max_image_bytes
            ):
                raise WorkerProtocolError("worker image exceeds its bound")
            if item.request.request_id in identities:
                raise WorkerProtocolError("worker batch request identities are duplicated")
            identities.add(item.request.request_id)
            estimated_bytes += 512 + ((len(item.image_bytes) + 2) // 3) * 4
            estimated_bytes += len(item.request.model_dump_json().encode("utf-8"))
            if estimated_bytes > self.config.max_frame_bytes:
                raise WorkerProtocolError("worker batch exceeds the IPC frame budget")

    def unload(self) -> None:
        """Stop an owned child even if inference is blocked in native code."""

        self._stop("closed", graceful=False)

    def close(self) -> None:
        """Permanently reject future starts, including a callback racing service close."""

        with self._state_lock:
            self._closed = True
        self.unload()

    def _stop(self, reason: str, *, graceful: bool) -> None:
        with self._state_lock:
            process = self._process
            self._resident = False
            self._last_report = None
            if process is None and self._cleanup_verified:
                return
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
                    if process.poll() is None:
                        self._escalated = True
                        if self._job is not None:
                            self._job.terminate()
                        elif sys.platform == "linux":
                            with suppress(ProcessLookupError):
                                os.killpg(process.pid, signal.SIGTERM)
                        else:
                            process.terminate()
                        try:
                            process.wait(timeout=bounded_wait(self.config.kill_seconds))
                        except subprocess.TimeoutExpired:
                            if sys.platform == "linux":
                                with suppress(ProcessLookupError):
                                    os.killpg(process.pid, signal.SIGKILL)
                            else:
                                process.kill()
                            process.wait(timeout=bounded_wait(self.config.kill_seconds))
                    self._exit_code = process.wait(timeout=bounded_wait(self.config.kill_seconds))
                    if not self._reaped:
                        self._generations_reaped += 1
                    self._reaped = True
                    # A group may contain descendants even after its leader exits.
                    if sys.platform == "linux":
                        with suppress(ProcessLookupError):
                            os.killpg(process.pid, signal.SIGKILL)
                if isinstance(process, WindowsOwnedProcess):
                    process.close()
                if self._job is not None:
                    self._job.close()
                    self._job = None
                if self._io_thread is not None:
                    self._io_thread.join(timeout=bounded_wait(self.config.kill_seconds))
                    if self._io_thread.is_alive():
                        raise RuntimeError("SAM 3 IPC worker did not exit")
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
            except BaseException as error:
                self._healthy = False
                self._cleanup_verified = False
                # Ownership is intentionally retained so close can retry and health
                # cannot claim successful teardown after a failed wait/kill/close.
                raise Sam3AdapterError(
                    "cleanup_failed", "SAM 3 compute cleanup is unverified."
                ) from error
            if reason == "completed" and self._exit_code != 0 and not self._escalated:
                raise Sam3AdapterError(
                    "runtime_failed", "SAM 3 child exited abnormally after its result."
                )

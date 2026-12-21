"""Owned llama.cpp server lifecycle for the local Qwen vision service."""

from __future__ import annotations

import json
import math
import os
import platform
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from image_correction.gpu_lease import (
    VLM_LEASE_LABEL,
    ExecutionGpuLeases,
    GpuLease,
    GpuLeaseConflictError,
    GpuLeaseManager,
    GpuLeaseTimeoutError,
    earliest_deadline,
    gpu_lease_manager_from_settings,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.linux_process_ownership import LinuxLaunchError, LinuxOwnedProcess
from image_correction.model_artifacts import (
    APPROVED_LLAMA_CPP_RELEASE_TAG,
    APPROVED_LLAMA_CPP_REVISION,
    QWEN4_LMF691_MODEL_ID,
    AcceleratorRuntime,
    ArtifactManifestError,
    ArtifactPlatform,
    ArtifactVerificationError,
    RuntimeArchitecture,
    RuntimeOperatingSystem,
    VerifiedArtifactSet,
    configured_qwen_manifest,
    verify_llama_cpp_runtime,
    verify_qwen_manifest,
)
from image_correction.paths import ProjectPathError, ProjectPaths, managed_environment_paths
from image_correction.resource_admission import admit_free
from image_correction.resource_envelope import (
    ResourceInventory,
    ResourceInventoryProbe,
    ResourceProbeError,
    discover_resource_inventory,
)
from image_correction.resources import (
    HostGpuLease,
    ResourceFootprint,
    ResourceManager,
    ResourceWaitError,
    residency_from_execution,
)
from image_correction.wait_limits import INT32_MAX, bounded_wait

from .owned_service_events import StartupReason, emit_failure
from .qwen_process_custody import WindowsQwenCustody, WindowsQwenProcess
from .sam3_process import project_python
from .sam3_process_ownership import ProcessOwnershipError
from .service_cold_start import LoadReading, combine_loads

# A caller that wants the startup telemetry of the lease it is about to take sets a mutable
# mapping here; ``to_thread`` copies the context, so the supervisor thread fills the same
# object. Nothing is recorded when no sink is set, so no signature or test double changes.
STARTUP_TIMING: ContextVar[dict[str, Any] | None] = ContextVar("qwen_startup_timing", default=None)
# Only the prompt-enhancement attempt sets this: its GPU-lease wait and model load then share
# one ``startup_timeout_seconds`` budget, which is what its static deadline is validated
# against. Every other caller (correction planner and verifier) keeps the original semantics:
# the lease wait and a fresh model-load window.
SHARED_STARTUP_BUDGET: ContextVar[bool] = ContextVar("qwen_shared_startup_budget", default=False)


class QwenServiceError(RuntimeError):
    """A redacted lifecycle error that never exposes local paths or output."""


class QwenLeaseStrandedError(QwenServiceError):
    """Owned process failed to stop; its GPU lease remains held."""


@dataclass(frozen=True, slots=True)
class QwenMeasurementArtifacts:
    """Local proof for one decision-835 measurement and its owned launches."""

    weights: VerifiedArtifactSet
    launcher: VerifiedArtifactSet
    distribution: str
    launcher_marker: Path

    def recheck(self, paths: ProjectPaths, config: QwenServerConfig) -> None:
        platform = self.launcher.manifest.platform
        if platform is None:
            raise ArtifactManifestError("the measured llama.cpp launcher lacks a platform")
        expected = configured_qwen_manifest(
            paths,
            model_id=config.model_alias,
            model_path=config.model_path,
            projector_path=config.mmproj_path,
            marker_path=self.weights.directory / ".artifact-manifest.json",
        )
        if self.weights.manifest != expected or self.weights.manifest_sha256 != expected.sha256:
            raise ArtifactManifestError("the Qwen launch does not use the measured split manifest")
        # Windows ctime is creation time, so its stat signature cannot always show a rewrite.
        if verify_qwen_manifest(paths, expected, fresh=sys.platform == "win32") != self.weights:
            raise ArtifactManifestError("the Qwen launch does not use its measured artifact files")
        launcher = verify_llama_cpp_runtime(
            paths,
            distribution=self.distribution,
            manifest_path=self.launcher_marker,
            executable_path=config.executable_path,
            target=platform,
        )
        if launcher != self.launcher:
            raise ArtifactManifestError(
                "the configured llama.cpp launcher changed after measurement"
            )


def verify_qwen_measurement_artifacts(resolved: object) -> QwenMeasurementArtifacts:
    """Measure both pinned shards, the projector and the pinned native launcher offline."""
    paths = getattr(resolved, "project_paths", None)
    settings = getattr(resolved, "settings", None)
    vision = getattr(settings, "vision", None)
    components = getattr(resolved, "component_paths", {})
    if (
        not isinstance(paths, ProjectPaths)
        or vision is None
        or vision.model_alias != QWEN4_LMF691_MODEL_ID
        or vision.deployment_mode != "managed_local"
        or vision.runtime != "llama_cpp"
        or vision.runtime_release != APPROVED_LLAMA_CPP_RELEASE_TAG
        or vision.runtime_revision != APPROVED_LLAMA_CPP_REVISION
    ):
        raise ArtifactManifestError(
            "the split measurement needs the pinned managed llama.cpp runtime"
        )
    from .vlm_selection import require_vision_registry_identity

    require_vision_registry_identity(vision, vision.model_alias)
    try:
        model = components["vision_gguf"]
        projector = components["vision_mmproj"]
        marker = components["vision_artifact_manifest"]
        executable = components["vision_runtime_executable"]
        launcher_marker = components["vision_runtime_manifest"]
    except KeyError:
        raise ArtifactManifestError("the split measurement paths are incomplete") from None
    target = ArtifactPlatform(
        RuntimeOperatingSystem(vision.runtime_os),
        RuntimeArchitecture(vision.runtime_architecture),
        AcceleratorRuntime(vision.runtime_accelerator),
    )
    weights_manifest = configured_qwen_manifest(
        paths,
        model_id=vision.model_alias,
        model_path=vision.gguf_model_path,
        projector_path=vision.mmproj_path,
        marker_path=vision.artifact_manifest_path,
    )
    if (model, projector, marker) != (
        paths.root / weights_manifest.destination / weights_manifest.files[0].filename,
        paths.root / weights_manifest.destination / weights_manifest.files[-1].filename,
        paths.root / weights_manifest.destination / ".artifact-manifest.json",
    ):
        raise ArtifactManifestError("resolved split artifact paths differ from the measured layout")
    launcher = verify_llama_cpp_runtime(
        paths,
        distribution=vision.runtime_distribution,
        manifest_path=launcher_marker,
        executable_path=executable,
        target=target,
    )
    return QwenMeasurementArtifacts(
        verify_qwen_manifest(paths, weights_manifest, fresh=True),
        launcher,
        vision.runtime_distribution,
        launcher_marker,
    )


@dataclass(frozen=True, slots=True)
class QwenServerConfig:
    """Validated llama-server launch settings for one local model process."""

    executable_path: Path
    model_path: Path
    mmproj_path: Path
    thinking: bool
    reasoning_budget_tokens: int
    host: str
    port: int
    model_alias: str
    context_size: int
    parallel_slots: int
    gpu_layers: int
    device: str | None
    image_min_tokens: int
    image_max_tokens: int
    startup_timeout_seconds: float
    shutdown_timeout_seconds: float
    poll_interval_seconds: float
    probe_timeout_seconds: float
    mmproj_offload: bool
    split_mode: str | None = None
    tensor_split: tuple[float, ...] | None = None
    main_gpu: int | None = None
    # ``vision.resources.cpu_threads`` as ``--threads`` (B3); None leaves the llama.cpp default.
    cpu_threads: int | None = None
    measurement_artifacts: QwenMeasurementArtifacts | None = None

    def validate(self, paths: ProjectPaths) -> QwenServerConfig:
        """Return this config after proving its types, bounds and containment."""

        if (self.model_alias == QWEN4_LMF691_MODEL_ID) != (self.measurement_artifacts is not None):
            raise ValueError("the Qwen4 launcher requires split measurement artifacts")
        for candidate, approved in (
            (self.executable_path, {"build", "models"}),
            (self.model_path, {"models"}),
            (self.mmproj_path, {"models"}),
        ):
            paths.resolve(candidate, approved_directories=approved, require_exists=True)
        if self.host != "127.0.0.1":
            raise ValueError("Qwen service must bind to the IPv4 loopback address")
        if type(self.port) is not int or not 1_024 <= self.port <= 65_535:
            raise ValueError("Qwen service port is invalid")
        if not self.model_alias or len(self.model_alias) > 128:
            raise ValueError("Qwen model alias is invalid")
        # No source ceiling on the context or image token budget (decision 315): llama.cpp
        # takes a larger context than the GGUF was trained on and the profile chooses it.
        integer_bounds = (
            (self.context_size, 1_024, None),
            (self.parallel_slots, 2, None),
            (self.image_min_tokens, 1, None),
            (self.image_max_tokens, 1, None),
        )
        if any(
            type(value) is not int or value < minimum or (maximum is not None and value > maximum)
            for value, minimum, maximum in integer_bounds
        ):
            raise ValueError("Qwen server resource setting is invalid")
        # llama.cpp offloads at most the model's layers: no source ceiling (decision 315).
        if type(self.gpu_layers) is not int or self.gpu_layers < 0:
            raise ValueError("Qwen server resource setting is invalid")
        if self.cpu_threads is not None and (
            type(self.cpu_threads) is not int or self.cpu_threads < 1
        ):
            raise ValueError("Qwen server CPU thread count is invalid")
        if self.image_min_tokens > self.image_max_tokens:
            raise ValueError("Qwen image token range is invalid")
        if type(self.thinking) is not bool or type(self.reasoning_budget_tokens) is not int:
            raise ValueError("Qwen reasoning controls have invalid types")
        if self.reasoning_budget_tokens < 0:
            raise ValueError("Qwen reasoning budget must not be negative")
        if self.thinking and self.reasoning_budget_tokens == 0:
            raise ValueError("thinking Qwen requires a positive reasoning budget")
        if not self.thinking and self.reasoning_budget_tokens != 0:
            raise ValueError("non-thinking Qwen requires a zero reasoning budget")
        if self.device is not None and (
            not self.device or len(self.device) > 512 or any(char.isspace() for char in self.device)
        ):
            raise ValueError("Qwen device selector is invalid")
        # No source ceiling on a timeout (decision 315): a slow disk or a large model needs
        # a longer start-up and the profile chooses it; only a non-finite value is refused.
        for value in (
            self.startup_timeout_seconds,
            self.shutdown_timeout_seconds,
            self.poll_interval_seconds,
            self.probe_timeout_seconds,
        ):
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError("Qwen service timeout is invalid")
        if type(self.mmproj_offload) is not bool:
            raise ValueError("Qwen projector placement must be a boolean")
        if self.split_mode not in {None, "none", "layer", "row", "tensor"}:
            raise ValueError("Qwen split mode is invalid")
        if self.split_mode is None and (self.tensor_split is not None or self.main_gpu is not None):
            raise ValueError("Qwen sharding flags require an explicit split mode")
        if self.split_mode == "tensor":
            if (
                self.tensor_split is None
                or len(self.tensor_split) < 2
                or any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or value <= 0
                    for value in self.tensor_split
                )
            ):
                raise ValueError("Qwen tensor split is invalid")
        elif self.tensor_split is not None:
            raise ValueError("Qwen tensor weights require tensor split mode")
        if self.main_gpu is not None:
            if type(self.main_gpu) is not int or not 0 <= self.main_gpu <= INT32_MAX:
                raise ValueError("Qwen main GPU index is invalid")
            if self.split_mode not in {"none", "row"}:
                raise ValueError("Qwen main GPU is supported only for none or row split mode")
        return self

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}/v1"

    def command(self) -> tuple[str, ...]:
        """Build an argument-only command with no network download option."""

        if self.model_alias == QWEN4_LMF691_MODEL_ID and self.measurement_artifacts is None:
            raise ValueError("the Qwen4 launcher requires split measurement artifacts")
        command = [
            str(self.executable_path),
            "--model",
            str(self.model_path),
            "--mmproj",
            str(self.mmproj_path),
            "--alias",
            self.model_alias,
            "--host",
            self.host,
            "--port",
            str(self.port),
            "--ctx-size",
            str(self.context_size),
            "--parallel",
            str(self.parallel_slots),
            "--n-gpu-layers",
            str(self.gpu_layers),
            "--image-max-tokens",
            str(self.image_max_tokens),
            "--image-min-tokens",
            str(self.image_min_tokens),
            "--jinja",
            "--no-context-shift",
            "--reasoning",
            "on" if self.thinking else "off",
            "--reasoning-budget",
            str(self.reasoning_budget_tokens),
        ]
        if self.device is not None:
            command.extend(("--device", self.device))
        if self.cpu_threads is not None:
            command.extend(("--threads", str(self.cpu_threads)))
        if self.split_mode is not None:
            command.extend(("--split-mode", self.split_mode))
        if self.tensor_split is not None:
            command.extend(("--tensor-split", ",".join(str(value) for value in self.tensor_split)))
        if self.main_gpu is not None:
            command.extend(("--main-gpu", str(self.main_gpu)))
        command.append("--mmproj-offload" if self.mmproj_offload else "--no-mmproj-offload")
        return tuple(command)


ProcessFactory = Callable[..., subprocess.Popen[bytes]]
ReadinessProbe = Callable[[str, str, float], bool]


class QwenSizingError(QwenServiceError):
    """A replica start refused or stopped by the ``cap: none`` sizing check (B3)."""

    def __init__(self, reason: StartupReason) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class QwenReplicaSizing:
    """``vision.resources`` of one llama-server process (``cap: none``, B3, Q4).

    llama.cpp has no allocator cap, so the budget only sizes: before spawn every GPU of the
    replica must have budget plus reserve free and the host its RAM budget available; after
    readiness the replica's board-use delta on each GPU must stay within budget plus reserve.
    The check attributes the delta to this replica because the GPU lease (``time_shared``) or
    the host set (``exclusive``) keeps every other project service off those GPUs meanwhile.
    """

    gpu_ids: tuple[int, ...]
    vram_budget_bytes: Mapping[int, int]
    vram_reserve_bytes: int
    ram_budget_bytes: int
    probe_timeout_seconds: float
    inventory_probe: ResourceInventoryProbe = discover_resource_inventory

    def _inventory(self, include_gpus: bool) -> ResourceInventory:
        """Probe the board; a failed probe is a sizing refusal, the family callers map."""

        try:
            return self.inventory_probe(self.probe_timeout_seconds, include_gpus)
        except ResourceProbeError:
            raise QwenSizingError("resource_limited") from None

    def admit(self) -> dict[int, int]:
        """Refuse a start without room; return each GPU's board use before spawn."""

        inventory = self._inventory(bool(self.gpu_ids))
        if inventory.host.available_bytes < self.ram_budget_bytes:
            raise QwenSizingError("resource_limited")
        by_id = {item.device_id: item for item in inventory.devices}
        used: dict[int, int] = {}
        for gpu in self.gpu_ids:
            device = by_id.get(gpu)
            if device is None or not admit_free(
                self.vram_budget_bytes[gpu], self.vram_reserve_bytes, device.available_bytes
            ):
                raise QwenSizingError("resource_limited")
            used[gpu] = device.total_bytes - device.available_bytes
        return used

    def verify(self, used_before: Mapping[int, int]) -> None:
        """Refuse a ready replica whose board-use delta exceeds budget plus reserve."""

        if not self.gpu_ids:
            return
        inventory = self._inventory(True)
        by_id = {item.device_id: item for item in inventory.devices}
        for gpu in self.gpu_ids:
            device = by_id.get(gpu)
            if device is None:
                raise QwenSizingError("vlm_budget_exceeded")
            delta = device.total_bytes - device.available_bytes - used_before[gpu]
            if delta > self.vram_budget_bytes[gpu] + self.vram_reserve_bytes:
                raise QwenSizingError("vlm_budget_exceeded")


def _default_readiness_probe(base_url: str, model_alias: str, timeout: float) -> bool:
    opener = build_opener(ProxyHandler({}))
    try:
        health_request = Request(base_url.removesuffix("/v1") + "/health")
        with opener.open(health_request, timeout=bounded_wait(timeout)) as response:
            health = loads_bounded(response.read(4_096), max_depth=MAX_STORED_JSON_DEPTH)
        with opener.open(Request(base_url + "/models"), timeout=bounded_wait(timeout)) as response:
            models = loads_bounded(response.read(65_536), max_depth=MAX_STORED_JSON_DEPTH)
    except JsonDepthError:
        raise QwenServiceError("readiness response nesting is invalid") from None
    except (
        HTTPError,
        URLError,
        OSError,
        TimeoutError,
        ValueError,
        json.JSONDecodeError,
    ):
        return False
    identifiers = (
        {item.get("id") for item in models.get("data", ()) if isinstance(item, dict)}
        if isinstance(models, dict)
        else set()
    )
    return isinstance(health, dict) and health.get("status") == "ok" and model_alias in identifiers


class QwenServerSupervisor:
    """Start one owned server on demand and stop it deterministically."""

    def __init__(
        self,
        paths: ProjectPaths,
        config: QwenServerConfig,
        *,
        process_factory: ProcessFactory | None = None,
        readiness_probe: ReadinessProbe = _default_readiness_probe,
        clock: Callable[[], float] = time.monotonic,
        wait: Callable[[float], None] = time.sleep,
        gpu_lease: tuple[GpuLeaseManager, tuple[int, ...]] | None = None,
        residency: tuple[ResourceManager, str] | None = None,
        sizing: QwenReplicaSizing | None = None,
        runtime_roots: tuple[Path, Path] | None = None,
        service_id: str | None = None,
    ) -> None:
        self._paths = paths
        self._config = config.validate(paths)
        self._sizing = sizing
        self._runtime_roots = runtime_roots
        self._service_id = service_id
        self._process_factory = process_factory
        self._readiness_probe = readiness_probe
        self._clock = clock
        self._wait = wait
        self._process: subprocess.Popen[bytes] | WindowsQwenProcess | LinuxOwnedProcess | None = (
            None
        )
        self._lock = threading.RLock()
        self._leases = 0
        # R2 WP12-A1: the host GPU lease is held from before spawn until the owned
        # server is reaped; a failed stop keeps it held until process exit.
        self._gpu_lease_request = gpu_lease
        self._held_gpu_lease: GpuLease | WindowsQwenCustody | None = None
        self._unleased_custody: WindowsQwenCustody | None = None
        # QA P2-2: lease state has its own short lock, so a snapshot never waits for a
        # start or stop that holds ``_lock`` across a spawn, readiness poll or lease wait.
        self._lease_state = threading.Lock()
        self._holds_gpu_lease = False
        self._stop_failed = False
        # Cold-start evidence (S6): servers that reached readiness and the spawn-to-ready time
        # of the latest, on the real monotonic clock (``clock`` may be a scripted test clock).
        # Plain attribute reads, like ``loaded``: never taken under ``_lock``.
        self._startups_total = 0
        self._last_load_seconds: float | None = None
        # Execution warm pool (decision 320(2)): the manager owns the drain decision, so a
        # drained server stays loaded for the idle grace instead of stopping at zero leases.
        self._residency = residency

    def gpu_lease_snapshot(self) -> dict[str, Any] | None:
        """Return this replica's non-sensitive lease state, or ``None`` without sharing.

        Never takes the supervisor lock: it is safe to call from an event loop while
        another thread starts or stops the replica.
        """

        if self._gpu_lease_request is None:
            return None
        manager, gpu_ids = self._gpu_lease_request
        with self._lease_state:
            held = self._holds_gpu_lease
        return {**manager.snapshot(), "gpu_ids": list(gpu_ids), "replica_holds_lease": held}

    @property
    def stranded(self) -> bool:
        """A failed stop left the owned server (and its GPU lease) alive: only a restart helps.

        A plain flag read, like :meth:`gpu_lease_snapshot`: safe on an event loop while another
        thread starts or stops the replica (the readiness route must never wait for a start).
        """

        return self._stop_failed

    @property
    def loaded(self) -> bool:
        """The owned server process is alive; a lock-free read for the readiness route."""

        process = self._process
        if isinstance(process, LinuxOwnedProcess):
            return process.running_without_wait()
        return process is not None and process.poll() is None

    @property
    def startups_total(self) -> int:
        return self._startups_total

    @property
    def last_load_seconds(self) -> float | None:
        return self._last_load_seconds

    @property
    def running(self) -> bool:
        with self._lock:
            return self._process is not None and self._process.poll() is None

    @property
    def owned_pid(self) -> int | None:
        """Return the currently owned child PID for internal lifecycle evidence."""

        with self._lock:
            process = self._process
            if process is None or not self.running:
                return None
            return process.worker_pid if isinstance(process, LinuxOwnedProcess) else process.pid

    @property
    def active_leases(self) -> int:
        """Return the number of in-flight callers sharing the owned service."""

        with self._lock:
            return self._leases

    @property
    def base_url(self) -> str:
        """Return this replica's validated loopback endpoint for client construction."""

        return self._config.base_url

    @property
    def parallel_slots(self) -> int:
        return self._config.parallel_slots

    @property
    def maximum_stop_seconds(self) -> float:
        """Return the two configured terminate/kill wait windows."""

        return self._config.shutdown_timeout_seconds * 2

    @contextmanager
    def lease(
        self,
        *,
        deadline: float | None = None,
        shutdown_deadline: float | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[QwenServerSupervisor]:
        """Keep one shared server alive until the last concurrent caller exits."""

        if self._residency is not None:
            with self._resident_lease(deadline, shutdown_deadline, cancel_event):
                yield self
            return
        with self._lock:
            if self._leases == 0:
                self.start(
                    deadline=deadline,
                    shutdown_deadline=shutdown_deadline,
                    cancel_event=cancel_event,
                )
            self._leases += 1
        try:
            yield self
        finally:
            with self._lock:
                self._leases -= 1
                if self._leases == 0:
                    self._stop_locked(deadline=shutdown_deadline)

    @contextmanager
    def _resident_lease(
        self,
        deadline: float | None,
        shutdown_deadline: float | None,
        cancel_event: threading.Event | None,
    ) -> Iterator[None]:
        """Lease through the execution pool: it starts on demand and decides stop versus stay.

        This caller's own ``deadline`` and ``cancel_event`` bound its start and its wait for
        another caller's transition. Every pooled stop (drain, idle, contention, close and a
        failed start's cleanup) may outlive the request, so it uses the configured
        ``shutdown_timeout_seconds`` and never ``shutdown_deadline`` (review N1); the client's
        cleanup reserve already covers ``maximum_stop_seconds``.
        """

        assert self._residency is not None
        manager, name = self._residency
        # The manager waits on ``time.monotonic``; this supervisor's deadlines use its clock.
        wait_deadline = None if deadline is None else time.monotonic() + deadline - self._clock()
        try:
            manager.acquire(
                name,
                start=partial(self.start, deadline=deadline, cancel_event=cancel_event),
                deadline=wait_deadline,
                cancel=cancel_event,
                poll_seconds=None if cancel_event is None else self._config.poll_interval_seconds,
            )
        except ResourceWaitError as error:
            # Same outcomes as this caller's own start: cancelled, or not ready in time.
            if error.reason == "cancelled":
                emit_failure("model_load", descendant=True, reason="startup_cancelled")
                raise QwenServiceError("Qwen service startup was cancelled") from error
            emit_failure("model_load", descendant=True, reason="readiness_deadline_exceeded")
            raise QwenServiceError(
                "Qwen service did not become ready before its deadline"
            ) from error
        with self._lock:
            self._leases += 1
        try:
            yield
        finally:
            with self._lock:
                self._leases -= 1
            manager.release(name)

    def resident_stop(self) -> None:
        """Pool callback: reap the owned server within the configured shutdown budget."""

        with self._lock:
            self._stop_locked()

    def start(
        self,
        *,
        deadline: float | None = None,
        shutdown_deadline: float | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        """Start and identify the configured service, or clean up on failure."""

        with self._lock:
            if self._stop_failed:
                if self._held_gpu_lease is not None:
                    raise QwenLeaseStrandedError("gpu_lease_stranded")
                raise QwenServiceError("service_cleanup_incomplete")
            if self.loaded:
                return
            if cancel_event is not None and cancel_event.is_set():
                emit_failure("model_load", descendant=True, reason="startup_cancelled")
                raise QwenServiceError("Qwen service startup was cancelled")
            if self._process is not None:
                try:
                    self._stop_locked(deadline=shutdown_deadline)
                except BaseException:
                    emit_failure("model_load", descendant=True, reason="owned_cleanup_failed")
                    raise
            if self._config.measurement_artifacts is not None:
                try:
                    self._recheck_measurement_artifacts(deadline)
                except QwenServiceError:
                    emit_failure("configuration", descendant=True)
                    raise
            try:
                self._require_available_port()
            except BaseException:
                emit_failure("bind", descendant=True)
                raise
            try:
                environment = self._runtime_environment()
            except BaseException:
                emit_failure("configuration", descendant=True)
                raise
            startup_reason: StartupReason = "gpu_lease_failed"
            # Extra clock reads only feed the telemetry sink or the shared enhancement budget;
            # otherwise the clock sequence is exactly the original lease and readiness loop's.
            shared = SHARED_STARTUP_BUDGET.get()
            timed = STARTUP_TIMING.get() is not None
            startup_began = self._clock() if shared or timed else None
            startup_limit = (
                None
                if startup_began is None
                else startup_began + self._config.startup_timeout_seconds
            )
            lease_limit = startup_limit if shared else None
            lease_done: float | None = None
            spawned: float | None = None
            load_began: float | None = None
            outcome = "ready"
            try:
                self._acquire_gpu_lease(
                    deadline
                    if lease_limit is None
                    else lease_limit
                    if deadline is None
                    else min(lease_limit, deadline),
                    environment,
                )
                lease_done = self._clock() if timed else None
                startup_reason = "resource_limited"
                used_before = None if self._sizing is None else self._sizing.admit()
                startup_reason = "child_spawn_failed"
                launch_deadline = (
                    deadline if not shared else earliest_deadline((startup_limit, deadline))
                )
                self._launch_process(environment, deadline=launch_deadline)
                assert self._process is not None
                spawned = self._clock() if timed else None
                load_began = time.monotonic()
                startup_reason = "model_load_failed"
                configured_deadline = (
                    startup_limit
                    if startup_limit is not None and shared
                    else self._clock() + self._config.startup_timeout_seconds
                )
                effective_deadline = (
                    configured_deadline if deadline is None else min(configured_deadline, deadline)
                )
                while self._clock() < effective_deadline:
                    if cancel_event is not None and cancel_event.is_set():
                        startup_reason = "startup_cancelled"
                        raise QwenServiceError("Qwen service startup was cancelled")
                    if self._process.poll() is not None:
                        startup_reason = "child_exited_before_ready"
                        raise QwenServiceError("Qwen service exited before readiness")
                    remaining = effective_deadline - self._clock()
                    if remaining <= 0:
                        break
                    if self._readiness_probe(
                        self._config.base_url,
                        self._config.model_alias,
                        min(self._config.probe_timeout_seconds, remaining),
                    ):
                        if self._sizing is not None and used_before is not None:
                            startup_reason = "vlm_budget_exceeded"
                            self._sizing.verify(used_before)
                        self._last_load_seconds = (
                            None if load_began is None else time.monotonic() - load_began
                        )
                        self._startups_total += 1
                        return
                    remaining = effective_deadline - self._clock()
                    if remaining > 0:
                        self._wait(min(self._config.poll_interval_seconds, remaining))
                startup_reason = "readiness_deadline_exceeded"
                raise QwenServiceError("Qwen service did not become ready before its deadline")
            except BaseException as error:
                if isinstance(error, GpuLeaseTimeoutError):
                    startup_reason = "gpu_lease_timeout"
                elif isinstance(error, GpuLeaseConflictError):
                    startup_reason = "gpu_lease_conflict"
                elif isinstance(error, QwenSizingError):
                    startup_reason = error.reason
                outcome = startup_reason
                emit_failure("model_load", descendant=True, reason=startup_reason)
                self._stop_locked(deadline=shutdown_deadline)
                if isinstance(error, ProcessOwnershipError):
                    raise QwenServiceError("Qwen native process ownership failed") from error
                raise
            finally:
                self._record_startup_timing(
                    startup_began,
                    lease_done,
                    spawned,
                    outcome,
                    bounded_by_work_deadline=(
                        deadline is not None
                        and startup_limit is not None
                        and deadline < startup_limit
                    ),
                )

    def _record_startup_timing(
        self,
        began: float | None,
        lease_done: float | None,
        spawned: float | None,
        outcome: str,
        *,
        bounded_by_work_deadline: bool,
    ) -> None:
        sink = STARTUP_TIMING.get()
        if sink is None or began is None:
            return
        ended = self._clock()
        sink.update(
            {
                "server_started": True,
                "startup_outcome": outcome,
                "startup_timeout_seconds": self._config.startup_timeout_seconds,
                "startup_bounded_by_work_deadline": bounded_by_work_deadline,
                "gpu_lease_wait_seconds": (
                    max(0.0, (lease_done if lease_done is not None else ended) - began)
                    if self._gpu_lease_request is not None
                    else 0.0
                ),
                "vlm_load_seconds": (max(0.0, ended - spawned) if spawned is not None else 0.0),
            }
        )

    def stop(self) -> None:
        """Terminate only the process created by this supervisor."""

        with self._lock:
            if self._leases:
                raise QwenServiceError("Qwen service still has active request leases")
            self._stop_locked()

    def _acquire_gpu_lease(self, deadline: float | None, environment: Mapping[str, str]) -> None:
        if self._gpu_lease_request is None or self._held_gpu_lease is not None:
            return
        manager, gpu_ids = self._gpu_lease_request
        # The lease wait is part of the startup budget, bounded by its own timeout.
        startup_deadline = self._clock() + self._config.startup_timeout_seconds
        limit = startup_deadline if deadline is None else min(startup_deadline, deadline)
        if sys.platform == "win32" and self._process_factory is None:
            self._held_gpu_lease = _windows_custody(
                self._paths,
                self._config,
                environment,
                lease=(manager, gpu_ids),
                deadline=time.monotonic() + limit - self._clock(),
            )
        else:
            self._held_gpu_lease = manager.acquire(gpu_ids, deadline=limit)
        with self._lease_state:
            self._holds_gpu_lease = True

    def _release_gpu_lease(self, *, seconds: float) -> None:
        lease = self._held_gpu_lease
        if lease is not None:
            if isinstance(lease, WindowsQwenCustody):
                lease.finish(seconds=seconds)
            else:
                lease.release()
            self._held_gpu_lease = None
            with self._lease_state:
                self._holds_gpu_lease = False

    def _launch_process(self, environment: Mapping[str, str], *, deadline: float | None) -> None:
        self._recheck_measurement_artifacts(deadline)
        command = self._config.command()
        if self._process_factory is not None:
            self._process = self._process_factory(
                command, env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return
        lease: HostGpuLease | None = self._held_gpu_lease
        if self._residency is not None:
            manager, name = self._residency
            lease = manager.host_gpu_lease_during_start(name)
        seconds = self._config.startup_timeout_seconds
        if deadline is not None:
            seconds = min(seconds, deadline - self._clock())
        if seconds <= 0:
            raise QwenServiceError("Qwen service startup budget expired before process launch")
        if sys.platform == "win32":
            launch_limit = time.monotonic() + seconds
            if lease is None:
                self._unleased_custody = custody = _windows_custody(
                    self._paths, self._config, environment, deadline=launch_limit
                )
            elif isinstance(lease, WindowsQwenCustody):
                custody = lease
            else:
                raise QwenServiceError("Qwen Windows GPU lease has no surviving custodian")
            owned = self._process = custody.register()
            owned.start(command, environment, seconds=launch_limit - time.monotonic())
        elif sys.platform == "linux":
            if lease is not None and not isinstance(lease, GpuLease):
                raise QwenServiceError("Qwen Linux GPU lease cannot be handed to its guardian")
            try:
                self._process = LinuxOwnedProcess.spawn(
                    argv=command,
                    cwd=self._paths.root,
                    env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    startup_timeout_seconds=seconds,
                    shutdown_seconds=self._config.shutdown_timeout_seconds,
                    kill_seconds=self._config.shutdown_timeout_seconds,
                    inherit_fds=() if lease is None else lease.inheritable_descriptors(),
                    guardian_python=project_python(self._paths.root),
                )
            except LinuxLaunchError as error:
                if error.owner is not None and not error.owner.cleanup_verified:
                    self._process = error.owner
                raise QwenServiceError("Qwen Linux native process launch failed") from error
        else:
            raise QwenServiceError("Qwen managed process ownership is unsupported on this platform")

    def _recheck_measurement_artifacts(self, deadline: float | None) -> None:
        proof = self._config.measurement_artifacts
        if proof is None:
            return
        try:
            proof.recheck(self._paths, self._config)
        except (ValueError, ArtifactVerificationError, OSError) as error:
            raise QwenServiceError("Qwen measurement artifact verification failed") from error
        if deadline is not None and self._clock() >= deadline:
            raise QwenServiceError("Qwen measurement artifact verification exhausted the deadline")

    def _stop_locked(self, *, deadline: float | None = None) -> None:
        try:
            if (
                isinstance(self._process, (WindowsQwenProcess, LinuxOwnedProcess))
                or isinstance(self._held_gpu_lease, WindowsQwenCustody)
                or self._unleased_custody is not None
            ):
                limit = self._clock() + self.maximum_stop_seconds
                deadline = limit if deadline is None else min(limit, deadline)
            self._stop_process_locked(deadline=deadline)
            if self._unleased_custody is not None:
                self._unleased_custody.finish(seconds=self._remaining_custody_seconds(deadline))
                self._unleased_custody = None
            self._release_gpu_lease(seconds=self._remaining_custody_seconds(deadline))
        except BaseException as error:
            self._stop_failed = True
            if (
                isinstance(error, (QwenServiceError, ProcessOwnershipError))
                and self._held_gpu_lease is not None
            ):
                raise QwenLeaseStrandedError("gpu_lease_stranded") from error
            if isinstance(error, ProcessOwnershipError):
                raise QwenServiceError("Qwen service process tree could not be reaped") from error
            raise
        self._stop_failed = False

    def _remaining_custody_seconds(self, deadline: float | None) -> float:
        # Adding the budget to a monotonic timestamp can round the deadline upward.
        budget = self.maximum_stop_seconds
        if deadline is None:
            return budget
        return min(budget, max(0.0, deadline - self._clock()))

    def _stop_process_locked(self, *, deadline: float | None = None) -> None:
        process = self._process
        if process is None:
            return
        if isinstance(process, (WindowsQwenProcess, LinuxOwnedProcess)):
            seconds = self._remaining_custody_seconds(deadline)
            if seconds <= 0:
                raise QwenServiceError(
                    "Qwen service could not be reaped before its shutdown deadline"
                )
            if isinstance(process, WindowsQwenProcess):
                process.stop(seconds=seconds)
            else:
                process.stop(timeout=seconds)
            self._process = None
            return
        if process.poll() is not None:
            self._process = None
            return
        try:
            process.terminate()
            graceful_timeout = self._remaining_stop_timeout(deadline)
            try:
                if graceful_timeout <= 0:
                    raise subprocess.TimeoutExpired("redacted", 0)
                process.wait(timeout=bounded_wait(graceful_timeout))
            except subprocess.TimeoutExpired:
                process.kill()
                kill_timeout = self._remaining_stop_timeout(deadline)
                if kill_timeout <= 0:
                    if process.poll() is None:
                        raise QwenServiceError(
                            "Qwen service could not be reaped before its shutdown deadline"
                        ) from None
                else:
                    process.wait(timeout=bounded_wait(kill_timeout))
        except (OSError, subprocess.SubprocessError) as error:
            if process.poll() is not None:
                self._process = None
                return
            raise QwenServiceError("Qwen service could not be stopped") from error
        if process.poll() is None:
            raise QwenServiceError("Qwen service did not stop after escalation")
        self._process = None

    def _remaining_stop_timeout(self, deadline: float | None) -> float:
        if deadline is None:
            return self._config.shutdown_timeout_seconds
        return min(
            self._config.shutdown_timeout_seconds,
            max(0.0, deadline - self._clock()),
        )

    def _require_available_port(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                candidate.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                candidate.bind((self._config.host, self._config.port))
            except OSError as error:
                raise QwenServiceError("Qwen service port is unavailable") from error

    def _runtime_environment(self) -> dict[str, str]:
        environment = {
            "PATH": str(Path(self._config.executable_path).parent),
            "NO_PROXY": "127.0.0.1,localhost",
        }
        if self._runtime_roots is not None:
            try:
                environment.update(
                    managed_environment_paths(
                        self._paths.root, *self._runtime_roots, self._service_id
                    )
                )
            except (OSError, ProjectPathError) as error:
                raise QwenServiceError("managed cache or temporary path is unavailable") from error
        elif self._process_factory is None:
            raise QwenServiceError("managed cache or temporary roots are missing")
        system_root = os.environ.get("SYSTEMROOT")
        if system_root:
            environment["SYSTEMROOT"] = system_root
            environment["WINDIR"] = system_root
        return environment

    def __enter__(self) -> QwenServerSupervisor:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()


class QwenSupervisorPool:
    """Dynamically lease independent replicas or one explicit sharded server."""

    def __init__(
        self,
        supervisors: tuple[QwenServerSupervisor, ...],
        *,
        failure_cooldown_seconds: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        residency: ResourceManager | None = None,
        declaration: GpuLeaseManager | None = None,
    ) -> None:
        if not supervisors:
            raise ValueError("Qwen supervisor pool cannot be empty")
        if (
            not isinstance(failure_cooldown_seconds, (int, float))
            or isinstance(failure_cooldown_seconds, bool)
            or not math.isfinite(failure_cooldown_seconds)
            or not failure_cooldown_seconds > 0
        ):
            raise ValueError("Qwen replica failure cooldown is invalid")
        self._supervisors = supervisors
        self._lock = threading.RLock()
        self._reservations = [0 for _ in supervisors]
        self._failure_until = [0.0 for _ in supervisors]
        self._failure_cooldown_seconds = float(failure_cooldown_seconds)
        self._clock = clock
        self._closed = False
        self._residency = residency
        self._declaration = declaration

    @property
    def supervisors(self) -> tuple[QwenServerSupervisor, ...]:
        return self._supervisors

    def require_measurement_configuration(self, resolved: object) -> None:
        configs = tuple(supervisor._config for supervisor in self._supervisors)
        proof = configs[0].measurement_artifacts
        if proof is None or configs != managed_qwen_server_configs(
            resolved, measurement_artifacts=proof
        ):
            raise ValueError("the managed pool does not match the split measurement proof")
        for supervisor in self._supervisors:
            proof.recheck(supervisor._paths, supervisor._config)

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    def load_reading(self) -> LoadReading | None:
        """The replicas' own start count and spawn-to-ready time (lock-free reads)."""

        return combine_loads(
            ((item.startups_total, item.last_load_seconds) for item in self._supervisors),
            scope="server_spawn_to_ready",
        )

    @property
    def busy_replicas(self) -> int:
        """Replicas with at least one reserved caller (the pool lock is held only briefly)."""

        with self._lock:
            return sum(1 for reserved in self._reservations if reserved)

    @property
    def maximum_stop_seconds(self) -> float:
        """Return the largest deterministic replica teardown allowance."""

        return max(item.maximum_stop_seconds for item in self._supervisors)

    def start(self) -> None:
        """Activate the owned declarations without starting a replica."""
        with self._lock:
            if self._closed:
                raise QwenServiceError("Managed Qwen supervisor pool is closed")
            if self._declaration is not None:
                self._declaration.publish_protocol()
            if self._residency is not None:
                self._residency.start()

    @contextmanager
    def lease(
        self,
        *,
        deadline: float | None = None,
        shutdown_deadline: float | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[QwenServerSupervisor]:
        """Reserve fairly, then start outside the pool lock and stop on release."""

        context = None
        selected = -1
        with self._lock:
            self.start()
            now = self._clock()
            candidates = [
                (
                    self._reservations[index],
                    index,
                    supervisor,
                )
                for index, supervisor in enumerate(self._supervisors)
                if self._failure_until[index] <= now
            ]
            if not candidates:
                raise QwenServiceError("No healthy managed Qwen replica is available")
            _active, selected, supervisor = min(candidates, key=lambda item: (item[0], item[1]))
            self._reservations[selected] += 1
            context = (
                supervisor.lease()
                if deadline is None and shutdown_deadline is None and cancel_event is None
                else supervisor.lease(
                    deadline=deadline,
                    shutdown_deadline=shutdown_deadline,
                    cancel_event=cancel_event,
                )
            )
        try:
            context.__enter__()
        except BaseException:
            with self._lock:
                self._reservations[selected] -= 1
                self._failure_until[selected] = self._clock() + self._failure_cooldown_seconds
            raise
        try:
            yield supervisor
        finally:
            assert context is not None
            try:
                context.__exit__(None, None, None)
            except BaseException:
                with self._lock:
                    self._failure_until[selected] = self._clock() + self._failure_cooldown_seconds
                raise
            finally:
                with self._lock:
                    self._reservations[selected] -= 1

    def stop(self) -> None:
        with self._lock:
            self._closed = True
            if any(self._reservations) or any(
                supervisor.active_leases for supervisor in self._supervisors
            ):
                raise QwenServiceError("Qwen supervisor pool still has active request leases")
        errors: list[BaseException] = []
        if self._residency is not None:
            try:
                # Stops every warm replica and cancels its idle timer.
                self._residency.close()
            except BaseException as error:
                errors.append(error)
        for supervisor in self._supervisors:
            try:
                supervisor.stop()
            except BaseException as error:
                errors.append(error)
        if self._declaration is not None and not errors:
            # The stopped VLM no longer waits on the GPU.
            self._declaration.retract_protocol()
        if errors:
            raise QwenServiceError("One or more Qwen replicas could not be stopped") from errors[0]


def qwen_replica_configs(
    base: QwenServerConfig, devices: tuple[str, ...]
) -> tuple[QwenServerConfig, ...]:
    """Assign one distinct loopback port and device to each model replica."""

    if not devices or len(devices) != len(set(devices)):
        raise ValueError("Qwen replica devices must be a non-empty unique tuple")
    if base.port + len(devices) - 1 > 65_535:
        raise ValueError("Qwen replica port range exceeds the loopback port limit")
    return tuple(
        replace(base, port=base.port + index, device=device) for index, device in enumerate(devices)
    )


def qwen_replica_sizing(
    vision: Any, gpu_ids: tuple[int, ...], inventory_probe: ResourceInventoryProbe
) -> QwenReplicaSizing:
    """The ``cap: none`` sizing check of one replica from ``vision.resources`` (B3)."""

    resources = vision.resources
    timeout = vision.resource_probe_timeout_seconds
    if resources is None or timeout is None:
        raise ValueError("managed Qwen resources are not configured")
    return QwenReplicaSizing(
        gpu_ids=gpu_ids,
        vram_budget_bytes={gpu: resources.gpu_vram_budget_bytes[gpu] for gpu in gpu_ids},
        vram_reserve_bytes=resources.gpu_reserve_bytes,
        ram_budget_bytes=resources.ram_budget_bytes,
        probe_timeout_seconds=float(timeout),
        inventory_probe=inventory_probe,
    )


def managed_qwen_supervisor_pool(
    resolved: object,
    *,
    process_factory: ProcessFactory | None = None,
    readiness_probe: ReadinessProbe = _default_readiness_probe,
    inventory_probe: ResourceInventoryProbe = discover_resource_inventory,
    measurement_artifacts: QwenMeasurementArtifacts | None = None,
) -> QwenSupervisorPool:
    """Build the validated managed topology without starting any process."""

    paths = getattr(resolved, "project_paths", None)
    settings = getattr(resolved, "settings", None)
    vision = getattr(settings, "vision", None)
    if not isinstance(paths, ProjectPaths) or vision is None:
        raise ValueError("resolved runtime settings are invalid")
    managed_paths = getattr(resolved, "managed_paths", None)
    if not isinstance(managed_paths, Mapping):
        raise ValueError("managed Qwen runtime paths are missing")
    cache_root, temp_root = managed_paths.get("cache_root"), managed_paths.get("temp_root")
    if not isinstance(cache_root, Path) or not isinstance(temp_root, Path):
        raise ValueError("managed Qwen runtime paths are invalid")
    service = vision.service
    cooldown = getattr(vision, "server_failure_cooldown_seconds", None)
    if not isinstance(cooldown, (int, float)) or isinstance(cooldown, bool):
        raise ValueError("managed Qwen failure cooldown is invalid")
    configs = managed_qwen_server_configs(resolved, measurement_artifacts=measurement_artifacts)
    execution = getattr(settings, "execution", None)
    pooled = execution is not None and execution.resource_residency == "warm_pool"
    from .host_service_set import lease_participant_label

    sharing = getattr(vision, "gpu_sharing", None)
    config_path = getattr(resolved, "config_path", None)
    participant = (
        lease_participant_label(paths.root, config_path, "vlm")
        if config_path is not None and getattr(sharing, "host_service_set", None) is not None
        else None
    )
    # A pooled replica uses the pool's lease. The pool publishes its VLM member
    # identity when one is loaded, or its own execution identity otherwise.
    manager = (
        None
        if pooled
        else gpu_lease_manager_from_settings(
            paths, sharing, label=VLM_LEASE_LABEL, participant=participant
        )
    )
    residency: ResourceManager | None = None
    footprint = None
    if pooled:
        # The validated profile requires a managed vision profile, its footprint and a
        # single host lease owner (``validate_execution_warm_pool_consumer``).
        options = residency_from_execution(execution, paths, participant=participant)
        shared = options["shared_gpu"]
        if shared is not None and sys.platform == "win32" and process_factory is None:
            leases = shared.leases
            if not isinstance(leases, ExecutionGpuLeases):
                raise QwenServiceError("Qwen execution pool has no validated GPU lease policy")
            service_id = None if service is None else service.service_id
            environment = managed_environment_paths(paths.root, cache_root, temp_root, service_id)
            for name in ("SystemRoot", "WINDIR"):
                if name in os.environ:
                    environment[name] = os.environ[name]
            options["acquire_shared_gpu"] = lambda deadline: _windows_custody(
                paths,
                configs[0],
                environment,
                lease=(leases.manager, leases.gpu_ids),
                deadline=deadline,
                seconds=leases.manager.policy.timeout_seconds,
            )
        residency = ResourceManager(**options)
        spec = vision.warm_footprint
        footprint = ResourceFootprint(
            ram_bytes=spec.ram_bytes, vram_bytes=spec.vram_bytes, cpu_threads=spec.cpu_threads
        )
    # Replica ``i`` occupies ``replica_device_groups()[i]`` (the config order); a CPU replica
    # occupies no GPU.
    groups = vision.replica_device_groups() or ((),)
    if len(groups) != len(configs):
        raise ValueError("managed Qwen GPU lease groups do not match its replicas")
    supervisors = tuple(
        QwenServerSupervisor(
            paths,
            config,
            process_factory=process_factory,
            readiness_probe=readiness_probe,
            gpu_lease=None if manager is None else (manager, groups[index]),
            residency=None if residency is None else (residency, f"qwen-replica-{index}"),
            sizing=qwen_replica_sizing(vision, groups[index], inventory_probe),
            runtime_roots=(cache_root, temp_root),
            service_id=None if service is None else service.service_id,
        )
        for index, config in enumerate(configs)
    )
    if residency is not None:
        for index, supervisor in enumerate(supervisors):
            residency.register(
                f"qwen-replica-{index}",
                start=supervisor.start,
                stop=supervisor.resident_stop,
                footprint=footprint,
            )
    return QwenSupervisorPool(
        supervisors,
        failure_cooldown_seconds=float(cooldown),
        residency=residency,
        declaration=manager,
    )


def _windows_custody(
    paths: ProjectPaths,
    config: QwenServerConfig,
    environment: Mapping[str, str],
    *,
    lease: tuple[GpuLeaseManager, tuple[int, ...]] | None = None,
    deadline: float | None = None,
    seconds: float | None = None,
) -> WindowsQwenCustody:
    return WindowsQwenCustody(
        project_python(paths.root),
        paths.root,
        environment,
        seconds=config.startup_timeout_seconds if seconds is None else seconds,
        shutdown_seconds=config.shutdown_timeout_seconds,
        poll_seconds=config.poll_interval_seconds,
        lease=lease,
        deadline=deadline,
    )


def managed_qwen_server_config(resolved: object) -> QwenServerConfig:
    """Build a local supervisor config from validated runtime settings."""

    settings = getattr(resolved, "settings", None)
    components = getattr(resolved, "component_paths", None)
    paths = getattr(resolved, "project_paths", None)
    if settings is None or components is None or not isinstance(paths, ProjectPaths):
        raise ValueError("resolved runtime settings are invalid")
    vision = settings.vision
    if vision is None:
        raise ValueError("Qwen vision profile is not configured")
    if vision.deployment_mode != "managed_local":
        raise ValueError("external Qwen endpoints are not managed local processes")
    current_os = platform.system().casefold()
    if current_os == "windows":
        expected_os = "windows"
    elif current_os == "linux":
        expected_os = "linux"
    else:
        expected_os = None
    if expected_os is None or vision.runtime_os != expected_os:
        raise ValueError("Qwen runtime profile does not match the current operating system")
    parsed = urlsplit(vision.base_url)
    if parsed.hostname != "127.0.0.1" or parsed.port is None:
        raise ValueError("managed Qwen client endpoint must use loopback")
    executable = components.get("vision_runtime_executable")
    model = components.get("vision_gguf")
    mmproj = components.get("vision_mmproj")
    if not all(isinstance(item, Path) for item in (executable, model, mmproj)):
        raise ValueError("managed Qwen artifact paths are incomplete")
    if (
        vision.server_parallel_slots is None
        or vision.server_gpu_layers is None
        or vision.mmproj_offload is None
        or vision.context_size is None
        or vision.image_min_tokens is None
        or vision.image_max_tokens is None
        or vision.startup_timeout_seconds is None
        or vision.shutdown_timeout_seconds is None
        or vision.readiness_poll_interval_seconds is None
        or vision.readiness_probe_timeout_seconds is None
        or vision.server_reasoning is None
        or vision.server_reasoning_budget_tokens is None
    ):
        raise ValueError("managed Qwen server settings are incomplete")
    if expected_os == "windows" and executable.suffix.casefold() != ".exe":
        raise ValueError("Windows Qwen runtime must use an executable file")
    if expected_os == "linux" and executable.suffix.casefold() == ".exe":
        raise ValueError("Linux Qwen runtime cannot use a Windows executable")
    return managed_qwen_server_configs(resolved)[0]


def managed_qwen_server_configs(
    resolved: object, *, measurement_artifacts: QwenMeasurementArtifacts | None = None
) -> tuple[QwenServerConfig, ...]:
    """Return one config per replica, or one config spanning an explicit shard."""

    settings = getattr(resolved, "settings", None)
    components = getattr(resolved, "component_paths", None)
    paths = getattr(resolved, "project_paths", None)
    if settings is None or components is None or not isinstance(paths, ProjectPaths):
        raise ValueError("resolved runtime settings are invalid")
    vision = settings.vision
    if vision is None:
        raise ValueError("Qwen vision profile is not configured")
    if vision.deployment_mode != "managed_local":
        raise ValueError("external Qwen endpoints are not managed local processes")
    base = _managed_qwen_base_config(resolved, measurement_artifacts=measurement_artifacts)
    strategy = vision.server_strategy
    if strategy is None:
        raise ValueError("managed Qwen server strategy is required explicitly")
    devices = vision.server_gpu_devices or ()
    if strategy == "replicated":
        if not devices:
            return (replace(base, device=None),)
        return qwen_replica_configs(base, devices)
    tensor_split = (
        tuple(float(value) for value in vision.server_tensor_split)
        if vision.server_tensor_split is not None
        else None
    )
    return (
        replace(
            base,
            device=",".join(devices),
            split_mode=vision.server_split_mode,
            tensor_split=tensor_split,
            main_gpu=vision.server_main_gpu,
        ).validate(paths),
    )


def _managed_qwen_base_config(
    resolved: object, *, measurement_artifacts: QwenMeasurementArtifacts | None
) -> QwenServerConfig:
    settings = getattr(resolved, "settings", None)
    components = getattr(resolved, "component_paths", None)
    paths = getattr(resolved, "project_paths", None)
    if settings is None or components is None or not isinstance(paths, ProjectPaths):
        raise ValueError("resolved runtime settings are invalid")
    vision = settings.vision
    if vision is None:
        raise ValueError("Qwen vision profile is not configured")
    current_os = platform.system().casefold()
    expected_os = (
        "windows" if current_os == "windows" else "linux" if current_os == "linux" else None
    )
    if (
        vision.deployment_mode != "managed_local"
        or expected_os is None
        or vision.runtime_os != expected_os
    ):
        raise ValueError("Qwen runtime profile does not match the current operating system")
    parsed = urlsplit(vision.base_url)
    executable = components.get("vision_runtime_executable")
    model = components.get("vision_gguf")
    mmproj = components.get("vision_mmproj")
    if parsed.hostname != "127.0.0.1" or parsed.port is None:
        raise ValueError("managed Qwen client endpoint must use loopback")
    if not all(isinstance(item, Path) for item in (executable, model, mmproj)):
        raise ValueError("managed Qwen artifact paths are incomplete")
    assert isinstance(executable, Path) and isinstance(model, Path) and isinstance(mmproj, Path)
    if (
        vision.server_parallel_slots is None
        or vision.server_gpu_layers is None
        or vision.mmproj_offload is None
        or vision.context_size is None
        or vision.image_min_tokens is None
        or vision.image_max_tokens is None
        or vision.startup_timeout_seconds is None
        or vision.shutdown_timeout_seconds is None
        or vision.readiness_poll_interval_seconds is None
        or vision.readiness_probe_timeout_seconds is None
    ):
        raise ValueError("managed Qwen server settings are incomplete")
    if expected_os == "windows" and executable.suffix.casefold() != ".exe":
        raise ValueError("Windows Qwen runtime must use an executable file")
    if expected_os == "linux" and executable.suffix.casefold() == ".exe":
        raise ValueError("Linux Qwen runtime cannot use a Windows executable")
    if measurement_artifacts is not None:
        native = measurement_artifacts.launcher.manifest.platform
        if (
            native is None
            or native.operating_system.value != vision.runtime_os
            or native.architecture.value != vision.runtime_architecture
            or native.accelerator.value != vision.runtime_accelerator
            or measurement_artifacts.distribution != vision.runtime_distribution
            or measurement_artifacts.launcher_marker != components.get("vision_runtime_manifest")
        ):
            raise ValueError("configured launcher does not match the measurement runtime proof")
    return QwenServerConfig(
        executable_path=executable,
        model_path=model,
        mmproj_path=mmproj,
        # Launch defaults only; each request sends its own stage thinking fields.
        thinking=vision.server_reasoning,
        reasoning_budget_tokens=vision.server_reasoning_budget_tokens,
        host="127.0.0.1",
        port=parsed.port,
        model_alias=vision.model_alias,
        context_size=vision.context_size,
        parallel_slots=vision.server_parallel_slots,
        gpu_layers=vision.server_gpu_layers,
        device=vision.server_device,
        image_min_tokens=vision.image_min_tokens,
        image_max_tokens=vision.image_max_tokens,
        startup_timeout_seconds=vision.startup_timeout_seconds,
        shutdown_timeout_seconds=vision.shutdown_timeout_seconds,
        poll_interval_seconds=vision.readiness_poll_interval_seconds,
        probe_timeout_seconds=vision.readiness_probe_timeout_seconds,
        mmproj_offload=vision.mmproj_offload,
        cpu_threads=None if vision.resources is None else vision.resources.cpu_threads,
        measurement_artifacts=measurement_artifacts,
    ).validate(paths)

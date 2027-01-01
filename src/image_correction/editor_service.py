"""Concurrent provider-neutral managed local-editor service."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import math
import os
import re
import threading
import time
from collections.abc import Awaitable, Callable, Hashable, Iterable, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Literal, cast
from uuid import uuid4

from pydantic import ValidationError
from starlette.requests import Request

from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

from .auto_reference_access import explicit_bytes
from .concurrency import (
    ConcurrencySnapshot,
    ConcurrentBatchScheduler,
    ServiceBusyError,
    ServiceDeadlineError,
    WorkerStartupTimeoutError,
)
from .config import (
    FLUX2_KLEIN_COMPONENT_SNAPSHOT_PATH,
    FLUX2_KLEIN_MAX_REFERENCE_IMAGES,
    FLUX2_KLEIN_TEXT_ENCODER_PATH,
    FLUX2_KLEIN_TRANSFORMER_PATH,
    QWEN21_MAX_REFERENCE_IMAGES,
    WEELLM_EDITOR_BACKENDS,
    ManagedImagesEditSettings,
    ReferenceGenerationListenerSettings,
)
from .editor_artifacts import verify_sdxl_inpaint_snapshot
from .editor_contracts import (
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImagePayload,
    ImageRole,
    MaskTransport,
    reference_input_manifest,
)
from .editor_failure import EDITOR_FAILURE_STATUS
from .editor_package_identity import (
    EditorPackageIdentity,
    PackageIdentityError,
    configured_package_identity,
    require_package_identity,
    require_served_labels,
)
from .editor_process import EditorPhaseTelemetry, EditorProcessAdapter, EditorProcessConfig
from .editor_safetensors import (
    SAFETENSORS_PROVIDER_ID,
    SafetensorsPackageProof,
    preflight_safetensors_package,
)
from .editor_source_media import (
    EditSourceOrientation,
    prepare_editor_source,
    rebind_oriented_source,
    record_source_orientation,
)
from .flux2_artifacts import verify_flux2_artifact_bundle
from .flux2_editor import (
    FLUX2_BACKEND_ID,
    FLUX2_PROVIDER_ID,
    Flux2BackendConfig,
)
from .flux2_operations import (
    FluxGlobalEditSettings,
    global_edit_capability,
    require_global_edit_evidence,
)
from .gpu_lease import (
    GPU_LEASE_CONFLICT_CODE,
    GPU_LEASE_CONFLICT_STATUS,
    GpuLease,
    GpuLeaseConflictError,
    SlotGpuLeases,
    earliest_deadline,
)
from .image_generation import (
    GENERATIONS_PATH,
    SERVER_ERROR_CODES,
    GenerationError,
    GenerationRequest,
    GenerationResult,
    GenerationSettings,
    GenerationWorkItem,
    freeze_source_scope,
    generation_calls_response,
    limit_detail,
    normalize_generation_calls,
    read_generation_json,
    recheck_generation_evidence,
    require_generation_evidence,
    validate_normalized,
)
from .image_headers import validate_encoded_image_header
from .images_edit_endpoint import (
    CANVAS_FIELD,
    IMAGES_EDIT_PATH,
    ImagesEditEndpointConfig,
    ImagesEditInputError,
    ImagesEditLimits,
    build_images_edit_request,
    images_edit_count,
    images_edit_items,
    images_edit_items_response,
    images_edit_response,
    openai_error_body,
    read_images_edit_upload,
    result_failure_status,
)
from .local_editor import (
    EditorBackendRegistry,
    EditorWorkItem,
    LocalEditorError,
    SdxlBackendConfig,
)
from .owned_service_events import emit_timeline
from .qwen21_artifacts import (
    Qwen21PackageError,
    Qwen21RuntimeBundle,
    verify_qwen21_runtime_bundle,
)
from .qwen21_editor import (
    QWEN21_BACKEND_ID,
    QWEN21_PROVIDER_ID,
    Qwen21BackendConfig,
)
from .reference_generation import (
    CANVAS_NONE,
    REFERENCE_ERROR_CODES,
    ReferenceGenerationLimits,
    ReferenceGenerationRequest,
    ReferenceGenerationWorkItem,
    build_reference_generation_calls,
    reference_generation_advertisement,
    require_reference_payloads,
)
from .references import EDITOR_INPUT_ROLES
from .resource_envelope import (
    ResourceEnvelope,
    ResourceEnvelopeError,
    ResourceInventoryProbe,
    admit_device_vram,
    discover_resource_inventory,
    evaluate_resource_envelope,
    validate_managed_cuda_environment,
)
from .resources import run_non_abandonable_thread
from .sam3_worker_protocol import WorkerResidencyReport
from .service_cold_start import LoadReading, combine_loads
from .service_drain import DrainHooks, counters_released
from .service_signal_front import (
    SignalContext,
    SignalCounters,
    close_service,
    with_signal_front,
)

# Protocol-bound: pause before the warm monitor retries an eviction deferred because a finishing
# batch still owns the slot (an internal hand-off window, as in the SAM 3 service).
_EVICT_RETRY_SECONDS = 0.05
_BOUNDARY = re.compile(rb"[0-9A-Za-z'()+_,./:=?-]{1,70}")
_MAX_METADATA_BYTES = 2 * 1024 * 1024
# Protocol-bound schema identifier of the authenticated step-telemetry route.
STEP_TELEMETRY_SCHEMA = "editor-step-telemetry-v1"
PHASE_TELEMETRY_SCHEMA = "editor-phase-telemetry-v1"
# Evidence-bound capability ID prefixes minted by each backend's qualification or
# route binding (protocol-bound), with the provider and the artifact-bound reference
# ceiling of that backend: the service admits references only for these.
_REFERENCE_CAPABILITY_PREFIXES = {
    FLUX2_BACKEND_ID: ("flux2-references-", FLUX2_KLEIN_MAX_REFERENCE_IMAGES),
    QWEN21_BACKEND_ID: ("qwen21-references-", QWEN21_MAX_REFERENCE_IMAGES),
}
# Protocol-bound providers of a managed FLUX.2 Klein or Qwen-Image-2.1 package: streamed
# WeeLLM GGUF, or materialized Diffusers safetensors (R2 P4a, D3). The worker's backend
# binds the exact one to its configured package before any compute.
_MANAGED_PACKAGE_PROVIDER_IDS = frozenset(
    {FLUX2_PROVIDER_ID, QWEN21_PROVIDER_ID, SAFETENSORS_PROVIDER_ID}
)
_QUALIFICATION_BASE_PREFIXES = {
    FLUX2_BACKEND_ID: "flux2-capacity-one-",
    QWEN21_BACKEND_ID: "qwen21-capacity-one-",
}
_SETTINGS_BACKENDS = {
    "flux2_klein_native_mask": FLUX2_BACKEND_ID,
    "qwen_image_2_1": QWEN21_BACKEND_ID,
    "sdxl_inpainting": "sdxl_inpaint",
}
# Managed backends whose service qualification binds the serving process and its
# observed micro-batches in ``service-info`` (both run through pinned WeeLLM). One
# definition: the configuration's WeeLLM backend names, and the service backend IDs
# derived from them, so a listener check can never admit a different set than the
# configuration validators allow (a1 review: a name that read as FLUX-only misled a review).
_WEELLM_SETTINGS_BACKENDS = WEELLM_EDITOR_BACKENDS
_WEELLM_SERVICE_BACKENDS = frozenset(_SETTINGS_BACKENDS[name] for name in WEELLM_EDITOR_BACKENDS)


class _EndpointAdmission:
    """Non-blocking admission held across upload, validation, and compute."""

    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self._semaphore = threading.BoundedSemaphore(capacity)
        self._lock = threading.Lock()
        self._active = 0

    def acquire(self) -> bool:
        if not self._semaphore.acquire(blocking=False):
            return False
        with self._lock:
            self._active += 1
        return True

    def release(self) -> None:
        with self._lock:
            self._active -= 1
        self._semaphore.release()

    @property
    def active(self) -> int:
        with self._lock:
            return self._active


@dataclass(frozen=True, slots=True)
class EditorBatchTiming:
    queue_seconds: tuple[float | None, ...]
    lease_wait_seconds: float
    worker: EditorPhaseTelemetry | None


@dataclass(frozen=True, slots=True)
class EditorBatchObservation:
    """Non-sensitive evidence for one service-dispatched backend batch."""

    slot: int
    request_ids: tuple[str, ...]
    started_monotonic: float
    ended_monotonic: float
    outcome: str
    # Per-caller service admission times in ``request_ids`` order (R2 P2-A): the arrival
    # gaps that a batch window must cover are measured from these.
    admitted_monotonic: tuple[float, ...] = ()
    timing: EditorBatchTiming | None = None


EditorBatchObserver = Callable[[EditorBatchObservation], None]


# Protocol-bound: the host-lease holder label of a managed editor service; it is also its
# host-service-set member kind.
EDITOR_LEASE_LABEL = "editor"


@dataclass(frozen=True, slots=True)
class EditorWarmPolicy:
    """Validated warm-pool choice of one editor service (decision 320).

    A compute child stays resident for ``idle_grace_seconds`` after its queue drains, but
    only while its own memory report fits every budget here, its GPU peers speak the lease
    protocol that lets a warm holder yield, and no peer is waiting for its GPU.
    """

    idle_grace_seconds: float
    max_resident_workers: int
    ram_budget_bytes: int
    vram_budget_bytes: int | None
    cpu_threads_budget: int
    worker_cpu_threads: int
    shared_gpu_residency: Literal["refuse", "allow"]
    contention_poll_seconds: float | None
    # The user approval that permits residency, reported in the status evidence (decision 369).
    approval_decision: str
    profile_label: str
    # Lease labels of the other services on the host; ``None`` when the profile names no
    # host service set, which leaves a shared GPU unprovable and so never warm.
    peer_labels: tuple[str, ...] | None = None
    legacy_peer_labels: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        integers = (
            self.max_resident_workers,
            self.ram_budget_bytes,
            self.cpu_threads_budget,
            self.worker_cpu_threads,
        )
        if any(type(value) is not int or value < 1 for value in integers):
            raise ValueError("editor warm-pool integer budgets must be positive")
        if not all(
            type(value) is str and value for value in (self.approval_decision, self.profile_label)
        ):
            raise ValueError("editor warm-pool approval must name its decision and profile")
        if self.vram_budget_bytes is not None and (
            type(self.vram_budget_bytes) is not int or self.vram_budget_bytes < 1
        ):
            raise ValueError("editor warm-pool VRAM budget must be positive")
        for name in ("idle_grace_seconds", "contention_poll_seconds"):
            value = getattr(self, name)
            if value is None and name == "contention_poll_seconds":
                continue
            if type(value) is not float or not math.isfinite(value) or value <= 0:
                raise ValueError(f"editor warm-pool {name} must be positive and finite")
        if self.shared_gpu_residency not in ("refuse", "allow"):
            raise ValueError("editor warm-pool shared GPU residency is invalid")
        if (self.shared_gpu_residency == "allow") != (self.contention_poll_seconds is not None):
            raise ValueError("editor warm-pool contention poll applies exactly to allow")
        if self.cpu_threads_budget < self.worker_cpu_threads:
            raise ValueError("editor warm-pool CPU budget is below one worker")


@dataclass(slots=True)
class _WarmSlot:
    """One idle resident compute child: valid only while it is the slot's current entry."""

    generation: int
    deadline: float
    report: WorkerResidencyReport


@dataclass(frozen=True, slots=True)
class EditorServiceConfig:
    edit_source_orientation: EditSourceOrientation
    max_image_bytes: int
    max_image_pixels: int
    max_request_body_bytes: int
    max_output_bytes: int
    max_queue_size: int
    max_batch_size: int
    max_concurrent_requests: int
    batch_window_seconds: float
    request_deadline_seconds: float
    worker_count: int
    # Spawn-to-ready budget of each transient compute child (no source default).
    worker_startup_timeout_seconds: float
    shutdown_timeout_seconds: float
    reference_evaluation_enabled: bool
    reference_hard_limit: int
    reference_soft_limit: int
    reference_overflow_mode: str
    max_total_reference_pixels: int
    warm: EditorWarmPolicy | None = None

    def __post_init__(self) -> None:
        integers = (
            self.max_image_bytes,
            self.max_image_pixels,
            self.max_request_body_bytes,
            self.max_output_bytes,
            self.max_queue_size,
            self.max_batch_size,
            self.max_concurrent_requests,
            self.worker_count,
        )
        if any(type(value) is not int or value < 1 for value in integers):
            raise ValueError("editor service integer limits must be positive")
        if 2 * self.max_image_bytes > self.max_request_body_bytes:
            raise ValueError("editor request-body capacity cannot hold source and mask")
        if self.max_batch_size > min(self.max_queue_size, self.max_concurrent_requests):
            raise ValueError("editor batch size exceeds service capacity")
        if self.worker_count > self.max_concurrent_requests:
            raise ValueError("editor worker count exceeds concurrent admission")
        if not math.isfinite(self.batch_window_seconds) or self.batch_window_seconds < 0:
            raise ValueError("editor batch window must be finite and not negative")
        for deadline_value in (self.request_deadline_seconds, self.worker_startup_timeout_seconds):
            if (
                isinstance(deadline_value, bool)
                or not isinstance(deadline_value, (int, float))
                or not math.isfinite(deadline_value)
                or not deadline_value > 0
            ):
                raise ValueError("editor request or worker startup deadline is invalid")
        if not math.isfinite(self.shutdown_timeout_seconds) or self.shutdown_timeout_seconds <= 0:
            raise ValueError("editor shutdown timeout is invalid")
        if (
            type(self.reference_evaluation_enabled) is not bool
            or type(self.reference_hard_limit) is not int
            or self.reference_hard_limit < 0
            or type(self.reference_soft_limit) is not int
            or not 0 <= self.reference_soft_limit <= self.reference_hard_limit
            or self.reference_overflow_mode not in {"strict", "warning"}
            or type(self.max_total_reference_pixels) is not int
            or self.max_total_reference_pixels < 1
            or (not self.reference_evaluation_enabled and self.reference_hard_limit != 0)
        ):
            raise ValueError("editor reference evaluation settings are invalid")
        if self.warm is not None:
            if not isinstance(self.warm, EditorWarmPolicy):
                raise ValueError("editor warm policy is invalid")
            if self.warm.max_resident_workers > self.worker_count:
                raise ValueError("editor warm pool exceeds the configured workers")

    @property
    def end_to_end_deadline_seconds(self) -> float:
        """Return the caller-facing budget: worker startup plus inference."""

        return self.worker_startup_timeout_seconds + self.request_deadline_seconds


class EditorManagedService:
    """Dynamically assign compatible batches to transient per-device workers."""

    def __init__(
        self,
        config: EditorServiceConfig,
        capabilities: EditorCapabilities,
        registry_factory: Callable[[int], EditorBackendRegistry],
        *,
        batch_observer: EditorBatchObserver | None = None,
        resource_envelope: ResourceEnvelope | None = None,
        _concurrency_qualification: bool = False,
    ) -> None:
        self.config = config
        self.capabilities = capabilities
        self.generation_settings: GenerationSettings | None = None
        self.reference_generation_settings: ReferenceGenerationListenerSettings | None = None
        self.global_capabilities: EditorCapabilities | None = None
        self.global_settings: FluxGlobalEditSettings | None = None
        if capabilities.max_reference_images > config.reference_hard_limit:
            raise ValueError("editor reference capability exceeds configured reference limit")
        base_prefix = _QUALIFICATION_BASE_PREFIXES.get(capabilities.backend_id)
        qualification_base = (
            _concurrency_qualification
            and base_prefix is not None
            and capabilities.capability_id.startswith(base_prefix)
            and capabilities.max_reference_images == 0
        )
        reference_identity = _REFERENCE_CAPABILITY_PREFIXES.get(capabilities.backend_id)
        if config.reference_evaluation_enabled and (
            reference_identity is None
            or capabilities.provider_id not in _MANAGED_PACKAGE_PROVIDER_IDS
            or config.reference_hard_limit > reference_identity[1]
            or not (
                qualification_base
                or (
                    capabilities.capability_id.startswith(reference_identity[0])
                    and capabilities.max_reference_images == config.reference_hard_limit
                )
            )
        ):
            raise ValueError("editor references require the exact evidence-bound capability")
        self.resource_envelope = resource_envelope
        self._concurrency_qualification = _concurrency_qualification
        if _concurrency_qualification:
            if (
                capabilities.concurrency_mode.value != "capacity_one"
                or capabilities.concurrency_evidence is not None
                or (
                    capabilities.mask_transport is MaskTransport.NATIVE_MASK
                    and capabilities.mask_execution_evidence is None
                )
                or config.max_concurrent_requests != 2
                or config.max_batch_size != 2
                or config.worker_count != 1
            ):
                raise ValueError("editor concurrency qualification authority is invalid")
        elif capabilities.max_concurrent_requests < config.max_concurrent_requests:
            raise ValueError("editor service capacity exceeds capability evidence")
        self._registries = {slot: registry_factory(slot) for slot in range(config.worker_count)}
        for registry in self._registries.values():
            backend = registry.resolve(capabilities.backend_id)
            if isinstance(backend, EditorProcessAdapter):
                # Admission state is loaded before any request, so the first concurrent
                # callers are admitted within one batch window.
                backend.prepare_admission()
        self._available_slots = list(self._registries)
        self._lock = threading.RLock()
        self._admission = threading.BoundedSemaphore(config.max_concurrent_requests)
        self._reference_admission = threading.BoundedSemaphore(config.worker_count)
        self._closed = False
        self._unhealthy = False
        self._batch_observer = batch_observer
        self._recent_batches: list[EditorBatchObservation] = []
        # R2 WP12-A1 host GPU leases: held from before a batch until a successful unload.
        self._gpu_leases: SlotGpuLeases | None = None
        self._slot_leases: dict[int, GpuLease] = {}
        self._resource_probe_timeout_seconds: float | None = None
        self._warm_policy = config.warm
        self._warm: dict[int, _WarmSlot] = {}
        self._evicting: dict[int, WorkerResidencyReport] = {}
        self._warm_generation = 0
        self._warm_refusals: dict[str, int] = {}
        self._warm_evictions: dict[str, int] = {}
        self._monitor: threading.Thread | None = None
        self._monitor_stop = False
        self._monitor_wake = threading.Event()
        self._scheduler = ConcurrentBatchScheduler[Any, Any, Hashable](
            self._process_batch,
            max_queue_size=config.max_queue_size,
            max_batch_size=config.max_batch_size,
            batch_window_seconds=config.batch_window_seconds,
            worker_count=config.worker_count,
        )

    @classmethod
    def for_concurrency_qualification(
        cls,
        config: EditorServiceConfig,
        base_capabilities: EditorCapabilities,
        registry_factory: Callable[[int], EditorBackendRegistry],
        *,
        batch_observer: EditorBatchObserver,
        resource_envelope: ResourceEnvelope | None = None,
    ) -> EditorManagedService:
        """Create a fresh non-ASGI service used only to measure a two-item batch."""

        return cls(
            config,
            base_capabilities,
            registry_factory,
            batch_observer=batch_observer,
            resource_envelope=resource_envelope,
            _concurrency_qualification=True,
        )

    def edit(self, request: EditRequest, *, timeout_seconds: float | None = None) -> EditorResult:
        self._validate_request(request)
        with self._lock:
            if self._closed or self._unhealthy:
                raise ServiceBusyError("editor service is unavailable")
        if not self._admission.acquire(blocking=False):
            raise ServiceBusyError("editor concurrent request limit is exhausted")
        reference_admitted = bool(request.references)
        if reference_admitted and not self._reference_admission.acquire(blocking=False):
            self._admission.release()
            raise ServiceBusyError("editor reference capacity is exhausted")
        deferred_release = False
        admitted = time.monotonic()

        def release_admission() -> None:
            self._admission.release()
            if reference_admitted:
                self._reference_admission.release()

        try:
            try:
                source, orientation = prepare_editor_source(
                    request,
                    self.config.edit_source_orientation,
                    max_image_pixels=self.config.max_image_pixels,
                    # The native decoder explicitly applies EXIF before using support.
                    encoded_source_required=False,
                )
                prepared_request = rebind_oriented_source(request, source)
            except (OSError, ValueError):
                raise LocalEditorError(
                    "invalid_image", "Editor source or support is invalid."
                ) from None
            if prepared_request is not request:
                request = prepared_request
                self._validate_request(request)
            timeout = self.config.end_to_end_deadline_seconds
            if timeout_seconds is not None:
                if (
                    isinstance(timeout_seconds, bool)
                    or not isinstance(timeout_seconds, (int, float))
                    or not 0 < timeout_seconds <= timeout
                ):
                    raise ValueError("editor remaining timeout is invalid")
                timeout = float(timeout_seconds)
            key = self._registries[0].compatibility_key(request)
            if reference_admitted or (
                self.global_capabilities is not None
                and request.capabilities == self.global_capabilities
            ):
                key = (key, object())
            remaining = admitted + timeout - time.monotonic()
            if remaining <= 0:
                raise ServiceDeadlineError("editor deadline expired during admission")
            result = cast(
                EditorResult,
                self._scheduler.submit(
                    EditorWorkItem(request, admitted + timeout, admitted_monotonic=admitted),
                    key=key,
                    timeout_seconds=remaining,
                    on_late_completion=release_admission,
                ),
            )
            return record_source_orientation(result, orientation)
        except ServiceDeadlineError as error:
            deferred_release = error.work_continues
            raise
        finally:
            if not deferred_release:
                release_admission()

    def generation_identity(self) -> dict[str, str]:
        cap = self.capabilities
        return {
            "model": cap.model_id,
            "provider_id": cap.provider_id,
            "model_revision": cap.model_revision,
            "runtime_revision": cap.runtime_revision,
        }

    def generate(
        self, request: GenerationRequest, *, timeout_seconds: float | None = None
    ) -> GenerationResult:
        settings = self.generation_settings
        if settings is None or settings.mode == "disabled":
            raise GenerationError("generation_disabled", 503)
        validate_normalized(request, settings)
        backend = self._registries[0].resolve(self.capabilities.backend_id)
        validate = getattr(backend, "validate_generation", None)
        if not callable(validate):
            raise GenerationError("unsupported_runtime", 503)
        validate(request)
        with self._lock:
            if self._closed or self._unhealthy:
                raise ServiceBusyError("image service is unavailable")
        if not self._admission.acquire(blocking=False):
            raise ServiceBusyError("image concurrent request limit is exhausted")
        deferred = False
        try:
            timeout = (
                self.config.end_to_end_deadline_seconds
                if timeout_seconds is None
                else timeout_seconds
            )
            if (
                type(timeout) not in (int, float)
                or not math.isfinite(timeout)
                or not 0 < timeout <= self.config.end_to_end_deadline_seconds
            ):
                raise ValueError("generation timeout invalid")
            key: Hashable = request.compatibility_key()
            # n>1 already is a native image batch; never coalesce beyond the shared envelope.
            if request.n > 1:
                key = (key, object())
            now = time.monotonic()
            result = self._scheduler.submit(
                GenerationWorkItem(request, now + timeout, now),
                key=key,
                timeout_seconds=timeout,
                on_late_completion=self._admission.release,
            )
            if not isinstance(result, GenerationResult):
                raise GenerationError("invalid_output", 502)
            return result
        except ServiceDeadlineError as error:
            deferred = error.work_continues
            raise
        finally:
            if not deferred:
                self._admission.release()

    def reference_generate(
        self,
        request: ReferenceGenerationRequest,
        references: Sequence[ImagePayload],
        *,
        timeout_seconds: float | None = None,
    ) -> GenerationResult:
        """Generate from 1..N ordered references and no source (``canvas=none``).

        Both pipelines share one condition list across a whole batch, so a request with
        references is never coalesced with another: its scheduler key is unique and it
        holds one reference slot, exactly like an edit that carries references.
        """

        block = self.reference_generation_settings
        if block is None or not block.enabled:
            raise GenerationError("reference_generation_disabled", 503)
        settings = self.generation_settings
        if settings is None or settings.mode == "disabled":
            raise GenerationError("generation_disabled", 503)
        ReferenceGenerationLimits(
            max_images=block.max_reference_images, max_total_pixels=block.max_total_pixels
        ).require(request.references)
        require_reference_payloads(request, references)
        validate_normalized(request.text_request(), settings)
        if any(item.descriptor.byte_count > self.config.max_image_bytes for item in references):
            raise GenerationError("request_too_large", 413)
        if sum(len(item.data) for item in references) > self.config.max_request_body_bytes:
            raise GenerationError("request_too_large", 413)
        backend = self._registries[0].resolve(self.capabilities.backend_id)
        validate = getattr(backend, "validate_reference_generation", None)
        if not callable(validate):
            raise GenerationError("unsupported_runtime", 503)
        validate(request)
        with self._lock:
            if self._closed or self._unhealthy:
                raise ServiceBusyError("image service is unavailable")
        if not self._admission.acquire(blocking=False):
            raise ServiceBusyError("image concurrent request limit is exhausted")
        if not self._reference_admission.acquire(blocking=False):
            self._admission.release()
            raise ServiceBusyError("editor reference capacity is exhausted")
        deferred = False

        def release_admission() -> None:
            self._admission.release()
            self._reference_admission.release()

        try:
            timeout = (
                self.config.end_to_end_deadline_seconds
                if timeout_seconds is None
                else timeout_seconds
            )
            if (
                type(timeout) not in (int, float)
                or not math.isfinite(timeout)
                or not 0 < timeout <= self.config.end_to_end_deadline_seconds
            ):
                raise ValueError("generation timeout invalid")
            now = time.monotonic()
            result = self._scheduler.submit(
                ReferenceGenerationWorkItem(request, tuple(references), now + timeout, now),
                key=(request.compatibility_key(), object()),
                timeout_seconds=timeout,
                on_late_completion=release_admission,
            )
            if not isinstance(result, GenerationResult):
                raise GenerationError("invalid_output", 502)
            return result
        except ServiceDeadlineError as error:
            deferred = error.work_continues
            raise
        finally:
            if not deferred:
                release_admission()

    def snapshot(self) -> ConcurrencySnapshot:
        return self._scheduler.snapshot()

    def recent_batch_observations(self) -> tuple[EditorBatchObservation, ...]:
        """Expose bounded completed-batch evidence for FLUX wire qualification."""

        with self._lock:
            return tuple(self._recent_batches)

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    @property
    def model_resident(self) -> bool:
        with self._lock:
            return any(
                getattr(registry.resolve(self.capabilities.backend_id), "loaded", False)
                for registry in self._registries.values()
            )

    def load_reading(self) -> LoadReading | None:
        """The compute children's own start count and timing for the cold-start record (S6).

        ``None`` when no backend is a process adapter: a backend that is not one does not count
        its loads, so its cold start stays unmeasured.
        """

        with self._lock:
            backends = [
                registry.resolve(self.capabilities.backend_id)
                for registry in self._registries.values()
            ]
        return combine_loads(
            (
                (backend.startups_total, backend.snapshot().last_startup_seconds)
                for backend in backends
                if isinstance(backend, EditorProcessAdapter)
            ),
            scope="worker_spawn_to_ready",
        )

    def lifecycle_snapshot(self) -> dict[str, Any]:
        with self._lock:
            workers = []
            for slot, registry in self._registries.items():
                backend = registry.resolve(self.capabilities.backend_id)
                if isinstance(backend, EditorProcessAdapter):
                    workers.append({"slot": slot, **asdict(backend.snapshot())})
            return {
                "ownership": "project_managed",
                "resource_envelope": (
                    None if self.resource_envelope is None else self.resource_envelope.evidence()
                ),
                # A scheduler that could not start a worker refuses work until restart.
                "healthy": not self._unhealthy
                and not self._scheduler.restart_required
                and all(item["healthy"] for item in workers),
                "cleanup_verified": bool(workers)
                and all(
                    item["cleanup_verified"]
                    and not item["compute_child_alive"]
                    and not item["io_worker_alive"]
                    and (
                        item["generation"] == 0
                        or (
                            item["compute_child_reaped"]
                            and item["generations_reaped"] == item["generation"]
                        )
                    )
                    for item in workers
                ),
                "workers": workers,
                "residency": self._residency_snapshot(),
            }

    def _residency_snapshot(self) -> dict[str, Any]:
        policy = self._warm_policy
        return {
            "mode": "unload_when_idle" if policy is None else "warm_pool",
            "approval": None
            if policy is None
            else {"decision": policy.approval_decision, "profile_label": policy.profile_label},
            "warm_slots": sorted(self._warm),
            "refusals": dict(sorted(self._warm_refusals.items())),
            "evictions": dict(sorted(self._warm_evictions.items())),
        }

    def step_telemetry_snapshot(self) -> dict[str, Any]:
        """Live denoising-step timing of every supervised worker slot (no request data)."""

        with self._lock:
            adapters = [
                (slot, registry.resolve(self.capabilities.backend_id))
                for slot, registry in self._registries.items()
            ]
        return {
            "schema_version": STEP_TELEMETRY_SCHEMA,
            "workers": [
                {"slot": slot, **asdict(backend.step_telemetry())}
                for slot, backend in adapters
                if isinstance(backend, EditorProcessAdapter)
            ],
        }

    def close(self, *, timeout_seconds: float | None = None) -> None:
        effective_timeout = (
            self.config.shutdown_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        deadline = time.monotonic() + effective_timeout
        with self._lock:
            self._closed = True
            self._monitor_stop = True
        errors: list[BaseException] = []
        errors.extend(self._stop_monitor(deadline))
        try:
            self._scheduler.close(timeout_seconds=effective_timeout)
        except BaseException as error:
            errors.append(error)
        for slot, registry in self._registries.items():
            try:
                registry.unload()
                self._release_slot_lease(slot)
                backend = registry.resolve(self.capabilities.backend_id)
                close = getattr(backend, "close", None)
                if callable(close):
                    close()
            except BaseException as error:
                errors.append(error)
        with self._lock:
            self._warm.clear()
        snapshot = self.snapshot()
        if snapshot.active_batches or snapshot.queue_depth or snapshot.worker_count:
            errors.append(RuntimeError("editor scheduler cleanup is unverified"))
        if errors:
            with self._lock:
                self._unhealthy = True
            raise RuntimeError("editor service cleanup failed") from errors[0]

    def _validate_request(self, request: EditRequest) -> None:
        if request.capabilities not in (self.capabilities, self.global_capabilities):
            raise LocalEditorError("capability_mismatch", "Editor capability identity changed.")
        if request.source.descriptor.byte_count > self.config.max_image_bytes:
            raise LocalEditorError("request_too_large", "Editor source exceeds its bound.")
        instruction_only = request.capabilities.mask_transport is MaskTransport.NONE
        if request.region_guide is not None or (request.native_mask is None) != instruction_only:
            raise LocalEditorError(
                "unsupported", "Editor request mask transport differs from its capability."
            )
        mask_bytes = 0
        if request.native_mask is not None:
            if request.native_mask.image.descriptor.byte_count > self.config.max_image_bytes:
                raise LocalEditorError("request_too_large", "Editor mask exceeds its bound.")
            mask_bytes = len(request.native_mask.image.data)
        if (
            len(request.source.data)
            + mask_bytes
            + sum(len(explicit_bytes(ref.image)) for ref in request.references)
            > self.config.max_request_body_bytes
        ):
            raise LocalEditorError("request_too_large", "Editor request exceeds its body bound.")
        reference_policy = (
            self.global_settings if request.capabilities == self.global_capabilities else None
        )
        hard_limit = (
            self.config.reference_hard_limit
            if reference_policy is None
            else reference_policy.reference_hard_limit
        )
        soft_limit = (
            self.config.reference_soft_limit
            if reference_policy is None
            else reference_policy.reference_soft_limit
        )
        overflow_mode = (
            self.config.reference_overflow_mode
            if reference_policy is None
            else reference_policy.reference_overflow_mode
        )
        pixel_limit = (
            self.config.max_total_reference_pixels
            if reference_policy is None
            else reference_policy.max_total_reference_pixels
        )
        enabled = (
            self.config.reference_evaluation_enabled
            if reference_policy is None
            else reference_policy.mode != "disabled"
        )
        if (
            len(request.references) > hard_limit
            or (request.references and not enabled)
            or (len(request.references) > soft_limit and overflow_mode == "strict")
        ):
            raise LocalEditorError("unsupported", "Editor references exceed evaluation policy.")
        if any(reference.role not in EDITOR_INPUT_ROLES for reference in request.references):
            raise LocalEditorError("unsupported", "Editor reference transfer is not approved.")
        if any(
            ref.image.descriptor.byte_count > self.config.max_image_bytes
            for ref in request.references
        ):
            raise LocalEditorError("request_too_large", "Editor reference exceeds its byte bound.")
        if (
            sum(
                ref.image.descriptor.size.width * ref.image.descriptor.size.height
                for ref in request.references
            )
            > pixel_limit
        ):
            raise LocalEditorError("resource_limited", "Editor references exceed pixel budget.")
        if (
            request.native_mask is not None
            and request.source.descriptor.size != request.native_mask.image.descriptor.size
        ):
            raise LocalEditorError("invalid_image", "Editor source and mask geometry differs.")

    def attach_gpu_leases(
        self, leases: SlotGpuLeases, *, resource_probe_timeout_seconds: float | None = None
    ) -> None:
        """Coordinate each worker slot's GPU with other services on this host."""

        with self._lock:
            if self._gpu_leases is not None:
                raise RuntimeError("editor GPU leases are already attached")
            self._gpu_leases = leases
            self._resource_probe_timeout_seconds = resource_probe_timeout_seconds

    def gpu_lease_snapshot(self) -> dict[str, Any] | None:
        with self._lock:
            leases = self._gpu_leases
        return None if leases is None else leases.snapshot()

    def _acquire_slot_lease(self, slot: int, deadline: float | None) -> GpuLease | None:
        # Bounded by the lease timeout and the batch deadline; waits outside the lock.
        leases = self._gpu_leases
        if leases is None:
            return None
        with self._lock:
            if slot in self._slot_leases:
                # A warm compute child kept its GPU lease while idle.
                return None
        try:
            lease = leases.acquire(slot, deadline=deadline)
        except BaseException:
            with self._lock:
                self._available_slots.append(slot)
            raise
        try:
            # A Linux guardian inherits the lock, so the GPU stays excluded until it has
            # reaped the tree even if this service exits or restarts first.
            self._bind_lease_descriptors(slot, lease.inheritable_descriptors())
        except BaseException:
            lease.release()
            with self._lock:
                self._available_slots.append(slot)
            raise
        with self._lock:
            self._slot_leases[slot] = lease
        return lease

    def _admit_cold_slot_vram(
        self, slot: int, deadline: float | None, new_lease: GpuLease | None
    ) -> None:
        envelope = self.resource_envelope
        if envelope is None or not envelope.device_budgets:
            return
        budget = envelope.device_budgets[slot]
        if budget.available_bytes is not None:
            return
        with self._lock:
            lease = self._slot_leases.get(slot)
        timeout = self._resource_probe_timeout_seconds
        if (
            self._gpu_leases is None
            or self._gpu_leases.manager.policy.mode != "host_lease"
            or lease is None
            or lease.gpu_ids != (budget.device_id,)
            or timeout is None
        ):
            raise ServiceBusyError("Time-shared editor has no configured GPU lease for this slot.")
        if new_lease is None:
            # The warm worker already passed admission and retained its lease.
            return

        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ServiceDeadlineError("Editor deadline expired before VRAM admission.")
            timeout = min(timeout, remaining)
        try:
            inventory = discover_resource_inventory(timeout, True)
            device = next(
                (device for device in inventory.devices if device.device_id == budget.device_id),
                None,
            )
            admit_device_vram(device, budget.effective_bytes, require_available=True)
        except ResourceEnvelopeError as error:
            if deadline is not None and deadline <= time.monotonic():
                raise ServiceDeadlineError(
                    "Editor deadline expired during VRAM admission."
                ) from None
            raise ServiceBusyError(
                "Editor GPU cannot currently admit the configured VRAM budget."
            ) from error
        if deadline is not None and deadline <= time.monotonic():
            raise ServiceDeadlineError("Editor deadline expired during VRAM admission.")

    def _bind_lease_descriptors(self, slot: int, descriptors: tuple[int, ...]) -> None:
        backend = self._registries[slot].resolve(self.capabilities.backend_id)
        bind = getattr(backend, "bind_gpu_lease_descriptors", None)
        if callable(bind):
            bind(descriptors)

    def _release_slot_lease(self, slot: int) -> None:
        # Called only after a successful unload; a failed unload keeps the lease held.
        with self._lock:
            lease = self._slot_leases.pop(slot, None)
        if lease is not None:
            try:
                self._bind_lease_descriptors(slot, ())
            finally:
                lease.release()

    def _process_batch(self, work_items: tuple[Any, ...]) -> tuple[Any, ...]:
        dispatched = time.monotonic()
        with self._lock:
            if self._closed or self._unhealthy or not self._available_slots:
                raise ServiceBusyError("editor service has no available device worker")
            # A warm slot is reused first; taking it invalidates its idle deadline.
            slot = next((s for s in self._available_slots if s in self._warm), None)
            if slot is None:
                slot = self._available_slots[0]
            self._available_slots.remove(slot)
            warm = self._warm.pop(slot, None)
            registry = self._registries[slot]
        if warm is not None:
            self._check_warm_dispatch(slot, registry, warm)
        lease_started = time.monotonic()
        deadline = earliest_deadline(item.deadline_monotonic for item in work_items)
        leased = self._gpu_leases is not None
        if leased:
            emit_timeline("lease_wait_started", slot=slot)
        try:
            new_lease = self._acquire_slot_lease(slot, deadline)
        except BaseException:
            emit_timeline("lease_failed", slot=slot)
            raise
        if leased:
            emit_timeline("lease_acquired", slot=slot, new_lease=int(new_lease is not None))
        started = time.monotonic()
        outcome = "completed"
        try:
            self._admit_cold_slot_vram(slot, deadline, new_lease)
            if any(isinstance(item, ReferenceGenerationWorkItem) for item in work_items):
                # Conditioning is shared across a pipeline batch: one request per batch.
                if len(work_items) != 1:
                    raise GenerationError("incompatible_batch")
                backend = registry.resolve(self.capabilities.backend_id)
                reference_generate = getattr(backend, "reference_generate_batch", None)
                if not callable(reference_generate):
                    raise GenerationError("unsupported_runtime", 503)
                produced = tuple(reference_generate(work_items))
                if len(produced) != 1 or not isinstance(produced[0], GenerationResult):
                    raise GenerationError("invalid_output", 502)
                produced[0].validate_for(
                    work_items[0].request,
                    identity=self.generation_identity(),
                    max_bytes=self.config.max_output_bytes,
                )
                return produced
            if isinstance(work_items[0], GenerationWorkItem):
                if not all(isinstance(item, GenerationWorkItem) for item in work_items):
                    raise GenerationError("incompatible_batch")
                backend = registry.resolve(self.capabilities.backend_id)
                generate = getattr(backend, "generate_batch", None)
                if not callable(generate):
                    raise GenerationError("unsupported_runtime", 503)
                generated = tuple(generate(work_items))
                if len(generated) != len(work_items):
                    raise GenerationError("invalid_output", 502)
                for item, result in zip(work_items, generated, strict=True):
                    if not isinstance(result, GenerationResult):
                        raise GenerationError("invalid_output", 502)
                    result.validate_for(
                        item.request,
                        identity=self.generation_identity(),
                        max_bytes=self.config.max_output_bytes,
                    )
                return generated
            results = registry.edit_batch(work_items)
            for item, result in zip(work_items, results, strict=True):
                if (
                    item.request.references
                    and result.status is EditorResultStatus.COMPLETED
                    and (
                        result.provenance is None
                        or result.provenance.reference_inputs
                        != reference_input_manifest(item.request)
                    )
                ):
                    raise LocalEditorError(
                        "invalid_output", "Editor reference provenance does not match inputs."
                    )
            return results
        except BaseException as error:
            code = getattr(error, "code", None)
            outcome = code if isinstance(code, str) and code else "failed"
            raise
        finally:
            try:
                # Only a fully validated batch may leave its child resident; an error,
                # timeout or cancellation unloads immediately.
                if not (outcome == "completed" and self._arm_warm(slot, registry)):
                    registry.unload()
                    self._release_slot_lease(slot)
            except BaseException:
                outcome = "cleanup_failed"
                with self._lock:
                    self._unhealthy = True
                raise
            finally:
                backend = registry.resolve(self.capabilities.backend_id)
                phases = (
                    backend.phase_telemetry() if isinstance(backend, EditorProcessAdapter) else None
                )
                with self._lock:
                    if not self._unhealthy:
                        self._available_slots.append(slot)
                observation = EditorBatchObservation(
                    slot=slot,
                    request_ids=tuple(item.request.request_id for item in work_items),
                    started_monotonic=started,
                    ended_monotonic=time.monotonic(),
                    outcome=outcome,
                    admitted_monotonic=tuple(
                        item.admitted_monotonic
                        for item in work_items
                        if item.admitted_monotonic is not None
                    ),
                    timing=EditorBatchTiming(
                        queue_seconds=tuple(
                            None
                            if item.admitted_monotonic is None
                            else dispatched - item.admitted_monotonic
                            for item in work_items
                        ),
                        lease_wait_seconds=started - lease_started,
                        worker=phases,
                    ),
                )
                with self._lock:
                    self._recent_batches.append(observation)
                    del self._recent_batches[:-8]
                if self._batch_observer is not None:
                    self._batch_observer(observation)

    def _check_warm_dispatch(
        self, slot: int, registry: EditorBackendRegistry, warm: _WarmSlot
    ) -> None:
        """Check again after claiming a warm slot so new peer waiters can take the lease."""
        try:
            refusal = self._warm_refusal(slot, warm.report, release_proof=True)
            if refusal is None and warm.deadline > time.monotonic():
                return
            registry.unload()
            self._release_slot_lease(slot)
        except BaseException:
            with self._lock:
                self._unhealthy = True
            raise
        with self._lock:
            if refusal is None:
                self._warm_evictions["idle"] = self._warm_evictions.get("idle", 0) + 1
            else:
                self._warm_refusals[refusal] = self._warm_refusals.get(refusal, 0) + 1
            if refusal == "warm_refused_contention":
                self._available_slots.append(slot)
        if refusal == "warm_refused_contention":
            # Do not race an existing peer waiter for the lease we just released.
            raise ServiceBusyError("editor yielded the GPU to a waiting peer")

    def _count(self, counters: dict[str, int], name: str) -> None:
        with self._lock:
            counters[name] = counters.get(name, 0) + 1

    def _warm_fits(self, slot: int, report: WorkerResidencyReport) -> bool:
        """Check projected warm occupancy while the caller holds the lifecycle lock."""
        policy = self._warm_policy
        assert policy is not None
        resident = [entry.report for other, entry in self._warm.items() if other != slot]
        resident.extend(self._evicting.values())
        resident.append(report)
        if (
            len(resident) > policy.max_resident_workers
            or len(resident) * policy.worker_cpu_threads > policy.cpu_threads_budget
            or sum(item.rss_bytes for item in resident) > policy.ram_budget_bytes
        ):
            return False
        reserved = [item.cuda_reserved_bytes for item in resident]
        if policy.vram_budget_bytes is None:
            return all(value is None for value in reserved)
        return (
            all(value is not None for value in reserved)
            and sum(value for value in reserved if value is not None) <= policy.vram_budget_bytes
        )

    def _warm_refusal(
        self, slot: int, report: WorkerResidencyReport | None, *, release_proof: bool
    ) -> str | None:
        """Return why the idle child must not stay resident, or ``None`` when it may."""

        policy = self._warm_policy
        assert policy is not None
        if not release_proof:
            # Only the exit of a compute child proves that its memory was released.
            return "warm_refused_release_proof"
        if report is None:
            return "warm_refused_budget"
        with self._lock:
            if not self._warm_fits(slot, report):
                return "warm_refused_budget"
        leases = self._gpu_leases
        if leases is not None and leases.manager.policy.mode == "host_lease":
            if policy.shared_gpu_residency != "allow":
                return "warm_refused_shared_gpu"
            refusal = leases.manager.warm_protocol_refusal(
                policy.peer_labels, legacy_labels=policy.legacy_peer_labels
            )
            if refusal is not None:
                return refusal
            if leases.waiting_peers(slot):
                return "warm_refused_contention"
        elif policy.shared_gpu_residency == "allow":
            # Allow was chosen for a shared GPU: without the lease the peers are unknown.
            return "warm_refused_peer_protocol"
        return None

    def _arm_warm(self, slot: int, registry: EditorBackendRegistry) -> bool:
        """Keep one drained child resident; return whether it stays (else it unloads)."""

        if self._warm_policy is None:
            return False
        report: WorkerResidencyReport | None = None
        backend = registry.resolve(self.capabilities.backend_id)
        report_of = getattr(backend, "residency_report", None)
        release_proof = getattr(
            backend, "releases_memory_by_process_exit", False
        ) is True and callable(report_of)
        try:
            if release_proof:
                candidate = report_of()  # type: ignore[misc]
                report = candidate if isinstance(candidate, WorkerResidencyReport) else None
            reason = self._warm_refusal(slot, report, release_proof=release_proof)
        except Exception:
            reason = "warm_refused_budget"
        if reason is None:
            with self._lock:
                if self._closed or self._unhealthy or report is None or slot in self._evicting:
                    reason = "warm_refused_closing"
                elif not self._warm_fits(slot, report):
                    reason = "warm_refused_budget"
                else:
                    self._warm_generation += 1
                    self._warm[slot] = _WarmSlot(
                        self._warm_generation,
                        time.monotonic() + self._warm_policy.idle_grace_seconds,
                        report,
                    )
                    self._ensure_monitor()
            if reason is None:
                self._monitor_wake.set()
                return True
        self._count(self._warm_refusals, reason)
        return False

    def _ensure_monitor(self) -> None:
        if self._monitor is not None and self._monitor.is_alive():
            return
        self._monitor = threading.Thread(
            target=self._monitor_loop, name="editor-warm-monitor", daemon=True
        )
        self._monitor.start()

    def _stop_monitor(self, deadline: float) -> list[BaseException]:
        self._monitor_wake.set()
        monitor = self._monitor
        if monitor is None or monitor is threading.current_thread():
            return []
        monitor.join(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
        if monitor.is_alive():
            return [RuntimeError("editor warm-pool monitor did not stop")]
        return []

    def _monitor_loop(self) -> None:
        policy = self._warm_policy
        assert policy is not None
        try:
            while True:
                with self._lock:
                    if self._monitor_stop:
                        return
                    entries = dict(self._warm)
                now = time.monotonic()
                wake_at: list[float] = []
                due: list[tuple[int, _WarmSlot, str]] = []
                leases = self._gpu_leases
                poll = policy.contention_poll_seconds
                for slot, entry in entries.items():
                    if entry.deadline <= now:
                        due.append((slot, entry, "idle"))
                        continue
                    wake_at.append(entry.deadline)
                    if poll is not None and leases is not None:
                        refusal = leases.manager.warm_protocol_refusal(
                            policy.peer_labels, legacy_labels=policy.legacy_peer_labels
                        )
                        if refusal is not None or leases.waiting_peers(slot):
                            # An idle holder yields its GPU: unload, then release the lease.
                            due.append((slot, entry, "contention"))
                        else:
                            wake_at.append(now + poll)
                deferred = False
                for slot, entry, reason in due:
                    if not self._evict(slot, entry, reason):
                        # The slot is still owned by its finishing batch: retry after a bounded
                        # pause instead of spinning on an entry that cannot be evicted yet.
                        deferred = True
                        wake_at.append(now + _EVICT_RETRY_SECONDS)
                timeout = None if not entries else max(0.0, min(wake_at, default=now) - now)
                if due and not deferred:
                    timeout = 0.0
                self._monitor_wake.wait(bounded_wait(timeout))
                self._monitor_wake.clear()
        except BaseException:
            self._monitor_failed()

    def _evict(self, slot: int, entry: _WarmSlot, reason: str) -> bool:
        """Unload one idle warm child; ``False`` when a finishing batch still owns the slot."""

        with self._lock:
            if self._warm.get(slot) is not entry:
                return True
            stranded = slot not in self._available_slots
            if stranded and not self._unhealthy:
                # Arm-to-return window of a healthy batch: it re-appends the slot itself.
                return False
            del self._warm[slot]
            self._evicting[slot] = entry.report
            if not stranded:
                self._available_slots.remove(slot)
        try:
            self._registries[slot].unload()
            self._release_slot_lease(slot)
        except BaseException:
            with self._lock:
                self._unhealthy = True
            raise
        with self._lock:
            # An unhealthy service never re-offers a slot: unloading it here is the only
            # release of the child and of the GPU lease it held.
            self._evicting.pop(slot, None)
            key = "stranded" if stranded else reason
            self._warm_evictions[key] = self._warm_evictions.get(key, 0) + 1
            if not self._unhealthy:
                self._available_slots.append(slot)
        return True

    def _monitor_failed(self) -> None:
        """A monitor that stops cannot guarantee an idle unload: unhealthy and unload all."""

        with self._lock:
            self._unhealthy = True
            self._warm.clear()
        for slot, registry in self._registries.items():
            with suppress(BaseException):
                registry.unload()
                self._release_slot_lease(slot)


def editor_capacity_wire(config: EditorServiceConfig) -> dict[str, Any]:
    """Service-info capacity shape; the warm policy is served under lifecycle residency."""

    return {
        key: value
        for key, value in asdict(config).items()
        if key not in {"warm", "edit_source_orientation"}
    }


def _warm_policy_from_settings(resolved: Any, settings: Any) -> EditorWarmPolicy | None:
    """Build the warm-pool policy; ``None`` keeps the unload-when-idle choice."""

    from .host_service_set import lease_participant_label, peer_lease_protocols

    pool = settings.warm_pool
    if settings.resource_residency != "warm_pool" or pool is None:
        return None
    routes = [
        route_id
        for route_id, local in getattr(resolved.settings.editor, "local_services", {}).items()
        if local is settings
    ]
    root = resolved.project_paths.root
    participant = lease_participant_label(
        root,
        getattr(resolved, "config_path", None),
        "editor",
        routes[0] if len(routes) == 1 else None,
    )
    peers = peer_lease_protocols(
        root, settings.gpu_sharing, own_label=participant, gpu_ids=settings.gpu_ids
    )
    return EditorWarmPolicy(
        idle_grace_seconds=float(settings.idle_grace_seconds),
        max_resident_workers=pool.max_resident_workers,
        ram_budget_bytes=pool.ram_budget_bytes,
        vram_budget_bytes=pool.vram_budget_bytes,
        cpu_threads_budget=pool.cpu_threads_budget,
        worker_cpu_threads=settings.worker_cpu_threads,
        shared_gpu_residency=pool.shared_gpu_residency,
        contention_poll_seconds=pool.contention_poll_seconds,
        approval_decision=pool.approval_decision,
        profile_label=pool.profile_label,
        peer_labels=None if peers is None else peers.participants,
        legacy_peer_labels=None if peers is None else peers.legacy_labels,
    )


def editor_service_config_from_settings(
    resolved: object,
    *,
    capabilities: EditorCapabilities | None = None,
    qualification: bool = False,
) -> EditorServiceConfig:
    settings = resolved.settings.editor.local  # type: ignore[attr-defined]
    if settings is None:
        raise ValueError("local editor is not configured")
    if settings.deployment_mode != "managed_local":
        raise ValueError("external editor deployment has no managed service")
    assert settings.max_gpu_workers is not None
    assert settings.max_cpu_workers is not None
    assert settings.max_queue_depth is not None
    assert settings.max_batch_size is not None
    assert settings.batch_window_milliseconds is not None
    assert settings.worker_shutdown_seconds is not None
    assert settings.worker_kill_seconds is not None
    assert settings.worker_startup_timeout_seconds is not None
    worker_count = (
        settings.max_gpu_workers if settings.device == "cuda" else settings.max_cpu_workers
    )
    config = EditorServiceConfig(
        edit_source_orientation=settings.edit_source_orientation,
        max_image_bytes=settings.max_image_bytes,
        max_image_pixels=settings.max_image_pixels,
        max_request_body_bytes=settings.max_request_body_bytes,
        max_output_bytes=settings.max_output_bytes,
        max_queue_size=settings.max_queue_depth,
        max_batch_size=settings.max_batch_size,
        max_concurrent_requests=settings.max_concurrent_requests,
        batch_window_seconds=milliseconds_to_seconds(settings.batch_window_milliseconds),
        request_deadline_seconds=settings.request_deadline_seconds,
        worker_count=worker_count,
        worker_startup_timeout_seconds=settings.worker_startup_timeout_seconds,
        shutdown_timeout_seconds=(settings.worker_shutdown_seconds + settings.worker_kill_seconds),
        reference_evaluation_enabled=settings.reference_evaluation_enabled,
        reference_hard_limit=settings.reference_hard_limit,
        reference_soft_limit=settings.reference_soft_limit,
        reference_overflow_mode=settings.reference_overflow_mode,
        max_total_reference_pixels=settings.max_total_reference_pixels,
        warm=None if qualification else _warm_policy_from_settings(resolved, settings),
    )
    if capabilities is not None and capabilities.max_concurrent_requests == 1:
        return replace(
            config,
            max_batch_size=1,
            max_concurrent_requests=1,
            worker_count=1,
            warm=(None if config.warm is None else replace(config.warm, max_resident_workers=1)),
        )
    return config


def editor_service_from_settings(
    resolved: object,
    *,
    capabilities: EditorCapabilities,
    package_identity: EditorPackageIdentity | None = None,
    batch_observer: EditorBatchObserver | None = None,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
    defer_time_shared_vram: bool = False,
) -> EditorManagedService:
    """Build the managed service; FLUX and Qwen also pass their evidence's package.

    ``package_identity`` is the full identity recorded by the validated evidence that
    minted ``capabilities``; SDXL has none (see ``require_package_capability``).
    """

    settings = resolved.settings.editor.local  # type: ignore[attr-defined]
    if settings is None or settings.backend is None:
        raise ValueError("managed local editor backend is not configured")
    expected_backend = _SETTINGS_BACKENDS[settings.backend]
    if capabilities.backend_id != expected_backend:
        raise LocalEditorError(
            "capability_mismatch", "Configured editor backend and capability identity differ."
        )
    require_package_capability(resolved, settings, capabilities, package_identity)
    if (
        capabilities.prompt_contract != settings.prompt_contract
        or capabilities.prompt_projections != settings.prompt_projections
    ):
        raise LocalEditorError("capability_mismatch", "Prompt capability differs")
    if expected_backend in _WEELLM_SERVICE_BACKENDS and (
        capabilities.concurrency_mode.value == "capacity_one"
        or capabilities.concurrency_evidence is None
        or capabilities.max_concurrent_requests < 2
    ):
        raise LocalEditorError(
            "unsupported",
            "WeeLLM service remains disabled until non-sequential concurrency is proven.",
        )
    service_config = editor_service_config_from_settings(resolved, capabilities=capabilities)
    resource_envelope = editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=resource_inventory_probe,
        defer_time_shared_vram=defer_time_shared_vram,
    )
    return EditorManagedService(
        service_config,
        capabilities,
        _registry_factory_from_settings(resolved, resource_envelope=resource_envelope),
        batch_observer=batch_observer,
        resource_envelope=resource_envelope,
    )


def editor_service_for_concurrency_qualification_from_settings(
    resolved: object,
    *,
    base_capabilities: EditorCapabilities,
    batch_observer: EditorBatchObserver,
    package_identity: EditorPackageIdentity | None = None,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> EditorManagedService:
    """Build the fresh qualification-only service used by the second-stage live gate.

    FLUX and Qwen pass the package identity of their validated base report.
    """

    settings = resolved.settings.editor.local  # type: ignore[attr-defined]
    if settings is None:
        raise ValueError("local editor is not configured")
    if settings.deployment_mode != "managed_local":
        raise ValueError("external editor deployment has no managed qualification")
    require_package_capability(resolved, settings, base_capabilities, package_identity)
    service_config = editor_service_config_from_settings(resolved, qualification=True)
    if settings.max_gpu_workers != 1:
        raise ValueError("micro-batch qualification requires exactly one device worker")
    resource_envelope = editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=resource_inventory_probe,
    )
    return EditorManagedService.for_concurrency_qualification(
        service_config,
        base_capabilities,
        _registry_factory_from_settings(
            resolved,
            qualification_only=True,
            resource_envelope=resource_envelope,
        ),
        batch_observer=batch_observer,
        resource_envelope=resource_envelope,
    )


def require_package_capability(
    resolved: object,
    settings: Any,
    capabilities: EditorCapabilities,
    package_identity: EditorPackageIdentity | None,
) -> None:
    """Require a managed FLUX or Qwen capability to come from the configured package.

    R2 P4a (D3) replaces the blanket safetensors refusal. ``package_identity`` is the
    full identity recorded by the validated evidence that minted ``capabilities``. It
    must equal the configured package's recomputed identity in every field (layout,
    weight format, manifest digests, key convention, transformer digest and runtime
    labels), and the capability must carry exactly that package's labels. Labels alone
    never suffice: every reviewed safetensors package of one layout shares them. SDXL
    has no package identity and is bound by its own snapshot evidence.
    """

    if settings.backend not in _WEELLM_SETTINGS_BACKENDS:
        if package_identity is not None:
            raise LocalEditorError(
                "capability_mismatch", "Only FLUX and Qwen capabilities carry a package."
            )
        return
    if package_identity is None:
        raise LocalEditorError(
            "capability_mismatch", "Editor capability carries no qualified package identity."
        )
    try:
        identity = configured_package_identity(
            resolved.project_paths,  # type: ignore[attr-defined]
            settings,
        )
    except PackageIdentityError as error:
        raise LocalEditorError("setup_required", "Editor package identity is unavailable.") from (
            error
        )
    try:
        require_package_identity(package_identity, identity)
        require_served_labels(
            identity,
            backend_id=capabilities.backend_id,
            provider_id=capabilities.provider_id,
            model_id=capabilities.model_id,
            model_revision=capabilities.model_revision,
            runtime_revision=capabilities.runtime_revision,
        )
    except PackageIdentityError as error:
        raise LocalEditorError(
            "capability_mismatch", "Editor capability names another package than the profile."
        ) from error


def editor_resource_envelope_from_settings(
    resolved: object,
    *,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
    defer_time_shared_vram: bool = False,
) -> ResourceEnvelope:
    """Discover and admit a managed editor before artifact or model construction."""

    settings = resolved.settings.editor.local  # type: ignore[attr-defined]
    if settings is None:
        raise ValueError("local editor is not configured")
    if settings.deployment_mode != "managed_local":
        raise ValueError("external editor deployment has no local resource envelope")
    resources = settings.resources
    assert resources is not None
    assert settings.resource_probe_timeout_seconds is not None
    cuda = resources.device == "cuda"
    if cuda:
        validate_managed_cuda_environment()
    probe = (
        discover_resource_inventory
        if resource_inventory_probe is None
        else resource_inventory_probe
    )
    inventory = probe(settings.resource_probe_timeout_seconds, cuda)
    # Managed listeners with a time-shared lease check free VRAM on cold dispatch.
    # Standalone qualifications still require live availability at preflight.
    return evaluate_resource_envelope(
        inventory,
        selected_device_ids=tuple(resources.gpu_ids),
        worker_ram_budget_bytes=resources.ram_budget_bytes,
        device_vram_budget_bytes=settings.vram_budget_bytes,
        device_vram_reserve_bytes=resources.gpu_reserve_bytes,
        host_worker_count=resources.worker_count,
        defer_free_vram=defer_time_shared_vram and resources.share == "time_shared",
    )


def qwen21_bundle_from_settings(paths: Any, settings: Any) -> Qwen21RuntimeBundle:
    """Verify the configured Qwen-Image-2.1 components offline, before any process starts."""

    qwen = settings.qwen_image
    if (
        settings.backend != "qwen_image_2_1"
        or qwen is None
        or settings.model_snapshot_path is None
        or settings.transformer_gguf_path is None
        or settings.artifact_manifest_path is None
        or settings.transformer_artifact_manifest_path is None
    ):
        raise LocalEditorError("setup_required", "Qwen-Image-2.1 settings are incomplete.")
    try:
        return verify_qwen21_runtime_bundle(
            paths,
            metadata_manifest_path=settings.artifact_manifest_path,
            official_snapshot_path=settings.model_snapshot_path,
            transformer_manifest_path=settings.transformer_artifact_manifest_path,
            transformer_gguf_path=settings.transformer_gguf_path,
            text_encoder_manifest_path=qwen.text_encoder_artifact_manifest_path,
            text_encoder_directory=qwen.text_encoder_directory,
            vae_manifest_path=qwen.vae_artifact_manifest_path,
            vae_directory=qwen.vae_directory,
        )
    except Qwen21PackageError as error:
        raise LocalEditorError(
            "setup_required", "Qwen-Image-2.1 artifacts are unavailable."
        ) from error


def qwen21_backend_config_from_settings(
    root: Path,
    bundle: Qwen21RuntimeBundle | SafetensorsPackageProof,
    settings: Any,
    *,
    gpu_id: int | None,
) -> Qwen21BackendConfig:
    """Build the child backend settings from the declared (admitted) byte budgets."""

    qwen = settings.qwen_image
    if (
        qwen is None
        or settings.prompt_contract is None
        or any(
            getattr(settings, name) is None
            for name in (
                "device",
                "dtype",
                "source_min_side",
                "source_max_side",
                "source_max_pixels",
                "source_size_multiple",
                "enable_vae_tiling",
                "enable_vae_slicing",
                "weellm_prefetch",
                "weellm_cache_to_ram",
                "resources",
            )
        )
    ):
        raise LocalEditorError("setup_required", "Qwen-Image-2.1 settings are incomplete.")
    return Qwen21BackendConfig(
        project_root=root,
        official_snapshot_path=bundle.snapshot
        if isinstance(bundle, SafetensorsPackageProof)
        else bundle.official_snapshot,
        transformer_gguf_path=(bundle.transformer or bundle.snapshot / "transformer")
        if isinstance(bundle, SafetensorsPackageProof)
        else bundle.transformer_gguf,
        text_encoder_path=bundle.snapshot / "text_encoder"
        if isinstance(bundle, SafetensorsPackageProof)
        else bundle.text_encoder,
        vae_path=bundle.snapshot / "vae"
        if isinstance(bundle, SafetensorsPackageProof)
        else bundle.vae,
        device=settings.device,
        dtype=settings.dtype,
        allow_tf32=settings.allow_tf32,
        gpu_id=gpu_id,
        source_min_side=settings.source_min_side,
        source_max_side=settings.source_max_side,
        source_max_pixels=settings.source_max_pixels,
        source_size_multiple=settings.source_size_multiple,
        inference_steps=settings.inference_steps,
        condition_resolution=qwen.condition_resolution,
        condition_size_policy=qwen.condition_size_policy,
        generation_settings_json=None
        if settings.images_generations is None
        else settings.images_generations.model_dump_json(),
        use_kv_cache=qwen.use_kv_cache,
        max_prompt_tokens=settings.prompt_contract.max_prompt_tokens,
        max_output_bytes=settings.max_output_bytes,
        enable_vae_tiling=settings.enable_vae_tiling,
        enable_vae_slicing=settings.enable_vae_slicing,
        prefetch=settings.weellm_prefetch,
        cache_to_ram=settings.weellm_cache_to_ram,
        vram_budget_bytes=settings.vram_budget_bytes,
        vram_reserve_bytes=settings.resources.gpu_reserve_bytes,
        ram_budget_bytes=settings.resources.ram_budget_bytes,
        max_prompt_characters=settings.max_prompt_characters,
        reference_evaluation_enabled=settings.reference_evaluation_enabled,
        reference_hard_limit=settings.reference_hard_limit,
        reference_soft_limit=settings.reference_soft_limit,
        reference_overflow_mode=settings.reference_overflow_mode,
        max_total_reference_pixels=settings.max_total_reference_pixels,
        safetensors_package_json=settings.safetensors_package.model_dump_json()
        if getattr(settings, "safetensors_package", None) is not None
        else None,
    )


def reference_generation_limits(settings: Any) -> ReferenceGenerationLimits | None:
    """Return the listener's reference-generation limits, or None when it is not enabled."""

    block = getattr(settings, "reference_generation", None)
    if block is None or not block.enabled:
        return None
    return ReferenceGenerationLimits(
        max_images=block.max_reference_images, max_total_pixels=block.max_total_pixels
    )


def _registry_factory_from_settings(
    resolved: object,
    *,
    qualification_only: bool = False,
    resource_envelope: ResourceEnvelope | None = None,
) -> Callable[[int], EditorBackendRegistry]:
    paths = resolved.project_paths  # type: ignore[attr-defined]
    settings = resolved.settings.editor.local  # type: ignore[attr-defined]
    if settings is None:
        raise ValueError("local editor is not configured")
    if settings.deployment_mode != "managed_local":
        raise ValueError("external editor deployment has no managed service")
    if settings.backend is None:
        raise ValueError("managed local editor backend is not configured")
    if resource_envelope is None:
        raise ValueError("managed local editor requires an admitted resource envelope")
    if type(qualification_only) is not bool:
        raise ValueError("editor qualification mode is invalid")
    assert settings.source_min_side is not None
    assert settings.source_max_side is not None
    assert settings.source_max_pixels is not None
    assert settings.source_size_multiple is not None
    assert settings.worker_max_frame_bytes is not None
    assert settings.device is not None
    assert settings.dtype is not None
    assert settings.enable_model_cpu_offload is not None
    assert settings.enable_vae_tiling is not None
    assert settings.enable_vae_slicing is not None
    assert settings.worker_startup_timeout_seconds is not None
    resources = settings.resources
    assert resources is not None
    gpu_ids = settings.gpu_ids or (None,) * resources.worker_count
    # The envelope admits exactly the declared bytes (it never reduces a budget).
    expected_device = (
        None
        if settings.vram_budget_bytes is None
        else settings.vram_budget_bytes + resources.gpu_reserve_bytes
    )
    if (
        resource_envelope.per_worker_host_ram_bytes != resources.ram_budget_bytes
        or resource_envelope.effective_device_vram_bytes != expected_device
    ):
        raise ValueError("the admitted resource envelope does not match the editor resources")
    proof = None
    qwen_bundle: Qwen21RuntimeBundle | SafetensorsPackageProof
    if getattr(settings, "safetensors_package", None) is not None:
        proof = preflight_safetensors_package(
            paths.root, settings.safetensors_package, settings.backend, settings.dtype
        )
        qwen_bundle = proof
    elif settings.backend == "qwen_image_2_1":
        qwen_bundle = qwen21_bundle_from_settings(paths, settings)
    elif settings.backend == "flux2_klein_native_mask":
        configured_flux_paths = (
            settings.model_snapshot_path,
            settings.transformer_gguf_path,
            settings.text_encoder_gguf_path,
        )
        if configured_flux_paths == (
            FLUX2_KLEIN_COMPONENT_SNAPSHOT_PATH,
            FLUX2_KLEIN_TRANSFORMER_PATH,
            FLUX2_KLEIN_TEXT_ENCODER_PATH,
        ):
            bundle = verify_flux2_artifact_bundle(paths)
        else:
            assert settings.model_snapshot_path is not None
            assert settings.transformer_gguf_path is not None
            assert settings.text_encoder_gguf_path is not None
            bundle = verify_flux2_artifact_bundle(
                paths,
                component_snapshot_path=settings.model_snapshot_path,
                transformer_gguf_path=settings.transformer_gguf_path,
                text_encoder_gguf_path=settings.text_encoder_gguf_path,
            )
    else:
        snapshot = verify_sdxl_inpaint_snapshot(
            paths,
            snapshot_path=settings.model_snapshot_path,
            weights_variant=settings.weights_variant,
            manifest_path=settings.artifact_manifest_path,
            manifest_sha256=settings.artifact_manifest_sha256,
        )

    def registry_factory(slot: int) -> EditorBackendRegistry:
        backend_config: SdxlBackendConfig | Flux2BackendConfig | Qwen21BackendConfig
        if settings.backend == "qwen_image_2_1":
            backend_config = qwen21_backend_config_from_settings(
                paths.root,
                qwen_bundle,
                settings,
                gpu_id=gpu_ids[slot],
            )
        elif settings.backend == "flux2_klein_native_mask":
            assert settings.prompt_contract is not None
            assert settings.weellm_prefetch is not None
            assert settings.weellm_cache_to_ram is not None
            backend_config = Flux2BackendConfig(
                prompt_max_tokens=settings.prompt_contract.max_prompt_tokens,
                project_root=paths.root,
                component_snapshot_path=proof.snapshot
                if proof is not None
                else bundle.component_snapshot,
                transformer_gguf_path=(proof.transformer or proof.snapshot / "transformer")
                if proof is not None
                else bundle.transformer_gguf,
                text_encoder_gguf_path=proof.snapshot / "text_encoder"
                if proof is not None
                else bundle.text_encoder_gguf,
                device=settings.device,
                dtype=settings.dtype,
                allow_tf32=settings.allow_tf32,
                gpu_id=gpu_ids[slot],
                source_min_side=settings.source_min_side,
                source_max_side=settings.source_max_side,
                source_max_pixels=settings.source_max_pixels,
                source_size_multiple=settings.source_size_multiple,
                inference_steps=settings.inference_steps,
                guidance_scale=settings.guidance_scale,
                strength=settings.strength,
                max_output_bytes=settings.max_output_bytes,
                enable_vae_tiling=settings.enable_vae_tiling,
                enable_vae_slicing=settings.enable_vae_slicing,
                max_prompt_characters=settings.max_prompt_characters,
                prefetch=settings.weellm_prefetch,
                cache_to_ram=settings.weellm_cache_to_ram,
                vram_budget_bytes=settings.vram_budget_bytes,
                vram_reserve_bytes=resources.gpu_reserve_bytes,
                ram_budget_bytes=resources.ram_budget_bytes,
                reference_evaluation_enabled=settings.reference_evaluation_enabled,
                reference_hard_limit=settings.reference_hard_limit,
                reference_soft_limit=settings.reference_soft_limit,
                reference_overflow_mode=settings.reference_overflow_mode,
                max_total_reference_pixels=settings.max_total_reference_pixels,
                reference_size_policy=settings.reference_size_policy,
                safetensors_package_json=settings.safetensors_package.model_dump_json()
                if getattr(settings, "safetensors_package", None) is not None
                else None,
                generation_settings_json=None
                if settings.images_generations is None
                else settings.images_generations.model_dump_json(),
                global_edit_settings_json=None
                if settings.flux_global_edit is None
                else settings.flux_global_edit.model_dump_json(),
            )
        else:
            backend_config = SdxlBackendConfig(
                project_root=paths.root,
                snapshot_path=snapshot,
                weights_variant=settings.weights_variant,
                artifact_manifest_path=settings.artifact_manifest_path,
                artifact_manifest_sha256=settings.artifact_manifest_sha256,
                device=settings.device,
                dtype=settings.dtype,
                allow_tf32=settings.allow_tf32,
                gpu_id=gpu_ids[slot],
                source_min_side=settings.source_min_side,
                source_max_side=settings.source_max_side,
                source_max_pixels=settings.source_max_pixels,
                source_size_multiple=settings.source_size_multiple,
                inference_steps=settings.inference_steps,
                guidance_scale=settings.guidance_scale,
                strength=settings.strength,
                max_output_bytes=settings.max_output_bytes,
                enable_model_cpu_offload=settings.enable_model_cpu_offload,
                enable_vae_tiling=settings.enable_vae_tiling,
                enable_vae_slicing=settings.enable_vae_slicing,
                max_prompt_characters=settings.max_prompt_characters,
                negative_prompt=settings.negative_prompt,
                max_negative_prompt_characters=settings.max_negative_prompt_characters,
                vram_budget_bytes=settings.vram_budget_bytes,
                vram_reserve_bytes=(
                    resources.gpu_reserve_bytes if resources.device == "cuda" else None
                ),
            )
        process_config = EditorProcessConfig(
            project_root=paths.root,
            backend=backend_config,
            max_image_bytes=settings.max_image_bytes,
            max_request_body_bytes=settings.max_request_body_bytes,
            max_frame_bytes=settings.worker_max_frame_bytes,
            max_output_bytes=settings.max_output_bytes,
            max_batch_size=settings.max_batch_size,
            startup_timeout_seconds=settings.worker_startup_timeout_seconds,
            request_timeout_seconds=settings.request_deadline_seconds,
            memory_poll_seconds=settings.worker_memory_poll_seconds,
            shutdown_seconds=settings.worker_shutdown_seconds,
            kill_seconds=settings.worker_kill_seconds,
            cpu_threads=resources.cpu_threads,
            # SDXL has no child memory cap (Q3 residual): its RAM budget is admission only.
            max_process_rss_bytes=(
                resources.ram_budget_bytes
                if settings.backend in _WEELLM_SETTINGS_BACKENDS
                else None
            ),
            reference_generation=reference_generation_limits(settings),
            # The qualification service must unload after every batch.
            persistent=settings.resource_residency == "warm_pool" and not qualification_only,
        )
        registry = EditorBackendRegistry()
        registry.register(EditorProcessAdapter(process_config))
        return registry

    return registry_factory


class _EditorSignals:
    """The editor service's counters for ``service-signals/1`` (every unit is one request)."""

    def __init__(
        self,
        service: EditorManagedService,
        admission: _EndpointAdmission,
        global_admission: _EndpointAdmission | None = None,
    ) -> None:
        self._service = service
        self._admission = admission
        # The capacity-one mask-free projection: a global edit needs both slots (decision 300).
        self._global_admission = global_admission

    def counters(self) -> SignalCounters:
        service = self._service
        config = service.config
        state: Literal["serving", "closed", "failed"] = "serving"
        if service.closed:
            state = "closed"
        elif not service.lifecycle_snapshot()["healthy"]:
            # A scheduler or worker that could not start refuses work until a restart.
            state = "failed"
        snapshot = service.snapshot()
        # ``requests_free`` is what the next request is sure to find. While the global
        # projection's own slot is taken, a mask-free edit is refused although the endpoint still
        # has room, so no room is promised: the endpoint count alone would overstate it.
        limit = config.max_concurrent_requests
        free = limit - self._admission.active
        if (
            self._global_admission is not None
            and self._global_admission.active >= self._global_admission.capacity
        ):
            free = 0
        return SignalCounters(
            state=state,
            requests_limit=limit,
            requests_active=limit - max(free, 0),
            queue_limit=config.max_queue_size,
            queue_depth=snapshot.queue_depth,
            slots_total=config.worker_count,
            slots_busy=snapshot.active_batches,
            loaded=service.model_resident,
            unit="requests",
            load=service.load_reading(),
        )


def create_editor_app(
    service: EditorManagedService,
    *,
    authorization_value: str | None = None,
    signals: SignalContext | None = None,
    images_edit: ManagedImagesEditSettings | None = None,
    images_generations: GenerationSettings | None = None,
    generation_root: Path | None = None,
    generation_deployment: dict[str, Any] | None = None,
    flux_global_edit: FluxGlobalEditSettings | None = None,
    global_configuration: dict[str, Any] | None = None,
    reference_generation: ReferenceGenerationListenerSettings | None = None,
) -> Any:
    """Expose the versioned editor contract and, when configured, OpenAI Images Edit.

    ``images_edit`` enables ``POST /v1/images/edits`` (R2 WP12-A2), the only protocol by
    which correction reaches a managed editor; ``/v1/edit`` remains for qualification
    and smoke tools. An enabled ``reference_generation`` block additionally serves
    ``canvas=none`` requests on that path (R3 GEN-WIRE).
    """

    if service._concurrency_qualification:
        raise ValueError("qualification-only editor service cannot be exposed over ASGI")
    if flux_global_edit is not None and service.capabilities.backend_id != FLUX2_BACKEND_ID:
        raise ValueError("global Klein policy requires a FLUX listener")
    endpoint_config = (
        None if images_edit is None else ImagesEditEndpointConfig.from_settings(images_edit)
    )
    if endpoint_config is not None and (endpoint_config.mask_encoding == "none") != (
        service.capabilities.mask_transport is MaskTransport.NONE
    ):
        raise ValueError("Images Edit mask encoding differs from the editor mask capability")
    weellm_backend = service.capabilities.backend_id in _WEELLM_SERVICE_BACKENDS
    if weellm_backend and (
        service.capabilities.provider_id not in _MANAGED_PACKAGE_PROVIDER_IDS
        or service.capabilities.supports_pixel_exact
    ):
        raise ValueError("WeeLLM service requires its evidence-bound managed capability")
    if images_generations is not None or flux_global_edit is not None:
        # Decision 449: the served-code identity is taken at start, before any evidence check or
        # request, whichever mode the settings are in.
        freeze_source_scope()

    def bound_generation_deployment() -> dict[str, Any]:
        assert generation_deployment is not None
        if (images_generations is None or images_generations.mode != "qualified") and (
            flux_global_edit is None or flux_global_edit.mode != "qualified"
        ):
            return generation_deployment
        from .images_edit_served_evidence import ServedReportError, served_runtime_identity

        try:
            runtime = served_runtime_identity()
        except (ServedReportError, OSError, ValueError):
            raise GenerationError("unsupported_runtime", 503) from None
        return {**generation_deployment, "runtime": runtime}

    generation_evidence: dict[str, Any] | None = None
    if images_generations is not None:
        if (
            service.capabilities.backend_id not in _WEELLM_SERVICE_BACKENDS
            or endpoint_config is None
        ):
            raise ValueError("generation requires the same managed Images Edit listener")
        if generation_root is None or generation_deployment is None:
            raise ValueError("generation needs a root and deployment binding")
        generation_evidence = require_generation_evidence(
            generation_root,
            images_generations,
            service.generation_identity(),
            deployment=bound_generation_deployment(),
        )
        service.generation_settings = images_generations

    if reference_generation is not None and reference_generation.enabled:
        if (
            not weellm_backend
            or endpoint_config is None
            or images_generations is None
            or images_generations.mode == "disabled"
            or "seed" not in endpoint_config.extension_fields
        ):
            raise ValueError("reference generation requires the bound managed generation listener")
        service.reference_generation_settings = reference_generation

    def check_global_evidence() -> None:
        if flux_global_edit is None or flux_global_edit.mode == "disabled":
            return
        if (
            service.capabilities.backend_id != FLUX2_BACKEND_ID
            or endpoint_config is None
            or generation_root is None
            or generation_deployment is None
            or global_configuration is None
        ):
            raise ValueError("global edit requires the bound FLUX Images Edit listener")
        require_global_edit_evidence(
            generation_root,
            flux_global_edit,
            identity=service.generation_identity(),
            configuration=global_configuration,
            deployment=bound_generation_deployment(),
        )

    check_global_evidence()
    if flux_global_edit is not None and flux_global_edit.mode != "disabled":
        service.global_settings = flux_global_edit
        service.global_capabilities = global_edit_capability(
            service.capabilities, reference_cap=flux_global_edit.reference_hard_limit
        )

    from fastapi import FastAPI, HTTPException
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    if authorization_value is not None and (
        not authorization_value
        or len(authorization_value) > 8_192
        or any(character in authorization_value for character in "\r\n\x00")
    ):
        raise ValueError("editor service authorization value is invalid")
    expected = None if authorization_value is None else authorization_value.encode("utf-8")
    # The OpenAI SDK sends the service key as ``Bearer <key>``; the project editor wire
    # sends the key itself as the whole header value (protocol-bound schemes).
    expected_bearer = None if expected is None else b"Bearer " + expected

    def key_matches(scope: Any, wanted: bytes | None) -> bool:
        # QA P3-1: compare raw header bytes; ``compare_digest`` rejects non-ASCII str
        # with a TypeError, which would surface as a 500 instead of a 401.
        values = [value for name, value in scope.get("headers", ()) if name == b"authorization"]
        return wanted is None or (len(values) == 1 and hmac.compare_digest(values[0], wanted))

    def authorize(request: Request, *, bearer: bool = False) -> None:
        if not key_matches(request.scope, expected_bearer if bearer else expected):
            raise HTTPException(status_code=401, detail="unauthorized")

    def drain_authorized(scope: Any) -> bool:
        # Either accepted scheme: a draining refusal is shown only to a keyed caller.
        return key_matches(scope, expected) or key_matches(scope, expected_bearer)

    async def close() -> None:
        await run_in_threadpool(service.close)

    @asynccontextmanager
    async def lifespan(_: Any) -> Any:
        try:
            yield
        finally:
            await close_service(front, close)

    # QA P3-2: no generated documentation routes on a service listener.
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    endpoint_admission = _EndpointAdmission(service.config.max_concurrent_requests)
    # Decision 300: the mask-free projection declares capacity one, so it gets its own
    # non-blocking admission (same class and 429 contract), never a silent queue.
    global_admission = (
        None
        if service.global_capabilities is None
        else _EndpointAdmission(service.global_capabilities.max_concurrent_requests)
    )

    source = _EditorSignals(service, endpoint_admission, global_admission)
    front = None if signals is None else signals.front("local-editor", source)

    def released() -> bool:
        # The generic release plus, for worker processes, their verified teardown.
        lifecycle = service.lifecycle_snapshot()
        return counters_released(source.counters()) and (
            not lifecycle["workers"] or lifecycle["cleanup_verified"] is True
        )

    if front is not None:
        with_signal_front(
            app,
            front,
            drain=DrainHooks(close=close, release_proof=released, authorized=drain_authorized),
            authorize=authorize,
        )

    @app.get("/health", response_model=None)
    async def health() -> dict[str, str] | JSONResponse:
        reason = None if front is None else front.health_failure()
        if reason is not None:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unhealthy",
                    "service": "local-editor",
                    "protocol_version": "0.1",
                    "reason": reason,
                },
            )
        return {"status": "alive", "service": "local-editor", "protocol_version": "0.1"}

    @app.get("/v1/service-info")
    async def service_info(request: Request) -> dict[str, Any]:
        authorize(request)
        global_evidence_valid = True
        try:
            check_global_evidence()
        except (ValueError, GenerationError):
            global_evidence_valid = False
        result: dict[str, Any] = {
            **({} if front is None else {"signals": front.info_block()}),
            "schema_version": "0.1",
            "request_schema_versions": (
                ["0.1", "0.2"] if service.config.reference_evaluation_enabled else ["0.1"]
            ),
            "service": "local-editor",
            "status": "closed" if service.closed else "configured",
            "model_resident": service.model_resident,
            "capabilities": service.capabilities.model_dump(mode="json"),
            "capacity": editor_capacity_wire(service.config),
            "edit_source_orientation": service.config.edit_source_orientation,
            "active_endpoint_requests": endpoint_admission.active,
            "concurrency": asdict(service.snapshot()),
            "gpu_lease": service.gpu_lease_snapshot(),
            "lifecycle": service.lifecycle_snapshot(),
            "images_edit": (
                None
                if endpoint_config is None
                else endpoint_config.advertisement(service.capabilities)
            ),
            # R2 WP12-B1: the last completed batches with each caller's admission time,
            # for every backend, so a served-endpoint qualification can measure the HTTP
            # arrival gaps a batch window must cover (P2-A). Only request IDs, times and a
            # fixed outcome code are listed, and the route requires the service key.
            "recent_batches": [
                {key: value for key, value in asdict(item).items() if key != "timing"}
                for item in service.recent_batch_observations()
            ],
        }
        if weellm_backend:
            # The loopback-only WeeLLM HTTP qualifications bind the serving process; the
            # process ID is not exposed for other backends.
            result.update(
                server_pid=os.getpid(),
                reference_max_concurrent_requests=(
                    service.config.worker_count
                    if service.config.reference_evaluation_enabled
                    else 0
                ),
            )
        if reference_generation is not None:
            # Present only when the listener declares the block; ``enabled`` says whether a
            # ``canvas=none`` request is served. The limit is the configured one.
            result["reference_generation"] = reference_generation_advertisement(
                reference_generation, images_generations
            )
        if flux_global_edit is not None:
            result["global_edit"] = (
                service.global_capabilities.model_dump(mode="json")
                if global_evidence_valid
                and service.global_capabilities is not None
                and flux_global_edit.mode == "qualified"
                else None
            )
        return result

    @app.get("/v1/step-telemetry")
    async def step_telemetry(request: Request) -> dict[str, Any]:
        # Same service-key boundary as service-info; timing only, no request content.
        authorize(request)
        return service.step_telemetry_snapshot()

    @app.get("/v1/phase-telemetry")
    async def phase_telemetry(request: Request) -> dict[str, Any]:
        authorize(request)
        return {
            "schema_version": PHASE_TELEMETRY_SCHEMA,
            "recent_batches": [asdict(item) for item in service.recent_batch_observations()],
        }

    @app.post("/v1/edit")
    async def edit(request: Request) -> Any:
        deadline = asyncio.get_running_loop().time() + service.config.end_to_end_deadline_seconds
        authorize(request)
        if not endpoint_admission.acquire():
            return _error(JSONResponse, 429, "overloaded")
        try:
            async with asyncio.timeout_at(deadline):
                metadata, source, mask, references, content_types = await _read_editor_multipart(
                    request,
                    service.config,
                    mask_part=service.capabilities.mask_transport is not MaskTransport.NONE,
                )
                edit_request = _restore_request(metadata, source, mask, references)
                version_headers = request.headers.getlist("x-editor-contract-version")
                if edit_request.schema_version == "0.2" and version_headers != ["0.2"]:
                    raise ValueError("editor v0.2 request requires matching version header")
                if version_headers and version_headers != [edit_request.schema_version]:
                    raise ValueError("editor contract header and request differ")
                _validate_wire_roles(
                    edit_request,
                    content_types,
                    max_image_pixels=service.config.max_image_pixels,
                )
                result = await run_non_abandonable_thread(
                    service.edit,
                    edit_request,
                    timeout_seconds=_remaining_budget(deadline, service.config),
                )
                response = JSONResponse(
                    _result_wire(result, max_candidate_bytes=service.config.max_output_bytes),
                    status_code=200,
                )
            return response
        except Exception as error:
            status, code = _service_failure(error, invalid_status=422)
            return _error(JSONResponse, status, code)
        finally:
            endpoint_admission.release()

    if endpoint_config is not None:
        limits = ImagesEditLimits(
            max_image_bytes=service.config.max_image_bytes,
            max_request_body_bytes=service.config.max_request_body_bytes,
            # The parser cap is the larger of the edit cap and the reference-generation cap;
            # each mode enforces its own limit after parsing (never by truncation).
            max_images=max(
                1
                + max(
                    service.capabilities.max_reference_images,
                    service.global_capabilities.max_reference_images
                    if service.global_capabilities
                    else 0,
                ),
                0
                if reference_generation is None or not reference_generation.enabled
                else reference_generation.max_reference_images,
            ),
        )

        def openai_error(status: int, code: str, detail: str = "") -> Any:
            return JSONResponse(
                openai_error_body(code, status=status, detail=detail), status_code=status
            )

        async def reference_generation_response(
            upload: Any, deadline: float, *, enabled_block: ReferenceGenerationListenerSettings
        ) -> Any:
            """Serve one ``canvas=none`` upload; fixed error codes only."""

            def refuse(status: int, code: str, param: str | None = None, detail: str = "") -> Any:
                if code not in SERVER_ERROR_CODES | REFERENCE_ERROR_CODES:
                    status, code, param, detail = 500, "runtime_failed", None, ""
                body = openai_error_body(code, status=status, detail=detail)
                if param is not None:
                    body["error"]["param"] = param
                return JSONResponse(body, status_code=status)

            try:
                assert images_generations is not None and endpoint_config is not None
                assert generation_root is not None and generation_deployment is not None
                evidence = await run_non_abandonable_thread(
                    recheck_generation_evidence,
                    generation_root,
                    images_generations,
                    generation_evidence,
                )
                sent = set(upload.fields) - {CANVAS_FIELD, "stream"}
                if evidence is not None and sent - set(evidence["supported_fields"]):
                    unsupported = sorted(sent - set(evidence["supported_fields"]))
                    raise GenerationError("runtime_field_unsupported", param=unsupported[0])
                reference_calls, payloads = build_reference_generation_calls(
                    upload,
                    model_id=service.capabilities.model_id,
                    settings=images_generations,
                    config=endpoint_config,
                    max_reference_images=enabled_block.max_reference_images,
                    max_total_pixels=enabled_block.max_total_pixels,
                    max_image_pixels=service.config.max_image_pixels,
                    request_id=uuid4().hex,
                )

                async def generate_one(call: ReferenceGenerationRequest) -> GenerationResult:
                    return await run_non_abandonable_thread(
                        service.reference_generate,
                        call,
                        payloads,
                        timeout_seconds=_remaining_budget(deadline, service.config),
                    )

                finished = await _run_items_in_order(
                    reference_calls,
                    generate_one,
                    deadline,
                    requested=sum(call.n for call in reference_calls),
                    images=lambda call: call.n,
                )
                body = generation_calls_response(
                    finished,
                    identity=service.generation_identity(),
                    max_bytes=service.config.max_output_bytes,
                )
                return JSONResponse(body)
            except _ItemsDeadlineInfeasibleError as stopped:
                return refuse(504, "generation_deadline_infeasible", detail=stopped.detail)
            except GenerationError as error:
                return refuse(error.status, error.code, error.param, error.detail)

        async def images_edit_many(edit_request: EditRequest, count: int, deadline: float) -> Any:
            """Serve ``n > 1`` as a bounded loop of single edits in seed order (R3-FIX-282-B
            D3): no editor backend takes a multi-candidate edit. Any failed item fails the
            whole request; before each further item, a remaining budget below the longest
            finished item answers ``edit_deadline_infeasible`` and frees the GPU early
            (``_run_items_in_order``, shared with the split generation routes)."""

            async def edit_one(item: EditRequest) -> EditorResult:
                result = await run_non_abandonable_thread(
                    service.edit,
                    item,
                    timeout_seconds=_remaining_budget(deadline, service.config),
                )
                if result.status is not EditorResultStatus.COMPLETED:
                    raise _ItemRefusedError(*result_failure_status(result))
                return result

            items = images_edit_items(edit_request, count)
            try:
                finished = await _run_items_in_order(items, edit_one, deadline, requested=count)
            except _ItemsDeadlineInfeasibleError as stopped:
                return openai_error(504, "edit_deadline_infeasible", stopped.detail)
            except _ItemRefusedError as refused:
                return openai_error(refused.status, refused.code)
            try:
                body = images_edit_items_response(
                    finished, max_output_bytes=service.config.max_output_bytes
                )
            except ValueError:
                return openai_error(500, "invalid_output")
            return JSONResponse(body, status_code=200)

        @app.post(IMAGES_EDIT_PATH)
        async def images_edit_route(request: Request) -> Any:
            # R2 WP12-A2: the OpenAI Images Edit protocol, sharing admission, deadline
            # and error mapping with ``/v1/edit``.
            deadline = (
                asyncio.get_running_loop().time() + service.config.end_to_end_deadline_seconds
            )
            try:
                authorize(request, bearer=True)
            except HTTPException:
                return openai_error(401, "unauthorized")
            if not endpoint_admission.acquire():
                return openai_error(429, "overloaded")
            global_held = False
            try:
                async with asyncio.timeout_at(deadline):
                    upload = await read_images_edit_upload(request, limits)
                    if CANVAS_FIELD in upload.fields:
                        # Declared extension ``canvas=none``: generation conditioned on the
                        # ordered references; image 1 is NOT a source and no edit check applies.
                        if reference_generation is None or not reference_generation.enabled:
                            return openai_error(503, "reference_generation_disabled")
                        if upload.fields[CANVAS_FIELD] != CANVAS_NONE:
                            return openai_error(400, "canvas_unsupported")
                        return await reference_generation_response(
                            upload, deadline, enabled_block=reference_generation
                        )
                    if (
                        upload.mask is None
                        and flux_global_edit is not None
                        and service.capabilities.backend_id == FLUX2_BACKEND_ID
                        and flux_global_edit.mode == "disabled"
                    ):
                        return openai_error(503, "global_edit_disabled")
                    selected_capability = service.capabilities
                    selected_config = endpoint_config
                    if upload.mask is None and service.global_capabilities is not None:
                        try:
                            check_global_evidence()
                        except (ValueError, GenerationError):
                            return openai_error(503, "global_edit_evidence_invalid")
                        if global_admission is not None:
                            if not global_admission.acquire():
                                return openai_error(429, "overloaded")
                            global_held = True
                        selected_capability = service.global_capabilities
                        selected_config = ImagesEditEndpointConfig(
                            mask_encoding="none",
                            extension_fields=endpoint_config.extension_fields - {"strength"},
                        )
                    edit_request = build_images_edit_request(
                        upload,
                        capabilities=selected_capability,
                        config=selected_config,
                        max_image_pixels=service.config.max_image_pixels,
                    )
                    count = images_edit_count(upload.fields)
                    if count > 1:
                        return await images_edit_many(edit_request, count, deadline)
                    result = await run_non_abandonable_thread(
                        service.edit,
                        edit_request,
                        timeout_seconds=_remaining_budget(deadline, service.config),
                    )
                    if result.status is not EditorResultStatus.COMPLETED:
                        return openai_error(*result_failure_status(result))
                    try:
                        body = images_edit_response(
                            result,
                            edit_request,
                            max_output_bytes=service.config.max_output_bytes,
                        )
                    except ValueError:
                        return openai_error(500, "invalid_output")
                    response = JSONResponse(body, status_code=200)
                return response
            except ImagesEditInputError as error:
                return openai_error(error.status, error.code, error.detail)
            except Exception as error:
                return openai_error(*_service_failure(error, invalid_status=400))
            finally:
                if global_held and global_admission is not None:
                    global_admission.release()
                endpoint_admission.release()

    if images_generations is not None:

        @app.get(GENERATIONS_PATH + "/capabilities")
        async def generation_capabilities(request: Request) -> Any:
            try:
                authorize(request, bearer=True)
                assert generation_root is not None and generation_deployment is not None
                evidence = await run_non_abandonable_thread(
                    recheck_generation_evidence,
                    generation_root,
                    images_generations,
                    generation_evidence,
                )
                return {
                    "path": GENERATIONS_PATH,
                    "qualified": evidence is not None,
                    "supported_fields": [] if evidence is None else evidence["supported_fields"],
                    "identity": service.generation_identity(),
                }
            except HTTPException:
                return JSONResponse(openai_error_body("unauthorized", status=401), status_code=401)
            except GenerationError as error:
                return JSONResponse(
                    openai_error_body(error.code, status=error.status, detail=error.detail),
                    status_code=error.status,
                )

        @app.post(GENERATIONS_PATH)
        async def images_generation_route(request: Request) -> Any:
            deadline = (
                asyncio.get_running_loop().time() + service.config.end_to_end_deadline_seconds
            )

            def failure(status: int, code: str, param: str | None = None, detail: str = "") -> Any:
                if code not in SERVER_ERROR_CODES:
                    status, code, param, detail = 500, "runtime_failed", None, ""
                body = openai_error_body(code, status=status, detail=detail)
                if param is not None:
                    body["error"]["param"] = param
                return JSONResponse(body, status_code=status)

            try:
                authorize(request, bearer=True)
            except HTTPException:
                return failure(401, "unauthorized")
            if not endpoint_admission.acquire():
                return failure(429, "overloaded")
            try:
                async with asyncio.timeout_at(deadline):
                    if images_generations.mode == "disabled":
                        raise GenerationError("generation_disabled", 503)
                    assert generation_root is not None and generation_deployment is not None
                    evidence = await run_non_abandonable_thread(
                        recheck_generation_evidence,
                        generation_root,
                        images_generations,
                        generation_evidence,
                    )
                    raw = await read_generation_json(
                        request, max_bytes=service.config.max_request_body_bytes
                    )
                    if raw.get("model") != service.capabilities.model_id:
                        raise GenerationError("model_mismatch")
                    if evidence is not None and set(raw) - set(evidence["supported_fields"]):
                        unsupported = sorted(set(raw) - set(evidence["supported_fields"]))
                        raise GenerationError("runtime_field_unsupported", param=unsupported[0])
                    calls = normalize_generation_calls(
                        raw, images_generations, request_id=uuid4().hex
                    )

                    async def generate_one(call: GenerationRequest) -> GenerationResult:
                        return await run_non_abandonable_thread(
                            service.generate,
                            call,
                            timeout_seconds=_remaining_budget(deadline, service.config),
                        )

                    finished = await _run_items_in_order(
                        calls,
                        generate_one,
                        deadline,
                        requested=sum(call.n for call in calls),
                        images=lambda call: call.n,
                    )
                    body = generation_calls_response(
                        finished,
                        identity=service.generation_identity(),
                        max_bytes=service.config.max_output_bytes,
                    )
                    return JSONResponse(body)
            except _ItemsDeadlineInfeasibleError as stopped:
                return failure(504, "generation_deadline_infeasible", detail=stopped.detail)
            except GenerationError as error:
                return failure(error.status, error.code, error.param, error.detail)
            except Exception as error:
                return failure(*_service_failure(error, invalid_status=400))
            finally:
                endpoint_admission.release()

    return app


class _ItemsDeadlineInfeasibleError(Exception):
    """The remaining budget cannot fit one more item; ``detail`` names the progress."""

    def __init__(self, requested: int, finished: int) -> None:
        super().__init__(requested, finished)
        self.detail = limit_detail("n", requested, finished, what="finished in time")


class _ItemRefusedError(Exception):
    """One item of a multi-item request ended with a fixed HTTP failure."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(status, code)
        self.status = status
        self.code = code


async def _run_items_in_order[Item, Result](
    items: Iterable[Item],
    run: Callable[[Item], Awaitable[Result]],
    deadline: float,
    *,
    requested: int,
    images: Callable[[Item], int] = lambda _: 1,
) -> list[tuple[Item, Result]]:
    """Run the items of one request one after another (``items`` may be lazy) and return
    every pair, in order; ``requested`` and ``images(item)`` count images, not items.

    All or nothing (decision 282a): an item that raises ends the request with that error
    and no partial result. Before each further item, a remaining budget below the longest
    finished item raises ``_ItemsDeadlineInfeasibleError``, freeing the device instead of
    starting an item that cannot finish. The items run inside the caller's deadline
    scope, so a cancellation stops at the running item and starts no further one.
    """

    clock = asyncio.get_running_loop().time
    finished: list[tuple[Item, Result]] = []
    longest = 0.0
    for item in items:
        if finished and deadline - clock() < longest:
            done = sum(images(item) for item, _ in finished)
            raise _ItemsDeadlineInfeasibleError(requested, done)
        started = clock()
        result = await run(item)
        longest = max(longest, clock() - started)
        finished.append((item, result))
    return finished


def _remaining_budget(deadline: float, config: EditorServiceConfig) -> float:
    """Return the service timeout for the rest of one request's end-to-end deadline.

    R2 P2-B: ``deadline - loop.time()`` read in the same loop tick can exceed the
    configured budget by one ulp of float rounding; the service rejects any value above
    ``end_to_end_deadline_seconds``, so the remainder is clamped to it.
    """

    remaining = deadline - asyncio.get_running_loop().time()
    if remaining <= 0:
        raise TimeoutError
    return min(remaining, config.end_to_end_deadline_seconds)


def _service_failure(error: Exception, *, invalid_status: int) -> tuple[int, str]:
    """Map one service or validation failure to an HTTP status and a fixed code."""

    if isinstance(error, ServiceBusyError):
        return 429, "overloaded"
    if isinstance(error, GpuLeaseConflictError):
        return GPU_LEASE_CONFLICT_STATUS, GPU_LEASE_CONFLICT_CODE
    if isinstance(error, WorkerStartupTimeoutError):
        return 504, "startup_timed_out"
    if isinstance(error, ServiceDeadlineError):
        return 504, "deadline_exceeded"
    if isinstance(error, LocalEditorError):
        code = error.code
        if type(code) is str and code in EDITOR_FAILURE_STATUS:
            return EDITOR_FAILURE_STATUS[code], code
        return 500, "runtime_failed"
    if isinstance(error, (ValidationError, ValueError)):
        return invalid_status, "invalid_request"
    if isinstance(error, TimeoutError):
        return 504, "deadline_exceeded"
    if isinstance(error, RuntimeError):
        return 500, "runtime_failed"
    raise error


async def _read_editor_multipart(
    request: Request, config: EditorServiceConfig, *, mask_part: bool = True
) -> tuple[bytes, bytes, bytes | None, tuple[bytes, ...], dict[str, str]]:
    """Read one bounded multipart request; ``mask_part`` follows the mask capability."""

    from python_multipart.multipart import MultipartParser, MultipartState, parse_options_header

    values = request.headers.getlist("content-type")
    if len(values) != 1:
        raise ValueError("editor multipart content type is invalid")
    content_type, options = parse_options_header(values[0])
    boundary = options.get(b"boundary")
    if (
        content_type != b"multipart/form-data"
        or set(options) != {b"boundary"}
        or boundary is None
        or not _BOUNDARY.fullmatch(boundary)
    ):
        raise ValueError("editor multipart content type is invalid")
    payloads = {"metadata": bytearray(), "source": bytearray()}
    if mask_part:
        payloads["mask"] = bytearray()
    payloads.update(
        {f"reference-{index}": bytearray() for index in range(config.reference_hard_limit)}
    )
    media: dict[str, str] = {}
    header_field: list[bytes] = []
    header_value: list[bytes] = []
    headers: dict[bytes, bytes] = {}
    current: str | None = None
    seen: set[str] = set()
    ended = False

    def on_part_begin() -> None:
        nonlocal headers, current
        headers = {}
        current = None

    def on_header_begin() -> None:
        header_field.clear()
        header_value.clear()

    def on_header_field(data: bytes, start: int, end: int) -> None:
        header_field.append(data[start:end])

    def on_header_value(data: bytes, start: int, end: int) -> None:
        header_value.append(data[start:end])

    def on_header_end() -> None:
        key = b"".join(header_field).lower()
        if key in headers or key not in {b"content-disposition", b"content-type"}:
            raise ValueError("editor multipart headers are invalid")
        headers[key] = b"".join(header_value)

    def on_headers_finished() -> None:
        nonlocal current
        if set(headers) != {b"content-disposition", b"content-type"}:
            raise ValueError("editor multipart headers are incomplete")
        disposition, parameters = parse_options_header(headers[b"content-disposition"])
        name = parameters.get(b"name", b"").decode("ascii")
        filename = parameters.get(b"filename", b"")
        if re.fullmatch(r"reference-[0-9]+", name) and name not in payloads:
            raise LocalEditorError("unsupported", "Editor references exceed the hard limit.")
        if (
            disposition != b"form-data"
            or set(parameters) != {b"name", b"filename"}
            or re.fullmatch(rb"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", filename) is None
            or name not in payloads
            or name in seen
        ):
            raise ValueError("editor multipart part is invalid")
        current = name
        seen.add(name)
        media[name] = headers[b"content-type"].decode("ascii").casefold()

    def on_part_data(data: bytes, start: int, end: int) -> None:
        if current is None:
            raise ValueError("editor multipart part has no identity")
        target = payloads[current]
        limit = _MAX_METADATA_BYTES if current == "metadata" else config.max_image_bytes
        if len(target) + end - start > limit:
            raise ValueError("editor multipart part exceeds its bound")
        target.extend(data[start:end])

    def on_end() -> None:
        nonlocal ended
        ended = True

    parser = MultipartParser(
        boundary,
        callbacks={
            "on_part_begin": on_part_begin,
            "on_header_begin": on_header_begin,
            "on_header_field": on_header_field,
            "on_header_value": on_header_value,
            "on_header_end": on_header_end,
            "on_headers_finished": on_headers_finished,
            "on_part_data": on_part_data,
            "on_end": on_end,
        },
        max_size=config.max_request_body_bytes,
        max_header_count=2,
        max_header_size=1_024,
    )
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > config.max_request_body_bytes or parser.write(chunk) != len(chunk):
            raise ValueError("editor multipart request exceeds its bound")
    parser.finalize()
    required = {"metadata", "source", "mask"} if mask_part else {"metadata", "source"}
    reference_names = sorted(
        (name for name in seen if name.startswith("reference-")),
        key=lambda value: int(value.removeprefix("reference-")),
    )
    if (
        not ended
        or parser.state != MultipartState.END
        or not required.issubset(seen)
        or reference_names != [f"reference-{index}" for index in range(len(reference_names))]
    ):
        raise ValueError("editor multipart request is incomplete")
    return (
        bytes(payloads["metadata"]),
        bytes(payloads["source"]),
        bytes(payloads["mask"]) if mask_part else None,
        tuple(bytes(payloads[name]) for name in reference_names),
        media,
    )


def _restore_request(
    metadata: bytes, source: bytes, mask: bytes | None, references: tuple[bytes, ...] = ()
) -> EditRequest:
    payload = loads_bounded(
        metadata,
        object_pairs_hook=_unique_object,
        parse_constant=_reject_constant,
        max_depth=MAX_REQUEST_JSON_DEPTH,
    )
    if not isinstance(payload, dict) or not isinstance(payload.get("source"), dict):
        raise ValueError("editor metadata is invalid")
    payload["source"]["data"] = source
    native = payload.get("native_mask")
    if mask is None:
        # An instruction-only capability receives no mask part and no mask metadata.
        if native is not None or payload.get("region_guide") is not None:
            raise ValueError("editor mask metadata has no mask part")
    else:
        if not isinstance(native, dict) or not isinstance(native.get("image"), dict):
            raise ValueError("editor native mask metadata is invalid")
        native["image"]["data"] = mask
    reference_metadata = payload.get("references", [])
    if not isinstance(reference_metadata, list) or len(reference_metadata) != len(references):
        raise ValueError("editor reference metadata and parts differ")
    if references and payload.get("schema_version") != "0.2":
        raise ValueError("reference-bearing editor wire requests require schema 0.2")
    for item, data in zip(reference_metadata, references, strict=True):
        if not isinstance(item, dict) or not isinstance(item.get("image"), dict):
            raise ValueError("editor reference metadata is invalid")
        item["image"]["data"] = data
    return EditRequest.model_validate(payload)


def _validate_wire_roles(
    request: EditRequest, media: dict[str, str], *, max_image_pixels: int
) -> None:
    expected_media = {
        "metadata": "application/json",
        "source": request.source.descriptor.media_type.value,
    }
    if request.native_mask is not None:
        expected_media["mask"] = request.native_mask.image.descriptor.media_type.value
    expected_media.update(
        {
            f"reference-{index}": reference.image.descriptor.media_type.value
            for index, reference in enumerate(request.references)
        }
    )
    if (
        media != expected_media
        or request.source.descriptor.role is not ImageRole.SOURCE
        or (
            request.native_mask is not None
            and (
                request.native_mask.image.descriptor.role is not ImageRole.NATIVE_MASK
                or request.native_mask.image.descriptor.media_type.value != "image/png"
            )
        )
    ):
        raise ValueError("editor multipart roles are invalid")
    if hashlib.sha256(request.source.data).hexdigest() != request.source.descriptor.sha256:
        raise ValueError("editor source digest changed")
    for image in (
        request.source,
        *(() if request.native_mask is None else (request.native_mask.image,)),
        *(reference.image for reference in request.references),
    ):
        validate_encoded_image_header(
            image.data,
            expected_sha256=image.descriptor.sha256,
            expected_width=image.descriptor.size.width,
            expected_height=image.descriptor.size.height,
            expected_media_type=image.descriptor.media_type.value,
            max_image_pixels=max_image_pixels,
        )


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate editor JSON key")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise ValueError("non-finite editor JSON value")


def _error(response_class: Any, status: int, code: str) -> Any:
    return response_class(
        status_code=status,
        content={"error": {"code": code, "message": "Editor request failed.", "retryable": False}},
    )


def _result_wire(result: EditorResult, *, max_candidate_bytes: int) -> dict[str, Any]:
    payload = result.model_dump(mode="python")
    if result.candidate is not None:
        if result.candidate.descriptor.byte_count > max_candidate_bytes:
            raise LocalEditorError(
                "resource_limited", "Editor candidate exceeds its raw byte bound."
            )
        payload["candidate"]["data"] = base64.b64encode(result.candidate.data).decode("ascii")
    return payload

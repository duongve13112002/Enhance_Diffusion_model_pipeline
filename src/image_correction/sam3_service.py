"""Managed, burst-scoped SAM 3 service with compatible micro-batching."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import math
import re
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal, Protocol

from pydantic import ValidationError
from starlette.requests import Request

from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

from .concurrency import (
    ConcurrencySnapshot,
    ConcurrentBatchScheduler,
    ServiceBusyError,
    ServiceDeadlineError,
    WorkerStartupTimeoutError,
    raise_cleanup_failures,
)
from .gpu_lease import (
    GPU_LEASE_CONFLICT_CODE,
    GPU_LEASE_CONFLICT_STATUS,
    GpuLease,
    GpuLeaseConflictError,
    LeasePeerProtocols,
    SlotGpuLeases,
    earliest_deadline,
)
from .image_headers import validate_encoded_image_header
from .resources import configured_tf32
from .sam3_adapter import Sam3AdapterError, sam3_adapter_config_from_settings
from .sam3_artifacts import verify_sam3_snapshot
from .sam3_client import validate_sam_response
from .sam3_contracts import SamProvenance, SamRequest, SamResponse, SamWorkItem
from .sam3_process import Sam3ProcessAdapter, Sam3ProcessConfig
from .sam3_worker_protocol import WorkerResidencyReport, failure_diagnostic
from .service_cold_start import LoadReading, combine_loads
from .service_drain import DrainHooks, counters_released
from .service_signal_front import (
    SignalContext,
    SignalCounters,
    close_service,
    with_signal_front,
)

logger = logging.getLogger(__name__)

# Protocol-bound: the lease label this service publishes and waits under.
SAM3_LEASE_LABEL: Literal["sam3"] = "sam3"
# Protocol-bound: how long the warm monitor waits before it retries an eviction that was
# deferred because a finishing batch still owns the slot (an internal hand-off window).
_EVICT_RETRY_SECONDS = 0.05
_MULTIPART_BOUNDARY = re.compile(rb"[0-9A-Za-z'()+_,./:=?-]{1,70}")
_MAX_MULTIPART_HEADERS = 2
_MAX_MULTIPART_HEADER_BYTES = 1_024
_MAX_METADATA_BYTES = 1_048_576


class _MultipartRequestError(ValueError):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class _RequestAdmission:
    """Non-blocking end-to-end ASGI request admission with observable capacity."""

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


class Sam3BatchAdapter(Protocol):
    """One worker-owned adapter used by the managed service."""

    def process_batch(self, work_items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]: ...

    def unload(self) -> None: ...


class _AdapterCleanup:
    """Retained operation with completion evidence from its own finally."""

    def __init__(self, operation: Callable[[], None]) -> None:
        self.done = threading.Event()
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, args=(operation,), daemon=False)

    def _run(self, operation: Callable[[], None]) -> None:
        try:
            operation()
        except BaseException as error:
            self.error = error
        finally:
            self.done.set()


@dataclass(frozen=True, slots=True)
class Sam3WarmPolicy:
    """Validated warm-pool choice of one service (R3 POLICY (b), decision 320).

    A worker stays resident for ``idle_grace_seconds`` after its queue drains, but only
    while its own memory report fits every budget here, its GPU peers speak the lease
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
            raise ValueError("SAM 3 warm-pool integer budgets must be positive")
        if not all(
            type(value) is str and value for value in (self.approval_decision, self.profile_label)
        ):
            raise ValueError("SAM 3 warm-pool approval must name its decision and profile")
        if self.vram_budget_bytes is not None and (
            type(self.vram_budget_bytes) is not int or self.vram_budget_bytes < 1
        ):
            raise ValueError("SAM 3 warm-pool VRAM budget must be positive")
        for name in ("idle_grace_seconds", "contention_poll_seconds"):
            value = getattr(self, name)
            if value is None and name == "contention_poll_seconds":
                continue
            if type(value) is not float or not math.isfinite(value) or value <= 0:
                raise ValueError(f"SAM 3 warm-pool {name} must be positive and finite")
        if self.shared_gpu_residency not in ("refuse", "allow"):
            raise ValueError("SAM 3 warm-pool shared GPU residency is invalid")
        if (self.shared_gpu_residency == "allow") != (self.contention_poll_seconds is not None):
            raise ValueError("SAM 3 warm-pool contention poll applies exactly to allow")
        if self.cpu_threads_budget < self.worker_cpu_threads:
            raise ValueError("SAM 3 warm-pool CPU budget is below one worker")


@dataclass(slots=True)
class _WarmSlot:
    """One idle resident worker: valid only while it is the slot's current entry."""

    generation: int
    deadline: float
    report: WorkerResidencyReport


@dataclass(frozen=True, slots=True)
class Sam3ServiceConfig:
    """Finite admission, batch and payload limits for one service instance."""

    max_image_bytes: int
    max_request_body_bytes: int
    max_queries_per_request: int
    max_query_bytes: int
    max_queue_size: int
    max_batch_size: int
    max_concurrent_requests: int
    batch_window_seconds: float
    request_deadline_seconds: float
    # Spawn-to-ready budget of one transient worker; callers get startup plus inference.
    worker_startup_timeout_seconds: float
    # Required (profile values, decision 315): no source default for a pixel cap or a deadline.
    max_image_pixels: int
    shutdown_timeout_seconds: float
    worker_count: int = 1
    warm: Sam3WarmPolicy | None = None

    def __post_init__(self) -> None:
        integer_values = (
            self.max_image_bytes,
            self.max_request_body_bytes,
            self.max_queries_per_request,
            self.max_query_bytes,
            self.max_queue_size,
            self.max_batch_size,
            self.max_concurrent_requests,
            self.max_image_pixels,
            self.worker_count,
        )
        if any(type(value) is not int or value < 1 for value in integer_values):
            raise ValueError("SAM 3 service integer limits must be positive")
        if self.max_request_body_bytes < self.max_image_bytes:
            raise ValueError("SAM 3 request-body budget is smaller than its image budget")
        if self.max_batch_size > self.max_queue_size:
            raise ValueError("SAM 3 batch size exceeds queue capacity")
        if self.max_batch_size > self.max_concurrent_requests:
            raise ValueError("SAM 3 batch size exceeds concurrent admission")
        if self.worker_count > self.max_concurrent_requests:
            raise ValueError("SAM 3 worker count exceeds concurrent admission")
        if not math.isfinite(self.batch_window_seconds) or self.batch_window_seconds < 0:
            raise ValueError("SAM 3 batch window must be finite and not negative")
        if not math.isfinite(self.request_deadline_seconds) or self.request_deadline_seconds <= 0:
            raise ValueError("SAM 3 request deadline must be finite and positive")
        if (
            isinstance(self.worker_startup_timeout_seconds, bool)
            or not isinstance(self.worker_startup_timeout_seconds, (int, float))
            or not math.isfinite(self.worker_startup_timeout_seconds)
            or not self.worker_startup_timeout_seconds > 0
        ):
            raise ValueError("SAM 3 worker startup timeout must be finite and positive")
        if not math.isfinite(self.shutdown_timeout_seconds) or self.shutdown_timeout_seconds <= 0:
            raise ValueError("SAM 3 shutdown timeout is invalid")
        if self.warm is not None:
            if not isinstance(self.warm, Sam3WarmPolicy):
                raise ValueError("SAM 3 warm policy is invalid")
            if self.warm.max_resident_workers > self.worker_count:
                raise ValueError("SAM 3 warm pool exceeds the configured workers")

    @property
    def end_to_end_deadline_seconds(self) -> float:
        """Return the longest caller budget: one worker startup plus inference."""

        return self.request_deadline_seconds + self.worker_startup_timeout_seconds


class Sam3ManagedService:
    """Admit concurrent requests and unload every worker when its burst drains."""

    def __init__(
        self,
        config: Sam3ServiceConfig,
        adapter_factory: Callable[[int], Sam3BatchAdapter],
        *,
        provenance: SamProvenance | None = None,
        counts_worker_loads: bool = False,
    ) -> None:
        self.config = config
        self.provenance = provenance
        self._adapter_factory = adapter_factory
        # Set only by the settings factory, whose adapters are all process-backed and count
        # their own worker starts; an injected factory stays unmeasured.
        self._counts_worker_loads = counts_worker_loads
        self._lifecycle_lock = threading.RLock()
        self._admission = threading.BoundedSemaphore(config.max_concurrent_requests)
        self._adapters: dict[int, Sam3BatchAdapter] = {}
        self._adapter_dirty: set[int] = set()
        self._adapter_cleanup: dict[tuple[str, int], _AdapterCleanup] = {}
        self._slot_cleanup_locks = [threading.Lock() for _ in range(config.worker_count)]
        self._available_slots = list(range(config.worker_count))
        self._gpu_leases: SlotGpuLeases | None = None
        self._slot_leases: dict[int, GpuLease] = {}
        self._active_callbacks = 0
        self._closed = False
        self._unhealthy = False
        self._warm_policy = config.warm
        self._warm: dict[int, _WarmSlot] = {}
        self._evicting: dict[int, WorkerResidencyReport] = {}
        self._warm_generation = 0
        self._warm_refusals: dict[str, int] = {}
        self._warm_evictions: dict[str, int] = {}
        self._monitor: threading.Thread | None = None
        self._monitor_stop = False
        self._monitor_wake = threading.Event()
        self._scheduler = ConcurrentBatchScheduler[SamWorkItem, SamResponse, str](
            self._process_batch,
            max_queue_size=config.max_queue_size,
            max_batch_size=config.max_batch_size,
            batch_window_seconds=config.batch_window_seconds,
            worker_count=config.worker_count,
        )

    def segment(
        self,
        work_item: SamWorkItem,
        *,
        timeout_seconds: float | None = None,
    ) -> SamResponse:
        """Validate finite payload limits, submit one request and await its own result."""

        self._validate_work_item(work_item)
        with self._lifecycle_lock:
            if self._closed or self._unhealthy:
                raise ServiceBusyError("SAM 3 service is closed")
        if not self._admission.acquire(blocking=False):
            raise ServiceBusyError("SAM 3 concurrent request limit is exhausted")
        try:
            requested_timeout = self.config.end_to_end_deadline_seconds
            if timeout_seconds is not None:
                if (
                    isinstance(timeout_seconds, bool)
                    or not isinstance(timeout_seconds, (int, float))
                    or not 0 < timeout_seconds <= requested_timeout
                ):
                    raise ValueError("SAM 3 remaining request timeout is invalid")
                requested_timeout = float(timeout_seconds)
            timeout = min(work_item.request.timeout_seconds, requested_timeout)
            return self._scheduler.submit(
                replace(work_item, deadline_monotonic=time.monotonic() + timeout),
                key="sam3-transformers-v0.1",
                timeout_seconds=timeout,
            )
        finally:
            self._admission.release()

    def snapshot(self) -> ConcurrencySnapshot:
        """Return the shared scheduler's non-sensitive concurrency evidence."""

        return self._scheduler.snapshot()

    def lifecycle_snapshot(self) -> dict[str, Any]:
        """Separate scheduler liveness from actual owned compute process teardown."""

        with self._lifecycle_lock:
            workers = [
                asdict(adapter.snapshot())
                for adapter in self._adapters.values()
                if isinstance(adapter, Sam3ProcessAdapter)
            ]
            process_backed = bool(workers)
            return {
                "ownership": "project_managed",
                "process_backed": process_backed,
                # A scheduler that could not start a worker refuses work until restart.
                "healthy": not self._unhealthy
                and not self._scheduler.restart_required
                and all(worker["healthy"] for worker in workers),
                "cleanup_verified": process_backed
                and all(
                    worker["cleanup_verified"]
                    and worker["compute_child_reaped"]
                    and worker["compute_child_exited"]
                    and worker["generations_reaped"] == worker["generation"]
                    and not worker["compute_child_alive"]
                    and not worker["io_worker_alive"]
                    for worker in workers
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

    def _owned_process_ids(self) -> tuple[int, ...]:
        """Internal live-evidence sampler access; never included in service-info."""

        with self._lifecycle_lock:
            return tuple(
                sorted(
                    {
                        pid
                        for adapter in self._adapters.values()
                        if isinstance(adapter, Sam3ProcessAdapter)
                        for pid in adapter._owned_process_ids()
                    }
                )
            )

    @property
    def closed(self) -> bool:
        """Return whether the service permanently stopped accepting requests."""

        with self._lifecycle_lock:
            return self._closed

    @property
    def model_resident(self) -> bool:
        """Return whether any worker currently owns a lazy-loaded adapter."""

        with self._lifecycle_lock:
            return any(
                getattr(adapter, "loaded", False) is True for adapter in self._adapters.values()
            )

    def load_reading(self) -> LoadReading | None:
        """The workers' own start count and timing for the cold-start record (S6).

        Adapters are created lazily inside the first request. A service built with
        ``counts_worker_loads`` therefore reports one part per configured slot, ``(0, None)``
        while the slot has no adapter, so the first cold period opens at the first admission and
        the scope label does not change when the adapter appears. Otherwise ``None`` when no
        adapter is a process-backed worker: an injected in-process adapter does not count its
        loads, so its cold start stays unmeasured.
        """

        with self._lifecycle_lock:
            if self._counts_worker_loads:
                slots: list[Sam3ProcessAdapter | None] = []
                for slot in range(self.config.worker_count):
                    adapter = self._adapters.get(slot)
                    slots.append(adapter if isinstance(adapter, Sam3ProcessAdapter) else None)
            else:
                slots = [
                    adapter
                    for adapter in self._adapters.values()
                    if isinstance(adapter, Sam3ProcessAdapter)
                ]
        return combine_loads(
            (
                (0, None)
                if adapter is None
                else (adapter.startups_total, adapter.snapshot().last_startup_seconds)
                for adapter in slots
            ),
            scope="worker_spawn_to_ready",
        )

    def close(self, *, timeout_seconds: float | None = None) -> None:
        """Attempt every teardown phase before reporting aggregate cleanup failure."""

        effective_timeout = (
            self.config.shutdown_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        if (
            isinstance(effective_timeout, bool)
            or not isinstance(effective_timeout, (int, float))
            or not math.isfinite(effective_timeout)
            or effective_timeout < 0
        ):
            raise ValueError("close timeout must be finite and non-negative")
        deadline = time.monotonic() + effective_timeout

        with self._lifecycle_lock:
            self._closed = True
            self._monitor_stop = True
            adapters = tuple(self._adapters.items())
        errors: list[BaseException] = []
        errors.extend(self._stop_monitor(deadline))
        operations = []
        for slot, adapter in adapters:

            def close_owned(adapter: Sam3BatchAdapter = adapter, slot: int = slot) -> None:
                with self._slot_cleanup_locks[slot]:
                    close_method = getattr(adapter, "close", None)
                    if callable(close_method):
                        close_method()

            operations.append((slot, close_owned))
        errors.extend(self._cleanup_operations("close", operations, deadline))
        try:
            self._unload_all(deadline=deadline)
        except BaseException as error:
            errors.append(error)
        try:
            self._scheduler.close(timeout_seconds=max(0.0, deadline - time.monotonic()))
        except BaseException as error:
            errors.append(error)
        try:
            self._unload_all(deadline=deadline)
        except BaseException as error:
            errors.append(error)
        with self._lifecycle_lock:
            self._warm.clear()
        try:
            scheduler = self.snapshot()
            if scheduler.active_batches or scheduler.queue_depth or scheduler.worker_count:
                errors.append(RuntimeError("SAM 3 scheduler cleanup is unverified"))
        except BaseException as error:
            errors.append(error)
        verifications = []
        for slot, adapter in adapters:
            if not isinstance(adapter, Sam3ProcessAdapter):
                continue

            def verify(adapter: Sam3ProcessAdapter = adapter) -> None:
                snapshot = adapter.snapshot()
                if (
                    snapshot.compute_child_alive
                    or snapshot.io_worker_alive
                    or not snapshot.cleanup_verified
                ):
                    raise RuntimeError("SAM 3 process cleanup is unverified")

            verifications.append((slot, verify))
        errors.extend(self._cleanup_operations("verify", verifications, deadline))
        if errors:
            with self._lifecycle_lock:
                self._unhealthy = True
            raise_cleanup_failures(
                errors, RuntimeError("SAM 3 service cleanup encountered one or more failures")
            )

    def _validate_work_item(self, work_item: SamWorkItem) -> None:
        if not isinstance(work_item.image_bytes, bytes):
            raise ValueError("SAM 3 image payload must be immutable bytes")
        if not 0 < len(work_item.image_bytes) <= self.config.max_image_bytes:
            raise ValueError("SAM 3 image payload exceeds its configured bound")
        if hashlib.sha256(work_item.image_bytes).hexdigest() != work_item.request.image_sha256:
            raise ValueError("SAM 3 image digest does not match request metadata")
        if (
            work_item.request.image_width * work_item.request.image_height
            > self.config.max_image_pixels
        ):
            raise ValueError("SAM 3 image pixel count exceeds its configured bound")
        if len(work_item.request.queries) > self.config.max_queries_per_request:
            raise ValueError("SAM 3 request contains too many queries")
        for query in work_item.request.queries:
            if (
                query.text is not None
                and len(query.text.encode("utf-8")) > self.config.max_query_bytes
            ):
                raise ValueError("SAM 3 query text exceeds its configured bound")
        metadata = json.dumps(
            work_item.request.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        if len(metadata) + len(work_item.image_bytes) > self.config.max_request_body_bytes:
            raise ValueError("SAM 3 request body exceeds its configured bound")

    def attach_gpu_leases(self, leases: SlotGpuLeases) -> None:
        """Coordinate each worker slot's GPU with other services on this host."""

        with self._lifecycle_lock:
            if self._gpu_leases is not None:
                raise RuntimeError("SAM 3 GPU leases are already attached")
            self._gpu_leases = leases

    def gpu_lease_snapshot(self) -> dict[str, Any] | None:
        """Return the non-sensitive host-lease state, or ``None`` without sharing."""

        with self._lifecycle_lock:
            leases = self._gpu_leases
        return None if leases is None else leases.snapshot()

    def _acquire_slot_lease(self, slot: int, work_items: tuple[SamWorkItem, ...]) -> None:
        leases = self._gpu_leases
        if leases is None:
            return
        with self._lifecycle_lock:
            if slot in self._slot_leases:
                # A warm worker kept its GPU lease while idle.
                return
        try:
            lease = leases.acquire(
                slot, deadline=earliest_deadline(item.deadline_monotonic for item in work_items)
            )
        except BaseException:
            with self._lifecycle_lock:
                self._available_slots.append(slot)
            raise
        with self._lifecycle_lock:
            self._slot_leases[slot] = lease

    def _process_batch(self, work_items: tuple[SamWorkItem, ...]) -> tuple[SamResponse, ...]:
        with self._lifecycle_lock:
            if self._closed or self._unhealthy:
                raise ServiceBusyError("SAM 3 service is unavailable")
            if not self._available_slots:
                raise RuntimeError("SAM 3 worker has no configured adapter slot")
            # A warm slot is reused first; taking it invalidates its idle deadline.
            slot = next((s for s in self._available_slots if s in self._warm), None)
            if slot is None:
                slot = self._available_slots[0]
            self._available_slots.remove(slot)
            self._warm.pop(slot, None)
        # Wait for the host GPU lease outside the lifecycle lock; the wait is bounded
        # by the configured lease timeout and the batch deadline.
        self._acquire_slot_lease(slot, work_items)
        with self._lifecycle_lock:
            adapter = self._adapters.get(slot)
            if adapter is None:
                try:
                    adapter = self._adapter_factory(slot)
                except BaseException:
                    lease = self._slot_leases.pop(slot, None)
                    self._available_slots.append(slot)
                    if lease is not None:
                        lease.release()
                    raise
                self._adapters[slot] = adapter
            self._adapter_dirty.add(slot)
            self._active_callbacks += 1
        completed = False
        try:
            responses = tuple(adapter.process_batch(work_items))
            if len(responses) != len(work_items):
                raise RuntimeError("SAM 3 adapter returned the wrong response count")
            for item, response in zip(work_items, responses, strict=True):
                validate_sam_response(response, item.request)
            completed = True
            return responses
        finally:
            try:
                # Only a fully validated batch may leave its worker resident; an error,
                # timeout or cancellation unloads immediately.
                if not (completed and self._arm_warm(slot, adapter)):
                    self._release_adapter(slot)
            except BaseException:
                with self._lifecycle_lock:
                    self._unhealthy = True
                raise
            finally:
                with self._lifecycle_lock:
                    self._active_callbacks -= 1
                    if not self._unhealthy:
                        self._available_slots.append(slot)

    def _count(self, counters: dict[str, int], name: str) -> None:
        with self._lifecycle_lock:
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
        """Return why the idle worker must not stay resident, or ``None`` when it may."""

        policy = self._warm_policy
        assert policy is not None
        if not release_proof:
            # Only the exit of a worker process proves that its memory was released.
            return "warm_refused_release_proof"
        if report is None:
            return "warm_refused_budget"
        with self._lifecycle_lock:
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

    def _arm_warm(self, slot: int, adapter: Sam3BatchAdapter) -> bool:
        """Keep one drained worker resident; return whether it stays (else it unloads)."""

        if self._warm_policy is None:
            return False
        report: WorkerResidencyReport | None = None
        report_of = getattr(adapter, "residency_report", None)
        release_proof = getattr(
            adapter, "releases_memory_by_process_exit", False
        ) is True and callable(report_of)
        try:
            if release_proof:
                candidate = report_of()  # type: ignore[misc]
                report = candidate if isinstance(candidate, WorkerResidencyReport) else None
            reason = self._warm_refusal(slot, report, release_proof=release_proof)
        except Exception:
            reason = "warm_refused_budget"
        if reason is None:
            with self._lifecycle_lock:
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
            target=self._monitor_loop, name="sam3-warm-monitor", daemon=True
        )
        self._monitor.start()

    def _stop_monitor(self, deadline: float) -> list[BaseException]:
        self._monitor_wake.set()
        monitor = self._monitor
        if monitor is None or monitor is threading.current_thread():
            return []
        monitor.join(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
        if monitor.is_alive():
            return [RuntimeError("SAM 3 warm-pool monitor did not stop")]
        return []

    def _monitor_loop(self) -> None:
        policy = self._warm_policy
        assert policy is not None
        try:
            while True:
                with self._lifecycle_lock:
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
        """Unload one idle warm worker; ``False`` when a finishing batch still owns the slot."""

        with self._lifecycle_lock:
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
            self._release_adapter(slot)
        except BaseException:
            with self._lifecycle_lock:
                self._unhealthy = True
            raise
        with self._lifecycle_lock:
            # An unhealthy service never re-offers a slot: unloading it here is the only
            # release of the worker and of the GPU lease it held.
            self._evicting.pop(slot, None)
            key = "stranded" if stranded else reason
            self._warm_evictions[key] = self._warm_evictions.get(key, 0) + 1
            if not self._unhealthy:
                self._available_slots.append(slot)
        return True

    def _monitor_failed(self) -> None:
        """A monitor that stops cannot guarantee an idle unload: unhealthy and unload all."""

        with self._lifecycle_lock:
            self._unhealthy = True
            self._warm.clear()
        with suppress(BaseException):
            self._unload_all()

    def _cleanup_operations(
        self,
        phase: str,
        operations: Sequence[tuple[int, Callable[[], None]]],
        deadline: float,
    ) -> list[BaseException]:
        # One bucket per owner, reserved before any fallible step, so every failure of
        # an owner (construction, start, wait, operation, join) is flattened in owner
        # order and the first owner's interrupt wins whichever phase observed it.
        buckets: list[list[BaseException]] = [[] for _ in operations]
        attempts: list[tuple[list[BaseException], tuple[str, int], _AdapterCleanup]] = []
        # Start every independent owner before waiting for any bounded completion.
        for bucket, (slot, operation) in zip(buckets, operations, strict=True):
            key = (phase, slot)
            try:
                with self._lifecycle_lock:
                    attempt = self._adapter_cleanup.get(key)
                    if attempt is None:
                        attempt = _AdapterCleanup(operation)
                        self._adapter_cleanup[key] = attempt
                        try:
                            attempt.thread.start()
                        except BaseException as error:
                            # A start() failure of any type keeps the record: a missing
                            # ident does not prove that no native thread was launched.
                            # Only the operation's own completion signal releases it.
                            bucket.append(error)
                attempts.append((bucket, key, attempt))
            except BaseException as error:
                bucket.append(error)
        for bucket, key, attempt in attempts:
            try:
                attempt.done.wait(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
            except BaseException as error:
                bucket.append(error)
            # Even an interrupted wait cannot hide a failure already produced by
            # completed work. Unknown work stays retained for a later close.
            if not attempt.done.is_set():
                bucket.append(RuntimeError("SAM 3 adapter cleanup is unverified"))
                continue
            if attempt.error is not None:
                bucket.append(attempt.error)
            try:
                attempt.thread.join(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
            except BaseException as error:
                bucket.append(error)
            finally:
                with self._lifecycle_lock:
                    # Remove only the record this call consumed; a newer operation
                    # admitted for the same key after another consumer removed this
                    # one stays retained.
                    if self._adapter_cleanup.get(key) is attempt:
                        del self._adapter_cleanup[key]
        return [error for bucket in buckets for error in bucket]

    def _unload_all(self, *, deadline: float | None = None) -> None:
        if deadline is None:
            deadline = time.monotonic() + self.config.shutdown_timeout_seconds
        with self._lifecycle_lock:
            slots = tuple(
                self._adapter_dirty
                | {slot for phase, slot in self._adapter_cleanup if phase == "unload"}
            )
        operations = []
        for slot in slots:

            def release(slot: int = slot) -> None:
                self._release_adapter(slot)

            operations.append((slot, release))
        errors = self._cleanup_operations("unload", operations, deadline)
        if errors:
            with self._lifecycle_lock:
                self._unhealthy = True
            raise_cleanup_failures(errors, RuntimeError("SAM 3 adapter cleanup failed"))

    def _release_adapter(self, slot: int) -> None:
        # The slot's GPU lease is released only after a successful unload; a failed
        # unload keeps it held (fail closed) until a later unload or process exit.
        with self._slot_cleanup_locks[slot]:
            with self._lifecycle_lock:
                dirty = slot in self._adapter_dirty
                adapter = self._adapters.get(slot)
                lease = self._slot_leases.get(slot)
            if dirty:
                assert adapter is not None
                adapter.unload()
            if lease is not None:
                lease.release()
            with self._lifecycle_lock:
                self._adapter_dirty.discard(slot)
                # Drop only the lease this release returned, never a newer owner's.
                if lease is not None and self._slot_leases.get(slot) is lease:
                    del self._slot_leases[slot]


def sam3_service_config_from_settings(resolved: object) -> Sam3ServiceConfig:
    """Build a managed service configuration from validated settings."""

    settings = resolved.settings.segmentation  # type: ignore[attr-defined]
    if settings is None or settings.deployment_mode != "managed_local":
        raise ValueError("external SAM 3 deployment has no managed service")
    assert settings.max_gpu_workers is not None
    assert settings.max_cpu_workers is not None
    assert settings.worker_shutdown_seconds is not None
    assert settings.worker_kill_seconds is not None
    assert settings.worker_startup_timeout_seconds is not None
    worker_count = (
        settings.max_gpu_workers if settings.device == "cuda" else settings.max_cpu_workers
    )
    return Sam3ServiceConfig(
        max_image_bytes=settings.max_image_bytes,
        max_request_body_bytes=settings.max_request_body_bytes,
        max_queries_per_request=settings.max_queries_per_request,
        max_query_bytes=settings.max_query_bytes,
        max_queue_size=settings.max_queue_depth,
        max_batch_size=settings.max_batch_size,
        max_concurrent_requests=settings.max_concurrent_requests,
        batch_window_seconds=milliseconds_to_seconds(settings.batch_window_milliseconds),
        request_deadline_seconds=settings.request_deadline_seconds,
        worker_startup_timeout_seconds=settings.worker_startup_timeout_seconds,
        max_image_pixels=settings.max_image_pixels,
        worker_count=worker_count,
        shutdown_timeout_seconds=(settings.worker_shutdown_seconds + settings.worker_kill_seconds),
        warm=_warm_policy_from_settings(resolved, settings),
    )


def _warm_policy_from_settings(resolved: object, settings: Any) -> Sam3WarmPolicy | None:
    """Build the warm-pool policy; ``None`` keeps the unload-when-idle choice."""

    pool = settings.warm_pool
    if settings.resource_residency != "warm_pool" or pool is None:
        return None
    peers = _peer_lease_protocols(resolved, settings)
    return Sam3WarmPolicy(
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


def _peer_lease_protocols(resolved: object, settings: Any) -> LeasePeerProtocols | None:
    """Return peer declaration requirements from the declared host service set."""

    from .host_service_set import lease_participant_label, peer_lease_protocols

    root = resolved.project_paths.root  # type: ignore[attr-defined]
    return peer_lease_protocols(
        root,
        settings.gpu_sharing,
        own_label=lease_participant_label(root, getattr(resolved, "config_path", None), "sam3"),
        gpu_ids=settings.gpu_ids,
    )


def sam3_service_from_settings(resolved: object) -> Sam3ManagedService:
    """Create a managed service whose adapters bind one configured device each."""

    verified_snapshot = verify_sam3_snapshot(resolved)  # type: ignore[arg-type]
    config = sam3_service_config_from_settings(resolved)
    settings = resolved.settings.segmentation  # type: ignore[attr-defined]
    return Sam3ManagedService(
        config,
        lambda worker_index: Sam3ProcessAdapter(
            Sam3ProcessConfig(
                project_root=resolved.project_paths.root,  # type: ignore[attr-defined]
                adapter=replace(
                    sam3_adapter_config_from_settings(resolved, worker_index=worker_index),
                    snapshot_path=verified_snapshot,
                ),
                max_image_bytes=settings.max_image_bytes,
                max_frame_bytes=settings.worker_max_frame_bytes,
                max_response_bytes=settings.worker_max_response_bytes,
                startup_timeout_seconds=settings.worker_startup_timeout_seconds,
                request_timeout_seconds=settings.request_deadline_seconds,
                shutdown_seconds=settings.worker_shutdown_seconds,
                kill_seconds=settings.worker_kill_seconds,
                cpu_threads=settings.worker_cpu_threads,
                persistent=config.warm is not None,
            )
        ),
        provenance=SamProvenance(
            model_revision=settings.artifact_revision,
            transformers_version="5.17.0",
            device=settings.device,
            dtype=settings.dtype,
            tf32=configured_tf32(settings.allow_tf32),
        ),
        counts_worker_loads=True,
    )


class _Sam3Signals:
    """The SAM 3 service's counters for ``service-signals/1`` (every unit is one request)."""

    def __init__(self, service: Sam3ManagedService, admission: _RequestAdmission) -> None:
        self._service = service
        self._admission = admission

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
        return SignalCounters(
            state=state,
            requests_limit=config.max_concurrent_requests,
            requests_active=self._admission.active,
            queue_limit=config.max_queue_size,
            queue_depth=snapshot.queue_depth,
            slots_total=config.worker_count,
            slots_busy=snapshot.active_batches,
            loaded=service.model_resident,
            unit="requests",
            load=service.load_reading(),
        )


def create_sam3_app(
    service: Sam3ManagedService,
    *,
    provenance: SamProvenance | None = None,
    authorization_value: str | None = None,
    signals: SignalContext | None = None,
) -> Any:
    """Expose one managed service through the versioned provider-neutral ASGI contract.

    ``signals`` is the ``service-signals/1`` seam: the managed listener always passes it from
    the profile; only unit tests of the segmentation wire alone omit it.
    """

    from fastapi import FastAPI, HTTPException
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool
    from starlette.exceptions import HTTPException as StarletteHTTPException

    identity = provenance or service.provenance
    if identity is None:
        raise ValueError("SAM 3 ASGI service requires explicit provenance")
    if authorization_value is not None and (
        not authorization_value
        or len(authorization_value) > 8_192
        or any(character in authorization_value for character in "\r\n\x00")
    ):
        raise ValueError("SAM 3 ASGI authorization value is invalid")
    expected = None if authorization_value is None else authorization_value.encode("utf-8")

    def key_matches(scope: Any) -> bool:
        # QA P3-1: compare raw header bytes; ``compare_digest`` rejects non-ASCII str
        # with a TypeError, which would surface as a 500 instead of a 401.
        values = [value for name, value in scope.get("headers", ()) if name == b"authorization"]
        return expected is None or (len(values) == 1 and hmac.compare_digest(values[0], expected))

    def authorize(request: Request) -> None:
        if not key_matches(request.scope):
            raise HTTPException(
                status_code=401,
                detail={"code": "unauthorized", "message": "Authorization failed."},
            )

    requests: set[asyncio.Future[None]] = set()

    async def close() -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + service.config.shutdown_timeout_seconds
        await run_in_threadpool(service.close)
        if requests:
            _, pending = await asyncio.wait(
                tuple(requests), timeout=max(0.0, deadline - loop.time())
            )
            if pending:
                raise RuntimeError("SAM request cleanup is unverified")

    @asynccontextmanager
    async def lifespan(_: Any) -> Any:
        try:
            yield
        finally:
            await close_service(front, close)

    # QA P3-2: no generated documentation routes on a service listener.
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    request_admission = _RequestAdmission(service.config.max_concurrent_requests)
    source = _Sam3Signals(service, request_admission)
    front = None if signals is None else signals.front("sam3-segmentation", source)

    def released() -> bool:
        # The generic release plus, for worker processes, their verified teardown.
        lifecycle = service.lifecycle_snapshot()
        return counters_released(source.counters()) and (
            not lifecycle["process_backed"] or lifecycle["cleanup_verified"] is True
        )

    if front is not None:
        with_signal_front(
            app,
            front,
            drain=DrainHooks(close=close, release_proof=released, authorized=key_matches),
            authorize=authorize,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Any, __: Any) -> Any:
        return _wire_error(JSONResponse, 422, "invalid_request", "SAM 3 request is invalid.")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Any, error: Any) -> Any:
        if error.status_code == 401:
            return _wire_error(JSONResponse, 401, "unauthorized", "Authorization failed.")
        return _wire_error(JSONResponse, error.status_code, "request_failed", "Request failed.")

    @app.exception_handler(Exception)
    async def unexpected_error(_: Any, error: Exception) -> Any:
        _log_runtime_failure("runtime_failed", error)
        return _wire_error(JSONResponse, 500, "runtime_failed", "SAM 3 runtime failed.")

    @app.get("/health", response_model=None)
    async def health() -> dict[str, str] | JSONResponse:
        reason = None if front is None else front.health_failure()
        if reason is not None:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unhealthy",
                    "service": "sam3-segmentation",
                    "protocol_version": "0.1",
                    "reason": reason,
                },
            )
        return {"status": "alive", "service": "sam3-segmentation", "protocol_version": "0.1"}

    @app.get("/v1/service-info")
    async def service_info(request: Request) -> dict[str, Any]:
        authorize(request)
        snapshot = service.snapshot()
        signals_block = {} if front is None else {"signals": front.info_block()}
        return {
            **signals_block,
            "schema_version": "0.1",
            "service": "sam3-segmentation",
            "status": "closed" if service.closed else "configured",
            "model_resident": service.model_resident,
            "lifecycle": service.lifecycle_snapshot(),
            "protocol": {
                "request": "multipart:metadata+image",
                "response": "application/json:SamResponse",
                "segment_endpoint": "/v1/segment",
            },
            "provenance": identity.model_dump(mode="json"),
            "capacity": {
                "max_image_bytes": service.config.max_image_bytes,
                "max_image_pixels": service.config.max_image_pixels,
                "max_request_body_bytes": service.config.max_request_body_bytes,
                "max_queries_per_request": service.config.max_queries_per_request,
                "max_queue_size": service.config.max_queue_size,
                "max_batch_size": service.config.max_batch_size,
                "max_concurrent_requests": service.config.max_concurrent_requests,
                "request_deadline_seconds": service.config.request_deadline_seconds,
                "worker_startup_timeout_seconds": service.config.worker_startup_timeout_seconds,
                "active_endpoint_requests": request_admission.active,
                "worker_count": service.config.worker_count,
            },
            "concurrency": asdict(snapshot),
            "gpu_lease": service.gpu_lease_snapshot(),
        }

    @app.post("/v1/segment")
    async def segment(request: Request) -> Any:
        started_at = time.monotonic()
        endpoint_deadline = started_at + service.config.end_to_end_deadline_seconds
        authorize(request)
        if not request_admission.acquire():
            return _wire_error(JSONResponse, 429, "overloaded", "SAM 3 service is busy.")
        finished = asyncio.get_running_loop().create_future()
        requests.add(finished)
        worker: asyncio.Task[Any] | None = None

        async def offload[**P, T](function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
            nonlocal worker
            task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
            worker = task
            return await asyncio.shield(task)

        def release_slot(completed: asyncio.Task[Any] | None) -> None:
            request_admission.release()
            requests.remove(finished)
            finished.set_result(None)
            if completed is not None and not completed.cancelled():
                completed.exception()

        try:
            async with asyncio.timeout_at(endpoint_deadline) as deadline_scope:
                metadata_bytes, image_bytes, image_content_type = await _read_multipart_request(
                    request, service.config
                )
                sam_request = _parse_request_metadata(metadata_bytes)
                request_deadline = min(
                    endpoint_deadline,
                    started_at + sam_request.timeout_seconds,
                )
                deadline_scope.reschedule(request_deadline)
                await offload(
                    _validate_wire_image,
                    sam_request,
                    image_bytes,
                    image_content_type,
                    service.config.max_image_pixels,
                )
                # On a coarse monotonic clock with a large value (Windows uptime) the
                # subtraction can exceed the endpoint budget by a rounding error, which
                # the service would refuse as invalid; the budget is the true upper bound.
                remaining = min(
                    _remaining_seconds(request_deadline),
                    service.config.end_to_end_deadline_seconds,
                )
                result = await offload(
                    service.segment,
                    SamWorkItem(request=sam_request, image_bytes=image_bytes),
                    timeout_seconds=remaining,
                )
                success_response = await offload(
                    _wire_success,
                    JSONResponse,
                    result,
                )
        except _MultipartRequestError as error:
            return _wire_error(JSONResponse, error.status_code, error.code, str(error))
        except ServiceBusyError:
            return _wire_error(JSONResponse, 429, "overloaded", "SAM 3 service is busy.")
        except GpuLeaseConflictError:
            return _wire_error(
                JSONResponse,
                GPU_LEASE_CONFLICT_STATUS,
                GPU_LEASE_CONFLICT_CODE,
                "A dedicated GPU is held by another process.",
            )
        except WorkerStartupTimeoutError:
            return _wire_error(
                JSONResponse,
                504,
                "startup_timed_out",
                "SAM 3 worker did not become ready within its startup budget.",
            )
        except ServiceDeadlineError:
            return _wire_error(
                JSONResponse, 504, "deadline_exceeded", "SAM 3 request exceeded its deadline."
            )
        except TimeoutError:
            return _wire_error(
                JSONResponse, 504, "deadline_exceeded", "SAM 3 request exceeded its deadline."
            )
        except Sam3AdapterError as error:
            statuses = {"setup_required": 503, "out_of_memory": 507}
            status = statuses.get(error.code, 500)
            code = error.code if error.code in statuses else "runtime_failed"
            _log_runtime_failure(code, error)
            return _wire_error(JSONResponse, status, code, "SAM 3 runtime failed.")
        except (ValidationError, ValueError):
            return _wire_error(JSONResponse, 422, "invalid_request", "SAM 3 request is invalid.")
        except RuntimeError as error:
            _log_runtime_failure("runtime_failed", error)
            return _wire_error(JSONResponse, 500, "runtime_failed", "SAM 3 runtime failed.")
        finally:
            if worker is not None and not worker.done():
                # A timed-out request transfers its slot to the still-running offload.
                worker.add_done_callback(release_slot)
            else:
                release_slot(worker)
        return success_response

    return app


def _remaining_seconds(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ServiceDeadlineError("SAM 3 request exceeded its end-to-end deadline")
    return remaining


def _base_content_type(value: str | None) -> str:
    return (value or "").casefold().split(";", 1)[0].strip()


async def _read_multipart_request(
    request: Request,
    config: Sam3ServiceConfig,
) -> tuple[bytes, bytes, str]:
    """Parse exactly two bounded parts in memory without file-spooling abstractions."""

    from python_multipart.exceptions import FormParserError, MultipartParseError
    from python_multipart.multipart import MultipartParser, MultipartState, parse_options_header
    from starlette.requests import ClientDisconnect

    content_types = request.headers.getlist("content-type")
    if len(content_types) != 1:
        raise _MultipartRequestError(415, "invalid_media_type", "Multipart media type is invalid.")
    content_type, options = parse_options_header(content_types[0])
    boundary = options.get(b"boundary")
    if (
        content_type != b"multipart/form-data"
        or set(options) != {b"boundary"}
        or boundary is None
        or _MULTIPART_BOUNDARY.fullmatch(boundary) is None
    ):
        raise _MultipartRequestError(415, "invalid_media_type", "Multipart media type is invalid.")

    lengths = request.headers.getlist("content-length")
    if len(lengths) > 1:
        raise _MultipartRequestError(422, "invalid_request", "Content length is invalid.")
    if lengths:
        if not lengths[0].isascii() or not lengths[0].isdigit():
            raise _MultipartRequestError(422, "invalid_request", "Content length is invalid.")
        if int(lengths[0]) > config.max_request_body_bytes:
            raise _MultipartRequestError(413, "request_too_large", "Request is too large.")

    metadata_payload = bytearray()
    image_payload = bytearray()
    header_field_chunks: list[bytes] = []
    header_value_chunks: list[bytes] = []
    headers: dict[bytes, bytes] = {}
    seen_names: set[bytes] = set()
    part_count = 0
    file_count = 0
    current_name: bytes | None = None
    image_content_type: str | None = None
    ended = False

    def on_part_begin() -> None:
        nonlocal part_count, current_name, headers
        part_count += 1
        if part_count > 2:
            raise _MultipartRequestError(422, "invalid_request", "Multipart part count is invalid.")
        current_name = None
        headers = {}

    def on_header_begin() -> None:
        header_field_chunks.clear()
        header_value_chunks.clear()

    def on_header_field(data: bytes, start: int, end: int) -> None:
        header_field_chunks.append(data[start:end])

    def on_header_value(data: bytes, start: int, end: int) -> None:
        header_value_chunks.append(data[start:end])

    def on_header_end() -> None:
        field = b"".join(header_field_chunks).lower()
        value = b"".join(header_value_chunks)
        if field not in {b"content-disposition", b"content-type"} or field in headers:
            raise _MultipartRequestError(422, "invalid_request", "Multipart headers are invalid.")
        headers[field] = value

    def on_headers_finished() -> None:
        nonlocal current_name, file_count, image_content_type
        if set(headers) != {b"content-disposition", b"content-type"}:
            raise _MultipartRequestError(422, "invalid_request", "Multipart headers are invalid.")
        disposition, parameters = parse_options_header(headers[b"content-disposition"])
        if disposition != b"form-data" or set(parameters) != {b"name", b"filename"}:
            raise _MultipartRequestError(
                422, "invalid_request", "Multipart disposition is invalid."
            )
        name = parameters[b"name"]
        filename = parameters[b"filename"]
        if name not in {b"metadata", b"image"} or name in seen_names:
            raise _MultipartRequestError(422, "invalid_request", "Multipart part name is invalid.")
        if re.fullmatch(rb"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", filename) is None:
            raise _MultipartRequestError(422, "invalid_request", "Multipart filename is invalid.")
        media_type = headers[b"content-type"].decode("ascii", errors="strict").casefold()
        if name == b"metadata" and media_type != "application/json":
            raise _MultipartRequestError(415, "invalid_media_type", "Metadata must be JSON.")
        if name == b"image" and media_type not in {"image/png", "image/jpeg", "image/webp"}:
            raise _MultipartRequestError(415, "invalid_media_type", "Image media type is invalid.")
        seen_names.add(name)
        current_name = name
        file_count += 1
        if name == b"image":
            image_content_type = media_type

    def on_part_data(data: bytes, start: int, end: int) -> None:
        if current_name is None:
            raise _MultipartRequestError(
                422, "invalid_request", "Multipart headers are incomplete."
            )
        chunk = data[start:end]
        target = metadata_payload if current_name == b"metadata" else image_payload
        limit = min(_MAX_METADATA_BYTES, config.max_request_body_bytes)
        if current_name == b"image":
            limit = config.max_image_bytes
        if len(target) + len(chunk) > limit:
            code = "Metadata" if current_name == b"metadata" else "Image"
            raise _MultipartRequestError(413, "request_too_large", f"{code} is too large.")
        target.extend(chunk)

    def on_part_end() -> None:
        if current_name == b"metadata" and not metadata_payload:
            raise _MultipartRequestError(422, "invalid_request", "Metadata is empty.")
        if current_name == b"image" and not image_payload:
            raise _MultipartRequestError(422, "invalid_request", "Image is empty.")

    def on_end() -> None:
        nonlocal ended
        ended = True

    callbacks: Any = {
        "on_part_begin": on_part_begin,
        "on_header_begin": on_header_begin,
        "on_header_field": on_header_field,
        "on_header_value": on_header_value,
        "on_header_end": on_header_end,
        "on_headers_finished": on_headers_finished,
        "on_part_data": on_part_data,
        "on_part_end": on_part_end,
        "on_end": on_end,
    }
    try:
        parser = MultipartParser(
            boundary,
            callbacks=callbacks,
            max_size=config.max_request_body_bytes,
            max_header_count=_MAX_MULTIPART_HEADERS,
            max_header_size=_MAX_MULTIPART_HEADER_BYTES,
        )
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > config.max_request_body_bytes:
                raise _MultipartRequestError(413, "request_too_large", "Request is too large.")
            if parser.write(chunk) != len(chunk):
                raise _MultipartRequestError(413, "request_too_large", "Request is too large.")
        parser.finalize()
    except _MultipartRequestError:
        raise
    except (
        ClientDisconnect,
        FormParserError,
        MultipartParseError,
        UnicodeError,
        ValueError,
    ) as error:
        raise _MultipartRequestError(
            422, "invalid_request", "Multipart request is malformed."
        ) from error
    if (
        not ended
        or parser.state != MultipartState.END
        or part_count != 2
        or file_count != 2
        or seen_names != {b"metadata", b"image"}
        or image_content_type is None
    ):
        raise _MultipartRequestError(422, "invalid_request", "Multipart request is incomplete.")
    return bytes(metadata_payload), bytes(image_payload), image_content_type


def _log_runtime_failure(code: str, error: BaseException) -> None:
    """Name a failed segment for the operator log: class and code names, never a payload."""

    worker = getattr(error, "diagnostic", None)
    logger.warning(
        "sam3_segment_failed code=%s error=%s worker=%s",
        code,
        failure_diagnostic(error),
        worker if isinstance(worker, str) else "none",
    )


def _parse_request_metadata(data: bytes) -> SamRequest:
    if not data:
        raise ValueError("SAM 3 metadata is empty")

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite JSON constant")

    def reject_duplicate(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    try:
        payload = loads_bounded(
            data.decode("utf-8"),
            parse_constant=reject_constant,
            object_pairs_hook=reject_duplicate,
            max_depth=MAX_REQUEST_JSON_DEPTH,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as error:
        raise ValueError("SAM 3 metadata is invalid") from error
    if not isinstance(payload, dict):
        raise ValueError("SAM 3 metadata must be an object")
    return SamRequest.model_validate(payload)


def _validate_wire_image(
    request: SamRequest,
    data: bytes,
    content_type: str | None,
    max_image_pixels: int,
) -> None:
    """Validate lazy container metadata without decoding pixels in the API parent."""

    media_type = _base_content_type(content_type)
    validate_encoded_image_header(
        data,
        expected_sha256=request.image_sha256,
        expected_width=request.image_width,
        expected_height=request.image_height,
        expected_media_type=media_type,
        max_image_pixels=max_image_pixels,
    )


def _wire_error(response_class: Any, status: int, code: str, message: str) -> Any:
    return response_class(
        status_code=status,
        content={"error": {"code": code, "message": message, "retryable": False}},
    )


def _wire_success(response_class: Any, result: SamResponse) -> Any:
    return response_class(content=result.model_dump(mode="json"), status_code=200)

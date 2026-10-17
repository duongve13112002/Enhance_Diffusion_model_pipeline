"""Dynamic, resolution-bucketed dispatch; compute ownership outlives client futures."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from .dino_artifacts import DinoError, dino_paths
from .dino_backend import (
    DinoBatchRefusalError,
    DinoFeatures,
    await_owned,
    effective_geometry,
    load_dino_backend,
)
from .dino_capacity import DinoCapacityError
from .dino_identity import approved_dino_identity
from .dino_settings import DinoSettings
from .gpu_lease import GpuLeaseConflictError, GpuLeaseTimeoutError
from .service_cold_start import LoadReading

logger = logging.getLogger(__name__)


class DinoBackend(Protocol):
    async def load(self) -> None: ...
    async def encode(self, images: Sequence[Any]) -> tuple[DinoFeatures, ...]: ...
    async def aclose(self) -> None: ...


DinoFactory = Callable[[DinoSettings, Path, str], Awaitable[DinoBackend]]


@dataclass(slots=True)
class _Job:
    image: Any
    key: tuple[int, int]
    future: asyncio.Future[DinoFeatures]
    deadline: float


class DinoService:
    def __init__(
        self, settings: DinoSettings, root: Path, factory: DinoFactory = load_dino_backend
    ) -> None:
        self.settings = DinoSettings.model_validate(settings.model_dump())
        self.root = root.resolve(strict=True)
        dino_paths(self.settings, self.root)
        self._factory = factory
        self._pending: deque[_Job] = deque()
        self._dispatcher: asyncio.Task[None] | None = None
        self._backends: dict[int, DinoBackend] = {}
        self._running: dict[int, asyncio.Task[None]] = {}
        self._closed = False
        self._fault: str | None = None
        self._requests = 0
        self._outstanding = 0
        self._closing: asyncio.Task[None] | None = None
        self.max_observed_batch = 0
        self.max_active_workers = 0
        self.batch_count = 0
        self.release_reports: dict[int, dict[str, Any]] = {}
        self._wake = asyncio.Event()
        self._capacity: dict[str, Any] | None = None
        self._parallel_load: asyncio.Task[None] | None = None
        self._ready_slots: set[int] = set()
        # Cold-start evidence (S6): slots this process finished loading, and the latest time on
        # the real monotonic clock (a parallel load reports the last slot to finish).
        self._loads_total = 0
        self._last_load_seconds: float | None = None

    def load_reading(self) -> LoadReading:
        return LoadReading(self._loads_total, self._last_load_seconds, "worker_load")

    @property
    def identity_sha256(self) -> str:
        return hashlib.sha256(
            json.dumps(
                self.settings.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()

    def snapshot(self) -> dict[str, Any]:
        return {
            "closed": self._closed,
            "cleanup_error_code": self._fault,
            "active_requests": self._requests,
            "pending_images": len(self._pending),
            "outstanding_images": self._outstanding,
            "resident_workers": len(self._backends),
            "active_workers": len(self._running),
            "max_observed_batch": self.max_observed_batch,
            "max_active_workers": self.max_active_workers,
            "batch_count": self.batch_count,
            "device_ids": list(self.settings.device_ids),
            "release_reports": list(self.release_reports.values()),
            "capacity": self._capacity,
            "ready_worker_count": len(self._ready_slots),
        }

    async def embed(self, images: Sequence[Any]) -> tuple[DinoFeatures, ...]:
        if self._closed or self._fault is not None:
            raise DinoError(self._fault or "service_closed")
        if (
            not isinstance(images, (tuple, list))
            or not 1 <= len(images) <= self.settings.max_images_per_request
        ):
            raise DinoError("invalid_request")
        keys = [effective_geometry(image, self.settings) for image in images]
        # No awaits between validation and admission: atomic in this event loop.
        if (
            self._requests >= self.settings.api.max_concurrent_requests
            or self._outstanding + len(images) > self.settings.max_queue_depth
        ):
            raise DinoError("service_busy")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.request_timeout_seconds
        futures = [loop.create_future() for _ in images]
        for image, key, future in zip(images, keys, futures, strict=True):
            self._pending.append(_Job(image, key, future, deadline))
        self._requests += 1
        self._outstanding += len(images)
        self._wake.set()
        if self._dispatcher is None:
            self._dispatcher = asyncio.create_task(self._dispatch())
        try:
            return tuple(
                await asyncio.wait_for(
                    asyncio.gather(*futures), timeout=self.settings.request_timeout_seconds
                )
            )
        except TimeoutError:
            raise DinoError("request_timeout") from None
        finally:
            for future in futures:
                future.cancel()
            self._requests -= 1
            self._wake.set()

    def _discard(self) -> None:
        now = asyncio.get_running_loop().time()
        kept: deque[_Job] = deque()
        for job in self._pending:
            if job.future.done() or job.deadline <= now or self._closed or self._fault is not None:
                if not job.future.done():
                    job.future.set_exception(
                        DinoError(
                            self._fault or ("service_closed" if self._closed else "request_timeout")
                        )
                    )
                self._outstanding -= 1
            else:
                kept.append(job)
        self._pending = kept

    def _take_batch(self, limit: int) -> list[_Job]:
        first = self._pending.popleft()
        batch = [first]
        kept: deque[_Job] = deque()
        for job in self._pending:
            if job.key == first.key and len(batch) < limit:
                batch.append(job)
            else:
                kept.append(job)
        self._pending = kept
        return batch

    async def _dispatch(self) -> None:
        try:
            while True:
                self._discard()
                if self._pending:
                    # A window allows independent admissions to coalesce; deadlines stay per-job.
                    await asyncio.sleep(self.settings.batch_window_seconds)
                    self._discard()
                    for slot in range(self.settings.worker_count):
                        if not self._pending:
                            break
                        if slot not in self._running:
                            available = self.settings.worker_count - len(self._running)
                            fair_share = (len(self._pending) + available - 1) // available
                            batch = self._take_batch(min(self.settings.max_batch_size, fair_share))
                            self.max_observed_batch = max(self.max_observed_batch, len(batch))
                            self.batch_count += 1
                            self._running[slot] = asyncio.create_task(self._execute(slot, batch))
                    self.max_active_workers = max(self.max_active_workers, len(self._running))
                if not self._running:
                    # Global cuBLAS cleanup runs only after every peer stops computing.
                    await self._unload()
                    self._discard()
                    if not self._pending:
                        return
                    continue
                self._wake.clear()
                wake_task = asyncio.create_task(self._wake.wait())
                try:
                    done, _ = await asyncio.wait(
                        [*self._running.values(), wake_task], return_when=asyncio.FIRST_COMPLETED
                    )
                    for slot, task in tuple(self._running.items()):
                        if task in done:
                            await task
                            del self._running[slot]
                finally:
                    wake_task.cancel()
                    await asyncio.gather(wake_task, return_exceptions=True)
        except BaseException:
            self._fault = "cleanup_failed"
            self._discard()
            # Internal cancellation cannot abandon native work or release a live lease.
            for task in self._running.values():
                await await_owned(task)
            self._running.clear()
            await self._unload()
            raise
        finally:
            self._dispatcher = None

    async def _load_slot(self, slot: int) -> None:
        began = time.monotonic()
        newly_loaded = slot not in self._ready_slots
        if slot not in self._backends:
            self._backends[slot] = await self._factory(
                self.settings, self.root, self.settings.device_ids[slot]
            )
        await self._backends[slot].load()
        self._ready_slots.add(slot)
        if newly_loaded:
            self._last_load_seconds = time.monotonic() - began
            self._loads_total += 1
        capacity = getattr(self._backends[slot], "capacity", None)
        if isinstance(capacity, dict):
            self._capacity = dict(capacity)

    async def _load_parallel_slots(self) -> None:
        # Own every peer operation through completion, including partial failure.
        results = await asyncio.gather(
            *(self._load_slot(slot) for slot in range(self.settings.worker_count)),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result

    async def _execute(self, slot: int, batch: list[_Job]) -> None:
        try:
            if self.settings.max_batch_size == 1:
                # A temporarily busy peer cannot silently turn batch1 into one
                # serial GPU. All selected workers must own loaded models first.
                if self._parallel_load is None:
                    self._parallel_load = asyncio.create_task(self._load_parallel_slots())
                await await_owned(self._parallel_load)
            else:
                await self._load_slot(slot)
            now = asyncio.get_running_loop().time()
            eligible = [job for job in batch if not job.future.done() and job.deadline > now]
            if not eligible:
                return
            result = await self._backends[slot].encode(tuple(job.image for job in eligible))
            if len(result) != len(eligible):
                raise DinoError("backend_contract_failed")
            identity = approved_dino_identity(self.settings.family, self.settings.model_variant)
            for job, features in zip(eligible, result, strict=True):
                expected_grid = job.key[0] // identity.patch_size, job.key[1] // identity.patch_size
                if (
                    features.grid != expected_grid
                    or features.pooled.shape != (self.settings.dimensions,)
                    or features.patches.shape
                    != (features.grid[0] * features.grid[1], self.settings.dimensions)
                    or features.pooled.dtype != np.float32
                    or features.patches.dtype != np.float32
                    or not np.isfinite(features.pooled).all()
                    or not np.isfinite(features.patches).all()
                ):
                    raise DinoError("backend_contract_failed")
            for job, features in zip(eligible, result, strict=True):
                if not job.future.done():
                    if job.deadline <= asyncio.get_running_loop().time():
                        job.future.set_exception(DinoError("request_timeout"))
                    else:
                        job.future.set_result(features)
        except Exception as error:
            if isinstance(error, DinoCapacityError):
                self._capacity = dict(error.capacity)
            code = error.code if isinstance(error, DinoError) else "backend_failed"
            if isinstance(error, GpuLeaseConflictError):
                code = "gpu_lease_conflict"
            elif isinstance(error, GpuLeaseTimeoutError):
                code = "service_busy"
            if not isinstance(error, DinoBatchRefusalError) and code not in {
                "gpu_lease_conflict",
                "service_busy",
            }:
                self._fault = code
            for job in batch:
                if not job.future.done():
                    job.future.set_exception(
                        DinoCapacityError(dict(error.capacity), error.message)
                        if isinstance(error, DinoCapacityError)
                        else DinoError(code)
                    )
            logger.warning("dino_batch_refused", extra={"code": code, "worker_slot": slot})
        finally:
            for job in batch:
                if not job.future.done():
                    job.future.set_exception(DinoError("request_timeout"))
            self._outstanding -= len(batch)

    async def _unload(self) -> None:
        for slot, backend in tuple(self._backends.items()):
            self._ready_slots.discard(slot)
            try:
                await backend.aclose()
            except Exception:
                self._fault = "cleanup_failed"
                # Keep the object and its unreleased lease; all further admission refuses.
            else:
                report = getattr(backend, "release_evidence", None)
                if isinstance(report, dict):
                    self.release_reports[slot] = dict(report)
                del self._backends[slot]
        self._parallel_load = None

    async def _close(self) -> None:
        self._closed = True
        self._discard()
        self._wake.set()
        dispatcher = self._dispatcher
        if dispatcher is not None:
            await await_owned(dispatcher)
        if self._fault is not None:
            raise DinoError(self._fault)

    async def close(self) -> None:
        if self._closing is None:
            self._closing = asyncio.create_task(self._close())
        try:
            await asyncio.wait_for(
                asyncio.shield(self._closing), self.settings.close_timeout_seconds
            )
        except TimeoutError:
            await await_owned(self._closing)
            raise DinoError("close_timeout") from None
        except asyncio.CancelledError:
            await await_owned(self._closing)
            raise

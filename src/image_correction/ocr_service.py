"""OCR service core: admission, micro-batching onto reader slots, load on demand, drain.

The service is reader-agnostic. A backend with the supervisor's surface (``started``,
``snapshot``, ``start``, ``run``, ``stop``) owns the slots: worker processes for Surya and
PaddleOCR-VL, bounded VLM calls for the ``vlm`` reader. This module admits requests against
the configured limits, coalesces images of independent requests into batches, keeps up to
``worker_count`` batches in flight, maps each raw reader answer to the ``ocr-v1`` shape and
stops the backend as soon as the owned queue drains (``unload: on_drain``).

Nothing here is module-level mutable state, so several instances can run side by side as
replicas; ``capacity()`` and ``state`` are the signals an external autoscaler reads
(decision 371). Every failure is a fixed ``OcrError`` code; no input or reader text escapes.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, Protocol

from .ocr_contracts import OcrError, OcrImageResult, OcrModelObservation
from .ocr_identity import OCR_MODEL_ID_PATTERN
from .ocr_image import OcrImageLimits, PreparedImage, prepare_images
from .ocr_results import paddle_image_result, surya_image_result, vlm_image_result
from .ocr_settings import OcrSettings
from .ocr_supervisor import StopEvidence
from .resources import wait_non_abandonable_task
from .service_cold_start import LoadReading
from .wait_limits import bounded_wait

logger = logging.getLogger(__name__)

# Protocol-bound: a start that failed for contention heals on its own, so the instance stays
# usable; any other start failure (setup, runtime, device, precision) is sticky until restart.
_TRANSIENT_START_CODES: Final = frozenset({"service_busy", "gpu_lease_conflict", "request_timeout"})


class OcrBackend(Protocol):
    """What the service needs of a reader: ``OcrSupervisor`` and ``VlmReaderBackend``."""

    @property
    def started(self) -> bool: ...
    def snapshot(self) -> dict[str, Any]: ...
    async def start(self, *, deadline: float | None = None) -> None: ...

    async def run(
        self, images: Sequence[PreparedImage], *, timeout: float, wait_seconds: float
    ) -> list[Any]: ...
    async def stop(self) -> StopEvidence: ...


@dataclass(slots=True)
class _Job:
    index: int
    image: PreparedImage
    future: asyncio.Future[OcrImageResult]
    deadline: float


def _map_observed(
    job: _Job, raw: Mapping[str, Any], expected: str, scale: float, common: dict[str, Any]
) -> OcrImageResult:
    content = dict(raw)
    reported = content.pop("model", None)
    model = None
    status: Literal["matched", "missing", "malformed", "mismatch"]
    if "model" not in raw:
        status = "missing"
    elif not isinstance(reported, str) or re.fullmatch(OCR_MODEL_ID_PATTERN, reported) is None:
        status = "malformed"
    else:
        model = reported
        status = "matched" if model == expected else "mismatch"
    result = vlm_image_result(job.index, raw=content, coordinate_scale=scale, **common)
    return result.model_copy(
        update={
            "observation": OcrModelObservation(
                status=status, model=model, source_sha256=job.image.sha256
            )
        }
    )


class OcrService:
    """Dispatch images to reader slots; compute ownership outlives client futures."""

    def __init__(self, settings: OcrSettings, backend: OcrBackend) -> None:
        self.settings = settings
        self._backend = backend
        self._limits = OcrImageLimits.from_settings(settings)
        self._identity = settings.identity_digest()
        self._pending: deque[_Job] = deque()
        self._preparing: set[asyncio.Task[tuple[PreparedImage, ...]]] = set()
        self._running: set[asyncio.Task[None]] = set()
        self._dispatcher: asyncio.Task[None] | None = None
        self._closing: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._draining = False
        self._closed = False
        self._loading = False
        # Cold-start evidence (S6): reader starts this process finished, and the latest time on
        # the real monotonic clock.
        self._loads_total = 0
        self._last_load_seconds: float | None = None
        self._fault: str | None = None
        self._requests = 0
        self._boundary_active: Callable[[], int] = lambda: 0
        self._outstanding = 0
        self.batch_count = 0
        self.image_count = 0
        self.unload_count = 0
        self.max_observed_batch = 0
        self.max_active_batches = 0
        self.last_stop: StopEvidence | None = None

    @property
    def identity_sha256(self) -> str:
        return self._identity

    def load_reading(self) -> LoadReading:
        return LoadReading(self._loads_total, self._last_load_seconds, "reader_start")

    def bind_boundary_load(self, active: Callable[[], int]) -> None:
        """Let ``capacity()`` count the requests the HTTP boundary already admitted."""
        self._boundary_active = active

    def _absorb_backend_failure(self) -> None:
        """A backend that gave up (every slot retired) makes the service fail by that name."""
        if self._fault is None:
            failure = self._backend.snapshot().get("failure")
            if isinstance(failure, str):
                self._fault = failure

    @property
    def state(self) -> str:
        """``failed`` > ``closed`` > ``draining`` > ``serving``; only ``serving`` admits."""
        self._absorb_backend_failure()
        if self._fault is not None:
            return "failed"
        if self._closed:
            return "closed"
        if self._draining:
            return "draining"
        return "serving"

    @property
    def fault_code(self) -> str | None:
        self._absorb_backend_failure()
        return self._fault

    @property
    def stranded(self) -> bool:
        """A reader process could not be reaped, so it may still hold the GPU lease."""
        return bool(self._backend.snapshot().get("stranded_processes"))

    @property
    def ready(self) -> bool:
        """Admits new work and no reader process is stranded; loading on demand is ready."""
        return self.state == "serving" and not self.stranded

    def capacity(self) -> dict[str, Any]:
        """Admission headroom for a balancer or autoscaler; counts are images, not requests."""
        settings = self.settings
        # The boundary admits a request when its body starts to arrive, the service only once the
        # body is parsed: the larger count is what a new request will be refused against.
        active = max(self._requests, self._boundary_active())
        requests_free = max(0, settings.api.max_concurrent_requests - active)
        queue_free = max(0, settings.max_queue_depth - self._outstanding)
        backend = self._backend.snapshot()
        return {
            "state": self.state,
            "accepting": self.state == "serving",
            "saturated": requests_free == 0 or queue_free == 0,
            "requests_limit": settings.api.max_concurrent_requests,
            "requests_active": active,
            "requests_free": requests_free,
            "queue_limit": settings.max_queue_depth,
            "queue_depth": self._outstanding,
            "queue_free": queue_free,
            "images_per_request_limit": settings.max_images_per_request,
            "batch_images_limit": settings.max_batch_images,
            "slots_total": settings.resources.worker_count,
            "slots_busy": backend.get("slots_busy", 0),
            "batches_in_flight": len(self._running),
            "loaded": self._backend.started,
            "loading": self._loading,
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            **self.capacity(),
            "fault_code": self._fault,
            "pending_images": len(self._pending),
            "batch_count": self.batch_count,
            "image_count": self.image_count,
            "unload_count": self.unload_count,
            "max_observed_batch": self.max_observed_batch,
            "max_active_batches": self.max_active_batches,
            "backend": self._backend.snapshot(),
        }

    def begin_drain(self) -> None:
        """Refuse new requests and let the queued work finish; readiness drops at once."""
        self._draining = True
        self._wake.set()

    def _require_room(self, images: int) -> None:
        self._absorb_backend_failure()
        if self._fault is not None:
            raise OcrError(self._fault)
        if self._closed or self._draining:
            raise OcrError("service_closed")
        if self.stranded:
            # A reader that cannot be reaped holds the lease; its jobs could only fail.
            raise OcrError("cleanup_failed")
        settings = self.settings
        if (
            self._requests >= settings.api.max_concurrent_requests
            or self._outstanding + images > settings.max_queue_depth
        ):
            raise OcrError("service_busy")

    async def read(self, uris: Sequence[object]) -> list[OcrImageResult]:
        """Read every image of one request; results are in request order."""
        if not isinstance(uris, (list, tuple)) or not (
            1 <= len(uris) <= self.settings.max_images_per_request
        ):
            raise OcrError("invalid_request")
        # No await between the check and the reservation: admission is atomic in this loop.
        self._require_room(len(uris))
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.request_timeout_seconds
        self._requests += 1
        self._outstanding += len(uris)
        reserved = len(uris)
        futures: list[asyncio.Future[OcrImageResult]] = []
        try:
            preparing = asyncio.create_task(asyncio.to_thread(prepare_images, uris, self._limits))
            self._preparing.add(preparing)
            try:
                images = await wait_non_abandonable_task(preparing)
            finally:
                self._preparing.remove(preparing)
            if self._fault is not None:
                raise OcrError(self._fault)
            if self._closed or self._draining:
                raise OcrError("service_closed")
            if loop.time() >= deadline:
                raise OcrError("request_timeout")
            futures = [loop.create_future() for _ in images]
            for index, (image, future) in enumerate(zip(images, futures, strict=True)):
                self._pending.append(_Job(index, image, future, deadline))
            reserved = 0  # the queued jobs own the reservation from here on
            self._wake.set()
            if self._dispatcher is None:
                self._dispatcher = asyncio.create_task(self._dispatch())
            try:
                return list(
                    await asyncio.wait_for(
                        asyncio.gather(*futures), timeout=max(0.0, deadline - loop.time())
                    )
                )
            except TimeoutError:
                raise OcrError("request_timeout") from None
        finally:
            self._outstanding -= reserved
            for future in futures:
                future.cancel()
            self._requests -= 1
            self._wake.set()

    def _fail(self, job: _Job, code: str) -> None:
        if not job.future.done():
            job.future.set_exception(OcrError(code))

    def _discard(self) -> None:
        """Drop finished, expired and unservable jobs from the queue."""
        self._absorb_backend_failure()
        now = asyncio.get_running_loop().time()
        kept: deque[_Job] = deque()
        for job in self._pending:
            if job.future.done() or job.deadline <= now or self._closed or self._fault is not None:
                self._fail(
                    job,
                    self._fault or ("service_closed" if self._closed else "request_timeout"),
                )
                self._outstanding -= 1
            else:
                kept.append(job)
        self._pending = kept

    async def _dispatch(self) -> None:
        try:
            while True:
                self._discard()
                if self._pending and not self._backend.started and self._fault is None:
                    await self._load()
                    self._discard()
                if self._pending and self._backend.started:
                    settings = self.settings
                    if len(self._pending) < settings.max_batch_images:
                        # A window lets independent admissions coalesce; deadlines stay per job.
                        await asyncio.sleep(settings.batch_window_seconds)
                        self._discard()
                    self._launch()
                if not self._running:
                    if not self._pending:
                        # Unload on drain: nothing owned is left, so the reader goes away.
                        await self._unload()
                        self._discard()
                        if not self._pending:
                            return
                    continue
                self._wake.clear()
                waiter = asyncio.create_task(self._wake.wait())
                try:
                    done, _ = await asyncio.wait(
                        [*self._running, waiter], return_when=asyncio.FIRST_COMPLETED
                    )
                    for task in done:
                        if task is not waiter:
                            self._running.discard(task)
                            task.result()
                finally:
                    waiter.cancel()
                    await asyncio.gather(waiter, return_exceptions=True)
        except BaseException as error:
            # A cancellation by close() is the orderly end of a start, not a fault.
            if not (self._closed and isinstance(error, asyncio.CancelledError)):
                self._fault = self._fault or "cleanup_failed"
            self._discard()
            # Internal cancellation cannot abandon a batch a worker still owns.
            await asyncio.gather(*self._running, return_exceptions=True)
            self._running.clear()
            await self._unload()
            raise
        finally:
            self._dispatcher = None

    def _launch(self) -> None:
        settings = self.settings
        workers = settings.resources.worker_count
        while self._pending and len(self._running) < workers:
            free = workers - len(self._running)
            share = -(-len(self._pending) // free)
            size = min(settings.max_batch_images, share)
            batch = [self._pending.popleft() for _ in range(size)]
            self.batch_count += 1
            self.max_observed_batch = max(self.max_observed_batch, len(batch))
            self._running.add(asyncio.create_task(self._execute(batch)))
            self.max_active_batches = max(self.max_active_batches, len(self._running))

    async def _load(self) -> None:
        self._loading = True
        began = time.monotonic()
        try:
            await self._backend.start(deadline=min(job.deadline for job in self._pending))
            self._last_load_seconds = time.monotonic() - began
            self._loads_total += 1
        except OcrError as error:
            self._load_failed(error.code)
        except Exception:
            self._load_failed("reader_failed")
        finally:
            self._loading = False

    def _load_failed(self, code: str) -> None:
        if code not in _TRANSIENT_START_CODES:
            self._fault = code
        logger.warning("ocr_reader_start_failed", extra={"code": code})
        for job in self._pending:
            self._fail(job, code)
            self._outstanding -= 1
        self._pending.clear()

    def _map(self, job: _Job, raw: object) -> OcrImageResult:
        if isinstance(raw, OcrError):
            raise raw
        if not isinstance(raw, Mapping):
            raise OcrError("reader_output_invalid")
        settings, image = self.settings, job.image
        common: dict[str, Any] = {
            "original": image.original,
            "reader_input": image.reader_input,
            "frame": image.frame,
            "max_lines": settings.max_lines_per_image,
        }
        remote = settings.vlm or settings.cloud
        if remote is not None:
            return _map_observed(
                job, raw, remote.expected_upstream_model, remote.coordinate_scale, common
            )
        if settings.paddle is not None:
            return paddle_image_result(job.index, task=settings.paddle.task, raw=raw, **common)
        return surya_image_result(job.index, raw=raw, **common)

    async def _execute(self, batch: list[_Job]) -> None:
        loop = asyncio.get_running_loop()
        eligible = [job for job in batch if not job.future.done() and job.deadline > loop.time()]
        try:
            if eligible:
                # The longest deadline bounds the batch so a short-lived request never kills
                # a worker that still owes answers to its peers.
                remaining = max(job.deadline for job in eligible) - loop.time()
                if remaining <= 0:
                    raise OcrError("request_timeout")
                raw = await self._backend.run(
                    [job.image for job in eligible],
                    timeout=remaining,
                    wait_seconds=remaining,
                )
                if len(raw) != len(eligible):
                    raise OcrError("worker_protocol_error")
                self.image_count += len(eligible)
                for job, item in zip(eligible, raw, strict=True):
                    try:
                        result = self._map(job, item)
                    except OcrError as error:
                        self._fail(job, error.code)
                    else:
                        if not job.future.done():
                            if job.deadline <= loop.time():
                                self._fail(job, "request_timeout")
                            else:
                                job.future.set_result(result)
        except OcrError as error:
            if error.code == "cleanup_failed":
                self._fault = error.code
            for job in eligible:
                self._fail(job, error.code)
            logger.warning("ocr_batch_failed", extra={"code": error.code})
        except Exception:
            for job in eligible:
                self._fail(job, "reader_failed")
            logger.warning("ocr_batch_failed", extra={"code": "reader_failed"})
        finally:
            for job in batch:
                self._fail(job, "request_timeout")
            self._outstanding -= len(batch)

    async def _unload(self) -> None:
        if not self._backend.started:
            return
        try:
            self.last_stop = await self._backend.stop()
        except Exception:
            # A reader that cannot prove its release keeps its lease: refuse all new work.
            self._fault = "cleanup_failed"
        else:
            self.unload_count += 1

    async def _close(self) -> None:
        self._draining = self._closed = True
        self._discard()
        self._wake.set()
        preparing = tuple(self._preparing)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.api.cleanup_timeout_seconds
        dispatcher = self._dispatcher
        if dispatcher is not None:
            try:
                await asyncio.wait_for(asyncio.shield(dispatcher), timeout=deadline - loop.time())
            except TimeoutError:
                # Batches did not end in time: stopping the backend kills or cancels them. A
                # reader still starting is cancelled (its start path kills a half-started
                # child) instead of waiting out the whole worker start deadline.
                await self._unload()
                if self._loading:
                    dispatcher.cancel()
                await asyncio.gather(dispatcher, return_exceptions=True)
        else:
            await self._unload()
        if preparing:
            _, still_preparing = await asyncio.wait(
                preparing, timeout=bounded_wait(max(0.0, deadline - loop.time()))
            )
            if still_preparing:
                self._fault = "cleanup_failed"
        if self._fault == "cleanup_failed":
            raise OcrError("cleanup_failed")

    async def close(self) -> None:
        """Stop admitting, fail queued work, end running batches and stop the reader."""
        if self._closing is None:
            self._closing = asyncio.create_task(self._close())
        await asyncio.shield(self._closing)

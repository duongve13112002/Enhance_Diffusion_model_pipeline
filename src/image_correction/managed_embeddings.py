"""Lazy managed embedding scheduler with an injected model boundary."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import time
from collections.abc import Callable, Coroutine, Sequence
from contextlib import suppress
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt

from image_correction.embedding_families import (
    EMBEDDINGGEMMA2_FAMILY,
    MISTRAL_EMBEDDING_FAMILY,
    QWEN3_EMBEDDING_FAMILY,
    QWEN3_VL_EMBEDDING_FAMILY,
    EmbeddingFamily,
    MistralImageSettings,
    validate_embedding_family_contract,
)
from image_correction.embedding_inputs import EmbeddingImage
from image_correction.embedding_resources import (
    embedding_device_ids,
    embedding_vram_budget_bytes,
    validate_embedding_resources,
)
from image_correction.gpu_lease import (
    GPU_LEASE_CONFLICT_CODE,
    GpuLeaseConflictError,
    GpuLeaseError,
    GpuLeaseTimeoutError,
    LeasedBackendFactory,
)
from image_correction.openai_embeddings import EmbeddingBatchResult, embedding_error_code
from image_correction.resource_settings import ResourceSettings
from image_correction.resources import validate_inprocess_embedding_precision
from image_correction.service_cold_start import LoadReading
from image_correction.wait_limits import bounded_ssize

QWEN3_EMBEDDING_MODEL: Literal["Qwen/Qwen3-Embedding-0.6B"] = "Qwen/Qwen3-Embedding-0.6B"
QWEN3_EMBEDDING_REVISION: Literal["97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"] = (
    "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
)
ManagedEmbeddingInputKind = Literal["query", "document"]
# A batch key: query and document are text roles, image is the image role (N060 9).
ManagedEmbeddingRole = Literal["query", "document", "image"]
# Artifact-bound: the approved managed identities (embedding_families.py).
ManagedEmbeddingFamily = EmbeddingFamily
ManagedEmbeddingModel = Literal[
    "Qwen/Qwen3-Embedding-0.6B",
    "google/embeddinggemma-2",
    "Qwen/Qwen3-VL-Embedding-2B",
    "mistralai/Mistral-Multimodal-Embed-1B",
]
ManagedEmbeddingRevision = Literal[
    "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
    "914f7f89142e33e77833254d9c9b90c3cef7303b",
    "9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda",
    "bfdaf7bd6fd65a1c3c5cbb3cecf884ce153751ff",
]
# Families whose backend owns its prompts and embeds through ``encode_role``.
_ROLE_AWARE_FAMILIES = frozenset(
    {EMBEDDINGGEMMA2_FAMILY, QWEN3_VL_EMBEDDING_FAMILY, MISTRAL_EMBEDDING_FAMILY}
)
logger = logging.getLogger(__name__)
# Protocol-bound: the one-input text of the start-up self-test (``ManagedEmbeddingService.prime``);
# any valid text exercises the same load and first-forward path, so it is not a deployment choice.
_PRIMING_TEXTS: tuple[str, ...] = ("x",)


class ManagedEmbeddingError(RuntimeError):
    """A fixed, payload-free managed embedding failure."""

    def __init__(self, code: str, message: str, *, cause: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        # The backend's own refusal code (fixed grammar), when the failure collapsed it.
        self.cause = cause


class ManagedEmbeddingWorkerExhaustedError(ManagedEmbeddingError):
    """The current backend must close before its device slot can accept new work."""


def _failure_cause(error: BaseException) -> str | None:
    """The fixed code a failed backend load or encode names, else ``None`` (fail closed).

    Only exceptions defined in this package carry a fixed ``code`` by construction; a library
    exception's attributes are never passed on. Lease failures get fixed names of their own.
    """

    if isinstance(error, GpuLeaseTimeoutError):
        return "gpu_lease_timeout"
    if isinstance(error, GpuLeaseError):
        return "gpu_lease_failed"
    if type(error).__module__.startswith("image_correction."):
        return embedding_error_code(getattr(error, "code", None))
    return None


def _log_failure(
    event: str, error: BaseException, code: str, cause: str | None, **fields: int
) -> None:
    """One WARNING line of fixed codes, integers and a class name; never payload or message text."""

    logger.warning(
        "managed_embedding_%s code=%s cause=%s exception=%s %s",
        event,
        code,
        cause,
        type(error).__name__,
        " ".join(f"{key}={value}" for key, value in fields.items()),
    )


class ManagedEmbeddingSettings(BaseModel):
    """Injected settings for the exact approved managed embedding artifact.

    The family and modality fields are required, like the profile schema
    (``KnowledgeEmbeddingSettings``) they come from; ``assemble_knowledge_runtime_settings``
    passes every field explicitly (decision 315: no source default for a deployment choice).
    """

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    provider: Literal["managed_local"]
    family: ManagedEmbeddingFamily
    model: ManagedEmbeddingModel
    revision: ManagedEmbeddingRevision
    project_root: Path
    snapshot_path: Path
    allow_download: Literal[False]
    dimensions: StrictInt = Field(ge=1)
    instruction: str | None = Field(min_length=1, max_length=4_096)
    query_prompt_name: str | None = None
    document_prompt_name: str | None = None
    modalities: tuple[str, ...]
    image_max_soft_tokens: StrictInt | None = None
    max_images_per_input: StrictInt | None = None
    max_image_bytes: StrictInt | None = None
    max_image_pixels: StrictInt | None = None
    allowed_image_media_types: tuple[str, ...] = ()
    # Devices, workers, RAM, CPU threads, per-GPU VRAM budgets and the unload policy live in
    # ``resources``; the derived properties below keep the backend vocabulary.
    resources: ResourceSettings
    dtype: Literal["float32", "float16", "bfloat16"]
    allow_tf32: StrictBool
    attention_implementation: Literal["eager", "sdpa", "flash_attention_2"] | None
    mistral_manifest_path: str | None = None
    mistral_image: MistralImageSettings | None = None
    mistral_oom_split_limit: StrictInt | None = Field(default=None, ge=0)
    # Artifact-bound: the approved embedding models' context length (embedding_families).
    max_length_tokens: StrictInt = Field(ge=1)
    max_batch_inputs: StrictInt = Field(ge=1)
    max_concurrent_requests: StrictInt = Field(ge=2)
    max_queue_requests: StrictInt = Field(ge=2)
    max_input_characters: StrictInt = Field(ge=1)
    max_total_characters: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    close_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    backend_close_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    batch_window_seconds: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    idle_ram_tolerance_bytes: StrictInt = Field(ge=0)
    resource_probe_timeout_seconds: StrictFloat = Field(gt=0.0)
    cache_path: Path
    temp_path: Path

    @property
    def device_ids(self) -> tuple[str, ...]:
        return embedding_device_ids(self.resources)

    @property
    def worker_count(self) -> int:
        return self.resources.worker_count

    @property
    def max_ram_bytes(self) -> int:
        return self.resources.ram_budget_bytes

    @property
    def idle_timeout_seconds(self) -> float:
        """Seconds a drained worker waits for more work; 0 unloads as soon as the queue drains.

        A validated profile is always 0 (``warm`` is refused until a warm-pool block exists).
        """
        return self.resources.lifecycle.idle_timeout_seconds or 0.0

    def vram_budget_bytes(self, device_id: str) -> int:
        return embedding_vram_budget_bytes(self.resources, device_id)

    def model_post_init(self, __context: object) -> None:
        if self.family == MISTRAL_EMBEDDING_FAMILY:
            if self.mistral_manifest_path is None or self.attention_implementation is not None:
                raise ValueError("Mistral requires a manifest and uses artifact-owned attention")
            if (self.mistral_image is not None) != ("image" in self.modalities):
                raise ValueError("Mistral image settings must match the image modality")
            if self.mistral_oom_split_limit is None:
                raise ValueError("Mistral requires an explicit OOM split limit")
        elif (
            self.attention_implementation is None
            or self.mistral_manifest_path is not None
            or self.mistral_image is not None
            or self.mistral_oom_split_limit is not None
        ):
            raise ValueError("managed embedding family settings are inconsistent")
        validate_embedding_resources(self.resources)
        validate_inprocess_embedding_precision(self.allow_tf32, self.worker_count)
        root = self.project_root.resolve()
        if not root.is_dir():
            raise ValueError("project_root must identify an existing directory")
        for name in ("snapshot_path", "cache_path", "temp_path"):
            resolved = getattr(self, name).resolve()
            if not resolved.is_relative_to(root):
                raise ValueError(f"{name} must remain inside project_root")
        if self.max_total_characters < self.max_input_characters:
            raise ValueError("max_total_characters cannot be smaller than one input limit")
        for name in (
            "request_timeout_seconds",
            "close_timeout_seconds",
            "backend_close_timeout_seconds",
            "batch_window_seconds",
            "resource_probe_timeout_seconds",
        ):
            if not math.isfinite(getattr(self, name)):
                raise ValueError(f"{name} must be finite")
        validate_embedding_family_contract(
            family=self.family,
            model=self.model,
            revision=self.revision,
            managed=True,
            instruction=self.instruction,
            query_prompt_name=self.query_prompt_name,
            document_prompt_name=self.document_prompt_name,
            dimensions=self.dimensions,
            dtype=self.dtype,
            max_length_tokens=self.max_length_tokens,
            modalities=self.modalities,
            image_max_soft_tokens=self.image_max_soft_tokens,
            max_images_per_input=self.max_images_per_input,
            max_image_bytes=self.max_image_bytes,
            max_image_pixels=self.max_image_pixels,
            allowed_image_media_types=self.allowed_image_media_types,
        )


class ManagedEmbeddingBackend(Protocol):
    """One explicitly selected device worker owned by the managed service."""

    async def encode(
        self,
        input_texts: Sequence[str],
        *,
        instruction: str | None,
    ) -> Sequence[Sequence[float]] | ManagedEmbeddingBackendResult: ...

    async def aclose(self) -> None: ...


class RoleAwareManagedEmbeddingBackend(Protocol):
    """A family backend that owns its prompts and selects them by request role.

    ``inputs`` are strings for ``query`` and ``document`` and decoded ``EmbeddingImage``
    objects for ``image``. The Qwen backend keeps the instruction-based ``encode``.
    """

    async def encode_role(
        self,
        inputs: Sequence[object],
        *,
        role: ManagedEmbeddingRole,
    ) -> ManagedEmbeddingBackendResult | Sequence[Sequence[float]]: ...

    async def aclose(self) -> None: ...


class ManagedEmbeddingBackendFactory(Protocol):
    """Injected artifact verifier and backend loader; no implementation fallback exists."""

    async def __call__(
        self,
        settings: ManagedEmbeddingSettings,
        *,
        device_id: str,
    ) -> ManagedEmbeddingBackend: ...


@dataclass(frozen=True, slots=True)
class ManagedEmbeddingBackendResult:
    """Ordered backend vectors plus exact tokenizer usage for each input."""

    vectors: tuple[tuple[float, ...], ...]
    token_counts: tuple[int, ...]
    execution_precision: dict[str, object] | None = None


@dataclass(frozen=True, slots=True)
class ManagedEmbeddingLifecycle:
    admitted: int
    completed: int
    rejected: int
    active_requests: int
    queue_depth: int
    worker_count: int
    max_observed_batch_inputs: int
    max_observed_batch_requests: int
    cleanup_error_code: str | None
    closed: bool
    # Batches a worker is computing now (the ``slots_busy`` of the service signals).
    active_batches: int = 0


@dataclass(slots=True)
class _Request:
    # Strings for the text roles, decoded images for the image role.
    texts: tuple[object, ...]
    input_kind: ManagedEmbeddingRole
    future: asyncio.Future[EmbeddingBatchResult]
    deadline: float


class ManagedEmbeddingService:
    """Microbatch compatible callers and own backend lifetime through queue drain."""

    def __init__(
        self,
        settings: ManagedEmbeddingSettings,
        backend_factory: ManagedEmbeddingBackendFactory,
    ) -> None:
        if not isinstance(settings, ManagedEmbeddingSettings):
            raise TypeError("settings must be ManagedEmbeddingSettings")
        validate_inprocess_embedding_precision(settings.allow_tf32, settings.worker_count)
        if not callable(backend_factory):
            raise TypeError("backend_factory must be callable")
        self._settings = settings
        self._backend_factory = backend_factory
        self._queue: asyncio.Queue[_Request] = asyncio.Queue(maxsize=settings.max_queue_requests)
        self._lock = asyncio.Lock()
        self._workers: dict[int, asyncio.Task[None]] = {}
        self._active_batches: dict[int, tuple[_Request, ...]] = {}
        self._closed = False
        self._admitted = 0
        self._completed = 0
        self._rejected = 0
        self._active_requests = 0
        self._max_observed_batch_inputs = 0
        self._max_observed_batch_requests = 0
        self._cleanup_error: ManagedEmbeddingError | None = None
        # Cold-start evidence (S6): backends this process finished loading, and the latest load
        # time on the real monotonic clock.
        self._loads_total = 0
        self._last_load_seconds: float | None = None

    def load_reading(self) -> LoadReading:
        return LoadReading(self._loads_total, self._last_load_seconds, "backend_load")

    async def __aenter__(self) -> ManagedEmbeddingService:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    @property
    def settings(self) -> ManagedEmbeddingSettings:
        """The immutable validated settings this service was built with."""

        return self._settings

    def snapshot(self) -> ManagedEmbeddingLifecycle:
        return ManagedEmbeddingLifecycle(
            admitted=self._admitted,
            completed=self._completed,
            rejected=self._rejected,
            active_requests=self._active_requests,
            queue_depth=self._queue.qsize(),
            worker_count=len(self._workers),
            max_observed_batch_inputs=self._max_observed_batch_inputs,
            max_observed_batch_requests=self._max_observed_batch_requests,
            cleanup_error_code=(None if self._cleanup_error is None else self._cleanup_error.code),
            closed=self._closed,
            active_batches=len(self._active_batches),
        )

    async def embed(
        self,
        input_texts: Sequence[str],
        *,
        input_kind: ManagedEmbeddingInputKind = "query",
    ) -> EmbeddingBatchResult:
        return await self._admit(
            input_texts,
            input_kind,
            self._validate_inputs,
            allowed_kinds=frozenset({"query", "document"}),
        )

    async def prime(self, *, timeout_seconds: float) -> None:
        """Start-up self-test: load, serve one tiny embed, then wait for the unload.

        The request goes through the normal admission, worker, lease and lifecycle path with
        ``timeout_seconds`` as its deadline instead of ``request_timeout_seconds``, so the
        first load, the checkpoint verification and the first forward are paid here and not by
        the first caller. With a zero idle timeout the worker unloads as soon as the queue
        drains; this method returns only after that unload finished, so nothing stays
        resident. A non-zero idle timeout is the profile's own residency choice: the worker
        then unloads after that idle period and this method does not wait for it.
        """

        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0.0:
            raise ValueError("timeout_seconds must be finite and positive")
        loop = asyncio.get_running_loop()
        began = loop.time()
        await self._admit(
            _PRIMING_TEXTS,
            "query",
            self._validate_inputs,
            allowed_kinds=frozenset({"query", "document"}),
            request_timeout_seconds=timeout_seconds,
        )
        if self._settings.idle_timeout_seconds == 0.0:
            workers = tuple(self._workers.values())
            if workers:
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*workers, return_exceptions=True),
                        timeout=max(0.001, timeout_seconds - (loop.time() - began)),
                    )
                except TimeoutError:
                    raise ManagedEmbeddingError(
                        "managed_embedding_prime_unload_timeout",
                        "Managed embedding start-up self-test did not unload in time.",
                    ) from None
        if self._cleanup_error is not None:
            raise self._cleanup_error

    async def embed_images(self, images: Sequence[EmbeddingImage]) -> EmbeddingBatchResult:
        """Embed decoded images under the ``image`` role, which takes no prompt prefix."""

        if "image" not in self._settings.modalities:
            raise ManagedEmbeddingError(
                "managed_embedding_modality_unsupported",
                "Image embeddings are not enabled for this service.",
            )
        return await self._admit(
            images,
            "image",
            self._validate_images,
            allowed_kinds=frozenset({"image"}),
        )

    async def _admit(
        self,
        inputs: object,
        input_kind: str,
        validator: Callable[[Any], tuple[object, ...]],
        *,
        allowed_kinds: frozenset[str],
        request_timeout_seconds: float | None = None,
    ) -> EmbeddingBatchResult:
        loop = asyncio.get_running_loop()
        deadline_seconds = (
            self._settings.request_timeout_seconds
            if request_timeout_seconds is None
            else request_timeout_seconds
        )
        async with self._lock:
            if self._closed:
                raise ManagedEmbeddingError(
                    "managed_embedding_closed",
                    "Managed embedding service is closed.",
                )
            if self._cleanup_error is not None:
                raise self._cleanup_error
            if (
                self._active_requests >= self._settings.max_concurrent_requests
                or self._queue.full()
            ):
                self._rejected += 1
                raise ManagedEmbeddingError(
                    "managed_embedding_overloaded",
                    "Managed embedding service has reached its configured capacity.",
                )
            texts = validator(inputs)
            if input_kind not in allowed_kinds:
                raise ManagedEmbeddingError(
                    "managed_embedding_invalid_input",
                    "Embedding input kind is invalid.",
                )
            role = cast(ManagedEmbeddingRole, input_kind)
            future: asyncio.Future[EmbeddingBatchResult] = loop.create_future()
            request = _Request(
                texts=texts,
                input_kind=role,
                future=future,
                deadline=loop.time() + deadline_seconds,
            )
            self._queue.put_nowait(request)
            self._active_requests += 1
            self._admitted += 1
            expiry_handle = loop.call_at(
                request.deadline,
                self._expire_request,
                request,
            )
            future.add_done_callback(self._request_finished)
            future.add_done_callback(lambda _future: expiry_handle.cancel())
            self._ensure_workers_locked()
        return await asyncio.shield(future)

    async def close(self) -> None:
        async with self._lock:
            self._closed = True
        drain_timed_out = False
        caller_cancelled = False
        try:
            await asyncio.wait_for(
                self._queue.join(),
                timeout=self._settings.close_timeout_seconds,
            )
        except TimeoutError:
            drain_timed_out = True
            self._fail_active("managed_embedding_close_timeout")
            self._fail_queued("managed_embedding_close_timeout")
        except asyncio.CancelledError:
            caller_cancelled = True
            self._fail_active("managed_embedding_cancelled")
            self._fail_queued("managed_embedding_cancelled")
        try:
            await self._cancel_workers()
        except asyncio.CancelledError:
            caller_cancelled = True
        if caller_cancelled:
            raise asyncio.CancelledError
        if drain_timed_out:
            raise ManagedEmbeddingError(
                "managed_embedding_close_timeout",
                "Managed embedding service exceeded its close deadline but retained "
                "ownership until all workers and backends were released.",
            ) from None

    def _validate_inputs(self, input_texts: Sequence[str]) -> tuple[str, ...]:
        if isinstance(input_texts, (str, bytes, bytearray)):
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input",
                "Embedding input must be a sequence of strings.",
            )
        try:
            texts = tuple(islice(input_texts, bounded_ssize(self._settings.max_batch_inputs + 1)))
        except Exception:
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input",
                "Embedding input could not be read safely.",
            ) from None
        if not texts or len(texts) > self._settings.max_batch_inputs:
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input",
                "Embedding input count is outside its configured bound.",
            )
        total = 0
        for value in texts:
            if not isinstance(value, str) or not value.strip():
                raise ManagedEmbeddingError(
                    "managed_embedding_invalid_input",
                    "Embedding inputs must be non-blank strings.",
                )
            if len(value) > self._settings.max_input_characters:
                raise ManagedEmbeddingError(
                    "managed_embedding_invalid_input",
                    "An embedding input exceeds its configured character bound.",
                )
            total += len(value)
        if total > self._settings.max_total_characters:
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input",
                "Embedding inputs exceed the configured aggregate character bound.",
            )
        return texts

    def _validate_images(self, images: Sequence[EmbeddingImage]) -> tuple[EmbeddingImage, ...]:
        """Re-check decoded images against the configured bounds before queueing."""

        if isinstance(images, (str, bytes, bytearray)):
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input",
                "Embedding images must be a sequence of decoded images.",
            )
        try:
            values = tuple(islice(images, bounded_ssize(self._settings.max_batch_inputs + 1)))
        except Exception:
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input",
                "Embedding images could not be read safely.",
            ) from None
        if not values or len(values) > self._settings.max_batch_inputs:
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input",
                "Embedding image count is outside its configured bound.",
            )
        max_pixels = self._settings.max_image_pixels
        media_types = frozenset(self._settings.allowed_image_media_types)
        for image in values:
            if (
                not isinstance(image, EmbeddingImage)
                or max_pixels is None
                or image.width < 1
                or image.height < 1
                or image.width * image.height > max_pixels
                or image.media_type not in media_types
            ):
                raise ManagedEmbeddingError(
                    "managed_embedding_invalid_input",
                    "An embedding image is outside its configured bounds.",
                )
        return values

    def _ensure_workers_locked(self) -> None:
        desired = min(
            self._settings.worker_count,
            max(self._active_requests, self._queue.qsize()),
        )
        for slot in range(self._settings.worker_count):
            if len(self._workers) >= desired:
                break
            if slot not in self._workers:
                self._workers[slot] = asyncio.create_task(self._worker(slot))

    async def _worker(self, slot: int) -> None:
        backend: ManagedEmbeddingBackend | None = None
        active_batch: list[_Request] | None = None
        try:
            while True:
                first = await self._next_request()
                if first is None:
                    return
                batch = [first]
                active_batch = batch
                self._active_batches[slot] = tuple(batch)
                input_count = len(first.texts)
                if self._settings.batch_window_seconds:
                    await asyncio.sleep(self._settings.batch_window_seconds)
                while input_count < self._settings.max_batch_inputs:
                    try:
                        candidate = self._queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                    candidate_count = len(candidate.texts)
                    if (
                        candidate.input_kind != first.input_kind
                        or input_count + candidate_count > self._settings.max_batch_inputs
                    ):
                        self._queue.task_done()
                        self._queue.put_nowait(candidate)
                        break
                    batch.append(candidate)
                    self._active_batches[slot] = tuple(batch)
                    input_count += candidate_count
                batch = self._discard_completed_requests(batch)
                active_batch = batch or None
                if not batch:
                    self._active_batches.pop(slot, None)
                    continue
                input_count = sum(len(request.texts) for request in batch)
                self._max_observed_batch_inputs = max(
                    self._max_observed_batch_inputs,
                    input_count,
                )
                self._max_observed_batch_requests = max(
                    self._max_observed_batch_requests,
                    len(batch),
                )
                self._active_batches[slot] = tuple(batch)
                if backend is None:
                    remaining = self._remaining_seconds(batch)
                    if remaining <= 0.0:
                        self._fail_batch(batch, "managed_embedding_timeout")
                        active_batch = None
                        self._active_batches.pop(slot, None)
                        continue
                    load_began = time.monotonic()
                    load_task = asyncio.create_task(
                        self._backend_factory(
                            self._settings,
                            device_id=self._settings.device_ids[slot],
                        )
                    )
                    try:
                        backend = await asyncio.wait_for(
                            asyncio.shield(load_task),
                            timeout=remaining,
                        )
                        self._last_load_seconds = time.monotonic() - load_began
                        self._loads_total += 1
                    except TimeoutError:
                        self._fail_batch_futures(batch, "managed_embedding_timeout")
                        with suppress(asyncio.CancelledError, Exception):
                            backend = await _drain_owned_task(load_task)
                        if backend is None:
                            self._complete_batch(batch)
                            active_batch = None
                            self._active_batches.pop(slot, None)
                            continue
                    except asyncio.CancelledError:
                        self._fail_batch_futures(batch, "managed_embedding_cancelled")
                        with suppress(asyncio.CancelledError, Exception):
                            backend = await _drain_owned_task(load_task)
                        self._complete_batch(batch)
                        active_batch = None
                        self._active_batches.pop(slot, None)
                        raise
                    except Exception as error:
                        # QA P3-5: a dedicated-GPU conflict keeps its documented code.
                        failure_code = (
                            GPU_LEASE_CONFLICT_CODE
                            if isinstance(error, GpuLeaseConflictError)
                            else "managed_embedding_backend_unavailable"
                        )
                        cause = _failure_cause(error)
                        _log_failure(
                            "load_failed", error, failure_code, cause, slot=slot, batch=len(batch)
                        )
                        self._fail_batch(batch, failure_code, cause)
                        active_batch = None
                        self._active_batches.pop(slot, None)
                        continue
                try:
                    if await self._run_batch(backend, batch):
                        return
                finally:
                    active_batch = None
                    self._active_batches.pop(slot, None)
        except asyncio.CancelledError:
            if active_batch is not None:
                self._fail_batch(active_batch, "managed_embedding_cancelled")
            raise
        finally:
            self._active_batches.pop(slot, None)
            cleanup_error: ManagedEmbeddingError | None = None
            if backend is not None:
                try:
                    await _close_backend_owned(backend)
                except Exception:
                    cleanup_error = ManagedEmbeddingError(
                        "managed_embedding_cleanup_failed",
                        "Managed embedding backend cleanup failed.",
                    )
            async with self._lock:
                if cleanup_error is not None and self._cleanup_error is None:
                    self._cleanup_error = cleanup_error
                self._workers.pop(slot, None)
                if not self._closed and self._cleanup_error is None and not self._queue.empty():
                    self._ensure_workers_locked()

    async def _next_request(self) -> _Request | None:
        try:
            return self._queue.get_nowait()
        except asyncio.QueueEmpty:
            if self._closed:
                return None
        if self._settings.idle_timeout_seconds == 0.0:
            return None
        try:
            return await asyncio.wait_for(
                self._queue.get(),
                timeout=self._settings.idle_timeout_seconds,
            )
        except TimeoutError:
            return None

    async def _run_batch(
        self,
        backend: ManagedEmbeddingBackend,
        batch: list[_Request],
    ) -> bool:
        """Return whether the worker must retire and close its backend."""
        batch = self._discard_completed_requests(batch)
        if not batch:
            return False
        texts = tuple(text for request in batch for text in request.texts)
        remaining = self._remaining_seconds(batch)
        if remaining <= 0.0:
            self._fail_batch(batch, "managed_embedding_timeout")
            return False
        operation: Coroutine[Any, Any, Sequence[Sequence[float]] | ManagedEmbeddingBackendResult]
        if self._settings.family == QWEN3_EMBEDDING_FAMILY:
            # The qualified Qwen call shape is unchanged: the service owns the instruction.
            operation = backend.encode(
                cast(tuple[str, ...], texts),
                instruction=(
                    self._settings.instruction if batch[0].input_kind == "query" else None
                ),
            )
        else:
            # Other families own their prompts and select them by role (N060 section 7).
            encode_role = getattr(backend, "encode_role", None)
            if self._settings.family not in _ROLE_AWARE_FAMILIES or not callable(encode_role):
                self._fail_batch(batch, "managed_embedding_failed")
                return False
            encode_before = getattr(backend, "encode_role_before", None)
            if self._settings.family == MISTRAL_EMBEDDING_FAMILY and callable(encode_before):
                operation = encode_before(
                    texts, role=batch[0].input_kind, deadline=time.monotonic() + remaining
                )
            else:
                operation = cast(RoleAwareManagedEmbeddingBackend, backend).encode_role(
                    texts, role=batch[0].input_kind
                )
        encode_task = asyncio.create_task(operation)
        try:
            raw_result = await asyncio.wait_for(
                asyncio.shield(encode_task),
                timeout=remaining,
            )
            if isinstance(raw_result, ManagedEmbeddingBackendResult):
                vectors = self._validate_vectors(raw_result.vectors, expected_count=len(texts))
                token_counts = self._validate_token_counts(
                    raw_result.token_counts, expected_count=len(texts)
                )
            else:
                vectors = self._validate_vectors(raw_result, expected_count=len(texts))
                token_counts = None
        except TimeoutError:
            self._fail_batch_futures(batch, "managed_embedding_timeout")
            retire = await _drain_backend_operation(encode_task)
            self._complete_batch(batch)
            return retire
        except asyncio.CancelledError:
            self._fail_batch_futures(batch, "managed_embedding_cancelled")
            await _drain_backend_operation(encode_task)
            self._complete_batch(batch)
            raise
        except Exception as error:
            cause = _failure_cause(error)
            _log_failure(
                "encode_failed", error, "managed_embedding_failed", cause, batch=len(batch)
            )
            code = (
                error.code
                if isinstance(error, ManagedEmbeddingWorkerExhaustedError)
                else "managed_embedding_failed"
            )
            self._fail_batch(batch, code, cause)
            return isinstance(error, ManagedEmbeddingWorkerExhaustedError)
        offset = 0
        for request in batch:
            selected = vectors[offset : offset + len(request.texts)]
            offset += len(request.texts)
            result = EmbeddingBatchResult(
                model=self._settings.model,
                dimensions=self._settings.dimensions,
                vectors=selected,
                response_sha256=_vectors_sha256(self._settings.model, selected),
                prompt_tokens=(
                    None
                    if token_counts is None
                    else sum(token_counts[offset - len(request.texts) : offset])
                ),
            )
            if not request.future.done():
                request.future.set_result(result)
            self._queue.task_done()
        return False

    def _fail_batch(self, batch: list[_Request], code: str, cause: str | None = None) -> None:
        self._fail_batch_futures(batch, code, cause)
        self._complete_batch(batch)

    def _discard_completed_requests(self, batch: list[_Request]) -> list[_Request]:
        pending: list[_Request] = []
        for request in batch:
            if request.future.done():
                self._queue.task_done()
            else:
                pending.append(request)
        return pending

    def _fail_batch_futures(
        self, batch: Sequence[_Request], code: str, cause: str | None = None
    ) -> None:
        for request in batch:
            if not request.future.done():
                request.future.set_exception(
                    ManagedEmbeddingError(code, "Managed embedding request failed.", cause=cause)
                )

    def _complete_batch(self, batch: Sequence[_Request]) -> None:
        for _request in batch:
            self._queue.task_done()

    def _fail_active(self, code: str) -> None:
        for batch in tuple(self._active_batches.values()):
            self._fail_batch_futures(batch, code)

    def _validate_vectors(
        self,
        raw_vectors: Sequence[Sequence[float]],
        *,
        expected_count: int,
    ) -> tuple[tuple[float, ...], ...]:
        try:
            if len(raw_vectors) != expected_count:
                raise ValueError
            vectors = tuple(tuple(float(item) for item in vector) for vector in raw_vectors)
        except Exception:
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_response",
                "Managed embedding backend returned an invalid response.",
            ) from None
        if any(len(vector) != self._settings.dimensions for vector in vectors):
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_response",
                "Managed embedding backend returned an invalid response.",
            )
        if any(not math.isfinite(item) for vector in vectors for item in vector):
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_response",
                "Managed embedding backend returned an invalid response.",
            )
        return vectors

    @staticmethod
    def _remaining_seconds(batch: Sequence[_Request]) -> float:
        return min(request.deadline for request in batch) - asyncio.get_running_loop().time()

    def _validate_token_counts(
        self,
        raw_counts: Sequence[int],
        *,
        expected_count: int,
    ) -> tuple[int, ...]:
        if len(raw_counts) != expected_count or any(
            type(value) is not int or not 1 <= value <= self._settings.max_length_tokens
            for value in raw_counts
        ):
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_response",
                "Managed embedding backend returned invalid token usage.",
            )
        return tuple(raw_counts)

    def _request_finished(self, future: asyncio.Future[EmbeddingBatchResult]) -> None:
        self._active_requests -= 1
        self._completed += 1
        with suppress(asyncio.CancelledError, Exception):
            future.exception()

    @staticmethod
    def _expire_request(request: _Request) -> None:
        if not request.future.done():
            request.future.set_exception(
                ManagedEmbeddingError(
                    "managed_embedding_timeout",
                    "Managed embedding request exceeded its configured deadline.",
                )
            )

    async def _cancel_workers(self) -> None:
        async with self._lock:
            workers = tuple(self._workers.values())
        for worker in workers:
            worker.cancel()
        timed_out = False
        caller_cancelled = False
        if workers:
            join_task = asyncio.create_task(_join_worker_tasks(workers))
            try:
                await asyncio.wait_for(
                    asyncio.shield(join_task),
                    timeout=self._settings.backend_close_timeout_seconds,
                )
            except TimeoutError:
                timed_out = True
            except asyncio.CancelledError:
                caller_cancelled = True
            if not join_task.done():
                try:
                    _result, drain_cancelled = await _drain_owned_task_observing_cancellation(
                        join_task
                    )
                    caller_cancelled = caller_cancelled or drain_cancelled
                except asyncio.CancelledError:
                    caller_cancelled = True
        if caller_cancelled:
            raise asyncio.CancelledError
        if self._cleanup_error is not None:
            raise self._cleanup_error
        if timed_out:
            raise ManagedEmbeddingError(
                "managed_embedding_close_timeout",
                "Managed embedding service exceeded its backend close deadline but "
                "retained ownership until physical cleanup completed.",
            )

    def _fail_queued(self, code: str) -> None:
        while True:
            try:
                request = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            self._fail_batch([request], code)


def _vectors_sha256(model: str, vectors: Sequence[Sequence[float]]) -> str:
    payload = json.dumps(
        {"model": model, "vectors": vectors},
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


async def _drain_owned_task[T](task: asyncio.Task[T]) -> T:
    """Join one physical operation even when the awaiting coroutine is cancelled."""

    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.done():
                break
        except Exception:
            break
    return task.result()


async def _drain_owned_task_observing_cancellation[T](
    task: asyncio.Task[T],
) -> tuple[T, bool]:
    """Join physical work and report whether its caller was cancelled meanwhile."""

    caller_cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            caller_cancelled = True
        except Exception:
            break
    return task.result(), caller_cancelled


async def _drain_backend_operation(task: asyncio.Task[object]) -> bool:
    """Retain backend ownership until non-cancellable thread work really exits."""

    with suppress(asyncio.CancelledError, Exception):
        await _drain_owned_task(task)
    return not task.cancelled() and isinstance(
        task.exception(), ManagedEmbeddingWorkerExhaustedError
    )


async def _close_backend_owned(backend: ManagedEmbeddingBackend) -> None:
    """Keep a device slot until physical backend cleanup is complete."""

    close_task = asyncio.create_task(backend.aclose())
    await _drain_owned_task(close_task)


async def _join_worker_tasks(workers: Sequence[asyncio.Task[None]]) -> None:
    """Join cancelled workers without allowing one worker failure to orphan another."""

    await asyncio.gather(*workers, return_exceptions=True)


def managed_embedding_health_reason(
    service: ManagedEmbeddingService, backend_factory: object
) -> str | None:
    """Return the public 503 liveness reason of a managed embedding owner, if any.

    A failed unload that stranded a GPU lease (``LeasedBackendFactory.healthy`` is
    false) needs a restart to release the lease; a failed backend close on any device
    leaves memory ownership unknown (QA P3-13). The embedding service and the
    knowledge service that owns an in-process embedding report both the same way.
    """

    if isinstance(backend_factory, LeasedBackendFactory) and not backend_factory.healthy:
        return "gpu_lease_stranded"
    if service.snapshot().cleanup_error_code is not None:
        return "backend_cleanup_failed"
    return None

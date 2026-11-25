"""Concrete offline Transformers backend for managed Qwen3 embeddings."""

from __future__ import annotations

import asyncio
import ctypes
import gc
import importlib
import math
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol, cast

from .embedding_resources import allocator_is_zero
from .managed_embeddings import (
    ManagedEmbeddingBackend,
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingSettings,
)
from .qwen_embedding_artifacts import (
    QwenEmbeddingArtifactError,
    verify_qwen3_embedding_snapshot,
)
from .resource_admission import admit_free
from .resource_envelope import (
    ResourceInventory,
    ResourceInventoryProbe,
    ResourceProbeError,
    discover_resource_inventory,
    validate_managed_cuda_environment,
)
from .resources import (
    TorchPrecisionError,
    require_owned_torch_precision,
    tf32_environment,
    torch_precision_ownership,
    torch_tf32_scope,
    validate_device_dtype,
)
from .wait_limits import bounded_int32

QWEN3_EMBEDDING_MIN_DIMENSIONS = 32
QWEN3_EMBEDDING_MAX_DIMENSIONS = 1_024
QWEN3_EMBEDDING_MODEL_WEIGHT_BYTES = 1_191_586_416
QWEN3_EMBEDDING_TRANSFORMERS_VERSION = "5.17.0"
QWEN3_EMBEDDING_TORCH_VERSION_PREFIX = "2.14.0"

_CUDA_DEVICE = re.compile(r"^(?:CUDA|cuda:)(0|[1-9][0-9]?)$")


class QwenEmbeddingBackendError(RuntimeError):
    """A fixed, input-free backend startup or inference failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _PretrainedLoader(Protocol):
    @classmethod
    def from_pretrained(cls, path: str, **kwargs: object) -> object: ...


@dataclass(frozen=True, slots=True)
class QwenEmbeddingLibraries:
    """Validated optional-library surface injected into the backend."""

    torch: ModuleType
    auto_model: type[_PretrainedLoader]
    auto_tokenizer: type[_PretrainedLoader]
    transformers_version: str
    torch_version: str


ArtifactVerifier = Callable[[ManagedEmbeddingSettings], Path]
LibraryLoader = Callable[[], QwenEmbeddingLibraries]
CudaEnvironmentValidator = Callable[[], None]
HostMemoryReleaser = Callable[[], None]


@dataclass(frozen=True, slots=True)
class _DeviceSelection:
    torch_device: str
    inventory_id: int | None


class TransformersQwenEmbeddingBackendFactory:
    """Verify, admit and lazily load one exact Qwen worker per selected device."""

    def __init__(
        self,
        *,
        artifact_verifier: ArtifactVerifier = verify_qwen3_embedding_snapshot,
        library_loader: LibraryLoader | None = None,
        resource_probe: ResourceInventoryProbe = discover_resource_inventory,
        cuda_environment_validator: CudaEnvironmentValidator = (validate_managed_cuda_environment),
        host_memory_releaser: HostMemoryReleaser | None = None,
    ) -> None:
        self._artifact_verifier = artifact_verifier
        self._library_loader = library_loader or _load_optional_libraries
        self._resource_probe = resource_probe
        self._cuda_environment_validator = cuda_environment_validator
        self._host_memory_releaser = host_memory_releaser or _release_host_working_set
        self._preloaded: QwenEmbeddingLibraries | None = None

    def preload_libraries(self) -> None:
        """Import torch, transformers and the Auto classes now (R-261): no weights, no device.

        The first ``_load`` reuses the result, so the import is paid once, here, before the
        listener binds instead of inside the first request's deadline.
        """

        self._preloaded = self._library_loader()

    async def __call__(
        self,
        settings: ManagedEmbeddingSettings,
        *,
        device_id: str,
    ) -> ManagedEmbeddingBackend:
        if not isinstance(settings, ManagedEmbeddingSettings):
            raise TypeError("settings must be ManagedEmbeddingSettings")
        if device_id not in settings.device_ids:
            raise QwenEmbeddingBackendError(
                "managed_embedding_device_invalid",
                "Managed embedding device is not present in the configured topology.",
            )
        return await asyncio.to_thread(self._load, settings, device_id)

    def _load(
        self,
        settings: ManagedEmbeddingSettings,
        device_id: str,
    ) -> ManagedEmbeddingBackend:
        selection: _DeviceSelection | None = None
        libraries: QwenEmbeddingLibraries | None = None
        model: object | None = None
        tokenizer: object | None = None
        evaluator: Callable[[], object] | None = None
        runtime_load_started = False
        ownership_transferred = False
        backend: ManagedEmbeddingBackend | None = None
        failure: QwenEmbeddingBackendError | None = None
        try:
            selection = _parse_device(device_id)
            tf32_environment(settings.allow_tf32)
            snapshot = self._artifact_verifier(settings)
            if selection.inventory_id is not None:
                self._cuda_environment_validator()
            inventory = self._resource_probe(
                settings.resource_probe_timeout_seconds,
                selection.inventory_id is not None,
            )
            _admit_resources(settings, selection, inventory)
            settings.cache_path.mkdir(parents=True, exist_ok=True)
            settings.temp_path.mkdir(parents=True, exist_ok=True)
            if self._preloaded is None:
                libraries = self._library_loader()
            else:
                # The import ran at start-up; the TF32 baseline check still runs on every load.
                libraries = self._preloaded
                require_owned_torch_precision(libraries.torch)
            _validate_libraries(libraries, settings, selection)
            libraries.torch.set_num_threads(bounded_int32(settings.resources.cpu_threads))
            torch_dtype = getattr(libraries.torch, settings.dtype, None)
            if torch_dtype is None:
                raise QwenEmbeddingBackendError(
                    "managed_embedding_runtime_incompatible",
                    "Managed embedding dtype is unavailable in the selected runtime.",
                )
            runtime_load_started = True
            with torch_tf32_scope(libraries.torch, settings.allow_tf32):
                tokenizer = libraries.auto_tokenizer.from_pretrained(
                    str(snapshot),
                    cache_dir=str(settings.cache_path),
                    local_files_only=True,
                    padding_side="left",
                    trust_remote_code=False,
                    use_fast=True,
                )
                model = libraries.auto_model.from_pretrained(
                    str(snapshot),
                    attn_implementation=settings.attention_implementation,
                    cache_dir=str(settings.cache_path),
                    device_map=selection.torch_device,
                    dtype=torch_dtype,
                    local_files_only=True,
                    low_cpu_mem_usage=True,
                    max_memory=_max_memory(settings, selection),
                    offload_folder=str(settings.temp_path),
                    trust_remote_code=False,
                    use_safetensors=True,
                )
                evaluator = getattr(model, "eval", None)
                if not callable(evaluator) or evaluator() is not model:
                    raise QwenEmbeddingBackendError(
                        "managed_embedding_runtime_incompatible",
                        "Managed embedding model does not expose the required evaluation mode.",
                    )
            backend = _TransformersQwenEmbeddingBackend(
                settings=settings,
                device=selection,
                libraries=libraries,
                model=model,
                tokenizer=tokenizer,
                host_memory_releaser=self._host_memory_releaser,
            )
            ownership_transferred = True
        except TorchPrecisionError as error:
            failure = QwenEmbeddingBackendError(error.code, str(error))
        except QwenEmbeddingBackendError as error:
            failure = QwenEmbeddingBackendError(error.code, str(error))
        except (QwenEmbeddingArtifactError, ResourceProbeError):
            failure = QwenEmbeddingBackendError(
                "managed_embedding_backend_unavailable",
                "Managed embedding backend prerequisites are unavailable.",
            )
        except Exception:
            failure = QwenEmbeddingBackendError(
                "managed_embedding_backend_unavailable",
                "Managed embedding backend could not be loaded.",
            )
        finally:
            if runtime_load_started and not ownership_transferred:
                evaluator = None
                model = None
                tokenizer = None
                if libraries is not None and selection is not None:
                    _release_runtime_allocations(
                        libraries,
                        selection,
                        self._host_memory_releaser,
                    )
        if failure is not None:
            raise failure from None
        if backend is None:
            raise QwenEmbeddingBackendError(
                "managed_embedding_backend_unavailable",
                "Managed embedding backend could not be loaded.",
            )
        return backend


class _TransformersQwenEmbeddingBackend:
    def __init__(
        self,
        *,
        settings: ManagedEmbeddingSettings,
        device: _DeviceSelection,
        libraries: QwenEmbeddingLibraries,
        model: object,
        tokenizer: object,
        host_memory_releaser: HostMemoryReleaser,
    ) -> None:
        self._settings = settings
        self._device = device
        self._libraries = libraries
        self._model: object | None = model
        self._tokenizer: object | None = tokenizer
        self._host_memory_releaser = host_memory_releaser
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=f"qwen-embedding-{device.torch_device.replace(':', '-')}",
        )
        self._closed = False

    async def encode(
        self,
        input_texts: Sequence[str],
        *,
        instruction: str | None,
    ) -> ManagedEmbeddingBackendResult:
        if self._closed:
            raise QwenEmbeddingBackendError(
                "managed_embedding_backend_closed",
                "Managed embedding backend is closed.",
            )
        texts = tuple(input_texts)
        return await asyncio.get_running_loop().run_in_executor(
            self._executor,
            self._encode_sync,
            texts,
            instruction,
        )

    def _encode_sync(
        self,
        input_texts: tuple[str, ...],
        instruction: str | None,
    ) -> ManagedEmbeddingBackendResult:
        with torch_tf32_scope(self._libraries.torch, self._settings.allow_tf32) as tf32:
            model = self._model
            tokenizer = self._tokenizer
            if self._closed or model is None or tokenizer is None:
                raise QwenEmbeddingBackendError(
                    "managed_embedding_backend_closed",
                    "Managed embedding backend is closed.",
                )
            if instruction is not None and not instruction.strip():
                raise QwenEmbeddingBackendError(
                    "managed_embedding_instruction_invalid",
                    "Managed embedding instruction is invalid.",
                )
            formatted = (
                input_texts
                if instruction is None
                else tuple(format_qwen_embedding_query(instruction, text) for text in input_texts)
            )
            try:
                tokenized = cast(Any, tokenizer)(
                    formatted,
                    max_length=self._settings.max_length_tokens,
                    padding=True,
                    return_tensors="pt",
                    truncation=True,
                )
                mover = getattr(tokenized, "to", None)
                if not callable(mover):
                    raise TypeError("tokenized batch is not movable")
                batch = cast(Mapping[str, Any], mover(self._device.torch_device))
                attention_mask = batch["attention_mask"]
                token_counts = tuple(
                    int(value)
                    for value in attention_mask.detach().to(device="cpu").sum(dim=1).tolist()
                )
                inference_mode = self._libraries.torch.inference_mode
                with inference_mode():
                    outputs = cast(Any, model)(**batch)
                hidden = outputs.last_hidden_state
                pooled = _last_token_pool(hidden, attention_mask, self._libraries.torch)
                truncated = pooled[:, : self._settings.dimensions].to(
                    dtype=self._libraries.torch.float32
                )
                normalized = self._libraries.torch.nn.functional.normalize(
                    truncated,
                    p=2,
                    dim=1,
                )
                cpu = normalized.detach().to(
                    device="cpu",
                    dtype=self._libraries.torch.float32,
                )
                rows = cpu.tolist()
                vectors = tuple(tuple(float(value) for value in row) for row in rows)
            except QwenEmbeddingBackendError:
                raise
            except Exception:
                raise QwenEmbeddingBackendError(
                    "managed_embedding_inference_failed",
                    "Managed embedding inference failed.",
                ) from None
            _validate_vectors(vectors, len(input_texts), self._settings.dimensions)
            if len(token_counts) != len(input_texts) or any(
                not 1 <= value <= self._settings.max_length_tokens for value in token_counts
            ):
                raise QwenEmbeddingBackendError(
                    "managed_embedding_output_invalid",
                    "Managed embedding tokenizer usage is invalid.",
                )
            return ManagedEmbeddingBackendResult(
                vectors=vectors,
                token_counts=token_counts,
                execution_precision={
                    "compute_dtype": self._settings.dtype,
                    "tf32": dict(tf32),
                    "precision_owner": torch_precision_ownership(
                        self._libraries.torch, self._settings.allow_tf32
                    ),
                    "tf32_environment": tf32_environment(self._settings.allow_tf32),
                },
            )

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._model = None
        self._tokenizer = None
        executor = self._executor
        loop = asyncio.get_running_loop()
        release_future = loop.run_in_executor(executor, self._release)
        release_cancelled = await _join_owned_future(release_future)
        release_error = release_future.exception()
        shutdown_task = asyncio.create_task(
            asyncio.to_thread(executor.shutdown, wait=True, cancel_futures=True)
        )
        shutdown_cancelled = await _join_owned_future(shutdown_task)
        shutdown_error = shutdown_task.exception()
        if release_error is not None:
            raise release_error
        if shutdown_error is not None:
            raise shutdown_error
        if release_cancelled or shutdown_cancelled:
            raise asyncio.CancelledError

    def _release(self) -> None:
        _release_runtime_allocations(
            self._libraries,
            self._device,
            self._host_memory_releaser,
        )


def _release_runtime_allocations(
    libraries: QwenEmbeddingLibraries,
    device: _DeviceSelection,
    host_memory_releaser: HostMemoryReleaser,
) -> None:
    """Release host and accelerator allocations owned by one load attempt."""

    gc.collect()
    if device.inventory_id is not None:
        cuda = getattr(libraries.torch, "cuda", None)
        if cuda is None:
            raise QwenEmbeddingBackendError(
                "managed_embedding_cleanup_failed",
                "Managed embedding CUDA cleanup is unavailable.",
            )
        with suppress(Exception):
            cuda.synchronize(device.inventory_id)
        clear_cublas = getattr(
            getattr(libraries.torch, "_C", None),
            "_cuda_clearCublasWorkspaces",
            None,
        )
        if not callable(clear_cublas):
            raise QwenEmbeddingBackendError(
                "managed_embedding_cleanup_failed",
                "Managed embedding CUDA workspace cleanup is unavailable.",
            )
        clear_cublas()
        cuda.empty_cache()
        if not allocator_is_zero(cuda, device.inventory_id):
            raise QwenEmbeddingBackendError(
                "managed_embedding_cleanup_failed",
                "Managed embedding CUDA allocator did not return to zero after release.",
            )
    host_memory_releaser()


async def _join_owned_future[T](future: asyncio.Future[T]) -> bool:
    """Join physical cleanup through repeated caller cancellation."""

    caller_cancelled = False
    while not future.done():
        try:
            await asyncio.shield(future)
        except asyncio.CancelledError:
            caller_cancelled = True
        except Exception:
            break
    return caller_cancelled


def _load_optional_libraries() -> QwenEmbeddingLibraries:
    try:
        torch = importlib.import_module("torch")
        require_owned_torch_precision(torch)
        transformers = importlib.import_module("transformers")
        auto_model = transformers.AutoModel
        auto_tokenizer = transformers.AutoTokenizer
        transformers_version = transformers.__version__
        torch_version = torch.__version__
        if not isinstance(transformers_version, str) or not isinstance(torch_version, str):
            raise TypeError("runtime version metadata is unavailable")
        return QwenEmbeddingLibraries(
            torch=torch,
            auto_model=auto_model,
            auto_tokenizer=auto_tokenizer,
            transformers_version=transformers_version,
            torch_version=torch_version,
        )
    except (AttributeError, ImportError, TypeError):
        raise QwenEmbeddingBackendError(
            "managed_embedding_runtime_unavailable",
            "Managed embedding optional runtime is unavailable.",
        ) from None


def _release_host_working_set() -> None:
    """Return unused physical pages after the model object has been released."""

    try:
        if sys.platform == "win32":
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            kernel32.SetProcessWorkingSetSize.argtypes = (
                ctypes.c_void_p,
                ctypes.c_size_t,
                ctypes.c_size_t,
            )
            kernel32.SetProcessWorkingSetSize.restype = ctypes.c_int
            process = kernel32.GetCurrentProcess()
            maximum = ctypes.c_size_t(-1).value
            if not kernel32.SetProcessWorkingSetSize(process, maximum, maximum):
                raise OSError(ctypes.get_last_error())
            return
        if sys.platform == "linux":
            library = ctypes.CDLL(None)
            trim = getattr(library, "malloc_trim", None)
            if not callable(trim):
                raise OSError
            trim.argtypes = (ctypes.c_size_t,)
            trim.restype = ctypes.c_int
            trim(0)
            return
        raise OSError
    except (AttributeError, OSError, TypeError, ValueError):
        raise QwenEmbeddingBackendError(
            "managed_embedding_cleanup_failed",
            "Managed embedding host-memory cleanup is unavailable.",
        ) from None


def _validate_libraries(
    libraries: QwenEmbeddingLibraries,
    settings: ManagedEmbeddingSettings,
    selection: _DeviceSelection,
) -> None:
    if (
        libraries.transformers_version != QWEN3_EMBEDDING_TRANSFORMERS_VERSION
        or not libraries.torch_version.startswith(QWEN3_EMBEDDING_TORCH_VERSION_PREFIX)
    ):
        raise QwenEmbeddingBackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding optional runtime versions are incompatible.",
        )
    if (
        not QWEN3_EMBEDDING_MIN_DIMENSIONS
        <= settings.dimensions
        <= (QWEN3_EMBEDDING_MAX_DIMENSIONS)
    ):
        raise QwenEmbeddingBackendError(
            "managed_embedding_dimensions_unsupported",
            "Managed embedding dimensions are unsupported by the approved artifact.",
        )
    if settings.attention_implementation == "flash_attention_2" and (
        selection.inventory_id is None or settings.dtype == "float32"
    ):
        raise QwenEmbeddingBackendError(
            "managed_embedding_attention_unsupported",
            "Managed embedding attention configuration is unsupported on this device.",
        )
    if selection.inventory_id is None:
        return
    cuda = getattr(libraries.torch, "cuda", None)
    clear_cublas = getattr(
        getattr(libraries.torch, "_C", None),
        "_cuda_clearCublasWorkspaces",
        None,
    )
    if (
        cuda is None
        or not callable(getattr(cuda, "is_available", None))
        or not cuda.is_available()
        or not callable(getattr(cuda, "device_count", None))
        or cuda.device_count() <= selection.inventory_id
        or not callable(clear_cublas)
    ):
        raise QwenEmbeddingBackendError(
            "managed_embedding_device_unavailable",
            "Managed embedding CUDA device is unavailable in the selected runtime.",
        )

    try:
        validate_device_dtype(libraries.torch, selection.torch_device, settings.dtype)
    except RuntimeError as error:
        raise QwenEmbeddingBackendError(
            "managed_embedding_dtype_unsupported", str(error)
        ) from error


def _parse_device(device_id: str) -> _DeviceSelection:
    if device_id == "cpu":
        return _DeviceSelection(torch_device="cpu", inventory_id=None)
    matched = _CUDA_DEVICE.fullmatch(device_id)
    if matched is None:
        raise QwenEmbeddingBackendError(
            "managed_embedding_device_invalid",
            "Managed embedding device identifier is invalid.",
        )
    index = int(matched.group(1))
    return _DeviceSelection(torch_device=f"cuda:{index}", inventory_id=index)


def _admit_resources(
    settings: ManagedEmbeddingSettings,
    selection: _DeviceSelection,
    inventory: ResourceInventory,
) -> None:
    weight_bytes = QWEN3_EMBEDDING_MODEL_WEIGHT_BYTES
    if settings.dtype == "float32":
        weight_bytes *= 2
    if (
        inventory.host.available_bytes < settings.max_ram_bytes
        or settings.max_ram_bytes < weight_bytes
    ):
        raise QwenEmbeddingBackendError(
            "managed_embedding_ram_unavailable",
            "Managed embedding host RAM budget is unavailable or insufficient.",
        )
    if selection.inventory_id is None:
        return
    budget = settings.vram_budget_bytes(f"CUDA{selection.inventory_id}")
    by_id = {item.device_id: item for item in inventory.devices}
    device = by_id.get(selection.inventory_id)
    if (
        device is None
        or budget < weight_bytes
        or not admit_free(budget, settings.resources.gpu_reserve_bytes, device.available_bytes)
    ):
        raise QwenEmbeddingBackendError(
            "managed_embedding_vram_unavailable",
            "Managed embedding device VRAM budget is unavailable or insufficient.",
        )


def _max_memory(
    settings: ManagedEmbeddingSettings,
    selection: _DeviceSelection,
) -> dict[str | int, int]:
    if selection.inventory_id is None:
        return {"cpu": settings.max_ram_bytes}
    return {
        selection.inventory_id: settings.vram_budget_bytes(f"CUDA{selection.inventory_id}"),
        "cpu": settings.max_ram_bytes,
    }


def format_qwen_embedding_query(instruction: str, query: str) -> str:
    """Render the pinned Qwen query instruction for managed or external execution."""

    return f"Instruct: {instruction.strip()}\nQuery:{query}"


def _last_token_pool(hidden: Any, attention_mask: Any, torch: ModuleType) -> Any:
    left_padded = bool((attention_mask[:, -1].sum() == attention_mask.shape[0]).item())
    if left_padded:
        return hidden[:, -1]
    sequence_lengths = attention_mask.sum(dim=1) - 1
    batch_size = hidden.shape[0]
    indices = torch.arange(batch_size, device=hidden.device)
    return hidden[indices, sequence_lengths]


def _validate_vectors(
    vectors: tuple[tuple[float, ...], ...],
    expected_count: int,
    expected_dimensions: int,
) -> None:
    if len(vectors) != expected_count or any(
        len(vector) != expected_dimensions for vector in vectors
    ):
        raise QwenEmbeddingBackendError(
            "managed_embedding_output_invalid",
            "Managed embedding output shape is invalid.",
        )
    for vector in vectors:
        if any(not math.isfinite(value) for value in vector):
            raise QwenEmbeddingBackendError(
                "managed_embedding_output_invalid",
                "Managed embedding output contains a non-finite value.",
            )
        norm = math.sqrt(sum(value * value for value in vector))
        if not math.isclose(norm, 1.0, rel_tol=1e-5, abs_tol=1e-6):
            raise QwenEmbeddingBackendError(
                "managed_embedding_output_invalid",
                "Managed embedding output is not normalized.",
            )


__all__ = [
    "QWEN3_EMBEDDING_MAX_DIMENSIONS",
    "QWEN3_EMBEDDING_MIN_DIMENSIONS",
    "QwenEmbeddingBackendError",
    "QwenEmbeddingLibraries",
    "TransformersQwenEmbeddingBackendFactory",
    "format_qwen_embedding_query",
]

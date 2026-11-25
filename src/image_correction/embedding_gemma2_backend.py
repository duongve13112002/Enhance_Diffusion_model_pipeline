"""Concrete offline Transformers backend for the managed EmbeddingGemma 2 family.

The backend runs only in the separate ``.venv-embedding-gemma2`` environment, which pins
``transformers==5.19.0``, the first release with ``embedding_gemma2`` (N060 section 3).
It loads the verified snapshot with ``audio_config=None``, and with
``vision_config=None`` when images are disabled, so the audio tower and its weights are
never built. Role prompts come from the verified ``config_sentence_transformers.json``
and are applied here; images take no prefix. Pooling follows the snapshot's
``1_Pooling`` module: the mean over every non-padding token, prompt included. Then the
configured Matryoshka slice, float32 L2 renormalisation and a finite unit-norm check
(N060 sections 2 and 8).

One worker owns one device and one executor thread; there is no model sharding (the
model is under 1 GiB per worker). The release sequence is the Qwen backend's.
"""

from __future__ import annotations

import asyncio
import gc
import importlib
import inspect
import math
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Final, Protocol, cast

from .embedding_families import (
    EMBEDDINGGEMMA2_DIMENSIONS,
    EMBEDDINGGEMMA2_DTYPES,
    EMBEDDINGGEMMA2_FAMILY,
    EMBEDDINGGEMMA2_MAX_LENGTH_TOKENS,
    EMBEDDINGGEMMA2_NATIVE_DIMENSIONS,
)
from .embedding_gemma2_artifacts import (
    EmbeddingGemma2ArtifactError,
    EmbeddingGemma2Pooling,
    EmbeddingGemma2Prompts,
    load_embeddinggemma2_pooling,
    load_embeddinggemma2_prompts,
    verify_embeddinggemma2_snapshot,
)
from .embedding_inputs import EmbeddingImage
from .embedding_resources import allocator_is_zero
from .managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingRole,
    ManagedEmbeddingSettings,
)
from .qwen_embedding_backend import (
    QwenEmbeddingBackendError,
    _DeviceSelection,
    _join_owned_future,
    _max_memory,
    _parse_device,
    _release_host_working_set,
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

# Runtime pins of requirements-embedding-gemma2.txt; 5.17.0 has no embedding_gemma2.
EMBEDDINGGEMMA2_TRANSFORMERS_VERSION: Final = "5.19.0"
EMBEDDINGGEMMA2_TORCH_VERSION_PREFIX: Final = "2.14.0"
# Artifact-bound bf16 weight bytes of the loaded components, from the safetensors header
# (N060 section 2): text plus image, and text only. float32 doubles them.
EMBEDDINGGEMMA2_TEXT_IMAGE_WEIGHT_BYTES: Final = 877_520_944
EMBEDDINGGEMMA2_TEXT_ONLY_WEIGHT_BYTES: Final = 542_005_296
# Artifact-bound identities of the classes the pinned transformers resolves.
_MODEL_TYPE: Final = "embedding_gemma2"
_MODEL_CLASS: Final = "EmbeddingGemma2Model"
_PROCESSOR_CLASS: Final = "EmbeddingGemma2Processor"
# The forward arguments each role must supply; anything else outside the forward
# signature fails closed instead of reaching the language model through ``**kwargs``.
_TEXT_KEYS: Final = frozenset({"input_ids", "attention_mask"})
_IMAGE_KEYS: Final = frozenset(
    {"input_ids", "attention_mask", "pixel_values", "image_position_ids"}
)
# Floating inputs that must match the model dtype before the vision tower.
_FLOATING_KEYS: Final = frozenset({"pixel_values"})
# Safety-bound tolerance of the unit-norm check (the Qwen backend's value).
_UNIT_NORM_REL_TOL: Final = 1e-5
_UNIT_NORM_ABS_TOL: Final = 1e-6


class EmbeddingGemma2BackendError(RuntimeError):
    """A fixed, input-free backend startup or inference failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _PretrainedLoader(Protocol):
    @classmethod
    def from_pretrained(cls, path: str, **kwargs: object) -> object: ...


@dataclass(frozen=True, slots=True)
class EmbeddingGemma2Libraries:
    """Validated optional-library surface injected into the backend."""

    torch: ModuleType
    auto_config: type[_PretrainedLoader]
    auto_model: type[_PretrainedLoader]
    auto_processor: type[_PretrainedLoader]
    transformers_version: str
    torch_version: str


ArtifactVerifier = Callable[[ManagedEmbeddingSettings], Path]
PromptLoader = Callable[[ManagedEmbeddingSettings], EmbeddingGemma2Prompts]
PoolingLoader = Callable[[ManagedEmbeddingSettings], EmbeddingGemma2Pooling]
LibraryLoader = Callable[[], EmbeddingGemma2Libraries]
CudaEnvironmentValidator = Callable[[], None]
HostMemoryReleaser = Callable[[], None]


class TransformersEmbeddingGemma2BackendFactory:
    """Verify, admit and lazily load one exact EmbeddingGemma 2 worker per device."""

    def __init__(
        self,
        *,
        artifact_verifier: ArtifactVerifier = verify_embeddinggemma2_snapshot,
        prompt_loader: PromptLoader = load_embeddinggemma2_prompts,
        pooling_loader: PoolingLoader = load_embeddinggemma2_pooling,
        library_loader: LibraryLoader | None = None,
        resource_probe: ResourceInventoryProbe = discover_resource_inventory,
        cuda_environment_validator: CudaEnvironmentValidator = validate_managed_cuda_environment,
        host_memory_releaser: HostMemoryReleaser | None = None,
    ) -> None:
        self._artifact_verifier = artifact_verifier
        self._prompt_loader = prompt_loader
        self._pooling_loader = pooling_loader
        self._library_loader = library_loader or _load_optional_libraries
        self._resource_probe = resource_probe
        self._cuda_environment_validator = cuda_environment_validator
        self._host_memory_releaser = host_memory_releaser or _release_host_working_set
        self._preloaded: EmbeddingGemma2Libraries | None = None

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
    ) -> EmbeddingGemma2Backend:
        if not isinstance(settings, ManagedEmbeddingSettings):
            raise TypeError("settings must be ManagedEmbeddingSettings")
        if settings.family != EMBEDDINGGEMMA2_FAMILY:
            raise EmbeddingGemma2BackendError(
                "managed_embedding_family_invalid",
                "Managed embedding settings do not select the embeddinggemma2 family.",
            )
        if device_id not in settings.device_ids:
            raise EmbeddingGemma2BackendError(
                "managed_embedding_device_invalid",
                "Managed embedding device is not present in the configured topology.",
            )
        return await asyncio.to_thread(self._load, settings, device_id)

    def _load(self, settings: ManagedEmbeddingSettings, device_id: str) -> EmbeddingGemma2Backend:
        selection: _DeviceSelection | None = None
        libraries: EmbeddingGemma2Libraries | None = None
        model: object | None = None
        processor: object | None = None
        evaluator: Callable[[], object] | None = None
        runtime_load_started = False
        ownership_transferred = False
        backend: EmbeddingGemma2Backend | None = None
        failure: EmbeddingGemma2BackendError | None = None
        try:
            selection = _parse_device(device_id)
            tf32_environment(settings.allow_tf32)
            snapshot = self._artifact_verifier(settings)
            prompts = self._prompt_loader(settings)
            pooling = self._pooling_loader(settings)
            _validate_snapshot_modules(settings, prompts, pooling)
            if selection.inventory_id is not None:
                self._cuda_environment_validator()
            inventory = self._resource_probe(
                settings.resource_probe_timeout_seconds,
                selection.inventory_id is not None,
            )
            images_enabled = "image" in settings.modalities
            _admit_resources(settings, selection, inventory, images_enabled=images_enabled)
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
                raise EmbeddingGemma2BackendError(
                    "managed_embedding_runtime_incompatible",
                    "Managed embedding dtype is unavailable in the selected runtime.",
                )
            runtime_load_started = True
            # audio_config=None never builds the audio tower; its weights in the file
            # are skipped by the model's _keys_to_ignore_on_load_unexpected (N060 3).
            config_overrides: dict[str, object] = {"audio_config": None}
            if not images_enabled:
                config_overrides["vision_config"] = None
            with torch_tf32_scope(libraries.torch, settings.allow_tf32):
                config = libraries.auto_config.from_pretrained(
                    str(snapshot),
                    cache_dir=str(settings.cache_path),
                    local_files_only=True,
                    trust_remote_code=False,
                    **config_overrides,
                )
                _validate_config(config, images_enabled=images_enabled)
                processor = libraries.auto_processor.from_pretrained(
                    str(snapshot),
                    cache_dir=str(settings.cache_path),
                    local_files_only=True,
                    trust_remote_code=False,
                )
                if type(processor).__name__ != _PROCESSOR_CLASS:
                    raise EmbeddingGemma2BackendError(
                        "managed_embedding_runtime_incompatible",
                        "Managed embedding processor class is not the approved processor.",
                    )
                model = libraries.auto_model.from_pretrained(
                    str(snapshot),
                    config=config,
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
                    raise EmbeddingGemma2BackendError(
                        "managed_embedding_runtime_incompatible",
                        "Managed embedding model does not expose the required evaluation mode.",
                    )
                forward_parameters = _validate_model(model, images_enabled=images_enabled)
            backend = EmbeddingGemma2Backend(
                settings=settings,
                device=selection,
                libraries=libraries,
                model=model,
                processor=processor,
                prompts=prompts,
                forward_parameters=forward_parameters,
                torch_dtype=torch_dtype,
                host_memory_releaser=self._host_memory_releaser,
            )
            ownership_transferred = True
        except TorchPrecisionError as error:
            failure = EmbeddingGemma2BackendError(error.code, str(error))
        except EmbeddingGemma2BackendError as error:
            failure = EmbeddingGemma2BackendError(error.code, str(error))
        except QwenEmbeddingBackendError as error:
            # The shared device parser and host releaser raise the Qwen error type.
            failure = EmbeddingGemma2BackendError(error.code, str(error))
        except (EmbeddingGemma2ArtifactError, ResourceProbeError):
            failure = EmbeddingGemma2BackendError(
                "managed_embedding_backend_unavailable",
                "Managed embedding backend prerequisites are unavailable.",
            )
        except Exception:
            failure = EmbeddingGemma2BackendError(
                "managed_embedding_backend_unavailable",
                "Managed embedding backend could not be loaded.",
            )
        finally:
            if runtime_load_started and not ownership_transferred:
                evaluator = None
                model = None
                processor = None
                if libraries is not None and selection is not None:
                    _release_runtime_allocations(
                        libraries.torch,
                        selection,
                        self._host_memory_releaser,
                    )
        if failure is not None:
            raise failure from None
        if backend is None:
            raise EmbeddingGemma2BackendError(
                "managed_embedding_backend_unavailable",
                "Managed embedding backend could not be loaded.",
            )
        return backend


class EmbeddingGemma2Backend:
    """One loaded EmbeddingGemma 2 worker; it owns its prompts and selects them by role."""

    def __init__(
        self,
        *,
        settings: ManagedEmbeddingSettings,
        device: _DeviceSelection,
        libraries: EmbeddingGemma2Libraries,
        model: object,
        processor: object,
        prompts: EmbeddingGemma2Prompts,
        forward_parameters: frozenset[str],
        torch_dtype: object,
        host_memory_releaser: HostMemoryReleaser,
    ) -> None:
        self._settings = settings
        self._device = device
        self._libraries = libraries
        self._model: object | None = model
        self._processor: object | None = processor
        self._prompts = prompts
        self._forward_parameters = forward_parameters
        self._torch_dtype = torch_dtype
        self._host_memory_releaser = host_memory_releaser
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=f"gemma2-embedding-{device.torch_device.replace(':', '-')}",
        )
        self._closed = False

    async def encode(
        self,
        input_texts: Sequence[str],
        *,
        instruction: str | None,
    ) -> ManagedEmbeddingBackendResult:
        """Refuse the instruction-based Qwen call: this family selects prompts by role."""

        raise EmbeddingGemma2BackendError(
            "managed_embedding_role_required",
            "The embeddinggemma2 backend embeds only through encode_role.",
        )

    async def encode_role(
        self,
        inputs: Sequence[object],
        *,
        role: ManagedEmbeddingRole,
    ) -> ManagedEmbeddingBackendResult:
        if self._closed:
            raise EmbeddingGemma2BackendError(
                "managed_embedding_backend_closed",
                "Managed embedding backend is closed.",
            )
        values = tuple(inputs)
        _validate_role_inputs(values, role, self._settings)
        return await asyncio.get_running_loop().run_in_executor(
            self._executor,
            self._encode_sync,
            values,
            role,
        )

    def _encode_sync(
        self,
        inputs: tuple[object, ...],
        role: ManagedEmbeddingRole,
    ) -> ManagedEmbeddingBackendResult:
        with torch_tf32_scope(self._libraries.torch, self._settings.allow_tf32) as tf32:
            model = self._model
            processor = self._processor
            if self._closed or model is None or processor is None:
                raise EmbeddingGemma2BackendError(
                    "managed_embedding_backend_closed",
                    "Managed embedding backend is closed.",
                )
            torch = self._libraries.torch
            try:
                if role == "image":
                    # One image per sample (max_images_per_input is 1); with text=None the
                    # processor builds each sample's placeholder text, and images take no
                    # prompt prefix (N060 section 7).
                    encoded = cast(Any, processor)(
                        images=[[cast(EmbeddingImage, item).pixels] for item in inputs],
                        max_soft_tokens=self._settings.image_max_soft_tokens,
                        return_tensors="pt",
                    )
                    required = _IMAGE_KEYS
                else:
                    prompt = self._prompts.query if role == "query" else self._prompts.document
                    encoded = cast(Any, processor)(
                        text=[prompt + cast(str, item) for item in inputs],
                        max_length=self._settings.max_length_tokens,
                        padding=True,
                        return_tensors="pt",
                        truncation=True,
                    )
                    required = _TEXT_KEYS
                batch = _forward_batch(
                    encoded,
                    unused=tuple(getattr(processor, "unused_input_names", ())),
                    allowed=self._forward_parameters,
                    required=required,
                )
                moved = {
                    name: (
                        value.to(device=self._device.torch_device, dtype=self._torch_dtype)
                        if name in _FLOATING_KEYS
                        else value.to(device=self._device.torch_device)
                    )
                    for name, value in batch.items()
                }
                attention_mask = moved["attention_mask"]
                token_counts = tuple(
                    int(value)
                    for value in attention_mask.detach().to(device="cpu").sum(dim=1).tolist()
                )
                with torch.inference_mode():
                    outputs = cast(Any, model)(**moved)
                pooled = masked_mean_pool(outputs.last_hidden_state, attention_mask, torch)
                normalized = slice_and_normalize(pooled, self._settings.dimensions, torch)
                rows = normalized.detach().to(device="cpu", dtype=torch.float32).tolist()
                vectors = tuple(tuple(float(value) for value in row) for row in rows)
            except EmbeddingGemma2BackendError:
                raise
            except Exception:
                raise EmbeddingGemma2BackendError(
                    "managed_embedding_inference_failed",
                    "Managed embedding inference failed.",
                ) from None
            validate_unit_vectors(vectors, len(inputs), self._settings.dimensions)
            if len(token_counts) != len(inputs) or any(
                not 1 <= value <= self._settings.max_length_tokens for value in token_counts
            ):
                raise EmbeddingGemma2BackendError(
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
        self._processor = None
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
            self._libraries.torch,
            self._device,
            self._host_memory_releaser,
        )


def masked_mean_pool(hidden: Any, attention_mask: Any, torch: ModuleType) -> Any:
    """Mean of the token embeddings over the attention mask, computed in float32.

    The snapshot's pooling includes the prompt tokens (``include_prompt: true``), so
    every non-padding token counts. An all-padding row cannot occur (the prompt or the
    image placeholders are always present) and fails the token-count check.
    """

    values = hidden.to(dtype=torch.float32)
    weights = attention_mask.to(device=values.device, dtype=torch.float32).unsqueeze(-1)
    summed = (values * weights).sum(dim=1)
    counts = weights.sum(dim=1).clamp(min=1.0)
    return summed / counts


def slice_and_normalize(pooled: Any, dimensions: int, torch: ModuleType) -> Any:
    """Keep the first ``dimensions`` Matryoshka components, then L2-renormalise in float32.

    Slicing a unit vector does not keep unit length, so the renormalisation follows the
    slice (model card; N060 section 8).
    """

    sliced = pooled[:, :dimensions].to(dtype=torch.float32)
    return torch.nn.functional.normalize(sliced, p=2, dim=1)


def validate_unit_vectors(
    vectors: tuple[tuple[float, ...], ...],
    expected_count: int,
    expected_dimensions: int,
) -> None:
    """Fail closed unless every vector has the served shape, finite values and unit norm."""

    if len(vectors) != expected_count or any(
        len(vector) != expected_dimensions for vector in vectors
    ):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_output_invalid",
            "Managed embedding output shape is invalid.",
        )
    for vector in vectors:
        if any(not math.isfinite(value) for value in vector):
            raise EmbeddingGemma2BackendError(
                "managed_embedding_output_invalid",
                "Managed embedding output contains a non-finite value.",
            )
        norm = math.sqrt(sum(value * value for value in vector))
        if not math.isclose(norm, 1.0, rel_tol=_UNIT_NORM_REL_TOL, abs_tol=_UNIT_NORM_ABS_TOL):
            raise EmbeddingGemma2BackendError(
                "managed_embedding_output_invalid",
                "Managed embedding output is not normalized.",
            )


def _forward_batch(
    encoded: object,
    *,
    unused: tuple[str, ...],
    allowed: frozenset[str],
    required: frozenset[str],
) -> dict[str, Any]:
    """Keep only processor outputs the model forward declares; fail closed otherwise.

    The processor's documented bookkeeping keys (``unused_input_names``) are dropped. Any
    other key outside the forward signature would reach the language model through
    ``**kwargs`` (N060 section 3), so it is refused rather than passed or dropped.
    """

    items = getattr(encoded, "items", None)
    if not callable(items):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding processor output is not a mapping.",
        )
    batch = {
        str(name): value
        for name, value in cast(Mapping[str, Any], encoded).items()
        if name not in unused
    }
    if not required <= batch.keys() or not batch.keys() <= allowed:
        raise EmbeddingGemma2BackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding processor output does not match the model forward signature.",
        )
    return batch


def _validate_role_inputs(
    values: tuple[object, ...],
    role: ManagedEmbeddingRole,
    settings: ManagedEmbeddingSettings,
) -> None:
    if not values or len(values) > settings.max_batch_inputs:
        raise EmbeddingGemma2BackendError(
            "managed_embedding_invalid_input",
            "Embedding input count is outside its configured bound.",
        )
    if role == "image":
        valid = "image" in settings.modalities and all(
            isinstance(value, EmbeddingImage) for value in values
        )
    elif role in {"query", "document"}:
        valid = all(isinstance(value, str) and value.strip() for value in values)
    else:
        valid = False
    if not valid:
        raise EmbeddingGemma2BackendError(
            "managed_embedding_invalid_input",
            "Embedding inputs do not match the requested role.",
        )


def _validate_snapshot_modules(
    settings: ManagedEmbeddingSettings,
    prompts: EmbeddingGemma2Prompts,
    pooling: EmbeddingGemma2Pooling,
) -> None:
    if (
        prompts.query_prompt_name != settings.query_prompt_name
        or prompts.document_prompt_name != settings.document_prompt_name
        or not prompts.query
        or not prompts.document
    ):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_prompts_invalid",
            "Managed embedding prompts do not match the configured prompt names.",
        )
    if (
        pooling.pooling_mode != "mean"
        or pooling.include_prompt is not True
        or pooling.embedding_dimension != EMBEDDINGGEMMA2_NATIVE_DIMENSIONS
    ):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding snapshot declares an unsupported pooling.",
        )


def _validate_config(config: object, *, images_enabled: bool) -> None:
    vision_config = getattr(config, "vision_config", None)
    if (
        getattr(config, "model_type", None) != _MODEL_TYPE
        or getattr(config, "audio_config", "absent") is not None
        or (vision_config is None) is images_enabled
    ):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding configuration does not match the requested modalities.",
        )


def _validate_model(model: object, *, images_enabled: bool) -> frozenset[str]:
    """Check the loaded components and return the forward's named parameters."""

    has_vision = getattr(model, "vision_tower", None) is not None
    if (
        type(model).__name__ != _MODEL_CLASS
        or getattr(model, "audio_tower", "absent") is not None
        or getattr(model, "embed_audio", "absent") is not None
        or has_vision is not images_enabled
    ):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding model components do not match the requested modalities.",
        )
    forward = getattr(model, "forward", None)
    if not callable(forward):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding model has no forward method.",
        )
    parameters = frozenset(
        name
        for name, parameter in inspect.signature(forward).parameters.items()
        if parameter.kind
        in {inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY}
    )
    needed = _IMAGE_KEYS if images_enabled else _TEXT_KEYS
    if not needed <= parameters:
        raise EmbeddingGemma2BackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding model forward does not accept the required inputs.",
        )
    return parameters


def _release_runtime_allocations(
    torch: ModuleType,
    device: _DeviceSelection,
    host_memory_releaser: HostMemoryReleaser,
) -> None:
    """Release host and accelerator allocations owned by one load attempt.

    The same sequence as the Qwen backend: collect, synchronize, clear the cuBLAS
    workspaces, empty the caching allocator, then trim the host working set.
    """

    gc.collect()
    if device.inventory_id is not None:
        cuda = getattr(torch, "cuda", None)
        if cuda is None:
            raise EmbeddingGemma2BackendError(
                "managed_embedding_cleanup_failed",
                "Managed embedding CUDA cleanup is unavailable.",
            )
        with suppress(Exception):
            cuda.synchronize(device.inventory_id)
        clear_cublas = getattr(getattr(torch, "_C", None), "_cuda_clearCublasWorkspaces", None)
        if not callable(clear_cublas):
            raise EmbeddingGemma2BackendError(
                "managed_embedding_cleanup_failed",
                "Managed embedding CUDA workspace cleanup is unavailable.",
            )
        clear_cublas()
        cuda.empty_cache()
        if not allocator_is_zero(cuda, device.inventory_id):
            raise EmbeddingGemma2BackendError(
                "managed_embedding_cleanup_failed",
                "Managed embedding CUDA allocator did not return to zero after release.",
            )
    host_memory_releaser()


def _load_optional_libraries() -> EmbeddingGemma2Libraries:
    try:
        torch = importlib.import_module("torch")
        require_owned_torch_precision(torch)
        transformers = importlib.import_module("transformers")
        transformers_version = transformers.__version__
        torch_version = torch.__version__
        if not isinstance(transformers_version, str) or not isinstance(torch_version, str):
            raise TypeError("runtime version metadata is unavailable")
        return EmbeddingGemma2Libraries(
            torch=torch,
            auto_config=transformers.AutoConfig,
            auto_model=transformers.AutoModel,
            auto_processor=transformers.AutoProcessor,
            transformers_version=transformers_version,
            torch_version=torch_version,
        )
    except (AttributeError, ImportError, TypeError):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_runtime_unavailable",
            "Managed embedding optional runtime is unavailable.",
        ) from None


def _validate_libraries(
    libraries: EmbeddingGemma2Libraries,
    settings: ManagedEmbeddingSettings,
    selection: _DeviceSelection,
) -> None:
    if (
        libraries.transformers_version != EMBEDDINGGEMMA2_TRANSFORMERS_VERSION
        or not libraries.torch_version.startswith(EMBEDDINGGEMMA2_TORCH_VERSION_PREFIX)
    ):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding optional runtime versions are incompatible.",
        )
    if settings.dtype not in EMBEDDINGGEMMA2_DTYPES:
        # The model card rules out float16: activations overflow to NaN.
        raise EmbeddingGemma2BackendError(
            "managed_embedding_dtype_unsupported",
            "Managed embedding dtype is unsupported by the approved artifact.",
        )
    if settings.dimensions not in EMBEDDINGGEMMA2_DIMENSIONS:
        raise EmbeddingGemma2BackendError(
            "managed_embedding_dimensions_unsupported",
            "Managed embedding dimensions are unsupported by the approved artifact.",
        )
    if not 1 <= settings.max_length_tokens <= EMBEDDINGGEMMA2_MAX_LENGTH_TOKENS:
        raise EmbeddingGemma2BackendError(
            "managed_embedding_length_unsupported",
            "Managed embedding token limit exceeds the approved artifact's context.",
        )
    if "image" in settings.modalities and settings.image_max_soft_tokens is None:
        raise EmbeddingGemma2BackendError(
            "managed_embedding_image_settings_invalid",
            "Managed embedding image settings are incomplete.",
        )
    if settings.attention_implementation == "flash_attention_2" and (
        selection.inventory_id is None or settings.dtype == "float32"
    ):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_attention_unsupported",
            "Managed embedding attention configuration is unsupported on this device.",
        )
    if selection.inventory_id is None:
        return
    cuda = getattr(libraries.torch, "cuda", None)
    clear_cublas = getattr(
        getattr(libraries.torch, "_C", None), "_cuda_clearCublasWorkspaces", None
    )
    if (
        cuda is None
        or not callable(getattr(cuda, "is_available", None))
        or not cuda.is_available()
        or not callable(getattr(cuda, "device_count", None))
        or cuda.device_count() <= selection.inventory_id
        or not callable(clear_cublas)
    ):
        raise EmbeddingGemma2BackendError(
            "managed_embedding_device_unavailable",
            "Managed embedding CUDA device is unavailable in the selected runtime.",
        )

    try:
        validate_device_dtype(libraries.torch, selection.torch_device, settings.dtype)
    except RuntimeError as error:
        raise EmbeddingGemma2BackendError(
            "managed_embedding_dtype_unsupported", str(error)
        ) from error


def _admit_resources(
    settings: ManagedEmbeddingSettings,
    selection: _DeviceSelection,
    inventory: ResourceInventory,
    *,
    images_enabled: bool,
) -> None:
    weight_bytes = (
        EMBEDDINGGEMMA2_TEXT_IMAGE_WEIGHT_BYTES
        if images_enabled
        else EMBEDDINGGEMMA2_TEXT_ONLY_WEIGHT_BYTES
    )
    if settings.dtype == "float32":
        weight_bytes *= 2
    if (
        inventory.host.available_bytes < settings.max_ram_bytes
        or settings.max_ram_bytes < weight_bytes
    ):
        raise EmbeddingGemma2BackendError(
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
        raise EmbeddingGemma2BackendError(
            "managed_embedding_vram_unavailable",
            "Managed embedding device VRAM budget is unavailable or insufficient.",
        )


__all__ = [
    "EMBEDDINGGEMMA2_TEXT_IMAGE_WEIGHT_BYTES",
    "EMBEDDINGGEMMA2_TEXT_ONLY_WEIGHT_BYTES",
    "EMBEDDINGGEMMA2_TORCH_VERSION_PREFIX",
    "EMBEDDINGGEMMA2_TRANSFORMERS_VERSION",
    "EmbeddingGemma2Backend",
    "EmbeddingGemma2BackendError",
    "EmbeddingGemma2Libraries",
    "TransformersEmbeddingGemma2BackendFactory",
    "masked_mean_pool",
    "slice_and_normalize",
    "validate_unit_vectors",
]

"""Concrete offline Transformers backend for the managed Qwen3-VL-Embedding-2B family.

The backend runs in the project ``.venv`` on plain ``transformers`` (``Qwen3VLModel`` and
``Qwen3VLProcessor``); it needs neither sentence-transformers nor ``qwen-vl-utils`` and never
executes the ``scripts/qwen3_vl_embedding.py`` of the snapshot. It follows the card:
a chat turn whose system message is the instruction, a user turn holding the text or one
image, the generation prompt appended, right padding, the hidden state of the last
non-padding token, the configured Matryoshka slice, then float32 L2 renormalisation
(decision 558; T-VL-EMBED research evidence). Queries use the configured instruction;
documents and images use the snapshot's default instruction.

One worker owns one device and one executor thread; there is no model sharding. The
release sequence is the Gemma and Qwen backends' (collect, synchronize, clear workspaces,
empty the allocator, trim the host working set).
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import math
import re
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Final, Protocol, cast

from .embedding_families import (
    QWEN3_VL_DEFAULT_INSTRUCTION,
    QWEN3_VL_DTYPES,
    QWEN3_VL_EMBEDDING_FAMILY,
    QWEN3_VL_MAX_LENGTH_TOKENS,
    QWEN3_VL_MIN_DIMENSIONS,
    QWEN3_VL_MIN_IMAGE_PIXELS,
    QWEN3_VL_NATIVE_DIMENSIONS,
    QWEN3_VL_PIXELS_PER_TOKEN,
    QWEN3_VL_RESIZE_FACTOR,
    qwen3_vl_system_prompt,
)
from .embedding_gemma2_backend import (
    EmbeddingGemma2BackendError,
    _forward_batch,
    _release_runtime_allocations,
    _validate_role_inputs,
    slice_and_normalize,
    validate_unit_vectors,
)
from .embedding_inputs import EmbeddingImage
from .managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingRole,
    ManagedEmbeddingSettings,
)
from .qwen3_vl_embedding_artifacts import (
    Qwen3VLEmbeddingArtifactError,
    Qwen3VLSnapshotContract,
    load_qwen3_vl_snapshot_contract,
    verify_qwen3_vl_embedding_snapshot,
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

# Runtime pins of the qualified project ``.venv`` (T-VL-EMBED research evidence): the
# release that was checked to ship ``qwen3_vl`` and the torch line it runs on.
QWEN3_VL_TRANSFORMERS_VERSION: Final = "5.17.0"
QWEN3_VL_TORCH_VERSION_PREFIX: Final = "2.14.0"
# Artifact-bound bf16 weight bytes of ``model.safetensors`` (manifest); float32 doubles them.
QWEN3_VL_WEIGHT_BYTES: Final = 4_255_140_312
# Artifact-bound identities of the classes the pinned transformers resolves.
_MODEL_TYPE: Final = "qwen3_vl"
_MODEL_CLASS: Final = "Qwen3VLModel"
_PROCESSOR_CLASS: Final = "Qwen3VLProcessor"
# Artifact-bound pooling of ``1_Pooling/config.json``.
_POOLING_MODE: Final = "lasttoken"
_TEXT_KEYS: Final = frozenset({"input_ids", "attention_mask"})
# ``mm_token_type_ids`` drives the multimodal RoPE; the forward refuses image input without it.
_IMAGE_KEYS: Final = frozenset(
    {"input_ids", "attention_mask", "pixel_values", "image_grid_thw", "mm_token_type_ids"}
)
_FLOATING_KEYS: Final = frozenset({"pixel_values"})
# Card image path (``scripts/qwen3_vl_embedding.py``: ``process_vision_info(...,
# image_patch_size=16)`` then ``processor(..., do_resize=False)``): the resize grid is a
# multiple of patch 16 x spatial merge 2, and the aspect ratio is bounded.
_MAX_ASPECT_RATIO: Final = 200
# Protocol-bound parser: every Qwen chat/vision control token has the shape ``<|name|>``
# (``<|im_start|>``, ``<|im_end|>``, ``<|image_pad|>``, ``<|vision_start|>`` ...). The processor
# tokenises text with special tokens enabled, so such a string in a query or a document would
# change the chat frame (or reach the forward pass as an image token without pixels). A text
# role refuses it instead of embedding a different frame (reviews A F-3 and B B-4).
_RESERVED_TOKEN = re.compile(r"<\|[A-Za-z0-9_]{1,64}\|>")


# The helpers below reproduce ``smart_resize`` (with its rounding helpers) and the resize step
# of ``fetch_image`` from qwen-vl-utils 0.0.14 (``qwen_vl_utils/vision_process.py``, Apache
# License 2.0, Alibaba Cloud / the Qwen team), so the service gives the same pixel grid and the
# same Pillow resampling as the model card without a runtime dependency. The licence text and
# the change notice ship in ``third_party/LICENSE-Apache-2.0.txt`` and ``NOTICE``.
# ``tests/unit/test_qwen3_vl_image_preprocessing.py`` compares them with the pinned package.
def _round_by_factor(number: float, factor: int) -> int:
    return round(number / factor) * factor


def _ceil_by_factor(number: float, factor: int) -> int:
    return math.ceil(number / factor) * factor


def _floor_by_factor(number: float, factor: int) -> int:
    return math.floor(number / factor) * factor


def card_smart_resize(
    height: int, width: int, *, min_pixels: int, max_pixels: int
) -> tuple[int, int]:
    """The card's target ``(height, width)``: factor-aligned, within the pixel bounds."""

    factor = QWEN3_VL_RESIZE_FACTOR
    if height < 1 or width < 1 or max_pixels < min_pixels:
        raise ValueError("invalid image size or pixel bounds")
    if max(height, width) / min(height, width) > _MAX_ASPECT_RATIO:
        raise ValueError("image aspect ratio is above the card limit")
    h_bar = max(factor, _round_by_factor(height, factor))
    w_bar = max(factor, _round_by_factor(width, factor))
    if h_bar * w_bar > max_pixels:
        beta = math.sqrt((height * width) / max_pixels)
        h_bar = _floor_by_factor(height / beta, factor)
        w_bar = _floor_by_factor(width / beta, factor)
    elif h_bar * w_bar < min_pixels:
        beta = math.sqrt(min_pixels / (height * width))
        h_bar = _ceil_by_factor(height * beta, factor)
        w_bar = _ceil_by_factor(width * beta, factor)
    return h_bar, w_bar


def card_resize_image(image: Any, *, min_pixels: int, max_pixels: int) -> Any:
    """Resize a decoded RGB image like the card: ``smart_resize`` then Pillow's default resize."""

    width, height = image.size
    resized_height, resized_width = card_smart_resize(
        height, width, min_pixels=min_pixels, max_pixels=max_pixels
    )
    return image.resize((resized_width, resized_height))


class Qwen3VLEmbeddingBackendError(EmbeddingGemma2BackendError):
    """A fixed, input-free backend startup or inference failure."""


class _PretrainedLoader(Protocol):
    @classmethod
    def from_pretrained(cls, path: str, **kwargs: object) -> object: ...


@dataclass(frozen=True, slots=True)
class Qwen3VLEmbeddingLibraries:
    """Validated optional-library surface injected into the backend."""

    torch: ModuleType
    auto_config: type[_PretrainedLoader]
    auto_model: type[_PretrainedLoader]
    auto_processor: type[_PretrainedLoader]
    transformers_version: str
    torch_version: str


ArtifactVerifier = Callable[[ManagedEmbeddingSettings], Path]
ContractLoader = Callable[[Path], Qwen3VLSnapshotContract]
LibraryLoader = Callable[[], Qwen3VLEmbeddingLibraries]
CudaEnvironmentValidator = Callable[[], None]
HostMemoryReleaser = Callable[[], None]


class TransformersQwen3VLEmbeddingBackendFactory:
    """Verify, admit and lazily load one exact Qwen3-VL-Embedding worker per device."""

    def __init__(
        self,
        *,
        artifact_verifier: ArtifactVerifier = verify_qwen3_vl_embedding_snapshot,
        contract_loader: ContractLoader = load_qwen3_vl_snapshot_contract,
        library_loader: LibraryLoader | None = None,
        resource_probe: ResourceInventoryProbe = discover_resource_inventory,
        cuda_environment_validator: CudaEnvironmentValidator = validate_managed_cuda_environment,
        host_memory_releaser: HostMemoryReleaser | None = None,
    ) -> None:
        self._artifact_verifier = artifact_verifier
        self._contract_loader = contract_loader
        self._library_loader = library_loader or _load_optional_libraries
        self._resource_probe = resource_probe
        self._cuda_environment_validator = cuda_environment_validator
        self._host_memory_releaser = host_memory_releaser or _release_host_working_set
        self._preloaded: Qwen3VLEmbeddingLibraries | None = None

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
    ) -> Qwen3VLEmbeddingBackend:
        if not isinstance(settings, ManagedEmbeddingSettings):
            raise TypeError("settings must be ManagedEmbeddingSettings")
        if settings.family != QWEN3_VL_EMBEDDING_FAMILY:
            raise Qwen3VLEmbeddingBackendError(
                "managed_embedding_family_invalid",
                "Managed embedding settings do not select the qwen3_vl_embedding family.",
            )
        if device_id not in settings.device_ids:
            raise Qwen3VLEmbeddingBackendError(
                "managed_embedding_device_invalid",
                "Managed embedding device is not present in the configured topology.",
            )
        return await asyncio.to_thread(self._load, settings, device_id)

    def _load(self, settings: ManagedEmbeddingSettings, device_id: str) -> Qwen3VLEmbeddingBackend:
        selection: _DeviceSelection | None = None
        libraries: Qwen3VLEmbeddingLibraries | None = None
        model: object | None = None
        processor: object | None = None
        evaluator: Callable[[], object] | None = None
        runtime_load_started = False
        ownership_transferred = False
        backend: Qwen3VLEmbeddingBackend | None = None
        failure: Qwen3VLEmbeddingBackendError | None = None
        try:
            selection = _parse_device(device_id)
            tf32_environment(settings.allow_tf32)
            # R3-EMBED-PRIME: the live inventory probe (an nvidia-smi subprocess, 0.1-1.2 s
            # measured) does not depend on the artifact verification, so it overlaps with it.
            # It still runs once per load, reads the live free VRAM and is joined before
            # admission and before any weight is touched; the pool's exit waits for the bounded
            # probe even when a verification step fails first.
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="qwen3-vl-probe") as pool:
                probe = pool.submit(
                    self._resource_probe,
                    settings.resource_probe_timeout_seconds,
                    selection.inventory_id is not None,
                )
                snapshot = self._artifact_verifier(settings)
                contract = self._contract_loader(snapshot)
                _validate_snapshot_contract(contract)
                if selection.inventory_id is not None:
                    self._cuda_environment_validator()
                inventory = probe.result()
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
                raise Qwen3VLEmbeddingBackendError(
                    "managed_embedding_runtime_incompatible",
                    "Managed embedding dtype is unavailable in the selected runtime.",
                )
            runtime_load_started = True
            with torch_tf32_scope(libraries.torch, settings.allow_tf32):
                config = libraries.auto_config.from_pretrained(
                    str(snapshot),
                    cache_dir=str(settings.cache_path),
                    local_files_only=True,
                    trust_remote_code=False,
                )
                if getattr(config, "model_type", None) != _MODEL_TYPE:
                    raise Qwen3VLEmbeddingBackendError(
                        "managed_embedding_runtime_incompatible",
                        "Managed embedding configuration is not the approved model type.",
                    )
                # The card builds its processor with right padding: last-token pooling reads
                # the last non-padding index.
                processor = libraries.auto_processor.from_pretrained(
                    str(snapshot),
                    cache_dir=str(settings.cache_path),
                    local_files_only=True,
                    trust_remote_code=False,
                    padding_side="right",
                )
                tokenizer = getattr(processor, "tokenizer", None)
                if (
                    type(processor).__name__ != _PROCESSOR_CLASS
                    or getattr(tokenizer, "padding_side", None) != "right"
                ):
                    raise Qwen3VLEmbeddingBackendError(
                        "managed_embedding_runtime_incompatible",
                        "Managed embedding processor is not the approved right-padding processor.",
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
                    raise Qwen3VLEmbeddingBackendError(
                        "managed_embedding_runtime_incompatible",
                        "Managed embedding model does not expose the required evaluation mode.",
                    )
                forward_parameters = _validate_model(
                    model, images_enabled="image" in settings.modalities
                )
            backend = Qwen3VLEmbeddingBackend(
                settings=settings,
                device=selection,
                libraries=libraries,
                model=model,
                processor=processor,
                forward_parameters=forward_parameters,
                torch_dtype=torch_dtype,
                host_memory_releaser=self._host_memory_releaser,
            )
            ownership_transferred = True
        except TorchPrecisionError as error:
            failure = Qwen3VLEmbeddingBackendError(error.code, str(error))
        except EmbeddingGemma2BackendError as error:
            failure = Qwen3VLEmbeddingBackendError(error.code, str(error))
        except QwenEmbeddingBackendError as error:
            # The shared device parser and host releaser raise the Qwen error type.
            failure = Qwen3VLEmbeddingBackendError(error.code, str(error))
        except (Qwen3VLEmbeddingArtifactError, ResourceProbeError):
            failure = Qwen3VLEmbeddingBackendError(
                "managed_embedding_backend_unavailable",
                "Managed embedding backend prerequisites are unavailable.",
            )
        except Exception:
            failure = Qwen3VLEmbeddingBackendError(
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
            raise Qwen3VLEmbeddingBackendError(
                "managed_embedding_backend_unavailable",
                "Managed embedding backend could not be loaded.",
            )
        return backend


class Qwen3VLEmbeddingBackend:
    """One loaded Qwen3-VL-Embedding worker; it owns its prompts and selects them by role."""

    def __init__(
        self,
        *,
        settings: ManagedEmbeddingSettings,
        device: _DeviceSelection,
        libraries: Qwen3VLEmbeddingLibraries,
        model: object,
        processor: object,
        forward_parameters: frozenset[str],
        torch_dtype: object,
        host_memory_releaser: HostMemoryReleaser,
    ) -> None:
        if settings.instruction is None:
            raise Qwen3VLEmbeddingBackendError(
                "managed_embedding_prompts_invalid",
                "Managed embedding requires its query instruction.",
            )
        self._settings = settings
        self._device = device
        self._libraries = libraries
        self._model: object | None = model
        self._processor: object | None = processor
        self._forward_parameters = forward_parameters
        self._torch_dtype = torch_dtype
        self._host_memory_releaser = host_memory_releaser
        self._query_system = qwen3_vl_system_prompt(settings.instruction)
        self._document_system = qwen3_vl_system_prompt(QWEN3_VL_DEFAULT_INSTRUCTION)
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=f"qwen3-vl-embedding-{device.torch_device.replace(':', '-')}",
        )
        self._closed = False

    async def encode(
        self,
        input_texts: Sequence[str],
        *,
        instruction: str | None,
    ) -> ManagedEmbeddingBackendResult:
        """Refuse the instruction-based Qwen call: this family selects prompts by role."""

        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_role_required",
            "The qwen3_vl_embedding backend embeds only through encode_role.",
        )

    async def encode_role(
        self,
        inputs: Sequence[object],
        *,
        role: ManagedEmbeddingRole,
    ) -> ManagedEmbeddingBackendResult:
        if self._closed:
            raise Qwen3VLEmbeddingBackendError(
                "managed_embedding_backend_closed",
                "Managed embedding backend is closed.",
            )
        values = tuple(inputs)
        try:
            _validate_role_inputs(values, role, self._settings)
        except EmbeddingGemma2BackendError as error:
            raise Qwen3VLEmbeddingBackendError(error.code, str(error)) from None
        if role != "image" and any(_RESERVED_TOKEN.search(cast(str, item)) for item in values):
            raise Qwen3VLEmbeddingBackendError(
                "managed_embedding_invalid_input",
                "Managed embedding text contains a reserved chat control token.",
            )
        return await asyncio.get_running_loop().run_in_executor(
            self._executor,
            self._encode_sync,
            values,
            role,
        )

    def _prompt_for(self, role: ManagedEmbeddingRole, item: object) -> str:
        """Render one chat turn through the snapshot's own template (never a typed string)."""

        system = self._query_system if role == "query" else self._document_system
        content: list[dict[str, str]]
        if role == "image":
            content = [{"type": "image"}]
        else:
            content = [{"type": "text", "text": cast(str, item)}]
        rendered = cast(Any, self._processor).apply_chat_template(
            [
                {"role": "system", "content": [{"type": "text", "text": system}]},
                {"role": "user", "content": content},
            ],
            tokenize=False,
            add_generation_prompt=True,
        )
        if not isinstance(rendered, str):
            raise Qwen3VLEmbeddingBackendError(
                "managed_embedding_runtime_incompatible",
                "Managed embedding chat template did not render text.",
            )
        return rendered

    def _encode_sync(
        self,
        inputs: tuple[object, ...],
        role: ManagedEmbeddingRole,
    ) -> ManagedEmbeddingBackendResult:
        with torch_tf32_scope(self._libraries.torch, self._settings.allow_tf32) as tf32:
            model = self._model
            processor = self._processor
            if self._closed or model is None or processor is None:
                raise Qwen3VLEmbeddingBackendError(
                    "managed_embedding_backend_closed",
                    "Managed embedding backend is closed.",
                )
            torch = self._libraries.torch
            try:
                prompts = [self._prompt_for(role, item) for item in inputs]
                if role == "image":
                    max_tokens = self._settings.image_max_soft_tokens
                    assert max_tokens is not None
                    # Images are never truncated (it would cut placeholder tokens). They are
                    # resized here exactly like the card (at most ``max_tokens`` visual
                    # tokens) and the processor then runs with ``do_resize=False``.
                    resized = [
                        card_resize_image(
                            cast(EmbeddingImage, item).pixels,
                            min_pixels=QWEN3_VL_MIN_IMAGE_PIXELS,
                            max_pixels=max_tokens * QWEN3_VL_PIXELS_PER_TOKEN,
                        )
                        for item in inputs
                    ]
                    encoded = cast(Any, processor)(
                        text=prompts,
                        images=resized,
                        padding=True,
                        return_tensors="pt",
                        do_resize=False,
                    )
                    required = _IMAGE_KEYS
                else:
                    encoded = cast(Any, processor)(
                        text=prompts,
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
                pooled = last_token_pool(outputs.last_hidden_state, attention_mask, torch)
                normalized = slice_and_normalize(pooled, self._settings.dimensions, torch)
                rows = normalized.detach().to(device="cpu", dtype=torch.float32).tolist()
                vectors = tuple(tuple(float(value) for value in row) for row in rows)
            except EmbeddingGemma2BackendError as error:
                raise Qwen3VLEmbeddingBackendError(error.code, str(error)) from None
            except Exception:
                raise Qwen3VLEmbeddingBackendError(
                    "managed_embedding_inference_failed",
                    "Managed embedding inference failed.",
                ) from None
            try:
                validate_unit_vectors(vectors, len(inputs), self._settings.dimensions)
            except EmbeddingGemma2BackendError as error:
                raise Qwen3VLEmbeddingBackendError(error.code, str(error)) from None
            if len(token_counts) != len(inputs) or any(
                not 1 <= value <= self._settings.max_length_tokens for value in token_counts
            ):
                raise Qwen3VLEmbeddingBackendError(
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


def last_token_pool(hidden: Any, attention_mask: Any, torch: ModuleType) -> Any:
    """The hidden state at each row's last non-padding position, in float32.

    The processor pads on the right, so the last attended index is ``sum(mask) - 1``. A row
    with an all-zero mask cannot occur (the chat frame is always present) and fails the
    token-count check after this call.
    """

    values = hidden.to(dtype=torch.float32)
    last = (attention_mask.to(device=values.device).sum(dim=1) - 1).clamp(min=0)
    rows = torch.arange(values.shape[0], device=values.device)
    return values[rows, last]


def _validate_snapshot_contract(contract: Qwen3VLSnapshotContract) -> None:
    if (
        contract.default_instruction != QWEN3_VL_DEFAULT_INSTRUCTION
        or contract.pooling_mode != _POOLING_MODE
        or contract.include_prompt is not True
        or contract.embedding_dimension != QWEN3_VL_NATIVE_DIMENSIONS
    ):
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding snapshot declares an unsupported instruction or pooling.",
        )


def _validate_model(model: object, *, images_enabled: bool) -> frozenset[str]:
    """Check the loaded class and return the forward's named parameters."""

    if type(model).__name__ != _MODEL_CLASS:
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding model is not the approved model class.",
        )
    forward = getattr(model, "forward", None)
    if not callable(forward):
        raise Qwen3VLEmbeddingBackendError(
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
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding model forward does not accept the required inputs.",
        )
    return parameters


def _load_optional_libraries() -> Qwen3VLEmbeddingLibraries:
    try:
        torch = importlib.import_module("torch")
        require_owned_torch_precision(torch)
        transformers = importlib.import_module("transformers")
        transformers_version = transformers.__version__
        torch_version = torch.__version__
        if not isinstance(transformers_version, str) or not isinstance(torch_version, str):
            raise TypeError("runtime version metadata is unavailable")
        return Qwen3VLEmbeddingLibraries(
            torch=torch,
            auto_config=transformers.AutoConfig,
            auto_model=transformers.AutoModel,
            auto_processor=transformers.AutoProcessor,
            transformers_version=transformers_version,
            torch_version=torch_version,
        )
    except (AttributeError, ImportError, TypeError):
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_runtime_unavailable",
            "Managed embedding optional runtime is unavailable.",
        ) from None


def _validate_libraries(
    libraries: Qwen3VLEmbeddingLibraries,
    settings: ManagedEmbeddingSettings,
    selection: _DeviceSelection,
) -> None:
    if (
        libraries.transformers_version != QWEN3_VL_TRANSFORMERS_VERSION
        or not libraries.torch_version.startswith(QWEN3_VL_TORCH_VERSION_PREFIX)
    ):
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_runtime_incompatible",
            "Managed embedding optional runtime versions are incompatible.",
        )
    if settings.dtype not in QWEN3_VL_DTYPES:
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_dtype_unsupported",
            "Managed embedding dtype is unsupported by the approved artifact.",
        )
    if not QWEN3_VL_MIN_DIMENSIONS <= settings.dimensions <= QWEN3_VL_NATIVE_DIMENSIONS:
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_dimensions_unsupported",
            "Managed embedding dimensions are unsupported by the approved artifact.",
        )
    if not 1 <= settings.max_length_tokens <= QWEN3_VL_MAX_LENGTH_TOKENS:
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_length_unsupported",
            "Managed embedding token limit exceeds the approved artifact's context.",
        )
    if "image" in settings.modalities and settings.image_max_soft_tokens is None:
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_image_settings_invalid",
            "Managed embedding image settings are incomplete.",
        )
    if settings.attention_implementation == "flash_attention_2" and (
        selection.inventory_id is None or settings.dtype == "float32"
    ):
        raise Qwen3VLEmbeddingBackendError(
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
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_device_unavailable",
            "Managed embedding CUDA device is unavailable in the selected runtime.",
        )
    try:
        validate_device_dtype(libraries.torch, selection.torch_device, settings.dtype)
    except RuntimeError as error:
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_dtype_unsupported", str(error)
        ) from error


def _admit_resources(
    settings: ManagedEmbeddingSettings,
    selection: _DeviceSelection,
    inventory: ResourceInventory,
) -> None:
    weight_bytes = QWEN3_VL_WEIGHT_BYTES * (2 if settings.dtype == "float32" else 1)
    if (
        inventory.host.available_bytes < settings.max_ram_bytes
        or settings.max_ram_bytes < weight_bytes
    ):
        raise Qwen3VLEmbeddingBackendError(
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
        raise Qwen3VLEmbeddingBackendError(
            "managed_embedding_vram_unavailable",
            "Managed embedding device VRAM budget is unavailable or insufficient.",
        )


__all__ = [
    "QWEN3_VL_MIN_IMAGE_PIXELS",
    "QWEN3_VL_TORCH_VERSION_PREFIX",
    "QWEN3_VL_TRANSFORMERS_VERSION",
    "QWEN3_VL_WEIGHT_BYTES",
    "Qwen3VLEmbeddingBackend",
    "Qwen3VLEmbeddingBackendError",
    "Qwen3VLEmbeddingLibraries",
    "TransformersQwen3VLEmbeddingBackendFactory",
    "last_token_pool",
]

"""Concrete offline Transformers backend for the Qwen3 reranker (R3-CONCEPT-RETRIEVAL).

One worker per selected device scores (query, document) pairs with the judge template of
the Qwen3-Reranker model card: the score of a pair is the "yes" probability of the last
position, ``exp(log_softmax([logit_no, logit_yes]))[yes]`` (= ``sigmoid(yes - no)``), so it
lies in [0, 1]. The factory verifies the pinned snapshot, admits RAM and VRAM against the
profile budgets, loads local files only and releases every allocation on close. A GPU host
lease, when configured, wraps the factory (``gpu_lease.LeasedBackendFactory``).
"""

from __future__ import annotations

import asyncio
import gc
import importlib
import math
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol, cast

from .paths import ProjectPaths
from .pool_member_resources import load_member_in_thread
from .qwen_embedding_backend import (
    _join_owned_future,
    _release_host_working_set,
)
from .qwen_reranker_artifacts import QwenRerankerArtifactError, verify_qwen3_reranker_snapshot
from .reranker import RerankerServiceSettings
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
    torch_tf32_scope,
    validate_device_dtype,
)

# Artifact-bound: the safetensors weight size of the pinned snapshot (stored in 16 bits).
QWEN3_RERANKER_MODEL_WEIGHT_BYTES = 1_191_588_280
# Artifact-bound: the runtime the snapshot was verified with (transformers >= 4.51 per card).
QWEN3_RERANKER_TRANSFORMERS_VERSION = "5.17.0"
QWEN3_RERANKER_TORCH_VERSION_PREFIX = "2.14.0"
# Artifact-bound: the judge template and answer tokens of the model card (README lines
# 110-149 at the pinned revision); the token ids are checked against the tokenizer at load.
QWEN3_RERANKER_SYSTEM = (
    "Judge whether the Document meets the requirements based on the Query and the Instruct "
    'provided. Note that the answer can only be "yes" or "no".'
)
_PREFIX = f"<|im_start|>system\n{QWEN3_RERANKER_SYSTEM}<|im_end|>\n<|im_start|>user\n"
_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
_YES_TOKEN, _YES_ID = "yes", 9693
_NO_TOKEN, _NO_ID = "no", 2152


class QwenRerankerBackendError(RuntimeError):
    """A fixed, input-free backend startup or inference failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _PretrainedLoader(Protocol):
    @classmethod
    def from_pretrained(cls, path: str, **kwargs: object) -> object: ...


@dataclass(frozen=True, slots=True)
class QwenRerankerLibraries:
    """Validated optional-library surface injected into the backend."""

    torch: ModuleType
    auto_model: type[_PretrainedLoader]
    auto_tokenizer: type[_PretrainedLoader]
    transformers_version: str
    torch_version: str


@dataclass(frozen=True, slots=True)
class RerankBackendResult:
    """Scores in document order, with the tokens each pair used and whether it was cut."""

    scores: tuple[float, ...]
    token_counts: tuple[int, ...]
    truncated: tuple[bool, ...]


ArtifactVerifier = Callable[[Path, RerankerServiceSettings], Path]
LibraryLoader = Callable[[], QwenRerankerLibraries]
CudaEnvironmentValidator = Callable[[], None]
HostMemoryReleaser = Callable[[], None]


@dataclass(frozen=True, slots=True)
class _DeviceSelection:
    torch_device: str
    inventory_id: int | None


def format_qwen_reranker_pair(instruction: str, query: str, document: str) -> str:
    """The user turn of one pair, exactly as the model card formats it."""

    return f"<Instruct>: {instruction}\n<Query>: {query}\n<Document>: {document}"


class TransformersQwenRerankerBackendFactory:
    """Verify, admit and load one exact reranker worker on one configured device."""

    def __init__(
        self,
        root: Path,
        *,
        manifest_root: Path | None = None,
        artifact_verifier: ArtifactVerifier | None = None,
        library_loader: LibraryLoader | None = None,
        resource_probe: ResourceInventoryProbe = discover_resource_inventory,
        cuda_environment_validator: CudaEnvironmentValidator = validate_managed_cuda_environment,
        host_memory_releaser: HostMemoryReleaser | None = None,
    ) -> None:
        self._paths = ProjectPaths(root)
        self._artifact_verifier = artifact_verifier or (
            lambda base, settings: verify_qwen3_reranker_snapshot(
                base, settings, manifest_root=manifest_root
            )
        )
        self._library_loader = library_loader or _load_optional_libraries
        self._resource_probe = resource_probe
        self._cuda_environment_validator = cuda_environment_validator
        self._host_memory_releaser = host_memory_releaser or _release_host_working_set

    async def __call__(
        self, settings: RerankerServiceSettings, *, device_id: str
    ) -> QwenRerankerBackend:
        if not isinstance(settings, RerankerServiceSettings):
            raise TypeError("settings must be RerankerServiceSettings")
        if device_id not in settings.device_ids:
            raise QwenRerankerBackendError(
                "reranker_device_invalid", "Reranker device is not in the configured topology."
            )
        return await load_member_in_thread(
            lambda: self._load(settings, device_id), close=QwenRerankerBackend.aclose
        )

    def _load(self, settings: RerankerServiceSettings, device_id: str) -> QwenRerankerBackend:
        selection: _DeviceSelection | None = None
        libraries: QwenRerankerLibraries | None = None
        model: object | None = None
        tokenizer: object | None = None
        runtime_load_started = False
        ownership_transferred = False
        backend: QwenRerankerBackend | None = None
        failure: QwenRerankerBackendError | None = None
        allow_tf32 = settings.identity.allow_tf32
        try:
            selection = _parse_device(device_id)
            tf32_environment(allow_tf32)
            snapshot = self._artifact_verifier(self._paths.root, settings)
            if selection.inventory_id is not None:
                self._cuda_environment_validator()
            inventory = self._resource_probe(
                settings.resource_probe_timeout_seconds, selection.inventory_id is not None
            )
            _admit_resources(settings, selection, inventory)
            cache = self._paths.resolve(settings.cache_path, approved_directories={".cache"})
            temp = self._paths.resolve(settings.temp_path, approved_directories={".tmp"})
            cache.mkdir(parents=True, exist_ok=True)
            temp.mkdir(parents=True, exist_ok=True)
            libraries = self._library_loader()
            _validate_libraries(libraries, settings, selection)
            torch_dtype = getattr(libraries.torch, settings.identity.dtype, None)
            if torch_dtype is None:
                raise QwenRerankerBackendError(
                    "reranker_runtime_incompatible", "Reranker dtype is unavailable."
                )
            runtime_load_started = True
            with torch_tf32_scope(libraries.torch, allow_tf32):
                tokenizer = libraries.auto_tokenizer.from_pretrained(
                    str(snapshot),
                    cache_dir=str(cache),
                    local_files_only=True,
                    padding_side="left",
                    trust_remote_code=False,
                    use_fast=True,
                )
                _check_answer_tokens(tokenizer)
                model = libraries.auto_model.from_pretrained(
                    str(snapshot),
                    attn_implementation=settings.attention_implementation,
                    cache_dir=str(cache),
                    device_map=selection.torch_device,
                    dtype=torch_dtype,
                    local_files_only=True,
                    low_cpu_mem_usage=True,
                    max_memory=_max_memory(settings, selection),
                    offload_folder=str(temp),
                    trust_remote_code=False,
                    use_safetensors=True,
                )
                evaluator = getattr(model, "eval", None)
                if not callable(evaluator) or evaluator() is not model:
                    raise QwenRerankerBackendError(
                        "reranker_runtime_incompatible", "Reranker model has no evaluation mode."
                    )
            backend = QwenRerankerBackend(
                settings=settings,
                device=selection,
                libraries=libraries,
                model=model,
                tokenizer=tokenizer,
                host_memory_releaser=self._host_memory_releaser,
            )
            ownership_transferred = True
        except TorchPrecisionError as error:
            failure = QwenRerankerBackendError(error.code, str(error))
        except QwenRerankerBackendError as error:
            failure = QwenRerankerBackendError(error.code, str(error))
        except (QwenRerankerArtifactError, ResourceProbeError):
            failure = QwenRerankerBackendError(
                "reranker_backend_unavailable", "Reranker prerequisites are unavailable."
            )
        except Exception:
            failure = QwenRerankerBackendError(
                "reranker_backend_unavailable", "Reranker backend could not be loaded."
            )
        finally:
            if runtime_load_started and not ownership_transferred:
                model = None
                tokenizer = None
                if libraries is not None and selection is not None:
                    _release_runtime_allocations(libraries, selection, self._host_memory_releaser)
        if failure is not None:
            raise failure from None
        if backend is None:
            raise QwenRerankerBackendError(
                "reranker_backend_unavailable", "Reranker backend could not be loaded."
            )
        return backend


class QwenRerankerBackend:
    """One loaded worker; every call runs on its own single inference thread."""

    def __init__(
        self,
        *,
        settings: RerankerServiceSettings,
        device: _DeviceSelection,
        libraries: QwenRerankerLibraries,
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
            thread_name_prefix=f"qwen-reranker-{device.torch_device.replace(':', '-')}",
        )
        self._closed = False
        tokens = cast(Any, tokenizer)
        self._prefix_ids = list(tokens.encode(_PREFIX, add_special_tokens=False))
        self._suffix_ids = list(tokens.encode(_SUFFIX, add_special_tokens=False))
        if len(self._prefix_ids) + len(self._suffix_ids) >= settings.identity.max_length_tokens:
            raise QwenRerankerBackendError(
                "reranker_length_invalid", "Reranker max_length_tokens leaves no room for a pair."
            )

    @property
    def device(self) -> str:
        return self._device.torch_device

    def peak_vram_bytes(self) -> int | None:
        """Peak bytes the allocator reserved on the device since load (``None`` on CPU)."""

        if self._device.inventory_id is None:
            return None
        cuda = self._libraries.torch.cuda
        return int(cuda.max_memory_reserved(self._device.inventory_id))

    def special_tokens(self) -> tuple[str, ...]:
        """The tokenizer's special and added token strings, sorted.

        The tokenizer reads such a string typed inside a prompt as the token itself
        (transformers ``split_special_tokens`` is False by default), so a caller that
        must not let user text close the template refuses prompts holding one.
        """

        tokenizer = cast(Any, self._tokenizer)
        if self._closed or tokenizer is None:
            raise QwenRerankerBackendError("reranker_backend_closed", "Reranker is closed.")
        special = list(getattr(tokenizer, "all_special_tokens", None) or ())
        added = getattr(tokenizer, "get_added_vocab", None)
        if callable(added):
            special.extend(added())
        return tuple(sorted({token for token in special if isinstance(token, str) and token}))

    async def score(
        self, query: str, documents: Sequence[str], *, instruction: str | None = None
    ) -> RerankBackendResult:
        """Score ``documents`` for ``query``; ``instruction`` replaces the identity's
        instruction for this call only (the caller binds such scores to their own digest)."""

        if self._closed:
            raise QwenRerankerBackendError("reranker_backend_closed", "Reranker is closed.")
        settings = self._settings
        texts = tuple(documents)
        if (
            not isinstance(query, str)
            or not query.strip()
            or len(query) > settings.max_query_characters
            or (
                instruction is not None
                and (
                    not isinstance(instruction, str)
                    or not instruction.strip()
                    or len(instruction) > settings.max_query_characters
                )
            )
            or not texts
            or len(texts) > settings.max_documents_per_request
            or any(
                not isinstance(text, str)
                or not text.strip()
                or len(text) > settings.max_document_characters
                for text in texts
            )
        ):
            raise QwenRerankerBackendError("reranker_request_invalid", "Rerank request is invalid.")
        chosen = settings.identity.instruction if instruction is None else instruction
        return await asyncio.get_running_loop().run_in_executor(
            self._executor, self._score_sync, query, texts, chosen
        )

    def _score_sync(
        self, query: str, documents: tuple[str, ...], instruction: str
    ) -> RerankBackendResult:
        scores: list[float] = []
        counts: list[int] = []
        truncated: list[bool] = []
        step = self._settings.max_batch_pairs
        for offset in range(0, len(documents), step):
            batch = self._score_batch(query, documents[offset : offset + step], instruction)
            scores.extend(batch.scores)
            counts.extend(batch.token_counts)
            truncated.extend(batch.truncated)
        return RerankBackendResult(tuple(scores), tuple(counts), tuple(truncated))

    def _score_batch(
        self, query: str, documents: tuple[str, ...], instruction: str
    ) -> RerankBackendResult:
        identity = self._settings.identity
        torch = self._libraries.torch
        with torch_tf32_scope(torch, identity.allow_tf32):
            model = self._model
            tokenizer = cast(Any, self._tokenizer)
            if self._closed or model is None or tokenizer is None:
                raise QwenRerankerBackendError("reranker_backend_closed", "Reranker is closed.")
            pairs = [format_qwen_reranker_pair(instruction, query, d) for d in documents]
            budget = identity.max_length_tokens - len(self._prefix_ids) - len(self._suffix_ids)
            try:
                full = tokenizer(
                    pairs, padding=False, truncation=False, return_attention_mask=False
                )
                cut = tokenizer(
                    pairs,
                    padding=False,
                    truncation="longest_first",
                    return_attention_mask=False,
                    max_length=budget,
                )
                ids = [self._prefix_ids + list(row) + self._suffix_ids for row in cut["input_ids"]]
                was_cut = tuple(
                    len(whole) > len(kept)
                    for whole, kept in zip(full["input_ids"], cut["input_ids"], strict=True)
                )
                padded = tokenizer.pad(
                    {"input_ids": ids},
                    padding=True,
                    return_tensors="pt",
                    max_length=identity.max_length_tokens,
                )
                inputs = {key: value.to(self._device.torch_device) for key, value in padded.items()}
                with torch.inference_mode():
                    # Only the last position is scored; the full-vocabulary logits of every
                    # position would cost batch x length x 151k values.
                    output = cast(Any, model)(**inputs, use_cache=False, logits_to_keep=1)
                    logits = output.logits[:, -1, :]
                    pair = torch.stack([logits[:, _NO_ID], logits[:, _YES_ID]], dim=1).float()
                    yes = torch.nn.functional.log_softmax(pair, dim=1)[:, 1].exp()
                values = tuple(float(v) for v in yes.detach().to(device="cpu").tolist())
            except QwenRerankerBackendError:
                raise
            except Exception:
                raise QwenRerankerBackendError(
                    "reranker_inference_failed", "Reranker inference failed."
                ) from None
        counts = tuple(len(row) for row in ids)
        if (
            len(values) != len(documents)
            or any(not math.isfinite(v) or not 0.0 <= v <= 1.0 for v in values)
            or any(not 1 <= count <= identity.max_length_tokens for count in counts)
        ):
            raise QwenRerankerBackendError("reranker_output_invalid", "Reranker output is invalid.")
        return RerankBackendResult(values, counts, was_cut)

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
        _release_runtime_allocations(self._libraries, self._device, self._host_memory_releaser)


def _check_answer_tokens(tokenizer: object) -> None:
    convert = getattr(tokenizer, "convert_tokens_to_ids", None)
    if not callable(convert) or convert(_YES_TOKEN) != _YES_ID or convert(_NO_TOKEN) != _NO_ID:
        raise QwenRerankerBackendError(
            "reranker_runtime_incompatible", "Reranker answer tokens differ from the pinned card."
        )


def _release_runtime_allocations(
    libraries: QwenRerankerLibraries,
    device: _DeviceSelection,
    host_memory_releaser: HostMemoryReleaser,
) -> None:
    """Release host and accelerator allocations owned by one load attempt."""

    gc.collect()
    if device.inventory_id is not None:
        cuda = getattr(libraries.torch, "cuda", None)
        clear_cublas = getattr(
            getattr(libraries.torch, "_C", None), "_cuda_clearCublasWorkspaces", None
        )
        if cuda is None or not callable(clear_cublas):
            raise QwenRerankerBackendError(
                "reranker_cleanup_failed", "Reranker CUDA cleanup is unavailable."
            )
        with suppress(Exception):
            cuda.synchronize(device.inventory_id)
        clear_cublas()
        cuda.empty_cache()
    host_memory_releaser()


def _load_optional_libraries() -> QwenRerankerLibraries:
    try:
        torch = importlib.import_module("torch")
        require_owned_torch_precision(torch)
        transformers = importlib.import_module("transformers")
        auto_model = transformers.AutoModelForCausalLM
        auto_tokenizer = transformers.AutoTokenizer
        transformers_version = transformers.__version__
        torch_version = torch.__version__
        if not isinstance(transformers_version, str) or not isinstance(torch_version, str):
            raise TypeError("runtime version metadata is unavailable")
        return QwenRerankerLibraries(
            torch=torch,
            auto_model=auto_model,
            auto_tokenizer=auto_tokenizer,
            transformers_version=transformers_version,
            torch_version=torch_version,
        )
    except (AttributeError, ImportError, TypeError):
        raise QwenRerankerBackendError(
            "reranker_runtime_unavailable", "Reranker optional runtime is unavailable."
        ) from None


def _validate_libraries(
    libraries: QwenRerankerLibraries,
    settings: RerankerServiceSettings,
    selection: _DeviceSelection,
) -> None:
    if libraries.transformers_version != QWEN3_RERANKER_TRANSFORMERS_VERSION or not (
        libraries.torch_version.startswith(QWEN3_RERANKER_TORCH_VERSION_PREFIX)
    ):
        raise QwenRerankerBackendError(
            "reranker_runtime_incompatible", "Reranker runtime versions are incompatible."
        )
    if selection.inventory_id is None:
        return
    cuda = getattr(libraries.torch, "cuda", None)
    if (
        cuda is None
        or not callable(getattr(cuda, "is_available", None))
        or not cuda.is_available()
        or not callable(getattr(cuda, "device_count", None))
        or cuda.device_count() <= selection.inventory_id
    ):
        raise QwenRerankerBackendError(
            "reranker_device_unavailable", "Reranker CUDA device is unavailable."
        )
    try:
        validate_device_dtype(libraries.torch, selection.torch_device, settings.identity.dtype)
    except RuntimeError as error:
        raise QwenRerankerBackendError("reranker_dtype_unsupported", str(error)) from error


def _parse_device(device_id: str) -> _DeviceSelection:
    if device_id == "cpu":
        return _DeviceSelection(torch_device="cpu", inventory_id=None)
    prefix = "cuda:"
    index = device_id.removeprefix(prefix)
    if not device_id.startswith(prefix) or not index.isdigit() or str(int(index)) != index:
        raise QwenRerankerBackendError(
            "reranker_device_invalid", "Reranker device identifier is invalid."
        )
    return _DeviceSelection(torch_device=device_id, inventory_id=int(index))


def _admit_resources(
    settings: RerankerServiceSettings,
    selection: _DeviceSelection,
    inventory: ResourceInventory,
) -> None:
    weight_bytes = QWEN3_RERANKER_MODEL_WEIGHT_BYTES
    if settings.identity.dtype == "float32":
        weight_bytes *= 2
    if (
        inventory.host.available_bytes < settings.max_ram_bytes
        or settings.max_ram_bytes < weight_bytes
    ):
        raise QwenRerankerBackendError(
            "reranker_ram_unavailable", "Reranker host RAM budget is unavailable or insufficient."
        )
    if selection.inventory_id is None:
        return
    device = {item.device_id: item for item in inventory.devices}.get(selection.inventory_id)
    budget = settings.vram_budget_bytes(selection.torch_device)
    # A new worker needs its budget plus the reserve free (decision 366(3)).
    if (
        device is None
        or budget < weight_bytes
        or not admit_free(budget, settings.resources.gpu_reserve_bytes, device.available_bytes)
    ):
        raise QwenRerankerBackendError(
            "reranker_vram_unavailable", "Reranker VRAM budget is unavailable or insufficient."
        )


def _max_memory(
    settings: RerankerServiceSettings, selection: _DeviceSelection
) -> dict[str | int, int]:
    if selection.inventory_id is None:
        return {"cpu": settings.max_ram_bytes}
    return {
        selection.inventory_id: settings.vram_budget_bytes(selection.torch_device),
        "cpu": settings.max_ram_bytes,
    }


__all__ = [
    "QWEN3_RERANKER_SYSTEM",
    "QwenRerankerBackend",
    "QwenRerankerBackendError",
    "QwenRerankerLibraries",
    "RerankBackendResult",
    "TransformersQwenRerankerBackendFactory",
    "format_qwen_reranker_pair",
]

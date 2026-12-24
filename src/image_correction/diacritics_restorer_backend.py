"""Offline Transformers backend for the diacritics restorer (R3-CONCEPT-RETRIEVAL lever (c)).

One worker on one configured device restores prompts with greedy (or beam) seq2seq
generation. The factory verifies the pinned snapshot, admits RAM and VRAM against the
profile budgets, loads local safetensors only and releases every allocation on close; a
GPU host lease, when configured, wraps the factory (``gpu_lease.LeasedBackendFactory``).

The tokenizer is the snapshot's serialised fast tokenizer (``tokenizer.json``, a BPE model
with Metaspace pre-tokenisation), loaded as is through ``PreTrainedTokenizerFast``. The
transformers 5 ``T5Tokenizer`` class rebuilds a Unigram model and refuses this file, and
the slow SentencePiece path needs a package the project does not install.

The module rules of ``diacritics_restoration`` (eligibility, no truncation, fold integrity,
complete generation) are applied per prompt in ``restore``.
"""

from __future__ import annotations

import asyncio
import gc
import importlib
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol, cast

from .concept_mentions import normalize_query
from .diacritics_restoration import (
    RestorationStatus,
    RestorerArtifactError,
    RestorerSettings,
    restoration_eligible,
    restoration_integrity,
    verify_restorer_snapshot,
)
from .paths import ProjectPaths
from .pool_member_resources import load_member_in_thread
from .qwen_embedding_backend import _join_owned_future, _release_host_working_set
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

# Artifact-bound: the safetensors weight size of the pinned snapshot (stored in float32).
RESTORER_MODEL_WEIGHT_BYTES = 903_834_408
# Artifact-bound: the runtime the snapshot was verified with.
RESTORER_TRANSFORMERS_VERSION = "5.17.0"
RESTORER_TORCH_VERSION_PREFIX = "2.14.0"
# Artifact-bound: the special tokens of the pinned config.json and tokenizer.json.
_EOS_TOKEN, _EOS_ID = "</s>", 1
_PAD_TOKEN, _PAD_ID = "<pad>", 0
_UNK_TOKEN, _UNK_ID = "<unk>", 2
_ARCHITECTURE = "T5ForConditionalGeneration"


class RestorerBackendError(RuntimeError):
    """A fixed, input-free backend startup or inference failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _PretrainedLoader(Protocol):
    @classmethod
    def from_pretrained(cls, path: str, **kwargs: object) -> object: ...


@dataclass(frozen=True, slots=True)
class RestorerLibraries:
    """Validated optional-library surface injected into the backend."""

    torch: ModuleType
    auto_model: type[_PretrainedLoader]
    fast_tokenizer: Callable[..., object]
    transformers_version: str
    torch_version: str


@dataclass(frozen=True, slots=True)
class Restoration:
    """One prompt's outcome; ``text`` is set only when ``status`` is ``restored``."""

    status: RestorationStatus
    text: str | None
    input_tokens: int | None
    output_tokens: int | None


ArtifactVerifier = Callable[[Path, RestorerSettings], Path]
LibraryLoader = Callable[[], RestorerLibraries]
CudaEnvironmentValidator = Callable[[], None]
HostMemoryReleaser = Callable[[], None]


@dataclass(frozen=True, slots=True)
class _DeviceSelection:
    torch_device: str
    inventory_id: int | None


def classify_restoration(
    original: str, decoded: str, *, finished: bool, input_tokens: int, output_tokens: int
) -> Restoration:
    """Module rules 3 and 4 for one generated text (``original`` is eligible and in bounds)."""

    if not finished:
        return Restoration("incomplete", None, input_tokens, output_tokens)
    if not restoration_integrity(original, decoded):
        return Restoration("integrity_failed", None, input_tokens, output_tokens)
    restored = normalize_query(decoded).text
    if restored == normalize_query(original).text:
        return Restoration("unchanged", None, input_tokens, output_tokens)
    return Restoration("restored", restored, input_tokens, output_tokens)


class TransformersRestorerBackendFactory:
    """Verify, admit and load one exact restorer worker on one configured device."""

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
            lambda base, settings: verify_restorer_snapshot(
                base, settings, manifest_root=manifest_root
            )
        )
        self._library_loader = library_loader or _load_optional_libraries
        self._resource_probe = resource_probe
        self._cuda_environment_validator = cuda_environment_validator
        self._host_memory_releaser = host_memory_releaser or _release_host_working_set

    async def __call__(self, settings: RestorerSettings, *, device_id: str) -> RestorerBackend:
        if not isinstance(settings, RestorerSettings):
            raise TypeError("settings must be RestorerSettings")
        if device_id not in settings.device_ids:
            raise RestorerBackendError(
                "restorer_device_invalid", "Restorer device is not in the configured topology."
            )
        return await load_member_in_thread(
            lambda: self._load(settings, device_id), close=RestorerBackend.aclose
        )

    def _load(self, settings: RestorerSettings, device_id: str) -> RestorerBackend:
        selection: _DeviceSelection | None = None
        libraries: RestorerLibraries | None = None
        model: object | None = None
        tokenizer: object | None = None
        runtime_load_started = False
        ownership_transferred = False
        backend: RestorerBackend | None = None
        failure: RestorerBackendError | None = None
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
                raise RestorerBackendError(
                    "restorer_runtime_incompatible", "Restorer dtype is unavailable."
                )
            runtime_load_started = True
            with torch_tf32_scope(libraries.torch, allow_tf32):
                tokenizer = libraries.fast_tokenizer(
                    tokenizer_file=str(snapshot / "tokenizer.json"),
                    eos_token=_EOS_TOKEN,
                    pad_token=_PAD_TOKEN,
                    unk_token=_UNK_TOKEN,
                )
                _check_special_tokens(tokenizer)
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
                _check_model(model)
            backend = RestorerBackend(
                settings=settings,
                device=selection,
                libraries=libraries,
                model=model,
                tokenizer=tokenizer,
                host_memory_releaser=self._host_memory_releaser,
            )
            ownership_transferred = True
        except TorchPrecisionError as error:
            failure = RestorerBackendError(error.code, str(error))
        except RestorerBackendError as error:
            failure = RestorerBackendError(error.code, str(error))
        except (RestorerArtifactError, ResourceProbeError):
            failure = RestorerBackendError(
                "restorer_backend_unavailable", "Restorer prerequisites are unavailable."
            )
        except Exception:
            failure = RestorerBackendError(
                "restorer_backend_unavailable", "Restorer backend could not be loaded."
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
            raise RestorerBackendError(
                "restorer_backend_unavailable", "Restorer backend could not be loaded."
            )
        return backend


class RestorerBackend:
    """One loaded worker; every call runs on its own single inference thread."""

    def __init__(
        self,
        *,
        settings: RestorerSettings,
        device: _DeviceSelection,
        libraries: RestorerLibraries,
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
            thread_name_prefix=f"restorer-{device.torch_device.replace(':', '-')}",
        )
        self._closed = False

    @property
    def device(self) -> str:
        return self._device.torch_device

    def peak_vram_bytes(self) -> int | None:
        """Peak bytes the allocator reserved on the device since load (``None`` on CPU)."""

        if self._device.inventory_id is None:
            return None
        return int(self._libraries.torch.cuda.max_memory_reserved(self._device.inventory_id))

    async def restore(self, prompts: Sequence[str]) -> tuple[Restoration, ...]:
        if self._closed:
            raise RestorerBackendError("restorer_backend_closed", "Restorer is closed.")
        texts = tuple(prompts)
        if (
            not texts
            or len(texts) > self._settings.max_batch_prompts
            or any(not isinstance(text, str) for text in texts)
        ):
            raise RestorerBackendError("restorer_request_invalid", "Restore request is invalid.")
        return await asyncio.get_running_loop().run_in_executor(
            self._executor, self._restore_sync, texts
        )

    def _restore_sync(self, texts: tuple[str, ...]) -> tuple[Restoration, ...]:
        settings = self._settings
        identity = settings.identity
        torch = self._libraries.torch
        outcomes: list[Restoration | None] = [None] * len(texts)
        with torch_tf32_scope(torch, identity.allow_tf32):
            model = self._model
            tokenizer = cast(Any, self._tokenizer)
            if self._closed or model is None or tokenizer is None:
                raise RestorerBackendError("restorer_backend_closed", "Restorer is closed.")
            pending: list[tuple[int, list[int]]] = []
            for index, text in enumerate(texts):
                if not restoration_eligible(text):
                    outcomes[index] = Restoration("not_eligible", None, None, None)
                    continue
                if len(text) > settings.max_prompt_characters:
                    outcomes[index] = Restoration("over_limit", None, None, None)
                    continue
                source = normalize_query(text).text
                ids = list(tokenizer(source, truncation=False)["input_ids"])
                if len(ids) > identity.max_input_tokens:
                    # Rule 2: refused, never truncated.
                    outcomes[index] = Restoration("over_limit", None, len(ids), None)
                    continue
                pending.append((index, ids))
            if pending:
                try:
                    padded = tokenizer.pad(
                        {"input_ids": [ids for _, ids in pending]},
                        padding=True,
                        return_tensors="pt",
                    )
                    inputs = {
                        key: value.to(self._device.torch_device) for key, value in padded.items()
                    }
                    with torch.inference_mode():
                        generated = cast(Any, model).generate(
                            **inputs,
                            do_sample=False,
                            num_beams=identity.num_beams,
                            max_new_tokens=identity.max_new_tokens,
                        )
                    rows = generated.detach().to(device="cpu").tolist()
                except Exception:
                    raise RestorerBackendError(
                        "restorer_inference_failed", "Restorer inference failed."
                    ) from None
                if len(rows) != len(pending):
                    raise RestorerBackendError(
                        "restorer_output_invalid", "Restorer output is invalid."
                    )
                for (index, ids), row in zip(pending, rows, strict=True):
                    # The decoder starts with its start token; a finished row holds the end
                    # token, later positions of a batch row are padding.
                    body = row[1:]
                    finished = _EOS_ID in body
                    produced = body[: body.index(_EOS_ID) + 1] if finished else body
                    decoded = tokenizer.decode(produced, skip_special_tokens=True)
                    outcomes[index] = classify_restoration(
                        texts[index],
                        decoded,
                        finished=finished,
                        input_tokens=len(ids),
                        output_tokens=len(produced),
                    )
        if any(outcome is None for outcome in outcomes):
            raise RestorerBackendError("restorer_output_invalid", "Restorer output is invalid.")
        return tuple(cast(Restoration, outcome) for outcome in outcomes)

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


def _check_special_tokens(tokenizer: object) -> None:
    tokens = cast(Any, tokenizer)
    if (tokens.eos_token_id, tokens.pad_token_id, tokens.unk_token_id) != (
        _EOS_ID,
        _PAD_ID,
        _UNK_ID,
    ):
        raise RestorerBackendError(
            "restorer_runtime_incompatible", "Restorer special tokens differ from the snapshot."
        )


def _check_model(model: object) -> None:
    config = getattr(model, "config", None)
    evaluator = getattr(model, "eval", None)
    if (
        config is None
        or list(getattr(config, "architectures", None) or ()) != [_ARCHITECTURE]
        or getattr(config, "eos_token_id", None) != _EOS_ID
        or getattr(config, "pad_token_id", None) != _PAD_ID
        or not callable(evaluator)
        or evaluator() is not model
    ):
        raise RestorerBackendError(
            "restorer_runtime_incompatible", "Restorer model differs from the pinned snapshot."
        )


def _release_runtime_allocations(
    libraries: RestorerLibraries,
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
            raise RestorerBackendError(
                "restorer_cleanup_failed", "Restorer CUDA cleanup is unavailable."
            )
        with suppress(Exception):
            cuda.synchronize(device.inventory_id)
        clear_cublas()
        cuda.empty_cache()
    host_memory_releaser()


def _load_optional_libraries() -> RestorerLibraries:
    try:
        torch = importlib.import_module("torch")
        require_owned_torch_precision(torch)
        transformers = importlib.import_module("transformers")
        transformers_version = transformers.__version__
        torch_version = torch.__version__
        if not isinstance(transformers_version, str) or not isinstance(torch_version, str):
            raise TypeError("runtime version metadata is unavailable")
        return RestorerLibraries(
            torch=torch,
            auto_model=transformers.AutoModelForSeq2SeqLM,
            fast_tokenizer=transformers.PreTrainedTokenizerFast,
            transformers_version=transformers_version,
            torch_version=torch_version,
        )
    except (AttributeError, ImportError, TypeError):
        raise RestorerBackendError(
            "restorer_runtime_unavailable", "Restorer optional runtime is unavailable."
        ) from None


def _validate_libraries(
    libraries: RestorerLibraries, settings: RestorerSettings, selection: _DeviceSelection
) -> None:
    if libraries.transformers_version != RESTORER_TRANSFORMERS_VERSION or not (
        libraries.torch_version.startswith(RESTORER_TORCH_VERSION_PREFIX)
    ):
        raise RestorerBackendError(
            "restorer_runtime_incompatible", "Restorer runtime versions are incompatible."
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
        raise RestorerBackendError(
            "restorer_device_unavailable", "Restorer CUDA device is unavailable."
        )
    try:
        validate_device_dtype(libraries.torch, selection.torch_device, settings.identity.dtype)
    except RuntimeError as error:
        raise RestorerBackendError("restorer_dtype_unsupported", str(error)) from error


def _parse_device(device_id: str) -> _DeviceSelection:
    if device_id == "cpu":
        return _DeviceSelection(torch_device="cpu", inventory_id=None)
    index = device_id.removeprefix("cuda:")
    if not device_id.startswith("cuda:") or not index.isdigit() or str(int(index)) != index:
        raise RestorerBackendError(
            "restorer_device_invalid", "Restorer device identifier is invalid."
        )
    return _DeviceSelection(torch_device=device_id, inventory_id=int(index))


def _admit_resources(
    settings: RestorerSettings, selection: _DeviceSelection, inventory: ResourceInventory
) -> None:
    weight_bytes = RESTORER_MODEL_WEIGHT_BYTES
    if settings.identity.dtype != "float32":
        weight_bytes //= 2
    if (
        inventory.host.available_bytes < settings.max_ram_bytes
        or settings.max_ram_bytes < weight_bytes
    ):
        raise RestorerBackendError(
            "restorer_ram_unavailable", "Restorer host RAM budget is unavailable or insufficient."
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
        raise RestorerBackendError(
            "restorer_vram_unavailable", "Restorer VRAM budget is unavailable or insufficient."
        )


def _max_memory(settings: RestorerSettings, selection: _DeviceSelection) -> dict[str | int, int]:
    if selection.inventory_id is None:
        return {"cpu": settings.max_ram_bytes}
    return {
        selection.inventory_id: settings.vram_budget_bytes(selection.torch_device),
        "cpu": settings.max_ram_bytes,
    }


__all__ = [
    "Restoration",
    "RestorerBackend",
    "RestorerBackendError",
    "RestorerLibraries",
    "TransformersRestorerBackendFactory",
    "classify_restoration",
]

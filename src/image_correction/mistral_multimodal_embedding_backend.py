"""Offline Mistral still-image and raw-text embedding on an owned device."""

from __future__ import annotations

import asyncio
import importlib
import importlib.abc
import importlib.util
import math
import os
import sys
from collections import deque
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import monotonic
from types import ModuleType
from typing import Any, cast
from uuid import uuid4

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .embedding_families import MISTRAL_EMBEDDING_FAMILY
from .embedding_gemma2_backend import _release_runtime_allocations
from .embedding_inputs import EmbeddingImage
from .managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingError,
    ManagedEmbeddingRole,
    ManagedEmbeddingSettings,
    ManagedEmbeddingWorkerExhaustedError,
)
from .mistral_multimodal_embedding_artifacts import WEIGHTS_FILE, open_mistral_snapshot
from .paths import managed_environment_paths, managed_worker_environment_paths
from .qwen_embedding_backend import (
    _DeviceSelection,
    _join_owned_future,
    _parse_device,
    _release_host_working_set,
)
from .resource_admission import admit_free
from .resource_envelope import discover_resource_inventory, validate_managed_cuda_environment
from .resources import (
    require_owned_torch_precision,
    torch_tf32_scope,
    validate_device_dtype,
)
from .wait_limits import bounded_int32

# These are the reviewed module graph and supported loader API, not runtime model choices.
_MODULES = (
    "configuration_mistral_contrastive",
    "modeling_mistral_contrastive",
    "image_transforms",
    "image_processing_mistral_contrastive",
)
# Safety-bound: only this installed loader API was inspected for local code and state loading.
_TRANSFORMERS_VERSION = "5.17.0"
_UNIT_VECTOR_TOLERANCE = 1e-4  # Float32 normalization integrity, independent of quality parity.


@contextmanager
def mistral_embedding_environment(settings: ManagedEmbeddingSettings) -> Iterator[None]:
    """Set local caches and offline flags for the dedicated listener before its imports."""

    values = managed_environment_paths(
        settings.project_root, settings.cache_path, settings.temp_path, None
    )
    values.update(
        managed_worker_environment_paths(
            settings.project_root,
            str(settings.cache_path),
            str(settings.temp_path),
            {
                "HF_MODULES_CACHE": "modules",
                "HF_ASSETS_CACHE": "assets",
                "TORCH_EXTENSIONS_DIR": "extensions",
                "TRITON_CACHE_DIR": "triton",
            },
        )
    )
    values.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_DISABLE_UPDATE_CHECK="1",
        HF_TOKEN_PATH=str(settings.cache_path / "unused-token"),
    )
    previous = {key: os.environ.get(key) for key in values}
    try:
        os.environ.update(values)
        yield
    finally:
        for key, original in previous.items():
            if original is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = original


def _require_offline(settings: ManagedEmbeddingSettings) -> None:
    hub = importlib.import_module("huggingface_hub.constants")
    transformers = importlib.import_module("transformers.utils.hub")
    paths = (
        (hub.HF_HOME, settings.cache_path / "huggingface"),
        (hub.HF_HUB_CACHE, settings.cache_path / "huggingface" / "hub"),
        (transformers.HF_MODULES_CACHE, settings.cache_path / "modules"),
    )
    if (
        not hub.HF_HUB_OFFLINE
        or os.environ.get("TRANSFORMERS_OFFLINE") != "1"
        or os.environ.get("HF_HUB_DISABLE_IMPLICIT_TOKEN") != "1"
        or any(Path(actual).resolve() != expected.resolve() for actual, expected in paths)
    ):
        raise ValueError("Mistral requires a project-local offline process before library import")


class _VerifiedSourceLoader(importlib.abc.SourceLoader):
    """Provide one authenticated source file through Python's import loader protocol."""

    def __init__(self, name: str, payload: bytes) -> None:
        self._name = name
        self._payload = payload
        self._filename = f"<reviewed {name}>"

    def get_filename(self, fullname: str) -> str:
        if fullname != self._name:
            raise ImportError("Mistral source module was not reviewed")
        return self._filename

    def get_data(self, path: str) -> bytes:
        if path != self._filename:
            raise OSError("Mistral source loader only reads the verified file")
        return self._payload


@contextmanager
def _reviewed_modules(metadata: dict[str, bytes]) -> Iterator[dict[str, ModuleType]]:
    """Exec verified bytes in their own package, without the Auto remote-code cache."""

    package_name = f"_image_correction_clipstral_{uuid4().hex}"
    package = ModuleType(package_name)
    package.__path__ = []  # Relative imports can resolve only the modules registered here.
    sys.modules[package_name] = package
    owned: dict[str, ModuleType] = {}
    try:
        for name in _MODULES:
            full_name = f"{package_name}.{name}"
            loader = _VerifiedSourceLoader(full_name, metadata[f"{name}.py"])
            spec = importlib.util.spec_from_loader(full_name, loader)
            if spec is None:
                raise ImportError("Mistral source module specification is invalid")
            module = importlib.util.module_from_spec(spec)
            sys.modules[full_name] = module
            owned[name] = module
            loader.exec_module(module)
        yield owned
    finally:
        for name in owned:
            sys.modules.pop(f"{package_name}.{name}", None)
        sys.modules.pop(package_name, None)


def _load_components(
    settings: ManagedEmbeddingSettings, device: _DeviceSelection, torch: Any
) -> tuple[Any, Any, Any]:
    snapshot = open_mistral_snapshot(settings)
    metadata = snapshot.read_metadata()
    state = importlib.import_module("safetensors.torch").load(snapshot.read(WEIGHTS_FILE))
    with _reviewed_modules(metadata) as modules:
        config_cls = modules[_MODULES[0]].MistralContrastiveConfig
        model_cls = modules[_MODULES[1]].MistralContrastiveModel
        processor_cls = modules[_MODULES[3]].MistralContrastiveImageProcessor
        model_config = loads_bounded(metadata["config.json"], max_depth=MAX_STORED_JSON_DEPTH)
        config = config_cls(**model_config)
        tokenizer_definition = importlib.import_module("tokenizers").Tokenizer.from_str(
            metadata["tokenizer.json"].decode("utf-8")
        )
        tokenizer_opts = loads_bounded(
            metadata["tokenizer_config.json"], max_depth=MAX_STORED_JSON_DEPTH
        )
        tokenizer_opts["padding_side"] = "right"
        tokenizer_class = importlib.import_module(
            "transformers.tokenization_utils_tokenizers"
        ).TokenizersBackend
        tokenizer = tokenizer_class(tokenizer_object=tokenizer_definition, **tokenizer_opts)
        if (
            config.projection_dim != settings.dimensions
            or tokenizer.eos_token_id != config.eos_token_id
            or tokenizer.pad_token_id is None
            or tokenizer.pad_token_id == config.eos_token_id
            or tokenizer.padding_side != "right"
        ):
            raise ValueError("Mistral tokenizer or projection differs from the reviewed contract")
        image = settings.mistral_image
        processor = (
            None
            if image is None
            else processor_cls(
                transform=image.transform, size=image.size, use_cv2_resize=image.use_cv2_resize
            )
        )
        if (
            processor is not None
            and image is not None
            and (processor.size, processor.transform, processor.use_cv2_resize)
            != (image.size, image.transform, image.use_cv2_resize)
        ):
            raise ValueError("Mistral processor did not apply the configured image preset")
        model, report = model_cls.from_pretrained(
            None,
            config=config,
            state_dict=state,
            dtype=getattr(torch, settings.dtype),
            device_map=device.torch_device,
            cache_dir=str(settings.cache_path),
            offload_folder=str(settings.temp_path),
            local_files_only=True,
            use_safetensors=True,
            output_loading_info=True,
        )
        if any(
            report[key]
            for key in ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs")
        ):
            raise ValueError("Mistral checkpoint did not match its reviewed model")
        return model.eval(), tokenizer, processor


class MistralMultimodalEmbeddingBackendFactory:
    """Admit and load one worker for each selected device."""

    def __init__(self, settings: ManagedEmbeddingSettings) -> None:
        self._settings = settings

    def preload_libraries(self) -> None:
        _require_offline(self._settings)
        if version("transformers") != _TRANSFORMERS_VERSION:
            raise ValueError("Mistral loader requires the inspected Transformers version")
        importlib.import_module("safetensors.torch")
        image = self._settings.mistral_image
        if image is not None:
            importlib.import_module("torchvision.transforms")
            if image.opencv_version is not None:
                if version("opencv-python-headless") != image.opencv_version:
                    raise ValueError("Mistral OpenCV distribution differs from its profile")
                for other in (
                    "opencv-python",
                    "opencv-contrib-python",
                    "opencv-contrib-python-headless",
                ):
                    try:
                        version(other)
                    except PackageNotFoundError:
                        continue
                    raise ValueError("multiple OpenCV distributions own the cv2 module")
                cv2 = importlib.import_module("cv2")
                if cv2.__version__ != ".".join(image.opencv_version.split(".")[:3]):
                    raise ValueError("Mistral OpenCV module differs from its distribution")

    async def __call__(
        self, settings: ManagedEmbeddingSettings, *, device_id: str
    ) -> MistralMultimodalEmbeddingBackend:
        if (
            settings != self._settings
            or settings.family != MISTRAL_EMBEDDING_FAMILY
            or device_id not in settings.device_ids
        ):
            raise ManagedEmbeddingError(
                "managed_embedding_backend_unavailable", "Mistral worker selection is invalid."
            )
        return await asyncio.to_thread(self._load, settings, device_id)

    def _load(
        self, settings: ManagedEmbeddingSettings, device_id: str
    ) -> MistralMultimodalEmbeddingBackend:
        torch: Any = None
        fraction: float | None = None
        acquired = False
        model = tokenizer = processor = None
        selection = _parse_device(device_id)
        try:
            self.preload_libraries()
            torch = importlib.import_module("torch")
            require_owned_torch_precision(torch)
            index = selection.inventory_id
            if index is not None:
                validate_managed_cuda_environment()
            inventory = discover_resource_inventory(
                settings.resource_probe_timeout_seconds, index is not None
            )
            weight_size = open_mistral_snapshot(settings).weight_bytes
            # Admission estimate for digest buffering, Safetensors staging and dtype casting.
            model_size = weight_size * (2 if settings.dtype == "float32" else 1)
            staging = weight_size * 2 + model_size
            if (
                settings.max_ram_bytes < staging * settings.worker_count
                or inventory.host.available_bytes < settings.max_ram_bytes
            ):
                raise ValueError(
                    "Mistral host RAM budget is insufficient for the selected topology"
                )
            validate_device_dtype(torch, selection.torch_device, settings.dtype)
            if index is not None:
                budget = settings.vram_budget_bytes(device_id)
                gpu = next((item for item in inventory.devices if item.device_id == index), None)
                if (
                    gpu is None
                    or model_size > budget
                    or not admit_free(
                        budget, settings.resources.gpu_reserve_bytes, gpu.available_bytes
                    )
                ):
                    raise ValueError("Mistral device budget is insufficient")
                total = torch.cuda.get_device_properties(index).total_memory
                fraction = torch.cuda.get_per_process_memory_fraction(index)
                acquired = True
                torch.cuda.set_per_process_memory_fraction(budget / total, index)
            acquired = True
            torch.set_num_threads(bounded_int32(settings.resources.cpu_threads))
            with torch_tf32_scope(torch, settings.allow_tf32):
                model, tokenizer, processor = _load_components(settings, selection, torch)
            return MistralMultimodalEmbeddingBackend(
                settings, selection, torch, model, tokenizer, processor, fraction
            )
        except Exception:
            # Cleanup runs outside the exception handler so its traceback owns no model.
            pass
        model = tokenizer = processor = None
        if acquired:
            _release(torch, selection, fraction)
        raise ManagedEmbeddingError(
            "managed_embedding_backend_unavailable", "Mistral worker could not be loaded."
        ) from None


def _release(torch: Any, device: _DeviceSelection, fraction: float | None) -> None:
    try:
        _release_runtime_allocations(torch, device, _release_host_working_set)
        if fraction is not None:
            torch.cuda.set_per_process_memory_fraction(fraction, device.inventory_id)
    except Exception:
        raise ManagedEmbeddingError(
            "managed_embedding_cleanup_failed", "Mistral worker release was not proved."
        ) from None


class MistralMultimodalEmbeddingBackend:
    """One verified encoder whose model and executor drain together."""

    def __init__(
        self,
        settings: ManagedEmbeddingSettings,
        device: _DeviceSelection,
        torch: Any,
        model: Any,
        tokenizer: Any,
        processor: Any,
        fraction: float | None,
    ) -> None:
        self._settings = settings
        self._device = device
        self._torch = torch
        self._model = model
        self._tokenizer = tokenizer
        self._processor = processor
        self._fraction = fraction
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mistral-embedding")
        self._close_task: asyncio.Task[None] | None = None

    async def encode(
        self, inputs: Sequence[str], *, instruction: str | None
    ) -> ManagedEmbeddingBackendResult:
        raise ManagedEmbeddingError(
            "managed_embedding_invalid_input", "Mistral requires an explicit role."
        )

    async def encode_role(
        self, inputs: Sequence[object], *, role: ManagedEmbeddingRole
    ) -> ManagedEmbeddingBackendResult | tuple[tuple[float, ...], ...]:
        return await self.encode_role_before(
            inputs, role=role, deadline=monotonic() + self._settings.request_timeout_seconds
        )

    async def encode_role_before(
        self, inputs: Sequence[object], *, role: ManagedEmbeddingRole, deadline: float
    ) -> ManagedEmbeddingBackendResult | tuple[tuple[float, ...], ...]:
        if self._close_task is not None:
            raise ManagedEmbeddingError(
                "managed_embedding_backend_closed", "Mistral worker is closed."
            )
        future = asyncio.get_running_loop().run_in_executor(
            self._executor, self._encode_with_oom_split, tuple(inputs), role, deadline
        )
        cancelled = await _join_owned_future(future)
        if cancelled:
            raise asyncio.CancelledError
        return future.result()

    def _encode_with_oom_split(
        self, inputs: tuple[object, ...], role: ManagedEmbeddingRole, deadline: float
    ) -> ManagedEmbeddingBackendResult | tuple[tuple[float, ...], ...]:
        if not 1 <= len(inputs) <= self._settings.max_batch_inputs:
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input", "Mistral batch is out of bounds."
            )
        limit = self._settings.mistral_oom_split_limit
        assert limit is not None
        pending = deque([inputs])
        vectors: list[tuple[float, ...]] = []
        counts: list[int] = []
        splits = 0
        oom_class = getattr(self._torch, "OutOfMemoryError", ())
        while pending:
            if monotonic() >= deadline:
                raise ManagedEmbeddingWorkerExhaustedError(
                    "managed_embedding_timeout", "Mistral batch deadline elapsed."
                )
            part = pending.popleft()
            try:
                result = self._encode(part, role)
            except oom_class:
                # The caught traceback's tensor references are gone before clearing the cache.
                pass
            else:
                if isinstance(result, ManagedEmbeddingBackendResult):
                    vectors.extend(result.vectors)
                    counts.extend(result.token_counts)
                else:
                    vectors.extend(result)
                continue
            if len(part) == 1 or splits >= limit:
                raise ManagedEmbeddingWorkerExhaustedError(
                    "managed_embedding_backend_unavailable",
                    "Mistral exhausted its batch OOM recovery budget.",
                )
            if self._device.inventory_id is not None:
                try:
                    with self._torch.cuda.device(self._device.inventory_id):
                        self._torch.cuda.empty_cache()
                except Exception:
                    raise ManagedEmbeddingWorkerExhaustedError(
                        "managed_embedding_backend_unavailable",
                        "Mistral allocator recovery failed.",
                    ) from None
            midpoint = len(part) // 2
            pending.appendleft(part[midpoint:])
            pending.appendleft(part[:midpoint])
            splits += 1
        if role == "image":
            return tuple(vectors)
        return ManagedEmbeddingBackendResult(tuple(vectors), tuple(counts))

    def _encode(
        self, inputs: tuple[object, ...], role: ManagedEmbeddingRole
    ) -> ManagedEmbeddingBackendResult | tuple[tuple[float, ...], ...]:
        try:
            with (
                self._torch.inference_mode(),
                torch_tf32_scope(self._torch, self._settings.allow_tf32),
            ):
                if role == "image":
                    return self._vectors(self._images(inputs), len(inputs))
                if role not in ("query", "document"):
                    raise ManagedEmbeddingError(
                        "managed_embedding_invalid_input", "Mistral embedding role is invalid."
                    )
                features, counts = self._text(inputs)
                return ManagedEmbeddingBackendResult(self._vectors(features, len(inputs)), counts)
        except ManagedEmbeddingError:
            raise
        except getattr(self._torch, "OutOfMemoryError", ()):
            raise
        except Exception:
            raise ManagedEmbeddingError(
                "managed_embedding_failed", "Mistral could not encode the admitted batch."
            ) from None

    def _text(self, inputs: tuple[object, ...]) -> tuple[Any, tuple[int, ...]]:
        tokenizer = self._tokenizer
        if any(
            not isinstance(item, str)
            or any(token in item for token in tokenizer.all_special_tokens if token)
            for item in inputs
        ):
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input",
                "Mistral requires raw text without control tokens.",
            )
        encoded = tokenizer(
            list(inputs),
            add_special_tokens=True,
            padding=True,
            truncation=False,
            return_attention_mask=True,
            return_tensors="pt",
        )
        ids, mask = encoded.input_ids, encoded.attention_mask
        counts = []
        for row, attention in zip(ids.tolist(), mask.tolist(), strict=True):
            count = sum(attention)
            if (
                count < 1
                or attention != [1] * count + [0] * (len(row) - count)
                or row[count - 1] != tokenizer.eos_token_id
                or row.count(tokenizer.eos_token_id) != 1
                or any(token != tokenizer.pad_token_id for token in row[count:])
            ):
                raise ManagedEmbeddingError(
                    "managed_embedding_invalid_input",
                    "Mistral tokenizer produced invalid EOS or padding.",
                )
            if count > self._settings.max_length_tokens:
                raise ManagedEmbeddingError(
                    "managed_embedding_token_limit",
                    "Mistral input exceeds the configured token budget.",
                )
            counts.append(count)
        device = self._device.torch_device
        return self._model.get_text_features(ids.to(device), mask.to(device)), tuple(counts)

    def _images(self, inputs: tuple[object, ...]) -> Any:
        if self._processor is None or any(
            not isinstance(image, EmbeddingImage) for image in inputs
        ):
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input", "Mistral requires decoded still images."
            )
        images = cast(tuple[EmbeddingImage, ...], inputs)
        preset = self._settings.mistral_image
        if preset is None:
            raise ValueError("Mistral image preprocessing is unavailable")
        # Center crop resizes the short side first and stages the full long side.
        if preset.transform == "center_crop":
            pixel_count = sum(
                preset.size
                * math.ceil(
                    preset.size * max(image.width, image.height) / min(image.width, image.height)
                )
                for image in images
            )
        else:
            pixel_count = len(images) * preset.max_edge**2
        if pixel_count * 3 * 4 > self._settings.max_ram_bytes:
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_input",
                "Mistral image preprocessing exceeds its RAM bound.",
            )
        pixels = self._processor([image.pixels for image in images])["pixel_values"]
        device = self._device.torch_device
        dtype = getattr(self._torch, self._settings.dtype)
        ready = (
            [item.to(device=device, dtype=dtype) for item in pixels]
            if isinstance(pixels, list)
            else pixels.to(device=device, dtype=dtype)
        )
        return self._model.get_image_features(ready)

    def _vectors(self, features: Any, count: int) -> tuple[tuple[float, ...], ...]:
        if (
            not isinstance(features, self._torch.Tensor)
            or tuple(features.shape) != (count, self._settings.dimensions)
            or features.dtype != self._torch.float32
        ):
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_response",
                "Mistral returned an invalid embedding shape or dtype.",
            )
        vectors = tuple(tuple(row) for row in features.cpu().tolist())
        if any(
            not math.isclose(
                math.fsum(value * value for value in row), 1.0, abs_tol=_UNIT_VECTOR_TOLERANCE
            )
            for row in vectors
        ):
            raise ManagedEmbeddingError(
                "managed_embedding_invalid_response", "Mistral returned a non-unit embedding."
            )
        return vectors

    async def aclose(self) -> None:
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._close())
        cancelled = await _join_owned_future(self._close_task)
        self._close_task.result()
        if cancelled:
            raise asyncio.CancelledError

    async def _close(self) -> None:
        await asyncio.to_thread(self._executor.shutdown, wait=True, cancel_futures=True)
        self._model = self._tokenizer = self._processor = None
        await asyncio.to_thread(_release, self._torch, self._device, self._fraction)

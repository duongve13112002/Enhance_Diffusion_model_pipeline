"""CPU-only tests for the concrete managed Qwen embedding backend."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
import torch

import image_correction.qwen_embedding_backend as backend_module
from image_correction.managed_embeddings import ManagedEmbeddingSettings
from image_correction.qwen_embedding_backend import (
    QwenEmbeddingBackendError,
    QwenEmbeddingLibraries,
    TransformersQwenEmbeddingBackendFactory,
)
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory
from tests.support.precision import configured_cudnn, precision_backends
from tests.support.resource_profiles import embedding_resource_block


def _settings(
    root: Path,
    *,
    gpus: tuple[int, ...] = (),
    vram: int = 4_000_000_000,
    reserve: int = 0,
    max_ram_bytes: int = 4_000_000_000,
    cpu_threads: int = 2,
    **overrides: object,
) -> ManagedEmbeddingSettings:
    """No ``gpus`` builds the CPU slot."""
    values: dict[str, object] = {
        "resources": embedding_resource_block(
            gpus, vram=vram, ram=max_ram_bytes, reserve=reserve, cpu_threads=cpu_threads
        ),
        "allow_tf32": False,
        "provider": "managed_local",
        "family": "qwen3_embedding",
        "modalities": ("text",),
        "model": "Qwen/Qwen3-Embedding-0.6B",
        "revision": "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        "project_root": root,
        "snapshot_path": root / "models/embeddings/qwen3",
        "allow_download": False,
        "dimensions": 32,
        "instruction": "Retrieve relevant image-correction evidence.",
        "dtype": "float32",
        "attention_implementation": "eager",
        "max_length_tokens": 128,
        "max_batch_inputs": 8,
        "max_concurrent_requests": 4,
        "max_queue_requests": 4,
        "max_input_characters": 256,
        "max_total_characters": 512,
        "request_timeout_seconds": 2.0,
        "close_timeout_seconds": 2.0,
        "backend_close_timeout_seconds": 1.0,
        "batch_window_seconds": 0.0,
        "idle_ram_tolerance_bytes": 64_000_000,
        "resource_probe_timeout_seconds": 0.25,
        "cache_path": root / ".cache/embedding-test",
        "temp_path": root / ".tmp/embedding-test",
    }
    values.update(overrides)
    return ManagedEmbeddingSettings.model_validate(values)


class _Batch(dict[str, torch.Tensor]):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.target: str | None = None

    def to(self, target: str) -> _Batch:
        self.target = target
        return self


class _Tokenizer:
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[str, ...], dict[str, object]]] = []

    def __call__(self, texts: tuple[str, ...], **kwargs: object) -> _Batch:
        self.calls.append((texts, kwargs))
        input_rows = tuple(
            ((10, 20, 30) if index == 0 else (0, 40 + index, 50 + index))
            for index, _text in enumerate(texts)
        )
        mask_rows = tuple(
            ((1, 1, 1) if index == 0 else (0, 1, 1)) for index, _text in enumerate(texts)
        )
        return _Batch(
            input_ids=torch.tensor(input_rows, dtype=torch.long),
            attention_mask=torch.tensor(mask_rows, dtype=torch.long),
        )


class _TokenizerLoader:
    kwargs: ClassVar[dict[str, object]] = {}
    tokenizer = _Tokenizer()

    @classmethod
    def from_pretrained(cls, _path: str, **kwargs: object) -> object:
        cls.kwargs = kwargs
        cls.tokenizer = _Tokenizer()
        return cls.tokenizer


class _Model:
    def __init__(self) -> None:
        self.evaluated = False

    def eval(self) -> _Model:
        self.evaluated = True
        return self

    def __call__(self, **batch: torch.Tensor) -> object:
        ids = batch["input_ids"]
        width = 64
        hidden = torch.stack(
            tuple(
                torch.stack(
                    tuple(torch.arange(width, dtype=torch.float32) + float(token) for token in row)
                )
                for row in ids
            )
        )
        return SimpleNamespace(last_hidden_state=hidden)


class _ModelLoader:
    kwargs: ClassVar[dict[str, object]] = {}
    model = _Model()

    @classmethod
    def from_pretrained(cls, _path: str, **kwargs: object) -> object:
        cls.kwargs = kwargs
        cls.model = _Model()
        return cls.model


class _HalfPrecisionModel(_Model):
    def __call__(self, **batch: torch.Tensor) -> object:
        outputs = super().__call__(**batch)
        return SimpleNamespace(last_hidden_state=outputs.last_hidden_state.half())


class _HalfPrecisionModelLoader:
    @classmethod
    def from_pretrained(cls, _path: str, **_kwargs: object) -> object:
        return _HalfPrecisionModel()


class _TrackedModel:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def __del__(self) -> None:
        self._events.append("model_released")


class _ObservedCuda:
    def __init__(self, events: list[str], allocated: object = 0) -> None:
        self._events = events
        self._allocated = allocated

    def synchronize(self, _device_id: int) -> None:
        self._events.append("synchronized")

    def memory_allocated(self, _device_id: int) -> object:
        self._events.append("allocator_probed")
        return self._allocated

    @staticmethod
    def is_available() -> bool:
        return True

    @staticmethod
    def device_count() -> int:
        return 1

    def empty_cache(self) -> None:
        self._events.append("cache_cleared")


class _ObservedCore:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def _cuda_clearCublasWorkspaces(self) -> None:  # noqa: N802
        self._events.append("cublas_cleared")


def _libraries() -> QwenEmbeddingLibraries:
    return QwenEmbeddingLibraries(
        torch=torch,
        auto_model=_ModelLoader,
        auto_tokenizer=_TokenizerLoader,
        transformers_version="5.17.0",
        torch_version="2.14.0+cpu",
    )


def _inventory(
    *,
    with_cuda: bool = False,
    cuda_available: int = 8_000_000_000,
) -> ResourceInventory:
    devices = (
        (DeviceMemory(device_id=0, total_bytes=9_000_000_000, available_bytes=cuda_available),)
        if with_cuda
        else ()
    )
    return ResourceInventory(
        host=HostMemory(total_bytes=32_000_000_000, available_bytes=16_000_000_000),
        devices=devices,
    )


@pytest.mark.asyncio
async def test_factory_loads_offline_and_encodes_with_official_query_shape(
    project_tmp: Path,
) -> None:
    settings = _settings(project_tmp, max_length_tokens=77)
    seen_probe: list[tuple[float, bool]] = []
    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=_libraries,
        resource_probe=lambda timeout, include_gpus: (
            seen_probe.append((timeout, include_gpus)) or _inventory()
        ),
        host_memory_releaser=lambda: None,
    )

    backend = await factory(settings, device_id="cpu")
    result = await backend.encode(
        ("Hồ Hoàn Kiếm", "winter police uniform"),
        instruction=settings.instruction,
    )

    assert len(result.vectors) == 2
    assert result.token_counts == (3, 2)
    from image_correction.resources import configured_tf32

    assert result.execution_precision is not None
    assert result.execution_precision["tf32"] == configured_tf32(False)
    assert all(len(vector) == 32 for vector in result.vectors)
    assert all(
        sum(value * value for value in vector) == pytest.approx(1.0) for vector in result.vectors
    )
    assert seen_probe == [(0.25, False)]
    texts, tokenizer_call = _TokenizerLoader.tokenizer.calls[0]
    assert texts == (
        "Instruct: Retrieve relevant image-correction evidence.\nQuery:Hồ Hoàn Kiếm",
        "Instruct: Retrieve relevant image-correction evidence.\nQuery:winter police uniform",
    )
    assert tokenizer_call["max_length"] == 77
    assert _TokenizerLoader.kwargs == {
        "cache_dir": str(settings.cache_path),
        "local_files_only": True,
        "padding_side": "left",
        "trust_remote_code": False,
        "use_fast": True,
    }
    assert _ModelLoader.kwargs["local_files_only"] is True
    assert _ModelLoader.kwargs["trust_remote_code"] is False
    assert _ModelLoader.kwargs["use_safetensors"] is True
    assert _ModelLoader.kwargs["device_map"] == "cpu"
    assert _ModelLoader.kwargs["max_memory"] == {"cpu": 4_000_000_000}

    await backend.aclose()
    await backend.aclose()
    with pytest.raises(QwenEmbeddingBackendError, match="closed"):
        await backend.encode(("late",), instruction=settings.instruction)


@pytest.mark.asyncio
async def test_document_embedding_omits_query_instruction(project_tmp: Path) -> None:
    settings = _settings(project_tmp)
    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=_libraries,
        resource_probe=lambda _timeout, _include_gpus: _inventory(),
        host_memory_releaser=lambda: None,
    )
    backend = await factory(settings, device_id="cpu")

    result = await backend.encode(("authoritative source passage",), instruction=None)

    assert len(result.vectors) == 1
    assert result.token_counts == (3,)
    assert _TokenizerLoader.tokenizer.calls[0][0] == ("authoritative source passage",)
    await backend.aclose()


@pytest.mark.asyncio
async def test_preloaded_libraries_are_imported_once_and_reused_by_the_first_load(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(project_tmp)
    imports: list[int] = []
    baseline_checks: list[object] = []
    monkeypatch.setattr(backend_module, "require_owned_torch_precision", baseline_checks.append)

    def loader() -> QwenEmbeddingLibraries:
        imports.append(1)
        return _libraries()

    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=loader,
        resource_probe=lambda _timeout, _include_gpus: _inventory(),
        host_memory_releaser=lambda: None,
    )
    factory.preload_libraries()
    assert imports == [1]
    assert baseline_checks == []

    for expected_checks in (1, 2):
        backend = await factory(settings, device_id="cpu")
        await backend.aclose()
        # One import at start-up; the TF32 baseline check still runs on every load (F3).
        assert imports == [1]
        assert len(baseline_checks) == expected_checks


@pytest.mark.asyncio
async def test_without_preload_the_first_load_imports_the_libraries(project_tmp: Path) -> None:
    settings = _settings(project_tmp)
    imports: list[int] = []

    def loader() -> QwenEmbeddingLibraries:
        imports.append(1)
        return _libraries()

    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=loader,
        resource_probe=lambda _timeout, _include_gpus: _inventory(),
        host_memory_releaser=lambda: None,
    )
    backend = await factory(settings, device_id="cpu")
    await backend.aclose()
    assert imports == [1]


@pytest.mark.asyncio
async def test_half_precision_hidden_state_is_normalized_in_float32(
    project_tmp: Path,
) -> None:
    settings = _settings(project_tmp, dtype="float16")
    base = _libraries()
    libraries = QwenEmbeddingLibraries(
        torch=base.torch,
        auto_model=_HalfPrecisionModelLoader,
        auto_tokenizer=base.auto_tokenizer,
        transformers_version=base.transformers_version,
        torch_version=base.torch_version,
    )
    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=lambda: libraries,
        resource_probe=lambda _timeout, _include_gpus: _inventory(),
        host_memory_releaser=lambda: None,
    )
    backend = await factory(settings, device_id="cpu")

    result = await backend.encode(("Hồ Hoàn Kiếm",), instruction=settings.instruction)

    assert sum(value * value for value in result.vectors[0]) == pytest.approx(
        1.0,
        rel=1e-5,
        abs=1e-6,
    )
    await backend.aclose()


@pytest.mark.asyncio
async def test_close_releases_model_before_clearing_cuda_cache(project_tmp: Path) -> None:
    events: list[str] = []
    libraries = QwenEmbeddingLibraries(
        torch=SimpleNamespace(  # type: ignore[arg-type]
            backends=precision_backends(),
            cuda=_ObservedCuda(events),
            _C=_ObservedCore(events),
        ),
        auto_model=_ModelLoader,
        auto_tokenizer=_TokenizerLoader,
        transformers_version="5.17.0",
        torch_version="2.14.0+cu130",
    )
    backend = backend_module._TransformersQwenEmbeddingBackend(
        settings=_settings(project_tmp),
        device=backend_module._DeviceSelection(torch_device="cuda:0", inventory_id=0),
        libraries=libraries,
        model=_TrackedModel(events),
        tokenizer=object(),
        host_memory_releaser=lambda: events.append("host_released"),
    )

    await backend.aclose()

    assert events.index("model_released") < events.index("cache_cleared")
    assert events.index("cache_cleared") < events.index("allocator_probed")
    assert events.index("allocator_probed") < events.index("host_released")


class _NoAllocatorProbeCuda(_ObservedCuda):
    memory_allocated = None  # type: ignore[assignment]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cuda_factory",
    [
        lambda events: _ObservedCuda(events, allocated=1),
        lambda events: _ObservedCuda(events, allocated=True),
        lambda events: _ObservedCuda(events, allocated=0.0),
        lambda events: _NoAllocatorProbeCuda(events),
    ],
    ids=["leftover_bytes", "bool_answer", "float_answer", "probe_missing"],
)
async def test_close_fails_closed_unless_allocator_returns_to_zero(
    project_tmp: Path,
    cuda_factory: Any,
) -> None:
    events: list[str] = []
    libraries = QwenEmbeddingLibraries(
        torch=SimpleNamespace(  # type: ignore[arg-type]
            backends=precision_backends(),
            cuda=cuda_factory(events),
            _C=_ObservedCore(events),
        ),
        auto_model=_ModelLoader,
        auto_tokenizer=_TokenizerLoader,
        transformers_version="5.17.0",
        torch_version="2.14.0+cu130",
    )
    backend = backend_module._TransformersQwenEmbeddingBackend(
        settings=_settings(project_tmp),
        device=backend_module._DeviceSelection(torch_device="cuda:0", inventory_id=0),
        libraries=libraries,
        model=_TrackedModel(events),
        tokenizer=object(),
        host_memory_releaser=lambda: events.append("host_released"),
    )

    with pytest.raises(QwenEmbeddingBackendError) as caught:
        await backend.aclose()

    assert caught.value.code == "managed_embedding_cleanup_failed"
    assert "allocator" in str(caught.value)


@pytest.mark.asyncio
async def test_failed_model_evaluation_releases_partial_runtime_allocations(
    project_tmp: Path,
) -> None:
    events: list[str] = []

    class FailingEvalModel(_TrackedModel):
        def eval(self) -> object:
            events.append("eval_failed")
            raise RuntimeError("synthetic evaluation failure")

    class FailingModelLoader:
        @classmethod
        def from_pretrained(cls, _path: str, **_kwargs: object) -> object:
            return FailingEvalModel(events)

    libraries = QwenEmbeddingLibraries(
        torch=SimpleNamespace(  # type: ignore[arg-type]
            backends=precision_backends(),
            cuda=_ObservedCuda(events),
            _C=_ObservedCore(events),
            float16=object(),
            set_num_threads=lambda _count: None,
        ),
        auto_model=FailingModelLoader,
        auto_tokenizer=_TokenizerLoader,
        transformers_version="5.17.0",
        torch_version="2.14.0+cu130",
    )
    settings = _settings(project_tmp, gpus=(0,), dtype="float16", vram=4_000_000_000)
    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=lambda: libraries,
        resource_probe=lambda _timeout, _include_gpus: _inventory(with_cuda=True),
        cuda_environment_validator=lambda: None,
        host_memory_releaser=lambda: events.append("host_released"),
    )

    with pytest.raises(QwenEmbeddingBackendError) as caught:
        await factory(settings, device_id="CUDA0")

    assert caught.value.code == "managed_embedding_backend_unavailable"
    assert "model_released" in events
    assert events.index("model_released") < events.index("cache_cleared")
    assert events.index("cache_cleared") < events.index("host_released")


@pytest.mark.asyncio
async def test_cleanup_failure_still_shuts_down_owned_executor(project_tmp: Path) -> None:
    libraries = QwenEmbeddingLibraries(
        torch=torch,
        auto_model=_ModelLoader,
        auto_tokenizer=_TokenizerLoader,
        transformers_version="5.17.0",
        torch_version="2.14.0+cpu",
    )

    def fail_host_release() -> None:
        raise QwenEmbeddingBackendError(
            "managed_embedding_cleanup_failed",
            "synthetic cleanup failure",
        )

    backend = backend_module._TransformersQwenEmbeddingBackend(
        settings=_settings(project_tmp),
        device=backend_module._DeviceSelection(torch_device="cpu", inventory_id=None),
        libraries=libraries,
        model=_TrackedModel([]),
        tokenizer=object(),
        host_memory_releaser=fail_host_release,
    )

    with pytest.raises(QwenEmbeddingBackendError) as caught:
        await backend.aclose()

    assert caught.value.code == "managed_embedding_cleanup_failed"
    assert backend._executor._shutdown


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "inventory", "code"),
    [
        ({"max_ram_bytes": 1_000_000_000}, _inventory(), "managed_embedding_ram_unavailable"),
        (
            {"allow_tf32": False, "gpus": (0,), "dtype": "float16", "vram": 1_000_000_000},
            _inventory(with_cuda=True),
            "managed_embedding_vram_unavailable",
        ),
        (
            # Free memory must cover the budget plus the reserve (366), not the budget alone.
            {"gpus": (0,), "dtype": "float16", "vram": 4_000_000_000, "reserve": 4_000_000_001},
            _inventory(with_cuda=True, cuda_available=8_000_000_000),
            "managed_embedding_vram_unavailable",
        ),
    ],
)
async def test_factory_fails_before_optional_runtime_when_budget_is_unsafe(
    project_tmp: Path,
    overrides: dict[str, object],
    inventory: ResourceInventory,
    code: str,
) -> None:
    loaded = False

    def loader() -> QwenEmbeddingLibraries:
        nonlocal loaded
        loaded = True
        return _libraries()

    settings = _settings(project_tmp, **overrides)
    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=loader,
        resource_probe=lambda _timeout, _include_gpus: inventory,
        cuda_environment_validator=lambda: None,
        host_memory_releaser=lambda: None,
    )

    with pytest.raises(QwenEmbeddingBackendError) as caught:
        await factory(settings, device_id=settings.device_ids[0])
    assert caught.value.code == code
    assert loaded is False


@pytest.mark.parametrize(
    ("budget", "reserve", "free", "admitted"),
    [
        (4_000_000_000, 1_000_000_000, 5_000_000_000, True),
        (4_000_000_000, 1_000_000_000, 4_999_999_999, False),
        (4_000_000_000, 0, 4_000_000_000, True),
        (4_000_000_000, 0, 3_999_999_999, False),
        (6_000_000_000, 2_000_000_000, 8_000_000_001, True),
    ],
)
def test_vram_admission_charges_budget_plus_reserve_at_the_exact_boundary(
    project_tmp: Path, budget: int, reserve: int, free: int, admitted: bool
) -> None:
    settings = _settings(project_tmp, gpus=(0,), dtype="float16", vram=budget, reserve=reserve)
    selection = backend_module._DeviceSelection(torch_device="cuda:0", inventory_id=0)
    inventory = _inventory(with_cuda=True, cuda_available=free)
    if admitted:
        backend_module._admit_resources(settings, selection, inventory)
        return
    with pytest.raises(QwenEmbeddingBackendError) as caught:
        backend_module._admit_resources(settings, selection, inventory)
    assert caught.value.code == "managed_embedding_vram_unavailable"


@pytest.mark.parametrize("gpu", [0, 3])
def test_vram_budget_and_max_memory_follow_each_devices_own_budget(
    project_tmp: Path, gpu: int
) -> None:
    resources = embedding_resource_block((0, 3), vram=2_000_000_000, ram=4_000_000_000)
    resources["gpu_vram_budget_bytes"] = {0: 3_000_000_000, 3: 5_000_000_000}
    settings = _settings(project_tmp)
    settings = settings.model_copy(update={"resources": type(settings.resources)(**resources)})
    selection = backend_module._DeviceSelection(torch_device=f"cuda:{gpu}", inventory_id=gpu)

    assert backend_module._max_memory(settings, selection) == {
        gpu: {0: 3_000_000_000, 3: 5_000_000_000}[gpu],
        "cpu": 4_000_000_000,
    }


@pytest.mark.asyncio
async def test_cpu_threads_from_resources_reach_the_runtime(project_tmp: Path) -> None:
    calls: list[int] = []

    class RecordingTorch:
        """Real torch except that the process-wide thread count is recorded, not changed."""

        def __getattr__(self, name: str) -> object:
            return getattr(torch, name)

        @staticmethod
        def set_num_threads(count: int) -> None:
            calls.append(count)

    base = _libraries()
    libraries = QwenEmbeddingLibraries(
        torch=RecordingTorch(),  # type: ignore[arg-type]
        auto_model=base.auto_model,
        auto_tokenizer=base.auto_tokenizer,
        transformers_version=base.transformers_version,
        torch_version=base.torch_version,
    )
    settings = _settings(project_tmp, cpu_threads=7)
    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=lambda: libraries,
        resource_probe=lambda _timeout, _include_gpus: _inventory(),
        host_memory_releaser=lambda: None,
    )

    backend = await factory(settings, device_id="cpu")
    await backend.aclose()

    assert calls == [7]


@pytest.mark.asyncio
async def test_factory_rejects_wrong_device_dimension_and_runtime_without_payloads(
    project_tmp: Path,
) -> None:
    settings = _settings(project_tmp, dimensions=31)
    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=_libraries,
        resource_probe=lambda _timeout, _include_gpus: _inventory(),
        host_memory_releaser=lambda: None,
    )

    with pytest.raises(QwenEmbeddingBackendError) as wrong_device:
        await factory(settings, device_id="cpu:0")
    assert wrong_device.value.code == "managed_embedding_device_invalid"

    with pytest.raises(QwenEmbeddingBackendError) as dimension:
        await factory(settings, device_id="cpu")
    assert dimension.value.code == "managed_embedding_dimensions_unsupported"

    incompatible = QwenEmbeddingLibraries(
        torch=torch,
        auto_model=_ModelLoader,
        auto_tokenizer=_TokenizerLoader,
        transformers_version="4.51.0",
        torch_version="2.14.0+cpu",
    )
    compatible_settings = _settings(project_tmp)
    incompatible_factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: compatible_settings.snapshot_path,
        library_loader=lambda: incompatible,
        resource_probe=lambda _timeout, _include_gpus: _inventory(),
        host_memory_releaser=lambda: None,
    )
    with pytest.raises(QwenEmbeddingBackendError) as runtime:
        await incompatible_factory(compatible_settings, device_id="cpu")
    assert runtime.value.code == "managed_embedding_runtime_incompatible"


@pytest.fixture(autouse=True)
def explicit_cudnn_test_baseline():
    """Test-only legacy baseline; pristine production refusal has separate coverage."""
    threads = torch.get_num_threads()  # the load path applies resources.cpu_threads globally
    try:
        with configured_cudnn(torch, False):
            yield
    finally:
        torch.set_num_threads(threads)

"""CPU-only tests for the concrete managed Qwen embedding backend."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
import torch

from image_correction.managed_embeddings import ManagedEmbeddingSettings
from image_correction.qwen_embedding_backend import (
    QwenEmbeddingBackendError,
    QwenEmbeddingLibraries,
    TransformersQwenEmbeddingBackendFactory,
)
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory


def _settings(root: Path, **overrides: object) -> ManagedEmbeddingSettings:
    values: dict[str, object] = {
        "provider": "managed_local",
        "model": "Qwen/Qwen3-Embedding-0.6B",
        "revision": "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        "project_root": root,
        "snapshot_path": root / "models/embeddings/qwen3",
        "allow_download": False,
        "dimensions": 32,
        "instruction": "Retrieve relevant image-correction evidence.",
        "device_ids": ("cpu",),
        "dtype": "float32",
        "attention_implementation": "eager",
        "max_length_tokens": 128,
        "worker_count": 1,
        "max_batch_inputs": 8,
        "max_concurrent_requests": 4,
        "max_queue_requests": 4,
        "max_input_characters": 256,
        "max_total_characters": 512,
        "request_timeout_seconds": 2.0,
        "close_timeout_seconds": 2.0,
        "backend_close_timeout_seconds": 1.0,
        "batch_window_seconds": 0.0,
        "idle_timeout_seconds": 0.0,
        "max_ram_bytes": 4_000_000_000,
        "max_vram_bytes_per_worker": 0,
        "resource_probe_timeout_seconds": 0.25,
        "cache_path": root / ".cache/embedding-test",
        "temp_path": root / ".tmp/embedding-test",
        "unload_when_idle": True,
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
    )

    backend = await factory(settings, device_id="cpu")
    result = await backend.encode(
        ("Hồ Hoàn Kiếm", "winter police uniform"),
        instruction=settings.instruction,
    )

    assert len(result.vectors) == 2
    assert result.token_counts == (3, 2)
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
    )
    backend = await factory(settings, device_id="cpu")

    result = await backend.encode(("authoritative source passage",), instruction=None)

    assert len(result.vectors) == 1
    assert result.token_counts == (3,)
    assert _TokenizerLoader.tokenizer.calls[0][0] == ("authoritative source passage",)
    await backend.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "inventory", "code"),
    [
        ({"max_ram_bytes": 1_000_000_000}, _inventory(), "managed_embedding_ram_unavailable"),
        (
            {
                "device_ids": ("CUDA0",),
                "dtype": "float16",
                "max_vram_bytes_per_worker": 1_000_000_000,
            },
            _inventory(with_cuda=True),
            "managed_embedding_vram_unavailable",
        ),
        (
            {"device_ids": ("cpu",), "max_vram_bytes_per_worker": 1},
            _inventory(),
            "managed_embedding_vram_invalid",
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
    )

    with pytest.raises(QwenEmbeddingBackendError) as caught:
        await factory(settings, device_id=settings.device_ids[0])
    assert caught.value.code == code
    assert loaded is False


@pytest.mark.asyncio
async def test_factory_rejects_wrong_device_dimension_and_runtime_without_payloads(
    project_tmp: Path,
) -> None:
    settings = _settings(project_tmp, dimensions=31)
    factory = TransformersQwenEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        library_loader=_libraries,
        resource_probe=lambda _timeout, _include_gpus: _inventory(),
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
    )
    with pytest.raises(QwenEmbeddingBackendError) as runtime:
        await incompatible_factory(compatible_settings, device_id="cpu")
    assert runtime.value.code == "managed_embedding_runtime_incompatible"

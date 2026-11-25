"""CPU tests for the managed EmbeddingGemma 2 backend with labelled test doubles (R3-E2).

Evidence class: ``mock or contract``. The processor, model and loaders below are test
doubles named like the pinned Transformers 5.19.0 classes; tensors, pooling, slicing and
normalisation are real torch on CPU. Real-snapshot behaviour is covered by the CPU live
check recorded in the task file and by ``test_embedding_gemma2_runtime.py`` in the
separate environment.
"""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
import torch
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import image_correction.embedding_gemma2_backend as backend_module
from image_correction.embedding_gemma2_artifacts import (
    EmbeddingGemma2ArtifactError,
    EmbeddingGemma2Pooling,
    EmbeddingGemma2Prompts,
)
from image_correction.embedding_gemma2_backend import (
    EMBEDDINGGEMMA2_TEXT_IMAGE_WEIGHT_BYTES,
    EMBEDDINGGEMMA2_TEXT_ONLY_WEIGHT_BYTES,
    EmbeddingGemma2Backend,
    EmbeddingGemma2BackendError,
    EmbeddingGemma2Libraries,
    TransformersEmbeddingGemma2BackendFactory,
    masked_mean_pool,
    slice_and_normalize,
    validate_unit_vectors,
)
from image_correction.embedding_inputs import EmbeddingImage
from image_correction.managed_embeddings import ManagedEmbeddingSettings
from image_correction.qwen_embedding_backend import _DeviceSelection
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory
from tests.support.precision import configured_cudnn
from tests.support.resource_profiles import embedding_resource_block

_QUERY_PROMPT = "task: search result | query: "
_DOCUMENT_PROMPT = "title: none | text: "
_WIDTH = 768
_BOS, _EOS, _PAD = 2, 1, 0
_BOI, _SOFT, _EOI = 255_999, 258_880, 258_882


def _settings(
    root: Path,
    *,
    gpus: tuple[int, ...] = (),
    vram: int = 6 << 30,
    reserve: int = 0,
    ram: int = 4_000_000_000,
    **overrides: object,
) -> ManagedEmbeddingSettings:
    """No ``gpus`` builds the CPU slot; ``vram``/``reserve`` are the per-GPU budget terms."""
    values: dict[str, object] = {
        "allow_tf32": False,
        "provider": "managed_local",
        "family": "embeddinggemma2",
        "model": "google/embeddinggemma-2",
        "revision": "914f7f89142e33e77833254d9c9b90c3cef7303b",
        "project_root": root,
        "snapshot_path": root / "models/embeddings/gemma2",
        "allow_download": False,
        "dimensions": 768,
        "instruction": None,
        "query_prompt_name": "SearchQuery",
        "document_prompt_name": "Document",
        "modalities": ("text", "image"),
        "image_max_soft_tokens": 70,
        "max_images_per_input": 1,
        "max_image_bytes": 1_048_576,
        "max_image_pixels": 1_048_576,
        "allowed_image_media_types": ("image/png",),
        "resources": embedding_resource_block(gpus, vram=vram, ram=ram, reserve=reserve),
        "dtype": "float32",
        "attention_implementation": "eager",
        "max_length_tokens": 128,
        "max_batch_inputs": 8,
        "max_concurrent_requests": 4,
        "max_queue_requests": 4,
        "max_input_characters": 256,
        "max_total_characters": 512,
        "request_timeout_seconds": 5.0,
        "close_timeout_seconds": 5.0,
        "backend_close_timeout_seconds": 1.0,
        "batch_window_seconds": 0.0,
        "idle_ram_tolerance_bytes": 64_000_000,
        "resource_probe_timeout_seconds": 0.25,
        "cache_path": root / ".cache/embedding-test",
        "temp_path": root / ".tmp/embedding-test",
    }
    values.update(overrides)
    return ManagedEmbeddingSettings.model_validate(values)


def _text_only(root: Path, **overrides: object) -> ManagedEmbeddingSettings:
    return _settings(
        root,
        modalities=("text",),
        image_max_soft_tokens=None,
        max_images_per_input=None,
        max_image_bytes=None,
        max_image_pixels=None,
        allowed_image_media_types=(),
        **overrides,
    )


def _prompts(**overrides: str) -> EmbeddingGemma2Prompts:
    values = {
        "query_prompt_name": "SearchQuery",
        "query": _QUERY_PROMPT,
        "document_prompt_name": "Document",
        "document": _DOCUMENT_PROMPT,
    }
    values.update(overrides)
    return EmbeddingGemma2Prompts(**values)


def _pooling(**overrides: object) -> EmbeddingGemma2Pooling:
    values: dict[str, Any] = {
        "embedding_dimension": 768,
        "pooling_mode": "mean",
        "include_prompt": True,
    }
    values.update(overrides)
    return EmbeddingGemma2Pooling(**values)


def _image(color: tuple[int, int, int]) -> EmbeddingImage:
    pixels = Image.new("RGB", (4, 3), color)
    return EmbeddingImage(
        media_type="image/png",
        sha256="0" * 64,
        width=4,
        height=3,
        pixels=pixels,
    )


def _token_hidden(token: int) -> torch.Tensor:
    # A deterministic, non-degenerate 768-d token embedding of one token id.
    positions = torch.arange(_WIDTH, dtype=torch.float64)
    return torch.sin(positions * 0.013 + float(token % 997) * 0.37) + 0.25


class EmbeddingGemma2Processor:
    """Test double named like the pinned processor; it records every call."""

    unused_input_names: ClassVar[list[str]] = [
        "num_soft_tokens_per_image",
        "num_soft_tokens_per_video",
    ]

    def __init__(self, *, extra_key: str | None = None, drop_key: str | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.extra_key = extra_key
        self.drop_key = drop_key

    def __call__(self, text: Any = None, images: Any = None, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"text": text, "images": images, **kwargs})
        if images is not None:
            output = self._images(images, kwargs["max_soft_tokens"])
        else:
            output = self._texts(text, kwargs["max_length"])
        if self.extra_key is not None:
            output[self.extra_key] = torch.zeros(1)
        if self.drop_key is not None:
            del output[self.drop_key]
        return output

    @staticmethod
    def _texts(texts: list[str], max_length: int) -> dict[str, Any]:
        rows = []
        for text in texts:
            body = [10 + ord(character) % 200 for character in text]
            row = [_BOS, *body, _EOS]
            if len(row) > max_length:
                # Truncation keeps the trailing <eos>, like the pinned tokenizer.
                row = [*row[: max_length - 1], _EOS]
            rows.append(row)
        width = max(len(row) for row in rows)
        ids = [row + [_PAD] * (width - len(row)) for row in rows]
        mask = [[1] * len(row) + [0] * (width - len(row)) for row in rows]
        return {
            "input_ids": torch.tensor(ids, dtype=torch.long),
            "attention_mask": torch.tensor(mask, dtype=torch.long),
        }

    @staticmethod
    def _images(images: list[list[Any]], soft_tokens: int) -> dict[str, Any]:
        rows = [[_BOS, _BOI, *([_SOFT] * soft_tokens), _EOI, _EOS] for _sample in images]
        pixel_rows = []
        for sample in images:
            assert len(sample) == 1
            red, green, blue = sample[0].getpixel((0, 0))
            pixel_rows.append(torch.full((soft_tokens, 4), (red + 2 * green + 3 * blue) / 1_530.0))
        return {
            "input_ids": torch.tensor(rows, dtype=torch.long),
            "attention_mask": torch.ones((len(rows), len(rows[0])), dtype=torch.long),
            "pixel_values": torch.stack(pixel_rows).to(torch.float32),
            "image_position_ids": torch.zeros((len(rows), soft_tokens, 2), dtype=torch.long),
            "num_soft_tokens_per_image": [soft_tokens] * len(rows),
        }


class EmbeddingGemma2Model:
    """Test double named like the pinned model class, built without an audio tower."""

    def __init__(self, *, vision: bool, output_dtype: torch.dtype = torch.float32) -> None:
        self.audio_tower = None
        self.embed_audio = None
        self.vision_tower = object() if vision else None
        self.output_dtype = output_dtype
        self.inputs: list[dict[str, Any]] = []
        self.failure: Exception | None = None
        self.poison: float | None = None

    def eval(self) -> EmbeddingGemma2Model:
        return self

    def forward(
        self,
        input_ids: torch.Tensor | None = None,
        attention_mask: torch.Tensor | None = None,
        pixel_values: torch.Tensor | None = None,
        image_position_ids: torch.Tensor | None = None,
        position_ids: torch.Tensor | None = None,
        **kwargs: Any,
    ) -> SimpleNamespace:
        assert input_ids is not None and attention_mask is not None
        self.inputs.append(
            {
                "keys": {
                    name
                    for name, value in (
                        ("input_ids", input_ids),
                        ("attention_mask", attention_mask),
                        ("pixel_values", pixel_values),
                        ("image_position_ids", image_position_ids),
                    )
                    if value is not None
                }
                | set(kwargs),
                "pixel_dtype": None if pixel_values is None else pixel_values.dtype,
            }
        )
        if self.failure is not None:
            raise self.failure
        hidden = torch.stack(
            [torch.stack([_token_hidden(int(token)) for token in row]) for row in input_ids]
        )
        if pixel_values is not None:
            hidden = hidden + pixel_values.to(torch.float64).mean(dim=(1, 2)).view(-1, 1, 1)
        if self.poison is not None:
            hidden[0, 0, 0] = self.poison
        return SimpleNamespace(last_hidden_state=hidden.to(self.output_dtype))

    __call__ = forward


class _Runtime:
    """Loader doubles that record their keyword arguments."""

    def __init__(
        self,
        *,
        model_type: str = "embedding_gemma2",
        honour_audio: bool = True,
        processor: EmbeddingGemma2Processor | None = None,
        model_factory: Any = None,
        transformers_version: str = "5.19.0",
        torch_version: str = "2.14.0+cpu",
        events: list[str] | None = None,
    ) -> None:
        self.config_kwargs: dict[str, Any] = {}
        self.processor_kwargs: dict[str, Any] = {}
        self.model_kwargs: dict[str, Any] = {}
        self.processor = processor or EmbeddingGemma2Processor()
        self.model: Any = None
        self.events = events if events is not None else []
        runtime = self

        class Config:
            @classmethod
            def from_pretrained(cls, _path: str, **kwargs: Any) -> object:
                runtime.events.append("config")
                runtime.config_kwargs = kwargs
                return SimpleNamespace(
                    model_type=model_type,
                    audio_config=kwargs.get("audio_config") if honour_audio else {"x": 1},
                    vision_config=kwargs.get("vision_config", {"model_type": "gemma4_vision"}),
                )

        class Processor:
            @classmethod
            def from_pretrained(cls, _path: str, **kwargs: Any) -> object:
                runtime.processor_kwargs = kwargs
                return runtime.processor

        class Model:
            @classmethod
            def from_pretrained(cls, _path: str, **kwargs: Any) -> object:
                runtime.model_kwargs = kwargs
                vision = kwargs["config"].vision_config is not None
                runtime.model = (
                    model_factory(vision) if model_factory else EmbeddingGemma2Model(vision=vision)
                )
                return runtime.model

        self.libraries = EmbeddingGemma2Libraries(
            torch=torch,
            auto_config=Config,
            auto_model=Model,
            auto_processor=Processor,
            transformers_version=transformers_version,
            torch_version=torch_version,
        )

    def load(self) -> EmbeddingGemma2Libraries:
        self.events.append("libraries")
        return self.libraries


def _inventory(*, cuda_available: int | None = None) -> ResourceInventory:
    devices = (
        ()
        if cuda_available is None
        else (DeviceMemory(device_id=0, total_bytes=9_000_000_000, available_bytes=cuda_available),)
    )
    return ResourceInventory(
        host=HostMemory(total_bytes=32_000_000_000, available_bytes=16_000_000_000),
        devices=devices,
    )


def _factory(
    settings: ManagedEmbeddingSettings,
    runtime: _Runtime,
    *,
    prompts: EmbeddingGemma2Prompts | None = None,
    pooling: EmbeddingGemma2Pooling | None = None,
    inventory: ResourceInventory | None = None,
    releaser: Any = None,
    verifier: Any = None,
) -> TransformersEmbeddingGemma2BackendFactory:
    def verify(_settings: ManagedEmbeddingSettings) -> Path:
        runtime.events.append("verified")
        return settings.snapshot_path

    return TransformersEmbeddingGemma2BackendFactory(
        artifact_verifier=verifier or verify,
        prompt_loader=lambda _settings: prompts or _prompts(),
        pooling_loader=lambda _settings: pooling or _pooling(),
        library_loader=runtime.load,
        resource_probe=lambda _timeout, _gpus: inventory or _inventory(),
        cuda_environment_validator=lambda: None,
        host_memory_releaser=releaser or (lambda: runtime.events.append("host_released")),
    )


def _reference(hidden: torch.Tensor, mask: torch.Tensor, dimensions: int) -> list[list[float]]:
    weights = mask.to(torch.float64).unsqueeze(-1)
    pooled = (hidden.to(torch.float64) * weights).sum(dim=1) / weights.sum(dim=1)
    sliced = pooled[:, :dimensions]
    return (sliced / sliced.norm(dim=1, keepdim=True)).tolist()


def _assert_unit(vectors: tuple[tuple[float, ...], ...], dimensions: int) -> None:
    for vector in vectors:
        assert len(vector) == dimensions
        assert all(math.isfinite(value) for value in vector)
        assert math.sqrt(sum(value * value for value in vector)) == pytest.approx(1.0, abs=1e-6)


@pytest.mark.asyncio
async def test_preloaded_libraries_are_reused_and_the_baseline_check_runs_per_load(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(project_tmp)
    runtime = _Runtime()
    baseline_checks: list[object] = []
    monkeypatch.setattr(backend_module, "require_owned_torch_precision", baseline_checks.append)
    factory = _factory(settings, runtime)

    factory.preload_libraries()
    assert runtime.events.count("libraries") == 1
    assert baseline_checks == []
    for expected_checks in (1, 2):
        backend = await factory(settings, device_id="cpu")
        await backend.aclose()
        # One import at start-up; the TF32 baseline check still runs on every load (F3).
        assert runtime.events.count("libraries") == 1
        assert len(baseline_checks) == expected_checks


@pytest.mark.asyncio
async def test_factory_loads_offline_without_audio_and_embeds_by_role(project_tmp: Path) -> None:
    settings = _settings(project_tmp, max_length_tokens=96, attention_implementation="sdpa")
    runtime = _Runtime()
    backend = await _factory(settings, runtime)(settings, device_id="cpu")

    # The snapshot is verified before any optional library import.
    assert runtime.events[:3] == ["verified", "libraries", "config"]
    assert runtime.config_kwargs == {
        "cache_dir": str(settings.cache_path),
        "local_files_only": True,
        "trust_remote_code": False,
        "audio_config": None,
    }
    assert runtime.processor_kwargs == {
        "cache_dir": str(settings.cache_path),
        "local_files_only": True,
        "trust_remote_code": False,
    }
    model_kwargs = dict(runtime.model_kwargs)
    assert model_kwargs.pop("config").audio_config is None
    assert model_kwargs == {
        "attn_implementation": "sdpa",
        "cache_dir": str(settings.cache_path),
        "device_map": "cpu",
        "dtype": torch.float32,
        "local_files_only": True,
        "low_cpu_mem_usage": True,
        "max_memory": {"cpu": 4_000_000_000},
        "offload_folder": str(settings.temp_path),
        "trust_remote_code": False,
        "use_safetensors": True,
    }

    query = await backend.encode_role(("Hồ Hoàn Kiếm", "winter uniform"), role="query")
    document = await backend.encode_role(("Hồ Hoàn Kiếm",), role="document")
    images = await backend.encode_role((_image((200, 10, 10)), _image((5, 5, 250))), role="image")
    from image_correction.resources import configured_tf32

    for result in (query, document, images):
        assert result.execution_precision is not None
        assert result.execution_precision["tf32"] == configured_tf32(False)

    calls = runtime.processor.calls
    assert calls[0]["text"] == [_QUERY_PROMPT + "Hồ Hoàn Kiếm", _QUERY_PROMPT + "winter uniform"]
    assert {key: calls[0][key] for key in ("max_length", "padding", "truncation")} == {
        "max_length": 96,
        "padding": True,
        "truncation": True,
    }
    assert calls[0]["return_tensors"] == "pt" and calls[0]["images"] is None
    assert calls[1]["text"] == [_DOCUMENT_PROMPT + "Hồ Hoàn Kiếm"]
    # Images take no prompt prefix and no text; the configured soft-token budget is sent.
    assert calls[2]["text"] is None
    assert [len(sample) for sample in calls[2]["images"]] == [1, 1]
    assert calls[2]["max_soft_tokens"] == 70
    assert "max_length" not in calls[2]
    assert runtime.model.inputs[2]["keys"] == {
        "input_ids",
        "attention_mask",
        "pixel_values",
        "image_position_ids",
    }
    assert runtime.model.inputs[2]["pixel_dtype"] == torch.float32
    for result, count in ((query, 2), (document, 1), (images, 2)):
        assert len(result.vectors) == count
        _assert_unit(result.vectors, 768)
    assert query.token_counts == tuple(
        2 + len(_QUERY_PROMPT) + len(text) for text in ("Hồ Hoàn Kiếm", "winter uniform")
    )
    assert images.token_counts == (74, 74)
    assert query.vectors[0] != document.vectors[0]
    assert images.vectors[0] != images.vectors[1]

    await backend.aclose()
    await backend.aclose()
    with pytest.raises(EmbeddingGemma2BackendError) as closed:
        await backend.encode_role(("late",), role="query")
    assert closed.value.code == "managed_embedding_backend_closed"


@pytest.mark.asyncio
async def test_text_only_profile_never_builds_the_vision_tower(project_tmp: Path) -> None:
    settings = _text_only(project_tmp)
    runtime = _Runtime()
    backend = await _factory(settings, runtime)(settings, device_id="cpu")

    assert runtime.config_kwargs["audio_config"] is None
    assert runtime.config_kwargs["vision_config"] is None
    assert runtime.model.vision_tower is None
    with pytest.raises(EmbeddingGemma2BackendError) as refused:
        await backend.encode_role((_image((1, 2, 3)),), role="image")
    assert refused.value.code == "managed_embedding_invalid_input"
    await backend.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("dimensions", [128, 256, 512, 768])
async def test_mean_pooling_then_slice_then_float32_renormalisation(
    project_tmp: Path,
    dimensions: int,
) -> None:
    settings = _text_only(project_tmp, dimensions=dimensions)
    runtime = _Runtime()
    backend = await _factory(settings, runtime)(settings, device_id="cpu")
    texts = ("short", "a considerably longer input that forces right padding")

    result = await backend.encode_role(texts, role="document")
    alone = await backend.encode_role(texts[:1], role="document")

    encoded = EmbeddingGemma2Processor._texts(
        [_DOCUMENT_PROMPT + text for text in texts], settings.max_length_tokens
    )
    hidden = torch.stack(
        [torch.stack([_token_hidden(int(token)) for token in row]) for row in encoded["input_ids"]]
    )
    expected = _reference(hidden, encoded["attention_mask"], dimensions)
    for actual, wanted in zip(result.vectors, expected, strict=True):
        assert actual == pytest.approx(wanted, abs=2e-6)
    _assert_unit(result.vectors, dimensions)
    # Padding never leaks into the mean: the short input embeds the same alone.
    assert alone.vectors[0] == pytest.approx(result.vectors[0], abs=1e-6)
    await backend.aclose()


def test_pooling_helpers_compute_in_float32_and_renormalise_after_the_slice() -> None:
    hidden = torch.tensor(
        [[[3.0, 4.0, 12.0], [100.0, 100.0, 100.0]], [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]],
        dtype=torch.bfloat16,
    )
    mask = torch.tensor([[1, 0], [1, 1]])

    pooled = masked_mean_pool(hidden, mask, torch)
    assert pooled.dtype == torch.float32
    assert pooled.tolist() == [[3.0, 4.0, 12.0], [0.5, 0.5, 0.0]]
    sliced = slice_and_normalize(pooled, 2, torch)
    assert sliced.dtype == torch.float32
    assert sliced[0].tolist() == pytest.approx([0.6, 0.8])
    # Normalising before the slice would leave a non-unit vector.
    wrong = torch.nn.functional.normalize(pooled, p=2, dim=1)[:, :2]
    assert float(wrong[0].norm()) < 0.5
    assert float(sliced[1].norm()) == pytest.approx(1.0)


@given(
    seed=st.integers(0, 2**32 - 1),
    rows=st.integers(1, 3),
    scale=st.floats(1e-3, 1e3),
    zero_prefix=st.sampled_from([0, 1, 64, 127]),
)
def test_mrl_outputs_are_unit_norm_and_prefix_consistent(
    seed: int,
    rows: int,
    scale: float,
    zero_prefix: int,
) -> None:
    generator = torch.Generator().manual_seed(seed)
    pooled = torch.randn((rows, 768), generator=generator, dtype=torch.float32) * scale
    # Leading zeros stress a small prefix norm without making the prefix all-zero.
    pooled[:, :zero_prefix] = 0.0
    full = slice_and_normalize(pooled, 768, torch)
    for dimensions in (128, 256, 512, 768):
        sliced = slice_and_normalize(pooled, dimensions, torch)
        prefix = pooled[:, :dimensions]
        if bool((prefix.abs().sum(dim=1) == 0).any()):
            continue
        assert sliced.shape == (rows, dimensions)
        vectors = tuple(tuple(float(value) for value in row) for row in sliced.tolist())
        validate_unit_vectors(vectors, rows, dimensions)
        # Prefix consistency: the truncation of the 768-d output, renormalised, is the
        # sliced output (the Matryoshka property the model card documents).
        again = torch.nn.functional.normalize(full[:, :dimensions], p=2, dim=1)
        assert torch.allclose(again, sliced, atol=1e-5)


@pytest.mark.parametrize(
    ("vectors", "count", "dimensions"),
    [
        (((1.0, 0.0),), 2, 2),
        (((1.0, 0.0, 0.0),), 1, 2),
        (((float("nan"), 0.0),), 1, 2),
        (((float("inf"), 0.0),), 1, 2),
        (((0.6, 0.6),), 1, 2),
        (((0.0, 0.0),), 1, 2),
    ],
)
def test_unit_vector_validation_fails_closed(
    vectors: tuple[tuple[float, ...], ...],
    count: int,
    dimensions: int,
) -> None:
    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        validate_unit_vectors(vectors, count, dimensions)
    assert caught.value.code == "managed_embedding_output_invalid"
    validate_unit_vectors(((0.6, 0.8),), 1, 2)


@pytest.mark.parametrize(
    ("encoded", "required"),
    [
        ({"input_ids": 1, "attention_mask": 1, "token_type_ids": 1}, frozenset({"input_ids"})),
        ({"input_ids": 1}, frozenset({"input_ids", "attention_mask"})),
        ({"input_ids": 1, "attention_mask": 1, "input_features": 1}, frozenset({"input_ids"})),
        ([("input_ids", 1)], frozenset({"input_ids"})),
    ],
)
def test_processor_outputs_outside_the_forward_signature_fail_closed(
    encoded: object,
    required: frozenset[str],
) -> None:
    allowed = frozenset({"input_ids", "attention_mask", "pixel_values", "image_position_ids"})
    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        backend_module._forward_batch(
            encoded,
            unused=("num_soft_tokens_per_image",),
            allowed=allowed,
            required=required,
        )
    assert caught.value.code == "managed_embedding_runtime_incompatible"
    kept = backend_module._forward_batch(
        {"input_ids": 1, "attention_mask": 2, "num_soft_tokens_per_image": [70]},
        unused=("num_soft_tokens_per_image",),
        allowed=allowed,
        required=frozenset({"input_ids", "attention_mask"}),
    )
    assert kept == {"input_ids": 1, "attention_mask": 2}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("processor", "code"),
    [
        (
            EmbeddingGemma2Processor(extra_key="token_type_ids"),
            "managed_embedding_runtime_incompatible",
        ),
        (
            EmbeddingGemma2Processor(drop_key="attention_mask"),
            "managed_embedding_runtime_incompatible",
        ),
    ],
)
async def test_unexpected_processor_output_never_reaches_the_model(
    project_tmp: Path,
    processor: EmbeddingGemma2Processor,
    code: str,
) -> None:
    settings = _text_only(project_tmp)
    runtime = _Runtime(processor=processor)
    backend = await _factory(settings, runtime)(settings, device_id="cpu")

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await backend.encode_role(("text",), role="query")
    assert caught.value.code == code
    assert runtime.model.inputs == []
    await backend.aclose()


@pytest.mark.asyncio
async def test_bfloat16_profile_casts_pixels_and_pools_in_float32(project_tmp: Path) -> None:
    settings = _settings(project_tmp, dtype="bfloat16")
    runtime = _Runtime(
        model_factory=lambda vision: EmbeddingGemma2Model(
            vision=vision, output_dtype=torch.bfloat16
        )
    )
    backend = await _factory(settings, runtime)(settings, device_id="cpu")

    result = await backend.encode_role((_image((9, 99, 199)),), role="image")
    text = await backend.encode_role(("query",), role="query")

    assert runtime.model_kwargs["dtype"] == torch.bfloat16
    assert runtime.model.inputs[0]["pixel_dtype"] == torch.bfloat16
    _assert_unit(result.vectors, 768)
    _assert_unit(text.vectors, 768)
    await backend.aclose()


@pytest.mark.asyncio
async def test_inference_failures_are_payload_free(project_tmp: Path) -> None:
    settings = _text_only(project_tmp)
    runtime = _Runtime()
    backend = await _factory(settings, runtime)(settings, device_id="cpu")

    runtime.model.failure = RuntimeError("secret prompt text in a stack trace")
    with pytest.raises(EmbeddingGemma2BackendError) as failed:
        await backend.encode_role(("private input",), role="query")
    assert failed.value.code == "managed_embedding_inference_failed"
    assert "private" not in str(failed.value)

    runtime.model.failure = None
    runtime.model.poison = float("nan")
    with pytest.raises(EmbeddingGemma2BackendError) as poisoned:
        await backend.encode_role(("private input",), role="query")
    assert poisoned.value.code == "managed_embedding_output_invalid"

    for inputs, role in (((), "query"), (("",), "document"), ((7,), "query"), (("x",), "audio")):
        with pytest.raises(EmbeddingGemma2BackendError) as invalid:
            await backend.encode_role(inputs, role=role)  # type: ignore[arg-type]
        assert invalid.value.code == "managed_embedding_invalid_input"
    with pytest.raises(EmbeddingGemma2BackendError) as oversized:
        await backend.encode_role(("x",) * 9, role="query")
    assert oversized.value.code == "managed_embedding_invalid_input"
    with pytest.raises(EmbeddingGemma2BackendError) as qwen_call:
        await backend.encode(("x",), instruction="Retrieve evidence.")
    assert qwen_call.value.code == "managed_embedding_role_required"
    await backend.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"dtype": "float16"}, "managed_embedding_dtype_unsupported"),
        ({"dimensions": 1_024}, "managed_embedding_dimensions_unsupported"),
        ({"max_length_tokens": 8_193}, "managed_embedding_length_unsupported"),
        (
            {"attention_implementation": "flash_attention_2"},
            "managed_embedding_attention_unsupported",
        ),
        ({"image_max_soft_tokens": None}, "managed_embedding_image_settings_invalid"),
    ],
)
async def test_runtime_validation_rejects_unsupported_settings_defensively(
    project_tmp: Path,
    overrides: dict[str, object],
    code: str,
) -> None:
    # The profile schema rejects each of these first; ``model_copy`` bypasses it to prove
    # the backend's own check, which a hand-built settings object would otherwise skip.
    settings = _settings(project_tmp).model_copy(update=overrides)
    runtime = _Runtime()

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await _factory(settings, runtime)(settings, device_id="cpu")
    assert caught.value.code == code
    assert "config" not in runtime.events


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("runtime", "code"),
    [
        (_Runtime(transformers_version="5.17.0"), "managed_embedding_runtime_incompatible"),
        (_Runtime(torch_version="2.13.1+cpu"), "managed_embedding_runtime_incompatible"),
        (_Runtime(model_type="gemma3_text"), "managed_embedding_runtime_incompatible"),
        (_Runtime(honour_audio=False), "managed_embedding_runtime_incompatible"),
    ],
)
async def test_incompatible_runtime_or_config_fails_closed(
    project_tmp: Path,
    runtime: _Runtime,
    code: str,
) -> None:
    settings = _settings(project_tmp)

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await _factory(settings, runtime)(settings, device_id="cpu")
    assert caught.value.code == code


class _WrongProcessor:
    unused_input_names: ClassVar[list[str]] = []


class EmbeddingGemma3Model(EmbeddingGemma2Model):
    """A model double whose class name is not the approved one."""


class _AudioModel(EmbeddingGemma2Model):
    def __init__(self, *, vision: bool) -> None:
        super().__init__(vision=vision)
        self.audio_tower = object()


class _TextOnlyForward(EmbeddingGemma2Model):
    def forward(  # type: ignore[override]
        self,
        input_ids: torch.Tensor | None = None,
        attention_mask: torch.Tensor | None = None,
        **kwargs: Any,
    ) -> SimpleNamespace:
        return super().forward(input_ids=input_ids, attention_mask=attention_mask, **kwargs)


_TextOnlyForward.__name__ = "EmbeddingGemma2Model"
_AudioModel.__name__ = "EmbeddingGemma2Model"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model_factory",
    [
        lambda vision: EmbeddingGemma3Model(vision=vision),
        lambda vision: _AudioModel(vision=vision),
        lambda vision: EmbeddingGemma2Model(vision=not vision),
        lambda vision: _TextOnlyForward(vision=vision),
    ],
)
async def test_unexpected_model_components_release_the_partial_load(
    project_tmp: Path,
    model_factory: Any,
) -> None:
    settings = _settings(project_tmp)
    runtime = _Runtime(model_factory=model_factory)

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await _factory(settings, runtime)(settings, device_id="cpu")
    assert caught.value.code == "managed_embedding_runtime_incompatible"
    assert runtime.events[-1] == "host_released"


@pytest.mark.asyncio
async def test_wrong_processor_class_is_refused(project_tmp: Path) -> None:
    settings = _settings(project_tmp)
    runtime = _Runtime(processor=_WrongProcessor())  # type: ignore[arg-type]

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await _factory(settings, runtime)(settings, device_id="cpu")
    assert caught.value.code == "managed_embedding_runtime_incompatible"
    assert runtime.model_kwargs == {}
    assert runtime.events[-1] == "host_released"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("prompts", "pooling", "code"),
    [
        (_prompts(query_prompt_name="CodeRetrieval"), None, "managed_embedding_prompts_invalid"),
        (_prompts(document_prompt_name="Other"), None, "managed_embedding_prompts_invalid"),
        (_prompts(query=""), None, "managed_embedding_prompts_invalid"),
        (None, _pooling(pooling_mode="cls"), "managed_embedding_runtime_incompatible"),
        (None, _pooling(include_prompt=False), "managed_embedding_runtime_incompatible"),
        (None, _pooling(embedding_dimension=512), "managed_embedding_runtime_incompatible"),
    ],
)
async def test_snapshot_modules_must_match_the_configuration(
    project_tmp: Path,
    prompts: EmbeddingGemma2Prompts | None,
    pooling: EmbeddingGemma2Pooling | None,
    code: str,
) -> None:
    settings = _settings(project_tmp)
    runtime = _Runtime()

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await _factory(settings, runtime, prompts=prompts, pooling=pooling)(
            settings, device_id="cpu"
        )
    assert caught.value.code == code
    assert "libraries" not in runtime.events


@pytest.mark.asyncio
async def test_family_device_and_artifact_failures_precede_any_library_load(
    project_tmp: Path,
) -> None:
    runtime = _Runtime()
    gemma = _settings(project_tmp)
    qwen = ManagedEmbeddingSettings.model_validate(
        {
            **gemma.model_dump(),
            "family": "qwen3_embedding",
            "model": "Qwen/Qwen3-Embedding-0.6B",
            "revision": "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
            "instruction": "Retrieve evidence.",
            "query_prompt_name": None,
            "document_prompt_name": None,
            "dimensions": 32,
            "modalities": ("text",),
            "image_max_soft_tokens": None,
            "max_images_per_input": None,
            "max_image_bytes": None,
            "max_image_pixels": None,
            "allowed_image_media_types": (),
        }
    )
    factory = _factory(gemma, runtime)

    with pytest.raises(EmbeddingGemma2BackendError) as family:
        await factory(qwen, device_id="cpu")
    assert family.value.code == "managed_embedding_family_invalid"
    with pytest.raises(EmbeddingGemma2BackendError) as device:
        await factory(gemma, device_id="CUDA0")
    assert device.value.code == "managed_embedding_device_invalid"

    def refuse(_settings: ManagedEmbeddingSettings) -> Path:
        raise EmbeddingGemma2ArtifactError()

    with pytest.raises(EmbeddingGemma2BackendError) as artifact:
        await _factory(gemma, runtime, verifier=refuse)(gemma, device_id="cpu")
    assert artifact.value.code == "managed_embedding_backend_unavailable"
    assert runtime.events == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "inventory", "code"),
    [
        # bf16 text+image weights are 877,520,944 bytes; text only 542,005,296.
        ({"dtype": "bfloat16", "ram": 877_520_943}, None, "managed_embedding_ram_unavailable"),
        # float32 doubles them.
        ({"ram": 1_755_041_887}, None, "managed_embedding_ram_unavailable"),
        ({"ram": 20_000_000_000}, None, "managed_embedding_ram_unavailable"),
        (
            {"gpus": (0,), "dtype": "bfloat16", "vram": 877_520_943},
            _inventory(cuda_available=8_000_000_000),
            "managed_embedding_vram_unavailable",
        ),
        (
            {"gpus": (0,), "dtype": "bfloat16", "vram": 3_000_000_000},
            _inventory(cuda_available=2_000_000_000),
            "managed_embedding_vram_unavailable",
        ),
        # The free memory must cover budget plus reserve, not the budget alone.
        (
            {"gpus": (0,), "dtype": "bfloat16", "vram": 3_000_000_000, "reserve": 1_000_000_000},
            _inventory(cuda_available=3_999_999_999),
            "managed_embedding_vram_unavailable",
        ),
        (
            {"gpus": (0,), "dtype": "bfloat16", "vram": 3_000_000_000},
            _inventory(),
            "managed_embedding_vram_unavailable",
        ),
    ],
)
async def test_admission_uses_the_per_modality_weight_bytes_before_any_load(
    project_tmp: Path,
    overrides: dict[str, object],
    inventory: ResourceInventory | None,
    code: str,
) -> None:
    settings = _settings(project_tmp, **overrides)
    runtime = _Runtime()

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await _factory(settings, runtime, inventory=inventory)(
            settings, device_id=settings.device_ids[0]
        )
    assert caught.value.code == code
    assert "libraries" not in runtime.events


@pytest.mark.asyncio
async def test_text_only_admission_needs_only_the_text_weights(project_tmp: Path) -> None:
    assert EMBEDDINGGEMMA2_TEXT_ONLY_WEIGHT_BYTES < EMBEDDINGGEMMA2_TEXT_IMAGE_WEIGHT_BYTES
    settings = _text_only(project_tmp, dtype="bfloat16", ram=542_005_296)
    runtime = _Runtime()

    backend = await _factory(settings, runtime)(settings, device_id="cpu")
    await backend.aclose()
    with pytest.raises(EmbeddingGemma2BackendError) as image_budget:
        image_settings = _settings(project_tmp, dtype="bfloat16", ram=542_005_296)
        await _factory(image_settings, _Runtime())(image_settings, device_id="cpu")
    assert image_budget.value.code == "managed_embedding_ram_unavailable"


@pytest.mark.asyncio
async def test_cuda_device_without_a_usable_runtime_fails_closed(project_tmp: Path) -> None:
    settings = _settings(project_tmp, gpus=(0,), dtype="bfloat16", vram=3_000_000_000)
    runtime = _Runtime()
    runtime.libraries = EmbeddingGemma2Libraries(
        torch=SimpleNamespace(  # type: ignore[arg-type]
            cuda=SimpleNamespace(is_available=lambda: False, device_count=lambda: 0),
            _C=SimpleNamespace(_cuda_clearCublasWorkspaces=lambda: None),
            bfloat16=torch.bfloat16,
        ),
        auto_config=runtime.libraries.auto_config,
        auto_model=runtime.libraries.auto_model,
        auto_processor=runtime.libraries.auto_processor,
        transformers_version="5.19.0",
        torch_version="2.14.0+cu130",
    )

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await _factory(settings, runtime, inventory=_inventory(cuda_available=8_000_000_000))(
            settings, device_id="CUDA0"
        )
    assert caught.value.code == "managed_embedding_device_unavailable"
    assert "config" not in runtime.events


class _TrackedModel:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def __del__(self) -> None:
        self._events.append("model_released")


class _ObservedCuda:
    def __init__(self, events: list[str], allocated: object = 0) -> None:
        self._events = events
        self._allocated = allocated

    def memory_allocated(self, _device_id: int) -> object:
        return self._allocated

    def synchronize(self, _device_id: int) -> None:
        self._events.append("synchronized")

    def empty_cache(self) -> None:
        self._events.append("cache_cleared")


class _ObservedCore:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def _cuda_clearCublasWorkspaces(self) -> None:  # noqa: N802
        self._events.append("cublas_cleared")


def _backend(
    settings: ManagedEmbeddingSettings,
    *,
    events: list[str],
    device: _DeviceSelection,
    releaser: Any,
    allocated: object = 0,
) -> EmbeddingGemma2Backend:
    libraries = EmbeddingGemma2Libraries(
        torch=SimpleNamespace(  # type: ignore[arg-type]
            cuda=_ObservedCuda(events, allocated),
            _C=_ObservedCore(events),
        ),
        auto_config=object,  # type: ignore[arg-type]
        auto_model=object,  # type: ignore[arg-type]
        auto_processor=object,  # type: ignore[arg-type]
        transformers_version="5.19.0",
        torch_version="2.14.0+cu130",
    )
    return EmbeddingGemma2Backend(
        settings=settings,
        device=device,
        libraries=libraries,
        model=_TrackedModel(events),
        processor=object(),
        prompts=_prompts(),
        forward_parameters=frozenset({"input_ids", "attention_mask"}),
        torch_dtype=torch.bfloat16,
        host_memory_releaser=releaser,
    )


@pytest.mark.asyncio
async def test_close_follows_the_qwen_release_sequence(project_tmp: Path) -> None:
    events: list[str] = []
    backend = _backend(
        _settings(project_tmp),
        events=events,
        device=_DeviceSelection(torch_device="cuda:0", inventory_id=0),
        releaser=lambda: events.append("host_released"),
    )

    await backend.aclose()
    await backend.aclose()

    assert events == [
        "model_released",
        "synchronized",
        "cublas_cleared",
        "cache_cleared",
        "host_released",
    ]
    assert backend._executor._shutdown  # type: ignore[attr-defined]


@pytest.mark.asyncio
@pytest.mark.parametrize("allocated", [1, 4096, -1, None, 0.0, True, "0"])
async def test_close_fails_closed_unless_the_allocator_is_exactly_zero(
    project_tmp: Path, allocated: object
) -> None:
    events: list[str] = []
    backend = _backend(
        _settings(project_tmp, gpus=(0,)),
        events=events,
        device=_DeviceSelection(torch_device="cuda:0", inventory_id=0),
        releaser=lambda: events.append("host_released"),
        allocated=allocated,
    )

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await backend.aclose()
    assert caught.value.code == "managed_embedding_cleanup_failed"
    assert "allocator did not return to zero" in str(caught.value)
    assert "host_released" not in events
    assert backend._executor._shutdown  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_cleanup_failure_still_shuts_down_the_owned_executor(project_tmp: Path) -> None:
    def fail() -> None:
        raise EmbeddingGemma2BackendError("managed_embedding_cleanup_failed", "synthetic")

    backend = _backend(
        _settings(project_tmp),
        events=[],
        device=_DeviceSelection(torch_device="cpu", inventory_id=None),
        releaser=fail,
    )

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await backend.aclose()
    assert caught.value.code == "managed_embedding_cleanup_failed"
    assert backend._executor._shutdown  # type: ignore[attr-defined]


@pytest.fixture(autouse=True)
def explicit_cudnn_test_baseline():
    """Test-only legacy baseline; pristine production refusal has separate coverage."""
    with configured_cudnn(torch, False):
        yield

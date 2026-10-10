"""The embeddinggemma2 backend against the real transformers 5.19.0 classes (R3-E2).

Evidence class: ``CPU live`` on a tiny random-weight model built from the pinned
``EmbeddingGemma2Config`` (acceptance criterion 9's tiny random-config load); no snapshot
is read and nothing is downloaded. The processor is a labelled test double: a
one-token-per-character tokenizer around the real ``Gemma4ImageProcessor``. The real
snapshot's processor, a full load and parity with sentence-transformers are the separate
CPU live check recorded in the task file.

Only ``.venv-embedding-gemma2`` pins transformers 5.19.0, the first release with
``embedding_gemma2``; in the main ``.venv`` (transformers 5.17.0) this module skips.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

transformers: Any = pytest.importorskip("transformers")
if transformers.__version__ != "5.19.0":
    pytest.skip(
        "needs transformers 5.19.0 from .venv-embedding-gemma2",
        allow_module_level=True,
    )
torch: Any = pytest.importorskip("torch")

from image_correction.embedding_gemma2_artifacts import EmbeddingGemma2Prompts  # noqa: E402
from image_correction.embedding_gemma2_backend import (  # noqa: E402
    EmbeddingGemma2Backend,
    EmbeddingGemma2BackendError,
    EmbeddingGemma2Libraries,
    _validate_config,
    _validate_model,
    masked_mean_pool,
    slice_and_normalize,
)
from image_correction.embedding_inputs import EmbeddingImage  # noqa: E402
from image_correction.managed_embeddings import ManagedEmbeddingSettings  # noqa: E402
from image_correction.qwen_embedding_backend import _DeviceSelection  # noqa: E402

# A tiny text tower whose output width (``embedding_dim``) admits the 128 and 256 slices.
_TEXT_CONFIG: dict[str, object] = {
    "vocab_size": 300,
    "hidden_size": 32,
    "intermediate_size": 64,
    "num_hidden_layers": 2,
    "num_attention_heads": 2,
    "num_key_value_heads": 1,
    "head_dim": 16,
    "hidden_size_per_layer_input": 16,
    "embedding_dim": 256,
    "sliding_window": 4,
    "global_head_dim": 16,
    "layer_types": ["sliding_attention", "full_attention"],
}
_BOS, _EOS, _PAD = 2, 1, 0
_BOI, _EOI, _IMAGE = 290, 291, 292
_TOKENS = {
    "boi_token_id": _BOI,
    "eoi_token_id": _EOI,
    "image_token_id": _IMAGE,
    "video_token_id": 293,
    "boa_token_id": 294,
    "audio_token_id": 295,
}
_PROMPTS = EmbeddingGemma2Prompts(
    query_prompt_name="SearchQuery",
    query="task: search result | query: ",
    document_prompt_name="Document",
    document="title: none | text: ",
)


def _config(*, images: bool, audio_none: bool = True) -> Any:
    vision = transformers.CONFIG_MAPPING["gemma4_vision"](
        hidden_size=32,
        intermediate_size=64,
        num_hidden_layers=1,
        num_attention_heads=2,
        num_key_value_heads=2,
        head_dim=16,
    )
    # The snapshot's config.json declares an audio tower, as this explicit default does;
    # the backend overrides it with None (N060 section 3).
    audio: dict[str, Any] = {
        "audio_config": None
        if audio_none
        else transformers.CONFIG_MAPPING["gemma4_audio"]().to_dict()
    }
    return transformers.EmbeddingGemma2Config(
        text_config=dict(_TEXT_CONFIG),
        vision_config=vision.to_dict() if images else None,
        **audio,
        **_TOKENS,
    )


def _model(*, images: bool) -> Any:
    torch.manual_seed(0)
    return transformers.AutoModel.from_config(_config(images=images)).eval()


@pytest.fixture(scope="module")
def image_model() -> Any:
    return _model(images=True)


@pytest.fixture(scope="module")
def text_model() -> Any:
    return _model(images=False)


def _settings(root: Path, **overrides: object) -> ManagedEmbeddingSettings:
    values: dict[str, object] = {
        "allow_tf32": False,
        "provider": "managed_local",
        "family": "embeddinggemma2",
        "model": "google/embeddinggemma-2",
        "revision": "914f7f89142e33e77833254d9c9b90c3cef7303b",
        "project_root": root,
        "snapshot_path": root / "models/embeddings/gemma2",
        "allow_download": False,
        "dimensions": 128,
        "instruction": None,
        "query_prompt_name": "SearchQuery",
        "document_prompt_name": "Document",
        "modalities": ("text", "image"),
        "image_max_soft_tokens": 70,
        "max_images_per_input": 1,
        "max_image_bytes": 1_048_576,
        "max_image_pixels": 1_048_576,
        "allowed_image_media_types": ("image/png",),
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
        "request_timeout_seconds": 30.0,
        "close_timeout_seconds": 5.0,
        "backend_close_timeout_seconds": 1.0,
        "batch_window_seconds": 0.0,
        "idle_timeout_seconds": 0.0,
        "max_ram_bytes": 4_000_000_000,
        "idle_ram_tolerance_bytes": 64_000_000,
        "max_vram_bytes_per_worker": 0,
        "resource_probe_timeout_seconds": 0.25,
        "cache_path": root / ".cache/embedding-test",
        "temp_path": root / ".tmp/embedding-test",
        "unload_when_idle": True,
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


def _padded(rows: Sequence[Sequence[int]]) -> tuple[Any, Any]:
    width = max(len(row) for row in rows)
    ids = [[*row, *([_PAD] * (width - len(row)))] for row in rows]
    mask = [[1] * len(row) + [0] * (width - len(row)) for row in rows]
    return torch.tensor(ids), torch.tensor(mask)


class CharProcessor:
    """Labelled test double of ``EmbeddingGemma2Processor``.

    Text becomes ``<bos>`` plus one token per character plus ``<eos>``, right-padded. An
    image goes through the real ``Gemma4ImageProcessor``, and its sample is the sequence
    the real processor builds: ``<bos> <boi> soft tokens <eoi> <eos>``.
    """

    unused_input_names = ("num_soft_tokens_per_image",)

    def __init__(self, extra: Mapping[str, Any] | None = None) -> None:
        self.texts: list[str] = []
        self._image_processor = transformers.Gemma4ImageProcessor()
        self._extra = dict(extra or {})

    def __call__(
        self,
        *,
        text: Sequence[str] | None = None,
        images: Sequence[Sequence[Any]] | None = None,
        max_length: int | None = None,
        max_soft_tokens: int | None = None,
        padding: bool | None = None,
        truncation: bool | None = None,
        return_tensors: str,
    ) -> dict[str, Any]:
        assert return_tensors == "pt"
        if images is not None:
            encoded = self._image_processor(
                images=images, max_soft_tokens=max_soft_tokens, return_tensors="pt"
            )
            counts = [int(value) for value in encoded["num_soft_tokens_per_image"].tolist()]
            ids, mask = _padded([[_BOS, _BOI, *([_IMAGE] * count), _EOI, _EOS] for count in counts])
            return {
                "input_ids": ids,
                "attention_mask": mask,
                "pixel_values": encoded["pixel_values"],
                "image_position_ids": encoded["image_position_ids"],
                "num_soft_tokens_per_image": encoded["num_soft_tokens_per_image"],
                **self._extra,
            }
        assert text is not None and padding is True and truncation is True
        assert max_length is not None
        self.texts.extend(text)
        rows = [[_BOS, *(3 + ord(char) % 250 for char in item), _EOS][:max_length] for item in text]
        ids, mask = _padded(rows)
        return {"input_ids": ids, "attention_mask": mask, **self._extra}


def _backend(
    model: Any,
    processor: CharProcessor,
    settings: ManagedEmbeddingSettings,
    dtype: Any,
) -> EmbeddingGemma2Backend:
    return EmbeddingGemma2Backend(
        settings=settings,
        device=_DeviceSelection(torch_device="cpu", inventory_id=None),
        libraries=EmbeddingGemma2Libraries(
            torch=torch,
            auto_config=transformers.AutoConfig,
            auto_model=transformers.AutoModel,
            auto_processor=transformers.AutoProcessor,
            transformers_version=transformers.__version__,
            torch_version=torch.__version__,
        ),
        model=model,
        processor=processor,
        prompts=_PROMPTS,
        forward_parameters=_validate_model(model, images_enabled="image" in settings.modalities),
        torch_dtype=dtype,
        host_memory_releaser=lambda: None,
    )


def _reference(model: Any, batch: Mapping[str, Any], dimensions: int) -> list[list[float]]:
    with torch.inference_mode():
        hidden = model(**batch).last_hidden_state
    pooled = masked_mean_pool(hidden, batch["attention_mask"], torch)
    normalized = slice_and_normalize(pooled, dimensions, torch)
    return [[float(value) for value in row] for row in normalized.tolist()]


def test_validators_match_the_real_text_and_image_components(
    image_model: Any,
    text_model: Any,
) -> None:
    _validate_config(_config(images=True), images_enabled=True)
    _validate_config(_config(images=False), images_enabled=False)
    parameters = _validate_model(image_model, images_enabled=True)
    assert {"input_ids", "attention_mask", "pixel_values", "image_position_ids"} <= parameters
    assert {"input_ids", "attention_mask"} <= _validate_model(text_model, images_enabled=False)
    # audio_config=None builds neither the audio tower nor its embedder.
    assert image_model.audio_tower is None and image_model.embed_audio is None
    assert text_model.vision_tower is None
    for check in (
        lambda: _validate_config(_config(images=True), images_enabled=False),
        lambda: _validate_config(_config(images=False), images_enabled=True),
        lambda: _validate_model(image_model, images_enabled=False),
        lambda: _validate_model(text_model, images_enabled=True),
    ):
        with pytest.raises(EmbeddingGemma2BackendError) as caught:
            check()
        assert caught.value.code == "managed_embedding_runtime_incompatible"


def test_config_that_keeps_the_audio_tower_is_refused() -> None:
    config = _config(images=True, audio_none=False)
    assert config.audio_config is not None

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        _validate_config(config, images_enabled=True)

    assert caught.value.code == "managed_embedding_runtime_incompatible"


def test_real_forward_pooling_is_padding_invariant_and_matryoshka_consistent(
    text_model: Any,
) -> None:
    short, long = [_BOS, 10, 11, 12, _EOS], [_BOS, 20, 21, 22, 23, 24, 25, _EOS]
    ids, mask = _padded([short, long])
    alone_ids, alone_mask = _padded([short])

    batch = _reference(text_model, {"input_ids": ids, "attention_mask": mask}, 256)
    alone = _reference(text_model, {"input_ids": alone_ids, "attention_mask": alone_mask}, 256)
    sliced = _reference(text_model, {"input_ids": ids, "attention_mask": mask}, 128)

    assert torch.allclose(torch.tensor(batch[0]), torch.tensor(alone[0]), atol=1e-5)
    full = torch.tensor(batch)
    assert torch.allclose(full.norm(dim=1), torch.ones(2), atol=1e-6)
    # The 128 slice is the renormalised prefix of the native output, not its prefix.
    prefix = torch.nn.functional.normalize(full[:, :128], p=2, dim=1)
    assert torch.allclose(torch.tensor(sliced), prefix, atol=1e-5)
    assert not torch.allclose(torch.tensor(sliced), full[:, :128], atol=1e-3)


async def test_backend_text_roles_apply_one_prompt_through_the_real_forward(
    text_model: Any,
    project_tmp: Path,
) -> None:
    processor = CharProcessor()
    settings = _text_only(project_tmp)
    backend = _backend(text_model, processor, settings, torch.float32)

    query = await backend.encode_role(("red scarf", "lake"), role="query")
    document = await backend.encode_role(("Hoan Kiem Lake",), role="document")
    await backend.aclose()

    assert processor.texts == [
        _PROMPTS.query + "red scarf",
        _PROMPTS.query + "lake",
        _PROMPTS.document + "Hoan Kiem Lake",
    ]
    assert query.token_counts == (len(processor.texts[0]) + 2, len(processor.texts[1]) + 2)
    assert document.token_counts == (len(processor.texts[2]) + 2,)
    expected = _reference(
        text_model,
        CharProcessor()(
            text=processor.texts[:2],
            max_length=128,
            padding=True,
            truncation=True,
            return_tensors="pt",
        ),
        128,
    )
    for row, reference in zip(query.vectors, expected, strict=True):
        assert len(row) == 128
        assert torch.allclose(torch.tensor(row), torch.tensor(reference), atol=1e-6)
    with pytest.raises(EmbeddingGemma2BackendError) as closed:
        await backend.encode_role(("again",), role="query")
    assert closed.value.code == "managed_embedding_backend_closed"


@pytest.mark.parametrize("dtype_name", ["float32", "bfloat16"])
async def test_backend_image_role_runs_the_real_vision_tower(
    image_model: Any,
    project_tmp: Path,
    dtype_name: str,
) -> None:
    dtype = getattr(torch, dtype_name)
    model = image_model if dtype_name == "float32" else copy.deepcopy(image_model).to(dtype)
    processor = CharProcessor()
    backend = _backend(model, processor, _settings(project_tmp, dtype=dtype_name), dtype)
    image = EmbeddingImage(
        media_type="image/png",
        sha256="0" * 64,
        width=64,
        height=48,
        pixels=Image.new("RGB", (64, 48), (200, 30, 10)),
    )

    result = await backend.encode_role((image,), role="image")
    await backend.aclose()

    # No text prompt reaches the processor for an image (N060 section 7).
    assert processor.texts == []
    (vector,) = result.vectors
    assert len(vector) == 128
    assert abs(float(torch.tensor(vector).norm()) - 1.0) < 1e-5
    # 63 soft tokens for a 64x48 image at the 70-token budget, plus the 4 framing tokens.
    assert result.token_counts == (67,)


async def test_backend_refuses_a_processor_key_outside_the_real_forward(
    text_model: Any,
    project_tmp: Path,
) -> None:
    processor = CharProcessor(extra={"token_type_ids": torch.zeros((1, 3), dtype=torch.long)})
    backend = _backend(text_model, processor, _text_only(project_tmp), torch.float32)

    with pytest.raises(EmbeddingGemma2BackendError) as caught:
        await backend.encode_role(("x",), role="query")
    await backend.aclose()

    assert caught.value.code == "managed_embedding_runtime_incompatible"

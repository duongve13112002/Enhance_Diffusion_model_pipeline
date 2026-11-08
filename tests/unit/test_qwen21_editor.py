"""CPU-only contracts of the mask-less Qwen-Image-2.1 adapter with explicit test doubles."""

from __future__ import annotations

import io
import json
import re
import struct
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PIL import Image

import image_correction.qwen21_editor as qwen_editor
from image_correction.editor_contracts import EditRequest, MaskTransport
from image_correction.local_editor import EditorWorkItem, LocalEditorError
from image_correction.qwen21_editor import (
    QWEN21_BACKEND_ID,
    QWEN21_PROMPT_RESERVED_TOKEN,
    QWEN21_PROMPT_TOO_LONG,
    Qwen21BackendConfig,
    Qwen21RawInferenceItem,
    Qwen21ReferenceEditBackend,
    condition_dimensions,
    flatten_rgba_over_white,
    prompt_position_budget,
    verify_qwen21_runtime_components,
)
from image_correction.qwen21_qualification import _base_capabilities, qwen21_request
from tests.config_factories import gguf_package_identity
from tests.support.precision import precision_backends

_SYSTEM = "<|im_start|>system\nComprehend and analyze the provided prompt.<|im_end|>\n"


class FakeTokenizer:
    """Whitespace/special-token tokenizer; one id per word keeps counts predictable."""

    PAD = 7
    # Stand-in for the pinned added-token table; ``<|video_pad|>`` was never hand-listed.
    RESERVED = (
        "<|im_start|>",
        "<|im_end|>",
        "<|vision_start|>",
        "<|vision_end|>",
        "<|image_pad|>",
        "<|video_pad|>",
        "<think>",
    )

    def reserved_tokens(self) -> tuple[str, ...]:
        return self.RESERVED

    def __call__(self, text: str, add_special_tokens: bool = False) -> dict[str, list[int]]:
        assert add_special_tokens is False
        tokens = re.findall(r"<\|[a-z_]+\|>|<image\d+>|[^\s<]+", text)
        return {"input_ids": [self.PAD if token == "<|image_pad|>" else 100 for token in tokens]}

    def convert_tokens_to_ids(self, token: str) -> int:
        assert token == "<|image_pad|>"
        return self.PAD


def fake_precision_backends() -> SimpleNamespace:
    """Labelled Torch global-state double for CPU loader/inference tests."""
    return precision_backends()


def _tokenizer_loader(_config: Qwen21BackendConfig) -> tuple[Any, int]:
    tokenizer = FakeTokenizer()
    return tokenizer, len(tokenizer(_SYSTEM)["input_ids"])


class FakeTensor:
    def __init__(self, *, finite: bool = True) -> None:
        self.finite = finite

    def is_floating_point(self) -> bool:
        return True


class FakeFinite:
    def __init__(self, value: bool) -> None:
        self.value = value

    def all(self) -> FakeFinite:
        return self

    def item(self) -> bool:
        return self.value


class FakeGenerator:
    def __init__(self, *, device: str) -> None:
        self.device = device
        self.seed: int | None = None

    def manual_seed(self, seed: int) -> FakeGenerator:
        self.seed = seed
        return self


def fake_torch() -> SimpleNamespace:
    return SimpleNamespace(
        backends=fake_precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFinite(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )


class FakeHandle:
    def __init__(self) -> None:
        self.removed = False

    def remove(self) -> None:
        self.removed = True


class FakeTransformer:
    def __init__(self) -> None:
        self.hook: Any = None
        self.handle = FakeHandle()
        self.finite = True
        self._weellm_streamer = SimpleNamespace(_hook_handles=[])

    def register_forward_hook(self, hook: Any) -> FakeHandle:
        self.hook = hook
        return self.handle


class FakeScheduler:
    def step(self, value: Any) -> tuple[Any]:
        return (value,)


class FakeVae:
    def __init__(self) -> None:
        self.decoded = True

    def decode(self, value: Any) -> Any:
        return value


class QwenPipeline:
    """Test double with the audited pinned ``QwenImage21Pipeline.__call__`` signature."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.transformer = FakeTransformer()
        self.scheduler = FakeScheduler()
        self.vae = FakeVae()
        self.text_encoder = SimpleNamespace(_weellm_streamer=None)
        self.vae_streamer = None
        self.raise_error: BaseException | None = None
        self.result: object = "default"
        self.latents_finite = True

    def encode_prompt(self, value: Any = None) -> Any:
        return FakeTensor()

    def prepare_latents(self, value: Any = None) -> Any:
        return FakeTensor()

    def __call__(
        self,
        *,
        prompt: list[str],
        image: list[Image.Image],
        true_cfg_scale: float,
        height: int,
        width: int,
        num_inference_steps: int,
        generator: list[FakeGenerator],
        num_images_per_prompt: int,
        output_type: str,
        return_dict: bool,
        callback_on_step_end: Any,
        callback_on_step_end_tensor_inputs: list[str],
        output_resolution: int,
        use_kv_cache: bool,
    ) -> SimpleNamespace:
        if self.raise_error is not None:
            raise self.raise_error
        self.encode_prompt()
        self.prepare_latents()
        self.transformer.hook(self.transformer, (), FakeTensor(finite=self.transformer.finite))
        self.scheduler.step(FakeTensor())
        callback_on_step_end(self, 0, 0, {"latents": FakeTensor(finite=self.latents_finite)})
        self.vae.decode(FakeTensor())
        self.calls.append(
            {
                "prompt": prompt,
                "image": image,
                "true_cfg_scale": true_cfg_scale,
                "height": height,
                "width": width,
                "steps": num_inference_steps,
                "seeds": [item.seed for item in generator],
                "devices": [item.device for item in generator],
                "num_images_per_prompt": num_images_per_prompt,
                "output_resolution": output_resolution,
                "use_kv_cache": use_kv_cache,
                "tensor_inputs": callback_on_step_end_tensor_inputs,
            }
        )
        if self.result != "default":
            return SimpleNamespace(images=self.result)
        return SimpleNamespace(
            images=[Image.new("RGBA", (width, height), (10, 20, 30, 0)) for _ in prompt]
        )


def qwen_config(root: Path, *, name: str = "q21", **updates: Any) -> Qwen21BackendConfig:
    base = root / "models" / "editors" / name
    official = base / "official"
    official.mkdir(parents=True, exist_ok=True)
    transformer = base / "transformer.gguf"
    encoder = base / "encoder.safetensors"
    vae = base / "vae.safetensors"
    for path in (transformer, encoder, vae):
        path.write_bytes(b"fixture")
    values: dict[str, Any] = {
        "allow_tf32": False,
        "project_root": root,
        "official_snapshot_path": official,
        "transformer_gguf_path": transformer,
        "text_encoder_path": encoder,
        "vae_path": vae,
        "device": "cuda",
        "dtype": "bfloat16",
        "gpu_id": 0,
        "source_min_side": 32,
        "source_max_side": 64,
        "source_max_pixels": 4096,
        "source_size_multiple": 32,
        "inference_steps": 3,
        "condition_resolution": 256,
        "condition_size_policy": "runtime_default",
        "use_kv_cache": False,
        "max_prompt_tokens": 512,
        "max_output_bytes": 1_000_000,
        "enable_vae_tiling": True,
        "enable_vae_slicing": False,
        "prefetch": True,
        "cache_to_ram": False,
        # B3 bytes; the budget excludes the reserve (2.5 GiB streamed, 0.5 GiB reserved).
        "vram_budget_bytes": 5 << 29,
        "vram_reserve_bytes": 1 << 29,
        "ram_budget_bytes": 4 << 30,
        "max_prompt_characters": 4096,
        "reference_evaluation_enabled": False,
        "reference_hard_limit": 0,
        "reference_soft_limit": 0,
        "reference_overflow_mode": "strict",
        "max_total_reference_pixels": 1,
    }
    values.update(updates)
    return Qwen21BackendConfig(**values)


def with_references(config: Qwen21BackendConfig) -> Qwen21BackendConfig:
    return replace(
        config,
        reference_evaluation_enabled=True,
        reference_hard_limit=1,
        reference_soft_limit=1,
        max_total_reference_pixels=4096,
    )


def png_bytes(width: int, height: int, color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def request(
    request_id: str,
    *,
    color: tuple[int, int, int] = (1, 2, 3),
    size: int = 32,
    prompt: str = "Paint the mug blue.",
    seed: int = 5,
    references: tuple[bytes, ...] = (),
) -> EditRequest:
    from image_correction.contracts import ImageSize

    capabilities = _base_capabilities(
        gguf_package_identity(QWEN21_BACKEND_ID),
        "a" * 64,
        len(references),
        bool(references),
        reference_manifest_required=True,
    )
    return qwen21_request(
        request_id,
        png_bytes(size, size, color),
        ImageSize(width=size, height=size),
        capabilities,
        prompt=prompt,
        seed=seed,
        references=references,
    )


def backend(
    config: Qwen21BackendConfig, pipeline: QwenPipeline | None = None
) -> tuple[Qwen21ReferenceEditBackend, QwenPipeline, list[int]]:
    fake = pipeline or QwenPipeline()
    loads: list[int] = []

    def loader(_config: Qwen21BackendConfig) -> tuple[Any, Any]:
        loads.append(1)
        return fake, fake_torch()

    return (
        Qwen21ReferenceEditBackend(
            config, pipeline_loader=loader, tokenizer_loader=_tokenizer_loader
        ),
        fake,
        loads,
    )


def test_condition_geometry_mirrors_the_pinned_calculation() -> None:
    assert condition_dimensions(1024, 1024, 1024) == (1024, 1024)
    assert condition_dimensions(1024, 1536, 1024) == (1248, 832)
    assert condition_dimensions(256, 64, 32) == (352, 192)


def test_position_budget_counts_text_and_condition_frames() -> None:
    tokenizer = FakeTokenizer()
    drop = len(tokenizer(_SYSTEM)["input_ids"])
    one = prompt_position_budget(
        tokenizer,
        "make it red",
        condition_sizes=[(32, 32)],
        target_size=(32, 32),
        resolution=256,
        drop_tokens=drop,
    )
    two = prompt_position_budget(
        tokenizer,
        "make it red",
        condition_sizes=[(32, 32), (64, 32)],
        target_size=(32, 32),
        resolution=256,
        drop_tokens=drop,
    )
    assert one.prompt_tokens == 3
    assert one.condition_frames == 16
    assert two.condition_frames == 16 + 22
    assert two.target_frame == two.text_tokens + two.condition_frames
    assert one.within_limit
    with pytest.raises(ValueError, match="source condition"):
        prompt_position_budget(
            tokenizer, "x", condition_sizes=[], target_size=(1, 1), resolution=256, drop_tokens=0
        )
    with pytest.raises(ValueError, match="tokenization"):
        prompt_position_budget(
            tokenizer,
            "x",
            condition_sizes=[(32, 32)],
            target_size=(32, 32),
            resolution=256,
            drop_tokens=10_000,
        )


@pytest.mark.parametrize(
    ("updates", "message"),
    (
        ({"cache_to_ram": 1}, "cache policy"),
        ({"source_size_multiple": 16}, "geometry"),
        ({"condition_resolution": 1000}, "geometry"),
        ({"max_prompt_tokens": 32}, "geometry"),
        ({"device": "cpu"}, "device"),
        ({"gpu_id": None}, "GPU ID"),
        ({"vram_reserve_bytes": 0}, "memory"),
        ({"vram_budget_bytes": (1 << 30) - 1}, "memory"),
        ({"vram_budget_bytes": 2.5 * (1 << 30)}, "memory"),
        ({"ram_budget_bytes": float(4 << 30)}, "memory"),
        ({"ram_budget_bytes": 0}, "memory"),
        ({"reference_evaluation_enabled": True}, "reference"),
        ({"reference_hard_limit": 1}, "reference"),
    ),
)
def test_backend_config_rejects_invalid_operational_values(
    project_tmp: Path, updates: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        qwen_config(project_tmp, **updates)


def test_backend_config_rejects_paths_outside_models_or_wrong_formats(project_tmp: Path) -> None:
    config = qwen_config(project_tmp)
    wrong = project_tmp / "models" / "editors" / "q21" / "transformer.safetensors"
    wrong.write_bytes(b"x")
    with pytest.raises(ValueError, match="GGUF"):
        replace(config, transformer_gguf_path=wrong)
    with pytest.raises(ValueError, match="safetensors"):
        replace(config, vae_path=config.transformer_gguf_path)


def test_instruction_batch_calls_the_audited_maskless_api(project_tmp: Path) -> None:
    config = qwen_config(project_tmp, use_kv_cache=True, condition_resolution=288)
    adapter, pipeline, loads = backend(config)
    first = request("qwen-a", seed=11)
    second = request("qwen-b", seed=12, prompt="Paint the mug green.")

    results = adapter.edit_batch((EditorWorkItem(first), EditorWorkItem(second)))

    assert loads == [1]
    call = pipeline.calls[0]
    assert len(call["prompt"]) == 2
    assert len(call["image"]) == 1
    assert call["true_cfg_scale"] == 1.0
    assert (call["height"], call["width"], call["steps"]) == (32, 32, 3)
    assert call["seeds"] == [11, 12]
    assert call["devices"] == ["cuda:0", "cuda:0"]
    assert call["output_resolution"] == 288
    assert call["use_kv_cache"] is True
    assert call["tensor_inputs"] == ["latents"]
    for result in results:
        assert result.candidate is not None and result.provenance is not None
        with Image.open(io.BytesIO(result.candidate.data)) as image:
            assert image.mode == "RGB"
            assert image.getpixel((0, 0)) == (255, 255, 255)
        assert result.provenance.client_postprocessing == "none"
        assert result.reason_codes == ()
    assert adapter.loaded
    adapter.unload()
    assert not adapter.loaded
    assert pipeline.transformer.handle.removed


def test_requests_with_different_sources_never_share_a_batch(project_tmp: Path) -> None:
    adapter, pipeline, loads = backend(qwen_config(project_tmp))
    first = request("qwen-a", color=(1, 2, 3))
    second = request("qwen-b", color=(9, 9, 9))

    assert adapter.compatibility_key(first) != adapter.compatibility_key(second)
    with pytest.raises(LocalEditorError) as caught:
        adapter.edit_batch((EditorWorkItem(first), EditorWorkItem(second)))
    assert caught.value.code == "incompatible_batch"
    assert loads == [] and pipeline.calls == []


def test_raw_batch_rejects_different_condition_images(project_tmp: Path) -> None:
    adapter, _pipeline, loads = backend(qwen_config(project_tmp))
    items = (
        Qwen21RawInferenceItem("a", Image.new("RGB", (32, 32), (1, 1, 1)), 1),
        Qwen21RawInferenceItem("b", Image.new("RGB", (32, 32), (2, 2, 2)), 2),
    )
    with pytest.raises(LocalEditorError) as caught:
        adapter.infer_raw_batch(items)
    assert caught.value.code == "incompatible_batch"
    with pytest.raises(LocalEditorError) as empty:
        adapter.infer_raw_batch(())
    assert empty.value.code == "invalid_request"
    assert loads == []


def test_prompt_token_budget_rejects_before_any_model_load(project_tmp: Path) -> None:
    adapter, _pipeline, loads = backend(qwen_config(project_tmp, max_prompt_tokens=64))
    long_request = request("qwen-long", prompt=" ".join(["red"] * 80))

    with pytest.raises(LocalEditorError) as caught:
        adapter.compatibility_key(long_request)
    assert caught.value.code == QWEN21_PROMPT_TOO_LONG
    assert loads == []

    raw = Qwen21RawInferenceItem(" ".join(["red"] * 80), Image.new("RGB", (32, 32)), 1)
    with pytest.raises(LocalEditorError) as raw_caught:
        adapter.infer_raw_batch((raw,))
    assert raw_caught.value.code == QWEN21_PROMPT_TOO_LONG
    assert loads == []


def test_rope_position_limit_rejects_as_prompt_too_long(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, _pipeline, loads = backend(qwen_config(project_tmp))
    monkeypatch.setattr(qwen_editor, "QWEN21_ROPE_POSITION_LIMIT", 20)
    with pytest.raises(LocalEditorError) as caught:
        adapter.compatibility_key(request("qwen-rope"))
    assert caught.value.code == QWEN21_PROMPT_TOO_LONG
    assert loads == []


def test_character_bound_is_checked_before_tokens(project_tmp: Path) -> None:
    adapter, _pipeline, _loads = backend(qwen_config(project_tmp, max_prompt_characters=1024))
    with pytest.raises(LocalEditorError) as caught:
        adapter.compatibility_key(request("qwen-chars", prompt="x" * 1100))
    assert caught.value.code == QWEN21_PROMPT_TOO_LONG


def test_ordered_reference_follows_the_source_condition(project_tmp: Path) -> None:
    adapter, pipeline, _loads = backend(with_references(qwen_config(project_tmp)))
    reference = png_bytes(32, 32, (0, 0, 200))
    edit = request("qwen-ref", references=(reference,))

    results = adapter.edit_batch((EditorWorkItem(edit),))

    images = pipeline.calls[0]["image"]
    assert len(images) == 2
    assert images[1].getpixel((0, 0)) == (0, 0, 200)
    provenance = results[0].provenance
    assert provenance is not None and len(provenance.reference_inputs) == 1


def test_references_are_rejected_when_the_route_disables_them(project_tmp: Path) -> None:
    adapter, _pipeline, loads = backend(qwen_config(project_tmp))
    edit = request("qwen-ref", references=(png_bytes(32, 32, (0, 0, 200)),))
    with pytest.raises(LocalEditorError) as caught:
        adapter.compatibility_key(edit)
    assert caught.value.code == "unsupported"
    raw = Qwen21RawInferenceItem(
        "a", Image.new("RGB", (32, 32)), 1, references=(Image.new("RGB", (32, 32)),)
    )
    with pytest.raises(LocalEditorError) as raw_caught:
        adapter.infer_raw_batch((raw,))
    assert raw_caught.value.code == "invalid_image"
    assert loads == []


def test_reference_pixel_budget_is_enforced(project_tmp: Path) -> None:
    config = replace(with_references(qwen_config(project_tmp)), max_total_reference_pixels=100)
    adapter, _pipeline, _loads = backend(config)
    edit = request("qwen-ref", references=(png_bytes(32, 32, (0, 0, 200)),))
    with pytest.raises(LocalEditorError) as caught:
        adapter.compatibility_key(edit)
    assert caught.value.code == "resource_limited"


def test_masked_or_wrong_identity_requests_are_unsupported(project_tmp: Path) -> None:
    adapter, _pipeline, _loads = backend(qwen_config(project_tmp))
    edit = request("qwen-a")
    wrong_model = edit.model_copy(
        update={"capabilities": edit.capabilities.model_copy(update={"model_id": "other"})}
    )
    with pytest.raises(LocalEditorError) as caught:
        adapter.compatibility_key(wrong_model)
    assert caught.value.code == "unsupported"
    masked = edit.model_copy(update={"selected_mask_transport": MaskTransport.NATIVE_MASK})
    with pytest.raises(LocalEditorError):
        adapter.compatibility_key(masked)


def test_geometry_outside_the_profile_is_invalid(project_tmp: Path) -> None:
    adapter, _pipeline, _loads = backend(qwen_config(project_tmp))
    with pytest.raises(LocalEditorError) as caught:
        adapter.compatibility_key(request("qwen-big", size=96))
    assert caught.value.code == "invalid_image"


def test_compute_core_is_single_use(project_tmp: Path) -> None:
    adapter, pipeline, _loads = backend(qwen_config(project_tmp))
    adapter.edit_batch((EditorWorkItem(request("qwen-a")),))
    with pytest.raises(LocalEditorError) as caught:
        adapter.edit_batch((EditorWorkItem(request("qwen-b")),))
    assert caught.value.code == "lifecycle_reuse_unsupported"
    assert len(pipeline.calls) == 1


def test_expired_deadline_rejects_before_compute(project_tmp: Path) -> None:
    adapter, pipeline, _loads = backend(qwen_config(project_tmp))
    with pytest.raises(LocalEditorError) as caught:
        adapter.edit_batch((EditorWorkItem(request("qwen-a"), 0.0),))
    assert caught.value.code == "deadline_exceeded"
    assert pipeline.calls == []


@pytest.mark.parametrize(
    ("error", "code"),
    ((RuntimeError("CUDA out of memory"), "out_of_memory"), (RuntimeError("x"), "runtime_failed")),
)
def test_pipeline_failures_map_to_stable_codes(
    project_tmp: Path, error: BaseException, code: str
) -> None:
    pipeline = QwenPipeline()
    pipeline.raise_error = error
    adapter, _pipeline, _loads = backend(qwen_config(project_tmp), pipeline)
    with pytest.raises(LocalEditorError) as caught:
        adapter.edit_batch((EditorWorkItem(request("qwen-a")),))
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("result", "code"),
    (
        ([], "runtime_failed"),
        ([Image.new("RGB", (16, 16))], "invalid_output"),
        ([Image.new("L", (32, 32))], "invalid_output"),
    ),
)
def test_invalid_pipeline_output_is_rejected(project_tmp: Path, result: object, code: str) -> None:
    pipeline = QwenPipeline()
    pipeline.result = result
    adapter, _pipeline, _loads = backend(qwen_config(project_tmp), pipeline)
    with pytest.raises(LocalEditorError) as caught:
        adapter.edit_batch((EditorWorkItem(request("qwen-a")),))
    assert caught.value.code == code


@pytest.mark.parametrize("failure", ["transformer", "latents"])
def test_non_finite_transformer_and_latents_fail_closed(project_tmp: Path, failure: str) -> None:
    pipeline = QwenPipeline()
    if failure == "transformer":
        pipeline.transformer.finite = False
    else:
        pipeline.latents_finite = False
    adapter, _pipeline, _loads = backend(qwen_config(project_tmp), pipeline)
    with pytest.raises(LocalEditorError) as caught:
        adapter.edit_batch((EditorWorkItem(request("qwen-a")),))
    assert caught.value.code == (
        "qwen_non_finite_transformer" if failure == "transformer" else "qwen_non_finite_denoise"
    )


def test_loader_failure_is_a_setup_error_and_releases_state(project_tmp: Path) -> None:
    def failing(_config: Qwen21BackendConfig) -> tuple[Any, Any]:
        raise OSError("missing")

    adapter = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp), pipeline_loader=failing, tokenizer_loader=_tokenizer_loader
    )
    with pytest.raises(LocalEditorError) as caught:
        adapter.load()
    assert caught.value.code == "setup_required"
    assert not adapter.loaded


def test_tokenizer_failure_is_a_setup_error(project_tmp: Path) -> None:
    def failing(_config: Qwen21BackendConfig) -> tuple[Any, int]:
        raise OSError("missing")

    adapter = Qwen21ReferenceEditBackend(qwen_config(project_tmp), tokenizer_loader=failing)
    with pytest.raises(LocalEditorError) as caught:
        adapter.compatibility_key(request("qwen-a"))
    assert caught.value.code == "setup_required"


def test_pipeline_signature_must_match_the_audited_revision(project_tmp: Path) -> None:
    class MaskPipeline(QwenPipeline):
        def __call__(self, *, mask_image: Any = None, **kwargs: Any) -> SimpleNamespace:
            return SimpleNamespace(images=[])

    class Missing:
        def __call__(self, *, prompt: str) -> None:
            return None

    for candidate in (MaskPipeline(), Missing(), object()):
        adapter = Qwen21ReferenceEditBackend(
            qwen_config(project_tmp),
            pipeline_loader=lambda _config, c=candidate: (c, fake_torch()),
            tokenizer_loader=_tokenizer_loader,
        )
        with pytest.raises(LocalEditorError) as caught:
            adapter.load()
        assert caught.value.code == "unsupported_runtime"


def test_finite_guards_require_hookable_components(project_tmp: Path) -> None:
    pipeline = QwenPipeline()
    pipeline.scheduler = SimpleNamespace()  # type: ignore[assignment]
    adapter, _pipeline, _loads = backend(qwen_config(project_tmp), pipeline)
    with pytest.raises(LocalEditorError) as caught:
        adapter.load()
    assert caught.value.code == "unsupported_runtime"


def test_flatten_rgba_over_white() -> None:
    rgb = Image.new("RGB", (2, 2), (1, 2, 3))
    assert flatten_rgba_over_white(rgb) is rgb
    rgba = Image.new("RGBA", (2, 2), (10, 20, 30, 255))
    assert flatten_rgba_over_white(rgba).getpixel((0, 0)) == (10, 20, 30)
    with pytest.raises(LocalEditorError):
        flatten_rgba_over_white(Image.new("L", (2, 2)))


def test_offline_environment_is_required_by_the_pinned_loader(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    with pytest.raises(LocalEditorError) as caught:
        qwen_editor._load_pinned_qwen21_pipeline(qwen_config(project_tmp))
    assert caught.value.code == "unsupported_runtime"


def _safetensors(path: Path, names: tuple[str, ...]) -> None:
    header = {name: {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]} for name in names}
    encoded = json.dumps(header).encode()
    path.write_bytes(struct.pack("<Q", len(encoded)) + encoded + b"\x00" * 4)


def test_runtime_component_verification_fails_closed(project_tmp: Path) -> None:
    config = qwen_config(project_tmp)
    _safetensors(config.text_encoder_path, ("a",))
    _safetensors(config.vae_path, ("v",))

    class AutoencoderKLQwenImage21:
        pass

    pipeline = SimpleNamespace(
        processor=object(),
        scheduler=object(),
        text_encoder=SimpleNamespace(_weellm_streamer=None),
        transformer=SimpleNamespace(),
        vae=AutoencoderKLQwenImage21(),
        vae_streamer=None,
    )
    with pytest.raises(LocalEditorError, match="VAE was not streamed"):
        verify_qwen21_runtime_components(pipeline, config)
    pipeline.vae_streamer = SimpleNamespace(seeker=SimpleNamespace(weight_map={"v": 0}))
    with pytest.raises(LocalEditorError, match="tensor metadata"):
        verify_qwen21_runtime_components(pipeline, config)
    pipeline.transformer = SimpleNamespace(
        _weellm_streamer=SimpleNamespace(
            seeker=SimpleNamespace(
                weight_map={}, _tensor_meta={}, keymap_cls=type("OtherKeyMap", (), {})
            )
        ),
        state_dict=dict,
    )
    with pytest.raises(LocalEditorError, match="unreviewed"):
        verify_qwen21_runtime_components(pipeline, config)
    del pipeline.processor
    with pytest.raises(LocalEditorError, match="processor is missing"):
        verify_qwen21_runtime_components(pipeline, config)


def test_backend_identity_constant() -> None:
    assert QWEN21_BACKEND_ID == "qwen_image_2_1"


class _Metadata:
    """Test double of ``importlib.metadata`` for the pinned-loader contract."""

    class PackageNotFoundError(Exception):
        pass

    def __init__(self, installed: bool) -> None:
        self.installed = installed

    def distribution(self, name: str) -> object:
        assert name == "weellm"
        if not self.installed:
            raise self.PackageNotFoundError(name)
        return object()


def _pinned_modules(
    monkeypatch: pytest.MonkeyPatch, *, installed: bool = True, version: str = "0.1.0"
) -> dict[str, Any]:
    """Replace the pinned runtime imports with explicit test doubles."""

    events: dict[str, Any] = {"encoders": [], "kwargs": None, "vae": []}

    class QwenImage21Pipeline(QwenPipeline):
        pass

    class Vae(FakeVae):
        def enable_tiling(self) -> None:
            events["vae"].append("tiling")

        def disable_slicing(self) -> None:
            events["vae"].append("no-slicing")

    class WeeImageToImagePipeline:
        @staticmethod
        def _load_text_encoders(*args: Any, **kwargs: Any) -> dict[str, Any]:
            events["encoders"].append(kwargs)
            return {"text_encoder": "streamer"}

        @classmethod
        def from_pretrained(cls, path: Path, **kwargs: Any) -> Any:
            events["kwargs"] = (path, kwargs)
            pipeline = QwenImage21Pipeline()
            pipeline.vae = Vae()
            components: dict[str, Any] = {"text_encoder": SimpleNamespace()}
            cls._load_text_encoders(out=components)
            pipeline.text_encoder = components["text_encoder"]
            return SimpleNamespace(_pipeline=pipeline)

    torch = fake_torch()
    torch.bfloat16 = "bf16"
    torch.nn = SimpleNamespace(Module=object)
    modules = {
        "weellm": SimpleNamespace(
            __version__=version, WeeImageToImagePipeline=WeeImageToImagePipeline
        ),
        "diffusers": SimpleNamespace(QwenImage21Pipeline=QwenImage21Pipeline),
        "torch": torch,
    }
    monkeypatch.setattr(
        qwen_editor,
        "importlib",
        SimpleNamespace(import_module=modules.__getitem__, metadata=_Metadata(installed)),
    )
    monkeypatch.setattr(qwen_editor, "verify_pinned_diffusers", lambda _module: None)
    monkeypatch.setattr(qwen_editor, "_verify_weellm_provenance", lambda _distribution: None)
    monkeypatch.setattr(qwen_editor, "module_is_from_distribution", lambda *_args: True)
    monkeypatch.setattr(
        qwen_editor, "verify_qwen21_runtime_components", lambda *_args: events.setdefault("ok", 1)
    )
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
        monkeypatch.setenv(name, "1")
    return events


def test_pinned_loader_builds_the_audited_pipeline_offline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = _pinned_modules(monkeypatch)
    config = qwen_config(
        project_tmp,
        vram_budget_bytes=5 << 30,
        vram_reserve_bytes=1 << 30,
        ram_budget_bytes=16 << 30,
    )

    pipeline, torch = qwen_editor._load_pinned_qwen21_pipeline(config)

    path, kwargs = events["kwargs"]
    assert path == config.official_snapshot_path
    assert kwargs["device"] == "cuda:0"
    assert kwargs["torch_dtype"] == "bf16"
    assert kwargs["vram_budget_gb"] == 5.0  # the budget, which excludes the reserve (B3)
    assert kwargs["ram_budget_gb"] == 16.0
    assert kwargs["cache_to_ram"] is False
    assert kwargs["transformer_path"] == config.transformer_gguf_path
    assert pipeline.text_encoder._weellm_streamer == "streamer"
    assert pipeline.text_encoder.lm_head.forward(np.ones((2, 3))).shape == (2, 0)
    assert events["vae"] == ["tiling", "no-slicing"]
    assert events["ok"] == 1
    assert torch.bfloat16 == "bf16"


def test_ram_cache_loads_only_when_the_ram_budget_covers_the_shards(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 369 (Q4): ``cache_to_ram`` is a profile choice; the loader measures the
    # weight files it would hold and refuses before WeeLLM loads anything.
    events = _pinned_modules(monkeypatch)
    covered = qwen_config(project_tmp, cache_to_ram=True, ram_budget_bytes=16 << 30)
    qwen_editor._load_pinned_qwen21_pipeline(covered)
    assert events["kwargs"][1]["cache_to_ram"] is True

    events["kwargs"] = None
    # One byte of budget: every listed weight file is larger.
    starved = qwen_config(project_tmp, cache_to_ram=True, ram_budget_bytes=1)
    with pytest.raises(LocalEditorError, match="RAM cache exceeds"):
        qwen_editor._load_pinned_qwen21_pipeline(starved)
    assert events["kwargs"] is None

    # A linked artifact is a setup error, refused before loading (mocked link check).
    monkeypatch.setattr(qwen_editor.os.path, "islink", lambda _path: True)
    with pytest.raises(LocalEditorError, match="refuses a linked artifact path") as refused:
        qwen_editor._load_pinned_qwen21_pipeline(covered)
    assert refused.value.code == "setup_required"
    assert events["kwargs"] is None


@pytest.mark.parametrize(
    ("installed", "version", "code"),
    ((False, "0.1.0", "setup_required"), (True, "9.9.9", "unsupported_runtime")),
)
def test_pinned_loader_rejects_missing_or_unpinned_runtime(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    installed: bool,
    version: str,
    code: str,
) -> None:
    _pinned_modules(monkeypatch, installed=installed, version=version)
    with pytest.raises(LocalEditorError) as caught:
        qwen_editor._load_pinned_qwen21_pipeline(qwen_config(project_tmp))
    assert caught.value.code == code


def test_pinned_loader_rejects_remote_code_in_the_snapshot(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pinned_modules(monkeypatch)
    config = qwen_config(project_tmp)
    (config.official_snapshot_path / "modeling.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(LocalEditorError) as caught:
        qwen_editor._load_pinned_qwen21_pipeline(config)
    assert caught.value.code == "unsupported_runtime"


class FakeRustTokenizer:
    """Stands in for ``tokenizers.Tokenizer``: one id per FakeTokenizer token."""

    def encode(self, text: str, add_special_tokens: bool = True) -> SimpleNamespace:
        assert add_special_tokens is False
        return SimpleNamespace(ids=FakeTokenizer()(text)["input_ids"])

    def token_to_id(self, token: str) -> int | None:
        return FakeTokenizer.PAD if token == "<|image_pad|>" else None

    def get_added_tokens_decoder(self) -> dict[int, SimpleNamespace]:
        # Deliberately out of id order: the reader sorts by id.
        return {
            9: SimpleNamespace(content="<|im_end|>"),
            8: SimpleNamespace(content="<|im_start|>"),
        }


def test_pinned_tokenizer_reads_only_tokenizer_json_and_derives_the_system_drop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    def from_file(path: str) -> FakeRustTokenizer:
        calls.append(("from_file", path))
        return FakeRustTokenizer()

    def import_module(name: str) -> SimpleNamespace:
        calls.append(("import", name))
        return SimpleNamespace(Tokenizer=SimpleNamespace(from_file=from_file))

    monkeypatch.setattr(qwen_editor, "importlib", SimpleNamespace(import_module=import_module))
    config = qwen_config(project_tmp)
    tokenizer, drop = qwen_editor._load_pinned_tokenizer(config)
    assert drop == len(FakeTokenizer()(_SYSTEM)["input_ids"])
    # Only the Rust tokenizers library is imported; transformers/torch never are.
    assert calls == [
        ("import", "tokenizers"),
        ("from_file", str(config.official_snapshot_path / "processor" / "tokenizer.json")),
    ]
    assert tokenizer("a b", add_special_tokens=False) == {"input_ids": [100, 100]}
    assert tokenizer.convert_tokens_to_ids("<|image_pad|>") == FakeTokenizer.PAD
    assert tokenizer.reserved_tokens() == ("<|im_start|>", "<|im_end|>")
    with pytest.raises(ValueError, match="special tokens"):
        tokenizer("a", add_special_tokens=True)
    with pytest.raises(KeyError):
        tokenizer.convert_tokens_to_ids("<|missing|>")


def test_admission_tokenizer_keeps_torch_and_transformers_out_of_the_parent(
    project_tmp: Path,
) -> None:
    tokenizers = pytest.importorskip("tokenizers")
    models = pytest.importorskip("tokenizers.models")
    processor = project_tmp / "snapshot" / "processor"
    processor.mkdir(parents=True)
    vocabulary = {"[UNK]": 0, "a": 1, "<|image_pad|>": 2}
    tiny = tokenizers.Tokenizer(models.WordLevel(vocabulary, unk_token="[UNK]"))
    tiny.pre_tokenizer = pytest.importorskip("tokenizers.pre_tokenizers").Whitespace()
    tiny.add_special_tokens(["<|image_pad|>"])
    tiny.save(str(processor / "tokenizer.json"))
    probe = (
        "import sys\n"
        "from pathlib import Path\n"
        "from types import SimpleNamespace\n"
        "from image_correction import editor_service, qwen21_editor\n"
        "tokenizer, drop = qwen21_editor._load_pinned_tokenizer(\n"
        "    SimpleNamespace(official_snapshot_path=Path(sys.argv[1]))\n"
        ")\n"
        "assert tokenizer.convert_tokens_to_ids('<|image_pad|>') == 2\n"
        "print('torch' in sys.modules, 'transformers' in sys.modules, drop > 0)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", probe, str(processor.parent)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    assert completed.stdout.split() == ["False", "False", "True"]


_PINNED_PROCESSOR = (
    Path(__file__).resolve().parents[2] / "models" / "editors" / "qwen-image-2.1" / "official"
)
_PARITY_PROMPTS = (
    "",
    " ",
    "Change the color of the mug to deep cobalt blue and keep everything else unchanged.",
    "Cầu vai cấp đại tá trên quân phục mùa hè của lực lượng Công an nhân dân Việt Nam.",
    "  leading and trailing   spaces\n\nnew lines\ttabs  ",
    "emoji \U0001f389\U0001f642 and CJK \u6c49\u5b57\u30c6\u30b9\u30c8",
    "e\u0301 combining versus \u00e9 precomposed",
    "<image1> placeholder text <image2>",
    "numbers 1234567890 3.14159 1e-9 and symbols \u03a9\u2248\u00e7\u221a\u222b",
    "\u200bzero\u200dwidth joiners",
    "x" * 5000,
)


@pytest.fixture(scope="module")
def pinned_tokenizers() -> tuple[Any, Any, int]:
    """The pinned AutoTokenizer and the admission tokenizer over the same local files."""

    if not (_PINNED_PROCESSOR / "processor" / "tokenizer.json").is_file():
        pytest.skip("pinned Qwen-Image-2.1 processor files are not present locally")
    transformers = pytest.importorskip("transformers")
    reference = transformers.AutoTokenizer.from_pretrained(
        str(_PINNED_PROCESSOR / "processor"), local_files_only=True, trust_remote_code=False
    )
    admission, drop = qwen_editor._load_pinned_tokenizer(
        SimpleNamespace(official_snapshot_path=_PINNED_PROCESSOR)  # type: ignore[arg-type]
    )
    return reference, admission, drop


def test_admission_tokenizer_matches_the_pinned_autotokenizer(
    pinned_tokenizers: tuple[Any, Any, int],
) -> None:
    reference, admission, drop = pinned_tokenizers
    assert drop == len(reference(_SYSTEM, add_special_tokens=False)["input_ids"]) == 14
    pad = "<|image_pad|>"
    assert admission.convert_tokens_to_ids(pad) == reference.convert_tokens_to_ids(pad)
    for prompt in _PARITY_PROMPTS:
        expected = reference(prompt, add_special_tokens=False)["input_ids"]
        assert admission(prompt, add_special_tokens=False)["input_ids"] == expected
        for count in (1, 2, 3):
            budgets = [
                prompt_position_budget(
                    tokenizer,
                    prompt,
                    condition_sizes=[(1024, 768)] * count,
                    target_size=(1024, 768),
                    resolution=1024,
                    drop_tokens=drop,
                )
                for tokenizer in (reference, admission)
            ]
            assert budgets[0] == budgets[1]
    # A literal special token in the instruction is rejected identically by both.
    for tokenizer in (reference, admission):
        with pytest.raises(ValueError, match="template tokenization"):
            prompt_position_budget(
                tokenizer,
                "draw <|image_pad|> here",
                condition_sizes=[(1024, 1024)],
                target_size=(1024, 1024),
                resolution=1024,
                drop_tokens=drop,
            )


def test_reserved_tokens_are_every_added_token_of_the_pinned_tokenizer(
    project_tmp: Path, pinned_tokenizers: tuple[Any, Any, int]
) -> None:
    """QA P3-1: the refusal list is the pinned added-token table, not a hand list."""

    reference, admission, _drop = pinned_tokenizers
    reserved = admission.reserved_tokens()
    expected = tuple(token.content for _, token in sorted(reference.added_tokens_decoder.items()))
    assert reserved == expected and len(reserved) == 26
    for former in (
        "<|image_pad|>",
        "<|vision_start|>",
        "<|vision_end|>",
        "<|im_start|>",
        "<|im_end|>",
    ):
        assert former in reserved
    backend = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp), tokenizer_loader=lambda _config: (admission, _drop)
    )
    image = SimpleNamespace(size=(64, 64))
    for token in ("<|video_pad|>", "<|box_start|>", "<think>"):
        with pytest.raises(LocalEditorError) as caught:
            backend._check_prompt(f"paint {token} here", [image], (64, 64))
        assert caught.value.code == QWEN21_PROMPT_RESERVED_TOKEN


def test_reserved_tokens_come_from_the_loaded_tokenizer(project_tmp: Path) -> None:
    """QA P3-1: a token absent from the old hand list is refused; unreadable is setup."""

    backend = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp), tokenizer_loader=_tokenizer_loader
    )
    image = SimpleNamespace(size=(64, 64))
    with pytest.raises(LocalEditorError) as caught:
        backend._check_prompt("paint <|video_pad|> here", [image], (64, 64))
    assert caught.value.code == QWEN21_PROMPT_RESERVED_TOKEN

    class Unreadable(FakeTokenizer):
        RESERVED = ()

    broken = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp), tokenizer_loader=lambda _config: (Unreadable(), 0)
    )
    with pytest.raises(LocalEditorError) as caught:
        broken._check_prompt("paint here", [image], (64, 64))
    assert caught.value.code == "setup_required"


def _words(count: int) -> str:
    return " ".join(["word"] * count)


def test_prompt_token_limit_boundary_matches_the_pinned_autotokenizer(
    project_tmp: Path, pinned_tokenizers: tuple[Any, Any, int]
) -> None:
    reference, admission, drop = pinned_tokenizers
    for words in (100, 101):
        assert len(reference(_words(words), add_special_tokens=False)["input_ids"]) == words
        assert len(admission(_words(words), add_special_tokens=False)["input_ids"]) == words
    image = SimpleNamespace(size=(64, 64))
    backend = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp, max_prompt_tokens=100),
        tokenizer_loader=lambda _config: (admission, drop),
    )
    assert backend._check_prompt(_words(100), [image], (64, 64)).prompt_tokens == 100
    with pytest.raises(LocalEditorError) as caught:
        backend._check_prompt(_words(101), [image], (64, 64))
    assert caught.value.code == QWEN21_PROMPT_TOO_LONG


def test_rope_frame_boundary_matches_the_pinned_autotokenizer(
    project_tmp: Path, pinned_tokenizers: tuple[Any, Any, int]
) -> None:
    reference, admission, drop = pinned_tokenizers
    image = SimpleNamespace(size=(64, 64))
    backend = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp, max_prompt_tokens=8192),
        tokenizer_loader=lambda _config: (admission, drop),
    )

    def frame(tokenizer: Any, words: int) -> int:
        return prompt_position_budget(
            tokenizer,
            _words(words),
            condition_sizes=[image.size],
            target_size=image.size,
            resolution=backend.config.condition_resolution,
            drop_tokens=drop,
        ).target_frame

    words = 8000
    words += (qwen_editor.QWEN21_ROPE_POSITION_LIMIT - 1) - frame(admission, words)
    assert frame(admission, words) == frame(reference, words) == 8191
    assert frame(admission, words + 1) == frame(reference, words + 1) == 8192
    assert backend._check_prompt(_words(words), [image], image.size).within_limit
    with pytest.raises(LocalEditorError) as caught:
        backend._check_prompt(_words(words + 1), [image], image.size)
    assert caught.value.code == QWEN21_PROMPT_TOO_LONG


def test_runtime_components_accept_exact_seekers(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = qwen_config(project_tmp)
    _safetensors(config.text_encoder_path, ("a",))
    _safetensors(config.vae_path, ("v",))

    class AutoencoderKLQwenImage21:
        pass

    monkeypatch.setattr(qwen_editor, "_verify_transformer_coverage", lambda *_args: None)
    pipeline = SimpleNamespace(
        processor=object(),
        scheduler=object(),
        text_encoder=SimpleNamespace(
            _weellm_streamer=SimpleNamespace(_seeker=SimpleNamespace(weight_map={"a": 0}))
        ),
        transformer=object(),
        vae=AutoencoderKLQwenImage21(),
        vae_streamer=SimpleNamespace(seeker=SimpleNamespace(weight_map={"v": 0})),
    )
    verify_qwen21_runtime_components(pipeline, config)
    pipeline.text_encoder._weellm_streamer._seeker.weight_map = {"other": 0}
    with pytest.raises(LocalEditorError, match="text encoder does not read"):
        verify_qwen21_runtime_components(pipeline, config)


def test_transformer_coverage_requires_exact_mapped_shapes(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = qwen_config(project_tmp)
    keymap = type(qwen_editor.QWEN21_GGUF_KEYMAP, (), {})
    shape = SimpleNamespace(shape=(2, 2))
    transformer = SimpleNamespace(
        _weellm_streamer=SimpleNamespace(
            seeker=SimpleNamespace(
                weight_map={"raw": 0}, _tensor_meta={"raw": 1}, keymap_cls=keymap
            )
        ),
        state_dict=lambda: {"mapped": shape},
    )
    monkeypatch.setattr(qwen_editor, "TRANSFORMER_RAW_TENSOR_COUNT", 1)
    monkeypatch.setattr(
        qwen_editor, "_flux2_gguf_mapped_shapes", lambda _meta: ({"mapped": (2, 2)}, {"raw"})
    )
    monkeypatch.setattr(qwen_editor, "_gguf_tensor_names", lambda _path: {"raw"})
    qwen_editor._verify_transformer_coverage(transformer, config.transformer_gguf_path)
    monkeypatch.setattr(
        qwen_editor, "_flux2_gguf_mapped_shapes", lambda _meta: ({"mapped": (2, 3)}, {"raw"})
    )
    with pytest.raises(LocalEditorError, match="exactly cover"):
        qwen_editor._verify_transformer_coverage(transformer, config.transformer_gguf_path)


def test_admission_tokenizer_loads_once_for_concurrent_callers(project_tmp: Path) -> None:
    calls: list[int] = []
    started = threading.Event()
    release = threading.Event()

    def slow_loader(config: Qwen21BackendConfig) -> tuple[Any, int]:
        calls.append(1)
        started.set()
        assert release.wait(5.0)
        return _tokenizer_loader(config)

    backend = Qwen21ReferenceEditBackend(qwen_config(project_tmp), tokenizer_loader=slow_loader)
    worker = threading.Thread(target=backend.prepare_admission)
    worker.start()
    assert started.wait(5.0)
    second = threading.Thread(target=backend.prepare_admission)
    second.start()
    release.set()
    worker.join(5.0)
    second.join(5.0)
    assert calls == [1]
    assert not backend.loaded  # Admission never loads the pipeline.


def test_admission_tokenizer_failure_is_a_setup_error(project_tmp: Path) -> None:
    def broken(_config: Qwen21BackendConfig) -> tuple[Any, int]:
        raise OSError("processor directory is missing")

    backend = Qwen21ReferenceEditBackend(qwen_config(project_tmp), tokenizer_loader=broken)
    with pytest.raises(LocalEditorError) as caught:
        backend.prepare_admission()
    assert caught.value.code == "setup_required"

"""CPU-only key, shape and dtype closure rules of the pinned Qwen-Image-2.1 components."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest

from image_correction import qwen21_component_mapping as mapping
from image_correction.qwen21_artifacts import Qwen21PackageError, TensorHeader

_MARKER = json.dumps({"format": "int8_tensorwise", "convrot": True, "convrot_groupsize": 4})


def _transformer() -> tuple[dict[str, tuple[int, ...]], dict[str, TensorHeader]]:
    """297 raw GGUF tensors with the pinned type histogram; ``t0`` is a fused 3-way split."""

    dtypes = ["Q4_K"] * 165 + ["Q6_K"] * 64 + ["BF16"] * 68
    raw = {f"t{index}": TensorHeader((4, 4), dtype) for index, dtype in enumerate(dtypes)}
    raw["t0"] = TensorHeader((12, 4), "Q4_K")
    expected: dict[str, tuple[int, ...]] = {f"t{index}": (4, 4) for index in range(1, 297)}
    expected.update({"t0.q": (4, 4), "t0.k": (4, 4), "t0.v": (4, 4)})
    return expected, raw


def _remap(name: str) -> Sequence[tuple[str, tuple[int, int] | None]]:
    if name == "t0":
        return (("t0.q", (0, 3)), ("t0.k", (1, 3)), ("t0.v", (2, 3)))
    return ((name, None),)


def test_transformer_closure_accepts_exact_split_coverage() -> None:
    expected, raw = _transformer()
    closure = mapping.transformer_closure(expected, raw, _remap)
    assert closure.split_tensors == 1
    assert closure.raw_tensors == 297
    assert closure.expected_parameters == 299
    assert closure.type_counts == mapping.TRANSFORMER_GGUF_TYPE_COUNTS


def test_transformer_closure_rejects_count_type_and_coverage_defects() -> None:
    expected, raw = _transformer()
    with pytest.raises(Qwen21PackageError) as count:
        mapping.transformer_closure(expected, {k: raw[k] for k in list(raw)[:-1]}, _remap)
    assert count.value.code == "tensor_count_mismatch"
    retyped = {**raw, "t1": TensorHeader((4, 4), "Q8_0")}
    with pytest.raises(Qwen21PackageError) as types:
        mapping.transformer_closure(expected, retyped, _remap)
    assert types.value.code == "unsupported_quantization"
    with pytest.raises(Qwen21PackageError) as missing:
        mapping.transformer_closure({**expected, "extra": (1,)}, raw, _remap)
    assert missing.value.code == "tensor_contract_mismatch"
    reshaped = {**expected, "t5": (8, 4)}
    with pytest.raises(Qwen21PackageError, match="shape-mismatched"):
        mapping.transformer_closure(reshaped, raw, _remap)
    with pytest.raises(Qwen21PackageError, match="Unmapped"):
        mapping.transformer_closure(
            expected, raw, lambda name: () if name == "t3" else _remap(name)
        )


def test_transformer_closure_rejects_bad_splits_and_collisions() -> None:
    expected, raw = _transformer()

    def incomplete(name: str) -> Sequence[tuple[str, tuple[int, int] | None]]:
        if name == "t0":
            return (("t0.q", (0, 3)), ("t0.k", (2, 3)))
        return _remap(name)

    with pytest.raises(Qwen21PackageError, match="Incomplete split"):
        mapping.transformer_closure(expected, raw, incomplete)

    uneven = {**raw, "t0": TensorHeader((13, 4), "Q4_K")}
    with pytest.raises(Qwen21PackageError, match="Invalid split"):
        mapping.transformer_closure(expected, uneven, _remap)

    def colliding(name: str) -> Sequence[tuple[str, tuple[int, int] | None]]:
        return (("t1", None),) if name == "t2" else _remap(name)

    with pytest.raises(Qwen21PackageError) as collision:
        mapping.transformer_closure(expected, raw, colliding)
    assert collision.value.code == "duplicate_tensor"


def _text_encoder() -> tuple[dict[str, TensorHeader], dict[str, TensorHeader], dict[str, bytes]]:
    raw: dict[str, TensorHeader] = {}
    markers: dict[str, bytes] = {}
    expected: dict[str, TensorHeader] = {}
    for index in range(254):
        prefix = f"model.layers.{index}.mlp.down_proj"
        raw[f"{prefix}.weight"] = TensorHeader((4, 8), "I8")
        raw[f"{prefix}.weight_scale"] = TensorHeader((4, 1), "F32")
        raw[f"{prefix}.comfy_quant"] = TensorHeader((len(_MARKER),), "U8")
        markers[f"{prefix}.comfy_quant"] = _MARKER.encode()
        expected[mapping.map_text_encoder_name(f"{prefix}.weight")] = TensorHeader((4, 8), "BF16")
    for index in range(494):
        name = f"model.visual.blocks.{index}.weight"
        raw[name] = TensorHeader((2,), "BF16")
        expected[name] = TensorHeader((2,), "BF16")
    raw["lm_head.weight"] = TensorHeader((3, 2), "BF16")
    raw["model.norm.weight"] = TensorHeader((2,), "BF16")
    expected["lm_head.weight"] = TensorHeader((3, 2), "BF16")
    expected["model.language_model.norm.weight"] = TensorHeader((2,), "BF16")
    return expected, raw, markers


def test_text_encoder_closure_dequantizes_renames_and_excludes_unused() -> None:
    expected, raw, markers = _text_encoder()
    closure = mapping.text_encoder_closure(expected, raw, markers)
    assert closure.quantized_weights == 254
    assert closure.marker_formats == ("int8_tensorwise",)
    assert closure.convrot_group_sizes == (4,)
    assert closure.unused_parameters == tuple(sorted(mapping.TEXT_ENCODER_UNUSED_PARAMETERS))
    assert closure.loaded_parameters == 748
    assert closure.expected_parameters == 750


def test_text_encoder_closure_rejects_defects() -> None:
    expected, raw, markers = _text_encoder()
    first = "model.layers.0.mlp.down_proj"
    with pytest.raises(Qwen21PackageError) as count:
        mapping.text_encoder_closure(
            expected, {**raw, "model.visual.extra": raw["lm_head.weight"]}, markers
        )
    assert count.value.code == "tensor_count_mismatch"
    wrong_scale = {**raw, f"{first}.weight_scale": TensorHeader((4, 1), "BF16")}
    with pytest.raises(Qwen21PackageError, match="side tensors"):
        mapping.text_encoder_closure(expected, wrong_scale, markers)
    uneven = {**raw, f"{first}.weight": TensorHeader((4, 6), "I8")}
    with pytest.raises(Qwen21PackageError, match="ConvRot group"):
        mapping.text_encoder_closure(expected, uneven, markers)
    wrong_dtype = {**raw, "model.visual.blocks.0.weight": TensorHeader((2,), "F16")}
    with pytest.raises(Qwen21PackageError) as dtype:
        mapping.text_encoder_closure(expected, wrong_dtype, markers)
    assert dtype.value.code == "unsupported_dtype"
    bad_marker = {**markers, f"{first}.comfy_quant": b'{"format":"float8"}'}
    with pytest.raises(Qwen21PackageError) as marker:
        mapping.text_encoder_closure(expected, raw, bad_marker)
    assert marker.value.code == "unsupported_quantization"
    shape = {**expected, "model.visual.blocks.3.weight": TensorHeader((5,), "BF16")}
    with pytest.raises(Qwen21PackageError) as coverage:
        mapping.text_encoder_closure(shape, raw, markers)
    assert coverage.value.code == "tensor_contract_mismatch"


@pytest.mark.parametrize(
    ("raw_name", "mapped"),
    (
        (
            "model.layers.3.self_attn.q_proj.weight",
            "model.language_model.layers.3.self_attn.q_proj.weight",
        ),
        ("model.embed_tokens.weight", "model.language_model.embed_tokens.weight"),
        ("model.norm.weight", "model.language_model.norm.weight"),
        ("model.visual.patch_embed.proj.weight", "model.visual.patch_embed.proj.weight"),
        ("lm_head.weight", "lm_head.weight"),
    ),
)
def test_text_encoder_name_rules(raw_name: str, mapped: str) -> None:
    assert mapping.map_text_encoder_name(raw_name) == mapped


def test_unknown_text_encoder_names_fail() -> None:
    with pytest.raises(Qwen21PackageError) as caught:
        mapping.map_text_encoder_name("encoder.unknown.weight")
    assert caught.value.code == "unsupported_tensor_name"


@pytest.mark.parametrize(
    "payload",
    (
        b"",
        b"x" * 1_025,
        b"not json",
        b"[]",
        b'{"format":"int8_tensorwise","convrot":false}',
        b'{"format":"int8_tensorwise","convrot":true,"convrot_groupsize":100}',
        b'{"format":"int8_tensorwise","convrot":true,"convrot_groupsize":1}',
        b'{"format":"float8_e4m3fn","convrot":true}',
    ),
)
def test_unimplemented_quant_markers_fail(payload: bytes) -> None:
    with pytest.raises(Qwen21PackageError) as caught:
        mapping.parse_comfy_marker(payload)
    assert caught.value.code == "unsupported_quantization"


def test_default_convrot_group_size_is_accepted() -> None:
    marker = mapping.parse_comfy_marker(b'{"format":"int8_tensorwise","convrot":true}')
    assert (marker.quant_format, marker.convrot, marker.group_size) == (
        "int8_tensorwise",
        True,
        256,
    )


def test_vae_closure_requires_exact_official_headers() -> None:
    expected = {f"v{index}": TensorHeader((2, 3), "F32") for index in range(238)}
    closure = mapping.vae_closure(expected, dict(expected))
    assert (closure.expected_parameters, closure.file_tensors) == (238, 238)
    with pytest.raises(Qwen21PackageError) as count:
        mapping.vae_closure(expected, dict(list(expected.items())[:10]))
    assert count.value.code == "tensor_count_mismatch"
    bf16 = {**expected, "v0": TensorHeader((2, 3), "BF16")}
    with pytest.raises(Qwen21PackageError) as dtype:
        mapping.vae_closure(expected, bf16)
    assert dtype.value.code == "unsupported_dtype"


def test_closure_evidence_serializes_every_component() -> None:
    expected, raw = _transformer()
    text_expected, text_raw, markers = _text_encoder()
    vae = {f"v{index}": TensorHeader((1,), "F32") for index in range(238)}
    evidence = mapping.Qwen21ClosureEvidence(
        mapping.transformer_closure(expected, raw, _remap),
        mapping.text_encoder_closure(text_expected, text_raw, markers),
        mapping.vae_closure(vae, vae),
    )
    payload = evidence.as_dict()
    assert payload["transformer"]["keymap"] == mapping.QWEN21_GGUF_KEYMAP  # type: ignore[index]
    assert payload["text_encoder"]["quantized_weights"] == 254  # type: ignore[index]
    assert payload["vae"] == {"expected_parameters": 238, "file_tensors": 238}


def test_closure_binder_uses_the_pinned_classes_and_key_map(
    project_tmp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bind the pure rules through test doubles of the pinned meta-device classes."""

    from contextlib import nullcontext
    from types import SimpleNamespace

    transformer_expected, transformer_raw = _transformer()
    text_expected, text_raw, markers = _text_encoder()
    vae = {f"v{index}": TensorHeader((1,), "F32") for index in range(238)}

    def model(shapes: dict[str, tuple[int, ...]]) -> Any:
        return SimpleNamespace(
            state_dict=lambda: {
                name: SimpleNamespace(shape=shape) for name, shape in shapes.items()
            }
        )

    def factory(shapes: dict[str, tuple[int, ...]]) -> Any:
        return SimpleNamespace(load_config=lambda _path: {}, from_config=lambda _cfg: model(shapes))

    keymap = type(mapping.QWEN21_GGUF_KEYMAP, (), {})
    modules = {
        "accelerate": SimpleNamespace(init_empty_weights=nullcontext),
        "diffusers": SimpleNamespace(
            QwenImage21Transformer2DModel=factory(transformer_expected),
            AutoencoderKLQwenImage21=factory({name: h.shape for name, h in vae.items()}),
        ),
        "transformers": SimpleNamespace(
            AutoConfig=SimpleNamespace(from_pretrained=lambda _path, **_kw: object()),
            Qwen3VLForConditionalGeneration=lambda _config: model(
                {name: h.shape for name, h in text_expected.items()}
            ),
        ),
        "weellm.io.ggufs.keymaps": SimpleNamespace(
            build_remap_fn=lambda names, architecture: (_remap, keymap)
        ),
        "gguf": SimpleNamespace(),
    }
    monkeypatch.setattr(mapping, "importlib", SimpleNamespace(import_module=modules.__getitem__))
    monkeypatch.setattr(mapping, "_gguf_architecture", lambda _gguf, _path: "qwen_image")
    monkeypatch.setattr(mapping, "read_gguf_header", lambda _path: transformer_raw)
    headers = {"text": text_raw, "vae": vae}
    monkeypatch.setattr(mapping, "read_safetensors_header", lambda path: headers[path.name])
    monkeypatch.setattr(
        mapping, "read_safetensors_small_tensors", lambda _path, _names, max_bytes: markers
    )
    root = project_tmp
    evidence = mapping.prove_qwen21_closure(root, root / "t.gguf", root / "text", root / "vae")
    assert evidence.transformer.split_tensors == 1
    assert evidence.text_encoder.quantized_weights == 254
    assert evidence.vae.file_tensors == 238

    other = type("OtherKeyMap", (), {})
    modules["weellm.io.ggufs.keymaps"] = SimpleNamespace(
        build_remap_fn=lambda names, architecture: (_remap, other)
    )
    with pytest.raises(Qwen21PackageError) as caught:
        mapping.prove_qwen21_closure(root, root / "t.gguf", root / "text", root / "vae")
    assert caught.value.code == "unsupported_runtime"

    def missing(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(mapping, "importlib", SimpleNamespace(import_module=missing))
    with pytest.raises(Qwen21PackageError) as unavailable:
        mapping.prove_qwen21_closure(root, root / "t.gguf", root / "text", root / "vae")
    assert unavailable.value.code == "setup_required"

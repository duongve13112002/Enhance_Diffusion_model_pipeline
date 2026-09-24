"""CPU-only metadata contracts for the pinned Qwen-Image-2.1 package."""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from image_correction import qwen21_component_mapping as mapping
from image_correction.qwen21_artifacts import Qwen21PackageError, TensorHeader


def _synthetic_headers() -> dict[str, dict[str, TensorHeader]]:
    official_transformer = {
        f"transformer_blocks.{index}.weight": TensorHeader((4, 4), "BF16") for index in range(297)
    }
    community_transformer = {
        name: TensorHeader(
            header.shape,
            "Q4_K" if index < 165 else "Q6_K" if index < 229 else "BF16",
        )
        for index, (name, header) in enumerate(official_transformer.items())
    }
    official_text_encoder: dict[str, TensorHeader] = {}
    community_text_encoder: dict[str, TensorHeader] = {}
    for index in range(750):
        raw = (
            f"model.layers.{index}.projection.weight"
            if index < 254
            else f"model.visual.part_{index}.weight"
        )
        official_text_encoder[mapping.map_text_encoder_name(raw)] = TensorHeader((4, 4), "BF16")
        community_text_encoder[raw] = TensorHeader((4, 4), "I8" if index < 254 else "BF16")
        if index < 254:
            prefix = raw.removesuffix(".weight")
            community_text_encoder[f"{prefix}.weight_scale"] = TensorHeader((4, 1), "F32")
            community_text_encoder[f"{prefix}.comfy_quant"] = TensorHeader((72,), "U8")
    official_vae: dict[str, TensorHeader] = {}
    community_vae: dict[str, TensorHeader] = {}
    for index in range(238):
        raw = f"encoder.downsamples.{index}.downsamples.0.residual.2.weight"
        shape = (4, 4, 1, 3, 3) if index < 76 else (4, 4, 3, 3)
        community_vae[raw] = TensorHeader(shape, "BF16")
        official_vae[mapping.map_vae_name(raw)] = TensorHeader((4, 4, 3, 3), "F32")
    return {
        "official_transformer": official_transformer,
        "community_transformer": community_transformer,
        "official_text_encoder": official_text_encoder,
        "community_text_encoder": community_text_encoder,
        "official_vae": official_vae,
        "community_vae": community_vae,
    }


def _pin_synthetic(
    monkeypatch: pytest.MonkeyPatch, headers: Mapping[str, Mapping[str, TensorHeader]]
) -> None:
    monkeypatch.setattr(
        mapping,
        "_APPROVED_HEADER_SHA256",
        {name: mapping.header_fingerprint(component) for name, component in headers.items()},
    )


def test_structural_mapping_is_complete_but_not_loader_qualified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = _synthetic_headers()
    _pin_synthetic(monkeypatch, headers)
    result = mapping.assess_pinned_component_headers(**headers)
    assert result.transformer_tensors == 297
    assert result.transformer_quantized_tensors == 229
    assert result.text_encoder_tensors == 750
    assert result.text_encoder_convrot_markers == 254
    assert result.vae_tensors == 238
    assert result.vae_temporal_squeezes == 76
    assert result.vae_dtype_downgrades == 238
    assert result.loader_compatible is False
    with pytest.raises(Qwen21PackageError) as error:
        result.require_loader_compatibility()
    assert error.value.code == "unsupported_quantization"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("model.norm.weight", "model.language_model.norm.weight"),
        ("model.embed_tokens.weight", "model.language_model.embed_tokens.weight"),
        (
            "model.layers.0.mlp.down_proj.weight",
            "model.language_model.layers.0.mlp.down_proj.weight",
        ),
        ("decoder.conv1.weight", "decoder.conv_in.weight"),
        ("encoder.middle.1.to_qkv.weight", "encoder.mid_block.attentions.0.to_qkv.weight"),
        (
            "decoder.upsamples.3.upsamples.3.resample.1.weight",
            "decoder.up_blocks.3.upsampler.resample.1.weight",
        ),
        (
            "encoder.downsamples.2.downsamples.2.time_conv.weight",
            "encoder.down_blocks.2.downsampler.time_conv.weight",
        ),
        ("decoder.middle.2.residual.6.weight", "decoder.mid_block.resnets.1.conv2.weight"),
    ],
)
def test_component_name_rules(raw: str, expected: str) -> None:
    if raw.startswith("model."):
        assert mapping.map_text_encoder_name(raw) == expected
    else:
        assert mapping.map_vae_name(raw) == expected


@pytest.mark.parametrize("raw", ["model.unknown.weight", "encoder.unknown.weight"])
def test_unknown_component_names_fail(raw: str) -> None:
    with pytest.raises(Qwen21PackageError, match="Unknown"):
        if raw.startswith("model."):
            mapping.map_text_encoder_name(raw)
        else:
            mapping.map_vae_name(raw)


def test_pinned_header_identity_rejects_modified_contract() -> None:
    headers = _synthetic_headers()
    with pytest.raises(Qwen21PackageError) as error:
        mapping.assess_pinned_component_headers(**headers)
    assert error.value.code == "header_identity_mismatch"


def test_missing_tensor_and_wrong_shape_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = _synthetic_headers()
    headers["community_transformer"].pop("transformer_blocks.0.weight")
    with pytest.raises(Qwen21PackageError) as error:
        mapping.assess_pinned_component_headers(**headers)
    assert error.value.code == "tensor_count_mismatch"

    headers = _synthetic_headers()
    headers["community_transformer"]["transformer_blocks.0.weight"] = TensorHeader((4, 5), "Q4_K")
    _pin_synthetic(monkeypatch, headers)
    with pytest.raises(Qwen21PackageError) as error:
        mapping.assess_pinned_component_headers(**headers)
    assert error.value.code == "tensor_contract_mismatch"


def test_unknown_quant_and_invalid_side_tensors_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = _synthetic_headers()
    headers["community_transformer"]["transformer_blocks.0.weight"] = TensorHeader(
        (4, 4), "UNKNOWN"
    )
    _pin_synthetic(monkeypatch, headers)
    with pytest.raises(Qwen21PackageError) as error:
        mapping.assess_pinned_component_headers(**headers)
    assert error.value.code == "unsupported_quantization"

    headers = _synthetic_headers()
    headers["community_text_encoder"]["model.layers.0.projection.weight_scale"] = TensorHeader(
        (1, 4), "F32"
    )
    _pin_synthetic(monkeypatch, headers)
    with pytest.raises(Qwen21PackageError) as error:
        mapping.assess_pinned_component_headers(**headers)
    assert error.value.code == "unsupported_quantization"


def test_vae_temporal_kernel_mismatch_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = _synthetic_headers()
    first = "encoder.downsamples.0.downsamples.0.residual.2.weight"
    headers["community_vae"][first] = TensorHeader((4, 4, 3, 3, 3), "BF16")
    _pin_synthetic(monkeypatch, headers)
    with pytest.raises(Qwen21PackageError) as error:
        mapping.assess_pinned_component_headers(**headers)
    assert error.value.code == "tensor_contract_mismatch"

"""Header-only mapping evidence for the pinned Qwen-Image-2.1 component set.

This module never reads tensor payloads or qualifies a runtime loader.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

from .qwen21_artifacts import Qwen21PackageError, TensorHeader

# Counts and quantization types are bound to the approved package revisions.
_TRANSFORMER_COUNT = 297
_TEXT_ENCODER_COUNT = 750
_VAE_COUNT = 238
_QUANTIZED_TEXT_COUNT = 254
_GGUF_TYPES = frozenset({"Q4_K", "Q6_K", "BF16"})
_APPROVED_HEADER_SHA256 = {
    "official_transformer": "b4c294802d92e08eea7208c119b0d4fc9deb5ba59d1bdaeb729fe134875cc9cf",
    "community_transformer": "783396acf13211f63867d833877d3d751d04d9e65608beced1949d38bbdf8c6d",
    "official_text_encoder": "f7ce4413dcc5bfa24c95090b6a26afcc1bc38458bc60f32b274788afd0f6de84",
    "community_text_encoder": "9fc56b372c2ded16f32e433b00fc2324054036b4a9d53f9cf75bebbd0b7b5560",
    "official_vae": "e015c55cca5182b1e995bd6d74d0910391967eebe626f087b24981f3f89a6429",
    "community_vae": "520a02e46603f9561675af99ff24d47132564b520f5ba9dbc744525fc0ff4d07",
}


@dataclass(frozen=True, slots=True)
class ComponentMappingEvidence:
    """Structural closure only; numerical loading and inference remain untested."""

    transformer_tensors: int
    transformer_quantized_tensors: int
    text_encoder_tensors: int
    text_encoder_convrot_markers: int
    vae_tensors: int
    vae_temporal_squeezes: int
    vae_dtype_downgrades: int

    @property
    def loader_compatible(self) -> bool:
        """ConvRot payload conversion and the actual loader have not been qualified."""

        return False

    def require_loader_compatibility(self) -> None:
        """Reject runtime admission until real payload conversion is implemented."""

        raise Qwen21PackageError(
            "unsupported_quantization",
            "Qwen-Image-2.1 ConvRot text weights lack a qualified WeeLLM loader.",
        )


def header_fingerprint(headers: Mapping[str, TensorHeader]) -> str:
    """Bind mapped header inputs to immutable pinned remote-header observations."""

    entries = sorted((name, list(item.shape), item.dtype) for name, item in headers.items())
    encoded = json.dumps(entries, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def map_text_encoder_name(raw_name: str) -> str:
    """Reverse the ComfyUI Qwen3-VL naming used by the selected encoder."""

    for source, target in (
        ("model.layers.", "model.language_model.layers."),
        ("model.embed_tokens.", "model.language_model.embed_tokens."),
        ("model.norm.", "model.language_model.norm."),
    ):
        if raw_name.startswith(source):
            return target + raw_name[len(source) :]
    if raw_name.startswith(("model.visual.", "lm_head.")):
        return raw_name
    raise Qwen21PackageError("unsupported_tensor_name", f"Unknown text tensor: {raw_name}")


def map_vae_name(raw_name: str) -> str:
    """Map the selected ComfyUI Wan-style VAE module structure to Diffusers."""

    name = raw_name
    for source, target in (
        ("conv1.", "quant_conv."),
        ("conv2.", "post_quant_conv."),
        ("encoder.conv1.", "encoder.conv_in."),
        ("decoder.conv1.", "decoder.conv_in."),
        ("encoder.head.0.", "encoder.norm_out."),
        ("decoder.head.0.", "decoder.norm_out."),
        ("encoder.head.2.", "encoder.conv_out."),
        ("decoder.head.2.", "decoder.conv_out."),
    ):
        if name.startswith(source):
            return target + name[len(source) :]

    name = re.sub(
        r"^(encoder|decoder)\.middle\.(0|2)\.",
        lambda match: f"{match[1]}.mid_block.resnets.{int(match[2]) // 2}.",
        name,
    )
    name = re.sub(
        r"^(encoder|decoder)\.middle\.1\.",
        r"\1.mid_block.attentions.0.",
        name,
    )
    name = re.sub(
        r"^encoder\.downsamples\.(\d+)\.downsamples\.2\.",
        r"encoder.down_blocks.\1.downsampler.",
        name,
    )
    name = re.sub(
        r"^encoder\.downsamples\.(\d+)\.downsamples\.([01])\.",
        r"encoder.down_blocks.\1.resnets.\2.",
        name,
    )
    name = re.sub(
        r"^decoder\.upsamples\.(\d+)\.upsamples\.3\.",
        r"decoder.up_blocks.\1.upsampler.",
        name,
    )
    name = re.sub(
        r"^decoder\.upsamples\.(\d+)\.upsamples\.([012])\.",
        r"decoder.up_blocks.\1.resnets.\2.",
        name,
    )
    for source, target in (
        (".residual.0.", ".norm1."),
        (".residual.2.", ".conv1."),
        (".residual.3.", ".norm2."),
        (".residual.6.", ".conv2."),
        (".shortcut.", ".conv_shortcut."),
    ):
        name = name.replace(source, target)
    if name == raw_name or not name.startswith(("encoder.", "decoder.")):
        raise Qwen21PackageError("unsupported_tensor_name", f"Unknown VAE tensor: {raw_name}")
    return name


def _require_same_structure(
    component: str,
    expected: Mapping[str, TensorHeader],
    observed: Mapping[str, TensorHeader],
) -> None:
    missing = expected.keys() - observed.keys()
    extra = observed.keys() - expected.keys()
    mismatched = {
        name
        for name in expected.keys() & observed.keys()
        if expected[name].shape != observed[name].shape
    }
    if missing or extra or mismatched:
        raise Qwen21PackageError(
            "tensor_contract_mismatch",
            f"{component} mapping has {len(missing)} missing, {len(extra)} extra, "
            f"and {len(mismatched)} shape-mismatched tensors.",
        )


def assess_pinned_component_headers(
    *,
    official_transformer: Mapping[str, TensorHeader],
    community_transformer: Mapping[str, TensorHeader],
    official_text_encoder: Mapping[str, TensorHeader],
    community_text_encoder: Mapping[str, TensorHeader],
    official_vae: Mapping[str, TensorHeader],
    community_vae: Mapping[str, TensorHeader],
) -> ComponentMappingEvidence:
    """Check the exact pinned header structure; do not certify weight loading."""

    counts = (
        ("transformer", len(official_transformer), len(community_transformer), _TRANSFORMER_COUNT),
        ("text encoder", len(official_text_encoder), _TEXT_ENCODER_COUNT),
        ("VAE", len(official_vae), len(community_vae), _VAE_COUNT),
    )
    for row in counts:
        if any(count != row[-1] for count in row[1:-1]):
            raise Qwen21PackageError(
                "tensor_count_mismatch", f"{row[0]} tensor count differs from the approved package."
            )
    supplied = {
        "official_transformer": official_transformer,
        "community_transformer": community_transformer,
        "official_text_encoder": official_text_encoder,
        "community_text_encoder": community_text_encoder,
        "official_vae": official_vae,
        "community_vae": community_vae,
    }
    for component, headers in supplied.items():
        if header_fingerprint(headers) != _APPROVED_HEADER_SHA256[component]:
            raise Qwen21PackageError(
                "header_identity_mismatch", f"{component} header differs from the pinned source."
            )
    if any(item.dtype != "BF16" for item in official_transformer.values()):
        raise Qwen21PackageError(
            "unsupported_dtype", "Official transformer dtype differs from BF16."
        )
    if any(item.dtype != "BF16" for item in official_text_encoder.values()):
        raise Qwen21PackageError(
            "unsupported_dtype", "Official text encoder dtype differs from BF16."
        )
    if any(item.dtype != "F32" for item in official_vae.values()):
        raise Qwen21PackageError("unsupported_dtype", "Official VAE dtype differs from F32.")
    if any(item.dtype not in _GGUF_TYPES for item in community_transformer.values()):
        raise Qwen21PackageError(
            "unsupported_quantization", "Transformer GGUF has an unknown tensor type."
        )
    _require_same_structure("transformer", official_transformer, community_transformer)
    gguf_types = dict.fromkeys(_GGUF_TYPES, 0)
    for item in community_transformer.values():
        gguf_types[item.dtype] += 1
    if gguf_types != {"Q4_K": 165, "Q6_K": 64, "BF16": 68}:
        raise Qwen21PackageError(
            "unsupported_quantization", "GGUF type counts differ from the approved header."
        )

    base = {
        name: header
        for name, header in community_text_encoder.items()
        if not name.endswith((".weight_scale", ".comfy_quant"))
    }
    scales = {
        name.removesuffix(".weight_scale"): header
        for name, header in community_text_encoder.items()
        if name.endswith(".weight_scale")
    }
    markers = {
        name.removesuffix(".comfy_quant"): header
        for name, header in community_text_encoder.items()
        if name.endswith(".comfy_quant")
    }
    if (
        len(base) != _TEXT_ENCODER_COUNT
        or len(scales) != _QUANTIZED_TEXT_COUNT
        or len(markers) != _QUANTIZED_TEXT_COUNT
    ):
        raise Qwen21PackageError(
            "tensor_count_mismatch", "Text quantization side-tensor count is invalid."
        )
    normalized_text: dict[str, TensorHeader] = {}
    for raw_name, header in base.items():
        target = map_text_encoder_name(raw_name)
        if target in normalized_text:
            raise Qwen21PackageError("duplicate_tensor", f"Text mapping collides at {target}.")
        if header.dtype == "I8":
            scale = scales.get(raw_name.removesuffix(".weight"))
            marker = markers.get(raw_name.removesuffix(".weight"))
            if (
                not raw_name.endswith(".weight")
                or scale is None
                or marker is None
                or scale.dtype != "F32"
                or scale.shape != (header.shape[0], 1)
                or marker.dtype != "U8"
                or len(marker.shape) != 1
            ):
                raise Qwen21PackageError(
                    "unsupported_quantization", f"Invalid int8 side tensors for {raw_name}."
                )
        elif header.dtype != "BF16":
            raise Qwen21PackageError(
                "unsupported_quantization", f"Unknown text dtype for {raw_name}."
            )
        normalized_text[target] = header
    i8_names = {
        name.removesuffix(".weight") for name, header in base.items() if header.dtype == "I8"
    }
    if (
        i8_names != scales.keys()
        or i8_names != markers.keys()
        or len(i8_names) != _QUANTIZED_TEXT_COUNT
    ):
        raise Qwen21PackageError(
            "unsupported_quantization", "Int8 side tensors do not match the quantized weights."
        )
    _require_same_structure("text encoder", official_text_encoder, normalized_text)

    normalized_vae: dict[str, TensorHeader] = {}
    squeezed = 0
    for raw_name, header in community_vae.items():
        target = map_vae_name(raw_name)
        if target in normalized_vae:
            raise Qwen21PackageError("duplicate_tensor", f"VAE mapping collides at {target}.")
        shape = header.shape
        if len(shape) == 5 and shape[2] == 1 and len(official_vae.get(target, header).shape) == 4:
            shape = shape[:2] + shape[3:]
            squeezed += 1
        if header.dtype != "BF16":
            raise Qwen21PackageError(
                "unsupported_dtype", f"Community VAE dtype is not BF16: {raw_name}."
            )
        normalized_vae[target] = TensorHeader(shape, header.dtype)
    _require_same_structure("VAE", official_vae, normalized_vae)
    if squeezed != 76:
        raise Qwen21PackageError(
            "tensor_contract_mismatch",
            "VAE temporal-kernel normalization count differs from the approved header.",
        )
    return ComponentMappingEvidence(
        transformer_tensors=len(community_transformer),
        transformer_quantized_tensors=sum(
            item.dtype != "BF16" for item in community_transformer.values()
        ),
        text_encoder_tensors=len(base),
        text_encoder_convrot_markers=len(markers),
        vae_tensors=len(community_vae),
        vae_temporal_squeezes=squeezed,
        vae_dtype_downgrades=len(community_vae),
    )

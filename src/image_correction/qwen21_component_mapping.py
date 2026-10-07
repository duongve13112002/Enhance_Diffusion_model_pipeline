"""Exact key, shape and dtype closure of the pinned Qwen-Image-2.1 components.

The proof reads only file headers and the small ComfyUI quantization markers, and
compares them with the parameter names and shapes of the pinned Diffusers and
Transformers classes instantiated on the meta device. It never reads weight
payloads. The pure ``*_closure`` functions carry the rules; ``prove_qwen21_closure``
binds them to the real pinned classes and to the pinned WeeLLM GGUF key map.
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .qwen21_artifacts import (
    Qwen21PackageError,
    TensorHeader,
    read_gguf_header,
    read_safetensors_header,
    read_safetensors_small_tensors,
)

# Artifact-bound counts and types of the approved component revisions (N033).
TRANSFORMER_RAW_TENSOR_COUNT = 297
TRANSFORMER_GGUF_TYPE_COUNTS = {"Q4_K": 165, "Q6_K": 64, "BF16": 68}
TEXT_ENCODER_BASE_TENSOR_COUNT = 750
TEXT_ENCODER_QUANTIZED_COUNT = 254
VAE_TENSOR_COUNT = 238
# The reviewed WeeLLM GGUF key map for the Qwen-Image-2.1 transformer (artifact-bound).
QWEN21_GGUF_KEYMAP = "QwenImage21KeyMap"
# Parameters present in the pinned text-encoder class but never read by the pinned
# pipeline. ``QwenImage21Pipeline`` reads ``hidden_states[-1]`` before the final
# RMSNorm (it hooks that norm to return its input) and never reads logits, so the
# pinned WeeLLM streamer excludes both and the adapter replaces ``lm_head`` with a
# zero-width discarded projection (``qwen21_editor``). Artifact-bound.
TEXT_ENCODER_UNUSED_PARAMETERS = frozenset({"lm_head.weight", "model.language_model.norm.weight"})
# Accepted ComfyUI quantization marker: symmetric int8 per-row scale with a
# ConvRot Hadamard rotation that the pinned WeeLLM dequantizer implements.
_ACCEPTED_MARKER_FORMAT = "int8_tensorwise"
_MAX_MARKER_BYTES = 1_024
_TEXT_ENCODER_BASE_DTYPES = frozenset({"BF16", "I8"})


@dataclass(frozen=True, slots=True)
class ComfyQuantMarker:
    """One parsed ``*.comfy_quant`` marker of the selected text encoder."""

    quant_format: str
    convrot: bool
    group_size: int


@dataclass(frozen=True, slots=True)
class TransformerClosure:
    expected_parameters: int
    raw_tensors: int
    split_tensors: int
    type_counts: dict[str, int]


@dataclass(frozen=True, slots=True)
class TextEncoderClosure:
    expected_parameters: int
    loaded_parameters: int
    unused_parameters: tuple[str, ...]
    quantized_weights: int
    marker_formats: tuple[str, ...]
    convrot_group_sizes: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class VaeClosure:
    expected_parameters: int
    file_tensors: int


@dataclass(frozen=True, slots=True)
class Qwen21ClosureEvidence:
    """Complete metadata closure; numerical quality is qualified separately."""

    transformer: TransformerClosure
    text_encoder: TextEncoderClosure
    vae: VaeClosure

    def as_dict(self) -> dict[str, object]:
        return {
            "transformer": {
                "expected_parameters": self.transformer.expected_parameters,
                "raw_tensors": self.transformer.raw_tensors,
                "split_tensors": self.transformer.split_tensors,
                "type_counts": dict(sorted(self.transformer.type_counts.items())),
                "keymap": QWEN21_GGUF_KEYMAP,
            },
            "text_encoder": {
                "expected_parameters": self.text_encoder.expected_parameters,
                "loaded_parameters": self.text_encoder.loaded_parameters,
                "unused_parameters": list(self.text_encoder.unused_parameters),
                "quantized_weights": self.text_encoder.quantized_weights,
                "marker_formats": list(self.text_encoder.marker_formats),
                "convrot_group_sizes": list(self.text_encoder.convrot_group_sizes),
            },
            "vae": {
                "expected_parameters": self.vae.expected_parameters,
                "file_tensors": self.vae.file_tensors,
            },
        }


def map_text_encoder_name(raw_name: str) -> str:
    """Reverse the ComfyUI Qwen3-VL naming, exactly as the pinned WeeLLM streamer does."""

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


def parse_comfy_marker(payload: bytes) -> ComfyQuantMarker:
    """Parse one bounded marker and accept only the implemented int8 ConvRot form."""

    if not 0 < len(payload) <= _MAX_MARKER_BYTES:
        raise Qwen21PackageError("unsupported_quantization", "Quantization marker size invalid.")
    try:
        raw = loads_bounded(payload.decode("utf-8"), max_depth=MAX_STORED_JSON_DEPTH)
    except (UnicodeError, ValueError):
        raise Qwen21PackageError(
            "unsupported_quantization", "Quantization marker is not JSON."
        ) from None
    if not isinstance(raw, dict):
        raise Qwen21PackageError("unsupported_quantization", "Quantization marker is invalid.")
    quant_format = raw.get("format")
    convrot = raw.get("convrot", False)
    group_size = raw.get("convrot_groupsize", 256)
    if (
        quant_format != _ACCEPTED_MARKER_FORMAT
        or convrot is not True
        or type(group_size) is not int
        or group_size < 4
        or 4 ** round(math.log(group_size, 4)) != group_size
    ):
        raise Qwen21PackageError(
            "unsupported_quantization",
            "Quantization marker is not the implemented int8 ConvRot form.",
        )
    return ComfyQuantMarker(quant_format, True, group_size)


def transformer_closure(
    expected: Mapping[str, tuple[int, ...]],
    raw: Mapping[str, TensorHeader],
    remap: Callable[[str], Sequence[tuple[str, tuple[int, int] | None]]],
) -> TransformerClosure:
    """Require every expected parameter exactly once and every raw tensor consumed."""

    if len(raw) != TRANSFORMER_RAW_TENSOR_COUNT:
        raise Qwen21PackageError("tensor_count_mismatch", "Transformer tensor count differs.")
    type_counts: dict[str, int] = {}
    for header in raw.values():
        type_counts[header.dtype] = type_counts.get(header.dtype, 0) + 1
    if type_counts != TRANSFORMER_GGUF_TYPE_COUNTS:
        raise Qwen21PackageError(
            "unsupported_quantization", "Transformer GGUF tensor types differ from the pin."
        )
    mapped: dict[str, tuple[int, ...]] = {}
    split_tensors = 0
    for name, header in raw.items():
        targets = tuple(remap(name))
        if not targets:
            raise Qwen21PackageError("tensor_contract_mismatch", f"Unmapped tensor {name}.")
        totals = {info[1] for _, info in targets if info is not None}
        if len(targets) > 1:
            split_tensors += 1
            indexes = sorted(info[0] for _, info in targets if info is not None)
            if len(totals) != 1 or indexes != list(range(len(targets))):
                raise Qwen21PackageError("tensor_contract_mismatch", f"Incomplete split of {name}.")
        for target, info in targets:
            shape = list(header.shape)
            if info is not None:
                index, total = info
                if not shape or total < 2 or not 0 <= index < total or shape[0] % total:
                    raise Qwen21PackageError(
                        "tensor_contract_mismatch", f"Invalid split of {name}."
                    )
                shape[0] //= total
            if target in mapped:
                raise Qwen21PackageError(
                    "duplicate_tensor", f"Transformer mapping collides at {target}."
                )
            mapped[target] = tuple(shape)
    _require_exact_shapes("transformer", expected, mapped)
    return TransformerClosure(
        expected_parameters=len(expected),
        raw_tensors=len(raw),
        split_tensors=split_tensors,
        type_counts=type_counts,
    )


def text_encoder_closure(
    expected: Mapping[str, TensorHeader],
    raw: Mapping[str, TensorHeader],
    markers: Mapping[str, bytes],
) -> TextEncoderClosure:
    """Prove that dequantized, renamed file tensors cover every used parameter.

    ``expected`` maps the pinned class's parameter names to BF16 shapes.
    ``markers`` maps each ``*.comfy_quant`` tensor name to its raw bytes.
    """

    base = {
        name: header
        for name, header in raw.items()
        if not name.endswith((".weight_scale", ".comfy_quant"))
    }
    scales = {
        name.removesuffix(".weight_scale"): header
        for name, header in raw.items()
        if name.endswith(".weight_scale")
    }
    marker_headers = {
        name.removesuffix(".comfy_quant"): header
        for name, header in raw.items()
        if name.endswith(".comfy_quant")
    }
    if (
        len(base) != TEXT_ENCODER_BASE_TENSOR_COUNT
        or len(scales) != TEXT_ENCODER_QUANTIZED_COUNT
        or len(marker_headers) != TEXT_ENCODER_QUANTIZED_COUNT
        or set(markers) != {f"{prefix}.comfy_quant" for prefix in marker_headers}
    ):
        raise Qwen21PackageError("tensor_count_mismatch", "Text encoder tensor counts differ.")
    formats: set[str] = set()
    group_sizes: set[int] = set()
    loaded: dict[str, TensorHeader] = {}
    quantized = 0
    for raw_name, header in base.items():
        if header.dtype not in _TEXT_ENCODER_BASE_DTYPES:
            raise Qwen21PackageError("unsupported_dtype", f"Unknown text dtype for {raw_name}.")
        target = map_text_encoder_name(raw_name)
        if target in loaded:
            raise Qwen21PackageError("duplicate_tensor", f"Text mapping collides at {target}.")
        prefix = raw_name.removesuffix(".weight")
        if header.dtype == "I8":
            scale = scales.get(prefix)
            marker_header = marker_headers.get(prefix)
            if (
                not raw_name.endswith(".weight")
                or len(header.shape) != 2
                or scale is None
                or marker_header is None
                or scale.dtype != "F32"
                or scale.shape not in {(header.shape[0], 1), (header.shape[0],)}
                or marker_header.dtype != "U8"
                or len(marker_header.shape) != 1
            ):
                raise Qwen21PackageError(
                    "unsupported_quantization", f"Invalid int8 side tensors for {raw_name}."
                )
            marker = parse_comfy_marker(markers[f"{prefix}.comfy_quant"])
            if header.shape[1] % marker.group_size:
                raise Qwen21PackageError(
                    "unsupported_quantization",
                    f"ConvRot group does not divide the input width of {raw_name}.",
                )
            formats.add(marker.quant_format)
            group_sizes.add(marker.group_size)
            quantized += 1
        elif prefix in scales or prefix in marker_headers:
            raise Qwen21PackageError(
                "unsupported_quantization", f"Unquantized {raw_name} has quantization metadata."
            )
        # The pinned streamer materializes every loaded tensor in BF16.
        loaded[target] = TensorHeader(header.shape, "BF16")
    if quantized != TEXT_ENCODER_QUANTIZED_COUNT:
        raise Qwen21PackageError(
            "unsupported_quantization", "Quantized weight count differs from the pin."
        )
    unused = tuple(sorted(TEXT_ENCODER_UNUSED_PARAMETERS & loaded.keys()))
    required = {
        name: header
        for name, header in expected.items()
        if name not in TEXT_ENCODER_UNUSED_PARAMETERS
    }
    used = {name: header for name, header in loaded.items() if name not in unused}
    _require_exact_headers("text encoder", required, used)
    return TextEncoderClosure(
        expected_parameters=len(expected),
        loaded_parameters=len(used),
        unused_parameters=unused,
        quantized_weights=quantized,
        marker_formats=tuple(sorted(formats)),
        convrot_group_sizes=tuple(sorted(group_sizes)),
    )


def vae_closure(
    expected: Mapping[str, TensorHeader], raw: Mapping[str, TensorHeader]
) -> VaeClosure:
    """Require the official F32 VAE file to match the pinned class exactly."""

    if len(raw) != VAE_TENSOR_COUNT:
        raise Qwen21PackageError("tensor_count_mismatch", "VAE tensor count differs.")
    _require_exact_headers("VAE", expected, raw)
    return VaeClosure(expected_parameters=len(expected), file_tensors=len(raw))


def prove_qwen21_closure(
    official_directory: Path,
    transformer_gguf: Path,
    text_encoder_file: Path,
    vae_file: Path,
) -> Qwen21ClosureEvidence:
    """Bind the closure rules to the pinned classes, on the meta device only."""

    try:
        accelerate = importlib.import_module("accelerate")
        diffusers = importlib.import_module("diffusers")
        transformers = importlib.import_module("transformers")
        keymaps = importlib.import_module("weellm.io.ggufs.keymaps")
        gguf = importlib.import_module("gguf")
    except ImportError as error:
        raise Qwen21PackageError(
            "setup_required", "Pinned Qwen closure dependencies are unavailable."
        ) from error
    transformer_expected = _meta_parameter_shapes(
        accelerate,
        lambda: diffusers.QwenImage21Transformer2DModel.from_config(
            diffusers.QwenImage21Transformer2DModel.load_config(
                str(official_directory / "transformer")
            )
        ),
    )
    raw_transformer = read_gguf_header(transformer_gguf)
    remap, keymap_cls = keymaps.build_remap_fn(
        list(raw_transformer), _gguf_architecture(gguf, transformer_gguf)
    )
    if getattr(keymap_cls, "__name__", None) != QWEN21_GGUF_KEYMAP:
        raise Qwen21PackageError(
            "unsupported_runtime", "Pinned WeeLLM selected an unreviewed transformer key map."
        )
    transformer = transformer_closure(transformer_expected, raw_transformer, remap)

    config = transformers.AutoConfig.from_pretrained(
        str(official_directory / "text_encoder"), local_files_only=True
    )
    text_expected = {
        name: TensorHeader(shape, "BF16")
        for name, shape in _meta_parameter_shapes(
            accelerate, lambda: transformers.Qwen3VLForConditionalGeneration(config)
        ).items()
    }
    raw_text = read_safetensors_header(text_encoder_file)
    marker_names = tuple(name for name in raw_text if name.endswith(".comfy_quant"))
    markers = read_safetensors_small_tensors(
        text_encoder_file, marker_names, max_bytes=_MAX_MARKER_BYTES
    )
    text_encoder = text_encoder_closure(text_expected, raw_text, markers)

    vae_expected = {
        name: TensorHeader(shape, "F32")
        for name, shape in _meta_parameter_shapes(
            accelerate,
            lambda: diffusers.AutoencoderKLQwenImage21.from_config(
                diffusers.AutoencoderKLQwenImage21.load_config(str(official_directory / "vae"))
            ),
        ).items()
    }
    vae = vae_closure(vae_expected, read_safetensors_header(vae_file))
    return Qwen21ClosureEvidence(transformer, text_encoder, vae)


def _meta_parameter_shapes(
    accelerate: Any, factory: Callable[[], Any]
) -> dict[str, tuple[int, ...]]:
    with accelerate.init_empty_weights():
        model = factory()
    return {
        str(name): tuple(int(value) for value in tensor.shape)
        for name, tensor in model.state_dict().items()
    }


def _gguf_architecture(gguf: Any, path: Path) -> str:
    reader = gguf.GGUFReader(str(path))
    try:
        field = reader.fields.get("general.architecture")
        if field is None:
            return "unknown"
        return bytes(field.parts[field.data[0]]).decode("utf-8")
    finally:
        mapped = getattr(reader.data, "_mmap", None)
        if mapped is not None:
            mapped.close()


def _require_exact_shapes(
    component: str,
    expected: Mapping[str, tuple[int, ...]],
    observed: Mapping[str, tuple[int, ...]],
) -> None:
    missing = expected.keys() - observed.keys()
    extra = observed.keys() - expected.keys()
    mismatched = {
        name for name in expected.keys() & observed.keys() if expected[name] != observed[name]
    }
    if missing or extra or mismatched:
        raise Qwen21PackageError(
            "tensor_contract_mismatch",
            f"{component} closure has {len(missing)} missing, {len(extra)} extra and "
            f"{len(mismatched)} shape-mismatched tensors.",
        )


def _require_exact_headers(
    component: str,
    expected: Mapping[str, TensorHeader],
    observed: Mapping[str, TensorHeader],
) -> None:
    _require_exact_shapes(
        component,
        {name: header.shape for name, header in expected.items()},
        {name: header.shape for name, header in observed.items()},
    )
    if any(expected[name].dtype != observed[name].dtype for name in expected):
        raise Qwen21PackageError("unsupported_dtype", f"{component} closure dtype differs.")

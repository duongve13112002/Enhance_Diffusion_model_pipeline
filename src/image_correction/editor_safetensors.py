"""Offline safetensors package proof and pinned, task-specific Diffusers loading."""

from __future__ import annotations

import hashlib
import importlib
import math
import os
import struct
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded

from .config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    FLUX2_KLEIN_REPOSITORY,
    FLUX2_KLEIN_REVISION,
    QWEN21_METADATA_MANIFEST_PATH,
    QWEN21_METADATA_MANIFEST_SHA256,
    QWEN21_REPOSITORY,
    QWEN21_REVISION,
    QWEN21_VAE_MANIFEST_PATH,
    QWEN21_VAE_MANIFEST_SHA256,
    SafetensorsEditorPackageSettings,
)
from .editor_model_packages import (
    AdapterBinding,
    ArtifactKind,
    ArtifactObservation,
    ArtifactSpec,
    CompanionRole,
    EditorModelPackageError,
    EditorModelPackageRegistry,
    EditorTask,
    ImplementationStatus,
    KeyConvention,
    ModelFamily,
    ModelPackageDescriptor,
    ModelPackageIdentity,
    ModelVariant,
    PackageInventory,
    PackageLayout,
    PreflightCode,
    QualificationStatus,
    Quantization,
    TensorContract,
    TensorCoverage,
    WeightFormat,
)
from .model_artifacts import (
    ArtifactBootstrapper,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadPolicy,
    load_artifact_manifest,
)
from .paths import ProjectPathError, ProjectPaths
from .qwen21_artifacts import (
    MAX_SAFETENSORS_HEADER_BYTES,
    MAX_TENSOR_DIMENSION,
    MAX_TENSOR_ENTRIES,
    MAX_TENSOR_RANK,
    TensorHeader,
)
from .resources import (
    editor_compute_bytes,
    tf32_environment,
    torch_tf32_scope,
    validate_device_dtype,
)
from .runtime_pins import DIFFUSERS_RUNTIME_LABEL, verify_pinned_diffusers

# Protocol-bound provider label; runtime and class names bind the pinned adapter APIs.
SAFETENSORS_PROVIDER_ID = "diffusers_local"
SAFETENSORS_RUNTIME_REVISION = DIFFUSERS_RUNTIME_LABEL + "-safetensors-v1"
_CLASSES = {
    "flux2_klein_native_mask": (
        "Flux2KleinInpaintPipeline",
        "Flux2Transformer2DModel",
        "AutoencoderKLFlux2",
        "Qwen3ForCausalLM",
    ),
    "qwen_image_2_1": (
        "QwenImage21Pipeline",
        "QwenImage21Transformer2DModel",
        "AutoencoderKLQwenImage21",
        "Qwen3VLForConditionalGeneration",
    ),
}
# Safety-bound metadata parser limit; it does not select an operational resource budget.
_MAX_JSON_BYTES = 16 << 20
# Safety-bound read size for streaming hash and tied-payload comparison. It bounds parent
# memory per read; it is not a throughput or resource budget.
_IO_CHUNK_BYTES = 1 << 20
# Protocol-bound IEEE-754 and bfloat16 bit layouts: (byte width, signed integer view, magnitude
# mask, infinity bit pattern). A value is NaN exactly when its magnitude exceeds infinity.
_NAN_LAYOUTS = {
    "BF16": (2, "int16", 0x7FFF, 0x7F80),
    "F16": (2, "int16", 0x7FFF, 0x7C00),
    "F32": (4, "int32", 0x7FFFFFFF, 0x7F800000),
}


@dataclass(frozen=True)
class SafetensorsPackageProof:
    descriptor: ModelPackageDescriptor
    snapshot: Path
    transformer: Path | None
    materialized_weight_bytes: int
    stored_dtypes: tuple[str, ...]


class _SerializedShapes(dict[str, tuple[int, ...]]):
    """Canonical serialized storage plus optional, library-declared tied aliases."""

    def __init__(self, model: Any, metadata: Mapping[str, Any]) -> None:
        state = model.state_dict()
        super().__init__((key, tuple(value.shape)) for key, value in state.items())
        self.aliases: dict[str, str] = {}
        # Pinned Transformers 5.17 expands _tied_weights_keys only for declared ties.
        if metadata.get("tie_word_embeddings") is True:
            for alias, canonical in model.all_tied_weights_keys.items():
                if (
                    alias not in self
                    or canonical not in self
                    or self[alias] != self[canonical]
                    or state[alias].dtype != state[canonical].dtype
                    or model.get_parameter(alias) is not model.get_parameter(canonical)
                    or canonical in model.all_tied_weights_keys
                ):
                    raise EditorModelPackageError(
                        PreflightCode.IDENTITY_MISMATCH, "Pinned tied-weight contract differs."
                    )
                self.aliases[alias] = canonical
            for alias in self.aliases:
                del self[alias]


class _NoDownload:
    def download(self, request: Any) -> Path:
        raise EditorModelPackageError(
            "missing_artifact", "Offline package acquisition is forbidden."
        )


def validate_backend_package_paths(config: Any, backend: str) -> None:
    """Revalidate the private worker selection and its projected component paths."""
    selection = validate_json_bounded(
        SafetensorsEditorPackageSettings,
        config.safetensors_package_json,
        max_depth=MAX_STORED_JSON_DEPTH,
    )
    snapshot = ProjectPaths(config.project_root).resolve(
        selection.snapshot_path, approved_directories={"models"}, require_exists=True
    )
    transformer = (
        snapshot / "transformer"
        if selection.transformer_path is None
        else ProjectPaths(config.project_root).resolve(
            selection.transformer_path, approved_directories={"models"}, require_exists=True
        )
    )
    expected = {"transformer_gguf_path": transformer}
    if backend == "flux2_klein_native_mask":
        expected.update(
            component_snapshot_path=snapshot, text_encoder_gguf_path=snapshot / "text_encoder"
        )
    else:
        expected.update(
            official_snapshot_path=snapshot,
            text_encoder_path=snapshot / "text_encoder",
            vae_path=snapshot / "vae",
        )
    if (
        any(getattr(config, name) != value for name, value in expected.items())
        or config.prefetch
        or config.cache_to_ram
    ):
        raise ValueError("safetensors worker paths or streaming controls differ from its package")
    package_model_id(backend, selection)


def package_model_id(backend: str, selection: SafetensorsEditorPackageSettings) -> str:
    if backend not in _CLASSES:
        raise EditorModelPackageError(
            PreflightCode.UNSUPPORTED_COMBINATION, "Unsupported editor identity."
        )
    prefix = (
        "flux2-klein-4b-distilled" if backend == "flux2_klein_native_mask" else "qwen-image-2.1"
    )
    layout = "snapshot" if selection.layout == "complete_diffusers_snapshot" else "components"
    return f"{prefix}-safetensors-{layout}-v1"


def _json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise EditorModelPackageError(
            PreflightCode.MISSING_COMPANION, "Package companion is missing."
        )
    try:
        with path.open("rb") as stream:
            raw = stream.read(_MAX_JSON_BYTES + 1)
        if len(raw) > _MAX_JSON_BYTES:
            raise ValueError("metadata limit")
        value = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
        if not isinstance(value, dict) or "auto_map" in value:
            raise ValueError("remote code or invalid metadata")
        return value
    except (ValueError, UnicodeError) as error:
        raise EditorModelPackageError(
            PreflightCode.IDENTITY_MISMATCH, "Invalid package JSON."
        ) from error


# Artifact-bound formats in the reviewed FLUX and Qwen Diffusers package closures.
SAFETENSORS_WEIGHT_SUFFIX = ".safetensors"
_PACKAGE_METADATA_SUFFIXES = frozenset({".json", ".jinja", ".txt"})


def safetensors_member_suffix(path: PurePath) -> str | None:
    """Classify a reviewed package member, returning None for unrecognized formats."""

    suffix = path.suffix.casefold()
    if suffix == SAFETENSORS_WEIGHT_SUFFIX or suffix in _PACKAGE_METADATA_SUFFIXES:
        return suffix
    if not suffix and path.name.casefold() == "license":
        return suffix
    return None


def _safe_tree(directory: Path) -> list[Path]:
    """Inspect links before descending, including Windows junctions."""
    result = []
    pending = [directory]
    while pending:
        current = pending.pop()
        if current.is_symlink() or current.is_junction() or current.suffix.casefold() == ".py":
            raise EditorModelPackageError(
                PreflightCode.ARTIFACT_IDENTITY_MISMATCH, "Unsafe package artifact."
            )
        result.append(current)
        if current.is_dir():
            pending.extend(current.iterdir())
    return result


def _component_sources(directory: Path, name: str) -> set[Path]:
    stem = "model" if name == "text_encoder" else "diffusion_pytorch_model"
    single = directory / f"{stem}.safetensors"
    if single.is_file():
        return {single}
    index = _json(directory / f"{stem}.safetensors.index.json")
    return {directory / value for value in index["weight_map"].values()}


def _headers(path: Path) -> dict[str, TensorHeader]:
    """Validate bounded headers and offsets without mapping or reading tensor payloads."""
    # Protocol-bound safetensors widths; I64 is needed by FLUX VAE BatchNorm's counter.
    widths = {"BF16": 2, "F16": 2, "F32": 4, "I64": 8}

    def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate metadata")
            result[key] = value
        return result

    try:
        # Bytes decide the format. Suffix is checked only after successful parsing.
        size = path.stat().st_size
        with path.open("rb") as stream:
            prefix = stream.read(8)
            header_size = struct.unpack("<Q", prefix)[0]
            if not 2 <= header_size <= MAX_SAFETENSORS_HEADER_BYTES or header_size > size - 8:
                raise ValueError("invalid header size")
            raw = loads_bounded(
                stream.read(header_size),
                object_pairs_hook=unique_pairs,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
        if not isinstance(raw, dict) or len(raw) > MAX_TENSOR_ENTRIES:
            raise ValueError("invalid tensor count")
        metadata = raw.pop("__metadata__", {})
        if not isinstance(metadata, dict) or any(not isinstance(v, str) for v in metadata.values()):
            raise ValueError("invalid metadata")
        result = {}
        spans = []
        for key, entry in raw.items():
            if (
                not key
                or len(key) > 512
                or not isinstance(entry, dict)
                or set(entry) != {"dtype", "shape", "data_offsets"}
            ):
                raise ValueError("invalid tensor entry")
            dtype, shape, offsets = entry["dtype"], entry["shape"], entry["data_offsets"]
            if isinstance(dtype, str) and dtype not in widths:
                raise EditorModelPackageError(
                    PreflightCode.UNSUPPORTED_COMBINATION,
                    f"Unsupported safetensors dtype {dtype}; "
                    "only BF16/F16/F32 and the FLUX I64 counter are supported.",
                )
            if (
                dtype not in widths
                or not isinstance(shape, list)
                or len(shape) > MAX_TENSOR_RANK
                or any(type(v) is not int or not 1 <= v <= MAX_TENSOR_DIMENSION for v in shape)
                or not isinstance(offsets, list)
                or len(offsets) != 2
                or any(type(v) is not int for v in offsets)
                or not 0 <= offsets[0] < offsets[1] <= size - 8 - header_size
                or offsets[1] - offsets[0] != math.prod(shape) * widths[dtype]
            ):
                raise ValueError("invalid tensor metadata")
            result[key] = TensorHeader(tuple(shape), dtype)
            spans.append(tuple(offsets))
        position = 0
        for start, end in sorted(spans):
            if start != position:
                raise ValueError("overlap or uncovered payload")
            position = end
        if position != size - 8 - header_size:
            raise ValueError("uncovered payload")
    except EditorModelPackageError:
        raise
    except (ValueError, TypeError, KeyError, OSError, struct.error) as error:
        raise EditorModelPackageError(
            PreflightCode.LAYOUT_FORMAT_UNSUPPORTED, "Invalid safetensors bytes."
        ) from error
    if path.suffix.casefold() != SAFETENSORS_WEIGHT_SUFFIX:
        raise EditorModelPackageError(
            PreflightCode.LAYOUT_FORMAT_UNSUPPORTED, "Safetensors extension is mislabelled."
        )
    return result


def _tensor_extent(directory: Path, name: str, key: str) -> tuple[Path, int, int]:
    """Locate one tensor payload as (file, absolute offset, length) from validated headers."""
    stem = "model" if name == "text_encoder" else "diffusion_pytorch_model"
    single = directory / f"{stem}.safetensors"
    try:
        path = (
            single
            if single.is_file()
            else directory / _json(directory / f"{stem}.safetensors.index.json")["weight_map"][key]
        )
        with path.open("rb") as stream:
            header_size = struct.unpack("<Q", stream.read(8))[0]
            if not 2 <= header_size <= MAX_SAFETENSORS_HEADER_BYTES:
                raise ValueError("invalid header size")
            start, end = loads_bounded(stream.read(header_size), max_depth=MAX_STORED_JSON_DEPTH)[
                key
            ]["data_offsets"]
        if type(start) is not int or type(end) is not int or not 0 <= start < end:
            raise ValueError("invalid offsets")
    except (KeyError, ValueError, TypeError, OSError, struct.error) as error:
        raise EditorModelPackageError(
            PreflightCode.LAYOUT_FORMAT_UNSUPPORTED, "Tied tensor payload cannot be located."
        ) from error
    return path, 8 + header_size + start, end - start


def _tied_payloads_equal(directory: Path, name: str, alias: str, canonical: str) -> bool:
    """Compare stored payload bytes; the pinned library ties a stored alias only if equal."""
    first_path, first_offset, length = _tensor_extent(directory, name, alias)
    second_path, second_offset, second_length = _tensor_extent(directory, name, canonical)
    if length != second_length:
        return False
    try:
        with first_path.open("rb") as first, second_path.open("rb") as second:
            first.seek(first_offset)
            second.seek(second_offset)
            remaining = length
            while remaining:
                size = min(_IO_CHUNK_BYTES, remaining)
                block = first.read(size)
                if len(block) != size or block != second.read(size):
                    return False
                remaining -= size
    except OSError as error:
        raise EditorModelPackageError(
            PreflightCode.LAYOUT_FORMAT_UNSUPPORTED, "Tied tensor payload is unreadable."
        ) from error
    return True


def _payload_has_nan(path: Path, offset: int, length: int, dtype: str) -> bool:
    """Stream one stored float payload and report any NaN bit pattern of its dtype.

    The pinned Transformers loader ties a stored alias only when ``torch.equal`` holds, which
    is false whenever a NaN is present, so equal bytes alone do not prove shared storage.
    """
    layout = _NAN_LAYOUTS.get(dtype)
    if layout is None or sys.byteorder != "little":
        raise EditorModelPackageError(
            PreflightCode.UNSUPPORTED_COMBINATION,
            f"NaN scan is not defined for stored dtype {dtype} on this platform.",
        )
    width, view, magnitude_mask, infinity = layout
    torch = importlib.import_module("torch")
    pending = b""
    remaining = length
    try:
        with path.open("rb") as stream:
            stream.seek(offset)
            while remaining:
                block = stream.read(min(_IO_CHUNK_BYTES, remaining))
                if not block:
                    raise ValueError("short read")
                remaining -= len(block)
                data = pending + block
                usable = len(data) - len(data) % width
                pending = data[usable:]
                if usable:
                    bits = torch.frombuffer(bytearray(data[:usable]), dtype=getattr(torch, view))
                    if bool(((bits & magnitude_mask) > infinity).any()):
                        return True
    except (OSError, ValueError) as error:
        raise EditorModelPackageError(
            PreflightCode.LAYOUT_FORMAT_UNSUPPORTED, "Tied tensor payload is unreadable."
        ) from error
    if pending:
        raise EditorModelPackageError(
            PreflightCode.LAYOUT_FORMAT_UNSUPPORTED, "Tied tensor payload is not whole elements."
        )
    return False


def _component_headers(directory: Path, name: str) -> dict[str, TensorHeader]:
    stem = "model" if name == "text_encoder" else "diffusion_pytorch_model"
    single = directory / f"{stem}.safetensors"
    index = directory / f"{stem}.safetensors.index.json"
    if single.is_file() and index.exists():
        raise EditorModelPackageError(PreflightCode.EXTRA_ARTIFACT, "Ambiguous component weights.")
    if single.is_file():
        return _headers(single)
    if not index.is_file():
        raise EditorModelPackageError(
            PreflightCode.MISSING_COMPANION, "Component weights are missing."
        )
    value = _json(index).get("weight_map")
    if (
        not isinstance(value, dict)
        or not value
        or any(
            not isinstance(k, str)
            or not isinstance(v, str)
            or Path(v).name != v
            or "\\" in v
            or "/" in v
            for k, v in value.items()
        )
    ):
        raise EditorModelPackageError(PreflightCode.IDENTITY_MISMATCH, "Invalid shard index.")
    result: dict[str, TensorHeader] = {}
    for filename in sorted(set(value.values())):
        path = directory / filename
        if not path.is_file():
            raise EditorModelPackageError(
                PreflightCode.MISSING_COMPANION, "Component shard is missing."
            )
        shard = _headers(path)
        if result.keys() & shard.keys() or any(value.get(key) != filename for key in shard):
            raise EditorModelPackageError(
                PreflightCode.EXTRA_KEY, "Shard/index tensor binding differs."
            )
        result.update(shard)
    if result.keys() != value.keys():
        raise EditorModelPackageError(
            PreflightCode.MISSING_KEY, "Shard index coverage is incomplete."
        )
    return result


def _verify_companion_identity(root: Path, snapshot: Path, backend: str) -> None:
    """Reuse approved official companion bytes; configuration cannot redefine a variant."""
    # The Qwen official F32 VAE weight is pinned by its own approved manifest; any other VAE
    # (sharded, renamed or changed) is refused until P4 reviews that identity.
    pins = (
        ((FLUX2_KLEIN_COMPONENT_MANIFEST_PATH, FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256),)
        if backend == "flux2_klein_native_mask"
        else (
            (QWEN21_METADATA_MANIFEST_PATH, QWEN21_METADATA_MANIFEST_SHA256),
            (QWEN21_VAE_MANIFEST_PATH, QWEN21_VAE_MANIFEST_SHA256),
        )
    )
    for path, digest in pins:
        manifest = load_artifact_manifest(ProjectPaths(root), path)
        if manifest.sha256 != digest:
            raise EditorModelPackageError(
                PreflightCode.ARTIFACT_IDENTITY_MISMATCH, "Approved companion manifest changed."
            )
        # Every approved file is bound, including official weights pinned in these manifests.
        for item in manifest.files:
            if item.size_bytes is None:
                raise EditorModelPackageError(
                    PreflightCode.ARTIFACT_IDENTITY_MISMATCH, "Companion size is unbound."
                )
            companion = snapshot / item.filename
            if not companion.is_file():
                raise EditorModelPackageError(
                    PreflightCode.MISSING_COMPANION, "Approved companion is missing."
                )
            hasher = hashlib.sha256()
            size = 0
            with companion.open("rb") as stream:
                while block := stream.read(min(_IO_CHUNK_BYTES, item.size_bytes + 1 - size)):
                    hasher.update(block)
                    size += len(block)
            if size != item.size_bytes or hasher.hexdigest() != item.sha256:
                raise EditorModelPackageError(
                    PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
                    "Approved companion identity differs.",
                )


def _expected_shapes(
    snapshot: Path, backend: str, root: Path
) -> dict[str, dict[str, tuple[int, ...]]]:
    """Build class state dictionaries on meta, including buffers, without weight payloads."""
    _verify_companion_identity(root, snapshot, backend)
    diffusers = importlib.import_module("diffusers")
    verify_pinned_diffusers(diffusers)
    transformers = importlib.import_module("transformers")
    torch = importlib.import_module("torch")
    _, transformer_name, vae_name, text_name = _CLASSES[backend]
    factories: dict[str, Callable[[], Any]] = {
        "transformer": lambda: getattr(diffusers, transformer_name).from_config(
            _json(snapshot / "transformer/config.json")
        ),
        "vae": lambda: getattr(diffusers, vae_name).from_config(
            _json(snapshot / "vae/config.json")
        ),
        "text_encoder": lambda: getattr(transformers, text_name)(
            transformers.AutoConfig.from_pretrained(
                snapshot / "text_encoder", local_files_only=True, trust_remote_code=False
            )
        ),
    }
    result = {}
    for name, factory in factories.items():
        with torch.device("meta"):
            model = factory()
        result[name] = (
            _SerializedShapes(model, _json(snapshot / "text_encoder/config.json"))
            if name == "text_encoder"
            else {key: tuple(tensor.shape) for key, tensor in model.state_dict().items()}
        )
        del model
    return result


def _remap(
    raw: Mapping[str, TensorHeader],
    backend: str,
    convention: str,
) -> dict[str, tuple[int, ...]]:
    if convention == "diffusers":
        return {key: header.shape for key, header in raw.items()}
    flux = backend == "flux2_klein_native_mask"
    # Artifact-bound original conventions. A same-shaped renamed checkpoint is not equivalent.
    prefixes = (
        (
            "img_in.",
            "txt_in.",
            "time_in.",
            "guidance_in.",
            "double_blocks.",
            "single_blocks.",
            "double_stream_modulation_",
            "single_stream_modulation.",
            "final_layer.",
        )
        if flux
        else ("model.diffusion_model.",)
    )
    if convention != ("bfl_flux2" if flux else "comfyui") or any(
        not key.startswith(prefixes) for key in raw
    ):
        raise EditorModelPackageError(
            PreflightCode.KEY_CONTRACT_MISMATCH, "Wrong original key convention."
        )
    torch = importlib.import_module("torch")
    converters = importlib.import_module("diffusers.loaders.single_file_utils")
    function = getattr(
        converters,
        "convert_flux2_transformer_checkpoint_to_diffusers"
        if flux
        else "convert_qwen_image21_transformer_checkpoint_to_diffusers",
    )
    try:
        shapes: dict[str, tuple[int, ...]] = {}
        for key, header in raw.items():
            mapped = function({key: torch.empty(header.shape, device="meta")})
            if shapes.keys() & mapped.keys():
                raise EditorModelPackageError(
                    PreflightCode.EXTRA_KEY, "Original tensors map to duplicate names."
                )
            shapes.update({name: tuple(tensor.shape) for name, tensor in mapped.items()})
        return shapes
    except EditorModelPackageError:
        raise
    except (KeyError, ValueError, RuntimeError, UnboundLocalError) as error:
        raise EditorModelPackageError(
            PreflightCode.KEY_CONTRACT_MISMATCH, "Original key remapping failed."
        ) from error


def _coverage(
    expected: Mapping[str, tuple[int, ...]], observed: Mapping[str, tuple[int, ...]]
) -> None:
    if expected.keys() - observed.keys():
        raise EditorModelPackageError(
            PreflightCode.MISSING_KEY, "Required component tensors are missing."
        )
    if observed.keys() - expected.keys():
        raise EditorModelPackageError(
            PreflightCode.EXTRA_KEY, "Unknown component tensors are present."
        )
    if any(expected[key] != observed[key] for key in expected):
        raise EditorModelPackageError(
            PreflightCode.KEY_SHAPE_MISMATCH, "Component tensor shapes differ."
        )


def safetensors_descriptor(
    selection: SafetensorsEditorPackageSettings,
    backend: str,
    manifest: ArtifactManifest,
    required_key_count: int,
    dtype: str,
) -> ModelPackageDescriptor:
    editor_compute_bytes(dtype)
    flux = backend == "flux2_klein_native_mask"
    companions = (
        frozenset(CompanionRole)
        if not flux
        else frozenset(role for role in CompanionRole if role is not CompanionRole.PROCESSOR)
    )
    package_id = package_model_id(backend, selection)
    return ModelPackageDescriptor(
        schema_version="0.1",
        package_id=package_id,
        identity=ModelPackageIdentity(
            family=ModelFamily.FLUX2 if flux else ModelFamily.QWEN_IMAGE,
            variant=ModelVariant.FLUX2_KLEIN_4B_DISTILLED if flux else ModelVariant.QWEN_IMAGE_2_1,
            task=EditorTask.NATIVE_MASK_EDIT if flux else EditorTask.REFERENCE_EDIT,
            layout=PackageLayout(selection.layout),
            primary_format=WeightFormat.SAFETENSORS,
            quantization_profile="bfloat16",
            compute_dtype=Quantization(dtype),
            source_key_convention=KeyConvention(selection.source_key_convention),
        ),
        required_companions=companions,
        artifacts=(
            ArtifactSpec(
                artifact_id="safetensors_package",
                kind=ArtifactKind.SNAPSHOT
                if selection.transformer_path is None
                else ArtifactKind.COMPONENT_CLOSURE,
                configured_path=selection.snapshot_path,
                repository=manifest.repository,
                revision=manifest.revision,
                manifest_sha256=manifest.sha256,
                weight_format=WeightFormat.SAFETENSORS,
                quantization=Quantization.BFLOAT16,
                key_convention=KeyConvention(selection.source_key_convention),
                provides=companions,
                tensor_contract=TensorContract(package_id, required_key_count),
            ),
        ),
        implementation_status=ImplementationStatus.IMPLEMENTED,
        adapter=AdapterBinding(
            adapter_id=backend,
            runtime_revision=SAFETENSORS_RUNTIME_REVISION,
            qualification=QualificationStatus.NOT_LIVE_QUALIFIED,
        ),
    )


def preflight_safetensors_package(
    root: Path,
    selection: SafetensorsEditorPackageSettings,
    backend: str,
    dtype: str,
) -> SafetensorsPackageProof:
    width = editor_compute_bytes(dtype)
    if backend not in _CLASSES:
        raise EditorModelPackageError(
            PreflightCode.UNSUPPORTED_COMBINATION, "Unsupported editor identity."
        )
    if backend == "qwen_image_2_1" and selection.source_key_convention != "diffusers":
        raise EditorModelPackageError(
            PreflightCode.UNSUPPORTED_COMBINATION,
            "Qwen ComfyUI provenance is unverified; select official pinned Diffusers files.",
        )
    paths = ProjectPaths(root)
    try:
        snapshot = paths.resolve(selection.snapshot_path, approved_directories={"models"})
        transformer = (
            None
            if selection.transformer_path is None
            else paths.resolve(selection.transformer_path, approved_directories={"models"})
        )
    except ProjectPathError as error:
        raise EditorModelPackageError(
            PreflightCode.ARTIFACT_IDENTITY_MISMATCH, "Package path escaped project storage."
        ) from error
    if not snapshot.is_dir() or (transformer is not None and not transformer.is_file()):
        raise EditorModelPackageError(
            PreflightCode.MISSING_ARTIFACT, "Selected package artifact is missing."
        )
    if transformer is not None and not transformer.is_relative_to(snapshot):
        raise EditorModelPackageError(
            PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
            "Transformer must belong to the manifest closure.",
        )
    # Do not follow links/junctions or permit remote-code metadata in the companion tree.
    tree = _safe_tree(snapshot)
    for path in tree:
        if path.suffix.casefold() == ".json" and not path.name.casefold().endswith(".index.json"):
            _json(path)
    pipeline_name, transformer_name, vae_name, text_name = _CLASSES[backend]
    index = _json(snapshot / "model_index.json")
    # Official Klein snapshots name the instruction pipeline; native inpaint reuses its closure.
    allowed_pipeline = (
        {pipeline_name, "Flux2KleinPipeline"}
        if backend == "flux2_klein_native_mask"
        else {pipeline_name}
    )
    if index.get("_class_name") not in allowed_pipeline:
        raise EditorModelPackageError(
            PreflightCode.IDENTITY_MISMATCH, "Pipeline task/family differs."
        )
    for name, cls in (
        ("transformer", transformer_name),
        ("vae", vae_name),
        ("text_encoder", text_name),
    ):
        if index.get(name) != ["transformers" if name == "text_encoder" else "diffusers", cls]:
            raise EditorModelPackageError(
                PreflightCode.IDENTITY_MISMATCH, "Component class differs."
            )
        _json(snapshot / name / "config.json")
    scheduler = _json(snapshot / "scheduler/scheduler_config.json")
    if scheduler.get("_class_name") != "FlowMatchEulerDiscreteScheduler":
        raise EditorModelPackageError(PreflightCode.IDENTITY_MISMATCH, "Scheduler class differs.")
    tokenizer = "tokenizer" if backend == "flux2_klein_native_mask" else "processor"
    _json(snapshot / tokenizer / "tokenizer_config.json")
    _json(snapshot / tokenizer / "tokenizer.json")
    if tokenizer == "processor":
        _json(snapshot / "processor/preprocessor_config.json")
    expected = _expected_shapes(snapshot, backend, root)
    observed = {name: _component_headers(snapshot / name, name) for name in ("text_encoder", "vae")}
    observed["transformer"] = (
        _component_headers(snapshot / "transformer", "transformer")
        if transformer is None
        else _headers(transformer)
    )
    selected_weights = set().union(
        *(_component_sources(snapshot / name, name) for name in ("text_encoder", "vae"))
    )
    selected_weights.update(
        {transformer}
        if transformer is not None
        else _component_sources(snapshot / "transformer", "transformer")
    )
    actual_weights = set()
    for path in tree:
        if not path.is_file():
            continue
        suffix = safetensors_member_suffix(path)
        if suffix is None:
            raise EditorModelPackageError(
                PreflightCode.EXTRA_ARTIFACT, "Package contains an unrecognized artifact format."
            )
        if suffix == SAFETENSORS_WEIGHT_SUFFIX:
            actual_weights.add(path)
    if actual_weights != selected_weights:
        raise EditorModelPackageError(
            PreflightCode.EXTRA_ARTIFACT, "Package contains unselected weights."
        )
    for name in expected:
        for key, header in observed[name].items():
            counter = (
                backend == "flux2_klein_native_mask"
                and name == "vae"
                and key == "bn.num_batches_tracked"
            )
            if (header.dtype == "I64") != counter:
                raise EditorModelPackageError(
                    PreflightCode.IDENTITY_MISMATCH,
                    "Component dtype differs from its buffer/parameter role.",
                )
        shapes = (
            _remap(observed[name], backend, selection.source_key_convention)
            if name == "transformer"
            else {key: header.shape for key, header in observed[name].items()}
        )
        component_expected = expected[name]
        if isinstance(component_expected, _SerializedShapes):
            for alias, canonical in component_expected.aliases.items():
                if alias in observed[name]:
                    if canonical not in observed[name]:
                        raise EditorModelPackageError(
                            PreflightCode.MISSING_KEY, "Canonical tied tensor is missing."
                        )
                    if observed[name][alias] != observed[name][canonical]:
                        raise EditorModelPackageError(
                            PreflightCode.KEY_SHAPE_MISMATCH,
                            "Tied alias shape or dtype differs from its canonical tensor.",
                        )
                    # Shared storage is claimed only for byte-identical payloads: the pinned
                    # Transformers loader keeps two storages when stored values differ.
                    if not _tied_payloads_equal(snapshot / name, name, alias, canonical):
                        raise EditorModelPackageError(
                            PreflightCode.TIED_ALIAS_VALUE_MISMATCH,
                            "Stored tied alias holds different values than its canonical tensor.",
                        )
                    # Equal NaN payloads are not equal to torch.equal, so the loader would also
                    # keep two storages. Refuse rather than admit a NaN-bearing embedding.
                    if _payload_has_nan(
                        *_tensor_extent(snapshot / name, name, canonical),
                        observed[name][canonical].dtype,
                    ):
                        raise EditorModelPackageError(
                            PreflightCode.TIED_ALIAS_NAN_PAYLOAD,
                            "Stored tied alias payload contains NaN values.",
                        )
                    del shapes[alias]
        if (
            name == "transformer"
            and selection.source_key_convention == "diffusers"
            and any(
                key.startswith(("double_blocks.", "img_in."))
                if backend == "flux2_klein_native_mask"
                else key.startswith("model.diffusion_model.")
                for key in shapes
            )
        ):
            raise EditorModelPackageError(
                PreflightCode.KEY_CONTRACT_MISMATCH, "Snapshot keys are not Diffusers."
            )
        _coverage(expected[name], shapes)
    try:
        manifest = load_artifact_manifest(paths, selection.manifest_path)
        flux = backend == "flux2_klein_native_mask"
        if (
            (manifest.repository, manifest.revision)
            != (
                (FLUX2_KLEIN_REPOSITORY, FLUX2_KLEIN_REVISION)
                if flux
                else (QWEN21_REPOSITORY, QWEN21_REVISION)
            )
            or manifest.source is not ArtifactSource.HUGGING_FACE
            or manifest.sha256 != selection.manifest_sha256
            or paths.resolve(manifest.destination, approved_directories={"models"}) != snapshot
            or manifest.archives
        ):
            raise EditorModelPackageError(
                PreflightCode.ARTIFACT_IDENTITY_MISMATCH, "Manifest immutable identity differs."
            )
        ArtifactBootstrapper(paths, _NoDownload(), policy=DownloadPolicy(enabled=False)).verify(
            manifest
        )
    except (ArtifactManifestError, ArtifactVerificationError, OSError) as error:
        raise EditorModelPackageError(
            PreflightCode.ARTIFACT_IDENTITY_MISMATCH, "Package manifest verification failed."
        ) from error
    count = sum(len(value) for value in expected.values())
    descriptor = safetensors_descriptor(selection, backend, manifest, count, dtype)
    registry = EditorModelPackageRegistry()
    registry.register(descriptor)
    registry.preflight(
        PackageInventory(
            descriptor.identity,
            (
                ArtifactObservation.from_spec(
                    descriptor.artifacts[0],
                    tensor_coverage=TensorCoverage(descriptor.package_id, count),
                ),
            ),
        )
    ).require_ready()
    # Configurable compute width; the VAE batch counter is an immutable int64 buffer.
    weight_bytes = sum(
        math.prod(shape) * (8 if name == "vae" and key == "bn.num_batches_tracked" else width)
        for name, value in expected.items()
        for key, shape in value.items()
    )
    dtype_names = {"F16": "float16", "BF16": "bfloat16", "F32": "float32"}
    stored_dtypes = tuple(
        sorted(
            {
                dtype_names[header.dtype]
                for component in observed.values()
                for header in component.values()
                if header.dtype in dtype_names
            }
        )
    )
    return SafetensorsPackageProof(descriptor, snapshot, transformer, weight_bytes, stored_dtypes)


def load_safetensors_pipeline(
    config: Any, backend: str, *, pipeline_name: str | None = None
) -> tuple[Any, Any]:
    """Load only after the same proof is repeated in the transient compute worker."""
    if any(
        os.environ.get(name) != "1"
        for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE")
    ):
        raise EditorModelPackageError("unsupported_runtime", "Diffusers loading must be offline.")
    tf32_environment(config.allow_tf32)
    # Ownership precedes the preflight, which itself imports Torch/Diffusers to build meta
    # models (R3-PREC fix 1 ordering invariant); budget admission still precedes any loader.
    torch = importlib.import_module("torch")
    from .resources import require_owned_torch_precision

    require_owned_torch_precision(torch, config.allow_tf32)
    selection = validate_json_bounded(
        SafetensorsEditorPackageSettings,
        config.safetensors_package_json,
        max_depth=MAX_STORED_JSON_DEPTH,
    )
    proof = preflight_safetensors_package(config.project_root, selection, backend, config.dtype)
    available = _materialization_budget_bytes(config)
    if proof.materialized_weight_bytes > available:
        raise EditorModelPackageError(
            "resource_budget_exceeded",
            "Materialized safetensors weights exceed the configured RAM/VRAM budget.",
        )
    diffusers = importlib.import_module("diffusers")
    verify_pinned_diffusers(diffusers)
    device = f"cuda:{config.gpu_id}" if config.device == "cuda" else "cpu"
    validate_device_dtype(torch, device, config.dtype)
    default_pipeline, transformer_name, _, _ = _CLASSES[backend]
    if pipeline_name is None:
        pipeline_name = default_pipeline
    elif backend != "flux2_klein_native_mask" or pipeline_name not in {
        "Flux2KleinInpaintPipeline",
        "Flux2KleinPipeline",
    }:
        raise EditorModelPackageError("unsupported_runtime", "Pipeline selection is unsupported.")
    # Safety-bound offline enforcement: loading never reaches the network or a global cache.
    kwargs: dict[str, Any] = {"local_files_only": True, "torch_dtype": getattr(torch, config.dtype)}
    with torch_tf32_scope(torch, config.allow_tf32):
        if proof.transformer is not None:
            kwargs["transformer"] = getattr(diffusers, transformer_name).from_single_file(
                str(proof.transformer),
                config=str(proof.snapshot),
                subfolder="transformer",
                **kwargs,
            )
        if backend == "flux2_klein_native_mask":
            # Artifact-bound variant identity: the only approved Klein package is the distilled 4B.
            kwargs["is_distilled"] = True
        pipeline = getattr(diffusers, pipeline_name).from_pretrained(str(proof.snapshot), **kwargs)
        try:
            if backend == "qwen_image_2_1":
                from .qwen21_editor import _DiscardedLogits

                # Admission conservatively includes lm_head, but inference never allocates logits.
                pipeline.text_encoder.lm_head = _DiscardedLogits.build(torch)
            pipeline.to(device)
            for enabled, enable, disable in (
                (config.enable_vae_tiling, "enable_tiling", "disable_tiling"),
                (config.enable_vae_slicing, "enable_slicing", "disable_slicing"),
            ):
                getattr(pipeline.vae, enable if enabled else disable)()
            pipeline._image_correction_stored_dtypes = proof.stored_dtypes
            return pipeline, torch
        except BaseException:
            pipeline.to("cpu")
            raise


def _materialization_budget_bytes(config: Any) -> float:
    """Complete-materialization bound selected from the validated device only.

    CPU execution reserves no device VRAM, so only the configured host RAM budget
    applies; CUDA keeps the joint host-RAM and device-VRAM-minus-reserve bound. Any
    other device refuses instead of guessing a bound (PM disposition F6, 2026-10-09).
    """
    if config.device == "cpu":
        budget_bytes = config.ram_budget_bytes
    elif config.device == "cuda":
        budget_bytes = min(config.ram_budget_bytes, config.vram_budget_bytes)
    else:
        raise EditorModelPackageError(
            "unsupported_runtime", "Materialization admission requires a cpu or cuda device."
        )
    return float(budget_bytes)


def admit_float32_streaming(config: Any, backend: str) -> None:
    """New F32 streaming route: conservative full-materialization admission.

    No measured per-block F32 working-set proof exists. Count metadata, not disk
    quantization bytes, and require room for every expanded component plus the
    explicitly reserved workspace. This may refuse a stream that could fit.
    """
    editor_compute_bytes(config.dtype)
    if config.dtype != "float32":
        return
    from .qwen21_artifacts import read_gguf_header

    ggufs: tuple[Path, ...]
    if backend == "flux2_klein_native_mask":
        ggufs = (config.transformer_gguf_path, config.text_encoder_gguf_path)
        safes = tuple(config.component_snapshot_path.rglob("*.safetensors"))
    else:
        ggufs = (config.transformer_gguf_path,)
        safes = (config.text_encoder_path, config.vae_path)
    headers = [read_gguf_header(path) for path in ggufs]
    headers.extend(_headers(path) for path in safes)
    if not safes or any(not header for header in headers):
        raise EditorModelPackageError(
            "resource_budget_exceeded", "F32 component memory closure is unavailable."
        )
    required = sum(math.prod(item.shape) * 4 for header in headers for item in header.values())
    available = _materialization_budget_bytes(config)
    if required > available:
        raise EditorModelPackageError(
            "resource_budget_exceeded",
            "F32 expanded streaming components exceed the configured RAM/VRAM budget.",
        )

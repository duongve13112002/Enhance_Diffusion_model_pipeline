"""Hash-bound offline staging; no model weights are read by module import."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .dino_identity import approved_dino_identity
from .dino_settings import DinoSettings
from .json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from .model_artifacts import ArtifactFile, ArtifactRole
from .paths import ProjectPaths

# Parser-bound: only small metadata JSON and streaming hash buffers live in RAM.
MAX_DINO_METADATA_BYTES = 1_048_576
HASH_CHUNK_BYTES = 1_048_576
REQUIRED_FILES = frozenset({"config.json", "preprocessor_config.json", "model.safetensors"})


class DinoError(RuntimeError):
    """Fixed code only; never propagate input, filenames or upstream exceptions."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def dino_paths(settings: DinoSettings, root: Path) -> tuple[Path, Path, Path]:
    paths = ProjectPaths(root)
    snapshot = paths.resolve(settings.snapshot_path, approved_directories={"models"})
    n4 = paths.resolve("models/n4", approved_directories={"models"})
    if not snapshot.is_relative_to(n4) or snapshot == n4:
        raise DinoError("setup_refused")
    cache = paths.resolve(settings.cache_path, approved_directories={".cache"})
    temp = paths.resolve(settings.temp_path, approved_directories={".tmp"})
    if settings.fp16_evidence_path is not None:
        paths.resolve(settings.fp16_evidence_path, approved_directories={"runs"})
    if settings.gpu_sharing is not None:
        paths.resolve(settings.gpu_sharing.lease_directory, approved_directories={".tmp"})
    return snapshot, cache, temp


def read_metadata(path: Path) -> bytes:
    with path.open("rb") as handle:
        value = handle.read(MAX_DINO_METADATA_BYTES + 1)
    if len(value) > MAX_DINO_METADATA_BYTES:
        raise DinoError("setup_refused")
    return value


def validate_closure(
    config: dict[str, Any], processor: dict[str, Any], settings: DinoSettings
) -> None:
    identity = approved_dino_identity(settings.family, settings.model_variant)
    v3 = settings.family == "dinov3"
    expected: dict[str, Any] = {
        "model_type": "dinov3_vit" if v3 else "dinov2",
        "architectures": ["DINOv3ViTModel" if v3 else "Dinov2Model"],
        "hidden_size": identity.dimensions,
        "num_hidden_layers": identity.layers,
        "num_attention_heads": identity.heads,
        "patch_size": identity.patch_size,
        "num_channels": 3,
        "layerscale_value": 1.0,
        "hidden_act": "silu" if settings.model_variant == "vits16plus" else "gelu",
    }
    if v3:
        expected.update(
            image_size=224,
            num_register_tokens=4,
            rope_theta=100.0,
            use_gated_mlp=identity.gated,
            intermediate_size=4 * identity.dimensions,
        )
    else:
        expected.update(use_swiglu_ffn=identity.gated, mlp_ratio=4)
        # DINOv2's learned position grid comes from the hash-bound config, not
        # the installed config class's example default. Forward interpolates it.
        side = config.get("image_size")
        if type(side) is not int or side < identity.patch_size or side % identity.patch_size:
            raise DinoError("setup_refused")
    if any(config.get(key) != value for key, value in expected.items()):
        raise DinoError("setup_refused")
    if (
        processor.get("image_mean") != list(settings.rgb_mean)
        or processor.get("image_std") != list(settings.rgb_std)
        or processor.get("do_normalize") is not True
        or processor.get("do_rescale") is not True
        or processor.get("do_resize") is not True
        or processor.get("rescale_factor") != 1 / 255
        or processor.get("resample") != (2 if v3 else 3)
        or processor.get("size")
        != ({"height": 224, "width": 224} if v3 else {"shortest_edge": 256})
        or (v3 and processor.get("do_center_crop") not in (None, False))
        or (
            not v3
            and (
                processor.get("do_center_crop") is not True
                or processor.get("crop_size") != {"height": 224, "width": 224}
            )
        )
    ):
        raise DinoError("setup_refused")


def verify_fp16_evidence(settings: DinoSettings, root: Path) -> None:
    if settings.dtype != "float16":
        return
    try:
        assert settings.fp16_evidence_path is not None
        path = ProjectPaths(root).resolve(
            settings.fp16_evidence_path, approved_directories={"runs"}, require_exists=True
        )
        raw = read_metadata(path)
        if hashlib.sha256(raw).hexdigest() != settings.fp16_evidence_sha256:
            raise DinoError("fp16_unqualified")
        evidence = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
        # This is an operator-owned qualification record, never a client request.
        expected = {
            "schema": "dino-fp16-drift-v1",
            "family": settings.family,
            "variant": settings.model_variant,
            "revision": settings.revision,
            "manifest_sha256": settings.manifest_sha256,
            "reference_dtype": "float32",
            "reference_allow_tf32": False,
            "dtype": "float16",
            "attention_implementation": settings.attention_implementation,
            "allow_tf32": settings.allow_tf32,
            "preprocessing_mode": settings.preprocessing_mode,
        }
        if not isinstance(evidence, dict) or set(evidence) != set(expected) | {
            "label_set_sha256",
            "sample_count",
            "max_cosine_drift",
        }:
            raise DinoError("fp16_unqualified")
        if any(
            type(evidence.get(k)) is not type(v) or evidence[k] != v for k, v in expected.items()
        ):
            raise DinoError("fp16_unqualified")
        count, drift, labels = (
            evidence["sample_count"],
            evidence["max_cosine_drift"],
            evidence["label_set_sha256"],
        )
        if (
            type(count) is not int
            or count < 1
            or type(drift) not in (float, int)
            or not 0 <= drift <= 1e-3
            or not isinstance(labels, str)
            or len(labels) != 64
            or any(c not in "0123456789abcdef" for c in labels)
        ):
            raise DinoError("fp16_unqualified")
    except (OSError, ValueError, TypeError, AssertionError):
        raise DinoError("fp16_unqualified") from None


@dataclass(slots=True)
class StagedDino:
    directory: Path
    config: dict[str, Any]
    processor: dict[str, Any]

    def close(self) -> None:
        # Only our fixed, create-exclusive file set; never recurse through links.
        for name in REQUIRED_FILES:
            (self.directory / name).unlink(missing_ok=True)
        self.directory.rmdir()


class DinoStagingCleanupError(DinoError):
    """Retain the exact owned directory if a failed setup cannot unlink it."""

    def __init__(self, staged: StagedDino) -> None:
        super().__init__("cleanup_failed")
        self.staged = staged


def stage_dino_snapshot(settings: DinoSettings, root: Path) -> StagedDino:
    """Copy bytes through the hash check; load only this owned verified closure.

    Source replacement during verification cannot change the staged bytes. Same-user
    writes to our private staging directory are outside the service threat boundary.
    """
    staged: StagedDino | None = None
    try:
        snapshot, _, temp = dino_paths(settings, root)
        manifest_path = snapshot / ".artifact-manifest.json"
        raw = read_metadata(manifest_path)
        if hashlib.sha256(raw).hexdigest() != settings.manifest_sha256:
            raise DinoError("setup_refused")
        manifest = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
        if (
            not isinstance(manifest, dict)
            or manifest.get("source") != "hugging_face"
            or manifest.get("schema_version") != 1
            or manifest.get("repository") != settings.model
            or manifest.get("revision") != settings.revision
            or manifest.get("platform") is not None
            or manifest.get("archives") != []
        ):
            raise DinoError("setup_refused")
        files = tuple(
            ArtifactFile(
                role=ArtifactRole(x["role"]),
                filename=x["filename"],
                sha256=x["sha256"],
                size_bytes=x["size_bytes"],
            )
            for x in manifest["files"]
        )
        if len(files) != len(REQUIRED_FILES) or {x.filename for x in files} != REQUIRED_FILES:
            raise DinoError("setup_refused")
        verify_fp16_evidence(settings, root)
        temp.mkdir(parents=True, exist_ok=True)
        if any(file.size_bytes is None for file in files):
            raise DinoError("setup_refused")
        total_bytes = sum(file.size_bytes or 0 for file in files)
        if (
            total_bytes > settings.max_staging_bytes_per_worker
            or shutil.disk_usage(temp).free < total_bytes
        ):
            raise DinoError("resource_unavailable")
        staged = StagedDino(Path(tempfile.mkdtemp(prefix="dino-", dir=temp)), {}, {})
        for file in files:
            source = ProjectPaths(root).resolve(
                snapshot / file.filename, approved_directories={"models"}, require_exists=True
            )
            size_bytes = file.size_bytes
            assert size_bytes is not None
            if source.parent != snapshot or source.stat().st_size != size_bytes:
                raise DinoError("setup_refused")
            digest, count = hashlib.sha256(), 0
            with (
                source.open("rb") as incoming,
                (staged.directory / file.filename).open("xb") as outgoing,
            ):
                while chunk := incoming.read(HASH_CHUNK_BYTES):
                    count += len(chunk)
                    if count > size_bytes:
                        raise DinoError("setup_refused")
                    digest.update(chunk)
                    outgoing.write(chunk)
            if count != file.size_bytes or digest.hexdigest() != file.sha256:
                raise DinoError("setup_refused")
        config = loads_bounded(
            read_metadata(staged.directory / "config.json"), max_depth=MAX_STORED_JSON_DEPTH
        )
        processor = loads_bounded(
            read_metadata(staged.directory / "preprocessor_config.json"),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        if not isinstance(config, dict) or not isinstance(processor, dict):
            raise DinoError("setup_refused")
        validate_closure(config, processor, settings)
        staged.config, staged.processor = config, processor
        return staged
    except Exception as error:
        if staged is not None:
            try:
                staged.close()
            except OSError:
                raise DinoStagingCleanupError(staged) from None
        if isinstance(error, DinoError):
            raise DinoError(error.code) from None
        raise DinoError("setup_refused") from None

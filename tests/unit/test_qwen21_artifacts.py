"""CPU-only pinned Qwen-Image-2.1 package and metadata validation."""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import replace
from pathlib import Path

import gguf
import numpy as np
import pytest

from image_correction.model_artifacts import (
    ArtifactDownloadDisabledError,
    ArtifactRole,
    ArtifactVerificationError,
    DownloadAuthentication,
)
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.qwen21_artifacts import (
    MAX_QWEN21_PROFILE_BYTES,
    MAX_SAFETENSORS_HEADER_BYTES,
    QWEN21_COMPONENT_REPOSITORY,
    QWEN21_COMPONENT_REVISION,
    QWEN21_OFFICIAL_REPOSITORY,
    QWEN21_OFFICIAL_REVISION,
    Qwen21PackageError,
    Qwen21PackageSettings,
    TensorHeader,
    approved_qwen21_manifests,
    assess_direct_text_encoder_names,
    compare_exact_tensors,
    ensure_qwen21_metadata,
    read_gguf_header,
    read_safetensors_header,
    verify_qwen21_components,
)


def _settings(project_tmp: Path) -> Qwen21PackageSettings:
    root = project_tmp / "root"
    root.mkdir()
    return Qwen21PackageSettings(
        paths=ProjectPaths(root),
        official_destination="models/q21/official",
        transformer_destination="models/q21/transformer",
        text_encoder_destination="models/q21/encoder",
        vae_destination="models/q21/vae",
        allow_network=False,
        download_missing=False,
        authentication=DownloadAuthentication.ANONYMOUS,
        token_path=None,
    )


def _safetensors(path: Path, entries: dict[str, object], payload: bytes = b"1234") -> None:
    header = json.dumps(entries, separators=(",", ":")).encode("utf-8")
    path.write_bytes(struct.pack("<Q", len(header)) + header + payload)


def test_selected_manifests_pin_exact_sources_and_no_official_weights(project_tmp: Path) -> None:
    settings = _settings(project_tmp)
    official, transformer, encoder, vae = approved_qwen21_manifests(settings)

    assert official.repository == QWEN21_OFFICIAL_REPOSITORY
    assert official.revision == QWEN21_OFFICIAL_REVISION
    assert len(official.files) == 18
    assert all(not item.filename.endswith(".safetensors") for item in official.files)
    assert (official.destination, transformer.destination) == (
        "models/q21/official",
        "models/q21/transformer",
    )
    assert {item.repository for item in (transformer, encoder, vae)} == {
        QWEN21_COMPONENT_REPOSITORY
    }
    assert {item.revision for item in (transformer, encoder, vae)} == {QWEN21_COMPONENT_REVISION}
    assert sum(manifest.files[0].size_bytes or 0 for manifest in (transformer, encoder, vae)) == (
        14_630_866_032
    )


def test_package_paths_policy_and_local_first_failure_are_explicit(project_tmp: Path) -> None:
    settings = _settings(project_tmp)
    with pytest.raises(ArtifactDownloadDisabledError):
        ensure_qwen21_metadata(settings)
    with pytest.raises(ArtifactVerificationError):
        verify_qwen21_components(settings)

    relocated = replace(
        settings,
        official_destination="models/override/official",
        transformer_destination="models/override/transformer",
    )
    assert approved_qwen21_manifests(relocated)[0].destination == "models/override/official"
    with pytest.raises(Qwen21PackageError, match="network permission"):
        replace(settings, download_missing=True)
    with pytest.raises(ProjectPathError):
        replace(settings, vae_destination="../outside")
    with pytest.raises(Qwen21PackageError, match="overlap"):
        replace(settings, vae_destination="models/q21/encoder/nested")


def test_official_metadata_local_adoption_detects_hash_tamper(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(project_tmp)
    from image_correction import qwen21_artifacts

    payload = b"test-owned metadata"
    monkeypatch.setattr(
        qwen21_artifacts,
        "_OFFICIAL_FILES",
        (
            (
                ArtifactRole.MODEL_CONFIG,
                "model_index.json",
                len(payload),
                hashlib.sha256(payload).hexdigest(),
            ),
        ),
    )
    destination = settings.paths.resolve(
        settings.official_destination, approved_directories={"models"}
    )
    destination.mkdir(parents=True)
    (destination / "model_index.json").write_bytes(payload)
    adopted = ensure_qwen21_metadata(settings)
    assert not adopted.downloaded
    assert ensure_qwen21_metadata(settings).manifest_sha256 == adopted.manifest_sha256

    (destination / "model_index.json").write_bytes(b"test-owned metadatx")
    with pytest.raises(ArtifactDownloadDisabledError):
        ensure_qwen21_metadata(settings)


def test_direct_encoder_name_gate_rejects_unmapped_companion(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(project_tmp)
    from image_correction import qwen21_artifacts

    index = json.dumps(
        {"weight_map": {"model.language_model.layers.0.mlp.down_proj.weight": "shard.safetensors"}}
    ).encode("utf-8")
    monkeypatch.setattr(
        qwen21_artifacts,
        "_OFFICIAL_FILES",
        (
            (
                ArtifactRole.MODEL_CONFIG,
                "text_encoder/model.safetensors.index.json",
                len(index),
                hashlib.sha256(index).hexdigest(),
            ),
        ),
    )
    directory = settings.paths.resolve(
        settings.official_destination, approved_directories={"models"}
    )
    (directory / "text_encoder").mkdir(parents=True)
    index_path = directory / "text_encoder" / "model.safetensors.index.json"
    index_path.write_bytes(index)
    verified = ensure_qwen21_metadata(settings)
    coverage = assess_direct_text_encoder_names(
        verified, {"model.layers.0.mlp.down_proj.weight": TensorHeader((1,), "I8")}
    )
    assert not coverage.exact
    assert coverage.missing == ("model.language_model.layers.0.mlp.down_proj.weight",)
    assert coverage.extra == ("model.layers.0.mlp.down_proj.weight",)
    index_path.write_bytes(index + b"x")
    with pytest.raises(Qwen21PackageError) as error:
        assess_direct_text_encoder_names(verified, {"x": TensorHeader((1,), "I8")})
    assert error.value.code == "invalid_metadata"


def test_package_rejects_symlink_escape_when_supported(project_tmp: Path) -> None:
    settings = _settings(project_tmp)
    outside = project_tmp / "outside"
    outside.mkdir()
    link = settings.paths.root / "models"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("This host does not permit test symlinks.")
    with pytest.raises(ProjectPathError):
        replace(settings, official_destination="models/escaped/official")


def test_package_profile_rejects_unknown_or_unsafe_choices(project_tmp: Path) -> None:
    settings = _settings(project_tmp)
    config = settings.paths.root / "configs"
    config.mkdir()
    profile = config / "q21.json"
    source = {
        "schema_version": 1,
        "official_destination": "models/q21/official",
        "transformer_destination": "models/q21/transformer",
        "text_encoder_destination": "models/q21/encoder",
        "vae_destination": "models/q21/vae",
        "allow_network": False,
        "download_missing": False,
        "authentication": "anonymous",
        "token_path": None,
    }
    profile.write_text(json.dumps(source), encoding="utf-8")
    assert Qwen21PackageSettings.from_file(settings.paths, "configs/q21.json") == settings
    profile.write_text(json.dumps({**source, "surprise": 1}), encoding="utf-8")
    with pytest.raises(Qwen21PackageError, match="invalid"):
        Qwen21PackageSettings.from_file(settings.paths, "configs/q21.json")
    profile.write_text(json.dumps({**source, "schema_version": True}), encoding="utf-8")
    with pytest.raises(Qwen21PackageError, match="invalid"):
        Qwen21PackageSettings.from_file(settings.paths, "configs/q21.json")
    profile.write_text(
        json.dumps({**source, "authentication": "token", "token_path": "../../key"}),
        encoding="utf-8",
    )
    with pytest.raises(Qwen21PackageError, match="invalid"):
        Qwen21PackageSettings.from_file(settings.paths, "configs/q21.json")
    profile.write_text(" " * (MAX_QWEN21_PROFILE_BYTES + 1), encoding="utf-8")
    with pytest.raises(Qwen21PackageError, match="too large"):
        Qwen21PackageSettings.from_file(settings.paths, "configs/q21.json")


def test_safetensors_header_validates_shape_offsets_and_duplicate_names(project_tmp: Path) -> None:
    path = project_tmp / "tensor.safetensors"
    _safetensors(
        path,
        {
            "linear.weight": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]},
        },
    )
    assert read_safetensors_header(path) == {"linear.weight": TensorHeader((1,), "F32")}
    _safetensors(
        path,
        {
            "linear.weight": {"dtype": "F32", "shape": [2], "data_offsets": [0, 8]},
        },
    )
    with pytest.raises(Qwen21PackageError) as error:
        read_safetensors_header(path)
    assert error.value.code == "invalid_safetensors"
    _safetensors(
        path,
        {
            "linear.weight": {"dtype": "F32", "shape": [2], "data_offsets": [0, 4]},
        },
    )
    with pytest.raises(Qwen21PackageError):
        read_safetensors_header(path)
    _safetensors(
        path,
        {
            "linear.weight": {
                "dtype": "F32",
                "shape": [1] * 9,
                "data_offsets": [0, 4],
            },
        },
    )
    with pytest.raises(Qwen21PackageError):
        read_safetensors_header(path)
    _safetensors(
        path,
        {
            "linear.weight": {
                "dtype": "F32",
                "shape": [2_147_483_648],
                "data_offsets": [0, 4],
            },
        },
    )
    with pytest.raises(Qwen21PackageError):
        read_safetensors_header(path)
    _safetensors(
        path,
        {
            "linear.weight": {"dtype": "UNKNOWN", "shape": [1], "data_offsets": [0, 4]},
        },
    )
    with pytest.raises(Qwen21PackageError):
        read_safetensors_header(path)


def test_safetensors_tensor_count_bound(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction import qwen21_artifacts

    monkeypatch.setattr(qwen21_artifacts, "MAX_TENSOR_ENTRIES", 1)
    path = project_tmp / "two.safetensors"
    _safetensors(
        path,
        {
            "a": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]},
            "b": {"dtype": "F32", "shape": [1], "data_offsets": [4, 8]},
        },
        b"12345678",
    )
    with pytest.raises(Qwen21PackageError):
        read_safetensors_header(path)
    duplicated = (
        b'{"a":{"dtype":"F32","shape":[1],"data_offsets":[0,4]},'
        b'"a":{"dtype":"F32","shape":[1],"data_offsets":[0,4]}}'
    )
    path.write_bytes(struct.pack("<Q", len(duplicated)) + duplicated + b"1234")
    with pytest.raises(Qwen21PackageError):
        read_safetensors_header(path)
    path.write_bytes(struct.pack("<Q", MAX_SAFETENSORS_HEADER_BYTES + 1) + b"{}")
    with pytest.raises(Qwen21PackageError):
        read_safetensors_header(path)


def test_tensor_comparison_requires_full_names_shapes_and_dtypes() -> None:
    expected = {
        "a": TensorHeader((2, 3), "BF16"),
        "b": TensorHeader((4,), "F32"),
        "missing": TensorHeader((1,), "F32"),
    }
    observed = {
        "a": TensorHeader((3, 2), "BF16"),
        "b": TensorHeader((4,), "F16"),
        "extra": TensorHeader((1,), "F32"),
    }
    result = compare_exact_tensors(expected, observed)
    assert result.missing == ("missing",)
    assert result.extra == ("extra",)
    assert result.shape_mismatch == ("a",)
    assert result.dtype_mismatch == ("b",)
    assert not result.compatible
    with pytest.raises(Qwen21PackageError, match="empty"):
        compare_exact_tensors({}, observed)


def test_gguf_header_reader_accepts_tiny_real_file_and_rejects_count_attack(
    project_tmp: Path,
) -> None:
    path = project_tmp / "tensor.gguf"
    writer = gguf.GGUFWriter(path, "test")
    writer.add_tensor("linear.weight", np.ones((2, 3), dtype=np.float32))
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_tensors_to_file()
    writer.close()
    assert read_gguf_header(path)["linear.weight"] == TensorHeader((2, 3), "F32")

    path.write_bytes(struct.pack("<4sIQQ", b"GGUF", 3, 100_001, 0))
    with pytest.raises(Qwen21PackageError) as error:
        read_gguf_header(path)
    assert error.value.code == "invalid_gguf"
    path.write_bytes(struct.pack("<4sIQQ", b"GGUF", 3, 1, 100_001))
    with pytest.raises(Qwen21PackageError):
        read_gguf_header(path)

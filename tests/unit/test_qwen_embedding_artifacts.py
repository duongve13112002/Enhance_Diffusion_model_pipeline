"""Offline tests for the pinned Qwen embedding artifact contract."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from image_correction import qwen_embedding_artifacts as artifacts
from image_correction.managed_embeddings import ManagedEmbeddingSettings
from image_correction.model_artifacts import (
    ArtifactBootstrapper,
    ArtifactDownloadRequest,
    ArtifactFile,
    ArtifactManifest,
    ArtifactRole,
    ArtifactSource,
    DownloadPolicy,
    load_artifact_manifest,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_embedding_artifacts import (
    QWEN3_EMBEDDING_MANIFEST_PATH,
    QWEN3_EMBEDDING_MANIFEST_SHA256,
    QwenEmbeddingArtifactError,
    bootstrap_qwen3_embedding_snapshot,
    verify_qwen3_embedding_snapshot,
)
from tests.support.bootstrap_budgets import bootstrap_budgets
from tests.support.resource_profiles import embedding_resource_block


def _settings(root: Path) -> ManagedEmbeddingSettings:
    return ManagedEmbeddingSettings.model_validate(
        {
            "allow_tf32": False,
            "provider": "managed_local",
            "family": "qwen3_embedding",
            "modalities": ("text",),
            "model": "Qwen/Qwen3-Embedding-0.6B",
            "revision": "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
            "project_root": root,
            "snapshot_path": root / "models/embeddings/test-snapshot",
            "allow_download": False,
            "dimensions": 32,
            "instruction": "Retrieve evidence.",
            "resources": embedding_resource_block(ram=4_000_000_000),
            "dtype": "float32",
            "attention_implementation": "eager",
            "max_length_tokens": 128,
            "max_batch_inputs": 4,
            "max_concurrent_requests": 2,
            "max_queue_requests": 2,
            "max_input_characters": 128,
            "max_total_characters": 256,
            "request_timeout_seconds": 1.0,
            "close_timeout_seconds": 1.0,
            "backend_close_timeout_seconds": 1.0,
            "batch_window_seconds": 0.0,
            "idle_ram_tolerance_bytes": 64_000_000,
            "resource_probe_timeout_seconds": 1.0,
            "cache_path": root / ".cache/embedding-test",
            "temp_path": root / ".tmp/embedding-test",
        }
    )


def _fixture_manifest() -> tuple[ArtifactManifest, dict[str, bytes]]:
    entries = (
        (ArtifactRole.MODEL_CONFIG, "1_Pooling/config.json"),
        (ArtifactRole.DOCUMENTATION, "README.md"),
        (ArtifactRole.MODEL_CONFIG, "config.json"),
        (ArtifactRole.MODEL_CONFIG, "config_sentence_transformers.json"),
        (ArtifactRole.MODEL_CONFIG, "generation_config.json"),
        (ArtifactRole.TOKENIZER, "merges.txt"),
        (ArtifactRole.MODEL, "model.safetensors"),
        (ArtifactRole.MODEL_CONFIG, "modules.json"),
        (ArtifactRole.TOKENIZER, "tokenizer.json"),
        (ArtifactRole.TOKENIZER, "tokenizer_config.json"),
        (ArtifactRole.TOKENIZER, "vocab.json"),
    )
    payloads = {name: f"fixture:{name}".encode() for _role, name in entries}
    manifest = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository="Qwen/Qwen3-Embedding-0.6B",
        revision="97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        destination="models/embeddings/test-snapshot",
        files=tuple(
            ArtifactFile(
                role=role,
                filename=name,
                sha256=hashlib.sha256(payloads[name]).hexdigest(),
                size_bytes=len(payloads[name]),
            )
            for role, name in entries
        ),
    )
    return manifest, payloads


class _Downloader:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads

    def download(self, request: ArtifactDownloadRequest) -> Path:
        request.destination_file.parent.mkdir(parents=True, exist_ok=True)
        request.destination_file.write_bytes(self.payloads[request.artifact.filename])
        return request.destination_file


def _install_fixture(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[ManagedEmbeddingSettings, ArtifactManifest]:
    manifest, payloads = _fixture_manifest()
    bootstrapper = ArtifactBootstrapper(
        ProjectPaths(root),
        _Downloader(payloads),
        policy=DownloadPolicy(enabled=True),
        stale_lock_seconds=3600.0,
        lock_timeout_seconds=30.0,
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    )
    bootstrapper.ensure(manifest)
    monkeypatch.setattr(artifacts, "load_artifact_manifest", lambda *_args: manifest)
    monkeypatch.setattr(artifacts, "QWEN3_EMBEDDING_MANIFEST_SHA256", manifest.sha256)
    monkeypatch.setattr(
        artifacts,
        "QWEN3_EMBEDDING_SNAPSHOT_BYTES",
        sum(len(value) for value in payloads.values()),
    )
    return _settings(root), manifest


def test_checked_in_manifest_is_exact_and_hash_bound(project_root: Path) -> None:
    manifest = load_artifact_manifest(
        ProjectPaths(project_root),
        QWEN3_EMBEDDING_MANIFEST_PATH,
    )

    assert manifest.sha256 == QWEN3_EMBEDDING_MANIFEST_SHA256
    assert manifest.repository == "Qwen/Qwen3-Embedding-0.6B"
    assert manifest.revision == "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
    assert {item.filename for item in manifest.files} >= {
        "config.json",
        "model.safetensors",
        "tokenizer.json",
        "tokenizer_config.json",
    }


def test_verifier_accepts_only_complete_exact_snapshot(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings, _manifest = _install_fixture(project_tmp, monkeypatch)
    assert verify_qwen3_embedding_snapshot(settings) == settings.snapshot_path.resolve()

    (settings.snapshot_path / "model.safetensors").write_bytes(b"changed")
    with pytest.raises(QwenEmbeddingArtifactError):
        verify_qwen3_embedding_snapshot(settings)


def test_bootstrap_requires_explicit_policy_then_acquires_exact_fixture(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest, payloads = _fixture_manifest()
    monkeypatch.setattr(artifacts, "load_artifact_manifest", lambda *_args: manifest)
    monkeypatch.setattr(artifacts, "QWEN3_EMBEDDING_MANIFEST_SHA256", manifest.sha256)
    monkeypatch.setattr(
        artifacts,
        "QWEN3_EMBEDDING_SNAPSHOT_BYTES",
        sum(len(value) for value in payloads.values()),
    )
    settings = _settings(project_tmp)

    with pytest.raises(QwenEmbeddingArtifactError):
        bootstrap_qwen3_embedding_snapshot(
            settings,
            policy=DownloadPolicy(enabled=False),
            downloader=_Downloader(payloads),
        )

    verified = bootstrap_qwen3_embedding_snapshot(
        settings,
        policy=DownloadPolicy(enabled=True),
        downloader=_Downloader(payloads),
        **bootstrap_budgets(),
    )
    assert verified.downloaded is True
    assert verified.directory == settings.snapshot_path.resolve()
    assert verify_qwen3_embedding_snapshot(settings) == verified.directory


@pytest.mark.parametrize("mutation", ["missing", "extra", "symlink"])
def test_verifier_rejects_incomplete_or_unmanifested_snapshot(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    settings, _manifest = _install_fixture(project_tmp, monkeypatch)
    if mutation == "missing":
        (settings.snapshot_path / "vocab.json").unlink()
    elif mutation == "extra":
        (settings.snapshot_path / "unexpected.bin").write_bytes(b"unexpected")
    else:
        target = project_tmp / ".tmp/symlink-target.bin"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"external")
        linked = settings.snapshot_path / "vocab.json"
        linked.unlink()
        try:
            linked.symlink_to(target)
        except OSError:
            pytest.skip("filesystem symlink creation is unavailable")

    with pytest.raises(QwenEmbeddingArtifactError):
        verify_qwen3_embedding_snapshot(settings)

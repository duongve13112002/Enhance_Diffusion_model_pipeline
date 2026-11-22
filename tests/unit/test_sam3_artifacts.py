from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

import image_correction.sam3_artifacts as sam3_artifacts
from image_correction.config import resolve_runtime_settings
from image_correction.model_artifacts import (
    ArtifactBootstrapper,
    ArtifactFile,
    ArtifactManifest,
    ArtifactRole,
    ArtifactSource,
    DownloadPolicy,
)
from image_correction.paths import ProjectPaths
from image_correction.sam3_artifacts import Sam3ArtifactError, verify_sam3_snapshot
from tests.config_factories import (
    make_runtime_settings,
    managed_segmentation_settings,
    verification_settings,
)


class FixtureDownloader:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads

    def download(self, request: object) -> Path:
        filename = request.artifact.filename  # type: ignore[union-attr]
        destination = request.destination_file  # type: ignore[union-attr]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(self.payloads[filename])
        return destination


def _manifest() -> tuple[ArtifactManifest, dict[str, bytes]]:
    entries = (
        (ArtifactRole.LICENSE, "LICENSE"),
        (ArtifactRole.DOCUMENTATION, "README.md"),
        (ArtifactRole.MODEL_CONFIG, "config.json"),
        (ArtifactRole.TOKENIZER, "merges.txt"),
        (ArtifactRole.MODEL, "model.safetensors"),
        (ArtifactRole.PROCESSOR, "processor_config.json"),
        (ArtifactRole.TOKENIZER, "special_tokens_map.json"),
        (ArtifactRole.TOKENIZER, "tokenizer.json"),
        (ArtifactRole.TOKENIZER, "tokenizer_config.json"),
        (ArtifactRole.TOKENIZER, "vocab.json"),
    )
    payloads = {filename: f"fixture:{filename}".encode() for _, filename in entries}
    return (
        ArtifactManifest(
            source=ArtifactSource.HUGGING_FACE,
            repository="facebook/sam3",
            revision="3c879f39826c281e95690f02c7821c4de09afae7",
            destination="models/sam3/facebook-sam3-3c879f39826c281e95690f02c7821c4de09afae7",
            files=tuple(
                ArtifactFile(
                    role,
                    filename,
                    hashlib.sha256(payloads[filename]).hexdigest(),
                    len(payloads[filename]),
                )
                for role, filename in entries
            ),
        ),
        payloads,
    )


def _resolved(root: Path):
    return resolve_runtime_settings(
        make_runtime_settings(
            verification=verification_settings("model"),
            profile="sam3-artifact-test",
            segmentation=managed_segmentation_settings(),
        ),
        root,
    )


def _install_fixture(root: Path, manifest: ArtifactManifest, payloads: dict[str, bytes]) -> Path:
    return (
        ArtifactBootstrapper(
            ProjectPaths(root),
            FixtureDownloader(payloads),  # type: ignore[arg-type]
            policy=DownloadPolicy(enabled=True),
            stale_lock_seconds=3600.0,
            lock_timeout_seconds=30.0,
            lock_poll_seconds=0.1,
            max_extracted_bytes=4294967296,
        )
        .ensure(manifest)
        .directory
    )


def _patch_manifest(
    monkeypatch: pytest.MonkeyPatch,
    manifest: ArtifactManifest,
) -> None:
    monkeypatch.setattr(sam3_artifacts, "load_artifact_manifest", lambda *_args: manifest)
    monkeypatch.setattr(sam3_artifacts, "SAM3_ARTIFACT_MANIFEST_SHA256", manifest.sha256)


def test_verify_sam3_snapshot_returns_complete_offline_fixture(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "sam3-artifacts-valid"
    root.mkdir()
    manifest, payloads = _manifest()
    expected = _install_fixture(root, manifest, payloads)
    _patch_manifest(monkeypatch, manifest)

    assert verify_sam3_snapshot(_resolved(root)) == expected


@pytest.mark.parametrize(
    "failure", ["missing_marker", "missing_file", "tampered_hash", "extra_file"]
)
def test_verify_sam3_snapshot_rejects_invalid_local_fixture(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    root = project_tmp / f"sam3-artifacts-{failure}"
    root.mkdir()
    manifest, payloads = _manifest()
    directory = _install_fixture(root, manifest, payloads)
    _patch_manifest(monkeypatch, manifest)
    if failure == "missing_marker":
        (directory / ".artifact-manifest.json").unlink()
    elif failure == "missing_file":
        (directory / "tokenizer.json").unlink()
    elif failure == "tampered_hash":
        (directory / "model.safetensors").write_bytes(b"tampered")
    else:
        (directory / "sam3.pt").write_bytes(b"native-weight")

    with pytest.raises(Sam3ArtifactError):
        verify_sam3_snapshot(_resolved(root))


def test_verify_sam3_snapshot_rejects_mixed_weight_manifest_before_verification(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "sam3-artifacts-mixed-manifest"
    root.mkdir()
    manifest, _payloads = _manifest()
    mixed = replace(
        manifest,
        files=(
            *manifest.files,
            ArtifactFile(ArtifactRole.MODEL, "sam3.pt", hashlib.sha256(b"native").hexdigest(), 6),
        ),
    )
    _patch_manifest(monkeypatch, mixed)

    with pytest.raises(Sam3ArtifactError):
        verify_sam3_snapshot(_resolved(root))


def test_verify_sam3_snapshot_rejects_changed_manifest_destination(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "sam3-artifacts-wrong-destination"
    root.mkdir()
    manifest, _payloads = _manifest()
    changed = replace(manifest, destination="models/sam3/unapproved-snapshot")
    _patch_manifest(monkeypatch, changed)

    with pytest.raises(Sam3ArtifactError):
        verify_sam3_snapshot(_resolved(root))

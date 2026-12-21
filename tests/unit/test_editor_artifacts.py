from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

import image_correction.editor_artifacts as editor_artifacts
import image_correction.model_artifacts as model_artifacts
from image_correction.editor_artifacts import (
    SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
    SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256,
    SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    SDXL_INPAINT_REPOSITORY,
    SDXL_INPAINT_REVISION,
    SdxlArtifactError,
    bootstrap_sdxl_inpaint_snapshot,
    verify_sdxl_inpaint_snapshot,
)
from image_correction.model_artifacts import (
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactDownloadDisabledError,
    ArtifactDownloadRequest,
    ArtifactFile,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    DownloadPolicy,
    load_artifact_manifest,
)
from image_correction.paths import ProjectPaths
from image_correction.secrets import LoadedSecret
from tests.support.bootstrap_budgets import bootstrap_budgets


class RecordingDownloader:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads
        self.requests: list[ArtifactDownloadRequest] = []

    def download(self, request: ArtifactDownloadRequest) -> Path:
        self.requests.append(request)
        request.destination_file.parent.mkdir(parents=True, exist_ok=True)
        request.destination_file.write_bytes(self.payloads[request.artifact.filename])
        return request.destination_file


class RecordingSecretLoader:
    def __init__(self, paths: ProjectPaths) -> None:
        self.paths = paths
        self.loaded: list[str | Path] = []

    def load(self, configured_path: str | Path) -> LoadedSecret:
        self.loaded.append(configured_path)
        return LoadedSecret("test-token")


def _root(project_tmp: Path, name: str) -> Path:
    root = project_tmp / name
    root.mkdir()
    return root


def _fixture_manifest() -> tuple[ArtifactManifest, dict[str, bytes]]:
    entries = tuple(sorted(editor_artifacts._SDXL_DIFFUSERS_FP16_FILES, key=lambda item: item[1]))
    payloads = {filename: f"fixture:{filename}".encode() for _role, filename in entries}
    manifest = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        weights_variant="fp16",
        repository=SDXL_INPAINT_REPOSITORY,
        revision=SDXL_INPAINT_REVISION,
        destination=SDXL_INPAINT_MODEL_SNAPSHOT_PATH.removeprefix("./"),
        files=tuple(
            ArtifactFile(
                role,
                filename,
                hashlib.sha256(payloads[filename]).hexdigest(),
                len(payloads[filename]),
            )
            for role, filename in entries
        ),
    )
    return manifest, payloads


def _patch_manifest(
    monkeypatch: pytest.MonkeyPatch,
    manifest: ArtifactManifest,
) -> None:
    monkeypatch.setattr(editor_artifacts, "load_artifact_manifest", lambda *_args: manifest)
    monkeypatch.setattr(
        editor_artifacts,
        "SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256",
        manifest.sha256,
    )


def _install_fixture(
    root: Path,
    manifest: ArtifactManifest,
    payloads: dict[str, bytes],
) -> Path:
    return (
        ArtifactBootstrapper(
            ProjectPaths(root),
            RecordingDownloader(payloads),
            policy=DownloadPolicy(enabled=True),
            stale_lock_seconds=3600.0,
            lock_timeout_seconds=30.0,
            lock_poll_seconds=0.1,
            max_extracted_bytes=4294967296,
        )
        .ensure(manifest)
        .directory
    )


def test_checked_in_manifest_is_exact_minimal_fp16_diffusers_closure(
    project_root: Path,
) -> None:
    manifest = load_artifact_manifest(
        ProjectPaths(project_root),
        SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
    )

    editor_artifacts._validate_manifest(manifest)
    assert manifest.sha256 == SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256
    assert len(manifest.files) == 18
    assert sum(item.size_bytes or 0 for item in manifest.files) == 6_941_218_469
    assert {(item.role, item.filename) for item in manifest.files} == (
        editor_artifacts._SDXL_DIFFUSERS_FP16_FILES
    )
    filenames = {item.filename for item in manifest.files}
    assert all(".fp16.safetensors" in name for name in filenames if name.endswith("safetensors"))
    assert not any(name.casefold().endswith((".png", ".jpg", ".jpeg")) for name in filenames)
    assert "README.md" not in filenames


def test_public_bootstrap_uses_default_huggingface_downloader_without_token(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp, "sdxl-anonymous")
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    downloader = RecordingDownloader(payloads)
    monkeypatch.setattr(editor_artifacts, "HuggingFaceHubDownloader", lambda: downloader)

    result = bootstrap_sdxl_inpaint_snapshot(
        ProjectPaths(root),
        allow_download=True,
        **bootstrap_budgets(),
    )

    assert result.downloaded
    assert len(downloader.requests) == 18
    assert all(request.token is None for request in downloader.requests)
    assert all(request.repository == SDXL_INPAINT_REPOSITORY for request in downloader.requests)
    assert all(request.revision == SDXL_INPAINT_REVISION for request in downloader.requests)


def test_authenticated_bootstrap_requires_explicit_loader_and_path(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp, "sdxl-auth")
    paths = ProjectPaths(root)
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    downloader = RecordingDownloader(payloads)
    loader = RecordingSecretLoader(paths)

    with pytest.raises(ValueError, match="both loader and token_path"):
        bootstrap_sdxl_inpaint_snapshot(
            paths,
            allow_download=True,
            downloader=downloader,
            token_path=".secrets/test.token",
        )

    result = bootstrap_sdxl_inpaint_snapshot(
        paths,
        allow_download=True,
        downloader=downloader,
        secret_loader=loader,  # type: ignore[arg-type]
        token_path=".secrets/test.token",
        **bootstrap_budgets(),
    )

    assert result.downloaded
    assert loader.loaded == [".secrets/test.token"]
    assert all(request.token is not None for request in downloader.requests)
    assert "test-token" not in repr(downloader.requests[0])


@pytest.mark.parametrize("missing", ["lock_poll_seconds", "max_extracted_bytes"])
def test_acquisition_without_a_configured_poll_or_extraction_budget_is_refused(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    missing: str,
) -> None:
    root = _root(project_tmp, "sdxl-no-budget")
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    downloader = RecordingDownloader(payloads)
    budgets = {key: value for key, value in bootstrap_budgets().items() if key != missing}

    with pytest.raises(ArtifactBootstrapError, match="configured poll and extraction budgets"):
        bootstrap_sdxl_inpaint_snapshot(
            ProjectPaths(root), allow_download=True, downloader=downloader, **budgets
        )
    assert not downloader.requests


def test_download_disabled_does_not_invoke_downloader(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp, "sdxl-disabled")
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    downloader = RecordingDownloader(payloads)

    with pytest.raises(ArtifactDownloadDisabledError):
        bootstrap_sdxl_inpaint_snapshot(
            ProjectPaths(root),
            allow_download=False,
            downloader=downloader,
        )
    assert not downloader.requests


def test_offline_verification_accepts_complete_snapshot_without_downloading(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp, "sdxl-offline")
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    expected = _install_fixture(root, manifest, payloads)

    assert (
        verify_sdxl_inpaint_snapshot(
            ProjectPaths(root),
            weights_variant="fp16",
            manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
            manifest_sha256=manifest.sha256,
        )
        == expected
    )


@pytest.mark.parametrize("name", ["unet/extra.ONNX", "unet/extra.SAFETENSORS"])
def test_offline_verification_checks_disk_members_before_verifying_bytes(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    root = _root(project_tmp, "sdxl-disk-members")
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    directory = _install_fixture(root, manifest, payloads)
    (directory / name).write_bytes(b"fixture")
    monkeypatch.setattr(
        model_artifacts.ArtifactBootstrapper,
        "verify",
        lambda *_args: pytest.fail("unexpected disk member reached artifact verification"),
    )
    with pytest.raises(SdxlArtifactError):
        verify_sdxl_inpaint_snapshot(
            ProjectPaths(root),
            weights_variant="fp16",
            manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
            manifest_sha256=manifest.sha256,
        )


@pytest.mark.parametrize("failure", ["missing", "unexpected", "hash"])
def test_offline_verification_rejects_incomplete_or_changed_snapshot(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    root = _root(project_tmp, f"sdxl-invalid-{failure}")
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    directory = _install_fixture(root, manifest, payloads)
    if failure == "missing":
        (directory / "model_index.json").unlink()
    elif failure == "unexpected":
        (directory / "example.png").write_bytes(b"unapproved")
    else:
        (directory / "model_index.json").write_bytes(b"tampered")

    with pytest.raises(SdxlArtifactError):
        verify_sdxl_inpaint_snapshot(
            ProjectPaths(root),
            weights_variant="fp16",
            manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
            manifest_sha256=manifest.sha256,
        )


def _write_marker_without_weights_variant(directory: Path, manifest: ArtifactManifest) -> Path:
    # The pre-R3-PREC marker shape: every field except the variant identity.
    marker = directory / model_artifacts._MANIFEST_FILENAME
    stale = {key: value for key, value in manifest.as_dict().items() if key != "weights_variant"}
    marker.write_text(json.dumps(stale), encoding="utf-8")
    return marker


def test_stale_marker_over_exact_files_is_rewritten_offline_after_full_reverification(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp, "sdxl-stale-marker")
    paths = ProjectPaths(root)
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    directory = _install_fixture(root, manifest, payloads)
    marker = _write_marker_without_weights_variant(directory, manifest)
    verify_arguments = {
        "weights_variant": "fp16",
        "manifest_path": SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
        "manifest_sha256": manifest.sha256,
    }
    with pytest.raises(SdxlArtifactError):
        verify_sdxl_inpaint_snapshot(paths, **verify_arguments)
    downloader = RecordingDownloader({})

    result = bootstrap_sdxl_inpaint_snapshot(paths, allow_download=False, downloader=downloader)

    assert not downloader.requests
    assert not result.downloaded
    assert json.loads(marker.read_text(encoding="utf-8")) == manifest.as_dict()
    verified = verify_sdxl_inpaint_snapshot(paths, **verify_arguments)
    assert verified == directory


@pytest.mark.parametrize("allow_download", [False, True])
def test_stale_marker_over_changed_files_is_never_rewritten_or_replaced(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    allow_download: bool,
) -> None:
    root = _root(project_tmp, f"sdxl-stale-marker-changed-{allow_download}")
    paths = ProjectPaths(root)
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    directory = _install_fixture(root, manifest, payloads)
    marker = _write_marker_without_weights_variant(directory, manifest)
    stale_text = marker.read_text(encoding="utf-8")
    # Same length, different bytes: only the sha256 comparison can detect it.
    original = (directory / "model_index.json").read_bytes()
    tampered = bytes([original[0] ^ 1]) + original[1:]
    (directory / "model_index.json").write_bytes(tampered)
    downloader = RecordingDownloader(payloads)

    with pytest.raises(ArtifactBootstrapError if allow_download else ArtifactDownloadDisabledError):
        bootstrap_sdxl_inpaint_snapshot(
            paths,
            allow_download=allow_download,
            downloader=downloader,
            stale_lock_seconds=3600.0 if allow_download else None,
            lock_timeout_seconds=30.0 if allow_download else None,
        )

    assert not downloader.requests
    assert marker.read_text(encoding="utf-8") == stale_text
    assert (directory / "model_index.json").read_bytes() == tampered


def test_manifest_rejects_full_precision_or_changed_file_selection(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp, "sdxl-selection")
    manifest, _payloads = _fixture_manifest()
    full_precision = ArtifactFile(
        ArtifactRole.MODEL,
        "unet/diffusion_pytorch_model.safetensors",
        "a" * 64,
        1,
    )
    changed = replace(manifest, files=(*manifest.files, full_precision))
    _patch_manifest(monkeypatch, changed)

    with pytest.raises(ArtifactManifestError, match="selected complete"):
        editor_artifacts._validate_manifest(changed)
    with pytest.raises(ArtifactManifestError, match="selected complete"):
        bootstrap_sdxl_inpaint_snapshot(ProjectPaths(root), allow_download=False)


def test_atomic_promotion_failure_restores_previous_destination(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp, "sdxl-rollback")
    manifest, payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    destination = root / SDXL_INPAINT_MODEL_SNAPSHOT_PATH
    destination.mkdir(parents=True)
    # Promotion is a directory rename that cannot overwrite a nonempty destination.
    original_rename = os.rename
    failed = False

    def fail_promotion(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        nonlocal failed
        source_path = Path(source)
        target_path = Path(target)
        if not failed and source_path.is_dir() and source_path.name.endswith(".part"):
            failed = True
            raise OSError("simulated atomic promotion failure")
        original_rename(source_path, target_path)

    monkeypatch.setattr(model_artifacts.os, "rename", fail_promotion)

    with pytest.raises(ArtifactBootstrapError, match="failed"):
        bootstrap_sdxl_inpaint_snapshot(
            ProjectPaths(root),
            allow_download=True,
            downloader=RecordingDownloader(payloads),
            **bootstrap_budgets(),
        )

    assert failed
    assert destination.is_dir()
    assert not any(destination.iterdir())
    assert not list((root / ".tmp" / "model-bootstrap" / "staging").glob("*.previous"))


def test_manifest_destination_and_snapshot_links_cannot_escape_project(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp, "sdxl-containment")
    outside = _root(project_tmp, "sdxl-outside")
    manifest, _payloads = _fixture_manifest()
    changed = replace(manifest, destination="models/editor/unapproved")
    _patch_manifest(monkeypatch, changed)
    with pytest.raises(ArtifactManifestError, match="selected complete"):
        bootstrap_sdxl_inpaint_snapshot(ProjectPaths(root), allow_download=False)

    _patch_manifest(monkeypatch, manifest)
    destination = root / SDXL_INPAINT_MODEL_SNAPSHOT_PATH
    destination.parent.mkdir(parents=True)
    try:
        destination.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable on this test host")

    with pytest.raises(SdxlArtifactError):
        verify_sdxl_inpaint_snapshot(
            ProjectPaths(root),
            weights_variant="fp16",
            manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
            manifest_sha256=manifest.sha256,
        )


def test_offline_verification_rejects_windows_junction_metadata(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp, "sdxl-junction")
    manifest, _payloads = _fixture_manifest()
    _patch_manifest(monkeypatch, manifest)
    destination = root / SDXL_INPAINT_MODEL_SNAPSHOT_PATH
    destination.mkdir(parents=True)
    original = Path.is_junction
    monkeypatch.setattr(
        Path,
        "is_junction",
        lambda candidate: candidate == destination or original(candidate),
    )

    with pytest.raises(SdxlArtifactError):
        verify_sdxl_inpaint_snapshot(
            ProjectPaths(root),
            weights_variant="fp16",
            manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
            manifest_sha256=manifest.sha256,
        )


def test_checked_in_manifest_json_has_no_unexpected_root_fields(project_root: Path) -> None:
    path = project_root / SDXL_INPAINT_ARTIFACT_MANIFEST_PATH
    data = json.loads(path.read_text(encoding="utf-8"))

    assert set(data) == {
        "weights_variant",
        "schema_version",
        "source",
        "repository",
        "revision",
        "destination",
        "platform",
        "files",
        "archives",
    }

from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

from image_correction.config import (
    SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
    SDXL_INPAINT_REPOSITORY,
    SDXL_INPAINT_REVISION,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.model_artifacts import (
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactDownloadDisabledError,
    ArtifactDownloadRequest,
    ArtifactFile,
    ArtifactManifest,
    ArtifactRole,
    ArtifactSource,
    DownloadPolicy,
    relocate_artifact_manifest,
    relocate_manifest_for_files,
)
from image_correction.paths import ProjectPaths


class _RecordingDownloader:
    def __init__(self, payload: bytes, *, fail: bool = False) -> None:
        self.payload = payload
        self.fail = fail
        self.requests: list[ArtifactDownloadRequest] = []

    def download(self, request: ArtifactDownloadRequest) -> Path:
        self.requests.append(request)
        if self.fail:
            raise RuntimeError("untrusted provider detail")
        request.destination_file.parent.mkdir(parents=True, exist_ok=True)
        request.destination_file.write_bytes(self.payload)
        return request.destination_file


def _manifest(payload: bytes = b"model") -> ArtifactManifest:
    return ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository="owner/pinned-model",
        revision="a" * 40,
        destination="models/default-location",
        files=(
            ArtifactFile(
                ArtifactRole.MODEL,
                "model.gguf",
                hashlib.sha256(payload).hexdigest(),
                len(payload),
            ),
        ),
    )


def test_relocated_manifest_changes_only_project_local_destination(project_tmp: Path) -> None:
    root = project_tmp / "relocated-manifest"
    root.mkdir()
    paths = ProjectPaths(root)
    source = _manifest()

    relocated = relocate_artifact_manifest(paths, source, "models/user-selected/model")

    assert relocated.destination == "models/user-selected/model"
    assert relocated.source is source.source
    assert relocated.repository == source.repository
    assert relocated.revision == source.revision
    assert relocated.files == source.files
    with pytest.raises(ValueError, match="inside the project root"):
        relocate_artifact_manifest(paths, source, root.parent / "outside")


def test_file_relocation_rejects_renaming_or_splitting_pinned_files(project_tmp: Path) -> None:
    root = project_tmp / "file-relocation"
    root.mkdir()
    paths = ProjectPaths(root)
    source = _manifest()

    relocated = relocate_manifest_for_files(
        paths,
        source,
        ("models/custom/model.gguf",),
    )
    assert relocated.destination == "models/custom"
    with pytest.raises(ValueError, match="filenames"):
        relocate_manifest_for_files(paths, source, ("models/custom/renamed.gguf",))


def test_existing_exact_unmarked_files_are_adopted_before_downloader(project_tmp: Path) -> None:
    root = project_tmp / "local-first"
    root.mkdir()
    paths = ProjectPaths(root)
    manifest = relocate_artifact_manifest(paths, _manifest(), "models/user-copy")
    destination = root / manifest.destination
    destination.mkdir(parents=True)
    (destination / "model.gguf").write_bytes(b"model")
    downloader = _RecordingDownloader(b"model", fail=True)

    result = ArtifactBootstrapper(
        paths,
        downloader,
        policy=DownloadPolicy(enabled=True),
        stale_lock_seconds=3600.0,
        lock_timeout_seconds=30.0,
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    ).ensure(manifest)

    assert not result.downloaded
    assert result.directory == destination
    assert not downloader.requests
    assert (destination / ".artifact-manifest.json").is_file()


def test_missing_relocated_artifact_downloads_exact_pin_only_when_enabled(
    project_tmp: Path,
) -> None:
    root = project_tmp / "relocated-download"
    root.mkdir()
    paths = ProjectPaths(root)
    manifest = relocate_artifact_manifest(paths, _manifest(), "models/user-target")
    downloader = _RecordingDownloader(b"model")

    result = ArtifactBootstrapper(
        paths,
        downloader,
        policy=DownloadPolicy(enabled=True),
        stale_lock_seconds=3600.0,
        lock_timeout_seconds=30.0,
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    ).ensure(manifest)

    assert result.downloaded
    assert result.directory == root / "models/user-target"
    assert len(downloader.requests) == 1
    request = downloader.requests[0]
    assert request.repository == manifest.repository
    assert request.revision == manifest.revision
    assert request.artifact == manifest.files[0]


def test_missing_or_failed_relocated_acquisition_returns_bounded_setup_errors(
    project_tmp: Path,
) -> None:
    root = project_tmp / "relocated-errors"
    root.mkdir()
    paths = ProjectPaths(root)
    manifest = relocate_artifact_manifest(paths, _manifest(), "models/user-target")

    with pytest.raises(ArtifactDownloadDisabledError, match="download is disabled"):
        ArtifactBootstrapper(
            paths,
            _RecordingDownloader(b"model"),
            policy=DownloadPolicy(enabled=False),
            lock_poll_seconds=0.1,
            max_extracted_bytes=4294967296,
        ).ensure(manifest)
    with pytest.raises(ArtifactBootstrapError, match="Artifact download failed"):
        ArtifactBootstrapper(
            paths,
            _RecordingDownloader(b"model", fail=True),
            policy=DownloadPolicy(enabled=True),
            stale_lock_seconds=3600.0,
            lock_timeout_seconds=30.0,
            lock_poll_seconds=0.1,
            max_extracted_bytes=4294967296,
        ).ensure(manifest)


def test_managed_services_resolve_user_selected_project_local_model_paths(
    project_tmp: Path,
) -> None:
    root = project_tmp / "configured-services"
    root.mkdir()
    repository_root = Path(__file__).resolve().parents[2]
    payload = load_runtime_settings(
        "configs/flux2-klein-native-mask.example.yaml",
        repository_root,
    ).settings.model_dump(mode="python")
    payload["vision"].update(
        artifact_manifest_path="./models/custom-qwen/.artifact-manifest.json",
        gguf_model_path="./models/custom-qwen/Qwen3.5-2B-UD-Q2_K_XL.gguf",
        mmproj_path="./models/custom-qwen/mmproj-F16.gguf",
    )
    payload["segmentation"]["model_snapshot_path"] = "./models/custom-sam3"
    local = payload["editor"]["local"]
    assert isinstance(local, dict)
    local.update(
        model_snapshot_path="./models/custom-flux-components",
        transformer_gguf_path="./models/custom-flux-transformer/flux-2-klein-4b-Q4_K_M.gguf",
        text_encoder_gguf_path="./models/custom-flux-text/Qwen3-4B-Q5_K_M.gguf",
    )
    # QA P3-3: the legacy block and its twin on the same listener stay one runner.
    payload["editor"]["local_services"]["flux2-klein"] = copy.deepcopy(local)

    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)

    assert resolved.component_paths["vision_gguf"] == (
        root / "models/custom-qwen/Qwen3.5-2B-UD-Q2_K_XL.gguf"
    )
    assert resolved.component_paths["segmentation_snapshot"] == root / "models/custom-sam3"
    assert resolved.component_paths["editor_snapshot"] == root / "models/custom-flux-components"


def test_sdxl_snapshot_directory_is_configurable_without_changing_model_identity() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    payload = load_runtime_settings(
        "configs/dev.yaml",
        repository_root,
    ).settings.model_dump(mode="python")
    local = payload["editor"]["local"]
    assert isinstance(local, dict)
    local.update(
        backend="sdxl_inpainting",
        artifact_repository=SDXL_INPAINT_REPOSITORY,
        artifact_revision=SDXL_INPAINT_REVISION,
        artifact_manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
        model_snapshot_path="./models/user-sdxl",
        transformer_artifact_repository=None,
        transformer_artifact_revision=None,
        transformer_artifact_manifest_path=None,
        transformer_gguf_path=None,
        text_encoder_artifact_repository=None,
        text_encoder_artifact_revision=None,
        text_encoder_artifact_manifest_path=None,
        text_encoder_gguf_path=None,
        weellm_revision=None,
        weellm_prefetch=None,
        weellm_cache_to_ram=None,
    )
    # QA P3-3: the legacy block and its twin on the same listener stay one runner.
    payload["editor"]["local_services"]["sdxl"] = copy.deepcopy(local)

    settings = RuntimeSettings.model_validate(payload)

    assert settings.editor.local is not None
    assert settings.editor.local.model_snapshot_path == "./models/user-sdxl"

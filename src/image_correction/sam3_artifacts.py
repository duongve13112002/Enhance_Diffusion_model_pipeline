"""Offline verification of the exact project-managed SAM3 snapshot."""

from __future__ import annotations

from pathlib import Path

from .config import (
    SAM3_ARTIFACT_MANIFEST_PATH,
    SAM3_ARTIFACT_MANIFEST_SHA256,
    SAM3_MODEL_SNAPSHOT_PATH,
    SAM3_REPOSITORY,
    SAM3_REVISION,
    ResolvedRuntimeSettings,
)
from .model_artifacts import (
    ArtifactBootstrapper,
    ArtifactDownloader,
    ArtifactDownloadRequest,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadAuthentication,
    DownloadPolicy,
    HuggingFaceHubDownloader,
    VerifiedArtifactSet,
    load_artifact_manifest,
    relocate_artifact_manifest,
)
from .secrets import SecretLoader

_SAM3_TRANSFORMERS_FILES = frozenset(
    {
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
    }
)


class Sam3ArtifactError(RuntimeError):
    """Raised when the managed SAM3 snapshot is unavailable or untrusted."""

    def __init__(self) -> None:
        super().__init__("The managed SAM3 snapshot is unavailable or invalid.")


class _RejectingOfflineDownloader:
    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise AssertionError("SAM3 snapshot verification must not download artifacts")


def verify_sam3_snapshot(
    resolved: ResolvedRuntimeSettings,
    *,
    bootstrapper: ArtifactBootstrapper | None = None,
) -> Path:
    """Return the verified local SAM3 snapshot without network or credential access."""

    try:
        settings = resolved.settings.require_segmentation()
        if (
            settings.deployment_mode != "managed_local"
            or settings.artifact_repository != SAM3_REPOSITORY
            or settings.artifact_revision != SAM3_REVISION
            or settings.artifact_manifest_path != SAM3_ARTIFACT_MANIFEST_PATH
            or settings.model_snapshot_path is None
            or settings.local_files_only is not True
            or settings.offline_only_startup is not True
        ):
            raise ValueError("managed SAM3 configuration is not immutable and offline")
        manifest_path = settings.artifact_manifest_path
        if manifest_path is None:
            raise ValueError("managed SAM3 artifact manifest is missing")
        source_manifest = load_artifact_manifest(resolved.project_paths, manifest_path)
        _validate_manifest(source_manifest)
        expected_directory = resolved.component_paths.get("segmentation_snapshot")
        if not isinstance(expected_directory, Path):
            raise ValueError("resolved SAM3 snapshot path is missing")
        manifest = relocate_artifact_manifest(
            resolved.project_paths,
            source_manifest,
            expected_directory,
        )
        verifier = bootstrapper or ArtifactBootstrapper(
            resolved.project_paths,
            _RejectingOfflineDownloader(),
            policy=DownloadPolicy(enabled=False),
        )
        if verifier.paths.root != resolved.project_paths.root:
            raise ValueError("SAM3 verifier uses a different project root")
        verified = verifier.verify(manifest)
        if verified.directory != expected_directory:
            raise ValueError("verified SAM3 directory does not match the configured snapshot")
        return verified.directory
    except (ArtifactManifestError, ArtifactVerificationError, OSError, ValueError):
        raise Sam3ArtifactError() from None


def bootstrap_sam3_snapshot(
    resolved: ResolvedRuntimeSettings,
    *,
    allow_download: bool,
    use_hf_token: bool = False,
    downloader: ArtifactDownloader | None = None,
    secret_loader: SecretLoader | None = None,
) -> VerifiedArtifactSet:
    """Reuse or acquire the exact SAM3 allowlist at its configured local path."""

    settings = resolved.settings.require_segmentation()
    if settings.deployment_mode != "managed_local":
        raise ValueError("external SAM3 services do not own local artifacts")
    if settings.artifact_manifest_path is None or settings.model_snapshot_path is None:
        raise ValueError("managed SAM3 artifact paths are incomplete")
    if use_hf_token and (not allow_download or secret_loader is None):
        raise ValueError("authenticated SAM3 download requires download mode and a secret loader")
    if not use_hf_token and secret_loader is not None:
        raise ValueError("anonymous SAM3 bootstrap cannot accept a secret loader")
    source_manifest = load_artifact_manifest(
        resolved.project_paths,
        settings.artifact_manifest_path,
    )
    _validate_manifest(source_manifest)
    manifest = relocate_artifact_manifest(
        resolved.project_paths,
        source_manifest,
        settings.model_snapshot_path,
    )
    # Acquisition needs the profile's explicit model-setup policy; verification does not.
    setup = resolved.settings.require_model_setup() if allow_download else None
    if use_hf_token and (setup is None or setup.hf_token_file is None):
        raise ValueError("Hugging Face token path is not configured")
    policy = DownloadPolicy(
        enabled=allow_download,
        authentication=(
            DownloadAuthentication.TOKEN if use_hf_token else DownloadAuthentication.ANONYMOUS
        ),
        token_path=(setup.hf_token_file if setup is not None and use_hf_token else None),
    )
    return ArtifactBootstrapper(
        resolved.project_paths,
        downloader or HuggingFaceHubDownloader(),
        policy=policy,
        secret_loader=secret_loader if use_hf_token else None,
        stale_lock_seconds=(setup.bootstrap_stale_lock_seconds if setup is not None else None),
        lock_timeout_seconds=(setup.bootstrap_lock_timeout_seconds if setup is not None else None),
    ).ensure(manifest)


def _validate_manifest(manifest: ArtifactManifest) -> None:
    if (
        manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != SAM3_REPOSITORY
        or manifest.revision != SAM3_REVISION
        or manifest.sha256 != SAM3_ARTIFACT_MANIFEST_SHA256
        or manifest.destination != SAM3_MODEL_SNAPSHOT_PATH.removeprefix("./")
        or manifest.archives
        or {(item.role, item.filename) for item in manifest.files} != _SAM3_TRANSFORMERS_FILES
    ):
        raise ArtifactManifestError(
            "SAM3 manifest does not match the approved safetensors snapshot"
        )

"""Offline verification for the exact managed Qwen3 embedding snapshot."""

from __future__ import annotations

from pathlib import Path

from .managed_embeddings import (
    QWEN3_EMBEDDING_MODEL,
    QWEN3_EMBEDDING_REVISION,
    ManagedEmbeddingSettings,
)
from .model_artifacts import (
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactDownloader,
    ArtifactDownloadRequest,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadPolicy,
    HuggingFaceHubDownloader,
    VerifiedArtifactSet,
    load_artifact_manifest,
    relocate_artifact_manifest,
)
from .paths import ProjectPaths
from .secrets import SecretLoader
from .tracked_inputs import TrackedInputError, manifest_input_path

QWEN3_EMBEDDING_MANIFEST_PATH = (
    "configs/artifacts/qwen3-embedding-0.6b-97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3.json"
)
QWEN3_EMBEDDING_MANIFEST_SHA256 = "7b0846e0c0d370299ae3ce6383bd887d115b977c4219e544b3920d8a3ad97222"
QWEN3_EMBEDDING_SNAPSHOT_BYTES = 1_207_487_471

_QWEN3_EMBEDDING_FILES = frozenset(
    {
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
    }
)


class QwenEmbeddingArtifactError(RuntimeError):
    """Raised when the exact offline embedding snapshot cannot be trusted."""

    def __init__(self) -> None:
        super().__init__("The managed Qwen embedding snapshot is unavailable or invalid.")


class _RejectingOfflineDownloader:
    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise AssertionError("managed embedding verification must not download artifacts")


def verify_qwen3_embedding_snapshot(
    settings: ManagedEmbeddingSettings,
    *,
    bootstrapper: ArtifactBootstrapper | None = None,
) -> Path:
    """Return the exact verified local snapshot without network or credential access."""

    try:
        if (
            settings.model != QWEN3_EMBEDDING_MODEL
            or settings.revision != QWEN3_EMBEDDING_REVISION
            or settings.allow_download is not False
        ):
            raise ValueError("managed embedding identity is not immutable and offline")
        paths = ProjectPaths(settings.project_root)
        source_manifest = _approved_manifest(paths, settings)
        manifest = relocate_artifact_manifest(paths, source_manifest, settings.snapshot_path)
        verifier = bootstrapper or ArtifactBootstrapper(
            paths,
            _RejectingOfflineDownloader(),
            policy=DownloadPolicy(enabled=False),
        )
        if verifier.paths.root != paths.root:
            raise ValueError("embedding verifier uses a different project root")
        verified = verifier.verify(manifest)
        if verified.directory != settings.snapshot_path.resolve():
            raise ValueError("verified embedding directory does not match configuration")
        return verified.directory
    except (
        ArtifactBootstrapError,
        ArtifactManifestError,
        ArtifactVerificationError,
        OSError,
        ValueError,
    ):
        raise QwenEmbeddingArtifactError() from None


def bootstrap_qwen3_embedding_snapshot(
    settings: ManagedEmbeddingSettings,
    *,
    policy: DownloadPolicy,
    secret_loader: SecretLoader | None = None,
    downloader: ArtifactDownloader | None = None,
    stale_lock_seconds: float | None = None,
    lock_timeout_seconds: float | None = None,
) -> VerifiedArtifactSet:
    """Verify or explicitly acquire the exact runtime-offline embedding snapshot.

    ``stale_lock_seconds`` and ``lock_timeout_seconds`` are the configured
    ``model_setup.bootstrap_stale_lock_seconds`` and
    ``model_setup.bootstrap_lock_timeout_seconds``; acquisition (an enabled
    policy) fails closed without them.
    """

    try:
        if (
            settings.model != QWEN3_EMBEDDING_MODEL
            or settings.revision != QWEN3_EMBEDDING_REVISION
            or settings.allow_download is not False
        ):
            raise ValueError("managed embedding identity is not immutable and offline")
        paths = ProjectPaths(settings.project_root)
        manifest = _approved_manifest(paths, settings)
        relocated = relocate_artifact_manifest(paths, manifest, settings.snapshot_path)
        verified = ArtifactBootstrapper(
            paths,
            downloader or HuggingFaceHubDownloader(),
            policy=policy,
            secret_loader=secret_loader,
            stale_lock_seconds=stale_lock_seconds,
            lock_timeout_seconds=lock_timeout_seconds,
        ).ensure(relocated)
        if verified.directory != settings.snapshot_path.resolve():
            raise ValueError("verified embedding directory does not match configuration")
        return verified
    except (
        ArtifactBootstrapError,
        ArtifactManifestError,
        ArtifactVerificationError,
        OSError,
        ValueError,
    ):
        raise QwenEmbeddingArtifactError() from None


def _approved_manifest(paths: ProjectPaths, settings: ManagedEmbeddingSettings) -> ArtifactManifest:
    selected = manifest_input_path(
        paths.root, QWEN3_EMBEDDING_MANIFEST_PATH, settings.manifest_binding
    )
    try:
        manifest = (
            load_artifact_manifest(paths, selected)
            if settings.manifest_binding is None
            else load_artifact_manifest(
                paths, selected, expected_sha256=settings.manifest_binding.sha256
            )
        )
        _validate_manifest(manifest)
        return manifest
    except ArtifactManifestError as error:
        raise TrackedInputError.manifest_error(selected, error) from error


def _validate_manifest(manifest: ArtifactManifest) -> None:
    if (
        manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != QWEN3_EMBEDDING_MODEL
        or manifest.revision != QWEN3_EMBEDDING_REVISION
        or manifest.sha256 != QWEN3_EMBEDDING_MANIFEST_SHA256
        or manifest.archives
        or {(item.role, item.filename) for item in manifest.files} != _QWEN3_EMBEDDING_FILES
        or sum(item.size_bytes or 0 for item in manifest.files) != QWEN3_EMBEDDING_SNAPSHOT_BYTES
    ):
        raise ArtifactManifestError(
            "Qwen embedding manifest does not match the approved safetensors snapshot"
        )


__all__ = [
    "QWEN3_EMBEDDING_MANIFEST_PATH",
    "QWEN3_EMBEDDING_MANIFEST_SHA256",
    "QWEN3_EMBEDDING_SNAPSHOT_BYTES",
    "QwenEmbeddingArtifactError",
    "bootstrap_qwen3_embedding_snapshot",
    "verify_qwen3_embedding_snapshot",
]

"""Offline verification for the exact Qwen3-Reranker-0.6B snapshot (R3-CONCEPT-RETRIEVAL).

The snapshot is acquired once, explicitly, from the pinned revision into ``models/``; the
runtime only verifies it (repository, revision, manifest digest, file set, sizes, sha256)
and never downloads. The license of the pinned revision is Apache-2.0 (model card metadata,
recorded in the task file with the manifest).
"""

from __future__ import annotations

from pathlib import Path

from .model_artifacts import (
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactDownloadRequest,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadPolicy,
    load_artifact_manifest,
    relocate_artifact_manifest,
)
from .paths import ProjectPaths
from .reranker import RerankerServiceSettings

# Artifact-bound: the approved immutable snapshot identity; the family names the scoring
# implementation (the Qwen3 yes/no logit protocol) that this snapshot belongs to.
QWEN3_RERANKER_FAMILY = "qwen3_reranker"
QWEN3_RERANKER_MODEL = "Qwen/Qwen3-Reranker-0.6B"
QWEN3_RERANKER_REVISION = "e61197ed45024b0ed8a2d74b80b4d909f1255473"
QWEN3_RERANKER_MANIFEST_PATH = (
    "configs/artifacts/qwen3-reranker-0.6b-e61197ed45024b0ed8a2d74b80b4d909f1255473.json"
)
QWEN3_RERANKER_MANIFEST_SHA256 = "99602c3e094ccd481ffd7ad4064bb542759c70bdc8f899602e8927027884f50b"
QWEN3_RERANKER_SNAPSHOT_BYTES = 1_207_486_774

_QWEN3_RERANKER_FILES = frozenset(
    {
        (ArtifactRole.MODEL_CONFIG, "1_LogitScore/config.json"),
        (ArtifactRole.DOCUMENTATION, "README.md"),
        (ArtifactRole.TOKENIZER, "chat_template.jinja"),
        (ArtifactRole.MODEL_CONFIG, "config.json"),
        (ArtifactRole.MODEL_CONFIG, "config_sentence_transformers.json"),
        (ArtifactRole.MODEL_CONFIG, "generation_config.json"),
        (ArtifactRole.TOKENIZER, "merges.txt"),
        (ArtifactRole.MODEL, "model.safetensors"),
        (ArtifactRole.MODEL_CONFIG, "modules.json"),
        (ArtifactRole.MODEL_CONFIG, "sentence_bert_config.json"),
        (ArtifactRole.TOKENIZER, "tokenizer.json"),
        (ArtifactRole.TOKENIZER, "tokenizer_config.json"),
        (ArtifactRole.TOKENIZER, "vocab.json"),
    }
)


class QwenRerankerArtifactError(RuntimeError):
    """Raised when the exact offline reranker snapshot cannot be trusted."""

    def __init__(self) -> None:
        super().__init__("The Qwen reranker snapshot is unavailable or invalid.")


class _RejectingOfflineDownloader:
    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise AssertionError("reranker verification must not download artifacts")


def verify_qwen3_reranker_snapshot(
    root: Path,
    settings: RerankerServiceSettings,
    *,
    manifest_root: Path | None = None,
    bootstrapper: ArtifactBootstrapper | None = None,
) -> Path:
    """Return the exact verified local snapshot without network or credential access.

    ``root`` holds ``models/``; ``manifest_root`` (default ``root``) is the checkout whose
    ``configs/artifacts/`` holds the committed manifest, e.g. a worktree evaluating weights
    kept in the main project root. Either way the manifest digest must be the pinned one.
    """

    try:
        identity = settings.identity
        if (
            identity.family != QWEN3_RERANKER_FAMILY
            or identity.model != QWEN3_RERANKER_MODEL
            or identity.revision != QWEN3_RERANKER_REVISION
            or settings.allow_download is not False
            or settings.manifest_sha256 != QWEN3_RERANKER_MANIFEST_SHA256
        ):
            raise ValueError("reranker identity is not the pinned offline snapshot")
        paths = ProjectPaths(root)
        manifest_paths = paths if manifest_root is None else ProjectPaths(manifest_root)
        source_manifest = load_artifact_manifest(manifest_paths, QWEN3_RERANKER_MANIFEST_PATH)
        _validate_manifest(source_manifest)
        snapshot = paths.resolve(settings.snapshot_path, approved_directories={"models"})
        manifest = relocate_artifact_manifest(paths, source_manifest, snapshot)
        verifier = bootstrapper or ArtifactBootstrapper(
            paths, _RejectingOfflineDownloader(), policy=DownloadPolicy(enabled=False)
        )
        if verifier.paths.root != paths.root:
            raise ValueError("reranker verifier uses a different project root")
        verified = verifier.verify(manifest)
        if verified.directory != snapshot:
            raise ValueError("verified reranker directory does not match configuration")
        return verified.directory
    except (
        ArtifactBootstrapError,
        ArtifactManifestError,
        ArtifactVerificationError,
        OSError,
        ValueError,
    ):
        raise QwenRerankerArtifactError() from None


def _validate_manifest(manifest: ArtifactManifest) -> None:
    if (
        manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != QWEN3_RERANKER_MODEL
        or manifest.revision != QWEN3_RERANKER_REVISION
        or manifest.sha256 != QWEN3_RERANKER_MANIFEST_SHA256
        or manifest.archives
        or {(item.role, item.filename) for item in manifest.files} != _QWEN3_RERANKER_FILES
        or sum(item.size_bytes or 0 for item in manifest.files) != QWEN3_RERANKER_SNAPSHOT_BYTES
    ):
        raise ArtifactManifestError(
            "Qwen reranker manifest does not match the approved safetensors snapshot"
        )


__all__ = [
    "QWEN3_RERANKER_MANIFEST_PATH",
    "QWEN3_RERANKER_MANIFEST_SHA256",
    "QWEN3_RERANKER_MODEL",
    "QWEN3_RERANKER_REVISION",
    "QWEN3_RERANKER_SNAPSHOT_BYTES",
    "QwenRerankerArtifactError",
    "verify_qwen3_reranker_snapshot",
]

"""Offline verification for the exact managed Qwen3-VL-Embedding-2B snapshot (decision 558).

The manifest pins repository, revision, every file name, size and SHA-256. The snapshot's
two small sentence-transformers files are read only after that verification, so their bytes
are the pinned ones: ``config_sentence_transformers.json`` supplies the default instruction
and ``1_Pooling/config.json`` the pooling the backend implements. The card's
``scripts/qwen3_vl_embedding.py`` is kept as documentation and is never imported or run.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .embedding_families import (
    QWEN3_VL_EMBEDDING_MODEL,
    QWEN3_VL_EMBEDDING_REVISION,
)
from .managed_embeddings import ManagedEmbeddingSettings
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

QWEN3_VL_EMBEDDING_MANIFEST_PATH = (
    "configs/artifacts/qwen3-vl-embedding-2b-9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda.json"
)
QWEN3_VL_EMBEDDING_MANIFEST_SHA256 = (
    "d7496c1a1ab81c65427546828215ce19ffe64f27fa60cf3cf8598c34c100e267"
)
QWEN3_VL_EMBEDDING_SNAPSHOT_BYTES = 4_271_067_156

_QWEN3_VL_EMBEDDING_FILES = frozenset(
    {
        (ArtifactRole.MODEL_CONFIG, "1_Pooling/config.json"),
        (ArtifactRole.DOCUMENTATION, "README.md"),
        (ArtifactRole.TOKENIZER, "added_tokens.json"),
        (ArtifactRole.TOKENIZER, "chat_template.jinja"),
        (ArtifactRole.MODEL_CONFIG, "config.json"),
        (ArtifactRole.MODEL_CONFIG, "config_sentence_transformers.json"),
        (ArtifactRole.TOKENIZER, "merges.txt"),
        (ArtifactRole.MODEL, "model.safetensors"),
        (ArtifactRole.MODEL_CONFIG, "modules.json"),
        (ArtifactRole.PROCESSOR, "preprocessor_config.json"),
        (ArtifactRole.DOCUMENTATION, "scripts/qwen3_vl_embedding.py"),
        (ArtifactRole.MODEL_CONFIG, "sentence_bert_config.json"),
        (ArtifactRole.TOKENIZER, "special_tokens_map.json"),
        (ArtifactRole.TOKENIZER, "tokenizer.json"),
        (ArtifactRole.TOKENIZER, "tokenizer_config.json"),
        (ArtifactRole.PROCESSOR, "video_preprocessor_config.json"),
        (ArtifactRole.TOKENIZER, "vocab.json"),
    }
)
# Protocol-bound key names of the two verified sentence-transformers files.
_DEFAULT_PROMPT_KEY = "default"


class Qwen3VLEmbeddingArtifactError(RuntimeError):
    """Raised when the exact offline embedding snapshot cannot be trusted."""

    def __init__(self) -> None:
        super().__init__("The managed Qwen3-VL embedding snapshot is unavailable or invalid.")


@dataclass(frozen=True, slots=True)
class Qwen3VLSnapshotContract:
    """The instruction and pooling the verified snapshot declares."""

    default_instruction: str
    pooling_mode: str
    embedding_dimension: int
    include_prompt: bool


class _RejectingOfflineDownloader:
    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise AssertionError("managed embedding verification must not download artifacts")


def verify_qwen3_vl_embedding_snapshot(
    settings: ManagedEmbeddingSettings,
    *,
    bootstrapper: ArtifactBootstrapper | None = None,
) -> Path:
    """Return the exact verified local snapshot without network or credential access."""

    try:
        if (
            settings.model != QWEN3_VL_EMBEDDING_MODEL
            or settings.revision != QWEN3_VL_EMBEDDING_REVISION
            or settings.allow_download is not False
        ):
            raise ValueError("managed embedding identity is not immutable and offline")
        paths = ProjectPaths(settings.project_root)
        source_manifest = load_artifact_manifest(paths, QWEN3_VL_EMBEDDING_MANIFEST_PATH)
        _validate_manifest(source_manifest)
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
        raise Qwen3VLEmbeddingArtifactError() from None


def bootstrap_qwen3_vl_embedding_snapshot(
    settings: ManagedEmbeddingSettings,
    *,
    policy: DownloadPolicy,
    secret_loader: SecretLoader | None = None,
    downloader: ArtifactDownloader | None = None,
    stale_lock_seconds: float | None = None,
    lock_timeout_seconds: float | None = None,
    lock_poll_seconds: float | None = None,
    max_extracted_bytes: int | None = None,
) -> VerifiedArtifactSet:
    """Verify or explicitly acquire the exact runtime-offline embedding snapshot.

    ``stale_lock_seconds`` and ``lock_timeout_seconds`` are the configured
    ``model_setup`` values; acquisition (an enabled policy) fails closed without them.
    """

    try:
        if (
            settings.model != QWEN3_VL_EMBEDDING_MODEL
            or settings.revision != QWEN3_VL_EMBEDDING_REVISION
            or settings.allow_download is not False
        ):
            raise ValueError("managed embedding identity is not immutable and offline")
        paths = ProjectPaths(settings.project_root)
        manifest = load_artifact_manifest(paths, QWEN3_VL_EMBEDDING_MANIFEST_PATH)
        _validate_manifest(manifest)
        relocated = relocate_artifact_manifest(paths, manifest, settings.snapshot_path)
        verified = ArtifactBootstrapper(
            paths,
            downloader or HuggingFaceHubDownloader(),
            policy=policy,
            secret_loader=secret_loader,
            stale_lock_seconds=stale_lock_seconds,
            lock_timeout_seconds=lock_timeout_seconds,
            lock_poll_seconds=lock_poll_seconds,
            max_extracted_bytes=max_extracted_bytes,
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
        raise Qwen3VLEmbeddingArtifactError() from None


def load_qwen3_vl_snapshot_contract(snapshot: Path) -> Qwen3VLSnapshotContract:
    """Read the instruction and pooling declared by an already verified snapshot."""

    try:
        sentence = loads_bounded(
            (snapshot / "config_sentence_transformers.json").read_text(encoding="utf-8"),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        pooling = loads_bounded(
            (snapshot / "1_Pooling" / "config.json").read_text(encoding="utf-8"),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        prompts = sentence["prompts"]
        instruction = prompts[_DEFAULT_PROMPT_KEY]
        mode = pooling["pooling_mode"]
        dimension = pooling["embedding_dimension"]
        include_prompt = pooling["include_prompt"]
        if (
            not isinstance(instruction, str)
            or not instruction.strip()
            or not isinstance(mode, str)
            or type(dimension) is not int
            or type(include_prompt) is not bool
        ):
            raise ValueError("snapshot contract fields have the wrong type")
    except (OSError, ValueError, KeyError, TypeError):
        raise Qwen3VLEmbeddingArtifactError() from None
    return Qwen3VLSnapshotContract(
        default_instruction=instruction,
        pooling_mode=mode,
        embedding_dimension=dimension,
        include_prompt=include_prompt,
    )


def _validate_manifest(manifest: ArtifactManifest) -> None:
    if (
        manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != QWEN3_VL_EMBEDDING_MODEL
        or manifest.revision != QWEN3_VL_EMBEDDING_REVISION
        or manifest.sha256 != QWEN3_VL_EMBEDDING_MANIFEST_SHA256
        or manifest.archives
        or {(item.role, item.filename) for item in manifest.files} != _QWEN3_VL_EMBEDDING_FILES
        or sum(item.size_bytes or 0 for item in manifest.files) != QWEN3_VL_EMBEDDING_SNAPSHOT_BYTES
    ):
        raise ArtifactManifestError(
            "Qwen3-VL embedding manifest does not match the approved safetensors snapshot"
        )


__all__ = [
    "QWEN3_VL_EMBEDDING_MANIFEST_PATH",
    "QWEN3_VL_EMBEDDING_MANIFEST_SHA256",
    "QWEN3_VL_EMBEDDING_SNAPSHOT_BYTES",
    "Qwen3VLEmbeddingArtifactError",
    "Qwen3VLSnapshotContract",
    "bootstrap_qwen3_vl_embedding_snapshot",
    "load_qwen3_vl_snapshot_contract",
    "verify_qwen3_vl_embedding_snapshot",
]

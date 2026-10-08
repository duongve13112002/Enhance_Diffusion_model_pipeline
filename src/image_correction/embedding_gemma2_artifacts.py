"""Offline verification, staged acquisition and prompt loading for EmbeddingGemma 2.

The approved artifact is ``google/embeddinggemma-2`` at the immutable commit
``914f7f89142e33e77833254d9c9b90c3cef7303b`` (N060 section 2): 14 files, 1,525,808,822
bytes. Verification is offline and runs before any optional library import; acquisition
happens only through the staged ``ArtifactBootstrapper`` when the profile allows network
access (decision 160b).

License and use policy: the model card declares Apache-2.0 and requires deployments to
follow the Gemma Prohibited Use Policy. The policy is acknowledged by the user, decision
162a, 2026-10-07. The manifest schema has no notes field, so the acknowledgement is
recorded here and in the task record rather than in the manifest JSON.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from .embedding_families import (
    EMBEDDINGGEMMA2_DOCUMENT_PROMPT_NAMES,
    EMBEDDINGGEMMA2_FAMILY,
    EMBEDDINGGEMMA2_MODEL,
    EMBEDDINGGEMMA2_NATIVE_DIMENSIONS,
    EMBEDDINGGEMMA2_QUERY_PROMPT_NAMES,
    EMBEDDINGGEMMA2_REVISION,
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
from .safe_artifact_io import read_bounded_project_file
from .secrets import SecretLoader
from .tracked_inputs import TrackedInputError, manifest_input_path

EMBEDDINGGEMMA2_MANIFEST_PATH: Final = (
    "configs/artifacts/embeddinggemma-2-914f7f89142e33e77833254d9c9b90c3cef7303b.json"
)
# SHA-256 of the canonical manifest JSON (``ArtifactManifest.sha256``), not of the file.
EMBEDDINGGEMMA2_MANIFEST_SHA256: Final = (
    "9285ac853a9b167a9d4f9b4874c10592c16281b9412566c457297968d39202c7"
)
EMBEDDINGGEMMA2_SNAPSHOT_BYTES: Final = 1_525_808_822
EMBEDDINGGEMMA2_PROMPTS_FILENAME: Final = "config_sentence_transformers.json"
EMBEDDINGGEMMA2_POOLING_FILENAME: Final = "1_Pooling/config.json"
# Bounded parser limit for one prompt string read from the verified file.
_MAX_PROMPT_CHARACTERS: Final = 1_024

_EMBEDDINGGEMMA2_FILES: Final = frozenset(
    {
        (ArtifactRole.MODEL_CONFIG, "1_Pooling/config.json"),
        (ArtifactRole.MODEL_CONFIG, "2_Normalize/config.json"),
        (ArtifactRole.DOCUMENTATION, "README.md"),
        (ArtifactRole.PROCESSOR, "chat_template.jinja"),
        (ArtifactRole.MODEL_CONFIG, "config.json"),
        (ArtifactRole.MODEL_CONFIG, EMBEDDINGGEMMA2_PROMPTS_FILENAME),
        (ArtifactRole.MODEL, "model.safetensors"),
        (ArtifactRole.MODEL_CONFIG, "modules.json"),
        (ArtifactRole.PROCESSOR, "preprocessor_config.json"),
        (ArtifactRole.PROCESSOR, "processor_config.json"),
        (ArtifactRole.MODEL_CONFIG, "sentence_bert_config.json"),
        (ArtifactRole.TOKENIZER, "tokenizer.json"),
        (ArtifactRole.TOKENIZER, "tokenizer.model"),
        (ArtifactRole.TOKENIZER, "tokenizer_config.json"),
    }
)


class EmbeddingGemma2ArtifactError(RuntimeError):
    """Raised when the exact EmbeddingGemma 2 snapshot cannot be trusted."""

    def __init__(self) -> None:
        super().__init__("The EmbeddingGemma 2 snapshot is unavailable or invalid.")


@dataclass(frozen=True, slots=True)
class EmbeddingGemma2Prompts:
    """Role prompts selected by name from the verified sentence-transformers config."""

    query_prompt_name: str
    query: str
    document_prompt_name: str
    document: str


@dataclass(frozen=True, slots=True)
class EmbeddingGemma2Pooling:
    """The pooling module declared by the verified snapshot (``1_Pooling/config.json``)."""

    embedding_dimension: int
    pooling_mode: str
    include_prompt: bool


class _RejectingOfflineDownloader:
    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise AssertionError("EmbeddingGemma 2 verification must not download artifacts")


def verify_embeddinggemma2_snapshot(
    settings: ManagedEmbeddingSettings,
    *,
    bootstrapper: ArtifactBootstrapper | None = None,
) -> Path:
    """Return the exact verified local snapshot without network or credential access."""

    try:
        _require_identity(settings)
        paths = ProjectPaths(settings.project_root)
        manifest = _approved_manifest(paths, settings)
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
        raise EmbeddingGemma2ArtifactError() from None


def bootstrap_embeddinggemma2_snapshot(
    settings: ManagedEmbeddingSettings,
    *,
    policy: DownloadPolicy,
    secret_loader: SecretLoader | None = None,
    downloader: ArtifactDownloader | None = None,
    stale_lock_seconds: float | None = None,
    lock_timeout_seconds: float | None = None,
) -> VerifiedArtifactSet:
    """Verify or explicitly acquire the exact runtime-offline snapshot.

    ``stale_lock_seconds`` and ``lock_timeout_seconds`` are the configured
    ``model_setup.bootstrap_stale_lock_seconds`` and
    ``model_setup.bootstrap_lock_timeout_seconds``; acquisition fails closed without them.
    """

    try:
        _require_identity(settings)
        paths = ProjectPaths(settings.project_root)
        manifest = _approved_manifest(paths, settings)
        verified = ArtifactBootstrapper(
            paths,
            downloader or HuggingFaceHubDownloader(),
            policy=policy,
            secret_loader=secret_loader,
            stale_lock_seconds=stale_lock_seconds,
            lock_timeout_seconds=lock_timeout_seconds,
        ).ensure(manifest)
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
        raise EmbeddingGemma2ArtifactError() from None


def load_embeddinggemma2_prompts(settings: ManagedEmbeddingSettings) -> EmbeddingGemma2Prompts:
    """Read the configured role prompts from the hash-bound snapshot file.

    The file's size and SHA-256 must equal the approved manifest entry, so the prompt
    strings are artifact-bound. This reads one small file; the backend verifies the
    whole snapshot before it loads the model.
    """

    try:
        query_name = settings.query_prompt_name
        document_name = settings.document_prompt_name
        if (
            query_name not in EMBEDDINGGEMMA2_QUERY_PROMPT_NAMES
            or document_name not in EMBEDDINGGEMMA2_DOCUMENT_PROMPT_NAMES
        ):
            raise ValueError("EmbeddingGemma 2 prompt names are outside the closed set")
        assert query_name is not None and document_name is not None
        document = _read_verified_json(settings, EMBEDDINGGEMMA2_PROMPTS_FILENAME)
        prompts = document.get("prompts") if isinstance(document, dict) else None
        if not isinstance(prompts, dict):
            raise ValueError("EmbeddingGemma 2 prompt map is invalid")
        query = prompts.get(query_name)
        document_prompt = prompts.get(document_name)
        for value in (query, document_prompt):
            if not isinstance(value, str) or not value or len(value) > _MAX_PROMPT_CHARACTERS:
                raise ValueError("EmbeddingGemma 2 prompt string is invalid")
        assert isinstance(query, str) and isinstance(document_prompt, str)
        return EmbeddingGemma2Prompts(
            query_prompt_name=query_name,
            query=query,
            document_prompt_name=document_name,
            document=document_prompt,
        )
    except (
        ArtifactManifestError,
        OSError,
        StopIteration,
        UnicodeDecodeError,
        ValueError,
    ):
        raise EmbeddingGemma2ArtifactError() from None


def load_embeddinggemma2_pooling(settings: ManagedEmbeddingSettings) -> EmbeddingGemma2Pooling:
    """Read the sentence-transformers pooling module of the hash-bound snapshot.

    The backend implements exactly one pooling: the mean over every non-padding token,
    prompt tokens included, of the native 768-d token embeddings. Any other declared
    pooling fails closed rather than being silently reinterpreted.
    """

    try:
        document = _read_verified_json(settings, EMBEDDINGGEMMA2_POOLING_FILENAME)
        if not isinstance(document, dict) or set(document) != {
            "embedding_dimension",
            "pooling_mode",
            "include_prompt",
        }:
            raise ValueError("EmbeddingGemma 2 pooling config is invalid")
        dimension = document["embedding_dimension"]
        mode = document["pooling_mode"]
        include_prompt = document["include_prompt"]
        if (
            type(dimension) is not int
            or dimension != EMBEDDINGGEMMA2_NATIVE_DIMENSIONS
            or mode != "mean"
            or include_prompt is not True
        ):
            raise ValueError("EmbeddingGemma 2 pooling is not the implemented mean pooling")
        return EmbeddingGemma2Pooling(
            embedding_dimension=dimension,
            pooling_mode=mode,
            include_prompt=include_prompt,
        )
    except (
        ArtifactManifestError,
        OSError,
        StopIteration,
        UnicodeDecodeError,
        ValueError,
    ):
        raise EmbeddingGemma2ArtifactError() from None


def _read_verified_json(settings: ManagedEmbeddingSettings, filename: str) -> object:
    """Read one small JSON file whose size and SHA-256 must equal its manifest entry."""

    _require_identity(settings)
    paths = ProjectPaths(settings.project_root)
    manifest = _approved_manifest(paths, settings)
    entry = next(item for item in manifest.files if item.filename == filename)
    if entry.size_bytes is None:
        raise ValueError("snapshot file size is not pinned")
    directory = paths.resolve(manifest.destination, approved_directories={"models"})
    encoded = read_bounded_project_file(
        directory.joinpath(*filename.split("/")),
        max_bytes=entry.size_bytes,
        project_root=paths.root,
        expected_bytes=entry.size_bytes,
        expected_sha256=entry.sha256,
    )
    return json.loads(encoded.decode("utf-8"))


def _require_identity(settings: ManagedEmbeddingSettings) -> None:
    if (
        settings.family != EMBEDDINGGEMMA2_FAMILY
        or settings.model != EMBEDDINGGEMMA2_MODEL
        or settings.revision != EMBEDDINGGEMMA2_REVISION
        or settings.allow_download is not False
    ):
        raise ValueError("EmbeddingGemma 2 identity is not immutable and offline")


def _approved_manifest(paths: ProjectPaths, settings: ManagedEmbeddingSettings) -> ArtifactManifest:
    selected = manifest_input_path(
        paths.root, EMBEDDINGGEMMA2_MANIFEST_PATH, settings.manifest_binding
    )
    try:
        source_manifest = (
            load_artifact_manifest(paths, selected)
            if settings.manifest_binding is None
            else load_artifact_manifest(
                paths, selected, expected_sha256=settings.manifest_binding.sha256
            )
        )
        _validate_manifest(source_manifest)
    except ArtifactManifestError as error:
        raise TrackedInputError.manifest_error(selected, error) from error
    return relocate_artifact_manifest(paths, source_manifest, settings.snapshot_path)


def _validate_manifest(manifest: ArtifactManifest) -> None:
    if (
        manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != EMBEDDINGGEMMA2_MODEL
        or manifest.revision != EMBEDDINGGEMMA2_REVISION
        or manifest.sha256 != EMBEDDINGGEMMA2_MANIFEST_SHA256
        or manifest.archives
        or manifest.platform is not None
        or {(item.role, item.filename) for item in manifest.files} != _EMBEDDINGGEMMA2_FILES
        or len(manifest.files) != len(_EMBEDDINGGEMMA2_FILES)
        or sum(item.size_bytes or 0 for item in manifest.files) != EMBEDDINGGEMMA2_SNAPSHOT_BYTES
    ):
        raise ArtifactManifestError(
            "EmbeddingGemma 2 manifest does not match the approved safetensors snapshot"
        )


__all__ = [
    "EMBEDDINGGEMMA2_MANIFEST_PATH",
    "EMBEDDINGGEMMA2_MANIFEST_SHA256",
    "EMBEDDINGGEMMA2_POOLING_FILENAME",
    "EMBEDDINGGEMMA2_PROMPTS_FILENAME",
    "EMBEDDINGGEMMA2_SNAPSHOT_BYTES",
    "EmbeddingGemma2ArtifactError",
    "EmbeddingGemma2Pooling",
    "EmbeddingGemma2Prompts",
    "bootstrap_embeddinggemma2_snapshot",
    "load_embeddinggemma2_pooling",
    "load_embeddinggemma2_prompts",
    "verify_embeddinggemma2_snapshot",
]

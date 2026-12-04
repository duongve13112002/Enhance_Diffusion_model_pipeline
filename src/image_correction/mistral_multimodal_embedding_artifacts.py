"""Verify the reviewed Clipstral snapshot before any of its bytes are consumed."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded

from .embedding_families import MISTRAL_EMBEDDING_FAMILY, MISTRAL_MANIFEST_SHA256
from .managed_embeddings import ManagedEmbeddingSettings
from .safe_artifact_io import read_bounded_project_file, require_safe_project_artifact_path

# Parser bound for the reviewed manifest envelope. File bounds come from the signed-off bytes.
_MAX_MANIFEST_BYTES = 64 * 1024
WEIGHTS_FILE = "model.safetensors"


class MistralArtifactError(ValueError):
    """The local artifact is unavailable or differs from the reviewed bytes."""


class _SnapshotFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    role: str
    filename: Annotated[str, Field(pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9_.-]*|\.gitattributes)$")]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    size_bytes: Annotated[StrictInt, Field(gt=0)]


class _SnapshotManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal[1]
    source: Literal["hugging_face"]
    repository: str
    revision: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    destination: str
    platform: None
    files: Annotated[tuple[_SnapshotFile, ...], Field(min_length=1)]
    archives: Annotated[tuple[object, ...], Field(max_length=0)]

    @model_validator(mode="after")
    def validate_inventory(self) -> _SnapshotManifest:
        names = {entry.filename.casefold() for entry in self.files}
        if len(names) != len(self.files) or WEIGHTS_FILE not in names:
            raise ValueError("Mistral artifact inventory is invalid")
        return self


def validate_mistral_manifest_path(value: str) -> None:
    path = PurePosixPath(value)
    if (
        path.parts[:1] != ("configs",)
        or value not in {path.as_posix(), f"./{path.as_posix()}"}
        or path.suffix != ".json"
        or any(part == ".." or part.casefold().startswith(".secrets") for part in path.parts)
        or any(character in value for character in "\\:%")
    ):
        raise MistralArtifactError("Mistral manifest must be a project-relative config JSON file")


def resolve_mistral_snapshot_path(root: Path, configured: str | Path) -> Path:
    """Check the original path components and retain them for verification at load."""
    supplied = Path(configured)
    if ".." in supplied.parts:
        raise MistralArtifactError("Mistral snapshot path cannot contain traversal")
    root = root.resolve(strict=True)
    candidate = root / supplied
    if candidate == root / "models" or not candidate.is_relative_to(root / "models"):
        raise MistralArtifactError("Mistral snapshot must be a directory inside project models")
    return require_safe_project_artifact_path(
        candidate, project_root=root, must_exist=False, require_file=False
    )


class VerifiedMistralSnapshot:
    """Bind returned bytes directly to expected hashes, including bytes used by the loader."""

    def __init__(self, root: Path, path: Path, manifest: _SnapshotManifest) -> None:
        self.root = root
        self.path = path
        self.files = {entry.filename: entry for entry in manifest.files}

    @property
    def weight_bytes(self) -> int:
        return self.files[WEIGHTS_FILE].size_bytes

    def read(self, name: str) -> bytes:
        entry = self.files.get(name)
        if entry is None:
            raise MistralArtifactError("Mistral artifact file was not reviewed")
        try:
            path = self.path / name
            if path.lstat().st_nlink != 1:
                raise MistralArtifactError("Mistral artifact must not use hard links")
            return read_bounded_project_file(
                path,
                project_root=self.root,
                max_bytes=entry.size_bytes,
                expected_bytes=entry.size_bytes,
                expected_sha256=entry.sha256,
            )
        except (OSError, ValueError):
            raise MistralArtifactError("Mistral artifact file is missing or invalid") from None

    def read_metadata(self) -> dict[str, bytes]:
        return {name: self.read(name) for name in self.files if name != WEIGHTS_FILE}


def open_mistral_snapshot(settings: ManagedEmbeddingSettings) -> VerifiedMistralSnapshot:
    """Authenticate the manifest and exact tree before reading any executable content."""

    manifest_path = settings.mistral_manifest_path
    if settings.family != MISTRAL_EMBEDDING_FAMILY or manifest_path is None:
        raise MistralArtifactError("Mistral artifact settings are required")
    try:
        validate_mistral_manifest_path(manifest_path)
        root = settings.project_root.resolve()
        encoded = read_bounded_project_file(
            root / manifest_path,
            max_bytes=_MAX_MANIFEST_BYTES,
            project_root=root,
            expected_sha256=MISTRAL_MANIFEST_SHA256,
        )
        manifest = validate_json_bounded(
            _SnapshotManifest, encoded, max_depth=MAX_STORED_JSON_DEPTH
        )
        if (manifest.repository, manifest.revision) != (settings.model, settings.revision):
            raise MistralArtifactError("Mistral artifact identity does not match its profile")
        snapshot = resolve_mistral_snapshot_path(root, settings.snapshot_path)
        checked = VerifiedMistralSnapshot(root, snapshot, manifest)
        if {entry.name for entry in snapshot.iterdir()} != checked.files.keys():
            raise MistralArtifactError("Mistral artifact inventory does not match")
        for entry in manifest.files:
            path = require_safe_project_artifact_path(
                snapshot / entry.filename, project_root=root, must_exist=True
            )
            file = path.lstat()
            if (
                not stat.S_ISREG(file.st_mode)
                or file.st_nlink != 1
                or file.st_size != entry.size_bytes
            ):
                raise MistralArtifactError("Mistral artifact inventory contains an unsafe file")
        return checked
    except (OSError, ValueError):
        raise MistralArtifactError("Mistral artifact manifest or snapshot is invalid") from None


def verify_mistral_snapshot(settings: ManagedEmbeddingSettings) -> str:
    """Verify the local bootstrap without holding the checkpoint in memory."""
    snapshot = open_mistral_snapshot(settings)
    snapshot.read_metadata()
    entry = snapshot.files[WEIGHTS_FILE]
    try:
        path = require_safe_project_artifact_path(
            snapshot.path / WEIGHTS_FILE, project_root=snapshot.root, must_exist=True
        )
        prior = path.lstat()
        digest = hashlib.sha256()
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                not os.path.samestat(prior, opened)
                or not stat.S_ISREG(opened.st_mode)
                or opened.st_nlink != 1
            ):
                raise MistralArtifactError("Mistral checkpoint changed before verification")
            # A bounded streaming buffer keeps bootstrap independent of model-sized RAM.
            remaining = entry.size_bytes
            while remaining:
                chunk = stream.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise MistralArtifactError("Mistral checkpoint ended before its pinned size")
                digest.update(chunk)
                remaining -= len(chunk)
            if stream.read(1) or digest.hexdigest() != entry.sha256:
                raise MistralArtifactError("Mistral checkpoint differs from its pinned bytes")
            current = require_safe_project_artifact_path(
                path, project_root=snapshot.root, must_exist=True
            ).lstat()
            if not os.path.samestat(opened, current) or current.st_nlink != 1:
                raise MistralArtifactError("Mistral checkpoint changed during verification")
    except (OSError, ValueError):
        raise MistralArtifactError("Mistral checkpoint could not be verified") from None
    return MISTRAL_MANIFEST_SHA256


MISTRAL_IMPLEMENTATION_FILES = (
    "cli.py",
    "config.py",
    "embedding_families.py",
    "embedding_gemma2_artifacts.py",
    "embedding_gemma2_backend.py",
    "embedding_inputs.py",
    "embedding_resources.py",
    "embedding_server.py",
    "gpu_lease.py",
    "gpu_ledger.py",
    "host_service_set.py",
    "json_depth.py",
    "knowledge_runtime.py",
    "managed_embeddings.py",
    "mistral_multimodal_embedding_artifacts.py",
    "mistral_multimodal_embedding_backend.py",
    "paths.py",
    "qwen_embedding_artifacts.py",
    "qwen_embedding_backend.py",
    "resource_admission.py",
    "resource_envelope.py",
    "resource_settings.py",
    "resources.py",
    "safe_artifact_io.py",
    "wait_limits.py",
)


def mistral_implementation_sha256() -> str:
    """Bind Mistral role evidence to the actual listener and embedding implementation."""

    digest = hashlib.sha256(bytes.fromhex(MISTRAL_MANIFEST_SHA256))
    root = Path(__file__).parent
    for name in MISTRAL_IMPLEMENTATION_FILES:
        digest.update(name.encode("ascii"))
        digest.update(b"\0")
        digest.update((root / name).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()

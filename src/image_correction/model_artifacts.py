"""Immutable artifacts for explicitly selected project-managed local services.

External service profiles do not invoke this bootstrap and must report their own
independent provenance and readiness evidence.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import re
import shutil
import stat
import sys
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path, PurePosixPath
from threading import Event, Lock, RLock, Thread
from types import ModuleType
from typing import Protocol, Self
from uuid import uuid4

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.wait_limits import bounded_wait

from .paths import ProjectPaths
from .secrets import LoadedSecret, SecretLoader

_COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40}$")
_REPOSITORY_PATTERN = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,95})/[A-Za-z0-9](?:[A-Za-z0-9._-]{0,95})$"
)
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_SAFE_SEGMENT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_MANIFEST_FILENAME = ".artifact-manifest.json"
_HUGGING_FACE_ENVIRONMENT_LOCK = RLock()
# Process-local memo of offline SHA-256 passes that succeeded, keyed by the resolved file, the
# expected digest and size, and the file's observed size and mtime_ns. A startup that checks
# one bundle through several call sites hashes each file once; a file whose size or mtime
# changed, or that is checked against a different expectation, is hashed again. Never shared
# across processes, and a first check in a process always reads the file.
_MEMO_SETTLED_NS = 2_000_000_000
_VERIFIED_FILE_LOCK = Lock()
_verified_files: set[tuple[str, str, int | None, int, int]] = set()
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}

APPROVED_QWEN_REPOSITORY = "unsloth/Qwen3.5-2B-GGUF"
# Artifact-bound application identity of the approved Qwen VLM: it is the managed wire
# alias, the manifest destination directory and the id stored production evidence uses.
APPROVED_QWEN_MODEL_ID = "qwen35-2b"
APPROVED_LLAMA_CPP_REPOSITORY = "ggml-org/llama.cpp"
APPROVED_QWEN_REVISION = "f6d5376be1edb4d416d56da11e5397a961aca8ae"
APPROVED_LLAMA_CPP_REVISION = "91f6a6cf361385700bbe15981f0f39909df77498"
APPROVED_LLAMA_CPP_RELEASE_TAG = "b10883"
APPROVED_LLAMA_CPP_RELEASE_MANIFEST_SHA256 = {
    ("windows", "x86_64", "cuda"): (
        "18c9cc36cd97937da8336b24dcf7d6699eccf7a3ff448d9997bd39a914897f99"
    ),
}
APPROVED_QWEN_MODEL_FILENAME = "Qwen3.5-2B-UD-Q2_K_XL.gguf"
APPROVED_QWEN_PROJECTOR_FILENAME = "mmproj-F16.gguf"
APPROVED_QWEN_MODEL_SHA256 = "dbcf28421dece9c86884f9da5a2291c8214be7920623f1fcb663ed8f58b38ccb"
APPROVED_QWEN_PROJECTOR_SHA256 = "7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7"
MAX_ARTIFACT_MANIFEST_BYTES = 1_048_576
APPROVED_QWEN_PROJECTOR_SIZE_BYTES = 668_227_264
APPROVED_QWEN_MODEL_SIZE_BYTES = 966_533_376


@dataclass(frozen=True, slots=True)
class ApprovedVlmGguf:
    """One immutable llama.cpp VLM GGUF and projector identity (decision 185).

    Artifact-bound: every field is a pinned Hub fact. A VLM selection may only name an
    identity registered below, so a configuration cannot swap weights by editing a hash.
    """

    model_id: str
    family: str
    variant: str
    quantization: str
    repository: str
    revision: str
    model_filename: str
    model_sha256: str
    model_size_bytes: int
    projector_filename: str
    projector_sha256: str
    projector_size_bytes: int


# Artifact-bound: Qwen3.8-27B (user decision 218, 2026-10-09; PM-confirmed UD-Q2_K_XL plus
# the F16 projector). The commit, sizes and SHA-256 values were read from the Hub tree API
# of unsloth/Qwen3.8-27B-GGUF; the GGUF architecture is ``qwen35`` as for Qwen3.5-2B.
APPROVED_QWEN38_27B_MODEL_ID = "qwen38-27b"
APPROVED_QWEN38_27B_REPOSITORY = "unsloth/Qwen3.8-27B-GGUF"
APPROVED_QWEN38_27B_REVISION = "4ca720788d1e01f1bff70c033e0d0028fd02e502"
APPROVED_VLM_GGUF_IDENTITIES: dict[str, ApprovedVlmGguf] = {
    APPROVED_QWEN_MODEL_ID: ApprovedVlmGguf(
        model_id=APPROVED_QWEN_MODEL_ID,
        family="qwen3.5",
        variant="2b",
        quantization="UD-Q2_K_XL",
        repository=APPROVED_QWEN_REPOSITORY,
        revision=APPROVED_QWEN_REVISION,
        model_filename=APPROVED_QWEN_MODEL_FILENAME,
        model_sha256=APPROVED_QWEN_MODEL_SHA256,
        model_size_bytes=APPROVED_QWEN_MODEL_SIZE_BYTES,
        projector_filename=APPROVED_QWEN_PROJECTOR_FILENAME,
        projector_sha256=APPROVED_QWEN_PROJECTOR_SHA256,
        projector_size_bytes=APPROVED_QWEN_PROJECTOR_SIZE_BYTES,
    ),
    APPROVED_QWEN38_27B_MODEL_ID: ApprovedVlmGguf(
        model_id=APPROVED_QWEN38_27B_MODEL_ID,
        family="qwen3.8",
        variant="27b",
        quantization="UD-Q2_K_XL",
        repository=APPROVED_QWEN38_27B_REPOSITORY,
        revision=APPROVED_QWEN38_27B_REVISION,
        model_filename="Qwen3.8-27B-UD-Q2_K_XL.gguf",
        model_sha256="fd4730dd8aad070517978752b63d530aeb1740d2283cab9fa24f1e404032ddb0",
        model_size_bytes=9_828_981_664,
        projector_filename="mmproj-F16.gguf",
        projector_sha256="cbb841a9ee0636b2ec172f5bb8df2ea8dfeb01e90fe7c6126581d662a0b4e43e",
        projector_size_bytes=927_607_488,
    ),
}


class ArtifactManifestError(ValueError):
    """Raised when artifact metadata is unsafe, incomplete, or not immutable."""


class ArtifactVerificationError(RuntimeError):
    """Raised when a local artifact set does not exactly match its manifest."""


class ArtifactBootstrapError(RuntimeError):
    """Raised when an enabled bootstrap cannot produce a verified artifact set."""


class ArtifactDownloadDisabledError(ArtifactBootstrapError):
    """Raised when required local artifacts are missing and download is disabled."""


class ArtifactLockTimeoutError(ArtifactBootstrapError):
    """Raised after bounded waiting for another bootstrap process."""


class ArtifactLockLostError(ArtifactBootstrapError):
    """Raised when the bootstrap lock may no longer be exclusively held.

    The owner stops before any irreversible step (promotion or shared-cache removal),
    because another process may already have taken the lock over as stale.
    """


class ArtifactSource(StrEnum):
    """Supported immutable repository types."""

    HUGGING_FACE = "hugging_face"
    GITHUB_RELEASE = "github_release"
    GITHUB_SOURCE = "github_source"


class ArtifactRole(StrEnum):
    """Required roles within model and native-runtime artifact sets."""

    MODEL = "model"
    MODEL_CONFIG = "model_config"
    PROCESSOR = "processor"
    TOKENIZER = "tokenizer"
    LICENSE = "license"
    DOCUMENTATION = "documentation"
    PROJECTOR = "projector"
    RUNTIME_EXECUTABLE = "runtime_executable"
    RUNTIME_LIBRARY = "runtime_library"
    RUNTIME_METADATA = "runtime_metadata"


class DownloadAuthentication(StrEnum):
    """Whether an explicitly enabled download is anonymous or authenticated."""

    ANONYMOUS = "anonymous"
    TOKEN = "token"


class RuntimeOperatingSystem(StrEnum):
    """Supported native llama.cpp operating systems."""

    WINDOWS = "windows"
    LINUX = "linux"


class RuntimeArchitecture(StrEnum):
    """Supported native CPU architectures."""

    X86_64 = "x86_64"
    AARCH64 = "aarch64"


class AcceleratorRuntime(StrEnum):
    """Native compute runtime required by a llama.cpp build."""

    CPU = "cpu"
    CUDA = "cuda"
    ROCM = "rocm"
    VULKAN = "vulkan"


@dataclass(frozen=True, slots=True)
class ArtifactPlatform:
    """Exact native platform identity used to prevent cross-platform mixing."""

    operating_system: RuntimeOperatingSystem
    architecture: RuntimeArchitecture
    accelerator: AcceleratorRuntime

    def __post_init__(self) -> None:
        if not isinstance(self.operating_system, RuntimeOperatingSystem):
            raise ArtifactManifestError("runtime operating system is invalid")
        if not isinstance(self.architecture, RuntimeArchitecture):
            raise ArtifactManifestError("runtime architecture is invalid")
        if not isinstance(self.accelerator, AcceleratorRuntime):
            raise ArtifactManifestError("accelerator runtime is invalid")
        if (
            self.accelerator is AcceleratorRuntime.ROCM
            and self.operating_system is not RuntimeOperatingSystem.LINUX
        ):
            raise ArtifactManifestError("ROCm runtime artifacts require Linux")

    def as_dict(self) -> dict[str, str]:
        return {
            "operating_system": self.operating_system.value,
            "architecture": self.architecture.value,
            "accelerator": self.accelerator.value,
        }


@dataclass(frozen=True, slots=True)
class ArtifactFile:
    """Immutable identity and integrity metadata for one repository file."""

    role: ArtifactRole
    filename: str
    sha256: str
    size_bytes: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.role, ArtifactRole):
            raise ArtifactManifestError("artifact role is invalid")
        _validate_relative_file(self.filename)
        if self.filename == _MANIFEST_FILENAME:
            raise ArtifactManifestError("artifact filename is reserved")
        if not isinstance(self.sha256, str) or not _SHA256_PATTERN.fullmatch(self.sha256):
            raise ArtifactManifestError("artifact sha256 must be lowercase hexadecimal")
        if self.size_bytes is not None and (
            type(self.size_bytes) is not int or self.size_bytes < 1
        ):
            raise ArtifactManifestError("artifact size_bytes must be positive")


@dataclass(frozen=True, slots=True)
class ArchiveMember:
    """One explicitly selected regular file extracted from a verified ZIP archive."""

    role: ArtifactRole
    member_path: str
    filename: str
    sha256: str
    size_bytes: int

    def __post_init__(self) -> None:
        _validate_relative_file(self.member_path)
        ArtifactFile(self.role, self.filename, self.sha256, self.size_bytes)

    def as_artifact_file(self) -> ArtifactFile:
        return ArtifactFile(self.role, self.filename, self.sha256, self.size_bytes)


@dataclass(frozen=True, slots=True)
class ArtifactArchive:
    """A hash-pinned remote ZIP with an explicit, bounded extraction allowlist."""

    filename: str
    sha256: str
    size_bytes: int
    members: tuple[ArchiveMember, ...]

    def __post_init__(self) -> None:
        _validate_relative_file(self.filename)
        if not self.filename.casefold().endswith(".zip"):
            raise ArtifactManifestError("runtime archive must be a ZIP file")
        if not _SHA256_PATTERN.fullmatch(self.sha256):
            raise ArtifactManifestError("archive sha256 must be lowercase hexadecimal")
        if type(self.size_bytes) is not int or self.size_bytes < 1:
            raise ArtifactManifestError("archive size_bytes must be positive")
        if not isinstance(self.members, tuple) or not self.members:
            raise ArtifactManifestError("archive requires an immutable member allowlist")
        if any(not isinstance(item, ArchiveMember) for item in self.members):
            raise ArtifactManifestError("archive members are invalid")
        member_paths = [item.member_path.casefold() for item in self.members]
        filenames = [item.filename.casefold() for item in self.members]
        if len(member_paths) != len(set(member_paths)):
            raise ArtifactManifestError("archive member paths must be unique")
        if len(filenames) != len(set(filenames)):
            raise ArtifactManifestError("archive destination filenames must be unique")


@dataclass(frozen=True, slots=True)
class ArtifactManifest:
    """Complete immutable repository snapshot needed by one local service."""

    source: ArtifactSource
    repository: str
    revision: str
    destination: str
    files: tuple[ArtifactFile, ...]
    archives: tuple[ArtifactArchive, ...] = ()
    platform: ArtifactPlatform | None = None
    weights_variant: str | None = None

    def __post_init__(self) -> None:
        if self.weights_variant is not None and (
            not isinstance(self.weights_variant, str)
            or self.weights_variant not in {"fp16", "none"}
        ):
            raise ArtifactManifestError("weights_variant must be fp16 or none")
        if not isinstance(self.source, ArtifactSource):
            raise ArtifactManifestError("artifact source is invalid")
        if not isinstance(self.repository, str) or not _REPOSITORY_PATTERN.fullmatch(
            self.repository
        ):
            raise ArtifactManifestError("repository must be an owner/name identifier")
        if not isinstance(self.revision, str) or not _COMMIT_PATTERN.fullmatch(self.revision):
            raise ArtifactManifestError("revision must be an immutable 40-character commit")
        _validate_destination(self.destination)
        if not isinstance(self.files, tuple) or not isinstance(self.archives, tuple):
            raise ArtifactManifestError("manifest file collections must be immutable tuples")
        if not self.files and not self.archives:
            raise ArtifactManifestError("manifest requires at least one file or archive")
        if any(not isinstance(item, ArtifactFile) for item in self.files):
            raise ArtifactManifestError("manifest files are invalid")
        if any(not isinstance(item, ArtifactArchive) for item in self.archives):
            raise ArtifactManifestError("manifest archives are invalid")
        installed_files = self.installed_files
        filenames = [item.filename.casefold() for item in installed_files]
        if len(filenames) != len(set(filenames)):
            raise ArtifactManifestError("manifest filenames must be unique")
        remote_filenames = [item.filename.casefold() for item in self.files]
        remote_filenames.extend(item.filename.casefold() for item in self.archives)
        if len(remote_filenames) != len(set(remote_filenames)):
            raise ArtifactManifestError("remote artifact filenames must be unique")
        runtime_roles = {
            ArtifactRole.RUNTIME_EXECUTABLE,
            ArtifactRole.RUNTIME_LIBRARY,
            ArtifactRole.RUNTIME_METADATA,
        }
        contains_runtime = any(item.role in runtime_roles for item in installed_files)
        contains_model = any(
            item.role
            in {
                ArtifactRole.MODEL,
                ArtifactRole.MODEL_CONFIG,
                ArtifactRole.PROCESSOR,
                ArtifactRole.TOKENIZER,
                ArtifactRole.LICENSE,
                ArtifactRole.DOCUMENTATION,
                ArtifactRole.PROJECTOR,
            }
            for item in installed_files
        )
        if contains_runtime and contains_model:
            raise ArtifactManifestError("model and native runtime files require separate manifests")
        if contains_runtime and not isinstance(self.platform, ArtifactPlatform):
            raise ArtifactManifestError("native runtime manifest requires an explicit platform")
        if not contains_runtime and self.platform is not None:
            raise ArtifactManifestError("model artifact manifest must remain platform-neutral")

    @property
    def sha256(self) -> str:
        """Return a deterministic digest of the complete manifest."""

        return hashlib.sha256(_canonical_json(self.as_dict())).hexdigest()

    @property
    def installed_files(self) -> tuple[ArtifactFile, ...]:
        """Return direct and extracted files expected in the promoted directory."""

        return (
            *self.files,
            *(member.as_artifact_file() for archive in self.archives for member in archive.members),
        )

    def as_dict(self) -> dict[str, object]:
        """Return canonical JSON-safe data without exposing local absolute paths."""

        return {
            **(
                {"weights_variant": self.weights_variant}
                if self.weights_variant is not None
                else {}
            ),
            "schema_version": 1,
            "source": self.source.value,
            "repository": self.repository,
            "revision": self.revision,
            "destination": self.destination,
            "platform": self.platform.as_dict() if self.platform is not None else None,
            "files": [
                {
                    "role": item.role.value,
                    "filename": item.filename,
                    "sha256": item.sha256,
                    "size_bytes": item.size_bytes,
                }
                for item in self.files
            ],
            "archives": [
                {
                    "filename": archive.filename,
                    "sha256": archive.sha256,
                    "size_bytes": archive.size_bytes,
                    "members": [
                        {
                            "role": member.role.value,
                            "member_path": member.member_path,
                            "filename": member.filename,
                            "sha256": member.sha256,
                            "size_bytes": member.size_bytes,
                        }
                        for member in archive.members
                    ],
                }
                for archive in self.archives
            ],
        }


def load_artifact_manifest(
    paths: ProjectPaths,
    configured_path: str | Path,
) -> ArtifactManifest:
    """Load one bounded trusted manifest below the project configuration root."""

    try:
        path = paths.resolve(
            configured_path,
            approved_directories={"configs"},
            require_exists=True,
        )
        raw_bytes = path.read_bytes()
        if len(raw_bytes) > MAX_ARTIFACT_MANIFEST_BYTES:
            raise ArtifactManifestError("artifact manifest exceeds its size limit")
        raw = loads_bounded(raw_bytes, max_depth=MAX_STORED_JSON_DEPTH)
        if not isinstance(raw, dict) or set(raw) - {"weights_variant"} != {
            "schema_version",
            "source",
            "repository",
            "revision",
            "destination",
            "platform",
            "files",
            "archives",
        }:
            raise ArtifactManifestError("artifact manifest root is invalid")
        if raw["schema_version"] != 1:
            raise ArtifactManifestError("artifact manifest schema is unsupported")
        platform_data = raw["platform"]
        platform_value = None
        if platform_data is not None:
            if not isinstance(platform_data, dict) or set(platform_data) != {
                "operating_system",
                "architecture",
                "accelerator",
            }:
                raise ArtifactManifestError("artifact platform is invalid")
            platform_value = ArtifactPlatform(
                RuntimeOperatingSystem(platform_data["operating_system"]),
                RuntimeArchitecture(platform_data["architecture"]),
                AcceleratorRuntime(platform_data["accelerator"]),
            )
        files = tuple(_artifact_file_from_json(item) for item in raw["files"])
        archives = tuple(_artifact_archive_from_json(item) for item in raw["archives"])
        return ArtifactManifest(
            source=ArtifactSource(raw["source"]),
            repository=raw["repository"],
            revision=raw["revision"],
            destination=raw["destination"],
            files=files,
            archives=archives,
            weights_variant=raw.get("weights_variant"),
            platform=platform_value,
        )
    except ArtifactManifestError:
        raise
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise ArtifactManifestError("artifact manifest could not be loaded safely") from None


def _artifact_file_from_json(raw: object) -> ArtifactFile:
    if not isinstance(raw, dict) or set(raw) != {
        "role",
        "filename",
        "sha256",
        "size_bytes",
    }:
        raise ArtifactManifestError("artifact file entry is invalid")
    return ArtifactFile(
        role=ArtifactRole(raw["role"]),
        filename=raw["filename"],
        sha256=raw["sha256"],
        size_bytes=raw["size_bytes"],
    )


def _artifact_archive_from_json(raw: object) -> ArtifactArchive:
    if not isinstance(raw, dict) or set(raw) != {
        "filename",
        "sha256",
        "size_bytes",
        "members",
    }:
        raise ArtifactManifestError("artifact archive entry is invalid")
    members = raw["members"]
    if not isinstance(members, list):
        raise ArtifactManifestError("artifact archive members are invalid")
    return ArtifactArchive(
        filename=raw["filename"],
        sha256=raw["sha256"],
        size_bytes=raw["size_bytes"],
        members=tuple(_archive_member_from_json(item) for item in members),
    )


def _archive_member_from_json(raw: object) -> ArchiveMember:
    if not isinstance(raw, dict) or set(raw) != {
        "role",
        "member_path",
        "filename",
        "sha256",
        "size_bytes",
    }:
        raise ArtifactManifestError("archive member entry is invalid")
    return ArchiveMember(
        role=ArtifactRole(raw["role"]),
        member_path=raw["member_path"],
        filename=raw["filename"],
        sha256=raw["sha256"],
        size_bytes=raw["size_bytes"],
    )


def approved_vlm_gguf_identity(model_id: str) -> ApprovedVlmGguf:
    """Return one registered VLM identity; an unknown id is refused, never defaulted."""

    identity = APPROVED_VLM_GGUF_IDENTITIES.get(model_id)
    if identity is None:
        raise ArtifactManifestError("VLM model id is not an approved GGUF identity")
    return identity


def approved_qwen_manifest(model_id: str = APPROVED_QWEN_MODEL_ID) -> ArtifactManifest:
    """Build the approved same-revision VLM GGUF and F16 projector manifest.

    The default keeps the Qwen3.5-2B pair; another registered identity (Qwen3.8-27B) is
    selected only by its own canonical model id.
    """

    identity = approved_vlm_gguf_identity(model_id)
    return ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository=identity.repository,
        revision=identity.revision,
        destination=f"models/{identity.model_id}",
        files=(
            ArtifactFile(
                role=ArtifactRole.MODEL,
                filename=identity.model_filename,
                sha256=identity.model_sha256,
                size_bytes=identity.model_size_bytes,
            ),
            ArtifactFile(
                role=ArtifactRole.PROJECTOR,
                filename=identity.projector_filename,
                sha256=identity.projector_sha256,
                size_bytes=identity.projector_size_bytes,
            ),
        ),
    )


def relocate_artifact_manifest(
    paths: ProjectPaths,
    manifest: ArtifactManifest,
    configured_directory: str | Path,
) -> ArtifactManifest:
    """Rebind only an approved manifest destination to a project-local directory.

    Callers must validate the source manifest's immutable repository, revision,
    filenames, sizes, and hashes before relocation. The returned manifest keeps
    that complete allowlist and changes only where the verified files live.
    """

    directory = paths.resolve(configured_directory, approved_directories={"models"})
    relative = directory.relative_to(paths.root).as_posix()
    return replace(manifest, destination=relative)


def relocate_manifest_for_files(
    paths: ProjectPaths,
    manifest: ArtifactManifest,
    configured_files: tuple[str | Path, ...],
) -> ArtifactManifest:
    """Relocate a flat manifest after binding every configured file exactly.

    This is intended for GGUF bundles whose public configuration exposes file
    paths rather than a snapshot directory. It rejects renamed files, split
    directories, and any project-root escape before bootstrap or verification.
    """

    if manifest.archives or any("/" in item.filename for item in manifest.files):
        raise ArtifactManifestError("file-path relocation requires a flat manifest")
    if len(configured_files) != len(manifest.files):
        raise ArtifactManifestError("configured artifact file count does not match manifest")
    resolved = tuple(
        paths.resolve(item, approved_directories={"models"}) for item in configured_files
    )
    parents = {item.parent for item in resolved}
    if len(parents) != 1:
        raise ArtifactManifestError("configured artifact files must share one directory")
    if tuple(item.name for item in resolved) != tuple(item.filename for item in manifest.files):
        raise ArtifactManifestError("configured artifact filenames do not match the pinned set")
    return relocate_artifact_manifest(paths, manifest, resolved[0].parent)


class OfflineArtifactDownloader:
    """An explicit offline capability: every acquisition request is refused."""

    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise ArtifactDownloadDisabledError("Artifact acquisition is disabled.")


class _RejectingArtifactDownloader:
    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise AssertionError("offline artifact verification must not download")


def verify_qwen_artifact_pair(
    paths: ProjectPaths,
    model_path: str | Path,
    projector_path: str | Path,
    *,
    model_id: str = APPROVED_QWEN_MODEL_ID,
    bootstrapper: ArtifactBootstrapper | None = None,
) -> VerifiedArtifactSet:
    """Verify one registered VLM GGUF/projector pair at configured file paths."""

    manifest = relocate_manifest_for_files(
        paths,
        approved_qwen_manifest(model_id),
        (model_path, projector_path),
    )
    verifier = bootstrapper or ArtifactBootstrapper(
        paths,
        _RejectingArtifactDownloader(),
        policy=DownloadPolicy(enabled=False),
    )
    if verifier.paths.root != paths.root or verifier.policy.enabled:
        raise ValueError("Qwen offline verifier is not isolated")
    return verifier.verify(manifest)


def approved_llama_cpp_manifest(
    files: tuple[ArtifactFile, ...],
    platform: ArtifactPlatform,
    archives: tuple[ArtifactArchive, ...] = (),
    *,
    source: ArtifactSource = ArtifactSource.GITHUB_RELEASE,
) -> ArtifactManifest:
    """Build an official llama.cpp runtime manifest after platform files are pinned."""

    if not isinstance(platform, ArtifactPlatform):
        raise ArtifactManifestError("llama.cpp manifest requires an explicit platform")
    if not isinstance(source, ArtifactSource) or source not in {
        ArtifactSource.GITHUB_RELEASE,
        ArtifactSource.GITHUB_SOURCE,
    }:
        raise ArtifactManifestError("llama.cpp manifest source is invalid")
    installed_files = (
        *files,
        *(member.as_artifact_file() for archive in archives for member in archive.members),
    )
    if sum(item.role is ArtifactRole.RUNTIME_EXECUTABLE for item in installed_files) != 1:
        raise ArtifactManifestError("llama.cpp manifest requires one runtime executable")
    if any(
        item.role
        not in {
            ArtifactRole.RUNTIME_EXECUTABLE,
            ArtifactRole.RUNTIME_LIBRARY,
            ArtifactRole.RUNTIME_METADATA,
        }
        for item in installed_files
    ):
        raise ArtifactManifestError("llama.cpp manifest contains a non-runtime artifact")
    executable = next(
        item for item in installed_files if item.role is ArtifactRole.RUNTIME_EXECUTABLE
    )
    if (
        platform.operating_system is RuntimeOperatingSystem.WINDOWS
        and not executable.filename.casefold().endswith(".exe")
    ):
        raise ArtifactManifestError("Windows runtime executable must use the .exe suffix")
    if (
        platform.operating_system is RuntimeOperatingSystem.LINUX
        and executable.filename.casefold().endswith(".exe")
    ):
        raise ArtifactManifestError("Linux runtime executable cannot use the .exe suffix")
    return ArtifactManifest(
        source=source,
        repository=APPROVED_LLAMA_CPP_REPOSITORY,
        revision=APPROVED_LLAMA_CPP_REVISION,
        destination=(
            "models/llama.cpp/"
            f"{platform.operating_system.value}-{platform.architecture.value}-"
            f"{platform.accelerator.value}-{APPROVED_LLAMA_CPP_RELEASE_TAG}"
        ),
        files=files,
        archives=archives,
        platform=platform,
    )


@dataclass(frozen=True, slots=True, repr=False)
class DownloadPolicy:
    """Explicit bootstrap permission; enabled downloads are anonymous by default."""

    enabled: bool = False
    authentication: DownloadAuthentication = DownloadAuthentication.ANONYMOUS
    token_path: str | Path | None = None

    def __repr__(self) -> str:
        return (
            "DownloadPolicy("
            f"enabled={self.enabled!r}, authentication={self.authentication!r}, "
            "token_path=<redacted>)"
        )

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool:
            raise ValueError("download enabled must be boolean")
        if not isinstance(self.authentication, DownloadAuthentication):
            raise ValueError("download authentication is invalid")
        if self.authentication is DownloadAuthentication.TOKEN:
            if not self.enabled or self.token_path is None:
                raise ValueError("authenticated download requires enabled policy and token_path")
        elif self.token_path is not None:
            raise ValueError("anonymous download cannot configure a token_path")


@dataclass(frozen=True, slots=True, repr=False)
class ArtifactDownloadRequest:
    """One bounded file acquisition request with a redacted optional credential."""

    source: ArtifactSource
    repository: str
    revision: str
    artifact: ArtifactFile | ArtifactArchive
    project_root: Path
    destination_file: Path
    cache_directory: Path
    token: LoadedSecret | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.source, ArtifactSource):
            raise ArtifactManifestError("download source is invalid")
        if not isinstance(self.repository, str) or not _REPOSITORY_PATTERN.fullmatch(
            self.repository
        ):
            raise ArtifactManifestError("download repository is invalid")
        if not isinstance(self.revision, str) or not _COMMIT_PATTERN.fullmatch(self.revision):
            raise ArtifactManifestError("download revision must be immutable")
        if not isinstance(self.artifact, (ArtifactFile, ArtifactArchive)):
            raise ArtifactManifestError("download artifact is invalid")
        if self.token is not None and not isinstance(self.token, LoadedSecret):
            raise ArtifactManifestError("download credential is invalid")
        paths = ProjectPaths(self.project_root)
        destination = paths.resolve(
            self.destination_file,
            approved_directories={".tmp"},
        )
        cache = paths.resolve(
            self.cache_directory,
            approved_directories={".cache"},
        )
        object.__setattr__(self, "project_root", paths.root)
        object.__setattr__(self, "destination_file", destination)
        object.__setattr__(self, "cache_directory", cache)

    def __repr__(self) -> str:
        return (
            "ArtifactDownloadRequest("
            f"source={self.source!r}, repository={self.repository!r}, "
            f"revision={self.revision!r}, artifact={self.artifact!r}, "
            "destination_file=<project-local>, cache_directory=<project-local>, "
            "token=<redacted>)"
        )


class ArtifactDownloader(Protocol):
    """Concrete acquisition boundary used only by explicit bootstrap operations."""

    def download(self, request: ArtifactDownloadRequest) -> Path:
        """Download exactly one manifest file and return its staged local path."""


@dataclass(frozen=True, slots=True)
class HuggingFaceHubDownloader:
    """Download pinned Hugging Face files into project-owned cache and staging."""

    module_loader: Callable[[], ModuleType] = field(
        default=lambda: importlib.import_module("huggingface_hub"),
        repr=False,
        compare=False,
    )

    def download(self, request: ArtifactDownloadRequest) -> Path:
        if request.source is not ArtifactSource.HUGGING_FACE:
            raise ArtifactBootstrapError("downloader does not support this artifact source")
        request.cache_directory.mkdir(parents=True, exist_ok=True)
        request.destination_file.parent.mkdir(parents=True, exist_ok=True)
        partial: Path | None = None
        try:
            with _scoped_hugging_face_environment(request):
                try:
                    module = self.module_loader()
                    download = module.hf_hub_download
                except (ImportError, AttributeError):
                    raise ArtifactBootstrapError(
                        "The pinned huggingface_hub dependency is required for bootstrap."
                    ) from None
                with _scoped_hugging_face_constants(module, request.cache_directory):
                    cached = Path(
                        download(
                            repo_id=request.repository,
                            filename=request.artifact.filename,
                            repo_type="model",
                            revision=request.revision,
                            cache_dir=request.cache_directory,
                            token=request.token.value if request.token is not None else None,
                            force_download=False,
                            local_files_only=False,
                        )
                    )
            cached_resolved = cached.resolve(strict=True)
            _require_below(request.cache_directory, cached_resolved)
            partial = request.destination_file.with_name(
                f".{request.destination_file.name}.{uuid4().hex}.part"
            )
            shutil.copyfile(cached_resolved, partial)
            os.replace(partial, request.destination_file)
        except ArtifactBootstrapError:
            raise
        except Exception:
            raise ArtifactBootstrapError("Hugging Face artifact download failed.") from None
        finally:
            if partial is not None:
                partial.unlink(missing_ok=True)
        return request.destination_file


@contextmanager
def _scoped_hugging_face_environment(
    request: ArtifactDownloadRequest,
) -> Iterator[None]:
    """Keep Hub, Xet, asset and temporary caches inside this project."""

    project_temp = request.project_root / ".tmp" / "huggingface"
    locations = {
        "HF_HOME": request.cache_directory / "home",
        "HF_HUB_CACHE": request.cache_directory,
        "HUGGINGFACE_HUB_CACHE": request.cache_directory,
        "HF_XET_CACHE": request.cache_directory / "xet",
        "HF_ASSETS_CACHE": request.cache_directory / "assets",
        "XDG_CACHE_HOME": request.cache_directory / "xdg",
        "TEMP": project_temp,
        "TMP": project_temp,
        "TMPDIR": project_temp,
    }
    for path in locations.values():
        path.mkdir(parents=True, exist_ok=True)
        _require_below(request.project_root, path.resolve(strict=True))
    with _HUGGING_FACE_ENVIRONMENT_LOCK:
        previous = {name: os.environ.get(name) for name in locations}
        os.environ.update({name: str(path) for name, path in locations.items()})
        disable_xet = os.environ.get("HF_HUB_DISABLE_XET")
        os.environ["HF_HUB_DISABLE_XET"] = "1"
        try:
            yield
        finally:
            for name, value in previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
            if disable_xet is None:
                os.environ.pop("HF_HUB_DISABLE_XET", None)
            else:
                os.environ["HF_HUB_DISABLE_XET"] = disable_xet


@contextmanager
def _scoped_hugging_face_constants(
    module: ModuleType,
    cache_directory: Path,
) -> Iterator[None]:
    """Override already-imported Hub constants while the global env lock is held."""

    constants = getattr(module, "constants", None)
    if constants is None:
        module_name = getattr(module, "__name__", "")
        if module_name == "huggingface_hub":
            try:
                constants = importlib.import_module("huggingface_hub.constants")
            except ImportError:
                constants = None
    replacements = {
        "HF_HOME": cache_directory / "home",
        "HF_HUB_CACHE": cache_directory,
        "HUGGINGFACE_HUB_CACHE": cache_directory,
        "HF_XET_CACHE": cache_directory / "xet",
        "HF_ASSETS_CACHE": cache_directory / "assets",
        "HF_HUB_DISABLE_XET": True,
    }
    previous: dict[str, object] = {}
    if constants is not None:
        for name, value in replacements.items():
            if hasattr(constants, name):
                previous[name] = getattr(constants, name)
                setattr(constants, name, str(value) if isinstance(value, Path) else value)
    try:
        yield
    finally:
        if constants is not None:
            for name, value in previous.items():
                setattr(constants, name, value)


@dataclass(frozen=True, slots=True)
class GitHubReleaseDownloader:
    """Download one hash-pinned official release asset without ambient proxies."""

    release_tag: str
    timeout_seconds: float
    module_loader: Callable[[], ModuleType] = field(
        default=lambda: importlib.import_module("httpx"),
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        if not re.fullmatch(r"b[0-9]+", self.release_tag):
            raise ValueError("GitHub release tag is invalid")
        if (
            not isinstance(self.timeout_seconds, (int, float))
            or isinstance(self.timeout_seconds, bool)
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("GitHub download timeout is invalid")

    def download(self, request: ArtifactDownloadRequest) -> Path:
        if request.source is not ArtifactSource.GITHUB_RELEASE:
            raise ArtifactBootstrapError("downloader does not support this artifact source")
        if request.token is not None:
            raise ArtifactBootstrapError("GitHub release download does not accept a credential")
        if request.artifact.size_bytes is None:
            raise ArtifactBootstrapError("GitHub release asset requires an exact size")
        request.destination_file.parent.mkdir(parents=True, exist_ok=True)
        partial = request.destination_file.with_name(
            f".{request.destination_file.name}.{uuid4().hex}.download"
        )
        url = (
            f"https://github.com/{request.repository}/releases/download/"
            f"{self.release_tag}/{request.artifact.filename}"
        )
        try:
            module = self.module_loader()
            client_type = module.Client
            with (
                client_type(
                    follow_redirects=True,
                    trust_env=False,
                    timeout=self.timeout_seconds,
                ) as client,
                client.stream("GET", url) as response,
            ):
                response.raise_for_status()
                final_url = response.url
                if final_url.scheme != "https" or final_url.host not in {
                    "github.com",
                    "objects.githubusercontent.com",
                    "release-assets.githubusercontent.com",
                }:
                    raise ArtifactBootstrapError(
                        "GitHub release redirect left the approved origins"
                    )
                digest = hashlib.sha256()
                size = 0
                with partial.open("xb") as handle:
                    for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                        size += len(chunk)
                        if size > request.artifact.size_bytes:
                            raise ArtifactVerificationError(
                                "GitHub release asset exceeded its expected size"
                            )
                        digest.update(chunk)
                        handle.write(chunk)
            if size != request.artifact.size_bytes:
                raise ArtifactVerificationError(
                    "GitHub release asset size did not match its manifest"
                )
            if digest.hexdigest() != request.artifact.sha256:
                raise ArtifactVerificationError(
                    "GitHub release asset sha256 did not match its manifest"
                )
            os.replace(partial, request.destination_file)
        except (ArtifactBootstrapError, ArtifactVerificationError):
            raise
        except Exception:
            raise ArtifactBootstrapError("GitHub release artifact download failed") from None
        finally:
            partial.unlink(missing_ok=True)
        return request.destination_file


@dataclass(frozen=True, slots=True)
class VerifiedArtifactSet:
    """A complete local artifact set whose files passed manifest verification."""

    manifest: ArtifactManifest
    manifest_sha256: str
    directory: Path
    files: tuple[Path, ...]
    downloaded: bool


# Protocol-bound (platform adapter): errors from the exclusive lock-file create that
# mean "another holder owns or is releasing it". On Windows, creating a file whose
# previous instance was just unlinked while still open elsewhere fails with
# ERROR_ACCESS_DENIED (``PermissionError``, EACCES) until the delete completes
# (WP12-A1 QA round 3 P3-C). Elsewhere a PermissionError is a real setup error.
_EXCLUSIVE_CREATE_BUSY_ERRORS: tuple[type[OSError], ...] = (
    (FileExistsError, PermissionError) if os.name == "nt" else (FileExistsError,)
)


class InterProcessArtifactLock:
    """Exclusive file lock with bounded waiting and heartbeat-based stale recovery.

    A waiter removes the lock file once its mtime is ``stale_after_seconds`` old, so
    the owner refreshes the mtime every heartbeat interval. A transient ``OSError`` or
    an unreadable payload does not stop the heartbeat: it retries on the next interval.
    The owner treats the lock as lost when the file names another token or is gone, or
    when no refresh has succeeded for ``stale_after_seconds`` minus one interval, which
    is before any waiter can see the file as stale. ``ensure_held`` then raises
    :class:`ArtifactLockLostError`, so the caller aborts before an irreversible step;
    ``still_held`` answers the same question without raising, for cleanup paths.

    Clock assumption: a waiter judges staleness from the file mtime against wall-clock
    time (``time.time``), while the owner measures its refresh budget with a monotonic
    clock. The one-interval margin covers scheduling delay, not clock disagreement:
    owner and waiters must share one host clock (or a filesystem whose mtimes track it),
    and a large wall-clock step can make a live lock look stale to a waiter.
    """

    def __init__(
        self,
        path: Path,
        *,
        timeout_seconds: float,
        stale_after_seconds: float,
        poll_interval_seconds: float,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if (
            any(
                not math.isfinite(value)
                for value in (timeout_seconds, stale_after_seconds, poll_interval_seconds)
            )
            or timeout_seconds < 0
            or not 0 < poll_interval_seconds < stale_after_seconds
        ):
            raise ValueError("lock timing values are invalid")
        if not callable(monotonic):
            raise ValueError("lock clock is invalid")
        self._path = path
        self._timeout = timeout_seconds
        self._stale_after = stale_after_seconds
        self._poll = poll_interval_seconds
        self._monotonic = monotonic
        # One configured coordination cadence for acquisition polling and heartbeats.
        self._interval = poll_interval_seconds
        # Refresh budget: one interval short of the stale age (safety-bound margin).
        self._refresh_budget = stale_after_seconds - self._interval
        self._token = uuid4().hex
        self._stop = Event()
        self._lost = Event()
        self._last_refresh = 0.0
        self._heartbeat: Thread | None = None

    def __enter__(self) -> Self:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self._timeout
        while True:
            try:
                descriptor = os.open(
                    self._path,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
            except _EXCLUSIVE_CREATE_BUSY_ERRORS:
                # No descriptor was created, so the lock is not held; wait and retry
                # within the same deadline. A persistent permission problem therefore
                # still fails closed with the timeout below.
                self._remove_if_stale()
                if time.monotonic() >= deadline:
                    raise ArtifactLockTimeoutError(
                        "Timed out waiting for the artifact bootstrap lock."
                    ) from None
                time.sleep(bounded_wait(min(self._poll, max(0.0, deadline - time.monotonic()))))
                continue
            try:
                payload = json.dumps({"pid": os.getpid(), "token": self._token}).encode("utf-8")
                os.write(descriptor, payload)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            self._last_refresh = self._monotonic()
            self._heartbeat = Thread(target=self._heartbeat_loop, daemon=True)
            self._heartbeat.start()
            return self

    def __exit__(self, _type: object, _value: object, _traceback: object) -> None:
        self._stop.set()
        if self._heartbeat is not None:
            # The stale age is a profile value; the platform cap keeps a huge finite one valid.
            self._heartbeat.join(timeout=bounded_wait(self._stale_after))
        try:
            payload = loads_bounded(
                self._path.read_text(encoding="utf-8"), max_depth=MAX_STORED_JSON_DEPTH
            )
            if payload.get("token") == self._token:
                self._path.unlink(missing_ok=True)
        except JsonDepthError:
            self._lost.set()
            if _type is None:
                raise ArtifactLockLostError("artifact lock nesting is invalid") from None
        except (OSError, UnicodeError, ValueError, AttributeError):
            return

    @property
    def lost(self) -> bool:
        """True once exclusive ownership can no longer be assumed."""

        return self._lost.is_set()

    def ensure_held(self) -> None:
        """Raise :class:`ArtifactLockLostError` unless the lock is still exclusively held.

        Call it immediately before an irreversible step. Ownership is assumed only while
        the last successful refresh is inside the refresh budget and the file, when it
        can be read, still names this owner's token.
        """

        self._expire_refresh_budget()
        if not self._lost.is_set():
            self._read_owner()
        if self._lost.is_set():
            raise ArtifactLockLostError(
                "The artifact bootstrap lock was lost; the bootstrap stopped before promotion."
            )

    def still_held(self) -> bool:
        """Return True only while the lock is provably still held.

        Stricter than :meth:`ensure_held`: an unreadable lock file also counts as not
        held, so a cleanup that touches shared state is skipped when in doubt.
        Integrity failures mark ownership lost. During exception cleanup they return
        False to preserve the active exception; otherwise they raise a typed refusal.
        """

        unwinding = sys.exception() is not None
        self._expire_refresh_budget()
        if self._lost.is_set():
            return False
        try:
            return self._read_owner()
        except ArtifactLockLostError:
            self._lost.set()
            if unwinding:
                return False
            raise

    def _expire_refresh_budget(self) -> None:
        if not self._lost.is_set() and (
            self._monotonic() - self._last_refresh >= self._refresh_budget
        ):
            self._lost.set()

    def _read_owner(self) -> bool:
        """Return True when the file names this owner; mark the lock lost otherwise.

        A transient read failure returns False without marking the lock lost.
        """

        try:
            payload = loads_bounded(
                self._path.read_text(encoding="utf-8"), max_depth=MAX_STORED_JSON_DEPTH
            )
        except JsonDepthError:
            self._lost.set()
            raise ArtifactLockLostError("artifact lock nesting is invalid") from None
        except FileNotFoundError:
            self._lost.set()
            return False
        except (OSError, UnicodeError, ValueError):
            return False
        if not isinstance(payload, dict) or payload.get("token") != self._token:
            self._lost.set()
            return False
        return True

    def _heartbeat_tick(self) -> bool:
        """Refresh the lock once; return False when the heartbeat must stop."""

        if self._lost.is_set():
            return False
        if self._read_owner():
            try:
                # ``os.utime`` never recreates a removed file, unlike ``Path.touch``.
                os.utime(self._path)
            except FileNotFoundError:
                self._lost.set()
                return False
            except OSError:
                pass
            else:
                self._last_refresh = self._monotonic()
                return True
        if self._lost.is_set():
            return False
        if self._monotonic() - self._last_refresh >= self._refresh_budget:
            self._lost.set()
            return False
        return True

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(bounded_wait(self._interval)):
            try:
                held = self._heartbeat_tick()
            except ArtifactLockLostError:
                self._lost.set()
                return
            if not held:
                return

    def _remove_if_stale(self) -> None:
        try:
            first_mtime = self._path.stat().st_mtime
            if time.time() - first_mtime < self._stale_after:
                return
            if self._path.stat().st_mtime != first_mtime:
                return
            self._path.unlink(missing_ok=True)
        except OSError:
            return


@dataclass(slots=True)
class ArtifactBootstrapper:
    """Verify or explicitly acquire one complete manifest with atomic promotion."""

    paths: ProjectPaths
    downloader: ArtifactDownloader
    policy: DownloadPolicy = field(default_factory=DownloadPolicy)
    secret_loader: SecretLoader | None = None
    target_platform: ArtifactPlatform | None = None
    # Wait for another holder of the acquisition lock, from
    # ``model_setup.bootstrap_lock_timeout_seconds`` (R2 WP12-A1 QA P3-9). ``None``
    # suffices for verification; acquisition then fails closed before taking the lock.
    lock_timeout_seconds: float | None = None
    # Crash-recovery age of the acquisition lock, from ``model_setup.bootstrap_stale_lock_seconds``
    # (R2 WP12-A1). ``None`` suffices for verification; acquisition then fails closed
    # before taking the lock.
    stale_lock_seconds: float | None = None
    # Absence permits offline verification only; acquisition requires explicit setup budgets.
    lock_poll_seconds: float | None = None
    max_extracted_bytes: int | None = None

    def __post_init__(self) -> None:
        if self.policy.authentication is DownloadAuthentication.TOKEN:
            if self.secret_loader is None:
                raise ValueError("authenticated download requires a secret loader")
            if self.secret_loader.paths.root != self.paths.root:
                raise ValueError("secret loader must use the same project root")
        timing: list[object] = []
        if self.lock_poll_seconds is not None:
            timing.append(self.lock_poll_seconds)
        if self.lock_timeout_seconds is not None:
            timing.append(self.lock_timeout_seconds)
        if self.stale_lock_seconds is not None:
            timing.append(self.stale_lock_seconds)
        for value in timing:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("bootstrap timing values must be numeric")
        stale = self.stale_lock_seconds
        wait = self.lock_timeout_seconds
        if (
            (wait is not None and (wait < 0 or not math.isfinite(wait)))
            or (
                self.lock_poll_seconds is not None
                and (self.lock_poll_seconds <= 0 or not math.isfinite(self.lock_poll_seconds))
            )
            or (stale is not None and (stale <= 0 or not math.isfinite(stale)))
        ):
            raise ValueError("bootstrap timing values are invalid")
        if (
            stale is not None
            and self.lock_poll_seconds is not None
            and stale <= self.lock_poll_seconds
        ):
            raise ValueError(
                "bootstrap timing values must leave a positive heartbeat refresh budget"
            )
        if self.max_extracted_bytes is not None and (
            type(self.max_extracted_bytes) is not int or self.max_extracted_bytes < 1
        ):
            raise ValueError("max_extracted_bytes must be positive")

    def ensure(self, manifest: ArtifactManifest) -> VerifiedArtifactSet:
        """Return verified local files, or bootstrap only under explicit policy."""

        self._validate_target_platform(manifest)
        destination = self.paths.resolve(manifest.destination, approved_directories={"models"})
        try:
            return self.verify(manifest, downloaded=False)
        except ArtifactVerificationError:
            try:
                return self._adopt_exact_local_files(manifest)
            except ArtifactVerificationError:
                if not self.policy.enabled:
                    raise ArtifactDownloadDisabledError(
                        "Required model artifacts are missing or invalid and download is disabled."
                    ) from None
                if self._configured_destination_has_content(manifest):
                    raise ArtifactBootstrapError(
                        "Configured local model artifacts are invalid; refusing to replace them."
                    ) from None

        bootstrap_root = self.paths.resolve(".tmp/model-bootstrap", approved_directories={".tmp"})
        cache_directory = self.paths.resolve(
            f".cache/models/{manifest.sha256}", approved_directories={".cache"}
        )
        if self.stale_lock_seconds is None:
            raise ArtifactBootstrapError("Artifact acquisition requires a configured lock age.")
        if self.lock_timeout_seconds is None:
            raise ArtifactBootstrapError("Artifact acquisition requires a configured lock wait.")
        if self.lock_poll_seconds is None or self.max_extracted_bytes is None:
            raise ArtifactBootstrapError(
                "Artifact acquisition requires configured poll and extraction budgets."
            )
        lock = InterProcessArtifactLock(
            bootstrap_root / "locks" / f"{manifest.sha256}.lock",
            timeout_seconds=float(self.lock_timeout_seconds),
            stale_after_seconds=float(self.stale_lock_seconds),
            poll_interval_seconds=float(self.lock_poll_seconds),
        )
        with lock:
            try:
                return self.verify(manifest, downloaded=False)
            except ArtifactVerificationError:
                pass
            staging_parent = bootstrap_root / "staging"
            staging_parent.mkdir(parents=True, exist_ok=True)
            if self._cleanup_interrupted(staging_parent, manifest.sha256):
                shutil.rmtree(cache_directory, ignore_errors=True)
            staging = staging_parent / f"{manifest.sha256}-{uuid4().hex}.part"
            staging.mkdir()
            backup: Path | None = None
            try:
                token = self._load_token()
                for artifact in manifest.files:
                    request = self._download_request(
                        manifest,
                        artifact,
                        staging / Path(*PurePosixPath(artifact.filename).parts),
                        cache_directory,
                        token,
                    )
                    _verify_file(request.destination_file, artifact, staging)
                archive_staging = staging / ".downloads"
                for archive in manifest.archives:
                    request = self._download_request(
                        manifest,
                        archive,
                        archive_staging / Path(*PurePosixPath(archive.filename).parts),
                        cache_directory,
                        token,
                    )
                    _verify_file(request.destination_file, archive, staging)
                    _extract_verified_zip(
                        request.destination_file,
                        archive,
                        staging,
                        max_extracted_bytes=self.max_extracted_bytes,
                    )
                if archive_staging.exists():
                    shutil.rmtree(archive_staging)
                _write_manifest_marker(staging, manifest)
                _verify_directory(staging, manifest, require_marker=True)

                # Promotion replaces the configured destination; never do it after the
                # lock may have been taken over by another bootstrap.
                lock.ensure_held()
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    backup = staging_parent / f"{manifest.sha256}-{uuid4().hex}.previous"
                    os.replace(destination, backup)
                try:
                    os.replace(staging, destination)
                except BaseException:
                    if backup is not None and not destination.exists():
                        os.replace(backup, destination)
                    raise
                if backup is not None:
                    shutil.rmtree(backup, ignore_errors=True)
                return self.verify(manifest, downloaded=True)
            except BaseException as error:
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
                if lock.still_held():
                    # The shared download cache belongs to the lock owner. Once the lock
                    # is lost, whatever the error, another bootstrap may be using it.
                    shutil.rmtree(cache_directory, ignore_errors=True)
                if isinstance(
                    error,
                    (
                        ArtifactBootstrapError,
                        ArtifactManifestError,
                        ArtifactVerificationError,
                        KeyboardInterrupt,
                        SystemExit,
                    ),
                ):
                    raise
                raise ArtifactBootstrapError("Artifact bootstrap failed.") from None

    def verify(
        self,
        manifest: ArtifactManifest,
        *,
        downloaded: bool = False,
    ) -> VerifiedArtifactSet:
        """Verify provenance, completeness, sizes, and SHA-256 digests."""

        self._validate_target_platform(manifest)
        destination = self.paths.resolve(manifest.destination, approved_directories={"models"})
        files = _verify_directory(destination, manifest, require_marker=True)
        return VerifiedArtifactSet(
            manifest=manifest,
            manifest_sha256=manifest.sha256,
            directory=destination,
            files=files,
            downloaded=downloaded,
        )

    def _load_token(self) -> LoadedSecret | None:
        if self.policy.authentication is DownloadAuthentication.ANONYMOUS:
            return None
        assert self.secret_loader is not None
        assert self.policy.token_path is not None
        return self.secret_loader.load(self.policy.token_path)

    def _adopt_exact_local_files(self, manifest: ArtifactManifest) -> VerifiedArtifactSet:
        """Record provenance for an exact unmarked allowlist without downloading."""

        try:
            destination = self.paths.resolve(
                manifest.destination,
                approved_directories={"models"},
            )
            files = _verify_directory(destination, manifest, require_marker=False)
            _write_manifest_marker(destination, manifest)
        except ArtifactVerificationError:
            raise
        except OSError:
            raise ArtifactBootstrapError(
                "Exact local artifacts were found but their provenance marker "
                "could not be recorded."
            ) from None
        return VerifiedArtifactSet(
            manifest=manifest,
            manifest_sha256=manifest.sha256,
            directory=destination,
            files=files,
            downloaded=False,
        )

    def _configured_destination_has_content(self, manifest: ArtifactManifest) -> bool:
        destination = self.paths.resolve(
            manifest.destination,
            approved_directories={"models"},
        )
        if not destination.exists():
            return False
        if destination.is_symlink() or not destination.is_dir():
            return True
        try:
            next(destination.iterdir())
        except StopIteration:
            return False
        except OSError:
            return True
        return True

    def _download_request(
        self,
        manifest: ArtifactManifest,
        artifact: ArtifactFile | ArtifactArchive,
        destination_file: Path,
        cache_directory: Path,
        token: LoadedSecret | None,
    ) -> ArtifactDownloadRequest:
        request = ArtifactDownloadRequest(
            source=manifest.source,
            repository=manifest.repository,
            revision=manifest.revision,
            artifact=artifact,
            project_root=self.paths.root,
            destination_file=destination_file,
            cache_directory=cache_directory,
            token=token,
        )
        try:
            returned = self.downloader.download(request)
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception:
            raise ArtifactBootstrapError("Artifact download failed.") from None
        if returned != request.destination_file:
            raise ArtifactBootstrapError("Downloader returned an unexpected staging destination.")
        return request

    def _validate_target_platform(self, manifest: ArtifactManifest) -> None:
        if manifest.platform is None:
            return
        if self.target_platform is None:
            raise ArtifactManifestError(
                "native runtime bootstrap requires an explicit target platform"
            )
        if manifest.platform != self.target_platform:
            raise ArtifactManifestError(
                "native runtime artifact platform does not match the configured target"
            )

    @staticmethod
    def _cleanup_interrupted(staging_parent: Path, manifest_sha256: str) -> bool:
        removed = False
        for candidate in staging_parent.glob(f"{manifest_sha256}-*.part"):
            if candidate.is_dir() and not candidate.is_symlink():
                shutil.rmtree(candidate)
            elif candidate.is_file() or candidate.is_symlink():
                candidate.unlink(missing_ok=True)
            removed = True
        return removed


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _validate_destination(value: str) -> None:
    if not isinstance(value, str):
        raise ArtifactManifestError("destination must be a project-relative string")
    if "\\" in value:
        raise ArtifactManifestError("destination must use portable POSIX separators")
    path = PurePosixPath(value.replace("\\", "/"))
    if (
        path.is_absolute()
        or path.parts[:1] != ("models",)
        or len(path.parts) < 2
        or ".." in path.parts
        or any(not _safe_path_segment(part) for part in path.parts)
    ):
        raise ArtifactManifestError("destination must be a safe path below models")


def _validate_relative_file(value: str) -> None:
    if not isinstance(value, str):
        raise ArtifactManifestError("artifact filename must be a string")
    if "\\" in value:
        raise ArtifactManifestError("artifact filename must use portable POSIX separators")
    path = PurePosixPath(value.replace("\\", "/"))
    if (
        path.is_absolute()
        or not path.parts
        or ".." in path.parts
        or any(not _safe_path_segment(part) for part in path.parts)
    ):
        raise ArtifactManifestError("artifact filename must be a safe relative path")


def _safe_path_segment(value: str) -> bool:
    return bool(
        _SAFE_SEGMENT_PATTERN.fullmatch(value)
        and value.rstrip(". ") == value
        and value.split(".", 1)[0].upper() not in _WINDOWS_RESERVED_NAMES
    )


def _require_below(root: Path, candidate: Path) -> None:
    try:
        candidate.relative_to(root.resolve(strict=True))
    except (OSError, ValueError):
        raise ArtifactBootstrapError("Downloader output escaped project-owned storage.") from None


def _verify_file(
    path: Path,
    artifact: ArtifactFile | ArtifactArchive,
    root: Path,
    *,
    reuse_verified: bool = False,
) -> None:
    try:
        if path.is_symlink() or not path.is_file():
            raise ArtifactVerificationError(f"artifact is missing: {artifact.filename}")
        resolved = path.resolve(strict=True)
        try:
            resolved.relative_to(root.resolve(strict=True))
        except (OSError, ValueError):
            raise ArtifactVerificationError(
                f"artifact path is unsafe: {artifact.filename}"
            ) from None
        observed = path.stat()
        if artifact.size_bytes is not None and observed.st_size != artifact.size_bytes:
            raise ArtifactVerificationError(f"artifact size mismatch: {artifact.filename}")
        memo_key = (
            str(resolved),
            artifact.sha256,
            artifact.size_bytes,
            observed.st_size,
            observed.st_mtime_ns,
        )
        if reuse_verified:
            with _VERIFIED_FILE_LOCK:
                if memo_key in _verified_files:
                    return
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != artifact.sha256:
            raise ArtifactVerificationError(f"artifact sha256 mismatch: {artifact.filename}")
        # A file modified inside the timestamp-granularity window could change again without
        # moving its mtime, so only a settled file is remembered (safety-bound).
        if reuse_verified and time.time_ns() - observed.st_mtime_ns >= _MEMO_SETTLED_NS:
            with _VERIFIED_FILE_LOCK:
                _verified_files.add(memo_key)
    except OSError:
        raise ArtifactVerificationError(f"artifact cannot be read: {artifact.filename}") from None


def _extract_verified_zip(
    archive_path: Path,
    archive: ArtifactArchive,
    destination: Path,
    *,
    max_extracted_bytes: int,
) -> None:
    expected_total = sum(member.size_bytes for member in archive.members)
    if expected_total > max_extracted_bytes:
        raise ArtifactBootstrapError("Runtime archive extraction exceeds the configured bound.")
    try:
        with zipfile.ZipFile(archive_path) as handle:
            entries: dict[str, list[zipfile.ZipInfo]] = {}
            for info in handle.infolist():
                entries.setdefault(info.filename, []).append(info)
            for member in archive.members:
                matching = entries.get(member.member_path, [])
                if len(matching) != 1:
                    raise ArtifactVerificationError(
                        f"archive member is missing or ambiguous: {member.member_path}"
                    )
                info = matching[0]
                unix_mode = info.external_attr >> 16
                if (
                    info.is_dir()
                    or info.flag_bits & 0x1
                    or stat.S_ISLNK(unix_mode)
                    or info.file_size != member.size_bytes
                ):
                    raise ArtifactVerificationError(
                        f"archive member metadata is invalid: {member.member_path}"
                    )
                target = destination / Path(*PurePosixPath(member.filename).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                partial = target.with_name(f".{target.name}.{uuid4().hex}.part")
                digest = hashlib.sha256()
                written = 0
                try:
                    with handle.open(info, "r") as source, partial.open("xb") as output:
                        while chunk := source.read(1024 * 1024):
                            written += len(chunk)
                            if written > member.size_bytes:
                                raise ArtifactVerificationError(
                                    f"archive member exceeds declared size: {member.member_path}"
                                )
                            output.write(chunk)
                            digest.update(chunk)
                        output.flush()
                        os.fsync(output.fileno())
                    if written != member.size_bytes or digest.hexdigest() != member.sha256:
                        raise ArtifactVerificationError(
                            f"archive member integrity mismatch: {member.member_path}"
                        )
                    os.replace(partial, target)
                finally:
                    partial.unlink(missing_ok=True)
    except ArtifactVerificationError:
        raise
    except (OSError, RuntimeError, zipfile.BadZipFile):
        raise ArtifactBootstrapError("Verified runtime ZIP extraction failed.") from None


def _verify_directory(
    directory: Path,
    manifest: ArtifactManifest,
    *,
    require_marker: bool,
) -> tuple[Path, ...]:
    if directory.is_symlink() or not directory.is_dir():
        raise ArtifactVerificationError("artifact directory is missing or unsafe")
    try:
        marker = directory / _MANIFEST_FILENAME
        expected_files = {
            Path(*PurePosixPath(item.filename).parts) for item in manifest.installed_files
        }
        expected_files.add(Path(_MANIFEST_FILENAME))
        expected_directories = {
            parent for item in expected_files for parent in item.parents if parent != Path(".")
        }
        for entry in directory.rglob("*"):
            relative = entry.relative_to(directory)
            if entry.is_symlink():
                raise ArtifactVerificationError("artifact directory contains a symlink")
            if entry.is_dir():
                if relative not in expected_directories:
                    raise ArtifactVerificationError(
                        "artifact directory contains an unexpected directory"
                    )
            elif not entry.is_file() or relative not in expected_files:
                raise ArtifactVerificationError("artifact directory contains an unexpected file")
        if require_marker:
            marker_data = loads_bounded(
                marker.read_text(encoding="utf-8"), max_depth=MAX_STORED_JSON_DEPTH
            )
            if marker_data != manifest.as_dict():
                raise ArtifactVerificationError("artifact manifest marker does not match")
        paths: list[Path] = []
        for artifact in manifest.installed_files:
            path = directory / Path(*PurePosixPath(artifact.filename).parts)
            _verify_file(path, artifact, directory, reuse_verified=True)
            paths.append(path)
    except (OSError, UnicodeError, ValueError):
        raise ArtifactVerificationError("artifact manifest marker is missing or invalid") from None
    return tuple(paths)


def _write_manifest_marker(directory: Path, manifest: ArtifactManifest) -> None:
    marker = directory / _MANIFEST_FILENAME
    partial = marker.with_name(f"{marker.name}.{uuid4().hex}.part")
    try:
        with partial.open("xb") as handle:
            handle.write(_canonical_json(manifest.as_dict()))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(partial, marker)
    finally:
        partial.unlink(missing_ok=True)

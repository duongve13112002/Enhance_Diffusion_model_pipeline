"""Package identity that binds managed editor evidence to one exact weight layout.

R2 P4a (D3): every base, service, HTTP and served report of a managed FLUX.2 Klein or
Qwen-Image-2.1 editor records the package it exercised: its layout, weight format,
manifest digests, source key convention and a digest of the transformer files, plus
the provider, model and runtime labels the backend serves. A loader recomputes the
identity of the configured package and refuses evidence of another one, so GGUF
evidence can never qualify a safetensors package (or the reverse).

Every value here is artifact- or protocol-bound: the pinned GGUF bundles, the pinned
model revisions, and the materialized Diffusers safetensors labels.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Final, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded

from .config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    FLUX2_KLEIN_REPOSITORY,
    FLUX2_KLEIN_REVISION,
    FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_SHA256,
    FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256,
    QWEN21_METADATA_MANIFEST_SHA256,
    QWEN21_PACKAGE_ID,
    QWEN21_REPOSITORY,
    QWEN21_REVISION,
    QWEN21_TEXT_ENCODER_MANIFEST_SHA256,
    QWEN21_TRANSFORMER_MANIFEST_SHA256,
    QWEN21_VAE_MANIFEST_SHA256,
    SafetensorsEditorPackageSettings,
)
from .editor_safetensors import (
    SAFETENSORS_PROVIDER_ID,
    SAFETENSORS_RUNTIME_REVISION,
    SAFETENSORS_WEIGHT_SUFFIX,
    package_model_id,
    safetensors_member_suffix,
)
from .flux2_editor import FLUX2_MODEL_ID, FLUX2_PROVIDER_ID, FLUX2_RUNTIME_REVISION
from .model_artifacts import (
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactSource,
    load_artifact_manifest,
)
from .paths import ProjectPathError, ProjectPaths
from .qwen21_editor import QWEN21_MODEL_ID

PACKAGE_IDENTITY_SCHEMA: Final = "editor_package_identity_v1"
# Artifact-bound: the approved FLUX.2 Klein GGUF package (config validates the same tuple).
FLUX2_GGUF_PACKAGE_ID = "flux2-klein-4b-distilled-native-mask-gguf-v1"
_FLUX = "flux2_klein_native_mask"
_QWEN = "qwen_image_2_1"
_SHA = r"^[0-9a-f]{64}$"
# Artifact-bound GGUF identities: (package, layout, quantization, key convention,
# manifest digests, provider, model, model revision, runtime revision). The transformer
# manifest is the second digest of each tuple.
_GGUF_IDENTITIES: dict[str, tuple[Any, ...]] = {
    _FLUX: (
        FLUX2_GGUF_PACKAGE_ID,
        "architecture_components",
        "transformer-q4-k-m-text-encoder-q5-k-m",
        "bfl_flux2",
        (
            FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
            FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256,
            FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_SHA256,
        ),
        FLUX2_PROVIDER_ID,
        FLUX2_MODEL_ID,
        FLUX2_KLEIN_REVISION,
        FLUX2_RUNTIME_REVISION,
    ),
    _QWEN: (
        QWEN21_PACKAGE_ID,
        "architecture_components",
        "transformer-q4-k-m-text-encoder-int8-convrot-vae-f32",
        "diffusers_qwen21_comfy_qwen3vl",
        (
            QWEN21_METADATA_MANIFEST_SHA256,
            QWEN21_TRANSFORMER_MANIFEST_SHA256,
            QWEN21_TEXT_ENCODER_MANIFEST_SHA256,
            QWEN21_VAE_MANIFEST_SHA256,
        ),
        FLUX2_PROVIDER_ID,
        QWEN21_MODEL_ID,
        QWEN21_REVISION,
        FLUX2_RUNTIME_REVISION,
    ),
}
_MODEL_REVISIONS = {_FLUX: FLUX2_KLEIN_REVISION, _QWEN: QWEN21_REVISION}
_MODEL_REPOSITORIES = {_FLUX: FLUX2_KLEIN_REPOSITORY, _QWEN: QWEN21_REPOSITORY}
_PackageBackend = Literal["flux2_klein_native_mask", "qwen_image_2_1"]
# Bounded identifier lengths of the report schema (parser bound).
_MAX_ID = 128


class PackageIdentityError(ValueError):
    """Configured package identity cannot be formed, or evidence names another package."""


class EditorPackageIdentity(BaseModel):
    """One managed editor package, as evidence records it and as a loader recomputes it."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal["editor_package_identity_v1"]
    backend_id: _PackageBackend
    package_id: str = Field(min_length=1, max_length=_MAX_ID)
    layout: Literal["architecture_components", "complete_diffusers_snapshot"]
    weight_format: Literal["gguf", "safetensors"]
    quantization_profile: str = Field(min_length=1, max_length=_MAX_ID)
    source_key_convention: str = Field(min_length=1, max_length=_MAX_ID)
    manifest_sha256s: tuple[str, ...] = Field(min_length=1, max_length=4)
    transformer_digest: str = Field(pattern=_SHA)
    provider_id: str = Field(min_length=1, max_length=_MAX_ID)
    model_id: str = Field(min_length=1, max_length=_MAX_ID)
    model_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    runtime_revision: str = Field(min_length=1, max_length=_MAX_ID)

    @model_validator(mode="after")
    def require_known_package(self) -> Self:
        if any(re.fullmatch(_SHA, value) is None for value in self.manifest_sha256s):
            raise ValueError("package manifest digests must be lowercase SHA-256")
        if self.weight_format == "gguf":
            if (
                self.package_id,
                self.layout,
                self.quantization_profile,
                self.source_key_convention,
                self.manifest_sha256s,
                self.provider_id,
                self.model_id,
                self.model_revision,
                self.runtime_revision,
            ) != _GGUF_IDENTITIES[self.backend_id]:
                raise ValueError("GGUF package identity differs from the approved bundle")
            return self
        flux = self.backend_id == _FLUX
        prefix = "flux2-klein-4b-distilled" if flux else "qwen-image-2.1"
        suffix = "snapshot" if self.layout == "complete_diffusers_snapshot" else "components"
        allowed_keys = (
            {"diffusers"}
            if self.layout == "complete_diffusers_snapshot" or not flux
            else {"diffusers", "bfl_flux2"}
        )
        if (
            self.package_id != f"{prefix}-safetensors-{suffix}-v1"
            or self.model_id != self.package_id
            or self.quantization_profile != "bfloat16"
            or self.source_key_convention not in allowed_keys
            or len(self.manifest_sha256s) != 1
            or self.provider_id != SAFETENSORS_PROVIDER_ID
            or self.runtime_revision != SAFETENSORS_RUNTIME_REVISION
            or self.model_revision != _MODEL_REVISIONS[self.backend_id]
        ):
            raise ValueError("safetensors package identity differs from its adapter labels")
        return self


def configured_package_identity(paths: ProjectPaths, local: Any) -> EditorPackageIdentity:
    """Recompute the identity of a managed listener's configured package.

    It reads only the reviewed manifests under ``configs/``; the package files themselves
    are verified by the backend preflight the caller also runs.
    """

    backend = getattr(local, "backend", None)
    if backend not in _GGUF_IDENTITIES:
        raise PackageIdentityError("only FLUX.2 Klein and Qwen-Image-2.1 record a package")
    selection = getattr(local, "safetensors_package", None)
    try:
        if selection is None:
            gguf = _GGUF_IDENTITIES[backend]
            manifest_path = getattr(local, "transformer_artifact_manifest_path", None)
            if manifest_path is None:
                raise PackageIdentityError("GGUF transformer manifest is not configured")
            manifest = load_artifact_manifest(paths, manifest_path)
            if manifest.sha256 != gguf[4][1]:
                raise PackageIdentityError("GGUF transformer manifest differs from the bundle")
            records = [
                item
                for item in manifest.files
                if PurePosixPath(item.filename).suffix.casefold() == ".gguf"
            ]
            return EditorPackageIdentity(
                schema_version=PACKAGE_IDENTITY_SCHEMA,
                backend_id=backend,
                package_id=gguf[0],
                layout=gguf[1],
                weight_format="gguf",
                quantization_profile=gguf[2],
                source_key_convention=gguf[3],
                manifest_sha256s=gguf[4],
                transformer_digest=_transformer_digest(records),
                provider_id=gguf[5],
                model_id=gguf[6],
                model_revision=gguf[7],
                runtime_revision=gguf[8],
            )
        return safetensors_package_identity(paths, backend, selection)
    except PackageIdentityError:
        raise
    except (ArtifactManifestError, ProjectPathError, OSError, ValueError) as error:
        raise PackageIdentityError("configured editor package identity is unavailable") from error


def safetensors_package_identity(
    paths: ProjectPaths, backend: str, selection: SafetensorsEditorPackageSettings
) -> EditorPackageIdentity:
    """Resolve delivery labels from the reviewed manifest of the selected bundle."""

    if backend not in _MODEL_REVISIONS:
        raise PackageIdentityError("unsupported safetensors editor package")
    try:
        manifest = load_artifact_manifest(paths, selection.manifest_path)
        if manifest.sha256 != selection.manifest_sha256:
            raise PackageIdentityError("safetensors manifest differs from its reviewed digest")
        snapshot = PurePosixPath(selection.snapshot_path.replace("\\", "/"))
        if (
            manifest.source is not ArtifactSource.HUGGING_FACE
            or manifest.repository != _MODEL_REPOSITORIES[backend]
            or manifest.revision != _MODEL_REVISIONS[backend]
            or PurePosixPath(manifest.destination) != snapshot
            or manifest.archives
        ):
            raise PackageIdentityError("safetensors manifest differs from the selected bundle")
        records = _safetensors_transformer(manifest, selection)
        transformer_digest = _transformer_digest(records)
        if not any(
            PurePosixPath(item.filename).suffix.casefold() == SAFETENSORS_WEIGHT_SUFFIX
            for item in records
        ) or any(
            safetensors_member_suffix(PurePosixPath(item.filename)) is None
            for item in manifest.files
        ):
            raise PackageIdentityError("safetensors manifest has an incompatible weight layout")
        model_id = package_model_id(backend, selection)
        return EditorPackageIdentity(
            schema_version=PACKAGE_IDENTITY_SCHEMA,
            backend_id=cast(_PackageBackend, backend),
            package_id=model_id,
            layout=selection.layout,
            weight_format="safetensors",
            quantization_profile="bfloat16",
            source_key_convention=selection.source_key_convention,
            manifest_sha256s=(manifest.sha256,),
            transformer_digest=transformer_digest,
            provider_id=SAFETENSORS_PROVIDER_ID,
            model_id=model_id,
            model_revision=_MODEL_REVISIONS[backend],
            runtime_revision=SAFETENSORS_RUNTIME_REVISION,
        )
    except PackageIdentityError:
        raise
    except (ArtifactManifestError, ProjectPathError, OSError, ValueError) as error:
        raise PackageIdentityError("configured editor package identity is unavailable") from error


def safetensors_generation_identity(root: Path, backend: str, package_json: str) -> dict[str, str]:
    """Resolve a generation worker selection to its verified public labels."""

    from .image_generation import GenerationError

    try:
        selection = validate_json_bounded(
            SafetensorsEditorPackageSettings, package_json, max_depth=MAX_STORED_JSON_DEPTH
        )
        identity = safetensors_package_identity(ProjectPaths(root), backend, selection)
    except (ValueError, OSError) as error:
        raise GenerationError("setup_required", 503) from error
    return {
        "provider_id": identity.provider_id,
        "model": identity.model_id,
        "model_revision": identity.model_revision,
        "runtime_revision": identity.runtime_revision,
    }


def require_package_identity(
    recorded: EditorPackageIdentity | None, configured: EditorPackageIdentity
) -> None:
    """Refuse evidence that names another package than the configured one."""

    if recorded is None:
        raise PackageIdentityError("editor evidence does not record its package identity")
    if recorded.weight_format != configured.weight_format:
        raise PackageIdentityError(
            f"{recorded.weight_format} evidence cannot qualify a {configured.weight_format} package"
        )
    if recorded != configured:
        raise PackageIdentityError("editor evidence names another package than the profile")


def require_served_labels(
    identity: EditorPackageIdentity,
    *,
    backend_id: str,
    provider_id: str,
    model_id: str,
    model_revision: str,
    runtime_revision: str,
) -> None:
    """Require a report's or capability's labels to be exactly its package's labels."""

    if (backend_id, provider_id, model_id, model_revision, runtime_revision) != (
        identity.backend_id,
        identity.provider_id,
        identity.model_id,
        identity.model_revision,
        identity.runtime_revision,
    ):
        raise PackageIdentityError("served labels differ from the recorded package identity")


def _safetensors_transformer(manifest: ArtifactManifest, selection: Any) -> list[Any]:
    """Return the manifest records of the selected transformer weights."""

    if selection.transformer_path is None:
        return [item for item in manifest.files if item.filename.startswith("transformer/")]
    snapshot = PurePosixPath(selection.snapshot_path.replace("\\", "/"))
    transformer = PurePosixPath(selection.transformer_path.replace("\\", "/"))
    try:
        relative = transformer.relative_to(snapshot).as_posix()
    except ValueError as error:
        raise PackageIdentityError("transformer is outside the manifest closure") from error
    return [item for item in manifest.files if item.filename == relative]


def _transformer_digest(records: list[Any]) -> str:
    """Digest the transformer files' manifest identity (name, hash, size), sorted."""

    if not records or any(item.size_bytes is None for item in records):
        raise PackageIdentityError("package manifest lists no sized transformer weights")
    material = sorted([item.filename, item.sha256, item.size_bytes] for item in records)
    return hashlib.sha256(
        json.dumps(material, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    ).hexdigest()

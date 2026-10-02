"""CPU tests of the managed editor package identity (R2 P4a, D3).

The GGUF identities are recomputed from the tracked reviewed manifests; the safetensors
identities are synthetic test values with the adapter's real labels, because no
reviewed safetensors package exists locally (live D3 is not_run).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import (
    FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256,
    QWEN21_PACKAGE_ID,
    QWEN21_TRANSFORMER_MANIFEST_SHA256,
    load_runtime_settings,
)
from image_correction.editor_package_identity import (
    FLUX2_GGUF_PACKAGE_ID,
    EditorPackageIdentity,
    PackageIdentityError,
    configured_package_identity,
    require_package_identity,
    require_served_labels,
)
from image_correction.paths import ProjectPaths
from tests.config_factories import (
    _GGUF_TRANSFORMER_MANIFESTS,
    copy_gguf_package_manifests,
    gguf_package_identity,
    safetensors_package_identity,
)

BACKENDS = ("flux2_klein_native_mask", "qwen_image_2_1")
_DEV_ROUTES = {"flux2_klein_native_mask": "flux2-klein", "qwen_image_2_1": "qwen-image"}


def _payload(identity: EditorPackageIdentity, **changes: Any) -> dict[str, Any]:
    return {**identity.model_dump(mode="python"), **changes}


@pytest.mark.parametrize("backend", BACKENDS)
def test_dev_listeners_record_the_approved_gguf_package(project_root: Path, backend: str) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    local = resolved.settings.editor.local_services[_DEV_ROUTES[backend]]
    identity = configured_package_identity(resolved.project_paths, local)
    assert identity == gguf_package_identity(backend)
    assert (identity.weight_format, identity.layout) == ("gguf", "architecture_components")
    flux = backend == "flux2_klein_native_mask"
    assert identity.package_id == (FLUX2_GGUF_PACKAGE_ID if flux else QWEN21_PACKAGE_ID)
    assert identity.package_id == local.model_package_id
    transformer = (
        FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256 if flux else QWEN21_TRANSFORMER_MANIFEST_SHA256
    )
    assert identity.manifest_sha256s[1] == transformer
    # Both GGUF packages share the WeeLLM Diffusers provider labels but not the package.
    other = gguf_package_identity(BACKENDS[1] if flux else BACKENDS[0])
    assert other.package_id != identity.package_id
    assert other.transformer_digest != identity.transformer_digest


@pytest.mark.parametrize("backend", BACKENDS)
def test_configured_gguf_identity_fails_closed(project_tmp: Path, backend: str) -> None:
    paths = ProjectPaths(project_tmp)
    other = BACKENDS[1] if backend == BACKENDS[0] else BACKENDS[0]

    def local(manifest: str | None) -> Any:
        return SimpleNamespace(
            backend=backend, safetensors_package=None, transformer_artifact_manifest_path=manifest
        )

    with pytest.raises(PackageIdentityError, match="not configured"):
        configured_package_identity(paths, local(None))
    # The manifest is read from the project root; a root without it has no identity.
    with pytest.raises(PackageIdentityError, match="unavailable"):
        configured_package_identity(paths, local(_GGUF_TRANSFORMER_MANIFESTS[backend]))
    copy_gguf_package_manifests(project_tmp)
    assert configured_package_identity(
        paths, local(_GGUF_TRANSFORMER_MANIFESTS[backend])
    ) == gguf_package_identity(backend)
    # Another backend's reviewed manifest never names this package.
    with pytest.raises(PackageIdentityError, match="differs from the bundle"):
        configured_package_identity(paths, local(_GGUF_TRANSFORMER_MANIFESTS[other]))
    # A manifest outside the project root is refused, not followed.
    with pytest.raises(PackageIdentityError, match="unavailable"):
        configured_package_identity(paths, local("../outside.json"))


def test_only_flux_and_qwen_listeners_have_a_package_identity(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    sdxl = resolved.settings.editor.local
    assert sdxl is not None and sdxl.backend == "sdxl_inpainting"
    with pytest.raises(PackageIdentityError, match=r"only FLUX\.2 Klein and Qwen-Image-2\.1"):
        configured_package_identity(resolved.project_paths, sdxl)


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    "changes",
    (
        {"package_id": "another-package-v1"},
        {"quantization_profile": "transformer-q8-0"},
        {"source_key_convention": "diffusers"},
        {"provider_id": "diffusers_local"},
        {"model_id": "another-model"},
        {"model_revision": "0" * 40},
        {"runtime_revision": "another-runtime"},
        {"manifest_sha256s": ("0" * 64,)},
        {"layout": "complete_diffusers_snapshot"},
    ),
)
def test_a_gguf_identity_is_only_the_approved_bundle(backend: str, changes: dict[str, Any]) -> None:
    identity = gguf_package_identity(backend)
    EditorPackageIdentity.model_validate(_payload(identity))
    with pytest.raises(ValidationError, match="differs from the approved bundle"):
        EditorPackageIdentity.model_validate(_payload(identity, **changes))


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_safetensors_identity_carries_only_its_adapter_labels(backend: str) -> None:
    identity = safetensors_package_identity(backend)
    EditorPackageIdentity.model_validate(_payload(identity))
    flux = backend == "flux2_klein_native_mask"
    prefix = "flux2-klein-4b-distilled" if flux else "qwen-image-2.1"
    components = f"{prefix}-safetensors-components-v1"
    # A component layout is a separate package id; FLUX also admits the BFL key names.
    for convention in ("diffusers", "bfl_flux2") if flux else ("diffusers",):
        EditorPackageIdentity.model_validate(
            _payload(
                identity,
                layout="architecture_components",
                package_id=components,
                model_id=components,
                source_key_convention=convention,
            )
        )
    refused: tuple[dict[str, Any], ...] = (
        {"package_id": components},
        {"model_id": "another-model"},
        {"quantization_profile": "fp8"},
        {"source_key_convention": "bfl_flux2"},
        {"manifest_sha256s": ("a" * 64, "c" * 64)},
        {"provider_id": "weellm_diffusers"},
        {"runtime_revision": "main:f9c2791460b3"},
        {"model_revision": "0" * 40},
    )
    if not flux:
        refused = (
            *refused,
            {
                "layout": "architecture_components",
                "package_id": components,
                "model_id": components,
                "source_key_convention": "bfl_flux2",
            },
        )
    for changes in refused:
        with pytest.raises(ValidationError, match="differs from its adapter labels"):
            EditorPackageIdentity.model_validate(_payload(identity, **changes))
    for changes in (
        {"manifest_sha256s": ("A" * 64,)},
        {"transformer_digest": "B" * 64},
        {"weight_format": "pickle"},
        {"backend_id": "sdxl_inpainting"},
        {"extra": True},
        # Parser bound: identifiers are at most 128 characters (_MAX_ID).
        {"runtime_revision": "r" * 129},
    ):
        with pytest.raises(ValidationError):
            EditorPackageIdentity.model_validate(_payload(identity, **changes))


@pytest.mark.parametrize("backend", BACKENDS)
def test_evidence_must_name_the_configured_package(backend: str) -> None:
    gguf = gguf_package_identity(backend)
    safetensors = safetensors_package_identity(backend)
    require_package_identity(gguf, gguf)
    require_package_identity(safetensors, safetensors)
    with pytest.raises(PackageIdentityError, match="does not record its package identity"):
        require_package_identity(None, gguf)
    with pytest.raises(PackageIdentityError, match="gguf evidence cannot qualify a safetensors"):
        require_package_identity(gguf, safetensors)
    with pytest.raises(PackageIdentityError, match="safetensors evidence cannot qualify a gguf"):
        require_package_identity(safetensors, gguf)
    changed = gguf.model_copy(update={"transformer_digest": "f" * 64})
    with pytest.raises(PackageIdentityError, match="names another package than the profile"):
        require_package_identity(changed, gguf)


@pytest.mark.parametrize("backend", BACKENDS)
def test_served_labels_are_exactly_the_package_labels(backend: str) -> None:
    for identity in (gguf_package_identity(backend), safetensors_package_identity(backend)):
        labels = {
            "backend_id": identity.backend_id,
            "provider_id": identity.provider_id,
            "model_id": identity.model_id,
            "model_revision": identity.model_revision,
            "runtime_revision": identity.runtime_revision,
        }
        require_served_labels(identity, **labels)
        for name in labels:
            with pytest.raises(PackageIdentityError, match="served labels differ"):
                require_served_labels(identity, **{**labels, name: "another"})

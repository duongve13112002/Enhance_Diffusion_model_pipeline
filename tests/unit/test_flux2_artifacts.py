from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest

import image_correction.flux2_artifacts as flux2_artifacts
from image_correction.config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
    FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_PATH,
    FLUX2_KLEIN_TRANSFORMER_MANIFEST_PATH,
)
from image_correction.flux2_artifacts import (
    Flux2ArtifactBundle,
    Flux2ArtifactError,
    _OfflineDownloader,
    _preflight_package,
    _reject_links_and_junctions,
    _validate_manifests,
    bootstrap_flux2_artifact_bundle,
    verify_flux2_artifact_bundle,
)
from image_correction.model_artifacts import (
    ArtifactFile,
    ArtifactManifestError,
    ArtifactRole,
    ArtifactVerificationError,
    DownloadAuthentication,
    load_artifact_manifest,
)
from image_correction.paths import ProjectPaths
from tests.support.bootstrap_budgets import bootstrap_budgets


def test_checked_in_flux_manifests_pin_only_approved_artifacts(project_root: Path) -> None:
    paths = ProjectPaths(project_root)
    manifests = tuple(
        load_artifact_manifest(paths, path)
        for path in (
            FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
            FLUX2_KLEIN_TRANSFORMER_MANIFEST_PATH,
            FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_PATH,
        )
    )

    _validate_manifests(manifests)

    components, transformer, text_encoder = manifests
    assert len(components.files) == 14
    assert transformer.files[0].filename == "flux-2-klein-4b-Q4_K_M.gguf"
    assert transformer.files[0].size_bytes == 2_604_311_104
    assert text_encoder.files[0].filename == "Qwen3-4B-Q5_K_M.gguf"
    assert text_encoder.files[0].size_bytes == 2_889_514_272
    assert not any(item.filename.casefold().endswith(".py") for item in components.files)


def test_offline_bundle_verification_never_bootstraps_missing_weights(project_tmp: Path) -> None:
    root = project_tmp / "missing-flux"
    root.mkdir()
    for relative in (
        FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
        FLUX2_KLEIN_TRANSFORMER_MANIFEST_PATH,
        FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_PATH,
    ):
        source = Path(__file__).parents[2] / relative
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())

    with pytest.raises(Flux2ArtifactError, match="unavailable or invalid"):
        verify_flux2_artifact_bundle(ProjectPaths(root))

    assert not (root / ".cache").exists()
    assert not (root / ".tmp").exists()


def test_flux_manifest_allowlist_rejects_one_extra_model_file(project_root: Path) -> None:
    paths = ProjectPaths(project_root)
    manifests = tuple(
        load_artifact_manifest(paths, path)
        for path in (
            FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
            FLUX2_KLEIN_TRANSFORMER_MANIFEST_PATH,
            FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_PATH,
        )
    )
    changed_components = replace(
        manifests[0],
        files=(
            *manifests[0].files,
            ArtifactFile(ArtifactRole.MODEL, "transformer/unapproved.bin", "a" * 64, 1),
        ),
    )

    with pytest.raises(ArtifactManifestError, match="approved closure"):
        _validate_manifests((changed_components, manifests[1], manifests[2]))


def test_authenticated_bootstrap_requires_explicit_download_and_token_path(
    project_root: Path,
) -> None:
    paths = ProjectPaths(project_root)

    with pytest.raises(ValueError, match="requires download mode"):
        bootstrap_flux2_artifact_bundle(
            paths,
            allow_download=False,
            use_hf_token=True,
            hf_token_path="./.secrets/huggingface.token",
        )


class FakeBootstrapper:
    instances: ClassVar[list[FakeBootstrapper]] = []

    def __init__(
        self,
        paths,
        downloader,
        *,
        policy,
        secret_loader=None,
        stale_lock_seconds=None,
        lock_timeout_seconds=None,
        lock_poll_seconds=None,
        max_extracted_bytes=None,
    ) -> None:
        self.paths = paths
        self.stale_lock_seconds = stale_lock_seconds
        self.lock_timeout_seconds = lock_timeout_seconds
        self.lock_poll_seconds = lock_poll_seconds
        self.max_extracted_bytes = max_extracted_bytes
        self.downloader = downloader
        self.policy = policy
        self.secret_loader = secret_loader
        self.index = len(self.instances)
        self.instances.append(self)

    def _verified(self):
        base = self.paths.root / "models" / f"verified-{self.index}"
        return SimpleNamespace(directory=base, files=(base / "artifact.bin",))

    def verify(self, _manifest):
        return self._verified()

    def ensure(self, _manifest):
        return self._verified()


def _fake_manifests() -> tuple[SimpleNamespace, ...]:
    return tuple(SimpleNamespace(destination=f"models/fake-{index}") for index in range(3))


def test_offline_verify_builds_bundle_then_runs_package_preflight(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "root"
    root.mkdir()
    paths = ProjectPaths(root)
    FakeBootstrapper.instances.clear()
    preflighted: list[Flux2ArtifactBundle] = []
    monkeypatch.setattr(
        flux2_artifacts,
        "_configured_manifests",
        lambda *_args, **_kwargs: _fake_manifests(),
    )
    monkeypatch.setattr(flux2_artifacts, "ArtifactBootstrapper", FakeBootstrapper)
    monkeypatch.setattr(
        flux2_artifacts,
        "_preflight_package",
        lambda _paths, bundle: preflighted.append(bundle),
    )

    bundle = verify_flux2_artifact_bundle(paths)

    assert bundle == preflighted[0]
    assert len(FakeBootstrapper.instances) == 3
    assert all(not item.policy.enabled for item in FakeBootstrapper.instances)


@pytest.mark.parametrize("authenticated", [False, True])
def test_bootstrap_propagates_explicit_authentication_and_preflights(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    authenticated: bool,
) -> None:
    root = project_tmp / "root"
    root.mkdir()
    paths = ProjectPaths(root)
    FakeBootstrapper.instances.clear()
    preflighted: list[Flux2ArtifactBundle] = []
    secret_loader = object() if authenticated else None
    monkeypatch.setattr(
        flux2_artifacts,
        "_configured_manifests",
        lambda *_args, **_kwargs: _fake_manifests(),
    )
    monkeypatch.setattr(flux2_artifacts, "ArtifactBootstrapper", FakeBootstrapper)
    monkeypatch.setattr(
        flux2_artifacts,
        "_preflight_package",
        lambda _paths, bundle: preflighted.append(bundle),
    )

    bundle = bootstrap_flux2_artifact_bundle(
        paths,
        allow_download=True,
        use_hf_token=authenticated,
        hf_token_path="./.secrets/test.token" if authenticated else None,
        downloader=object(),  # type: ignore[arg-type]
        secret_loader=secret_loader,  # type: ignore[arg-type]
        **bootstrap_budgets(),
    )

    expected_auth = (
        DownloadAuthentication.TOKEN if authenticated else DownloadAuthentication.ANONYMOUS
    )
    assert bundle == preflighted[0]
    # The configured budgets reach every bootstrapper unchanged.
    for item in FakeBootstrapper.instances:
        assert {
            "stale_lock_seconds": item.stale_lock_seconds,
            "lock_timeout_seconds": item.lock_timeout_seconds,
            "lock_poll_seconds": item.lock_poll_seconds,
            "max_extracted_bytes": item.max_extracted_bytes,
        } == bootstrap_budgets()
    assert all(item.policy.authentication is expected_auth for item in FakeBootstrapper.instances)
    assert all(item.secret_loader is secret_loader for item in FakeBootstrapper.instances)


def test_offline_downloader_and_package_preflight_failure_are_fail_closed(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(AssertionError, match="must not download"):
        _OfflineDownloader().download(object())
    root = project_tmp / "root"
    component = root / "models" / "components"
    component.mkdir(parents=True)
    transformer = root / "models" / "transformer.gguf"
    text = root / "models" / "text.gguf"
    transformer.write_bytes(b"fixture")
    text.write_bytes(b"fixture")
    bundle = Flux2ArtifactBundle(component, transformer, text)

    def fail(*_args) -> None:
        from image_correction.editor_model_packages import EditorModelPackageError

        raise EditorModelPackageError("identity_mismatch", "private")

    monkeypatch.setattr(flux2_artifacts, "preflight_verified_flux2_klein_bundle", fail)
    with pytest.raises(Flux2ArtifactError, match="package preflight"):
        _preflight_package(ProjectPaths(root), bundle)


def test_link_or_junction_in_artifact_tree_is_rejected() -> None:
    linked = SimpleNamespace(is_symlink=lambda: True, is_junction=lambda: False)
    directory = SimpleNamespace(
        exists=lambda: True,
        rglob=lambda _pattern: (linked,),
        is_symlink=lambda: False,
        is_junction=lambda: False,
    )

    with pytest.raises(ArtifactVerificationError, match="link or junction"):
        _reject_links_and_junctions(directory)  # type: ignore[arg-type]


@pytest.mark.parametrize("mutation", ["repository", "file_count", "extension", "size"])
def test_flux_gguf_manifest_identity_rejects_each_invalid_shape(
    project_root: Path,
    mutation: str,
) -> None:
    paths = ProjectPaths(project_root)
    manifests = tuple(
        load_artifact_manifest(paths, path)
        for path in (
            FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
            FLUX2_KLEIN_TRANSFORMER_MANIFEST_PATH,
            FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_PATH,
        )
    )
    transformer = manifests[1]
    if mutation == "repository":
        changed = replace(transformer, repository="owner/wrong")
    elif mutation == "file_count":
        changed = replace(
            transformer,
            files=(
                *transformer.files,
                ArtifactFile(ArtifactRole.MODEL, "extra.gguf", "a" * 64, 1),
            ),
        )
    elif mutation == "extension":
        changed = replace(
            transformer,
            files=(replace(transformer.files[0], filename="weights.safetensors"),),
        )
    else:
        changed = replace(
            transformer,
            files=(replace(transformer.files[0], size_bytes=None),),
        )

    with pytest.raises(ArtifactManifestError, match="approved single file"):
        _validate_manifests((manifests[0], changed, manifests[2]))
    with pytest.raises(ValueError, match="cannot accept credential"):
        bootstrap_flux2_artifact_bundle(
            paths,
            allow_download=False,
            hf_token_path="./.secrets/huggingface.token",
        )

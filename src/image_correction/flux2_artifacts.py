"""Exact project-local artifact bundle for FLUX.2 Klein native-mask editing."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    FLUX2_KLEIN_COMPONENT_SNAPSHOT_PATH,
    FLUX2_KLEIN_REPOSITORY,
    FLUX2_KLEIN_REVISION,
    FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_PATH,
    FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_SHA256,
    FLUX2_KLEIN_TEXT_ENCODER_PATH,
    FLUX2_KLEIN_TEXT_ENCODER_REPOSITORY,
    FLUX2_KLEIN_TEXT_ENCODER_REVISION,
    FLUX2_KLEIN_TRANSFORMER_MANIFEST_PATH,
    FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256,
    FLUX2_KLEIN_TRANSFORMER_PATH,
    FLUX2_KLEIN_TRANSFORMER_REPOSITORY,
    FLUX2_KLEIN_TRANSFORMER_REVISION,
)
from .editor_model_packages import (
    EditorModelPackageError,
    preflight_verified_flux2_klein_bundle,
)
from .model_artifacts import (
    ArtifactBootstrapper,
    ArtifactDownloader,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadAuthentication,
    DownloadPolicy,
    HuggingFaceHubDownloader,
    load_artifact_manifest,
    relocate_artifact_manifest,
    relocate_manifest_for_files,
)
from .paths import ProjectPaths
from .secrets import SecretLoader

_COMPONENT_FILES = frozenset(
    {
        (ArtifactRole.MODEL_CONFIG, "model_index.json"),
        (ArtifactRole.MODEL_CONFIG, "scheduler/scheduler_config.json"),
        (ArtifactRole.MODEL_CONFIG, "text_encoder/config.json"),
        (ArtifactRole.MODEL_CONFIG, "text_encoder/generation_config.json"),
        (ArtifactRole.TOKENIZER, "tokenizer/added_tokens.json"),
        (ArtifactRole.TOKENIZER, "tokenizer/chat_template.jinja"),
        (ArtifactRole.TOKENIZER, "tokenizer/merges.txt"),
        (ArtifactRole.TOKENIZER, "tokenizer/special_tokens_map.json"),
        (ArtifactRole.TOKENIZER, "tokenizer/tokenizer.json"),
        (ArtifactRole.TOKENIZER, "tokenizer/tokenizer_config.json"),
        (ArtifactRole.TOKENIZER, "tokenizer/vocab.json"),
        (ArtifactRole.MODEL_CONFIG, "transformer/config.json"),
        (ArtifactRole.MODEL_CONFIG, "vae/config.json"),
        (ArtifactRole.MODEL, "vae/diffusion_pytorch_model.safetensors"),
    }
)


class Flux2ArtifactError(RuntimeError):
    """Raised when any selected FLUX.2 artifact set is absent or changed."""


@dataclass(frozen=True, slots=True)
class Flux2ArtifactBundle:
    component_snapshot: Path
    transformer_gguf: Path
    text_encoder_gguf: Path


def verify_flux2_artifact_bundle(
    paths: ProjectPaths,
    *,
    component_snapshot_path: str | Path = FLUX2_KLEIN_COMPONENT_SNAPSHOT_PATH,
    transformer_gguf_path: str | Path = FLUX2_KLEIN_TRANSFORMER_PATH,
    text_encoder_gguf_path: str | Path = FLUX2_KLEIN_TEXT_ENCODER_PATH,
) -> Flux2ArtifactBundle:
    """Verify the three immutable allowlisted sets without network access."""

    try:
        manifests = _configured_manifests(
            paths,
            component_snapshot_path=component_snapshot_path,
            transformer_gguf_path=transformer_gguf_path,
            text_encoder_gguf_path=text_encoder_gguf_path,
        )
        for manifest in manifests:
            destination = paths.resolve(manifest.destination, approved_directories={"models"})
            _reject_links_and_junctions(destination)
        verified = tuple(
            ArtifactBootstrapper(
                paths,
                _OfflineDownloader(),
                policy=DownloadPolicy(enabled=False),
            ).verify(manifest)
            for manifest in manifests
        )
    except (ArtifactManifestError, ArtifactVerificationError, OSError) as error:
        raise Flux2ArtifactError(
            "FLUX.2 Klein artifact bundle is unavailable or invalid."
        ) from error
    bundle = Flux2ArtifactBundle(
        component_snapshot=verified[0].directory,
        transformer_gguf=verified[1].files[0],
        text_encoder_gguf=verified[2].files[0],
    )
    _preflight_package(paths, bundle)
    return bundle


def bootstrap_flux2_artifact_bundle(
    paths: ProjectPaths,
    *,
    allow_download: bool,
    component_snapshot_path: str | Path = FLUX2_KLEIN_COMPONENT_SNAPSHOT_PATH,
    transformer_gguf_path: str | Path = FLUX2_KLEIN_TRANSFORMER_PATH,
    text_encoder_gguf_path: str | Path = FLUX2_KLEIN_TEXT_ENCODER_PATH,
    use_hf_token: bool = False,
    hf_token_path: str | None = None,
    downloader: ArtifactDownloader | None = None,
    secret_loader: SecretLoader | None = None,
    stale_lock_seconds: float | None = None,
    lock_timeout_seconds: float | None = None,
    lock_poll_seconds: float | None = None,
    max_extracted_bytes: int | None = None,
) -> Flux2ArtifactBundle:
    """Acquire only the exact allowlist when an explicit setup command permits it.

    Acquisition requires ``stale_lock_seconds`` and ``lock_timeout_seconds`` from
    ``model_setup``; it fails closed without them.
    """

    if use_hf_token and (not allow_download or hf_token_path is None):
        raise ValueError("authenticated FLUX bootstrap requires download mode and a token path")
    if not use_hf_token and (hf_token_path is not None or secret_loader is not None):
        raise ValueError("anonymous FLUX bootstrap cannot accept credential configuration")
    manifests = _configured_manifests(
        paths,
        component_snapshot_path=component_snapshot_path,
        transformer_gguf_path=transformer_gguf_path,
        text_encoder_gguf_path=text_encoder_gguf_path,
    )
    for manifest in manifests:
        destination = paths.resolve(manifest.destination, approved_directories={"models"})
        _reject_links_and_junctions(destination)
    selected_downloader = downloader or HuggingFaceHubDownloader()
    policy = DownloadPolicy(
        enabled=allow_download,
        authentication=(
            DownloadAuthentication.TOKEN if use_hf_token else DownloadAuthentication.ANONYMOUS
        ),
        token_path=hf_token_path if use_hf_token else None,
    )
    verified = tuple(
        ArtifactBootstrapper(
            paths,
            selected_downloader,
            policy=policy,
            secret_loader=secret_loader if use_hf_token else None,
            stale_lock_seconds=stale_lock_seconds,
            lock_timeout_seconds=lock_timeout_seconds,
            lock_poll_seconds=lock_poll_seconds,
            max_extracted_bytes=max_extracted_bytes,
        ).ensure(manifest)
        for manifest in manifests
    )
    bundle = Flux2ArtifactBundle(
        component_snapshot=verified[0].directory,
        transformer_gguf=verified[1].files[0],
        text_encoder_gguf=verified[2].files[0],
    )
    _preflight_package(paths, bundle)
    return bundle


class _OfflineDownloader:
    def download(self, _request: object) -> Path:
        raise AssertionError("FLUX offline verification must not download artifacts")


def _preflight_package(paths: ProjectPaths, bundle: Flux2ArtifactBundle) -> None:
    try:
        preflight_verified_flux2_klein_bundle(
            paths.root,
            bundle.component_snapshot,
            bundle.transformer_gguf,
            bundle.text_encoder_gguf,
        )
    except EditorModelPackageError as error:
        raise Flux2ArtifactError("FLUX.2 Klein package preflight failed.") from error


def _load_approved_manifests(paths: ProjectPaths) -> tuple[ArtifactManifest, ...]:
    manifests = (
        load_artifact_manifest(paths, FLUX2_KLEIN_COMPONENT_MANIFEST_PATH),
        load_artifact_manifest(paths, FLUX2_KLEIN_TRANSFORMER_MANIFEST_PATH),
        load_artifact_manifest(paths, FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_PATH),
    )
    _validate_manifests(manifests)
    return manifests


def _configured_manifests(
    paths: ProjectPaths,
    *,
    component_snapshot_path: str | Path,
    transformer_gguf_path: str | Path,
    text_encoder_gguf_path: str | Path,
) -> tuple[ArtifactManifest, ...]:
    source_manifests = _load_approved_manifests(paths)
    return (
        relocate_artifact_manifest(paths, source_manifests[0], component_snapshot_path),
        relocate_manifest_for_files(paths, source_manifests[1], (transformer_gguf_path,)),
        relocate_manifest_for_files(paths, source_manifests[2], (text_encoder_gguf_path,)),
    )


def _validate_manifests(manifests: tuple[ArtifactManifest, ...]) -> None:
    components, transformer, text_encoder = manifests
    expected_common = (
        ArtifactSource.HUGGING_FACE,
        FLUX2_KLEIN_REPOSITORY,
        FLUX2_KLEIN_REVISION,
        FLUX2_KLEIN_COMPONENT_SNAPSHOT_PATH.removeprefix("./"),
        FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    )
    actual_common = (
        components.source,
        components.repository,
        components.revision,
        components.destination,
        components.sha256,
    )
    if (
        actual_common != expected_common
        or components.archives
        or {(item.role, item.filename) for item in components.files} != _COMPONENT_FILES
        or any(item.size_bytes is None for item in components.files)
    ):
        raise ArtifactManifestError("FLUX component manifest is not the approved closure")
    _validate_single_gguf(
        transformer,
        repository=FLUX2_KLEIN_TRANSFORMER_REPOSITORY,
        revision=FLUX2_KLEIN_TRANSFORMER_REVISION,
        destination=(
            str(Path(FLUX2_KLEIN_TRANSFORMER_PATH).parent).replace("\\", "/").removeprefix("./")
        ),
        filename=Path(FLUX2_KLEIN_TRANSFORMER_PATH).name,
        manifest_sha256=FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256,
    )
    _validate_single_gguf(
        text_encoder,
        repository=FLUX2_KLEIN_TEXT_ENCODER_REPOSITORY,
        revision=FLUX2_KLEIN_TEXT_ENCODER_REVISION,
        destination=(
            str(Path(FLUX2_KLEIN_TEXT_ENCODER_PATH).parent).replace("\\", "/").removeprefix("./")
        ),
        filename=Path(FLUX2_KLEIN_TEXT_ENCODER_PATH).name,
        manifest_sha256=FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_SHA256,
    )


def _validate_single_gguf(
    manifest: ArtifactManifest,
    *,
    repository: str,
    revision: str,
    destination: str,
    filename: str,
    manifest_sha256: str,
) -> None:
    if (
        manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != repository
        or manifest.revision != revision
        or manifest.destination != destination
        or manifest.sha256 != manifest_sha256
        or manifest.archives
        or len(manifest.files) != 1
        or manifest.files[0].role is not ArtifactRole.MODEL
        or manifest.files[0].filename != filename
        or manifest.files[0].size_bytes is None
        or not filename.casefold().endswith(".gguf")
    ):
        raise ArtifactManifestError("FLUX GGUF manifest is not the approved single file")


def _reject_links_and_junctions(directory: Path) -> None:
    if not directory.exists():
        return
    for candidate in (directory, *directory.rglob("*")):
        is_junction = getattr(candidate, "is_junction", lambda: False)
        if candidate.is_symlink() or is_junction():
            raise ArtifactVerificationError("FLUX artifact set contains a link or junction")

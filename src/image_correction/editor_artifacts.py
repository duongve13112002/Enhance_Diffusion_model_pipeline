"""Immutable bootstrap and offline verification for the approved SDXL editor."""

from __future__ import annotations

from pathlib import Path

from .config import (
    SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
    SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256,
    SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    SDXL_INPAINT_REPOSITORY,
    SDXL_INPAINT_REVISION,
)
from .model_artifacts import (
    ArtifactBootstrapper,
    ArtifactDownloader,
    ArtifactDownloadRequest,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadAuthentication,
    DownloadPolicy,
    HuggingFaceHubDownloader,
    VerifiedArtifactSet,
    load_artifact_manifest,
    relocate_artifact_manifest,
)
from .paths import ProjectPaths
from .secrets import SecretLoader

_SDXL_DIFFUSERS_FP16_FILES = frozenset(
    {
        (ArtifactRole.MODEL_CONFIG, "model_index.json"),
        (ArtifactRole.MODEL_CONFIG, "scheduler/scheduler_config.json"),
        (ArtifactRole.MODEL_CONFIG, "text_encoder/config.json"),
        (ArtifactRole.MODEL, "text_encoder/model.fp16.safetensors"),
        (ArtifactRole.MODEL_CONFIG, "text_encoder_2/config.json"),
        (ArtifactRole.MODEL, "text_encoder_2/model.fp16.safetensors"),
        (ArtifactRole.TOKENIZER, "tokenizer/merges.txt"),
        (ArtifactRole.TOKENIZER, "tokenizer/special_tokens_map.json"),
        (ArtifactRole.TOKENIZER, "tokenizer/tokenizer_config.json"),
        (ArtifactRole.TOKENIZER, "tokenizer/vocab.json"),
        (ArtifactRole.TOKENIZER, "tokenizer_2/merges.txt"),
        (ArtifactRole.TOKENIZER, "tokenizer_2/special_tokens_map.json"),
        (ArtifactRole.TOKENIZER, "tokenizer_2/tokenizer_config.json"),
        (ArtifactRole.TOKENIZER, "tokenizer_2/vocab.json"),
        (ArtifactRole.MODEL_CONFIG, "unet/config.json"),
        (ArtifactRole.MODEL, "unet/diffusion_pytorch_model.fp16.safetensors"),
        (ArtifactRole.MODEL_CONFIG, "vae/config.json"),
        (ArtifactRole.MODEL, "vae/diffusion_pytorch_model.fp16.safetensors"),
    }
)


class SdxlArtifactError(RuntimeError):
    """Raised when the approved managed SDXL snapshot is unavailable or invalid."""

    def __init__(self) -> None:
        super().__init__(
            "The managed SDXL snapshot or weights_variant manifest binding "
            "is unavailable or invalid."
        )


class _RejectingOfflineDownloader:
    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise AssertionError("SDXL offline verification must not download artifacts")


def verify_sdxl_inpaint_snapshot(
    paths: ProjectPaths,
    *,
    snapshot_path: str | Path = SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    bootstrapper: ArtifactBootstrapper | None = None,
    weights_variant: str,
    manifest_path: str | Path,
    manifest_sha256: str,
) -> Path:
    """Return the exact explicitly selected local snapshot without network or credential access."""

    try:
        if (
            not isinstance(manifest_sha256, str)
            or len(manifest_sha256) != 64
            or any(value not in "0123456789abcdef" for value in manifest_sha256)
        ):
            raise ValueError("SDXL verifier requires an explicit lowercase SHA-256 digest")
        source_manifest = load_artifact_manifest(paths, manifest_path)
        _validate_manifest(
            source_manifest, weights_variant=weights_variant, expected_sha256=manifest_sha256
        )
        expected_directory = paths.resolve(
            snapshot_path,
            approved_directories={"models"},
        )
        manifest = relocate_artifact_manifest(paths, source_manifest, expected_directory)
        _reject_links_and_junctions(expected_directory)
        expected_names = {item.filename for item in manifest.files}
        if expected_directory.is_dir():
            actual_names = {
                item.relative_to(expected_directory).as_posix()
                for item in expected_directory.rglob("*")
                if item.is_file()
            }
            if not expected_names <= actual_names or {
                name for name in actual_names if name.endswith(".safetensors")
            } != {name for name in expected_names if name.endswith(".safetensors")}:
                raise ArtifactVerificationError("SDXL variant disk closure/casing differs")
        verifier = bootstrapper or ArtifactBootstrapper(
            paths,
            _RejectingOfflineDownloader(),
            policy=DownloadPolicy(enabled=False),
        )
        if verifier.paths.root != paths.root or verifier.policy.enabled:
            raise ValueError("SDXL offline verifier is not isolated")
        verified = verifier.verify(manifest)
        if verified.directory != expected_directory:
            raise ValueError("verified SDXL directory does not match the approved snapshot")
        return verified.directory
    except (ArtifactManifestError, ArtifactVerificationError, OSError, ValueError):
        raise SdxlArtifactError() from None


def bootstrap_sdxl_inpaint_snapshot(
    paths: ProjectPaths,
    *,
    allow_download: bool,
    snapshot_path: str | Path = SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    downloader: ArtifactDownloader | None = None,
    secret_loader: SecretLoader | None = None,
    token_path: str | Path | None = None,
    stale_lock_seconds: float | None = None,
    lock_timeout_seconds: float | None = None,
    lock_poll_seconds: float | None = None,
    max_extracted_bytes: int | None = None,
) -> VerifiedArtifactSet:
    """Explicitly acquire or verify SDXL; public downloads are anonymous by default.

    Acquisition requires ``stale_lock_seconds`` and ``lock_timeout_seconds`` from
    ``model_setup``; it fails closed without them.
    """

    if not allow_download and (secret_loader is not None or token_path is not None):
        raise ValueError("credentials cannot be configured when SDXL download is disabled")
    if (secret_loader is None) != (token_path is None):
        raise ValueError("authenticated SDXL download requires both loader and token_path")
    authentication = (
        DownloadAuthentication.TOKEN
        if secret_loader is not None
        else DownloadAuthentication.ANONYMOUS
    )
    policy = DownloadPolicy(
        enabled=allow_download,
        authentication=authentication,
        token_path=token_path,
    )
    source_manifest = _load_approved_manifest(paths)
    destination = paths.resolve(
        snapshot_path,
        approved_directories={"models"},
    )
    manifest = relocate_artifact_manifest(paths, source_manifest, destination)
    _reject_links_and_junctions(destination)
    bootstrapper = ArtifactBootstrapper(
        paths,
        downloader if downloader is not None else HuggingFaceHubDownloader(),
        policy=policy,
        secret_loader=secret_loader,
        stale_lock_seconds=stale_lock_seconds,
        lock_timeout_seconds=lock_timeout_seconds,
        lock_poll_seconds=lock_poll_seconds,
        max_extracted_bytes=max_extracted_bytes,
    )
    return bootstrapper.ensure(manifest)


def _load_approved_manifest(paths: ProjectPaths) -> ArtifactManifest:
    manifest = load_artifact_manifest(paths, SDXL_INPAINT_ARTIFACT_MANIFEST_PATH)
    _validate_manifest(manifest)
    return manifest


def _validate_manifest(
    manifest: ArtifactManifest,
    *,
    weights_variant: str = "fp16",
    expected_sha256: str | None = None,
) -> None:
    if weights_variant not in {"fp16", "none"} or manifest.weights_variant != weights_variant:
        raise ArtifactManifestError("SDXL configured weights_variant differs from manifest")
    expected_files = {
        (role, name if weights_variant == "fp16" else name.replace(".fp16.", "."))
        for role, name in _SDXL_DIFFUSERS_FP16_FILES
    }
    files = {(item.role, item.filename) for item in manifest.files}
    if (
        manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != SDXL_INPAINT_REPOSITORY
        or manifest.revision != SDXL_INPAINT_REVISION
        or manifest.sha256 != (expected_sha256 or SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256)
        or (
            expected_sha256 is None
            and manifest.destination != SDXL_INPAINT_MODEL_SNAPSHOT_PATH.removeprefix("./")
        )
        or manifest.archives
        or files != expected_files
        or any(item.size_bytes is None for item in manifest.files)
    ):
        raise ArtifactManifestError(
            "SDXL manifest does not match the selected complete Diffusers weight variant"
        )


def _reject_links_and_junctions(directory: Path) -> None:
    if not directory.exists():
        return
    candidates = (directory, *directory.rglob("*"))
    for candidate in candidates:
        is_junction = getattr(candidate, "is_junction", lambda: False)
        if candidate.is_symlink() or is_junction():
            raise ArtifactVerificationError("SDXL snapshot contains a link or junction")

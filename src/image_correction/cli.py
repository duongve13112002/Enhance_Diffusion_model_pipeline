"""Bounded project-local command line entrypoints."""

from __future__ import annotations

import argparse
import json
import platform
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from .config import (
    SAM3_ARTIFACT_MANIFEST_PATH,
    SAM3_ARTIFACT_MANIFEST_SHA256,
    SAM3_MODEL_SNAPSHOT_PATH,
    SAM3_REPOSITORY,
    SAM3_REVISION,
    SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    ConfigurationError,
    ResolvedRuntimeSettings,
    load_runtime_settings,
)
from .editor_artifacts import (
    SdxlArtifactError,
    bootstrap_sdxl_inpaint_snapshot,
    verify_sdxl_inpaint_snapshot,
)
from .embedding_server import serve_managed_embedding_service
from .flux2_artifacts import (
    Flux2ArtifactError,
    bootstrap_flux2_artifact_bundle,
    verify_flux2_artifact_bundle,
)
from .flux2_smoke import Flux2PrivateEvaluationError, run_flux2_private_qualification
from .knowledge_runtime import KnowledgeRuntimeConfigurationError
from .knowledge_server import serve_curator_service
from .llama_build import LlamaBuildConfig, LlamaBuildError, LlamaSourceBuilder
from .model_artifacts import (
    APPROVED_LLAMA_CPP_RELEASE_MANIFEST_SHA256,
    APPROVED_LLAMA_CPP_RELEASE_TAG,
    APPROVED_LLAMA_CPP_REVISION,
    AcceleratorRuntime,
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactManifestError,
    ArtifactPlatform,
    ArtifactVerificationError,
    DownloadAuthentication,
    DownloadPolicy,
    GitHubReleaseDownloader,
    HuggingFaceHubDownloader,
    RuntimeArchitecture,
    RuntimeOperatingSystem,
    approved_qwen_manifest,
    load_artifact_manifest,
    relocate_artifact_manifest,
    relocate_manifest_for_files,
)
from .qwen_service import QwenServiceError
from .qwen_smoke import (
    QwenLiveSmokeError,
    run_qwen_audit_smoke,
    run_qwen_concurrency_smoke,
    run_qwen_image_dependence_smoke,
)
from .sam3_smoke import Sam3LiveSmokeError, run_sam3_live_smoke
from .secrets import SecretLoader
from .service_contracts import unconfigured_service_info


class _CliResultModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class EditorLiveSmokeResult(_CliResultModel):
    passed: StrictBool
    case_count: StrictInt = Field(ge=1, le=64)
    concurrent_overlap_observed: StrictBool
    service_stopped: StrictBool


class VerifyReplayResult(_CliResultModel):
    passed: StrictBool
    verification_count: StrictInt = Field(ge=1, le=10_000)
    luna_replay_count: StrictInt = Field(ge=0, le=10_000)

    @model_validator(mode="after")
    def validate_counts(self) -> VerifyReplayResult:
        if self.luna_replay_count > self.verification_count:
            raise ValueError("Luna replay count cannot exceed verification count")
        return self


class EditorLiveSmokeHook(Protocol):
    def __call__(
        self,
        resolved: ResolvedRuntimeSettings,
        request_manifest: Path,
        output_directory: Path,
    ) -> EditorLiveSmokeResult: ...


class VerifyReplayHook(Protocol):
    def __call__(
        self,
        resolved: ResolvedRuntimeSettings,
        replay_manifest: Path,
    ) -> VerifyReplayResult: ...


@dataclass(frozen=True, slots=True)
class ExplicitCliHooks:
    """Explicit integration seams; absent hooks cannot start live or replay work."""

    editor_live_smoke: EditorLiveSmokeHook | None = None
    verify_replay: VerifyReplayHook | None = None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="image-correction")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser("doctor", help="Validate the foundation environment and paths")
    doctor.add_argument("--project-root", type=Path, default=Path.cwd())
    doctor.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))

    bootstrap = subparsers.add_parser(
        "qwen-bootstrap",
        help="Verify or explicitly acquire the pinned Qwen and llama.cpp artifacts",
    )
    bootstrap.add_argument("--project-root", type=Path, default=Path.cwd())
    bootstrap.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    bootstrap.add_argument(
        "--download",
        action="store_true",
        help="Permit network acquisition only when the selected config also permits it",
    )
    bootstrap.add_argument(
        "--use-hf-token",
        action="store_true",
        help="Load the configured Hugging Face token only if a model download is required",
    )
    bootstrap.add_argument("--build-jobs", type=int, default=2)
    bootstrap.add_argument(
        "--cuda-architecture",
        action="append",
        default=[],
        help="CMake CUDA architecture for a source build; repeat for multiple targets",
    )

    sam3_bootstrap = subparsers.add_parser(
        "sam3-bootstrap",
        help="Verify or explicitly acquire the pinned Transformers SAM3 snapshot",
    )
    sam3_bootstrap.add_argument("--project-root", type=Path, default=Path.cwd())
    sam3_bootstrap.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    sam3_bootstrap.add_argument(
        "--download",
        action="store_true",
        help="Permit network acquisition only when the selected config also permits it",
    )
    sam3_bootstrap.add_argument(
        "--use-hf-token",
        action="store_true",
        help="Load the configured Hugging Face token only if a model download is required",
    )

    smoke = subparsers.add_parser(
        "qwen-live-smoke",
        help="Run bounded real inference on distinct fox and car PNG inputs",
    )
    smoke.add_argument("--project-root", type=Path, default=Path.cwd())
    smoke.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    smoke.add_argument("--fox-image", type=Path, required=True)
    smoke.add_argument("--car-image", type=Path, required=True)
    smoke.add_argument("--output-dir", type=Path, required=True)

    audit_smoke = subparsers.add_parser(
        "qwen-audit-smoke",
        help="Run one real V06 AuditPlan no-op validation",
    )
    audit_smoke.add_argument("--project-root", type=Path, default=Path.cwd())
    audit_smoke.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    audit_smoke.add_argument("--source-image", type=Path, required=True)
    audit_smoke.add_argument("--original-prompt", required=True)
    audit_smoke.add_argument("--output-dir", type=Path, required=True)

    concurrency_smoke = subparsers.add_parser(
        "qwen-concurrency-smoke",
        help="Run explicit leased concurrent image-bearing Qwen calls",
    )
    concurrency_smoke.add_argument("--project-root", type=Path, default=Path.cwd())
    concurrency_smoke.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    concurrency_smoke.add_argument("--first-image", type=Path, required=True)
    concurrency_smoke.add_argument("--second-image", type=Path, required=True)
    concurrency_smoke.add_argument("--output-dir", type=Path, required=True)

    sam3_smoke = subparsers.add_parser(
        "sam3-live-smoke",
        help="Run explicit bounded SAM 3 fixture and concurrent-call validation",
    )
    sam3_smoke.add_argument("--project-root", type=Path, default=Path.cwd())
    sam3_smoke.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    sam3_smoke.add_argument("--fixture-dir", type=Path, required=True)
    sam3_smoke.add_argument("--output-dir", type=Path, required=True)

    editor_bootstrap = subparsers.add_parser(
        "editor-bootstrap",
        help="Verify the exact approved local editor snapshot without network access",
    )
    editor_bootstrap.add_argument("--project-root", type=Path, default=Path.cwd())
    editor_bootstrap.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    editor_bootstrap.add_argument(
        "--download",
        action="store_true",
        help="Permit only the selected FLUX artifact allowlist to be acquired",
    )
    editor_bootstrap.add_argument(
        "--use-hf-token",
        action="store_true",
        help="Load the configured Hugging Face token only for an authorized FLUX download",
    )

    editor_smoke = subparsers.add_parser(
        "editor-live-smoke",
        help="Run an explicitly injected bounded local-editor live smoke",
    )
    editor_smoke.add_argument("--project-root", type=Path, default=Path.cwd())
    editor_smoke.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    editor_smoke.add_argument("--request-manifest", type=Path, required=True)
    editor_smoke.add_argument("--output-dir", type=Path, required=True)
    editor_smoke.add_argument("--confirm-live", action="store_true")

    flux2_private = subparsers.add_parser(
        "flux2-private-qualification",
        help="Run a bounded private FLUX.2 native-mask probe; never enable production service",
    )
    flux2_private.add_argument("--project-root", type=Path, default=Path.cwd())
    flux2_private.add_argument(
        "--config", type=Path, default=Path("configs/flux2-klein-native-mask.example.yaml")
    )
    flux2_private.add_argument("--source-image", type=Path, required=True)
    flux2_private.add_argument("--prompt")
    flux2_private.add_argument("--output-dir", type=Path, required=True)
    flux2_private.add_argument("--confirm-private-evaluation", action="store_true")
    flux2_private.add_argument("--acknowledge-license-ambiguity", action="store_true")

    verify_replay = subparsers.add_parser(
        "verify-replay",
        help="Validate an explicitly injected reviewed verification replay",
    )
    verify_replay.add_argument("--project-root", type=Path, default=Path.cwd())
    verify_replay.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    verify_replay.add_argument("--replay-manifest", type=Path, required=True)

    knowledge_serve = subparsers.add_parser(
        "knowledge-serve",
        help="Run the configured project-local knowledge curator API",
    )
    knowledge_serve.add_argument("--project-root", type=Path, default=Path.cwd())
    knowledge_serve.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))

    embedding_serve = subparsers.add_parser(
        "embedding-serve",
        help="Run the configured project-local OpenAI-compatible embedding API",
    )
    embedding_serve.add_argument("--project-root", type=Path, default=Path.cwd())
    embedding_serve.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))

    subparsers.add_parser("service-info", help="Print the truthful unconfigured service contract")
    return parser


def _doctor(project_root: Path, config_path: Path) -> int:
    try:
        resolved = load_runtime_settings(config_path, project_root)
        environment = Path(sys.prefix).resolve()
        expected_environment = resolved.project_paths.resolve(
            ".venv", approved_directories={".venv"}, require_exists=True
        )
        if environment != expected_environment:
            raise ConfigurationError("doctor must run from the project virtual environment")
    except ConfigurationError:
        print(json.dumps({"status": "failed", "reason": "configuration_or_environment"}))
        return 2

    print(
        json.dumps(
            {
                "status": "ok",
                "profile": resolved.settings.profile,
                "schema_version": resolved.settings.schema_version,
                "environment_is_project_local": True,
                "managed_paths_valid": True,
                "credential_values_checked": False,
                "models_loaded": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _require_project_environment(resolved: ResolvedRuntimeSettings) -> None:
    paths = resolved.project_paths
    environment = Path(sys.prefix).resolve()
    expected = paths.resolve(".venv", approved_directories={".venv"}, require_exists=True)
    if environment != expected:
        raise ConfigurationError("command must run from the project virtual environment")


def _target_platform(resolved: ResolvedRuntimeSettings) -> ArtifactPlatform:
    vision = resolved.settings.vision
    if (
        vision.runtime_os is None
        or vision.runtime_architecture is None
        or vision.runtime_accelerator is None
    ):
        raise ConfigurationError("managed runtime platform is incomplete")
    return ArtifactPlatform(
        RuntimeOperatingSystem(vision.runtime_os),
        RuntimeArchitecture(vision.runtime_architecture),
        AcceleratorRuntime(vision.runtime_accelerator),
    )


def _qwen_bootstrap(args: argparse.Namespace) -> int:
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        vision = resolved.settings.vision
        setup = resolved.settings.model_setup
        if vision.deployment_mode != "managed_local":
            raise ConfigurationError("external Qwen services do not own local artifacts")
        if args.download and not (setup.download_missing and setup.allow_network):
            raise ConfigurationError("selected config does not authorize artifact download")
        if args.use_hf_token and not args.download:
            raise ConfigurationError("Hugging Face token use requires explicit download mode")

        qwen_manifest = approved_qwen_manifest()
        configured_qwen = (
            vision.artifact_repository,
            vision.artifact_revision,
            vision.gguf_filename,
            vision.gguf_sha256,
            vision.mmproj_filename,
            vision.mmproj_sha256,
        )
        expected_qwen = (
            qwen_manifest.repository,
            qwen_manifest.revision,
            qwen_manifest.files[0].filename,
            qwen_manifest.files[0].sha256,
            qwen_manifest.files[1].filename,
            qwen_manifest.files[1].sha256,
        )
        if configured_qwen != expected_qwen:
            raise ConfigurationError("Qwen config does not match the approved immutable pair")
        qwen_model = resolved.component_paths.get("vision_gguf")
        qwen_projector = resolved.component_paths.get("vision_mmproj")
        qwen_marker = resolved.component_paths.get("vision_artifact_manifest")
        if not all(isinstance(item, Path) for item in (qwen_model, qwen_projector, qwen_marker)):
            raise ConfigurationError("Qwen model paths are incomplete")
        assert isinstance(qwen_model, Path)
        assert isinstance(qwen_projector, Path)
        assert isinstance(qwen_marker, Path)
        if qwen_marker != qwen_model.parent / ".artifact-manifest.json":
            raise ConfigurationError("Qwen artifact marker must stay beside the configured files")
        qwen_manifest = relocate_manifest_for_files(
            resolved.project_paths,
            qwen_manifest,
            (qwen_model, qwen_projector),
        )

        authentication = (
            DownloadAuthentication.TOKEN if args.use_hf_token else DownloadAuthentication.ANONYMOUS
        )
        policy = DownloadPolicy(
            enabled=bool(args.download),
            authentication=authentication,
            token_path=setup.hf_token_file if args.use_hf_token else None,
        )
        qwen = ArtifactBootstrapper(
            resolved.project_paths,
            HuggingFaceHubDownloader(),
            policy=policy,
            secret_loader=SecretLoader(resolved.project_paths) if args.use_hf_token else None,
        ).ensure(qwen_manifest)

        target = _target_platform(resolved)
        if vision.runtime_revision != APPROVED_LLAMA_CPP_REVISION:
            raise ConfigurationError("llama.cpp revision does not match the approved pin")
        if vision.runtime_release != APPROVED_LLAMA_CPP_RELEASE_TAG:
            raise ConfigurationError("llama.cpp release does not match the approved pin")
        if vision.runtime_distribution == "release_archive":
            if vision.runtime_artifact_manifest_path is None:
                raise ConfigurationError("runtime release manifest is missing")
            runtime_manifest = load_artifact_manifest(
                resolved.project_paths,
                vision.runtime_artifact_manifest_path,
            )
            platform_key = (
                target.operating_system.value,
                target.architecture.value,
                target.accelerator.value,
            )
            approved_manifest_digest = APPROVED_LLAMA_CPP_RELEASE_MANIFEST_SHA256.get(platform_key)
            if (
                approved_manifest_digest is None
                or runtime_manifest.sha256 != approved_manifest_digest
            ):
                raise ConfigurationError(
                    "runtime release manifest does not match an approved platform pin"
                )
            verified_runtime = ArtifactBootstrapper(
                resolved.project_paths,
                GitHubReleaseDownloader(vision.runtime_release),
                policy=DownloadPolicy(enabled=bool(args.download)),
                target_platform=target,
            ).ensure(runtime_manifest)
            runtime_evidence = {
                "mode": "release_archive",
                "manifest_sha256": verified_runtime.manifest_sha256,
                "acquired": verified_runtime.downloaded,
            }
        elif vision.runtime_distribution == "source_build":
            built_runtime = LlamaSourceBuilder(
                resolved.project_paths,
                LlamaBuildConfig(
                    target,
                    allow_network=bool(args.download),
                    parallel_jobs=args.build_jobs,
                    cuda_architectures=tuple(args.cuda_architecture),
                ),
            ).build()
            runtime_evidence = {
                "mode": "source_build",
                "manifest_sha256": built_runtime.manifest.sha256,
                "acquired": not built_runtime.reused,
            }
        else:
            raise ConfigurationError("runtime distribution is invalid")
    except (
        ArtifactBootstrapError,
        ArtifactManifestError,
        ArtifactVerificationError,
        ConfigurationError,
        LlamaBuildError,
        OSError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "artifact_setup"}))
        return 2

    print(
        json.dumps(
            {
                "status": "ok",
                "profile": resolved.settings.profile,
                "host_os": platform.system().casefold(),
                "qwen": {
                    "manifest_sha256": qwen.manifest_sha256,
                    "acquired": qwen.downloaded,
                },
                "runtime": runtime_evidence,
                "credential_mode": authentication.value,
                "secrets_exposed": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _sam3_bootstrap(args: argparse.Namespace) -> int:
    """Verify or acquire only the approved local SAM3 snapshot."""

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        segmentation = resolved.settings.segmentation
        setup = resolved.settings.model_setup
        if segmentation.deployment_mode != "managed_local":
            raise ConfigurationError("external SAM3 services do not own local artifacts")
        if args.download and not (setup.download_missing and setup.allow_network):
            raise ConfigurationError("selected config does not authorize artifact download")
        if args.use_hf_token and not args.download:
            raise ConfigurationError("Hugging Face token use requires explicit download mode")
        if (
            segmentation.artifact_repository != SAM3_REPOSITORY
            or segmentation.artifact_revision != SAM3_REVISION
            or segmentation.artifact_manifest_path != SAM3_ARTIFACT_MANIFEST_PATH
            or segmentation.model_snapshot_path is None
        ):
            raise ConfigurationError("SAM3 config does not match the approved immutable snapshot")

        manifest = load_artifact_manifest(
            resolved.project_paths,
            segmentation.artifact_manifest_path,
        )
        if (
            manifest.repository != SAM3_REPOSITORY
            or manifest.revision != SAM3_REVISION
            or manifest.sha256 != SAM3_ARTIFACT_MANIFEST_SHA256
            or manifest.destination != SAM3_MODEL_SNAPSHOT_PATH.removeprefix("./")
            or not any(item.filename == "model.safetensors" for item in manifest.files)
            or any(item.filename == "sam3.pt" for item in manifest.files)
        ):
            raise ConfigurationError("SAM3 artifact manifest does not match the approved snapshot")

        authentication = (
            DownloadAuthentication.TOKEN if args.use_hf_token else DownloadAuthentication.ANONYMOUS
        )
        policy = DownloadPolicy(
            enabled=bool(args.download),
            authentication=authentication,
            token_path=setup.hf_token_file if args.use_hf_token else None,
        )
        configured_snapshot = resolved.component_paths.get("segmentation_snapshot")
        if not isinstance(configured_snapshot, Path):
            raise ConfigurationError("SAM3 snapshot path is incomplete")
        manifest = relocate_artifact_manifest(
            resolved.project_paths,
            manifest,
            configured_snapshot,
        )
        artifact_set = ArtifactBootstrapper(
            resolved.project_paths,
            HuggingFaceHubDownloader(),
            policy=policy,
            secret_loader=SecretLoader(resolved.project_paths) if args.use_hf_token else None,
        ).ensure(manifest)
    except (
        ArtifactBootstrapError,
        ArtifactManifestError,
        ArtifactVerificationError,
        ConfigurationError,
        OSError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "sam3_artifact_setup"}))
        return 2

    print(
        json.dumps(
            {
                "status": "ok",
                "profile": resolved.settings.profile,
                "host_os": platform.system().casefold(),
                "sam3": {
                    "manifest_sha256": artifact_set.manifest_sha256,
                    "acquired": artifact_set.downloaded,
                    "offline_only_startup": segmentation.offline_only_startup,
                },
                "credential_mode": authentication.value,
                "secrets_exposed": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _qwen_live_smoke(args: argparse.Namespace) -> int:
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        result = run_qwen_image_dependence_smoke(
            resolved,
            fox_image=args.fox_image,
            car_image=args.car_image,
            output_directory=args.output_dir,
        )
    except (
        ConfigurationError,
        OSError,
        QwenLiveSmokeError,
        QwenServiceError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "qwen_live_smoke"}))
        return 2
    print(
        json.dumps(
            {
                "status": "passed" if result.passed else "failed",
                "evidence_type": "gpu_live",
                "startup_seconds": round(result.startup_seconds, 3),
                "inference_seconds": [round(value, 3) for value in result.inference_seconds],
                "subjects": [item.subject for item in result.observations],
                "service_stopped": result.service_stopped,
            },
            sort_keys=True,
        )
    )
    return 0 if result.passed else 3


def _qwen_audit_smoke(args: argparse.Namespace) -> int:
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        result = run_qwen_audit_smoke(
            resolved,
            source_image=args.source_image,
            original_prompt=args.original_prompt,
            output_directory=args.output_dir,
        )
    except (
        ConfigurationError,
        OSError,
        QwenLiveSmokeError,
        QwenServiceError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "qwen_audit_smoke"}))
        return 2
    print(
        json.dumps(
            {
                "status": "passed" if result.passed else "failed",
                "evidence_type": "gpu_live",
                "recommendation": result.recommendation,
                "requirement_count": result.requirement_count,
                "service_stopped": result.service_stopped,
            },
            sort_keys=True,
        )
    )
    return 0 if result.passed else 3


def _qwen_concurrency_smoke(args: argparse.Namespace) -> int:
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        result = run_qwen_concurrency_smoke(
            resolved,
            first_image=args.first_image,
            second_image=args.second_image,
            output_directory=args.output_dir,
        )
    except (ConfigurationError, OSError, QwenLiveSmokeError, QwenServiceError, ValueError):
        print(json.dumps({"status": "failed", "reason": "qwen_concurrency_smoke"}))
        return 2
    print(
        json.dumps(
            {
                "status": "passed" if result.passed else "failed",
                "evidence_type": "gpu_live",
                "parallel_slots": result.parallel_slots,
                "overlap_seconds": round(result.overlap_seconds, 6),
                "concurrent_wall_seconds": round(result.concurrent_wall_seconds, 6),
                "service_stopped": result.service_stopped,
            },
            sort_keys=True,
        )
    )
    return 0 if result.passed else 3


def _sam3_live_smoke(args: argparse.Namespace) -> int:
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        result = run_sam3_live_smoke(
            resolved,
            fixture_directory=args.fixture_dir,
            output_directory=args.output_dir,
        )
    except (ConfigurationError, OSError, Sam3LiveSmokeError, ValueError):
        print(json.dumps({"status": "failed", "reason": "sam3_live_smoke"}))
        return 2
    print(
        json.dumps(
            {
                "status": "passed" if result.passed else "failed",
                "evidence_type": "gpu_live",
                "case_count": result.case_count,
                "concurrent_overlap_observed": result.concurrent_overlap_observed,
                "max_batch_size": result.scheduler.max_batch_size,
                "max_active_batches": result.scheduler.max_active_batches,
                "service_stopped": result.service_stopped,
            },
            sort_keys=True,
        )
    )
    return 0 if result.passed else 3


def _editor_bootstrap(args: argparse.Namespace) -> int:
    """Verify only the selected local-editor artifacts; never acquire or load them."""

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        local = resolved.settings.editor.local
        if local is None:
            raise ConfigurationError("selected config does not enable a local editor")
        if local.deployment_mode != "managed_local":
            raise ConfigurationError("external editor does not own a local snapshot")
        setup = resolved.settings.model_setup
        if args.download and not (setup.download_missing and setup.allow_network):
            raise ConfigurationError("selected config does not authorize artifact download")
        if args.use_hf_token and not args.download:
            raise ConfigurationError("Hugging Face token use requires explicit download mode")
        if local.backend == "flux2_klein_native_mask":
            assert local.model_snapshot_path is not None
            assert local.transformer_gguf_path is not None
            assert local.text_encoder_gguf_path is not None
            if args.download:
                bootstrap_flux2_artifact_bundle(
                    resolved.project_paths,
                    allow_download=True,
                    component_snapshot_path=local.model_snapshot_path,
                    transformer_gguf_path=local.transformer_gguf_path,
                    text_encoder_gguf_path=local.text_encoder_gguf_path,
                    use_hf_token=bool(args.use_hf_token),
                    hf_token_path=(setup.hf_token_file if args.use_hf_token else None),
                    secret_loader=(
                        SecretLoader(resolved.project_paths) if args.use_hf_token else None
                    ),
                )
            else:
                verify_flux2_artifact_bundle(
                    resolved.project_paths,
                    component_snapshot_path=local.model_snapshot_path,
                    transformer_gguf_path=local.transformer_gguf_path,
                    text_encoder_gguf_path=local.text_encoder_gguf_path,
                )
        else:
            snapshot_path = local.model_snapshot_path
            if snapshot_path is None:
                raise ConfigurationError("SDXL snapshot path is missing")
            if args.download:
                bootstrap_sdxl_inpaint_snapshot(
                    resolved.project_paths,
                    allow_download=True,
                    snapshot_path=snapshot_path,
                    secret_loader=(
                        SecretLoader(resolved.project_paths) if args.use_hf_token else None
                    ),
                    token_path=(setup.hf_token_file if args.use_hf_token else None),
                )
            elif snapshot_path == SDXL_INPAINT_MODEL_SNAPSHOT_PATH:
                verify_sdxl_inpaint_snapshot(resolved.project_paths)
            else:
                verify_sdxl_inpaint_snapshot(
                    resolved.project_paths,
                    snapshot_path=snapshot_path,
                )
    except (
        ArtifactBootstrapError,
        ConfigurationError,
        Flux2ArtifactError,
        OSError,
        SdxlArtifactError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "editor_artifact_verification"}))
        return 2
    print(
        json.dumps(
            {
                "status": "ok",
                "artifact_verified": True,
                "artifact_acquisition_permitted": bool(args.download),
                "runtime_offline_only": True,
                "model_loaded": False,
                "credential_mode": (
                    "token" if args.use_hf_token else "anonymous" if args.download else "not_used"
                ),
                "secrets_exposed": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _editor_live_smoke(args: argparse.Namespace, hooks: ExplicitCliHooks) -> int:
    try:
        if not args.confirm_live or hooks.editor_live_smoke is None:
            raise ConfigurationError("editor live smoke requires explicit confirmation and hook")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        request_manifest = resolved.project_paths.resolve(
            args.request_manifest,
            approved_directories={"runs"},
            require_exists=True,
        )
        output_directory = resolved.project_paths.resolve(
            args.output_dir,
            approved_directories={"runs"},
        )
        result = hooks.editor_live_smoke(resolved, request_manifest, output_directory)
        if not isinstance(result, EditorLiveSmokeResult):
            raise TypeError("editor smoke hook returned invalid data")
    except Exception:
        print(json.dumps({"status": "failed", "reason": "editor_live_smoke"}))
        return 2
    print(
        json.dumps(
            {
                "status": "passed" if result.passed else "failed",
                "evidence_type": "gpu_live",
                "case_count": result.case_count,
                "concurrent_overlap_observed": result.concurrent_overlap_observed,
                "service_stopped": result.service_stopped,
            },
            sort_keys=True,
        )
    )
    return 0 if result.passed else 3


def _flux2_private_qualification(args: argparse.Namespace) -> int:
    """Run one opt-in evaluation without deriving a service capability."""

    try:
        if not args.confirm_private_evaluation or not args.acknowledge_license_ambiguity:
            raise ConfigurationError(
                "private FLUX qualification requires both explicit acknowledgements"
            )
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        report = run_flux2_private_qualification(
            resolved,
            source_image=args.source_image,
            output_directory=args.output_dir,
            license_acknowledged=True,
            prompt=args.prompt,
        )
    except (ConfigurationError, Flux2PrivateEvaluationError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "flux2_private_qualification"}))
        return 2
    print(
        json.dumps(
            {
                "status": "passed",
                "evidence_type": "private_gpu_live",
                "case_count": len(report.cases),
                "microbatch_observed": report.compatible_two_item_microbatch_observed,
                "production_capability_minted": False,
                "service_concurrency_proven": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _verify_replay(args: argparse.Namespace, hooks: ExplicitCliHooks) -> int:
    try:
        if hooks.verify_replay is None:
            raise ConfigurationError("verify replay requires an explicit hook")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        replay_manifest = resolved.project_paths.resolve(
            args.replay_manifest,
            approved_directories={"runs"},
            require_exists=True,
        )
        result = hooks.verify_replay(resolved, replay_manifest)
        if not isinstance(result, VerifyReplayResult):
            raise TypeError("verify replay hook returned invalid data")
    except Exception:
        print(json.dumps({"status": "failed", "reason": "verify_replay"}))
        return 2
    print(
        json.dumps(
            {
                "status": "passed" if result.passed else "failed",
                "evidence_type": "reviewed_replay",
                "verification_count": result.verification_count,
                "luna_replay_count": result.luna_replay_count,
                "models_loaded": False,
            },
            sort_keys=True,
        )
    )
    return 0 if result.passed else 3


def _knowledge_serve(args: argparse.Namespace) -> int:
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        serve_curator_service(resolved)
    except (ConfigurationError, KnowledgeRuntimeConfigurationError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "knowledge_service_setup"}))
        return 2
    return 0


def _embedding_serve(args: argparse.Namespace) -> int:
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        serve_managed_embedding_service(resolved)
    except (ConfigurationError, KnowledgeRuntimeConfigurationError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "embedding_service_setup"}))
        return 2
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    hooks: ExplicitCliHooks | None = None,
) -> int:
    """Run one bounded command without starting a long-lived service."""

    args = _build_parser().parse_args(argv)
    if args.command == "doctor":
        return _doctor(args.project_root, args.config)
    if args.command == "qwen-bootstrap":
        return _qwen_bootstrap(args)
    if args.command == "sam3-bootstrap":
        return _sam3_bootstrap(args)
    if args.command == "qwen-live-smoke":
        return _qwen_live_smoke(args)
    if args.command == "qwen-audit-smoke":
        return _qwen_audit_smoke(args)
    if args.command == "qwen-concurrency-smoke":
        return _qwen_concurrency_smoke(args)
    if args.command == "sam3-live-smoke":
        return _sam3_live_smoke(args)
    if args.command == "editor-bootstrap":
        return _editor_bootstrap(args)
    active_hooks = hooks or ExplicitCliHooks()
    if args.command == "editor-live-smoke":
        return _editor_live_smoke(args, active_hooks)
    if args.command == "flux2-private-qualification":
        return _flux2_private_qualification(args)
    if args.command == "verify-replay":
        return _verify_replay(args, active_hooks)
    if args.command == "knowledge-serve":
        return _knowledge_serve(args)
    if args.command == "embedding-serve":
        return _embedding_serve(args)
    if args.command == "service-info":
        print(unconfigured_service_info().model_dump_json())
        return 0
    raise AssertionError("argparse accepted an unknown command")

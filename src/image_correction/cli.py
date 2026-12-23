"""Bounded project-local command line entrypoints."""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.safe_artifact_io import read_at_most

from .concurrency import failure_cause
from .config import (
    OFFLINE_ARTIFACT_LOADING,
    SAM3_ARTIFACT_MANIFEST_PATH,
    SAM3_ARTIFACT_MANIFEST_SHA256,
    SAM3_MODEL_SNAPSHOT_PATH,
    SAM3_REPOSITORY,
    SAM3_REVISION,
    ConfigurationError,
    ModelSetupSettings,
    ResolvedRuntimeSettings,
    load_runtime_settings,
    load_service_settings,
    resolve_runtime_settings,
)
from .correction_production import (
    CorrectionProductionError,
    CorrectionTrustedGatewayIntegrationRequiredError,
    correction_production_from_settings,
    correction_retention_plan,
    serve_correction_jobs,
)
from .correction_review_operator import (
    OperatorReviewError,
    PlacementAcceptancePacket,
    PlacementDecisionResult,
    fork_reviewed_child,
    parse_operator_review_decision,
    parse_reviewed_fork_packet,
    register_human_reviewed_plan,
)
from .correction_runtime import correction_store_from_runtime
from .editor_artifacts import (
    SdxlArtifactError,
    bootstrap_sdxl_inpaint_snapshot,
    verify_sdxl_inpaint_snapshot,
)
from .editor_concurrency_smoke import (
    EditorServiceConcurrencyError,
    run_sdxl_editor_service_concurrency_smoke,
)
from .editor_service import qwen21_bundle_from_settings
from .editor_smoke import EditorLiveSmokeError, run_sdxl_editor_live_smoke
from .embedding_families import MISTRAL_EMBEDDING_FAMILY
from .embedding_gemma2_artifacts import (
    EmbeddingGemma2ArtifactError,
    bootstrap_embeddinggemma2_snapshot,
)
from .embedding_live_smoke import (
    EmbeddingLiveSmokeError,
    run_managed_embedding_live_smoke,
)
from .embedding_server import serve_managed_embedding_service
from .external_embedding_probe import EmbeddingProbeError, run_external_embedding_probe
from .flux2_artifacts import (
    Flux2ArtifactError,
    bootstrap_flux2_artifact_bundle,
    verify_flux2_artifact_bundle,
)
from .flux2_private_http import FluxHttpError, run_flux_http_qualification
from .flux2_service_concurrency_smoke import (
    Flux2ServiceConcurrencyError,
    run_flux2_service_concurrency_qualification,
)
from .flux2_smoke import Flux2QualificationError, run_flux2_live_qualification
from .knowledge_api import ReaderBudgetTransition
from .knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    assemble_embedding_service_settings,
)
from .knowledge_server import TrustedGatewayIntegrationRequiredError, serve_curator_service
from .llama_build import LlamaBuildConfig, LlamaBuildError, LlamaSourceBuilder
from .local_editor import LocalEditorError
from .managed_service_server import (
    ManagedServiceServerError,
    managed_runtime_environment,
    serve_editor_service,
    serve_sam3_service,
)
from .model_artifacts import (
    APPROVED_LLAMA_CPP_RELEASE_MANIFEST_SHA256,
    APPROVED_LLAMA_CPP_RELEASE_TAG,
    APPROVED_LLAMA_CPP_REVISION,
    QWEN4_LMF691_MODEL_ID,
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
    OfflineArtifactDownloader,
    RuntimeArchitecture,
    RuntimeOperatingSystem,
    configured_qwen_manifest,
    load_artifact_manifest,
    relocate_artifact_manifest,
    verify_llama_cpp_runtime,
    verify_qwen_manifest,
)
from .paths import ProjectPathError, ProjectPaths
from .qwen3_vl_embedding_artifacts import (
    Qwen3VLEmbeddingArtifactError,
    bootstrap_qwen3_vl_embedding_snapshot,
)
from .qwen21_acquisition import Qwen21AcquisitionError, acquire_qwen21_package
from .qwen21_artifacts import Qwen21Component, Qwen21PackageError, Qwen21PackageSettings
from .qwen21_qualification import (
    Qwen21QualificationError,
    run_qwen21_http_qualification,
    run_qwen21_live_qualification,
    run_qwen21_service_concurrency_qualification,
)
from .qwen_embedding_artifacts import (
    QwenEmbeddingArtifactError,
    bootstrap_qwen3_embedding_snapshot,
)
from .qwen_service import QwenServiceError
from .qwen_smoke import (
    QwenLiveSmokeError,
    run_qwen_audit_smoke,
    run_qwen_concurrency_smoke,
    run_qwen_image_dependence_smoke,
)
from .r1_cli_manifests import (
    R1ManifestError,
    import_verify_replay_manifest,
    load_editor_live_smoke_manifest,
    resolve_managed_output_path,
    write_editor_live_smoke_manifest,
)
from .resource_envelope import ResourceEnvelopeError
from .sam3_smoke import Sam3LiveSmokeError, run_sam3_live_smoke
from .secrets import SecretLoader, SecretLoadError
from .service_contracts import unconfigured_service_info


class _CliResultModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class EditorLiveSmokeResult(_CliResultModel):
    passed: StrictBool
    case_count: StrictInt = Field(ge=1)
    concurrent_overlap_observed: StrictBool
    service_stopped: StrictBool


class VerifyReplayResult(_CliResultModel):
    passed: StrictBool
    verification_count: StrictInt = Field(ge=1)
    luna_replay_count: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def validate_counts(self) -> VerifyReplayResult:
        if self.luna_replay_count > self.verification_count:
            raise ValueError("Luna replay count cannot exceed verification count")
        return self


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
        "--verify-only",
        action="store_true",
        help="Read the installed model and runtime proofs without adoption or a source build",
    )
    bootstrap.add_argument(
        "--use-hf-token",
        action="store_true",
        help="Load the configured Hugging Face token only if a model download is required",
    )
    bootstrap.add_argument(
        "--build-jobs",
        type=int,
        default=None,
        help="Parallel jobs of a source build (required when the profile builds from source)",
    )
    bootstrap.add_argument(
        "--build-timeout-seconds",
        type=float,
        default=None,
        help="Deadline of a source build in seconds (required for a source build)",
    )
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

    embedding_bootstrap = subparsers.add_parser(
        "embedding-bootstrap",
        help="Verify or explicitly acquire the pinned Qwen3 embedding snapshot",
    )
    embedding_bootstrap.add_argument("--project-root", type=Path, default=Path.cwd())
    embedding_bootstrap.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    embedding_bootstrap.add_argument(
        "--download",
        action="store_true",
        help="Permit network acquisition only when the selected config also permits it",
    )
    embedding_bootstrap.add_argument(
        "--use-hf-token",
        action="store_true",
        help="Load the configured Hugging Face token only if a snapshot download is required",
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
    sam3_smoke.add_argument("--resource-cadence-seconds", type=float, required=True)

    sam3_serve = subparsers.add_parser(
        "sam3-serve",
        help="Run the configured managed SAM 3 ASGI service",
    )
    sam3_serve.add_argument("--project-root", type=Path, default=Path.cwd())
    sam3_serve.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))

    vlm_serve = subparsers.add_parser(
        "vlm-serve",
        help="Run the authenticated gateway in front of the managed Qwen VLM replicas",
    )
    vlm_serve.add_argument("--project-root", type=Path, default=Path.cwd())
    vlm_serve.add_argument("--config", type=Path, required=True)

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

    qwen21_bootstrap = subparsers.add_parser(
        "qwen21-bootstrap",
        help="Verify the pinned Qwen-Image-2.1 package; acquire missing parts only on request",
    )
    qwen21_bootstrap.add_argument("--project-root", type=Path, default=Path.cwd())
    qwen21_bootstrap.add_argument(
        "--profile", type=Path, default=Path("configs/qwen21-package.example.json")
    )
    qwen21_bootstrap.add_argument(
        "--download",
        action="store_true",
        help="Acquire missing pinned manifests when the profile also permits it",
    )
    qwen21_bootstrap.add_argument(
        "--use-hf-token",
        action="store_true",
        help="Load the profile's Hugging Face token only for an authorized Qwen download",
    )
    qwen21_bootstrap.add_argument(
        "--component",
        action="append",
        choices=[item.value for item in Qwen21Component],
        help="Limit the run to these components (repeatable); default is all four",
    )

    editor_smoke = subparsers.add_parser(
        "editor-live-smoke",
        help="Run a confirmed manifest-bound local-editor live smoke",
    )
    editor_smoke.add_argument("--project-root", type=Path, default=Path.cwd())
    editor_smoke.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    editor_smoke.add_argument("--request-manifest", type=Path, required=True)
    editor_smoke.add_argument("--output-dir", type=Path, required=True)
    editor_smoke.add_argument("--confirm-live", action="store_true")

    smoke_manifest = subparsers.add_parser(
        "editor-live-smoke-manifest",
        help="Write the hash-bound editor-live-smoke request manifest for one source image",
    )
    smoke_manifest.add_argument("--project-root", type=Path, default=Path.cwd())
    smoke_manifest.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    smoke_manifest.add_argument("--service-id", required=True)
    smoke_manifest.add_argument("--source-image", type=Path, required=True)
    smoke_manifest.add_argument("--manifest", type=Path, required=True)

    sdxl_service = subparsers.add_parser(
        "sdxl-service-qualification",
        help="Run the bounded two-request SDXL service-concurrency GPU qualification",
    )
    sdxl_service.add_argument("--project-root", type=Path, default=Path.cwd())
    sdxl_service.add_argument("--config", type=Path, required=True)
    sdxl_service.add_argument("--route-id", required=True)
    sdxl_service.add_argument("--base-report", type=Path, required=True)
    sdxl_service.add_argument("--output-dir", type=Path, required=True)
    sdxl_service.add_argument("--confirm-live", action="store_true")

    editor_serve = subparsers.add_parser(
        "editor-serve",
        help="Run one configured evidence-qualified managed editor ASGI service",
    )
    editor_serve.add_argument("--project-root", type=Path, default=Path.cwd())
    editor_serve.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    editor_serve.add_argument("--service-id", required=True)

    flux2_live = subparsers.add_parser(
        "flux2-live-qualification",
        help="Run the bounded FLUX.2 native-mask GPU qualification (base capability evidence)",
    )
    flux2_live.add_argument("--project-root", type=Path, default=Path.cwd())
    flux2_live.add_argument("--config", type=Path, required=True)
    flux2_live.add_argument("--route-id", required=True)
    flux2_live.add_argument("--source-image", type=Path, required=True)
    flux2_live.add_argument("--prompt", required=True)
    flux2_live.add_argument("--output-dir", type=Path, required=True)
    flux2_live.add_argument("--confirm-live", action="store_true")

    flux2_service = subparsers.add_parser(
        "flux2-service-qualification",
        help="Run the bounded two-request FLUX.2 service-concurrency GPU qualification",
    )
    flux2_service.add_argument("--project-root", type=Path, default=Path.cwd())
    flux2_service.add_argument("--config", type=Path, required=True)
    flux2_service.add_argument("--route-id", required=True)
    flux2_service.add_argument("--base-report", type=Path, required=True)
    flux2_service.add_argument("--output-dir", type=Path, required=True)
    flux2_service.add_argument("--confirm-live", action="store_true")

    flux2_http = subparsers.add_parser(
        "flux2-http-qualification",
        help="Run the bounded two-caller HTTP qualification for a managed FLUX.2 route",
    )
    flux2_http.add_argument("--project-root", type=Path, default=Path.cwd())
    flux2_http.add_argument("--config", type=Path, required=True)
    flux2_http.add_argument("--route-id", required=True)
    flux2_http.add_argument("--prompt", required=True)
    flux2_http.add_argument("--seed-a", type=int, required=True)
    flux2_http.add_argument("--seed-b", type=int, required=True)
    flux2_http.add_argument("--confirm-live", action="store_true")

    qwen21_live = subparsers.add_parser(
        "qwen21-live-qualification",
        help="Run the bounded Qwen-Image-2.1 reference-edit GPU qualification (base evidence)",
    )
    qwen21_live.add_argument("--project-root", type=Path, default=Path.cwd())
    qwen21_live.add_argument("--config", type=Path, required=True)
    qwen21_live.add_argument("--route-id", required=True)
    qwen21_live.add_argument("--source-image", type=Path, required=True)
    qwen21_live.add_argument("--prompt", required=True)
    qwen21_live.add_argument("--seed", type=int, required=True)
    qwen21_live.add_argument("--reference-image", type=Path, action="append", default=[])
    qwen21_live.add_argument("--reference-prompt")
    qwen21_live.add_argument("--output-dir", type=Path, required=True)
    qwen21_live.add_argument("--confirm-live", action="store_true")

    qwen21_service = subparsers.add_parser(
        "qwen21-service-qualification",
        help="Run the bounded two-request Qwen-Image-2.1 service-concurrency GPU qualification",
    )
    qwen21_service.add_argument("--project-root", type=Path, default=Path.cwd())
    qwen21_service.add_argument("--config", type=Path, required=True)
    qwen21_service.add_argument("--route-id", required=True)
    qwen21_service.add_argument("--base-report", type=Path, required=True)
    qwen21_service.add_argument("--prompt-a", required=True)
    qwen21_service.add_argument("--prompt-b", required=True)
    qwen21_service.add_argument("--seed-a", type=int, required=True)
    qwen21_service.add_argument("--seed-b", type=int, required=True)
    qwen21_service.add_argument("--output-dir", type=Path, required=True)
    qwen21_service.add_argument("--confirm-live", action="store_true")

    qwen21_http = subparsers.add_parser(
        "qwen21-http-qualification",
        help="Run the bounded two-caller HTTP qualification for a managed Qwen-Image route",
    )
    qwen21_http.add_argument("--project-root", type=Path, default=Path.cwd())
    qwen21_http.add_argument("--config", type=Path, required=True)
    qwen21_http.add_argument("--route-id", required=True)
    qwen21_http.add_argument("--prompt", required=True)
    qwen21_http.add_argument("--reference-prompt")
    qwen21_http.add_argument("--seed-a", type=int, required=True)
    qwen21_http.add_argument("--seed-b", type=int, required=True)
    qwen21_http.add_argument("--confirm-live", action="store_true")

    verify_replay = subparsers.add_parser(
        "verify-replay",
        help="Import a manifest-bound reviewed verification replay",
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
    knowledge_serve.add_argument(
        "--reader-budget-transition",
        type=ReaderBudgetTransition.parse,
        metavar="SNAPSHOT_ID:PREVIOUS_MAX_CALLS",
        help="Pin the active snapshot for an in-place Reader 2 call-cap increase",
    )

    embedding_serve = subparsers.add_parser(
        "embedding-serve",
        help="Run the configured project-local OpenAI-compatible embedding API",
    )
    embedding_serve.add_argument("--project-root", type=Path, default=Path.cwd())
    embedding_serve.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))

    embedding_smoke = subparsers.add_parser(
        "embedding-live-smoke",
        help="Run bounded real Qwen3 embedding quality, concurrency and unload checks",
    )
    embedding_smoke.add_argument("--project-root", type=Path, default=Path.cwd())
    embedding_smoke.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    embedding_smoke.add_argument("--output-dir", type=Path, required=True)
    embedding_smoke.add_argument("--confirm-live", action="store_true")

    embedding_probe = subparsers.add_parser(
        "embedding-probe",
        help="Probe the configured external knowledge embedding service and write its evidence",
    )
    embedding_probe.add_argument("--project-root", type=Path, default=Path.cwd())
    embedding_probe.add_argument("--config", type=Path, required=True)
    embedding_probe.add_argument("--output-dir", type=Path, required=True)
    embedding_probe.add_argument("--probe-text", required=True)
    embedding_probe.add_argument("--probe-contrast-text")
    embedding_probe.add_argument("--confirm-live", action="store_true")

    correction_serve = subparsers.add_parser(
        "correction-serve",
        help="Run the configured durable correction jobs API",
    )
    correction_serve.add_argument("--project-root", type=Path, default=Path.cwd())
    correction_serve.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))

    generation_run = subparsers.add_parser(
        "generation-run",
        help="Run one generation job in this process (starts real stages; needs --confirm-live)",
    )
    generation_run.add_argument("--project-root", type=Path, default=Path.cwd())
    generation_run.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    generation_run.add_argument("--prompt-file", type=Path, required=True)
    generation_run.add_argument("--enhanced-prompt-file", type=Path, default=None)
    generation_run.add_argument("--n", type=int, default=None)
    generation_run.add_argument("--generator-id", default=None)
    generation_run.add_argument("--seed", type=int, default=None)
    # Unset takes the profile's admission.default_allow_cloud (decision 296d).
    generation_run.add_argument(
        "--allow-cloud", action=argparse.BooleanOptionalAction, default=None
    )
    generation_run.add_argument("--idempotency-key", required=True)
    generation_run.add_argument("--output-dir", type=Path, required=True)
    generation_run.add_argument("--confirm-live", action="store_true")

    correction_review = subparsers.add_parser(
        "correction-review-register",
        help="Register a locally reviewed durable correction plan for one exact editor route",
    )
    correction_review.add_argument("--project-root", type=Path, default=Path.cwd())
    correction_review.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    correction_review.add_argument("--review-decision", type=Path, required=True)
    correction_review.add_argument("--confirm-reviewed-plan", action="store_true")

    correction_preview = subparsers.add_parser(
        "correction-support-preview",
        help="Freeze SAM support before generation authorization",
    )
    correction_preview.add_argument("--project-root", type=Path, default=Path.cwd())
    correction_preview.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    correction_preview.add_argument("--preview-request", type=Path, required=True)
    correction_preview.add_argument("--confirm-support-preview", action="store_true")

    relation_proposal = subparsers.add_parser(
        "correction-relation-envelope-proposal",
        help="Write a non-authoritative reviewed relation hull proposal from a frozen preview",
    )
    relation_proposal.add_argument("--project-root", type=Path, default=Path.cwd())
    relation_proposal.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    relation_proposal.add_argument("--proposal-request", type=Path, required=True)
    relation_proposal.add_argument("--output-dir", type=Path, required=True)
    relation_proposal.add_argument("--confirm-relation-proposal", action="store_true")

    correction_fork = subparsers.add_parser(
        "correction-review-fork",
        help="Import one reviewed plan into a new child job for one route or reference variant",
    )
    correction_fork.add_argument("--project-root", type=Path, default=Path.cwd())
    correction_fork.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    correction_fork.add_argument("--fork-packet", type=Path, required=True)
    correction_fork.add_argument("--confirm-reviewed-fork", action="store_true")

    placement_show = subparsers.add_parser(
        "correction-placement-show",
        help="Write an offline exact placement review with negative requirements",
    )
    placement_show.add_argument("--project-root", type=Path, default=Path.cwd())
    placement_show.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    placement_show.add_argument("--proposal-id", required=True)
    placement_show.add_argument("--output", type=Path, required=True)

    placement_final_show = subparsers.add_parser(
        "correction-placement-final-count-show",
        help="Write an offline final-count review of a placement child's current candidate",
    )
    placement_final_show.add_argument("--project-root", type=Path, default=Path.cwd())
    placement_final_show.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    placement_final_show.add_argument("--child-job-id", required=True)
    placement_final_show.add_argument("--output", type=Path, required=True)

    placement_final = subparsers.add_parser(
        "correction-placement-final-count",
        help="Record the human count of a placement child's displayed candidate image",
    )
    placement_final.add_argument("--project-root", type=Path, default=Path.cwd())
    placement_final.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))
    placement_final.add_argument("--attestation", type=Path, required=True)
    placement_final.add_argument("--confirm-final-count", action="store_true")

    retention = subparsers.add_parser(
        "correction-retention-plan",
        help="List bounded terminal correction jobs eligible for operator archival",
    )
    retention.add_argument("--project-root", type=Path, default=Path.cwd())
    retention.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))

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
    except (ConfigurationError, ProjectPathError):
        print(json.dumps({"status": "failed", "reason": "configuration_or_environment"}))
        return 2

    # R-256: show which count route attests COUNT rows; a report binding was already
    # re-verified by the load above.
    count = resolved.settings.count_verification
    count_route = (
        None
        if count is None
        else {
            "route": count.route,
            "use": count.use,
            "enforcement": {
                "generation": count.enforcement.generation,
                "editor_placed_add": count.enforcement.editor_placed_add,
            },
        }
    )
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
                "count_verification": count_route,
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


# Each embedding family runs from its own project-local environment (decision 160a):
# embeddinggemma2 needs transformers 5.19.0, which the qualified Qwen .venv cannot host.
# Environments are named by their prefix directory, so no OS-specific executable path
# appears here; ``sys.prefix`` is the same on Windows and Linux.
_EMBEDDING_FAMILY_ENVIRONMENTS: dict[str, str] = {
    "qwen3_embedding": ".venv",
    "embeddinggemma2": ".venv-embedding-gemma2",
    # Qwen3-VL-Embedding runs on the transformers release of the qualified .venv (5.17.0).
    "qwen3_vl_embedding": ".venv",
    MISTRAL_EMBEDDING_FAMILY: ".venv",
}


def _require_embedding_environment(resolved: ResolvedRuntimeSettings) -> None:
    """Require the environment of the configured embedding family."""

    binding = resolved.settings.served_embedding_binding()
    if binding is None:
        _require_project_environment(resolved)
        return
    directory = _EMBEDDING_FAMILY_ENVIRONMENTS.get(binding.family)
    if directory is None:
        raise ConfigurationError("embedding family has no approved environment")
    if directory == ".venv":
        _require_project_environment(resolved)
        return
    expected = resolved.project_paths.resolve(
        directory, approved_directories={directory}, require_exists=True
    )
    if Path(sys.prefix).resolve() != expected:
        raise ConfigurationError("command must run from the embedding family environment")


def _target_platform(resolved: ResolvedRuntimeSettings) -> ArtifactPlatform:
    vision = resolved.settings.require_vision()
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


def _require_hf_token_path(setup: ModelSetupSettings | None, requested: bool) -> None:
    """Reject an absent token path before any authenticated acquisition."""

    if requested and (setup is None or setup.hf_token_file is None):
        raise ConfigurationError("Hugging Face token path is not configured")


def _qwen_bootstrap(args: argparse.Namespace) -> int:
    try:
        if args.verify_only and (
            args.download
            or args.use_hf_token
            or args.build_jobs is not None
            or args.build_timeout_seconds is not None
            or args.cuda_architecture
        ):
            raise ConfigurationError("verify-only cannot request download, credentials or a build")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        vision = resolved.settings.require_vision()
        # Verification needs no acquisition policy; download requires the explicit one.
        setup = resolved.settings.require_model_setup() if args.download else None
        stale_lock_seconds = setup.bootstrap_stale_lock_seconds if setup is not None else None
        lock_timeout_seconds = setup.bootstrap_lock_timeout_seconds if setup is not None else None
        if vision.deployment_mode != "managed_local":
            raise ConfigurationError("external Qwen services do not own local artifacts")
        if setup is not None and not (setup.download_missing and setup.allow_network):
            raise ConfigurationError("selected config does not authorize artifact download")
        if args.use_hf_token and not args.download:
            raise ConfigurationError("Hugging Face token use requires explicit download mode")
        if args.use_hf_token and vision.model_alias == QWEN4_LMF691_MODEL_ID:
            raise ConfigurationError("the public Qwen4 measurement artifacts require no token")
        _require_hf_token_path(setup, bool(args.use_hf_token))

        from .vlm_selection import require_vision_registry_identity

        require_vision_registry_identity(vision, vision.model_alias)
        qwen_model = resolved.component_paths.get("vision_gguf")
        qwen_projector = resolved.component_paths.get("vision_mmproj")
        qwen_marker = resolved.component_paths.get("vision_artifact_manifest")
        if not all(isinstance(item, Path) for item in (qwen_model, qwen_projector, qwen_marker)):
            raise ConfigurationError("Qwen model paths are incomplete")
        assert isinstance(qwen_model, Path)
        assert isinstance(qwen_projector, Path)
        assert isinstance(qwen_marker, Path)
        assert vision.gguf_model_path is not None
        assert vision.mmproj_path is not None
        assert vision.artifact_manifest_path is not None
        qwen_manifest = configured_qwen_manifest(
            resolved.project_paths,
            model_id=vision.model_alias,
            model_path=vision.gguf_model_path,
            projector_path=vision.mmproj_path,
            marker_path=vision.artifact_manifest_path,
        )

        target = _target_platform(resolved)
        if vision.runtime_revision != APPROVED_LLAMA_CPP_REVISION:
            raise ConfigurationError("llama.cpp revision does not match the approved pin")
        if vision.runtime_release != APPROVED_LLAMA_CPP_RELEASE_TAG:
            raise ConfigurationError("llama.cpp release does not match the approved pin")
        build_config: LlamaBuildConfig | None = None
        if not args.verify_only and vision.runtime_distribution == "source_build":
            if args.build_jobs is None or args.build_timeout_seconds is None:
                raise ConfigurationError(
                    "a source build needs explicit --build-jobs and --build-timeout-seconds"
                )
            build_config = LlamaBuildConfig(
                target,
                allow_network=bool(args.download),
                parallel_jobs=args.build_jobs,
                timeout_seconds=args.build_timeout_seconds,
                cuda_architectures=tuple(args.cuda_architecture),
            )

        authentication = (
            DownloadAuthentication.TOKEN if args.use_hf_token else DownloadAuthentication.ANONYMOUS
        )
        policy = DownloadPolicy(
            enabled=bool(args.download),
            authentication=authentication,
            token_path=(setup.hf_token_file if setup is not None and args.use_hf_token else None),
        )
        if args.verify_only:
            runtime_manifest_path = resolved.component_paths.get("vision_runtime_manifest")
            executable_path = resolved.component_paths.get("vision_runtime_executable")
            if (
                runtime_manifest_path is None
                or executable_path is None
                or vision.runtime_distribution is None
            ):
                raise ConfigurationError("configured runtime proof is incomplete")
            verified_runtime = verify_llama_cpp_runtime(
                resolved.project_paths,
                distribution=vision.runtime_distribution,
                manifest_path=runtime_manifest_path,
                executable_path=executable_path,
                target=target,
            )
            qwen = verify_qwen_manifest(resolved.project_paths, qwen_manifest, fresh=True)
        else:
            qwen = ArtifactBootstrapper(
                resolved.project_paths,
                HuggingFaceHubDownloader(),
                policy=policy,
                secret_loader=SecretLoader(resolved.project_paths) if args.use_hf_token else None,
                stale_lock_seconds=stale_lock_seconds,
                lock_timeout_seconds=lock_timeout_seconds,
                lock_poll_seconds=setup.bootstrap_lock_poll_seconds if setup is not None else None,
                max_extracted_bytes=setup.bootstrap_max_extracted_bytes
                if setup is not None
                else None,
            ).ensure(qwen_manifest)
        if args.verify_only:
            runtime_evidence = {
                "mode": vision.runtime_distribution,
                "manifest_sha256": verified_runtime.manifest_sha256,
                "acquired": False,
            }
        elif vision.runtime_distribution == "release_archive":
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
                (
                    GitHubReleaseDownloader(
                        vision.runtime_release,
                        timeout_seconds=(
                            resolved.settings.require_model_setup().release_download_timeout_seconds
                        ),
                    )
                    if args.download
                    else OfflineArtifactDownloader()
                ),
                policy=DownloadPolicy(enabled=bool(args.download)),
                target_platform=target,
                stale_lock_seconds=stale_lock_seconds,
                lock_timeout_seconds=lock_timeout_seconds,
                lock_poll_seconds=setup.bootstrap_lock_poll_seconds if setup is not None else None,
                max_extracted_bytes=setup.bootstrap_max_extracted_bytes
                if setup is not None
                else None,
            ).ensure(runtime_manifest)
            runtime_evidence = {
                "mode": "release_archive",
                "manifest_sha256": verified_runtime.manifest_sha256,
                "acquired": verified_runtime.downloaded,
            }
        elif vision.runtime_distribution == "source_build":
            assert build_config is not None
            built_runtime = LlamaSourceBuilder(resolved.project_paths, build_config).build()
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
        segmentation = resolved.settings.require_segmentation()
        setup = resolved.settings.require_model_setup() if args.download else None
        if segmentation.deployment_mode != "managed_local":
            raise ConfigurationError("external SAM3 services do not own local artifacts")
        if setup is not None and not (setup.download_missing and setup.allow_network):
            raise ConfigurationError("selected config does not authorize artifact download")
        if args.use_hf_token and not args.download:
            raise ConfigurationError("Hugging Face token use requires explicit download mode")
        _require_hf_token_path(setup, bool(args.use_hf_token))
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
            token_path=(setup.hf_token_file if setup is not None and args.use_hf_token else None),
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
            stale_lock_seconds=(setup.bootstrap_stale_lock_seconds if setup is not None else None),
            lock_timeout_seconds=(
                setup.bootstrap_lock_timeout_seconds if setup is not None else None
            ),
            lock_poll_seconds=setup.bootstrap_lock_poll_seconds if setup is not None else None,
            max_extracted_bytes=setup.bootstrap_max_extracted_bytes if setup is not None else None,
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
                    "offline_only_startup": OFFLINE_ARTIFACT_LOADING["offline_only_startup"],
                },
                "credential_mode": authentication.value,
                "secrets_exposed": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _embedding_bootstrap(args: argparse.Namespace) -> int:
    """Verify or acquire only the exact pinned managed embedding snapshot."""

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_embedding_environment(resolved)
        managed, _api = assemble_embedding_service_settings(resolved)
        if managed.family == MISTRAL_EMBEDDING_FAMILY:
            from .mistral_multimodal_embedding_artifacts import verify_mistral_snapshot

            if args.download or args.use_hf_token:
                raise ConfigurationError("Mistral bootstrap requires an existing local snapshot")
            return _report_embedding_bootstrap(
                resolved.settings.profile,
                manifest_sha256=verify_mistral_snapshot(managed),
                acquired=False,
                offline_only=True,
                authentication=DownloadAuthentication.ANONYMOUS,
            )
        setup = resolved.settings.require_model_setup() if args.download else None
        if setup is not None and not (setup.download_missing and setup.allow_network):
            raise ConfigurationError("selected config does not authorize artifact download")
        if args.use_hf_token and not args.download:
            raise ConfigurationError("Hugging Face token use requires explicit download mode")
        _require_hf_token_path(setup, bool(args.use_hf_token))
        authentication = (
            DownloadAuthentication.TOKEN if args.use_hf_token else DownloadAuthentication.ANONYMOUS
        )
        policy = DownloadPolicy(
            enabled=bool(args.download),
            authentication=authentication,
            token_path=(setup.hf_token_file if setup is not None and args.use_hf_token else None),
        )
        # The family selects its own pinned manifest; nothing falls back across families.
        bootstraps = {
            "embeddinggemma2": bootstrap_embeddinggemma2_snapshot,
            "qwen3_embedding": bootstrap_qwen3_embedding_snapshot,
            "qwen3_vl_embedding": bootstrap_qwen3_vl_embedding_snapshot,
        }
        bootstrap = bootstraps.get(managed.family)
        if bootstrap is None:
            raise ConfigurationError("embedding family has no artifact bootstrap")
        verified = bootstrap(
            managed,
            policy=policy,
            secret_loader=(SecretLoader(resolved.project_paths) if args.use_hf_token else None),
            stale_lock_seconds=(setup.bootstrap_stale_lock_seconds if setup is not None else None),
            lock_timeout_seconds=(
                setup.bootstrap_lock_timeout_seconds if setup is not None else None
            ),
            lock_poll_seconds=setup.bootstrap_lock_poll_seconds if setup is not None else None,
            max_extracted_bytes=setup.bootstrap_max_extracted_bytes if setup is not None else None,
        )
    except (
        ConfigurationError,
        EmbeddingGemma2ArtifactError,
        KnowledgeRuntimeConfigurationError,
        Qwen3VLEmbeddingArtifactError,
        QwenEmbeddingArtifactError,
        SecretLoadError,
        OSError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "embedding_artifact_setup"}))
        return 2

    return _report_embedding_bootstrap(
        resolved.settings.profile,
        manifest_sha256=verified.manifest_sha256,
        acquired=verified.downloaded,
        offline_only=managed.allow_download is False,
        authentication=authentication,
    )


def _report_embedding_bootstrap(
    profile: str,
    *,
    manifest_sha256: str,
    acquired: bool,
    offline_only: bool,
    authentication: DownloadAuthentication,
) -> int:
    print(
        json.dumps(
            {
                "status": "ok",
                "profile": profile,
                "host_os": platform.system().casefold(),
                "embedding": {
                    "manifest_sha256": manifest_sha256,
                    "acquired": acquired,
                    "runtime_offline_only": offline_only,
                },
                "credential_mode": authentication.value,
                "secrets_exposed": False,
                "model_loaded": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _print_failure_cause(error: BaseException) -> None:
    """Name a failed live step's cause on stderr; stdout keeps its fixed machine-read message."""

    print("failure_cause: " + " <- ".join(failure_cause(error)), file=sys.stderr)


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
    ) as error:
        print(json.dumps({"status": "failed", "reason": "qwen_live_smoke"}))
        _print_failure_cause(error)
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
    ) as error:
        print(json.dumps({"status": "failed", "reason": "qwen_audit_smoke"}))
        _print_failure_cause(error)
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
    except (ConfigurationError, OSError, QwenLiveSmokeError, QwenServiceError, ValueError) as error:
        print(json.dumps({"status": "failed", "reason": "qwen_concurrency_smoke"}))
        _print_failure_cause(error)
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
            resource_cadence_seconds=args.resource_cadence_seconds,
        )
    except (ConfigurationError, OSError, Sam3LiveSmokeError, ValueError) as error:
        print(json.dumps({"status": "failed", "reason": "sam3_live_smoke"}))
        _print_failure_cause(error)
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


def _vlm_serve(args: argparse.Namespace) -> int:
    from .vlm_gateway import VlmGatewayError, serve_vlm_gateway

    try:
        resolved = load_service_settings(args.config, args.project_root, "vlm")
        _require_project_environment(resolved)
        serve_vlm_gateway(resolved)
    except (ConfigurationError, VlmGatewayError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "vlm_service_setup"}))
        return 2
    return 0


def _sam3_serve(args: argparse.Namespace) -> int:
    try:
        resolved = load_service_settings(args.config, args.project_root, "sam3")
        _require_project_environment(resolved)
        serve_sam3_service(resolved)
    except (ConfigurationError, ManagedServiceServerError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "sam3_service_setup"}))
        return 2
    return 0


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
        # Verification needs no acquisition policy; download requires the explicit one.
        setup = resolved.settings.require_model_setup() if args.download else None
        if setup is not None and not (setup.download_missing and setup.allow_network):
            raise ConfigurationError("selected config does not authorize artifact download")
        if args.use_hf_token and not args.download:
            raise ConfigurationError("Hugging Face token use requires explicit download mode")
        _require_hf_token_path(setup, bool(args.use_hf_token))
        if local.backend == "qwen_image_2_1":
            # Offline verification only: acquisition is the separate qwen21-bootstrap.
            if args.download or args.use_hf_token:
                raise ConfigurationError("Qwen-Image components are acquired by qwen21-bootstrap")
            qwen21_bundle_from_settings(resolved.project_paths, local)
        elif local.backend == "flux2_klein_native_mask":
            assert local.model_snapshot_path is not None
            assert local.transformer_gguf_path is not None
            assert local.text_encoder_gguf_path is not None
            if setup is not None:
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
                    stale_lock_seconds=setup.bootstrap_stale_lock_seconds,
                    lock_timeout_seconds=setup.bootstrap_lock_timeout_seconds,
                    lock_poll_seconds=setup.bootstrap_lock_poll_seconds
                    if setup is not None
                    else None,
                    max_extracted_bytes=setup.bootstrap_max_extracted_bytes
                    if setup is not None
                    else None,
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
            if (
                local.weights_variant is None
                or local.artifact_manifest_path is None
                or local.artifact_manifest_sha256 is None
            ):
                raise ConfigurationError("SDXL selected artifact identity is missing")
            if setup is not None:
                from .config import (
                    SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
                    SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256,
                )

                if (
                    local.weights_variant,
                    local.artifact_manifest_path,
                    local.artifact_manifest_sha256,
                ) != (
                    "fp16",
                    SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
                    SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256,
                ):
                    raise ConfigurationError(
                        "SDXL acquisition supports only the approved fp16 manifest"
                    )
                bootstrap_sdxl_inpaint_snapshot(
                    resolved.project_paths,
                    allow_download=True,
                    snapshot_path=snapshot_path,
                    secret_loader=(
                        SecretLoader(resolved.project_paths) if args.use_hf_token else None
                    ),
                    token_path=(setup.hf_token_file if args.use_hf_token else None),
                    stale_lock_seconds=setup.bootstrap_stale_lock_seconds,
                    lock_timeout_seconds=setup.bootstrap_lock_timeout_seconds,
                    lock_poll_seconds=setup.bootstrap_lock_poll_seconds
                    if setup is not None
                    else None,
                    max_extracted_bytes=setup.bootstrap_max_extracted_bytes
                    if setup is not None
                    else None,
                )
            else:
                verify_sdxl_inpaint_snapshot(
                    resolved.project_paths,
                    snapshot_path=snapshot_path,
                    weights_variant=local.weights_variant,
                    manifest_path=local.artifact_manifest_path,
                    manifest_sha256=local.artifact_manifest_sha256,
                )
    except (
        ArtifactBootstrapError,
        ConfigurationError,
        Flux2ArtifactError,
        LocalEditorError,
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


def _qwen21_bootstrap(args: argparse.Namespace) -> int:
    """Verify, and on explicit request acquire, the pinned Qwen-Image-2.1 package."""

    try:
        paths = ProjectPaths(args.project_root)
        settings = Qwen21PackageSettings.from_file(paths, args.profile)
        components = tuple(
            Qwen21Component(item) for item in (args.component or [c.value for c in Qwen21Component])
        )
        outcomes = acquire_qwen21_package(
            settings,
            args.profile,
            allow_download=bool(args.download),
            use_hf_token=bool(args.use_hf_token),
            components=components,
        )
    except Qwen21AcquisitionError as error:
        print(json.dumps({"status": "failed", "reason": error.code, "detail": str(error)}))
        return 2
    except (Qwen21PackageError, ValueError, OSError):
        print(json.dumps({"status": "failed", "reason": "qwen21_package_profile"}))
        return 2
    print(
        json.dumps(
            {
                "status": "ok",
                "components": [
                    {
                        "component": item.component.value,
                        "status": item.status,
                        "manifest_sha256": item.manifest_sha256,
                        "elapsed_seconds": round(item.elapsed_seconds, 3),
                    }
                    for item in outcomes
                ],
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


def _editor_live_smoke(args: argparse.Namespace) -> int:
    try:
        if not args.confirm_live:
            raise ConfigurationError("editor live smoke requires explicit confirmation")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        manifest = load_editor_live_smoke_manifest(resolved, args.request_manifest)
        local = resolved.settings.editor.local
        if local is None or local.deployment_mode != "managed_local":
            raise ConfigurationError("editor live smoke requires a managed local editor")
        service = getattr(local, "service", None)
        if service is None or service.service_id != manifest.service_id:
            raise ConfigurationError("editor smoke manifest service identity is not configured")
        if local.backend != manifest.backend:
            raise ConfigurationError(
                "editor smoke manifest backend does not match the selected service"
            )
        output_directory = resolve_managed_output_path(resolved, args.output_dir)
        with managed_runtime_environment(resolved, service.service_id):
            result = run_sdxl_editor_live_smoke(
                resolved,
                source_image=manifest.source.path,
                output_directory=output_directory,
            )
    except (
        ConfigurationError,
        EditorLiveSmokeError,
        OSError,
        R1ManifestError,
        ValueError,
    ) as error:
        print(json.dumps({"status": "failed", "reason": "editor_live_smoke"}))
        _print_failure_cause(error)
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


def _editor_live_smoke_manifest(args: argparse.Namespace) -> int:
    """Write the request manifest ``editor-live-smoke`` loads, so no digest is hand-written."""

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        manifest = write_editor_live_smoke_manifest(
            resolved,
            service_id=args.service_id,
            source_path=args.source_image,
            manifest_path=args.manifest,
        )
    except (ConfigurationError, OSError, R1ManifestError, ValueError) as error:
        print(json.dumps({"status": "failed", "reason": "editor_live_smoke_manifest"}))
        _print_failure_cause(error)
        return 2
    print(
        json.dumps(
            {
                "status": "written",
                "schema_version": manifest.schema_version,
                "service_id": manifest.service_id,
                "config_sha256": manifest.config_sha256,
                "source_path": manifest.source.path,
                "source_sha256": manifest.source.descriptor.sha256,
            },
            sort_keys=True,
        )
    )
    return 0


def _sdxl_service_qualification(args: argparse.Namespace) -> int:
    """Run the SDXL two-request service qualification against a current base report."""

    try:
        if not args.confirm_live:
            raise ConfigurationError("SDXL service qualification requires --confirm-live")
        resolved = _flux_route_settings(args, backend="sdxl_inpainting")
        local = resolved.settings.editor.local
        service = None if local is None else local.service
        if service is None:
            raise ConfigurationError("SDXL service qualification requires a managed service")
        with managed_runtime_environment(resolved, service.service_id):
            result = run_sdxl_editor_service_concurrency_smoke(
                resolved, args.base_report, args.output_dir
            )
    except (
        ConfigurationError,
        EditorLiveSmokeError,
        EditorServiceConcurrencyError,
        ManagedServiceServerError,
        ResourceEnvelopeError,
        SdxlArtifactError,
        OSError,
        ValueError,
    ) as error:
        print(json.dumps({"status": "failed", "reason": "sdxl_service_qualification"}))
        _print_failure_cause(error)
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


def _editor_serve(args: argparse.Namespace) -> int:
    try:
        resolved = load_service_settings(args.config, args.project_root, "editor")
        _require_project_environment(resolved)
        serve_editor_service(resolved, service_id=args.service_id)
    except (ConfigurationError, ManagedServiceServerError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "editor_service_setup"}))
        return 2
    return 0


def _flux_route_settings(
    args: argparse.Namespace, backend: str = "flux2_klein_native_mask"
) -> ResolvedRuntimeSettings:
    """Resolve the profile with ``editor.local`` bound to the selected managed route.

    A capacity-one listener (R2 WP12-B2b decision 56) has no ``project_editor_v1``
    route; it is selected by its ``local_services`` key alone. The SDXL service
    qualification (R2 P4a) selects its route through the same check.
    """

    resolved = load_runtime_settings(args.config, args.project_root)
    _require_project_environment(resolved)
    editor = resolved.settings.editor
    route = editor.services.get(args.route_id)
    local = editor.local_for_route(args.route_id)
    capacity_one = route is None and local is not None and local.concurrency_mode == "capacity_one"
    if (
        local is None
        or local.backend != backend
        or (not capacity_one and (route is None or route.backend != backend))
    ):
        raise ConfigurationError("selected route is not the requested managed WeeLLM route")
    route_settings = resolved.settings.model_copy(
        update={"editor": editor.model_copy(update={"local": local})}
    )
    return resolve_runtime_settings(route_settings, resolved.project_paths.root)


def _flux2_live_qualification(args: argparse.Namespace) -> int:
    """Run the bounded base GPU qualification; capability is minted only from its evidence."""

    try:
        if not args.confirm_live:
            raise ConfigurationError("FLUX live qualification requires --confirm-live")
        resolved = _flux_route_settings(args)
        report = run_flux2_live_qualification(
            resolved,
            source_image=args.source_image,
            output_directory=args.output_dir,
            prompt=args.prompt,
        )
    except (ConfigurationError, Flux2QualificationError, OSError, ValueError) as error:
        print(json.dumps({"status": "failed", "reason": "flux2_live_qualification"}))
        _print_failure_cause(error)
        return 2
    print(
        json.dumps(
            {
                "status": "passed",
                "evidence_type": report.evidence_type,
                "case_count": len(report.cases),
                "microbatch_observed": report.compatible_two_item_microbatch_observed,
                "service_concurrency_proven": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _flux2_service_qualification(args: argparse.Namespace) -> int:
    """Run the bounded two-request service qualification against a current base report."""

    try:
        if not args.confirm_live:
            raise ConfigurationError("FLUX service qualification requires --confirm-live")
        resolved = _flux_route_settings(args)
        report = run_flux2_service_concurrency_qualification(
            resolved, args.base_report, args.output_dir
        )
    except (ConfigurationError, Flux2ServiceConcurrencyError, OSError, ValueError) as error:
        print(json.dumps({"status": "failed", "reason": "flux2_service_qualification"}))
        _print_failure_cause(error)
        return 2
    print(
        json.dumps(
            {
                "status": "passed",
                "evidence_type": report.evidence_type,
                "service_microbatch_observed": True,
            },
            sort_keys=True,
        )
    )
    return 0


def _flux2_http_qualification(args: argparse.Namespace) -> int:
    try:
        if not args.confirm_live:
            raise FluxHttpError("FLUX HTTP qualification requires --confirm-live")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        report = run_flux_http_qualification(
            resolved,
            config_path=args.config,
            route_id=args.route_id,
            prompt=args.prompt,
            seed_a=args.seed_a,
            seed_b=args.seed_b,
        )
    except (ConfigurationError, FluxHttpError, OSError, ValueError) as error:
        print(json.dumps({"status": "failed", "reason": "flux2_http_qualification"}))
        _print_failure_cause(error)
        return 2
    print(
        json.dumps(
            {
                "status": "passed",
                "evidence_type": report.evidence_type,
                "two_http_callers_observed": True,
                "exercised_reference_count": report.exercised_reference_count,
                "pixel_exact_supported": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _qwen21_live_qualification(args: argparse.Namespace) -> int:
    """Run the bounded Qwen base GPU qualification; capability needs the service report too."""

    try:
        if not args.confirm_live:
            raise ConfigurationError("Qwen-Image live qualification requires --confirm-live")
        resolved = _flux_route_settings(args, "qwen_image_2_1")
        report = run_qwen21_live_qualification(
            resolved,
            args.source_image,
            args.output_dir,
            prompt=args.prompt,
            seed=args.seed,
            reference_images=tuple(args.reference_image),
            reference_prompt=args.reference_prompt,
        )
    except (ConfigurationError, Qwen21QualificationError, OSError, ValueError) as error:
        print(json.dumps({"status": "failed", "reason": "qwen21_live_qualification"}))
        _print_failure_cause(error)
        return 2
    print(
        json.dumps(
            {
                "status": "passed",
                "evidence_type": report.evidence_type,
                "case_count": len(report.cases),
                "prompt_too_long_rejected": True,
                "service_concurrency_proven": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _qwen21_service_qualification(args: argparse.Namespace) -> int:
    """Run the bounded two-request Qwen service qualification against a current base."""

    try:
        if not args.confirm_live:
            raise ConfigurationError("Qwen-Image service qualification requires --confirm-live")
        resolved = _flux_route_settings(args, "qwen_image_2_1")
        report = run_qwen21_service_concurrency_qualification(
            resolved,
            args.base_report,
            args.output_dir,
            prompts=(args.prompt_a, args.prompt_b),
            seeds=(args.seed_a, args.seed_b),
        )
    except (ConfigurationError, Qwen21QualificationError, OSError, ValueError) as error:
        print(json.dumps({"status": "failed", "reason": "qwen21_service_qualification"}))
        _print_failure_cause(error)
        return 2
    print(
        json.dumps(
            {
                "status": "passed",
                "evidence_type": report.evidence_type,
                "service_microbatch_observed": True,
            },
            sort_keys=True,
        )
    )
    return 0


def _qwen21_http_qualification(args: argparse.Namespace) -> int:
    try:
        if not args.confirm_live:
            raise ConfigurationError("Qwen-Image HTTP qualification requires --confirm-live")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        report = run_qwen21_http_qualification(
            resolved,
            config_path=args.config,
            route_id=args.route_id,
            prompt=args.prompt,
            reference_prompt=args.reference_prompt,
            seed_a=args.seed_a,
            seed_b=args.seed_b,
        )
    except (ConfigurationError, Qwen21QualificationError, OSError, ValueError, KeyError) as error:
        print(json.dumps({"status": "failed", "reason": "qwen21_http_qualification"}))
        _print_failure_cause(error)
        return 2
    print(
        json.dumps(
            {
                "status": "passed",
                "evidence_type": report.evidence_type,
                "two_http_callers_observed": True,
                "exercised_reference_count": report.exercised_reference_count,
                "pixel_exact_supported": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _verify_replay(args: argparse.Namespace) -> int:
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        verified = import_verify_replay_manifest(resolved, args.replay_manifest)
        result = VerifyReplayResult(
            passed=True,
            verification_count=verified.verification_count,
            luna_replay_count=verified.luna_replay_count,
        )
    except (ConfigurationError, OSError, R1ManifestError, ValueError):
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
        resolved = load_service_settings(args.config, args.project_root, "knowledge")
        _require_project_environment(resolved)
        transition = getattr(args, "reader_budget_transition", None)
        if transition is None:
            serve_curator_service(resolved)
        else:
            serve_curator_service(resolved, reader_budget_transition=transition)
    except TrustedGatewayIntegrationRequiredError:
        print(
            json.dumps({"status": "unsupported", "reason": "trusted_gateway_integration_required"})
        )
        return 2
    except (ConfigurationError, KnowledgeRuntimeConfigurationError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "knowledge_service_setup"}))
        return 2
    return 0


def _embedding_serve(args: argparse.Namespace) -> int:
    try:
        resolved = load_service_settings(args.config, args.project_root, "embedding")
        _require_embedding_environment(resolved)
        serve_managed_embedding_service(resolved)
    except (ConfigurationError, KnowledgeRuntimeConfigurationError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "embedding_service_setup"}))
        return 2
    return 0


def _embedding_probe(args: argparse.Namespace) -> int:
    try:
        if not args.confirm_live:
            raise ConfigurationError("embedding probe requires explicit confirmation")
        resolved = load_service_settings(args.config, args.project_root, "knowledge")
        _require_project_environment(resolved)
        result = run_external_embedding_probe(
            resolved,
            output_directory=args.output_dir,
            probe_text=args.probe_text,
            probe_contrast_text=getattr(args, "probe_contrast_text", None),
        )
    except EmbeddingProbeError as error:
        print(json.dumps({"status": "failed", "reason": error.code, "detail": error.detail}))
        return 2
    except (ConfigurationError, KnowledgeRuntimeConfigurationError, OSError, ValueError) as error:
        print(json.dumps({"status": "failed", "reason": "embedding_probe_setup"}))
        _print_failure_cause(error)
        return 2
    print(
        json.dumps(
            {
                "status": "passed",
                "evidence_path": result.evidence_path,
                "sha256": result.sha256,
                "probe_revision": result.probe_revision,
                "backend_extension_policy": result.backend_extension_policy,
                "dimensions": result.dimensions,
                "observed_batch_size": result.observed_batch_size,
            },
            sort_keys=True,
        )
    )
    return 0


def _embedding_live_smoke(args: argparse.Namespace) -> int:
    try:
        if not args.confirm_live:
            raise ConfigurationError("embedding live smoke requires explicit confirmation")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_embedding_environment(resolved)
        evidence = asyncio.run(
            run_managed_embedding_live_smoke(
                resolved,
                output_directory=args.output_dir,
            )
        )
    except (
        ConfigurationError,
        EmbeddingLiveSmokeError,
        KnowledgeRuntimeConfigurationError,
        OSError,
        ValueError,
    ) as error:
        print(json.dumps({"status": "failed", "reason": "embedding_live_smoke"}))
        _print_failure_cause(error)
        return 2
    print(
        json.dumps(
            {
                "status": "passed" if evidence.passed else "failed",
                "schema_version": evidence.schema_version,
                "semantic_smoke_passed": evidence.semantic_smoke_passed,
                "concurrency_passed": evidence.concurrency_passed,
                "vram_released": evidence.vram_released,
                "service_closed": evidence.service_closed,
                "evidence_path": evidence.evidence_path,
            },
            sort_keys=True,
        )
    )
    return 0 if evidence.passed else 3


def _correction_serve(args: argparse.Namespace) -> int:
    try:
        resolved = load_service_settings(args.config, args.project_root, "correction")
        _require_project_environment(resolved)
        serve_correction_jobs(resolved)
    except CorrectionTrustedGatewayIntegrationRequiredError:
        print(
            json.dumps({"status": "unsupported", "reason": "trusted_gateway_integration_required"})
        )
        return 2
    except (ConfigurationError, CorrectionProductionError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "correction_service_setup"}))
        return 2
    return 0


# Protocol-bound extension commands. ``generation-run`` is implemented by ``generation_entry``,
# which registers it, so the qualified evidence scopes (which contain this module) do not import
# the generation pipeline (an import would change the implementation hashes of qualified routes).
_COMMAND_EXTENSIONS: dict[str, Callable[[argparse.Namespace], int]] = {}


def register_command_extension(command: str, handler: Callable[[argparse.Namespace], int]) -> None:
    """Register (or replace) the handler of an extension subcommand."""

    _COMMAND_EXTENSIONS[command] = handler


def _generation_run(args: argparse.Namespace) -> int:
    handler = _COMMAND_EXTENSIONS.get("generation-run")
    if handler is None:
        print(json.dumps({"status": "failed", "reason": "generation_entry_not_loaded"}))
        return 2
    return handler(args)


def _correction_review_register(args: argparse.Namespace) -> int:
    try:
        if not args.confirm_reviewed_plan:
            raise OperatorReviewError("operator confirmation is required")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        correction = resolved.settings.correction
        if correction is None or correction.service.development_actor_id is None:
            raise OperatorReviewError("local operator review requires a loopback development actor")
        decision_path = resolved.project_paths.resolve(
            args.review_decision,
            approved_directories={"runs"},
            require_exists=True,
        )
        maximum = correction.service.max_metadata_bytes
        with decision_path.open("rb") as decision_file:
            payload = read_at_most(decision_file, maximum + 1)
        decision = parse_operator_review_decision(payload, max_bytes=maximum)
        if decision.actor_id != correction.service.development_actor_id:
            raise OperatorReviewError("review actor differs from the local service actor")
        composition = correction_production_from_settings(resolved)
        try:
            authorization_id, created = register_human_reviewed_plan(
                composition,
                decision,
                evaluated_at=datetime.now(UTC),
            )
        finally:
            asyncio.run(composition.runtime.close())
    except (
        ConfigurationError,
        CorrectionProductionError,
        OperatorReviewError,
        OSError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "correction_review_registration"}))
        return 2
    print(
        json.dumps(
            {
                "status": "registered",
                "job_id": decision.job_id,
                "authorization_id": authorization_id,
                "created": created,
                "model_or_editor_invoked": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _correction_support_preview(args: argparse.Namespace) -> int:
    from .correction_jobs import CorrectionJobConflictError
    from .correction_production import _support_preview_executor
    from .correction_review_operator import parse_support_preview_request, preview_reviewed_support
    from .support_preview import SupportPreviewError

    try:
        if not args.confirm_support_preview:
            raise OperatorReviewError("support preview confirmation is required")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        correction = resolved.settings.correction
        if correction is None or correction.service.development_actor_id is None:
            raise OperatorReviewError("local preview requires a loopback development actor")
        path = resolved.project_paths.resolve(
            args.preview_request, approved_directories={"runs"}, require_exists=True
        )
        with path.open("rb") as handle:
            data = read_at_most(handle, correction.service.max_metadata_bytes + 1)
        if len(data) > correction.service.max_metadata_bytes:
            raise OperatorReviewError("support preview packet exceeds the configured bound")
        packet = parse_support_preview_request(
            data, max_bytes=correction.service.max_metadata_bytes
        )
        if packet.actor_id != correction.service.development_actor_id:
            raise OperatorReviewError("preview actor differs from local service actor")
        composition = correction_production_from_settings(resolved)
        try:
            result = preview_reviewed_support(
                composition,
                packet,
                evaluated_at=datetime.now(UTC),
                sam_executor=_support_preview_executor(resolved),
            )
        finally:
            asyncio.run(composition.runtime.close())
    except (SupportPreviewError, CorrectionJobConflictError) as error:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "reason": "correction_support_preview",
                    "reason_code": (
                        "support_preview_conflict"
                        if isinstance(error, CorrectionJobConflictError)
                        else error.code
                    ),
                }
            )
        )
        return 2
    except (
        ConfigurationError,
        CorrectionProductionError,
        OperatorReviewError,
        OSError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "correction_support_preview"}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


def _correction_relation_envelope_proposal(args: argparse.Namespace) -> int:
    """Write review material only; nothing here registers, debits or calls a model."""
    from .correction_review_operator import (
        RelationProposalRefusedError,
        parse_relation_proposal_request,
        propose_relation_envelope,
    )
    from .support_preview import SupportPreviewError, canonical_json

    try:
        if not args.confirm_relation_proposal:
            raise OperatorReviewError("relation proposal confirmation is required")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        correction = resolved.settings.correction
        if correction is None or correction.service.development_actor_id is None:
            raise OperatorReviewError("local proposal requires a loopback development actor")
        path = resolved.project_paths.resolve(
            args.proposal_request, approved_directories={"runs"}, require_exists=True
        )
        with path.open("rb") as handle:
            data = read_at_most(handle, correction.service.max_metadata_bytes + 1)
        packet = parse_relation_proposal_request(
            data, max_bytes=correction.service.max_metadata_bytes
        )
        if packet.actor_id != correction.service.development_actor_id:
            raise OperatorReviewError("proposal actor differs from local service actor")
        output = resolved.project_paths.resolve(args.output_dir, approved_directories={"runs"})
        composition = correction_production_from_settings(resolved)
        try:
            proposal = propose_relation_envelope(
                composition, packet, evaluated_at=datetime.now(UTC)
            )
        finally:
            asyncio.run(composition.runtime.close())
        # Create-only: an existing directory is never reused or overwritten.
        output.mkdir(parents=True, exist_ok=False)
        for name, content in sorted(proposal.images.items()):
            with (output / name).open("xb") as destination:
                destination.write(content)
        with (output / "proposal.json").open("xb") as destination:
            destination.write(canonical_json(proposal.report))
    except (RelationProposalRefusedError, SupportPreviewError) as error:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "reason": "correction_relation_envelope_proposal",
                    "reason_code": error.code,
                }
            )
        )
        return 2
    except (
        ConfigurationError,
        CorrectionProductionError,
        OperatorReviewError,
        OSError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "correction_relation_envelope_proposal"}))
        return 2
    print(
        json.dumps(
            {
                "status": proposal.report["status"],
                "reason_code": proposal.report["reason_code"],
                "job_id": packet.job_id,
                "output_dir": output.relative_to(resolved.project_paths.root).as_posix(),
                "envelope_sha256": proposal.report["envelope_sha256"],
                "overlap_count": proposal.report["overlap_count"],
                "authority": "none",
                "editor_invoked": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _correction_review_fork(args: argparse.Namespace) -> int:
    try:
        if not args.confirm_reviewed_fork:
            raise OperatorReviewError("operator confirmation is required")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        correction = resolved.settings.correction
        if correction is None or correction.service.development_actor_id is None:
            raise OperatorReviewError("local operator review requires a loopback development actor")
        packet_path = resolved.project_paths.resolve(
            args.fork_packet,
            approved_directories={"runs"},
            require_exists=True,
        )
        maximum = correction.service.max_metadata_bytes
        with packet_path.open("rb") as packet_file:
            payload = read_at_most(packet_file, maximum + 1)
        packet = parse_reviewed_fork_packet(payload, max_bytes=maximum)
        if (
            not isinstance(packet, PlacementAcceptancePacket)
            and packet.parent_actor_id != correction.service.development_actor_id
        ):
            raise OperatorReviewError("fork actor differs from the local service actor")
        composition = correction_production_from_settings(resolved)
        try:
            if isinstance(packet, PlacementAcceptancePacket):
                publication = composition.runtime.store.get_placement_publication(
                    packet.proposal_id
                )
                if (
                    publication is None
                    or publication.parent_actor_id != correction.service.development_actor_id
                ):
                    raise OperatorReviewError(
                        "placement actor differs from the local service actor"
                    )
                result = fork_reviewed_child(
                    composition,
                    packet,
                    evaluated_at=datetime.now(UTC),
                    reviewer_id=correction.service.development_actor_id,
                )
            else:
                result = fork_reviewed_child(composition, packet, evaluated_at=datetime.now(UTC))
        finally:
            asyncio.run(composition.runtime.close())
    except (
        ConfigurationError,
        CorrectionProductionError,
        OperatorReviewError,
        OSError,
        ValueError,
    ):
        print(json.dumps({"status": "failed", "reason": "correction_review_fork"}))
        return 2
    if isinstance(result, PlacementDecisionResult):
        print(
            json.dumps(
                {
                    "status": result.decision,
                    "proposal_id": result.proposal_id,
                    "child_job_id": result.child_job_id,
                    "authorization_id": result.authorization_id,
                    "model_or_editor_invoked": False,
                },
                sort_keys=True,
            )
        )
        return 0
    print(
        json.dumps(
            {
                "status": "imported",
                "child_job_id": result.child_job_id,
                "child_etag": result.child_etag,
                "child_state": result.child_state.value,
                "review_bundle_sha256": result.review_bundle_sha256,
                "plan_sha256": result.plan_sha256,
                "semantic_content_sha256": result.semantic_content_sha256,
                "lineage_sha256": result.lineage_sha256,
                "created": result.created,
                "model_or_editor_invoked": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _correction_placement_show(args: argparse.Namespace) -> int:
    from image_correction.correction_jobs import CorrectionArtifactKind
    from image_correction.correction_production import job_route_chain
    from image_correction.correction_runtime import correction_store_from_runtime
    from image_correction.reviewed_authorizations import runtime_config_sha256
    from image_correction.reviewed_placement import (
        placement_review_html,
        validate_proposal_configuration,
        validate_stored_proposal,
    )

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        store = correction_store_from_runtime(resolved)
        if resolved.settings.correction is None:
            raise ValueError("placement correction settings are unavailable")
        proposal = validate_stored_proposal(
            store,
            args.proposal_id,
            config_sha256=runtime_config_sha256(resolved),
            evaluated_at=datetime.now(UTC),
            max_metadata_bytes=resolved.settings.correction.service.max_metadata_bytes,
        )
        validate_proposal_configuration(
            proposal,
            resolved,
            route_chain=job_route_chain(resolved, store, proposal.parent_job_id),
        )
        record = next(
            item
            for item in store.artifacts_for_job(proposal.parent_job_id)
            if item.kind is CorrectionArtifactKind.SOURCE_IMAGE
        )
        content = placement_review_html(proposal, store.read_artifact(record.artifact_id))
        output = resolved.project_paths.resolve(args.output, approved_directories={"runs"})
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as destination:
            destination.write(content)
    except (ConfigurationError, OSError, ValueError, RuntimeError):
        print(json.dumps({"status": "failed", "reason": "placement_review_display"}))
        return 2
    print(
        json.dumps(
            {
                "status": "display_written",
                "proposal_id": proposal.proposal_id,
                "output": output.relative_to(resolved.project_paths.root).as_posix(),
            }
        )
    )
    return 0


def _correction_placement_final_count_show(args: argparse.Namespace) -> int:
    from image_correction.correction_jobs import CorrectionJobState
    from image_correction.correction_runtime import correction_store_from_runtime
    from image_correction.reviewed_placement import placement_final_count_review_html

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        store = correction_store_from_runtime(resolved)
        child = store.get_job(args.child_job_id)
        if child is None or child.state is not CorrectionJobState.AWAITING_CANDIDATE_REVIEW:
            raise ValueError("placement child is not awaiting candidate review")
        current = [
            item
            for item in store.candidates_for_job(child.job_id)
            if item.ordinal == child.candidate_index and item.reviewable
        ]
        if len(current) != 1:
            raise ValueError("placement child has no current reviewable candidate")
        content = placement_final_count_review_html(store, current[0])
        output = resolved.project_paths.resolve(args.output, approved_directories={"runs"})
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as destination:
            destination.write(content)
    except (ConfigurationError, OSError, ValueError, RuntimeError):
        print(json.dumps({"status": "failed", "reason": "placement_final_count_display"}))
        return 2
    print(
        json.dumps(
            {
                "status": "display_written",
                "child_job_id": child.job_id,
                "candidate_ordinal": current[0].ordinal,
                "output": output.relative_to(resolved.project_paths.root).as_posix(),
            }
        )
    )
    return 0


def _correction_placement_final_count(args: argparse.Namespace) -> int:
    from image_correction.correction_review_operator import record_placement_final_count

    try:
        if not args.confirm_final_count:
            raise OperatorReviewError("final count confirmation is required")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        correction = resolved.settings.correction
        if correction is None or correction.service.development_actor_id is None:
            raise OperatorReviewError("local final count requires a loopback development actor")
        path = resolved.project_paths.resolve(
            args.attestation, approved_directories={"runs"}, require_exists=True
        )
        maximum = correction.service.max_metadata_bytes
        with path.open("rb") as handle:
            payload = read_at_most(handle, maximum + 1)
        if len(payload) > maximum:
            raise OperatorReviewError("final count attestation exceeds the configured bound")
        composition = correction_production_from_settings(resolved)
        try:
            child_id = loads_bounded(payload, max_depth=MAX_STORED_JSON_DEPTH).get("child_job_id")
            child = (
                composition.runtime.store.get_job(child_id) if isinstance(child_id, str) else None
            )
            if child is None or child.actor_id != correction.service.development_actor_id:
                raise OperatorReviewError("final count actor differs from the local service actor")
            result = record_placement_final_count(
                composition,
                payload,
                evaluated_at=datetime.now(UTC),
                reviewer_id=correction.service.development_actor_id,
            )
        finally:
            asyncio.run(composition.runtime.close())
    except (
        ConfigurationError,
        CorrectionProductionError,
        OperatorReviewError,
        OSError,
        ValueError,
        AttributeError,
        RuntimeError,
    ):
        print(json.dumps({"status": "failed", "reason": "correction_placement_final_count"}))
        return 2
    print(
        json.dumps(
            {
                "status": "recorded",
                "child_job_id": result.child_job_id,
                "candidate_ordinal": result.candidate_ordinal,
                "attestation_artifact_id": result.attestation_artifact_id,
                "model_or_editor_invoked": False,
            },
            sort_keys=True,
        )
    )
    return 0


def _correction_retention_plan(args: argparse.Namespace) -> int:
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        job_ids = correction_retention_plan(resolved)
        store = correction_store_from_runtime(resolved)
        jobs = tuple(store.get_job(job_id) for job_id in job_ids)
        if any(job is None or not job.state.is_terminal for job in jobs):
            raise CorrectionProductionError("retention candidate changed during reporting")
        correction = resolved.settings.correction
        if correction is None:
            raise CorrectionProductionError("correction retention is not configured")
    except (ConfigurationError, CorrectionProductionError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "correction_retention_plan"}))
        return 2
    print(
        json.dumps(
            {
                "status": "ok",
                "retention_seconds": correction.store.retention_seconds,
                "candidate_count": len(jobs),
                "jobs": [
                    {
                        "job_id": job.job_id,
                        "actor_id": job.actor_id,
                        "state": job.state.value,
                        "updated_at": job.updated_at.isoformat(),
                    }
                    for job in jobs
                    if job is not None
                ],
                "destructive_action_performed": False,
            },
            sort_keys=True,
        )
    )
    return 0


def main(
    argv: Sequence[str] | None = None,
) -> int:
    """Run one bounded command without starting a long-lived service."""

    args = _build_parser().parse_args(argv)
    if args.command == "embedding-live-smoke" and args.confirm_live:
        from .resources import TorchPrecisionError, initialize_owned_torch_precision

        try:
            resolved = load_runtime_settings(args.config, args.project_root)
            managed, _api = assemble_embedding_service_settings(resolved)
            initialize_owned_torch_precision((managed.allow_tf32,), "cli")
        except (
            ConfigurationError,
            KnowledgeRuntimeConfigurationError,
            TorchPrecisionError,
        ) as error:
            print(
                json.dumps(
                    {"status": "failed", "reason": getattr(error, "code", "embedding_live_smoke")}
                )
            )
            _print_failure_cause(error)
            return 2
    if args.command == "doctor":
        return _doctor(args.project_root, args.config)
    if args.command == "qwen-bootstrap":
        return _qwen_bootstrap(args)
    if args.command == "sam3-bootstrap":
        return _sam3_bootstrap(args)
    if args.command == "embedding-bootstrap":
        return _embedding_bootstrap(args)
    if args.command == "qwen-live-smoke":
        return _qwen_live_smoke(args)
    if args.command == "qwen-audit-smoke":
        return _qwen_audit_smoke(args)
    if args.command == "qwen-concurrency-smoke":
        return _qwen_concurrency_smoke(args)
    if args.command == "sam3-live-smoke":
        return _sam3_live_smoke(args)
    if args.command == "sam3-serve":
        return _sam3_serve(args)
    if args.command == "vlm-serve":
        return _vlm_serve(args)
    if args.command == "editor-bootstrap":
        return _editor_bootstrap(args)
    if args.command == "qwen21-bootstrap":
        return _qwen21_bootstrap(args)
    if args.command == "editor-live-smoke":
        return _editor_live_smoke(args)
    if args.command == "editor-live-smoke-manifest":
        return _editor_live_smoke_manifest(args)
    if args.command == "sdxl-service-qualification":
        return _sdxl_service_qualification(args)
    if args.command == "editor-serve":
        return _editor_serve(args)
    if args.command == "flux2-live-qualification":
        return _flux2_live_qualification(args)
    if args.command == "flux2-service-qualification":
        return _flux2_service_qualification(args)
    if args.command == "flux2-http-qualification":
        return _flux2_http_qualification(args)
    if args.command == "qwen21-live-qualification":
        return _qwen21_live_qualification(args)
    if args.command == "qwen21-service-qualification":
        return _qwen21_service_qualification(args)
    if args.command == "qwen21-http-qualification":
        return _qwen21_http_qualification(args)
    if args.command == "verify-replay":
        return _verify_replay(args)
    if args.command == "knowledge-serve":
        return _knowledge_serve(args)
    if args.command == "embedding-serve":
        return _embedding_serve(args)
    if args.command == "embedding-live-smoke":
        return _embedding_live_smoke(args)
    if args.command == "embedding-probe":
        return _embedding_probe(args)
    if args.command == "correction-serve":
        return _correction_serve(args)
    if args.command == "generation-run":
        return _generation_run(args)
    if args.command == "correction-review-register":
        return _correction_review_register(args)
    if args.command == "correction-review-fork":
        return _correction_review_fork(args)
    if args.command == "correction-support-preview":
        return _correction_support_preview(args)
    if args.command == "correction-relation-envelope-proposal":
        return _correction_relation_envelope_proposal(args)
    if args.command == "correction-placement-show":
        return _correction_placement_show(args)
    if args.command == "correction-placement-final-count-show":
        return _correction_placement_final_count_show(args)
    if args.command == "correction-placement-final-count":
        return _correction_placement_final_count(args)
    if args.command == "correction-retention-plan":
        return _correction_retention_plan(args)
    if args.command == "service-info":
        print(unconfigured_service_info().model_dump_json())
        return 0
    raise AssertionError("argparse accepted an unknown command")

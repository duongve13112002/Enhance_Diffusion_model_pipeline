"""Live qualification, route binding and HTTP evidence for managed Qwen-Image-2.1.

Three stages, each bound to the current implementation and configuration hashes:

1. Base: the parent proves header-only key/shape/dtype closure of the verified
   component files; the production transient-child ``EditorProcessAdapter`` edits the
   qualification source (plus, when the profile enables references, one request with
   exactly ``reference_hard_limit`` ordered references) and rejects an over-budget
   instruction with ``prompt_too_long`` before any child starts. The parent samples
   device memory and the owned process-tree RSS while each child runs.
2. Service: a fresh qualification-only service admits two overlapping same-source
   requests and observes one compatible two-request micro-batch.
3. HTTP: an owned ``serve-editor`` child for the named route serves two concurrent
   multipart callers (plus the reference request when enabled); a foreign capability
   is rejected before admission.

Stages 1 and 2 together mint the route capability (``load_qwen21_route_binding``).
Serving references and production routing additionally require the stage 3 report.
Qwen-Image-2.1 has no native mask in the pinned pipeline, so every capability here is
instruction/reference editing with ``mask_transport=none``.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self, cast

import httpx
from PIL import Image, ImageChops, ImageStat
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictFloat,
    StrictInt,
    model_serializer,
    model_validator,
)

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

from .concurrency import (
    ConcurrencySnapshot,
    QualificationCheck,
    QualificationCheckError,
    failure_cause,
    qualification_failed_check,
)
from .config import (
    QWEN21_MAX_REFERENCE_IMAGES,
    QWEN21_ROPE_POSITION_LIMIT,
    LocalEditorSettings,
    ResolvedRuntimeSettings,
    loopback_test_security_identity,
    resolve_runtime_settings,
)
from .contracts import ImageSize
from .editor_concurrency_smoke import (
    ServiceBatchEvidence,
    ServiceCallerEvidence,
    ServiceCandidateEvidence,
    ServiceWorkerCleanupEvidence,
    _payload,
)
from .editor_contracts import (
    MAX_TEXT,
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditorReferenceBinding,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    IdempotencySupport,
    ImageRole,
    MaskTransport,
    PreservationBinding,
    PreservationMode,
    RawCandidateProvenance,
    ReferenceSupport,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
    reference_input_manifest,
)
from .editor_model_packages import EditorModelPackageError
from .editor_package_identity import (
    EditorPackageIdentity,
    PackageIdentityError,
    configured_package_identity,
    require_package_identity,
    require_served_labels,
)
from .editor_process import (
    EditorProcessAdapter,
    EditorProcessConfig,
    _creation_flags,
    _process_tree_rss_bytes,
    project_editor_environment,
    project_editor_python,
)
from .editor_safetensors import preflight_safetensors_package
from .editor_service import (
    EditorBatchObservation,
    editor_capacity_wire,
    editor_resource_envelope_from_settings,
    editor_service_config_from_settings,
    editor_service_for_concurrency_qualification_from_settings,
    qwen21_backend_config_from_settings,
    qwen21_bundle_from_settings,
)
from .flux2_private_http import (
    FluxHttpError,
    OwnedSampleMisses,
    _client_config,
    _json_sha256,
    _owned_tree_gone,
    _sample_owned,
    _service_info,
    _stop_owned,
    service_settle_failures,
)
from .flux2_service_concurrency_smoke import (
    Flux2ServiceConcurrencyError,
    _qualification_timeouts,
    _require_fresh_service,
    _run_callers,
)
from .flux2_smoke import (
    GpuSample,
    _recompute_reported_resource_envelope,
    _resources_returned,
)
from .image_headers import read_encoded_image_header, validate_encoded_image_header
from .linux_process_ownership import (
    LinuxLaunchError,
    LinuxOwnedProcess,
    check_linux_ownership_setup,
)
from .local_editor import EditorWorkItem, LocalEditorError
from .managed_service_server import managed_runtime_environment
from .paths import ProjectPathError, resolve_project_path
from .prompt_contract import PromptContract
from .qualification_settings import QualificationCriteria, qualification_from_runtime
from .qwen21_artifacts import Qwen21PackageError
from .qwen21_component_mapping import (
    QWEN21_GGUF_KEYMAP,
    TEXT_ENCODER_QUANTIZED_COUNT,
    TEXT_ENCODER_UNUSED_PARAMETERS,
    TRANSFORMER_GGUF_TYPE_COUNTS,
    TRANSFORMER_RAW_TENSOR_COUNT,
    VAE_TENSOR_COUNT,
    prove_qwen21_closure,
)
from .qwen21_editor import (
    QWEN21_BACKEND_ID,
    QWEN21_PROMPT_TOO_LONG,
    Qwen21BackendConfig,
    Qwen21PositionBudget,
    Qwen21ReferenceEditBackend,
    condition_frames,
)
from .qwen_condition_size import (
    ConditionSizePolicy,
    QwenGeometryObservation,
    QwenSizingError,
    QwenSizingPlan,
    build_sizing_plan,
)
from .qwen_smoke import MissedSamples, _gpu_memory_snapshot, required_sample, sample_or_miss
from .references import ReferenceRole
from .resource_envelope import (
    ResourceEnvelope,
    ResourceEnvelopeEvidence,
    ResourceInventoryProbe,
)
from .safe_artifact_io import read_bounded_project_file
from .sam3_process_ownership import WindowsJob, WindowsOwnedProcess

if TYPE_CHECKING:
    from .editor_service import EditorManagedService

BASE_REPORT = "qwen21-qualification.json"
BASE_FAILURE = "qwen21-qualification-failure.json"
SERVICE_REPORT = "qwen21-service-concurrency.json"
SERVICE_FAILURE = "qwen21-service-concurrency-failure.json"
HTTP_REPORT = "qwen21-http-qualification.json"
HTTP_FAILURE = "http-failure.json"
_MAX_REPORT_BYTES = 4 * 1024 * 1024
_MAX_PROVENANCE_BYTES = 65_536
# Measurement cadence of the parent-side VRAM/RSS sampler (the FLUX runner uses the
# same 0.2 s): an evidence-resolution constant, not an operational setting.
_SAMPLE_SECONDS = 0.2
# An instruction edit must visibly change the source (mean absolute RGB difference).
# Evidence floor shared with the FLUX qualification's full-mask edit check.
_BASE_CASE_IDS = {"instruction": "qwen-base-instruction", "reference": "qwen-base-reference"}
_REJECTION_ID = "qwen-base-prompt-too-long"
SERVICE_IDS = frozenset({"qwen-service-a", "qwen-service-b"})
HTTP_CALLER_IDS = frozenset({"qwen-http-a", "qwen-http-b"})
HTTP_REFERENCE_ID = "qwen-http-reference"
_HTTP_WRONG_ID = "qwen-http-wrong"
BASE_IMPLEMENTATION_FILES = (
    "qualification_settings.py",
    "image_generation.py",
    "image_generation_client.py",
    "reference_generation.py",
    "reference_dispatch.py",
    "qwen21_qualification.py",
    "prompt_contract.py",
    "prompt_budget.py",
    "qwen_prompt_contract.py",
    "qwen_prompt_tokens.py",
    "qwen_condition_size.py",
    "qwen_condition_diagnostic.py",
    "qwen21_editor.py",
    "editor_safetensors.py",
    # R2 P4a (D3): the package identity the reports record.
    "editor_package_identity.py",
    "qwen21_artifacts.py",
    "qwen21_component_mapping.py",
    "editor_process.py",
    "linux_process_ownership.py",
    "editor_worker.py",
    "editor_failure.py",
    "editor_worker_protocol.py",
    "edit_compiler.py",
    "flux2_editor.py",
    "local_editor.py",
    "runtime_pins.py",
    "json_depth.py",
    "resources.py",
    "editor_contracts.py",
)
SERVICE_IMPLEMENTATION_FILES = (
    "qualification_settings.py",
    "flux2_image_backend.py",
    "flux2_operations.py",
    "image_generation.py",
    "image_generation_client.py",
    "reference_generation.py",
    "reference_dispatch.py",
    "qwen21_qualification.py",
    "prompt_contract.py",
    "prompt_budget.py",
    "qwen_prompt_contract.py",
    "qwen_prompt_tokens.py",
    "qwen_condition_size.py",
    "qwen_condition_diagnostic.py",
    "editor_service.py",
    "images_edit_endpoint.py",
    "editor_process.py",
    "linux_process_ownership.py",
    "editor_worker.py",
    "editor_failure.py",
    "concurrency.py",
    "editor_contracts.py",
    "qwen21_editor.py",
    "editor_safetensors.py",
    "editor_package_identity.py",
    "json_depth.py",
    "resources.py",
)
HTTP_IMPLEMENTATION_FILES = (
    "editor_reference_transfer.py",
    "editor_source_media.py",
    "qualification_settings.py",
    "flux2_image_backend.py",
    "flux2_operations.py",
    "owned_service_diagnostics.py",
    "images_edit_qualification.py",
    "image_generation.py",
    "image_generation_client.py",
    "reference_generation.py",
    "reference_dispatch.py",
    "qwen21_qualification.py",
    "prompt_contract.py",
    "prompt_budget.py",
    "qwen_prompt_contract.py",
    "qwen_prompt_tokens.py",
    "qwen_condition_size.py",
    "qwen_condition_diagnostic.py",
    "flux_correction_prompt.py",
    "flux_prompt_preflight.py",
    "flux_prompt_contract.py",
    "qwen21_editor.py",
    "editor_safetensors.py",
    "editor_package_identity.py",
    "qwen21_artifacts.py",
    "cli.py",
    "external_embedding_probe.py",
    "config.py",
    "managed_service_server.py",
    "editor_service.py",
    "editor_client.py",
    "editor_contracts.py",
    "editor_process.py",
    "editor_progress.py",
    "linux_process_ownership.py",
    "editor_worker.py",
    "editor_failure.py",
    "editor_worker_protocol.py",
    "concurrency.py",
    "flux2_private_http.py",
    "flux2_editor.py",
    "local_editor.py",
    "image_headers.py",
    "image_transfer.py",
    "call_limits.py",
    "language_tag.py",
    "licence_provenance.py",
    "method_registry.py",
    "resource_envelope.py",
    # R3-SERVICE-RESOURCES B1: the shared resource block, its admission and the embedding
    # resource rules config.py now imports, with the modules they pull in.
    "embedding_resources.py",
    "resource_admission.py",
    "resource_settings.py",
    "service_signals.py",
    "service_signal_front.py",
    # R3-SERVICE-RESOURCES S3: the client endpoint pool and the config models and SDK
    # dispatcher that import it.
    "client_dispatch.py",
    "endpoint_identity.py",
    "endpoint_settings.py",
    "sdk_dispatch.py",
    "service_dispatch.py",
    "service_drain.py",
    # R3-SERVICE-RESOURCES S6: the cold-start recorder and the waiting-demand gauge that the
    # signal front and the client pools import.
    "service_cold_start.py",
    "service_demand.py",
    "store_instance.py",
    "sam3_process_ownership.py",
    "paths.py",
    "safe_artifact_io.py",
    "wait_limits.py",
    "word_boundaries.py",
    "correction_production.py",
    "correction_composition.py",
    "candidate_coordinator.py",
    "images_edit_endpoint.py",
    "masking.py",
    "openai_images_editor.py",
    "openai_images_correction_route.py",
    "composite_transport.py",
    "vlm_identity.py",
    "deterministic_composite.py",
    "correction_pipeline.py",
    "keep_unchanged.py",
    # R2 WP12-B2d: the rest of the import closure (the package init and every project
    # module these files import or start with -m, with no exclusions;
    # tests/unit/test_evidence_hash_scopes.py checks this list equals that closure).
    "__init__.py",
    "contracts.py",
    "csv_glossary.py",
    "edit_compiler.py",
    "editor_artifacts.py",
    "editor_concurrency_smoke.py",
    "editor_model_packages.py",
    "editor_smoke.py",
    "external_openai_services.py",
    "flux2_artifacts.py",
    "flux2_service_concurrency_smoke.py",
    "flux2_smoke.py",
    "flux_prompt_tokens.py",
    "flux_reference_prompt.py",
    "global_edits.py",
    "gpu_lease.py",
    "gpu_ledger.py",
    "host_service_set.py",
    "local_filesystem.py",
    "os_file_locks.py",
    "images_edit_served_evidence.py",
    "model_artifacts.py",
    "model_memory_pass.py",
    "model_memory_stage.py",
    "openai_transport_safety.py",
    "outbound_tls.py",
    "private_flux_evaluation.py",
    "process_memory.py",
    "qwen21_capacity_one.py",
    "qwen21_component_mapping.py",
    "prompt_enhancement.py",
    "qwen_client.py",
    "qwen_smoke.py",
    "r1_cli_manifests.py",
    "reference_downscale.py",
    "references.py",
    "resources.py",
    "runtime_pins.py",
    "sam3_contracts.py",
    "secrets.py",
    "owned_service_events.py",
    "windows_acl_adapter.py",
    "service_boundary.py",
    # R2 WP12-B2e (Opus QA P2-1, option A): the correction service's intake, planning,
    # reference binding, verification, gate and VLM request modules, which WP12-B2d had
    # excluded. Only other CLI commands, services and route types stay unhashed.
    "audit_plan.py",
    "change_kinds.py",
    "audit_service.py",
    # Decision 555: the provider-neutral audit receipt, reply capture and cloud adapters.
    "audit_receipt.py",
    "audit_reply_failure.py",
    "audit_provider_clients.py",
    # R3-AUTO-ADD: the automatic ADD selection record and its offline review page.
    "automatic_add_review_page.py",
    "add_counts.py",
    # R3-COUNT-FIX: the verifier count observation and comparison.
    "count_observation.py",
    # G2d: the checked count readings the edit path carries in its evidence.
    "count_reader.py",
    "count_reader_failure_capture.py",
    "count_reading_carrier.py",
    # R3-COUNT-REMOVE: the automatic REMOVE-k selection task and binding (decision 295 F2).
    "count_removal.py",
    # R3-METHOD-METRICS: the relative COUNT SAM source count and cross-check (decision 304).
    "count_source.py",
    # R3-COUNT-VERIFIER-QUAL: the count_verified qualification gate and its latency rank.
    "count_qualification.py",
    "generation_count_projection.py",
    "generation_count_reader.py",
    # R3-COUNT-ROUTES: the claude and sam count routes and their per-job reading.
    "claude_count_route.py",
    "count_route_reading.py",
    "sam_count_route.py",
    "count_source_counter.py",
    "process_origin.py",
    # R3-OCR-READERS: config.py validates the OCR reader and resource settings it imports.
    "ocr_client.py",
    "ocr_identity.py",
    "ocr_settings.py",
    "ocr_worker_wire.py",
    "method_comparison.py",
    "verifier_switch.py",
    "automatic_placement.py",
    # R3-AUTO-MODE: the automatic-mode gate allowlist, ranking and disposition record.
    "automatic_review.py",
    # R3-ALWAYS-IMAGE: the status label, its headers and the single writer of `passed`.
    "deliverable_label.py",
    # R3-ALWAYS-IMAGE B3b-2: the plan-less best-effort edit request and its trigger allowlists.
    "best_effort_edit.py",
    # Decision 1048: the planning-dispatch allowlists and the first-stop record the gate stores.
    "planning_dispatch.py",
    # R3-ALWAYS-IMAGE B4a/B4b and the concept/merged-VLM modules the import closure reaches.
    "concept_decision.py",
    "concept_mentions.py",
    "generation_keyword_gate.py",
    "generation_references.py",
    "generation_media_authority.py",
    # Catalogue-bound automatic references also run from edit planning.
    "concept_pool_client.py",
    "generation_concept_selection.py",
    "generation_keyword_evidence.py",
    "generation_keywords.py",
    "generation_planning.py",
    "generation_retrieval.py",
    "route_a_context.py",
    "route_a_provider.py",
    "merged_concept_evidence.py",
    "edit_rewrite_execution.py",
    "merged_reference_leak.py",
    "reference_image_text.py",
    "merged_vlm_contract.py",
    "merged_vlm_edit.py",
    "merged_vlm_equivalence.py",
    "merged_vlm_references.py",
    "merged_vlm_repair.py",
    "merged_vlm_service.py",
    # R3-CONCEPT-WIRING: the product concept source and the retrieval stack the gate and the
    # merged edit step import.
    "concept_catalog.py",
    "concept_model_pool.py",
    "concept_pool_binding.py",
    "concept_pool_contracts.py",
    "concept_pool_loaders.py",
    "concept_pool_scoring.py",
    "concept_pool_service.py",
    "concept_pool_stack.py",
    "concept_retrieval_client.py",
    "concept_retrieval_contracts.py",
    "concept_retrieval_service.py",
    "concept_retrieval_stack.py",
    "concept_selection_prompts.py",
    "concept_selection_schema.py",
    "concept_window_scoring.py",
    "concept_window_stage.py",
    "diacritics_restoration.py",
    "diacritics_restorer_backend.py",
    "pool_member_resources.py",
    "qwen_reranker_artifacts.py",
    "qwen_reranker_backend.py",
    "reranker.py",
    "region_replan.py",
    "region_scope.py",
    # R3-A3: correction-side automatic reference retrieval.
    "admitted_threads.py",
    "auto_reference_access.py",
    "auto_reference_artifacts.py",
    "auto_reference_audit.py",
    "auto_reference_client.py",
    "auto_reference_evidence.py",
    "auto_reference_execution.py",
    "auto_reference_keywords.py",
    "polarity_authority.py",
    "auto_reference_negation_judge.py",
    "auto_reference_safety.py",
    "auto_reference_split_replay.py",
    "auto_reference_stage.py",
    "auto_reference_synthesis.py",
    "auto_references.py",
    "reference_multipass.py",
    "reference_pass_execution.py",
    "edit_rounds.py",
    "edit_round_reasons.py",
    # R3-EDIT-BATCHING: the per-request edit partition (decision 301d).
    "edit_batching.py",
    # R3-ADD-EDITOR-PLACED: the editor-placed exterior judgement.
    "editor_placed_exterior.py",
    "commit_identity.py",
    "correction_api.py",
    "correction_gate.py",
    "correction_jobs.py",
    "job_queue.py",
    "correction_jobs_api.py",
    "correction_licence.py",
    "correction_runtime.py",
    "evaluation_replay.py",
    "gemini_call_ledger.py",
    "gemini_client_pin.py",
    "gemini_flash_lite_planner.py",
    "gemini_models.py",
    "gemini_requirement_provider.py",
    "generation_registry.py",
    "generation_verifier_route.py",
    "global_structure_metrics.py",
    "immutables.py",
    "object_fit.py",
    "observation_audit.py",
    "observation_verify.py",
    "orchestration.py",
    "planner_attribution.py",
    "planner_failure_capture.py",
    "planner_schema_diagnostics.py",
    "planner_wire_schema.py",
    "production_prompt_formats.py",
    "prompt_segments.py",
    "text_carriers.py",
    "text_check.py",
    "candidate_text.py",
    "mark_inventory.py",
    "cloud_mark_judge.py",
    "source_mark_evidence.py",
    "text_expectations.py",
    # Shared Claude admission and its prepared OCR image dependency.
    "ocr_call_window.py",
    "ocr_contracts.py",
    "ocr_image.py",
    "prompts.py",
    "qwen_requirement_provider.py",
    "qwen_process_custody.py",
    "qwen_service.py",
    "reference_bundles.py",
    "reference_pipeline.py",
    "reference_prompt_compiler.py",
    "image_vector_cache.py",
    "reference_representatives.py",
    "reference_retrieval.py",
    "reply_failure_evidence.py",
    "fold_order_check.py",
    "fold_order_types.py",
    "image_references.py",
    "language_fields.py",
    "mixed_span_repair.py",
    "requirement_ledger.py",
    "requirement_planner.py",
    "requirement_reconciliation.py",
    "requirement_runtime.py",
    "result_gate.py",
    "reviewed_authorizations.py",
    "reviewed_ledger.py",
    "reviewed_placement.py",
    "placement_authority.py",
    "placement_verification.py",
    "reviewed_plan_lineage.py",
    "rights_classes.py",
    "route_a_credential_shape.py",
    "route_a_evidence.py",
    "route_a_reply_failure.py",
    "sam3_client.py",
    "support_assembly.py",
    "editor_projection.py",
    "support_preview.py",
    # R3-PRES-REPORT: exterior-preservation metric and calibration manifest.
    "preservation_calibration.py",
    "preservation_metric.py",
    "technical_verifier.py",
    "structural_verification.py",
    "user_mask.py",
    "user_supplied_references.py",
    "variant_selection.py",
    "verification_contracts.py",
    "visual_composition.py",
    "visual_verifier.py",
    "verifier_attestation.py",
    "verifier_failure_capture.py",
    "vlm_backends.py",
    "vlm_provider_ids.py",
    "vlm_served_identity.py",
    "vlm_evidence.py",
    "vlm_prompts.py",
    "vlm_runtime.py",
    "vlm_selection.py",
    # B2f: withdrawn definitions-only exclusions and their import closure.
    "correction_review_operator.py",
    "embedding_live_smoke.py",
    "embedding_server.py",
    # R3-E2: the embedding family modules that embedding_server imports.
    "embedding_families.py",
    "embedding_gemma2_artifacts.py",
    "embedding_gemma2_backend.py",
    "embedding_inputs.py",
    # T-VL-EMBED: the Qwen3-VL embedding backend and the image channel embedding_server and
    # knowledge_production import.
    "qwen3_vl_embedding_artifacts.py",
    "qwen3_vl_embedding_backend.py",
    "mistral_multimodal_embedding_artifacts.py",
    "mistral_multimodal_embedding_backend.py",
    "reference_image_channel.py",
    "gemini_correction_route.py",
    "gemini_editor.py",
    "gemini_reference_smoke.py",
    "gemini_smoke.py",
    "curator_retrieval.py",
    "knowledge_api.py",
    "knowledge_auto_bundles.py",
    "knowledge_contracts.py",
    "knowledge_import.py",
    "knowledge_index.py",
    "knowledge_production.py",
    "knowledge_runtime.py",
    "knowledge_server.py",
    "knowledge_service_identity.py",
    "knowledge_store.py",
    "knowledge_store_description_wire.py",
    "knowledge_text_projection.py",
    "sqlite_driver.py",
    "knowledge_unicode.py",
    "unicode_folding.py",
    "llama_build.py",
    "managed_embeddings.py",
    "openai_embeddings.py",
    "qwen21_acquisition.py",
    "qwen_embedding_artifacts.py",
    "qwen_embedding_backend.py",
    "sam3_adapter.py",
    "sam3_artifacts.py",
    "sam3_process.py",
    "sam3_service.py",
    "sam3_smoke.py",
    "sam3_worker.py",
    "sam3_worker_protocol.py",
    "service_contracts.py",
    "vlm_backend.py",
    "vlm_gateway.py",
    "json_depth.py",
    # R3 Claude: retain the complete project import closure.
    "claude_arm_manifest.py",
    "claude_audit.py",
    "claude_call_ledger.py",
    "claude_capabilities.py",
    "claude_client.py",
    "claude_escalation.py",
    "claude_merged_escalation.py",
    "claude_merged_primary.py",
    "claude_requirement_provider.py",
    "claude_runtime.py",
    "claude_schema.py",
    "claude_settings.py",
    "claude_usd_budget.py",
    "claude_visual_transport.py",
    "edit_arm_verifier.py",
    # R3-VLMN-R3: the neutral job manifest and window store and the Gemini VLM settings.
    "arm_window_store.py",
    "gemini_vlm_manifest.py",
    "gemini_vlm_settings.py",
    "job_manifest.py",
    # T-GEMINI-EDIT-VLM (decision 526): the Gemini edit planner and verifier stages reach the
    # provider, its ledger and the neutral window refusal from the merged step and the verifier.
    "gemini_count_route.py",
    "auto_reference_judge_receipt.py",
    "capture_directory_guard.py",
    "reference_judge_providers.py",
    "reader_judges.py",
    "model_text_contract.py",
    "model_text_reader.py",
    # Decision 555 (1B): the provider-neutral reference verifier, memory confirmers, concept call.
    "claude_reference_verifier.py",
    "concept_provider_clients.py",
    "gemini_generation_observation.py",
    "gemini_generation_verifiers.py",
    "generation_reference_verification.py",
    "gemini_merged_primary.py",
    "gemini_visual_transport.py",
    "gemini_vlm_ledger.py",
    "gemini_vlm_provider.py",
    "generation_untrusted_keywords.py",
    "openai_audit_enhancement.py",
    "openai_planner_schema.py",
    "openai_reader_provider.py",
    "openai_reference_verifier.py",
    "openai_identity_judge.py",
    "openai_merged_primary.py",
    "openai_source_counter.py",
    "generation_reference_second_look.py",
    "openai_requirement_provider.py",
    "openai_visual_verifier.py",
    "openai_count_route.py",
    "openai_generation_count.py",
    "openai_image_settings.py",
    "openai_image_ledger.py",
    "openai_image_backend.py",
    "openai_image_generator.py",
    "openai_image_editor.py",
    "openai_image_correction_route.py",
    "profile_overlay.py",
    "openai_vlm_ledger.py",
    "openai_vlm_media.py",
    "openai_edit_reference_media.py",
    "openai_vlm_provider.py",
    "openai_vlm_settings.py",
    "gemini_vlm_usd.py",
    "route_a_reply_capture.py",
    "vlm_providers.py",
    "window_refusal.py",
    "codex_edit_verification.py",
    "edit_source_approval.py",
    "named_edit_manifest.py",
    "named_edit_verification.py",
    "provider_windows.py",
)
# Requirement and instruction text bound of the editor contract (protocol-bound).
MAX_TEXT_LENGTH = MAX_TEXT


class Qwen21QualificationError(QualificationCheckError):
    """Redacted failure of a Qwen-Image-2.1 qualification stage or route binding."""


class _Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    @model_serializer(mode="wrap")
    def compatibility_dump(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        for key in ("qwen_geometry", "condition_size_policy"):
            if payload.get(key) is None:
                payload.pop(key, None)
        return payload


_SHA = r"^[0-9a-f]{64}$"


class Qwen21PositionBudgetEvidence(_Model):
    """The counted pinned-RoPE budget of one case: source plus every ordered reference.

    ``condition_frames`` sums one ``max(latent_width, latent_height)`` per condition
    image, so a reference case must count more frames than the same source alone.
    """

    condition_count: StrictInt = Field(ge=1, le=1 + QWEN21_MAX_REFERENCE_IMAGES)
    prompt_tokens: StrictInt = Field(ge=1)
    text_tokens: StrictInt = Field(ge=1)
    condition_frames: StrictInt = Field(ge=1)
    target_frame: StrictInt = Field(ge=1)
    rope_limit: StrictInt

    @model_validator(mode="after")
    def validate_budget(self) -> Self:
        if (
            self.rope_limit != QWEN21_ROPE_POSITION_LIMIT
            or self.target_frame != self.text_tokens + self.condition_frames
            or self.target_frame >= self.rope_limit
            or self.condition_frames < self.condition_count
            or self.text_tokens <= self.prompt_tokens
        ):
            raise ValueError("Qwen position budget evidence is inconsistent")
        return self

    @classmethod
    def from_budget(cls, budget: Qwen21PositionBudget, condition_count: int) -> Self:
        return cls(
            condition_count=condition_count,
            prompt_tokens=budget.prompt_tokens,
            text_tokens=budget.text_tokens,
            condition_frames=budget.condition_frames,
            target_frame=budget.target_frame,
            rope_limit=QWEN21_ROPE_POSITION_LIMIT,
        )


class Qwen21CaseEvidence(_Model):
    qwen_geometry: QwenGeometryObservation | None = None
    name: Literal["instruction", "reference"]
    request_id: Literal["qwen-base-instruction", "qwen-base-reference"]
    source_sha256: str = Field(pattern=_SHA)
    reference_sha256s: tuple[str, ...] = Field(max_length=9)
    seed: StrictInt = Field(ge=0, le=0x7FFF_FFFF_FFFF_FFFF)
    prompt_tokens_checked: Literal[True]
    position_budget: Qwen21PositionBudgetEvidence
    output_file: Literal["candidate-instruction.png", "candidate-reference.png"]
    output_sha256: str = Field(pattern=_SHA)
    provenance_file: Literal["provenance-instruction.json", "provenance-reference.json"]
    provenance_sha256: str = Field(pattern=_SHA)
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    startup_seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)
    inference_seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)
    wall_seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)
    peak_gpu_used_mib: StrictInt = Field(ge=0)
    peak_process_tree_rss_bytes: StrictInt = Field(ge=1)
    mean_absolute_error: StrictFloat = Field(ge=0, le=255)
    child_reaped: Literal[True]
    raw_candidate_retained: Literal[True]
    client_postprocessing: Literal["none"]

    @model_validator(mode="after")
    def validate_case(self) -> Self:
        if self.request_id != _BASE_CASE_IDS[self.name] or not self.output_file.endswith(
            f"-{self.name}.png"
        ):
            raise ValueError("Qwen case identity is inconsistent")
        if (self.name == "reference") != bool(self.reference_sha256s):
            raise ValueError("Qwen reference case evidence is inconsistent")
        if self.position_budget.condition_count != 1 + len(self.reference_sha256s):
            raise ValueError("Qwen case position budget does not count every condition")
        if self.inference_seconds > self.wall_seconds:
            raise ValueError("Qwen case timing is inconsistent")
        return self


class Qwen21RejectionEvidence(_Model):
    request_id: Literal["qwen-base-prompt-too-long"]
    code: Literal["prompt_too_long"]
    compiled_prompt_characters: StrictInt = Field(ge=1)
    max_prompt_characters: StrictInt = Field(ge=1)
    max_prompt_tokens: StrictInt = Field(ge=1)
    rejected_by_token_budget: Literal[True]
    child_spawned: Literal[False]

    @model_validator(mode="after")
    def validate_rejection(self) -> Self:
        if self.compiled_prompt_characters > self.max_prompt_characters:
            raise ValueError("Qwen rejection did not exercise the token budget")
        return self


class Qwen21TransformerClosure(_Model):
    expected_parameters: StrictInt = Field(ge=1)
    raw_tensors: StrictInt = Field(ge=1)
    split_tensors: StrictInt = Field(ge=0)
    type_counts: dict[str, StrictInt]
    keymap: str


class Qwen21TextEncoderClosure(_Model):
    expected_parameters: StrictInt = Field(ge=1)
    loaded_parameters: StrictInt = Field(ge=1)
    unused_parameters: tuple[str, ...] = Field(max_length=8)
    quantized_weights: StrictInt = Field(ge=0)
    marker_formats: tuple[str, ...] = Field(max_length=8)
    convrot_group_sizes: tuple[StrictInt, ...] = Field(max_length=8)


class Qwen21VaeClosure(_Model):
    expected_parameters: StrictInt = Field(ge=1)
    file_tensors: StrictInt = Field(ge=1)


class Qwen21ClosureReport(_Model):
    """Header-only key, shape and dtype closure of the verified component bundle."""

    transformer: Qwen21TransformerClosure
    text_encoder: Qwen21TextEncoderClosure
    vae: Qwen21VaeClosure

    @model_validator(mode="after")
    def require_pinned_closure(self) -> Self:
        transformer, text, vae = self.transformer, self.text_encoder, self.vae
        if (
            transformer.raw_tensors != TRANSFORMER_RAW_TENSOR_COUNT
            or transformer.type_counts != TRANSFORMER_GGUF_TYPE_COUNTS
            or transformer.keymap != QWEN21_GGUF_KEYMAP
            or text.quantized_weights != TEXT_ENCODER_QUANTIZED_COUNT
            or set(text.unused_parameters) != TEXT_ENCODER_UNUSED_PARAMETERS
            or text.loaded_parameters + len(text.unused_parameters) != text.expected_parameters
            or text.marker_formats != ("int8_tensorwise",)
            or vae.file_tensors != VAE_TENSOR_COUNT
            or vae.expected_parameters != vae.file_tensors
        ):
            raise ValueError("Qwen component closure differs from the pinned package")
        return self


class Qwen21QualificationReport(_Model):
    qualification: QualificationCriteria
    condition_size_policy: ConditionSizePolicy | None = None
    schema_version: Literal["0.1"]
    evidence_type: Literal["gpu_live"]
    test: Literal["qwen21_reference_edit_qualification"]
    passed: Literal[True]
    production_capability_minted: Literal[False]
    backend_id: Literal["qwen_image_2_1"]
    # R2 P4a (D3): the labels are exactly those of the recorded package identity.
    provider_id: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    model_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    runtime_revision: str = Field(min_length=1, max_length=128)
    artifact_manifest_sha256s: tuple[str, ...] = Field(min_length=1, max_length=4)
    package_identity: EditorPackageIdentity
    implementation_sha256: str = Field(pattern=_SHA)
    config_sha256: str = Field(pattern=_SHA)
    resource_envelope: ResourceEnvelopeEvidence
    source_file: Literal["source.png"]
    source_sha256: str = Field(pattern=_SHA)
    source_width: StrictInt = Field(ge=16)
    source_height: StrictInt = Field(ge=16)
    reference_files: tuple[str, ...] = Field(max_length=9)
    reference_sha256s: tuple[str, ...] = Field(max_length=9)
    mask_transport: Literal["none"]
    native_mask_supported: Literal[False]
    pixel_exact_supported: Literal[False]
    raw_candidate_only: Literal[True]
    output_alpha_policy: Literal["rgba_flattened_over_white"]
    condition_resolution: StrictInt = Field(ge=256)
    inference_steps: StrictInt = Field(ge=1)
    use_kv_cache: bool
    # The header-only GGUF closure; a safetensors package is proven by its own preflight.
    component_closure: Qwen21ClosureReport | None
    cases: tuple[Qwen21CaseEvidence, ...] = Field(min_length=1, max_length=2)
    rejection: Qwen21RejectionEvidence
    service_concurrency_proven: Literal[False]
    baseline_gpu: GpuSample
    peak_gpu_used_mib: StrictInt = Field(ge=0)
    after_gpu: GpuSample
    peak_process_tree_rss_bytes: StrictInt = Field(ge=1)
    # Baseline and after-run samples that did not answer; None in an older record.
    missed_boundary_gpu_samples: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    process_reaped: Literal[True]
    resource_returned: Literal[True]
    cloud_called: Literal[False]
    credential_loaded: Literal[False]

    @model_validator(mode="after")
    def require_truthful_evidence(self) -> Self:
        require_served_labels(
            self.package_identity,
            backend_id=self.backend_id,
            provider_id=self.provider_id,
            model_id=self.model_id,
            model_revision=self.model_revision,
            runtime_revision=self.runtime_revision,
        )
        if self.artifact_manifest_sha256s != self.package_identity.manifest_sha256s:
            raise ValueError("Qwen report artifact identity differs")
        if (self.component_closure is None) != (
            self.package_identity.weight_format == "safetensors"
        ):
            raise ValueError("Qwen report closure does not match its package format")
        names = [case.name for case in self.cases]
        if names != (["instruction", "reference"] if self.reference_files else ["instruction"]):
            raise ValueError("Qwen report cases are incomplete")
        if len(self.reference_files) != len(self.reference_sha256s):
            raise ValueError("Qwen report references are inconsistent")
        for case in self.cases:
            if (
                case.source_sha256 != self.source_sha256
                or (case.width, case.height) != (self.source_width, self.source_height)
                or (case.name == "reference" and case.reference_sha256s != self.reference_sha256s)
                or case.mean_absolute_error < self.qualification.edit_region_min_mae
            ):
                raise ValueError("Qwen case did not demonstrate a bound source edit")
        if (
            len(self.cases) == 2
            and self.cases[1].position_budget.condition_frames
            <= self.cases[0].position_budget.condition_frames
        ):
            raise ValueError("Qwen reference case did not count its reference frames")
        if (
            self.after_gpu.memory_used_mib
            > self.baseline_gpu.memory_used_mib + self.qualification.vram_return_tolerance_mib
        ):
            raise ValueError("Qwen VRAM did not return near baseline")
        if self.peak_gpu_used_mib < max(case.peak_gpu_used_mib for case in self.cases):
            raise ValueError("Qwen peak VRAM is inconsistent")
        return self


class Qwen21ServiceResourceEvidence(_Model):
    scheduler_worker_count_after: Literal[0]
    model_resident_after: Literal[False]
    service_closed: Literal[True]
    cleanup_verified: Literal[True]
    resource_returned: Literal[True]
    # Baseline and after-run samples that did not answer; None in an older record.
    missed_boundary_gpu_samples: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    workers: tuple[ServiceWorkerCleanupEvidence, ...] = Field(min_length=1, max_length=32)


class Qwen21ServiceCandidate(ServiceCandidateEvidence):
    qwen_geometry: QwenGeometryObservation | None = None
    source_sha256: str | None = Field(default=None, pattern=_SHA)

    @model_serializer(mode="wrap")
    def compatibility_dump(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        for key in ("qwen_geometry", "source_sha256"):
            if payload.get(key) is None:
                payload.pop(key, None)
        return payload


class Qwen21ServiceReport(_Model):
    qualification: QualificationCriteria
    schema_version: Literal["0.1"]
    evidence_type: Literal["gpu_live", "cpu_contract"]
    test: Literal["qwen21_service_concurrency"]
    passed: Literal[True]
    production_capability_minted: Literal[False]
    backend_id: Literal["qwen_image_2_1"]
    provider_id: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    model_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    runtime_revision: str = Field(min_length=1, max_length=128)
    package_identity: EditorPackageIdentity
    base_report_sha256: str = Field(pattern=_SHA)
    base_implementation_sha256: str = Field(pattern=_SHA)
    base_config_sha256: str = Field(pattern=_SHA)
    service_implementation_sha256: str = Field(pattern=_SHA)
    service_config_sha256: str = Field(pattern=_SHA)
    callers: tuple[ServiceCallerEvidence, ...] = Field(min_length=2, max_length=2)
    batches: tuple[ServiceBatchEvidence, ...] = Field(min_length=1, max_length=1)
    candidates: tuple[Qwen21ServiceCandidate, ...] = Field(min_length=2, max_length=2)
    independent_admission_observed: Literal[True]
    compatible_two_request_batch_observed: Literal[True]
    scheduler_admitted: Literal[2]
    scheduler_completed: Literal[2]
    scheduler_rejected: Literal[0]
    scheduler_max_active_batches: Literal[1]
    scheduler_max_batch_size: Literal[2]
    batch_seconds: StrictFloat = Field(ge=0)
    seconds_per_image: StrictFloat = Field(ge=0)
    peak_gpu_used_mib: StrictInt = Field(ge=0)
    peak_process_tree_rss_bytes: StrictInt = Field(ge=0)
    resources: Qwen21ServiceResourceEvidence
    cloud_called: Literal[False]
    credential_loaded: Literal[False]

    @model_validator(mode="after")
    def validate_service_claim(self) -> Self:
        require_served_labels(
            self.package_identity,
            backend_id=self.backend_id,
            provider_id=self.provider_id,
            model_id=self.model_id,
            model_revision=self.model_revision,
            runtime_revision=self.runtime_revision,
        )
        callers = {item.request_id: item for item in self.callers}
        if set(callers) != SERVICE_IDS or any(
            item.outcome != "completed" for item in callers.values()
        ):
            raise ValueError("Qwen service callers are incomplete")
        overlap = min(item.completed_monotonic for item in callers.values()) - max(
            item.submitted_monotonic for item in callers.values()
        )
        if overlap <= 0:
            raise ValueError("Qwen service callers did not overlap")
        if set(self.batches[0].request_ids) != SERVICE_IDS:
            raise ValueError("Qwen service did not coalesce both requests")
        if {item.request_id for item in self.candidates} != SERVICE_IDS or len(
            {item.candidate_image_id for item in self.candidates}
        ) != 2:
            raise ValueError("Qwen service candidates are incomplete or shared")
        return self


class Qwen21HttpCandidate(_Model):
    request_id: Literal["qwen-http-a", "qwen-http-b", "qwen-http-reference"]
    source_sha256: str = Field(pattern=_SHA)
    reference_sha256s: tuple[str, ...] = Field(max_length=9)
    seed: StrictInt = Field(ge=0, le=0x7FFF_FFFF_FFFF_FFFF)
    position_budget: Qwen21PositionBudgetEvidence
    output_file: str = Field(pattern=r"^candidate-qwen-http-[a-z]+\.png$")
    provenance_file: str = Field(pattern=r"^provenance-qwen-http-[a-z]+\.json$")
    image_sha256: str = Field(pattern=_SHA)
    provenance_sha256: str = Field(pattern=_SHA)
    byte_count: StrictInt = Field(ge=1)
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    submitted_monotonic: StrictFloat = Field(ge=0)
    completed_monotonic: StrictFloat = Field(ge=0)
    raw_candidate_retained: Literal[True]

    @model_validator(mode="after")
    def validate_candidate(self) -> Self:
        if (
            self.output_file != f"candidate-{self.request_id}.png"
            or self.provenance_file != f"provenance-{self.request_id}.json"
            or self.completed_monotonic < self.submitted_monotonic
            or (self.request_id == HTTP_REFERENCE_ID) != bool(self.reference_sha256s)
            or self.position_budget.condition_count != 1 + len(self.reference_sha256s)
        ):
            raise ValueError("Qwen HTTP candidate identity is inconsistent")
        return self


class Qwen21HttpReport(_Model):
    qualification: QualificationCriteria
    schema_version: Literal["0.1"]
    evidence_type: Literal["http_gpu_live"]
    test: Literal["qwen21_two_http_callers"]
    passed: Literal[True]
    production_eligible: bool
    evaluation_only: bool
    pixel_exact_supported: Literal[False]
    mask_transport: Literal["none"]
    cloud_called: Literal[False]
    credential_loaded: Literal[False]
    route_id: str = Field(min_length=1, max_length=128)
    protocol: Literal["project_editor_v1"]
    managed_service_id: str = Field(min_length=1, max_length=128)
    server_pid: StrictInt = Field(ge=1)
    base_url: str = Field(min_length=1, max_length=512)
    package_id: str = Field(min_length=1, max_length=128)
    capability_id: str = Field(min_length=1, max_length=128)
    backend_id: Literal["qwen_image_2_1"]
    provider_id: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    model_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    runtime_revision: str = Field(min_length=1, max_length=128)
    package_identity: EditorPackageIdentity
    base_report_sha256: str = Field(pattern=_SHA)
    service_report_sha256: str = Field(pattern=_SHA)
    implementation_sha256: str = Field(pattern=_SHA)
    configuration_sha256: str = Field(pattern=_SHA)
    service_capacity_sha256: str = Field(pattern=_SHA)
    transport_config_sha256: str = Field(pattern=_SHA)
    prompt_sha256: str = Field(pattern=_SHA)
    gpu_ids: tuple[int, ...] = Field(min_length=1, max_length=1)
    max_concurrent_requests: Literal[2]
    max_batch_size: Literal[2]
    callers: tuple[ServiceCallerEvidence, ...] = Field(min_length=2, max_length=2)
    observed_batch: ServiceBatchEvidence
    candidates: tuple[Qwen21HttpCandidate, ...] = Field(min_length=2, max_length=2)
    reference_case: Qwen21HttpCandidate | None
    exercised_reference_count: StrictInt = Field(ge=0, le=9)
    scheduler_admitted: StrictInt = Field(ge=2, le=3)
    scheduler_completed: StrictInt = Field(ge=2, le=3)
    scheduler_rejected: Literal[0]
    scheduler_max_batch_size: Literal[2]
    wrong_capability_rejected: Literal[True]
    wrong_capability_admission_unchanged: Literal[True]
    model_resident_after: Literal[False]
    lifecycle_cleanup_verified: Literal[True]
    scheduler_worker_count_after: Literal[0]
    baseline_gpu: GpuSample
    peak_gpu_used_mib: StrictInt = Field(ge=0)
    after_gpu: GpuSample
    process_tree_peak_rss_bytes: StrictInt = Field(ge=1)
    # Samples that did not answer; None in a record written before they were counted.
    missed_gpu_samples: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    missed_process_tree_samples: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    process_reaped: Literal[True]
    process_tree_reaped: Literal[True]
    resource_returned: Literal[True]
    teardown_complete: Literal[True]

    @model_validator(mode="after")
    def validate_wire_claim(self) -> Self:
        require_served_labels(
            self.package_identity,
            backend_id=self.backend_id,
            provider_id=self.provider_id,
            model_id=self.model_id,
            model_revision=self.model_revision,
            runtime_revision=self.runtime_revision,
        )
        if self.package_id != self.package_identity.package_id:
            raise ValueError("Qwen HTTP package differs from its recorded identity")
        if {item.request_id for item in self.callers} != HTTP_CALLER_IDS or {
            item.request_id for item in self.candidates
        } != HTTP_CALLER_IDS:
            raise ValueError("Qwen HTTP callers are incomplete")
        if set(self.observed_batch.request_ids) != HTTP_CALLER_IDS:
            raise ValueError("Qwen HTTP service did not coalesce both callers")
        expected = 2 + (self.reference_case is not None)
        if self.scheduler_admitted != expected or self.scheduler_completed != expected:
            raise ValueError("Qwen HTTP scheduler totals differ")
        exercised = 0 if self.reference_case is None else len(self.reference_case.reference_sha256s)
        if exercised != self.exercised_reference_count or (
            self.reference_case is not None and self.reference_case.request_id != HTTP_REFERENCE_ID
        ):
            raise ValueError("Qwen HTTP reference evidence is inconsistent")
        source_frames = {item.position_budget.condition_frames for item in self.candidates}
        if len(source_frames) != 1 or (
            self.reference_case is not None
            and self.reference_case.position_budget.condition_frames <= min(source_frames)
        ):
            raise ValueError("Qwen HTTP position budgets are inconsistent")
        if (
            self.after_gpu.memory_used_mib
            > self.baseline_gpu.memory_used_mib + self.qualification.vram_return_tolerance_mib
        ):
            raise ValueError("Qwen HTTP VRAM did not return near baseline")
        return self


@dataclass(frozen=True, slots=True)
class Qwen21RouteBinding:
    """A route-scoped capability minted only from current base and service evidence."""

    route_id: str
    managed_service_id: str
    base_url: str
    base_report_sha256: str
    service_report_sha256: str
    capabilities: EditorCapabilities
    source_sha256: str
    source_width: int
    source_height: int
    reference_sha256s: tuple[str, ...]
    # Header sizes of the hash-bound base references, in order (position-budget recompute).
    reference_sizes: tuple[tuple[int, int], ...]


@dataclass(frozen=True, slots=True)
class _Sample:
    at: float
    gpu_used_mib: int | None
    rss_bytes: int | None


class _ResourceSampler:
    """Parent-side VRAM and owned-process RSS sampler, bounded by an event and a deadline."""

    def __init__(
        self,
        gpu_id: int,
        process_ids: Callable[[], Sequence[int]],
        *,
        deadline_seconds: float,
        sample_interval_seconds: float = _SAMPLE_SECONDS,
    ) -> None:
        self._gpu_id = gpu_id
        if (
            isinstance(sample_interval_seconds, bool)
            or not isinstance(sample_interval_seconds, (int, float))
            or not math.isfinite(sample_interval_seconds)
            or sample_interval_seconds <= 0
        ):
            raise ValueError(
                "resource sampling interval must be finite, positive and within deadline"
            )
        self._sample_interval_seconds = sample_interval_seconds
        self._process_ids = process_ids
        self._deadline = time.monotonic() + deadline_seconds
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._samples: list[_Sample] = []
        self._thread = threading.Thread(target=self._run, name="qwen21-sampler", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=bounded_wait(5 * self._sample_interval_seconds + 10))

    def sample_now(self) -> None:
        self._record()

    def window(self, started: float, ended: float) -> tuple[int, int]:
        with self._lock:
            chosen = [item for item in self._samples if started <= item.at <= ended]
        gpu = [item.gpu_used_mib for item in chosen if item.gpu_used_mib is not None]
        rss = [item.rss_bytes for item in chosen if item.rss_bytes is not None]
        return (max(gpu) if gpu else 0), (max(rss) if rss else 0)

    def peaks(self) -> tuple[int, int]:
        return self.window(0.0, float("inf"))

    def _record(self) -> None:
        try:
            identifiers = tuple(self._process_ids())
        except Exception:
            identifiers = ()
        rss = _process_tree_rss_bytes(identifiers) if identifiers else None
        snapshot = _gpu_memory_snapshot((self._gpu_id,))
        used = snapshot[0].get("memory_used_mib") if len(snapshot) == 1 else None
        with self._lock:
            self._samples.append(
                _Sample(
                    at=time.monotonic(),
                    gpu_used_mib=used if isinstance(used, int) else None,
                    rss_bytes=rss,
                )
            )

    def _run(self) -> None:
        # Ends when stopped or when the whole-qualification deadline passes.
        while not self._stop.wait(bounded_wait(self._sample_interval_seconds)):
            if time.monotonic() >= self._deadline:
                return
            self._record()


@contextmanager
def qualification_environment(resolved: object, route_id: str | None = None) -> Iterator[None]:
    """Scope this process's temporary and cache locations to the managed project paths.

    The qualification commands build the adapter or service (and its admission
    tokenizer) inside the CLI process rather than under ``serve-editor``, so they
    apply the same ``managed_runtime_environment`` scope themselves. ``tempfile``
    caches its directory on first use, so the cache is cleared inside the scope and
    restored afterwards; a temporary directory outside the project root fails closed.
    """

    settings = getattr(resolved, "settings", None)
    editor = getattr(settings, "editor", None)
    local = editor.local_for_route(route_id) if route_id is not None and editor else None
    if local is None:
        local = _qwen_local(resolved)
    service = getattr(local, "service", None)
    service_id = getattr(service, "service_id", None)
    paths = getattr(resolved, "project_paths", None)
    if not isinstance(service_id, str) or paths is None:
        raise Qwen21QualificationError("Qwen qualification service identity is missing")
    with managed_runtime_environment(resolved, service_id):
        previous = tempfile.tempdir
        tempfile.tempdir = None
        try:
            temporary = Path(tempfile.gettempdir()).resolve()
            if not temporary.is_relative_to(paths.root):
                raise Qwen21QualificationError("Qwen qualification temporary path escapes")
            yield
        finally:
            tempfile.tempdir = previous


def run_qwen21_live_qualification(
    resolved: object,
    source_image: str | Path,
    output_directory: str | Path,
    *,
    prompt: str,
    seed: int,
    reference_images: Sequence[str | Path] = (),
    reference_prompt: str | None = None,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> Qwen21QualificationReport:
    """Run the base GPU qualification through the production transient-child adapter."""

    from .resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((_qwen_local(resolved).allow_tf32,), "qwen21_qualification")
    with qualification_environment(resolved):
        return _run_live_qualification(
            resolved,
            source_image,
            output_directory,
            prompt=prompt,
            seed=seed,
            reference_images=reference_images,
            reference_prompt=reference_prompt,
            resource_inventory_probe=resource_inventory_probe,
        )


def run_qwen21_service_concurrency_qualification(
    resolved: object,
    base_report_path: str | Path,
    output_directory: str | Path,
    *,
    prompts: tuple[str, str],
    seeds: tuple[int, int],
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> Qwen21ServiceReport:
    """Exercise two overlapping same-source requests through a fresh qualification service."""

    from .resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((_qwen_local(resolved).allow_tf32,), "qwen21_qualification")
    with qualification_environment(resolved):
        return _run_service_qualification(
            resolved,
            base_report_path,
            output_directory,
            prompts=prompts,
            seeds=seeds,
            resource_inventory_probe=resource_inventory_probe,
        )


def run_qwen21_http_qualification(
    resolved: ResolvedRuntimeSettings,
    *,
    config_path: Path,
    route_id: str,
    prompt: str,
    reference_prompt: str | None,
    seed_a: int,
    seed_b: int,
) -> Qwen21HttpReport:
    """Serve the route from an owned child and exercise it through real multipart callers."""

    from .resources import initialize_owned_torch_precision

    local = resolved.settings.editor.local_for_route(route_id)
    if local is None:
        raise Qwen21QualificationError("Qwen qualification route is not configured")
    initialize_owned_torch_precision((local.allow_tf32,), "qwen21_qualification")
    with qualification_environment(resolved, route_id):
        return _run_http_qualification(
            resolved,
            config_path=config_path,
            route_id=route_id,
            prompt=prompt,
            reference_prompt=reference_prompt,
            seed_a=seed_a,
            seed_b=seed_b,
        )


def _run_live_qualification(
    resolved: object,
    source_image: str | Path,
    output_directory: str | Path,
    *,
    prompt: str,
    seed: int,
    reference_images: Sequence[str | Path] = (),
    reference_prompt: str | None = None,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> Qwen21QualificationReport:
    """Run the base GPU qualification through the production transient-child adapter."""

    paths = getattr(resolved, "project_paths", None)
    local = _qwen_local(resolved)
    assert paths is not None and local.gpu_ids is not None
    if type(seed) is not int or not 0 <= seed <= 0x7FFF_FFFF_FFFF_FFFF:
        raise Qwen21QualificationError("Qwen qualification seed is invalid")
    for text in (prompt, reference_prompt) if reference_images else (prompt,):
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_LENGTH:
            raise Qwen21QualificationError("Qwen qualification prompt is outside its bound")
    references_enabled = bool(local.reference_evaluation_enabled)
    if references_enabled != bool(reference_images) or (
        references_enabled and len(reference_images) != local.reference_hard_limit
    ):
        raise Qwen21QualificationError(
            "Qwen qualification must exercise exactly the profile reference hard limit"
        )
    envelope = editor_resource_envelope_from_settings(
        resolved, resource_inventory_probe=resource_inventory_probe
    )
    try:
        source_path = resolve_project_path(
            paths.root, source_image, approved_directories={"runs"}, require_exists=True
        )
        reference_paths = tuple(
            resolve_project_path(
                paths.root, item, approved_directories={"runs"}, require_exists=True
            )
            for item in reference_images
        )
        output = resolve_project_path(paths.root, output_directory, approved_directories={"runs"})
    except ProjectPathError as error:
        raise Qwen21QualificationError("Qwen qualification paths must be under runs") from error
    if any(item.is_symlink() or not item.is_file() for item in (source_path, *reference_paths)):
        raise Qwen21QualificationError("Qwen qualification inputs must be regular files")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise Qwen21QualificationError("Qwen qualification output directory must be empty")
    identity = _package_identity(paths, local)
    backend = _backend_config(paths.root, paths, local, envelope)
    process_config = _process_config(paths.root, backend, local, envelope)
    source_bytes, width, height = _normalize_source(source_path.read_bytes(), backend)
    # The header-only closure proves the GGUF component mapping; a safetensors package
    # was proven by its preflight in ``_backend_config``.
    closure = _prove_closure(backend) if identity.weight_format == "gguf" else None
    _write_new_bytes(output / "source.png", source_bytes)
    reference_bytes = tuple(_encode_png(_decode_rgb(item.read_bytes())) for item in reference_paths)
    reference_files = tuple(f"reference-{index}.png" for index in range(len(reference_bytes)))
    for name, data in zip(reference_files, reference_bytes, strict=True):
        _write_new_bytes(output / name, data)
    config_sha256 = _base_config_sha256(backend, process_config)
    capabilities = _base_capabilities(
        identity,
        config_sha256,
        local.reference_hard_limit,
        references_enabled,
        local.prompt_contract,
        reference_manifest_required=local.reference_manifest_required,
        prompt_projections=local.prompt_projections,
    )
    size = ImageSize(width=width, height=height)
    adapter = EditorProcessAdapter(process_config)
    gpu_id = local.gpu_ids[0]
    case_budget = (
        process_config.startup_timeout_seconds
        + process_config.request_timeout_seconds
        + process_config.shutdown_seconds
        + process_config.kill_seconds
    )
    sampler = _ResourceSampler(
        gpu_id, adapter._owned_process_ids, deadline_seconds=case_budget * 2 + 60
    )
    misses = MissedSamples(qualification_from_runtime(resolved).max_consecutive_missed_samples)
    baseline = _required_gpu_sample(gpu_id, misses)
    cases: list[Qwen21CaseEvidence] = []
    rejection: Qwen21RejectionEvidence | None = None
    failure: BaseException | None = None
    try:
        rejection = _prove_prompt_rejection(adapter, source_bytes, size, capabilities, local)
        sampler.start()
        cases.append(
            _run_base_case(
                adapter,
                sampler,
                output,
                "instruction",
                qwen21_request(
                    _BASE_CASE_IDS["instruction"],
                    source_bytes,
                    size,
                    capabilities,
                    prompt=prompt.strip(),
                    seed=seed,
                ),
            )
        )
        if reference_bytes:
            assert reference_prompt is not None
            cases.append(
                _run_base_case(
                    adapter,
                    sampler,
                    output,
                    "reference",
                    qwen21_request(
                        _BASE_CASE_IDS["reference"],
                        source_bytes,
                        size,
                        capabilities,
                        prompt=reference_prompt.strip(),
                        seed=seed,
                        references=reference_bytes,
                    ),
                )
            )
    except BaseException as error:
        failure = error
    finally:
        sampler.stop()
        try:
            adapter.close()
        except BaseException as error:
            failure = failure or error
    after: GpuSample | None = None
    try:
        after = _await_gpu_return(
            gpu_id,
            baseline,
            process_config,
            qualification=qualification_from_runtime(resolved),
            misses=misses,
        )
    except Qwen21QualificationError as error:
        # A silent sampler must not replace the run's own failure or cost its record.
        failure = failure or error
    snapshot = adapter.snapshot()
    reaped = not snapshot.compute_child_alive and snapshot.cleanup_verified
    returned = after is not None and _resources_returned(
        baseline,
        after,
        qualification=qualification_from_runtime(resolved),
    )
    if failure is not None or after is None or not reaped or not returned:
        _write_failure(output / BASE_FAILURE, failure, reaped, returned)
        if failure is not None and not isinstance(failure, Exception):
            raise failure
        raise Qwen21QualificationError(
            "Qwen base qualification failed",
            failed_check=QualificationCheck(qualification_failed_check(failure)),
        ) from failure
    assert rejection is not None
    peak_gpu, peak_rss = sampler.peaks()
    try:
        report = Qwen21QualificationReport(
            condition_size_policy=(
                backend.condition_size_policy
                if backend.condition_size_policy != "runtime_default"
                else None
            ),
            schema_version="0.1",
            evidence_type="gpu_live",
            test="qwen21_reference_edit_qualification",
            passed=True,
            production_capability_minted=False,
            backend_id="qwen_image_2_1",
            provider_id=identity.provider_id,
            model_id=identity.model_id,
            model_revision=identity.model_revision,
            runtime_revision=identity.runtime_revision,
            artifact_manifest_sha256s=identity.manifest_sha256s,
            package_identity=identity,
            implementation_sha256=_files_sha256(BASE_IMPLEMENTATION_FILES),
            config_sha256=config_sha256,
            resource_envelope=ResourceEnvelopeEvidence.from_envelope(envelope),
            source_file="source.png",
            source_sha256=_sha256(source_bytes),
            source_width=width,
            source_height=height,
            reference_files=reference_files,
            reference_sha256s=tuple(_sha256(item) for item in reference_bytes),
            mask_transport="none",
            native_mask_supported=False,
            pixel_exact_supported=False,
            raw_candidate_only=True,
            output_alpha_policy="rgba_flattened_over_white",
            condition_resolution=backend.condition_resolution,
            inference_steps=backend.inference_steps,
            use_kv_cache=backend.use_kv_cache,
            component_closure=closure,
            cases=tuple(cases),
            rejection=rejection,
            service_concurrency_proven=False,
            baseline_gpu=baseline,
            peak_gpu_used_mib=max(peak_gpu, after.memory_used_mib),
            after_gpu=after,
            peak_process_tree_rss_bytes=max(peak_rss, 1),
            missed_boundary_gpu_samples=misses.total,
            process_reaped=True,
            resource_returned=True,
            cloud_called=False,
            credential_loaded=False,
            qualification=qualification_from_runtime(resolved),
        )
        _write_new_json(output / BASE_REPORT, report.model_dump(mode="json"))
        validate_qwen21_qualification_report(resolved, output / BASE_REPORT)
        return report
    except Exception as error:
        with suppress(Exception):
            _write_failure(output / BASE_FAILURE, error, True, True)
        raise Qwen21QualificationError("Qwen base evidence failed validation") from error


def validate_qwen21_qualification_report(
    resolved: object, report_path: str | Path
) -> Qwen21QualificationReport:
    """Check base report freshness; it never becomes service capability by itself."""

    paths = getattr(resolved, "project_paths", None)
    local = _qwen_local(resolved)
    assert paths is not None
    path = _run_file(paths.root, report_path)
    report = _read_model(path, Qwen21QualificationReport)
    if report.qualification != qualification_from_runtime(resolved):
        raise Qwen21QualificationError("qualification criteria differ from the configured profile")
    assert local.qwen_image is not None
    if (
        report.condition_size_policy or "runtime_default"
    ) != local.qwen_image.condition_size_policy:
        raise Qwen21QualificationError("Qwen evidence policy mismatch")
    try:
        require_package_identity(report.package_identity, _package_identity(paths, local))
    except PackageIdentityError as error:
        raise Qwen21QualificationError(str(error)) from error
    envelope = _recompute_envelope(local, report.resource_envelope)
    backend = _backend_config(paths.root, paths, local, envelope)
    process_config = _process_config(paths.root, backend, local, envelope)
    if report.implementation_sha256 != _files_sha256(
        BASE_IMPLEMENTATION_FILES
    ) or report.config_sha256 != _base_config_sha256(backend, process_config):
        raise Qwen21QualificationError("Qwen base report is stale")
    assert local.source_max_side is not None and local.source_max_pixels is not None
    if (
        local.source_max_side > max(report.source_width, report.source_height)
        or local.source_max_pixels > report.source_width * report.source_height
    ):
        # A profile may admit only the geometry its base qualification exercised.
        raise Qwen21QualificationError("Qwen profile geometry exceeds the qualified evidence")
    if len(report.reference_files) != (
        local.reference_hard_limit if local.reference_evaluation_enabled else 0
    ):
        raise Qwen21QualificationError("Qwen profile references differ from the evidence")
    _require_file_sha(paths.root, path.parent / report.source_file, report.source_sha256)
    reference_sizes: list[tuple[int, int]] = []
    for name, digest in zip(report.reference_files, report.reference_sha256s, strict=True):
        reference_sizes.append(_bound_image_size(paths.root, path.parent / name, digest, local))
    source_size = (report.source_width, report.source_height)
    for case in report.cases:
        _require_file_sha(paths.root, path.parent / case.output_file, case.output_sha256)
        _require_file_sha(paths.root, path.parent / case.provenance_file, case.provenance_sha256)
        sizes = [source_size, *(reference_sizes if case.name == "reference" else ())]
        _require_position_budget(case.position_budget, local, sizes)
        provenance = validate_json_bounded(
            RawCandidateProvenance,
            read_bounded_project_file(
                path.parent / case.provenance_file,
                project_root=paths.root,
                max_bytes=_MAX_PROVENANCE_BYTES,
                expected_sha256=case.provenance_sha256,
            ),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        _require_geometry_observation(provenance.qwen_geometry, local, sizes, source_size)
        if provenance.qwen_geometry is not None and (
            provenance.source_sha256 != report.source_sha256
            or tuple(ref.sha256 for ref in provenance.reference_inputs) != case.reference_sha256s
            or provenance.raw_candidate_sha256 != case.output_sha256
            or provenance.request_id != case.request_id
        ):
            raise Qwen21QualificationError("Qwen geometry input or candidate binding differs")
        if case.qwen_geometry != provenance.qwen_geometry:
            raise Qwen21QualificationError("Qwen geometry provenance differs")
    return report


def _run_service_qualification(
    resolved: object,
    base_report_path: str | Path,
    output_directory: str | Path,
    *,
    prompts: tuple[str, str],
    seeds: tuple[int, int],
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> Qwen21ServiceReport:
    """Exercise two overlapping same-source requests through a fresh qualification service."""

    paths = getattr(resolved, "project_paths", None)
    local = _qwen_local(resolved)
    assert paths is not None and local.gpu_ids is not None
    if (
        local.max_concurrent_requests != 2
        or local.max_batch_size != 2
        or local.max_gpu_workers != 1
    ):
        raise Qwen21QualificationError("Qwen service settings cannot form one micro-batch")
    if any(not item.strip() or len(item) > MAX_TEXT_LENGTH for item in prompts) or any(
        type(seed) is not int or not 0 <= seed <= 0x7FFF_FFFF_FFFF_FFFF for seed in seeds
    ):
        raise Qwen21QualificationError("Qwen service prompts or seeds are invalid")
    base_path = _run_file(paths.root, base_report_path)
    try:
        output = resolve_project_path(paths.root, output_directory, approved_directories={"runs"})
    except ProjectPathError as error:
        raise Qwen21QualificationError("Qwen service output must be under runs") from error
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise Qwen21QualificationError("Qwen service output must be empty")
    base = validate_qwen21_qualification_report(resolved, base_path)
    base_sha256 = _sha256(_read_bounded(base_path))
    capabilities = _service_base_capabilities(
        base,
        base_sha256,
        local.prompt_contract,
        reference_manifest_required=local.reference_manifest_required,
        prompt_projections=local.prompt_projections,
    )
    source_bytes = _read_run_file(paths.root, base_path.parent / base.source_file)
    size = ImageSize(width=base.source_width, height=base.source_height)
    requests = tuple(
        qwen21_request(request_id, source_bytes, size, capabilities, prompt=text, seed=seed)
        for request_id, text, seed in zip(sorted(SERVICE_IDS), prompts, seeds, strict=True)
    )
    try:
        caller_timeout, close_timeout = _qualification_timeouts(local)
    except Flux2ServiceConcurrencyError as error:
        raise Qwen21QualificationError("Qwen service timeout settings are invalid") from error
    observations: list[EditorBatchObservation] = []
    lock = threading.Lock()

    def observe(observation: EditorBatchObservation) -> None:
        with lock:
            observations.append(observation)

    service: EditorManagedService | None = None

    def service_process_ids() -> tuple[int, ...]:
        return () if service is None else _service_process_ids(service)

    sampler = _ResourceSampler(
        local.gpu_ids[0],
        service_process_ids,
        deadline_seconds=caller_timeout + close_timeout + 60,
    )
    misses = MissedSamples(qualification_from_runtime(resolved).max_consecutive_missed_samples)
    baseline = _required_gpu_sample(local.gpu_ids[0], misses)
    results: dict[str, EditorResult] = {}
    callers: tuple[ServiceCallerEvidence, ...] = ()
    lifecycle: Mapping[str, Any] | None = None
    scheduler: ConcurrencySnapshot | None = None
    failure: BaseException | None = None
    try:
        service = editor_service_for_concurrency_qualification_from_settings(
            resolved,
            base_capabilities=capabilities,
            batch_observer=observe,
            # The validated base report's package (R2 P4a D3 gate).
            package_identity=base.package_identity,
            resource_inventory_probe=resource_inventory_probe,
        )
        _require_fresh_service(service.snapshot())
        sampler.start()
        callers, results = _run_callers(service, requests, join_timeout_seconds=caller_timeout)
        scheduler = service.snapshot()
    except BaseException as error:
        failure = error
    finally:
        sampler.stop()
        if service is not None:
            try:
                service.close(timeout_seconds=close_timeout)
                lifecycle = service.lifecycle_snapshot()
                scheduler = scheduler or service.snapshot()
            except BaseException as error:
                failure = failure or error
    process_config_budget = float(local.worker_shutdown_seconds or 0) + float(
        local.worker_kill_seconds or 0
    )
    after: GpuSample | None = None
    try:
        after = _await_gpu_return_seconds(
            local.gpu_ids[0],
            baseline,
            process_config_budget,
            qualification=qualification_from_runtime(resolved),
            misses=misses,
        )
    except Qwen21QualificationError as error:
        # A silent sampler must not replace the run's own failure or cost its record.
        failure = failure or error
    returned = after is not None and _resources_returned(
        baseline,
        after,
        qualification=qualification_from_runtime(resolved),
    )
    if failure is not None or service is None or lifecycle is None or not returned:
        _write_failure(
            output / SERVICE_FAILURE,
            failure,
            bool(lifecycle and lifecycle.get("cleanup_verified") is True),
            returned,
        )
        if failure is not None and not isinstance(failure, Exception):
            raise failure
        raise Qwen21QualificationError(
            "Qwen service qualification failed",
            failed_check=QualificationCheck(qualification_failed_check(failure)),
        ) from failure
    assert scheduler is not None
    try:
        candidates = tuple(
            _retain_service_candidate(output, results[key]) for key in sorted(results)
        )
        completed = [item for item in observations if item.outcome == "completed"]
        for check, passed in (
            (QualificationCheck.BATCH_COUNT, len(completed) == 1),
            (
                QualificationCheck.BATCH_REQUESTS,
                len(completed) == 1 and set(completed[0].request_ids) == SERVICE_IDS,
            ),
            (QualificationCheck.HEALTHY, lifecycle.get("healthy") is True),
            (QualificationCheck.CLEANUP_VERIFIED, lifecycle.get("cleanup_verified") is True),
            (QualificationCheck.SERVICE_CLOSED, service.closed),
            (QualificationCheck.MODEL_RESIDENT, not service.model_resident),
            (QualificationCheck.WORKER_COUNT, service.snapshot().worker_count == 0),
            (QualificationCheck.ADMITTED, scheduler.admitted == 2),
            (QualificationCheck.COMPLETED, scheduler.completed == 2),
            (QualificationCheck.REJECTED, scheduler.rejected == 0),
            (QualificationCheck.MAX_ACTIVE_BATCHES, scheduler.max_active_batches == 1),
            (QualificationCheck.MAX_BATCH_SIZE, scheduler.max_batch_size == 2),
        ):
            if not passed:
                raise Qwen21QualificationError("qualification check failed", failed_check=check)
        batch = completed[0]
        peak_gpu, peak_rss = sampler.peaks()
        report = Qwen21ServiceReport(
            qualification=qualification_from_runtime(resolved),
            schema_version="0.1",
            evidence_type="gpu_live",
            test="qwen21_service_concurrency",
            passed=True,
            production_capability_minted=False,
            backend_id="qwen_image_2_1",
            provider_id=base.provider_id,
            model_id=base.model_id,
            model_revision=base.model_revision,
            runtime_revision=base.runtime_revision,
            package_identity=base.package_identity,
            base_report_sha256=base_sha256,
            base_implementation_sha256=base.implementation_sha256,
            base_config_sha256=base.config_sha256,
            service_implementation_sha256=_files_sha256(SERVICE_IMPLEMENTATION_FILES),
            service_config_sha256=_service_config_sha256(resolved),
            callers=callers,
            batches=(
                ServiceBatchEvidence(
                    slot=batch.slot,
                    request_ids=batch.request_ids,
                    started_monotonic=batch.started_monotonic,
                    ended_monotonic=batch.ended_monotonic,
                    admitted_monotonic=batch.admitted_monotonic or None,
                    outcome="completed",
                ),
            ),
            candidates=candidates,
            independent_admission_observed=True,
            compatible_two_request_batch_observed=True,
            scheduler_admitted=2,
            scheduler_completed=2,
            scheduler_rejected=0,
            scheduler_max_active_batches=1,
            scheduler_max_batch_size=2,
            batch_seconds=batch.ended_monotonic - batch.started_monotonic,
            seconds_per_image=(batch.ended_monotonic - batch.started_monotonic) / 2,
            peak_gpu_used_mib=peak_gpu,
            peak_process_tree_rss_bytes=peak_rss,
            resources=Qwen21ServiceResourceEvidence(
                scheduler_worker_count_after=0,
                model_resident_after=False,
                service_closed=True,
                cleanup_verified=True,
                resource_returned=True,
                missed_boundary_gpu_samples=misses.total,
                workers=tuple(
                    ServiceWorkerCleanupEvidence(
                        slot=item["slot"],
                        generation=item["generation"],
                        generations_reaped=item["generations_reaped"],
                        compute_child_alive=item["compute_child_alive"],
                        compute_child_reaped=item["compute_child_reaped"],
                        cleanup_verified=item["cleanup_verified"],
                        healthy=item["healthy"],
                        io_worker_alive=item["io_worker_alive"],
                        last_startup_seconds=item.get("last_startup_seconds"),
                        last_inference_seconds=item.get("last_inference_seconds"),
                    )
                    for item in lifecycle.get("workers", ())
                ),
            ),
            cloud_called=False,
            credential_loaded=False,
        )
        _write_new_json(output / SERVICE_REPORT, report.model_dump(mode="json"))
        validate_qwen21_service_report(resolved, base_path, output / SERVICE_REPORT, base=base)
        return report
    except Exception as error:
        with suppress(Exception):
            _write_failure(output / SERVICE_FAILURE, error, True, True)
        raise Qwen21QualificationError("Qwen service evidence failed validation") from error


def validate_qwen21_service_report(
    resolved: object,
    base_report_path: str | Path,
    report_path: str | Path,
    *,
    base: Qwen21QualificationReport | None = None,
) -> Qwen21ServiceReport:
    """Validate the service report against its current base report and implementation.

    ``base`` may carry the base report already validated in the same call chain, which
    avoids hashing the 15 GB component set twice.
    """

    paths = getattr(resolved, "project_paths", None)
    assert paths is not None
    if base is None:
        base = validate_qwen21_qualification_report(resolved, base_report_path)
    base_path = _run_file(paths.root, base_report_path)
    path = _run_file(paths.root, report_path)
    if path == base_path:
        raise Qwen21QualificationError("Qwen service report is not independent")
    report = _read_model(path, Qwen21ServiceReport)
    if (
        report.qualification != qualification_from_runtime(resolved)
        or report.qualification != base.qualification
    ):
        raise Qwen21QualificationError("service qualification criteria differ from the profile")
    if (
        report.base_report_sha256 != _sha256(_read_bounded(base_path))
        or report.base_implementation_sha256 != base.implementation_sha256
        or report.base_config_sha256 != base.config_sha256
        or report.service_implementation_sha256 != _files_sha256(SERVICE_IMPLEMENTATION_FILES)
        or report.service_config_sha256 != _service_config_sha256(resolved)
    ):
        raise Qwen21QualificationError("Qwen service evidence is stale")
    if report.package_identity != base.package_identity:
        raise Qwen21QualificationError("Qwen service evidence names another package")
    for candidate in report.candidates:
        local = _qwen_local(resolved)
        _require_geometry_observation(
            candidate.qwen_geometry,
            local,
            [(base.source_width, base.source_height)],
            (candidate.width, candidate.height),
        )
        if candidate.qwen_geometry is not None and candidate.source_sha256 != base.source_sha256:
            raise Qwen21QualificationError("Qwen service geometry source changed")
        data = _read_run_file(paths.root, path.parent / candidate.output_file)
        if len(data) != candidate.candidate_byte_count:
            raise Qwen21QualificationError("Qwen service candidate changed")
        validate_encoded_image_header(
            data,
            expected_sha256=candidate.candidate_sha256,
            expected_width=candidate.width,
            expected_height=candidate.height,
            expected_media_type=candidate.media_type,
            max_image_pixels=candidate.width * candidate.height,
        )
    return report


def load_qwen21_route_binding(
    resolved: ResolvedRuntimeSettings, route_id: str
) -> Qwen21RouteBinding:
    """Require current base and service reports before constructing the route capability."""

    from .managed_service_server import ManagedServiceServerError, _verified_evidence

    editor = resolved.settings.editor
    route = editor.services.get(route_id)
    local = editor.local_for_route(route_id)
    if route is None or local is None or local.service is None:
        raise Qwen21QualificationError("Qwen route has no exact managed binding")
    service = local.service
    if (
        route.protocol != "project_editor_v1"
        or route.backend != "qwen_image_2_1"
        or route.model_id != local.model_package_id
        or not route.enabled
        or route.reference_evaluation_enabled != local.reference_evaluation_enabled
        or route.allow_remote_endpoint
        or route.service_api_key_file is not None
        or route.base_url != local.base_url
        or local.deployment_mode != "managed_local"
        or local.backend != "qwen_image_2_1"
        or local.device != "cuda"
        or local.gpu_count != 1
        or local.max_gpu_workers != 1
        or local.max_batch_size != 2
        or local.max_concurrent_requests != 2
        or service.capability_evidence_path is None
        or service.concurrency_evidence_path is None
        or service.capability_evidence_path == service.concurrency_evidence_path
    ):
        raise Qwen21QualificationError("Qwen route policy or qualified topology differs")
    try:
        route_resolved = _route_resolved(resolved, local)
        # R2 P4a (D3): both reports must name the configured package (GGUF or safetensors).
        package = configured_package_identity(resolved.project_paths, local)
        base_path, base_bytes = _verified_evidence(
            resolved,
            service,
            "capability_evidence",
            component_key=f"editor_route:{route_id}:capability_evidence",
        )
        concurrency_path, concurrency_bytes = _verified_evidence(
            resolved,
            service,
            "concurrency_evidence",
            component_key=f"editor_route:{route_id}:concurrency_evidence",
        )
        base = validate_qwen21_qualification_report(route_resolved, base_path)
        concurrent = validate_qwen21_service_report(
            route_resolved, base_path, concurrency_path, base=base
        )
        if (
            validate_json_bounded(
                Qwen21QualificationReport, base_bytes, max_depth=MAX_STORED_JSON_DEPTH
            )
            != base
            or validate_json_bounded(
                Qwen21ServiceReport, concurrency_bytes, max_depth=MAX_STORED_JSON_DEPTH
            )
            != concurrent
        ):
            raise ValueError("Qwen report changed during validation")
        reference_sizes = tuple(
            _bound_image_size(resolved.project_paths.root, base_path.parent / name, digest, local)
            for name, digest in zip(base.reference_files, base.reference_sha256s, strict=True)
        )
    except (ManagedServiceServerError, OSError, ValueError) as error:
        raise Qwen21QualificationError("Qwen qualification evidence is invalid") from error
    assert service.capability_evidence_sha256 is not None
    assert service.concurrency_evidence_sha256 is not None
    if (
        base.evidence_type != "gpu_live"
        or concurrent.evidence_type != "gpu_live"
        or concurrent.base_report_sha256 != service.capability_evidence_sha256
        or route.model_id != package.package_id
        or base.package_identity != package
        or concurrent.package_identity != package
        or base.runtime_revision != package.runtime_revision
    ):
        raise Qwen21QualificationError("Qwen model or measured capability differs")
    identity: dict[str, object] = {
        "route_id": route_id,
        "production_eligible": route.production_eligible,
        "evaluation_only": route.evaluation_only,
        "managed_service_id": service.service_id,
        "base_url": route.base_url,
        "resource_domain": route.resource_domain,
        "package_id": route.model_id,
        "base_report_sha256": service.capability_evidence_sha256,
        "service_report_sha256": service.concurrency_evidence_sha256,
    }
    if local.reference_evaluation_enabled:
        identity["references"] = {
            "hard_limit": local.reference_hard_limit,
            "soft_limit": local.reference_soft_limit,
            "overflow_mode": local.reference_overflow_mode,
            "max_total_pixels": local.max_total_reference_pixels,
        }
    identity_sha256 = _json_sha256(identity)
    binding = CapabilityEvidenceBinding(
        evidence_id=f"qwen21-service-{service.concurrency_evidence_sha256[:24]}",
        report_sha256=service.concurrency_evidence_sha256,
        backend_id=QWEN21_BACKEND_ID,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
    )
    hard_limit = local.reference_hard_limit if local.reference_evaluation_enabled else 0
    capabilities = EditorCapabilities(
        capability_id=(
            f"qwen21-references-{identity_sha256[:24]}"
            if local.reference_evaluation_enabled
            else f"qwen21-instruction-{identity_sha256[:24]}"
        ),
        backend_id=QWEN21_BACKEND_ID,
        provider_id=base.provider_id,
        model_id=base.model_id,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
        mask_transport=MaskTransport.NONE,
        reference_support=_reference_support(hard_limit),
        max_reference_images=hard_limit,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.MICRO_BATCH,
        max_concurrent_requests=2,
        raw_candidate_output=True,
        reference_manifest_required=local.reference_manifest_required,
        prompt_contract=local.prompt_contract,
        prompt_projections=local.prompt_projections,
        concurrency_evidence=ConcurrencyEvidence(
            binding=binding,
            mode=ConcurrencyMode.MICRO_BATCH,
            observed_concurrent_requests=2,
        ),
    )
    return Qwen21RouteBinding(
        route_id=route_id,
        managed_service_id=service.service_id,
        base_url=route.base_url or "",
        base_report_sha256=service.capability_evidence_sha256,
        service_report_sha256=service.concurrency_evidence_sha256,
        capabilities=capabilities,
        source_sha256=base.source_sha256,
        source_width=base.source_width,
        source_height=base.source_height,
        reference_sha256s=base.reference_sha256s,
        reference_sizes=reference_sizes,
    )


def qwen21_service_from_settings(
    resolved: ResolvedRuntimeSettings,
    route_id: str,
    *,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> EditorManagedService:
    """Create the managed Qwen service from verified live evidence."""

    from .editor_service import EditorManagedService, _registry_factory_from_settings

    binding = load_qwen21_route_binding(resolved, route_id)
    local = resolved.settings.editor.local_for_route(route_id)
    if (
        local is None
        or local is not resolved.settings.editor.local
        or local.service is None
        or local.service.service_id != binding.managed_service_id
        or local.base_url != binding.base_url
        or binding.capabilities.backend_id != QWEN21_BACKEND_ID
        or binding.capabilities.max_concurrent_requests != 2
    ):
        raise Qwen21QualificationError("Qwen service binding differs")
    service_config = editor_service_config_from_settings(
        resolved, capabilities=binding.capabilities
    )
    envelope = editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=resource_inventory_probe,
        defer_time_shared_vram=True,
    )
    return EditorManagedService(
        service_config,
        binding.capabilities,
        _registry_factory_from_settings(resolved, resource_envelope=envelope),
        resource_envelope=envelope,
    )


def _run_http_qualification(
    resolved: ResolvedRuntimeSettings,
    *,
    config_path: Path,
    route_id: str,
    prompt: str,
    reference_prompt: str | None,
    seed_a: int,
    seed_b: int,
) -> Qwen21HttpReport:
    """Serve the route from an owned child and exercise it through real multipart callers."""

    binding = load_qwen21_route_binding(resolved, route_id)
    route = resolved.settings.editor.services[route_id]
    local = resolved.settings.editor.local_for_route(route_id)
    qualification = route.http_qualification
    if local is None or local.service is None or qualification is None:
        raise Qwen21QualificationError("Qwen HTTP qualification settings are absent")
    if local.service.tls.mode != "none" or local.service.inbound_api_key_file is not None:
        # The harness's plain loopback httpx calls carry no CA bundle and no service key,
        # so refuse before any GPU work rather than fail mid-run (WP12-A1 QA round 2).
        raise Qwen21QualificationError(
            "Qwen HTTP qualification requires a plaintext listener without an inbound key"
        )
    if local.gpu_ids is None or len(local.gpu_ids) != 1:
        raise Qwen21QualificationError("Qwen HTTP GPU topology is incomplete")
    root = resolved.project_paths.root
    if sys.platform == "linux":
        check_linux_ownership_setup(
            project_editor_python(root),
            root,
            qualification.startup_timeout_seconds,
            qualification.teardown_timeout_seconds,
        )
    texts = (prompt, reference_prompt) if local.reference_evaluation_enabled else (prompt,)
    if any(
        not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_LENGTH
        for text in texts
    ) or any(
        type(seed) is not int or not 0 <= seed <= 0x7FFF_FFFF_FFFF_FFFF for seed in (seed_a, seed_b)
    ):
        raise Qwen21QualificationError("Qwen HTTP prompt or seeds are invalid")
    output = resolved.component_paths[f"editor_route:{route_id}:http_output"]
    base_path = resolved.component_paths[f"editor_route:{route_id}:capability_evidence"]
    route_resolved = _route_resolved(resolved, local)
    base = validate_qwen21_qualification_report(route_resolved, base_path)
    source = _read_run_file(root, base_path.parent / base.source_file)
    references = tuple(
        _read_run_file(root, base_path.parent / name) for name in base.reference_files
    )
    size = ImageSize(width=base.source_width, height=base.source_height)
    requests = {
        request_id: qwen21_request(
            request_id, source, size, binding.capabilities, prompt=prompt.strip(), seed=seed
        )
        for request_id, seed in (("qwen-http-a", seed_a), ("qwen-http-b", seed_b))
    }
    reference_request = (
        qwen21_request(
            HTTP_REFERENCE_ID,
            source,
            size,
            binding.capabilities,
            prompt=cast(str, reference_prompt).strip(),
            seed=seed_a,
            references=references,
        )
        if local.reference_evaluation_enabled
        else None
    )
    envelope = _recompute_envelope(local, base.resource_envelope)
    backend = _backend_config(root, resolved.project_paths, local, envelope)
    process_config = _process_config(root, backend, local, envelope)
    budgets = _position_budgets(
        backend,
        (*requests.values(), *(() if reference_request is None else (reference_request,))),
    )
    config_file = resolve_project_path(
        root, config_path, approved_directories={"configs"}, require_exists=True
    )
    capacity_sha256, transport_sha256 = _wire_config_digests(resolved, binding, local)
    gpu_id = local.gpu_ids[0]
    misses = OwnedSampleMisses.from_qualification(qualification_from_runtime(resolved))
    baseline = _required_gpu_sample(gpu_id, misses.gpu)
    output.mkdir(parents=True, exist_ok=False)
    samples: list[GpuSample] = [baseline]
    rss_samples: list[int] = []
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess | None = None
    job: WindowsJob | None = None
    log = None
    data: dict[str, Any] = {}
    after_info: dict[str, Any] = {}
    failure: BaseException | None = None
    reaped = False
    tree_reaped = False
    linux_start_deadline: float
    try:
        if sys.platform not in {"win32", "linux"}:
            raise Qwen21QualificationError("Qwen HTTP process ownership is unsupported")
        if sys.platform == "win32":
            job = WindowsJob()
        log = (output / "http-server.log").open("xb")
        argv = [
            str(project_editor_python(root)),
            "-m",
            "image_correction.flux2_private_http",
            "--serve-child",
            "--parent-pid",
            str(os.getpid()),
            "--project-root",
            str(root),
            "--config",
            str(config_file),
            "--service-id",
            binding.managed_service_id,
        ]
        if job is None:
            linux_start_deadline = time.monotonic() + qualification.startup_timeout_seconds
            process = LinuxOwnedProcess.spawn(
                argv=argv,
                cwd=root,
                env=project_editor_environment(process_config),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log,
                startup_timeout_seconds=qualification.startup_timeout_seconds,
                shutdown_seconds=qualification.teardown_timeout_seconds / 2,
                kill_seconds=qualification.teardown_timeout_seconds / 2,
                # The served editor launches lease-holding compute guardians; this
                # guardian keeps their exclusion until its own ECHILD proof.
                lease_custody=True,
            )
        else:
            process = job.spawn_project_python(
                project_root=root,
                argv=argv,
                cwd=root,
                env=project_editor_environment(process_config),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log,
                creationflags=_creation_flags(),
                cleanup_timeout_seconds=qualification.teardown_timeout_seconds,
            )
        poll = milliseconds_to_seconds(qualification.readiness_poll_milliseconds)
        start_deadline = (
            linux_start_deadline
            if sys.platform == "linux"
            else time.monotonic() + qualification.startup_timeout_seconds
        )
        while True:
            # First: an exited server has no process memory left to sample.
            if process.poll() is not None:
                raise Qwen21QualificationError(
                    "Qwen HTTP server exited before readiness",
                    failed_check=QualificationCheck.SERVER_EXITED,
                )
            _sample_owned(process, job, local, samples, rss_samples, misses=misses)
            try:
                before = _service_info(binding.base_url, poll)
                break
            except (httpx.HTTPError, ValueError) as error:
                if time.monotonic() >= start_deadline:
                    raise Qwen21QualificationError(
                        "Qwen HTTP readiness expired",
                        failed_check=QualificationCheck.SERVICE_READINESS,
                    ) from error
                time.sleep(bounded_wait(poll))
        _require_service_info(before, binding, job, process)
        if _json_sha256(before.get("capacity")) != capacity_sha256:
            raise Qwen21QualificationError("Qwen HTTP service capacity differs")
        if before["concurrency"]["admitted"] != 0 or before["recent_batches"]:
            raise Qwen21QualificationError("Qwen HTTP service was not fresh")
        data = _exercise_http(
            binding,
            local,
            requests,
            reference_request,
            output,
            process,
            job,
            samples,
            rss_samples,
            misses=misses,
            poll_seconds=poll,
            budgets=budgets,
        )
        misses.require_measured_run(samples, rss_samples)
        expected = 2 + (reference_request is not None)
        deadline = time.monotonic() + qualification.teardown_timeout_seconds
        # Bounded settle: the caller's future resolves before the scheduler retires
        # its worker and unloads the idle model.
        while True:
            after_info = _service_info(binding.base_url, local.end_to_end_deadline_seconds)
            failed = service_settle_failures(after_info, expected)
            if not failed or time.monotonic() >= deadline or process.poll() is not None:
                break
            time.sleep(bounded_wait(poll))
        _require_service_info(after_info, binding, job, process)
        scheduler = after_info["concurrency"]
        failed = service_settle_failures(after_info, expected) + tuple(
            name
            for name, passed in (
                ("admitted", scheduler["admitted"] == expected),
                ("rejected", scheduler["rejected"] == 0),
                ("max_batch_size", scheduler["max_batch_size"] == 2),
            )
            if not passed
        )
        if failed:
            raise Qwen21QualificationError(
                "Qwen HTTP scheduler or idle cleanup differs: " + ", ".join(failed),
                failed_check=QualificationCheck(failed[0]),
            )
        batches = [
            ServiceBatchEvidence.model_validate(item)
            for item in after_info["recent_batches"]
            if set(item["request_ids"]) == HTTP_CALLER_IDS
        ]
        if len(batches) != 1:
            raise Qwen21QualificationError(
                "Qwen HTTP service did not observe one 2-item batch",
                failed_check=QualificationCheck.BATCH_COUNT,
            )
        if batches[0].admitted_monotonic is None:
            # R2 P2-A: the report records each caller's service admission time.
            raise Qwen21QualificationError(
                "Qwen HTTP batch lacks caller admission times",
                failed_check=QualificationCheck.BATCH_ADMISSION,
            )
        data["observed_batch"] = batches[0]
    except BaseException as error:
        failure = error
        if isinstance(error, LinuxLaunchError):
            process = error.owner
    finally:
        try:
            if process is not None:
                _stop_owned(process, job, qualification.teardown_timeout_seconds)
                reaped = process.poll() is not None
                tree_reaped = reaped and (
                    process.cleanup_verified
                    if isinstance(process, LinuxOwnedProcess)
                    else _owned_tree_gone(process.pid, job)
                )
        except BaseException as error:
            failure = failure or error
        finally:
            for closer in (job, log):
                if closer is not None:
                    try:
                        closer.close()
                    except BaseException as error:
                        failure = failure or error
    after: GpuSample | None = None
    try:
        after = _await_gpu_return_seconds(
            gpu_id,
            baseline,
            qualification.teardown_timeout_seconds,
            qualification=qualification_from_runtime(resolved),
            misses=misses.gpu,
        )
        samples.append(after)
    except Qwen21QualificationError as error:
        # A silent sampler must not replace the run's own failure or cost its record.
        failure = failure or error
    returned = after is not None and _resources_returned(
        baseline,
        after,
        qualification=qualification_from_runtime(resolved),
    )
    if failure is not None or not reaped or not tree_reaped or not returned:
        reason = str(failure)[:160] if isinstance(failure, Qwen21QualificationError) else None
        _write_exclusive_json(
            output / HTTP_FAILURE,
            {
                "schema_version": "0.1",
                "passed": False,
                "failed_check": qualification_failed_check(failure),
                "error_type": type(failure).__name__ if failure else "resource_teardown",
                # Only this module's fixed error literals are recorded.
                "error_reason": reason,
                "failure_cause": failure_cause(failure),
                "missed_gpu_samples": misses.gpu.total,
                "missed_process_tree_samples": misses.process_tree.total,
                "process_reaped": reaped,
                "process_tree_reaped": tree_reaped,
                "resource_returned": returned,
            },
        )
        if failure is not None and not isinstance(failure, Exception):
            raise failure
        raise Qwen21QualificationError(
            "Qwen HTTP qualification failed",
            failed_check=QualificationCheck(qualification_failed_check(failure)),
        ) from failure
    scheduler = after_info["concurrency"]
    payload: dict[str, object] = {
        "schema_version": "0.1",
        "evidence_type": "http_gpu_live",
        "test": "qwen21_two_http_callers",
        "passed": True,
        "production_eligible": route.production_eligible,
        "evaluation_only": route.evaluation_only,
        "pixel_exact_supported": False,
        "mask_transport": "none",
        "cloud_called": False,
        "credential_loaded": False,
        "route_id": route_id,
        "protocol": route.protocol,
        "managed_service_id": binding.managed_service_id,
        "server_pid": after_info["server_pid"],
        "base_url": binding.base_url,
        "package_id": route.model_id,
        "capability_id": binding.capabilities.capability_id,
        "backend_id": binding.capabilities.backend_id,
        "provider_id": binding.capabilities.provider_id,
        "model_id": binding.capabilities.model_id,
        "model_revision": binding.capabilities.model_revision,
        "runtime_revision": binding.capabilities.runtime_revision,
        "package_identity": _package_identity(resolved.project_paths, local).model_dump(
            mode="json"
        ),
        "base_report_sha256": binding.base_report_sha256,
        "service_report_sha256": binding.service_report_sha256,
        "implementation_sha256": _files_sha256(HTTP_IMPLEMENTATION_FILES),
        "configuration_sha256": http_configuration_sha256(resolved, binding),
        "service_capacity_sha256": capacity_sha256,
        "transport_config_sha256": transport_sha256,
        "prompt_sha256": _sha256(prompt.strip().encode()),
        "gpu_ids": local.gpu_ids,
        "max_concurrent_requests": local.max_concurrent_requests,
        "max_batch_size": local.max_batch_size,
        "callers": data["callers"],
        "observed_batch": data["observed_batch"],
        "candidates": data["candidates"],
        "reference_case": data["reference_case"],
        "exercised_reference_count": len(references) if reference_request is not None else 0,
        "scheduler_admitted": scheduler["admitted"],
        "scheduler_completed": scheduler["completed"],
        "scheduler_rejected": scheduler["rejected"],
        "scheduler_max_batch_size": scheduler["max_batch_size"],
        "wrong_capability_rejected": True,
        "wrong_capability_admission_unchanged": True,
        "model_resident_after": False,
        "lifecycle_cleanup_verified": True,
        "scheduler_worker_count_after": 0,
        "baseline_gpu": baseline,
        "peak_gpu_used_mib": max(item.memory_used_mib for item in samples),
        "after_gpu": after,
        "process_tree_peak_rss_bytes": max(rss_samples),
        "missed_gpu_samples": misses.gpu.total,
        "missed_process_tree_samples": misses.process_tree.total,
        "process_reaped": True,
        "process_tree_reaped": True,
        "resource_returned": True,
        "teardown_complete": True,
    }
    try:
        payload["qualification"] = QualificationCriteria.model_validate(
            getattr(getattr(resolved, "settings", None), "qualification", None)
        )
        report = Qwen21HttpReport.model_validate(payload)
        _write_exclusive_json(output / HTTP_REPORT, report.model_dump(mode="json"))
        return report
    except Exception as error:
        _write_exclusive_json(
            output / HTTP_FAILURE,
            {
                "schema_version": "0.1",
                "passed": False,
                "error_type": type(error).__name__,
                "failed_check": QualificationCheck.REPORT_VALIDATION.value,
                "failure_cause": failure_cause(error),
            },
        )
        raise Qwen21QualificationError("Qwen HTTP report publication failed") from error


def validate_qwen21_http_report(
    resolved: ResolvedRuntimeSettings, binding: Qwen21RouteBinding
) -> Qwen21HttpReport:
    """Fail closed on absent, stale, foreign or incomplete live HTTP evidence."""

    from .managed_service_server import ManagedServiceServerError, _verified_evidence

    route = resolved.settings.editor.services[binding.route_id]
    local = resolved.settings.editor.local_for_route(binding.route_id)
    if local is None:
        raise Qwen21QualificationError("Qwen HTTP local route is absent")
    try:
        path, raw = _verified_evidence(
            resolved,
            route,
            "http_evidence",
            component_key=f"editor_route:{binding.route_id}:http_evidence",
        )
        report = validate_json_bounded(Qwen21HttpReport, raw, max_depth=MAX_STORED_JSON_DEPTH)
        if report.qualification != qualification_from_runtime(resolved):
            raise Qwen21QualificationError(
                "qualification criteria differ from the configured profile"
            )
        # R2 P4a (D3): evidence of another layout never qualifies this package.
        require_package_identity(
            report.package_identity, configured_package_identity(resolved.project_paths, local)
        )
        capacity_sha256, transport_sha256 = _wire_config_digests(resolved, binding, local)
        expected_references = (
            local.reference_hard_limit if local.reference_evaluation_enabled else 0
        )
        if (
            report.route_id != binding.route_id
            or report.package_id != route.model_id
            or report.managed_service_id != binding.managed_service_id
            or report.base_url != binding.base_url
            or report.capability_id != binding.capabilities.capability_id
            or report.base_report_sha256 != binding.base_report_sha256
            or report.service_report_sha256 != binding.service_report_sha256
            or report.implementation_sha256 != _files_sha256(HTTP_IMPLEMENTATION_FILES)
            or report.configuration_sha256 != http_configuration_sha256(resolved, binding)
            or report.service_capacity_sha256 != capacity_sha256
            or report.transport_config_sha256 != transport_sha256
            or report.production_eligible != route.production_eligible
            or report.evaluation_only != route.evaluation_only
            or report.exercised_reference_count != expected_references
            or (
                report.reference_case is not None
                and report.reference_case.reference_sha256s != binding.reference_sha256s
            )
        ):
            raise ValueError("Qwen HTTP evidence is stale or foreign")
        root = resolved.project_paths.root
        for item in (
            *report.candidates,
            *(() if report.reference_case is None else (report.reference_case,)),
        ):
            if item.source_sha256 != binding.source_sha256 or (item.width, item.height) != (
                binding.source_width,
                binding.source_height,
            ):
                raise ValueError("Qwen HTTP candidate identity changed")
            _require_position_budget(
                item.position_budget,
                local,
                [
                    (binding.source_width, binding.source_height),
                    *(binding.reference_sizes if item.reference_sha256s else ()),
                ],
            )
            image = read_bounded_project_file(
                path.parent / item.output_file,
                max_bytes=local.max_output_bytes,
                project_root=root,
                expected_bytes=item.byte_count,
                expected_sha256=item.image_sha256,
            )
            validate_encoded_image_header(
                image,
                expected_sha256=item.image_sha256,
                expected_width=item.width,
                expected_height=item.height,
                expected_media_type="image/png",
                max_image_pixels=local.max_image_pixels,
            )
            provenance = validate_json_bounded(
                RawCandidateProvenance,
                read_bounded_project_file(
                    path.parent / item.provenance_file,
                    max_bytes=_MAX_PROVENANCE_BYTES,
                    project_root=root,
                    expected_sha256=item.provenance_sha256,
                ),
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            if (
                provenance.request_id != item.request_id
                or provenance.capability_id != binding.capabilities.capability_id
                or provenance.raw_candidate_sha256 != item.image_sha256
                or tuple(ref.sha256 for ref in provenance.reference_inputs)
                != item.reference_sha256s
            ):
                raise ValueError("Qwen HTTP provenance changed")
            _require_geometry_observation(
                provenance.qwen_geometry,
                local,
                [
                    (binding.source_width, binding.source_height),
                    *(binding.reference_sizes if item.reference_sha256s else ()),
                ],
                (item.width, item.height),
            )
            if (
                provenance.qwen_geometry is not None
                and provenance.source_sha256 != item.source_sha256
            ):
                raise ValueError("Qwen geometry source changed")
    except (ManagedServiceServerError, OSError, ValueError) as error:
        raise Qwen21QualificationError("Qwen HTTP evidence is invalid") from error
    return report


def http_configuration_sha256(
    resolved: ResolvedRuntimeSettings, binding: Qwen21RouteBinding
) -> str:
    """Hash Edit/shared closure, excluding generation policy and this report's binding."""

    route = resolved.settings.editor.services[binding.route_id]
    local = resolved.settings.editor.local_for_route(binding.route_id)
    if local is None:
        raise Qwen21QualificationError("Qwen HTTP local route is absent")
    projection = route.model_dump(mode="json")
    projection.pop("http_evidence_path")
    projection.pop("http_evidence_sha256")
    material = {
        "route_id": binding.route_id,
        "route": projection,
        "local": local.edit_evidence_projection(),
        "managed_paths": {
            name: str(resolved.managed_paths[name])
            for name in ("cache_root", "temp_root", "output_root")
        },
        "base_report_sha256": binding.base_report_sha256,
        "service_report_sha256": binding.service_report_sha256,
        "service_offline_only": True,
    }
    test_identity = loopback_test_security_identity(resolved)
    if test_identity is not None:
        material["loopback_test_security"] = test_identity
    return _json_sha256(material)


def qwen21_request(
    request_id: str,
    source_data: bytes,
    size: ImageSize,
    capabilities: EditorCapabilities,
    *,
    prompt: str,
    seed: int,
    references: Sequence[bytes] = (),
    requirement_texts: Sequence[str] | None = None,
) -> EditRequest:
    """Build one instruction-only (mask-less) request with optional ordered references."""

    source = _payload(f"source-{request_id}", ImageRole.SOURCE, source_data, size)
    texts = tuple(requirement_texts) if requirement_texts is not None else (prompt,)
    requirement_ids = tuple(f"requirement-{index}-{request_id}" for index in range(len(texts)))
    region_id = f"region-{request_id}"
    edit_id = f"edit-{request_id}"
    preservation_id = f"preserve-{request_id}"
    bindings = []
    for index, data in enumerate(references):
        with Image.open(io.BytesIO(data)) as opened:
            reference_size = ImageSize(width=opened.width, height=opened.height)
        bindings.append(
            EditorReferenceBinding(
                reference_id=f"reference-{index}-{request_id}",
                image=_payload(
                    f"reference-image-{index}-{request_id}",
                    ImageRole.REFERENCE,
                    data,
                    reference_size,
                ),
                role=ReferenceRole.ILLUSTRATION,
                role_description="Test-owned qualification reference supplying visual cues.",
                requirement_ids=requirement_ids,
                edit_ids=(edit_id,),
                region_ids=(region_id,),
                allowed_transfers=("color", "material"),
                do_not_transfer=("identity", "new objects", "source layout"),
            )
        )
    request = EditRequest(
        schema_version="0.2" if bindings else "0.1",
        request_id=request_id,
        plan_id=f"plan-{request_id}",
        plan_sha256=hashlib.sha256(f"plan:{request_id}".encode()).hexdigest(),
        source=source,
        requirements=tuple(
            RequirementBinding(
                requirement_id=requirement_id,
                text=text,
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            )
            for requirement_id, text in zip(requirement_ids, texts, strict=True)
        ),
        preservation=(
            PreservationBinding(
                preservation_id=preservation_id,
                text="Preserve the rest of the scene, its layout and its lighting.",
                mandatory=True,
            ),
        ),
        regions=(
            RegionBinding(
                region_id=region_id,
                support_kind=RegionSupportKind.GLOBAL,
                requirement_ids=requirement_ids,
                edit_ids=(edit_id,),
                source_sha256=source.descriptor.sha256,
                description="Instruction-only qualification edit of the source image.",
            ),
        ),
        edits=(
            EditBinding(
                edit_id=edit_id,
                requirement_ids=requirement_ids,
                region_ids=(region_id,),
                preservation_ids=(preservation_id,),
                change_instruction=prompt,
                reference_ids=tuple(item.reference_id for item in bindings),
            ),
        ),
        references=tuple(bindings),
        selected_mask_transport=MaskTransport.NONE,
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        capabilities=capabilities,
        seed=seed,
    )
    return EditRequest.model_validate(request.model_dump(mode="python"))


def _qwen_local(resolved: object) -> LocalEditorSettings:
    paths = getattr(resolved, "project_paths", None)
    local = getattr(getattr(getattr(resolved, "settings", None), "editor", None), "local", None)
    if (
        paths is None
        or not isinstance(local, LocalEditorSettings)
        or local.deployment_mode != "managed_local"
        or local.backend != "qwen_image_2_1"
        or local.device != "cuda"
        or not local.gpu_ids
        or len(local.gpu_ids) != 1
    ):
        raise Qwen21QualificationError(
            "Qwen qualification requires one configured CUDA Qwen-Image-2.1 route"
        )
    return local


def _route_resolved(resolved: object, local: LocalEditorSettings) -> ResolvedRuntimeSettings:
    settings = cast(ResolvedRuntimeSettings, resolved).settings
    route_settings = settings.model_copy(
        update={"editor": settings.editor.model_copy(update={"local": local})}
    )
    return resolve_runtime_settings(
        route_settings, cast(ResolvedRuntimeSettings, resolved).project_paths.root
    )


def _backend_config(
    root: Path, paths: object, local: LocalEditorSettings, envelope: ResourceEnvelope
) -> Qwen21BackendConfig:
    assert envelope.effective_device_vram_bytes is not None and local.gpu_ids is not None
    if envelope.per_worker_host_ram_bytes != cast(Any, local.resources).ram_budget_bytes:
        raise Qwen21QualificationError("Qwen resource admission evidence differs")
    try:
        # R2 P4a (D3): the verified GGUF bundle or the reviewed safetensors package.
        bundle = (
            qwen21_bundle_from_settings(paths, local)
            if local.safetensors_package is None
            else preflight_safetensors_package(
                root, local.safetensors_package, "qwen_image_2_1", cast(str, local.dtype)
            )
        )
        return qwen21_backend_config_from_settings(
            root,
            bundle,
            local,
            gpu_id=local.gpu_ids[0],
        )
    except (LocalEditorError, EditorModelPackageError) as error:
        raise Qwen21QualificationError("Qwen artifacts or settings are unavailable") from error


def _package_identity(paths: object, local: LocalEditorSettings) -> EditorPackageIdentity:
    try:
        return configured_package_identity(cast(Any, paths), local)
    except PackageIdentityError as error:
        raise Qwen21QualificationError(str(error)) from error


def _process_config(
    root: Path, backend: Qwen21BackendConfig, local: LocalEditorSettings, envelope: ResourceEnvelope
) -> EditorProcessConfig:
    assert local.worker_max_frame_bytes is not None
    assert local.max_batch_size is not None
    assert local.worker_startup_timeout_seconds is not None
    assert local.worker_memory_poll_seconds is not None
    assert local.worker_shutdown_seconds is not None
    assert local.worker_kill_seconds is not None
    assert local.worker_cpu_threads is not None
    return EditorProcessConfig(
        project_root=root,
        backend=backend,
        max_image_bytes=local.max_image_bytes,
        max_request_body_bytes=local.max_request_body_bytes,
        max_frame_bytes=local.worker_max_frame_bytes,
        max_output_bytes=local.max_output_bytes,
        max_batch_size=local.max_batch_size,
        startup_timeout_seconds=local.worker_startup_timeout_seconds,
        request_timeout_seconds=local.request_deadline_seconds,
        memory_poll_seconds=local.worker_memory_poll_seconds,
        shutdown_seconds=local.worker_shutdown_seconds,
        kill_seconds=local.worker_kill_seconds,
        cpu_threads=local.worker_cpu_threads,
        max_process_rss_bytes=envelope.per_worker_host_ram_bytes,
    )


def _recompute_envelope(
    local: LocalEditorSettings, evidence: ResourceEnvelopeEvidence
) -> ResourceEnvelope:
    try:
        return _recompute_reported_resource_envelope(local, evidence)
    except Exception as error:
        raise Qwen21QualificationError("Qwen resource admission evidence differs") from error


def _base_config_sha256(backend: Qwen21BackendConfig, process: EditorProcessConfig) -> str:
    payload = asdict(backend)
    # Text generation policy is independently qualified; Edit binds only Edit settings.
    payload.pop("generation_settings_json")
    payload["project_root"] = "."
    for name in (
        "official_snapshot_path",
        "transformer_gguf_path",
        "text_encoder_path",
        "vae_path",
    ):
        payload[name] = getattr(backend, name).relative_to(backend.project_root).as_posix()
    process_payload = asdict(process)
    process_payload.pop("backend")
    # The reference-generation limits are their own capability (R3 GEN-WIRE), not Edit
    # policy; strict pop so a renamed field cannot silently re-enter the Edit digest.
    process_payload.pop("reference_generation")
    process_payload["project_root"] = "."
    return _json_sha256({"backend": payload, "process": process_payload})


def _service_config_sha256(resolved: object) -> str:
    local = _qwen_local(resolved)
    material = {
        "service": asdict(editor_service_config_from_settings(resolved)),
        "gpu_ids": local.gpu_ids,
        "gpu_count": local.gpu_count,
        "max_gpu_workers": local.max_gpu_workers,
        "max_cpu_workers": local.max_cpu_workers,
        "worker_shutdown_seconds": local.worker_shutdown_seconds,
        "worker_memory_poll_seconds": local.worker_memory_poll_seconds,
        "worker_kill_seconds": local.worker_kill_seconds,
        "worker_max_frame_bytes": local.worker_max_frame_bytes,
        "worker_cpu_threads": local.worker_cpu_threads,
        # B3: the byte budgets (the pre-B3 GB floats are gone, so old digests are stale).
        "ram_budget_bytes": cast(Any, local.resources).ram_budget_bytes,
        "vram_budget_bytes": local.vram_budget_bytes,
        "vram_reserve_bytes": cast(Any, local.resources).gpu_reserve_bytes,
    }
    if isinstance(resolved, ResolvedRuntimeSettings):
        test_identity = loopback_test_security_identity(resolved)
        if test_identity is not None:
            material["loopback_test_security"] = test_identity
    return _json_sha256(material)


def _wire_config_digests(
    resolved: ResolvedRuntimeSettings, binding: Qwen21RouteBinding, local: LocalEditorSettings
) -> tuple[str, str]:
    route_resolved = _route_resolved(resolved, local)
    # The digest is of the block the listener serves as ``capacity``, never of the whole config.
    capacity = editor_capacity_wire(
        editor_service_config_from_settings(route_resolved, capabilities=binding.capabilities)
    )
    transport = asdict(_client_config(cast(Any, binding), local))
    return _json_sha256(capacity), _json_sha256(transport)


def _prove_closure(backend: Qwen21BackendConfig) -> Qwen21ClosureReport:
    """Prove header-only key/shape/dtype closure of the exact files the child will read."""

    try:
        evidence = prove_qwen21_closure(
            backend.official_snapshot_path,
            backend.transformer_gguf_path,
            backend.text_encoder_path,
            backend.vae_path,
        )
        return Qwen21ClosureReport.model_validate(evidence.as_dict())
    except (Qwen21PackageError, OSError, ValueError) as error:
        raise Qwen21QualificationError("Qwen component closure is not proven") from error


def _reference_support(limit: int) -> ReferenceSupport:
    if limit >= 2:
        return ReferenceSupport.MULTIPLE
    return ReferenceSupport.SINGLE if limit == 1 else ReferenceSupport.NONE


def _base_capabilities(
    identity: EditorPackageIdentity,
    config_sha256: str,
    hard_limit: int,
    references_enabled: bool,
    prompt_contract: PromptContract | None = None,
    *,
    reference_manifest_required: bool,
    prompt_projections: tuple[str, ...] = (),
) -> EditorCapabilities:
    limit = hard_limit if references_enabled else 0
    return EditorCapabilities(
        capability_id=f"qwen21-base-{config_sha256[:24]}",
        backend_id=QWEN21_BACKEND_ID,
        provider_id=identity.provider_id,
        model_id=identity.model_id,
        model_revision=identity.model_revision,
        runtime_revision=identity.runtime_revision,
        mask_transport=MaskTransport.NONE,
        reference_support=_reference_support(limit),
        max_reference_images=limit,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
        reference_manifest_required=reference_manifest_required,
        prompt_contract=prompt_contract,
        prompt_projections=prompt_projections,
    )


def _service_base_capabilities(
    base: Qwen21QualificationReport,
    base_sha256: str,
    prompt_contract: PromptContract | None,
    *,
    reference_manifest_required: bool,
    prompt_projections: tuple[str, ...] = (),
) -> EditorCapabilities:
    return EditorCapabilities(
        capability_id=f"qwen21-capacity-one-{base_sha256[:24]}",
        backend_id=QWEN21_BACKEND_ID,
        provider_id=base.provider_id,
        model_id=base.model_id,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
        reference_manifest_required=reference_manifest_required,
        prompt_contract=prompt_contract,
        prompt_projections=prompt_projections,
    )


def _prove_prompt_rejection(
    adapter: EditorProcessAdapter,
    source: bytes,
    size: ImageSize,
    capabilities: EditorCapabilities,
    local: LocalEditorSettings,
) -> Qwen21RejectionEvidence:
    """Reject an over-token-budget instruction whose characters are within bounds."""

    assert local.qwen_image is not None and local.prompt_contract is not None
    max_prompt_tokens = local.prompt_contract.max_prompt_tokens
    # One short word per token keeps the character count far below the bound while
    # the token count passes ``max_prompt_tokens``; split across requirement texts.
    words = ["red"] * (max_prompt_tokens + 64)
    chunk = MAX_TEXT_LENGTH // 4
    texts = [" ".join(words[start : start + chunk]) for start in range(0, len(words), chunk)]
    request = qwen21_request(
        _REJECTION_ID,
        source,
        size,
        capabilities,
        prompt="Apply the listed outcomes.",
        seed=0,
        requirement_texts=texts,
    )
    from .edit_compiler import compile_edit_instruction

    characters = len(compile_edit_instruction(request).text)
    if characters > local.max_prompt_characters:
        raise Qwen21QualificationError("Qwen rejection probe exceeds the character bound")
    generation = adapter.snapshot().generation
    try:
        adapter.edit_batch((EditorWorkItem(request, None),))
    except LocalEditorError as error:
        if error.code != QWEN21_PROMPT_TOO_LONG:
            raise Qwen21QualificationError(
                "Qwen over-budget prompt was rejected differently"
            ) from error
    else:
        raise Qwen21QualificationError("Qwen over-budget prompt was not rejected")
    if adapter.snapshot().generation != generation:
        raise Qwen21QualificationError("Qwen rejection started a compute child")
    return Qwen21RejectionEvidence(
        request_id="qwen-base-prompt-too-long",
        code="prompt_too_long",
        compiled_prompt_characters=characters,
        max_prompt_characters=local.max_prompt_characters,
        max_prompt_tokens=max_prompt_tokens,
        rejected_by_token_budget=True,
        child_spawned=False,
    )


def _run_base_case(
    adapter: EditorProcessAdapter,
    sampler: _ResourceSampler,
    output: Path,
    name: Literal["instruction", "reference"],
    request: EditRequest,
) -> Qwen21CaseEvidence:
    # The parent admission counts the same RoPE budget before the child starts.
    budget = adapter.qwen_position_budget(request)
    started = time.monotonic()
    results = adapter.edit_batch((EditorWorkItem(request, None),))
    ended = time.monotonic()
    sampler.sample_now()
    snapshot = adapter.snapshot()
    if (
        len(results) != 1
        or snapshot.compute_child_alive
        or not snapshot.compute_child_reaped
        or not snapshot.cleanup_verified
        or snapshot.last_startup_seconds is None
        or snapshot.last_inference_seconds is None
    ):
        raise Qwen21QualificationError("Qwen transient child evidence is incomplete")
    result = results[0]
    candidate, provenance = result.candidate, result.provenance
    if (
        result.status is not EditorResultStatus.COMPLETED
        or candidate is None
        or provenance is None
        or provenance.request_id != request.request_id
        or provenance.raw_candidate_sha256 != candidate.descriptor.sha256
        or provenance.client_postprocessing != "none"
        or provenance.reference_inputs != reference_input_manifest(request)
    ):
        raise Qwen21QualificationError("Qwen raw candidate or provenance is invalid")
    require_qwen_preservation_geometry(
        (request.source.descriptor.size.width, request.source.descriptor.size.height),
        (candidate.descriptor.size.width, candidate.descriptor.size.height),
    )
    output_file = f"candidate-{name}.png"
    contract = request.capabilities.prompt_contract
    if contract is not None and contract.condition_size_policy != "runtime_default":
        if provenance.qwen_geometry is None:
            raise Qwen21QualificationError("missing_geometry_observations")
        if (
            provenance.qwen_geometry.plan.condition_size_policy != contract.condition_size_policy
            or provenance.qwen_geometry.plan.configured_condition_resolution
            != contract.condition_resolution
            or provenance.qwen_geometry.plan.condition_input_sizes
            != tuple(
                (p.descriptor.size.width, p.descriptor.size.height)
                for p in (request.source, *(r.image for r in request.references))
            )
            or provenance.source_sha256 != request.source.descriptor.sha256
        ):
            raise Qwen21QualificationError("Qwen evidence policy mismatch")
    provenance_file = f"provenance-{name}.json"
    provenance_bytes = provenance.model_dump_json().encode()
    _write_new_bytes(output / output_file, candidate.data)
    _write_new_bytes(output / provenance_file, provenance_bytes)
    source_image = _decode_rgb(request.source.data)
    difference = ImageChops.difference(source_image, _decode_rgb(candidate.data))
    peak_gpu, peak_rss = sampler.window(started, time.monotonic())
    return Qwen21CaseEvidence(
        qwen_geometry=provenance.qwen_geometry,
        name=name,
        request_id=cast(Any, request.request_id),
        source_sha256=request.source.descriptor.sha256,
        reference_sha256s=tuple(item.image.descriptor.sha256 for item in request.references),
        seed=cast(int, request.seed),
        prompt_tokens_checked=True,
        position_budget=Qwen21PositionBudgetEvidence.from_budget(
            budget, 1 + len(request.references)
        ),
        output_file=cast(Any, output_file),
        output_sha256=candidate.descriptor.sha256,
        provenance_file=cast(Any, provenance_file),
        provenance_sha256=_sha256(provenance_bytes),
        width=candidate.descriptor.size.width,
        height=candidate.descriptor.size.height,
        startup_seconds=float(snapshot.last_startup_seconds),
        inference_seconds=float(snapshot.last_inference_seconds),
        wall_seconds=ended - started,
        peak_gpu_used_mib=peak_gpu,
        peak_process_tree_rss_bytes=max(peak_rss, 1),
        mean_absolute_error=round(sum(ImageStat.Stat(difference).mean) / 3, 6),
        child_reaped=True,
        raw_candidate_retained=True,
        client_postprocessing="none",
    )


def _retain_service_candidate(output: Path, result: EditorResult) -> Qwen21ServiceCandidate:
    candidate, provenance = result.candidate, result.provenance
    if (
        candidate is None
        or provenance is None
        or provenance.request_id != result.request_id
        or provenance.raw_candidate_sha256 != candidate.descriptor.sha256
        or provenance.client_postprocessing != "none"
    ):
        raise Qwen21QualificationError("Qwen service did not retain a raw candidate")
    output_file = f"candidate-service-{result.request_id.removeprefix('qwen-service-')}.png"
    _write_new_bytes(output / output_file, candidate.data)
    return Qwen21ServiceCandidate(
        qwen_geometry=provenance.qwen_geometry,
        source_sha256=provenance.source_sha256,
        request_id=result.request_id,
        candidate_image_id=candidate.descriptor.image_id,
        candidate_sha256=candidate.descriptor.sha256,
        candidate_byte_count=len(candidate.data),
        media_type="image/png",
        width=candidate.descriptor.size.width,
        height=candidate.descriptor.size.height,
        output_file=output_file,
        raw_candidate_retained=True,
    )


def _require_service_info(
    info: dict[str, Any],
    binding: Qwen21RouteBinding,
    job: WindowsJob | None,
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess | None = None,
) -> None:
    capabilities = EditorCapabilities.model_validate(info["capabilities"])
    owned = (
        job.process_ids()
        if job is not None
        else (process.process_ids() if isinstance(process, LinuxOwnedProcess) else ())
    )
    if (
        capabilities != binding.capabilities
        or info.get("status") != "configured"
        or type(info.get("server_pid")) is not int
        or info.get("server_pid") not in owned
        or not isinstance(info.get("recent_batches"), list)
    ):
        raise Qwen21QualificationError("Qwen HTTP service identity or ownership differs")


def _exercise_http(
    binding: Qwen21RouteBinding,
    local: LocalEditorSettings,
    requests: dict[str, EditRequest],
    reference_request: EditRequest | None,
    output: Path,
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess,
    job: WindowsJob | None,
    samples: list[GpuSample],
    rss_samples: list[int],
    *,
    misses: OwnedSampleMisses,
    poll_seconds: float,
    budgets: Mapping[str, Qwen21PositionBudgetEvidence],
) -> dict[str, Any]:
    from .editor_client import EditorExternalClient

    config = _client_config(cast(Any, binding), local)
    replies: dict[str, tuple[float, float, EditorResult]] = {}
    errors: list[BaseException] = []
    lock = threading.Lock()
    barrier = threading.Barrier(len(requests))
    assert local.worker_shutdown_seconds is not None and local.worker_kill_seconds is not None
    stop_timeout = float(local.worker_shutdown_seconds + local.worker_kill_seconds)
    with EditorExternalClient(config) as client:
        template = requests[min(requests)]
        wrong = template.model_copy(
            update={
                "request_id": _HTTP_WRONG_ID,
                "capabilities": template.capabilities.model_copy(
                    update={"capability_id": "qwen21-wrong-capability"}
                ),
            }
        )
        before = _service_info(binding.base_url, local.end_to_end_deadline_seconds)
        _require_wrong_capability_rejection(
            binding.base_url, wrong, local.end_to_end_deadline_seconds
        )
        if (
            _service_info(binding.base_url, local.end_to_end_deadline_seconds)["concurrency"]
            != before["concurrency"]
        ):
            raise Qwen21QualificationError("wrong capability changed scheduler admission")

        def call(request: EditRequest, wait: bool) -> None:
            try:
                if wait:
                    barrier.wait(timeout=bounded_wait(local.end_to_end_deadline_seconds))
                started = time.monotonic()
                reply = client.edit(request)
                with lock:
                    replies[request.request_id] = (started, time.monotonic(), reply)
            except BaseException as error:
                with lock:
                    errors.append(error)

        def run(batch: Sequence[EditRequest], wait: bool) -> None:
            threads = [
                threading.Thread(target=call, args=(item, wait), daemon=False) for item in batch
            ]
            require_measured = misses.begin_phase(samples, rss_samples)
            for thread in threads:
                thread.start()
            assert local.batch_window_milliseconds is not None
            deadline = (
                time.monotonic()
                + local.end_to_end_deadline_seconds
                + milliseconds_to_seconds(local.batch_window_milliseconds)
            )
            try:
                # Ends when every caller returns, the deadline passes or the server exits.
                while any(thread.is_alive() for thread in threads):
                    exited = process.poll() is not None
                    if exited or time.monotonic() >= deadline:
                        raise Qwen21QualificationError(
                            "Qwen HTTP callers exceeded their deadline",
                            failed_check=QualificationCheck.SERVER_EXITED
                            if exited
                            else QualificationCheck.CALLER_DEADLINE,
                        )
                    try:
                        _sample_owned(process, job, local, samples, rss_samples, misses=misses)
                    except FluxHttpError as error:
                        raise Qwen21QualificationError(
                            "Qwen HTTP process exceeded its resource budget",
                            failed_check=error.failed_check,
                        ) from error
                    for thread in threads:
                        thread.join(timeout=bounded_wait(poll_seconds))
            finally:
                if any(thread.is_alive() for thread in threads):
                    _stop_owned(process, job, stop_timeout)
                    for thread in threads:
                        thread.join(timeout=bounded_wait(local.end_to_end_deadline_seconds))
                    if any(thread.is_alive() for thread in threads):
                        raise Qwen21QualificationError("Qwen HTTP caller cleanup is unverified")
            if errors:
                raise Qwen21QualificationError("Qwen HTTP caller failed") from errors[0]
            try:
                require_measured()
            except FluxHttpError as error:
                raise Qwen21QualificationError(
                    "Qwen HTTP resource samples never answered while callers ran",
                    failed_check=error.failed_check,
                ) from error

        run(tuple(requests[key] for key in sorted(requests)), True)
        if reference_request is not None:
            run((reference_request,), False)
    candidates = []
    callers = []
    for request in (
        *(requests[key] for key in sorted(requests)),
        *((reference_request,) if reference_request else ()),
    ):
        started, ended, reply = replies[request.request_id]
        candidate, provenance = reply.candidate, reply.provenance
        if (
            reply.status is not EditorResultStatus.COMPLETED
            or candidate is None
            or provenance is None
            or provenance.reference_inputs != reference_input_manifest(request)
            or request.seed is None
        ):
            raise Qwen21QualificationError("Qwen HTTP raw candidate or provenance is invalid")
        output_file = f"candidate-{request.request_id}.png"
        provenance_file = f"provenance-{request.request_id}.json"
        provenance_bytes = provenance.model_dump_json().encode()
        _write_exclusive_bytes(output / output_file, candidate.data)
        _write_exclusive_bytes(output / provenance_file, provenance_bytes)
        candidates.append(
            Qwen21HttpCandidate(
                request_id=cast(Any, request.request_id),
                source_sha256=request.source.descriptor.sha256,
                reference_sha256s=tuple(
                    item.image.descriptor.sha256 for item in request.references
                ),
                seed=request.seed,
                position_budget=budgets[request.request_id],
                output_file=output_file,
                provenance_file=provenance_file,
                image_sha256=candidate.descriptor.sha256,
                provenance_sha256=_sha256(provenance_bytes),
                byte_count=candidate.descriptor.byte_count,
                width=candidate.descriptor.size.width,
                height=candidate.descriptor.size.height,
                submitted_monotonic=started,
                completed_monotonic=ended,
                raw_candidate_retained=True,
            )
        )
        if request.request_id in HTTP_CALLER_IDS:
            callers.append(
                ServiceCallerEvidence(
                    request_id=request.request_id,
                    submitted_monotonic=started,
                    completed_monotonic=ended,
                    outcome="completed",
                )
            )
    return {
        "callers": tuple(callers),
        "candidates": tuple(item for item in candidates if item.request_id in HTTP_CALLER_IDS),
        "reference_case": next(
            (item for item in candidates if item.request_id == HTTP_REFERENCE_ID), None
        ),
    }


def _require_wrong_capability_rejection(
    base_url: str, request: EditRequest, timeout: float
) -> None:
    """Prove the ASGI parser rejects a foreign capability before admission (no mask part)."""

    from .editor_client import _request_metadata

    with httpx.Client(
        follow_redirects=False, trust_env=False, timeout=bounded_wait(timeout)
    ) as client:
        response = client.post(
            f"{base_url}/edit",
            headers={"X-Editor-Contract-Version": request.schema_version},
            files=[
                ("metadata", ("request.json", _request_metadata(request), "application/json")),
                ("source", ("source.bin", request.source.data, "image/png")),
            ],
        )
    try:
        error = (
            loads_bounded(response.content, max_depth=MAX_STORED_JSON_DEPTH)["error"]
            if len(response.content) <= 4_096
            else None
        )
    except (ValueError, KeyError, TypeError) as failure:
        raise Qwen21QualificationError("wrong-capability response is invalid") from failure
    if (
        response.status_code != 422
        or not isinstance(error, dict)
        or error.get("code") != "capability_mismatch"
        or error.get("retryable") is not False
    ):
        raise Qwen21QualificationError("wrong capability was not rejected as expected")


def _service_process_ids(service: EditorManagedService) -> tuple[int, ...]:
    """Return the compute-child process IDs currently owned by the service workers."""

    identifiers: list[int] = []
    for registry in service._registries.values():
        backend = registry.resolve(QWEN21_BACKEND_ID)
        if isinstance(backend, EditorProcessAdapter):
            identifiers.extend(backend._owned_process_ids())
    return tuple(identifiers)


def _gpu_sample(gpu_id: int) -> GpuSample:
    samples = _gpu_memory_snapshot((gpu_id,))
    if len(samples) != 1:
        raise Qwen21QualificationError(
            "configured Qwen GPU is unavailable",
            failed_check=QualificationCheck.RESOURCE_SAMPLING,
        )
    return GpuSample.model_validate(samples[0])


def _required_gpu_sample(gpu_id: int, misses: MissedSamples) -> GpuSample:
    return required_sample(
        lambda: _gpu_sample(gpu_id),
        misses,
        Qwen21QualificationError,
        poll_seconds=_SAMPLE_SECONDS,
    )


def _await_gpu_return(
    gpu_id: int,
    baseline: GpuSample,
    process: EditorProcessConfig,
    *,
    qualification: QualificationCriteria,
    misses: MissedSamples,
) -> GpuSample:
    return _await_gpu_return_seconds(
        gpu_id,
        baseline,
        process.shutdown_seconds + process.kill_seconds,
        qualification=qualification,
        misses=misses,
    )


def _await_gpu_return_seconds(
    gpu_id: int,
    baseline: GpuSample,
    seconds: float,
    *,
    qualification: QualificationCriteria,
    misses: MissedSamples,
) -> GpuSample:
    deadline = time.monotonic() + seconds
    after = _required_gpu_sample(gpu_id, misses)
    while (
        not _resources_returned(
            baseline,
            after,
            qualification=qualification,
        )
        and time.monotonic() < deadline
    ):
        time.sleep(_SAMPLE_SECONDS)
        newer = sample_or_miss(lambda: _gpu_sample(gpu_id), misses, Qwen21QualificationError)
        after = after if newer is None else newer
    return after


def _normalize_source(data: bytes, backend: Qwen21BackendConfig) -> tuple[bytes, int, int]:
    image = _decode_rgb(data)
    width, height = image.size
    if (
        min(width, height) < backend.source_min_side
        or max(width, height) > backend.source_max_side
        or width * height > backend.source_max_pixels
        or width % backend.source_size_multiple
        or height % backend.source_size_multiple
    ):
        raise Qwen21QualificationError("Qwen source is outside the profile geometry")
    # Evidence-bound ceiling: the base report must exercise the largest admitted geometry.
    if max(width, height) < backend.source_max_side or width * height < backend.source_max_pixels:
        raise Qwen21QualificationError("Qwen source must reach the profile geometry ceiling")
    return _encode_png(image), width, height


def _decode_rgb(data: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(data)) as loaded:
            loaded.load()
            return loaded.convert("RGB")
    except (OSError, ValueError) as error:
        raise Qwen21QualificationError("Qwen qualification image cannot be decoded") from error


def _encode_png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()


def _files_sha256(names: Sequence[str]) -> str:
    digest = hashlib.sha256()
    for name in names:
        digest.update(name.encode("ascii") + b"\0")
        digest.update(Path(__file__).with_name(name).read_bytes() + b"\0")
    return digest.hexdigest()


def _run_file(root: Path, path: str | Path) -> Path:
    try:
        resolved = resolve_project_path(
            root, path, approved_directories={"runs"}, require_exists=True
        )
    except ProjectPathError as error:
        raise Qwen21QualificationError("Qwen evidence must be under runs") from error
    if resolved.is_symlink() or not resolved.is_file():
        raise Qwen21QualificationError("Qwen evidence is not a regular file")
    return resolved


def _read_bounded(path: Path) -> bytes:
    if path.stat().st_size > _MAX_REPORT_BYTES:
        raise Qwen21QualificationError("Qwen evidence exceeds its byte bound")
    return path.read_bytes()


def _read_run_file(root: Path, path: Path) -> bytes:
    return _run_file(root, path).read_bytes()


def _require_file_sha(root: Path, path: Path, expected: str) -> None:
    if _sha256(_read_run_file(root, path)) != expected:
        raise Qwen21QualificationError("Qwen evidence file changed")


def _bound_image_size(
    root: Path, path: Path, expected: str, local: LocalEditorSettings
) -> tuple[int, int]:
    """Return a hash-bound retained image's header size (no pixel decode)."""

    data = _read_run_file(root, path)
    if _sha256(data) != expected:
        raise Qwen21QualificationError("Qwen evidence file changed")
    try:
        header = read_encoded_image_header(data, max_image_pixels=local.max_image_pixels)
    except ValueError as error:
        raise Qwen21QualificationError("Qwen evidence image cannot be read") from error
    return header.width, header.height


def _require_position_budget(
    budget: Qwen21PositionBudgetEvidence,
    local: LocalEditorSettings,
    sizes: Sequence[tuple[int, int]],
) -> None:
    """Recompute a recorded budget's frames from the bound condition geometry."""

    qwen = local.qwen_image
    resolution = qwen.condition_resolution if qwen is not None else 0
    if qwen is not None and qwen.condition_size_policy != "runtime_default":
        resolution = _local_sizing_plan(local, sizes).effective_condition_resolution
    if (
        qwen is None
        or budget.condition_count != len(sizes)
        or budget.condition_frames != condition_frames(resolution, sizes)
        or local.prompt_contract is None
        or budget.prompt_tokens > local.prompt_contract.max_prompt_tokens
    ):
        raise Qwen21QualificationError("Qwen position budget differs from the bound conditions")


def _local_sizing_plan(
    local: LocalEditorSettings, sizes: Sequence[tuple[int, int]]
) -> QwenSizingPlan:
    qwen = local.qwen_image
    assert qwen is not None and local.source_max_side is not None
    assert local.source_max_pixels is not None
    try:
        return build_sizing_plan(
            qwen.condition_size_policy,
            qwen.condition_resolution,
            sizes,
            max_side=local.source_max_side,
            max_pixels=local.source_max_pixels,
            max_reference_pixels=local.max_total_reference_pixels,
        )
    except QwenSizingError as error:
        raise Qwen21QualificationError(error.code) from error


def require_qwen_preservation_geometry(
    source_size: tuple[int, int], candidate_size: tuple[int, int]
) -> None:
    """Production scoring never resizes or pads a native diagnostic candidate."""
    if source_size != candidate_size:
        raise ValueError("cannot_evaluate_preservation_on_mismatched_diagnostic_output")


def _require_geometry_observation(
    record: QwenGeometryObservation | None,
    local: LocalEditorSettings,
    sizes: Sequence[tuple[int, int]],
    output_size: tuple[int, int],
) -> None:
    qwen = local.qwen_image
    assert qwen is not None
    if qwen.condition_size_policy == "runtime_default":
        if record is not None:
            raise Qwen21QualificationError("Qwen evidence policy mismatch")
        return
    if record is None:
        raise Qwen21QualificationError("missing_geometry_observations")
    try:
        checked = validate_json_bounded(
            QwenGeometryObservation, record.model_dump_json(), max_depth=MAX_STORED_JSON_DEPTH
        )
    except ValueError as error:
        raise Qwen21QualificationError("missing_geometry_observations") from error
    if (
        checked.plan != _local_sizing_plan(local, sizes)
        or checked.actual_output_size != output_size
    ):
        raise Qwen21QualificationError("Qwen evidence policy mismatch")


def _position_budgets(
    backend: Qwen21BackendConfig, requests: Sequence[EditRequest]
) -> dict[str, Qwen21PositionBudgetEvidence]:
    """Count each request's RoPE budget in the parent with the pinned CPU tokenizer."""

    admission = Qwen21ReferenceEditBackend(backend)
    try:
        return {
            request.request_id: Qwen21PositionBudgetEvidence.from_budget(
                admission.position_budget(request), 1 + len(request.references)
            )
            for request in requests
        }
    except (LocalEditorError, ValueError) as error:
        raise Qwen21QualificationError("Qwen request position budget is refused") from error


def _read_model[ModelT: BaseModel](path: Path, model: type[ModelT]) -> ModelT:
    try:
        return model.model_validate(
            loads_bounded(
                _read_bounded(path),
                parse_constant=_reject_constant,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
        )
    except Qwen21QualificationError:
        raise
    except Exception as error:
        raise Qwen21QualificationError("Qwen report is invalid") from error


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant {value}")


def _write_new_bytes(path: Path, data: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


_write_exclusive_bytes = _write_new_bytes


def _write_new_json(path: Path, payload: Mapping[str, object]) -> None:
    _write_new_bytes(path, json.dumps(payload, sort_keys=True, indent=2).encode() + b"\n")


def _write_exclusive_json(path: Path, payload: Mapping[str, object]) -> None:
    _write_new_json(
        path,
        loads_bounded(json.dumps(payload, default=_json_default), max_depth=MAX_STORED_JSON_DEPTH),
    )


def _json_default(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    raise TypeError("unsupported evidence value")


def _write_failure(
    path: Path, failure: BaseException | None, cleanup_verified: bool, returned: bool
) -> None:
    with suppress(FileExistsError):
        _write_new_json(
            path,
            {
                "schema_version": "0.1",
                "evidence_type": "gpu_live",
                "passed": False,
                "failed_check": qualification_failed_check(failure),
                "error_type": type(failure).__name__ if failure else "resource_teardown",
                # Only this module's fixed error literals are recorded.
                "error_reason": (
                    str(failure)[:160] if isinstance(failure, Qwen21QualificationError) else None
                ),
                "failure_cause": failure_cause(failure),
                "cleanup_verified": cleanup_verified,
                "resource_returned": returned,
                "production_capability_minted": False,
                "cloud_called": False,
                "credential_loaded": False,
            },
        )


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

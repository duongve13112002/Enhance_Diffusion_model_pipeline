"""Immutable wire qualification for the managed FLUX.2 Klein route.

CPU contract construction is not live qualification. Only a report produced by
the owned HTTP runner with measured GPU and process teardown can pass this gate.
When the route enables references, the same owned service must also complete one
request carrying exactly ``reference_hard_limit`` ordered references; the report
binds that exercised count and the route may never advertise more. Since R2 WP12-B2b
(decision 54, report 0.3) that request carries the compact FLUX reference projection as
its transport prompt, as the served Images Edit endpoint passes a route's projected
prompt; the listener counts its tokens with the pinned tokenizer and never truncates.

Report 0.4 (R2 WP12-B2c) adds three things:

* Decision 59: the listener refuses any reference above its per-reference pixel cap, so
  this harness downscales the synthetic references with ``reference_downscale`` before
  sending them, as correction does, and retains each original and sent PNG with its
  size and digest. A live probe sends one reference just above the cap and records the
  listener's ``reference_too_large`` refusal with unchanged admission.
* QA P3-1: the report records its memory-budget check and the limits it enforced. Only
  ``enforced`` reports validate; a diagnostic that bypasses ``_sample_owned`` must set
  ``MEMORY_BUDGET_CHECK`` to ``bypassed_diagnostic``, and any report whose peaks exceed
  the recomputed limits fails validation whatever it claims.

The module name predates R2 WP3 (private evaluation) and is kept as recorded naming debt.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Self

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

from .auto_reference_access import explicit_bytes
from .concurrency import (
    QualificationCheck,
    QualificationCheckError,
    failure_cause,
    qualification_failed_check,
)
from .config import (
    FLUX2_KLEIN_MAX_REFERENCE_IMAGES,
    FLUX_REFERENCE_MAX_PIXELS,
    LocalEditorSettings,
    ResolvedRuntimeSettings,
    loopback_test_security_identity,
    resolve_runtime_settings,
)
from .contracts import ImageSize
from .editor_client import EditorExternalClient, EditorExternalClientConfig, _request_metadata
from .editor_concurrency_smoke import (
    ServiceBatchEvidence,
    ServiceCallerEvidence,
    _payload,
    _request,
)
from .editor_contracts import (
    EditorCapabilities,
    EditorReferenceBinding,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageRole,
    RawCandidateProvenance,
    reference_input_manifest,
)
from .editor_package_identity import (
    EditorPackageIdentity,
    configured_package_identity,
    require_package_identity,
    require_served_labels,
)
from .editor_process import (
    _creation_flags,
    _process_tree_rss_bytes,
    project_editor_environment,
    project_editor_python,
)
from .editor_service import editor_capacity_wire, editor_service_config_from_settings
from .flux2_smoke import (
    GpuSample,
    _backend_config,
    _process_config,
    _recompute_reported_resource_envelope,
    _resources_returned,
    _verified_package,
    validate_flux2_qualification_report,
)
from .flux_reference_prompt import (
    FLUX_REFERENCE_PROMPT_PROJECTION,
    compile_flux_reference_instruction,
)
from .image_headers import validate_encoded_image_header
from .linux_process_ownership import (
    LinuxLaunchError,
    LinuxOwnedProcess,
    check_linux_ownership_setup,
)
from .managed_service_server import ManagedServiceServerError, _verified_evidence
from .paths import ProjectPathError, resolve_project_path
from .private_flux_evaluation import (
    REFERENCE_TOO_LARGE_CODE,
    FluxRouteBinding,
    load_flux_route_binding,
)
from .process_origin import child_origin_refusal
from .qualification_settings import (
    QualificationCriteria,
    QualificationFixturePlan,
    qualification_from_runtime,
)
from .qwen_smoke import MissedSamples, _gpu_memory_snapshot, required_sample, sample_or_miss
from .reference_downscale import (
    ReferenceCap,
    ReferenceDownscaleError,
    SentReferenceRecord,
    cap_request_references,
    planned_reference_size,
)
from .references import ReferenceRole
from .safe_artifact_io import read_bounded_project_file, require_safe_project_artifact_path
from .sam3_process_ownership import (
    WindowsJob,
    WindowsOwnedProcess,
    establish_linux_parent_death,
    linux_process_group_ids,
)

REPORT_NAME = "flux2-http-qualification.json"
# 0.4 (R2 WP12-B2c): capped references with retained files, the listener's per-reference
# refusal and the memory-budget marker. 0.5 (R2 P4a, D3): the package identity.
REPORT_SCHEMA_VERSION = "0.6"
MAX_REPORT_BYTES = 4 * 1024 * 1024
MAX_PROVENANCE_BYTES = 65_536
CALLER_IDS = frozenset({"flux-http-a", "flux-http-b"})
REFERENCE_REQUEST_ID = "flux-http-reference"
# Test-owned request of the live per-reference cap probe (decision 59).
REFERENCE_CAP_PROBE_ID = "flux-http-reference-cap-probe"
# Safety-bound (WP12-B2b QA P3-1): the memory-budget mode this harness enforces and the
# only one a production validator admits. A diagnostic that replaces ``_sample_owned``
# must set ``bypassed_diagnostic`` here, so its report says so by content.
MEMORY_BUDGET_CHECK: Literal["enforced", "bypassed_diagnostic"] = "enforced"
# Deterministic, test-owned reference derivations of the qualification source; they
# carry no third-party content and exist only to exercise ordered reference transport.
IMPLEMENTATION_FILES = (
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
    "flux2_private_http.py",
    "cli.py",
    "external_embedding_probe.py",
    "config.py",
    "private_flux_evaluation.py",
    "process_memory.py",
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
    "editor_concurrency_smoke.py",
    "concurrency.py",
    "flux2_smoke.py",
    "flux2_service_concurrency_smoke.py",
    "flux2_artifacts.py",
    "flux2_editor.py",
    "local_editor.py",
    "image_headers.py",
    "image_transfer.py",
    "call_limits.py",
    "language_tag.py",
    "licence_provenance.py",
    "method_registry.py",
    "qwen_smoke.py",
    "prompt_enhancement.py",
    "qwen_client.py",
    "resources.py",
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
    # R2 WP12-B2b: the reference projection and the correction-side reference cap.
    "flux_reference_prompt.py",
    "flux_correction_prompt.py",
    "flux_prompt_preflight.py",
    "prompt_contract.py",
    "prompt_budget.py",
    "flux_prompt_contract.py",
    "reference_downscale.py",
    # R2 WP12-B2c: the external-route prompt token guard (decision 64) and the factory
    # that loads it for correction.
    "flux_prompt_tokens.py",
    "qwen_prompt_contract.py",
    "qwen_prompt_tokens.py",
    "qwen_condition_size.py",
    "qwen_condition_diagnostic.py",
    "external_openai_services.py",
    # R2 WP12-B2d: the rest of the import closure (the package init and every project
    # module these files import or start with -m, with no exclusions;
    # tests/unit/test_evidence_hash_scopes.py checks this list equals that closure).
    "__init__.py",
    "contracts.py",
    "csv_glossary.py",
    "edit_compiler.py",
    "editor_artifacts.py",
    "editor_model_packages.py",
    "editor_safetensors.py",
    # R2 P4a (D3): the package identity every managed report records.
    "editor_package_identity.py",
    "editor_smoke.py",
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
    "qwen21_artifacts.py",
    "qwen21_capacity_one.py",
    "qwen21_component_mapping.py",
    "qwen21_editor.py",
    "qwen21_qualification.py",
    "r1_cli_manifests.py",
    "references.py",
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
    "generation_registry.py",
    "generation_verifier_route.py",
    "global_structure_metrics.py",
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


class FluxHttpError(QualificationCheckError):
    """The FLUX wire route lacks current, complete live qualification."""


class _Evidence(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class HttpRawCandidate(_Evidence):
    request_id: Literal["flux-http-a", "flux-http-b"]
    output_file: Literal["candidate-flux-http-a.png", "candidate-flux-http-b.png"]
    provenance_file: Literal["provenance-flux-http-a.json", "provenance-flux-http-b.json"]
    image_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    provenance_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_count: StrictInt = Field(ge=1)
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    raw_candidate_retained: Literal[True]


class HttpInput(_Evidence):
    request_id: Literal["flux-http-a", "flux-http-b"]
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mask_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    seed: StrictInt = Field(ge=0, le=0x7FFF_FFFF_FFFF_FFFF)


class HttpSentReference(_Evidence):
    """One ordered reference as generated and as sent under the listener cap (decision 59).

    Both PNGs are retained next to the report; a reference that fits and whose sides are
    already size multiples is sent unchanged, so its two files are equal (WP12-B2e).
    """

    # Artifact-bound: the index is below the FLUX.2 Klein model-card reference limit; the
    # operator's own bound (``reference_hard_limit``) is checked against the report by the
    # qualification reader. The file names are fixed by the index in ``require_indexed_files``.
    order_index: StrictInt = Field(ge=0, le=FLUX2_KLEIN_MAX_REFERENCE_IMAGES - 1)
    original_file: str = Field(min_length=1)
    sent_file: str = Field(min_length=1)
    record: SentReferenceRecord

    @model_validator(mode="after")
    def require_indexed_files(self) -> Self:
        if (
            self.original_file != f"reference-original-{self.order_index}.png"
            or self.sent_file != f"reference-sent-{self.order_index}.png"
            or self.record.reference_id != f"reference-{self.order_index}"
        ):
            raise ValueError("HTTP sent reference files do not match their order")
        return self


class HttpReferenceCapRefusal(_Evidence):
    """The live listener refused one reference above its per-reference cap (decision 59)."""

    request_id: Literal["flux-http-reference-cap-probe"]
    status_code: Literal[422]
    code: Literal["reference_too_large"]
    retryable: Literal[False]
    reference_width: StrictInt = Field(ge=1)
    reference_height: StrictInt = Field(ge=1)
    # Artifact-bound: the FLUX.2 Klein pipeline's reference area, the same constant that bounds
    # the listener's reference cap this record echoes.
    max_pixels_per_reference: StrictInt = Field(ge=1, le=FLUX_REFERENCE_MAX_PIXELS)
    admission_unchanged: Literal[True]

    @model_validator(mode="after")
    def require_reference_above_cap(self) -> Self:
        if self.reference_width * self.reference_height <= self.max_pixels_per_reference:
            raise ValueError("HTTP reference cap probe did not exceed the cap")
        return self


class HttpMemoryBudget(_Evidence):
    """The memory-budget check the owned sampler applied (WP12-B2b QA P3-1)."""

    check: Literal["enforced", "bypassed_diagnostic"]
    vram_limit_mib: StrictFloat = Field(gt=0)
    ram_limit_bytes: StrictInt = Field(ge=1)


class HttpReferenceCase(_Evidence):
    """One request that carried exactly the route's hard limit of ordered references."""

    request_id: Literal["flux-http-reference"]
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mask_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    # The digests of the references as sent, in order (the listener's manifest).
    # Artifact-bound count: at most the FLUX.2 Klein model-card limit; it equals the profile's
    # ``reference_hard_limit`` (checked where the report is read).
    reference_sha256s: tuple[str, ...] = Field(
        min_length=1, max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES
    )
    seed: StrictInt = Field(ge=0, le=0x7FFF_FFFF_FFFF_FFFF)
    output_file: Literal["candidate-flux-http-reference.png"]
    provenance_file: Literal["provenance-flux-http-reference.json"]
    image_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    provenance_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_count: StrictInt = Field(ge=1)
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    submitted_monotonic: StrictFloat
    completed_monotonic: StrictFloat
    raw_candidate_retained: Literal[True]
    # R2 WP12-B2b decision 54: the projection sent as the request's transport prompt
    # (position-indexed v2 since R3-A1; a v1 report no longer validates).
    prompt_projection: Literal["flux_reference_compact_v2"]
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prompt_characters: StrictInt = Field(ge=1)
    # R2 WP12-B2c decision 59: the listener's cap and each reference under it. Artifact-bound:
    # the FLUX.2 Klein pipeline's reference area (``FLUX_REFERENCE_MAX_PIXELS``).
    max_pixels_per_reference: StrictInt = Field(ge=1, le=FLUX_REFERENCE_MAX_PIXELS)
    # Decision 447: the listener's reference size policy the case ran under.
    reference_size_policy: Literal["one_size", "per_reference"]
    sent_references: tuple[HttpSentReference, ...] = Field(
        min_length=1, max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES
    )

    @model_validator(mode="after")
    def require_ordered_references(self) -> Self:
        if any(re.fullmatch(r"[0-9a-f]{64}", item) is None for item in self.reference_sha256s):
            raise ValueError("HTTP reference digest is invalid")
        if self.completed_monotonic < self.submitted_monotonic:
            raise ValueError("HTTP reference interval is inconsistent")
        if (
            tuple(item.order_index for item in self.sent_references)
            != tuple(range(len(self.reference_sha256s)))
            or tuple(item.record.sent_sha256 for item in self.sent_references)
            != self.reference_sha256s
            or any(
                item.record.max_pixels != self.max_pixels_per_reference
                for item in self.sent_references
            )
        ):
            raise ValueError("HTTP sent references do not match the reference case")
        return self


class FluxHttpReport(_Evidence):
    # 0.3 (R2 WP12-B2b): the reference case records its compact transport prompt.
    # 0.4 (R2 WP12-B2c): capped references, the cap refusal and the memory-budget marker.
    # 0.5 (R2 P4a, D3): the package identity, GGUF or safetensors, the labels belong to.
    # 0.6 (R3-MULTIREF-SIZE, decision 447): the reference case records its size policy.
    schema_version: Literal["0.6"]
    evidence_type: Literal["http_gpu_live"]
    test: Literal["flux2_two_http_callers"]
    passed: Literal[True]
    production_eligible: bool
    evaluation_only: bool
    pixel_exact_supported: Literal[False]
    cloud_called: Literal[False]
    credential_loaded: Literal[False]
    route_id: str = Field(min_length=1, max_length=128)
    protocol: Literal["project_editor_v1"]
    managed_service_id: str = Field(min_length=1, max_length=128)
    server_pid: StrictInt = Field(ge=1)
    base_url: str = Field(min_length=1, max_length=2048)
    package_id: str = Field(min_length=1, max_length=128)
    capability_id: str = Field(min_length=1, max_length=128)
    backend_id: Literal["flux2_klein_native_mask"]
    provider_id: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    model_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    runtime_revision: str = Field(min_length=1, max_length=128)
    package_identity: EditorPackageIdentity
    base_report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    service_report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    configuration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    service_capacity_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    transport_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    gpu_ids: tuple[StrictInt, ...] = Field(min_length=1, max_length=1)
    gpu_count: Literal[1]
    worker_count: Literal[1]
    max_concurrent_requests: Literal[2]
    max_batch_size: Literal[2]
    inputs: tuple[HttpInput, HttpInput]
    callers: tuple[ServiceCallerEvidence, ServiceCallerEvidence]
    observed_batch: ServiceBatchEvidence
    candidates: tuple[HttpRawCandidate, HttpRawCandidate]
    # Artifact-bound, as ``HttpReferenceCase.reference_sha256s``; equal to the case's count.
    exercised_reference_count: StrictInt = Field(ge=0, le=FLUX2_KLEIN_MAX_REFERENCE_IMAGES)
    reference_case: HttpReferenceCase | None
    # Present exactly when the route exercises references (decision 59).
    reference_cap_refusal: HttpReferenceCapRefusal | None
    memory_budget: HttpMemoryBudget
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
    def require_measured_two_callers(self) -> Self:
        require_served_labels(
            self.package_identity,
            backend_id=self.backend_id,
            provider_id=self.provider_id,
            model_id=self.model_id,
            model_revision=self.model_revision,
            runtime_revision=self.runtime_revision,
        )
        if self.package_id != self.package_identity.package_id:
            raise ValueError("HTTP package differs from its recorded identity")
        expected_requests = 2 + (self.reference_case is not None)
        if (
            self.scheduler_admitted != expected_requests
            or self.scheduler_completed != expected_requests
            or self.exercised_reference_count
            != (0 if self.reference_case is None else len(self.reference_case.reference_sha256s))
            or (self.evaluation_only and self.production_eligible)
        ):
            raise ValueError("HTTP reference or scheduler evidence is inconsistent")
        if (self.reference_cap_refusal is None) != (self.reference_case is None) or (
            self.reference_case is not None
            and self.reference_cap_refusal is not None
            and self.reference_cap_refusal.max_pixels_per_reference
            != self.reference_case.max_pixels_per_reference
        ):
            raise ValueError("HTTP reference cap refusal is inconsistent")
        if self.memory_budget.check == "enforced" and (
            self.peak_gpu_used_mib > self.memory_budget.vram_limit_mib
            or self.process_tree_peak_rss_bytes > self.memory_budget.ram_limit_bytes
        ):
            # An enforced sampler stops a run at the first sample above either limit, so
            # a peak above one means the check did not run as recorded.
            raise ValueError("HTTP memory peaks exceed the enforced budget")
        callers = {item.request_id: item for item in self.callers}
        if set(callers) != CALLER_IDS or any(
            item.outcome != "completed" for item in callers.values()
        ):
            raise ValueError("HTTP callers are incomplete")
        if min(item.completed_monotonic for item in callers.values()) <= max(
            item.submitted_monotonic for item in callers.values()
        ):
            raise ValueError("HTTP caller intervals did not overlap")
        if (
            self.observed_batch.outcome != "completed"
            or set(self.observed_batch.request_ids) != CALLER_IDS
            or len(self.observed_batch.request_ids) != 2
        ):
            raise ValueError("actual two-request service batch was not observed")
        if {item.request_id for item in self.inputs} != CALLER_IDS or {
            item.request_id for item in self.candidates
        } != CALLER_IDS:
            raise ValueError("HTTP input or raw candidate is missing")
        inputs = {item.request_id: item for item in self.inputs}
        candidates = {item.request_id: item for item in self.candidates}
        if any(
            candidate.output_file != f"candidate-{request_id}.png"
            or candidate.provenance_file != f"provenance-{request_id}.json"
            for request_id, candidate in candidates.items()
        ):
            raise ValueError("HTTP raw artifact names do not match callers")
        if len({item.source_sha256 for item in inputs.values()}) != 1:
            raise ValueError("HTTP caller source differs")
        if any(
            (item.width, item.height)
            != (inputs[item.request_id].width, inputs[item.request_id].height)
            for item in self.candidates
        ):
            raise ValueError("HTTP raw candidate canvas changed")
        if (
            self.baseline_gpu.index != self.after_gpu.index
            or self.baseline_gpu.name != self.after_gpu.name
            or self.baseline_gpu.driver_version != self.after_gpu.driver_version
            or self.after_gpu.memory_used_mib > self.baseline_gpu.memory_used_mib + 64
            or self.peak_gpu_used_mib
            < max(self.baseline_gpu.memory_used_mib, self.after_gpu.memory_used_mib)
        ):
            raise ValueError("HTTP GPU teardown evidence is inconsistent")
        return self


def implementation_sha256() -> str:
    """Bind the ASGI, wire, process and correction code, not mutable Git state."""

    digest = hashlib.sha256()
    for name in IMPLEMENTATION_FILES:
        digest.update(name.encode("ascii") + b"\0")
        digest.update(Path(__file__).with_name(name).read_bytes() + b"\0")
    return digest.hexdigest()


def configuration_sha256(resolved: ResolvedRuntimeSettings, binding: FluxRouteBinding) -> str:
    """Exclude generation policy and this HTTP report's own path/hash from Edit closure."""

    route = resolved.settings.editor.services[binding.route_id]
    local = resolved.settings.editor.local_for_route(binding.route_id)
    if local is None:
        raise FluxHttpError("FLUX HTTP local route is absent")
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
    return hashlib.sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _json_sha256(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _client_config(
    binding: FluxRouteBinding, local: LocalEditorSettings
) -> EditorExternalClientConfig:
    from .editor_client import editor_response_body_limit

    return EditorExternalClientConfig(
        base_url=binding.base_url,
        authorization_value=None,
        timeout_seconds=local.end_to_end_deadline_seconds,
        max_image_bytes=local.max_image_bytes,
        max_image_pixels=local.max_image_pixels,
        max_request_body_bytes=local.max_request_body_bytes,
        max_candidate_bytes=local.max_output_bytes,
        max_response_bytes=editor_response_body_limit(local.max_output_bytes),
        max_concurrent_requests=local.max_concurrent_requests,
        max_prompt_characters=local.max_prompt_characters,
        allow_loopback_http=True,
        reference_contract_version="0.2" if local.reference_evaluation_enabled else "0.1",
        reference_hard_limit=local.reference_hard_limit,
        max_total_reference_pixels=local.max_total_reference_pixels,
        edit_source_orientation=local.edit_source_orientation,
    )


def _wire_config_digests(
    resolved: ResolvedRuntimeSettings, binding: FluxRouteBinding
) -> tuple[str, str]:
    local = resolved.settings.editor.local_for_route(binding.route_id)
    if local is None:
        raise FluxHttpError("FLUX HTTP local route is absent")
    route_settings = resolved.settings.model_copy(
        update={"editor": resolved.settings.editor.model_copy(update={"local": local})}
    )
    route_resolved = resolve_runtime_settings(route_settings, resolved.project_paths.root)
    # The digest is of the block the listener serves as ``capacity``, never of the whole config.
    capacity = editor_capacity_wire(
        editor_service_config_from_settings(route_resolved, capabilities=binding.capabilities)
    )
    transport = asdict(_client_config(binding, local))
    return _json_sha256(capacity), _json_sha256(transport)


def validate_flux_http_report(
    resolved: ResolvedRuntimeSettings, binding: FluxRouteBinding
) -> FluxHttpReport:
    """Fail closed on absent, stale, foreign or incomplete live HTTP evidence."""

    route = resolved.settings.editor.services[binding.route_id]
    try:
        path, raw = _verified_evidence(
            resolved,
            route,
            "http_evidence",
            component_key=f"editor_route:{binding.route_id}:http_evidence",
        )
        report = validate_json_bounded(FluxHttpReport, raw, max_depth=MAX_STORED_JSON_DEPTH)
        local = resolved.settings.editor.local_for_route(binding.route_id)
        assert local is not None
        # R2 P4a (D3): evidence of another layout never qualifies this package.
        require_package_identity(
            report.package_identity, configured_package_identity(resolved.project_paths, local)
        )
        _require_enforced_memory_budget(report, local)
        capacity_sha256, transport_sha256 = _wire_config_digests(resolved, binding)
        if (
            report.route_id != binding.route_id
            or report.protocol != route.protocol
            or report.managed_service_id != binding.managed_service_id
            or report.base_url != binding.base_url
            or report.package_id != route.model_id
            or report.capability_id != binding.capabilities.capability_id
            or report.backend_id != binding.capabilities.backend_id
            or report.provider_id != binding.capabilities.provider_id
            or report.model_id != binding.capabilities.model_id
            or report.model_revision != binding.capabilities.model_revision
            or report.runtime_revision != binding.capabilities.runtime_revision
            or report.base_report_sha256 != binding.base_report_sha256
            or report.service_report_sha256 != binding.service_report_sha256
            or report.implementation_sha256 != implementation_sha256()
            or report.configuration_sha256 != configuration_sha256(resolved, binding)
            or report.service_capacity_sha256 != capacity_sha256
            or report.transport_config_sha256 != transport_sha256
            or report.gpu_ids != local.gpu_ids
            or report.gpu_count != local.gpu_count
            or report.worker_count != local.max_gpu_workers
            or report.max_concurrent_requests != local.max_concurrent_requests
            or report.max_batch_size != local.max_batch_size
            or report.production_eligible != route.production_eligible
            or report.evaluation_only != route.evaluation_only
            or report.exercised_reference_count
            != (local.reference_hard_limit if local.reference_evaluation_enabled else 0)
            or (
                report.reference_cap_refusal is not None
                and report.reference_cap_refusal.max_pixels_per_reference
                != local.max_pixels_per_reference
            )
            or report.baseline_gpu.index != local.gpu_ids[0]
            or any(
                item.source_sha256 != binding.source_sha256
                or (item.width, item.height) != (binding.source_width, binding.source_height)
                or item.mask_sha256
                != (
                    binding.batch_a_mask_sha256
                    if item.request_id == "flux-http-a"
                    else binding.batch_b_mask_sha256
                )
                for item in report.inputs
            )
        ):
            raise ValueError("FLUX HTTP qualification identity or code changed")
        for candidate in report.candidates:
            image_path = resolve_project_path(
                resolved.project_paths.root,
                path.parent / candidate.output_file,
                approved_directories={"runs"},
                require_exists=True,
            )
            if candidate.byte_count > local.max_output_bytes:
                raise ValueError("FLUX HTTP raw candidate changed")
            image = read_bounded_project_file(
                image_path,
                max_bytes=local.max_output_bytes,
                project_root=resolved.project_paths.root,
                expected_bytes=candidate.byte_count,
                expected_sha256=candidate.image_sha256,
            )
            validate_encoded_image_header(
                image,
                expected_sha256=candidate.image_sha256,
                expected_width=candidate.width,
                expected_height=candidate.height,
                expected_media_type="image/png",
                max_image_pixels=local.max_image_pixels,
            )
            provenance_path = resolve_project_path(
                resolved.project_paths.root,
                path.parent / candidate.provenance_file,
                approved_directories={"runs"},
                require_exists=True,
            )
            provenance_bytes = read_bounded_project_file(
                provenance_path,
                max_bytes=MAX_PROVENANCE_BYTES,
                project_root=resolved.project_paths.root,
                expected_sha256=candidate.provenance_sha256,
            )
            provenance = validate_json_bounded(
                RawCandidateProvenance, provenance_bytes, max_depth=MAX_STORED_JSON_DEPTH
            )
            if (
                provenance.request_id != candidate.request_id
                or provenance.capability_id != binding.capabilities.capability_id
                or provenance.raw_candidate_sha256 != candidate.image_sha256
                or provenance.raw_candidate_byte_count != candidate.byte_count
                or provenance.reference_inputs != ()
            ):
                raise ValueError("HTTP raw provenance identity changed")
        if report.reference_case is not None:
            _validate_reference_case(resolved, binding, local, path.parent, report.reference_case)
        return report
    except (ManagedServiceServerError, ProjectPathError, OSError, ValueError, KeyError) as error:
        raise FluxHttpError("FLUX HTTP qualification is unavailable") from error


def run_flux_http_qualification(
    resolved: ResolvedRuntimeSettings,
    *,
    config_path: Path,
    route_id: str,
    prompt: str,
    seed_a: int,
    seed_b: int,
) -> FluxHttpReport:
    """Run two real multipart callers, plus the reference case, against an owned service."""

    qualification = qualification_from_runtime(resolved)
    binding = load_flux_route_binding(resolved, route_id)
    route = resolved.settings.editor.services[route_id]
    local = resolved.settings.editor.local_for_route(route_id)
    if local is None or local.service is None or route.http_qualification is None:
        raise FluxHttpError("FLUX HTTP qualification settings are absent")
    if local.service.tls.mode != "none" or local.service.inbound_api_key_file is not None:
        # The harness's plain loopback httpx calls carry no CA bundle and no service key,
        # so refuse before any GPU work rather than fail mid-run (WP12-A1 QA round 2).
        raise FluxHttpError(
            "FLUX HTTP qualification requires a plaintext listener without an inbound key"
        )
    if (
        (
            local.safetensors_package is None
            and (
                local.model_snapshot_path is None
                or local.transformer_gguf_path is None
                or local.text_encoder_gguf_path is None
            )
        )
        or local.gpu_ids is None
        or len(local.gpu_ids) != 1
    ):
        raise FluxHttpError("FLUX HTTP artifact or GPU topology is incomplete")
    if sys.platform == "linux":
        check_linux_ownership_setup(
            project_editor_python(resolved.project_paths.root),
            resolved.project_paths.root,
            route.http_qualification.startup_timeout_seconds,
            route.http_qualification.teardown_timeout_seconds,
        )
    gpu_id = local.gpu_ids[0]
    if not prompt or len(prompt) > local.max_prompt_characters:
        raise FluxHttpError("FLUX HTTP prompt exceeds configured bound")
    if any(
        type(seed) is not int or not 0 <= seed <= 0x7FFF_FFFF_FFFF_FFFF for seed in (seed_a, seed_b)
    ):
        raise FluxHttpError("FLUX HTTP seeds are invalid")
    output = resolved.component_paths[f"editor_route:{route_id}:http_output"]
    configured_output = resolved.project_paths.resolve(
        route.http_qualification.output_directory, approved_directories={"runs"}
    )
    if output != configured_output:
        raise FluxHttpError("FLUX HTTP output path changed")
    base_path = resolved.component_paths[f"editor_route:{route_id}:capability_evidence"]
    route_settings = resolved.settings.model_copy(
        update={"editor": resolved.settings.editor.model_copy(update={"local": local})}
    )
    validator_resolved = resolve_runtime_settings(route_settings, resolved.project_paths.root)
    base = validate_flux2_qualification_report(validator_resolved, base_path)
    by_name = {case.name: case for case in base.cases}
    source = _read_input(
        base_path.parent / base.source_file,
        base.source_sha256,
        local.max_image_bytes,
        project_root=resolved.project_paths.root,
    )
    size = ImageSize(width=base.source_width, height=base.source_height)
    masks = {
        name: _read_input(
            base_path.parent / f"mask-{name}.png",
            by_name[name].mask_sha256,
            local.max_image_bytes,
            project_root=resolved.project_paths.root,
        )
        for name in ("batch_a", "batch_b")
    }
    requests = {}
    for request_id, name, seed in (
        ("flux-http-a", "batch_a", seed_a),
        ("flux-http-b", "batch_b", seed_b),
    ):
        template = _request(request_id, source, masks[name], size, binding.capabilities)
        request = template.model_copy(
            update={
                "requirements": (template.requirements[0].model_copy(update={"text": prompt}),),
                "edits": (template.edits[0].model_copy(update={"change_instruction": prompt}),),
                "seed": seed,
            }
        )
        requests[request_id] = EditRequest.model_validate(request.model_dump())
    reference_request = (
        _capped_reference_request(
            _reference_request(
                source,
                masks["batch_a"],
                size,
                binding,
                prompt=prompt,
                seed=seed_a,
                count=local.reference_hard_limit,
                fixture_plan=qualification.fixture_plan,
            ),
            local,
        )
        if local.reference_evaluation_enabled
        else None
    )
    # R2 P4a (D3): the configured GGUF bundle or reviewed safetensors package.
    bundle = _verified_package(resolved.project_paths, local)
    _recompute_reported_resource_envelope(local, base.resource_envelope)
    backend = _backend_config(resolved.project_paths.root, bundle, local)
    process_config = _process_config(resolved.project_paths.root, backend, local)
    config_file = resolve_project_path(
        resolved.project_paths.root,
        config_path,
        approved_directories={"configs"},
        require_exists=True,
    )
    poll_seconds = milliseconds_to_seconds(route.http_qualification.readiness_poll_milliseconds)
    misses = OwnedSampleMisses.from_qualification(qualification)
    baseline = required_sample(
        lambda: _gpu_sample(gpu_id), misses.gpu, FluxHttpError, poll_seconds=poll_seconds
    )
    capacity_sha256, transport_sha256 = _wire_config_digests(resolved, binding)
    output.mkdir(parents=True, exist_ok=False)
    samples = [baseline]
    rss_samples: list[int] = []
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess | None = None
    job: WindowsJob | None = None
    assigned_to_job = False
    log = None
    result_data: dict[str, Any] = {}
    failure: BaseException | None = None
    reaped = False
    tree_reaped = False
    linux_start_deadline: float
    try:
        if sys.platform == "win32":
            job = WindowsJob()
        elif sys.platform != "linux":
            raise FluxHttpError("FLUX HTTP process ownership is unsupported")
        log = (output / "http-server.log").open("xb")
        argv = [
            str(project_editor_python(resolved.project_paths.root)),
            "-m",
            "image_correction.flux2_private_http",
            "--serve-child",
            "--parent-pid",
            str(os.getpid()),
            "--project-root",
            str(resolved.project_paths.root),
            "--config",
            str(config_file),
            "--service-id",
            binding.managed_service_id,
        ]
        if job is not None:
            process = job.spawn_project_python(
                project_root=resolved.project_paths.root,
                argv=argv,
                cwd=resolved.project_paths.root,
                env=project_editor_environment(process_config),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log,
                creationflags=_creation_flags(),
                cleanup_timeout_seconds=route.http_qualification.teardown_timeout_seconds,
            )
            assigned_to_job = True
        else:
            linux_start_deadline = (
                time.monotonic() + route.http_qualification.startup_timeout_seconds
            )
            process = LinuxOwnedProcess.spawn(
                argv=argv,
                cwd=resolved.project_paths.root,
                env=project_editor_environment(process_config),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log,
                startup_timeout_seconds=route.http_qualification.startup_timeout_seconds,
                shutdown_seconds=route.http_qualification.teardown_timeout_seconds / 2,
                kill_seconds=route.http_qualification.teardown_timeout_seconds / 2,
                # The served editor launches lease-holding compute guardians; this
                # guardian keeps their exclusion until its own ECHILD proof.
                lease_custody=True,
            )
        start_deadline = (
            linux_start_deadline
            if sys.platform == "linux"
            else time.monotonic() + route.http_qualification.startup_timeout_seconds
        )
        while True:
            # First: an exited server has no process memory left to sample.
            if process.poll() is not None:
                raise FluxHttpError(
                    "FLUX HTTP server exited before readiness",
                    failed_check=QualificationCheck.SERVER_EXITED,
                )
            _sample_owned(process, job, local, samples, rss_samples, misses=misses)
            try:
                before = _service_info(
                    binding.base_url,
                    milliseconds_to_seconds(route.http_qualification.readiness_poll_milliseconds),
                )
                break
            except (httpx.HTTPError, ValueError) as error:
                if time.monotonic() >= start_deadline:
                    raise FluxHttpError(
                        "FLUX HTTP server readiness expired",
                        failed_check=QualificationCheck.SERVICE_READINESS,
                    ) from error
                time.sleep(
                    bounded_wait(
                        milliseconds_to_seconds(
                            route.http_qualification.readiness_poll_milliseconds
                        )
                    )
                )
        _require_service_info(before, binding)
        if _json_sha256(before.get("capacity")) != capacity_sha256:
            raise FluxHttpError("FLUX HTTP service capacity differs")
        if before.get("server_pid") not in _owned_ids(process, job):
            raise FluxHttpError("FLUX HTTP endpoint is not the owned server")
        if before["concurrency"]["admitted"] != 0 or before["recent_batches"]:
            raise FluxHttpError("FLUX HTTP service was not fresh")
        result_data = _exercise_http_callers(
            binding,
            local,
            requests,
            output,
            process,
            job,
            samples,
            rss_samples,
            misses=misses,
            poll_seconds=poll_seconds,
            reference_request=reference_request,
            fixture_plan=qualification.fixture_plan,
        )
        misses.require_measured_run(samples, rss_samples)
        expected_requests = 2 + (reference_request is not None)
        # The cap probe is refused before admission, so it adds no scheduler request.
        after_info = _settled_service_info(
            binding.base_url,
            expected_requests,
            request_timeout=local.end_to_end_deadline_seconds,
            settle_seconds=route.http_qualification.teardown_timeout_seconds,
            poll_seconds=milliseconds_to_seconds(
                route.http_qualification.readiness_poll_milliseconds
            ),
        )
        _require_service_info(after_info, binding)
        if _json_sha256(after_info.get("capacity")) != capacity_sha256:
            raise FluxHttpError("FLUX HTTP service capacity changed")
        if after_info.get("server_pid") not in _owned_ids(process, job):
            raise FluxHttpError("FLUX HTTP endpoint changed server ownership")
        scheduler = after_info["concurrency"]
        lifecycle = after_info["lifecycle"]
        # WP5 (b): name each failed sub-condition of the final strict idle check.
        failed = [
            name
            for name, passed in (
                ("admitted", scheduler["admitted"] == expected_requests),
                ("completed", scheduler["completed"] == expected_requests),
                ("rejected", scheduler["rejected"] == 0),
                ("max_batch_size", scheduler["max_batch_size"] == 2),
                ("worker_count", scheduler["worker_count"] == 0),
                ("model_resident", not after_info["model_resident"]),
                ("cleanup_verified", bool(lifecycle["cleanup_verified"])),
            )
            if not passed
        ]
        if failed:
            raise FluxHttpError(
                "FLUX HTTP scheduler or idle cleanup differs: " + ", ".join(failed),
                failed_check=QualificationCheck(failed[0]),
            )
        batches = [
            ServiceBatchEvidence.model_validate(item)
            for item in after_info["recent_batches"]
            if set(item["request_ids"]) == CALLER_IDS
        ]
        if len(batches) != 1:
            raise FluxHttpError(
                "FLUX HTTP service did not observe one two-request batch",
                failed_check=QualificationCheck.BATCH_COUNT,
            )
        if batches[0].admitted_monotonic is None:
            # R2 P2-A: the report records each caller's service admission time.
            raise FluxHttpError(
                "FLUX HTTP batch lacks caller admission times",
                failed_check=QualificationCheck.BATCH_ADMISSION,
            )
        result_data.update(scheduler=scheduler, lifecycle=lifecycle, observed_batch=batches[0])
    except BaseException as error:
        failure = error
        if isinstance(error, LinuxLaunchError):
            process = error.owner
    finally:
        try:
            if process is not None:
                _stop_owned(
                    process,
                    job if assigned_to_job else None,
                    route.http_qualification.teardown_timeout_seconds,
                )
                reaped = process.poll() is not None
                tree_reaped = reaped and (
                    process.cleanup_verified
                    if isinstance(process, LinuxOwnedProcess)
                    else assigned_to_job and _owned_tree_gone(process.pid, job)
                )
        except BaseException as error:
            failure = failure or error
        finally:
            if job is not None:
                try:
                    job.close()
                except BaseException as error:
                    failure = failure or error
            if log is not None:
                try:
                    log.close()
                except BaseException as error:
                    failure = failure or error
    after_gpu: GpuSample | None = None
    try:
        after_gpu = required_sample(
            lambda: _gpu_sample(gpu_id), misses.gpu, FluxHttpError, poll_seconds=poll_seconds
        )
        samples.append(after_gpu)
        return_deadline = time.monotonic() + route.http_qualification.teardown_timeout_seconds
        while (
            not _resources_returned(baseline, after_gpu, qualification=qualification)
            and time.monotonic() < return_deadline
        ):
            time.sleep(bounded_wait(poll_seconds))
            newer = sample_or_miss(lambda: _gpu_sample(gpu_id), misses.gpu, FluxHttpError)
            if newer is not None:
                after_gpu = newer
                samples.append(after_gpu)
    except FluxHttpError as error:
        # A silent sampler must not replace the run's own failure or cost its record.
        failure = failure or error
    resource_returned = after_gpu is not None and _resources_returned(
        baseline, after_gpu, qualification=qualification
    )
    if (
        failure is not None
        or after_gpu is None
        or not reaped
        or not tree_reaped
        or not resource_returned
    ):
        _write_exclusive(
            output / "http-failure.json",
            {
                "schema_version": "0.1",
                "passed": False,
                "failed_check": qualification_failed_check(failure),
                "error_type": type(failure).__name__
                if failure is not None
                else "resource_teardown",
                # Only this module's fixed FluxHttpError literals are recorded; other
                # exception text may carry request or host detail and stays out.
                "error_reason": str(failure)[:160] if isinstance(failure, FluxHttpError) else None,
                "failure_cause": failure_cause(failure),
                "missed_gpu_samples": misses.gpu.total,
                "missed_process_tree_samples": misses.process_tree.total,
                "process_reaped": reaped,
                "process_tree_reaped": tree_reaped,
                "resource_returned": resource_returned,
            },
        )
        raise FluxHttpError(
            "FLUX HTTP qualification failed",
            failed_check=QualificationCheck(qualification_failed_check(failure)),
        ) from failure
    vram_limit_mib, ram_limit_bytes = _memory_limits(local, baseline.memory_used_mib)
    payload = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "evidence_type": "http_gpu_live",
        "test": "flux2_two_http_callers",
        "passed": True,
        "production_eligible": route.production_eligible,
        "evaluation_only": route.evaluation_only,
        "pixel_exact_supported": False,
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
        "package_identity": base.package_identity.model_dump(mode="json"),
        "base_report_sha256": binding.base_report_sha256,
        "service_report_sha256": binding.service_report_sha256,
        "implementation_sha256": implementation_sha256(),
        "configuration_sha256": configuration_sha256(resolved, binding),
        "service_capacity_sha256": capacity_sha256,
        "transport_config_sha256": transport_sha256,
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "gpu_ids": local.gpu_ids,
        "gpu_count": local.gpu_count,
        "worker_count": local.max_gpu_workers,
        "max_concurrent_requests": local.max_concurrent_requests,
        "max_batch_size": local.max_batch_size,
        "inputs": result_data["inputs"],
        "callers": result_data["callers"],
        "observed_batch": result_data["observed_batch"],
        "candidates": result_data["candidates"],
        "exercised_reference_count": (
            0 if reference_request is None else len(reference_request.request.references)
        ),
        "reference_case": result_data["reference_case"],
        "reference_cap_refusal": result_data["reference_cap_refusal"],
        "memory_budget": {
            "check": MEMORY_BUDGET_CHECK,
            "vram_limit_mib": vram_limit_mib,
            "ram_limit_bytes": ram_limit_bytes,
        },
        "scheduler_admitted": result_data["scheduler"]["admitted"],
        "scheduler_completed": result_data["scheduler"]["completed"],
        "scheduler_rejected": result_data["scheduler"]["rejected"],
        "scheduler_max_batch_size": result_data["scheduler"]["max_batch_size"],
        "wrong_capability_rejected": True,
        "wrong_capability_admission_unchanged": True,
        "model_resident_after": False,
        "lifecycle_cleanup_verified": True,
        "scheduler_worker_count_after": 0,
        "baseline_gpu": baseline,
        "peak_gpu_used_mib": max(sample.memory_used_mib for sample in samples),
        "after_gpu": after_gpu,
        "process_tree_peak_rss_bytes": max(rss_samples),
        "missed_gpu_samples": misses.gpu.total,
        "missed_process_tree_samples": misses.process_tree.total,
        "process_reaped": True,
        "process_tree_reaped": True,
        "resource_returned": True,
        "teardown_complete": True,
    }
    try:
        report = FluxHttpReport.model_validate(payload)
        retained = [
            (
                item.output_file,
                item.provenance_file,
                item.byte_count,
                item.image_sha256,
                item.provenance_sha256,
            )
            for item in (
                *report.candidates,
                *(() if report.reference_case is None else (report.reference_case,)),
            )
        ]
        for output_file, provenance_file, byte_count, image_sha256, provenance_sha256 in retained:
            read_bounded_project_file(
                output / output_file,
                max_bytes=local.max_output_bytes,
                project_root=resolved.project_paths.root,
                expected_bytes=byte_count,
                expected_sha256=image_sha256,
            )
            read_bounded_project_file(
                output / provenance_file,
                max_bytes=MAX_PROVENANCE_BYTES,
                project_root=resolved.project_paths.root,
                expected_sha256=provenance_sha256,
            )
        for item in () if report.reference_case is None else report.reference_case.sent_references:
            for name, byte_count, digest in (
                (item.original_file, item.record.original_byte_count, item.record.original_sha256),
                (item.sent_file, item.record.sent_byte_count, item.record.sent_sha256),
            ):
                read_bounded_project_file(
                    output / name,
                    max_bytes=local.max_image_bytes,
                    project_root=resolved.project_paths.root,
                    expected_bytes=byte_count,
                    expected_sha256=digest,
                )
        _publish_report(
            output / REPORT_NAME,
            report.model_dump(mode="json"),
            project_root=resolved.project_paths.root,
        )
    except Exception as error:
        _write_exclusive(
            output / "http-failure.json",
            {
                "schema_version": "0.1",
                "passed": False,
                "failed_check": qualification_failed_check(error),
                "error_type": type(error).__name__,
                "failure_cause": failure_cause(error),
                "process_reaped": reaped,
                "process_tree_reaped": tree_reaped,
                "resource_returned": True,
            },
        )
        raise FluxHttpError(
            "FLUX HTTP report publication failed",
            failed_check=QualificationCheck.REPORT_VALIDATION,
        ) from error
    return report


def _read_input(path: Path, expected_sha256: str, max_bytes: int, *, project_root: Path) -> bytes:
    try:
        data = read_bounded_project_file(
            path,
            max_bytes=max_bytes,
            project_root=project_root,
            expected_sha256=expected_sha256,
        )
    except (OSError, ValueError) as error:
        raise FluxHttpError("FLUX HTTP input is invalid") from error
    if not data:
        raise FluxHttpError("FLUX HTTP input is empty")
    return data


def _gpu_sample(gpu_id: int) -> GpuSample:
    samples = _gpu_memory_snapshot((gpu_id,))
    if len(samples) != 1:
        raise FluxHttpError(
            "FLUX HTTP GPU sample is unavailable",
            failed_check=QualificationCheck.RESOURCE_SAMPLING,
        )
    return GpuSample.model_validate(samples[0])


def _owned_ids(
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess,
    job: WindowsJob | None,
) -> tuple[int, ...]:
    if isinstance(process, LinuxOwnedProcess):
        return process.process_ids()
    return job.process_ids() if job is not None else linux_process_group_ids(process.pid)


def _require_enforced_memory_budget(report: FluxHttpReport, local: LocalEditorSettings) -> None:
    """WP12-B2b QA P3-1: only a run whose sampler enforced the configured budget qualifies.

    The marker is report content, never a file name, and its limits must be the ones the
    current profile would enforce above the recorded baseline. The report model already
    refuses an enforced report whose peaks exceed those limits.
    """

    budget = report.memory_budget
    if budget.check != "enforced" or (budget.vram_limit_mib, budget.ram_limit_bytes) != (
        _memory_limits(local, report.baseline_gpu.memory_used_mib)
    ):
        raise ValueError("FLUX HTTP memory budget was not enforced as configured")


def _memory_limits(local: LocalEditorSettings, baseline_mib: int) -> tuple[float, int]:
    """Return the enforced board VRAM (MiB) and process-tree RAM (bytes) limits.

    The VRAM limit is the WeeLLM budget plus its reserve above the GPU's measured baseline;
    the RAM limit is the per-worker RAM budget. ``_sample_owned`` and the report use the same
    values.
    """

    budget = local.vram_budget_bytes
    if local.resources is None or budget is None:
        raise FluxHttpError("FLUX HTTP memory budgets are not configured")
    return (
        (budget + local.resources.gpu_reserve_bytes) / (1 << 20) + baseline_mib,
        local.resources.ram_budget_bytes,
    )


@dataclass(frozen=True, slots=True)
class OwnedSampleMisses:
    """Misses of the two samplers of one owned service; each has its own run of misses."""

    gpu: MissedSamples
    process_tree: MissedSamples

    @classmethod
    def from_qualification(cls, qualification: QualificationCriteria) -> OwnedSampleMisses:
        limit = qualification.max_consecutive_missed_samples
        return cls(gpu=MissedSamples(limit), process_tree=MissedSamples(limit))

    def begin_phase(self, samples: list[GpuSample], rss_samples: list[int]) -> Callable[[], None]:
        """Mark the start of one caller phase; the returned check refuses it if it was blind.

        A sampler that missed must also have answered inside the phase. An older answer (the
        baseline, the readiness loop, an earlier phase) was read without this phase's inference,
        so it measures nothing about it. The caller runs the check after its own errors. When in
        the phase the served model loads is not visible here.
        """

        gpu_missed, gpu_answered = self.gpu.total, len(samples)
        tree_missed, tree_answered = self.process_tree.total, len(rss_samples)

        def require_measured() -> None:
            blind_gpu = self.gpu.total > gpu_missed and len(samples) == gpu_answered
            blind_tree = self.process_tree.total > tree_missed and len(rss_samples) == tree_answered
            if blind_gpu or blind_tree:
                raise FluxHttpError(
                    "FLUX HTTP resource samples never answered while callers ran",
                    failed_check=QualificationCheck.RESOURCE_SAMPLING,
                )

        return require_measured

    def require_measured_run(self, samples: list[GpuSample], rss_samples: list[int]) -> None:
        """Refuse a run without one answered sample; ``samples`` starts with the baseline.

        This covers misses outside the caller phases; ``begin_phase`` covers each phase.
        """

        if (self.gpu.total and len(samples) < 2) or (self.process_tree.total and not rss_samples):
            raise FluxHttpError(
                "FLUX HTTP resource samples never answered during the run",
                failed_check=QualificationCheck.RESOURCE_SAMPLING,
            )


def _process_tree_rss(ids: tuple[int, ...]) -> int:
    rss = _process_tree_rss_bytes(ids)
    if rss is None:
        raise FluxHttpError(
            "FLUX HTTP process-tree RAM sample is unavailable",
            failed_check=QualificationCheck.RESOURCE_SAMPLING,
        )
    return rss


def _sample_owned(
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess,
    job: WindowsJob | None,
    local: LocalEditorSettings,
    samples: list[GpuSample],
    rss_samples: list[int],
    *,
    misses: OwnedSampleMisses,
) -> None:
    """Hold every answered sample to its budget; a tolerated miss is only counted."""

    ids = _owned_ids(process, job)
    rss = sample_or_miss(lambda: _process_tree_rss(ids), misses.process_tree, FluxHttpError)
    assert local.gpu_ids is not None
    gpu_id = local.gpu_ids[0]
    vram_limit_mib, ram_limit_bytes = _memory_limits(local, samples[0].memory_used_mib)
    if rss is not None:
        if rss > ram_limit_bytes:
            raise FluxHttpError(
                "FLUX HTTP process tree exceeded RAM budget",
                failed_check=QualificationCheck.MEMORY_BUDGET,
            )
        rss_samples.append(rss)
    sample = sample_or_miss(lambda: _gpu_sample(gpu_id), misses.gpu, FluxHttpError)
    if sample is not None:
        if sample.memory_used_mib > vram_limit_mib:
            raise FluxHttpError(
                "FLUX HTTP GPU exceeded VRAM budget",
                failed_check=QualificationCheck.MEMORY_BUDGET,
            )
        samples.append(sample)


def _service_info(base_url: str, timeout: float) -> dict[str, Any]:
    with (
        httpx.Client(
            follow_redirects=False, trust_env=False, timeout=bounded_wait(timeout)
        ) as client,
        client.stream(
            "GET", f"{base_url}/service-info", headers={"Accept-Encoding": "identity"}
        ) as response,
    ):
        response.raise_for_status()
        payload = bytearray()
        for chunk in response.iter_raw(chunk_size=65_536):
            payload.extend(chunk)
            if len(payload) > MAX_REPORT_BYTES:
                raise ValueError("FLUX HTTP service-info exceeded its protocol bound")
        result = loads_bounded(payload, max_depth=MAX_STORED_JSON_DEPTH)
    if not isinstance(result, dict):
        raise ValueError("FLUX HTTP service-info is invalid")
    return result


def service_settle_failures(info: dict[str, Any], expected_requests: int) -> tuple[str, ...]:
    """Name every idle sub-condition that a service-info sample does not meet.

    The names are fixed diagnostic labels (no request content). An empty tuple means
    the served scheduler has drained and the idle model and workers were released.
    """

    scheduler = info.get("concurrency")
    lifecycle = info.get("lifecycle")
    if not isinstance(scheduler, dict) or not isinstance(lifecycle, dict):
        return ("service_info_shape",)
    checks = (
        ("completed", scheduler.get("completed") == expected_requests),
        ("active_batches", scheduler.get("active_batches") == 0),
        ("queue_depth", scheduler.get("queue_depth") == 0),
        ("worker_count", scheduler.get("worker_count") == 0),
        ("model_resident", info.get("model_resident") is False),
        ("cleanup_verified", lifecycle.get("cleanup_verified") is True),
    )
    return tuple(name for name, passed in checks if not passed)


def _service_settled(info: dict[str, Any], expected_requests: int) -> bool:
    return not service_settle_failures(info, expected_requests)


def _settled_service_info(
    base_url: str,
    expected_requests: int,
    *,
    request_timeout: float,
    settle_seconds: float,
    poll_seconds: float,
) -> dict[str, Any]:
    """Return service-info once the served scheduler has drained, or its last sample.

    A caller's future resolves before the scheduler counts the completion, retires its
    burst worker and unloads the idle model, so an immediate read can race that
    teardown. Polling is bounded by the route's teardown timeout; the caller still
    applies the strict idle checks to whatever sample this returns.
    """

    deadline = time.monotonic() + settle_seconds
    while True:
        info = _service_info(base_url, request_timeout)
        if _service_settled(info, expected_requests) or time.monotonic() >= deadline:
            return info
        time.sleep(bounded_wait(poll_seconds))


def _require_service_info(info: dict[str, Any], binding: FluxRouteBinding) -> None:
    caps = EditorCapabilities.model_validate(info["capabilities"])
    if (
        caps != binding.capabilities
        or info.get("status") != "configured"
        or type(info.get("server_pid")) is not int
        or not isinstance(info.get("recent_batches"), list)
    ):
        raise FluxHttpError("FLUX HTTP service identity or policy differs")


def _exercise_http_callers(
    binding: FluxRouteBinding,
    local: LocalEditorSettings,
    requests: dict[str, EditRequest],
    output: Path,
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess,
    job: WindowsJob | None,
    samples: list[GpuSample],
    rss_samples: list[int],
    *,
    misses: OwnedSampleMisses,
    poll_seconds: float,
    fixture_plan: QualificationFixturePlan,
    reference_request: _CappedReferenceRequest | None = None,
) -> dict[str, Any]:
    config = _client_config(binding, local)
    result: dict[str, tuple[float, float, EditorResult]] = {}
    errors: list[BaseException] = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)
    with EditorExternalClient(config) as client:
        wrong = requests["flux-http-a"].model_copy(
            update={
                "request_id": "flux-http-wrong",
                "capabilities": requests["flux-http-a"].capabilities.model_copy(
                    update={"capability_id": "flux-http-wrong-capability"}
                ),
            }
        )
        before_wrong = _service_info(binding.base_url, local.end_to_end_deadline_seconds)
        _require_wrong_capability_rejection(
            binding.base_url, wrong, local.end_to_end_deadline_seconds
        )
        after_wrong = _service_info(binding.base_url, local.end_to_end_deadline_seconds)
        if after_wrong["concurrency"] != before_wrong["concurrency"]:
            raise FluxHttpError("wrong capability changed scheduler admission")
        reference_cap_refusal = None
        if reference_request is not None:
            # Decision 59: one reference just above the listener's cap is refused before
            # admission with its precise code; the listener never resizes it.
            before_probe = _service_info(binding.base_url, local.end_to_end_deadline_seconds)
            reference_cap_refusal = _require_reference_cap_refusal(
                binding.base_url,
                reference_request.request,
                local,
                local.end_to_end_deadline_seconds,
                fixture_plan=fixture_plan,
            )
            after_probe = _service_info(binding.base_url, local.end_to_end_deadline_seconds)
            if after_probe["concurrency"] != before_probe["concurrency"]:
                raise FluxHttpError("reference cap probe changed scheduler admission")

        def call(request_id: str) -> None:
            try:
                barrier.wait(timeout=bounded_wait(local.end_to_end_deadline_seconds))
                started = time.monotonic()
                reply = client.edit(requests[request_id])
                ended = time.monotonic()
                with lock:
                    result[request_id] = (started, ended, reply)
            except BaseException as error:
                with lock:
                    errors.append(error)

        threads = [
            threading.Thread(target=call, args=(request_id,), daemon=False)
            for request_id in sorted(CALLER_IDS)
        ]
        assert local.batch_window_milliseconds is not None
        require_measured = misses.begin_phase(samples, rss_samples)
        for thread in threads:
            thread.start()
        deadline = (
            time.monotonic()
            + local.end_to_end_deadline_seconds
            + milliseconds_to_seconds(local.batch_window_milliseconds)
        )
        try:
            while any(thread.is_alive() for thread in threads):
                exited = process.poll() is not None
                if exited or time.monotonic() >= deadline:
                    raise FluxHttpError(
                        "FLUX HTTP callers exceeded bounded deadline",
                        failed_check=QualificationCheck.SERVER_EXITED
                        if exited
                        else QualificationCheck.CALLER_DEADLINE,
                    )
                _sample_owned(process, job, local, samples, rss_samples, misses=misses)
                for thread in threads:
                    thread.join(timeout=bounded_wait(poll_seconds))
        finally:
            if any(thread.is_alive() for thread in threads):
                assert local.worker_shutdown_seconds is not None
                assert local.worker_kill_seconds is not None
                _stop_owned(
                    process,
                    job,
                    float(local.worker_shutdown_seconds + local.worker_kill_seconds),
                )
                for thread in threads:
                    thread.join(timeout=bounded_wait(local.end_to_end_deadline_seconds))
                if any(thread.is_alive() for thread in threads):
                    raise FluxHttpError("FLUX HTTP caller cleanup is unverified")
        if errors or len(result) != 2:
            raise FluxHttpError("FLUX HTTP callers failed") from (errors[0] if errors else None)
        require_measured()
        reference_case = (
            None
            if reference_request is None
            else _exercise_reference_request(
                client,
                reference_request,
                output,
                process,
                job,
                local,
                samples,
                rss_samples,
                misses=misses,
                poll_seconds=poll_seconds,
            )
        )
    callers = []
    candidates = []
    inputs = []
    for request_id in sorted(CALLER_IDS):
        started, ended, reply = result[request_id]
        if (
            reply.status is not EditorResultStatus.COMPLETED
            or reply.candidate is None
            or reply.provenance is None
        ):
            raise FluxHttpError("FLUX HTTP raw candidate is unavailable")
        request = requests[request_id]
        assert request.native_mask is not None and request.seed is not None
        callers.append(
            ServiceCallerEvidence(
                request_id=request_id,
                submitted_monotonic=started,
                completed_monotonic=ended,
                outcome="completed",
            )
        )
        inputs.append(
            HttpInput.model_validate(
                {
                    "request_id": request_id,
                    "source_sha256": request.source.descriptor.sha256,
                    "mask_sha256": request.native_mask.image.descriptor.sha256,
                    "width": request.source.descriptor.size.width,
                    "height": request.source.descriptor.size.height,
                    "seed": request.seed,
                }
            )
        )
        name = f"candidate-{request_id}.png"
        _write_exclusive_bytes(output / name, reply.candidate.data)
        provenance_name = f"provenance-{request_id}.json"
        provenance_bytes = reply.provenance.model_dump_json().encode()
        _write_exclusive_bytes(output / provenance_name, provenance_bytes)
        candidates.append(
            HttpRawCandidate.model_validate(
                {
                    "request_id": request_id,
                    "output_file": name,
                    "provenance_file": provenance_name,
                    "image_sha256": reply.candidate.descriptor.sha256,
                    "provenance_sha256": hashlib.sha256(provenance_bytes).hexdigest(),
                    "byte_count": reply.candidate.descriptor.byte_count,
                    "width": reply.candidate.descriptor.size.width,
                    "height": reply.candidate.descriptor.size.height,
                    "raw_candidate_retained": True,
                }
            )
        )
    return {
        "callers": tuple(callers),
        "candidates": tuple(candidates),
        "inputs": tuple(inputs),
        "reference_case": reference_case,
        "reference_cap_refusal": reference_cap_refusal,
    }


def _reference_request(
    source: bytes,
    mask: bytes,
    size: ImageSize,
    binding: FluxRouteBinding,
    *,
    prompt: str,
    seed: int,
    count: int,
    fixture_plan: QualificationFixturePlan,
) -> EditRequest:
    """Build one schema 0.2 request with exactly ``count`` ordered synthetic references.

    Its transport prompt is the compact FLUX reference projection of its own bindings
    (decision 54), which the served Images Edit endpoint would pass for the same request.
    """

    if type(count) is not int or not 1 <= count <= len(fixture_plan.reference_variants):
        raise FluxHttpError("FLUX HTTP reference count is outside the exercised bound")
    import io

    from PIL import Image

    with Image.open(io.BytesIO(source)) as opened:
        base_image = opened.convert("RGB")
    template = _request(REFERENCE_REQUEST_ID, source, mask, size, binding.capabilities)
    requirement_id = template.requirements[0].requirement_id
    edit_id = template.edits[0].edit_id
    region_id = template.regions[0].region_id
    references = []
    for index, variant in enumerate(fixture_plan.reference_variants[:count]):
        encoded = io.BytesIO()
        base_image.transpose(getattr(Image.Transpose, variant.transpose)).save(
            encoded, format="PNG", optimize=False
        )
        references.append(
            EditorReferenceBinding(
                reference_id=f"reference-{index}",
                image=_payload(
                    f"reference-image-{index}", ImageRole.REFERENCE, encoded.getvalue(), size
                ),
                role=ReferenceRole.ILLUSTRATION,
                role_description=variant.role_description,
                requirement_ids=(requirement_id,),
                edit_ids=(edit_id,),
                region_ids=(region_id,),
                allowed_transfers=fixture_plan.allowed_transfers,
                do_not_transfer=fixture_plan.do_not_transfer,
                subject=variant.subject,
            )
        )
    if len({item.image.descriptor.sha256 for item in references}) != len(references):
        raise FluxHttpError("FLUX HTTP reference derivations are not distinct")
    changed = template.model_copy(
        update={
            "schema_version": "0.2",
            "requirements": (template.requirements[0].model_copy(update={"text": prompt}),),
            "preservation": tuple(
                item.model_copy(update={"text": fixture_plan.preservation_text})
                for item in template.preservation
            ),
            "regions": tuple(
                item.model_copy(update={"description": fixture_plan.region_description})
                for item in template.regions
            ),
            "edits": (
                template.edits[0].model_copy(
                    update={
                        "change_instruction": prompt,
                        "reference_ids": tuple(item.reference_id for item in references),
                    }
                ),
            ),
            "references": tuple(references),
            "seed": seed,
        }
    )
    request = EditRequest.model_validate(changed.model_dump(mode="python"))
    return _with_transport_prompt(request)


def _with_transport_prompt(request: EditRequest) -> EditRequest:
    """Return ``request`` carrying the compact projection of its own bindings (decision 54)."""

    bare = EditRequest.model_validate(
        {**request.model_dump(mode="python"), "transport_prompt": None}
    )
    try:
        prompt_text = compile_flux_reference_instruction(bare)
    except ValueError as error:
        raise FluxHttpError("FLUX HTTP reference prompt cannot be projected") from error
    return EditRequest.model_validate(
        {**bare.model_dump(mode="python"), "transport_prompt": prompt_text}
    )


class _CappedReferenceRequest:
    """The reference request as sent under the listener cap, with its originals."""

    __slots__ = ("max_pixels_per_reference", "originals", "records", "request")

    def __init__(
        self,
        request: EditRequest,
        originals: tuple[EditorReferenceBinding, ...],
        records: tuple[SentReferenceRecord, ...],
        max_pixels_per_reference: int,
    ) -> None:
        if (
            len(originals) != len(request.references)
            or len(records) != len(originals)
            or any(
                record.reference_id != original.reference_id
                or record.original_sha256 != original.image.descriptor.sha256
                or record.sent_sha256 != sent.image.descriptor.sha256
                for record, original, sent in zip(
                    records, originals, request.references, strict=True
                )
            )
        ):
            raise FluxHttpError("FLUX HTTP capped references are inconsistent")
        self.request = request
        self.originals = originals
        self.records = records
        self.max_pixels_per_reference = max_pixels_per_reference


def _capped_reference_request(
    request: EditRequest, local: LocalEditorSettings
) -> _CappedReferenceRequest:
    """Downscale every reference to the listener's cap, as correction does (decision 59).

    The cap, the route's size multiple and the listener's decode bound are applied with
    ``reference_downscale``; a reference that fits is still rounded down to the size
    multiple (WP12-B2e). The transport prompt is re-projected from the sent bindings.
    """

    cap = local.max_pixels_per_reference
    if cap is None or local.source_size_multiple is None or local.reference_size_policy is None:
        raise FluxHttpError("FLUX HTTP reference route lacks its per-reference pixel cap")
    try:
        capped, records = cap_request_references(
            request,
            ReferenceCap(
                max_pixels=cap,
                size_multiple=local.source_size_multiple,
                max_decode_pixels=local.max_image_pixels,
                max_aspect_error=local.reference_max_aspect_error,
                size_policy=local.reference_size_policy,
            ),
        )
    except (ReferenceDownscaleError, ValueError) as error:
        raise FluxHttpError("FLUX HTTP references cannot be brought under the cap") from error
    return _CappedReferenceRequest(
        _with_transport_prompt(capped), tuple(request.references), records, cap
    )


def _exercise_reference_request(
    client: EditorExternalClient,
    capped: _CappedReferenceRequest,
    output: Path,
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess,
    job: WindowsJob | None,
    local: LocalEditorSettings,
    samples: list[GpuSample],
    rss_samples: list[int],
    *,
    misses: OwnedSampleMisses,
    poll_seconds: float,
) -> HttpReferenceCase:
    """Send the reference request through the same owned service and retain its evidence."""

    request = capped.request
    outcome: list[tuple[float, float, EditorResult]] = []
    errors: list[BaseException] = []

    def call() -> None:
        try:
            started = time.monotonic()
            reply = client.edit(request)
            outcome.append((started, time.monotonic(), reply))
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=call, daemon=False)
    require_measured = misses.begin_phase(samples, rss_samples)
    thread.start()
    deadline = time.monotonic() + local.end_to_end_deadline_seconds
    try:
        while thread.is_alive():
            exited = process.poll() is not None
            if exited or time.monotonic() >= deadline:
                raise FluxHttpError(
                    "FLUX HTTP reference request exceeded its deadline",
                    failed_check=QualificationCheck.SERVER_EXITED
                    if exited
                    else QualificationCheck.CALLER_DEADLINE,
                )
            _sample_owned(process, job, local, samples, rss_samples, misses=misses)
            thread.join(timeout=bounded_wait(poll_seconds))
    finally:
        if thread.is_alive():
            assert local.worker_shutdown_seconds is not None
            assert local.worker_kill_seconds is not None
            _stop_owned(
                process, job, float(local.worker_shutdown_seconds + local.worker_kill_seconds)
            )
            thread.join(timeout=bounded_wait(local.end_to_end_deadline_seconds))
            if thread.is_alive():
                raise FluxHttpError("FLUX HTTP reference caller cleanup is unverified")
    if errors or len(outcome) != 1:
        raise FluxHttpError("FLUX HTTP reference request failed") from (
            errors[0] if errors else None
        )
    require_measured()
    started, ended, reply = outcome[0]
    if (
        reply.status is not EditorResultStatus.COMPLETED
        or reply.candidate is None
        or reply.provenance is None
        or reply.provenance.reference_inputs != reference_input_manifest(request)
        or request.native_mask is None
        or request.seed is None
        or request.transport_prompt is None
    ):
        raise FluxHttpError("FLUX HTTP reference candidate or ordered provenance is invalid")
    output_file = f"candidate-{REFERENCE_REQUEST_ID}.png"
    provenance_file = f"provenance-{REFERENCE_REQUEST_ID}.json"
    provenance_bytes = reply.provenance.model_dump_json().encode()
    _write_exclusive_bytes(output / output_file, reply.candidate.data)
    _write_exclusive_bytes(output / provenance_file, provenance_bytes)
    sent_references = []
    for index, (original, sent, record) in enumerate(
        zip(capped.originals, request.references, capped.records, strict=True)
    ):
        original_file = f"reference-original-{index}.png"
        sent_file = f"reference-sent-{index}.png"
        _write_exclusive_bytes(output / original_file, explicit_bytes(original.image))
        _write_exclusive_bytes(output / sent_file, explicit_bytes(sent.image))
        sent_references.append(
            HttpSentReference.model_validate(
                {
                    "order_index": index,
                    "original_file": original_file,
                    "sent_file": sent_file,
                    "record": record,
                }
            )
        )
    return HttpReferenceCase.model_validate(
        {
            "request_id": REFERENCE_REQUEST_ID,
            "source_sha256": request.source.descriptor.sha256,
            "mask_sha256": request.native_mask.image.descriptor.sha256,
            "reference_sha256s": tuple(item.image.descriptor.sha256 for item in request.references),
            "seed": request.seed,
            "output_file": output_file,
            "provenance_file": provenance_file,
            "image_sha256": reply.candidate.descriptor.sha256,
            "provenance_sha256": hashlib.sha256(provenance_bytes).hexdigest(),
            "byte_count": reply.candidate.descriptor.byte_count,
            "width": reply.candidate.descriptor.size.width,
            "height": reply.candidate.descriptor.size.height,
            "submitted_monotonic": started,
            "completed_monotonic": ended,
            "raw_candidate_retained": True,
            "prompt_projection": FLUX_REFERENCE_PROMPT_PROJECTION,
            "prompt_sha256": hashlib.sha256(request.transport_prompt.encode("utf-8")).hexdigest(),
            "prompt_characters": len(request.transport_prompt),
            "max_pixels_per_reference": capped.max_pixels_per_reference,
            "reference_size_policy": local.reference_size_policy,
            "sent_references": tuple(sent_references),
        }
    )


def _validate_reference_case(
    resolved: ResolvedRuntimeSettings,
    binding: FluxRouteBinding,
    local: LocalEditorSettings,
    directory: Path,
    case: HttpReferenceCase,
) -> None:
    """Re-verify the retained reference candidate, its ordered provenance and inputs."""

    if (
        case.source_sha256 != binding.source_sha256
        or case.mask_sha256 != binding.batch_a_mask_sha256
        or len(case.reference_sha256s) != local.reference_hard_limit
        # Each ordered reference must be a distinct image; a repeated digest would
        # overstate the number of references the route actually exercised.
        or len(set(case.reference_sha256s)) != len(case.reference_sha256s)
        or binding.source_sha256 in case.reference_sha256s
        or (case.width, case.height) != (binding.source_width, binding.source_height)
        or case.byte_count > local.max_output_bytes
        or case.max_pixels_per_reference != local.max_pixels_per_reference
        or case.reference_size_policy != local.reference_size_policy
    ):
        raise ValueError("HTTP reference case identity changed")
    root = resolved.project_paths.root
    _validate_sent_references(root, binding, local, directory, case)
    image = read_bounded_project_file(
        resolve_project_path(
            root, directory / case.output_file, approved_directories={"runs"}, require_exists=True
        ),
        max_bytes=local.max_output_bytes,
        project_root=root,
        expected_bytes=case.byte_count,
        expected_sha256=case.image_sha256,
    )
    validate_encoded_image_header(
        image,
        expected_sha256=case.image_sha256,
        expected_width=case.width,
        expected_height=case.height,
        expected_media_type="image/png",
        max_image_pixels=local.max_image_pixels,
    )
    provenance = validate_json_bounded(
        RawCandidateProvenance,
        read_bounded_project_file(
            resolve_project_path(
                root,
                directory / case.provenance_file,
                approved_directories={"runs"},
                require_exists=True,
            ),
            max_bytes=MAX_PROVENANCE_BYTES,
            project_root=root,
            expected_sha256=case.provenance_sha256,
        ),
        max_depth=MAX_STORED_JSON_DEPTH,
    )
    if (
        provenance.request_id != case.request_id
        or provenance.capability_id != binding.capabilities.capability_id
        or provenance.raw_candidate_sha256 != case.image_sha256
        or provenance.raw_candidate_byte_count != case.byte_count
        or tuple(item.sha256 for item in provenance.reference_inputs) != case.reference_sha256s
        or tuple(item.order_index for item in provenance.reference_inputs)
        != tuple(range(len(case.reference_sha256s)))
    ):
        raise ValueError("HTTP reference provenance identity changed")


def _validate_sent_references(
    root: Path,
    binding: FluxRouteBinding,
    local: LocalEditorSettings,
    directory: Path,
    case: HttpReferenceCase,
) -> None:
    """Re-verify each retained original and sent reference against its record (0.4)."""

    assert local.source_size_multiple is not None
    planned = planned_reference_size(
        binding.source_width,
        binding.source_height,
        case.max_pixels_per_reference,
        local.source_size_multiple,
        local.reference_max_aspect_error,
    )
    originals = [item.record.original_sha256 for item in case.sent_references]
    if len(set(originals)) != len(originals) or binding.source_sha256 in originals:
        raise ValueError("HTTP original references are not distinct")
    for item in case.sent_references:
        record = item.record
        if (record.original_width, record.original_height) != (
            binding.source_width,
            binding.source_height,
        ) or (record.sent_width, record.sent_height) != planned:
            # The synthetic references are same-size derivations of the source, so each
            # one is sent at exactly the planned downscale of the source geometry.
            raise ValueError("HTTP sent reference geometry changed")
        for name, byte_count, digest, width, height in (
            (
                item.original_file,
                record.original_byte_count,
                record.original_sha256,
                record.original_width,
                record.original_height,
            ),
            (
                item.sent_file,
                record.sent_byte_count,
                record.sent_sha256,
                record.sent_width,
                record.sent_height,
            ),
        ):
            data = read_bounded_project_file(
                resolve_project_path(
                    root, directory / name, approved_directories={"runs"}, require_exists=True
                ),
                max_bytes=local.max_image_bytes,
                project_root=root,
                expected_bytes=byte_count,
                expected_sha256=digest,
            )
            validate_encoded_image_header(
                data,
                expected_sha256=digest,
                expected_width=width,
                expected_height=height,
                expected_media_type="image/png",
                max_image_pixels=local.max_image_pixels,
            )


def _reference_cap_probe_png(side: int, *, fill: tuple[int, int, int]) -> bytes:
    """Return a test-owned, uniform square PNG (it carries no content, only geometry)."""

    from PIL import Image

    encoded = io.BytesIO()
    Image.new("RGB", (side, side), fill).save(encoded, format="PNG", optimize=False)
    return encoded.getvalue()


def _require_reference_cap_refusal(
    base_url: str,
    reference_request: EditRequest,
    local: LocalEditorSettings,
    timeout: float,
    *,
    fixture_plan: QualificationFixturePlan,
) -> HttpReferenceCapRefusal:
    """Prove the live listener refuses one reference just above its cap (decision 59).

    The probe's side is the smallest multiple of the route's size multiple whose square
    exceeds the cap, so a listener that resized instead of refusing would be caught.
    """

    cap = local.max_pixels_per_reference
    multiple = local.source_size_multiple
    if cap is None or multiple is None or not reference_request.references:
        raise FluxHttpError("FLUX HTTP reference cap probe has no reference route")
    side = (math.isqrt(cap) // multiple + 1) * multiple
    if side * side > local.max_image_pixels or side * side > local.max_total_reference_pixels:
        raise FluxHttpError("FLUX HTTP reference cap probe exceeds another listener bound")
    data = _reference_cap_probe_png(side, fill=fixture_plan.cap_probe_fill)
    template = reference_request.references[0]
    probe_reference = template.model_copy(
        update={
            "image": _payload(
                "reference-cap-probe-image",
                ImageRole.REFERENCE,
                data,
                ImageSize(width=side, height=side),
            )
        }
    )
    probe = EditRequest.model_validate(
        {
            **reference_request.model_dump(mode="python"),
            "request_id": REFERENCE_CAP_PROBE_ID,
            "references": (probe_reference,),
            "edits": (
                reference_request.edits[0].model_copy(
                    update={"reference_ids": (probe_reference.reference_id,)}
                ),
            ),
            "transport_prompt": None,
        }
    )
    probe = _with_transport_prompt(probe)
    assert probe.native_mask is not None
    with httpx.Client(
        follow_redirects=False, trust_env=False, timeout=bounded_wait(timeout)
    ) as client:
        response = client.post(
            f"{base_url}/edit",
            headers={"X-Editor-Contract-Version": probe.schema_version},
            files=[
                ("metadata", ("request.json", _request_metadata(probe), "application/json")),
                ("source", ("source.bin", probe.source.data, "image/png")),
                ("mask", ("mask.bin", probe.native_mask.image.data, "image/png")),
                ("reference-0", ("reference-0.bin", data, "image/png")),
            ],
        )
    if response.status_code != 422 or len(response.content) > 4_096:
        raise FluxHttpError("reference above the cap was not refused as expected")
    try:
        error = loads_bounded(response.content, max_depth=MAX_STORED_JSON_DEPTH)["error"]
    except (ValueError, KeyError, TypeError) as failure:
        raise FluxHttpError("reference cap refusal response is invalid") from failure
    if (
        not isinstance(error, dict)
        or error.get("code") != REFERENCE_TOO_LARGE_CODE
        or error.get("retryable") is not False
    ):
        raise FluxHttpError("reference cap refusal reason differs")
    # The caller proves admission unchanged by sampling service-info around this probe.
    return HttpReferenceCapRefusal.model_validate(
        {
            "request_id": REFERENCE_CAP_PROBE_ID,
            "status_code": 422,
            "code": REFERENCE_TOO_LARGE_CODE,
            "retryable": False,
            "reference_width": side,
            "reference_height": side,
            "max_pixels_per_reference": cap,
            "admission_unchanged": True,
        }
    )


def _require_wrong_capability_rejection(
    base_url: str, request: EditRequest, timeout: float
) -> None:
    """Prove the actual ASGI parser rejects a foreign capability before admission."""

    assert request.native_mask is not None
    with httpx.Client(
        follow_redirects=False, trust_env=False, timeout=bounded_wait(timeout)
    ) as client:
        response = client.post(
            f"{base_url}/edit",
            headers={"X-Editor-Contract-Version": request.schema_version},
            files=[
                ("metadata", ("request.json", _request_metadata(request), "application/json")),
                ("source", ("source.bin", request.source.data, "image/png")),
                ("mask", ("mask.bin", request.native_mask.image.data, "image/png")),
            ],
        )
    if response.status_code != 422 or len(response.content) > 4_096:
        raise FluxHttpError("wrong capability was not rejected as expected")
    try:
        error = loads_bounded(response.content, max_depth=MAX_STORED_JSON_DEPTH)["error"]
    except (ValueError, KeyError, TypeError) as failure:
        raise FluxHttpError("wrong-capability response is invalid") from failure
    if (
        not isinstance(error, dict)
        or error.get("code") != "capability_mismatch"
        or error.get("retryable") is not False
    ):
        raise FluxHttpError("wrong capability rejection reason differs")


def _stop_owned(
    process: subprocess.Popen[bytes] | WindowsOwnedProcess | LinuxOwnedProcess,
    job: WindowsJob | None,
    timeout: float,
) -> None:
    if sys.platform == "win32":
        if job is None or not isinstance(process, WindowsOwnedProcess):
            raise FluxHttpError("FLUX HTTP Windows child is not atomically Job-owned")
        deadline = time.monotonic() + timeout
        failure: BaseException | None = None
        try:
            job.terminate()
            try:
                process.wait(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
            except subprocess.TimeoutExpired:
                job.terminate()
                process.wait(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
        except BaseException as error:
            failure = error
        finally:
            try:
                process.close()
            except BaseException as error:
                failure = failure or error
        if failure is not None:
            raise FluxHttpError("FLUX HTTP Job cleanup failed") from failure
        return
    if job is not None:
        raise FluxHttpError("FLUX HTTP Linux child has a Windows Job")
    if not isinstance(process, LinuxOwnedProcess):
        raise FluxHttpError("FLUX HTTP Linux child lacks subreaper ownership")
    process.stop(timeout=timeout)


def _owned_tree_gone(pid: int, job: WindowsJob | None) -> bool:
    from .qwen_smoke import _process_rss_bytes

    ids = job.process_ids() if job is not None else linux_process_group_ids(pid)
    return all(_process_rss_bytes(child_pid) is None for child_pid in ids)


def _write_exclusive(path: Path, payload: dict[str, object]) -> None:
    _write_exclusive_bytes(path, json.dumps(payload, sort_keys=True, indent=2).encode() + b"\n")


def _publish_report(path: Path, payload: dict[str, object], *, project_root: Path) -> None:
    """Publish only the owned, hash-verified staging inode after complete teardown."""

    encoded = json.dumps(payload, sort_keys=True, indent=2).encode() + b"\n"
    if not 0 < len(encoded) <= MAX_REPORT_BYTES:
        raise FluxHttpError("FLUX HTTP report exceeds its protocol bound")
    digest = hashlib.sha256(encoded).hexdigest()
    target = require_safe_project_artifact_path(path, project_root=project_root, must_exist=False)
    staging = require_safe_project_artifact_path(
        path.with_name(path.name + ".staging"),
        project_root=project_root,
        must_exist=False,
    )
    if target.exists() or staging.exists():
        raise FluxHttpError("FLUX HTTP report already exists")
    identity: os.stat_result | None = None
    published = False
    verified = False
    try:
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        descriptor = os.open(staging, flags, 0o600)
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(opened, staging.lstat()):
                raise FluxHttpError("FLUX HTTP staging identity changed")
            with os.fdopen(descriptor, "wb", closefd=False) as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(descriptor)
            identity = os.fstat(descriptor)
            if not os.path.samestat(opened, identity) or identity.st_size != len(encoded):
                raise FluxHttpError("FLUX HTTP staging write changed")
        finally:
            os.close(descriptor)
        _require_owned_artifact(staging, identity, project_root=project_root)
        read_bounded_project_file(
            staging,
            max_bytes=MAX_REPORT_BYTES,
            project_root=project_root,
            expected_bytes=len(encoded),
            expected_sha256=digest,
        )
        if target.exists():
            raise FluxHttpError("FLUX HTTP report appeared before publication")
        _require_owned_artifact(staging, identity, project_root=project_root)
        os.replace(staging, target)
        published = True
        _require_owned_artifact(target, identity, project_root=project_root)
        read_bounded_project_file(
            target,
            max_bytes=MAX_REPORT_BYTES,
            project_root=project_root,
            expected_bytes=len(encoded),
            expected_sha256=digest,
        )
        verified = True
    finally:
        if identity is not None:
            _unlink_if_owned(staging, identity, project_root=project_root)
            if published and not verified:
                _unlink_if_owned(target, identity, project_root=project_root)


def _require_owned_artifact(path: Path, identity: os.stat_result, *, project_root: Path) -> None:
    safe = require_safe_project_artifact_path(path, project_root=project_root, must_exist=True)
    if not os.path.samestat(identity, safe.lstat()):
        raise FluxHttpError("FLUX HTTP staging or publication identity changed")


def _unlink_if_owned(path: Path, identity: os.stat_result, *, project_root: Path) -> None:
    with suppress(OSError, ValueError):
        safe = require_safe_project_artifact_path(path, project_root=project_root, must_exist=True)
        if os.path.samestat(identity, safe.lstat()):
            safe.unlink()


def _write_exclusive_bytes(path: Path, data: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def main() -> int:
    """Child entrypoint: enforce Linux parent-death before starting the server."""

    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--serve-child", action="store_true")
    parser.add_argument("--parent-pid", type=int, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--service-id", required=True)
    args = parser.parse_args()
    if not args.serve_child:
        return 2
    if (refused := child_origin_refusal()) is not None:
        return refused
    if sys.platform == "linux":
        establish_linux_parent_death(args.parent_pid)
    elif sys.platform != "win32" or args.parent_pid < 1:
        return 2
    from .config import load_runtime_settings
    from .managed_service_server import serve_editor_service

    resolved = load_runtime_settings(args.config, args.project_root)
    serve_editor_service(resolved, service_id=args.service_id, http_qualification_child=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Create-only synthetic Gemini reference-influence qualification (decision 106).

The matrix is one baseline call with four ordered references plus one intervention call
per claimed slot. An intervention replaces only that slot's reference and holds the source,
the instruction and every other reference fixed, so each slot's influence is attributable
on its own. Joint palette switching is never used as evidence.

Threat model: a stateless provider with no knowledge of the fixture. Each run derives which
vetted colour every slot carries (at baseline and at intervention) from a fresh nonce, so a
fixture-blind provider can only produce the expected answer by depending on each slot's
uploaded reference content. The guarantee is that per-slot dependence, not pixel decoding:
the eight swatch PNG encodings are public and nonce-independent, so a fixture-aware table
keyed on each reference's bytes is equivalent to decoding a solid swatch and also passes.
The evidence does not defeat such a table. The proof is two-state per slot: it shows
dependence of that slot's quadrant on that slot's reference, consistent with following its
colour. It is not a general reference-quality claim.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import math
import os
import shutil
import stat
import sys
import uuid
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager, suppress
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal, Self, cast

import PIL
from google import genai
from PIL import Image, ImageDraw, features
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from image_correction.auto_reference_access import explicit_bytes
from image_correction.call_limits import ledger_ceiling
from image_correction.config import (
    ResolvedRuntimeSettings,
    SqliteRuntimeIdentity,
    load_runtime_settings,
)
from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    CanvasMode,
    CanvasRequest,
    EditBinding,
    EditorCapabilities,
    EditorReferenceBinding,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    PreservationBinding,
    PreservationMode,
    ReferenceSupport,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.gemini_call_ledger import (
    GEMINI_CALL_LIMIT_STORAGE_BOUND,
    GeminiCallLedger,
    GeminiCallRole,
)
from image_correction.gemini_client_pin import pinned_gemini_client_from_options
from image_correction.gemini_editor import (
    GEMINI_BACKEND_ID,
    GEMINI_RUNTIME_REVISION,
    GeminiEditorAdapter,
    GeminiEditorPreflight,
    gemini_adapter_settings_from_runtime,
    gemini_editor_capabilities_from_settings,
)
from image_correction.gemini_models import (
    GEMINI_REVIEWED_MODELS,
    GeminiModelKind,
    require_reviewed_evidence_identity,
)
from image_correction.gemini_smoke import (
    _ACTIVE_CASE,
    _canonical_sha256,
    _reject_constant,
    _request_sha256,
    _TrackingClientFactory,
    _unique_object,
    _write_new_bytes,
    _write_new_json,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.paths import resolve_project_path, resolve_project_root
from image_correction.qualification_settings import qualification_from_runtime
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from image_correction.references import ReferenceRole
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.safe_artifact_io import read_at_most
from image_correction.secrets import SecretLoader
from image_correction.sqlite_driver import (
    SqliteDriver,
    SqliteSetupError,
)
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

# Artifact-bound synthetic fixture and metric revision, not deployment defaults.
FIXTURE_REVISION: Literal["gemini-reference-slot-interventions-v4"] = (
    "gemini-reference-slot-interventions-v4"
)
METRIC_REVISION: Literal["rgb-palette-fraction-v4"] = "rgb-palette-fraction-v4"
REPORT_NAME = "gemini-reference-influence.json"
type MatrixCase = Literal["baseline", "slot-1", "slot-2", "slot-3", "slot-4"]
type CallCase = Literal["baseline", "slot-1", "slot-2", "slot-3", "slot-4", "diagnostic-1"]
CASE_IDS: tuple[MatrixCase, ...] = ("baseline", "slot-1", "slot-2", "slot-3", "slot-4")
# Artifact-bound: the claimed ordered slots, one quadrant each, and the reserve diagnostic.
SLOT_COUNT = 4
DIAGNOSTIC_LIMIT = 1
_POSITIONS = ("top-left", "top-right", "bottom-left", "bottom-right")
Rgb = tuple[int, int, int]
# Artifact-bound vetted palette: the eight corners of the RGB cube at levels 25 and 230.
# Every pair is at least 205 units apart and the gray source is 102.5 units from each
# channel of every corner, so no tolerance below half the minimum separation can confuse them.
_LEVELS = (25, 230)
VETTED_PALETTE: tuple[Rgb, ...] = tuple(
    (r, g, b) for r in _LEVELS for g in _LEVELS for b in _LEVELS
)
_GRAY = (128, 128, 128)
_SIZE = 256
# Artifact-bound fixture distances. Half the smallest gray/palette or palette/palette
# separation keeps gray and every wrong-slot colour outside every matching ball.
_MIN_COLOR_SEPARATION = min(
    math.sqrt(sum((a[c] - b[c]) ** 2 for c in range(3)) / 3) / 255
    for i, a in enumerate((*VETTED_PALETTE, _GRAY))
    for b in (*VETTED_PALETTE, _GRAY)[i + 1 :]
)
MAX_COLOR_DISTANCE = _MIN_COLOR_SEPARATION / 2
# Safety-bound accounting namespace: cannot follow a CLI or profile ledger switch.
_BINDING_DIRECTORY = ".tmp/gemini-reference-evidence-v2"
# Safety-bound separate, non-renewable experiment accounting; never resets D2 witnesses.
_EXPERIMENT_DIRECTORY = ".tmp/gemini-reference-diagonal-two-v1"
# Artifact-bound pre-registration: two calls, second reference controls bottom-right.
EXPERIMENT_CASE_IDS: tuple[MatrixCase, ...] = ("baseline", "slot-2")
EXPERIMENT_FIXTURE_REVISION = "gemini-reference-diagonal-two-v1"
EXPERIMENT_METRIC_REVISION = "rgb-diagonal-gray-fraction-v1"
EXPERIMENT_SCHEMA_VERSION = "6"
_DIAGONAL_QUADRANTS = (0, 3)
_SHA256 = r"^[0-9a-f]{64}$"
_NONCE = r"^[0-9a-f]{32}$"
# Safety-bound bounded parser limits; no arbitrary filesystem name from a report.
_MAX_REPORT_BYTES = 1_048_576
# Safety-bound parser limit: the lock owner record is one small JSON object written by
# `_invocation_lock`. At most this many bytes plus one are ever read; a longer record is
# refused as oversized and is never treated as naming a live owner.
_LOCK_RECORD_LIMIT = 256
# Artifact-bound host-check fixture (`--host-check`): a fixed nonce, case, noise amplitude,
# JPEG quality and metric distance (the documented CLI default) so that two hosts can
# compare PNG regeneration and JPEG decoding byte for byte before any provider call.
HOST_CHECK_REVISION: Literal["gemini-reference-host-check-v1"] = "gemini-reference-host-check-v1"
_HOST_CHECK_NONCE = "00000000000000000000000000000000"
_HOST_CHECK_CASE: Literal["slot-1"] = "slot-1"
_HOST_CHECK_NOISE = 48
_HOST_CHECK_JPEG_QUALITY = 75
_HOST_CHECK_DISTANCE = 0.08


# Exact project-import closure of this entry point, independently tested.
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
    "csv_glossary.py",
    "reference_generation.py",
    "reference_dispatch.py",
    "__init__.py",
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
    "candidate_coordinator.py",
    "cli.py",
    "external_embedding_probe.py",
    "commit_identity.py",
    "composite_transport.py",
    "concurrency.py",
    "config.py",
    "contracts.py",
    "correction_api.py",
    "correction_composition.py",
    "correction_gate.py",
    "correction_jobs.py",
    "job_queue.py",
    "correction_jobs_api.py",
    "correction_licence.py",
    "correction_pipeline.py",
    "keep_unchanged.py",
    "correction_production.py",
    "correction_review_operator.py",
    "correction_runtime.py",
    "deterministic_composite.py",
    "edit_compiler.py",
    "editor_artifacts.py",
    "editor_client.py",
    "editor_concurrency_smoke.py",
    "editor_contracts.py",
    "editor_model_packages.py",
    "editor_package_identity.py",
    "editor_process.py",
    "editor_progress.py",
    "editor_safetensors.py",
    "editor_service.py",
    "editor_smoke.py",
    "editor_worker.py",
    "editor_failure.py",
    "editor_worker_protocol.py",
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
    "evaluation_replay.py",
    "external_openai_services.py",
    "flux2_artifacts.py",
    "flux2_editor.py",
    "flux2_private_http.py",
    "flux2_service_concurrency_smoke.py",
    "flux2_smoke.py",
    "flux_correction_prompt.py",
    "prompt_contract.py",
    "prompt_budget.py",
    "flux_prompt_contract.py",
    "flux_prompt_preflight.py",
    "flux_prompt_tokens.py",
    "flux_reference_prompt.py",
    "gemini_call_ledger.py",
    "gemini_client_pin.py",
    "gemini_correction_route.py",
    "gemini_editor.py",
    "gemini_flash_lite_planner.py",
    "gemini_models.py",
    "gemini_reference_smoke.py",
    "gemini_requirement_provider.py",
    "gemini_smoke.py",
    "generation_registry.py",
    "generation_verifier_route.py",
    "global_edits.py",
    "global_structure_metrics.py",
    "gpu_lease.py",
    "gpu_ledger.py",
    "host_service_set.py",
    "local_filesystem.py",
    "os_file_locks.py",
    "image_headers.py",
    "image_transfer.py",
    "call_limits.py",
    "language_tag.py",
    "licence_provenance.py",
    "method_registry.py",
    "images_edit_endpoint.py",
    "images_edit_served_evidence.py",
    "immutables.py",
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
    "linux_process_ownership.py",
    "llama_build.py",
    "local_editor.py",
    "managed_embeddings.py",
    "managed_service_server.py",
    "masking.py",
    "model_artifacts.py",
    "model_memory_pass.py",
    "model_memory_stage.py",
    "object_fit.py",
    "observation_audit.py",
    "observation_verify.py",
    "openai_embeddings.py",
    "openai_images_correction_route.py",
    "openai_images_editor.py",
    "openai_transport_safety.py",
    "orchestration.py",
    "outbound_tls.py",
    "paths.py",
    "placement_authority.py",
    "placement_verification.py",
    "planner_attribution.py",
    "planner_failure_capture.py",
    "planner_schema_diagnostics.py",
    "planner_wire_schema.py",
    "private_flux_evaluation.py",
    "process_memory.py",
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
    "qwen21_acquisition.py",
    "qwen21_artifacts.py",
    "qwen21_capacity_one.py",
    "qwen21_component_mapping.py",
    "qwen21_editor.py",
    "qwen21_qualification.py",
    "prompt_enhancement.py",
    "qwen_client.py",
    "qwen_embedding_artifacts.py",
    "qwen_embedding_backend.py",
    "qwen_prompt_contract.py",
    "qwen_prompt_tokens.py",
    "qwen_condition_size.py",
    "qwen_condition_diagnostic.py",
    "qwen_requirement_provider.py",
    "qwen_process_custody.py",
    "qwen_service.py",
    "qwen_smoke.py",
    "r1_cli_manifests.py",
    "reference_bundles.py",
    "reference_downscale.py",
    "reference_pipeline.py",
    "reference_prompt_compiler.py",
    "image_vector_cache.py",
    "reference_representatives.py",
    "reference_retrieval.py",
    "references.py",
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
    "resources.py",
    "result_gate.py",
    "reviewed_authorizations.py",
    "reviewed_ledger.py",
    "reviewed_placement.py",
    "reviewed_plan_lineage.py",
    "rights_classes.py",
    "route_a_credential_shape.py",
    "route_a_evidence.py",
    "route_a_reply_failure.py",
    "runtime_pins.py",
    "safe_artifact_io.py",
    "wait_limits.py",
    "word_boundaries.py",
    "sam3_adapter.py",
    "sam3_artifacts.py",
    "sam3_client.py",
    "sam3_contracts.py",
    "sam3_process.py",
    "sam3_process_ownership.py",
    "sam3_service.py",
    "sam3_smoke.py",
    "sam3_worker.py",
    "sam3_worker_protocol.py",
    "secrets.py",
    "owned_service_events.py",
    "windows_acl_adapter.py",
    "service_boundary.py",
    "service_contracts.py",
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
    "vlm_backend.py",
    "vlm_gateway.py",
    "vlm_identity.py",
    "vlm_prompts.py",
    "vlm_runtime.py",
    "vlm_selection.py",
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


class GeminiReferenceError(RuntimeError):
    """Redacted reference qualification failure."""


def _fresh_nonce() -> str:
    """Draw the per-run nonce; tests replace this single seam with a fixed value."""

    return os.urandom(16).hex()


def derive_palette(nonce: str) -> tuple[tuple[Rgb, ...], tuple[Rgb, ...]]:
    """Assign vetted colours to slots from the nonce: baseline colours, then interventions.

    Without the nonce the entire ordered four-colour baseline is a one-in-1680 guess (8P4;
    a single quadrant's baseline colour alone is one in eight, and every slot must pass), so
    a fixture-blind provider has to depend on each uploaded reference's
    content to answer (a fixture-aware byte table over the eight public swatch encodings
    is equivalent to decoding and is outside the threat model).
    """

    if (
        not isinstance(nonce, str)
        or len(nonce) != 32
        or any(c not in "0123456789abcdef" for c in nonce)
    ):
        raise ValueError("reference nonce is invalid")
    order = sorted(
        range(len(VETTED_PALETTE)),
        key=lambda i: hashlib.sha256(f"{FIXTURE_REVISION}:{nonce}:{i}".encode("ascii")).digest(),
    )
    colours = [VETTED_PALETTE[i] for i in order]
    return tuple(colours[:SLOT_COUNT]), tuple(colours[SLOT_COUNT:])


def _request_id(case_id: str, nonce: str, experiment: Literal["diagonal-two"] | None = None) -> str:
    prefix = "gemini-reference-diagonal-two" if experiment else "gemini-reference"
    return f"{prefix}-{case_id}-{nonce}"


def _logical_sha256(request_id: str) -> str:
    # Equals the ledger's stored logical-call digest, so the nonce is bound into the row.
    return hashlib.sha256(request_id.encode("utf-8")).hexdigest()


def _witness_payload(
    instance_id: str,
    nonce: str,
    request_sha256: str,
    logical_call_sha256: str,
    sequence_number: int,
) -> dict[str, str | int]:
    # The ledger facts a call must show immediately before dispatch.
    return {
        "instance_id": instance_id,
        "nonce": nonce,
        "request_sha256": request_sha256,
        "logical_call_sha256": logical_call_sha256,
        "sequence_number": sequence_number,
        "state": "dispatch_started",
        "attempt_count": 1,
    }


def _normalize_wire_path(value: str) -> str:
    """Canonical project-relative POSIX spelling; refuse absolute, drive and traversal forms."""

    if not isinstance(value, str) or not value or len(value) > 512 or "\x00" in value:
        raise ValueError("wire path is invalid")
    windows = PureWindowsPath(value)
    if value.startswith(("/", "\\")) or windows.anchor or windows.drive:
        raise ValueError("wire path must be project-relative")
    parts = PurePosixPath(value.replace("\\", "/")).parts
    if not parts or any(part == ".." or ":" in part for part in parts):
        raise ValueError("wire path cannot traverse or name a drive")
    return "/".join(parts)


class _StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class ImageCodecIdentity(_StrictModel):
    """Image-library build identities that PNG regeneration and JPEG decoding depend on.

    Recorded provenance, not a gate: the loader requires byte-equal regenerated inputs and
    exactly equal recomputed metrics, and names a differing identity when either fails.
    """

    pillow: str = Field(min_length=1, max_length=64)
    zlib: str | None = Field(max_length=64)
    zlib_ng: str | None = Field(max_length=64)
    jpeg: str | None = Field(max_length=64)
    libjpeg_turbo: str | None = Field(max_length=64)


def _image_codec_identity() -> ImageCodecIdentity:
    def version(name: str) -> str | None:
        try:
            return features.version(name)
        except ValueError:  # this Pillow build does not know the feature name
            return None

    return ImageCodecIdentity(
        pillow=PIL.__version__,
        zlib=version("zlib"),
        zlib_ng=version("zlib_ng"),
        jpeg=version("jpg"),
        libjpeg_turbo=version("libjpeg_turbo"),
    )


def _codec_drift_note(recorded: ImageCodecIdentity) -> str:
    """Name an image-library difference in a loader refusal; empty when identical."""

    try:
        local = _image_codec_identity()
    except Exception:  # never replace or retype the precise refusal this note decorates
        return " (this host's image codec identity is unavailable; compare --host-check output)"
    if local == recorded:
        return ""
    return (
        f" (image codec identity differs: report {recorded.model_dump_json()}, "
        f"this host {local.model_dump_json()}; compare the --host-check output of both hosts)"
    )


class GeminiReferenceOptions(_StrictModel):
    """Required, recorded run-plan choices; no inference or acceptance defaults."""

    experiment: Literal["diagonal-two"] | None
    max_calls: StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    allow_cloud: StrictBool
    output_directory: str = Field(min_length=1, max_length=512)
    color_distance: StrictFloat = Field(gt=0.0, le=MAX_COLOR_DISTANCE)
    minimum_fraction: StrictFloat = Field(gt=0.0, le=1.0)
    minimum_ab_margin: StrictFloat = Field(gt=0.0, le=1.0)
    diagnostic_only: StrictBool
    diagnostics: tuple[tuple[Literal["baseline", "slot-1", "slot-2", "slot-3", "slot-4"], str], ...]

    @model_validator(mode="after")
    def validate_diagnostics(self) -> Self:
        if self.experiment is not None:
            if self.max_calls > len(EXPERIMENT_CASE_IDS):
                raise ValueError("diagonal-two experiment call cap must be 1..2")
            if self.diagnostics or self.diagnostic_only:
                raise ValueError("diagonal-two experiment forbids diagnostics")
            return self
        # The matrix always precedes a diagnostic on the same ledger, so both modes
        # must fit the five matrix calls plus the diagnostics inside the call cap.
        if (
            len(self.diagnostics) > DIAGNOSTIC_LIMIT
            or len(CASE_IDS) + len(self.diagnostics) > self.max_calls
        ):
            raise ValueError("reference matrix and diagnostics exceed the call cap")
        if self.diagnostic_only and not self.diagnostics:
            raise ValueError("diagnostic-only mode requires a reason-labelled diagnostic")
        if any(not reason.strip() or len(reason) > 512 for _, reason in self.diagnostics):
            raise ValueError("every diagnostic requires a bounded recorded reason")
        return self


def load_reference_run_plan(project_root: str | Path, value: str | Path) -> GeminiReferenceOptions:
    """Read one bounded project-local plan; missing/duplicate/invalid choices refuse."""

    root = resolve_project_root(project_root)
    path = resolve_project_path(root, value, approved_directories={"configs"}, require_exists=True)
    with path.open("rb") as stream:
        raw = read_at_most(stream, _MAX_REPORT_BYTES + 1)
    if len(raw) > _MAX_REPORT_BYTES:
        raise GeminiReferenceError("reference run plan exceeds the artifact parser bound")
    return GeminiReferenceOptions.model_validate(
        loads_bounded(
            raw,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    )


def _require_options_policy(
    resolved: ResolvedRuntimeSettings, options: GeminiReferenceOptions
) -> None:
    """A report cannot choose acceptance criteria below the authoritative profile's floors."""

    policy = qualification_from_runtime(resolved).fixture_plan
    if (
        options.minimum_fraction <= policy.minimum_fraction_floor
        or options.minimum_ab_margin < policy.minimum_ab_margin_floor
    ):
        raise GeminiReferenceError("reference acceptance choices are below the configured floors")


def _slot_of(case: str) -> int | None:
    return int(case.removeprefix("slot-")) if case.startswith("slot-") else None


class ReferenceCall(_StrictModel):
    case_id: Literal["baseline", "slot-1", "slot-2", "slot-3", "slot-4", "diagnostic-1"]
    matrix_case: Literal["baseline", "slot-1", "slot-2", "slot-3", "slot-4"]
    # 1-based ordered slot whose reference alone differs from the baseline, else None.
    changed_slot: StrictInt | None = Field(default=None, ge=1, le=SLOT_COUNT)
    diagnostic_reason: str | None = Field(default=None, max_length=512)
    request_sha256: str = Field(pattern=_SHA256)
    instruction_sha256: str = Field(pattern=_SHA256)
    source_sha256: str = Field(pattern=_SHA256)
    ordered_reference_sha256: tuple[str, ...] = Field(min_length=SLOT_COUNT, max_length=SLOT_COUNT)
    result_status: Literal[
        "completed", "unsupported", "failed", "cancelled", "timed_out", "provider_blocked"
    ]
    candidate_sha256: str | None = Field(default=None, pattern=_SHA256)
    candidate_bytes: StrictInt | None = Field(default=None, ge=1)
    clients_closed: StrictBool
    # Per quadrant: fraction showing the colour this call's references ask for, and the
    # fraction showing the colour of the opposite state of the same slot.
    expected_fractions: tuple[StrictFloat, ...] | None = None
    counterfactual_fractions: tuple[StrictFloat, ...] | None = None
    # The exact ledger reservation this call consumed (digest of its nonce-bearing request
    # identifier, 1-based sequence, final state and outbound attempt count).
    logical_call_sha256: str = Field(pattern=_SHA256)
    sequence_number: StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    ledger_state: Literal[
        "reserved",
        "dispatch_started",
        "retryable",
        "completed",
        "failed",
        "timed_out",
        "cancelled",
    ]
    attempt_count: StrictInt = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_call(self) -> Self:
        diagnostic = self.case_id.startswith("diagnostic-")
        if diagnostic != (self.diagnostic_reason is not None):
            raise ValueError("diagnostic reason does not match its case")
        if not diagnostic and self.case_id != self.matrix_case:
            raise ValueError("matrix case identity changed")
        if self.changed_slot != _slot_of(self.matrix_case):
            raise ValueError("changed slot identity changed")
        if any(
            len(item) != 64 or any(c not in "0123456789abcdef" for c in item)
            for item in self.ordered_reference_sha256
        ):
            raise ValueError("reference digest is invalid")
        completed = self.result_status == "completed"
        if (self.candidate_sha256 is None) != (self.candidate_bytes is None):
            raise ValueError("raw candidate identity is incomplete")
        if completed and self.candidate_sha256 is None:
            raise ValueError("completed reference call lacks its raw candidate")
        if completed and (self.ledger_state != "completed" or self.attempt_count != 1):
            raise ValueError("completed reference call is not settled in the ledger")
        if any(
            (value is not None) != completed
            for value in (self.expected_fractions, self.counterfactual_fractions)
        ):
            raise ValueError("reference candidate evidence is incomplete")
        for fractions in (self.expected_fractions, self.counterfactual_fractions):
            if fractions is not None and (
                len(fractions) != SLOT_COUNT or any(not 0.0 <= value <= 1.0 for value in fractions)
            ):
                raise ValueError("reference fractions are invalid")
        return self


class SlotComparison(_StrictModel):
    """One slot's attributable counterfactual, derived only from the bound calls."""

    slot: StrictInt = Field(ge=1, le=SLOT_COUNT)
    # Intervention call: share of the slot's quadrant showing the new reference colour.
    changed_region_expected: StrictFloat = Field(ge=0.0, le=1.0)
    # Intervention call: share of that quadrant still showing the baseline colour.
    changed_region_counterfactual: StrictFloat = Field(ge=0.0, le=1.0)
    # Baseline call: share of the same quadrant showing the baseline colour.
    baseline_region_expected: StrictFloat = Field(ge=0.0, le=1.0)
    # Intervention call, every other quadrant: smallest baseline-colour share and the
    # smallest baseline-minus-counterfactual margin. The unchanged slots must stay put.
    other_regions_min_expected: StrictFloat = Field(ge=0.0, le=1.0)
    other_regions_min_margin: StrictFloat = Field(ge=-1.0, le=1.0)
    passed: StrictBool


class DiagonalReferenceCall(ReferenceCall):
    """Two uploaded references; fractions still cover all four quadrants."""

    ordered_reference_sha256: tuple[str, ...] = Field(min_length=2, max_length=2)


class GeminiReferenceExperimentReport(_StrictModel):
    """Diagnostic evidence only; a pass cannot authorize any route references."""

    schema_version: Literal["6"]
    test: Literal["gemini_reference_diagonal_two_experiment"]
    fixture_revision: Literal["gemini-reference-diagonal-two-v1"]
    metric_revision: Literal["rgb-diagonal-gray-fraction-v1"]
    qualifies_route: Literal[False]
    exercised_reference_count: Literal[0]
    evidence_type: Literal["cloud_live", "mock_contract"]
    provider_id: Literal["gemini"]
    backend_id: Literal["gemini-interactions"]
    # The model the run used: a reviewed image row (checked in validate_report), never one id.
    model_id: StrictStr
    model_revision: StrictStr
    runtime_revision: Literal["google-genai-2.23.0"]
    sdk_version: Literal["2.23.0"]
    sqlite_identity: SqliteRuntimeIdentity
    image_codecs: ImageCodecIdentity
    implementation_sha256: str = Field(pattern=_SHA256)
    config_sha256: str = Field(pattern=_SHA256)
    request_manifest_sha256: str = Field(pattern=_SHA256)
    options: GeminiReferenceOptions
    nonce: str = Field(pattern=_NONCE)
    # Retain the complete nonce-derived palette; only its first two slots are uploaded.
    palette_baseline: tuple[tuple[StrictInt, StrictInt, StrictInt], ...] = Field(
        min_length=SLOT_COUNT, max_length=SLOT_COUNT
    )
    palette_intervention: tuple[tuple[StrictInt, StrictInt, StrictInt], ...] = Field(
        min_length=SLOT_COUNT, max_length=SLOT_COUNT
    )
    calls: tuple[DiagonalReferenceCall, ...] = Field(min_length=1, max_length=2)
    witness_sha256: tuple[str, ...] = Field(min_length=1, max_length=2)
    slot_comparisons: tuple[SlotComparison, ...] = Field(max_length=1)
    ledger_path: str = Field(min_length=1, max_length=512)
    ledger_instance_id: str = Field(pattern=_NONCE)
    mask_transport: Literal[MaskTransport.NONE]
    ledger_used_before: StrictInt = Field(ge=0, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    ledger_used_after: StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    retries: Literal[0]
    raw_candidate_retained: Literal[True]
    client_postprocessing: Literal["none"]
    visual_review: Literal["not_run"]
    passed: StrictBool

    @field_validator("ledger_path")
    @classmethod
    def normalize_ledger_path(cls, value: str) -> str:
        return _normalize_wire_path(value)

    @model_validator(mode="after")
    def validate_report(self) -> Self:
        require_reviewed_evidence_identity(
            self.model_id,
            self.model_revision,
            None,
            kind=GeminiModelKind.IMAGE,
            what="Gemini reference experiment report",
        )
        if self.options.experiment != "diagonal-two" or not self.options.allow_cloud:
            raise ValueError("experiment report requires explicit diagonal-two allowance")
        if tuple(call.case_id for call in self.calls) != EXPERIMENT_CASE_IDS[: len(self.calls)]:
            raise ValueError("experiment case order changed")
        if (
            self.ledger_used_after != self.ledger_used_before + len(self.calls)
            or len(self.calls) > self.options.max_calls
        ):
            raise ValueError("experiment exceeds its durable call cap")
        if self.request_manifest_sha256 != _manifest_hash(self.calls):
            raise ValueError("experiment request manifest changed")
        if (self.palette_baseline, self.palette_intervention) != derive_palette(self.nonce):
            raise ValueError("experiment palette does not derive from its nonce")
        for index, call in enumerate(self.calls):
            if call.sequence_number != self.ledger_used_before + index + 1 or (
                call.logical_call_sha256
                != _logical_sha256(_request_id(call.case_id, self.nonce, self.options.experiment))
            ):
                raise ValueError("experiment call ledger identity changed")
        if self.witness_sha256 != tuple(
            _witness_digest(self.ledger_instance_id, self.nonce, call) for call in self.calls
        ):
            raise ValueError("experiment witness digests changed")
        if _attribution_broken(self.calls):
            raise ValueError("experiment changed more than its second reference")
        if self.slot_comparisons != _slot_comparisons(self.calls, self.options):
            raise ValueError("experiment comparisons changed")
        if len(self.calls) > 1 and not _baseline_passes(self.calls[0], self.options):
            raise ValueError("experiment continued after a failed baseline")
        if self.passed != _experiment_passes(self.calls, self.options):
            raise ValueError("experiment outcome is inconsistent")
        return self


class GeminiReferenceReport(_StrictModel):
    # Schema 5 adds `image_codecs`; the fixture and metric revisions are unchanged.
    schema_version: Literal["5"]
    evidence_type: Literal["cloud_live", "mock_contract"]
    test: Literal["gemini_reference_influence"]
    fixture_revision: Literal["gemini-reference-slot-interventions-v4"]
    metric_revision: Literal["rgb-palette-fraction-v4"]
    provider_id: Literal["gemini"]
    backend_id: Literal["gemini-interactions"]
    # The model the run used: a reviewed image row (checked in validate_report), never one id.
    model_id: StrictStr
    model_revision: StrictStr
    runtime_revision: Literal["google-genai-2.23.0"]
    sdk_version: Literal["2.23.0"]
    sqlite_identity: SqliteRuntimeIdentity
    image_codecs: ImageCodecIdentity
    implementation_sha256: str = Field(pattern=_SHA256)
    config_sha256: str = Field(pattern=_SHA256)
    request_manifest_sha256: str = Field(pattern=_SHA256)
    options: GeminiReferenceOptions
    # Per-run nonce and the palette derived from it. The loader re-derives and compares.
    nonce: str = Field(pattern=_NONCE)
    palette_baseline: tuple[tuple[StrictInt, StrictInt, StrictInt], ...] = Field(
        min_length=SLOT_COUNT, max_length=SLOT_COUNT
    )
    palette_intervention: tuple[tuple[StrictInt, StrictInt, StrictInt], ...] = Field(
        min_length=SLOT_COUNT, max_length=SLOT_COUNT
    )
    calls: tuple[ReferenceCall, ...] = Field(min_length=1, max_length=6)
    # One digest per call of its durable witness, in ledger reservation order.
    witness_sha256: tuple[str, ...] = Field(min_length=1, max_length=6)
    slot_comparisons: tuple[SlotComparison, ...] = Field(max_length=SLOT_COUNT)
    ledger_path: str = Field(min_length=1, max_length=512)
    ledger_instance_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    mask_transport: Literal[MaskTransport.NONE]
    ledger_used_before: StrictInt = Field(ge=0, le=len(CASE_IDS))
    ledger_used_after: StrictInt = Field(ge=1, le=6)
    retries: Literal[0]
    raw_candidate_retained: Literal[True]
    client_postprocessing: Literal["none"]
    visual_review: Literal["not_run"]
    exercised_reference_count: Literal[0, 4]
    passed: StrictBool

    @field_validator("ledger_path")
    @classmethod
    def normalize_ledger_path(cls, value: str) -> str:
        # Windows and POSIX spellings of one project-relative path are equivalent on the wire.
        return _normalize_wire_path(value)

    @model_validator(mode="after")
    def validate_report(self) -> Self:
        require_reviewed_evidence_identity(
            self.model_id,
            self.model_revision,
            None,
            kind=GeminiModelKind.IMAGE,
            what="Gemini reference report",
        )
        if self.options.experiment is not None:
            raise ValueError("an experiment never qualifies a route")
        if not self.options.allow_cloud:
            raise ValueError("reference report lacks explicit cloud allowance")
        diagnostic_ids = tuple(f"diagnostic-{i + 1}" for i in range(len(self.options.diagnostics)))
        if self.options.diagnostic_only:
            if self.ledger_used_before != len(CASE_IDS):
                raise ValueError("diagnostics require the completed five-call matrix ledger")
            expected_ids: tuple[str, ...] = diagnostic_ids
        else:
            if self.ledger_used_before != 0:
                raise ValueError("reference matrix must start with a fresh reference role")
            expected_ids = (*CASE_IDS, *diagnostic_ids)
        if tuple(call.case_id for call in self.calls) != expected_ids[: len(self.calls)]:
            raise ValueError("reference matrix order changed")
        if (
            self.ledger_used_after != self.ledger_used_before + len(self.calls)
            or self.ledger_used_after > self.options.max_calls
        ):
            raise ValueError("reference ledger count is inconsistent")
        diagnostics = self.calls if self.options.diagnostic_only else self.calls[len(CASE_IDS) :]
        for index, call in enumerate(diagnostics):
            if (call.matrix_case, call.diagnostic_reason) != self.options.diagnostics[index]:
                raise ValueError("diagnostic identity changed")
        if self.request_manifest_sha256 != _manifest_hash(self.calls):
            raise ValueError("reference request manifest changed")
        if (self.palette_baseline, self.palette_intervention) != derive_palette(self.nonce):
            raise ValueError("reference palette does not derive from its nonce")
        for index, call in enumerate(self.calls):
            if call.sequence_number != self.ledger_used_before + index + 1 or (
                call.logical_call_sha256 != _logical_sha256(_request_id(call.case_id, self.nonce))
            ):
                raise ValueError("reference call ledger identity changed")
        if self.witness_sha256 != tuple(
            _witness_digest(self.ledger_instance_id, self.nonce, call) for call in self.calls
        ):
            raise ValueError("reference witness digests changed")
        matrix = _matrix_calls(self.calls)
        if _attribution_broken(matrix):
            raise ValueError("an intervention changed more than its own reference slot")
        if self.slot_comparisons != _slot_comparisons(matrix, self.options):
            raise ValueError("per-slot comparisons are inconsistent with the calls")
        exercised = (
            0 if self.options.diagnostic_only else _exercised_count(self.calls, self.options)
        )
        passed = (
            all(call.result_status == "completed" and call.clients_closed for call in self.calls)
            if self.options.diagnostic_only
            else exercised > 0
        )
        if self.exercised_reference_count != exercised or self.passed != passed:
            raise ValueError("reference influence outcome is inconsistent")
        return self


def _matrix_calls(calls: Sequence[ReferenceCall]) -> tuple[ReferenceCall, ...]:
    return tuple(call for call in calls if not call.case_id.startswith("diagnostic-"))


def _usable(call: ReferenceCall) -> bool:
    return (
        call.result_status == "completed"
        and call.clients_closed
        and call.expected_fractions is not None
        and call.counterfactual_fractions is not None
    )


def _attribution_broken(matrix: Sequence[ReferenceCall]) -> bool:
    """True unless each intervention differs from the baseline in its own reference only."""

    if not matrix:
        return False
    baseline = matrix[0]
    for call in matrix[1:]:
        changed = [
            index
            for index, (base, other) in enumerate(
                zip(baseline.ordered_reference_sha256, call.ordered_reference_sha256, strict=True)
            )
            if base != other
        ]
        if (
            call.source_sha256 != baseline.source_sha256
            or call.instruction_sha256 != baseline.instruction_sha256
            or changed != [(call.changed_slot or 0) - 1]
        ):
            return True
    return False


def _baseline_passes(call: ReferenceCall, options: GeminiReferenceOptions) -> bool:
    expected, counter = call.expected_fractions, call.counterfactual_fractions
    return (
        call.case_id == "baseline"
        and _usable(call)
        and expected is not None
        and counter is not None
        and min(expected) >= options.minimum_fraction
        and all(e - c >= options.minimum_ab_margin for e, c in zip(expected, counter, strict=True))
    )


def _slot_comparisons(
    matrix: Sequence[ReferenceCall], options: GeminiReferenceOptions
) -> tuple[SlotComparison, ...]:
    """Compare each completed intervention with the baseline, one slot at a time.

    A slot passes only if its own quadrant follows the new reference, loses the baseline
    colour relative to the baseline call, and every other quadrant keeps the baseline
    colour. Reading any other reference to infer this slot's colour cannot satisfy all three.
    """

    if not matrix or matrix[0].case_id != "baseline" or not _usable(matrix[0]):
        return ()
    base_expected = matrix[0].expected_fractions
    assert base_expected is not None
    comparisons = []
    for call in matrix[1:]:
        expected, counter = call.expected_fractions, call.counterfactual_fractions
        if not _usable(call) or expected is None or counter is None or call.changed_slot is None:
            continue
        index = (
            _DIAGONAL_QUADRANTS[call.changed_slot - 1]
            if options.experiment is not None
            else call.changed_slot - 1
        )
        others = [i for i in range(SLOT_COUNT) if i != index]
        other_min_expected = min(expected[i] for i in others)
        other_min_margin = min(expected[i] - counter[i] for i in others)
        comparisons.append(
            SlotComparison(
                slot=call.changed_slot,
                changed_region_expected=expected[index],
                changed_region_counterfactual=counter[index],
                baseline_region_expected=base_expected[index],
                other_regions_min_expected=other_min_expected,
                other_regions_min_margin=other_min_margin,
                passed=(
                    expected[index] >= options.minimum_fraction
                    and expected[index] - counter[index] >= options.minimum_ab_margin
                    and base_expected[index] - counter[index] >= options.minimum_ab_margin
                    and other_min_expected >= options.minimum_fraction
                    and other_min_margin >= options.minimum_ab_margin
                ),
            )
        )
    return tuple(comparisons)


def _matrix_prefix_passes(matrix: Sequence[ReferenceCall], options: GeminiReferenceOptions) -> bool:
    """Baseline plus every intervention so far is usable and passes."""

    if not matrix or not _baseline_passes(matrix[0], options):
        return False
    comparisons = _slot_comparisons(matrix, options)
    return len(comparisons) == len(matrix) - 1 and all(item.passed for item in comparisons)


def _exercised_count(
    calls: Sequence[ReferenceCall], options: GeminiReferenceOptions
) -> Literal[0, 4]:
    matrix = _matrix_calls(calls)
    if (
        options.experiment is not None
        or any(not call.clients_closed for call in calls)
        or len(matrix) != len(CASE_IDS)
        or not _matrix_prefix_passes(matrix, options)
    ):
        return 0
    return 4


def _experiment_passes(calls: Sequence[ReferenceCall], options: GeminiReferenceOptions) -> bool:
    return len(calls) == len(EXPERIMENT_CASE_IDS) and _matrix_prefix_passes(calls, options)


def _manifest_hash(calls: Sequence[ReferenceCall]) -> str:
    return _canonical_sha256(
        [(call.case_id, call.request_sha256, call.instruction_sha256) for call in calls]
    )


def _witness_digest(instance_id: str, nonce: str, call: ReferenceCall) -> str:
    return _canonical_sha256(
        _witness_payload(
            instance_id,
            nonce,
            call.request_sha256,
            call.logical_call_sha256,
            call.sequence_number,
        )
    )


def _fixture_image(color: tuple[int, int, int] | None) -> bytes:
    image = Image.new("RGB", (_SIZE, _SIZE), color or _GRAY)
    if color is None:
        draw = ImageDraw.Draw(image)
        draw.line((128, 0, 128, 255), fill="black", width=4)
        draw.line((0, 128, 255, 128), fill="black", width=4)
    with io.BytesIO() as stream:
        image.save(stream, format="PNG")
        return stream.getvalue()


def _payload(image_id: str, role: ImageRole, data: bytes) -> ImagePayload:
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            media_type=ImageMediaType.PNG,
            sha256=hashlib.sha256(data).hexdigest(),
            byte_count=len(data),
            size=ImageSize(width=_SIZE, height=_SIZE),
        ),
        data=data,
    )


def _case_colors(
    case: str, palette: tuple[tuple[Rgb, ...], tuple[Rgb, ...]]
) -> tuple[tuple[Rgb, ...], tuple[Rgb, ...]]:
    """Per quadrant: the colour this case's references ask for, and the opposite state's."""

    baseline, intervention = palette
    changed = _slot_of(case)
    expected = tuple(
        intervention[i] if i + 1 == changed else baseline[i] for i in range(SLOT_COUNT)
    )
    counter = tuple(baseline[i] if i + 1 == changed else intervention[i] for i in range(SLOT_COUNT))
    return expected, counter


def build_reference_matrix(
    resolved: object, nonce: str, *, experiment: Literal["diagonal-two"] | None = None
) -> tuple[EditRequest, ...]:
    """Build synthetic evaluation requests; this capability is never route discovery.

    Every request carries the same source, instruction text and four ordered references,
    except that the intervention for slot k replaces only reference k.
    """

    base = gemini_editor_capabilities_from_settings(resolved, mask_transport=MaskTransport.NONE)
    capability = EditorCapabilities.model_validate(
        {
            **base.model_dump(mode="python"),
            "capability_id": "gemini-reference-evaluation-v1",
            "reference_support": ReferenceSupport.MULTIPLE,
            "max_reference_images": 2 if experiment is not None else 4,
        }
    )
    source = _payload("synthetic-source", ImageRole.SOURCE, _fixture_image(None))
    requests = []
    count = len(_DIAGONAL_QUADRANTS) if experiment is not None else SLOT_COUNT
    positions = tuple(_POSITIONS[i] for i in _DIAGONAL_QUADRANTS) if experiment else _POSITIONS
    cases = EXPERIMENT_CASE_IDS if experiment else CASE_IDS
    fixture_revision = EXPERIMENT_FIXTURE_REVISION if experiment else FIXTURE_REVISION
    palette = derive_palette(nonce)
    for case_id in cases:
        references = []
        for index, color in enumerate(_case_colors(case_id, palette)[0][:count]):
            references.append(
                EditorReferenceBinding(
                    reference_id=f"reference-{index + 1}",
                    image=_payload(
                        f"synthetic-reference-{index + 1}",
                        ImageRole.REFERENCE,
                        _fixture_image(color),
                    ),
                    role=ReferenceRole.COMPONENT_EVIDENCE,
                    role_description=(
                        f"Use this swatch's color only in the {positions[index]} quadrant."
                    ),
                    # Test-owned subject noun: the compiler names each reference by
                    # its subject and assigns every image index itself.
                    subject=f"{positions[index]} swatch",
                    requirement_ids=(f"requirement-{index + 1}",),
                    edit_ids=(f"edit-{index + 1}",),
                    region_ids=(f"region-{index + 1}",),
                    allowed_transfers=("swatch color",),
                    do_not_transfer=("layout",),
                )
            )
        requests.append(
            EditRequest(
                request_id=_request_id(case_id, nonce, experiment),
                plan_id=f"synthetic-plan-{count}",
                plan_sha256=_canonical_sha256(
                    {"fixture": fixture_revision, "count": count, "nonce": nonce}
                ),
                source=source,
                requirements=tuple(
                    RequirementBinding(
                        requirement_id=f"requirement-{i + 1}",
                        text=(
                            f"The {positions[i]} quadrant follows the {positions[i]} swatch's "
                            "color."
                        ),
                        disposition=RequirementDisposition.REPAIR,
                        mandatory=True,
                    )
                    for i in range(count)
                ),
                preservation=(
                    PreservationBinding(
                        preservation_id="preserve-grid",
                        text=(
                            "Preserve the square canvas and black quadrant dividers."
                            + (
                                " Keep the top-right and bottom-left quadrants source gray."
                                if experiment
                                else ""
                            )
                        ),
                        mandatory=True,
                    ),
                ),
                regions=tuple(
                    RegionBinding(
                        region_id=f"region-{i + 1}",
                        support_kind=RegionSupportKind.VISIBLE,
                        requirement_ids=(f"requirement-{i + 1}",),
                        edit_ids=(f"edit-{i + 1}",),
                        source_sha256=source.descriptor.sha256,
                        description=(
                            f"Only the {positions[i]} quadrant, inside its black dividers."
                        ),
                    )
                    for i in range(count)
                ),
                edits=tuple(
                    EditBinding(
                        edit_id=f"edit-{i + 1}",
                        requirement_ids=(f"requirement-{i + 1}",),
                        region_ids=(f"region-{i + 1}",),
                        reference_ids=(f"reference-{i + 1}",),
                        preservation_ids=("preserve-grid",),
                        change_instruction=(
                            f"Fill only the {positions[i]} quadrant with the color "
                            f"of the {positions[i]} swatch."
                        ),
                    )
                    for i in range(count)
                ),
                references=tuple(references),
                selected_mask_transport=MaskTransport.NONE,
                preservation_mode=PreservationMode.SEMANTIC,
                canvas=CanvasRequest(mode=CanvasMode.FIXED_SIZE),
                capabilities=capability,
            )
        )
    return tuple(requests)


def slot_color_fractions(
    data: bytes,
    case_id: str,
    distance: float,
    max_pixels: int,
    nonce: str,
    *,
    experiment: Literal["diagonal-two"] | None = None,
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Fraction within normalized RGB RMS distance, in central 60% of each quadrant."""

    with Image.open(io.BytesIO(data)) as encoded:
        if encoded.width * encoded.height > max_pixels:
            raise GeminiReferenceError("reference candidate exceeds the pixel budget")
        image = encoded.convert("RGB")
    if image.width < 16 or image.height < 16 or image.width != image.height:
        raise GeminiReferenceError(
            "reference metric requires a square candidate at least 16 pixels"
        )

    def fraction(index: int, color: tuple[int, int, int]) -> float:
        # Fixture-bound normalized ROI: omit dividers and outer margins, no resizing.
        x, y = index % 2, index // 2
        box = (
            int((x * 0.5 + 0.1) * image.width),
            int((y * 0.5 + 0.1) * image.height),
            int((x * 0.5 + 0.4) * image.width),
            int((y * 0.5 + 0.4) * image.height),
        )
        crop = image.crop(box)
        pixels: bytes = crop.tobytes()
        matched = sum(
            sum((pixels[offset + c] - color[c]) ** 2 for c in range(3)) <= 3 * (255 * distance) ** 2
            for offset in range(0, len(pixels), 3)
        )
        return matched / (int(crop.width) * int(crop.height))

    colors, other = _case_colors(case_id, derive_palette(nonce))
    if experiment is not None:
        # Artifact-bound diagonal geometry. Uncontrolled regions must stay source gray;
        # their counterfactual is a vetted non-gray colour, never gray itself.
        colors = (colors[0], _GRAY, _GRAY, colors[1])
        other = (other[0], other[2], other[3], other[1])
    return tuple(fraction(i, color) for i, color in enumerate(colors)), tuple(
        fraction(i, color) for i, color in enumerate(other)
    )


def _config_hash(resolved: object) -> str:
    settings = gemini_adapter_settings_from_runtime(resolved).model_dump(mode="json")
    # Credentials and the admission ceiling cannot affect image content. Reducing the
    # ceiling after qualification must cap discovery without invalidating the report.
    settings.pop("secret_path")
    settings.pop("max_reference_images")
    return _canonical_sha256(settings)


def _implementation_hash() -> str:
    # Exact source scope including transport accounting, report parsing and compilation.
    return _canonical_sha256(
        {
            **{
                name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                for name in IMPLEMENTATION_FILES
            },
        }
    )


def _canonical_ledger_path(resolved: ResolvedRuntimeSettings) -> Path:
    planner = resolved.settings.requirement_planner
    if planner is None:
        raise GeminiReferenceError("reference evidence requires the canonical planner ledger")
    return resolved.project_paths.resolve(
        planner.gemini_call_ledger_path, approved_directories={"runs", ".tmp"}
    )


def _wire_ledger_path(resolved: ResolvedRuntimeSettings) -> str:
    """Project-relative POSIX spelling of the canonical ledger path (wire and binding form)."""

    return _canonical_ledger_path(resolved).relative_to(resolved.project_paths.root).as_posix()


def _ledger_rows(
    resolved: ResolvedRuntimeSettings,
) -> tuple[str, dict[int, tuple[str, str, int]], tuple[int, int]]:
    """Read existing accounting only: never bootstrap, migrate or create a ledger.

    Returns the instance ID, every reference-evidence reservation keyed by sequence as
    (logical-call digest, state, attempt count) and the host file identity.
    """

    planner = resolved.settings.requirement_planner
    assert planner is not None
    driver = SqliteDriver(planner.sqlite_policy)
    path = _canonical_ledger_path(resolved)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or path.is_symlink() or path.is_junction():
            raise GeminiReferenceError("reference ledger must be an existing regular file")
        with closing(
            driver.connect(
                path.as_uri() + "?mode=ro",
                uri=True,
                timeout=bounded_wait(
                    milliseconds_to_seconds(planner.gemini_ledger_busy_timeout_ms)
                ),
            )
        ) as connection:
            meta = connection.execute(
                "SELECT schema_version, store_instance_id FROM gemini_call_ledger_meta"
            ).fetchall()
            reserved = connection.execute(
                "SELECT sequence_number, logical_call_sha256, state, attempt_count "
                "FROM gemini_call_reservations WHERE role = ? ORDER BY sequence_number",
                (GeminiCallRole.REFERENCE_EVIDENCE.value,),
            ).fetchall()
        if len(meta) != 1 or meta[0][0] != 4:
            raise GeminiReferenceError("reference ledger schema or identity is invalid")
        if not isinstance(meta[0][1], str) or len(meta[0][1]) != 32:
            raise GeminiReferenceError("reference ledger identity is invalid")
        after = path.lstat()
        if not stat.S_ISREG(after.st_mode) or not before.st_ino == after.st_ino:
            raise GeminiReferenceError("reference ledger changed during inspection")
        rows = {int(row[0]): (str(row[1]), str(row[2]), int(row[3])) for row in reserved}
        return meta[0][1], rows, (after.st_dev, after.st_ino)
    except (OSError, driver.Error, TypeError, ValueError) as error:
        raise GeminiReferenceError(
            "reference ledger is missing or invalid; do not reset it"
        ) from error


def _ledger_snapshot(resolved: ResolvedRuntimeSettings) -> tuple[str, int, tuple[int, int]]:
    instance, rows, identity = _ledger_rows(resolved)
    return instance, len(rows), identity


def _binding_directory(
    resolved: ResolvedRuntimeSettings, experiment: Literal["diagonal-two"] | None = None
) -> Path:
    name = _EXPERIMENT_DIRECTORY if experiment else _BINDING_DIRECTORY
    return resolved.project_paths.resolve(name, approved_directories={".tmp"})


def _witness_numbers(directory: Path) -> list[int]:
    return sorted(int(item.stem.removeprefix("call-")) for item in directory.glob("call-*.json"))


def _experiment_grant(resolved: ResolvedRuntimeSettings, binding: dict[str, object] | None) -> str:
    """Create-once ledger marker survives loss of the experiment accounting directory.

    Provisioning is explicit and may write this marker; execution only reads it. A failed
    publication after the grant is committed requires PM recovery, never reprovisioning.
    The table name and key are safety-bound accounting protocol constants.
    """

    planner = resolved.settings.requirement_planner
    assert planner is not None
    driver = SqliteDriver(planner.sqlite_policy)
    path = _canonical_ledger_path(resolved)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    try:
        with closing(
            driver.connect(
                path.as_uri() + ("?mode=rw" if binding is not None else "?mode=ro"),
                uri=True,
                timeout=bounded_wait(
                    milliseconds_to_seconds(planner.gemini_ledger_busy_timeout_ms)
                ),
            )
        ) as connection:
            if binding is not None:
                with connection:
                    connection.execute(
                        "CREATE TABLE IF NOT EXISTS gemini_reference_experiments "
                        "(fixture_revision TEXT PRIMARY KEY, binding_sha256 TEXT NOT NULL)"
                    )
                    connection.execute(
                        "INSERT INTO gemini_reference_experiments VALUES (?, ?)",
                        (EXPERIMENT_FIXTURE_REVISION, _canonical_sha256(binding)),
                    )
            row = connection.execute(
                "SELECT binding_sha256 FROM gemini_reference_experiments "
                "WHERE fixture_revision = ?",
                (EXPERIMENT_FIXTURE_REVISION,),
            ).fetchone()
        if row is None:
            raise GeminiReferenceError("experiment ledger grant is missing; do not reprovision")
        return str(row[0])
    except driver.Error as error:
        raise GeminiReferenceError(
            "experiment ledger grant invalid or already exists; do not reset"
        ) from error


def _binding(
    resolved: ResolvedRuntimeSettings, experiment: Literal["diagonal-two"] | None = None
) -> tuple[str, int]:
    """Execution-time guard: provisioned, same file, never reset below a witness.

    The operating-system file identity is compared only here. The evidence loader checks
    portable facts alone, so a project copy or an identical restore stays usable.
    """

    directory = (
        _binding_directory(resolved, experiment) if experiment else _binding_directory(resolved)
    )
    path = directory / "binding.json"
    try:
        with path.open("rb") as stream:
            raw = stream.read(_MAX_REPORT_BYTES + 1)
        saved = loads_bounded(
            raw,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        instance, used, identity = _ledger_snapshot(resolved)
        if isinstance(saved, dict) and isinstance(saved.get("ledger_path"), str):
            saved = {**saved, "ledger_path": _normalize_wire_path(saved["ledger_path"])}
        expected: dict[str, object] = {
            "ledger_path": _wire_ledger_path(resolved),
            "ledger_instance_id": instance,
            "file_identity": list(identity),
        }
        if experiment:
            offset = saved.get("ledger_used_before") if isinstance(saved, dict) else None
            if type(offset) is not int or not 0 <= offset <= (
                _reference_limit(resolved) - len(EXPERIMENT_CASE_IDS)
            ):
                raise GeminiReferenceError("experiment provisioning offset is invalid")
            rows = _ledger_rows(resolved)[1]
            if used < offset:
                raise GeminiReferenceError(
                    "experiment ledger was reset below its provisioning count"
                )
            expected.update(
                ledger_used_before=offset,
                history_sha256=_canonical_sha256(
                    {str(i): rows.get(i) for i in range(1, offset + 1)}
                ),
            )
        if saved != expected:
            raise GeminiReferenceError("reference ledger differs from provisioned identity")
        if experiment and _experiment_grant(resolved, None) != _canonical_sha256(expected):
            raise GeminiReferenceError("experiment ledger grant differs from provisioned binding")
        witnesses = _witness_numbers(directory)
        if witnesses and used < max(witnesses):
            raise GeminiReferenceError(
                "reference ledger was reset below its durable call witnesses"
            )
        return instance, used
    except (OSError, ValueError, TypeError) as error:
        raise GeminiReferenceError("reference ledger provisioning is missing or invalid") from error


def _reference_limit(resolved: ResolvedRuntimeSettings) -> int:
    """The configured reference-evidence call ceiling (decision 106 budget, now a setting)."""

    planner = resolved.settings.requirement_planner
    if planner is None:
        raise GeminiReferenceError("reference evidence requires the requirement planner profile")
    return ledger_ceiling(planner.gemini_reference_evidence_logical_call_limit)


def _open_ledger(resolved: ResolvedRuntimeSettings, instance_id: str) -> GeminiCallLedger:
    """Open the existing canonical ledger only; it is never created or replaced here."""

    planner = resolved.settings.requirement_planner
    assert planner is not None
    gemini = resolved.settings.editor.gemini
    assert gemini is not None
    return GeminiCallLedger(
        resolved.project_paths.root,
        _canonical_ledger_path(resolved),
        sqlite_policy=planner.sqlite_policy,
        image_edit_limit=ledger_ceiling(gemini.max_calls_per_run),
        planner_limit=ledger_ceiling(planner.gemini_planner_logical_call_limit),
        allow_inactive_planner_history=planner.gemini_planner is None,
        busy_timeout_ms=planner.gemini_ledger_busy_timeout_ms,
        reference_evidence_limit=_reference_limit(resolved),
        require_existing=True,
        expected_instance_id=instance_id,
    )


def _new_ledger(resolved: ResolvedRuntimeSettings) -> GeminiCallLedger:
    return _open_ledger(resolved, _binding(resolved)[0])


def provision_reference_ledger(
    resolved: ResolvedRuntimeSettings, *, experiment: Literal["diagonal-two"] | None = None
) -> str:
    """Deliberate first provisioning of the existing R2 ledger; returns its instance ID.

    Four-reference provisioning publishes its namespace atomically. Experiment provisioning
    additionally commits a create-once ledger grant; a subsequent publication failure is
    fail-closed and requires PM recovery. A missing ledger is refused: provisioning never
    creates one, so deleting both stores cannot reopen budget. Runs never call this function.
    """

    settings = gemini_adapter_settings_from_runtime(resolved)
    if settings.max_safe_transport_attempts != 1:
        raise GeminiReferenceError("reference provisioning requires zero retries")
    directory = (
        _binding_directory(resolved, experiment) if experiment else _binding_directory(resolved)
    )
    if directory.exists() or directory.is_symlink():
        raise FileExistsError("reference accounting namespace exists; first provisioning refused")
    if not _canonical_ledger_path(resolved).exists():
        raise GeminiReferenceError(
            "the canonical R2 ledger is missing; provisioning never creates a ledger"
        )
    instance, used, identity = _ledger_snapshot(resolved)
    if (not experiment and used) or (
        experiment and used + len(EXPERIMENT_CASE_IDS) > _reference_limit(resolved)
    ):
        raise GeminiReferenceError("reference role already spent; first provisioning is refused")
    ledger = _open_ledger(resolved, instance)
    assert ledger.instance_id == instance
    staging = resolved.project_paths.resolve(
        f"{directory.relative_to(resolved.project_paths.root).as_posix()}"
        f".provisioning-{uuid.uuid4().hex}",
        approved_directories={".tmp"},
    )
    try:
        staging.mkdir(parents=True)
        binding: dict[str, object] = {
            "ledger_path": _wire_ledger_path(resolved),
            "ledger_instance_id": instance,
            "file_identity": list(identity),
        }
        if experiment:
            binding.update(
                ledger_used_before=used,
                history_sha256=_canonical_sha256(
                    {str(i): row for i, row in _ledger_rows(resolved)[1].items()}
                ),
            )
        _write_new_json(staging / "binding.json", binding)
        if experiment:
            _experiment_grant(resolved, binding)
        os.rename(staging, directory)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return instance


# Operating-system constants for the Windows liveness probe (protocol-bound).
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5


def _process_is_alive(pid: int) -> bool:
    """Best-effort liveness probe without signalling the process."""

    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
        try:
            code = wintypes.DWORD()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _held_lock_message(path: Path) -> str:
    """Name which situation holds the lock. Nothing here ever removes it."""

    pid: object = None
    try:
        # Bounded read: never more than the record limit plus one byte, whatever the file
        # size, so an oversized record is detected without reading it in full.
        with path.open("rb") as stream:
            record = stream.read(_LOCK_RECORD_LIMIT + 1)
        if len(record) > _LOCK_RECORD_LIMIT:
            return (
                "the invocation lock is held and its owner record is unreadable: it is "
                f"oversized (more than {_LOCK_RECORD_LIMIT} bytes), so it never names a live "
                "owner; it is never cleaned automatically, so return to the user"
            )
        pid = loads_bounded(record, max_depth=MAX_STORED_JSON_DEPTH)["pid"]
    except JsonDepthError:
        raise GeminiReferenceError("lock record nesting is invalid") from None
    except (OSError, ValueError, KeyError, TypeError):
        pid = None
    if isinstance(pid, int) and not isinstance(pid, bool):
        if _process_is_alive(pid):
            return f"a concurrent reference invocation holds the lock (pid {pid})"
        return (
            f"a stale invocation lock remains after a crashed run (pid {pid} is not running); "
            "it is never cleaned automatically, so return to the user"
        )
    return (
        "the invocation lock is held and its owner record is unreadable: a concurrent run is "
        "starting or a crashed run left a stale lock; return to the user"
    )


@contextmanager
def _invocation_lock(
    resolved: ResolvedRuntimeSettings, experiment: Literal["diagonal-two"] | None = None
) -> Iterator[None]:
    """Exclusive accounting owner; a crashed lock requires user-directed recovery."""

    directory = (
        _binding_directory(resolved, experiment) if experiment else _binding_directory(resolved)
    )
    if not (directory / "binding.json").is_file():
        raise GeminiReferenceError(
            "reference accounting is not provisioned; run the separate --provision-ledger step"
        )
    path = directory / "invocation.lock"
    try:
        with path.open("xb") as stream:
            stream.write(json.dumps({"pid": os.getpid()}).encode("ascii"))
    except FileExistsError:
        raise GeminiReferenceError(_held_lock_message(path)) from None
    except OSError as error:
        raise GeminiReferenceError("reference invocation lock could not be created") from error
    primary: BaseException | None = None
    try:
        yield
    except BaseException as error:
        primary = error
        raise
    finally:
        try:
            path.unlink()
        except BaseException as cleanup_error:
            if primary is None:
                raise
            primary.add_note(
                "reference invocation lock cleanup failed; retained invocation.lock; "
                "user-directed recovery required (" + type(cleanup_error).__name__ + ")"
            )


async def run_reference_qualification(
    resolved: ResolvedRuntimeSettings,
    options: GeminiReferenceOptions,
    *,
    client_factory: Any = None,
    secret_loader: SecretLoader | None = None,
) -> GeminiReferenceReport | GeminiReferenceExperimentReport:
    """Refuse retries before any accounting, output or credential access."""

    options = GeminiReferenceOptions.model_validate(options.model_dump(mode="python"))
    if not options.allow_cloud:
        raise GeminiReferenceError("reference qualification requires --allow-cloud")
    _require_options_policy(resolved, options)
    settings = gemini_adapter_settings_from_runtime(resolved)
    required_count = len(_DIAGONAL_QUADRANTS) if options.experiment else SLOT_COUNT
    if settings.max_reference_images < required_count or settings.max_safe_transport_attempts != 1:
        raise GeminiReferenceError(
            f"reference matrix requires {required_count} allowed references and zero retries"
        )
    lock = (
        _invocation_lock(resolved, options.experiment)
        if options.experiment
        else _invocation_lock(resolved)
    )
    with lock:
        return await _run_reference_qualification(
            resolved, options, client_factory=client_factory, secret_loader=secret_loader
        )


async def _run_reference_qualification(
    resolved: ResolvedRuntimeSettings,
    options: GeminiReferenceOptions,
    *,
    client_factory: Any = None,
    secret_loader: SecretLoader | None = None,
) -> GeminiReferenceReport | GeminiReferenceExperimentReport:
    """Execute the baseline and per-slot interventions; stop on the first failure."""

    if not isinstance(options, GeminiReferenceOptions):
        raise TypeError("reference options must be validated")
    options = GeminiReferenceOptions.model_validate(options.model_dump(mode="python"))
    if not options.allow_cloud:
        raise GeminiReferenceError("reference qualification requires --allow-cloud")
    _require_options_policy(resolved, options)
    if options.max_calls > _reference_limit(resolved):
        raise GeminiReferenceError("reference call options exceed the configured ceiling")
    paths = resolved.project_paths
    output = paths.resolve(options.output_directory, approved_directories={"runs"})
    ledger_path = _canonical_ledger_path(resolved)
    if output == ledger_path or output in ledger_path.parents:
        raise GeminiReferenceError(
            "reference ledger must be outside the create-only output directory"
        )
    if output.exists():
        raise GeminiReferenceError("reference output directory must be new")
    settings = gemini_adapter_settings_from_runtime(resolved)
    nonce = _fresh_nonce()
    palette = derive_palette(nonce)
    matrix = build_reference_matrix(resolved, nonce, experiment=options.experiment)
    cases = EXPERIMENT_CASE_IDS if options.experiment else CASE_IDS
    directory = (
        _binding_directory(resolved, options.experiment)
        if options.experiment
        else _binding_directory(resolved)
    )
    # No accounting rows or tokens are written by this SQL read-only snapshot. SQLite
    # mode=ro may create WAL/SHM sidecars. Opening GeminiCallLedger commits a generation
    # token, so it waits until every zero-cost local check below has passed.
    instance_id, used_before = (
        await run_non_abandonable_thread(_binding, resolved, options.experiment)
        if options.experiment
        else await run_non_abandonable_thread(_binding, resolved)
    )
    if options.experiment:
        with (directory / "binding.json").open("rb") as stream:
            saved = loads_bounded(
                stream.read(_MAX_REPORT_BYTES + 1),
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
        if used_before != saved["ledger_used_before"] or _witness_numbers(directory):
            raise GeminiReferenceError("experiment already attempted; do not reset it")
    elif options.diagnostic_only:
        if (
            used_before != len(CASE_IDS)
            or used_before + len(options.diagnostics) > options.max_calls
        ):
            raise GeminiReferenceError(
                "reference diagnostic exceeds the remaining durable call budget "
                "or follows an incomplete matrix"
            )
    elif used_before or _witness_numbers(directory):
        # A restart is allowed only with zero reservations and zero witnesses.
        raise GeminiReferenceError(
            "reference ledger already contains attempted evidence; do not reset it"
        )
    schedule: list[tuple[CallCase, MatrixCase, str | None]] = (
        [] if options.diagnostic_only else [(case_id, case_id, None) for case_id in cases]
    )
    schedule.extend(
        (cast(CallCase, f"diagnostic-{i + 1}"), case, reason)
        for i, (case, reason) in enumerate(options.diagnostics)
    )
    planned = []
    for case_id, matrix_case, reason in schedule:
        request = matrix[cases.index(matrix_case)]
        if reason is not None:
            request = EditRequest.model_validate(
                {
                    **request.model_dump(mode="python"),
                    "request_id": _request_id(case_id, nonce),
                }
            )
        planned.append((case_id, matrix_case, reason, request, compile_gemini_instruction(request)))
    # Zero-cost local preconditions come first, before any durable state exists (the ledger
    # is not even opened yet), so a wrong key path, a refused request, unavailable
    # provenance or an unusable client can never consume the non-renewable allowance or
    # change the ledger. A failure inside the remaining claim window (a ledger error between
    # the reservation and the witness) still returns to the user.
    loader = secret_loader or SecretLoader(paths)
    try:
        loader.load(settings.secret_path)
    except Exception:
        raise GeminiReferenceError(
            "reference credential preflight failed; no accounting rows or tokens were written"
        ) from None
    tracking = _TrackingClientFactory(client_factory or pinned_gemini_client_from_options)
    # The adapter's own admission and client checks, run without a ledger.
    checks = GeminiEditorPreflight(settings, loader, client_factory=tracking)
    for _, _, _, request, instruction in planned:
        refusal = checks.preflight(request, instruction)
        if refusal is not None:
            raise GeminiReferenceError(
                f"reference request preflight refused ({refusal}); "
                "no accounting rows or tokens were written"
            )
    # The report's provenance is built and validated once here, before any durable state,
    # so it can never fail after the calls are spent, and the report binds exactly these
    # objects: the code and configuration this run checked, not a later re-read.
    try:
        codecs = _image_codec_identity()
    except Exception:
        raise GeminiReferenceError(
            "reference image codec identity preflight failed; "
            "no accounting rows or tokens were written"
        ) from None
    try:
        implementation_sha256 = _implementation_hash()
        config_sha256 = _config_hash(resolved)
    except Exception:
        raise GeminiReferenceError(
            "reference implementation or configuration hash preflight failed; "
            "no accounting rows or tokens were written"
        ) from None
    token = _ACTIVE_CASE.set("preflight")
    try:
        await checks.preflight_client()
    except Exception:
        raise GeminiReferenceError(
            "reference client preflight failed; no accounting rows or tokens were written"
        ) from None
    finally:
        _ACTIVE_CASE.reset(token)
    probe = directory / f"preflight-{uuid.uuid4().hex}.probe"
    try:
        _write_new_bytes(probe, b"probe")
        probe.unlink()
    except FileExistsError:
        # Exclusive creation failed, so this run does not own that file and never removes it.
        raise GeminiReferenceError(
            "reference accounting directory is not writable; "
            "no accounting rows or tokens were written"
        ) from None
    except OSError:
        # Bounded cleanup: one more removal attempt of this run's own uuid-named probe file
        # only (never a lock, witness, binding or ledger). Either way nothing is reserved.
        with suppress(OSError):
            probe.unlink(missing_ok=True)
        if os.path.lexists(probe):
            raise GeminiReferenceError(
                f"reference accounting probe file {directory.relative_to(paths.root).as_posix()}"
                f"/{probe.name} could not "
                "be removed and remains; no reservation, witness or dispatch occurred; remove "
                "only that probe file before rerunning"
            ) from None
        raise GeminiReferenceError(
            "reference accounting directory is not writable; "
            "no accounting rows or tokens were written"
        ) from None
    # Every zero-cost local check has passed. Only now is the ledger opened, which commits
    # a generation token; nothing is reserved until the first call.
    ledger = await run_non_abandonable_thread(_open_ledger, resolved, instance_id)
    adapter = GeminiEditorAdapter(
        settings,
        loader,
        ledger,
        client_factory=tracking,
        call_role=GeminiCallRole.REFERENCE_EVIDENCE,
    )
    if await ledger.used(GeminiCallRole.REFERENCE_EVIDENCE) != used_before:
        raise GeminiReferenceError(
            "reference ledger changed during preflight; no reservation, witness or dispatch "
            "occurred; return to the user"
        )
    output.mkdir(parents=True, exist_ok=False)
    # Test-owned source and references are retained with fixed, non-private names.
    _write_new_bytes(output / "source.png", matrix[0].source.data)
    for index, request in enumerate(matrix):
        for number, reference in enumerate(request.references):
            _write_new_bytes(
                output / f"{cases[index]}-reference-{number + 1}.png",
                explicit_bytes(reference.image),
            )
    calls: list[ReferenceCall] = []
    try:
        for case_id, matrix_case, reason, request, instruction in planned:
            if options.experiment and len(calls) >= options.max_calls:
                break
            sequence = used_before + len(calls) + 1
            logical = _logical_sha256(request.request_id)
            witness_path = directory / f"call-{sequence}.json"
            witness = _witness_payload(
                ledger.instance_id, nonce, _request_sha256(request), logical, sequence
            )

            def write_witness(
                path: Path = witness_path,
                payload: dict[str, str | int] = witness,
                number: int = sequence,
                logical_sha: str = logical,
            ) -> None:
                # The witness exists only if the ledger shows exactly this call's claimed
                # reservation at this moment; otherwise dispatch is refused.
                if _ledger_rows(resolved)[1].get(number) != (logical_sha, "dispatch_started", 1):
                    raise GeminiReferenceError("reference reservation does not match its call")
                _write_new_json(path, payload)

            token = _ACTIVE_CASE.set(case_id)
            try:
                # Blocking accounting/witness work finishes in an owned worker.
                # The adapter checks live cancellation on-loop at the SDK handoff.
                result = await adapter.edit(
                    request, instruction, pre_dispatch_prepare=write_witness
                )
            finally:
                _ACTIVE_CASE.reset(token)
            trace = tracking.traces.get(case_id)
            row = (await run_non_abandonable_thread(_ledger_rows, resolved))[1].get(sequence)
            if (
                trace is None
                or row is None
                or row[0] != logical
                or await ledger.used(GeminiCallRole.REFERENCE_EVIDENCE) != sequence
            ):
                raise GeminiReferenceError(
                    "reference call did not produce ledger-bound transport evidence"
                )
            candidate = result.candidate
            expected, counterfactual = None, None
            if candidate is not None:
                _write_new_bytes(output / f"candidate-{case_id}.jpg", candidate.data)
            if candidate is not None and result.status.value == "completed":
                expected, counterfactual = slot_color_fractions(
                    candidate.data,
                    matrix_case,
                    options.color_distance,
                    settings.max_output_pixels,
                    nonce,
                    experiment=options.experiment,
                )
            calls.append(
                (DiagonalReferenceCall if options.experiment else ReferenceCall).model_validate(
                    {
                        "case_id": case_id,
                        "matrix_case": matrix_case,
                        "changed_slot": _slot_of(matrix_case),
                        "diagnostic_reason": reason,
                        "request_sha256": _request_sha256(request),
                        "instruction_sha256": instruction.sha256,
                        "source_sha256": request.source.descriptor.sha256,
                        "ordered_reference_sha256": tuple(
                            ref.image.descriptor.sha256 for ref in request.references
                        ),
                        "result_status": result.status.value,
                        "candidate_sha256": candidate.descriptor.sha256 if candidate else None,
                        "candidate_bytes": len(candidate.data) if candidate else None,
                        "clients_closed": trace.async_closed and trace.sync_closed,
                        "expected_fractions": expected,
                        "counterfactual_fractions": counterfactual,
                        "logical_call_sha256": logical,
                        "sequence_number": sequence,
                        "ledger_state": row[1],
                        "attempt_count": row[2],
                    }
                )
            )
            if result.status.value != "completed" or not calls[-1].clients_closed:
                break
            if reason is None and not _matrix_prefix_passes(_matrix_calls(calls), options):
                # Fail closed: no further calls are spent after the first failed comparison.
                break
    except BaseException as primary:
        cancellation = await _record_spent_failure(
            output, ledger, directory, used_before, calls, "reference_execution_failed"
        )
        if cancellation is not None:
            raise primary from cancellation
        raise
    # Calls may already be spent here, so every statement up to the report write is
    # covered: any failure attempts failure.json with spent-call accounting. Nothing is
    # retried and the allowance is never reopened.
    try:
        exercised = 0 if options.diagnostic_only else _exercised_count(calls, options)
        report_data: dict[str, object] = {
            "schema_version": EXPERIMENT_SCHEMA_VERSION if options.experiment else "5",
            "evidence_type": "mock_contract" if client_factory is not None else "cloud_live",
            "test": (
                "gemini_reference_diagonal_two_experiment"
                if options.experiment
                else "gemini_reference_influence"
            ),
            "fixture_revision": EXPERIMENT_FIXTURE_REVISION
            if options.experiment
            else FIXTURE_REVISION,
            "metric_revision": EXPERIMENT_METRIC_REVISION
            if options.experiment
            else METRIC_REVISION,
            "provider_id": "gemini",
            "backend_id": GEMINI_BACKEND_ID,
            "model_id": settings.model_id,
            "model_revision": GEMINI_REVIEWED_MODELS[settings.model_id].hosted_revision,
            "runtime_revision": GEMINI_RUNTIME_REVISION,
            "sdk_version": "2.23.0",
            "sqlite_identity": (await ledger.read_sqlite_identity()).as_dict(),
            "image_codecs": codecs,
            "implementation_sha256": implementation_sha256,
            "config_sha256": config_sha256,
            "request_manifest_sha256": _manifest_hash(calls),
            "options": options,
            "nonce": nonce,
            "palette_baseline": palette[0],
            "palette_intervention": palette[1],
            "calls": tuple(calls),
            "witness_sha256": tuple(
                _witness_digest(ledger.instance_id, nonce, call) for call in calls
            ),
            "slot_comparisons": _slot_comparisons(_matrix_calls(calls), options),
            "ledger_path": _wire_ledger_path(resolved),
            "ledger_instance_id": ledger.instance_id,
            "mask_transport": MaskTransport.NONE,
            "ledger_used_before": used_before,
            "ledger_used_after": await ledger.used(GeminiCallRole.REFERENCE_EVIDENCE),
            "retries": 0,
            "raw_candidate_retained": True,
            "client_postprocessing": "none",
            "visual_review": "not_run",
            "exercised_reference_count": exercised,
            "passed": (
                all(call.result_status == "completed" and call.clients_closed for call in calls)
                if options.diagnostic_only
                else (_experiment_passes(calls, options) if options.experiment else exercised > 0)
            ),
        }
        if options.experiment:
            report_data["qualifies_route"] = False
            report: GeminiReferenceReport | GeminiReferenceExperimentReport = (
                GeminiReferenceExperimentReport.model_validate(report_data)
            )
        else:
            report = GeminiReferenceReport.model_validate(report_data)
        _write_new_json(output / REPORT_NAME, report.model_dump(mode="json"))
    except BaseException as primary:
        cancellation = await _record_spent_failure(
            output, ledger, directory, used_before, calls, "report_construction_failed"
        )
        if cancellation is not None:
            raise primary from cancellation
        raise
    return report


async def _record_spent_failure(
    output: Path,
    ledger: GeminiCallLedger,
    directory: Path,
    used_before: int,
    calls: Sequence[ReferenceCall],
    reason: str,
) -> asyncio.CancelledError | None:
    """Attempt accounting and recording without replacing the caller's primary error.

    Drain owned count work even on repeated cancellation. Unavailable reads become null;
    every secondary BaseException is contained and the record write is still attempted.
    Return cancellation for explicit chaining by the caller, which re-raises the primary.
    Never uncancel: the request remains visible through Task.cancelling(), but a task
    ending with a non-cancellation primary is faulted, not Task.cancelled().
    """

    cancellation: asyncio.CancelledError | None = None
    ledger_used: int | None
    try:
        ledger_used = await wait_non_abandonable_task(
            asyncio.create_task(ledger.used(GeminiCallRole.REFERENCE_EVIDENCE))
        )
    except BaseException as error:
        ledger_used = None
        if isinstance(error, asyncio.CancelledError):
            cancellation = error
    witnessed: list[int] | None
    try:
        witnessed = [number for number in _witness_numbers(directory) if number > used_before]
    except BaseException as error:
        witnessed = None
        if isinstance(error, asyncio.CancelledError):
            cancellation = error
    try:
        _write_new_json(
            output / "failure.json",
            {
                "test": "gemini_reference_diagonal_two_experiment"
                if directory.as_posix().endswith(_EXPERIMENT_DIRECTORY)
                else "gemini_reference_influence",
                "passed": False,
                "ledger_used_before": used_before,
                "ledger_used": ledger_used,
                "witnessed_dispatch_numbers": witnessed,
                "completed_case_ids": [call.case_id for call in calls],
                "reason": reason,
            },
        )
    except BaseException as error:
        if isinstance(error, asyncio.CancelledError):
            cancellation = error
    return cancellation


def _verify_portable_accounting(
    resolved: ResolvedRuntimeSettings, report: GeminiReferenceReport
) -> None:
    """Check only facts that survive a project copy or an identical backup and restore.

    The ledger must show the exact reservation of every reported call (nonce-bearing
    logical-call digest, sequence, final state and attempt count) under the reported
    instance ID, with at least the reported reference-evidence count. The operating-system
    file identity is deliberately not compared. Witness files, when present, only detect a
    rollback below their number and a digest that differs from the report; they carry no
    provenance of their own. Wholesale forgery of the ledger by an administrator is outside
    this trust boundary.
    """

    instance, rows, _ = _ledger_rows(resolved)
    used = len(rows)
    if (
        report.ledger_path != _wire_ledger_path(resolved)
        or report.ledger_instance_id != instance
        or used < report.ledger_used_after
    ):
        raise GeminiReferenceError("Gemini reference report ledger identity or count changed")
    for call in report.calls:
        if rows.get(call.sequence_number) != (
            call.logical_call_sha256,
            call.ledger_state,
            call.attempt_count,
        ):
            raise GeminiReferenceError("Gemini reference call is not recorded in the ledger")
    directory = _binding_directory(resolved)
    recorded = {
        call.sequence_number: digest
        for call, digest in zip(report.calls, report.witness_sha256, strict=True)
    }
    try:
        numbers = _witness_numbers(directory) if directory.is_dir() else []
        if numbers and used < max(numbers):
            raise GeminiReferenceError(
                "Gemini reference ledger was reset below its durable call witnesses"
            )
        for number in numbers:
            if number not in recorded:
                continue
            saved = loads_bounded(
                (directory / f"call-{number}.json").read_bytes(),
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            if _canonical_sha256(saved) != recorded[number]:
                raise GeminiReferenceError("Gemini reference witness differs from the report")
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise GeminiReferenceError("Gemini reference witnesses are invalid") from error


def load_gemini_reference_evidence(
    resolved: object,
    report_path: str | Path,
    sha256: str,
    *,
    mask_transport: MaskTransport = MaskTransport.NONE,
) -> int:
    """Verify report, regenerated requests, retained bytes and recomputed metrics."""

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("reference evidence requires resolved runtime settings")
    paths = resolved.project_paths
    path = resolve_project_path(
        paths.root, report_path, approved_directories={"runs"}, require_exists=True
    )
    if (path.parent / "failure.json").exists():
        raise GeminiReferenceError("Gemini reference report directory contains failure.json")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_REPORT_BYTES + 1)
    if (
        path.is_symlink()
        or not path.is_file()
        or len(raw) > _MAX_REPORT_BYTES
        or hashlib.sha256(raw).hexdigest() != sha256
    ):
        raise GeminiReferenceError("Gemini reference report hash or storage is invalid")
    try:
        report = GeminiReferenceReport.model_validate(
            loads_bounded(
                raw,
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
        )
    except (ValueError, TypeError) as error:
        raise GeminiReferenceError("Gemini reference report schema is invalid") from error
    _require_options_policy(resolved, report.options)
    planner = resolved.settings.requirement_planner
    if planner is None:
        raise GeminiReferenceError("SQLite ledger policy is unavailable")
    try:
        current_sqlite = SqliteDriver(planner.sqlite_policy).identity.as_dict()
    except SqliteSetupError as error:
        raise GeminiReferenceError("Gemini reference SQLite runtime is unavailable") from error
    if (
        report.sqlite_identity.model_dump(mode="json") != current_sqlite
        or not report.passed
        or report.options.diagnostic_only
        or report.evidence_type != "cloud_live"
        or report.sdk_version != genai.__version__
        or report.implementation_sha256 != _implementation_hash()
        or report.config_sha256 != _config_hash(resolved)
        or report.model_id != gemini_adapter_settings_from_runtime(resolved).model_id
    ):
        raise GeminiReferenceError("Gemini reference report is stale, non-live or unsuccessful")
    _verify_portable_accounting(resolved, report)
    matrix = build_reference_matrix(resolved, report.nonce)
    settings = gemini_adapter_settings_from_runtime(resolved)
    recomputed: list[ReferenceCall] = []
    for call in report.calls:
        request = matrix[CASE_IDS.index(call.matrix_case)]
        if call.diagnostic_reason is not None:
            request = EditRequest.model_validate(
                {
                    **request.model_dump(mode="python"),
                    "request_id": _request_id(call.case_id, report.nonce),
                }
            )
        if (
            call.request_sha256 != _request_sha256(request)
            or call.instruction_sha256 != compile_gemini_instruction(request).sha256
            or call.source_sha256 != request.source.descriptor.sha256
            or call.ordered_reference_sha256
            != tuple(ref.image.descriptor.sha256 for ref in request.references)
        ):
            # Regenerated PNG bytes depend on the local encoder build, so name any drift.
            raise GeminiReferenceError(
                "Gemini reference request identity changed" + _codec_drift_note(report.image_codecs)
            )
        _verify_bytes(paths.root, path.parent / "source.png", request.source.data)
        for i, ref in enumerate(request.references):
            _verify_bytes(
                paths.root,
                path.parent / f"{call.matrix_case}-reference-{i + 1}.png",
                explicit_bytes(ref.image),
            )
        if call.candidate_sha256 is not None:
            candidate_path = paths.resolve(
                path.parent / f"candidate-{call.case_id}.jpg",
                approved_directories={"runs"},
                require_exists=True,
            )
            with candidate_path.open("rb") as stream:
                candidate = read_at_most(stream, settings.max_candidate_bytes + 1)
            if (
                candidate_path.is_symlink()
                or len(candidate) != call.candidate_bytes
                or hashlib.sha256(candidate).hexdigest() != call.candidate_sha256
            ):
                raise GeminiReferenceError("Gemini reference raw candidate changed")
            if call.result_status == "completed":
                expected, counterfactual = slot_color_fractions(
                    candidate,
                    call.matrix_case,
                    report.options.color_distance,
                    settings.max_output_pixels,
                    report.nonce,
                )
                # Exact recomputation depends on the local JPEG decoder build.
                if expected != call.expected_fractions:
                    raise GeminiReferenceError(
                        "Gemini reference metric changed" + _codec_drift_note(report.image_codecs)
                    )
                if counterfactual != call.counterfactual_fractions:
                    raise GeminiReferenceError(
                        "Gemini per-slot counterfactual metric changed"
                        + _codec_drift_note(report.image_codecs)
                    )
                call = call.model_copy(
                    update={
                        "expected_fractions": expected,
                        "counterfactual_fractions": counterfactual,
                    }
                )
        recomputed.append(call)
    # The per-slot comparisons are re-derived here from the recomputed fractions, not
    # trusted from the report: every claimed slot needs its own passing counterfactual.
    comparisons = _slot_comparisons(_matrix_calls(recomputed), report.options)
    if comparisons != report.slot_comparisons or (
        report.exercised_reference_count
        and (len(comparisons) != SLOT_COUNT or not all(item.passed for item in comparisons))
    ):
        raise GeminiReferenceError("Gemini per-slot reference comparisons changed")
    return report.exercised_reference_count if mask_transport == report.mask_transport else 0


def _verify_bytes(root: Path, path: Path, expected: bytes) -> None:
    resolved = resolve_project_path(root, path, approved_directories={"runs"}, require_exists=True)
    with resolved.open("rb") as stream:
        data = stream.read(len(expected) + 1)
    if resolved.is_symlink() or data != expected:
        raise GeminiReferenceError("Gemini synthetic input evidence changed")


def _host_check_candidate() -> bytes:
    """Deterministic noisy JPEG: each quadrant's expected colour plus bounded noise.

    The noise puts many pixels near the metric threshold, so this sample can detect a
    decoder difference that changes its decoded pixels or fractions. It is one prerequisite
    sample, not proof that every live candidate decodes identically on two hosts.
    """

    expected, _ = _case_colors(_HOST_CHECK_CASE, derive_palette(_HOST_CHECK_NONCE))
    size = _SIZE * _SIZE * 3
    noise = b"".join(
        hashlib.sha256(f"{HOST_CHECK_REVISION}:{block}".encode("ascii")).digest()
        for block in range(size // 32)
    )
    span = 2 * _HOST_CHECK_NOISE + 1
    pixels = bytearray(size)
    for y in range(_SIZE):
        for x in range(_SIZE):
            color = expected[(y >= _SIZE // 2) * 2 + (x >= _SIZE // 2)]
            offset = (y * _SIZE + x) * 3
            for c in range(3):
                value = color[c] + noise[offset + c] % span - _HOST_CHECK_NOISE
                pixels[offset + c] = min(255, max(0, value))
    image = Image.frombytes("RGB", (_SIZE, _SIZE), bytes(pixels))
    with io.BytesIO() as stream:
        image.save(stream, format="JPEG", quality=_HOST_CHECK_JPEG_QUALITY)
        return stream.getvalue()


def host_check() -> dict[str, object]:
    """Zero-cost cross-host determinism fingerprint for the PM to compare before spending.

    It regenerates the gray source and the eight vetted swatch PNGs exactly as the harness
    and the loader do, and encodes, decodes and measures one fixed noisy JPEG with the
    production metric. No provider, credential, configuration, ledger or file is touched.
    Every value under `comparable` (summarized by `comparison_sha256`) must be equal on the
    qualification host and on every host that will load the evidence. Equality is a
    necessary prerequisite, not proof of codec equivalence: the fixed samples can detect an
    encoder or decoder difference, but a live candidate may still decode differently, and
    the loader then refuses the evidence (fail closed).
    """

    def sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    jpeg = _host_check_candidate()
    with Image.open(io.BytesIO(jpeg)) as encoded:
        decoded_rgb = encoded.convert("RGB").tobytes()
    expected, counterfactual = slot_color_fractions(
        jpeg, _HOST_CHECK_CASE, _HOST_CHECK_DISTANCE, _SIZE * _SIZE, _HOST_CHECK_NONCE
    )
    comparable: dict[str, object] = {
        "check": HOST_CHECK_REVISION,
        "fixture_revision": FIXTURE_REVISION,
        "metric_revision": METRIC_REVISION,
        "source_png_sha256": sha(_fixture_image(None)),
        "swatch_png_sha256": {
            ",".join(str(level) for level in color): sha(_fixture_image(color))
            for color in VETTED_PALETTE
        },
        "jpeg_probe": {
            "nonce": _HOST_CHECK_NONCE,
            "case": _HOST_CHECK_CASE,
            "color_distance": _HOST_CHECK_DISTANCE,
            "jpeg_sha256": sha(jpeg),
            "decoded_rgb_sha256": sha(decoded_rgb),
            "expected_fractions": list(expected),
            "counterfactual_fractions": list(counterfactual),
        },
    }
    return {
        "comparison_sha256": _canonical_sha256(comparable),
        "comparable": comparable,
        "image_codecs": _image_codec_identity().model_dump(mode="json"),
        "platform": sys.platform,
        "provider_calls": 0,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """PM-only entry point. CPU/default suites never invoke provider work."""

    raw_arguments = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host-check",
        action="store_true",
        help=(
            "Print the zero-cost cross-host image determinism fingerprint and exit; takes no "
            "other option, needs no configuration or credential and makes no provider call"
        ),
    )
    parser.add_argument("--config")
    parser.add_argument(
        "--run-plan", help="Required project-local JSON options for a qualification run"
    )
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--output")
    parser.add_argument("--provision-ledger", action="store_true")
    parser.add_argument("--experiment", choices=("diagonal-two",))
    parser.add_argument("--max-calls", type=int)
    parser.add_argument("--allow-cloud", action="store_true")
    parser.add_argument("--color-distance", type=float)
    parser.add_argument("--minimum-fraction", type=float)
    parser.add_argument("--minimum-ab-margin", type=float)
    parser.add_argument(
        "--diagnostic-only",
        action="store_true",
        help=(
            "Spend the one reserve call after the completed five-call matrix using the same "
            "ledger; never mints capability"
        ),
    )
    parser.add_argument("--diagnostic", nargs=2, action="append", metavar=("CASE", "REASON"))
    args = parser.parse_args(raw_arguments)
    if args.host_check:
        if raw_arguments != ["--host-check"]:
            print("--host-check is a separate zero-cost step; pass it without other options.")
            return 1
        print(json.dumps(host_check(), indent=2, sort_keys=True))
        return 0
    if args.config is None:
        parser.error("--config is required unless --host-check is given")
    try:
        if args.provision_ledger:
            if (
                args.allow_cloud
                or args.output
                or args.diagnostic
                or args.diagnostic_only
                or args.run_plan
                or args.max_calls is not None
                or args.color_distance is not None
                or args.minimum_fraction is not None
                or args.minimum_ab_margin is not None
            ):
                raise GeminiReferenceError("provisioning is a separate no-cloud step")
            instance = provision_reference_ledger(
                load_runtime_settings(args.config, args.project_root), experiment=args.experiment
            )
            print(
                f"D2 canonical ledger provisioned (instance {instance}); no provider call made. "
                "Record this instance ID in tasks/STATUS.md."
            )
            return 0
        if not args.allow_cloud:
            raise GeminiReferenceError("reference qualification requires --allow-cloud")
        if args.run_plan is None:
            raise GeminiReferenceError("reference qualification requires --run-plan")
        # Legacy option names remain recognizable so mixed host-check/provision invocations
        # refuse clearly; a run's experiment choices come only from its validated plan.
        legacy = (
            "--output",
            "--experiment",
            "--max-calls",
            "--color-distance",
            "--minimum-fraction",
            "--minimum-ab-margin",
            "--diagnostic-only",
            "--diagnostic",
        )
        if any(argument.split("=", 1)[0] in legacy for argument in raw_arguments):
            raise GeminiReferenceError("qualification choices belong in --run-plan")
        options = load_reference_run_plan(args.project_root, args.run_plan)
        if not options.allow_cloud:
            raise GeminiReferenceError("reference run plan forbids cloud calls")
        resolved = load_runtime_settings(args.config, args.project_root)
        report = asyncio.run(run_reference_qualification(resolved, options))
    except (ValueError, OSError, RuntimeError):
        print("Gemini reference qualification refused or failed; inspect project-local evidence.")
        return 1
    print(
        f"Reference evidence: passed={report.passed}, "
        f"count={report.exercised_reference_count}, calls={len(report.calls)}"
    )
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

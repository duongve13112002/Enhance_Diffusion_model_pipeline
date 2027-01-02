"""Served Images Edit qualification report: hash scopes and the composition re-check.

R2 WP12-B2d (Codex review of WP12-B2c, high). A correction route to a managed
``editor-serve`` binds ``openai_images_edit_probe_v4`` capability evidence by its SHA-256,
and that evidence names the served qualification report by its SHA-256. Composition used to
stop there, so a report whose driver, endpoint or listener code had changed since the run
still composed. ``validate_served_report`` now re-reads the sibling report and requires:

* its bytes hash to the evidence's ``report_sha256`` (bounded, unique-key JSON);
* a known report kind (schema, test and listener mode) that passed live, whose listener
  mode is the listener's configured ``concurrency_mode`` (WP12-B2d QA P3-2);
* every implementation file digest, and the combined digest, equal to the current bytes
  of exactly that kind's file list;
* its interpreter, operating system, machine and distribution versions equal to the
  current environment's (``served_runtime_identity``, WP12-B2d QA P3-1);
* the route, the binding (apart from its own evidence path and digest, which are written
  after the report) and the managed listener it names equal to the current settings;
* the listener URL it served, and the served Images Edit advertisement, capacity and GPU
  lease configuration, equal to what the current listener settings produce (P3-1);
* the served capability identity and listener budget equal to the evidence's;
* the editor package identity of a FLUX.2 Klein or Qwen-Image-2.1 listener (layout,
  weight format, manifests and transformer digest) equal to the one its current
  settings configure, so GGUF evidence never qualifies a safetensors package (R2 P4a).

The report's ``profile`` digests are not compared (WP12-B2e decision): the operator binds
the evidence path and digest into that same profile after the report is written, which
changes both digests, and the profile also holds services that cannot change this route.
The fields that can change the served outcome are compared one by one instead.

Any difference fails closed with a precise reason. The hash-scope lists of both served
drivers live here, so this check never imports the drivers themselves.

Normal external runtimes have no project report; their evidence stays hash-bound only.
B3 external loopback bindings require the producer's TLS report, with the recorded
listener as provenance and the consumer's own configured outbound trust and key.
Evidence never crosses test and normal modes: the B3 qualifier marks the evidence it
publishes with ``loopback_test_security_schema``, and ``require_evidence_security_mode``
makes each consumer refuse the other mode from that digest-bound evidence itself.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import importlib.metadata
import json
import math
import platform
import re
import ssl
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded

from .config import (
    EDIT_EVIDENCE_PROJECTION_CONTEXT,
    WEELLM_EDITOR_BACKENDS,
    EditorSettings,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    ResolvedRuntimeSettings,
    binds_flux_global_projection,
    normalize_listener_evidence_projection,
    project_service_secret_loader,
)
from .editor_contracts import EditorCapabilities
from .openai_images_editor import OpenAIImagesEditCapabilityEvidence
from .outbound_tls import client_verify, resolve_ca_bundle
from .paths import ProjectPaths
from .qualification_settings import QualificationCriteria, qualification_from_runtime
from .qwen_client import validate_base_url
from .safe_artifact_io import read_bounded_project_file
from .secrets import SecretLoadError

REPORT_NAME: Final = "images-edit-qualification.json"
# Protocol-bound parser limit of one served report.
MAX_REPORT_BYTES: Final = 4 * 1024 * 1024
# v2 (R2 WP12-B2): references, the size and reference refusals, maskless routes and the
# listener's WeeLLM budgets. v3 (R2 WP12-B2b): original and sent references, the reference
# prompt projection, the listener mode, and per-case worker timings and GPU peaks. v4 (R2
# WP12-B2d): the capped listener's live ``reference_too_large`` and
# ``reference_geometry_mismatch`` refusals, and the import-closed file list. v5 (R2
# WP12-B2e): the live ``reference_size_not_multiple`` refusal, every reference resized to
# the size multiple, and the compared runtime identity. v6 binds Git install provenance.
# v7 (R2 P4a, D3) records the listener's editor package identity. v8 (R3-MULTIREF-SIZE,
# decision 447) records the report's ``reference_size_policy``; a ``per_reference`` listener has
# no ``reference_geometry_mismatch`` refusal, so that case is required only under ``one_size``.
# v9 (R3-Q2-EDITOR, decision 449) makes the ``reference_mixed_sizes`` acceptance case a required,
# load-verified case of every ``per_reference`` report that has references.
MICRO_BATCH_REPORT_SCHEMA_VERSION: Final = "images_edit_served_qualification_v9"
MICRO_BATCH_REPORT_TEST: Final = "managed_images_edit_endpoint"
# v2 (R2 WP12-B2e): the compared runtime identity. v3 binds Git provenance. v4 (R2 P4a)
# records the listener's editor package identity. v5 (R3-MULTIREF-SIZE) records the policy. v6
# (R3-Q2-EDITOR) moves in step with the shared report builder; a capacity-one binding has no
# references, so the mixed-size case never applies to it.
CAPACITY_ONE_REPORT_SCHEMA_VERSION: Final = "images_edit_capacity_one_qualification_v6"
CAPACITY_ONE_REPORT_TEST: Final = "managed_images_edit_capacity_one_endpoint"
# Protocol-bound: TLS/key-aware B3 reports never use the anonymous normal schemas. Each
# is one version above its normal schema (R2 P4a, R3-MULTIREF-SIZE and R3-Q2-EDITOR moved both).
MICRO_BATCH_TLS_REPORT_SCHEMA_VERSION: Final = (
    "images_edit_served_qualification_v10_loopback_tls_v1"
)
CAPACITY_ONE_TLS_REPORT_SCHEMA_VERSION: Final = (
    "images_edit_capacity_one_qualification_v7_loopback_tls_v1"
)
# Protocol-bound case name of the mixed-size reference acceptance case (decision 449).
MIXED_REFERENCE_CASE: Final = "reference_mixed_sizes"
# Artifact-bound: the pinned Diffusers FLUX.2 Klein reference preprocessing floors each side to a
# multiple of ``vae_scale_factor * 2`` = 16 (``Flux2ImageProcessor`` default 16, built with
# ``vae_scale_factor * 2`` in ``pipeline_flux2_klein_inpaint.py``). A reference whose sides are
# multiples of it keeps its own size: no floor, so no crop; no padding because each reference
# is preprocessed on its own (the per-reference hook, decision 447).
FLUX_PIPELINE_SIZE_FLOOR: Final = 16
LOOPBACK_SERVED_SECURITY_SCHEMA: Final = "images_edit_loopback_security_v1"
# Protocol-bound: the FLUX.2 global-edit driver (decisions 299c, 300) has no TLS/key-aware
# variant and refuses loopback test security, so it has only this normal schema. v2
# (R3-MULTIREF-SIZE) records the reference size policy its shared report builder writes.
GLOBAL_EDIT_REPORT_SCHEMA_VERSION: Final = "flux2_global_edit_qualification_v2"
GLOBAL_EDIT_REPORT_TEST: Final = "managed_flux2_global_edit_endpoint"
# Protocol-bound: the served report's evidence type and passing flag.
_REPORT_EVIDENCE_TYPE: Final = "http_gpu_live"
# The binding fields written after the report (the evidence's own path and digest); every
# other binding field must equal the one the report recorded.
_EVIDENCE_BINDING_FIELDS: Final = frozenset(
    {"capability_evidence_path", "capability_evidence_sha256"}
)
# Protocol-bound: the served capability fields the evidence copies from the report.
_SERVED_IDENTITY_FIELDS: Final = ("capability_id", "backend_id", "model_revision")
# Safety-bound (WP12-B2e P3-1): the installed distributions whose versions a served report
# records and composition compares with the current environment. They are the compute,
# tokenizer, template, wire and validation libraries that the listener, the Images Edit
# adapter and the driver load; a change to any of them stales the report.
SERVED_RUNTIME_DISTRIBUTIONS: Final = (
    "torch",
    "torchvision",
    "torchao",
    "diffusers",
    "transformers",
    "tokenizers",
    "accelerate",
    "safetensors",
    "weellm",
    "gguf",
    "huggingface-hub",
    "jinja2",
    "openai",
    "httpx",
    "fastapi",
    "starlette",
    "uvicorn",
    "python-multipart",
    "pydantic",
    "pillow",
    "numpy",
)
# Safety-bound: the served runtime identity keys composition compares (the full platform
# string is provenance only: its OS build changes with every patch).
_RUNTIME_IDENTITY_KEYS: Final = ("python", "os", "machine")
# Artifact-bound: these two distributions are installed from immutable Git revisions in
# the selected project requirement profiles. Read the pins, never infer from versions.
_GIT_PIN_FILES: Final = {
    "weellm": "requirements-flux-private-eval.txt",
    "diffusers": "requirements-editor.txt",
}
_REQUIREMENTS_ROOT: Final = Path(__file__).resolve().parents[2]
# Protocol-bound: the configuration keys of a served ``gpu_lease`` snapshot; the other keys
# are counters of the run (acquired, waiting, held, timeouts, conflicts).
_GPU_LEASE_CONFIG_KEYS: Final = ("mode", "lease_timeout_seconds", "slot_gpu_ids")

# The micro-batch driver's hash scope: the driver, the served endpoint and its listener,
# the adapter and prompt projections it applies, and every project module they import or
# start, closed over imports and ``-m`` entry points with no exclusions (this includes
# other CLI commands, services and routes); ``tests/unit/test_evidence_hash_scopes.py``
# checks that the list equals that closure.
MICRO_BATCH_IMPLEMENTATION_FILES: Final = (
    "editor_reference_transfer.py",
    "editor_source_media.py",
    "qualification_settings.py",
    "flux2_image_backend.py",
    "flux2_operations.py",
    "image_generation.py",
    "image_generation_client.py",
    "reference_generation.py",
    "reference_dispatch.py",
    "images_edit_qualification.py",
    "images_edit_served_evidence.py",
    "images_edit_endpoint.py",
    "editor_service.py",
    "managed_service_server.py",
    "service_boundary.py",
    "openai_images_editor.py",
    "masking.py",
    "image_headers.py",
    "image_transfer.py",
    "call_limits.py",
    "language_tag.py",
    "licence_provenance.py",
    "method_registry.py",
    "editor_contracts.py",
    "editor_process.py",
    "editor_progress.py",
    "linux_process_ownership.py",
    "editor_worker.py",
    "editor_failure.py",
    "editor_worker_protocol.py",
    "concurrency.py",
    "local_editor.py",
    # R2 WP12-B2b: the reference downscale and the prompt projections this driver applies.
    "reference_downscale.py",
    "deterministic_composite.py",
    "flux_reference_prompt.py",
    "flux_correction_prompt.py",
    "flux_prompt_preflight.py",
    "prompt_contract.py",
    "prompt_budget.py",
    "flux_prompt_contract.py",
    "edit_compiler.py",
    # R2 WP12-B2c: the capped FLUX reference listener (decision 59) this driver serves, and
    # the prompt token guard the Images Edit adapter imports (decision 64).
    "private_flux_evaluation.py",
    "process_memory.py",
    "flux_prompt_tokens.py",
    "qwen_prompt_contract.py",
    "qwen_prompt_tokens.py",
    "qwen_condition_size.py",
    "qwen_condition_diagnostic.py",
    # R2 WP12-B2d: the rest of the import closure (the package init and every project
    # module these files import).
    "__init__.py",
    "owned_service_diagnostics.py",
    "owned_service_events.py",
    "windows_acl_adapter.py",
    "candidate_coordinator.py",
    "cli.py",
    "external_embedding_probe.py",
    "composite_transport.py",
    "config.py",
    "contracts.py",
    "csv_glossary.py",
    "correction_composition.py",
    "correction_pipeline.py",
    "keep_unchanged.py",
    "correction_production.py",
    "editor_artifacts.py",
    "editor_client.py",
    "editor_concurrency_smoke.py",
    "editor_model_packages.py",
    "editor_safetensors.py",
    # R2 P4a (D3): the package identity the served report records.
    "editor_package_identity.py",
    "editor_smoke.py",
    "external_openai_services.py",
    "flux2_artifacts.py",
    "flux2_editor.py",
    "flux2_private_http.py",
    "flux2_service_concurrency_smoke.py",
    "flux2_smoke.py",
    "global_edits.py",
    "gpu_lease.py",
    "gpu_ledger.py",
    "host_service_set.py",
    "local_filesystem.py",
    "os_file_locks.py",
    "model_artifacts.py",
    "model_memory_pass.py",
    "model_memory_stage.py",
    "openai_images_correction_route.py",
    "openai_transport_safety.py",
    "outbound_tls.py",
    "paths.py",
    "qwen21_artifacts.py",
    "qwen21_capacity_one.py",
    "qwen21_component_mapping.py",
    "qwen21_editor.py",
    "qwen21_qualification.py",
    "prompt_enhancement.py",
    "qwen_client.py",
    "qwen_smoke.py",
    "r1_cli_manifests.py",
    "references.py",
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
    "runtime_pins.py",
    "safe_artifact_io.py",
    "wait_limits.py",
    "word_boundaries.py",
    "sam3_contracts.py",
    "sam3_process_ownership.py",
    "secrets.py",
    "vlm_identity.py",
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
# The capacity-one driver of decision 56 binds its own file and the shared runner's
# (whose import closure already names qwen21_capacity_one.py).
CAPACITY_ONE_IMPLEMENTATION_FILES: Final = (
    "images_edit_capacity_one_qualification.py",
    *MICRO_BATCH_IMPLEMENTATION_FILES,
)


@dataclass(frozen=True, slots=True)
class ServedReportKind:
    """One served qualification kind: its report identity and hashed files."""

    listener_mode: str
    schema_version: str
    test: str
    implementation_files: tuple[str, ...]


MICRO_BATCH_REPORT_KIND: Final = ServedReportKind(
    listener_mode="micro_batch",
    schema_version=MICRO_BATCH_REPORT_SCHEMA_VERSION,
    test=MICRO_BATCH_REPORT_TEST,
    implementation_files=MICRO_BATCH_IMPLEMENTATION_FILES,
)
CAPACITY_ONE_REPORT_KIND: Final = ServedReportKind(
    listener_mode="capacity_one",
    schema_version=CAPACITY_ONE_REPORT_SCHEMA_VERSION,
    test=CAPACITY_ONE_REPORT_TEST,
    implementation_files=CAPACITY_ONE_IMPLEMENTATION_FILES,
)
# Decision 300: the mask-free FLUX.2 route is served by the micro-batch listener; its report
# binds the global-edit driver, the capacity-one driver it reuses and the shared runner.
GLOBAL_EDIT_IMPLEMENTATION_FILES: Final = tuple(
    # The driver parses its own report through the shared depth guard, which the
    # capacity-one files already hash; naming it keeps the scope's static-caller check honest.
    dict.fromkeys(
        (
            "qualification_settings.py",
            "flux2_global_edit_qualification.py",
            "json_depth.py",
            *CAPACITY_ONE_IMPLEMENTATION_FILES,
        )
    )
)
GLOBAL_EDIT_REPORT_KIND: Final = ServedReportKind(
    listener_mode="micro_batch",
    schema_version=GLOBAL_EDIT_REPORT_SCHEMA_VERSION,
    test=GLOBAL_EDIT_REPORT_TEST,
    implementation_files=GLOBAL_EDIT_IMPLEMENTATION_FILES,
)
_TLS_CAPABLE_REPORT_KINDS: Final = (MICRO_BATCH_REPORT_KIND, CAPACITY_ONE_REPORT_KIND)
SERVED_REPORT_KINDS: Final = (*_TLS_CAPABLE_REPORT_KINDS, GLOBAL_EDIT_REPORT_KIND)
TLS_SERVED_REPORT_KINDS: Final = tuple(
    ServedReportKind(kind.listener_mode, schema, kind.test, kind.implementation_files)
    for kind, schema in zip(
        _TLS_CAPABLE_REPORT_KINDS,
        (MICRO_BATCH_TLS_REPORT_SCHEMA_VERSION, CAPACITY_ONE_TLS_REPORT_SCHEMA_VERSION),
        strict=True,
    )
)


class ServedReportError(ValueError):
    """A served qualification report does not describe the current code or settings."""


# Test-fixture geometry of the mixed-size reference case: a landscape and a portrait
# uniform reference of 2x1 and 1x2 units, the unit being the least common multiple of the
# listener's size multiple and the pipeline floor, so no side is floored or refused.
_MIXED_REFERENCE_UNITS: Final = (2, 1)
_MIXED_REFERENCE_COUNT: Final = 2


def mixed_reference_case_required(
    policy: str | None, listener: LocalEditorSettings, binding_references: int
) -> bool:
    """Return whether a served report must carry the mixed-size reference case.

    It applies to a ``per_reference`` capped FLUX reference listener that serves, and whose
    binding sends, at least two references (one reference cannot differ in size from another);
    a ``one_size`` listener refuses mixed sizes, and an uncapped one has no policy.
    """

    return (
        policy == "per_reference"
        and binding_references >= _MIXED_REFERENCE_COUNT
        and listener.max_pixels_per_reference is not None
        and listener.reference_evaluation_enabled
        and listener.reference_hard_limit >= _MIXED_REFERENCE_COUNT
    )


def mixed_reference_sizes(size_multiple: int) -> tuple[tuple[int, int], tuple[int, int]]:
    """Return the (landscape, portrait) sent sizes of the mixed-size case."""

    unit = math.lcm(size_multiple, FLUX_PIPELINE_SIZE_FLOOR)
    long_side, short_side = (side * unit for side in _MIXED_REFERENCE_UNITS)
    return (long_side, short_side), (short_side, long_side)


def expected_reference_tensor_sizes(
    sizes: Sequence[tuple[int, int]],
) -> list[list[int]]:
    """Return each reference's own size floored to the pipeline's multiple (no pad, no crop)."""

    floor = FLUX_PIPELINE_SIZE_FLOOR
    return [[width // floor * floor, height // floor * floor] for width, height in sizes]


def _int_pair(value: Any) -> tuple[int, int] | None:
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(type(side) is int and side > 0 for side in value)
    ):
        return value[0], value[1]
    return None


def require_mixed_reference_case(
    cases: Any, *, size_multiple: int | None, cap: int | None
) -> Mapping[str, Any]:
    """Require exactly one well-formed, passing mixed-size reference case; return it.

    Decision 449, fail-closed: a landscape and a portrait reference, each side a multiple of
    the listener's size multiple and of the pipeline floor, each under the cap, an accepted
    request with a passing candidate check, and a recorded per-reference tensor size equal to
    both the floor of the own size and the own size itself (nothing padded or cropped). The
    tensor sizes are the driver's expectation from the sent sizes; the live tensor shape is
    checked in the GPU round.
    """

    if size_multiple is None or size_multiple < 1 or cap is None:
        raise ValueError("the mixed-size reference case has no listener geometry")
    found = [
        case
        for case in (cases if isinstance(cases, list) else ())
        if isinstance(case, Mapping) and case.get("case") == MIXED_REFERENCE_CASE
    ]
    if len(found) != 1:
        raise ValueError("it does not carry exactly one mixed-size reference case")
    case = found[0]
    raw = case.get("reference_sizes")
    pairs = [_int_pair(item) for item in raw] if isinstance(raw, list) else []
    if len(pairs) != 2 or any(pair is None for pair in pairs):
        raise ValueError("its mixed-size case does not record two reference sizes")
    sizes = [pair for pair in pairs if pair is not None]
    if sorted(width > height for width, height in sizes) != [False, True] or any(
        width == height for width, height in sizes
    ):
        raise ValueError("its mixed-size case is not one landscape and one portrait reference")
    if any(
        side % size_multiple or side % FLUX_PIPELINE_SIZE_FLOOR
        for width, height in sizes
        for side in (width, height)
    ):
        raise ValueError("its mixed-size case has a side the pipeline would floor")
    if any(width * height > cap for width, height in sizes):
        raise ValueError("its mixed-size case exceeds the listener's reference cap")
    tensors = expected_reference_tensor_sizes(sizes)
    if case.get("expected_reference_tensor_sizes") != tensors or tensors != [
        list(size) for size in sizes
    ]:
        raise ValueError("its mixed-size case records a tensor size other than the own size")
    if (
        case.get("status") != 200
        or case.get("reference_count") != 2
        or case.get("candidate_check_passed") is not True
        or case.get("size_multiple") != size_multiple
        or case.get("pipeline_size_floor") != FLUX_PIPELINE_SIZE_FLOOR
        or case.get("listener_reference_cap") != cap
    ):
        raise ValueError("its mixed-size case was not an accepted, checked request")
    return case


def require_loopback_served_transport(
    binding: OpenAIImagesEditorSettings, listener: LocalEditorSettings
) -> None:
    """Safety invariant: B3 qualification permits only keyed, literal-loopback HTTPS."""

    from urllib.parse import urlsplit

    api = listener.service
    for url in (binding.base_url, listener.base_url):
        parsed = urlsplit(url or "")
        if parsed.scheme != "https" or parsed.hostname not in {"127.0.0.1", "::1"}:
            raise ServedReportError("test qualification requires literal loopback HTTPS")
    if (
        binding.data_boundary != "self_hosted"
        or binding.allow_remote_endpoint
        or binding.service_api_key_file is None
        or binding.tls_ca_bundle_file is None
        or api is None
        or api.bind_host not in {"127.0.0.1", "::1"}
        or api.allow_remote_bind
        or api.proxy_headers_enabled
        or api.tls.mode != "service"
        or api.inbound_api_key_file is None
    ):
        raise ServedReportError("test qualification requires a loopback TLS listener and key")
    base = validate_base_url(binding.base_url, allow_remote_endpoint=False)
    if base != validate_base_url(listener.base_url or "", allow_remote_endpoint=False):
        raise ServedReportError("test qualification binding targets another listener")
    if urlsplit(base).port != api.port:
        raise ServedReportError("test qualification listener port differs")


# Protocol-bound: PEM certificate delimiters; the body is standard base64 of one DER value.
_PEM_CERTIFICATE_BLOCK: Final = re.compile(
    rb"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", re.DOTALL
)


def _pem_certificates_der(pem: bytes) -> set[bytes]:
    """Return the unique DER certificates a PEM bundle spells out; refuse malformed blocks."""

    if pem.count(b"-----BEGIN CERTIFICATE-----") != pem.count(b"-----END CERTIFICATE-----"):
        raise ServedReportError("test qualification CA bundle has an unbalanced certificate block")
    blocks = _PEM_CERTIFICATE_BLOCK.findall(pem)
    if len(blocks) != pem.count(b"-----BEGIN CERTIFICATE-----"):
        raise ServedReportError("test qualification CA bundle has an unbalanced certificate block")
    certificates: set[bytes] = set()
    for body in blocks:
        try:
            certificates.add(base64.b64decode(b"".join(body.split()), validate=True))
        except (binascii.Error, ValueError):
            raise ServedReportError(
                "test qualification CA bundle has a malformed certificate block"
            ) from None
    return certificates


def loopback_served_security_identity(
    resolved: ResolvedRuntimeSettings,
    binding: OpenAIImagesEditorSettings,
    listener: LocalEditorSettings,
    *,
    producer: bool = False,
) -> dict[str, Any] | None:
    """Bind trust and token identity without recording paths or private TLS keys.

    The producer uses the inbound key; the consumer uses its outbound key. Only the
    explicitly selected B3 context may load them. Both CA fields describe the qualifier's
    configured outbound trust bundle, not the listener certificate chain. The live TLS
    handshake verifies that chain. Reject bundles whose unique DER certificates differ
    from the verifying context's CA inventory; PEM order, wrapping and repetition of a
    valid CA do not affect identity.
    """

    mode = resolved.settings.loopback_test_security
    if mode is None:
        return None
    require_loopback_served_transport(binding, listener)
    try:
        loader = project_service_secret_loader(resolved)
        bundle = resolve_ca_bundle(
            resolved.project_paths,
            binding.tls_ca_bundle_file,
            forbidden_secret_root=resolved.service_credential_root,
        )
        context = client_verify(bundle)
    except (OSError, ValueError, SecretLoadError):
        raise ServedReportError(
            "test qualification TLS or credential context is unavailable"
        ) from None
    if not isinstance(context, ssl.SSLContext):
        raise ServedReportError("test qualification has no explicit verifying CA context")
    assert bundle is not None
    try:
        pem = bundle.read_bytes()
    except OSError:
        raise ServedReportError("test qualification CA bundle is unavailable") from None
    loaded = {bytes(cert) for cert in context.get_ca_certs(binary_form=True)}
    # Safety-bound: the unique certificates the bundle spells out must be exactly the unique
    # trust anchors the verifying context loaded. A repeated valid CA is the same trust set;
    # an omitted anchor (for example a CA:FALSE self-signed entry) is never silently dropped.
    if _pem_certificates_der(pem) != loaded:
        raise ServedReportError("test qualification CA bundle contains uncounted certificates")
    fingerprints = sorted({hashlib.sha256(cert).hexdigest() for cert in loaded})
    if not fingerprints:
        raise ServedReportError("test qualification CA bundle contains no trust anchors")
    assert listener.service is not None
    key_file = listener.service.inbound_api_key_file if producer else binding.service_api_key_file
    assert key_file is not None
    from .service_boundary import MIN_INBOUND_KEY_CHARACTERS, load_inbound_security

    try:
        if producer:
            security = load_inbound_security(
                resolved.project_paths,
                inbound_api_key_file=key_file,
                tls=listener.service.tls,
                credential_context=resolved,
            )
            assert security.api_key is not None
            key = security.api_key
        else:
            key = loader.load(key_file)
        if (
            len(key.value) < MIN_INBOUND_KEY_CHARACTERS
            # Protocol-bound: RFC 6750 b64token grammar, identical to service_boundary.
            or re.fullmatch(r"[A-Za-z0-9\-._~+/]+=*", key.value) is None
        ):
            raise ServedReportError("test qualification service key is invalid")
    except (RuntimeError, ValueError):
        raise ServedReportError(
            "test qualification service key or TLS material is unavailable"
        ) from None
    return {
        "mode": mode.mode,
        "service_id": listener.service.service_id,
        "base_url": validate_base_url(binding.base_url, allow_remote_endpoint=False),
        "ca_certificates_sha256": fingerprints,
        "service_key_sha256": hashlib.sha256(key.value.encode("utf-8")).hexdigest(),
    }


def loopback_served_security_report(
    resolved: ResolvedRuntimeSettings,
    binding: OpenAIImagesEditorSettings,
    listener: LocalEditorSettings,
) -> dict[str, Any] | None:
    """Record the independently loaded producer and qualifier-consumer identities."""

    consumer = loopback_served_security_identity(resolved, binding, listener)
    if consumer is None:
        return None
    producer = loopback_served_security_identity(resolved, binding, listener, producer=True)
    if producer != consumer:
        raise ServedReportError("test qualification producer and consumer identities differ")
    return {
        "schema_version": LOOPBACK_SERVED_SECURITY_SCHEMA,
        "producer": producer,
        "consumer": consumer,
    }


def tls_report_schema_version(normal_schema: str) -> str:
    """Map only the two owned normal report protocols to their B3 protocols."""

    for normal, tls in zip(_TLS_CAPABLE_REPORT_KINDS, TLS_SERVED_REPORT_KINDS, strict=True):
        if normal.schema_version == normal_schema:
            return tls.schema_version
    raise ServedReportError("unknown normal served report schema")


def require_evidence_security_mode(
    evidence: OpenAIImagesEditCapabilityEvidence, *, test_mode: bool
) -> None:
    """Safety invariant: capability evidence never crosses between test and normal modes.

    The B3 qualifier writes the security schema into the evidence it publishes, so the
    consumer decides from the digest-bound evidence itself, not from a sibling report that
    a normal external runtime may not have. A normal consumer refuses marked evidence and
    a test-mode consumer refuses unmarked evidence; historical normal evidence is unmarked.
    """

    marked = evidence.loopback_test_security_schema is not None
    if marked and evidence.loopback_test_security_schema != LOOPBACK_SERVED_SECURITY_SCHEMA:
        raise ServedReportError("its evidence names an unknown test security schema")
    if marked and not test_mode:
        raise ServedReportError("its evidence is loopback test evidence, not normal evidence")
    if test_mode and not marked:
        raise ServedReportError("its evidence is normal evidence, not loopback test evidence")


def _require_security_identity(
    report: Mapping[str, Any],
    context: ResolvedRuntimeSettings | None,
    binding: OpenAIImagesEditorSettings,
    listener: LocalEditorSettings,
    kind: ServedReportKind,
) -> bool:
    test_mode = (
        context is not None
        and getattr(context.settings, "loopback_test_security", None) is not None
    )
    security = report.get("loopback_test_security")
    if not test_mode:
        if "loopback_test_security" in report or kind in TLS_SERVED_REPORT_KINDS:
            raise ServedReportError("its test security identity is not configured")
        return False
    if kind not in TLS_SERVED_REPORT_KINDS:
        raise ServedReportError("test mode requires a TLS/key-aware report schema")
    assert context is not None
    if (
        not isinstance(security, Mapping)
        or set(security) != {"schema_version", "producer", "consumer"}
        or security.get("schema_version") != LOOPBACK_SERVED_SECURITY_SCHEMA
    ):
        raise ServedReportError("its test security schema is invalid")
    expected = loopback_served_security_identity(context, binding, listener)
    assert expected is not None
    for role in ("producer", "consumer"):
        recorded = security.get(role)
        if not isinstance(recorded, Mapping) or set(recorded) != set(expected):
            raise ServedReportError("its test security identity fields differ")
        for name, value in expected.items():
            if recorded[name] != value:
                raise ServedReportError(f"its test {role} {name} differs from the profile")
    if report.get("credential_loaded") is not True or report.get("cloud_called") is not False:
        raise ServedReportError("its test credential provenance is invalid")
    return True


def implementation_files_sha256(files: Sequence[str]) -> dict[str, str]:
    """Return each hash-scope file's SHA-256 (the report binds the exact code)."""

    here = Path(__file__).parent
    return {name: hashlib.sha256((here / name).read_bytes()).hexdigest() for name in files}


def implementation_sha256(files: Sequence[str]) -> str:
    """Bind the served endpoint, its scheduler and the driver, not mutable Git state."""

    digest = hashlib.sha256()
    here = Path(__file__).parent
    for name in files:
        digest.update(name.encode("ascii") + b"\0")
        digest.update((here / name).read_bytes() + b"\0")
    return digest.hexdigest()


def served_runtime_identity() -> dict[str, Any]:
    """Return the runtime identity a served report records and composition compares.

    The listener runs in the project environment (``editor_process.project_editor_python``)
    and ``correction-serve`` requires it too, so the current process sees the same
    installation. A distribution that is not installed is recorded as ``None``.
    """

    versions: dict[str, str | None] = {}
    for name in SERVED_RUNTIME_DISTRIBUTIONS:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    git_installs: dict[str, dict[str, str | bool]] = {}
    for name, filename in _GIT_PIN_FILES.items():
        try:
            requirement = (_REQUIREMENTS_ROOT / filename).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            raise ServedReportError(f"{name} pinned Git requirement is unavailable") from error
        matches = re.findall(
            rf"(?m)^{re.escape(name)}\s*@\s*git\+(https://\S+)@([0-9a-f]{{40}})\s*$",
            requirement,
        )
        if len(matches) != 1:
            raise ServedReportError(f"{name} has no unique pinned Git requirement")
        url, pinned_commit = matches[0]
        try:
            direct_url = importlib.metadata.distribution(name).read_text("direct_url.json")
            installed = (
                loads_bounded(direct_url, max_depth=MAX_STORED_JSON_DEPTH)
                if direct_url is not None
                else None
            )
        except (importlib.metadata.PackageNotFoundError, ValueError) as error:
            raise ServedReportError(f"{name} has no valid installed Git provenance") from error
        if not isinstance(installed, dict):
            raise ServedReportError(f"{name} has no installed Git provenance")
        vcs = installed.get("vcs_info")
        directory = installed.get("dir_info")
        if "vcs_info" in installed and "dir_info" in installed:
            raise ServedReportError(f"{name} Git installation mixes VCS and directory provenance")
        if "dir_info" in installed:
            if isinstance(directory, dict) and directory.get("editable") is True:
                raise ServedReportError(f"{name} editable Git installation is unsupported")
            raise ServedReportError(f"{name} Git installation lacks VCS provenance")
        commit = vcs.get("commit_id") if isinstance(vcs, dict) else None
        if (
            installed.get("url") != url
            or not isinstance(vcs, dict)
            or vcs.get("vcs") != "git"
            or not isinstance(commit, str)
            or not re.fullmatch(r"[0-9a-f]{40}", commit)
            or commit != pinned_commit
        ):
            raise ServedReportError(f"{name} Git installation differs from {filename}")
        git_installs[name] = {"commit": commit, "editable": False}
    return {
        "python": platform.python_version(),
        "os": platform.system(),
        "machine": platform.machine(),
        "distributions": versions,
        "git_installs": git_installs,
    }


def validate_loopback_external_served_report(
    *,
    resolved: ResolvedRuntimeSettings,
    evidence_path: Path,
    evidence: OpenAIImagesEditCapabilityEvidence,
    service_id: str | None,
    binding: OpenAIImagesEditorSettings,
) -> dict[str, Any]:
    """Validate B3 producer provenance without loading its private files on this host.

    The operator-selected evidence digest binds the recorded listener/service ID.
    Consumer route, endpoint, trust and token remain independently profile-controlled.
    This is an external service: no producer process or artifact ownership is inferred.
    """

    if resolved.settings.loopback_test_security is None:
        raise ServedReportError("external TLS report consumption requires test mode")
    report = _load_report(
        resolved.project_paths.root, evidence_path.with_name(REPORT_NAME), evidence
    )
    if _report_kind(report) not in TLS_SERVED_REPORT_KINDS:
        raise ServedReportError("test mode requires a TLS/key-aware report schema")
    try:
        # The report records ``edit_evidence_projection()``, not a full settings dump.
        listener = validate_json_bounded(
            LocalEditorSettings,
            json.dumps(report.get("listener")),
            max_depth=MAX_STORED_JSON_DEPTH,
            context=EDIT_EVIDENCE_PROJECTION_CONTEXT,
        )
    except (TypeError, ValueError):
        raise ServedReportError("its recorded listener settings are invalid") from None
    if listener.deployment_mode != "managed_local":
        raise ServedReportError("its producer is not a managed listener")
    from .openai_images_editor import managed_listener_budget

    if evidence.managed_listener_budget != managed_listener_budget(listener):
        raise ServedReportError("its recorded listener budget differs from the evidence")
    return validate_served_report(
        qualification=qualification_from_runtime(resolved),
        project_paths=resolved.project_paths,
        evidence_path=evidence_path,
        evidence=evidence,
        editor=resolved.settings.editor,
        service_id=service_id,
        binding=binding,
        listener=listener,
        credential_context=resolved,
    )


def validate_served_report(
    *,
    qualification: QualificationCriteria,
    project_paths: ProjectPaths,
    evidence_path: Path,
    evidence: OpenAIImagesEditCapabilityEvidence,
    editor: EditorSettings,
    service_id: str | None,
    binding: OpenAIImagesEditorSettings,
    listener: LocalEditorSettings,
    credential_context: ResolvedRuntimeSettings | None = None,
) -> dict[str, Any]:
    """Require the evidence's sibling report to describe the current code and settings.

    ``service_id`` and ``binding`` are the composed route and its binding (``None`` for
    the shared ``editor.openai_images`` binding); ``listener`` is the managed listener
    behind the binding's URL. Returns the parsed report.
    """

    report = _load_report(project_paths.root, evidence_path.with_name(REPORT_NAME), evidence)
    kind = _report_kind(report)
    if (
        credential_context is not None
        and credential_context.project_paths.root != project_paths.root
    ):
        raise ServedReportError("its credential context belongs to another project")
    test_mode = _require_security_identity(report, credential_context, binding, listener, kind)
    require_evidence_security_mode(evidence, test_mode=test_mode)
    if kind.listener_mode != listener.concurrency_mode:
        # The hash scope follows the listener this profile runs, not the report's claim.
        raise ServedReportError("its listener mode is not the listener's concurrency mode")
    if (kind == GLOBAL_EDIT_REPORT_KIND) != binds_flux_global_projection(binding, listener):
        # The global-edit kind qualifies only the mask-free FLUX projection, and that
        # projection accepts no other kind: neither report stands in for the other.
        raise ServedReportError("its report kind does not match the route's mask-free projection")
    _require_current_files(report, kind)
    _require_current_runtime(report)
    _require_route_identity(report, editor, service_id, binding, test_mode=test_mode)
    try:
        recorded_criteria = QualificationCriteria.model_validate(report.get("qualification"))
    except ValueError:
        raise ServedReportError("its qualification criteria are missing or invalid") from None
    if recorded_criteria != qualification:
        raise ServedReportError("its qualification criteria differ from the configured profile")
    mixed_required = (
        kind.listener_mode == "micro_batch"
        and kind != GLOBAL_EDIT_REPORT_KIND
        and mixed_reference_case_required(
            binding.reference_size_policy, listener, binding.max_reference_images
        )
    )
    cases = report.get("cases")
    if mixed_required:
        try:
            require_mixed_reference_case(
                cases,
                size_multiple=listener.source_size_multiple,
                cap=listener.max_pixels_per_reference,
            )
        except ValueError as error:
            raise ServedReportError(str(error)) from error
    elif isinstance(cases, list) and any(
        isinstance(case, Mapping) and case.get("case") == MIXED_REFERENCE_CASE for case in cases
    ):
        # Fail closed: a route that does not qualify mixed sizes does not carry the case.
        raise ServedReportError("it carries a mixed-size reference case the route does not qualify")
    recorded_listener = report.get("listener")
    if not isinstance(recorded_listener, Mapping):
        raise ServedReportError("it recorded no listener settings")
    recorded_listener = normalize_listener_evidence_projection(recorded_listener)
    current_listener = normalize_listener_evidence_projection(listener)
    if test_mode:
        recorded_listener = _without_security_paths(recorded_listener)
        current_listener = _without_security_paths(current_listener)
    if recorded_listener != current_listener:
        raise ServedReportError("it was recorded with other listener settings")
    if listener.service is None or report.get("service_id") != listener.service.service_id:
        raise ServedReportError("it names another managed listener")
    if listener.base_url is None or report.get("service_base_url") != validate_base_url(
        listener.base_url, allow_remote_endpoint=True
    ):
        raise ServedReportError("it served another listener URL")
    budget = evidence.managed_listener_budget
    if report.get("managed_listener_budget") != (
        None if budget is None else budget.model_dump(mode="json")
    ):
        raise ServedReportError("its listener budget differs from the evidence")
    _require_package_identity(report, project_paths, listener)
    served = report.get("served")
    if not isinstance(served, Mapping):
        raise ServedReportError("its served capability differs from the evidence")
    capabilities = _served_capabilities(served, evidence, kind)
    _require_served_configuration(served, project_paths, listener, capabilities)
    return report


def served_package_identity(
    project_paths: ProjectPaths, listener: LocalEditorSettings
) -> dict[str, Any] | None:
    """Return the editor package identity a managed listener serves (``None`` for SDXL).

    R2 P4a (D3): a FLUX.2 Klein or Qwen-Image-2.1 listener records the package it loads,
    so a served report of one weight layout never qualifies another.
    """

    if listener.backend not in WEELLM_EDITOR_BACKENDS:
        return None
    # Imported on use, like the editor service below: it loads the adapter modules.
    from .editor_package_identity import PackageIdentityError, configured_package_identity

    try:
        return configured_package_identity(project_paths, listener).model_dump(mode="json")
    except PackageIdentityError as error:
        raise ServedReportError("the listener's package identity is unavailable") from error


def _require_package_identity(
    report: Mapping[str, Any], project_paths: ProjectPaths, listener: LocalEditorSettings
) -> None:
    if "package_identity" not in report:
        raise ServedReportError("it records no package identity")
    recorded = report["package_identity"]
    expected = served_package_identity(project_paths, listener)
    if expected is None or recorded is None:
        if recorded is not expected:
            raise ServedReportError("its package identity differs from the listener's")
        return
    if not isinstance(recorded, Mapping):
        raise ServedReportError("its package identity is not an object")
    if recorded.get("weight_format") != expected["weight_format"]:
        raise ServedReportError("its package weight format is not the listener's")
    if dict(recorded) != expected:
        raise ServedReportError("it names another package than the listener's")


def _load_report(
    project_root: Path, path: Path, evidence: OpenAIImagesEditCapabilityEvidence
) -> dict[str, Any]:
    try:
        encoded = read_bounded_project_file(
            path,
            max_bytes=MAX_REPORT_BYTES,
            project_root=project_root,
            expected_sha256=evidence.report_sha256,
        )
    except (OSError, ValueError) as error:
        raise ServedReportError(
            "it is missing, too large or not the report the evidence binds"
        ) from error
    try:
        payload = loads_bounded(
            encoded.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_json_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (UnicodeError, ValueError, RecursionError) as error:
        raise ServedReportError("it is not valid JSON") from error
    if not isinstance(payload, dict):
        raise ServedReportError("its root is not an object")
    if payload.get("passed") is not True or payload.get("evidence_type") != _REPORT_EVIDENCE_TYPE:
        raise ServedReportError("it is not a passing live report")
    return payload


def _report_kind(report: Mapping[str, Any]) -> ServedReportKind:
    identity = (report.get("schema_version"), report.get("test"), report.get("listener_mode"))
    for kind in (*SERVED_REPORT_KINDS, *TLS_SERVED_REPORT_KINDS):
        if identity == (kind.schema_version, kind.test, kind.listener_mode):
            return kind
    raise ServedReportError("its report kind or schema is not the current one")


def _require_current_files(report: Mapping[str, Any], kind: ServedReportKind) -> None:
    recorded = report.get("implementation_files")
    if not isinstance(recorded, Mapping) or set(recorded) != set(kind.implementation_files):
        raise ServedReportError("its implementation file list is not the current hash scope")
    current = implementation_files_sha256(kind.implementation_files)
    changed = sorted(name for name, digest in current.items() if recorded[name] != digest)
    if changed:
        raise ServedReportError("implementation files changed since it ran: " + ", ".join(changed))
    if report.get("implementation_sha256") != implementation_sha256(kind.implementation_files):
        raise ServedReportError("its implementation digest does not recompute")


def _require_current_runtime(report: Mapping[str, Any]) -> None:
    """Require the recorded runtime identity to equal the current environment's."""

    recorded = report.get("runtime")
    distributions = recorded.get("distributions") if isinstance(recorded, Mapping) else None
    current = served_runtime_identity()
    if not isinstance(recorded, Mapping) or not isinstance(distributions, Mapping):
        raise ServedReportError("it records no runtime identity")
    if set(distributions) != set(SERVED_RUNTIME_DISTRIBUTIONS):
        raise ServedReportError("its runtime distribution list is not the current one")
    git_installs = recorded.get("git_installs")
    if not isinstance(git_installs, Mapping) or set(git_installs) != set(_GIT_PIN_FILES):
        raise ServedReportError("it records no complete Git install provenance")
    changed = [key for key in _RUNTIME_IDENTITY_KEYS if recorded.get(key) != current[key]]
    changed += sorted(
        name for name, version in current["distributions"].items() if distributions[name] != version
    )
    changed += sorted(
        name for name, identity in current["git_installs"].items() if git_installs[name] != identity
    )
    if changed:
        raise ServedReportError("its runtime differs from the current one: " + ", ".join(changed))


def _require_route_identity(
    report: Mapping[str, Any],
    editor: EditorSettings,
    service_id: str | None,
    binding: OpenAIImagesEditorSettings,
    *,
    test_mode: bool = False,
) -> None:
    route_id = report.get("route_id")
    if type(route_id) is not str:
        raise ServedReportError("it names no route")
    own_binding = service_id is not None and service_id in editor.openai_images_routes
    if own_binding and route_id != service_id:
        raise ServedReportError("it qualified another route")
    if not own_binding and route_id in editor.openai_images_routes:
        # A shared binding is qualified through a route that has no binding of its own.
        raise ServedReportError("it qualified another route")
    resolved = editor.openai_images_for_route(route_id)
    if resolved is None:
        raise ServedReportError("its route is not an Images Edit route in this profile")
    current = _without_evidence_binding(binding.model_dump(mode="json"))
    recorded = report.get("binding")
    resolved_dump = _without_evidence_binding(resolved.model_dump(mode="json"))
    if test_mode:
        current = _without_security_paths(current)
        recorded = _without_security_paths(recorded)
        resolved_dump = _without_security_paths(resolved_dump)
    if (
        not isinstance(recorded, Mapping)
        or _without_evidence_binding(recorded) != current
        or resolved_dump != current
    ):
        raise ServedReportError("it was recorded with other binding settings")
    # The report's own top-level record must also match the binding it was qualified for.
    if (
        "reference_size_policy" not in report
        or report["reference_size_policy"] != resolved.reference_size_policy
    ):
        raise ServedReportError("it was recorded with another reference size policy")


def _served_capabilities(
    served: Mapping[str, Any], evidence: OpenAIImagesEditCapabilityEvidence, kind: ServedReportKind
) -> EditorCapabilities:
    """Parse the served capability strictly and require the evidence's identity.

    The global-edit kind records the listener's native capability; its evidence names the
    internal mask-free projection of that capability, which is derived exactly as the
    listener derives it (decision 300), so the identity is compared on the projection.
    """

    recorded = served.get("capabilities")
    if not isinstance(recorded, Mapping):
        raise ServedReportError("its served capability differs from the evidence")
    try:
        capabilities = validate_json_bounded(
            EditorCapabilities, json.dumps(recorded), max_depth=MAX_STORED_JSON_DEPTH
        )
    except ValueError as error:
        raise ServedReportError("its served capability is not a valid capability") from error
    identity = capabilities
    if kind == GLOBAL_EDIT_REPORT_KIND:
        # Imported on use, like the editor service: the projection lives with the adapters.
        from .flux2_operations import global_edit_capability

        identity = global_edit_capability(capabilities, reference_cap=0)
    if any(getattr(identity, name) != getattr(evidence, name) for name in _SERVED_IDENTITY_FIELDS):
        raise ServedReportError("its served capability differs from the evidence")
    return capabilities


def _require_served_configuration(
    served: Mapping[str, Any],
    project_paths: ProjectPaths,
    listener: LocalEditorSettings,
    capabilities: EditorCapabilities,
) -> None:
    """Require the served endpoint, capacity and GPU lease the listener settings produce.

    Each expected value comes from the function the managed listener itself calls
    (``managed_service_server.serve_editor_service``), applied to the current listener
    settings and the served capability, so no derivation is duplicated here.
    """

    # Imported on use: the editor service module loads every local adapter module, and
    # composition needs it only when it re-checks a managed listener.
    from .editor_service import editor_capacity_wire, editor_service_config_from_settings
    from .gpu_lease import slot_gpu_leases_from_settings
    from .images_edit_endpoint import ImagesEditEndpointConfig

    advertised = (
        None
        if listener.images_edit is None
        else ImagesEditEndpointConfig.from_settings(listener.images_edit).advertisement(
            capabilities
        )
    )
    if served.get("images_edit") != advertised:
        raise ServedReportError("its served Images Edit endpoint differs from the listener's")
    # editor_service_config_from_settings reads only ``resolved.settings.editor.local``.
    view = SimpleNamespace(settings=SimpleNamespace(editor=SimpleNamespace(local=listener)))
    try:
        capacity = editor_service_config_from_settings(view, capabilities=capabilities)
        leases = slot_gpu_leases_from_settings(
            project_paths,
            listener.gpu_sharing,
            gpu_ids=listener.gpu_ids,
            worker_count=capacity.worker_count,
        )
    except (OSError, ValueError) as error:
        raise ServedReportError("the listener settings form no served configuration") from error
    if served.get("capacity") != editor_capacity_wire(capacity):
        raise ServedReportError("its served capacity differs from the listener's")
    recorded_lease = served.get("gpu_lease")
    expected_lease = None if leases is None else _lease_configuration(leases.snapshot())
    if recorded_lease is not None and not isinstance(recorded_lease, Mapping):
        raise ServedReportError("its served GPU lease differs from the listener's")
    if (None if recorded_lease is None else _lease_configuration(recorded_lease)) != expected_lease:
        raise ServedReportError("its served GPU lease differs from the listener's")


def _lease_configuration(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    return {key: snapshot.get(key) for key in _GPU_LEASE_CONFIG_KEYS}


def _without_evidence_binding(dump: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in dump.items() if key not in _EVIDENCE_BINDING_FIELDS}


def _without_security_paths(dump: Any) -> dict[str, Any]:
    """B3 fingerprints replace only credential/trust filenames, never other settings."""

    if not isinstance(dump, Mapping):
        raise ServedReportError("its test settings are not an object")
    result = {
        key: value
        for key, value in dump.items()
        if key not in {"tls_ca_bundle_file", "service_api_key_file"}
    }
    service = result.get("service")
    if isinstance(service, Mapping):
        service = {key: value for key, value in service.items() if key != "inbound_api_key_file"}
        tls = service.get("tls")
        if isinstance(tls, Mapping):
            service["tls"] = {
                key: value
                for key, value in tls.items()
                if key not in {"certificate_file", "private_key_file"}
            }
        result["service"] = service
    return result


def _unique_object(pairs: Iterable[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_json_constant(_: str) -> Any:
    raise ValueError("non-finite JSON constant")


__all__ = [
    "CAPACITY_ONE_IMPLEMENTATION_FILES",
    "CAPACITY_ONE_REPORT_KIND",
    "CAPACITY_ONE_REPORT_SCHEMA_VERSION",
    "CAPACITY_ONE_REPORT_TEST",
    "CAPACITY_ONE_TLS_REPORT_SCHEMA_VERSION",
    "FLUX_PIPELINE_SIZE_FLOOR",
    "GLOBAL_EDIT_IMPLEMENTATION_FILES",
    "GLOBAL_EDIT_REPORT_KIND",
    "GLOBAL_EDIT_REPORT_SCHEMA_VERSION",
    "GLOBAL_EDIT_REPORT_TEST",
    "LOOPBACK_SERVED_SECURITY_SCHEMA",
    "MAX_REPORT_BYTES",
    "MICRO_BATCH_IMPLEMENTATION_FILES",
    "MICRO_BATCH_REPORT_KIND",
    "MICRO_BATCH_REPORT_SCHEMA_VERSION",
    "MICRO_BATCH_REPORT_TEST",
    "MICRO_BATCH_TLS_REPORT_SCHEMA_VERSION",
    "MIXED_REFERENCE_CASE",
    "REPORT_NAME",
    "SERVED_REPORT_KINDS",
    "SERVED_RUNTIME_DISTRIBUTIONS",
    "TLS_SERVED_REPORT_KINDS",
    "ServedReportError",
    "ServedReportKind",
    "expected_reference_tensor_sizes",
    "implementation_files_sha256",
    "implementation_sha256",
    "loopback_served_security_identity",
    "loopback_served_security_report",
    "mixed_reference_case_required",
    "mixed_reference_sizes",
    "require_loopback_served_transport",
    "require_mixed_reference_case",
    "served_package_identity",
    "served_runtime_identity",
    "tls_report_schema_version",
    "validate_loopback_external_served_report",
    "validate_served_report",
]

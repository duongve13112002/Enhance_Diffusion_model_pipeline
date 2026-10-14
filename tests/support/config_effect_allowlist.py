"""Reviewed tables for the ignored-setting detector (decision 337(1), R-255).

Five tables, each row justified and each row re-verified by ``tests/unit/test_config_key_effect.py``
(a row for something that no longer exists, or that is no longer needed, fails the test):

* ``PARAMETER_HINTS``: parameter name -> class, for ``object``/``Any`` parameters that call-site
  inference cannot type.
* ``DERIVATIONS``: ``config.py`` or own-class functions that derive a runtime value from keys.
  A key read only inside one counts when runtime code calls the function and uses its output.
  Validators and normalisers never belong here (validation is not an effect).
* ``CONSUMER_MAPPINGS``: a key consumed through a chain the tracker cannot follow (deeper than
  one hop, or an untypable receiver); names the consuming function, which the test re-checks.
* ``EXEMPTIONS``: keys that are validated yet intentionally have no runtime read, or are known
  defects awaiting a fix (the ratchet baseline).
* ``PINS``: keys that are effective but pinned by a single-value ``Literal`` (decision 315 forbids
  pinning a user or deployment choice); an ignored pin is covered by its ``EXEMPTIONS`` row.

Exemption categories (``Exemption.category``):

``evidence-identity`` (artifact-bound identity), ``documented-unused-with-decision`` (evidence: the
decision number in ``tasks/DECISIONS_INDEX.md``), ``consumed-by-tool:<path>`` (a script or tool
outside ``src`` reads it), ``schema-pinned`` (a single-value ``Literal`` kept as a schema-bound
presence or protocol marker; evidence ``decisions|file|target``: decision numbers found in the
index, and the function that uses the marker), ``validation-gate`` (the config validator refuses a
configuration that would otherwise load, a safety effect; evidence ``file|validator|test``: the
validator that reads the key and the test that proves the refusal) and ``known-defect:<task-id>``
(the key is ignored today, or a pinned choice; the findings note lists it with file:line; the entry
is removed when the fix lands). A single-value ``Literal`` that is not ``schema-pinned`` or
artifact-bound is a ``known-defect`` (decision 315).
"""

from __future__ import annotations

from dataclasses import dataclass

SCHEMA_PINNED = "schema-pinned"
VALIDATION_GATE = "validation-gate"
EVIDENCE_IDENTITY = "evidence-identity"
TEST_ONLY_CATEGORIES = (
    SCHEMA_PINNED,
    VALIDATION_GATE,
    EVIDENCE_IDENTITY,
    "documented-unused-with-decision",
)
TOOL_PREFIX = "consumed-by-tool:"
DEFECT_PREFIX = "known-defect:"
DEFAULT_DEFECT_TASK = "R3-CONFIG-EFFECT-FOLLOWUP"
DEFAULT_DEFECT = DEFECT_PREFIX + DEFAULT_DEFECT_TASK

# Project convention (87 signatures): ``resolved: object`` parameters of config-derived helpers,
# narrowed inside by ``isinstance(resolved, ResolvedRuntimeSettings)`` or attribute access under
# ``# type: ignore[attr-defined]``. Every such parameter receives the resolved settings.
PARAMETER_HINTS: dict[str, tuple[str, str]] = {
    "resolved": (
        "image_correction.config.ResolvedRuntimeSettings",
        "project convention: helpers take the resolved runtime settings as ``object`` to avoid "
        "an import cycle with config.py",
    ),
}


# Loader roots beyond ``RuntimeSettings``: (label, module, class). Every root that a profile loader
# validates and that holds operational settings is scanned with the same rules.
EXTRA_ROOTS: tuple[tuple[str, str, str], ...] = (
    ("generation_http", "image_correction.generation_http_client", "GenerationHttpClientSettings"),
    ("host_service_set", "image_correction.host_service_set", "HostServiceSet"),
    ("label_round", "image_correction.preservation_label_kit", "LabelRoundConfig"),
    ("launcher", "image_correction.b3_cluster_smoke", "LauncherSettings"),
    ("sam_count_sweep", "image_correction.sam_count_sweep_profile", "SweepSettings"),
)

# Loaders that return ``ResolvedRuntimeSettings`` share the ``RuntimeSettings`` tree.
# Roots that were evaluated and are not scanned, each with the reason.
SKIPPED_ROOTS: tuple[tuple[str, str], ...] = (
    (
        "image_correction.knowledge_curator_import.CuratorImportProfile",
        "its keys populate the knowledge records the importer builds inside payload-named "
        "functions, which the tracker classes as evidence; a name-only judgement would be "
        "wrong either way, so it needs a reviewed mapping first (follow-up)",
    ),
    (
        "evaluation case manifests (tests/evaluation, runs/)",
        "data fixtures consumed by evaluation tools, not profile settings",
    ),
)


# Smoke and live-check scripts that live in ``src`` and exercise a service from outside. A read in
# one of them proves the script reports or forwards the key, not that the service honours it, so it
# never makes a key effective. Reviewed list: module -> reason (tests/CPU_GPU_TEST_PLAN.md).
TOOL_MODULES: tuple[tuple[str, str], ...] = tuple(
    (f"image_correction.{name}", "GPU or live smoke script that drives the service from outside")
    for name in (
        "dino_smoke",
        "editor_concurrency_smoke",
        "editor_smoke",
        "embedding_live_smoke",
        "flux2_reference_smoke",
        "flux2_service_concurrency_smoke",
        "flux2_smoke",
        "gemini_reference_smoke",
        "gemini_smoke",
        "qwen_smoke",
        "sam3_smoke",
    )
)


@dataclass(frozen=True)
class Derivation:
    function: str  # module.qualname, for example image_correction.config.resolve_runtime_settings
    reason: str


DERIVATIONS: tuple[Derivation, ...] = (
    Derivation(
        "image_correction.config.RequirementPlannerSettings.local_attempts",
        "local planner provider-call count from the chain; requirement_runtime passes it on",
    ),
    Derivation(
        "image_correction.claude_settings.ClaudeEscalationSettings.allows",
        "gate: decides whether a role may escalate; called by claude_client and claude_escalation",
    ),
    Derivation(
        "image_correction.claude_settings.ClaudeLedgerSettings.sqlite_policy",
        "builds the SQLite policy the Claude call ledger opens its database with",
    ),
    Derivation(
        "image_correction.config.AutomaticAddSettings.editor_placed_for",
        "per-route editor-placed answer; reached through CorrectionSettings.editor_placed_mode",
    ),
    Derivation(
        "image_correction.config.CorrectionSettings.editor_placed_mode",
        "decides whether an automatic ADD is placed by the editor (editor_placed_exterior, "
        "candidate_coordinator)",
    ),
    Derivation(
        "image_correction.config.CorrectionCandidatePolicySettings.route_chain",
        "ordered route chain every candidate coordinator and production entry iterates",
    ),
    Derivation(
        "image_correction.config.SqliteSettings.sqlite_policy",
        "builds the SQLite policy every ledger and store opens its database with",
    ),
    Derivation(
        "image_correction.config.CorrectionEditBatchingSettings.max_edits_for",
        "per-route edit cap used by reference_pass_execution when batching edits",
    ),
    Derivation(
        "image_correction.config.VisionSettings.replica_device_groups",
        "GPU placement of VLM replicas, consumed by qwen_service and host_service_set",
    ),
    Derivation(
        "image_correction.config.VisionSettings.request_parameters",
        "builds the sampling and thinking fields of every VLM request (qwen_client)",
    ),
    Derivation(
        "image_correction.config.loopback_test_security_identity",
        "identity the loopback smoke runs bind to",
    ),
    Derivation(
        "image_correction.config.resolve_runtime_settings",
        "resolves every configured path and component under the project root into "
        "ResolvedRuntimeSettings, which every runtime entry point consumes",
    ),
    Derivation(
        "image_correction.generation_registry.GenerationPipelineSettings.resolve_count",
        "image count a generation request resolves to (generation_pipeline)",
    ),
    Derivation(
        "image_correction.generation_registry.GenerationPipelineSettings.select_generator",
        (
            "selects the generator route (generation_pipeline, gemini_generator, "
            "image_generation_client)"
        ),
    ),
    Derivation(
        "image_correction.image_generation.FluxGenerationSettings.geometry_divisor",
        "pixel-grid multiple every generated size is validated against "
        "(image_generation, flux2_image_backend)",
    ),
    Derivation(
        "image_correction.image_generation.FluxGenerationSettings.guidance_policy",
        "selects distilled versus true-CFG request rules (image_generation, flux2_image_backend)",
    ),
    Derivation(
        "image_correction.image_generation.FluxGenerationSettings.seed_minimum",
        (
            "lowest seed a generation request may carry (image_generation, "
            "generation_pipeline_runtime)"
        ),
    ),
    Derivation(
        "image_correction.image_generation.GenerationEncodingSettings.parameters",
        "encoder parameters of generated images (flux2_image_backend, reference_generation)",
    ),
    Derivation(
        "image_correction.vlm_selection.VlmSelectionSettings.descriptor",
        "resolves the VLM provider descriptor used by prompt_enhancement and requirement_runtime",
    ),
)

# Reviewed consumer rows: (key identifier, consumer file relative to src, function qualname,
# reason, token). ``token`` is the name the function reads when it differs from the field name
# (empty: the field name). The test re-checks that the function exists and reads the name (an
# attribute, a literal, or, for a dynamic getattr, a name table in the consumer module or in the
# module that defines the settings class).
ConsumerRow = tuple[str, str, str, str, str]


def _mapping(
    file: str, function: str, reason: str, keys: tuple[str, ...], token: str = ""
) -> tuple[ConsumerRow, ...]:
    return tuple((key, file, function, reason, token) for key in keys)


CONSUMER_MAPPINGS: tuple[ConsumerRow, ...] = (
    *_mapping(
        "config.py",
        "resolve_runtime_settings",
        (
            "each root is read by name from the _MANAGED_PATHS table (getattr over settings.paths) "
            "and resolved under the project root"
        ),
        (
            "config.PathSettings.build_root",
            "config.PathSettings.cache_root",
            "config.PathSettings.model_root",
            "config.PathSettings.output_root",
            "config.PathSettings.secret_root",
            "config.PathSettings.temp_root",
            "config.PathSettings.wheelhouse_root",
        ),
    ),
    *_mapping(
        "config.py",
        "VisionSettings.request_parameters",
        (
            "each override is read by name through pick(<field>) with getattr and replaces the base"
            " VLM request parameter"
        ),
        (
            "config.VisionStageOverrides.max_output_tokens",
            "config.VisionStageOverrides.sampling_frequency_penalty",
            "config.VisionStageOverrides.sampling_min_p",
            "config.VisionStageOverrides.sampling_presence_penalty",
            "config.VisionStageOverrides.sampling_repetition_penalty",
            "config.VisionStageOverrides.sampling_seed",
            "config.VisionStageOverrides.sampling_stop",
            "config.VisionStageOverrides.sampling_temperature",
            "config.VisionStageOverrides.sampling_top_k",
            "config.VisionStageOverrides.sampling_top_p",
            "config.VisionStageOverrides.thinking",
            "config.VisionStageOverrides.thinking_budget_tokens",
        ),
    ),
    *_mapping(
        "claude_settings.py",
        "ClaudeEscalationSettings.allows",
        "the role switch is read by role name (getattr(self.roles, role)) by the escalation gate",
        (
            "claude_settings.ClaudeEscalationRoles.audit",
            "claude_settings.ClaudeEscalationRoles.count",
            "claude_settings.ClaudeEscalationRoles.planner",
            "claude_settings.ClaudeEscalationRoles.prompt_enhancement",
            "claude_settings.ClaudeEscalationRoles.verification",
        ),
    ),
    *_mapping(
        "claude_call_ledger.py",
        "ClaudeCallLedger.reserve",
        (
            "the per-role lifetime limit is read by role name (getattr(role_limits, role)) when a "
            "call is reserved"
        ),
        (
            "claude_settings.ClaudeRoleLimits.audit",
            "claude_settings.ClaudeRoleLimits.planner",
            "claude_settings.ClaudeRoleLimits.verification",
        ),
    ),
    *_mapping(
        "technical_verifier.py",
        "_verify_raw_candidate",
        (
            "settings -> TechnicalVerificationProfile -> TechnicalVerificationRequest (two hops); "
            "the request field decides the preservation gate here"
        ),
        (
            "config.CorrectionTechnicalVerificationSettings.max_outside_support_change_ratio",
            "config.CorrectionTechnicalVerificationSettings.max_protected_change_ratio",
            "config.CorrectionTechnicalVerificationSettings.outside_support_mode",
            "config.CorrectionTechnicalVerificationSettings.pixel_change_threshold",
        ),
    ),
    *_mapping(
        "result_gate.py",
        "_editor_placed_decision",
        (
            "settings -> EditorPlacedVerification.policy -> EditorPlacedGateInput.policy (two "
            "hops); the gate decides on it here"
        ),
        ("config.EditorPlacedSettings.pass_policy",),
        "policy",
    ),
    *_mapping(
        "qwen_client.py",
        "validate_base_url",
        (
            "settings -> QwenClientConfig.allow_remote_endpoint -> validate_base_url parameter; the"
            " client refuses a remote endpoint here"
        ),
        ("config.VisionSettings.allow_remote_endpoint",),
    ),
    *_mapping(
        "verification_contracts.py",
        "VerificationProvenance.is_independent_from_planner",
        (
            "settings -> VisualVerifierSettings -> VerificationProvenance.independence_scope (two "
            "hops); trust is derived from it here"
        ),
        ("config.VerificationSettings.independence_scope",),
    ),
    *_mapping(
        "image_generation.py",
        "normalize_generation",
        "the profile default is read with getattr(settings, key) for the request defaults",
        ("image_generation.GenerationSettings.num_inference_steps",),
    ),
    *_mapping(
        "vlm_selection.py",
        "VlmSelectionSettings.descriptor",
        "the role is read by name (getattr(self.roles, STAGE_TO_ROLE[stage]))",
        (
            "vlm_selection.VlmRoleSelection.planner",
            "vlm_selection.VlmRoleSelection.prompt_enhancer",
        ),
    ),
    *_mapping(
        "config.py",
        "VlmDiagnosticStageProviders.provider_for",
        (
            "the stage provider is read by stage name (getattr(self, stage)); vlm_diagnostic routes"
            " on it"
        ),
        (
            "config.VlmDiagnosticStageProviders.audit",
            "config.VlmDiagnosticStageProviders.planner",
            "config.VlmDiagnosticStageProviders.verification",
        ),
    ),
)


@dataclass(frozen=True)
class Exemption:
    key: str  # KeyRef.ident, for example config.ExecutionSettings.allow_warm_pool
    category: str
    reason: str
    # ``single-literal`` (wire-schema), ``file|target[|token]`` (evidence-identity: the function or
    # module variable that must mention the token, default the field name), or a decision number.
    evidence: str = ""


def _exempt(
    category: str, reason: str, evidence: str, keys: tuple[str, ...]
) -> tuple[Exemption, ...]:
    return tuple(Exemption(key, category, reason, evidence) for key in keys)


# Tests that prove a validation gate: each runs the refusal under ``pytest.raises`` and names it.
_TESTS = "tests/unit/"
LISTENER_RULES_TEST = (
    _TESTS
    + "test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds"
)
DINO_LISTENER_TEST = _TESTS + "test_dino_service.py::test_remote_listener_refuses_plaintext"
CLIENT_URL_TEST = _TESTS + "test_auto_reference_config.py::test_client_url_refusals"
HTTP_CLIENT_TEST = (
    _TESTS
    + "test_generation_http_client.py::test_an_unsafe_or_incomplete_client_configuration_is_refused"
)
KNOWLEDGE_EMBEDDING_TEST = (
    _TESTS
    + "test_config_r1_edges.py::"
    + "test_external_embedding_profile_rejects_ambiguous_local_or_remote_identity"
)
BASE_URL_TEST = (
    _TESTS + "test_qwen_client.py::test_remote_endpoint_requires_explicit_authorization_and_https"
)
RETRIEVAL_TEST = (
    _TESTS + "test_external_openai_services.py::test_external_embedding_schema_fails_closed"
)
GENERATION_CLIENT_TEST = _TESTS + "test_image_generation.py::test_client_configuration_refusals"
_GEMINI_TESTS = _TESTS + "test_gemini_model_identities.py::"
GEMINI_APPROVAL_TEST = _GEMINI_TESTS + "test_gemini_model_id_must_be_both_approved_and_reviewed"
GEMINI_BLOCK_TEST = _GEMINI_TESTS + "test_a_declared_gemini_model_requires_the_approval_block"

GATE_REASON = (
    "the validator refuses the unsafe value at load, a safety effect; runtime never consults the "
    "key (a gate, not an effect)"
)


def _gates(owner: str, fields: str, validator: str, test: str) -> tuple[Exemption, ...]:
    return tuple(
        Exemption(f"{owner}.{name}", VALIDATION_GATE, GATE_REASON, f"{validator}|{test}")
        for name in fields.split()
    )


EXEMPTIONS: tuple[Exemption, ...] = (
    *_exempt(
        "evidence-identity",
        (
            "declared model/artifact identity bound into the generation listener digest; validated "
            "against the package, not a runtime input"
        ),
        "managed_service_server.py|generation_listener_digest",
        (
            "config.LocalEditorSettings.artifact_repository",
            "config.LocalEditorSettings.model_family",
            "config.LocalEditorSettings.model_package_layout",
            "config.LocalEditorSettings.model_package_support_status",
            "config.LocalEditorSettings.model_primary_format",
            "config.LocalEditorSettings.model_quantization_profile",
            "config.LocalEditorSettings.model_source_key_convention",
            "config.LocalEditorSettings.model_task",
            "config.LocalEditorSettings.model_variant",
            "config.LocalEditorSettings.text_encoder_artifact_repository",
            "config.LocalEditorSettings.text_encoder_artifact_revision",
            "config.LocalEditorSettings.transformer_artifact_repository",
            "config.LocalEditorSettings.transformer_artifact_revision",
        ),
    ),
    *_exempt(
        "evidence-identity",
        (
            "Qwen-Image route artifact identity, bound whole into the generation listener digest "
            "(model_dump)"
        ),
        "managed_service_server.py|generation_listener_digest|qwen_image",
        (
            "config.QwenImageRouteSettings.text_encoder_artifact_repository",
            "config.QwenImageRouteSettings.text_encoder_artifact_revision",
            "config.QwenImageRouteSettings.vae_artifact_repository",
            "config.QwenImageRouteSettings.vae_artifact_revision",
        ),
    ),
    *_exempt(
        "evidence-identity",
        "route identity field bound into the count qualification fingerprint",
        "count_qualification.py|ROUTE_VISION_FIELDS",
        (
            "config.VisionSettings.required_quantization_bits",
            "config.VisionSettings.weight_quantization",
        ),
    ),
    *_exempt(
        "evidence-identity",
        "service id recorded in the generation entry identity",
        "generation_entry.py|_identity",
        ("config.CorrectionServiceSettings.service_id",),
    ),
    *_exempt(
        "evidence-identity",
        "expected SAM provenance, compared as a whole object with the proposal's",
        (
            "reviewed_authorizations.py|ReviewedExecutionRegistry."
            "_validate_support_evidence|expected_sam_provenance"
        ),
        (
            "sam3_contracts.SamProvenance.backend",
            "sam3_contracts.SamProvenance.device",
            "sam3_contracts.SamProvenance.dtype",
            "sam3_contracts.SamProvenance.model_repository",
            "sam3_contracts.SamProvenance.model_revision",
            "sam3_contracts.SamProvenance.tf32",
            "sam3_contracts.SamProvenance.transformers_version",
        ),
    ),
    *_exempt(
        "evidence-identity",
        "FLUX prompt contract identity bound whole into the generation listener digest",
        "managed_service_server.py|generation_listener_digest|flux_prompt_contract",
        (
            "flux_prompt_contract.FluxPromptContract.chat_template_revision",
            "flux_prompt_contract.FluxPromptContract.files",
            "flux_prompt_contract.FluxPromptContract.repository",
            "flux_prompt_contract.FluxPromptContract.revision",
        ),
    ),
    *_exempt(
        "evidence-identity",
        (
            "approved provider identity descriptor; compared with the vision connection by "
            "require_supported"
        ),
        "vlm_selection.py|VlmProviderDescriptor.require_supported",
        (
            "vlm_selection.VlmProviderDescriptor.artifact_hashes",
            "vlm_selection.VlmProviderDescriptor.artifact_repository",
            "vlm_selection.VlmProviderDescriptor.artifact_revision",
            "vlm_selection.VlmProviderDescriptor.endpoint_mode",
            "vlm_selection.VlmProviderDescriptor.family",
            "vlm_selection.VlmProviderDescriptor.format",
            "vlm_selection.VlmProviderDescriptor.quantization",
            "vlm_selection.VlmProviderDescriptor.runtime_revision",
            "vlm_selection.VlmProviderDescriptor.task",
            "vlm_selection.VlmProviderDescriptor.variant",
        ),
    ),
    *_exempt(
        "evidence-identity",
        "Qwen prompt contract identity, compared whole with the editor capabilities",
        "editor_service.py|editor_service_from_settings|qwen_prompt_contract",
        (
            "qwen_prompt_contract.QwenPromptContract.processor_files_sha256",
            "qwen_prompt_contract.QwenPromptContract.processor_manifest_sha256",
            "qwen_prompt_contract.QwenPromptContract.processor_repository",
            "qwen_prompt_contract.QwenPromptContract.processor_revision",
        ),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "single-value Literal pin of a deployment choice, and nothing in src reads it "
            "(decision 315: source never pins a choice; R-255)"
        ),
        "",
        (
            "claude_settings.ClaudeSettings.max_attempts_per_call",
            "config.CorrectionCloudBudgetSettings.retry_ambiguous_outcomes",
            "config.ExecutionSettings.strategy",
            "config.KnowledgeIndexSettings.dense_backend",
            "config.KnowledgeIndexSettings.fusion_algorithm",
            "config.KnowledgeIndexSettings.lexical_backend",
            "config.KnowledgeStoreSettings.failed_import_blob_policy",
            "config.LocalEditorSettings.mask_white_means_edit",
            "config.OpenAIImagesEditorSettings.backend_extension_policy",
            "config.OpenAIImagesEditorSettings.model_license_acknowledgement",
            "config.OpenAIImagesEditorSettings.transport_retries",
            "config.PathSettings.project_root",
            "config.PolicySettings.generated_region_reinsert",
            "config.PolicySettings.reference_asset_paste",
            "config.VisionSettings.protocol",
            "config.VisionSettings.provider",
            "config.VisionSettings.transport_retries",
        ),
    ),
    *_exempt(
        SCHEMA_PINNED,
        (
            "wire route or revision of the OpenAI Images protocol: the Literal rejects a profile "
            "for another protocol revision (decision 315 keeps wire constants in source)"
        ),
        "315|external_openai_services.py|openai_images_config_from_settings",
        (
            "config.OpenAIImagesEditorSettings.endpoint_route",
            "config.OpenAIImagesEditorSettings.protocol_revision",
        ),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "no runtime read anywhere in src (not even an evidence or validator path outside "
            "config.py)"
        ),
        "",
        (
            "config.ModelSetupSettings.inference_local_only",
            "config.VisionServiceSettings.service_id",
            "config.VlmDiagnosticSettings.ledger_busy_timeout_ms",
            "config.WarmPoolSettings.approval_decision",
            "config.WarmPoolSettings.profile_label",
        ),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "read only by config validators: the profile refuses a bad value at load, but runtime "
            "never consults it"
        ),
        "",
        (
            "claude_settings.ClaudeEscalationBudget.max_calls_per_key_per_day",
            "claude_settings.ClaudeEscalationSettings.model_id",
            "claude_settings.ClaudeSettings.approved_model_ids",
            "config.CorrectionPreservationSettings.max_feather_pixel_passes",
            "config.DinoApiSettings.cleanup_timeout_seconds",
            "config.DinoSettings.fp16_proven_safe",
            "config.DinoSettings.modalities",
            "config.DinoSettings.unload_when_idle",
            "config.EditorServiceSelectionSettings.http_evidence_sha256",
            "config.EditorServiceSelectionSettings.tls_ca_bundle_file",
            "config.ExecutionSettings.gpu_count",
            "config.ExecutionSettings.resource_residency",
            "config.ExecutionSettings.save_artifacts",
            "config.KnowledgeEmbeddingSettings.allow_download",
            "config.KnowledgeEmbeddingSettings.unload_when_idle",
            "config.LocalEditorSettings.allow_warm_pool",
            "config.LocalEditorSettings.flux_reference_ceiling",
            "config.RequirementPlannerSettings.provider",
            "config.RetrievalSettings.device",
            "config.SegmentationSettings.allow_warm_pool",
            "config.SegmentationSettings.gpu_count",
            "generation_registry.GeminiGeneratorSettings.max_input_tokens",
            "generation_registry.GenerationPipelineSettings.host_class",
            "generation_registry.GeneratorBatchSettings.measured_binding_sha256",
            "generation_registry.GeneratorBatchSettings.measurement_sha256",
            "generation_registry.GeneratorBatchSettings.status",
            "generation_registry.GeneratorSettings.host_scope",
        ),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "single-value Literal pin of the offline-load choice; read only by the listener "
            "identity digest and the validator (decisions 315, 320(2); not an artifact identity)"
        ),
        "",
        (
            "config.LocalEditorSettings.local_files_only",
            "config.LocalEditorSettings.offline_only_startup",
        ),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        "read only to record evidence: changing it changes the evidence, not behaviour",
        "",
        ("config.SamCountRouteSettings.concept_copy_max_distance",),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "read only by config.py load-time verification (_verify_preservation_metrics); no "
            "runtime consumer"
        ),
        "",
        (
            "config.PreservationMetricCalibrationSettings.confidence",
            "config.PreservationMetricCalibrationSettings.manifest_path",
            "config.PreservationMetricCalibrationSettings.max_miss_rate_upper_bound",
            "config.PreservationMetricCalibrationSettings.pre_registration_path",
        ),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "idle timeout of the DINO service: no read in dino_*.py; only the unrelated embedding "
            "service reads its own field"
        ),
        "",
        ("config.DinoSettings.idle_timeout_seconds",),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "single-value Literal version marker that no code compares; no decision documents it "
            "as a presence marker, so it stays a defect until one does"
        ),
        "",
        ("host_service_set.HostServiceSet.schema_version",),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        "read only by its own validator (validate_host_id); no runtime consumer",
        "",
        ("host_service_set.HostServiceSet.host_id",),
    ),
    *_exempt(
        TOOL_PREFIX + "scripts/sam_count_sweep.py",
        "the sweep tool script reads the dump path and the dump size cap from the loaded profile",
        "",
        (
            "sam_count_sweep_profile.SweepSettings.dump",
            "sam_count_sweep_profile.SweepSettings.max_dump_bytes",
        ),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        "read only by the VlmSelectionSettings.references validator (registry key must equal "
        "provider_id); no runtime consumer",
        "",
        ("vlm_selection.VlmProviderDescriptor.provider_id",),
    ),
    *_exempt(
        "evidence-identity",
        (
            "declared model/artifact identity bound into the generation listener digest; validated "
            "against the package, not a runtime input"
        ),
        "managed_service_server.py|generation_listener_digest",
        (
            "config.LocalEditorSettings.artifact_revision",
            "config.LocalEditorSettings.weellm_revision",
        ),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "single-value Literal pin of the segmentation backend; only a smoke tool reads it "
            "(decision 315: no hard-wired route)"
        ),
        "",
        ("config.SegmentationSettings.backend",),
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "read only by a smoke script (gemini_reference_smoke); the planner service never "
            "consults it"
        ),
        "",
        ("config.RequirementPlannerSettings.gemini_reference_evidence_logical_call_limit",),
    ),
    *_gates(
        "config.CorrectionServiceSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|CorrectionServiceSettings.validate_boundary",
        LISTENER_RULES_TEST,
    ),
    *_gates(
        "config.DinoApiSettings",
        "proxy_headers_enabled",
        "config.py|DinoApiSettings.validate_boundary",
        LISTENER_RULES_TEST,
    ),
    *_gates(
        "config.DinoApiSettings",
        "allow_remote_bind",
        "config.py|DinoApiSettings.validate_boundary",
        DINO_LISTENER_TEST,
    ),
    *_gates(
        "config.KnowledgeApiSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|KnowledgeApiSettings.validate_boundary",
        LISTENER_RULES_TEST,
    ),
    *_gates(
        "config.ManagedEmbeddingApiSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|ManagedEmbeddingApiSettings.validate_boundary",
        LISTENER_RULES_TEST,
    ),
    *_gates(
        "config.VisionServiceSettings",
        "allow_remote_bind proxy_headers_enabled",
        "config.py|VisionServiceSettings.validate_listener",
        LISTENER_RULES_TEST,
    ),
    *_gates(
        "config.CorrectionReferenceKnowledgeSettings",
        "allow_remote_endpoint",
        "config.py|CorrectionReferenceKnowledgeSettings.validate_client",
        CLIENT_URL_TEST,
    ),
    *_gates(
        "config.GenerationDinoClientSettings",
        "allow_remote_endpoint",
        "config.py|GenerationDinoClientSettings.validate_client",
        CLIENT_URL_TEST,
    ),
    *_gates(
        "generation_http_client.GenerationHttpClientSettings",
        "allow_remote_endpoint",
        "generation_http_client.py|GenerationHttpClientSettings.validate_client",
        HTTP_CLIENT_TEST,
    ),
    *_gates(
        "config.KnowledgeEmbeddingSettings",
        "allow_remote_endpoint",
        "config.py|KnowledgeEmbeddingSettings.validate_provider",
        KNOWLEDGE_EMBEDDING_TEST,
    ),
    *_gates(
        "config.LocalEditorSettings",
        "allow_remote_endpoint",
        "config.py|LocalEditorSettings.validate_deployment_and_limits",
        BASE_URL_TEST,
    ),
    *_gates(
        "config.RetrievalSettings",
        "allow_remote_endpoint",
        "config.py|RetrievalSettings.validate_backend",
        RETRIEVAL_TEST,
    ),
    *_gates(
        "image_generation_client.GenerationClientSettings",
        "allow_remote_endpoint",
        "image_generation_client.py|GenerationClientSettings.endpoint",
        GENERATION_CLIENT_TEST,
    ),
    *_gates(
        "config.GeminiSettings",
        "approved_models",
        "config.py|RuntimeSettings.validate_gemini_model_identities",
        GEMINI_APPROVAL_TEST,
    ),
    *_gates(
        "config.RuntimeSettings",
        "gemini",
        "config.py|RuntimeSettings.validate_gemini_model_identities",
        GEMINI_BLOCK_TEST,
    ),
)


MARKER_REASON = (
    "wire, version or discriminator marker: the Literal rejects a profile written for another "
    "schema or protocol (decision 315 keeps wire constants in source)"
)

PINS: tuple[Exemption, ...] = (
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|cli.py|_doctor",
        ("config.RuntimeSettings.schema_version",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|reference_bundles.py|build_frozen_reference_bundle",
        ("config.KnowledgeBundleSettings.contract_version",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|knowledge_runtime.py|assemble_knowledge_runtime_settings",
        (
            "config.KnowledgeEmbeddingSettings.encoding_format",
            "config.KnowledgeEmbeddingSettings.endpoint_route",
            "config.KnowledgeEmbeddingSettings.protocol_revision",
        ),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|generation_http_client.py|HttpGenerationService.start",
        ("generation_http_client.GenerationHttpClientSettings.contract",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|generation_pipeline.py|GenerationPipelineService._resolve",
        (
            "generation_registry.GeminiGeneratorSettings.kind",
            "generation_registry.GeneratorSettings.kind",
        ),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|external_openai_services.py|openai_images_config_from_settings",
        ("config.OpenAIImagesEditorSettings.protocol",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|external_openai_services.py|embedding_config_from_settings",
        (
            "config.RetrievalSettings.encoding_format",
            "config.RetrievalSettings.endpoint_route",
            "config.RetrievalSettings.external_protocol",
            "config.RetrievalSettings.protocol_revision",
        ),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|editor_client.py|editor_client_config_from_settings",
        ("config.LocalEditorSettings.external_protocol",),
    ),
    *_exempt(
        SCHEMA_PINNED,
        MARKER_REASON,
        "315|config.py|loopback_test_security_identity",
        ("config.LoopbackTestSecuritySettings.mode",),
    ),
    Exemption(
        "config.RequirementPlannerSettings.enabled",
        SCHEMA_PINNED,
        (
            "presence marker of the planner chain: the old planner switches stay and must agree "
            "with it (decision 329); the profile states it so a disabled planner is refused"
        ),
        "329|correction_review_operator.py|_require_affirmative_relation_groups",
    ),
    *_exempt(
        DEFAULT_DEFECT,
        (
            "single-value Literal pin of a user or deployment choice (worker count, retry count, "
            "model, provider, geometry, offline mode, policy); runtime reads the one value, so "
            "it cannot be changed (decision 315; R-255)"
        ),
        "",
        (
            "config.CorrectionServiceSettings.server_workers",
            "config.CorrectionStoreSettings.recovery_policy",
            "config.DinoApiSettings.server_workers",
            "config.KnowledgeApiSettings.server_workers",
            "config.KnowledgeEmbeddingSettings.transport_retries",
            "config.LocalEditorSettings.weellm_cache_to_ram",
            "config.ManagedEmbeddingApiSettings.server_workers",
            "config.ManagedServiceApiSettings.server_workers",
            "config.RetrievalSettings.backend_extension_policy",
            "config.RetrievalSettings.transport_retries",
            "config.SegmentationSettings.local_files_only",
            "config.SegmentationSettings.offline_only_startup",
            "config.VisionServiceSettings.server_workers",
            "config.VlmDiagnosticSettings.data_boundary",
            "config.VlmDiagnosticSettings.provider",
            "config.VlmDiagnosticSettings.purpose",
            "image_generation.FluxGenerationSettings.guidance_mode",
        ),
    ),
)

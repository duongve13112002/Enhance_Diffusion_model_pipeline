# R3 config-effect findings: profile keys that nothing reads

Task R3-CONFIG-EFFECT (decision 337(1), CLAUDE.md section 5, R-255). Evidence class: **code inspection by a static AST scan plus the tracked test**; nothing here was run against a live service. Fixing the keys below is out of scope (follow-up `R3-CONFIG-EFFECT-FOLLOWUP`).

## Purpose and usage

`tests/unit/test_config_key_effect.py` fails when a key validated by `config.py` (or another scanned loader root) is never read by `src/` runtime code in a way that can change behaviour, unless `tests/support/config_effect_allowlist.py` carries a reviewed row for it. The scanner is `tests/support/config_effect_scan.py`; its own tests are `tests/unit/test_config_effect_scan.py`. The test is a ratchet: it also fails when a baseline row is stale (the key is now effective or gone), so fixing a defect forces removing its `known-defect` row and its line here.

Run: `python -m pytest tests/unit/test_config_key_effect.py` (about 25 s CPU; the scan runs once per module).

## What counts as an effect

| Read site | Counts |
|---|---|
| Ordinary runtime read through a receiver typed as the settings class | yes |
| Copied into a contract field or own attribute, destination read at runtime (one hop) | yes |
| Read in a reviewed derivation function (`DERIVATIONS`) that runtime code calls | yes |
| Reviewed consumer row (`CONSUMER_MAPPINGS`): chain deeper than one hop, or dynamic `getattr` | yes; the test re-checks the function and the name |
| Validator, normaliser or `__post_init__` | no (validation is not an effect) |
| Function whose name marks identity, digest, hash or serialization | no (evidence only) |
| Read into a local that is never used | no |
| Read inside a listed smoke script (`TOOL_MODULES`, 11 modules such as `qwen_smoke.py`) | no (the script drives the service; it is not the service) |
| Name-only match with another class | never |

## Result

* Scanned: 1403 keys in 138 model classes. Roots: the full `RuntimeSettings` tree (it also covers `load_service_settings` and `load_dino_service_settings`, which return `ResolvedRuntimeSettings`) plus `GenerationHttpClientSettings`, `HostServiceSet`, `LabelRoundConfig`, `LauncherSettings` and `SweepSettings`.
* Effective: 1269 (1029 direct runtime read, 138 one hop, 62 reviewed derivation, 40 reviewed consumer row).
* Not effective: 134, all explained: 66 `known-defect:R3-CONFIG-EFFECT-FOLLOWUP` (36 ignored, 30 ignored pins), 47 `evidence-identity`, 17 `validation-gate`, 2 `schema-pinned`, 2 `consumed-by-tool`. `documented-unused-with-decision` has no row. The retired `wire-schema` category is gone: its 30 rows became known defects (pinned choices) or `schema-pinned` markers.
* Single-value `Literal` pins: 82 keys in the scanned roots. 18 are `schema-pinned` markers, 8 are artifact-bound identity, the rest (56) are known defects. 26 of them are effective (runtime reads the one value) and sit in the `PINS` table; the other 30 are also never read and sit in `EXEMPTIONS`.
* Skipped roots: `knowledge_curator_import.CuratorImportProfile` (its keys populate the records the importer builds inside payload-named functions, which the scanner classes as evidence; that would be wrong here, so it needs a reviewed mapping first) and the evaluation case manifests (data, not settings).
* Mutation proof (scratch copy; commands in `tasks/R3_CONFIG_EFFECT_TASK.md`): each of `policy.allow_pose_change` and `execution.max_extra_vlm_calls` is read twice in `src`: once in `correction_runtime.py` (lines 2121 and 2118) and once in `qwen_smoke.py` (lines 544 and 553). Before `qwen_smoke.py` was classed as a tool, removing only the `correction_runtime.py` read left the test green, because the smoke script's read counted as runtime. With the smoke modules listed as tools, removing the `correction_runtime.py` read alone fails `test_every_key_is_effective_or_explained` and names the key.

## Known defects (92): ignored or pinned today

Read-site column: the first two sites the scanner found (kind in brackets). "Defined" is the field definition. An ignored key has no runtime consumer: changing it in a profile changes nothing at runtime, except that a validator may refuse it at load. A pinned key is read, but only ever holds one value, which decision 315 forbids for a user or deployment choice.

### no runtime read anywhere in src (not even an evidence or validator path outside config.py) (3)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.ModelSetupSettings.inference_local_only` | src/image_correction/config.py:755 | none |
| `config.VisionServiceSettings.service_id` | src/image_correction/config.py:891 | none |
| `config.VlmDiagnosticSettings.ledger_busy_timeout_ms` | src/image_correction/config.py:4173 | none |

### read only by config validators: the profile refuses a bad value at load, but runtime never consults it (24)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `claude_settings.ClaudeEscalationBudget.max_calls_per_key_per_day` | src/image_correction/claude_settings.py:309 | src/image_correction/claude_settings.py:317 (validator) |
| `claude_settings.ClaudeEscalationSettings.model_id` | src/image_correction/claude_settings.py:332 | src/image_correction/claude_settings.py:489 (validator); src/image_correction/claude_settings.py:491 (validator) |
| `claude_settings.ClaudeSettings.approved_model_ids` | src/image_correction/claude_settings.py:387 | src/image_correction/claude_client.py:529 (hop); src/image_correction/claude_settings.py:487 (validator) |
| `config.CorrectionPreservationSettings.max_feather_pixel_passes` | src/image_correction/config.py:5973 | src/image_correction/config.py:5988 (validator); src/image_correction/config.py:6747 (validator) |
| `config.DinoApiSettings.cleanup_timeout_seconds` | src/image_correction/config.py:4614 | src/image_correction/config.py:4640 (validator); src/image_correction/config.py:4642 (validator) |
| `config.DinoSettings.fp16_proven_safe` | src/image_correction/config.py:4661 | src/image_correction/dino_service.py:54 (hop); src/image_correction/dino_settings.py:77 (validator) |
| `config.DinoSettings.modalities` | src/image_correction/config.py:4657 | src/image_correction/dino_service.py:54 (hop); src/image_correction/dino_settings.py:40 (validator) |
| `config.DinoSettings.unload_when_idle` | src/image_correction/config.py:4682 | src/image_correction/dino_service.py:54 (hop); src/image_correction/dino_settings.py:31 (validator) |
| `config.EditorServiceSelectionSettings.http_evidence_sha256` | src/image_correction/config.py:3492 | src/image_correction/config.py:3560 (validator); src/image_correction/config.py:3564 (validator) |
| `config.EditorServiceSelectionSettings.tls_ca_bundle_file` | src/image_correction/config.py:3483 | src/image_correction/config.py:3533 (validator) |
| `config.ExecutionSettings.gpu_count` | src/image_correction/config.py:5161 | src/image_correction/config.py:5195 (validator); src/image_correction/config.py:5197 (validator) |
| `config.ExecutionSettings.save_artifacts` | src/image_correction/config.py:5171 | src/image_correction/config.py:8572 (validator); src/image_correction/correction_runtime.py:2119 (hop) |
| `config.KnowledgeEmbeddingSettings.allow_download` | src/image_correction/config.py:4291 | src/image_correction/config.py:4361 (validator); src/image_correction/config.py:4412 (validator) |
| `config.KnowledgeEmbeddingSettings.unload_when_idle` | src/image_correction/config.py:4307 | src/image_correction/config.py:4376 (validator); src/image_correction/config.py:4412 (validator) |
| `config.LocalEditorSettings.flux_reference_ceiling` | src/image_correction/config.py:2088 | src/image_correction/config.py:2573 (validator); src/image_correction/config.py:2588 (validator) |
| `config.RequirementPlannerSettings.provider` | src/image_correction/config.py:4068 | src/image_correction/config.py:8185 (validator) |
| `config.RetrievalSettings.device` | src/image_correction/config.py:5035 | src/image_correction/config.py:5104 (validator); src/image_correction/config.py:5112 (validator) |
| `config.SegmentationSettings.gpu_count` | src/image_correction/config.py:1478 | src/image_correction/config.py:1599 (validator); src/image_correction/config.py:1628 (validator) |
| `generation_registry.GeminiGeneratorSettings.max_input_tokens` | src/image_correction/generation_registry.py:425 | src/image_correction/generation_registry.py:445 (validator) |
| `generation_registry.GenerationPipelineSettings.host_class` | src/image_correction/generation_registry.py:463 | src/image_correction/generation_registry.py:498 (validator) |
| `generation_registry.GeneratorBatchSettings.measured_binding_sha256` | src/image_correction/generation_registry.py:223 | src/image_correction/generation_registry.py:238 (validator); src/image_correction/generation_registry.py:328 (validator) |
| `generation_registry.GeneratorBatchSettings.measurement_sha256` | src/image_correction/generation_registry.py:222 | src/image_correction/generation_registry.py:236 (validator) |
| `generation_registry.GeneratorBatchSettings.status` | src/image_correction/generation_registry.py:221 | src/image_correction/generation_registry.py:236 (validator); src/image_correction/generation_registry.py:238 (validator) |
| `generation_registry.GeneratorSettings.host_scope` | src/image_correction/generation_registry.py:301 | src/image_correction/generation_registry.py:497 (validator) |

### read only to record evidence: changing it changes the evidence, not behaviour (1)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.SamCountRouteSettings.concept_copy_max_distance` | src/image_correction/config.py:5636 | src/image_correction/config.py:5642 (validator); src/image_correction/count_qualification.py:1651 (evidence) |

### read only by config.py load-time verification (_verify_preservation_metrics); no runtime consumer (4)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.PreservationMetricCalibrationSettings.confidence` | src/image_correction/config.py:5873 | src/image_correction/config.py:9467 (config-internal) |
| `config.PreservationMetricCalibrationSettings.manifest_path` | src/image_correction/config.py:5868 | src/image_correction/config.py:9449 (config-internal) |
| `config.PreservationMetricCalibrationSettings.max_miss_rate_upper_bound` | src/image_correction/config.py:5872 | src/image_correction/config.py:9466 (config-internal) |
| `config.PreservationMetricCalibrationSettings.pre_registration_path` | src/image_correction/config.py:5871 | src/image_correction/config.py:9456 (config-internal) |

### idle timeout of the DINO service: no read in dino_*.py; only the unrelated embedding service reads its own field (1)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.DinoSettings.idle_timeout_seconds` | src/image_correction/config.py:4681 | src/image_correction/dino_service.py:54 (hop); src/image_correction/dino_settings.py:174 (hop) |

### read only by its own validator (validate_host_id); no runtime consumer (1)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `host_service_set.HostServiceSet.host_id` | src/image_correction/host_service_set.py:72 | none |

### read only by the VlmSelectionSettings.references validator (registry key must equal provider_id); no runtime consumer (1)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `vlm_selection.VlmProviderDescriptor.provider_id` | src/image_correction/vlm_selection.py:96 | src/image_correction/vlm_selection.py:273 (validator) |

### read only by a smoke script (gemini_reference_smoke); the planner service never consults it (1)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.RequirementPlannerSettings.gemini_reference_evidence_logical_call_limit` | src/image_correction/config.py:4087 | src/image_correction/gemini_reference_smoke.py:1435 (tool); src/image_correction/gemini_reference_smoke.py:1453 (tool) |

### Pinned and never read: single-value Literal pin of a deployment choice, and nothing in src reads it (decision 315: source never pins a choice; R-255) (26)

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `claude_settings.ClaudeSettings.max_attempts_per_call` | src/image_correction/claude_settings.py:394 | `Literal[1]`; src/image_correction/claude_client.py:529 (hop) |
| `config.CorrectionCloudBudgetSettings.retry_ambiguous_outcomes` | src/image_correction/config.py:6020 | `Literal[False]`; src/image_correction/candidate_coordinator.py:3052 (hop) |
| `config.ExecutionSettings.allow_warm_pool` | src/image_correction/config.py:5170 | `Literal[False]`; none |
| `config.ExecutionSettings.idle_grace_seconds` | src/image_correction/config.py:5169 | `Literal[0]`; none |
| `config.ExecutionSettings.resource_residency` | src/image_correction/config.py:5168 | `Literal['unload_when_idle']`; none |
| `config.ExecutionSettings.strategy` | src/image_correction/config.py:5159 | `Literal['dynamic_queue']`; none |
| `config.KnowledgeIndexSettings.dense_backend` | src/image_correction/config.py:4484 | `Literal['exact_cosine']`; src/image_correction/knowledge_runtime.py:292 (hop) |
| `config.KnowledgeIndexSettings.fusion_algorithm` | src/image_correction/config.py:4485 | `Literal['weighted_sum_v1']`; src/image_correction/knowledge_runtime.py:293 (hop) |
| `config.KnowledgeIndexSettings.lexical_backend` | src/image_correction/config.py:4480 | `Literal['sqlite_fts5']`; src/image_correction/knowledge_runtime.py:290 (hop) |
| `config.KnowledgeStoreSettings.failed_import_blob_policy` | src/image_correction/config.py:4257 | `Literal['retain_content_addressed']`; src/image_correction/knowledge_runtime.py:137 (hop) |
| `config.LocalEditorSettings.allow_warm_pool` | src/image_correction/config.py:2124 | `Optional[Literal[False]]`; src/image_correction/config.py:2656 (validator); src/image_correction/editor_concurrency_smoke.py:1010 (tool) |
| `config.LocalEditorSettings.idle_grace_seconds` | src/image_correction/config.py:2123 | `Optional[Literal[0]]`; src/image_correction/config.py:2655 (validator); src/image_correction/editor_concurrency_smoke.py:1009 (tool) |
| `config.LocalEditorSettings.mask_white_means_edit` | src/image_correction/config.py:2047 | `Literal[True]`; none |
| `config.LocalEditorSettings.resource_residency` | src/image_correction/config.py:2122 | `Optional[Literal['unload_when_idle']]`; src/image_correction/config.py:2654 (validator); src/image_correction/editor_concurrency_smoke.py:1008 (tool) |
| `config.OpenAIImagesEditorSettings.backend_extension_policy` | src/image_correction/config.py:3141 | `Literal['forbid']`; src/image_correction/external_openai_services.py:332 (hop) |
| `config.OpenAIImagesEditorSettings.model_license_acknowledgement` | src/image_correction/config.py:3088 | `Optional[Literal['flux-non-commercial-license']]`; src/image_correction/config.py:3353 (validator) |
| `config.OpenAIImagesEditorSettings.transport_retries` | src/image_correction/config.py:3140 | `Literal[0]`; src/image_correction/external_openai_services.py:331 (hop) |
| `config.PathSettings.project_root` | src/image_correction/config.py:742 | `Literal['.']`; none |
| `config.PolicySettings.generated_region_reinsert` | src/image_correction/config.py:5137 | `Literal[False]`; none |
| `config.PolicySettings.reference_asset_paste` | src/image_correction/config.py:5136 | `Literal[False]`; none |
| `config.SegmentationSettings.allow_warm_pool` | src/image_correction/config.py:1488 | `Literal[False]`; none |
| `config.SegmentationSettings.idle_grace_seconds` | src/image_correction/config.py:1487 | `Literal[0]`; none |
| `config.SegmentationSettings.resource_residency` | src/image_correction/config.py:1486 | `Literal['unload_when_idle']`; none |
| `config.VisionSettings.protocol` | src/image_correction/config.py:955 | `Literal['openai_chat_completions']`; none |
| `config.VisionSettings.provider` | src/image_correction/config.py:954 | `Literal['openai_compatible']`; none |
| `config.VisionSettings.transport_retries` | src/image_correction/config.py:1028 | `Literal[0]`; src/image_correction/qwen_client.py:1372 (hop) |

### Pinned and never read: single-value Literal pin of the offline-load choice; read only by the listener identity digest and the validator (decisions 315, 320(2); not an artifact identity) (2)

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `config.LocalEditorSettings.local_files_only` | src/image_correction/config.py:2045 | `Optional[Literal[True]]`; src/image_correction/config.py:2657 (validator) |
| `config.LocalEditorSettings.offline_only_startup` | src/image_correction/config.py:2046 | `Optional[Literal[True]]`; src/image_correction/config.py:2658 (validator) |

### Pinned and never read: single-value Literal version marker that no code compares; no decision documents it as a presence marker, so it stays a defect until one does (1)

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `host_service_set.HostServiceSet.schema_version` | src/image_correction/host_service_set.py:71 | `Literal['0.1']`; none |

### Pinned and never read: single-value Literal pin of the segmentation backend; only a smoke tool reads it (decision 315: no hard-wired route) (1)

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `config.SegmentationSettings.backend` | src/image_correction/config.py:1444 | `Literal['transformers_sam3']`; src/image_correction/sam3_smoke.py:342 (tool) |

### Pinned choice that runtime reads as a constant (26)

single-value Literal pin of a user or deployment choice (worker count, retry count, model, provider, geometry, offline mode, policy); runtime reads the one value, so it cannot be changed (decision 315; R-255).

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `config.CorrectionServiceSettings.server_workers` | src/image_correction/config.py:5243 | `Literal[1]`; src/image_correction/correction_production.py:1326 (runtime) |
| `config.CorrectionStoreSettings.recovery_policy` | src/image_correction/config.py:5345 | `Literal['pause_incomplete']`; src/image_correction/correction_runtime.py:2016 (runtime) |
| `config.DinoApiSettings.server_workers` | src/image_correction/config.py:4615 | `Literal[1]`; src/image_correction/dino_server.py:417 (runtime) |
| `config.GeminiEditorSettings.model` | src/image_correction/config.py:1728 | `Literal['gemini-3.1-flash-lite-image']`; src/image_correction/config.py:8588 (validator); src/image_correction/gemini_editor.py:800 (runtime) |
| `config.GeminiEditorSettings.output_resolution` | src/image_correction/config.py:1730 | `Literal[1024]`; src/image_correction/gemini_editor.py:815 (hop) |
| `config.GeminiEditorSettings.transport_retries` | src/image_correction/config.py:1744 | `Literal[0]`; src/image_correction/gemini_editor.py:802 (runtime) |
| `config.GeminiPlannerFallbackSettings.model` | src/image_correction/config.py:3989 | `Literal['gemini-3.1-flash-lite']`; src/image_correction/gemini_multimodal_protocol_probe.py:155 (runtime); src/image_correction/gemini_planner_protocol_probe.py:60 (runtime) |
| `config.GeminiPlannerFallbackSettings.transport_retries` | src/image_correction/config.py:3990 | `Literal[0]`; src/image_correction/gemini_multimodal_protocol_probe.py:157 (runtime); src/image_correction/gemini_planner_protocol_probe.py:62 (runtime) |
| `config.KnowledgeApiSettings.server_workers` | src/image_correction/config.py:4729 | `Literal[1]`; src/image_correction/knowledge_server.py:336 (runtime) |
| `config.KnowledgeEmbeddingSettings.transport_retries` | src/image_correction/config.py:4320 | `Optional[Literal[0]]`; src/image_correction/config.py:4388 (validator); src/image_correction/knowledge_runtime.py:251 (runtime) |
| `config.LocalEditorSettings.weellm_cache_to_ram` | src/image_correction/config.py:2067 | `Optional[Literal[False]]`; src/image_correction/config.py:2428 (config-internal); src/image_correction/config.py:2662 (validator) |
| `config.ManagedEmbeddingApiSettings.server_workers` | src/image_correction/config.py:4530 | `Optional[Literal[1]]`; src/image_correction/config.py:4559 (validator); src/image_correction/embedding_server.py:634 (runtime) |
| `config.ManagedServiceApiSettings.server_workers` | src/image_correction/config.py:679 | `Literal[1]`; src/image_correction/managed_service_server.py:443 (runtime) |
| `config.RetrievalSettings.backend_extension_policy` | src/image_correction/config.py:5055 | `Optional[Literal['forbid']]`; src/image_correction/config.py:5101 (validator); src/image_correction/external_openai_services.py:93 (runtime) |
| `config.RetrievalSettings.transport_retries` | src/image_correction/config.py:5054 | `Optional[Literal[0]]`; src/image_correction/config.py:5100 (validator); src/image_correction/external_openai_services.py:92 (runtime) |
| `config.SegmentationSettings.local_files_only` | src/image_correction/config.py:1455 | `Literal[True]`; src/image_correction/sam3_artifacts.py:76 (runtime); src/image_correction/sam3_parity.py:99 (runtime) |
| `config.SegmentationSettings.offline_only_startup` | src/image_correction/config.py:1456 | `Literal[True]`; src/image_correction/cli.py:943 (runtime); src/image_correction/sam3_artifacts.py:77 (runtime) |
| `config.VisionServiceSettings.server_workers` | src/image_correction/config.py:897 | `Literal[1]`; src/image_correction/vlm_gateway.py:612 (runtime) |
| `config.VlmDiagnosticSettings.data_boundary` | src/image_correction/config.py:4162 | `Literal['third_party']`; src/image_correction/vlm_diagnostic.py:1116 (runtime) |
| `config.VlmDiagnosticSettings.max_attempts_per_call` | src/image_correction/config.py:4171 | `Literal[1]`; src/image_correction/vlm_diagnostic.py:1107 (runtime); src/image_correction/vlm_diagnostic.py:1242 (runtime) |
| `config.VlmDiagnosticSettings.model` | src/image_correction/config.py:4164 | `Literal['gemini-3.1-flash-lite']`; src/image_correction/vlm_diagnostic.py:1090 (runtime); src/image_correction/vlm_diagnostic.py:1138 (hop) |
| `config.VlmDiagnosticSettings.provider` | src/image_correction/config.py:4163 | `Literal['gemini_developer_api']`; src/image_correction/vlm_diagnostic.py:1117 (runtime) |
| `config.VlmDiagnosticSettings.purpose` | src/image_correction/config.py:4161 | `Literal['evaluation_only']`; src/image_correction/vlm_diagnostic.py:1115 (runtime) |
| `config.VlmDiagnosticSettings.transport_retries` | src/image_correction/config.py:4170 | `Literal[0]`; src/image_correction/vlm_diagnostic.py:1106 (runtime) |
| `generation_registry.GeminiGeneratorSettings.model` | src/image_correction/generation_registry.py:396 | `Literal['gemini-3.1-flash-lite-image']`; src/image_correction/gemini_generator.py:104 (evidence); src/image_correction/gemini_generator.py:205 (runtime) |
| `image_generation.FluxGenerationSettings.guidance_mode` | src/image_correction/image_generation.py:283 | `Literal['distilled']`; src/image_correction/image_generation.py:290 (config-internal) |

Groups to read first:

* Pinned choices: `strategy`, `allow_warm_pool`, `idle_grace_seconds`, `resource_residency`, every `transport_retries`, `server_workers`, model and provider pins and `max_attempts_per_call` break decision 315 and 320(2). They are the largest group.
* No read at all (3): `inference_local_only`, `VisionServiceSettings.service_id`, `VlmDiagnosticSettings.ledger_busy_timeout_ms`.
* Validator-only, shape or consistency only: the keys that stay defects because the validator checks the value against itself or another field, not a safety boundary.
* Smoke-script only (1) and evidence only (1): see their tables.
* Load-time only (4): `PreservationMetricCalibrationSettings.*`.

## Validation gates (17)

A `validation-gate` key is read only by a config validator that refuses a configuration which would otherwise load: a network-exposure permission (`allow_remote_bind`, `proxy_headers_enabled`, `allow_remote_endpoint`). That refusal is the safety effect. The test checks that the named validator is a method of the key's own class, that it reads the key, that the scan sees that read, and that the named test function exists and runs `pytest.raises` with the key's name in its source. A key validated only against its own shape or against another field stays a known defect: `DinoApiSettings.cleanup_timeout_seconds`, `ExecutionSettings.gpu_count`, `SegmentationSettings.gpu_count`, `KnowledgeEmbeddingSettings.allow_download` and `unload_when_idle` (a validator pin of a deployment choice, decision 315) and the rest of the validator-only table.

| Key | Validator | Proving test |
|---|---|---|
| `config.CorrectionReferenceKnowledgeSettings.allow_remote_endpoint` | src/image_correction/config.py:6169 (`CorrectionReferenceKnowledgeSettings.validate_client`) | `tests/unit/test_auto_reference_config.py::test_client_url_refusals` |
| `config.CorrectionServiceSettings.allow_remote_bind` | src/image_correction/config.py:5274 (`CorrectionServiceSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.CorrectionServiceSettings.proxy_headers_enabled` | src/image_correction/config.py:5274 (`CorrectionServiceSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.DinoApiSettings.allow_remote_bind` | src/image_correction/config.py:4631 (`DinoApiSettings.validate_boundary`) | `tests/unit/test_dino_service.py::test_remote_listener_refuses_plaintext` |
| `config.DinoApiSettings.proxy_headers_enabled` | src/image_correction/config.py:4631 (`DinoApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.GenerationDinoClientSettings.allow_remote_endpoint` | src/image_correction/config.py:6566 (`GenerationDinoClientSettings.validate_client`) | `tests/unit/test_auto_reference_config.py::test_client_url_refusals` |
| `config.KnowledgeApiSettings.allow_remote_bind` | src/image_correction/config.py:4751 (`KnowledgeApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.KnowledgeApiSettings.proxy_headers_enabled` | src/image_correction/config.py:4751 (`KnowledgeApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.KnowledgeEmbeddingSettings.allow_remote_endpoint` | src/image_correction/config.py:4355 (`KnowledgeEmbeddingSettings.validate_provider`) | `tests/unit/test_config_r1_edges.py::test_external_embedding_profile_rejects_ambiguous_local_or_remote_identity` |
| `config.LocalEditorSettings.allow_remote_endpoint` | src/image_correction/config.py:2555 (`LocalEditorSettings.validate_deployment_and_limits`) | `tests/unit/test_qwen_client.py::test_remote_endpoint_requires_explicit_authorization_and_https` |
| `config.ManagedEmbeddingApiSettings.allow_remote_bind` | src/image_correction/config.py:4549 (`ManagedEmbeddingApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.ManagedEmbeddingApiSettings.proxy_headers_enabled` | src/image_correction/config.py:4549 (`ManagedEmbeddingApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.RetrievalSettings.allow_remote_endpoint` | src/image_correction/config.py:5086 (`RetrievalSettings.validate_backend`) | `tests/unit/test_external_openai_services.py::test_external_embedding_schema_fails_closed` |
| `config.VisionServiceSettings.allow_remote_bind` | src/image_correction/config.py:939 (`VisionServiceSettings.validate_listener`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.VisionServiceSettings.proxy_headers_enabled` | src/image_correction/config.py:939 (`VisionServiceSettings.validate_listener`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `generation_http_client.GenerationHttpClientSettings.allow_remote_endpoint` | src/image_correction/generation_http_client.py:169 (`GenerationHttpClientSettings.validate_client`) | `tests/unit/test_generation_http_client.py::test_an_unsafe_or_incomplete_client_configuration_is_refused` |
| `image_generation_client.GenerationClientSettings.allow_remote_endpoint` | src/image_correction/image_generation_client.py:66 (`GenerationClientSettings.endpoint`) | `tests/unit/test_image_generation.py::test_client_configuration_refusals` |

The listener rule (`validate_service_listener`, `src/image_correction/config.py:550`) is shared by five service classes, so one test proves the rule and each class row proves only that its validator reads the key. That is the limit of this check: it does not prove that a class validator still calls the shared rule; the class-specific tests in `tests/unit/` do that.

## Schema-pinned markers (18)

A single-value `Literal` is kept only when it is a schema-bound presence or protocol marker and a decision in `tasks/DECISIONS_INDEX.md` covers it. Decision 315 keeps wire constants in source ("only wire/parser, artifact and real integrity limits stay"); decision 329 keeps the old planner switches. The test checks the decision numbers against the index, that the field is a single-value `Literal`, and that the named function mentions the field.

| Key | Defined | Decisions | Function that uses it |
|---|---|---|---|
| `config.KnowledgeBundleSettings.contract_version` | src/image_correction/config.py:4507 | 315 | `build_frozen_reference_bundle` in `reference_bundles.py` |
| `config.KnowledgeEmbeddingSettings.encoding_format` | src/image_correction/config.py:4318 | 315 | `assemble_knowledge_runtime_settings` in `knowledge_runtime.py` |
| `config.KnowledgeEmbeddingSettings.endpoint_route` | src/image_correction/config.py:4310 | 315 | `assemble_knowledge_runtime_settings` in `knowledge_runtime.py` |
| `config.KnowledgeEmbeddingSettings.protocol_revision` | src/image_correction/config.py:4308 | 315 | `assemble_knowledge_runtime_settings` in `knowledge_runtime.py` |
| `config.LocalEditorSettings.external_protocol` | src/image_correction/config.py:2024 | 315 | `editor_client_config_from_settings` in `editor_client.py` |
| `config.LoopbackTestSecuritySettings.mode` | src/image_correction/config.py:6857 | 315 | `loopback_test_security_identity` in `config.py` |
| `config.OpenAIImagesEditorSettings.endpoint_route` | src/image_correction/config.py:3073 | 315 | `openai_images_config_from_settings` in `external_openai_services.py` |
| `config.OpenAIImagesEditorSettings.protocol` | src/image_correction/config.py:3071 | 315 | `openai_images_config_from_settings` in `external_openai_services.py` |
| `config.OpenAIImagesEditorSettings.protocol_revision` | src/image_correction/config.py:3072 | 315 | `openai_images_config_from_settings` in `external_openai_services.py` |
| `config.RequirementPlannerSettings.enabled` | src/image_correction/config.py:4067 | 329 | `_require_affirmative_relation_groups` in `correction_review_operator.py` |
| `config.RetrievalSettings.encoding_format` | src/image_correction/config.py:5048 | 315 | `embedding_config_from_settings` in `external_openai_services.py` |
| `config.RetrievalSettings.endpoint_route` | src/image_correction/config.py:5040 | 315 | `embedding_config_from_settings` in `external_openai_services.py` |
| `config.RetrievalSettings.external_protocol` | src/image_correction/config.py:5038 | 315 | `embedding_config_from_settings` in `external_openai_services.py` |
| `config.RetrievalSettings.protocol_revision` | src/image_correction/config.py:5039 | 315 | `embedding_config_from_settings` in `external_openai_services.py` |
| `config.RuntimeSettings.schema_version` | src/image_correction/config.py:7540 | 315 | `_doctor` in `cli.py` |
| `generation_http_client.GenerationHttpClientSettings.contract` | src/image_correction/generation_http_client.py:145 | 315 | `HttpGenerationService.start` in `generation_http_client.py` |
| `generation_registry.GeminiGeneratorSettings.kind` | src/image_correction/generation_registry.py:394 | 315 | `GenerationPipelineService._resolve` in `generation_pipeline.py` |
| `generation_registry.GeneratorSettings.kind` | src/image_correction/generation_registry.py:299 | 315 | `GenerationPipelineService._resolve` in `generation_pipeline.py` |

Candidates that are **not** markers because no decision documents them, so they stay defects: `VlmDiagnosticSettings.purpose` and `data_boundary` (the class docstring calls the arm diagnostic-only), `HostServiceSet.schema_version`, `LocalEditorSettings.mask_white_means_edit`, `PolicySettings.reference_asset_paste` and `generated_region_reinsert` (CLAUDE.md section 10 states the pixel-integrity rule; no decision number is cited in code) and `VisionSettings.protocol`. A decision that names one of them turns its row into `schema-pinned`.

## Exempt without a defect

* `evidence-identity` (47): declared model, artifact or prompt-contract identity that is bound into a digest or compared whole with the running component, for example `generation_listener_digest` (`src/image_correction/managed_service_server.py:528`) and `VlmProviderDescriptor.require_supported` (`src/image_correction/vlm_selection.py:127`). The test re-checks that the named function mentions the key. The single-value ones (`SamProvenance.*`, `QwenPromptContract.processor_repository` and `processor_revision`, `FluxPromptContract.chat_template_revision`, `LocalEditorSettings.model_package_support_status`) are immutable approved artifact identity, an allowed literal under CLAUDE.md section 5. `LocalEditorSettings.local_files_only` and `offline_only_startup` left this group: an offline-load choice is not an artifact identity.
* `validation-gate` (17) and `schema-pinned` (2 ignored, 16 effective): see their sections.
* `consumed-by-tool` (2): `SweepSettings.dump` and `SweepSettings.max_dump_bytes`, read by `scripts/sam_count_sweep.py:58-60`.

## Decisions applied (PM answers to the open questions)

1. **Single-value pins** are a defect (decision 315) unless the key is a `schema-pinned` marker with a cited decision or an artifact-bound identity. `test_every_single_value_literal_is_pinned_for_a_reason` fails on any single-value `Literal` key, effective or not, that has no reviewed row; a new pin therefore fails the test until it is made a profile choice or reviewed.
2. **Validator-only gates** are `validation-gate` only when the validator refuses an unsafe permission and a named test proves it; shape-only keys stay `known-defect`.
3. `allow_partial_result` and the warm pool are not in the mutation proof yet (your Q3 answer: you add them later).
4. Open for the PM: whether the wire constants that cite decision 315 (`protocol_revision`, `endpoint_route`, `encoding_format`, `schema_version`, `contract`, `kind`) are the "schema-bound presence or protocol marker" you meant; no decision names them one by one.

## Scanner limits

* A read whose receiver the tracker cannot type is `unresolved` and never counted (1432 such attribute reads, mostly generic names such as `name`, `size`, `path`, `status`). A key whose only reads are unresolved shows up as ignored and needs a reviewed consumer row; the 40 rows exist for such chains.
* Bulk copies `Dest(**src.model_dump())` and `Dest.model_validate(src.model_dump())` count as one hop per shared field name (387 recorded).
* Reads from `scripts/`, `tools/` and the frontend are outside the scan; they need `consumed-by-tool`.
* Only reads that can change behaviour count; whether the changed behaviour is the intended one is not decided here (schema validity never proves correctness).
* Not done: fixing any key; the `allow_partial_result` and warm-pool mutation proofs; Linux or CI timing of the scan.

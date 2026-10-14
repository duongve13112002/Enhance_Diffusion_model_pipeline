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

* Scanned: 1432 keys in 143 model classes. Roots: the full `RuntimeSettings` tree (it also covers `load_service_settings` and `load_dino_service_settings`, which return `ResolvedRuntimeSettings`) plus `GenerationHttpClientSettings`, `HostServiceSet`, `LabelRoundConfig`, `LauncherSettings` and `SweepSettings`.
* Effective: 1300 (1042 direct runtime read, 153 one hop, 65 reviewed derivation, 40 reviewed consumer row).
* Not effective: 132, all explained: 62 `known-defect:R3-CONFIG-EFFECT-FOLLOWUP` (41 ignored, 21 ignored pins), 47 `evidence-identity`, 19 `validation-gate`, 2 `schema-pinned`, 2 `consumed-by-tool`. `documented-unused-with-decision` has no row. The retired `wire-schema` category is gone: its 30 rows became known defects (pinned choices) or `schema-pinned` markers.
* Single-value `Literal` pins: 64 keys in the scanned roots. 18 are `schema-pinned` markers, 8 are artifact-bound identity, the rest (38) are known defects. 17 of them are effective (runtime reads the one value) and sit in the `PINS` table; the other 21 are also never read and sit in `EXEMPTIONS`.
* Merge update (batch `c2b90ee6`, R3-POLICY-CHOICES): the detector failed as designed on the merged tree. 9 `PINS` rows left (the Gemini and VLM-diagnostic `model`, `transport_retries`, `output_resolution` and `max_attempts_per_call` keys are no longer single-value `Literal`s) and 6 `known-defect` rows went stale because the keys became effective (`ExecutionSettings.allow_warm_pool` and `idle_grace_seconds`; the `idle_grace_seconds` and `resource_residency` of `LocalEditorSettings` and `SegmentationSettings`). Newly classified: `RuntimeSettings.gemini` and `GeminiSettings.approved_models` (`validation-gate`, see below), `WarmPoolSettings.approval_decision` and `profile_label` (`known-defect`, no read), `RequirementPlannerSettings.chain` and `PlannerChainMember.member` and `attempts` (effective through the new derivation `RequirementPlannerSettings.local_attempts`). Three keys left the pin groups because the merge made them non-pins and they are validator-only: `ExecutionSettings.resource_residency`, `LocalEditorSettings.allow_warm_pool` and `SegmentationSettings.allow_warm_pool`. The other new keys (`policy.allow_partial_result`, `execution.allow_warm_pool`, `idle_grace_seconds`, the `warm_pool` budgets, `vision.warm_footprint`, `vision.shutdown_timeout_seconds`, the generation permissions) are effective by a direct runtime read or one hop and need no row.
* Skipped roots: `knowledge_curator_import.CuratorImportProfile` (its keys populate the records the importer builds inside payload-named functions, which the scanner classes as evidence; that would be wrong here, so it needs a reviewed mapping first) and the evaluation case manifests (data, not settings).
* Mutation proof (scratch copy; commands in `tasks/R3_CONFIG_EFFECT_TASK.md`): each of `policy.allow_pose_change` and `execution.max_extra_vlm_calls` is read twice in `src`: once in `correction_runtime.py` (lines 2121 and 2118) and once in `qwen_smoke.py` (lines 544 and 553). Before `qwen_smoke.py` was classed as a tool, removing only the `correction_runtime.py` read left the test green, because the smoke script's read counted as runtime. With the smoke modules listed as tools, removing the `correction_runtime.py` read alone fails `test_every_key_is_effective_or_explained` and names the key. After the merge two more mutants were run the same way and both failed that test naming the key: `policy.allow_partial_result` (its only runtime read is `correction_runtime.py:2127`, replaced by `False`; the key becomes `ignored:validator`) and `execution.allow_warm_pool` (runtime reads `qwen_service.py:865` and `resources.py:998`, both replaced by `False`; the key becomes `ignored:validator`). The unmutated tree passes the same selection.

## Known defects (79): ignored or pinned today

Read-site column: the first two sites the scanner found (kind in brackets). "Defined" is the field definition. An ignored key has no runtime consumer: changing it in a profile changes nothing at runtime, except that a validator may refuse it at load. A pinned key is read, but only ever holds one value, which decision 315 forbids for a user or deployment choice.

### no runtime read anywhere in src (not even an evidence or validator path outside config.py) (5)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.ModelSetupSettings.inference_local_only` | src/image_correction/config.py:856 | none |
| `config.VisionServiceSettings.service_id` | src/image_correction/config.py:992 | none |
| `config.VlmDiagnosticSettings.ledger_busy_timeout_ms` | src/image_correction/config.py:4487 | none |
| `config.WarmPoolSettings.approval_decision` | src/image_correction/config.py:659 | none |
| `config.WarmPoolSettings.profile_label` | src/image_correction/config.py:660 | none |

### read only by config validators: the profile refuses a bad value at load, but runtime never consults it (27)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `claude_settings.ClaudeEscalationBudget.max_calls_per_key_per_day` | src/image_correction/claude_settings.py:309 | src/image_correction/claude_settings.py:317 (validator) |
| `claude_settings.ClaudeEscalationSettings.model_id` | src/image_correction/claude_settings.py:332 | src/image_correction/claude_settings.py:489 (validator); src/image_correction/claude_settings.py:491 (validator) |
| `claude_settings.ClaudeSettings.approved_model_ids` | src/image_correction/claude_settings.py:387 | src/image_correction/claude_client.py:529 (hop); src/image_correction/claude_settings.py:487 (validator) |
| `config.CorrectionPreservationSettings.max_feather_pixel_passes` | src/image_correction/config.py:6348 | src/image_correction/config.py:6363 (validator); src/image_correction/config.py:7133 (validator) |
| `config.DinoApiSettings.cleanup_timeout_seconds` | src/image_correction/config.py:4933 | src/image_correction/config.py:4959 (validator); src/image_correction/config.py:4961 (validator) |
| `config.DinoSettings.fp16_proven_safe` | src/image_correction/config.py:4980 | src/image_correction/dino_service.py:54 (hop); src/image_correction/dino_settings.py:77 (validator) |
| `config.DinoSettings.modalities` | src/image_correction/config.py:4976 | src/image_correction/dino_service.py:54 (hop); src/image_correction/dino_settings.py:40 (validator) |
| `config.DinoSettings.unload_when_idle` | src/image_correction/config.py:5001 | src/image_correction/dino_service.py:54 (hop); src/image_correction/dino_settings.py:31 (validator) |
| `config.EditorServiceSelectionSettings.http_evidence_sha256` | src/image_correction/config.py:3707 | src/image_correction/config.py:3775 (validator); src/image_correction/config.py:3779 (validator) |
| `config.EditorServiceSelectionSettings.tls_ca_bundle_file` | src/image_correction/config.py:3698 | src/image_correction/config.py:3748 (validator) |
| `config.ExecutionSettings.gpu_count` | src/image_correction/config.py:5486 | src/image_correction/config.py:5553 (validator); src/image_correction/config.py:5555 (validator) |
| `config.ExecutionSettings.resource_residency` | src/image_correction/config.py:5496 | src/image_correction/config.py:5517 (validator) |
| `config.ExecutionSettings.save_artifacts` | src/image_correction/config.py:5502 | src/image_correction/config.py:9144 (validator); src/image_correction/correction_runtime.py:2122 (hop) |
| `config.KnowledgeEmbeddingSettings.allow_download` | src/image_correction/config.py:4610 | src/image_correction/config.py:4680 (validator); src/image_correction/config.py:4731 (validator) |
| `config.KnowledgeEmbeddingSettings.unload_when_idle` | src/image_correction/config.py:4626 | src/image_correction/config.py:4695 (validator); src/image_correction/config.py:4731 (validator) |
| `config.LocalEditorSettings.allow_warm_pool` | src/image_correction/config.py:2305 | src/image_correction/config.py:2697 (config-internal); src/image_correction/config.py:2702 (config-internal) |
| `config.LocalEditorSettings.flux_reference_ceiling` | src/image_correction/config.py:2265 | src/image_correction/config.py:2786 (validator); src/image_correction/config.py:2801 (validator) |
| `config.RequirementPlannerSettings.provider` | src/image_correction/config.py:4343 | src/image_correction/config.py:8709 (validator) |
| `config.RetrievalSettings.device` | src/image_correction/config.py:5354 | src/image_correction/config.py:5423 (validator); src/image_correction/config.py:5431 (validator) |
| `config.SegmentationSettings.allow_warm_pool` | src/image_correction/config.py:1597 | src/image_correction/config.py:1774 (validator); src/image_correction/config.py:1798 (config-internal) |
| `config.SegmentationSettings.gpu_count` | src/image_correction/config.py:1584 | src/image_correction/config.py:1701 (validator); src/image_correction/config.py:1730 (validator) |
| `generation_registry.GeminiGeneratorSettings.max_input_tokens` | src/image_correction/generation_registry.py:425 | src/image_correction/generation_registry.py:456 (validator) |
| `generation_registry.GenerationPipelineSettings.host_class` | src/image_correction/generation_registry.py:474 | src/image_correction/generation_registry.py:509 (validator) |
| `generation_registry.GeneratorBatchSettings.measured_binding_sha256` | src/image_correction/generation_registry.py:222 | src/image_correction/generation_registry.py:237 (validator); src/image_correction/generation_registry.py:327 (validator) |
| `generation_registry.GeneratorBatchSettings.measurement_sha256` | src/image_correction/generation_registry.py:221 | src/image_correction/generation_registry.py:235 (validator) |
| `generation_registry.GeneratorBatchSettings.status` | src/image_correction/generation_registry.py:220 | src/image_correction/generation_registry.py:235 (validator); src/image_correction/generation_registry.py:237 (validator) |
| `generation_registry.GeneratorSettings.host_scope` | src/image_correction/generation_registry.py:300 | src/image_correction/generation_registry.py:508 (validator) |

### read only to record evidence: changing it changes the evidence, not behaviour (1)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.SamCountRouteSettings.concept_copy_max_distance` | src/image_correction/config.py:5999 | src/image_correction/config.py:6005 (validator); src/image_correction/count_qualification.py:1651 (evidence) |

### read only by config.py load-time verification (_verify_preservation_metrics); no runtime consumer (4)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.PreservationMetricCalibrationSettings.confidence` | src/image_correction/config.py:6248 | src/image_correction/config.py:10100 (config-internal) |
| `config.PreservationMetricCalibrationSettings.manifest_path` | src/image_correction/config.py:6243 | src/image_correction/config.py:10082 (config-internal) |
| `config.PreservationMetricCalibrationSettings.max_miss_rate_upper_bound` | src/image_correction/config.py:6247 | src/image_correction/config.py:10099 (config-internal) |
| `config.PreservationMetricCalibrationSettings.pre_registration_path` | src/image_correction/config.py:6246 | src/image_correction/config.py:10089 (config-internal) |

### idle timeout of the DINO service: no read in dino_*.py; only the unrelated embedding service reads its own field (1)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.DinoSettings.idle_timeout_seconds` | src/image_correction/config.py:5000 | src/image_correction/dino_service.py:54 (hop); src/image_correction/dino_settings.py:174 (hop) |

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
| `config.RequirementPlannerSettings.gemini_reference_evidence_logical_call_limit` | src/image_correction/config.py:4362 | src/image_correction/gemini_reference_smoke.py:1437 (tool); src/image_correction/gemini_reference_smoke.py:1455 (tool) |

### Pinned and never read: single-value Literal pin of a deployment choice, and nothing in src reads it (decision 315: source never pins a choice; R-255) (17)

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `claude_settings.ClaudeSettings.max_attempts_per_call` | src/image_correction/claude_settings.py:394 | `Literal[1]`; src/image_correction/claude_client.py:529 (hop) |
| `config.CorrectionCloudBudgetSettings.retry_ambiguous_outcomes` | src/image_correction/config.py:6396 | `Literal[False]`; src/image_correction/candidate_coordinator.py:3062 (hop) |
| `config.ExecutionSettings.strategy` | src/image_correction/config.py:5484 | `Literal['dynamic_queue']`; none |
| `config.KnowledgeIndexSettings.dense_backend` | src/image_correction/config.py:4803 | `Literal['exact_cosine']`; src/image_correction/knowledge_runtime.py:292 (hop) |
| `config.KnowledgeIndexSettings.fusion_algorithm` | src/image_correction/config.py:4804 | `Literal['weighted_sum_v1']`; src/image_correction/knowledge_runtime.py:293 (hop) |
| `config.KnowledgeIndexSettings.lexical_backend` | src/image_correction/config.py:4799 | `Literal['sqlite_fts5']`; src/image_correction/knowledge_runtime.py:290 (hop) |
| `config.KnowledgeStoreSettings.failed_import_blob_policy` | src/image_correction/config.py:4576 | `Literal['retain_content_addressed']`; src/image_correction/knowledge_runtime.py:137 (hop) |
| `config.LocalEditorSettings.mask_white_means_edit` | src/image_correction/config.py:2224 | `Literal[True]`; none |
| `config.OpenAIImagesEditorSettings.backend_extension_policy` | src/image_correction/config.py:3356 | `Literal['forbid']`; src/image_correction/external_openai_services.py:332 (hop) |
| `config.OpenAIImagesEditorSettings.model_license_acknowledgement` | src/image_correction/config.py:3303 | `Optional[Literal['flux-non-commercial-license']]`; src/image_correction/config.py:3568 (validator) |
| `config.OpenAIImagesEditorSettings.transport_retries` | src/image_correction/config.py:3355 | `Literal[0]`; src/image_correction/external_openai_services.py:331 (hop) |
| `config.PathSettings.project_root` | src/image_correction/config.py:843 | `Literal['.']`; none |
| `config.PolicySettings.generated_region_reinsert` | src/image_correction/config.py:5462 | `Literal[False]`; none |
| `config.PolicySettings.reference_asset_paste` | src/image_correction/config.py:5461 | `Literal[False]`; none |
| `config.VisionSettings.protocol` | src/image_correction/config.py:1056 | `Literal['openai_chat_completions']`; none |
| `config.VisionSettings.provider` | src/image_correction/config.py:1055 | `Literal['openai_compatible']`; none |
| `config.VisionSettings.transport_retries` | src/image_correction/config.py:1129 | `Literal[0]`; src/image_correction/qwen_client.py:1372 (hop) |

### Pinned and never read: single-value Literal pin of the offline-load choice; read only by the listener identity digest and the validator (decisions 315, 320(2); not an artifact identity) (2)

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `config.LocalEditorSettings.local_files_only` | src/image_correction/config.py:2222 | `Optional[Literal[True]]`; src/image_correction/config.py:2870 (validator) |
| `config.LocalEditorSettings.offline_only_startup` | src/image_correction/config.py:2223 | `Optional[Literal[True]]`; src/image_correction/config.py:2871 (validator) |

### Pinned and never read: single-value Literal version marker that no code compares; no decision documents it as a presence marker, so it stays a defect until one does (1)

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `host_service_set.HostServiceSet.schema_version` | src/image_correction/host_service_set.py:71 | `Literal['0.1']`; none |

### Pinned and never read: single-value Literal pin of the segmentation backend; only a smoke tool reads it (decision 315: no hard-wired route) (1)

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `config.SegmentationSettings.backend` | src/image_correction/config.py:1550 | `Literal['transformers_sam3']`; src/image_correction/sam3_smoke.py:342 (tool) |

### Pinned choice that runtime reads as a constant (17)

single-value Literal pin of a user or deployment choice (worker count, retry count, model, provider, geometry, offline mode, policy); runtime reads the one value, so it cannot be changed (decision 315; R-255).

| Key | Defined | Pin; read sites (kind) |
|---|---|---|
| `config.CorrectionServiceSettings.server_workers` | src/image_correction/config.py:5606 | `Literal[1]`; src/image_correction/correction_production.py:1327 (runtime) |
| `config.CorrectionStoreSettings.recovery_policy` | src/image_correction/config.py:5708 | `Literal['pause_incomplete']`; src/image_correction/correction_runtime.py:2019 (runtime) |
| `config.DinoApiSettings.server_workers` | src/image_correction/config.py:4934 | `Literal[1]`; src/image_correction/dino_server.py:417 (runtime) |
| `config.KnowledgeApiSettings.server_workers` | src/image_correction/config.py:5048 | `Literal[1]`; src/image_correction/knowledge_server.py:347 (runtime) |
| `config.KnowledgeEmbeddingSettings.transport_retries` | src/image_correction/config.py:4639 | `Optional[Literal[0]]`; src/image_correction/config.py:4707 (validator); src/image_correction/knowledge_runtime.py:251 (runtime) |
| `config.LocalEditorSettings.weellm_cache_to_ram` | src/image_correction/config.py:2244 | `Optional[Literal[False]]`; src/image_correction/config.py:2600 (config-internal); src/image_correction/config.py:2875 (validator) |
| `config.ManagedEmbeddingApiSettings.server_workers` | src/image_correction/config.py:4849 | `Optional[Literal[1]]`; src/image_correction/config.py:4878 (validator); src/image_correction/embedding_server.py:639 (runtime) |
| `config.ManagedServiceApiSettings.server_workers` | src/image_correction/config.py:780 | `Literal[1]`; src/image_correction/managed_service_server.py:477 (runtime) |
| `config.RetrievalSettings.backend_extension_policy` | src/image_correction/config.py:5374 | `Optional[Literal['forbid']]`; src/image_correction/config.py:5420 (validator); src/image_correction/external_openai_services.py:93 (runtime) |
| `config.RetrievalSettings.transport_retries` | src/image_correction/config.py:5373 | `Optional[Literal[0]]`; src/image_correction/config.py:5419 (validator); src/image_correction/external_openai_services.py:92 (runtime) |
| `config.SegmentationSettings.local_files_only` | src/image_correction/config.py:1561 | `Literal[True]`; src/image_correction/sam3_artifacts.py:76 (runtime); src/image_correction/sam3_parity.py:99 (runtime) |
| `config.SegmentationSettings.offline_only_startup` | src/image_correction/config.py:1562 | `Literal[True]`; src/image_correction/cli.py:943 (runtime); src/image_correction/sam3_artifacts.py:77 (runtime) |
| `config.VisionServiceSettings.server_workers` | src/image_correction/config.py:998 | `Literal[1]`; src/image_correction/vlm_gateway.py:612 (runtime) |
| `config.VlmDiagnosticSettings.data_boundary` | src/image_correction/config.py:4473 | `Literal['third_party']`; src/image_correction/vlm_diagnostic.py:1116 (runtime) |
| `config.VlmDiagnosticSettings.provider` | src/image_correction/config.py:4474 | `Literal['gemini_developer_api']`; src/image_correction/vlm_diagnostic.py:1117 (runtime) |
| `config.VlmDiagnosticSettings.purpose` | src/image_correction/config.py:4472 | `Literal['evaluation_only']`; src/image_correction/vlm_diagnostic.py:1115 (runtime) |
| `image_generation.FluxGenerationSettings.guidance_mode` | src/image_correction/image_generation.py:283 | `Literal['distilled']`; src/image_correction/image_generation.py:290 (config-internal) |

Groups to read first:

* Pinned choices: `ExecutionSettings.strategy`, the remaining `transport_retries`, every `server_workers`, the offline-load pins and the VLM-diagnostic `purpose`, `data_boundary` and `provider` break decision 315. The warm-pool keys left this group after the merge.
* Duplicate residency switch: runtime reads `allow_warm_pool` for `ExecutionSettings` but `resource_residency` for `LocalEditorSettings` and `SegmentationSettings`; the other key of each pair is only checked against it by a validator and has no runtime effect. They are in the validator-only table.
* No read at all (3): `inference_local_only`, `VisionServiceSettings.service_id`, `VlmDiagnosticSettings.ledger_busy_timeout_ms`.
* Validator-only, shape or consistency only: the keys that stay defects because the validator checks the value against itself or another field, not a safety boundary.
* Smoke-script only (1) and evidence only (1): see their tables.
* Load-time only (4): `PreservationMetricCalibrationSettings.*`.

## Validation gates (19)

A `validation-gate` key is read only by a config validator that refuses a configuration which would otherwise load: a network-exposure permission (`allow_remote_bind`, `proxy_headers_enabled`, `allow_remote_endpoint`). That refusal is the safety effect. The test checks that the named validator reads the key (a method of the key's own class, or the root validator that checks a nested block, such as `RuntimeSettings.validate_gemini_model_identities` for `gemini.approved_models`), that the scan sees that read, and that the named test function exists and runs `pytest.raises`, directly or through a helper of the same file, with the key's name in its source. The two Gemini rows refuse a model the profile does not approve and a profile that declares a Gemini model without the approval block. A key validated only against its own shape or against another field stays a known defect: `DinoApiSettings.cleanup_timeout_seconds`, `ExecutionSettings.gpu_count`, `SegmentationSettings.gpu_count`, `KnowledgeEmbeddingSettings.allow_download` and `unload_when_idle` (a validator pin of a deployment choice, decision 315) and the rest of the validator-only table.

| Key | Validator | Proving test |
|---|---|---|
| `config.CorrectionReferenceKnowledgeSettings.allow_remote_endpoint` | src/image_correction/config.py:6555 (`CorrectionReferenceKnowledgeSettings.validate_client`) | `tests/unit/test_auto_reference_config.py::test_client_url_refusals` |
| `config.CorrectionServiceSettings.allow_remote_bind` | src/image_correction/config.py:5637 (`CorrectionServiceSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.CorrectionServiceSettings.proxy_headers_enabled` | src/image_correction/config.py:5637 (`CorrectionServiceSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.DinoApiSettings.allow_remote_bind` | src/image_correction/config.py:4950 (`DinoApiSettings.validate_boundary`) | `tests/unit/test_dino_service.py::test_remote_listener_refuses_plaintext` |
| `config.DinoApiSettings.proxy_headers_enabled` | src/image_correction/config.py:4950 (`DinoApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.GeminiSettings.approved_models` | src/image_correction/config.py:8147 (`RuntimeSettings.validate_gemini_model_identities`) | `tests/unit/test_gemini_model_identities.py::test_gemini_model_id_must_be_both_approved_and_reviewed` |
| `config.GenerationDinoClientSettings.allow_remote_endpoint` | src/image_correction/config.py:6952 (`GenerationDinoClientSettings.validate_client`) | `tests/unit/test_auto_reference_config.py::test_client_url_refusals` |
| `config.KnowledgeApiSettings.allow_remote_bind` | src/image_correction/config.py:5070 (`KnowledgeApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.KnowledgeApiSettings.proxy_headers_enabled` | src/image_correction/config.py:5070 (`KnowledgeApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.KnowledgeEmbeddingSettings.allow_remote_endpoint` | src/image_correction/config.py:4674 (`KnowledgeEmbeddingSettings.validate_provider`) | `tests/unit/test_config_r1_edges.py::test_external_embedding_profile_rejects_ambiguous_local_or_remote_identity` |
| `config.LocalEditorSettings.allow_remote_endpoint` | src/image_correction/config.py:2768 (`LocalEditorSettings.validate_deployment_and_limits`) | `tests/unit/test_qwen_client.py::test_remote_endpoint_requires_explicit_authorization_and_https` |
| `config.ManagedEmbeddingApiSettings.allow_remote_bind` | src/image_correction/config.py:4868 (`ManagedEmbeddingApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.ManagedEmbeddingApiSettings.proxy_headers_enabled` | src/image_correction/config.py:4868 (`ManagedEmbeddingApiSettings.validate_boundary`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.RetrievalSettings.allow_remote_endpoint` | src/image_correction/config.py:5405 (`RetrievalSettings.validate_backend`) | `tests/unit/test_external_openai_services.py::test_external_embedding_schema_fails_closed` |
| `config.RuntimeSettings.gemini` | src/image_correction/config.py:8147 (`RuntimeSettings.validate_gemini_model_identities`) | `tests/unit/test_gemini_model_identities.py::test_a_declared_gemini_model_requires_the_approval_block` |
| `config.VisionServiceSettings.allow_remote_bind` | src/image_correction/config.py:1040 (`VisionServiceSettings.validate_listener`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `config.VisionServiceSettings.proxy_headers_enabled` | src/image_correction/config.py:1040 (`VisionServiceSettings.validate_listener`) | `tests/unit/test_wp12_service_profiles.py::test_listener_rules_require_tls_and_key_for_remote_binds` |
| `generation_http_client.GenerationHttpClientSettings.allow_remote_endpoint` | src/image_correction/generation_http_client.py:169 (`GenerationHttpClientSettings.validate_client`) | `tests/unit/test_generation_http_client.py::test_an_unsafe_or_incomplete_client_configuration_is_refused` |
| `image_generation_client.GenerationClientSettings.allow_remote_endpoint` | src/image_correction/image_generation_client.py:66 (`GenerationClientSettings.endpoint`) | `tests/unit/test_image_generation.py::test_client_configuration_refusals` |

The listener rule (`validate_service_listener`, `src/image_correction/config.py:550`) is shared by five service classes, so one test proves the rule and each class row proves only that its validator reads the key. That is the limit of this check: it does not prove that a class validator still calls the shared rule; the class-specific tests in `tests/unit/` do that.

## Schema-pinned markers (18)

A single-value `Literal` is kept only when it is a schema-bound presence or protocol marker and a decision in `tasks/DECISIONS_INDEX.md` covers it. Decision 315 keeps wire constants in source ("only wire/parser, artifact and real integrity limits stay"); decision 329 keeps the old planner switches. The test checks the decision numbers against the index, that the field is a single-value `Literal`, and that the named function mentions the field.

| Key | Defined | Decisions | Function that uses it |
|---|---|---|---|
| `config.KnowledgeBundleSettings.contract_version` | src/image_correction/config.py:4826 | 315 | `build_frozen_reference_bundle` in `reference_bundles.py` |
| `config.KnowledgeEmbeddingSettings.encoding_format` | src/image_correction/config.py:4637 | 315 | `assemble_knowledge_runtime_settings` in `knowledge_runtime.py` |
| `config.KnowledgeEmbeddingSettings.endpoint_route` | src/image_correction/config.py:4629 | 315 | `assemble_knowledge_runtime_settings` in `knowledge_runtime.py` |
| `config.KnowledgeEmbeddingSettings.protocol_revision` | src/image_correction/config.py:4627 | 315 | `assemble_knowledge_runtime_settings` in `knowledge_runtime.py` |
| `config.LocalEditorSettings.external_protocol` | src/image_correction/config.py:2201 | 315 | `editor_client_config_from_settings` in `editor_client.py` |
| `config.LoopbackTestSecuritySettings.mode` | src/image_correction/config.py:7251 | 315 | `loopback_test_security_identity` in `config.py` |
| `config.OpenAIImagesEditorSettings.endpoint_route` | src/image_correction/config.py:3288 | 315 | `openai_images_config_from_settings` in `external_openai_services.py` |
| `config.OpenAIImagesEditorSettings.protocol` | src/image_correction/config.py:3286 | 315 | `openai_images_config_from_settings` in `external_openai_services.py` |
| `config.OpenAIImagesEditorSettings.protocol_revision` | src/image_correction/config.py:3287 | 315 | `openai_images_config_from_settings` in `external_openai_services.py` |
| `config.RequirementPlannerSettings.enabled` | src/image_correction/config.py:4342 | 329 | `_require_affirmative_relation_groups` in `correction_review_operator.py` |
| `config.RetrievalSettings.encoding_format` | src/image_correction/config.py:5367 | 315 | `embedding_config_from_settings` in `external_openai_services.py` |
| `config.RetrievalSettings.endpoint_route` | src/image_correction/config.py:5359 | 315 | `embedding_config_from_settings` in `external_openai_services.py` |
| `config.RetrievalSettings.external_protocol` | src/image_correction/config.py:5357 | 315 | `embedding_config_from_settings` in `external_openai_services.py` |
| `config.RetrievalSettings.protocol_revision` | src/image_correction/config.py:5358 | 315 | `embedding_config_from_settings` in `external_openai_services.py` |
| `config.RuntimeSettings.schema_version` | src/image_correction/config.py:7985 | 315 | `_doctor` in `cli.py` |
| `generation_http_client.GenerationHttpClientSettings.contract` | src/image_correction/generation_http_client.py:145 | 315 | `HttpGenerationService.start` in `generation_http_client.py` |
| `generation_registry.GeminiGeneratorSettings.kind` | src/image_correction/generation_registry.py:393 | 315 | `GenerationPipelineService._resolve` in `generation_pipeline.py` |
| `generation_registry.GeneratorSettings.kind` | src/image_correction/generation_registry.py:298 | 315 | `GenerationPipelineService._resolve` in `generation_pipeline.py` |

Candidates that are **not** markers because no decision documents them, so they stay defects: `VlmDiagnosticSettings.purpose` and `data_boundary` (the class docstring calls the arm diagnostic-only), `HostServiceSet.schema_version`, `LocalEditorSettings.mask_white_means_edit`, `PolicySettings.reference_asset_paste` and `generated_region_reinsert` (CLAUDE.md section 10 states the pixel-integrity rule; no decision number is cited in code) and `VisionSettings.protocol`. A decision that names one of them turns its row into `schema-pinned`.

## Exempt without a defect

* `evidence-identity` (47): declared model, artifact or prompt-contract identity that is bound into a digest or compared whole with the running component, for example `generation_listener_digest` (`src/image_correction/managed_service_server.py:528`) and `VlmProviderDescriptor.require_supported` (`src/image_correction/vlm_selection.py:127`). The test re-checks that the named function mentions the key. The single-value ones (`SamProvenance.*`, `QwenPromptContract.processor_repository` and `processor_revision`, `FluxPromptContract.chat_template_revision`, `LocalEditorSettings.model_package_support_status`) are immutable approved artifact identity, an allowed literal under CLAUDE.md section 5. `LocalEditorSettings.local_files_only` and `offline_only_startup` left this group: an offline-load choice is not an artifact identity.
* `validation-gate` (19) and `schema-pinned` (2 ignored, 16 effective): see their sections.
* `consumed-by-tool` (2): `SweepSettings.dump` and `SweepSettings.max_dump_bytes`, read by `scripts/sam_count_sweep.py:58-60`.

## Decisions applied (PM answers to the open questions)

1. **Single-value pins** are a defect (decision 315) unless the key is a `schema-pinned` marker with a cited decision or an artifact-bound identity. `test_every_single_value_literal_is_pinned_for_a_reason` fails on any single-value `Literal` key, effective or not, that has no reviewed row; a new pin therefore fails the test until it is made a profile choice or reviewed.
2. **Validator-only gates** are `validation-gate` only when the validator refuses an unsafe permission and a named test proves it; shape-only keys stay `known-defect`.
3. `allow_partial_result` and the execution warm-pool switch are now in the mutation proof (both fail the test and name the key).
4. Open for the PM: whether the wire constants that cite decision 315 (`protocol_revision`, `endpoint_route`, `encoding_format`, `schema_version`, `contract`, `kind`) are the "schema-bound presence or protocol marker" you meant; no decision names them one by one.

## Scanner limits

* A read whose receiver the tracker cannot type is `unresolved` and never counted (1431 such attribute reads, mostly generic names such as `name`, `size`, `path`, `status`). A key whose only reads are unresolved shows up as ignored and needs a reviewed consumer row; the 40 rows exist for such chains.
* Bulk copies `Dest(**src.model_dump())` and `Dest.model_validate(src.model_dump())` count as one hop per shared field name (388 recorded).
* Reads from `scripts/`, `tools/` and the frontend are outside the scan; they need `consumed-by-tool`.
* Only reads that can change behaviour count; whether the changed behaviour is the intended one is not decided here (schema validity never proves correctness).
* Not done: fixing any key; Linux or CI timing of the scan.

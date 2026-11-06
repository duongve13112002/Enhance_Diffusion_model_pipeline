# R3 config-effect findings: profile keys that nothing reads

Task R3-CONFIG-EFFECT (decision 337(1), CLAUDE.md section 5, R-255). Evidence class: **code inspection by a static AST scan plus the tracked test**; nothing here was run against a live service. Fixing the keys below is out of scope (follow-up `R3-CONFIG-EFFECT-FOLLOWUP`).

**Follow-up status:** Batches 1-4 accepted (`388e2acf`, `777dd4ab`; `known-defect` exemption rows 92 -> 45 -> 28, pin rows 14 -> 7); Batch 4 resolves the pixel-integrity pair (now a `validation-gate`) and `VisionSettings.protocol` (`schema-pinned` under the PM Q1 default) that the marker paragraph below lists as defects. Batch 5 (decision 369; `f68db715` plus its review fix round) unpins Q3/Q4 (`transport_retries` wired to the SDK `max_retries`, `weellm_cache_to_ram` gated by the RAM budget, `guidance_mode` removed as artifact-bound with evidence bytes kept), enforces the Gemini reference-token, feather-budget, warm-pool approval and gateway-scope limits, and shrinks `known-defect` exemptions 28 -> 12 and pins 7 -> 5 (the WP8 three stay). Batch 6 (knowledge and retrieval keys; decisions 315, 354, 364(3), 411; pending review) retires the legacy `retrieval:` block (no reader; refused as "Extra inputs"), removes `server_workers` (3 listeners), `allow_download` (2) and `failed_import_blob_policy` as safety-bound, keeps the three `knowledge.index` format keys `schema-pinned`, unpins `knowledge.embedding.transport_retries` (SDK `max_retries`, load-time deadline-fit refusal) and shrinks `known-defect` exemptions 12 -> 4 (pin table rows 23 -> 14 by the live count); the reranker/restorer validator-only keys (decision 411) stay a separate task. The tables below stay the baseline; the live classification is the allowlist, and per-key outcomes (removed, wired, reclassified with decision) are in [the task file](../../tasks/R3_CONFIG_EFFECT_FOLLOWUP_TASK.md). Scanner changes: F4 (`__repr__`, `__str__`, `_labels`, `service_info`, `describe` are evidence functions), F5 (positional `tuple[A, B]` element types, including negative literal indexes), R2-1/R2-2/R2-3 as listed there.

**`config.GenerationCorrectionSettings.max_reference_images` (effective, no deferral; decision 375 supersedes 369(3) for automatic references):** explicit references above it are refused (src/image_correction/support_assembly.py:1652, `reference_limit_exceeded`); automatic references are trimmed to it (src/image_correction/auto_references.py `allocate_references`, `dropped_by_cap`, recorded on the result) and the edit still runs. Test: `test_automatic_references_above_max_reference_images_are_trimmed_recorded_and_edited_375`.

## Purpose and usage

`tests/unit/test_config_key_effect.py` fails when a key validated by `config.py` (or another scanned loader root) is never read by `src/` runtime code in a way that can change behaviour, unless `tests/support/config_effect_allowlist.py` carries a reviewed row for it. The scanner is `tests/support/config_effect_scan.py`; its own tests are `tests/unit/test_config_effect_scan.py`. The test is a ratchet: it also fails when a baseline row is stale (the key is now effective or gone), so fixing a defect forces removing its `known-defect` row and its line here.

Run: `python -m pytest tests/unit/test_config_key_effect.py tests/unit/test_config_effect_gates.py tests/unit/test_config_effect_scan.py`. CI cost (measured in the worktree): the scan is about 22 to 30 s CPU and runs once per test module; `test_config_key_effect.py` took about 32 s with two workers and the three files together about 33 s; through `test_slot.py` on a scratch copy the whole selection took 64 to 79 s. The Step 0 target was under 15 s; it was not met because the scan now covers 168 model classes and 1588 keys and the module graph, not only `config.py`.

## What counts as an effect

| Read site | Counts |
|---|---|
| Ordinary runtime read through a receiver typed as the settings class | yes |
| Copied into a contract field or own attribute, destination read at runtime (one hop) | yes |
| Read in a reviewed derivation function (`DERIVATIONS`, one row per function) whose output field runtime reads | yes; a derivation with no live reader is refused (F2) |
| Value stored by `resolve_runtime_settings` under a named entry that a runtime module reads (`RESOLVED_ENTRIES`: key, output, entry, consumer) | yes; the test checks that the consumer is a runtime module and names the output and the entry (F2) |
| Reviewed consumer row (`CONSUMER_MAPPINGS`): chain deeper than one hop, or dynamic `getattr` | yes; the test re-checks the function and the name |
| Validator, normaliser or `__post_init__` | no (validation is not an effect) |
| Function whose name marks identity, digest, hash or serialization | no (evidence only) |
| Read into a local that is never used | no |
| Read in a module whose name matches `smoke`, `probe`, `qualification`, `parity` or `comparison`, or in a module that no production entry point imports (`tests/support/config_effect_modules.py`) | no (F1: a tool drives or checks the service; it is not the service) |
| Read in a module whose name contains `evidence` (recorded or served-report re-checks) | no (evidence only; reviewer mutant M1) |
| A call from a non-runtime module | does not make the callee a runtime reader |
| Name-only match with another class | never |

## Result

* Scanned: 1588 keys in 168 model classes. Roots: the full `RuntimeSettings` tree (it also covers `load_service_settings` and `load_dino_service_settings`, which return `ResolvedRuntimeSettings`) plus `GenerationHttpClientSettings`, `HostServiceSet`, `LabelRoundConfig`, `LauncherSettings`, `SweepProfile` (not only `SweepSettings`), `WP8Settings` and `PreflightProfile` (GPU preflight profile, added by the merge of `e377d74e`).
* Effective: 1206 (927 direct runtime read, 174 one hop, 45 reviewed derivation, 43 reviewed consumer row, 17 resolved entry).
* Not effective: 382, all explained: 106 `known-defect:R3-CONFIG-EFFECT-FOLLOWUP` (92 ignored, of which 40 are ignored pins; plus 14 effective pins in `PINS`), 47 `evidence-identity`, 31 `validation-gate`, 3 `schema-pinned` (ignored), 209 `consumed-by-tool`. The figure for non-effective keys rose from 132 to 382 because probe, qualification and unreachable modules no longer count (F1) and two more roots are scanned (F3).
* Single-value `Literal` pins: 80 keys in the scanned roots. 18 are `schema-pinned` markers, 8 are artifact-bound identity, 54 are known defects (40 ignored, 14 effective in `PINS`). Pins of the form `Literal[0]` or `Literal[1]` in `WP8Settings` and `SweepProfile` are known defects.
* Module rule (F1, fail closed): 14 entry modules (`[project.scripts]`, `__main__`, non-tool modules with an `if __name__ == "__main__"` guard), 255 runtime modules (imported, directly or through lazy and string references, by an entry module), 21 tool modules (name matches `smoke|probe|qualification|parity|comparison`), 22 unreachable modules. Every unreachable module is a row in `REVIEWED_UNREACHABLE` with a reason; a new unclassified module fails `test_unreachable_modules_are_reviewed_exactly`, and so does a stale row.
* Derivations (F2): the blanket `resolve_runtime_settings` derivation is gone. 20 per-function rows remain, each listed below with the keys it makes effective and the output that runtime reads; 17 keys count through `RESOLVED_ENTRIES`; two derivations are called through `CorrectionSettings.editor_placed_mode` only. Keys whose resolved value nobody reads are known defects (for example `LocalEditorSettings.text_encoder_artifact_manifest_path`); keys that only a script reads are `consumed-by-tool` (`VlmDiagnosticSettings.evidence_directory`, `call_ledger_path` and `ledger_busy_timeout_ms`, read by `scripts/wp9_gemini_diagnostic.py`).
* Roots (F3): `ProjectIndex` finds every `<Class>.model_validate*` receiver and every `load_*`, `parse_*` or `read_*` function that names a project class (return annotation, or the first argument of `validate_json_bounded`). A class that is neither a scanned root nor a `SKIPPED_ROOTS` row fails `test_every_validated_model_is_a_scanned_root_or_a_skipped_root`; every `EXTRA_ROOTS` entry must be found by a loader. 63 skipped rows (46 whole modules and 17 classes) each carry a reason: wire, receipt, report or evidence records, injected projections built from scanned keys, evaluation case manifests, and data fixtures. `knowledge_curator_import.CuratorImportProfile` is skipped because its keys populate payload-named functions that the scanner classes as evidence (follow-up).
* Merge update (batch `c2b90ee6`, R3-POLICY-CHOICES): the detector failed as designed on the merged tree. 9 `PINS` rows left (the Gemini and VLM-diagnostic `model`, `transport_retries`, `output_resolution` and `max_attempts_per_call` keys are no longer single-value `Literal`s) and 6 `known-defect` rows went stale because the keys became effective (`ExecutionSettings.allow_warm_pool` and `idle_grace_seconds`; the `idle_grace_seconds` and `resource_residency` of `LocalEditorSettings` and `SegmentationSettings`). Newly classified: `RuntimeSettings.gemini` and `GeminiSettings.approved_models` (`validation-gate`, see below), `WarmPoolSettings.approval_decision` and `profile_label` (`known-defect`, no read), `RequirementPlannerSettings.chain` and `PlannerChainMember.member` and `attempts` (effective through the new derivation `RequirementPlannerSettings.local_attempts`). Three keys left the pin groups because the merge made them non-pins and they are validator-only: `ExecutionSettings.resource_residency`, `LocalEditorSettings.allow_warm_pool` and `SegmentationSettings.allow_warm_pool`. The other new keys (`policy.allow_partial_result`, `execution.allow_warm_pool`, `idle_grace_seconds`, the `warm_pool` budgets, `vision.warm_footprint`, `vision.shutdown_timeout_seconds`, the generation permissions) are effective by a direct runtime read or one hop and need no row.
* Merge update 2 (batch head `e377d74e`, R3-GPU-PREFLIGHT and test repair): the detector failed as designed. `gpu_preflight` and `gpu_preflight_profile` are imported only by scripts (`scripts/gpu_preflight.py` and the live-run scripts), so they are 2 new `REVIEWED_UNREACHABLE` rows, and `PreflightProfile` (a deployment profile) is a new scanned root (`EXTRA_ROOTS`, 15 keys). Result: 14 keys are `consumed-by-tool` (13 read by `gpu_preflight.py`, `enabled` read by `load_preflight_profile`), and `schema_id` is a `validation-gate` (`validate_profile` refuses another schema; owner test `test_the_preflight_profile_gates_its_schema_marker`). No new known defect and no new single-value `Literal`: the artifact groups, artifact check and nvidia-smi requirement are multi-value literals. The preflight is called by live-run scripts only, never by a served path.
* Skipped roots: `knowledge_curator_import.CuratorImportProfile` (its keys populate the records the importer builds inside payload-named functions, which the scanner classes as evidence; that would be wrong here, so it needs a reviewed mapping first) and the evaluation case manifests (data, not settings).
* Mutation proof (scratch copy; commands in `tasks/R3_CONFIG_EFFECT_TASK.md`): each of `policy.allow_pose_change` and `execution.max_extra_vlm_calls` is read twice in `src`: once in `correction_runtime.py` (lines 2121 and 2118) and once in `qwen_smoke.py` (lines 544 and 553). Before `qwen_smoke.py` was classed as a tool, removing only the `correction_runtime.py` read left the test green, because the smoke script's read counted as runtime. With the smoke modules listed as tools, removing the `correction_runtime.py` read alone fails `test_every_key_is_effective_or_explained` and names the key. After the merge two more mutants were run the same way and both failed that test naming the key: `policy.allow_partial_result` (its only runtime read is `correction_runtime.py:2127`, replaced by `False`; the key becomes `ignored:validator`) and `execution.allow_warm_pool` (runtime reads `qwen_service.py:865` and `resources.py:998`, both replaced by `False`; the key becomes `ignored:validator`). The unmutated tree passes the same selection.
* Fix round 1 mutants (scratch copy, all killed): M1 `managed_service_server.py:346` `images_edit=getattr(local, "images_edit", None)` -> `images_edit=None` is killed by `test_every_key_is_effective_or_explained`, which names `config.LocalEditorSettings.images_edit [ignored:internal+evidence+tool+validator]`. M1 stayed green at first: `images_edit_served_evidence.py:1108` (`_require_served_configuration`, a `require_*` check that compares the listener with a recorded report; production reaches it by a lazy import) still read the key, so a module whose name contains `evidence` now counts only as evidence. Scan-level mutants with tracked tests: M2 (hop destination counted for any non-validator site: 2 tests), M3 (bare expression no longer dead: 1 test), M4 (evidence-module rule removed: 1 test), M5 (calls from tool modules credited: 1 test). The synthetic M1 shape (`test_a_qualification_module_read_never_keeps_a_key_effective`) fails when the service read is replaced by `None`.

## Known defects (106): ignored or pinned today

Read-site column: the first two sites the scanner found (kind in brackets). "Defined" is the field definition. An ignored key has no runtime consumer: changing it in a profile changes nothing at runtime, except that a validator may refuse it at load. A pinned key is read, but only ever holds one value, which decision 315 forbids for a user or deployment choice.

### no runtime read anywhere in src (not even an evidence or validator path outside config.py) (4)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.ModelSetupSettings.inference_local_only` | src/image_correction/config.py:856 | none |
| `config.VisionServiceSettings.service_id` | src/image_correction/config.py:992 | none |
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
| `config.KnowledgeSettings.embedding_service` | src/image_correction/config.py:5399 | src/image_correction/config.py:5426 (validator); src/image_correction/config.py:5484 (config-internal) |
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
| `generation_registry.GeneratorBatchSettings.status` | src/image_correction/generation_registry.py:220 | src/image_correction/generation_registry.py:235 (validator); src/image_correction/generation_registry.py:237 (validator); resolved by R3-REQUEST-V2: admission reads it for `size_exceeds_measured_capacity`, exemption removed |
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

### Pinned choice that runtime reads as a constant (14)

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
| `image_generation.FluxGenerationSettings.guidance_mode` | src/image_correction/image_generation.py:283 | `Literal['distilled']`; src/image_correction/image_generation.py:290 (config-internal) |

Groups to read first:

* Pinned choices: `ExecutionSettings.strategy`, the remaining `transport_retries`, every `server_workers`, the offline-load pins and the VLM-diagnostic `purpose`, `data_boundary` and `provider` break decision 315. The warm-pool keys left this group after the merge.
* Duplicate residency switch: runtime reads `allow_warm_pool` for `ExecutionSettings` but `resource_residency` for `LocalEditorSettings` and `SegmentationSettings`; the other key of each pair is only checked against it by a validator and has no runtime effect. They are in the validator-only table.
* No read at all (3): `inference_local_only`, `VisionServiceSettings.service_id`, `VlmDiagnosticSettings.ledger_busy_timeout_ms`.
* Validator-only, shape or consistency only: the keys that stay defects because the validator checks the value against itself or another field, not a safety boundary.
* Smoke-script only (1) and evidence only (1): see their tables.
* Load-time only (4): `PreservationMetricCalibrationSettings.*`.

### Added by fix round 1 (F1 to F3): 31 rows (28 new keys plus 3 pins moved from the effective-pin group)

These keys lost their effect when the scanner stopped counting reads in probe, qualification and unreachable modules (F1), stopped treating every `resolve_runtime_settings` read as a derivation (F2), or entered the scan with the new roots `SweepProfile` and `WP8Settings` (F3). The WP8 modules (`wp8_evaluation.py`, `wp8_report.py`, `wp8_grounding.py`) are evaluation tools that no entry point imports, so a key they alone read is ignored for production.

#### ignored, not pinned (12)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `config.GenerationCorrectionSettings.max_reference_images` | src/image_correction/config.py:7826 | src/image_correction/generation_correction.py:222 (hop) |
| `config.LocalEditorSettings.service_api_key_file` | src/image_correction/config.py:2204 | src/image_correction/config.py:2892 (validator); src/image_correction/config.py:3110 (validator) |
| `config.LocalEditorSettings.text_encoder_artifact_manifest_path` | src/image_correction/config.py:2217 | src/image_correction/config.py:2551 (config-internal); src/image_correction/config.py:2829 (validator) |
| `config.RetrievalSettings.embedding_model_path` | src/image_correction/config.py:5356 | src/image_correction/config.py:5431 (validator); src/image_correction/config.py:10329 (config-internal) |
| `config.RetrievalSettings.knowledge_path` | src/image_correction/config.py:5355 | src/image_correction/config.py:10215 (config-internal) |
| `contracts.CorrectionPolicy.max_reference_images` | src/image_correction/contracts.py:121 | src/image_correction/contracts.py:134 (config-internal); src/image_correction/contracts.py:136 (config-internal) |
| `sam_count_sweep_profile.InputSettings.count_set` | src/image_correction/sam_count_sweep_profile.py:74 | src/image_correction/sam_count_sweep_profile.py:79 (validator) |
| `sam_count_sweep_profile.InputSettings.runtime_profile` | src/image_correction/sam_count_sweep_profile.py:73 | src/image_correction/sam_count_sweep_profile.py:79 (validator) |
| `wp8_contracts.PathSettings.run_root` | src/image_correction/wp8_contracts.py:417 | src/image_correction/wp8_contracts.py:454 (config-internal) |
| `wp8_contracts.PathSettings.scratch_root` | src/image_correction/wp8_contracts.py:422 | src/image_correction/wp8_contracts.py:457 (config-internal) |
| `wp8_contracts.ScorerIdentity.host` | src/image_correction/wp8_contracts.py:595 | src/image_correction/wp8_contracts.py:1801 (validator) |
| `wp8_contracts.ScorerIdentity.role` | src/image_correction/wp8_contracts.py:597 | src/image_correction/wp8_contracts.py:615 (validator); src/image_correction/wp8_contracts.py:615 (validator) |

#### pinned (single-value `Literal`) and never read (7)

Decision 315 forbids a source pin of a deployment choice; nothing reads these at all.

| Key | Defined | Read sites (kind) |
|---|---|---|
| `contracts.CorrectionPolicy.generated_region_reinsert` | src/image_correction/contracts.py:112 | none |
| `contracts.CorrectionPolicy.reference_asset_paste` | src/image_correction/contracts.py:111 | none |
| `sam_count_sweep_profile.SweepProfile.schema_id` | src/image_correction/sam_count_sweep_profile.py:230 | none |
| `wp8_contracts.GenerationSettings.images_edit_retries` | src/image_correction/wp8_contracts.py:502 | none |
| `wp8_contracts.GenerationSettings.quality_generations_per_row` | src/image_correction/wp8_contracts.py:501 | none |
| `wp8_contracts.ResourceSettings.max_resident_heavy_models` | src/image_correction/wp8_contracts.py:468 | none |
| `wp8_contracts.WP8Settings.schema_version` | src/image_correction/wp8_contracts.py:659 | none |

#### pinned and read only by an evaluation or diagnostic tool (9 new, plus 3 moved here: the `VlmDiagnosticSettings` pins `data_boundary`, `provider`, `purpose`)

| Key | Defined | Read sites (kind) |
|---|---|---|
| `wp8_contracts.AuthoritySettings.kept_host_decision` | src/image_correction/wp8_contracts.py:287 | src/image_correction/wp8_evaluation.py:1796 (tool) |
| `wp8_contracts.AuthoritySettings.unattended_batch_decision` | src/image_correction/wp8_contracts.py:286 | src/image_correction/wp8_evaluation.py:1797 (tool) |
| `wp8_contracts.C2Settings.accepted_revision` | src/image_correction/wp8_contracts.py:293 | src/image_correction/wp8_contracts.py:299 (validator); src/image_correction/wp8_evaluation.py:1607 (tool) |
| `wp8_contracts.C2Settings.initial_placement_policy` | src/image_correction/wp8_contracts.py:295 | src/image_correction/wp8_evaluation.py:1000 (tool); src/image_correction/wp8_grounding.py:624 (tool) |
| `wp8_contracts.DeliverySettings.private_delivery_mode` | src/image_correction/wp8_contracts.py:638 | src/image_correction/wp8_report.py:2023 (tool) |
| `wp8_contracts.DilationSettings.baseline_mask_dilation_px` | src/image_correction/wp8_contracts.py:548 | src/image_correction/wp8_evaluation.py:995 (tool) |
| `wp8_contracts.DilationSettings.defect_order` | src/image_correction/wp8_contracts.py:554 | src/image_correction/wp8_evaluation.py:3300 (tool) |
| `wp8_contracts.DilationSettings.inner_feather_px` | src/image_correction/wp8_contracts.py:556 | src/image_correction/wp8_evaluation.py:994 (tool) |
| `wp8_contracts.ThinkingSettings.max_regressions` | src/image_correction/wp8_contracts.py:569 | src/image_correction/wp8_report.py:1837 (tool) |
| `config.VlmDiagnosticSettings.data_boundary` | src/image_correction/config.py:4473 | src/image_correction/vlm_diagnostic.py:1116 (tool)  |
| `config.VlmDiagnosticSettings.provider` | src/image_correction/config.py:4474 | src/image_correction/vlm_diagnostic.py:1117 (tool)  |
| `config.VlmDiagnosticSettings.purpose` | src/image_correction/config.py:4472 | src/image_correction/vlm_diagnostic.py:1115 (tool)  |

## Validation gates (31)

A `validation-gate` key is read only by a config validator that refuses a configuration which would otherwise load: a network-exposure permission (`allow_remote_bind`, `proxy_headers_enabled`, `allow_remote_endpoint`). That refusal is the safety effect. The test checks that the named validator reads the key (a method of the key's own class, or the root validator that checks a nested block, such as `RuntimeSettings.validate_gemini_model_identities` for `gemini.approved_models`), that the scan sees that read, and that the named test function exists and runs `pytest.raises`, directly or through a helper of the same file, with the key's name in its source. The two Gemini rows refuse a model the profile does not approve and a profile that declares a Gemini model without the approval block. A key validated only against its own shape or against another field stays a known defect: `DinoApiSettings.cleanup_timeout_seconds`, `ExecutionSettings.gpu_count`, `SegmentationSettings.gpu_count`, `KnowledgeEmbeddingSettings.allow_download` and `unload_when_idle` (a validator pin of a deployment choice, decision 315) and the rest of the validator-only table.

| Key | Validator | Proving test |
|---|---|---|
| `config.CorrectionReferenceKnowledgeSettings.allow_remote_endpoint` | src/image_correction/config.py:6555 (`CorrectionReferenceKnowledgeSettings.validate_client`) | `tests/unit/test_config_effect_gates.py::test_the_knowledge_client_gates_remote_endpoints` |
| `config.CorrectionServiceSettings.allow_remote_bind` | src/image_correction/config.py:5637 (`CorrectionServiceSettings.validate_boundary`) | `tests/unit/test_config_effect_gates.py::test_the_correction_listener_gates_remote_bind_and_proxy_headers` |
| `config.CorrectionServiceSettings.proxy_headers_enabled` | src/image_correction/config.py:5637 (`CorrectionServiceSettings.validate_boundary`) | `tests/unit/test_config_effect_gates.py::test_the_correction_listener_gates_remote_bind_and_proxy_headers` |
| `config.CountVerificationSettings.qualification` | src/image_correction/config.py:10106 (`_verify_count_qualification`) | `tests/unit/test_config_effect_gates.py::test_a_missing_qualification_block_is_refused_by_the_count_gate` |
| `config.CountVerifierQualificationSettings.confidence` | src/image_correction/count_qualification.py:1433 (`thresholds_of`) | `tests/unit/test_config_effect_gates.py::test_a_drifted_confidence_is_refused_by_the_count_gate` |
| `config.CountVerifierQualificationSettings.max_false_attestations` | src/image_correction/count_qualification.py:1433 (`thresholds_of`) | `tests/unit/test_config_effect_gates.py::test_a_drifted_max_false_attestations_is_refused_by_the_count_gate` |
| `config.CountVerifierQualificationSettings.min_cases` | src/image_correction/count_qualification.py:1433 (`thresholds_of`) | `tests/unit/test_config_effect_gates.py::test_a_drifted_min_cases_is_refused_by_the_count_gate` |
| `config.CountVerifierQualificationSettings.report_path` | src/image_correction/config.py:10106 (`_verify_count_qualification`) | `tests/unit/test_config_effect_gates.py::test_a_drifted_report_path_is_refused_by_the_count_gate` |
| `config.CountVerifierQualificationSettings.report_sha256` | src/image_correction/count_qualification.py:2011 (`verified_route`) | `tests/unit/test_config_effect_gates.py::test_a_drifted_report_sha256_is_refused_by_the_count_gate` |
| `config.CountVerifierQualificationSettings.set_sha256` | src/image_correction/count_qualification.py:2011 (`verified_route`) | `tests/unit/test_config_effect_gates.py::test_a_drifted_set_sha256_is_refused_by_the_count_gate` |
| `config.DinoApiSettings.allow_remote_bind` | src/image_correction/config.py:4950 (`DinoApiSettings.validate_boundary`) | `tests/unit/test_config_effect_gates.py::test_the_dino_listener_gates_remote_bind_and_proxy_headers` |
| `config.DinoApiSettings.proxy_headers_enabled` | src/image_correction/config.py:4950 (`DinoApiSettings.validate_boundary`) | `tests/unit/test_config_effect_gates.py::test_the_dino_listener_gates_remote_bind_and_proxy_headers` |
| `config.GeminiSettings.approved_models` | src/image_correction/config.py:8147 (`RuntimeSettings.validate_gemini_model_identities`) | `tests/unit/test_gemini_model_identities.py::test_gemini_model_id_must_be_both_approved_and_reviewed` |
| `config.GenerationDinoClientSettings.allow_remote_endpoint` | src/image_correction/config.py:6952 (`GenerationDinoClientSettings.validate_client`) | `tests/unit/test_config_effect_gates.py::test_the_dino_client_gates_remote_endpoints` |
| `config.KnowledgeApiSettings.allow_remote_bind` | src/image_correction/config.py:5070 (`KnowledgeApiSettings.validate_boundary`) | `tests/unit/test_config_effect_gates.py::test_the_knowledge_listener_gates_remote_bind_and_proxy_headers` |
| `config.KnowledgeApiSettings.proxy_headers_enabled` | src/image_correction/config.py:5070 (`KnowledgeApiSettings.validate_boundary`) | `tests/unit/test_config_effect_gates.py::test_the_knowledge_listener_gates_remote_bind_and_proxy_headers` |
| `config.KnowledgeEmbeddingSettings.allow_remote_endpoint` | src/image_correction/config.py:4674 (`KnowledgeEmbeddingSettings.validate_provider`) | `tests/unit/test_config_r1_edges.py::test_external_embedding_profile_rejects_ambiguous_local_or_remote_identity` |
| `config.LocalEditorSettings.allow_remote_endpoint` | src/image_correction/config.py:2768 (`LocalEditorSettings.validate_deployment_and_limits`) | `tests/unit/test_config_effect_gates.py::test_the_local_editor_gates_remote_endpoints` |
| `config.ManagedEmbeddingApiSettings.allow_remote_bind` | src/image_correction/config.py:4868 (`ManagedEmbeddingApiSettings.validate_boundary`) | `tests/unit/test_config_effect_gates.py::test_the_embedding_listener_gates_remote_bind_and_proxy_headers` |
| `config.ManagedEmbeddingApiSettings.proxy_headers_enabled` | src/image_correction/config.py:4868 (`ManagedEmbeddingApiSettings.validate_boundary`) | `tests/unit/test_config_effect_gates.py::test_the_embedding_listener_gates_remote_bind_and_proxy_headers` |
| `config.ManagedServiceApiSettings.allow_remote_bind` | src/image_correction/config.py:807 (`ManagedServiceApiSettings.validate_bind`) | `tests/unit/test_config_effect_gates.py::test_the_managed_editor_listener_gates_remote_bind_and_proxy_headers` |
| `config.ManagedServiceApiSettings.proxy_headers_enabled` | src/image_correction/config.py:807 (`ManagedServiceApiSettings.validate_bind`) | `tests/unit/test_config_effect_gates.py::test_the_managed_editor_listener_gates_remote_bind_and_proxy_headers` |
| `config.OpenAIImagesEditorSettings.allow_remote_endpoint` | src/image_correction/config.py:3436 (`OpenAIImagesEditorSettings.validate_endpoint_and_bounds`) | `tests/unit/test_config_effect_gates.py::test_the_openai_images_binding_gates_remote_endpoints` |
| `config.RetrievalSettings.allow_remote_endpoint` | src/image_correction/config.py:5405 (`RetrievalSettings.validate_backend`) | `tests/unit/test_external_openai_services.py::test_external_embedding_schema_fails_closed` |
| `config.RuntimeSettings.gemini` | src/image_correction/config.py:8147 (`RuntimeSettings.validate_gemini_model_identities`) | `tests/unit/test_gemini_model_identities.py::test_a_declared_gemini_model_requires_the_approval_block` |
| `config.RuntimeSettings.service_profile` | src/image_correction/config.py:10733 (`load_service_settings`) | `tests/unit/test_wp12_service_profiles.py::test_serve_loader_rejects_another_kinds_profile_but_accepts_the_full_dev_profile` |
| `config.VisionServiceSettings.allow_remote_bind` | src/image_correction/config.py:1040 (`VisionServiceSettings.validate_listener`) | `tests/unit/test_config_effect_gates.py::test_the_vision_listener_gates_remote_bind_and_proxy_headers` |
| `config.VisionServiceSettings.proxy_headers_enabled` | src/image_correction/config.py:1040 (`VisionServiceSettings.validate_listener`) | `tests/unit/test_config_effect_gates.py::test_the_vision_listener_gates_remote_bind_and_proxy_headers` |
| `generation_http_client.GenerationHttpClientSettings.allow_remote_endpoint` | src/image_correction/generation_http_client.py:169 (`GenerationHttpClientSettings.validate_client`) | `tests/unit/test_generation_http_client.py::test_an_unsafe_or_incomplete_client_configuration_is_refused` |
| `gpu_preflight_profile.PreflightProfile.schema_id` | src/image_correction/gpu_preflight_profile.py:115 (`PreflightProfile.validate_profile`) | `tests/unit/test_config_effect_gates.py::test_the_preflight_profile_gates_its_schema_marker` |
| `image_generation_client.GenerationClientSettings.allow_remote_endpoint` | src/image_correction/image_generation_client.py:66 (`GenerationClientSettings.endpoint`) | `tests/unit/test_image_generation.py::test_client_configuration_refusals` |

Each listener and client class has its own refusal test in `tests/unit/test_config_effect_gates.py` (fix round 1, P3): the test loads the committed profile section, changes only the key under test, and asserts that the owner class itself refuses (`pytest.raises(ValidationError, match=...)` and the owner class name in the error). The proof test must contain `raises`, the key's field name and the owner class or validator name; the test follows same-file helpers. The seven `count_verification.qualification` keys and `RuntimeSettings.service_profile` are gates of `resolve_runtime_settings` (`_verify_count_qualification` and the profile check); their tests drift exactly one key of a bound passing report and assert on the traceback that the refusal came out of `_verify_count_qualification`. The shared listener rule (`validate_service_listener`) is exercised once per owner class, so a class validator that stops calling it fails its own test.

## Schema-pinned markers (18: 3 ignored, 15 effective)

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
* `validation-gate` (31) and `schema-pinned` (3 ignored, 15 effective): see their sections.
* `consumed-by-tool` (209): the key is read only by a tool or script that production never reaches (a path outside `src`, or a non-runtime `src` module with a scan-visible tool read; by-name reads through a config function carry that function as evidence). The test re-checks every row: the file exists, the module is non-runtime, and the tool reads the field.
  * `scripts/sam_count_sweep.py` (2): `sam_count_sweep_profile.SweepSettings` (2)
  * `scripts/wp9_gemini_diagnostic.py` (4): `config.RuntimeSettings` (1), `config.VlmDiagnosticSettings` (3)
  * `src/image_correction/b3_cluster_smoke.py` (45): `b3_cluster_smoke.EditorProbeSettings` (2), `b3_cluster_smoke.JobInput` (2), `b3_cluster_smoke.LauncherSettings` (27), `b3_cluster_smoke.ProbeSettings` (5), `b3_cluster_smoke.QualificationSettings` (9)
  * `src/image_correction/generation_http_client.py` (11): `generation_http_client.GenerationHttpClientSettings` (11)
  * `src/image_correction/gpu_preflight.py` (13): `gpu_preflight_profile.GpuSettings` (6), `gpu_preflight_profile.PreflightProfile` (7)
  * `src/image_correction/gpu_preflight_profile.py` (1): `gpu_preflight_profile.PreflightProfile` (1)
  * `src/image_correction/preservation_label_kit.py` (13): `preservation_label_kit.LabelRoundConfig` (7), `preservation_label_kit.RouteRound` (6)
  * `src/image_correction/sam_count_dump.py` (19): `sam_count_sweep_profile.DumpSettings` (12), `sam_count_sweep_profile.InputSettings` (1), `sam_count_sweep_profile.SweepProfile` (2), `sam_count_sweep_profile.VariantSettings` (4)
  * `src/image_correction/sam_count_sweep.py` (22): `sam_count_sweep_profile.Baseline` (2), `sam_count_sweep_profile.DedupeSetting` (2), `sam_count_sweep_profile.PhrasePolicy` (3), `sam_count_sweep_profile.SelectionCriterion` (2), `sam_count_sweep_profile.SweepProfile` (1), `sam_count_sweep_profile.SweepSettings` (12)
  * `src/image_correction/vlm_diagnostic.py` (17): `config.VlmDiagnosticSettings` (14), `config.VlmDiagnosticStageProviders` (3)
  * `src/image_correction/wp8_evaluation.py` (30): `wp8_contracts.AuthoritySettings` (1), `wp8_contracts.DilationSettings` (1), `wp8_contracts.GenerationSettings` (1), `wp8_contracts.LimitSettings` (4), `wp8_contracts.OwnedServiceSettings` (2), `wp8_contracts.PathSettings` (2), `wp8_contracts.ResourceSettings` (1), `wp8_contracts.RouteSettings` (2), `wp8_contracts.ScorerIdentity` (1), `wp8_contracts.ScoringSettings` (3), `wp8_contracts.SuiteSettings` (5), `wp8_contracts.ThinkingSettings` (2), `wp8_contracts.WP8Settings` (5)
  * `src/image_correction/wp8_live.py` (12): `wp8_contracts.CancelProbeSettings` (1), `wp8_contracts.GenerationSettings` (2), `wp8_contracts.LimitSettings` (1), `wp8_contracts.ResourceSettings` (8)
  * `src/image_correction/wp8_live_process.py` (1): `wp8_contracts.ResourceSettings` (1)
  * `src/image_correction/wp8_live_runtime.py` (7): `wp8_contracts.BudgetSettings` (2), `wp8_contracts.OwnedServiceSettings` (1), `wp8_contracts.ResourceSettings` (4)
  * `src/image_correction/wp8_report.py` (12): `wp8_contracts.DeliverySettings` (2), `wp8_contracts.LimitSettings` (1), `wp8_contracts.PathSettings` (2), `wp8_contracts.ScorerIdentity` (1), `wp8_contracts.ScoringSettings` (3), `wp8_contracts.ThinkingSettings` (2), `wp8_contracts.WP8Settings` (1)

## Decisions applied (PM answers to the open questions)

1. **Single-value pins** are a defect (decision 315) unless the key is a `schema-pinned` marker with a cited decision or an artifact-bound identity. `test_every_single_value_literal_is_pinned_for_a_reason` fails on any single-value `Literal` key, effective or not, that has no reviewed row; a new pin therefore fails the test until it is made a profile choice or reviewed.
2. **Validator-only gates** are `validation-gate` only when the validator refuses an unsafe permission and a named test proves it; shape-only keys stay `known-defect`.
3. `allow_partial_result` and the execution warm-pool switch are now in the mutation proof (both fail the test and name the key).
4. Open for the PM: whether the wire constants that cite decision 315 (`protocol_revision`, `endpoint_route`, `encoding_format`, `schema_version`, `contract`, `kind`) are the "schema-bound presence or protocol marker" you meant; no decision names them one by one.

6. **T-PLACE-NA:** `post_edit_verification.not_applicable_kinds` is a new required key, read by `_placement_verification_policy`, the pipeline verifier (`_not_applicable_kinds`) and the placement judge (not an ignored setting). Tests: `test_automatic_add_config.py` (missing, invalid, non-default override, committed-profile sweep) and `test_placement_na.py`.
5. **Decision 502 (T-PLACE):** `correction.review.automatic_add.post_edit_verification.{pass_policy,verifiers}` is a new required key; it is read by `_placement_verification_policy` and the placement judge (not an ignored setting). Tests: `test_automatic_add_config.py` (missing, invalid, non-default override, committed-profile sweep) and `test_placement_verification_coordinator.py`.

## Derivations and resolved entries (F2)

| Derivation | Keys it makes effective | What runtime reads |
|---|---|---|
| `config.RequirementPlannerSettings.local_attempts` | `PlannerChainMember.attempts`, `PlannerChainMember.member`, `RequirementPlannerSettings.chain` | local planner provider-call count from the chain; requirement_runtime passes it on |
| `claude_settings.ClaudeEscalationSettings.allows` | `ClaudeEscalationSettings.roles` | gate: decides whether a role may escalate; called by claude_client and claude_escalation |
| `claude_settings.ClaudeLedgerSettings.sqlite_policy` | `ClaudeLedgerSettings.sqlite_accepted_risk`, `ClaudeLedgerSettings.sqlite_driver`, `ClaudeLedgerSettings.sqlite_minimum_version` | builds the SQLite policy the Claude call ledger opens its database with |
| `config.AutomaticAddSettings.editor_placed_for` | `AutomaticAddSettings.placement_mode`, `AutomaticAddSettings.placement_mode_by_route` | per-route editor-placed answer; reached through CorrectionSettings.editor_placed_mode |
| `config.CorrectionSettings.editor_placed_mode` | none (only reached by another derivation) | decides whether an automatic ADD is placed by the editor (editor_placed_exterior, candidate_coordinator) |
| `config.CorrectionCandidatePolicySettings.route_chain` | `CorrectionCandidatePolicySettings.fallback_service_ids` | ordered route chain every candidate coordinator and production entry iterates |
| `config.SqliteSettings.sqlite_policy` | `SqliteSettings.sqlite_accepted_risk`, `SqliteSettings.sqlite_driver`, `SqliteSettings.sqlite_minimum_version` | builds the SQLite policy every ledger and store opens its database with |
| `config.CorrectionEditBatchingSettings.max_edits_for` | `CorrectionEditBatchingSettings.max_edits_per_request_by_route` | per-route edit cap used by reference_pass_execution when batching edits |
| `config.VisionSettings.replica_device_groups` | `VisionSettings.placement` | GPU placement of VLM replicas, consumed by qwen_service and host_service_set |
| `config.VisionSettings.request_parameters` | `VisionSettings.max_output_tokens`, `VisionSettings.sampling_frequency_penalty`, `VisionSettings.sampling_min_p`, `VisionSettings.sampling_presence_penalty`, `VisionSettings.sampling_repetition_penalty`, `VisionSettings.sampling_seed`, `VisionSettings.sampling_stop`, `VisionSettings.sampling_temperature`, `VisionSettings.sampling_top_k`, `VisionSettings.sampling_top_p`, `VisionSettings.stage_overrides`, `VisionSettings.thinking`, `VisionSettings.thinking_budget_tokens` | builds the sampling and thinking fields of every VLM request (qwen_client) |
| `config.loopback_test_security_identity` | `LoopbackTestSecuritySettings.mode` | identity the loopback smoke runs bind to |
| `config.CountVerificationSettings.counters` | `AgreementCountRouteSettings.members`, `CountVerificationSettings.agreement` | counter kinds the count route reads; correction_production builds the readers from them |
| `config.RuntimeSettings.require_model_setup` | `RuntimeSettings.model_setup` | the artifact-acquisition policy the cli download commands pass to the acquisition code |
| `generation_registry.GenerationPipelineSettings.resolve_count` | `GenerationPipelineSettings.n` | image count a generation request resolves to (generation_pipeline) |
| `generation_registry.GenerationPipelineSettings.select_generator` | `GenerationPipelineSettings.default_generator` | selects the generator route (generation_pipeline, gemini_generator, image_generation_client) |
| `image_generation.FluxGenerationSettings.geometry_divisor` | `FluxGenerationSettings.geometry_multiple` | pixel-grid multiple every generated size is validated against (image_generation, flux2_image_backend) |
| `image_generation.FluxGenerationSettings.guidance_policy` | `FluxGenerationSettings.guidance_mode` | selects distilled versus true-CFG request rules (image_generation, flux2_image_backend) |
| `image_generation.FluxGenerationSettings.seed_minimum` | `FluxGenerationSettings.min_seed` | lowest seed a generation request may carry (image_generation, generation_pipeline_runtime) |
| `image_generation.GenerationEncodingSettings.parameters` | `GenerationEncodingSettings.jpeg_quality`, `GenerationEncodingSettings.jpeg_subsampling`, `GenerationEncodingSettings.png_compress_level`, `GenerationEncodingSettings.webp_lossless`, `GenerationEncodingSettings.webp_method`, `GenerationEncodingSettings.webp_quality` | encoder parameters of generated images (flux2_image_backend, reference_generation) |
| `vlm_selection.VlmSelectionSettings.descriptor` | `VlmSelectionSettings.providers`, `VlmSelectionSettings.roles` | resolves the VLM provider descriptor used by prompt_enhancement and requirement_runtime |

Resolved entries (`RESOLVED_ENTRIES`): key, output, entry, consumer. `resolve_runtime_settings` stores the resolved value in `component_paths` and a runtime module reads the entry.

| Key | Entry | Consumer |
|---|---|---|
| `config.EditorServiceSelectionSettings.http_evidence_path` | `http_evidence` | `flux2_private_http.py` |
| `config.GenerationStoreSettings.database_path` | `generation_database` | `generation_pipeline_runtime.py` |
| `config.KnowledgeEmbeddingSettings.cache_path` | `knowledge_embedding_cache` | `knowledge_runtime.py` |
| `config.KnowledgeEmbeddingSettings.capability_evidence_path` | `knowledge_embedding_capability_evidence` | `knowledge_runtime.py` |
| `config.KnowledgeEmbeddingSettings.snapshot_path` | `knowledge_embedding_snapshot` | `knowledge_runtime.py` |
| `config.KnowledgeEmbeddingSettings.temp_path` | `knowledge_embedding_temp` | `knowledge_runtime.py` |
| `config.KnowledgeIndexSettings.snapshot_path` | `knowledge_index` | `knowledge_runtime.py` |
| `config.KnowledgeStoreSettings.blob_root` | `knowledge_blob_root` | `knowledge_runtime.py` |
| `config.KnowledgeStoreSettings.database_path` | `knowledge_database` | `knowledge_runtime.py` |
| `config.LoopbackTestSecuritySettings.credential_project_root` | `service_credential_root` | `qwen_client.py` |
| `config.OpenAIImagesEditorSettings.capability_evidence_path` | `openai_images_capability_evidence` | `external_openai_services.py` |
| `config.RuntimeSettings.paths` | `cache_root` | `managed_service_server.py` |
| `config.VisionReasoningEvidenceSettings.output_directory` | `vision_reasoning_evidence` | `qwen_client.py` |
| `config.VisionSettings.artifact_manifest_path` | `vision_artifact_manifest` | `cli.py` |
| `config.VisionSettings.gguf_model_path` | `vision_gguf` | `cli.py` |
| `config.VisionSettings.mmproj_path` | `vision_mmproj` | `cli.py` |
| `config.VisionSettings.runtime_executable_path` | `vision_runtime_executable` | `qwen_service.py` |

## R3-MERGED-VLM (keys added after the baseline)

Batch M1 added the `merged_vlm` block and its contract (`merged_vlm_contract.py`); batch M2 made the three request-bound keys (`max_concepts_per_call`, `description_max_characters`, `max_reason_characters`) read through the reference stages. Batch M3a wires the call: all eight keys now have a served-path reader and no `known-defect:R3-MERGED-VLM` row remains; fix round 1 added a ninth, `reference_leak_min_span_bytes` (the shortest copied span of a shown concept description that a generation prompt may not repeat, R-261), read by `merged_generation_step`. The assembly (`requirement_runtime.requirement_audit_runtime_from_settings`) reads `mode`, builds the service from the three limits, `local_attempts` and the two timeouts (the transport request timeout and the derived stage budget `MergedVlmSettings.stage_seconds`), and `merged_generation_step` reads `candidate_check`. Per-key override tests that exercise those readers are in `tests/unit/test_merged_vlm_assembly.py`. Evidence: code inspection plus tracked tests over labelled doubles; nothing was run live (live behaviour is batch M5). Batch M3c added a tenth key, `edit_check_timeout_seconds` (below), and gave `candidate_check` a second reader on the edit side; override and refusal tests are in `tests/unit/test_merged_vlm_config.py` and `tests/unit/test_edit_model_check.py`.

| Key | Served-path reader |
|---|---|
| `config.MergedVlmSettings.mode` | `requirement_runtime.requirement_audit_runtime_from_settings` (assembly), `generation_pipeline_runtime.merged_generation_step` |
| `config.MergedVlmSettings.local_attempts` | `merged_vlm_service.MergedVlmService.run` (bounded local calls); capability-bound to the planner's two attempt kinds |
| `config.MergedVlmSettings.local_timeout_seconds` | `MergedVlmService.run` (per-call work deadline) and the `QwenMergedTransport` request timeout |
| `config.MergedVlmSettings.escalation_timeout_seconds` | `MergedVlmService` (derived stage budget; the share is reserved for batch M4) |
| `config.MergedVlmSettings.candidate_check` | `generation_pipeline_runtime.merged_generation_step` (second VLM call allowed or not) and (M3c) `requirement_runtime.requirement_audit_runtime_from_settings` into `merged_vlm_edit.MergedEditPlanner` (`structured_then_vlm` enables the model-checked edit-rewrite admission; `structured_only` keeps the structured reading only) |
| `config.MergedVlmSettings.edit_check_timeout_seconds` (M3c, required, no default) | `merged_vlm_service.MergedVlmService.edit_check_timeout_seconds` into `merged_vlm_edit.MergedEditPlanner.check_rewrite` (one work cap on the slot wait and both calls; the cleanup reserve sits on top; fix round 1: the gate also passes the time left of its planning deadline and the check is withdrawn, no call, unless cap + reserve fits in it) and `MergedVlmSettings.edit_stage_seconds` / `RuntimeSettings.validate_merged_vlm` (stage must fit `correction.service.planning_timeout_seconds`); 15.0 in every committed profile, unmeasured until batch M5 |
| `config.MergedVlmSettings.reference_leak_min_span_bytes` | `generation_pipeline_runtime.merged_generation_step` and (M3b) `requirement_runtime.requirement_audit_runtime_from_settings` into `merged_vlm_edit.MergedEditPlanner.rewrite`, both into `merged_reference_leak.carries_reference_text` (UTF-8 bytes of the folded letters of a copied span; the edit binding records the value) |
| `config.MergedVlmSettings.max_concepts_per_call`, `description_max_characters`, `max_reason_characters` | `MergedVlmLimits.from_settings` in the contract; also stored in each evidence record |
| `config.RuntimeSettings.merged_vlm` | the assembly and `RuntimeSettings.validate_merged_vlm` (cross-field refusals) |

## R3-FEATURES-E2E (text_verification, added by E2c)

E2c added the optional `text_verification` block (decisions 346-348). Its seven keys are validated, credential-registered and covered by tests, but their readers (`ocr_client.py`, the quorum and judge in `text_check.py`) are called by no served module until the coordinator stage lands in E2e, so each is a `known-defect:R3-FEATURES-E2E` row that the detector fails as stale once E2e reads it. Request admission keeps refusing `text_check` and `expected_text` until then, so no accepted field is ignored. T-E2d added the two plan limits; the pure plan (`text_expectations.py`) takes them as arguments and E2e passes them.

| Key | Location | Reader after E2e |
|---|---|---|
| `config.RuntimeSettings.text_verification` | `config.py:10767` | the coordinator text-check stage (block present = text checking configured) |
| `config.TextVerificationSettings.default_mode` | `config.py:8794` | request admission (mode of a request that names none) |
| `config.TextVerificationSettings.min_agreeing_readers` | `config.py:8795` | `text_check.verify_text` quorum |
| `config.TextVerificationSettings.readers` | `config.py:8796` | `ocr_client.text_readers_from_settings` |
| `config.TextVerificationSettings.max_expected_texts` | `config.py:8797` | the coordinator text stage passes it to `text_expectations.plan_text_expectations` |
| `config.TextVerificationSettings.max_expected_text_characters` | `config.py:8798` | the same call |
| `config.TextReaderSettings.reader_id` | `config.py:8774` | `OcrReaderClient` (reply `reader` must equal it) and the verdict's reader id |

## T-LANG-MODEL-FIRST (language_fields, added by S2)

S2 added `requirement_planner.language_fields` (decisions 576, 577). `mode` and `authority` are read at composition (`requirement_runtime.py`); the other four keys are validated, but their readers (the ledger carry that calls the structure check with the quote bound, and the reviewed-path second reader) land in S3/S4, so each is a `known-defect:T-LANG-MODEL-FIRST` row that goes stale, and fails, when its reader lands.

| Key | Location | Reader after S3/S4 |
|---|---|---|
| `config.LanguageFieldsSettings.max_quote_characters` | `config.py:5201` | the ledger carry passes it to `language_fields.evaluate_fields` |
| `config.LanguageFieldsSettings.reviewed_second_reader` | `config.py:5203` | the reviewed-path second reader (negation judge call) |
| `config.ReviewedSecondReaderSettings.mode` | `config.py:5179` | the same reader (`judge` asks the existing negation judge) |
| `config.ReviewedSecondReaderSettings.timeout_seconds` | `config.py:5180` | the same reader (deadline of that one call) |

## Scanner limits

* A read whose receiver the tracker cannot type is `unresolved` and never counted (1431 such attribute reads, mostly generic names such as `name`, `size`, `path`, `status`). A key whose only reads are unresolved shows up as ignored and needs a reviewed consumer row; the 43 rows exist for such chains.
* Bulk copies `Dest(**src.model_dump())` and `Dest.model_validate(src.model_dump())` count as one hop per shared field name (388 recorded).
* Reads from `scripts/`, `tools/` and the frontend are outside the scan; they need `consumed-by-tool` (the test checks that the script reads the field by name or the named component).
* The module graph follows imports (also lazy ones inside functions) and `image_correction.<module>` string references; a module reached only through `importlib` with a computed name is classed unreachable and needs a `REVIEWED_UNREACHABLE` row.
* Only reads that can change behaviour count; whether the changed behaviour is the intended one is not decided here (schema validity never proves correctness).
* Not done: fixing any key; Linux or CI timing of the scan.

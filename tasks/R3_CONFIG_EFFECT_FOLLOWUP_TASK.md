# R3-CONFIG-EFFECT-FOLLOWUP (decision 354; R-254, R-255; decisions 315, 337(1))

Worktree `.tmp/worktrees/r3-config-followup`, branch `r3-config-followup-20261015`, base `a01c50ed`. State: **Step 0 approved by the PM (defaults Q1-Q5 accepted, pending user review); attempt 1 = Batches 1-3, no commit (the PM commits).**

## Attempt 1 working notes (Batches 1-3)

PM conditions:
- Q1: a marker is schema-pinned only when it names a wire protocol or schema, never a model, provider or route (185, 315). Check `VisionSettings.provider`: if it selects a vendor, it goes to Batch 5 as a validated choice. `Segmentation.backend` cites CLAUDE.md section 10.
- Q2: listener digest bytes must stay unchanged, proved by a test.
- Q5: list every newly enforced limit with its committed value.

Detector facts:
- Allowed categories are only: `schema-pinned`, `validation-gate`, `evidence-identity`, `documented-unused-with-decision`, `consumed-by-tool:`, `known-defect:`. A removed field needs no row; a safety-bound invariant lives in source.
- The schema-pinned check needs digit-only decision numbers present in the index, plus a function that mentions the field.
- A validation-gate needs a validator site (kind validator, config-internal or tool) and a test with `raises`, the field name, and the owner or validator name.
- A mapping needs a runtime module and must not be effective without the row.
- The 30 to 127 decision numbers used in `wp8_contracts` comments are not rows of `DECISIONS_INDEX.md` (only 333 and 339 matched the grep; the older index rows live in `tasks/archive/`, still to check).

Done so far (not yet run through the trio):
- `test_config_key_effect.py`: `_undecided` also reads `tasks/archive/DECISIONS_INDEX-*.md` (baseline failure on 315/329). The resolved-entry check accepts the `_MANAGED_PATHS` by-name read for `PathSettings`. New test `test_whole_module_skipped_roots_name_only_non_runtime_modules`.
- R2-1: `_RECORD_TOOL_MODULES` (13 non-runtime modules) plus `_RECORD_CLASSES` (68 runtime `module.Class` rows).
- R2-3: the 7 root mappings are gone. Resolved rows: `cache_root`/`temp_root` → `managed_service_server.py`, `output_root` → `r1_cli_manifests.py`. Finding: `model_root`, `wheelhouse_root`, `build_root` and `secret_root` had no runtime reader; credentials are fixed to `.secrets/<file>` (`_resolve_direct_secret`). They were **removed** from `PathSettings` and `_MANAGED_PATHS` (PM decision pending user review), along with `project_root`.
- Batch 3 started:
  - `ModelSetup.inference_local_only` removed (`config.py`, `b3_cluster_smoke`);
  - `b3_cluster_smoke` no longer sets `build_root`/`wheelhouse_root`.
- Batch 1 rows:
  - `DinoApi.cleanup_timeout_seconds` mapped to `DinoBoundary._stop_owned`;
  - the gemini call limit is `consumed-by-tool:gemini_reference_smoke`;
  - `RequirementPlanner.provider` is documented-unused 329;
  - the 4 `PreservationMetricCalibration` keys are validation-gates, with 4 tests `test_a_drifted_<field>_is_refused_by_the_preservation_gate` in `test_config_effect_gates.py`.
- F4: `EVIDENCE_FUNCTION_NAMES` (`__repr__`, `__str__`, `_labels`, `service_info`, `describe`). Flips:
  - `VisionServiceSettings.max_response_bytes` gets a mapping to `vlm_gateway._forward`;
  - `OpenAIImages.protocol` moves from PINS to the EXEMPTIONS schema-pinned row.
- F5: `Ty.parts` holds positional `tuple[A, B]` types, used in `_bind` and constant Subscript; sorted/set drop the parts. No verdict flip.
- Removed keys to strip from profiles, factories and tests in one final sweep: `paths.{project_root,model_root,wheelhouse_root,build_root,secret_root}`, `model_setup.inference_local_only`. Test refs: `test_config.py:669`, `test_loopback_test_security.py:118,329`, `test_wp12_service_profiles.py:373`.

- Done after the first trio pass:
  - Profile sweep of the removed path and model-setup keys (29 configs; `claude-vlm` now has `paths: {}`). Test refs fixed in `test_claude_fix_round`, `test_config`, `test_loopback_test_security` and `test_wp12_service_profiles`.
  - `host_id` removed, including from `configs/README.md`.
  - R2-2 rows: `HostServiceSet`, `SweepProfile` and `WP8Settings` markers are `schema-pinned` 315 with their loaders (`_ROOT_MARKER_REASON`).
  - `VlmProviderDescriptor.provider_id` was **kept**, as `evidence-identity` (`role_call_identity` dumps the descriptor and digest; removing it changes call-identity digests). This deviates from the plan.
  - Trio: 78 passed.
- WP8 (in progress). Frozen settings are re-parsed at validate (`wp8_evaluation.py:2043`), so WP8 fields are **not removed**.
  - Unpinned to `StrictInt ge=0` and consumed by a tool:
    - `max_regressions` (wp8_report);
    - `baseline_mask_dilation_px` and `inner_feather_px` (wp8_evaluation `validate_route_profile`; the message changed).
  - Tests updated: INVALID_PROFILES (negative or missing), `test_tool_thresholds_are_profile_values`, `test_route_profile_follows_the_configured_baseline_dilation`.
  - To do, `evidence-identity` rows:
    - `kept_host_decision`/`unattended_batch_decision` → `wp8_evaluation.py|prepare_run`;
    - `accepted_revision`/`initial_placement_policy` → `wp8_grounding.py|evaluate_gate`;
    - `defect_order` → `wp8_evaluation.py|select_dilation`;
    - `private_delivery_mode` → `wp8_report.py|render_report`;
    - `ScorerIdentity.host`/`role` → `select_dilation|model_dump`;
    - VlmDiagnostic `purpose`/`data_boundary`/`provider` → `vlm_diagnostic.py|GeminiDiagnosticStageClient._labels`.
  - To do, `consumed-by-tool` rows:
    - `run_root` → `src/image_correction/wp8_evaluation.py` with evidence `wp8_contracts.py|PathSettings.run_root_for`;
    - `scratch_root` → `scripts/wp8_editor_comparison.py` (the test's non-src branch needs `file|function` evidence support);
    - sweep `count_set`/`runtime_profile` → `scripts/sam_count_dump.py`.
  - Stay `known-defect` (unread; WP8 closed; removing them breaks frozen replay): `images_edit_retries`, `quality_generations_per_row`, `max_resident_heavy_models`.
  - All WP8, VlmDiagnostic and tool rows above are done (trio + wp8 tests 329 passed).
- Batch 3 done so far (810 passed on trio + touched config tests after the execution step):
  - `ExecutionSettings.strategy`/`gpu_count`/`save_artifacts` removed; `_EXECUTION_INVARIANT_KEYS` gone; validator `workers_match_ids` uses `len(gpu_ids)`; `correction_runtime` `save_artifacts` field/check removed (retention unconditional, safety-bound comment in `ExecutionSettings`). New tests `test_config_rejects_worker_count_mismatch`, `test_execution_refuses_removed_restating_keys`, `test_no_execution_key_is_omittable`.
  - `SegmentationSettings.gpu_count` removed (checks use `len(gpu_ids)`); refusal row `{"gpu_count": 1}` in `test_segmentation_rejects_insecure_or_sequential_profiles`.
  - `ClaudeSettings.max_attempts_per_call` removed; `review_references.py` uses the existing `attempts_per_call` property (1 + `sdk_max_retries`).
  - `LocalEditor.mask_white_means_edit` removed (protocol-bound comment). `LocalEditor.flux_reference_ceiling` removed; the FLUX hard limit is capped by `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` (4); `test_flux_reference_ceiling.py` rewritten. Neither key is in `generation_listener_digest`; both leave `edit_evidence_projection()`, so a recorded projection that carries them is now refused (fail-closed; re-qualify). Report this to the PM.
  - `LocalEditor.service_api_key_file`: **kept** (it is in `generation_listener_digest`, `managed_service_server.py:580`; removal changes digest bytes). Reclassify as evidence-identity `managed_service_server.py|generation_listener_digest`.
  - `LocalEditor.text_encoder_artifact_manifest_path`: `editor_service.py:1523` reads the Qwen class field, not this one; for FLUX the validator forces the approved constant and `flux2_artifacts` loads the constant. In the digest (`managed_service_server.py:656`). Decision pending: evidence-identity (digest) like `service_api_key_file`.
  - Sweep scripts: `.tmp/r3cf/sweep_exec.py`, `drop_key.py`, `drop_any.py`.

- Batch 3 finished:
  - `service_api_key_file` + `text_encoder_artifact_manifest_path`: evidence-identity row (`generation_listener_digest`).
  - `EditorServiceSelection.http_evidence_sha256`: CONSUMER_MAPPINGS `managed_service_server.py|_verified_evidence`, token `_sha256` (read as `f"{prefix}_sha256"`).
  - `EditorServiceSelection.tls_ca_bundle_file`: **kept and wired as a gate**, not removed (removal would change the route `model_dump` in FLUX/Qwen HTTP `configuration_sha256`). New `EditorSettings.validate_project_route_ca_bundle` refuses a project route whose CA differs from its local binding (the client trusts the binding's). Test `test_r1_local_routes.py::test_named_local_route_refuses_a_ca_bundle_the_client_would_ignore`.
  - Dino `modalities` (artifact-bound), `fp16_proven_safe` (float16 admitted by drift evidence), `unload_when_idle`/`idle_timeout_seconds` (safety-bound; dispatcher always unloads, `dino_service.py:188-193`) removed from schema, validator, 3 dino profiles, tests (`test_removed_restating_keys_are_refused`). DINO `identity_sha256` (full settings dump, `X-Dino-Identity`) changes; no client pins it.
  - Retrieval `knowledge_path`/`embedding_model_path`/`device`: deferred to Batch 6 (r3-kb-import touches retrieval).
  - Golden listener digests: `test_image_generation_fix_round.py::test_removed_config_keys_leave_listener_digest_bytes_unchanged` (4 dev listeners; values computed from base HEAD, identical now).
  - F4/F5 scanner tests added; F5 fix: negative literal index (`[-1]`, `UnaryOp(USub)`) now resolves the positional part (`_int_index`).
  - Docs: configs/README (execution, segmentation, FLUX limit, Claude attempts), R3-auto-add, notes README, N067, N068, N069.
- Results: trio 86 passed; trio + 9 touched files 1145 passed (before the CA/scan fixes). Ratchet: known-defect rows 92 (base) -> 45.
- Final checks (attempt 1, after all fixes):
  - Detector trio + `test_r1_local_routes.py` + `test_flux_reference_ceiling.py`: 100 passed.
  - Broad run (107 touched/profile files, `-n 2`): 7076 passed, 20 failed, 725 errors. The 725 errors and the `test_b3_correction_setup`/`test_b3_wire_ownership`/`test_flux2_generation_a2`/receipt failures were my second concurrent pytest deleting the shared basetemp (`popen-gw*` FileNotFoundError); 2 scan failures were a mid-edit read. Isolated rerun of the 17 affected files: 1560 passed, 15 failed.
  - Of those 15: 9 were `test_auto_reference_off_golden.py` whole-config pins, expected because schema keys were removed. They were recomputed with the test's own procedure and commented (11 passed). The other 6 fail identically on a clean `git archive HEAD` (`a01c50ed`) export, so they predate this attempt and are not in scope:
    - `test_b3_response_boundary.py::test_typed_shapes_equal_the_services_own_dataclasses_and_snapshots` (extra `warm`);
    - `test_image_generation.py::test_smoke_artifacts_metadata_and_failure_with_labelled_client_double[True/False]` and `test_image_generation_fix_round.py::test_smoke_distinct_seed_groups_httpx2_and_arbitrary_failure_marker[True/False]` (`SimpleNamespace` has no `preflight_profile`);
    - `test_vlm_diagnostic_config.py::test_every_tracked_runtime_profile_declares_the_key` (`configs/evaluation/r3-e2e-collector.example.yaml`).
  - Ruff check + format: clean on all changed Python files. Mypy (project config, `src/image_correction`): no issues in 298 files.
  - Mutants (scratch copy, focused tests, limiter; rc=2 is the limiter's exit code on failure):

    | Mutant | Target | Result |
    |---|---|---|
    | M1 | CA gate disabled | killed (1 failed) |
    | M2 | execution worker-count check | killed (1 failed) |
    | M3 | FLUX hard limit off by one | killed (1 failed) |
    | M4 | `_int_index` sign lost | survived at first (equivalent for a 2-tuple); killed (1 failed) once the F5 test was changed to `tuple[A, A, B]` |
    | M5 | segmentation worker-count check | killed (1 failed) |
    | M6 | Claude attempts (`sdk_max_retries`) | killed (2 failed) |

Next: PM review of Batches 1-3; Batches 4-5 as separate attempts; Batch 6 after the `r3-kb-import` merge.

## Step 0

### Unknowns and failure modes

- Removing a field breaks ignored local profiles (`extra="forbid"`): the PM must apply the key list below before merge.
- `resources.py`, `qwen_service`, and `deterministic_composite.py` are in evidence hash scopes (`tests/unit/test_evidence_hash_scopes.py:130,196,275`). Wiring there changes scope digests, so those batches are high risk.
- Batch 6 (knowledge) and the `max_reference_images` rows overlap Phase A (`r3-kb-import`, request contract v2). They run last, after that merge.
- Enforcing a limit that profiles declare but runtime ignores can refuse jobs that pass today. These rows are listed for user review.
- Line numbers in the findings note are stale (about +10 in `config.py`). Every row was re-checked by Grep before it was planned.

### Questions (ranked; conservative default applied if unanswered, logged as "PM decision pending user review")

1. **Wire markers (open PM Q4 in the findings note).** Can a single-value wire marker be `schema-pinned` as protocol-bound, citing 315? This covers `HostServiceSet.schema_version`, `SweepProfile.schema_id`, `WP8Settings.schema_version`, `VisionSettings.protocol`/`provider`, `backend_extension_policy` ×2, and `SegmentationSettings.backend` (section 10: SAM 3 via Transformers). *Default: yes. Adding a value needs a new adapter, not a profile edit.*
2. **Process and recovery safety pins:**
   - `server_workers` ×6;
   - `retry_ambiguous_outcomes`;
   - `CorrectionStore.recovery_policy`;
   - offline-load pins ×4 (`LocalEditor` and `Segmentation` `local_files_only`/`offline_only_startup`).

   *Default: remove each field and keep a classified `safety-bound` source invariant: one process for in-process queues, leases and ledgers; never re-send an ambiguous paid call; never auto-resume; offline load per section 6. Current behaviour does not change. The listener identity digest keeps the same bytes.*
3. **`transport_retries` ×4** (Vision, OpenAIImages, KnowledgeEmbedding, Retrieval). *Default: unpin to a validated int (precedent 319(7)/321(2)). Profiles stay at 0. Implement counted retries through the SDK's documented retry argument, after checking it for the pinned version.*
4. **Model and RAM pins.**
   - `FluxGenerationSettings.guidance_mode`. *Default: `artifact-bound` (FLUX.2 Klein is a distilled checkpoint); remove the field; `guidance_policy()` returns the constant.*
   - `weellm_cache_to_ram`. *Default: unpin to `StrictBool`; profiles stay false; true is refused unless a declared RAM budget covers the model.*
5. **Paid model, permission and newly enforced limits:**
   - Keep `ClaudeEscalation.model_id == ClaudeSettings.model_id` (316(3))? *Default: keep the equality; the escalation path reads its own `model_id`.*
   - Enforce limits that profiles declare but runtime ignores today (Batch 5 rows marked U). *Default: enforce them, fail closed.*

### Plan (outcome per row; risk per batch)

The **detector trio** is `test_config_key_effect.py`, `test_config_effect_gates.py` and `test_config_effect_scan.py`. Every batch shrinks the ratchet list and runs the trio.

**Batch 1: detector and P3s, low risk (no runtime change, 10 rows).**

| Row | Outcome | Reason |
|---|---|---|
| R2-1 | Mappings name `module.Class` | Today the rows skip whole modules |
| R2-2 `SweepProfile.schema_id`, `WP8Settings.schema_version` | Move to `schema-pinned` | Wire ids (Q1) |
| R2-3 `PathSettings.*_root` ×7 | Mappings name the runtime readers | Today they name the resolver |
| F4 | `_labels`, `__repr__`, `service_info`/`describe` count as evidence | They are not runtime reads |
| F5 | `tuple[A, B]` returns typed positionally | Element types collapse today |
| `DinoApiSettings.cleanup_timeout_seconds` | `CONSUMER_MAPPINGS` row | Read at `dino_server.py:103` through `SimpleNamespace(**api.model_dump())` |
| `RequirementPlannerSettings.gemini_reference_evidence_logical_call_limit` | `consumed-by-tool:gemini_reference_smoke.py` | Smoke-only budget |
| `RequirementPlannerSettings.provider` | `documented-unused-with-decision` 329 | Old planner switches stay and must agree with the chain |
| `PreservationMetricCalibrationSettings.*` ×4 | `validation-gate` | `_verify_preservation_metrics` refuses uncalibrated metrics at load; named refusal test |

**Batch 2: evaluation and diagnostic tools, low risk (24 rows).**

| Row | Outcome | Reason |
|---|---|---|
| WP8 `kept_host_decision`, `unattended_batch_decision`, `initial_placement_policy`, `inner_feather_px` | `schema-pinned` | Code cites decisions 126, 127, 124b/127 and 30 |
| WP8 `C2Settings.accepted_revision` | `artifact-bound` | Accepted C2 revision identity |
| WP8 `private_delivery_mode`, `baseline_mask_dilation_px`, `defect_order`, `max_regressions`, `images_edit_retries`, `quality_generations_per_row`, `max_resident_heavy_models` | Unpin to validated values plus `consumed-by-tool:wp8_*` | Tool choices with no decision (315) |
| WP8 `PathSettings.run_root`, `scratch_root` | `consumed-by-tool` | WP8 resolver |
| WP8 `ScorerIdentity.host`, `role` | `evidence-identity` | Recorded scorer identity |
| Sweep `InputSettings.count_set`, `runtime_profile` | Wire into the sweep tool, or remove if unread | Verify first |
| `VlmDiagnosticSettings.purpose`, `data_boundary`, `provider` | `schema-pinned` with the WP9 decision if found; else unpin | Tool-only |
| `HostServiceSet.schema_version` | `schema-pinned` (Q1) | Wire id |
| `HostServiceSet.host_id` | Remove | No consumer; the lease directory is the shared key |
| `VlmProviderDescriptor.provider_id` | Remove | Duplicates the registry key (`vlm_selection.py:273`) |

**Batch 3: dead or duplicate config, low-to-medium risk (no runtime change, wide profile sweep, 21 rows).**

| Row | Outcome | Reason |
|---|---|---|
| `ModelSetup.inference_local_only` | Remove | No read; offline load handled per Q2 |
| `PathSettings.project_root` | Remove | `Literal["."]`, no read |
| `ExecutionSettings.strategy` | Remove | Section 8 mandates the dynamic queue |
| `ExecutionSettings.gpu_count`, `SegmentationSettings.gpu_count` | Remove | Must equal `len(gpu_ids)` |
| `ExecutionSettings.save_artifacts` | Remove; `safety-bound` | `correction_runtime.py` refuses false; retention is required for evidence binding |
| `ClaudeSettings.max_attempts_per_call` | Remove | Equals `1 + sdk_max_retries` (321(2)) |
| `LocalEditor.mask_white_means_edit` | Remove; `protocol-bound` | Mask polarity of the wire |
| `LocalEditor.flux_reference_ceiling` | Remove | `reference_hard_limit` is the honoured value |
| `EditorServiceSelection.tls_ca_bundle_file` | Remove | Never read; the client uses the bound backend block (`editor_client.py:500`) |
| `LocalEditor.service_api_key_file` | Remove the duplicate | Route copy is loaded; equality at `config.py:9213`; verify first |
| `DinoSettings.modalities` | Remove; `artifact-bound` | Image model |
| `DinoSettings.fp16_proven_safe` | Remove | Equals `dtype == float16` |
| `DinoSettings.unload_when_idle`, `idle_timeout_seconds` | Remove; `safety-bound` | Section 8 lifecycle; `le=0` clamp |
| `RetrievalSettings.knowledge_path`, `embedding_model_path`, `device` | Remove if legacy, else wire | Verify first; may move to Batch 6 |
| `EditorServiceSelection.http_evidence_sha256` | Wire | Verify the file digest at load (as `capability_evidence` does) |
| `LocalEditor.text_encoder_artifact_manifest_path` | Mapping if `editor_service.py:1523` is the consumer, else wire | Verify first |

**Batch 4: permission gates and the Claude rows, high risk (security, authorization; 2 reviewers; 10 rows).**

| Row | Outcome | Reason |
|---|---|---|
| `PolicySettings` and `contracts.CorrectionPolicy` `reference_asset_paste`/`generated_region_reinsert` ×4 | `validation-gate`; `safety-bound` | Section 10 pixel integrity; owner refusal tests |
| `OpenAIImages.model_license_acknowledgement` | `validation-gate` | License refusal |
| `ClaudeSettings.approved_model_ids` | `validation-gate` | 316(3), Gemini precedent |
| `ClaudeEscalationBudget.max_calls_per_key_per_day` | `validation-gate` | User spend ceiling (296a, 312c) |
| `ClaudeEscalation.model_id` | Wire into the escalation call | Q5 |
| `GenerationPipeline.host_class`, `Generator.host_scope` | `validation-gate` | 280/313(d) host refusal; confirm with the PM |

**Batch 5: runtime wiring, high risk (hash scopes, lifecycle; 2 reviewers; 14 rows). U marks a newly enforced limit (Q5).**

| Row | Outcome | Reason |
|---|---|---|
| `SamCountRoute.concept_copy_max_distance` | Wire into the count-route copy guard | 333(2)/339(2) |
| `CorrectionPreservation.max_feather_pixel_passes` (U) | Per-request check in `deterministic_composite` | Hash scope |
| `Execution`/`LocalEditor`/`Segmentation` `allow_warm_pool` | `validation-gate` (320(2) permission) | — |
| `Execution.resource_residency` | Runtime reads it (`resources.py:998`, `qwen_service.py:865`) | Same as editor and SAM |
| `WarmPool.approval_decision`, `profile_label` | Recorded in warm-pool status evidence | User-approved warm pool, section 8 |
| `VisionService.service_id` | Wire as the gateway cache/temp scope | As `managed_runtime_environment` does |
| `GeminiGenerator.max_input_tokens` (U) | Admission token check | As `claude_client.py:662` |
| `GeneratorBatch.status`, `measurement_sha256`, `measured_binding_sha256` | Wire the measured batch size, or `evidence-identity` | Verify first |
| `GenerationCorrection.max_reference_images`, `CorrectionPolicy.max_reference_images` (U) | Wire at admission | After the Phase A request v2 merge |

**Batch 6: knowledge, medium risk (after `r3-kb-import` merges; 9 rows).**

| Row | Outcome | Reason |
|---|---|---|
| `KnowledgeIndex` `dense_backend`, `fusion_algorithm`, `lexical_backend` | `artifact-bound` | Index format identity bound in the snapshot digest |
| `KnowledgeStore.failed_import_blob_policy` | `safety-bound` | Content-addressed retention |
| `KnowledgeEmbedding.allow_download`, `unload_when_idle` | Remove | External client has no local model |
| `KnowledgeEmbedding.transport_retries`, `Retrieval.transport_retries` | Per Q3 | — |
| `Retrieval.backend_extension_policy` | Per Q1 | — |

**Batch 7: user-decision rows; each applies the Q2-Q4 default if unanswered.** Rows: `server_workers` ×6, offline pins ×4, `retry_ambiguous_outcomes`, `recovery_policy`, `Vision`/`OpenAIImages` `transport_retries`, `guidance_mode`, `weellm_cache_to_ram`, `VisionSettings.protocol`/`provider`, `OpenAIImages.backend_extension_policy`, `Segmentation.backend`.

### Tests per batch

- **All batches:**
  - the detector trio;
  - an override test and a refusal test (missing or invalid value refused) for every wired row;
  - an owner refusal test, run with `pytest.raises`, for every new `validation-gate`;
  - 3-10 targeted mutants (decision 110).
- **Batches 3-7** change profiles or validators:
  - every test that sweeps `configs/*.yaml`: `test_*config*`, `test_wp12_service_profiles`, `test_r3_gen_8gb_profile`, `test_generation*`, `test_r1_local_routes`, `test_vlm_selection`, `test_image_generation`, `test_auto_reference_off_golden`, `test_json_depth`, `test_verifier_select`;
  - update `tests/support/tracked_profiles.py` and `tests/config_factories.py`.
- **Batches 4-6:** `test_evidence_hash_scopes.py` (scope digests re-recorded with the reason), and `test_auto_reference_reader_inventory`.
- **Acceptance:** the broad merge delta set (LESSONS) once; Ubuntu CI on push is canonical.

### Ignored local-profile keys the PM must remove (if the defaults apply)

Removed in attempt 1 (a local profile still carrying one is refused with "Extra inputs"):
- `paths.project_root`, `paths.model_root`, `paths.wheelhouse_root`, `paths.build_root`, `paths.secret_root`; `model_setup.inference_local_only`
- `execution.strategy`, `execution.gpu_count`, `execution.save_artifacts`; `segmentation.gpu_count`
- `claude.max_attempts_per_call`
- `editor.local.mask_white_means_edit`, `editor.local.flux_reference_ceiling` (also under `editor.local_services.*`)
- `dino.modalities`, `dino.fp16_proven_safe`, `dino.unload_when_idle`, `dino.idle_timeout_seconds`
- `host_id` in host sets

Newly refused value (not a key): an `editor.services.*` project route whose `tls_ca_bundle_file` differs from its local binding's.

Kept (no local-profile change): `editor.local*.service_api_key_file`, `editor.services.*.tls_ca_bundle_file`, the vision-registry `provider_id`.

Planned for Batches 4-5 (not yet removed): `knowledge.embedding.allow_download`, `knowledge.embedding.unload_when_idle`; Q2 `*.server_workers`, `local_files_only`, `offline_only_startup`, `retry_ambiguous_outcomes`, `recovery_policy`; Q4 `guidance_mode`.

### Research required before code

| Question | Source |
|---|---|
| Retry argument of the pinned OpenAI and httpx clients (Q3) | Library source in `.venv` |
| WP9 decision for the VlmDiagnostic pins | `DECISIONS_INDEX` and archive |
| Whether the C2 revision and the WP8 decision citations in the code are current | `wp8_contracts.py` |
| Retrieval legacy paths | Callers |

Reuse `docs/note/R3-config-effect-findings.md`. Evidence so far comes from code inspection only (rows above).

### Configuration impact

The config schema and every tracked profile change. Fields are removed, unpinned, or wired, as in the tables. Each wired or unpinned value gets validated config, an example profile, an override test and a refusal test.

### Finish line

The ratchet list is empty, or each remaining row is classified with a cited decision. The detector trio and the delta set are green. Docs are updated once at acceptance: the findings note, `docs/note` index, and the config docs. The Configuration audit is given row by row.

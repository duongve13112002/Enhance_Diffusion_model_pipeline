> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SAM-DECLARE Attempt 1

## Task brief

- **Responsible role:** Configuration validation
- **Difficulty and assigned model:** Configuration validation, not high-risk; requested GPT-6 Luna (runtime model identity is not exposed in this session)
- **Reasoning effort:** Medium
- **Objective:** Require explicit SAM admission and batching settings; resolve the active `retrieval` block; update profiles without changing effective values.
- **Current status:** DONE with eight failures in the broader configuration-importing regression set; changed behavior tests and focused config suite pass.
- **What was already done:** Read repository start files, lessons digest, and task template; traced `RuntimeSettings.retrieval` callers.
- **Scope and affected files:** `src/image_correction/config.py`, committed runtime profiles, focused configuration tests, this task report.
- **Expected output:** Fail-closed key-specific configuration validation, explicit profiles, targeted tests and checks, sibling sweep.
- **Acceptance criteria:** Per-key omission refusal and override tests; committed profile load sweep; unchanged effective values; targeted mutants on copied source; Ruff, format check and mypy.
- **Constraints and security cautions:** Project `.venv`, no network/GPU/model/provider; PM authorized direct sequential pytest/mutant runs as an exception to the machine-wide slot limiter; no Git writes; do not inspect `.secrets`.
- **What must not be repeated:** No model or provider qualification; no unrelated defaults cleanup.

### Research required before code

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What profile omission gate is established? | `src/image_correction/config.py` at worktree base `eee5738`, `load_runtime_settings` and vision profile validation | Raw | Loader checks raw YAML keys before model validation and raises a key-specific `ConfigurationError`; vision also has model-field presence validation. | source-verified |
| Is `RuntimeSettings.retrieval` unused? | `src/image_correction/external_openai_services.py`, `knowledge_production.py`, `config.py`; repository caller search | Raw | No: production adapters and knowledge/config resolution consume it. Removal would break active paths. | source-verified |
| Which SAM profile values are currently effective? | `SegmentationSettings` defaults in `src/image_correction/config.py` and committed SAM sections | Raw | Admission/batching defaults are 16 MiB image, 16 Mi pixels, 32 MiB body, queue 32, batch/concurrency 2, 10 ms window, 120 s deadline. | source-verified |
| Where is the referenced N067 note? | Requested `docs/note/N067-feature-configuration-matrix.md`; `rg --files docs/note` | Raw | The path is absent from this checkout, so the task used the supplied finding and source/profile evidence. | source-verified |

### Configuration impact

The eight SAM admission/batching values (`max_image_bytes`, `max_image_pixels`, `max_request_body_bytes`, `max_queue_depth`, `max_batch_size`, `max_concurrent_requests`, `batch_window_milliseconds`, `request_deadline_seconds`) must be declared whenever a segmentation block is present. The active top-level `retrieval` block must be made explicit where the composite runtime profile uses it. Profile values will preserve current effective defaults. Schema/source: `SegmentationSettings`, `RetrievalSettings`, and raw-profile checks in `load_runtime_settings`; examples: committed profiles with segmentation/retrieval; tests: per-key omission and override plus profile-load/effective-value checks.

## Completion report

- **Work completed:** Added an eight-key SAM admission/batching raw-profile gate with a key-specific `ConfigurationError`; made the active `retrieval` section required on full runtime profiles; added former effective values to full profiles that omitted retrieval and SAM profiles that omitted SAM budgets; added focused omission and override tests.
- **Result and evidence:** `test_config.py` and `test_config_r1_edges.py`: 270 passed. The 122 other `test_*.py` files selected by `rg -l` collected 9,468 tests: 9,407 passed, 52 skipped, 9 failed. One failure was the old B3 omission test now contradicted by the required-key behavior; it was updated, and both its parameter cases passed in a targeted rerun. Eight unrelated failures remain (listed below). Ruff check passed; exact format-check output: `3 files already formatted`. Mypy passed: `Success: no issues found in 1 source file`. Import-origin assertions passed for the worktree source and copied mutant tree. No network, GPU, model, download, or provider call occurred.
- **Important changes and reasons:** `retrieval` is active, not dead: consumers include `external_openai_services.py`, `knowledge_production.py`, and `config.py`. Its removal would break active paths. Nineteen full profiles now declare the former retrieval defaults; the external embeddings example retains its existing external values. SAM keys are checked before Pydantic source defaults apply.
- **Problems, risks and remaining work:** The broader suite retains eight failures outside the changed behavior: `test_windows_venv_launcher_and_real_child_share_the_owned_job` and `test_cli_selects_a_capacity_one_listener_by_its_local_services_key` require a worktree `.venv` which is absent; `test_development_and_evaluation_profiles_order_flux_before_sdxl` observes Qwen before Flux; `test_production_composition_selects_flux_first_only_with_current_evidence` rejects the test callback route set; `test_qwen_route_budget_counts_every_ordered_reference` and `test_registration_and_import_count_the_exact_reference_sizes` fail Qwen budget assertions; `test_installed_weellm_distribution_is_the_pinned_git_build` rejects the installed distribution; `test_configuration_factories_consume_non_default_operational_values` rejects the test's candidate timeout. The B3 regression was corrected and its targeted rerun passed. The referenced N067 note is absent from this checkout. Task-owned scratch was removed. No live SAM/provider/model evidence was attempted.

### Research evidence

See the pre-code table above. No external library behavior or API is changed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Image byte admission limit | `segmentation.max_image_bytes` | Existing integer bounds plus required raw YAML key | Every profile with segmentation | Omission refusal and `+1` override passed in focused suite | configurable |
| Image pixel admission limit | `segmentation.max_image_pixels` | Existing integer bounds plus required raw YAML key | Every profile with segmentation | Omission refusal and `+1` override passed in focused suite | configurable |
| Request body admission limit | `segmentation.max_request_body_bytes` | Existing integer bounds plus required raw YAML key | Every profile with segmentation | Omission refusal and `+1` override passed in focused suite | configurable |
| Queue depth | `segmentation.max_queue_depth` | Existing integer bounds plus required raw YAML key | Every profile with segmentation | Omission refusal and `+1` override passed in focused suite | configurable |
| Micro-batch size | `segmentation.max_batch_size` | Existing bounds and frame/concurrency checks plus required raw YAML key | Every profile with segmentation | Omission refusal and valid `+1` override passed in focused suite | configurable |
| Concurrent request cap | `segmentation.max_concurrent_requests` | Existing integer bounds plus required raw YAML key | Every profile with segmentation | Omission refusal and `+1` override passed in focused suite | configurable |
| Batch coalescing window | `segmentation.batch_window_milliseconds` | Existing integer bounds plus required raw YAML key | Every profile with segmentation | Omission refusal and `+1` override passed in focused suite | configurable |
| Request deadline | `segmentation.request_deadline_seconds` | Existing float bounds plus required raw YAML key | Every profile with segmentation; existing external 300-second values preserved | Omission refusal and `+1` override passed in focused suite | configurable |
| Retrieval backend | `retrieval.backend` | `RetrievalSettings` schema; full-profile section required | 19 full profiles: `local_semantic_index` | Default equality only; no non-default override test claimed | configurable |
| Retrieval device | `retrieval.device` | `RetrievalSettings` schema; full-profile section required | 19 full profiles: `cpu` | Default equality only; no non-default override test claimed | configurable |
| Knowledge path | `retrieval.knowledge_path` | Project-path validation; full-profile section required | 19 full profiles: `./data/knowledge.jsonl` | Default equality only; no non-default override test claimed | configurable |
| Embedding model path | `retrieval.embedding_model_path` | `RetrievalSettings` schema; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| External protocol | `retrieval.external_protocol` | `RetrievalSettings` schema; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Protocol revision | `retrieval.protocol_revision` | `RetrievalSettings` schema; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Endpoint route | `retrieval.endpoint_route` | `RetrievalSettings` schema; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Embedding endpoint | `retrieval.base_url` | URL validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Remote endpoint permission | `retrieval.allow_remote_endpoint` | Strict boolean validation; full-profile section required | 19 full profiles: `false` | Default equality only; no non-default override test claimed | configurable |
| Embedding service key path | `retrieval.service_api_key_file` | Project-local path validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| TLS CA path | `retrieval.tls_ca_bundle_file` | CA bundle validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Embedding model identity | `retrieval.embedding_model` | Bounded model identifier validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Embedding dimensions | `retrieval.embedding_dimensions` | Bounded integer validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Encoding format | `retrieval.encoding_format` | `RetrievalSettings` literal validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Batch size | `retrieval.max_batch_size` | Bounded integer validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Concurrent request cap | `retrieval.max_concurrent_requests` | Bounded integer validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Request timeout | `retrieval.request_timeout_seconds` | Bounded float validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Input character cap | `retrieval.max_input_characters` | Bounded integer validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Response byte cap | `retrieval.max_response_bytes` | Bounded integer validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Transport retries | `retrieval.transport_retries` | Zero-only validator; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |
| Backend extension policy | `retrieval.backend_extension_policy` | `RetrievalSettings` literal validation; full-profile section required | 19 full profiles: `null` | Default equality only; no non-default override test claimed | configurable |

### Sibling sweep

Other source-default blocks with potentially material settings remain outside this fix: `VisionSettings` (runtime, endpoint and artifact identity defaults; it has a narrower required inference-field check), remaining `SegmentationSettings` values (thresholds, query caps, topology and worker limits), `RetrievalSettings` fields when a present block omits fields, `ExecutionSettings` (device/worker and call budgets), and `PolicySettings` (policy defaults, several of which are explicit safety invariants). `EditorSettings` empty route mappings are feature-off defaults. They were not changed. This is a source-level sibling sweep; profile-level proof was blocked by the test gate.

### Changed profiles

`configs/dev.yaml`; `configs/external-editor.example.yaml`; `configs/external-embeddings.example.yaml`; `configs/external-knowledge.example.yaml`; `configs/external-openai-images.example.yaml`; `configs/external-qwen.example.yaml`; `configs/external-sam3.example.yaml`; `configs/external-sglang-qwen-image-2-1.example.yaml`; `configs/external-vllm-omni-flux2-klein-9b.example.yaml`; `configs/external-vllm-omni-flux2-klein.example.yaml`; `configs/flux2-klein-native-mask.example.yaml`; `configs/linux-h200.yaml`; `configs/qwen-image-2-1.example.yaml`; `configs/r1-c06-three-route-evaluation.example.yaml`; `configs/r1-gemini-planner-e2e.example.yaml`; `configs/r1-private-flux-evaluation.example.yaml`; `configs/r1-white-mug-e2e.example.yaml`; `configs/vlm-llamacpp.example.yaml`; `configs/vlm-sglang.example.yaml`; `configs/vlm-vllm.example.yaml`.

### Checks and not_run

| Check | Result |
|---|---|
| `ruff check src/image_correction/config.py tests/unit/test_config.py tests/unit/test_b3_cluster_smoke.py` | Pass: `All checks passed!` |
| `ruff format --check src/image_correction/config.py tests/unit/test_config.py tests/unit/test_b3_cluster_smoke.py` | Pass: exact output `3 files already formatted` |
| `python -B -m mypy src/image_correction/config.py` | Pass: `Success: no issues found in 1 source file` |
| `test_config.py`, `test_config_r1_edges.py` | Pass: 270 passed |
| Remaining 122 config-importing test modules selected by `rg -l` | 9,407 passed, 52 skipped, 9 failed; old B3 request-deadline omission expectation was updated and both targeted cases then passed; eight residual failures listed above |
| Recursive committed runtime profile load and effective-value comparison | Pass within the focused config suite; intentional noncomposable profile retained its registered refusal and its YAML defaults were compared directly |
| Mutant 1: remove `max_image_bytes` from required SAM keys | Killed: per-key omission test failed to receive the key-specific refusal |
| Mutant 2: disable the full-profile retrieval-presence check | Killed: retrieval omission test did not raise |
| Mutant 3: replace the missing SAM key name with `wrong_key` | Killed: per-key omission test rejected the incorrect error key |
| GPU, live SAM, model, download, provider, network | `not_run`: out of scope and unauthorized |

### Exact changed file list

The 20 profile paths above, `src/image_correction/config.py`, `tests/unit/test_config.py`, `tests/unit/test_b3_cluster_smoke.py`, and `tasks/R3_SAM_DECLARE_TASK.md`.

## Handoff

- **Current status:** DONE; report the eight broader-suite residual failures to PM. Task-owned scratch was removed.
- **What was already done:** Added raw SAM key and full-profile retrieval presence checks; updated 20 profiles; ran focused and importer tests; corrected the B3 expected refusal; killed three copied-tree mutants; Ruff and mypy passed; recorded the sibling sweep.
- **What the next agent must do:** Review residual broader-suite failures if they are in scope for a later task; collect the exact changed-file list below for PM integration.
- **What must not be repeated:** Do not remove active retrieval; do not rerun the completed 270-test focused suite, 9,468-test importer suite, or the three killed mutants without a concrete delta.

## P3 Fix Attempt 1 (2026-10-09)

### Task brief

- **Current status:** DONE; directly affected checks pass, with test-file mypy debt and retained schema defaults recorded as residuals.
- **Objective:** Improve null-declaration errors, prove non-default SAM YAML overrides through `load_runtime_settings`, remove the dead B3 assertion branch, and correct the retrieval audit claims.
- **Scope:** `src/image_correction/config.py`, `tests/unit/test_config.py`, `tests/unit/test_b3_cluster_smoke.py`, and this task report only.
- **What was already done:** Attempt 1 review and PM triage accepted the implementation with P3 residuals; prior profile, focused-test, Ruff, and mypy evidence is recorded above.
- **What must not be repeated:** Do not change `SegmentationSettings` source defaults, rerun the broad importer/full suite, or modify profile values.

### Research required before code

| Question | Source | Finding | Class |
|---|---|---|---|
| How does profile loading currently classify null declarations? | `tasks/R3_SAM_DECLARE_REVIEW_GEMINI.md`, PM triage 2026-10-09, and `load_runtime_settings` in `src/image_correction/config.py` | Existing nulls fail closed later but are reported as generic Pydantic validation; the P3 fix changes only reason precision. | source-verified |
| Which profile sections must be explicit for this task? | Current raw-profile gates in `load_runtime_settings`; full-profile and standalone service validators | `segmentation` is required for full, SAM3, and correction profiles; its eight admission fields are key-gated; full profiles require the top-level `retrieval` mapping. | source-verified |
| Is any external API or library behavior changing? | Scope and changed source paths | No; only project-owned YAML pre-validation and tests change. | source-verified |

### Configuration impact

No operational value or schema default changes. Null `segmentation`, SAM admission/batching budget, and full-profile `retrieval` declarations will receive explicit-declaration errors before Pydantic validation. A real external SAM YAML candidate will exercise every non-default override through `load_runtime_settings`. Retained `SegmentationSettings` defaults remain a documented residual for programmatic construction; every YAML profile path continues to enforce explicit budget keys.

### Completion report

- **Work completed:** Null/missing segmentation mappings, null SAM admission keys, and null full-profile retrieval blocks now receive explicit-declaration errors; every SAM budget override is loaded from a temporary YAML profile through `load_runtime_settings`; the B3 test dead branch was removed; retrieval audit cells now state that former-default equality is not a non-default override test.
- **Result and evidence:** `test_config.py` passed 185 tests; the B3 focused cases passed 2; the directly affected WP12 service-profile declaration test passed 1. Three copied-tree mutants were killed. Ruff check passed and exact format-check output was `3 files already formatted`. Mypy passed for `src/image_correction/config.py`; the combined invocation over all three changed files reported 247 errors across test modules, with no diagnostics on the newly added test lines or the edited B3 assertion. `git diff --check` passed.
- **Important changes and reasons:** Runtime checks now test mapping shape and null values before Pydantic conversion so callers receive the explicit key and rule. The override regression uses a uniquely named YAML file in the worktree `configs/` directory and removes it in `finally`. No model/schema default or profile value changed.
- **Problems, risks and remaining work:** `SegmentationSettings` retains the eight source defaults for programmatic construction; PM triage accepted this as a P3 residual while YAML profile loading enforces explicit declarations. Retrieval rows explicitly disclose default equality checks and make no override-test claim. The combined test-file mypy invocation remains non-clean due to existing test-module typing errors. Broad/full suites, unrelated regressions, GPU, live SAM, models, providers and network were not run in this scoped P3 fix.

### Configuration audit corrections

For the 21 `retrieval.*` rows, the evidence cell now reads **Default equality only; no non-default override test claimed**. This accurately describes the profile comparison and avoids presenting it as an override test. The SAM admission/batching rows cite the YAML loader override test, which exercises each non-default value through `load_runtime_settings`.

### Checks and `not_run`

| Check | Result |
|---|---|
| `tests/unit/test_config.py` | Pass: 185 passed |
| `tests/unit/test_b3_cluster_smoke.py::test_b3_omitted_optional_correction_sam_budget_uses_schema_default` | Pass: 2 passed |
| `tests/unit/test_wp12_service_profiles.py::test_yaml_profiles_must_declare_service_profile_and_full_profiles_segmentation` | Pass: 1 passed |
| Null form sweep | Pass: full and standalone segmentation, all 8 SAM keys, and full-profile retrieval |
| YAML override sweep | Pass: all 8 non-default SAM admission/batching values consumed through `load_runtime_settings` |
| Mutant 1: restore segmentation key-presence-only check | Killed by null segmentation regression |
| Mutant 2: ignore null SAM values | Killed by null budget regression |
| Mutant 3: restore retrieval key-presence-only check | Killed by null retrieval regression |
| Ruff check | Pass: `All checks passed!` |
| Ruff format check | Pass: exact output `3 files already formatted` |
| Mypy on `src/image_correction/config.py` | Pass: `Success: no issues found in 1 source file` |
| Mypy on all changed files | Failed: 247 errors in test modules; filtered diagnostics found none on the new tests or changed B3 assertion |
| Broad/importer/full suite and unrelated regressions | `not_run`: expressly excluded by the P3 brief |
| GPU, live SAM, model, download, provider, network | `not_run`: out of scope |

### Changed files

`src/image_correction/config.py`; `tests/unit/test_config.py`; `tests/unit/test_b3_cluster_smoke.py`; `tasks/R3_SAM_DECLARE_TASK.md`.

### Handoff

- **Current status:** DONE; no commit made.
- **What was already done:** Fixed explicit null diagnostics, loader-level override coverage, the B3 dead assertion branch, and retrieval audit wording; ran scoped tests, three copied-tree mutants, Ruff, format, and mypy.
- **What the next agent must do:** PM review and integrate the four listed files; keep the accepted schema-default residual visible.
- **What must not be repeated:** Do not alter profile values or schema defaults; do not run broad importer/full tests for this P3 fix; do not claim the combined test-file mypy run passed.

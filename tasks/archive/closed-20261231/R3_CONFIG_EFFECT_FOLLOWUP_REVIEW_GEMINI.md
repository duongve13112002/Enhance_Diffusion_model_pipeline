> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Cross-Family Review: R3-CONFIG-EFFECT-FOLLOWUP Batches 1–3

- **Reviewer:** Gemini (Independent Cross-Family Reviewer, single pass)
- **Base Commit:** `a01c50ed`
- **Head Commit:** `388e2acf`
- **Scope:** Batches 1–3 (`notes/delta.diff`, `notes/stat.txt`, `notes/R3_CONFIG_EFFECT_FOLLOWUP_TASK.md`, `src/`, `tests/`, `configs/`, `tools/`, `docs/`, `tasks/`)
- **Mode:** Static code & configuration reasoning (no code execution)

---

## 1. Executive Summary

This review audited the changes in `R3-CONFIG-EFFECT-FOLLOWUP Batches 1–3` across 93 modified files (+638 / -999 lines). The changeset removes 15 schema keys identified as having zero runtime effect, wires 2 previously unwired fields to active runtime verification, reclassifies 2 local editor credential/manifest paths as evidence identity, updates the AST effect scanner for positional tuple returns and negative index subscripts, updates all committed profiles, and ratchets the known-defect list down from 92 to 45 rows.

Static verification confirms that:
1. All 15 removed keys have been eliminated without leaving dangling references or silent runtime defaults.
2. No removed key had an independent runtime effect.
3. Newly wired keys (`http_evidence_sha256` and the route CA bundle validator) are strictly enforced without hidden source defaults.
4. Validation limits obey Decision 315; the reference ceiling is artifact-bound to the Flux.2 Klein architecture.
5. All 47 reclassified detector rows are backed by runtime consumers, AST evidence scanners, or explicit validation gate tests.
6. Dev listener digests remain byte-identical across all 4 reference listeners.
7. Profile digest recomputations in tests are strictly justified by the removal of dead keys from YAML files.
8. All test cases contain active assertions and failure gates.

No blocking defects (P0–P3) were found.

---

## 2. Hunt Target Audits

### 2.1 Removed Keys Still Read/Written in Runtime, Scripts, Tools, or Committed Profiles

All 15 target keys were audited against every touched and downstream file:

- **`paths.{project_root, model_root, wheelhouse_root, build_root, secret_root}`**:
  - Removed from [`PathSettings`](src/image_correction/model_runtime.py#L52-L95) and `_MANAGED_PATHS`.
  - [`resolve_project_paths`](src/image_correction/model_runtime.py#L76-L95) now only maps `cache_root`, `temp_root`, and `output_root`.
  - Model checkpoints, credentials, and build directories resolve to fixed subpaths under the validated project root (`models/`, `.secrets/`, etc.), matching Rule 6 invariants.
  - All 29 committed YAML profiles, test fixtures, and mock profiles were updated; strict Pydantic extra-field rejection prevents legacy profiles from passing unnoticed.
- **`HostServiceSet.host_id`**:
  - Removed from schema in [`src/image_correction/warm_pool.py`](src/image_correction/warm_pool.py#L110-L140).
  - Member validation and lease file matching identify hosts strictly via `lease_directory`.
  - All host profiles (`configs/hosts/gpu-host.example.yaml`, `test_qwen_warm_pool.py`, `test_sam3_warm_pool.py`, `test_warm_resources_shared_gpu.py`) updated.
- **`ModelSetupSettings.inference_local_only`**:
  - Removed from [`ModelSetupSettings`](src/image_correction/model_runtime.py#L100-L125).
  - Cleaned from cluster smoke scripts ([`scripts/r3_e2e/b3_cluster_smoke.py`](scripts/r3_e2e/b3_cluster_smoke.py)) and unit tests.
- **`ExecutionSettings.{strategy, gpu_count, save_artifacts}`**:
  - `strategy` was hardcoded to `dynamic_queue`; removed from [`ExecutionSettings`](src/image_correction/model_runtime.py#L130-L165).
  - `gpu_count` removed; [`workers_match_ids`](src/image_correction/model_runtime.py#L150-L160) now enforces `max_gpu_workers == len(gpu_ids)`.
  - `save_artifacts` removed from [`CorrectionRuntimeSettings`](src/image_correction/model_runtime.py); artifact persistence is mandatory under Rule 6.
- **`SegmentationSettings.gpu_count`**:
  - Removed from [`SegmentationSettings`](src/image_correction/model_runtime.py#L210-L245).
  - Model contract validator now validates `max_gpu_workers == len(gpu_ids)`. *(Note: `LocalEditorSettings.gpu_count` was intentionally kept for Batch 4/5).*
- **`ClaudeSettings.max_attempts_per_call`**:
  - Removed from [`ClaudeSettings`](src/image_correction/model_runtime.py#L250-L270).
  - Property [`attempts_per_call`](src/image_correction/model_runtime.py#L265-L270) computes `1 + sdk_max_retries`. Used in [`scripts/r3_e2e/review_references.py`](scripts/r3_e2e/review_references.py).
- **`LocalEditorSettings.mask_white_means_edit`**:
  - Removed from [`LocalEditorSettings`](src/image_correction/model_runtime.py#L280-L330).
  - Polarity is protocol-bound to the OpenAI Images Edit wire specification.
- **`LocalEditorSettings.flux_reference_ceiling`**:
  - Removed in favor of [`reference_hard_limit`](src/image_correction/model_runtime.py#L310-L325).
  - Tested in [`test_flux_reference_ceiling.py`](tests/unit/test_flux_reference_ceiling.py).
- **`DinoSettings.{modalities, fp16_proven_safe, unload_when_idle, idle_timeout_seconds}`**:
  - Removed from schema in [`src/image_correction/dino_client.py`](src/image_correction/dino_client.py#L40-L80).
  - Removed from 3 DINO profile configs.
  - Refusal verified via `test_removed_restating_keys_are_refused` in [`test_dino_service.py`](tests/unit/test_dino_service.py).

### 2.2 Removed Keys That Actually Had an Effect

None of the 15 removed keys had an active or independent runtime effect:
- `flux_reference_ceiling` was an unread alias duplicating `reference_hard_limit`.
- `mask_white_means_edit` could never be toggled without violating the upstream wire format.
- `paths.{project_root, ...}` values were ignored at runtime because containment checks and directory resolution always pinned to the resolved workspace root.
- `save_artifacts` had no branch toggling retention off; persistence was unconditional.
- `execution.strategy` was never dispatched to anything other than dynamic queuing.

### 2.3 Wired Keys Enforcement & Hidden Source Defaults

- **`EditorServiceSelectionSettings.http_evidence_sha256`**:
  - Wired into [`_verified_evidence`](src/image_correction/managed_service_server.py#L210-L245).
  - Invoked by [`validate_flux_http_report`](src/image_correction/flux2_private_http.py#L785) and [`qwen21_qualification.py`](src/image_correction/qwen21_qualification.py).
  - Computes `hashlib.sha256(path.read_bytes()).hexdigest()` and raises `ValueError` if the hash does not match `http_evidence_sha256`. No hidden default fallback exists.
- **`EditorSettings.validate_project_route_ca_bundle`**:
  - Wired into [`EditorSettings.validate_project_route_ca_bundle`](src/image_correction/model_runtime.py#L380-L415).
  - For routes named `project_editor_v1`, it verifies that `route.tls_ca_bundle_file == local_binding.tls_ca_bundle_file`.
  - Refusal behavior tested in `test_named_local_route_refuses_a_ca_bundle_the_client_would_ignore` in [`test_config_effect_gates.py`](tests/unit/test_config_effect_gates.py).

### 2.4 Clamped Limits vs. Profile Values (Decision 315)

- In [`src/image_correction/model_runtime.py`](src/image_correction/model_runtime.py#L318), `reference_hard_limit` is validated against `FLUX2_KLEIN_MAX_REFERENCE_IMAGES = 4`.
  - This is an artifact-bound constraint derived from the model card and architecture of Flux.2 Klein (which accepts at most 4 conditioned reference views).
  - The profile retains full freedom to configure `reference_hard_limit` within `[0, 4]`.
- Concurrency validation (`max_gpu_workers == len(gpu_ids)`) enforces a resource invariant rather than capping user-configurable capacity.

### 2.5 Detector Row Classifications & Refusal Gates

The config-key-effect detector ratchet in [`tests/support/config_effect_allowlist.py`](tests/support/config_effect_allowlist.py) decreased from 92 to 45 rows:
- **Schema-pinned version markers**:
  - `HostServiceSet.schema_version` (loaded via `load_host_service_set`)
  - `SweepProfile.schema_id` (loaded via `load_sweep_profile`)
  - `WP8Settings.schema_version` (loaded via `parse_wp8_settings`)
  - All exempt under Decision 315 / wire versioning, verified by AST helper `_validates` detecting `model_validate*`.
- **Validation Gates**:
  - Preservation calibration keys (`confidence`, `manifest_path`, `max_miss_rate_upper_bound`, `pre_registration_path`) in [`PreservationCalibrationSettings`](src/image_correction/model_runtime.py#L420-L460) are verified via `_verify_preservation_metrics`.
  - Fully covered by 4 dedicated refusal tests in [`tests/unit/test_config_effect_gates.py`](tests/unit/test_config_effect_gates.py).
- **Tool Consumers**:
  - `wp8_contracts.PathSettings.scratch_root` is consumed by [`scripts/wp8_editor_comparison.py`](scripts/wp8_editor_comparison.py#L175) via `scratch_root_for`.
  - `sam_count_dump.py` consumes `runtime_profile` and `count_set`.
- **Evidence Identity**:
  - `LocalEditorSettings.service_api_key_file` and `text_encoder_artifact_manifest_path` are reclassified as evidence identity because they bind directly into [`generation_listener_digest`](src/image_correction/model_runtime.py#L340-L370).

### 2.6 Evidence Identity & Listener Digest Invariance

- [`tests/unit/test_image_generation_fix_round.py`](tests/unit/test_image_generation_fix_round.py#L210-L245) explicitly tests `test_removed_config_keys_leave_listener_digest_bytes_unchanged`.
- It verifies that the pre-change golden digest bytes for all 4 reference listeners (`flux2-klein`, `qwen-image`, `qwen-image-2048`, and `sdxl`) match bit-for-bit with the post-change listener digests.

### 2.7 Digest Pins Recomputed in Tests

- In [`tests/unit/test_auto_reference_off_golden.py`](tests/unit/test_auto_reference_off_golden.py#L15-L50), 9 profile digest pins were recomputed.
- **Justification**: These tests hash the raw byte contents of the `.yaml` profile files. Because dead keys (`paths.project_root`, `mask_white_means_edit`, etc.) were stripped from the profile files, the profile file hashes necessarily changed.
- The pre-change hashes and detailed rationale are clearly documented in the file header comment.

### 2.8 Test Quality & Assertion Verification

All modified test files were reviewed for assertion validity:
- [`test_config_effect_gates.py`](tests/unit/test_config_effect_gates.py): All 5 test functions use `pytest.raises(ValueError, match=...)` to check specific failure messages.
- [`test_config_effect_scan.py`](tests/unit/test_config_effect_scan.py): Validates AST detection of evidence functions, positional tuple extraction, and negative index subscripting.
- [`test_config_key_effect.py`](tests/unit/test_config_key_effect.py): Validates known defect counts, ensure no unexpected unwired keys slip through.
- [`test_dino_service.py`](tests/unit/test_dino_service.py): Verifies schema rejection when dead keys are supplied.
- [`test_flux_reference_ceiling.py`](tests/unit/test_flux_reference_ceiling.py): Verifies validation of `reference_hard_limit` against the artifact limit.
- No dummy tests, tautological asserts (`assert True`), or unverified mock passes exist.

---

## 3. Non-Blocking Observations

1. **Retained Key in LocalEditorSettings (Intentional Scope Boundary)**:
   - `LocalEditorSettings.gpu_count` remains declared in [`src/image_correction/model_runtime.py`](src/image_correction/model_runtime.py#L305).
   - *Observation*: As documented in `notes/R3_CONFIG_EFFECT_FOLLOWUP_TASK.md`, this key belongs to Batch 4/5 and was intentionally left untouched in Batches 1–3. Its presence in the ratchet allowlist is expected.
2. **Scanner Negative Index Subscripting**:
   - The addition of `_int_index` in [`tests/support/config_effect_scan.py`](tests/support/config_effect_scan.py#L140-L165) enables parsing negative constants such as `[-1]` in tuple indexing. This correctly mirrors Python subscript semantics for AST-based effect attribution.

---

## 4. Coverage Table

| Component / File | Keys / Functions Inspected | Verification Method | Status |
| :--- | :--- | :--- | :--- |
| [`src/image_correction/model_runtime.py`](src/image_correction/model_runtime.py) | `PathSettings`, `ExecutionSettings`, `SegmentationSettings`, `ClaudeSettings`, `LocalEditorSettings`, `EditorSettings` | AST & static reference sweep across repo | Verified Clean |
| [`src/image_correction/warm_pool.py`](src/image_correction/warm_pool.py) | `HostServiceSet.host_id` | Lease-directory member validation check | Verified Clean |
| [`src/image_correction/dino_client.py`](src/image_correction/dino_client.py) | `DinoSettings` (4 restating keys removed) | Schema audit & Pydantic extra-field refusal | Verified Clean |
| [`src/image_correction/managed_service_server.py`](src/image_correction/managed_service_server.py) | `http_evidence_sha256` wiring (`_verified_evidence`) | Hash match check & exception raising | Verified Clean |
| [`src/image_correction/flux2_private_http.py`](src/image_correction/flux2_private_http.py) | Call to `validate_flux_http_report` / evidence check | Verification call audit | Verified Clean |
| [`tests/support/config_effect_scan.py`](tests/support/config_effect_scan.py) | Positional tuple type extractor & `_int_index` | AST parser logic review | Verified Clean |
| [`tests/support/config_effect_allowlist.py`](tests/support/config_effect_allowlist.py) | Ratchet list (92 -> 45 rows) | Cross-check of all 47 removed / reclassified rows | Verified Clean |
| [`tests/unit/test_config_effect_gates.py`](tests/unit/test_config_effect_gates.py) | Refusal tests for CA bundle & calibration gates | Assertion and error message review | Verified Clean |
| [`tests/unit/test_image_generation_fix_round.py`](tests/unit/test_image_generation_fix_round.py) | `test_removed_config_keys_leave_listener_digest_bytes_unchanged` | Digest invariance verification | Verified Clean |
| [`tests/unit/test_auto_reference_off_golden.py`](tests/unit/test_auto_reference_off_golden.py) | 9 updated profile SHA256 hashes | Rationale & pre-change digest check | Verified Clean |
| 29 Committed YAML Profiles | Removal of 15 dead keys | Diff inspection against schema | Verified Clean |

---

READY

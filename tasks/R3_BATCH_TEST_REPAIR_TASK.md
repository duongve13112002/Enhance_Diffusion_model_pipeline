# R3-BATCH-TEST-REPAIR task record

Implementer `opus-batch-test-repair` (Claude Opus 5.5, effort high). Worktree `.tmp/worktrees/r3-batch-test-repair`, branch `r3-batch-test-repair-20261014`, base `a3bfc67b`. R-IDs: R-254, R-255 (configuration explicitness the regressions came from).

## Task brief

- **Objective:** repair the tests that fail on the batch branch since the last green CI (`c1660d05`), by root cause and bug class, before CI (decisions 259, 260).
- **Scope:** failing tests and the code they exercise; no gate weakened, no test deleted without a cited decision.

### Research required before code

None external: every failure is in project-owned code and tests (fixture import order, profile shape after decision 315, inventory rows, test-root contents). No external API, model or algorithm is involved.

### Research evidence

| Question | Source | Kind | Answer |
|---|---|---|---|
| What is `sys.path[0]` for `python path/to/script.py`? | CPython docs, `sys.path` ("the directory containing the script") | documented | the script's directory, not the repository root, so `tests.*` resolves only after the probe inserts the root |
| `loads_bounded` contract | `src/image_correction/json_depth.py:84` | code inspection | `loads_bounded(payload, *, max_depth, **kwargs)`: scans depth, raises `JsonDepthError(ValueError)` before `json.loads(data, **kwargs)`; it forwards `object_pairs_hook` and `parse_constant` |
| Stored-JSON bound | `json_depth.MAX_STORED_JSON_DEPTH = 64` | code inspection | the project's bound for stored artifacts; reused, not a new literal |
| Do callers catch the depth refusal? | `read_dump` catches `ValueError` (line-numbered `DumpError`); `load_source_report` catches `ValueError`; `_read_json` now lists `JsonDepthError` | code inspection + tracked tests | every new refusal surfaces as the module's own error with `JsonDepthError` as its cause |

### Configuration impact

See the audit at the end. Test-only changes add no setting. The one runtime change (explicit-profile refusal messages name the omitted keys) changes no value, default, schema or validation outcome; it only adds field names to an error message.

## Inventory (step 1)

Baseline: PM run in the main checkout at `a3bfc67b` (60 failed, 2 errors, 824 passed over the listed files). Full-suite inventory: see "Full-suite run 1" below.

| Test(s) | Count | Class | Root cause | Introduced by |
|---|---|---|---|---|
| `test_r3_precision_a2_fix1.py` fresh-entrypoint probes (`..._owned_startup_without_test_baseline[*]`, `..._second_policy_before_model_callback`, `..._qualification_variants_start_before_model_callbacks`) and `test_r3_precision_a2_followup.py` | ~50 | real regression (test fixture) | `tests/fixtures/precision_entrypoint_probe.py` and `precision_followup_probe.py` run as scripts; the merge added a module-level `from tests.config_factories import ...` before the scripts put the repository root on `sys.path`, so every probe child died with `ModuleNotFoundError: tests` | R3-EXPLICIT-CONFIG `124a67e2` (merge `831163bf`) |
| `test_r3_precision_fix1.py::test_precision_identity_omission_refuses_at_construction` | 1 | real regression (diagnostic) | the new `SegmentationSettings.require_explicit_profile` before-validator refuses an omitted `allow_tf32` with a generic "must declare every setting explicitly" that does not name the key, so the test cannot prove the refusal is for the precision field | R3-EXPLICIT-CONFIG `124a67e2` |
| `test_auto_reference_reader_inventory.py` | 13 | real regression (inventory not updated) | `count_route_reading.SamCountRouteReader.read` references its own `_read`; `_read` is a producer name in the package-wide reference inventory | R3-COUNT-ROUTES `dc56fc63` (merge `37f84502`) |
| `test_b3_cluster_smoke.py::test_b3_omitted_optional_correction_sam_budget_uses_schema_default[worker_startup_timeout_seconds]` | 1 | stale test (decision 315, 314(2)) | the test expected an omitted `segmentation.worker_startup_timeout_seconds` to fall back to the schema default `None`; decision 315 refuses an omitted setting | R3-EXPLICIT-CONFIG `124a67e2` |
| `test_b3_correction_setup.py` (2 setup errors) | 2 | stale test (R-255) | the temporary project root copies profiles and prompts but not `configs/languages/`; the profile loader drops the language root for a root without the tables (by design) and the served-report hash then refuses (`language data root is not configured`) | R3-EXPLICIT-CONFIG `124a67e2` (language tables became project data) |
| `test_b3_tls_qualifier.py::test_rehashed_listener_tampering_is_refused_through_composition[flux2-klein-images-edit-external_listener]` | 1 | stale test (decision 314(2)) | `_as_external_listener` nulls the managed-only fields but not the new required `flux_reference_ceiling` (required on FLUX.2 Klein, null elsewhere), so the "strictly valid external listener" is invalid and the refusal arrives one check early | R3-EXPLICIT-CONFIG `124a67e2` |
| `test_dino_service.py::test_absent_block_preserves_old_serialization` | 1 | stale test (decision 315) | builds `RuntimeSettings` without the now-required `execution` block for a full single-host profile | R3-EXPLICIT-CONFIG `124a67e2` |

### Full-suite run 1 (worktree, `a3bfc67b`, `-n 2`, parallel then serial_lifecycle)

`38 failed, 30712 passed, 113 skipped, 2 errors` (1:20:08) + serial `613 passed, 34 skipped`. Contamination: the probe-import fix landed ~2 min into the run, so the ~50 precision probe failures show as passing (baseline reproduced separately). Extra failures beyond the PM list:

| Test(s) | Count | Class | Root cause | Introduced by |
|---|---|---|---|---|
| `test_evidence_hash_scopes.py` | 15 | real regression | `count_source_counter.py` missing from the scope manifests | R3-COUNT-ROUTES; **fixed by R3-P3-FIXES `3e54abd7`** (merged here, not duplicated) |
| `test_json_depth.py::test_closed_capability_inventory` | 1 | real regression | five unbounded new parse sites (`language_tables._read_json`, `seal_file`; `sam_count_dump.load_source_report`; `sam_count_dump_records._parse_line`; `sam_count_sweep_profile.load_sweep_profile` YAML) and the rename `_relative_count_sources` -> `_prior_count_sources` in `correction_review_operator.py` | R3-EXPLICIT-CONFIG, R3-SAM-COUNT-SWEEP, R3-COUNT-ROUTES |
| `test_generation_correction_adapter.py` (spy01, exp01) | 2 | stale test (decision 315) | `FailingPlanner(...)` built without the six now-required planner-service settings; sibling sites use `make_requirement_planner_service` | R3-EXPLICIT-CONFIG |
| `test_text_encoding_guard.py::test_no_bare_text_read_or_write_in_the_project` | 1 | real regression (test hygiene) | two bare `write_text()` in `test_language_tables.py` | R3-EXPLICIT-CONFIG |
| `test_vlm_diagnostic_config.py::test_every_tracked_runtime_profile_declares_the_key` | 1 | stale test | the rglob sweep reads the SAM sweep tool file `configs/evaluation/r3-sam-count-sweep.example.yaml` (schema `sam-count-sweep-profile/1`, not a runtime profile) | R3-SAM-COUNT-SWEEP |
| `test_requirement_runtime.py::test_external_async_qwen_context_closes_within_absolute_deadline` | 1 | environment-only (load) | wall-clock deadline assertion failed once under the loaded `-n 2` run with other slot jobs; passed on the isolated rerun on the merged base | none (no code change) |

## Fixes (step 2)

Merged `r3-batch-20261011` (fast-forward to `e2e4edad`, R3-P3-FIXES included) per the PM message before any `src` edit; nothing P3-FIXES fixed was touched.

| Bug class | Fix | Files |
|---|---|---|
| Script fixture imports `tests.*` before it puts the root on `sys.path` | imports moved after the path setup, inside the branch that uses them; swept both probe scripts (no other `tests/fixtures/*.py` imports `tests.` at module level) | `tests/fixtures/precision_entrypoint_probe.py`, `precision_followup_probe.py` |
| Explicit-profile refusal does not name the omitted key | `config._undeclared_settings(label, missing)` names the sorted schema keys; used by the two validators added since `c1660d05` (segmentation, execution). No value, default or outcome changes | `src/image_correction/config.py` |
| New module not in a package-wide inventory | reader-inventory collision row (`count_route_reading.py read _read`); depth inventory: four BOUNDED rows, one YAML-separate row (`sam_count_sweep_profile.load_sweep_profile`: `UniqueKeySafeLoader`, depth 64, cycles refused, `MAX_PROFILE_BYTES`), rename `_relative_count_sources` -> `_prior_count_sources` | `test_auto_reference_reader_inventory.py`, `tests/fixtures/r3_depth_inventory.json` |
| Unbounded stored-JSON parse (real gap, not only inventory) | `loads_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)` at `language_tables._read_json` (depth refusal reported as "not valid JSON"), `language_tables.seal_file`, `sam_count_dump.load_source_report`, `sam_count_dump_records._parse_line`; tracked refusal tests added | `language_tables.py`, `sam_count_dump.py`, `sam_count_dump_records.py`, `test_language_tables.py`, `test_sam_count_dump.py` |
| Test builds a profile shape decision 315 now refuses | dino via `make_runtime_settings(..., verification=...)`; adapter via `make_requirement_planner_service`; TLS `_MANAGED_ONLY_FIELDS` gains `flux_reference_ceiling`; b3 temp root copies `configs/languages` (R-255) | `test_dino_service.py`, `test_generation_correction_adapter.py`, `test_b3_tls_qualifier.py`, `test_b3_correction_setup.py` |
| Stale expectation of an omitted-setting fallback (decision 315, 314(2)) | the old "omitted uses schema default" test became "omitted is refused naming the key" (both budget fields) plus "declared null composes" (keeps the old composition, lease and overlay assertions). Not a deletion: the gate is stricter | `test_b3_cluster_smoke.py` |
| Hygiene and sweep scope | byte copies instead of bare `write_text`; the runtime-profile sweep skips the SAM sweep tool file (schema `sam-count-sweep-profile/1`) | `test_language_tables.py`, `test_vlm_diagnostic_config.py` |
| Mutant M2 survivor (invariant-key exemption untested) | tests prove an omitted safety- or protocol-bound invariant is accepted (`segmentation.local_files_only`, `execution.strategy`; both stay invariant on the policy branch) while a setting is refused by name | `test_r3_precision_fix1.py`, `test_fix282_bounds.py` |

Ordering note: the probe-import fix was made before the inventory table was written (a deviation from the brief's order). The table records the baseline reproduction (`ModuleNotFoundError: No module named 'tests'`).

**PM decision pending user review (class sweep):** about 32 other "must declare every setting explicitly" sites refuse correctly but do not name the key (for example `claude_settings.py:98`, `generation_http_client.py:165`, `generation_registry.py:231`, `vlm_selection.py:61`). Naming them is deferred until after `r3-policy-choices-20261014` merges, because that branch edits and adds these validators; `_undeclared_settings` is the helper to reuse. This is conservative and reversible; no failing test depends on it.

## Coordination (step 3)

- `r3-p3-fixes-20261014` (`34ddde5e`): merged in the batch (`3e54abd7`) and fast-forwarded here; its `evidence_hash_scopes` fix, `gpu_lease` marker race and `result_gate` ordering were not touched.
- `r3-policy-choices-20261014` (`024a8c2f`) touches the same files: `config.py` (the invariant-key sets and the execution validator), `r3_depth_inventory.json` (a `sam3_worker_protocol` row), `test_b3_tls_qualifier.py` (`warm_pool` in the same list), `test_fix282_bounds.py`, `test_generation_correction_adapter.py` and `test_vlm_diagnostic_config.py`. Its worktree was not edited. The merge-tree result is under Verification.

## Verification (step 4)

## Configuration audit

No service, backend or profile changed; no setting added, removed or defaulted.

| Item | Value or literal | Classification | Validated where | Example or profile | Override test | Result |
|---|---|---|---|---|---|---|
| Explicit-profile refusal text | `"{label} must declare every setting explicitly; missing: ..."` | protocol-bound (diagnostic wording; carries schema key names only, never a value) | `SegmentationSettings`/`ExecutionSettings.require_explicit_profile` | n/a | `test_fix282_bounds`, `test_r3_precision_fix1`, `test_b3_cluster_smoke` | pass |
| Invariant-key exemptions | `_SEGMENTATION_INVARIANT_KEYS`, `_EXECUTION_INVARIANT_KEYS` (unchanged) | safety-bound / protocol-bound (existing classification; the policy branch narrows them) | same validators | committed profiles | omission-accepted tests added | pass |
| Stored-JSON depth | `MAX_STORED_JSON_DEPTH` (64, existing) at four new call sites | safety-bound (parser integrity, real recursion limit) | `json_depth.require_json_depth` | n/a | depth-refusal tests in `test_language_tables`, `test_sam_count_dump` | pass |
| Test literals | probe imports, `flux_reference_ceiling` in `_MANAGED_ONLY_FIELDS`, skip filename, factory kwargs | test-only | n/a | n/a | n/a | pass |

Evidence impact: `language_tables.py` lies in the implementation-hash scopes of `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` and `qwen21_qualification`, so stored served-evidence hashes change. The live round re-runs on the frozen batch (decision 327); requalify there.

## Handoff

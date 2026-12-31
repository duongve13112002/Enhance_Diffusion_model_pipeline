> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

Environment: canonical `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, TEMP/TMP and basetemps under `.tmp/r3-batch-test-repair/`. Every pytest run went through `tools/agent-workflow/test_slot.py`.

| Check | Command | Result |
|---|---|---|
| Full suite, final (commit `c16fa1a3` bytes) | `pytest -n 2 -m "not serial_lifecycle" -q -rfE`, then `pytest -m serial_lifecycle -q -rfE` | **31388 passed, 113 skipped, 0 failed, 0 errors** (1:42:22) + **613 passed, 34 skipped** (1:44); both exit 0 |
| Full suite, run 1 (`a3bfc67b`) | same | 38 failed, 30712 passed, 113 skipped, 2 errors + serial 613 passed, 34 skipped |
| ruff | `ruff check src tests scripts`; `ruff format --check src tests scripts` | All checks passed; 897 files already formatted (the four later test edits rechecked: passed, formatted) |
| flake8 | `flake8 src tests` | exit 0 |
| mypy | `mypy` (win32) and `mypy --platform linux`, `MYPY_CACHE_DIR` under scratch | Success: no issues found in 294 source files (both) |
| Focused rerun before the merge fixes landed | 20 touched files | 1523 passed, 13 skipped |

Mutants (scratch copy of `src tests prompts configs contracts scripts tasks` + `pyproject.toml`, focused tests, `-x`):

| # | Mutant | Focused tests | Result |
|---|---|---|---|
| M1 | `_undeclared_settings` drops the missing-key list | fix282, precision_fix1, b3_cluster_smoke | killed |
| M2 | segmentation `difference(value)` (no invariant exemption) | precision_fix1, b3_cluster_smoke | **survived** -> omission-accepted tests added; re-run killed (plus the execution sibling, killed) |
| M3 | `_read_json` `loads_bounded` -> `json.loads` | language_tables, json_depth | killed |
| M4 | `JsonDepthError` removed from `_read_json` except | language_tables | killed |
| M5 | `_parse_line` bound x100 | sam_count_dump | killed |
| M6 | `load_source_report` bound +10 | sam_count_dump | killed |

Merge check: `git merge-tree --write-tree HEAD 024a8c2f` has one conflict, the import line of `tests/unit/test_generation_correction_adapter.py`. The policy branch made the same `make_requirement_planner_service` fix independently. Resolve by taking `024a8c2f`'s side. `config.py`, `r3_depth_inventory.json`, `test_b3_tls_qualifier.py`, `test_fix282_bounds.py` and `test_vlm_diagnostic_config.py` auto-merge.

`not_run`:
- 8 skipped `test_r3_precision_a2_fix1` children (sam3_worker, editor_worker, editor_smoke, flux2_smoke × 2 policies). They are skipped by design outside the canonical root ("requires integrated source and canonical venv in the same root"). The moved `make_flux2_backend_config` import is on the editor_smoke/flux2_smoke path. Run these from the main checkout after integration.
- Live GPU, model and provider checks: out of scope.
- Hypothesis explore profile: no grammar or parser logic changed (`loads_bounded` is reused unchanged).

### Batch merge round (PM request, 2026-10-14)

- Merged `r3-batch-20261011` at `a1eba7ec` (R3-POLICY-CHOICES, R3-PROCESS-V2, R3-GPU-PREFLIGHT).
- One conflict, the adapter-test import. The batch made the same fix, so I took its line.
- The merge is staged, not committed: `git commit` is denied in this permission mode.
- Affected files rerun via `test_slot.py`, `-n 2`, with `ANTHROPIC_*` stripped and basetemp in the worktree: 16 files, 10 failed, 1288 passed, 13 skipped. All 10 failures come from the batch, not from this branch.

| Test(s) | Count | Class | Root cause | Fix |
|---|---|---|---|---|
| `test_r3_precision_a2_fix1` embedding/knowledge server children | 8 | real regression (stale test double) | R3-POLICY-CHOICES `7092159d` added `declaration` (gpu-lease/2, default None) to both service compositions; the probe's `SimpleNamespace` composition doubles lack it | doubles declare `declaration=None`. Swept the other composition doubles: `test_knowledge_server` uses the real composition, and `test_r3_precision_a2_followup` fails before composing |
| `test_json_depth::test_closed_capability_inventory` | 1 | real regression (inventory) | new sites `automatic_review.partial_result_requested`/`read_partial_result` (BOUNDED), `gpu_preflight_profile.load_preflight_profile` (YAML-separate: UniqueKeySafeLoader, `MAX_PROFILE_BYTES` 65536), rename `editor_worker_protocol.read_frame` -> `_read_body` | manifest rows, 271 -> 274 |
| `test_vlm_diagnostic_config::test_every_tracked_runtime_profile_declares_the_key` | 1 | real regression (sweep scope) | the 10 new `configs/preflight/*.yaml` (`gpu-preflight-profile/1`) are swept as runtime profiles | class fix: tool documents are skipped by an explicit schema allowlist (`sam-count-sweep-profile/1`, `gpu-preflight-profile/1`; runtime profiles declare no `schema`); the filename skip for the SAM sweep was removed; at least 25 profiles must still be swept |

After the fixes, the three failing files pass: 319 passed, 9 skipped. ruff, format and flake8 are clean on the changed files.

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

**Current status:**
- Repairs committed as `c16fa1a3` (base `e2e4edad`); the final full suite on those bytes had 0 failures.
- The batch merge (`a1eba7ec`), its three regression fixes and this record are staged but not committed, because `git commit` was denied. The PM must commit them.
- Nothing pushed.

**What was already done:**
- 40 failures and 2 errors classified (the table above), all fixed by bug class.
- No gate weakened and no test deleted. The cluster-smoke fallback test now asserts the stricter decision-315 refusal.
- Four stored-JSON parses are bounded, with tracked tests.
- Linters, mypy and the mutants pass.

**What the next agent must do:**
- PM: merge into the batch. When `024a8c2f` merges, take its side of the adapter-test import conflict.
- Run the 8 canonical-root precision children from the main checkout.
- Decide the class-sweep deferral, then name the omitted keys at the ~32 other sites with `_undeclared_settings` after the policy merge.
- Requalify evidence whose scope includes `language_tables.py` in the frozen live round.
- Lessons: `tasks/LESSONS_LEARNED.md` is at its budget (19996/20000), so it was not edited. Proposed addition to the broad per-merge set: `test_r3_precision_a2*`, `test_b3_*`, `test_dino_service`, `test_text_encoding_guard`, `test_vlm_diagnostic_config`. Each of these failed in this batch.

**What must not be repeated:**
- The baseline inventory, the full suites and the mutants.
- The R3-P3-FIXES `evidence_hash_scopes` fix (already in the batch).
- The `requirement_runtime` deadline failure is environment-only. It hit a wall-clock limit under `-n 2` load with other slot jobs, passed in isolation and passed in the final run. No change was made.

Scratch:
- The original `.tmp/r3-batch-test-repair/` was deleted.
- The merge-round scratch was deleted too.
- The cited reports are kept in `.tmp/r3-batch-test-repair-reports/` (`full1*.txt`, `full2*.txt`, `merge_run.txt`).

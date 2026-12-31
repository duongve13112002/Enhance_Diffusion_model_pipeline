> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Batch 1 QA (merge test, decision 437)

Worktree `.tmp/worktrees/r3-batch1-merge`, branch `r3-batch1-merge-20261021`, head `0ba51df8` plus the uncommitted edits below (nothing in `src`). Merged onto `r3-batch-20261011` `c1ac47f7`: R3-BUNDLE-TTL, R3-RUN-PREFLIGHT, R3-COSINE-CALIB with the R3-CONCEPT-ROUTE-A harness. No GPU, network or paid call. **Verdict after the first QA pass: RETURN** (suite red). **After the PM-ordered F1-F3 fixes (section "Fix round"): F1-F3 green; F4 (separate PM task), F5 (PM guard worker's file) and the F6 flake remain, none from this batch.**

## Integration fix

The preflight table line below was the first edit; F1-F3 were fixed afterwards (section "Fix round").

| # | File:line | Change | Why |
|---|---|---|---|
| 1 | `scripts/r3_e2e/preflight_check.py:141` | `"dropped_bundle_ttl_insufficient": LOSS` added to `DROP_OUTCOMES` | Bundle TTL added the token to `AllocationOutcome`; the preflight pins its table to that type (`test_r3_e2e_preflight.py:385-386`). `LOSS` is right: the bundle age limit, not the asset, caused the drop, so a store-usable asset gives `references_missing` (as `dropped_rights_expiring`). No deliberate-proof entry. |

Verified after the edit: `test_r3_e2e_preflight.py` + `test_vlm_diagnostic_config.py` ran together, 207 passed (the table test passes).

## Commands and summary lines

Env: project `.venv`, `PYTHONPATH` = worktree `src`, import origin asserted to the worktree; `test_slot.py`; no `step.ps1` process was running.

- **Run 1 (full `tests`, `-n 2`)**: stopped by my own 1 h background limit at 42 % with no summary (a timeout I set too short, not a hang; the failure marks it showed are the same tests as below). Not used as evidence.
- **Run 2 (CI split, `-rfE --tb=short`, helper `run_part.ps1`, three `-n 2` parts in parallel, then the serial phase as in `cpu-ci.yml:173-176`)**. Parts were split by unit-test file initial so each fit under 2 h; together they cover `tests/unit` (a-e, f-o, p-z) plus `tests/integration`:
  - p1 (a-e), `-m "not serial_lifecycle"`: `1 failed, 12666 passed, 10 skipped, 2 warnings in 3933.84s (1:05:33)`
  - p2 (f-o): `1 failed, 17557 passed, 37 skipped, 3 warnings in 2450.30s (0:40:50)`
  - p3 (p-z + integration): `25 failed, 20551 passed, 95 skipped, 4 warnings in 3201.03s (0:53:21)`
  - serial (`-m serial_lifecycle`, all of `tests`, 1 worker): `1 failed, 709 passed, 45 skipped, 1 warning in 164.91s (0:02:44)`
  - Totals: 28 failed, 51483 passed, 187 skipped. Part 3 first started as a failure (command line too long); relaunched with relative paths before any test ran.
- `ruff check --no-cache` on the 28 changed `.py` files: `All checks passed!`; `ruff format --check --no-cache`: `28 files already formatted`.
- `mypy` (project config) on the 7 changed `src` files: `Success: no issues found in 7 source files`. Scripts are outside the project mypy `files`; with `MYPYPATH=src --explicit-package-bases` the 6 changed scripts: `Success: no issues found in 6 source files` (without `MYPYPATH` they report import-untyped noise only).
- Profile probe, `load_runtime_settings` on the ignored local profiles the harness reads: `r3-cosine-calib-embed.local.yaml` OK (managed embedding), `r3-gen-8gb-w4-qwen.local.yaml` OK; the route-A Haiku/VLM profiles load but are not knowledge profiles (expected).

## Failures (28), as found in the first pass (F1-F3 fixed in the fix round below)

All of the test files below are byte-identical between the merge base `0769e30f` and `c1ac47f7`, and each failing input comes from one branch alone, so none needs two branches to meet (a branch-only run of the whole suite was never done; worktrees never run it).

| # | Tests | Cause (evidence) | Owner / proposed minimal fix |
|---|---|---|---|
| F1 | `test_config_key_effect.py::test_every_key_is_effective_or_explained` | `KnowledgeAutoBundleSettings.deadline_margin_seconds` is read only by a validator (`config.py:11224`) and has no allowlist row; the test message says to add a reviewed row to `tests/support/config_effect_allowlist.py` (a `VALIDATION_GATE` entry, `_gates(...)`, line ~963). | BUNDLE-TTL, **P1** (red CI). Add the `_gates` row naming `RuntimeSettings.validate_auto_bundle_outlives_job_deadlines` and its test. |
| F2 | `test_generation_http_client.py::test_the_correction_profile_differs_from_the_generator_only_profile_in_two_settings` | The branch gave `r3-gen-8gb-correction.example.yaml` `max_age_seconds`/`min_rights_validity_seconds` 12300 and `r3-gen-8gb.example.yaml` 7800 (deliberate: after_generation protects 7200 + 4500 s + 600 s); the test (line 196) expects the two profiles to differ only in `profile` and `generation_pipeline.correction`. | BUNDLE-TTL, **P1**. Pop the two lifetimes from both before `assert on == plain` and assert 12300 vs 7800, or update the test's "two settings" claim. |
| F3 | `test_vlm_diagnostic_config.py::test_every_tracked_runtime_profile_declares_the_key` | `configs/evaluation/r3-preflight.example.yaml` (preflight settings, not a runtime profile) is swept as a profile and lacks `vlm_diagnostic`. | RUN-PREFLIGHT, **P1**. Add the file name to the `skipped` set (line ~98, beside `r3-e2e-collector.example.yaml`); I tried this, 207 passed with `test_r3_e2e_preflight.py`, and reverted it because the brief says not to fix. |
| F4 | 22 tests in `test_vast_host.py` (18) and `test_vast_host_runtime.py` (4) | `render_vast_profile` needs `"\n  embedding:\n    provider: managed_local\n"` in `configs/dev.yaml` (`vast_host.py:1560`); `dev.yaml` has `provider: openai_embeddings` since R3-EMBED-LOOPBACK `f2691426`, already on the base `c1ac47f7` (marker count 0 on the base file, probe `markers.py`). All 22 are `ValueError: substring not found`. | **Pre-existing on the base**, not this batch. Owner: R3-EMBED-LOOPBACK follow-up. **P1** for CI, not for this merge. |
| F5 | `test_token_limit_config.py::test_every_committed_profile_declares_8192_output_limits`, `test_verifier_select.py::test_all_committed_profiles_declare_the_four_keys_and_no_legacy_key` | An ignored file `configs/evaluation/r3-route-a-guard-haiku.local.yaml` (mtime 2026-10-22 00:31, `max_output_tokens: 1024`, verifier `claude-api`) exists in this worktree only, not in the canonical checkout, and I did not create it. The sweeps include `.local.yaml`. | Stray local file, **not a code defect**. PM: remove it from the worktree (outside `.tmp/`, so left untouched) or confirm who owns it; the 2 tests then pass by inspection (not rerun). |
| F6 | `test_sam3_process.py::test_service_short_deadline_cannot_kill_valid_sibling_and_drain_is_reaped` | Timing test (2 s deadlines, real subprocess); failed in the serial phase and once alone while three pytest sessions were running; the whole file passed on an idle machine: `55 passed in 37.49s`. No SAM3 file is changed by the batch. | Load flake, **P3**. |

## Fix round (PM order after the RETURN): F1, F2, F3; test and allowlist only, no `src` change

| Fix | File | Change |
|---|---|---|
| F1 | `tests/support/config_effect_allowlist.py` (new `_gates` row before the Vast host gate rows, after the Claude escalation rows) | `config.KnowledgeAutoBundleSettings.deadline_margin_seconds` as a `VALIDATION_GATE` row: validator `config.py|RuntimeSettings.validate_auto_bundle_outlives_job_deadlines`, refusal test `test_auto_bundle_outlives_job.py::test_the_margin_is_a_profile_value_that_moves_the_boundary` (it raises `ValidationError` naming `deadline_margin_seconds` for `RuntimeSettings`, as `test_validation_gates_name_the_validator_and_a_refusal_test` requires). Decision 433, R3-BUNDLE-TTL. |
| F2 | `tests/unit/test_generation_http_client.py` (`test_the_correction_profile_differs_from_the_generator_only_one_where_it_must`, was `..._profile_in_two_settings`) | Pops `knowledge.auto_bundle.max_age_seconds` and `min_rights_validity_seconds` from both profiles before `assert on == plain` and asserts the deliberate values, 12300 for the correction profile and 7800 for the generator-only one; the docstring says why (generation 7200 s + correction 4500 s + 600 s margin vs max of the two + 600 s). The old name is not referenced anywhere else. |
| F3 | `tests/unit/test_vlm_diagnostic_config.py` | `r3-preflight.example.yaml` added to the `skipped` set (preflight gate settings, not a runtime profile). |

Checks (run once on these bytes):
- `test_slot.py -- python -m pytest -n 2` on `test_config_key_effect.py`, `test_generation_http_client.py`, `test_vlm_diagnostic_config.py`, `test_r3_e2e_preflight.py`, `test_auto_bundle_outlives_job.py`: `388 passed in 70.69s (0:01:10)`; after the test-name shortening, the four files other than `test_auto_bundle_outlives_job.py` again: `358 passed in 46.73s`.
- `ruff check --no-cache` on the four changed files (`preflight_check.py`, the three above): `All checks passed!`; `ruff format --check`: `4 files already formatted` (the first format check found the long F2 test name, 101 columns; shortened).
- `mypy` (strict, `--explicit-package-bases`, `MYPYPATH=src`) on `scripts/r3_e2e/preflight_check.py`: `Success: no issues found in 1 source file`. The three test files are outside the project mypy `files` (`src/image_correction`), and running mypy on them reports existing errors in unrelated test files, so they were not type-checked.
- Mutants/probes: `not_run` (test-and-allowlist edits; the failing tests are the regression).
- The full suite was not rerun (F4, F5 and the F6 flake would still show); the only evidence is the focused run above. The uncommitted tree now holds `scripts/r3_e2e/preflight_check.py`, `tests/support/config_effect_allowlist.py`, `tests/unit/test_generation_http_client.py`, `tests/unit/test_vlm_diagnostic_config.py` and this note.

## Cross-branch QA

1. **Bundle-TTL drop code vs preflight.** Table gap fixed (above). `reference_trim_problem` validates only the `reference_trim` keys and the `_ALLOCATION_OUTCOMES` allowlist, so the sibling key `retrieval.bundle_ttl` (`generation_pipeline.py:3560`) does not break the trim check. The preflight never reads `cap_reasons`, so the new cap reason `bundle_ttl_insufficient` (`generation_references.py:152`) cannot be mishandled there.
2. **Calibration harness vs required `deadline_margin_seconds`.** The harness reads profiles through `_knowledge_settings` (`load_runtime_settings`). `knowledge.auto_bundle.deadline_margin_seconds` is required with no default (`config.py:6044`). Every tracked YAML holding `min_rights_validity_seconds` (13 in the worktree) carries the margin within the next lines, and the two local profiles the harness uses load (probe above). The harness does not read bundle lifetimes from the store. No defect.
3. **CSV `eol=lf`.** `git ls-files --eol '*.csv'` lists 4 tracked CSVs (3 route-A, 1 cosine calibration), all `i/lf w/lf attr/text eol=lf`. No CSV existed before, so no other tracked CSV changes bytes or hash on checkout.
4. **Files changed by more than one branch:** none (three-dot file lists of the three branches against `c1ac47f7` do not intersect). The conflict the PM resolved in `test_auto_reference_off_golden.py` came from the moved base.

## Findings

- **P1 x3 (F1, F2, F3): fixed in the fix round.** Red CI from the batch's own branches, each a small test/allowlist edit; branch-only defects missed because worktrees do not run the full suite.
- **P1 (F4):** 22 vast-host tests red on the base itself, not caused by the batch.
- **P2 (F5):** stray ignored local profile in this worktree makes two sweeps fail.
- **P3:** F6 timing flake. `retrieval.bundle_ttl` is not cited by the preflight (below). `r3-concept-route-a-haiku.local.yaml` is a VLM profile and must not be passed to `_knowledge_settings`.
- No P0.

## Requalification list (list only, nothing requalified)

Hashes or closures that now cover files changed by this batch:

- Golden pins in `tests/unit/test_auto_reference_off_golden.py` (dev `213e7e1b…`, linux-h200 `9bbf68dc…`): recomputed by the PM from the merged settings. Any pin or evidence made earlier against `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/evaluation/r3-gen-8gb*.example.yaml`, `configs/external-*.example.yaml` or `configs/services/knowledge.example.yaml` (all changed by BUNDLE-TTL) is stale.
- Any run evidence or window/arm manifest (decision 412 Haiku arm, R3 E2E arm files) that binds a profile hash or a source-tree hash covering `config.py`, `generation_references.py`, `generation_pipeline.py`, `auto_references.py`, `knowledge_auto_bundles.py` or those profiles. The tracked `tasks/reports/*/source-hash-scopes.json` files are historical and not re-derived by code; I found no code-checked manifest whose closure holds files changed by two branches.
- The route-A pre-registrations bind the ignored profiles' hashes (`e8469b2e…`, `51dba29b…`); the merge did not touch those, so they hold unless the local profiles change.

## Left for R3-PREFLIGHT-WIRE

- Cite `retrieval.bundle_ttl` (`bundle_expires_at`, `horizon`) in the `references_missing` detail when a `dropped_bundle_ttl_insufficient` drop is present. Not added: it needs a type check on an unvalidated record field plus a test, more than a one-line change.
- Optionally name the `bundle_ttl_insufficient` cap reason in the verdict text once the gate is wired into the run script.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-INTEG-1106 (integration of concept-qual, batch head, test-ui, fold-risks, later fold-relation)

The brief is `.tmp/pm-state/briefs/t-integ-1106-a.msg.md` in the root checkout. The rest of this file follows `tasks/AGENT_TASK_TEMPLATE.md`.

## Brief header (decision 336)

- **Goal:** finish integration part A, then fix the review residuals.
  - Merges already done: `r3-concept-qual`, batch `45b93598`, `r3-test-ui`.
  - Open: `r3-fold-risks` is in progress with 6 pin conflicts, and the review residuals are not fixed yet.
- **Done check:**
  - Conflicts are resolved with digests recomputed on the combined code, recorded in a digest table.
  - Every P3 residual has a tracked test.
  - The merge test passes.
  - The moved-manifest list is written.
- **Scope:** the conflicted test and pin files, the residual fix sites, and this file.
- **Run limit:** CPU only. No GPU, network or paid call.
- **Trivial:** no. Step 0 lives in this file; the PM has read the plan in the brief.

## Step 0

R-IDs: R-261, R-236, R-267. The brief carries the plan; this is its Step 0 form. Executed without a separate stop, because the header above records that the PM read the plan in the brief (reported in the handoff).

1. **Unknowns and failure modes**
   - A side's literal picked by mistake: each side pinned only its own tree, so the combined tree has a third value. Prevention: recompute with the module's own function, never copy a side.
   - A pin that auto-merged without a conflict but whose inputs moved on both sides (class sweep): compare every pin in the six files against the recomputed value, and run the suites.
   - Older "leaf X alone moved the pin" tables lose their meaning when a later leaf is merged in: fix the helper so older tables also drop the later leaf (fold leaf is the last added).
   - Tests are slow (one run of the six pin suites plus `test_config_key_effect` exceeded 19 minutes): split into calls below 9 minutes.
   - D3 fix changes a constructor side effect: every caller of `RunManager` and `_mark_interrupted_runs` must be found.
2. **Questions (none blocking)**
   - Q1: do the older leaf tests drop the fold leaf as well? Proposed and applied: yes, fold is the last leaf (history chain), literals of older tables stay.
   - Q2: where does interrupted-run recovery run? Proposed and applied: a public `RunManager.recover_interrupted_runs()` that `serve` calls from a uvicorn server subclass hook after the port is bound (uvicorn binds after lifespan startup and sets `started` last; checked in the installed `uvicorn/server.py`).
3. **Plan and finish checks**
   - Resolve six files, recompute digests (scripts under `.tmp/r3-integ-1106/`), table below. Check: pin suites pass.
   - Residuals: D2, D3, D1, N1, B-F4 each with a tracked test or doc edit. Check: new tests pass, mutants (D2 drop `config_sha256`, N1 `min` to `max`, D3 move recovery back into the constructor) fail them.
   - Moved-manifest list with the modules' own digest functions at `45b93598` and the combined tree.
   - Ruff, flake8, mypy once on the changed files.

## Configuration impact

- The merge resolution changes tests and pins only. `RunManager` recovery timing (D3) has no operational value: no new setting, threshold or path. The server bind host and port stay `UiSettings.bind_host` and `UiSettings.port` (validated, unchanged). The `planner_call_ceiling` test only reads the existing `claude.ledger` limits (`max_successful_calls`, `role_limits.planner`).
- No literal added to runtime code. Retained literals in the changed path: the recovery state names `interrupted` and `ui_interrupted` are protocol-bound (the page and the stored record schema, unchanged from fix round 1).

## Digest table

Method: `.tmp/r3-integ-1106/digests.py` (profiles; the golden test's own functions `load_runtime_settings`, `runtime_config_sha256`, `runtime_settings_identity_payload`, `_canonical_json`) and `digests_vlmn.py` (the eight compositions of `test_vlm_provider_neutral`, its own `composition` and `canonical_sha256`). A = test-ui side (pre-merge HEAD), B = fold-risks side, C = combined recomputed. Values are the first 8 hex digits; the files hold all 64.

| Pin (file, table) | A (test-ui, no fold leaf) | B (fold-risks, own tree) | C (combined) | Inputs that moved it |
|---|---|---|---|---|
| golden `EXPECTED_PROFILE_DIGESTS`, object_fit `PRE_BLOCK_DIGESTS`: dev | 0051bbf9 | f307d16f | 5148dea9 | A: three `admission.prompt_text_hold_*` keys (decision 567), batch VL-embed and 1B leaves; B: `requirement_planner.edit_fold_check` leaf |
| same: linux-h200 | d75e61b9 | 0477f16d | 217d7f76 | same |
| same: services/correction.example | b3a440e4 | f6d1da07 | f6d1da07 | B only (fold leaf); no conflict, value verified |
| same: klein-9b | a3383df0 | 451c615a | 9eaa7229 | B: fold leaf; A: batch VL-embed binding and leaves the B tree lacks |
| same: klein | 31d9e482 | ad730ab3 | 50eb7be9 | same |
| same: r1-c06 | 6a3d0f5e | 41f9e9ee | 6cf1cee4 | same |
| same: r1-gemini-planner | 02e32dd4 | 24183f1e | 7ffd4353 | same |
| same: r1-private-flux | 024dc254 | 9d038446 | 01b436ca | same |
| same: r1-white-mug | 9e45fa77 | 54928185 | 36f934b4 | same |
| golden `FOLD_CHECK_PREVIOUS` (all 9) | (new table) | b3a440e4.. (own tree) | = the A values above (combined minus the fold leaf) | recomputed: dev 0051bbf9, linux d75e61b9, example b3a440e4, klein-9b a3383df0, klein 31d9e482, c06 6a3d0f5e, gemini 02e32dd4, private 024dc254, white-mug 9e45fa77 |
| golden `PROMPT_TEXT_HOLD_PREVIOUS` (dev, linux) | c6a8cefd, 117d33e4 | (none) | unchanged | the test now drops the fold leaf too (fold leaf added last); proved by the test |
| golden `GAPS_1B_PREVIOUS` (dev, linux) | d9cc3eac, c691729c | (same literals, B's FOLD_CHECK_PREVIOUS) | unchanged | the test now drops the fold leaf too |
| vlmn `MERGED_DIGESTS` dev+bare | 0051bbf9 | f307d16f | 5148dea9 | as dev above |
| dev+arm412 | a0d02bfb | 54487ec7 | eb692888 | same |
| dev+base439 | 5f4cd46a | cfe37d20 | 48a981b5 | same |
| dev+pc_r1 | 9fef349f | eccf7ec3 | f5ce3653 | same |
| dev+pc_r2 | a90ad253 | 9c5e9488 | 0b67c881 | same |
| dev+local | 38d73baf | bc5cf4db | a17966a9 | same |
| linux-h200+bare | d75e61b9 | 0477f16d | 217d7f76 | same |
| linux-h200+arm412 | 959669e5 | 8438b16a | a55cc9ab | same |
| vlmn new `PRE_FOLD_DIGESTS` (8) | (A's MERGED values) | - | = A values | the test deletes the fold leaf first and compares; `PRE_PROMPT_TEXT_HOLD_DIGESTS` (A literals, unchanged) is compared right after |
| `test_call_limit_null` `RESOLVED_STACK_SHA256`, `PRE_UNTRUSTED_STACK_SHA256` | unchanged | unchanged | unchanged | both sides exclude their own leaves (`_PROMPT_TEXT_HOLD`, `edit_fold_check` in `_CAPTURE_LEAF`) from the dump; merged exclusion set holds both; suite passes |
| `config_effect_allowlist.SKIPPED_ROOTS` | 2 test-ui rows | `fold_order_check._Reply` | all 3 rows kept | independent list entries; `test_config_key_effect` result below |

Other pins and allowlists that auto-merged without a conflict: checked by the suites below (see Verification).

## Moved manifests

Compared with the modules' own digest functions (`.tmp/r3-integ-1106/manifest_probe.py`, `manifest_compare.py`) on the batch head `45b93598` (exported with `git cat-file` under `.tmp/r3-integ-1106/base`) and the combined working tree. "MOVED" means the digest or a member file differs.

Result to be completed after the last source change (see Verification; the list below is the probe output):

| Manifest | Base `45b93598` | Combined | Members that moved |
|---|---|---|---|
| `flux2_private_http.implementation_sha256` | b3c80ab8 | 6cf580f1 MOVED | 29 list members moved: config.py, correction_jobs_api.py, correction_production.py, fold_order_check.py, fold_order_types.py, audit_plan.py, audit_service.py, requirement_*.py, claude_*.py, gemini_*.py, merged_vlm_service.py, observation_audit.py, prompt_enhancement.py, reviewed_ledger.py and others (full list in `probe_head.json`) |
| `images_edit_served_evidence` micro-batch (same function as `images_edit_qualification.implementation_sha256()`) | 75228451 | 4fefd639 MOVED | same 29 members |
| `images_edit_served_evidence` capacity-one | b29d8690 | 7bbba9b7 MOVED | same |
| `images_edit_served_evidence` global-edit | d4cb476c | f5546df4 MOVED | same |
| `gemini_smoke._implementation_sha256` | cbab0951 | aa129076 MOVED | reads config.py |
| `gemini_reference_smoke.IMPLEMENTATION_FILES` bytes | | MOVED | 29 members incl. config.py, correction_jobs_api.py, correction_production.py, fold_order_check.py, fold_order_types.py, requirement_*.py |
| `qwen21_qualification` BASE and SERVICE lists | | MOVED | qwen21_qualification.py itself |
| `qwen21_qualification` HTTP list | | MOVED | same 29 members as the Gemini reference list |
| `embedding_live_smoke._implementation_sha256` | 9dc319c8 | b2f369cc MOVED | config.py |
| `wp9_gemini_diagnostic.py` IMPLEMENTATION_SOURCES | e0723c1a | 72e1807b MOVED | audit_plan.py, config.py, observation_audit.py, requirement_ledger.py, requirement_planner.py, vlm_diagnostic.py |
| `wp10_vlm_live_requalification.py` IMPLEMENTATION_SOURCES | 2fe29ba9 | 0c9bf21a MOVED | audit_service.py, config.py, requirement_ledger.py, requirement_planner.py, requirement_runtime.py |
| `image_generation.implementation_digest` | b70997ab | 9e0eb040 MOVED | |
| `reviewed_placement.placement_implementation_sha256` | a5452373 | 80b11a6c MOVED | |
| `runtime_config_sha256(configs/dev.yaml)` | c6a8cefd | 5148dea9 MOVED | |
| `runtime_config_sha256(configs/linux-h200.yaml)` | 117d33e4 | 217d7f76 MOVED | |
| `flux2_smoke`, `editor_smoke`, `flux2_service_concurrency_smoke`, `editor_concurrency_smoke` digests | | same | none |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| interrupted-run recovery timing (D3) | none (behavior, no value) | n/a | n/a | `test_a_run_left_running_by_a_crashed_page_is_marked_interrupted_on_restart` (construction recovers nothing), `test_recovery_skips_its_own_runs_and_tolerates_a_record_without_a_stage_list`, `test_interrupted_run_recovery_runs_only_after_the_server_holds_its_port` (a failed bind never recovers) | `interrupted` / `ui_interrupted`: protocol-bound |
| profile digest handed to the jobs app (D2) | `RuntimeSettings.config_sha256` | existing | all profiles | `assert captured_app["config_sha256"] == "c" * 64` in the composition test | none |
| planner paid-call ceiling (N1) | `claude.ledger.max_successful_calls`, `claude.ledger.role_limits.planner` (existing) | existing | committed profiles | `test_the_planner_call_ceiling_is_the_lowest_of_the_window_limits`, `test_a_cap_above_the_lowest_window_limit_is_refused_before_any_paid_call` | none |

## Verification

Pytest calls used (limit 8; all through `test_slot.py`, `-n 2`, absolute `.venv`):

1. Six pin suites plus `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` in one call: moved to the background by the harness after 9 minutes and stopped at the 10-minute background limit: `not_run`, no result (too large one call).
2. `test_auto_reference_off_golden`, `test_object_fit_config`, `test_vlm_provider_neutral`: 294 passed, 90 s.
3. `test_call_limit_null`, `test_ledger_fold_classes`, `test_json_depth`, `test_fold_risks_live_analysis`: 840 passed, 320 s (before the N1 tests were added).
4. `test_config_key_effect`, `test_evidence_hash_scopes`: 120 passed, 707 s (harness moved it to the background; it finished).
5. test-ui, `correction_production`, `correction_jobs_api`, fold, ledger and planner suites: 1075 passed, 3 skipped, 1 failed (`test_ledger_fold_marker`: assumed a flat package, now uses relative paths; fixed).
6. The 16 digest-literal sweep files plus `test_ledger_fold_marker`: 1616 passed, 3 skipped, 769 s (harness moved it to the background; it finished).
7. Mutants on a scratch copy (focused tests): M1 (D2 drop `config_sha256`), M2 (N1 `min`→`max`), M3 (D3 recovery in constructor), M4 (D3 hook before bind), M5 (stages null): 5 of 5 KILLED.

Calls used: 7 of 8. The harness backgrounded calls 1, 4 and 6 against the FOREGROUND rule. The `rg -l "configs/" tests` sweep lists 383 files; only the 22 digest-literal files and the direct suites ran. The other ~360 files hold no digest literals and are `not_run` (too slow for 8 calls at 9 minutes).

Ruff format: `12 files already formatted` after formatting `test_fold_risks_live_analysis.py`; ruff check and flake8: one E501 (fixed), run on changed files only. mypy: `src/image_correction/test_ui/runs.py` (the only changed src file) clean; full `mypy src` and `flake8 src tests` are `not_run`.

Step 0 was not stopped for approval: the PM header said the plan was read.

## Handoff

- **Current status:** conflicts resolved, digests recomputed and filled; residual fixes (D1, D2, D3, N1, B-F4) written with tests; verification done (see above). No Git write was run; the merge is still unstaged.
- **What was already done:** see Digest table, Moved manifests, Configuration audit.
- **What the next agent must do:** the PM runs `git add` and commits the merge; PM decides the requals from the moved list.
- **What must not be repeated:** the digest probes (values are in the table).

## AUTO PROGRESS 2026-11-06T11:54:33+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106):
  - `## r3-integ-1106`
  - `MM configs/README.md`
  - `M configs/dev.yaml`
  - `M configs/evaluation/r3-gen-8gb-correction.example.yaml`
  - `M configs/evaluation/r3-gen-8gb.example.yaml`
  - `M configs/external-editor.example.yaml`
  - `M configs/external-qwen.example.yaml`
  - `M configs/external-sam3.example.yaml`
  - `M configs/external-sglang-qwen-image-2-1.example.yaml`
  - `M configs/external-vllm-omni-flux2-klein-9b.example.yaml`
  - `M configs/external-vllm-omni-flux2-klein.example.yaml`
  - `M configs/flux2-klein-native-mask.example.yaml`
  - `M configs/linux-h200.yaml`
  - `AM configs/overlays/haiku-planner-fold-check.example.yaml`
  - `A configs/overlays/vast-fold-check-cross-check.yaml`
  - `... 111 more lines`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\scripts\r3_e2e\README.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\tasks\R3_INTEG_1106_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\.tmp\r3-integ-1106\mutants.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\tests\unit\test_ledger_fold_marker.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\scripts\r3_e2e\test_ui_serve.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\tests\unit\test_auto_reference_off_golden.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\.tmp\r3-integ-1106\manifest_probe.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\.tmp\r3-integ-1106\manifest_compare.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\.tmp\r3-integ-1106\export_tree.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-integ-1106\tests\unit\test_fold_risks_live_analysis.py`
- last assistant text: Update the README line (it's now accurate in intent but I'll make the bind-order explicit).

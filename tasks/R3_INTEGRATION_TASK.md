# R3 batch integration (R3-INT)

Base: branch `r3-integration-20261008` at `fe8cda8`, fetched from the dry-run clone branch `r3-accepted-subset-before-fixture` (13 accepted baselines merged in dependency order). Dry-run report: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/r3-batch-dryrun/R3_BATCH_DRYRUN_REPORT.md` (sections Conflicts, Test selection and failures, Risks). Conflict snapshots: `.tmp/r3-batch-dryrun/conflicts/`.

## Task brief

- **Task name:** R3-INT attempt 1, integration of the remaining accepted R3 work onto the dry-run baseline.
- **Responsible role:** Integration developer.
- **Task difficulty and assigned model:** Codex, GPT-6.1 Sol, tier 2. High-risk (authorization and rights checks, bounded parsing of untrusted JSON); reviewed by a fresh Sol and Gemini (Claude-light mode, decision 168).
- **Reasoning effort and reason:** high; semantic union of two accepted security designs in shared knowledge code.
- **Preloaded skills:** none available on Codex.
- **Objective:** produce one integration candidate containing every accepted R3 change except A3, R3-P and fixture cleanup, with all focused checks green.
- **Current status:** PLANNING; baseline merged, dry-run NOT READY.
- **What was already done:** the dry-run merged C07, semantic, residual, depth, deadline, WP8-resid, WeeLLM phase 1, A1 baseline `6be0760`, E2, P8FIX, STORE-1, QCS, QPREF. A2 (and DV2 behind it) and fixture cleanup were aborted; four integration findings I1-I4 were reproduced.
- **Scope and affected files:**
  1. **I4:** sort the export list at `src/image_correction/candidate_coordinator.py:1628` (RUF022) and apply the formatter wrapping at `src/image_correction/knowledge_runtime.py:343`.
  2. **I1:** `tests/unit/test_missing_object_placement.py:2524` sets `relation_envelope_mode` to the intended disabled value explicitly; sweep every direct `SupportPreviewSettings(` constructor in tests for the same missing field. Keep the production field required.
  3. **I2:** `tests/unit/test_wp8_report.py:167` expected terminal-stop set becomes the union required by the R3-T and R3-W task contracts; keep the cross-outcome refusal checks.
  4. **A1 tip:** done by the PM (see PM progress below).
  5. **A2 + DV2:** `git merge --no-ff` of `r3-a2-digest-v2-20261007` at `4ce6bf8` (contains A2 `6c22e84` and E2; do not merge `5087f5a` or later E3 commits). Resolve `knowledge_api.py`, `knowledge_production.py`, `knowledge_store.py` (and any further conflict) semantically, stating this invariant: (a) every A2 T1-T7 current-rights, digest-v2 and snapshot check survives unchanged in behaviour; (b) every byte-or-text to container parse in these modules, including A2's new snapshot helpers that call `json.loads`, goes through the R3-D bounded parser (`json_depth.py`) with the matching family limit; no new unbounded site. Any other conflict follows the dry-run resolution rules (documentation union in order; code only when the union is unambiguous from both task files, else stop and report).
  6. **Depth inventory:** reconcile the R3-D closed capability inventory with every parser site added or moved by C07, E2, QCS, A1, A2 and DV2; `tests/unit/test_json_depth.py::test_closed_capability_inventory` and `tests/unit/test_json_inventory_indirection.py` must pass with zero unexplained unbounded rows.
- **Expected output:** commits on this branch (the PM commits if Codex cannot; leave a clean, staged-by-path working tree and list the paths), the completion report and handoff below.
- **Acceptance criteria:** ruff check, ruff format --check, flake8, mypy (win32 and linux) pass once on the final tree; the 26 dry-run focused test files plus every test file of A2, DV2, E2, depth and A1 pass (`test_knowledge_*`, `test_json_depth*`, `test_json_inventory_indirection.py`, `test_auto_bundle*`, `test_digest*`, `test_embedding*`: find exact names with rg); `test_weellm_runtime_pin.py` may fail only on I3 (installed WeeLLM `de0fa799` versus required `f9330d1`, an environment prerequisite completed by the PM at requalification); targeted mutants (3-10) on the A2 x depth union lines: removing one rights check and replacing one bounded parse with `json.loads` must each be killed; hash-scope inventory of changed source files recorded for requalification.
- **Constraints and security cautions:** canonical `.venv` read-only (`PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-o pythonpath=<worktree>/src`, import origin asserted, `-n` at most 2, basetemp and TEMP under `<worktree>/.tmp/r3-int/`); no installs, GPU, model, provider or network calls; never touch `.secrets/`; no full suite; no push; never change pins, weaken a refusal or add a default to hide a missing field. Do not include A3, R3-P or fixture cleanup.
- **What must not be repeated:** the dry-run checks on unchanged bytes; earlier A2, DV2, depth or A1 reviews and mutants; any evidence rebinding.

### Research required before code

- Read the A2 task file (attempt-2 triage T1-T7), the DV2 task file (digest v2 and E2 acceptance) and `tasks/R3_DEPTH_POLICY_TASK.md` (family limits, final capability inventory) at their accepted commits; record which parser family limit applies to each new A2 or DV2 parse site and why (code inspection evidence class).
- Confirm from `json_depth.py` the exact bounded-parser API and error class the knowledge modules must raise or map, including HTTP status mapping in `knowledge_api.py`.

### Configuration impact

None expected: the integration adds no setting, default, limit or model identity. Existing named parser limits (`protocol-bound`) and A2/DV2 settings keep their owning task audits. If a union needs a new limit or field, stop and report instead of adding it.

### PM acceptance of the A1 tip and PM progress (2026-10-08)

- A1 tip accepted: Gemini delta review READY (`tasks/R3_A1_INTEGRATION_REVIEW_GEMINI.md`, A1 branch `a985b51`). Merged here as `0191390`.
- **PM decision (pending user review):** the A1 merge conflicted in `correction_production.py::pre_review_check`. A1 kept "actual-budget precedence" (a later route's budget refusal masks a compiler or input refusal); R3-RESID item 4 (Opus RESID3) deliberately removed that masking. Resolution: R3-RESID governs; the first compiler refusal, then the first input refusal, is reported even when another route fails its budget; a fitting route still wins. The A1 test `test_pre_review_compiler_reason_survives_a_later_budget_refusal` now expects the compiler code for `later=budget`. A1's candidate-level helper (`_candidate_flux_budget_fits`, test `test_candidate_budget_helper_preserves_compiler_reason_and_budget_precedence`) was not in conflict and is unchanged; reviewers check whether it needs the same rule.
- Done by the PM (`3ef7dea`): I4 (export sort, format), I2 (expected FAILED set includes the four R3-W editor-input reasons and `review_refused:candidate_review_invalid`), I1 first part (`relation_envelope_mode="disabled"` in the only direct constructor lacking it). Focused checks: 539 passed and 16 artifact-absent skips on the A1-affected files; ruff clean on the tree.
- **I1b (open, for the implementer):** after the I1 fix, 9 tests in `tests/unit/test_missing_object_placement.py` still fail with `SupportStatus.UNSUPPORTED` / `placement_not_permitted` from `support_assembly.py:670-677` (`plan_content` / `placement_authorizes_plan`), e.g. `test_native_mask_editor_gets_only_the_placement_footprint`, `test_footprint_off_the_sam_host_routes_to_review`, `test_host_that_sam_cannot_find_routes_to_review`. Find the root cause across C07, semantic and placement branches (fixture missing a newer authority field, or a real integration defect); fix the class, never by weakening the authority check.
- **Git boundary:** Codex cannot write the Git index here. The PM starts `git merge --no-ff --no-edit 4ce6bf8` before launching the implementer and leaves the conflicts in the tree: `docs/note/README.md` (documentation union), `src/image_correction/embedding_server.py`, `knowledge_api.py`, `knowledge_production.py`, `knowledge_store.py` (semantic union, step 5), and `tasks/IMPLEMENTATION_PLAN.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/STATUS.md` (take the current HEAD side; the PM rewrites PM-owned files at the final merge to main). The implementer edits files only and lists, per step, the exact paths for the merge commit and for a separate follow-up commit (I1b, inventory).

## Completion report

(To be written by the implementer: work completed, result and evidence, important changes and reasons, problems and risks, Research evidence table, Configuration audit table with literal classes, checks table with exact commands, not_run.)

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**

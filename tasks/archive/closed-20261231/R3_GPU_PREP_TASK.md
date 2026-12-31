> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GPU-PREP a1: final 8 GB GPU batch readiness

## Task brief

- **Task name:** R3-GPU-PREP, attempt 1.
- **Responsible role:** AI Engineer / Developer.
- **Task difficulty and assigned model:** high; `sonnet-gpuprep`, Claude Sonnet 5.5 on Claude Code. Reviewer after this: `opus-qa-high`.
- **Reasoning effort and reason:** high; a new live driver whose budget and cancel logic must fail closed.
- **Preloaded skills:** none.
- **Objective:** make the final 8 GB GPU batch runnable by the PM without further code: requalification inventory, a generation e2e driver, a runbook.
- **Current status:** complete, unstaged in worktree `.tmp/worktrees/r3-gpu-prep` (branch `r3-gpu-prep-20261011`, base INT `619924fb`). No GPU, live model, Gemini or Claude call was made.
- **Scope and affected files:** `scripts/r3_e2e/run_generation_e2e.py` (new), `tests/unit/test_r3_e2e_generation_driver.py` (new), `configs/evaluation/r3-e2e-generation-plan.example.json` and `r3-e2e-gemini-smoke-plan.example.json` (new), `scripts/r3_e2e/README.md` (one section), `tasks/R3_GPU_BATCH_RUNBOOK.md` (new), this file. No `src/` change, so no evidence scope changed; `tests/unit/test_evidence_hash_scopes.py` is untouched.
- **Acceptance criteria:** met as listed in the report below; ruff, mypy and 3-6 mutants included.
- **Constraints and security cautions:** no `.secrets/` access, no git writes, PM-owned files untouched, project `.venv` only.

### Research required before code

1. Which qualified scopes are stale on `619924fb`, and the exact qualifier, duration and resource for each?
2. What does the generation service expose in-process (submit, states, cancel, timing, cloud-call record)?
3. How does the Gemini budget interact with the existing qualifiers?
4. Can correction run in the in-process path?

### Configuration impact

New driver settings in a closed JSON plan (`r3-e2e-generation-plan/1`): `output_root`, `job_deadline_seconds`, `run_deadline_seconds`, `cancel_grace_seconds`, `poll_interval_seconds`, `inter_job_cooldown_seconds`, `gemini_success_budget` (example default 5), and per case `case_id`, `prompt`, `n`, `generator_id`, `seed`, `allow_cloud`. CLI: `--project-root --config --plan --run-id --confirm-live`. No schema in `src/`, no profile key added; the service profile is the existing `r3-gen-8gb` profile, whose per-batch derivations are in the runbook (sections 4-5).

## Completion report

- **Work completed:**
  - **Inventory:** `tasks/R3_GPU_BATCH_RUNBOOK.md` section 0 (14 runnable rows with command, wall time, peak VRAM/RSS, 8 GB fit; seven `not_run` scopes with reasons).
  - **Driver:** `scripts/r3_e2e/run_generation_e2e.py` runs the plan in-process through `GenerationPipelineService` (`start`, `submit`, poll, `cancel`, `aclose`), one case at a time, and writes exclusive-create evidence per run under `runs/<output_root>/<run_id>/`: `environment.json`, `plan.json`, `run-summary.json`, and per case `job.json`, `terminal.json`, `timing.json` (VLM load, GPU lease wait, rewrite call, local total; absent values stated as absent), `calls.json`, `candidates/`, `deliverable.*`. No retry, no quality-accepted flag (`quality.judged: false`; the user judges).
  - **Runbook:** preconditions, CPU preflight, requalification chain (R2 pattern), Gemini smoke, 8 GB e2e, stop/VRAM checks, evidence per step; only the final push/CI needs the user present.
- **Result and evidence:**

| Check | Result |
|---|---|
| Delta tests (driver) | 86 cases (42 functions) pass |
| Delta plus `test_evidence_hash_scopes.py`, `test_e2e_label_tooling.py` | 259 passed |
| `ruff format --check` (2 files) | `2 files already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy --strict` (script, test) | `Success: no issues found in 2 source files` |
| Mutants (copied tree, focused tests) | 6/6 killed: budget `<` to `<=`; count by dispatched calls instead of response ids; no cancel at the job deadline; evidence open `xb` to `wb`; exit 0 ignoring non-completed jobs; service not closed |

- **Important changes and reasons:**
  - The Gemini budget is guarded three ways: a worst-case pre-check of `n`, post-job counting by provider response ids, and the profile ledger `max_calls_total`. Overspend or an unreadable cloud record aborts the run and keeps the evidence.
  - A job that ignores `cancel` after the grace period aborts the run; later cases are `skipped_after_abort`, never started beside a live job.
  - The driver runs in-process, so it needs no service key, TLS or `.secrets/` access of its own. It requires the project `.venv`.
- **Problems, risks and remaining work (PM decisions):**
  - **Gemini budget conflict:** the Gemini reference/edit requalification (5-call matrix plus 1 reserve, `--max-calls` 5..6) would use the whole decision-252 budget. Runbook spends the budget on the generation smoke (1 call, up to 4 more if the PM adds cases) and marks the matrix `not_run`. PM to confirm.
  - **Stale scopes** (source-verified by comparing current implementation hashes with the bound reports): `gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`, `embedding-live-smoke`, `gemini-smoke`, `image-generation`, and the whole-package `placement` and `wp8`. Placement and WP8 need the multi-hour operator run; not scheduled here.
  - **Preconditions:** canonical `main` lacks the INT code (PM merges locally, no push); B1 (WeeLLM pin `f9330d1edf9c` versus installed `de0fa799`); B2 (FLUX evidence under `runs/r3-ready-8gb/` stale); at least 17.5 GB free RAM.
  - The runbook reuses ignored R2 helpers (`step.ps1`, `rebind.py`, `setdir.py`, `chain.ps1`) from the canonical `runs/r2-final/`; they are untracked, so the PM copies them (runbook section 1).
  - Correction-on is not runnable in-process (`correction_not_wired`); the e2e runs with correction off.
  - `check_evidence_composition.py` was not run (it needs the INT merge in the canonical root).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which scopes are stale | `.tmp/gpu-prep/scope_hashes.py` (scratch, removed) calling each `_implementation_sha256` on worktree source versus the `implementation_sha256` in the bound reports; `tests/unit/test_evidence_hash_scopes.py` | raw (hash output) | Digests listed above do not match the reports | source-verified |
| Qualifier commands, timeouts, order | canonical `runs/r2-final/20261005-071500/tools/chain.ps1`, `20261003-191432/tools/step.ps1`, `20261006-122105/tools/{rebind,setdir}.py`, `tasks/R2_FINAL_GPU_REQUAL_TASK.md`, `tasks/R2_P4B_LIVE_REQUAL_TASK.md` | raw | 13 reports, one family at a time, 300 s cool-down, rebind by whole value | source-verified |
| Durations and peaks | the two R2 task files | summary | table in runbook section 0; 11b and embedding not recorded | documented (project record) |
| Service API and record keys | `generation_pipeline` service (`submit`, `get`, `cancel`, `candidate_bytes`), job states, `prompt.lineage.timing` | raw | as used by the driver | source-verified |
| Correction in-process | `generation_service_from_runtime` | raw | raises `correction_not_wired` for `after_generation` | source-verified |
| Gemini matrix cost | `gemini_reference_smoke.py` main and `--max-calls` | raw | 5 to 6 calls; `--host-check` must be the only argument | source-verified |
| CLI names | `cli.py` subparsers, `verify_evidence_bindings.py`, `check_evidence_composition.py` | raw | `doctor`, `embedding-live-smoke`; both checkers take `--project-root` and profiles | source-verified |
| Profile keys for the e2e | `configs/evaluation/r3-gen-8gb.example.yaml` (generation_pipeline block), `configs/overlays/gemini-generator.example.yaml` | raw | enhancement, retrieval, reference generation, Gemini overlay keys as in runbook | source-verified |
| Live behaviour of any of the above | none | not applicable | nothing was run live | assumption (untested until the batch) |

### Configuration audit

Tests are in `tests/unit/test_r3_e2e_generation_driver.py`; examples are the two plan files in `configs/evaluation/`.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Plan schema | `schema` | exact match to `r3-e2e-generation-plan/1` | both examples | `test_plan_validation_refuses` | protocol-bound |
| Prompt set label | `registered_set` | non-empty string | both examples | `test_plan_requires_every_key` | configurable |
| Output root | `output_root` | relative, under `runs/`, contained after resolve | `runs/r3-e2e-8gb`, `runs/r3-e2e-gemini-smoke` | `test_plan_non_default_values_reach_the_plan`, `test_run_setup_refusals` | configurable |
| Job deadline | `job_deadline_seconds` | positive, at most 7 days | 3600 and 600 | non-default test above; `test_job_deadline_cancels_once_and_records_it` | configurable |
| Run deadline | `run_deadline_seconds` | positive, at most 7 days | 14400 and 1800 | `test_run_deadline_bounds_the_job_and_skips_the_rest` | configurable |
| Cancel grace | `cancel_grace_seconds` | positive | 120 and 60 | `test_job_that_ignores_cancel_aborts_the_run` | configurable |
| Poll interval | `poll_interval_seconds` | positive | 5 | non-default test above | configurable |
| Inter-job cool-down | `inter_job_cooldown_seconds` | non-negative | 60 and 0 | `test_cooldown_sleeps_only_between_cases_that_run`, `test_cooldown_that_exhausts_the_run_deadline_skips_the_case` | configurable |
| Gemini success budget | `gemini_success_budget` | integer 0 to 1000 | 5 | `test_gemini_budget_counts_successes_and_skips_cases_that_could_overspend`, `test_zero_budget_skips_every_cloud_case_without_a_submission`, `test_gemini_overspend_aborts_the_run` | configurable (cap 1000 is protocol-bound) |
| Cases | `cases[]` closed keys `case_id`, `prompt`, `n`, `generator_id`, `seed`, `allow_cloud` | id and prompt patterns, `n` 1-16, seed 0..2^31-1, at most 100 cases | both examples | `test_case_requires_exact_keys`, `test_submission_carries_the_case_settings`, `test_property_plan_parser_fails_closed` | configurable |
| Run id, config, plan, project root | CLI `--run-id --config --plan --project-root` | id pattern, plan hash and containment, `--confirm-live` required | runbook | `test_main_requires_confirm_live_and_reports_refusals`, `test_read_plan_path_containment_and_hash`, `test_existing_run_directory_is_refused_and_untouched` | configurable |
| Actor id `r3-e2e-driver` | none | fixed | n/a | `test_submission_carries_the_case_settings` | protocol-bound (job-ownership label, no authority) |
| Parser limits (plan bytes, cases, prompt length, images per case, seed, deadline, budget cap) | module constants | enforced in `parse_plan` / `read_plan` | n/a | `test_plan_validation_refuses`, `test_read_plan_refuses_bad_files` | protocol-bound |
| Media-type to extension map | none | unknown type recorded as unsupported | n/a | `test_unsupported_candidate_media_type_is_recorded` | protocol-bound |
| GPU probe timeout 15 s | none | bounded `nvidia-smi` call for evidence only | n/a | `test_probe_gpu_reads_nvidia_smi_without_a_gpu_call` | safety-bound (bounds a diagnostic subprocess; never gates a job) |
| Service profile (models, devices, workers, precision, endpoints, timeouts, lifecycle) | existing `generation_pipeline` profile, not changed here | existing validation | `r3-gen-8gb.example.yaml`, overlay `gemini-generator.example.yaml` | `test_run_live_refuses_unusable_profiles_before_starting_anything`, `test_run_live_requires_the_project_venv` | configurable (unchanged) |

No literal in the changed path is a `defect`.

## not_run

All live steps (GPU, Gemini, WeeLLM, VLM, retrieval); every requalification of runbook section 0; correction-on e2e; Gemini reference matrix (budget); placement and WP8 whole-package digests; WP10; Qwen-Image-2.1 T2I; H200 and Vast; `check_evidence_composition.py` (needs the INT merge in the canonical root); the full suite and CI (PM, at the batch push); mutants beyond the 6 listed.

## Handoff

- **Current status:** driver, two example plans, 86 passing driver tests, README section, runbook and this handoff are complete and unstaged. Scratch `.tmp/gpu-prep/` removed.
- **What was already done:** requalification inventory with stale-scope probe, driver with budget, cancel, deadline and evidence guarantees, tests, 6 mutants (all killed), ruff and mypy clean.
- **What the next agent must do:** `opus-qa-high` reviews the driver (budget and cancel paths first) and the runbook commands against the R2 chain. The PM then decides the open items (Gemini matrix versus the 5-call budget, WP8/placement, B1, B2), merges INT into canonical `main` locally, and runs the runbook; the user is needed only for the push.
- **What must not be repeated:** the stale-scope probe and the R2 command research (use runbook section 0); the driver mutants (replay only if its lines change); any GPU or live call in review.

## Attempt 2 (fixes the full `R3_GPU_PREP_A1_REVIEW_CLAUDE.md` list)

- **Responsible role / model:** `sonnet-gpuprep`, Claude Sonnet 5.5, effort high (a1 review findings F1 P1, F2 P2, the P3 list, three PM decisions).
- **Status:** complete, unstaged in the same worktree; no GPU, live model, Gemini or Claude call; no `src/` change; `tests/unit/test_evidence_hash_scopes.py` unchanged. Runbook section numbers in the a1 text above are superseded by the rewritten runbook.

### Findings fixed

| Finding | Fix |
|---|---|
| F1 (P1) 8 GB e2e could not produce FLUX images | Runbook section 7: the exact R3-READY `editor-serve` listener start, `/health` poll, owned-PID `taskkill`, port and VRAM release checks; the false "driver closes the generator" claim corrected (the driver closes only its own VLM); listener `reference_generation`/`images_generations` switch flipped with the client flag in the derived profile (section 4, exact-once flips); knowledge and embedding services for arm B with the curator-approval prerequisite stated, else `not_run`; residency statement with existing VRAM numbers (FLUX 6,110 MiB, VLM about 2,328 MiB) and a sampler; the stale FLUX service report rebound in D and E (section 5). |
| F2 (P2) requalification chain | Per-row commands for rows 1, 2, 4, 5, 14; per-row old paths and stamps (D binds three stamps); `rebind_evidence.py` rebinds every profile that cites a report, with a directory mode for rows 6 and 10. |
| P3 cancel not bounded | `_await_job` bounds the awaited `cancel` by `cancel_grace_seconds` (`wait_for` over a shielded task). |
| P3 exit code | An unexpected `RuntimeError` returns 3 with a one-line `{"status":"error","error_class":...}`; the run keeps a partial `run-summary.json` (`abort_code: unexpected_error`, `incomplete`). Runbook, README and docstring document 0/1/2/3. |
| P3 idempotency key | Refused up front when `<run_id>-<case_id>` exceeds 128 characters (`idempotency_key_too_long`). |
| P3 runbook | B1 removed (pin kept, `served_runtime_identity()` check); B2 restated as the stale flux-service report; INT/branch layout; Gemini overlay `enabled: false` pitfall; "Two more successful calls remain" removed; ledger counts reservations incl. failures; E2E_PROMPTS.json sha256 bound; `ClaudeCallLedger` note. |
| PM decisions | Runbook section 0: D1 Gemini `not_run` (5 calls unspent), D2 correction-on `not_run` plus the adapter follow-up, D3 git layout with exact commands (section 1). |

### Class sweep (classes, not instances)

| Class | Root cause | Siblings probed and fixed |
|---|---|---|
| In-process driver assumed to own separate processes | Runbook said the driver closes the generator; the FLUX client only connects | Checked every service the e2e touches: FLUX listener (separate, PM-started and stopped), managed VLM (owned in-process), knowledge and embedding services (separate, arm B), SAM (unused with correction off). |
| Template presented as executable | R2 helpers hardcoded `runs\r2-final`, `configs/dev.yaml`, `.tmp\final-gpu-a` | `step.ps1` copy re-pointed with a no-match check; `rebind.py`/`setdir.py` replaced by a tracked, tested helper; per-row commands spelled out or tied to one named source. |
| Deadline bounds polling but not the awaited call | `cancel` awaited the runner, which can sit in a model call | Re-read every `await service.*` in the driver: only `cancel` was unbounded. |
| Exit-code taxonomy | One return code for setup refusal and runtime error | 0/1/2/3 defined, tested, documented. |
| Composed identifier length | Key built from two independent fields | Other composed names: run directory is `run_id` and case files are `case_id`-named, both pattern-bound. |
| Stale facts | Claims about prior state (B1, "main lacks INT", "two calls remain") | Each runbook fact re-derived from source or given with its source; no claim about the installed WeeLLM revision remains. |
| Non-renewable budget presented as spendable | 5 calls assumed available | Ledger state and `docs/editors.md` checked; both Gemini paths `not_run` unless the user approves. |
| Tool hardcoded to one profile | Rebind edited only `configs/dev.yaml` | `rebind_evidence.py` takes any profiles with per-profile expected counts, all or nothing, placeholder-aware. |

### Research evidence (delta)

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Old evidence per row and profile | `configs/dev.yaml`, `configs/evaluation/r3-gen-8gb.example.yaml` (text probe) | raw | Each old path occurs exactly once per profile; stamps `20261003-191432`, `20261005-071500`, `20261006-122105`; r3-ready paths for E rows 4-5; row 14 unbound | source-verified |
| Step runner and chain arguments | canonical `runs/r2-final/*/tools/step.ps1`, `chain.ps1`, R2 logs | raw | Parameters, hardcoded paths, row ArgLines and timeouts as in the runbook | source-verified |
| Profile flip anchors | the example profile, lines 633-639, 1626-1627, 1704-1708, 1747-1750, 1849 | raw | Each anchor is unique (the script throws otherwise) | source-verified |
| Listener and flags | `tasks/R3_READY_8GB_TASK.md`, example profile | summary and raw | Start command, ports 8101/8092/8093, listener plus client reference switches | source-verified |
| Gemini budget | `docs/editors.md` 51-52 and 79, `gemini_reference_smoke.py`, read-only ledger counts | raw | Non-renewable allocation, reservations counted, 3 completed `reference_evidence` calls | source-verified |
| VRAM numbers | `docs/dev-8gb.md` line 15, R2 task files | summary | FLUX 6,110 MiB, VLM about 2,328 MiB; embedding unmeasured | documented |
| Cross-process lease and combined residency; D accepting E-qualified FLUX reports | none | not applicable | Unverified; the batch measures, or the contingency reruns under D | assumption |

### Checks

| Check | Result |
|---|---|
| Driver, rebind and evidence-scope tests (`-n 2`) | `190 passed in 94.27s` (rebind file: 15 tests incl. one Hypothesis property) |
| `ruff format --check` (4 files) | `4 files already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy --strict` (4 files) | `Success: no issues found in 4 source files` |
| Mutants (copied tree, focused tests; a no-op control was detected) | 7/7 killed: cancel `wait_for` removed; key limit 128 to 129; exit 3 to 2; partial abort code dropped; rebind count check removed; placeholder comment kept; existing-new-dir check removed |

### Configuration audit (delta)

| Value | Configuration path | Validation | Example | Override/failure test | Class |
|---|---|---|---|---|---|
| Rebind inputs | CLI `--project-root --old --new --target PROFILE=COUNT`, `--output-dir OLD NEW` | runs prefix, no `..`/backslash, containment, exact counts, all or nothing | runbook section 5, `scripts/r3_e2e/README.md` | `tests/unit/test_r3_e2e_rebind_evidence.py` (count mismatch, escapes, outside root, CRLF, modes) | configurable |
| `EVIDENCE_ROOT = "runs"` | module constant | enforced on every path | n/a | `test_new_report_paths_outside_the_evidence_tree_are_refused` | safety-bound (evidence tree) |
| Placeholder digest `"0"*64` | module constant | only the placeholder drops its stale comment | n/a | `test_rebinds_every_named_profile_and_keeps_unrelated_pairs`, mutant M6 | protocol-bound |
| Reference-prompt plan | `configs/evaluation/r3-e2e-generation-reference-plan.example.json` (same closed schema) | `parse_plan` | itself | `test_example_plans_parse_and_cite_registered_cases` | configurable (example values) |
| `MAX_IDEMPOTENCY_KEY_CHARACTERS = 128` | module constant | refused before any submission | n/a | `idempotency_key_too_long` test, mutant M2 | protocol-bound (job store limit) |
| Exit code 3 and partial summary | none | fixed | n/a | driver tests, mutants M3/M4 | protocol-bound |
| Cancel bound | `cancel_grace_seconds` (existing key) | positive | both plans | `test_job_that_ignores_cancel_aborts_the_run`, mutant M1 | configurable |

No literal in the changed path is a `defect`.

### not_run

Everything live (GPU, Gemini, WeeLLM, VLM, knowledge, embedding); all runbook rows; arm B (needs a curator-approved index); correction-on e2e; Gemini reference and generation smoke (D1); the full suite and CI (PM at the batch push); `check_evidence_composition.py` against the rebound profiles (after the chain).

### Handoff

- **Current status:** runbook rewritten, rebind helper, reference-prompt plan, driver P3 fixes, README, tests and this section are complete and unstaged. Scratch `.tmp/gpu-prep`, `.tmp/hypothesis`, `.tmp/tests` removed.
- **What was already done:** every item of the a1 review list; class sweep; 190 tests, ruff, mypy and 7 mutants clean.
- **What the next agent must do:** the PM commits attempt 2 on `r3-gpu-prep-20261011`, creates `r3-batch-20261011` (runbook section 1), and runs sections 3-7 with the user's decisions on D1-D3. A reviewer re-reviews only the delta: the runbook commands against the R2 chain and the three driver changes.
- **What must not be repeated:** the stale-scope probe, the per-row evidence probe and the driver and helper mutants (replay only if their lines change); any GPU or live call in review.

## Attempt 3 (R1 of the Opus delta review, plus residuals R2-R4)

### Finding fixed

| Finding | Fix | Proof |
|---|---|---|
| R1 (P1, reproduced): profile E built by the runbook's five flips did not load, because the FLUX listener enabled reference generation with `worker_max_frame_bytes: 134217728`, below the 179,485,360 bytes a reference batch frame needs (`config.py:2275-2310`; body 67,108,864, batch 2) | Runbook section 4: E has four flips and keeps both reference switches off (text-only arm A). New `$flipsB` (three flips) builds the reference profile B from E: listener `reference_generation.enabled`, client `reference_generation.enabled` and `worker_max_frame_bytes: 268435456` (the committed Qwen listener value for the same computation, example comment "R2 P4a"; above the 179,485,360 minimum). Section 7 arm B and the D-acceptance note now name B. | `tests/unit/test_r3_gpu_runbook_profiles.py` extracts the arrays from the runbook, applies them with the exact-once rule and loads E and B with `load_runtime_settings`; a control shows the reference switches without the frame flip are refused |
| Gemini reference wording | Sections 0, 4-6: `gemini-reference` is `not_run: needs a new user budget decision and an allocation path the code does not offer` (fresh-role check `gemini_reference_smoke.py:793-794`; 3 of 6 `reference_evidence` calls spent; provisioning refuses a spent role and the existing namespace) | text only |

### Class sweep

- Class: a derived configuration was checked by anchor match, never by loading. Siblings: E and B both load now (test); the Gemini overlay derivation of runbook section 6 is still unloaded and not covered, because D1 does not approve that smoke (`not_run`); the older `r3-gen-8gb.local.yaml` is banned by the runbook.
- Class: a switch with a coupled bound. The listener reference switch couples to the frame size; the client switch has no such bound. The B flips move all three together, and the control test removes only the frame flip.

### Residuals (recorded, not fixed; none blocks a run)

| # | Residual | Proposed fix | Why it is safe to leave |
|---|---|---|---|
| R2 | `rebind_evidence.py` trusts its arguments (no check that OLD and NEW are digests of the named reports) and is not all-or-nothing when a write fails midway | Verify the new digest against the report bytes; write through temp files plus one rename pass | The PM reviews the dry-run output before applying; a partial write leaves a visible count mismatch |
| R3 | The Gemini summary of `run_generation_e2e.py` under-counts successes after a cancel timeout | Count by provider response id from the ledger, not from finished jobs | Gemini smoke is `not_run` (D1); the ledger stays authoritative |
| R4 | Runbook rows 3 and 6-13 are assembled from `chain.ps1` and the R3-READY commands, not run | Dry-run the chain once on the batch machine | Each row is bounded and logged; a failure stops the chain |

### Checks

| Check | Result |
|---|---|
| New profile test, driver, rebind, evidence-scope and 8 GB profile tests (`-n 2`) | `201 passed in 90.26s (0:01:30)` |
| `ruff format --check` (5 files) | `5 files already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy` strict (`MYPYPATH=src`, 5 files) | `Success: no issues found in 5 source files` |
| Mutants (copied tree, focused tests) | 3/3 killed: frame flip made a no-op; E also enables the listener reference switch; non-unique `images_generations` anchor |

### Configuration audit (delta)

| Value | Configuration path | Validation | Example | Override/failure test | Class |
|---|---|---|---|---|---|
| `worker_max_frame_bytes` in B | `editor.local_services.flux2-klein.worker_max_frame_bytes` | `RuntimeSettings` requires at least `minimum_reference_request_frame_bytes` when references are enabled | runbook `$flipsB` | `test_profile_b_loads_with_a_frame_that_holds_a_reference_request`, `test_reference_switches_without_the_frame_flip_are_refused`, mutant M1 | configurable (268435456 mirrors the committed Qwen listener) |
| Listener and client reference switches | `...flux2-klein.reference_generation.enabled`, `generation_pipeline.generators.flux2-klein.client.reference_generation.enabled` | listener coupling above; client switch is a plain flag | runbook `$flipsB` | `test_profile_e_loads_text_only`, `test_profile_b_loads_with_a_frame_that_holds_a_reference_request`, mutant M2 | configurable |
| Flip anchors | runbook arrays | exact-once match | runbook section 4 | `test_a_flip_that_does_not_match_exactly_once_is_refused`, mutant M3 | test-only (derivation text) |

No literal in the changed path is a `defect`.

### not_run

Everything live (GPU, Gemini, WeeLLM, VLM, knowledge, embedding); all runbook rows; arm B itself (needs a curator-approved index); `gemini-reference` (`needs a new user budget decision and an allocation path the code does not offer`); the full suite and CI (PM). `doctor` on the derived E and B (needs the local model paths) is `not_run`; only the loader was exercised.

### Handoff

- **Current status:** R1 fixed, residuals R2-R4 recorded, runbook and test complete, unstaged. Scratch `.tmp/gpu-prep`, `.tmp/hypothesis`, `.tmp/tests` removed.
- **What was already done:** a1 and a2 review lists; the R1 fix with a loader test; 201 tests, ruff, mypy and 3 new mutants clean.
- **What the next agent must do:** the PM verifies the delta (runbook section 4, the new test), commits on `r3-gpu-prep-20261011` and proceeds as in the attempt 2 handoff.
- **What must not be repeated:** earlier driver, helper and runbook-scope mutants; any GPU or live call in review.

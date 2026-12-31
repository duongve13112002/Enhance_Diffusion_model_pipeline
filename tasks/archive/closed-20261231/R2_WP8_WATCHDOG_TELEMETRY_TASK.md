> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP8 execute watchdog: `telemetry_unavailable` on the second SDXL row

## Assignment

- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high. Tier 2, attempt 1.
- **Difficulty:** medium. The harness watchdog is a monitor and does not run the editor; a fix that changes editor or service lifecycle makes it high-risk, so stop and report first.
- **Review:** Opus 5.5 (cross-family).
- **Worktree:** `.tmp/worktrees/wdog-20261005`, branch `wdog-20261005`.
- **Parallel tasks:** `tasks/R2_LEDGER_SIMULATION_TASK.md` and `tasks/R2_PLURAL_SUPPORT_PREVIEW_TASK.md` run in other worktrees. Keep your edits to the WP8 live and watchdog modules (`wp8_live.py`, `wp8_live_runtime.py`, `wp8_live_io.py`) and their tests. If `wp8_live.py` needs a change, keep it minimal and local.

## Problem (evidence from WP8 run `wp8-final-c`, 2026-10-05)

- `execute --family sdxl` ran 2 rows:
  - **C06 SDXL** completed to `candidate_pending_review`. The watchdog saw 19 of 19 steps and 39.5 s of generation, and its baseline was still `calibrating`.
  - **vi-mug SDXL**, the next row, failed `watchdog_triggered` / `telemetry_unavailable` at 10.1 s with 0 steps and no candidate. The whole phase then stopped `refused` (`InfrastructureStopError`), so xml-umbrella and tags-mug never ran. One generation was debited for nothing.
- **Evidence:**
  - `.tmp/wp8-operator/exec-sdxl.out.txt`;
  - the harness logs under `.tmp/wp8-wp8-final-c/`;
  - the run receipts and phase records under `runs/r2-editor-comparison/wp8-final-c/` (read only);
  - the round record in `tasks/R2_FINAL_GPU_PHASE_C_TASK.md`.
- **Candidate trigger sites** (`telemetry_unavailable` is returned from several):
  - `wp8_live.py:1133-1137`: no current telemetry;
  - `wp8_live_runtime.py:138-168` `observe`: the slot set changed, a generation delta outside {0,1}, more than one advanced slot, the watched worker switched, steps went backwards, steps exceed the total, or `seconds_since_start` is missing;
  - `:196` and `:214`: the final history;
  - `:225`: the step count differs from the baseline.
- **PM hypothesis (unverified):** the SDXL editor service unloads its worker when the queue drains after C06 (CLAUDE.md lifecycle rule). It then reloads for vi-mug with a new worker slot, slot set or generation counter, and the watchdog treats that legitimate lifecycle change as broken telemetry. A first-step window lag after the reload is another candidate.

## Required behaviour

1. **Root cause on CPU, with proof.** Use the logs and receipts, and rebuild the telemetry sequence in a unit test with labelled doubles. Name the exact trigger site and the snapshot values involved.
2. **Fix the class.** The watchdog must tolerate legitimate lifecycle transitions between rows: worker unload and reload, a new slot id, a generation reset, and a pre-first-step window. It must still trigger on real stalls, rollbacks and ambiguous multi-slot progress inside one row. State the invariant, for example: "telemetry is evaluated per dispatched row against a baseline captured after that row's dispatch, and lifecycle-only changes before the first step are `continue` until the dispatch or first-step deadline".
3. **Sibling sweep** (decision 130): every other `telemetry_unavailable` site and the calibration path (`calibration_interrupted`). Add a Hypothesis property test over telemetry sequences: legitimate lifecycle sequences never trigger, and each real stall class always triggers within its deadline.
4. **Safe stop:** a watchdog trigger on one row must not be ambiguous about the debit. Record whether the row debit is truthful. Change the phase-level stop behaviour only if the documented contract says one row's trigger should stop the phase; otherwise report.

## Constraints

- Use the canonical `.venv` read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- Scratch goes under the worktree `.tmp/` and is deleted at handoff.
- Run at most 2 pytest workers, the delta tests only, and 3-10 targeted mutants. Run ruff, format, flake8 and mypy on the changed files.
- No GPU, models, listeners, network, installs, commits or pushes. Never open `.secrets/`. No broad `git status` in the main checkout. Do not write under `runs/`.
- **Hash scopes:** list every `configs/dev.yaml` evidence scope the changed files fall in.

## Configuration impact

- Any new or changed timing window (for example a post-reload grace) must be a validated WP8 setting with a documented default in `configs/evaluation/wp8.example.yaml` and an override test.
- Classify every literal you retain.

## Required handoff

Append "Attempt 1" here with:
- the root cause and its proof;
- the invariant;
- the sibling sweep;
- the diff summary;
- the tests and mutants;
- the hash-scope impact;
- the Configuration audit;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Also write a one-page copy to `.tmp/wdog-final.md` in the worktree.

## Attempt 1 - pre-edit brief
# Agent Task and Configuration Audit Template

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** R2 WP8 watchdog telemetry, Attempt 1
- **Responsible role:** Assigned implementer; independent review remains PM-owned.
- **Task difficulty and assigned model:** Medium, Codex; assignment requests GPT-6.1 Sol high. The current host does not expose a model/effort selector to this implementer; no model identity is inferred from an assignment.
- **Reasoning effort and reason:** Assignment requests high for class-level monitor state reasoning; actual runtime effort is not independently introspectable.
- **Preloaded skills:** config-audit and handoff-report are unavailable in the exposed skill catalog; their required gates are recorded here.
- **Objective:** Correct false pre-editor finalization and bound legitimate lifecycle telemetry without weakening post-progress checks.
- **Current status:** REVIEWING; implementer CPU checks complete, independent Opus review pending.
- **What was already done:** Read task, rules, project indexes, lessons, caller/parser/telemetry producer and the frozen live receipts; CPU reproduction and class repair are recorded below.
- **Scope and affected files:** wp8_live.py, wp8_live_runtime.py, their two unit test files and this task handoff; private small reports under .tmp/.
- **Expected output:** Monitor-only patch, CPU/property/mutant evidence, audit and one-page handoff.
- **Acceptance criteria:** Deadline-bounded lifecycle tolerance, strict post-progress and candidate history, truthful debit and untouched lifecycle; independent review remains pending.
- **Constraints and security cautions:** Canonical read-only .venv, worktree import origin, CPU doubles, no secrets/GPU/models/network/install/commit/push, no writes to main or runs evidence.
- **What must not be repeated:** No spent-row retry, old-run mutation or evidence/baseline rebind; no lifecycle edits or broad test/mutant replays.

### Configuration impact

No new setting or timing default. Reuse GenerationSettings.generation_timeout_seconds and step_slowdown_factor (wp8_contracts.py; configs/evaluation/wp8.example.yaml), and the existing route dispatch_timeout_seconds + cleanup_timeout_seconds (RouteFacts from validated runtime profile). Reuse the frozen baseline first-step/step/tail timings. Lifecycle, model/provider/device/concurrency/geometry/path choices are unchanged: only observation and finalization are edited. Deadline origin across telemetry reloads remains bounded by monotonic row observation time. Tests will cover non-default values and structural failures. No service/editor lifecycle edits are authorized.

## Completion report

- **Work completed:** Monitor and focused tests; details below.
- **Result and evidence:** All final focused checks pass; six mutants killed. Live snapshots were not retained.
- **Important changes and reasons:** Separate no-editor terminal stops from candidate history, allow bounded lifecycle observation and freeze post-progress identity.
- **Problems, risks and remaining work:** SAM failure and exact live snapshot provenance unresolved; Opus review and fresh GPU run are PM-owned.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| See the complete row-by-row audit below | No new configuration | Existing validated schemas | Existing profiles | Focused properties and overrides | Classified below |

An unclassified runtime literal, ignored configured field, hidden material default or missing override/failure test is a release blocker.

## Handoff

- **Current status:** REVIEWING; implementer CPU checks complete, independent Opus review pending.
- **What was already done:** Read task, rules, project indexes, lessons, caller/parser/telemetry producer and the frozen live receipts; CPU reproduction and class repair are recorded below.
- **What the next agent must do:** Independently review the monitor delta, resolve SAM support failure separately and prepare a fresh frozen run.
- **What must not be repeated:** No spent-row retry, old-run mutation or evidence/baseline rebind; no lifecycle edits or broad test/mutant replays.

### Local implementation plan

1. Reconstruct the evidence-compatible idle/no-generation support failure, and distinguish observed receipts from unsaved snapshot assumptions. The terminal support report is sam_execution_failed, not an editor stall. Old finalize requires a completed generation even on needs_review.
2. Keep monitor-only semantics: fresh idle snapshots may rebase slots/counters before row progress. Bind one active generation; pre-first-step startup gaps are deadline-bounded; after progress, slot/generation/step rollback and multi-worker progress fail closed. Stale idle completion history never becomes row progress.
3. Permit a stable non-success terminal job with no generation to finish monitoring without requiring fabricated completed history. Candidate states still require full completed history. Preserve dispatch/debit, cancel/escalation, phase stop and service lifecycle.
4. Add CPU reconstruction, per-trigger sibling tests, derandomized ci Hypothesis sequence/deadline properties and focused phase/debit/calibration tests. Run changed-file quality tools and 3-10 copied-source mutants with origin assertions.
5. Record exact evidence hashes, source hash-scope membership, configuration audit, limitations and four handoff labels. Delete owned scratch; retain only small cited reports and .tmp/wdog-final.md. Independent Opus review and accepted-doc integration remain PM-owned.

### Attempt 1 result and root-cause proof

**Status:** READY for independent CPU/source review, not release/live acceptance. No editor or service lifecycle was edited.

**Observed evidence:** vi-mug's final report `ccda6c11fa215498fd308dde4965446d73c9caa4f479127a8f657b0a54bfe937` says `needs_review`, `terminal_stage=support`, `reason_codes=[sam_execution_failed]`, and null candidate/compiled instruction/technical report. Its receipt records terminal `needs_review`, `cancel_requested=false`, no telemetry generation and zero steps. Candidate time is 2.984 s; watchdog evidence elapsed is 10.109 s (collected later, after teardown). C06 froze a completed baseline (19 steps, first 8.016 s, max 0.844 s, tail 3.578 s). The per-row logs show separate editor listeners for C06 and vi-mug; they do not contain telemetry snapshots. The PM's inter-row unload/reload hypothesis is therefore not proven as the live trigger.

**Exact CPU trigger:** `wp8_live.py` base line 1126 unconditionally finalizes every candidate-stable state, including a support-stage terminal stop. The labelled reconstruction uses `before=final=workers[{slot:0,generation:0,phase:idle,steps_completed:0,total_steps:null,seconds_since_start:null,seconds_in_phase:null,first_step_seconds:null,max_step_seconds:null,tail_seconds:null,completed:false}]`, elapsed 2.984 s and `watchdog.last=None`. Base `GenerationWatchdog.finalize`, runtime.py line 196, triggers `telemetry_unavailable` because there is no completed generation. CPU phase tests reproduce the false phase stop; after the fix they preserve `sam_execution_failed`, no cancel, the debit and the next independent row. **Limitation:** those exact snapshot values are an evidence-compatible reconstruction, not recovered live samples. An unreadable final telemetry response is also consistent with the old receipt and cannot be excluded. The proven defect is requiring completed editor history on a job that stopped before editing; the exact live sub-branch remains unobservable.

**Invariant:** one dispatched row owns one bounded observation epoch. Before the first step, readable idle/empty snapshots may rebase worker slots and generation counters; starting/loaded snapshots may lack a startup clock. Startup/reload does not extend dispatch, generation or loaded-to-first-step bounds. Multiple active workers are refused. On first progress, freeze the slot set and watched generation; worker switches, counter/clock/step rollback, changed totals, extra progress and missing running clocks trigger. Completed candidates require complete history. Only a non-success terminal job with no observed generation can end monitoring without that history; it never certifies inference or candidate success.

**Debit and safe stop:** the debit is truthful as a conservative invocation/reservation debit, not proof of editor compute. `persist_debit` runs before `plan_review`; `generation_calls=1` remains charged for a dispatched support failure. R2_P7_WP8_PLAN.md sections 6/10 explicitly debit cancelled/ambiguous invocations without images and stop the affected phase on actual watchdog/infrastructure failures. Debit, cancellation/escalation, cleanup and phase-stop logic are unchanged. The fix removes a false watchdog trigger; no remaining actual trigger is turned into a continue.

### Author sibling sweep

| Site/class | Inspection and test result |
|---|---|
| No job status (`wp8_live.py`, former 1133-1137) | Unchanged fail-closed trigger; `_try_status` cannot become lifecycle telemetry. Inspected status and cancel callers. |
| Unreadable/malformed telemetry | Strict parser and transport remain unchanged; `None` triggers even before steps. Existing unavailable/running-without-clock regressions pass. |
| Slot changes, new slot, empty/unload, counter reset before steps | Generated lifecycle sequences, fresh-slot second-row phase test, and observed same-counter restart pass. Unknown generation jumps remain refused. |
| Switched/ambiguous worker and rollback after steps | Existing switched-worker tests, six explicit sibling controls and adversarial generated snapshots pass (slot, generation, steps, total, clock, multiple). |
| Startup/loaded missing clock | Permitted only at zero steps; loaded and generation deadlines survive repeated reloads. Five-class generated deadline property and two reload controls pass. |
| Excess steps / different baseline total | Existing rule tests retained and pass. Total changes after observed progress also refuse while calibrating. |
| Finalize without observed generation | Support stop reconstruction passes only with explicit terminal allowance. Awaiting-candidate-review and completed states still stop; previously observed progress cannot use the shortcut. |
| `_final_history` missing completion/total/timing | Six field-deletion controls pass; no candidate can bypass final history. |
| Baseline comparison and calibration interrupted | First/step/tail stall rules retained; override tests pass. Support failure during calibration produces unusable/calibration_interrupted, frozen baseline stays immutable, real trigger calibration remains interrupted. No replacement calibration or retry. |

### Diff summary and self-review

- `wp8_live_runtime.py`: rebase readable idle telemetry before progress; support bounded startup clock gaps and same-counter restarts; retain row deadline origins across reloads; freeze post-step identity/count/clock history; explicit `allow_no_generation=False` safety gate in finalize.
- `wp8_live.py`: local stable-state finalization call passes the gate only for a non-success terminal state (five added lines).
- Two test files: CPU reconstruction, state/deadline Hypothesis properties using the derandomized ci profile, terminal/debit/calibration controls, candidate-history refusals, same-phase continuation and second-row new-slot test.
- Self-review covered every required behavior, caller/parser/producer contracts, baseline identity, configuration/literals, error/release/debit paths, platform neutrality, resource/secret boundaries, test doubles, mutation failures, source scope, diff and cleanup. No new dependency or external runtime API. AGENTS.md/CLAUDE.md remain byte-identical. Central docs/plan/status/context/lessons are deferred to PM acceptance under decision 113; intermediate records stay in this task.

### Configuration audit

No new grace window, schema field, hidden timing default, service/backend configuration or deployment choice. Unchanged model/provider/artifact/device/RAM/VRAM/workers/batch/geometry/inference/output/cache/lifecycle settings are outside this monitor-only delta.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Absolute generation deadline, preserved across startup/reload | `generation.generation_timeout_seconds` (`GenerationSettings`, wp8_contracts.py) | Strict finite positive float, <=900; watchdog finite/positive | wp8.example.yaml: 900.0 | non_default_generation_deadline_and_slowdown_factor_apply:600; generated limit and repeated reload tests | configurable |
| Dispatch bound, including pre-editor waits | Runtime `correction.service.support_timeout_seconds + reference_timeout_seconds + candidate_timeout_seconds + cleanup_timeout_seconds`, projected through RouteFacts | Existing validated runtime positive deadlines; watchdog positive/finite | Route profiles selected by wp8.example.yaml; configs/dev.yaml | dispatch_deadline_wins_over_everything; five-class generated property varies the bound | configurable |
| First-step, step and tail slowdown | `generation.step_slowdown_factor` | Strict finite 1<factor<=3 in GenerationSettings | wp8.example.yaml:3.0 | non_default_generation_deadline_and_slowdown_factor_apply:2.0; generated deadline controls | configurable |
| First-step/max-step/tail timing and total count | Frozen baseline for exact route/inference identity; no new user setting | Existing finite positive baseline validation, total positive int, immutable identity | `generation.step_baseline_policy` in wp8.example.yaml | baseline validation controls from initial delta-file run; six final-history controls; generated first/step/tail stall properties | artifact-bound |
| Calibration policy on a support stop | `generation.step_baseline_policy` | Existing enum first_generation_calibrates/imported_only | wp8.example.yaml:first_generation_calibrates | support_stop_without_generation... with/without imported baseline; existing imported-only failure control | configurable |
| Counter increment/reset, slot identity and pre-step phase recognition | Telemetry v1 protocol, no configurable tolerance | Strict parser; active generation>=1, zero steps only for pre-step tolerance, immutable generation after steps | Existing editor-step-telemetry-v1 | rule table, six post-progress siblings, lifecycle properties, second-row test | protocol-bound |
| Non-success terminal no-generation finalization | No deployment setting: explicit caller state gate and no observed generation | completed/awaiting_candidate_review never receive exemption; progress/unavailable never bypass | Existing terminal-state protocol; default False | support-stop table; missing-generation candidates; terminal shortcut controls; M1 mutant | safety-bound |
| Neutral zero values and booleans | No operational default; zero means no observed steps/time | Bound comparisons and explicit states, no grace literal | Existing row/telemetry protocol | reload/deadline and adversarial properties | safety-bound |
| Phase/action/reason strings and evidence keys | Existing telemetry/row/watchdog schemas | Existing enums/strict parse/WatchdogEvidence validation | Existing schema/profile | watchdog evidence validation and field-deletion controls | protocol-bound |
| Fixture numbers, slots, samples, generated ranges, fake report and test-only digest | Tests only; no runtime projection | Tiny labelled doubles; CPU assertions | Not a deployment profile | ci Hypothesis and phase regression tests | test-only |

Retained runtime literals in the changed path are exhaustively covered by the rows above: `0`/`0.0` and booleans are safety-bound absence/neutral checks; `1` is protocol-bound generation identity; phase/action/reason/evidence strings are protocol-bound; `allow_no_generation=False` is a safety-bound strict default. No retained `defect` literal, machine path or profile-specific deployment default.

### Commands, tests and mutants

Every Python command used `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, worktree `PYTHONPATH`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree-local TMP/TEMP and Hypothesis storage. Import origin and canonical interpreter/pip were asserted. Versions: Python 3.12 family; pytest 9.1.1, Hypothesis 6.168.3, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1. No installs or provider calls. Pytest ran on one worker per invocation (at most two simultaneous focused invocations).

- Initial delta files: `-m pytest -p no:cacheprovider --basetemp=.tmp/wdog-scratch/pytest --hypothesis-profile=ci tests/unit/test_wp8_live_runtime.py tests/unit/test_wp8_live.py -q`:114 passed/7 failed. Found one same-counter startup transition defect and six incorrect new test expectations for mapped terminal outcomes; fixed both classes. This intermediate failure is not release evidence.
- Final focused selection: same two files, basetemp `pytest-fixed`, `-k 'watchdog or lifecycle_sequences or each_stall or support_failure or support_stop or fresh_slot or missing_generation or calibration or non_default_generation'`: **40 passed**,81 deselected.
- Added reload/shortcut controls: runtime file, basetemp `pytest-new`, `-k 'repeated_pre_step or terminal_shortcut'`: **5 passed**,70 deselected.
- Expanded candidate/continuation controls: live file, basetemp `pytest-continuation`, `-k 'allows_next_independent or missing_generation'`: **3 passed**,50 deselected.
- Final test typing/list delta: basetemp `pytest-final-delta`, explicit nodes `test_fresh_slot_after_previous_row_calibrates_then_reuses_baseline`, `test_post_progress_sibling_anomalies_remain_fail_closed`, `test_final_history_siblings_never_certify_incomplete_candidates`: **13 passed**. Existing unchanged tests from the first run are reused rather than replayed broadly.
- Ruff `check --no-cache` and `format --check --no-cache`, Flake8 and strict mypy: **PASS** on all four changed Python files. Mypy uses `MYPYPATH=<worktree>/src;<worktree>/tests/unit`, `--explicit-package-bases --follow-imports=silent --cache-dir .tmp/wdog-scratch/mypy` to match the pytest helper-module layout and check the requested delta. Initial typing failures and helper module-discovery errors were resolved; no suppression added to source.
- `git diff --check`:PASS; synchronized rule bytes:PASS. No commit/push.

| Mutant | Changed class | Focused selection | Result |
|---|---|---|---|
| M1 | Remove no-generation permission guard | support_failure_idle | KILLED,2 assertions fail |
| M2 | Remove observed reset continuity | legitimate_lifecycle_sequences | KILLED,1 assertion fails |
| M3 | Remove step rollback check | post_progress_sibling | KILLED,1 assertion fails |
| M4 | Reset generation clock on reload | repeated_pre_step_reloads | KILLED,1 assertion fails |
| M5 | Reset first-step clock on reload | repeated_pre_step_reloads | KILLED,1 assertion fails |
| M6 | Permit multiple advanced workers | triggers_on_each_rule | KILLED,1 assertion fails |

All six are copied-source mutants of edited watchdog lines. Each child asserts copied `image_correction` origin, sets `-o pythonpath=<copy>/src`, uses project-local basetemp and ci profile, and runs focused tests only. The retained `.tmp/wdog-mutants.json` holds exact commands, mutated source hashes and assertion failure tails. Old/unrelated mutants: not_run (targets unchanged).

### Hash-scope impact

**None of the configs/dev.yaml qualification evidence scopes contains either changed runtime file.** Static source lists checked: gemini-reference, FLUX HTTP, Qwen HTTP, served micro-batch, capacity-one, SDXL/FLUX service, Qwen base/service; SDXL/FLUX base scopes are their two smoke/adapter files, also unchanged. All 15 referenced evidence-path projections in the current dev profile were inspected read-only; none has a changed-file hash entry. `.tmp/wdog-evidence-scope.json` records each exact config path/report path and evidence hashes. This does not declare otherwise stale evidence current.

WP8 `implementation_closure` hashes every package source, so this patch invalidates any old WP8 implementation freeze. **Prepare a new run id and new frozen implementation; never overwrite/rebind wp8-final-c or its baseline.** No qualification report/profile was edited.

### Remaining limits / not_run

- Exact live telemetry snapshots/sub-branch: **unavailable**, never fabricated. CPU reconstruction and the stored support failure are distinguished above.
- SAM support-failure diagnosis/repair: **not_run**, separate task; fixing the monitor does not fix SAM.
- Opus independent review, integration, central acceptance docs and release: **not_run**, PM-owned.
- GPU/models, Linux live, cloud/network/listeners, performance and visual quality, installs, CI/full suite, commit/push: **not_run**, outside authorization. Canonical environment is read-only.
- Cleanup and retained reports: see the one-page report and check manifest. No owned server/worker/subprocess remains; only labelled doubles and completed Python tool/test processes ran.

### Handoff

**Current status:** REVIEWING; implementer checks READY in CPU/source scope, independent Opus review pending. Exact live snapshots and SAM failure remain separate limitations.

**What was already done:** Read-only evidence inspection, CPU class repair, own sibling sweep, ci properties, terminal/debit/calibration/continuation tests, six killed mutants, quality checks and configuration/hash audit. Patch is uncommitted on wdog-20261005 at base e5937a5.

**What the next agent must do:** Review the local monitor delta and cited reports; resolve the SAM support failure separately. At acceptance, integrate docs/status/context once and prepare a new WP8 run under separate GPU authorization, retaining sampled telemetry for exact future trigger diagnosis.

**What must not be repeated:** Do not retry vi-mug in wp8-final-c, alter existing runs/receipts/baselines, refund a dispatched reservation, claim observed editor compute from a debit, change lifecycle, access secrets, or replay unchanged tests/mutants broadly.

Quality commands use the four changed Python files as explicit arguments: `python -m ruff check --no-cache`, `python -m ruff format --check --no-cache`, `python -m flake8`, and `python -m mypy --explicit-package-bases --follow-imports=silent --cache-dir .tmp/wdog-scratch/mypy`. Full qualification-scope projections and source hashes are in the retained JSON reports.

Cleanup complete: 188,669,659 bytes reclaimed; 487 owned files/directories removed without link/junction traversal. Only .tmp/wdog-final.md, wdog-checks.json, wdog-mutants.json and wdog-evidence-scope.json remain. Empty test-temp container removed.

## Review (Opus 5.5, attempt 1)

Agent review under user delegation: independent single-pass first review (decisions 112, 120, 130). Host Claude Code, model `claude-opus-5-5`. Scope: uncommitted delta on `wdog-20261005` at base `e5937a5` (2 source files, 2 test files).

**Verdict: FAIL.** One blocking P2 finding (F1), one non-blocking P3 (F2). The root cause and the main fix are correct: the old `finalize` fired `telemetry_unavailable` on a support-stage terminal stop. The stored vi-mug receipt agrees with this (`cancel_requested=false`, `terminal_state=needs_review`, `candidate_seconds=2.984`, `telemetry_generation=null`), and the new phase tests fail on base code. The new pre-progress tolerance, however, can erase a generation the editor really ran, in the decision and in the evidence.

### Coverage

| Dimension | Checked how | Result |
|---|---|---|
| Root cause and truthful terminal reason | Read base and new `finalize`/`observe`, the caller at `wp8_live.py:1121-1152`, `_candidate_outcome` and `_execute_row`. Read the vi-mug `02-execute.json` receipt (read only). Ran the new tests against a base-source copy | Confirmed. With the fix, vi-mug-like stops keep `needs_review`/`sam_execution_failed`. Base fails 10 new phase tests |
| Lifecycle tolerance masking a stall, rollback or multi-slot progress | Traced every branch of `observe` lines 148-240. Phase and unit probes | Post-progress strictness holds. Pre-progress idle-skip plus rebase can hide an editor generation: **F1** |
| Deadline extension by reload | `_generation_seen_at` and `_loaded_seen_at` are write-once, and `_waiting` runs on rebase. Author properties under `explore` | No extension found. A reload after `loaded` counts against the first-step budget (strict, fail-closed) |
| Candidate history | `_final_history` is unchanged. Caller gate: own mutant R3 (killed) | Candidate states still require complete history |
| Debit truthfulness | `persist_debit` comes before `plan_review` and is unchanged. Probe rows keep `generation_calls=1` | Unchanged and conservative. Evidence truthfulness: F1 |
| Phase-stop contract | `R2_P7_WP8_PLAN.md:161` ("infrastructure failure ... stop the affected phase") against probe outcomes | Violated, depending on sampling: F1 |
| Editor and service lifecycle | Diff scope | Not touched |
| Configuration audit and literals | Diff literal scan. `progress_poll_interval_seconds` bound (`wp8_contracts.py:469`, `le=60`). `configs/` scope grep | No new setting or grace literal. Author rows are accurate. Not in any `configs/dev.yaml` scope |
| Tests and Hypothesis | Delta files, new tests against base, `explore` profile, 3 own mutants | Two own mutants survive: **F2** |
| Security, secrets, paths | Diff scope; no I/O changes | No issue |
| Docs | `docs/architecture.md:9`, module docstring | Acceptance-time items only (notes) |

### F1 - P2, reproduced. Class: pre-progress lifecycle tolerance discards an editor generation, so the no-generation shortcut and the evidence claim that no editor ran

- **Sites:**
  - `src/image_correction/wp8_live_runtime.py:156-159`: before progress, every idle worker is skipped unless `delta == 1 and completed`.
  - `:188-193`: the rebase clears `last` and `_watched`.
  - `:257`: the shortcut trusts only `_generation_seen_at is None`.
  - `:338-358`: `evidence()` reads `last`.
- **Steps:**
  - Reviewer probe (scratch, now deleted) using the author's `live`/`fork_row`/`receipts` doubles.
  - `env.sim.dispatch = [("candidate_running", None), ("failed", "editor_failed")]`.
  - Telemetry case (a): `[snap(idle(0,0)), snap(crashed)]`.
  - Telemetry case (b): `[snap(idle(0,0)), snap(starting gen 1), snap(crashed)]`.
  - `crashed` is the producer's post-stop shape: `idle`, generation 1, `steps 0`, `seconds_since_start 0.4`, `completed=False` (`editor_process.py:228-262`, `:975`).
  - Run `run_execute_phase` on the candidate and on a base-source copy.
- **Observed on the candidate:**
  - (a) Row `failed/editor_failed`, `triggered=false`, `telemetry_generation=null`, `generation_seconds=null`. The phase **continues**.
  - (b) Phase stops `watchdog_triggered`, but the evidence still says `telemetry_generation=null`, `generation_seconds=null`.
  - Unit form: `finalize(snap(crashed), 2.0, allow_no_generation=True)` returns `done`.
- **Base:** both (a) and (b) stop the phase with `telemetry_generation=1` and `generation_seconds=0.4`.
- **Expected:** a final or observed snapshot that shows a generation advance must not take the "no editor invocation" shortcut, and the evidence must keep the observed generation. That matches the author's own invariant ("Only a non-success terminal job with no observed generation").
- **Wrong outcome:**
  - The same editor failure stops the phase or does not, depending on poll timing.
  - When it does not, WatchdogEvidence falsely records that no editor generation was observed, and the plan's infrastructure-failure phase stop is skipped.
  - The window is configuration-reachable: `progress_poll_interval_seconds` may be up to 60 s, which is longer than SDXL model loading, so a load-time crash is easily unobserved.
- **Sibling sweep:**
  - Idle `delta==1` with `completed=False`: reproduced.
  - Idle `delta>=2` and idle counter reset (`delta<=0`): reasoned, same branch at :156.
  - New slot (`delta None`) idle with generation >= 1, including `completed=True`: reasoned, skipped at :156. A candidate state still fails closed through `allow_no_generation=False`; a terminal state takes the shortcut.
  - Observed pre-step generation, then rebase, then terminal: decision fails closed through `_generation_seen_at` (probe), but the evidence is nulled as in (b).
  - Empty or removed slots without a generation change: correctly `done`.
  - Candidate states: fail closed (author test; own mutant R3 killed).
- **Minimal fix:**
  - While not in progress, mark the row as having an unattributed generation whenever a skipped or rebased slot's generation differs from its pre-dispatch value. A new slot counts when its generation is >= 1.
  - Require that mark to be absent for `allow_no_generation`.
  - Keep the last observed non-idle or advanced worker for `evidence()` (or do not clear `last` on rebase), so a triggered row reports the generation it saw.
  - Add the two probe sequences as tracked tests. This does not conflict with `test_legitimate_lifecycle_sequences_never_trigger`, which ends in a full completed generation and never uses the shortcut.

### F2 - P3, reproduced. Class: tests do not pin the new pre-step and shortcut guards

- **Own mutants:**
  - R1 changes `:164` from `delta > 0` to `delta > 1`, so a pre-step generation jump of +2 is accepted. It **survived** the whole runtime file (75 passed) and the live watchdog subset (18 passed).
  - R2 removes `and self._generation_seen_at is None` at `:257`. It **survived** the same selections.
- **Gaps:**
  - The shortcut tests only cover rows that already made progress.
  - `observations()` never generates `completed=True` and never calls `finalize`.
  - The deleted allowlist property has no pre-progress replacement.
  - `test_each_stall_class_triggers_at_its_configured_deadline` varies only a scalar limit over fixed sequences, with no lifecycle noise before the stall.
- **Fix:**
  - Explicit tests: a pre-step `starting` at before+2 triggers; observed `starting`, then idle uncompleted, then `finalize(allow_no_generation=True)` triggers.
  - A generated finalize property: `done` through the shortcut implies that every observed slot generation equals its pre-dispatch value.

### Non-blocking notes

- A pre-progress worker switch is now accepted (slot A `starting`, then A idle uncompleted plus B `starting`). It is within the brief's "new slot id" tolerance and deadline-bounded, but with F1 it erases A from the evidence.
- At `:163-164`, `delta not in {None, 1}` makes the inner `delta is None` term dead code. A new non-idle slot with any generation is accepted before progress.
- A reload after `loaded` keeps the first `_loaded_seen_at`, so a legitimate reload can trigger `first_step_stall`. This is strict, not lenient.
- Docs at acceptance (decision 113):
  - The module docstring (`wp8_live_runtime.py:10-12`, "any structural telemetry anomaly") and `docs/architecture.md:9` should describe the pre-progress tolerance and the terminal no-generation shortcut.

### Reviewer checks

All runs used the canonical `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TMP/TEMP and Hypothesis storage under `.tmp/review-wdog/`, and one pytest worker. Import origin was asserted (worktree `src`; the copies asserted their own `src`).

| Check | Result | Class |
|---|---|---|
| Both delta files, `ci` profile | 128 passed | unit |
| New tests against a base-source copy | runtime: 11 failed / 26 passed (the passes are retained base tests). Live: 10 failed / 2 passed (the passes are the `missing_generation_history` controls) | unit |
| Watchdog properties, `explore` profile | 4 passed | unit |
| F1 probes, candidate and base | Reproduced as stated | mock_contract |
| R1 (`delta > 1`) | Survived: runtime file 75 passed, live subset 18 passed | mutant |
| R2 (drop `_generation_seen_at` guard) | Survived: same selections | mutant |
| R3 (caller gate allows `completed`) | Killed: `test_missing_generation_history_still_stops_candidate_state[completed]` | mutant |

### not_run

- Ruff, flake8 and mypy: no concrete suspicion.
- Author mutants M1-M6: not replayed; I sampled the report only.
- The full suite, GPU, live, network, CI and Linux.

### Scratch

The reviewer scratch was 57,697,522 bytes: `.tmp/review-wdog` 57,548,292 plus `.tmp/hypothesis` 149,230 plus an empty `.tmp/tests` container. All of it was deleted. No link or junction was present. The author's four retained reports are untouched.

## PM triage after review round 1 (2026-10-05)

- **Accepted, blocking:** F1 (P2). Before the first step, idle workers are skipped and the starting point resets, so a real editor generation can be discarded. The phase stop and the evidence then depend on poll timing. Fix the whole class: the idle-skip, generation-jump, counter-reset and new-slot forms must all mark the row when a slot's generation differs from its pre-dispatch value. The no-generation shortcut must refuse when that mark is set, and the evidence must keep the last observed worker. Add both probe sequences from the review as tracked tests.
- **Accepted, in the same attempt:** F2 (P3).
  - Add tests that kill both surviving mutants: the +2 generation jump before the first step at `:164`, and the removed `_generation_seen_at` guard at `:257`.
  - Add a Hypothesis property over the pre-first-step window that includes `completed=True` sequences and `finalize`.
- **Notes the PM also takes:**
  - Remove the dead `delta is None` branch.
  - Update the module docstring and `docs/architecture.md:9`, because this attempt targets acceptance.
- The re-review covers the delta only, and there is at most one more round (decision 130).

## Attempt 2

### Pre-edit brief

# Agent Task and Configuration Audit Template

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** R2 WP8 watchdog telemetry, Attempt 2
- **Responsible role:** Assigned implementer; PM owns independent re-review.
- **Task difficulty and assigned model:** Medium, Codex; tier 2, Attempt 2. No model/effort selector is available; actual identity is not inferred from the assignment.
- **Reasoning effort and reason:** Assignment requests high for state/history reasoning; runtime effort is not independently introspectable.
- **Preloaded skills:** config-audit and handoff-report are unavailable in the exposed catalog; template gates are completed here.
- **Objective:** Repair F1 as a class, pin F2 guards, and address all PM-triaged notes.
- **Current status:** IMPLEMENTING.
- **What was already done:** Read the review/PM triage, rules/indexes/lessons, watchdog/caller, producer/parser, tests and configuration.
- **Scope and affected files:** wp8_live_runtime.py, the two WP8 unit test files, docs/architecture.md, this task and small local reports. wp8_live.py remains the Attempt 1 caller delta.
- **Expected output:** Class repair, CPU/property/mutant evidence, documentation notes, audit and one-page handoff.
- **Acceptance criteria:** Changed/observed generations cannot use the shortcut or disappear from evidence; lifecycle deadlines and strict candidate/post-progress controls hold.
- **Constraints and security cautions:** Canonical read-only .venv; worktree/copied-source origins asserted; CPU delta tests, one worker, 3-10 focused mutants. No GPU/network/install/commit/push/secrets/runs writes.
- **What must not be repeated:** No broad suite or unchanged mutant replay; no evidence rebind, old-run retry, lifecycle change or inference claims from doubles.

### Configuration impact

No new operational setting or timing default. GenerationSettings.generation_timeout_seconds and step_slowdown_factor (wp8_contracts.py; configs/evaluation/wp8.example.yaml), ResourceSettings.progress_poll_interval_seconds, the validated RouteFacts dispatch_timeout_seconds + cleanup_timeout_seconds and frozen baseline timing remain unchanged. Only row-observation memory, terminal eligibility and evidence retention change; model/provider/path/device/resources/concurrency/inference/lifecycle and debit/phase stop are unchanged. Fixed pre-dispatch generation comparison and sticky observation guards are safety-bound invariants, not configurable deployment choices. All changed operational behavior gets an audit row with a failure/override test.

## Completion report

- **Work completed:** F1 class, F2 controls/properties, own sibling sweep and all PM-triaged notes.
- **Result and evidence:** READY for CPU/source delta re-review; seven mutants killed. Detailed results below.
- **Important changes and reasons:** Separate fixed dispatch identity, lifecycle comparison and retained evidence so poll timing cannot erase invocation observations.
- **Problems, risks and remaining work:** Independent re-review and live acceptance pending; old exact live snapshots unavailable and SAM failure unresolved.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| All changed behavior | No new setting; existing schemas | Row-by-row audit below | Existing profiles | Failure/override/property tests below | Classified below |

An unclassified runtime literal, ignored configured field, hidden material default or missing override/failure test is a release blocker.

## Handoff

- **Current status:** IMPLEMENTING.
- **What was already done:** Read the review/PM triage, rules/indexes/lessons, watchdog/caller, producer/parser, tests and configuration.
- **What the next agent must do:** Perform the one remaining independent delta review; PM integrates central records only at acceptance.
- **What must not be repeated:** No broad suite or unchanged mutant replay; no evidence rebind, old-run retry, lifecycle change or inference claims from doubles.

### Local implementation plan

1. Preserve immutable pre-dispatch generations alongside the lifecycle baseline; retain generation-change and worker evidence through idle, empty, removed/re-added and switched slots.
2. Keep decision history separate from evidence; gate the no-generation shortcut with both the sticky generation-change mark and the existing observed-start guard. Remove the dead delta branch.
3. Track both F1 phase probes, all sibling forms, +2 pre-step jump and same-counter observed-start shortcut controls. Add generated pre-first-step/finalize sequences including completed=True and lifecycle noise in deadline properties.
4. Update the requested module and architecture descriptions; run delta CPU tests, 3-10 focused copied-source mutants and changed-file quality checks with isolated local scratch.
5. Record sweep, audit, commands/results, scope impact and four labels; update the one-page report and delete owned scratch. Central PM acceptance records remain PM-owned under decision 113.

### Result and proof

**Status:** REVIEWING; implementer READY for independent CPU/source delta review, not release/live acceptance.

F1 came from rebasing the lifecycle comparison, skipping uncompleted idle workers and clearing decision history/evidence together. The fixed dispatch snapshot is never rebased. A sticky generation-change mark remembers every sampled counter difference from pre-dispatch, including idle advances/jumps/resets and nonzero new slots. Independent worker evidence survives rebasing. Decision/calibration history stays separate, so retained evidence cannot certify a candidate or freeze a baseline.

**Invariant:** lifecycle tolerance before progress cannot erase a generation difference, observed startup origin or worker evidence, or extend existing deadlines. Only a non-success terminal job with neither an observed startup nor any changed generation may omit complete history. New zero slots are the protocol's no-generation sentinel. Current complete generations still finalize normally; candidates and post-progress anomalies retain strict checks.

Both reviewer sequences are tracked in test_pre_step_editor_crash_stops_phase_and_retains_generation_evidence: (a) idle generation 0 then idle generation 1, incomplete, duration 0.4; (b) the same with an observed starting generation 1. Both stop the phase with watchdog_triggered/telemetry_unavailable, retain generation 1 / 0.4 seconds, keep one debit, leave the next row undebited and verify resource return. Calibrating/frozen baseline states and polling overrides 1/60 seconds all pass. Failed calibration remains unusable/calibration_interrupted; an imported frozen baseline stays immutable. These are labelled CPU doubles, not recovered live telemetry.

F2 adds explicit +2 startup and observed-start/idle/finalize controls, plus generated pre-first-step sequences with completed=True and actual finalize calls. Shortcut done implies every observed counter equals its fixed pre-dispatch value (fresh zero slot allowed) and no startup was observed. The deadline property now includes generated lifecycle noise before each stall class.

**R1 description discrepancy:** the review's literal delta >0 to delta >1 mutation is equivalent for integer counters under the old outer delta not in {None,1}: delta 1 cannot reach the inner condition, and +2 still triggers. No equivalent mutation is claimed killed. The guard now directly expresses delta >1, with the existing reset/pre-step/observed-worker continuity rules. M3 changes that direct bound to >2, actually admits +2, and is killed by the requested +2 regression. M4 exactly drops the review's observed-start guard and is killed by same-counter startup cases. The dead delta-is-None inner branch is removed.

### Own sibling sweep (Attempt 2)

| Class/site | Inspection and tracked evidence |
|---|---|
| Idle +1 advance / +2 jump, incomplete | Mark survives empty snapshots and return to original counter; terminal refuses. Both phase probes retain evidence. |
| Idle reset to zero / lower nonzero | Sticky mark prevents shortcut. Existing positive-generation evidence schema represents zero as null; duration and trigger remain, with no invented identity. |
| New idle slot generation 1 / 9, partial completed=True | Counts as changed; terminal refuses even after removal. A completion flag alone cannot certify history. |
| Removed/re-added slot, original counter restored | Cannot erase a prior difference. Unchanged prior completed history still permits a true no-editor terminal stop; fixed-dispatch control and M7 pin this distinction. |
| Observed starting at unchanged counter, then idle/empty | Observed-start guard independently refuses even with change mark false; M4 pins it. |
| Pre-step worker switch then unload | Bounded tolerance holds; latest evidence remains slot 7 / generation 2 / 0.2 seconds. Terminal shortcut refuses. |
| Known-slot +2 startup | Refuses before progress and retains observed generation; M3 pins rejection. New non-idle slots remain allowed before progress but mark terminal eligibility. |
| None/malformed telemetry, unavailable status | Parser/transport/caller inspected, unchanged fail-closed sites. Existing unavailable controls pass. No shortcut bypasses observation. |
| Multiple active workers, post-progress switches/rollbacks/changed totals/over-total steps | Existing watchdog and six sibling controls pass. Evidence memory never changes watched identity or final history. |
| Candidate final history / baseline mismatch | Candidate-state and six history-field controls pass; retained evidence is not calibration authority. |
| Reload and first/step/tail deadlines | Origins stay write-once, noisy five-class property and reload controls pass. Reload after loaded conservatively retains the original first-step bound. |
| Calibration interruption, debit, phase stop | Both probes cover frozen/calibrating outcomes, unchanged debit and no next-row debit. Real failures stop; genuine no-generation support stops still continue independently. |

### Files, notes and self-review

Attempt 2 changes wp8_live_runtime.py, both WP8 unit test files, docs/architecture.md, this task and small local reports. The Attempt 1 wp8_live.py caller is unchanged. Module/class and architecture descriptions now cover tolerance, terminal eligibility and evidence retention.

Self-review covered every triaged finding/note, all telemetry trigger siblings, state/candidate/calibration authority, deadlines/debit/stop, configuration/literals, platform neutrality, secrets/path boundaries, test realism, docs and cleanup. No dependency/external API/lifecycle change.

Prevention lesson for PM acceptance: a mutable lifecycle baseline cannot prove absence of invocation; separate decision history and retained evidence, and test finalization after lifecycle noise. Central plan/status/context/notes/lessons integration remains PM-owned under decision 113; this task contains the full continuation state.

### Configuration audit (Attempt 2)

No new setting, grace window, hidden material default, schema or service/backend choice. Model/family/format/provider/endpoints/paths, topology/dtype/RAM/VRAM, workers/concurrency/batch, geometry/inference/seed, retries/cache/temp/output and lifecycle are unchanged.

| Value/behavior | Configuration path/source | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|---|
| Fixed dispatch comparison | Internal invariant, existing telemetry generation | Immutable pre-dispatch snapshot | editor-step-telemetry-v1 | unchanged_pre_dispatch; idle generation siblings; M7 | safety-bound |
| Sticky changed-generation mark | Internal terminal guard, no deployment choice | Every difference persists | Existing terminal allowlist | six sibling forms; finalize property; M1/M6 | safety-bound |
| New-slot zero/nonzero and known-slot +1 | Counter protocol | Zero=no generation; active >=1; known-slot +2 refuses | Existing telemetry schema | fresh slots 1/9; +2 control; M2/M3 | protocol-bound |
| Observed-start shortcut exclusion | Existing generation-seen origin | Cannot clear on rebase, including same counter | Strict default False; terminal allowlist | observed-start controls; M4 | safety-bound |
| Retained identity/duration evidence | WatchdogEvidence, wp8_contracts.py | Strict row validation; positive identity or null for zero | Existing row schema | both phase probes; switch/idle evidence; M5 | protocol-bound |
| Long polling gaps | resources.progress_poll_interval_seconds, ResourceSettings | Finite strict float, 0 < value <=60 | configs/evaluation/wp8.example.yaml | phase probes override 1.0/60.0; watchdog elapsed equals poll | configurable |
| Generation/dispatch bounds | generation.generation_timeout_seconds; validated RouteFacts dispatch + cleanup | Existing finite positive bounds; generation <=900 | WP8 example and selected route profile | non_default_generation...600; noisy limits/reload controls | configurable |
| Frozen step slowdown | generation.step_slowdown_factor, GenerationSettings | Existing finite 1 < factor <=3 | WP8 example 3.0 | non_default_generation...2.0; noisy first/step/tail property | configurable |
| Baseline timing/total | Frozen StepBaseline identity | Complete validated immutable history | Existing calibration/import policy | frozen/calibrating probes; final-history controls | artifact-bound |
| Calibration policy | generation.step_baseline_policy | Existing closed enum; failure cannot freeze | WP8 example first_generation_calibrates | support stops and probes with/without imported baseline | configurable |
| Phases/actions/reasons/evidence keys; generation zero sentinel | Existing wire/row schema | No new fields or fallback | Existing protocol | strict evidence/candidate controls | protocol-bound |
| None/booleans; zero steps/neutral times | Absence and strictness invariants | No deployment window encoded | No new profile value | shortcut, reload/deadline properties | safety-bound |
| Fixture counters/slots/times/digests/ranges | Tests only | Tiny labelled bounded doubles | No runtime projection | ci properties and focused mutants | test-only |

All changed-path runtime literals are classified by these rows; none is retained as defect or an undocumented deployment default.

### Commands and results

Canonical interpreter: D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe, read-only. PYTHONPATH is the absolute worktree src; PYTHONNOUSERSITE=1 and PYTHONDONTWRITEBYTECODE=1. TMP/TEMP/Hypothesis storage are under .tmp/wdog-a2-scratch. Interpreter, canonical pip import and worktree package origin were asserted; each child independently asserts origin. One pytest worker. Python 3.12.10; pytest 9.1.1, Hypothesis 6.168.3, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1; no installs.

Common tests: python -m pytest -p no:cacheprovider --hypothesis-profile=ci --basetemp=<worktree>/.tmp/wdog-a2-scratch/<label> <delta files> -k '<selection>' -q. Exact executable/argument lists, hashes and failure tails are retained in .tmp/wdog-a2-checks.json.

| Check | Result |
|---|---|
| red: both files, new pre_step idle/start/jump/switch/finalize/crash tests against Attempt 1 | 25 expected failures, 128 deselected; proof of F1/coverage gaps |
| green: both files; watchdog or lifecycle_sequences or each_stall or support_failure or support_stop or fresh_slot or missing_generation or calibration or non_default_generation or pre_step or final_history_siblings or post_progress_sibling | 81 passed, 72 deselected |
| final-delta: both files; pre_step or unchanged_pre_dispatch or each_stall or legitimate_lifecycle | 26 passed, 8 failed, 124 deselected. Final guard/lifecycle/properties passed; new poll assertions confused the last sleep with the existing 300-second teardown cooldown |
| final-crash: live file; pre_step_editor_crash | 8 passed, 53 deselected after assertion changed to watchdog elapsed; no runtime workaround |
| Ruff check --no-cache, format --check --no-cache, Flake8 and strict mypy | PASS on all four changed Python files. One final added assertion needed formatting; formatted and reran that file's quality checks, all PASS |
| Diff whitespace / rule bytes | Final check after cleanup below; AGENTS/CLAUDE byte-identical |

Mypy uses --explicit-package-bases --follow-imports=silent --cache-dir .tmp/wdog-a2-scratch/mypy and MYPYPATH=<worktree>/src;<worktree>/tests/unit. All quality tools use explicit changed-file arguments. Rechecks followed new guard/test bytes; formatting-only changes did not trigger semantic test replays.

Intermediate operational notes: apply_patch could not create the ignored scratch helper, so PowerShell wrote it inside the same authorized scratch. PowerShell 5.1 lacks Get-Content -AsByteStream, so rule-byte comparison used .NET ReadAllBytes. Initial task-tail blank line and test-format issue were corrected. These are not success evidence.

### Targeted mutants

Each mutation uses copied source, -o pythonpath=<copy>/src, a copied-origin assertion, unique contained basetemp and one worker. Only focused runtime regressions run. Kills require assertion failures, not import/collection/setup failures.

| Mutant | Mutation/class | Focused selection | Result |
|---|---|---|---|
| M1 | Drop changed-generation shortcut guard | pre_step_idle_generation | KILLED |
| M2 | Ignore nonzero new slots | pre_step_idle_generation | KILLED |
| M3 | Direct jump bound >1 to >2, admits +2 | pre_step_generation_jump | KILLED |
| M4 | Drop generation-seen shortcut guard, review R2 | pre_step_observed_start | KILLED |
| M5 | Evidence uses resettable last | pre_step_idle_generation | KILLED |
| M6 | Overwrite sticky mark | pre_step_idle_generation | KILLED |
| M7 | Compare with lifecycle baseline, not fixed dispatch | unchanged_pre_dispatch | KILLED |

Seven of seven killed. Literal R1 replay: not_run, equivalent under the old guard as explained above; M3 kills the actual +2-admission behavior. Old unchanged mutants and scratch reviewer probes: not_run, unchanged/superseded by current focused class regressions. Exact replacements, hashes and assertion tails are in .tmp/wdog-a2-mutants.json.

### Hash scopes and limitations

No changed runtime file belongs to a qualification source scope referenced by current configs/dev.yaml. Its 15 evidence-path projections and nine named source lists were rechecked: Gemini reference, FLUX HTTP, Qwen base/service/HTTP, served micro-batch/capacity-one, SDXL/FLUX service concurrency. Direct SDXL/FLUX base hashes remain their unchanged smoke/adapter files. Exact configuration paths/source lists/current hashes are in .tmp/wdog-a2-scope.json; the historical Attempt 1 evidence report is hash-bound. This is source-scope verification, not live requalification.

WP8's package-wide implementation closure changes: a new run id and frozen implementation are required. Never rebind wp8-final-c or its receipts/baseline.

Independent re-review/acceptance, SAM repair, GPU/models/listeners, network/cloud, installs, Linux/live, CI/full suite, quality/performance and commit/push: not_run. Exact old live telemetry: unavailable. No project service/worker was started. Central acceptance records remain PM-owned. Branch wdog-20261005, HEAD e5937a5fd4867d6bf1eda3f1b566040fe8b8cf67; patch uncommitted.

### Final handoff

**Current status:** REVIEWING; F1 class, F2 and notes addressed; implementer CPU/source READY, independent review and release/live acceptance pending.

**What was already done:** Class repair, own sibling sweep, tracked probes/guard controls/generated finalize and deadline properties, seven killed mutants, requested documentation notes, audit, quality and source-scope checks. The runtime-only Attempt 2 delta is retained in .tmp/wdog-a2-runtime.diff.

**What the next agent must do:** Conduct the one remaining independent delta re-review; resolve SAM separately. At acceptance integrate central records once; a new GPU run requires separate authorization and retained telemetry samples.

**What must not be repeated:** No old-run retry/evidence rebind/refund, compute claim from debit, retained-evidence use as candidate/calibration authority, broad suite/unchanged mutant replay, lifecycle edit or secrets access.

Cleanup complete: 188,397,535 bytes reclaimed; 370 owned files/directories removed without link/junction traversal. All Attempt 2 scratch, copied source, tool caches, basetemps and TMP/TEMP/Hypothesis redirects are gone. Eight small reports remain: five Attempt 2 handoff/check/mutant/scope/delta files and three historical reports. No owned service/worker or active test/tool child remains. Automatic review rejected forced/recursive cleanup commands; checked item-by-item deletion without force or recursion succeeded.

## Re-review (Opus 5.5, attempt 2)

Agent review under user delegation. Delta-only re-review (decision 112 rule 5; the last round under decision 130). Host Claude Code, model `claude-opus-5-5`. Scope: the Attempt 2 delta in `wp8_live_runtime.py`, both WP8 test files and `docs/architecture.md`. `wp8_live.py` is unchanged since Attempt 1.

**Verdict: PASS.** F1 and F2 are fixed. The changed lines add one regression, R-1 below. It is P3 because the current producer cannot reach it, so it does not block. I recommend the one-line fix at integration.

### F1 (P2): fixed as a class

- The fixed dispatch snapshot (`_dispatch_before`) and the sticky `_generation_changed` mark are computed before any trigger or skip (`wp8_live_runtime.py:155-164`). The no-generation shortcut now requires no observed start and no changed generation (`:275-280`).
- Sibling forms are covered by tracked tests:
  - idle +1 advance, incomplete;
  - +2 jump;
  - reset to 0;
  - rollback while nonzero;
  - new slot (gen 1 and gen 9 with `completed=True`);
  - remove, re-add and return to the original counter;
  - observed start at the same counter.
  - Tests: `test_pre_step_idle_generation_changes_survive_rebase_and_terminal`, `test_pre_step_observed_start_cannot_use_terminal_shortcut`, `test_pre_step_worker_switch_keeps_last_observed_generation_after_unload`.
- The control `test_unchanged_pre_dispatch_generation_after_readd_can_finish_without_compute` keeps a real no-editor stop working.
- Both of my probe sequences are tracked in `test_pre_step_editor_crash_stops_phase_and_retains_generation_evidence`, at poll intervals of 1 s and 60 s, with and without a frozen baseline. Both stop the phase with `telemetry_generation=1` and `generation_seconds=0.4`, and debit only that row.
- Residual, not a finding: a slot that ran, crashed and then vanished from the worker list between two polls would still look like the tolerated empty-slot lifecycle. The producer cannot do this. `step_telemetry_snapshot` lists every registry slot, and `EditorProcessAdapter.unload` only stops the child; the adapter and its counter persist (`editor_service.py:466-481`, `editor_process.py:749`).

### F2 (P3): fixed

| Item | Check | Result |
|---|---|---|
| My R2 (drop `_generation_seen_at` guard) | Own mutant X1 | KILLED: 3 cases of `test_pre_step_observed_start_cannot_use_terminal_shortcut[...-1]` fail |
| The author's real +2 admission claim (`delta > 1` to `> 2`) | Own mutant X2 | KILLED: `test_pre_step_generation_jump_of_two_triggers_before_progress` fails. Claim verified |
| My R1 literal (`delta > 0` to `> 1` under the old guard) | Reasoned | **The author is right; this was my error.** Under the old outer `delta not in {None, 1}`, integer `delta > 0` and `delta > 1` select the same values, so R1 was an equivalent mutant |
| Pre-first-step property with `completed=True` and `finalize` | Read `pre_step_window` and `test_pre_step_finalize_shortcut_requires_no_observed_generation`; ran under `ci` and `explore` | Present. It asserts that shortcut `done` holds exactly when every observed slot stays idle at its dispatch counter |
| Noise before stalls in the deadline property | `test_each_stall_class_triggers_at_its_configured_deadline` | Lifecycle noise was added. Passes under `explore` |
| Dead `delta is None` term | `:179-189` | Removed; behaviour is equivalent |

### R-1 - P3, reproduced (changed lines). Class: evidence-worker selection depends on slot iteration order, so a candidate row can record another slot's idle state

- **Site:** `wp8_live_runtime.py:155-164` sets `_evidence_worker` to the last slot in iteration order that is changed, non-idle or watched. `evidence()` (`:360`) uses that worker even when a watched `last` exists.
- **Steps:**
  - Scratch probe, since deleted.
  - Pre-dispatch `{0: idle gen 0}`.
  - Then `{0: idle 0, 1: idle gen 3}`. The new slot has a nonzero counter, which the watchdog accepts as lifecycle.
  - Then `{0: denoising gen 1, steps 2, 1: idle 3}`.
  - Then `{0: finishing gen 1, 4/4, completed, 1: idle 3}`.
  - Run as a unit test and through `run_execute_phase`.
- **Observed:** the row is `candidate_pending_review` (the decision correctly uses `last`), but its WatchdogEvidence says `telemetry_generation=3`, `steps_completed=0`, `total_steps=null`, `first_step_seconds=null`, `generation_seconds=null`. With the changed slot numbered below the watched slot, the evidence is correct (gen 1, 4 steps).
- **Expected:** the evidence describes the watched generation, as in Attempt 1 and base.
- **Why P3:** the candidate's evidence is wrong, but only after a second slot's counter differs from dispatch during a successful row. The current producer cannot do that: services are fresh per row, so counters start at 0; counters persist per adapter; and there is no editor retry. Calibration is unaffected, because it uses `last`.
- **Sibling sweep:**
  - Changed idle slot sorted after the watched slot: reproduced, unit and phase.
  - Sorted before: correct, reproduced.
  - Counter-reset other slot: same branch, reasoned.
  - Post-progress trigger with another non-idle slot: evidence can name that slot, reasoned.
- **Minimal fix:** in `evidence()`, use `worker = self.last if self.last is not None else self._evidence_worker`. All Attempt 2 evidence assertions still hold, because they read the retained worker only after a rebase, when `last` is None. Track the probe sequence as a test.

### Non-blocking note

- Own mutant X3, which drops `or worker.phase != "idle"` from the evidence condition, **survived** the focused runtime tests (45 passed).
- Effect: an observed `starting` at an unchanged counter followed by an empty snapshot would lose `telemetry_generation`. The decision still triggers, through `_generation_seen_at`.
- This is the same-counter reset form, which the producer cannot reach. Add one evidence assertion to the empty-final case in `test_pre_step_observed_start_cannot_use_terminal_shortcut` (old generation 1).

### Docs and configuration

The module docstring, the class docstring and `docs/architecture.md:9` now describe the tolerance, the fixed dispatch comparison and the terminal eligibility rule; I checked these against the code. The configuration audit adds no setting. The polling override (1 s and 60 s) is tested. Retained literals are classified.

### Reviewer checks

All runs used the canonical `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TMP/TEMP and Hypothesis storage under `.tmp/review-wdog2/`, and one worker. Import origin was asserted, including the copied-source mutants.

| Check | Result | Class |
|---|---|---|
| Both delta files, `ci` profile | 158 passed | unit |
| Watchdog properties, `explore` profile (5 selected) | 5 passed | unit |
| R-1 probes, unit and phase | Reproduced as stated | mock_contract |
| X1 / X2 / X3 mutants | killed / killed / survived | mutant |

### not_run

- Ruff, flake8 and mypy: no suspicion.
- The author's M1-M7 replays: X1 and X2 independently cover M4 and M3.
- My Attempt 1 probes: superseded by tracked tests.
- The full suite, GPU, live runs and CI.

### Scratch

The scratch was 38,540,310 bytes in `.tmp/review-wdog2` plus an empty `.tmp/tests` container that my run created. All of it was deleted. No link or junction was present. The author's reports are untouched.

## PM acceptance (2026-10-05)

Accepted after the Opus 5.5 delta re-review (PASS). R-1 (P3: evidence worker depends on slot order when a second slot's counter changes during a successful row) and the X3 survivor are recorded as residuals: the current editor service starts fresh per row, keeps per-worker counters and never retries the editor, so neither is reachable. They are fixed when the watchdog next changes.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-ENHANCE-DEADLINE, attempt 1 (decision 250b)

Developer `sonnet-enhdeadline` (Claude Sonnet 5.5, effort high). Branch `r3-gen-enhdeadline-20261011`, base INT `57ea2356`. Changes are unstaged; the PM commits.
Status: READY FOR REVIEW. User question: why did the enhancement time out (find the root cause).

## PM decisions pending user review (from the brief)

- Q1 an overrun uses exactly the enhancement-off path (original prompt, code-owned roster, same `GeneratorPromptBudget` check, same reference sending). Its refusal or cap stays unchanged; no new drop rule.
- Q2 the deadline is static, derived from validated configuration at load; telemetry records measured values; nothing grows at run time.
- Q3 a queued enhancement is admitted before a queued generation on the heavy slot, no pre-emption. Reason (8 GB residency): the VLM and the generator cannot both be resident, so the enhancer must finish before that job's generation loads; the gate only stops a generation queued ahead from delaying it. Residency is unchanged.
- Q4 a job whose enhancement overran is capped (`enhancement_timeout` -> `completed_unverified`), never `completed`.

## Root cause (proven by inspection; CPU reproduction in the tests)

1. Two decoupled timers. The stage timer `generation_pipeline.deadlines.enhancement_seconds` (600) is the outer one; the enhancer's own `vlm.enhancement.timeout_seconds` (60) is the one that fired.
2. That 60 s window covers GPU-lease wait, cold model load and both VLM calls together, and it overrode `vision.startup_timeout_seconds` (`min(clock + startup, deadline)` in `QwenServerSupervisor.start`), so the 120/180 s load budget never applied.
3. `resource_residency: unload_when_idle` with `idle_grace_seconds: 0` makes every enhancement a cold start (load plus two calls well over 60 s).
4. Startup-deadline errors were classified `enhancer_failed`, not `timeout`; an enhancer-internal timeout added no cap (job could end `completed`); a stage overrun dropped the references.
5. The heavy slot was a FIFO `asyncio.Semaphore`, so a queued enhancement waited behind a generation of up to 3600 s.

Reproduction: `test_the_old_window_ran_out_during_the_cold_start_and_the_static_budget_does_not` (scaled 1:100: load 0.4 s + two 0.15 s calls; old window 0.6 s -> `timeout`; static 1.0 s window succeeds).

## Research evidence

| Source (version) | Raw / summary | Finding | Class |
| --- | --- | --- | --- |
| `prompt_enhancement.py` `PromptEnhancer._local` (worktree) | raw code | `work_deadline = loop.time() + settings.timeout_seconds`; lease+load+calls share it | code inspection |
| `qwen_service.py` `QwenServerSupervisor.start` (worktree) | raw code | readiness deadline `min(clock + startup, deadline)`; GPU wait uses the same `deadline` | code inspection |
| `generation_pipeline.py` `_stage` / `_execute` (worktree) | raw code | stage timer starts after the heavy slot; overrun set `send_references=False`; `_heavy` FIFO | code inspection |
| `configs/dev.yaml` | raw | `resource_residency: unload_when_idle`, `idle_grace_seconds: 0`, startup 180, timeout 60 | code inspection |
| Python 3.12 `asyncio.Semaphore` / `Future` semantics | summary | FIFO waiters; cancel-after-grant must hand the slot on | documented behaviour, covered by tests |
| `tasks/R3_GEN_ENHANCE_DEADLINE_PREMORTEM_GEMINI.md` | summary | attack catalogue A1-A13 (cites another tree's line numbers; real lines used) | agent finding |
| Field timing of the 8 GB host | not available | no measured load seconds are claimed; telemetry now records them | `not_run` |

## Changes

- Config: `vlm.enhancement.deadline_margin_seconds` (optional, `exclude_if` None so profile digests stay unchanged while absent); `RuntimeSettings.validate_generation_enhancement_budget`; `SelectionModel.explicit` demands only required fields. Profiles: dev, linux-h200, 8gb example, two qwen-image examples (`timeout_seconds` 300, margin 30; linux-h200 and the qwen-image examples `deadlines.enhancement_seconds` 360).
- Telemetry: `STARTUP_TIMING` sink filled by the supervisor (`gpu_lease_wait_seconds`, `vlm_load_seconds`, outcome, whether the work deadline bounded it); `lineage["timing"]` from `PromptEnhancer._local` (adds `local_total_seconds`, `lease_acquire_seconds`, per-call seconds, which timer fired, configured values). Durations pass `_finite_seconds` (NaN, infinity, negative -> null).
- Classification: a startup or lease deadline is `timeout`; an enhancer `timeout` / `refused_deadline_exceeded` adds cap `enhancement_timeout`.
- Overrun: `GenerationStages.fallback_prompt` (enhancement-off path, merged timing); the pipeline runs it as a non-heavy stage `enhancement_fallback`; its refusal stands; its own overrun fails closed as `enhancement_fallback_timeout`.
- Scheduling: `_PriorityGate` replaces the heavy semaphore (priority, then arrival; no pre-emption; cancel-safe).
- Delta tests: new `tests/unit/test_r3_gen_enhance_deadline.py` (56); updated doubles, attempt2 overrun test, gemini double, two pinned digests in `test_auto_reference_off_golden.py`.

## Configuration audit

| Value | Configuration path | Validation | Example / profile | Override / failure test | Literal class |
| --- | --- | --- | --- | --- | --- |
| Margin | `vlm.enhancement.deadline_margin_seconds` | `StrictFloat`, `0 < x <= 600`; required when the generation enhancement uses the VLM; excluded from the dump while absent | all five profiles: 30.0 | `test_a_non_default_margin_and_budget_are_accepted_and_enter_the_dump`, `test_a_missing_margin_is_refused_when_the_vlm_enhances`, `test_an_invalid_margin_is_refused`, `test_an_off_profile_needs_no_margin_and_its_dump_omits_the_key` | configurable |
| Enhancer window | `vlm.enhancement.timeout_seconds` | `>= startup (managed_local) + (calls + verification) * call_timeout + margin`; `+ cleanup (+ Claude window) <= stage seconds` | all five profiles: 300 | `test_a_window_shorter_than_startup_calls_and_margin_is_refused`, `test_a_smaller_startup_timeout_lowers_the_required_window` | configurable |
| Stage deadline | `generation_pipeline.deadlines.enhancement_seconds` | must hold window + `requirement_planner.cleanup_timeout_seconds` (+ Claude window) | dev, 8gb: 600; linux-h200 and two qwen-image examples: 360 (was 300) | `test_the_window_plus_cleanup_must_fit_the_stage_deadline`, `test_an_enabled_claude_enhancement_window_must_fit_too` | configurable |
| Priority table | `_ENHANCEMENT_PRIORITY` 0, `_DEFAULT_PRIORITY` 1, `_HEAVY_PRIORITY` | code constants (an ordering, not a deployment choice; changes no capacity) | n/a | `test_the_priority_table_ranks_only_the_enhancement_ahead`, gate tests | protocol-bound |
| Shared startup budget | `vision.startup_timeout_seconds` (existing) | GPU-lease wait and model load share one `startup_limit` | dev: 180 | `test_the_gpu_wait_and_the_load_share_one_startup_budget` | configurable (existing key) |
| Timing record keys | `lineage["timing"]`, `STARTUP_TIMING` | `_finite_seconds` | n/a | `test_property_telemetry_never_carries_nan_infinity_or_a_negative` | protocol-bound |
| Reason / outcome names | `ENHANCEMENT_OVERRUN_REASONS`, `_STARTUP_DEADLINE_OUTCOMES`, cap name `enhancement_timeout` | frozen sets of existing wire names | n/a | startup / runtime tests | protocol-bound |
| Test timings (0.05 s ... 1.0 s) | tests only | n/a | n/a | n/a | test-only |

Profile digests changed (old -> new in `test_auto_reference_off_golden.py`): dev `28956ca6...2220`, linux-h200 `01738865...cd6`; 8gb `50936d2a...7773`, qwen-image-2-1 `45e0728a...b3b`, external-sglang `95a16fdd...b8f` are not in the pinned set. No defect-class literal remains.

## Pre-mortem coverage (A1-A13)

| Row | Class | Pinned by |
| --- | --- | --- |
| A1 GPU lease starvation | concurrency | `test_the_enhancer_stage_never_waits_behind_a_queued_generation_stage`, `test_a_queued_enhancement_is_admitted_before_a_queued_generation`, `test_a_startup_deadline_is_a_timeout_with_the_timer_that_fired[gpu_lease_timeout]`; references kept: `test_an_enhancer_that_ran_out_of_time_caps_the_job_and_keeps_the_references` |
| A2 reload thrashing / priority | concurrency | priority gate tests, `test_property_admission_is_by_priority_then_arrival`, `test_capacity_is_never_exceeded`. Reload count itself is residency policy (`unload_when_idle`), unchanged: not pinned |
| A3 cancellation during cold load | lifecycle | `test_an_attempt_cancelled_from_outside_still_fills_the_timing_sink`, `test_a_cancelled_waiter_neither_leaks_nor_steals_a_slot`, `test_a_waiter_cancelled_after_the_grant_hands_the_slot_on` |
| A4 monotonic clock skew | platform | all durations use `time.monotonic` / loop time; `_finite_seconds` drops a negative: `test_the_timing_record_of_a_failed_clock_read_is_null_not_nan` |
| A5 zero / negative remaining deadline | boundary | `test_a_caller_deadline_is_flagged_when_it_bounds_the_startup`, `test_a_call_that_runs_out_of_window_records_which_timer_and_the_call_seconds`; the existing remaining-time guard in `PromptEnhancer` is covered by `test_prompt_enhancement_modes` |
| A6 reference preservation on overrun | binding | `test_the_fallback_prompt_is_the_enhancement_off_path_with_the_cap_and_timing`, `test_an_enhancement_overrun_generates_from_the_original_prompt_and_keeps_references` (attempt2) |
| A7 reference dropping on budget refusal | binding | `test_a_roster_over_budget_keeps_its_own_refusal_and_adds_the_cap`, `test_a_stage_overrun_fallback_refusal_fails_with_its_own_code` |
| A8 telemetry NaN / negative | validation | `test_property_telemetry_never_carries_nan_infinity_or_a_negative` |
| A9 missing / invalid config | validation | margin and budget refusal tests, `test_committed_profiles_declare_the_static_budget_and_it_fits` |
| A10 Unicode prompt | Unicode | `test_a_vietnamese_prompt_survives_the_overrun_unchanged` (parsing itself: existing enhancement tests) |
| A11 VLM subprocess crash | failure path | `test_a_server_defect_stays_a_failure_not_a_timeout` |
| A12 corrupt JSON | failure path | not re-pinned: unchanged parser path, covered by `test_prompt_enhancement_modes` / `test_generation_enhancement`; `test_json_depth` passes |
| A13 oversized rewrite | failure path | not re-pinned: unchanged candidate checks, covered by `test_generation_enhancement`; the fallback re-runs the same `GeneratorPromptBudget` |

## Checks

| Check | Result |
| --- | --- |
| Delta tests (new file, `test_generation_pipeline*` incl. attempt2/3, config, failures, gemini, properties, runtime, wiring; `test_generation_enhancement`, `test_prompt_enhancement_modes`, `test_qwen_service`, `test_r3_gen_8gb_profile`, `test_auto_reference_off_golden`, `test_wp12_service_profiles`, `test_wp12_vlm`, `test_json_depth`, `test_b3_cluster_smoke`), `-n 2` | 1320 passed, 2 skipped (POSIX symlink, native linux ownership; platform) |
| `ruff format --check` on the 11 changed `.py` files | `11 files already formatted` |
| `ruff check` on the same files | `All checks passed!` |
| `mypy` (project config is `src/image_correction`; run on the six changed modules) | `Success: no issues found in 6 source files`. Tests are outside the project mypy scope (pre-existing test errors, unchanged) |
| Targeted mutants (copied tree, focused tests) | 10 of 10 killed: boundary `<`, cleanup term dropped, enhancement priority = default, gate hand-on removed, startup budget restarted after lease, fallback drops references, overrun cap off, negative telemetry published, startup deadline not a timeout, fallback cap dropped |

## not_run

- Any GPU, model load, network or paid call; no 8 GB end-to-end measurement of load seconds (telemetry now records them).
- Full suite (Ubuntu CI is canonical); Windows/Linux CI.
- Hypothesis `explore` profile (default `ci` profile ran).
- Re-run of mutants beyond the ten; docs/README/`implementation-notes.md` updates are left to the accepted attempt or the PM (decision 113).

## Handoff

- Current status: implemented, delta tests green, ruff clean, 10 mutants killed; temp trees removed.
- What was already done: root cause, static budget validator and profiles, telemetry, classification and cap, references-kept fallback path, priority gate, new tests and updated doubles and digests.
- What the next agent must do: review (two reviewers: lifecycle and evidence binding); at integration update README/docs/`implementation-notes.md`/`LESSONS_LEARNED.md` once; run the 8 GB host to record real `vlm_load_seconds` and confirm 300 s is sufficient or raise it through configuration.
- What must not be repeated: do not make the deadline grow at run time; do not drop references on overrun; do not add a second drop rule; do not widen evidence scopes (`test_evidence_hash_scopes.py` is unchanged); do not re-run the full suite in a worktree.

# Attempt 2 (fixes from the two A1 reviews, PM-deduplicated)

## Rulings applied

| Item | Fix | Where |
| --- | --- | --- |
| F1 (P2) startup and lease deadlines counted as local model failures (paid Claude call) | New infrastructure reasons `enhancer_startup_timeout` (GPU lease, readiness, lease pre-check, outer deadline before the lease was entered) and `enhancer_shutdown_timeout` (client cleanup past its reserve, outer deadline after the calls). Both are in `ENHANCEMENT_OVERRUN_REASONS` (job capped, original-prompt fallback, references kept) and NOT in `_LOCAL_MODEL_FAILURE_REASONS` (no escalation, no failure-window count). A work-deadline `timeout` keeps its reason even if the teardown also overruns | `prompt_enhancement.py` `_local` |
| R1 correction startup window shrank | `SHARED_STARTUP_BUDGET` ContextVar (default False) is set only by the enhancer `_local`. Default path = original lease deadline plus a fresh post-spawn readiness window, same clock-read sequence. `validate_generation_enhancement_budget` is unchanged (it assumes the shared budget, which only the enhancer uses) | `qwen_service.py` `start` |
| F2 | Same-tick cancel-then-release gate test | tests |
| F3 | Fallback comment now names the second `enhancement_seconds` stage timer and `enhancement_fallback_timeout` | `generation_pipeline.py` |
| F4 | Fallback lineage records the configured mode and `path: "enhancement_off_fallback"` | `generation_pipeline_runtime.py` `fallback_prompt` |
| F5 | `timer_fired` is `lease_deadline` (lease pre-check, never entered) or `cleanup_deadline` (calls done, teardown past reserve) | `_local` |
| F6 | Each committed profile is flipped to `vlm` in-test and validated; a one-second-short window and stage deadline are refused | tests |

## Sibling sweep: reasons the enhancement path can return

Escalation and window counting use `_LOCAL_MODEL_FAILURE_REASONS` only (`prompt_enhancement.py` `enhance`). Pinned by `test_only_a_model_failure_is_recorded_and_escalated` (one row per line below).

| Reason (timer) | Class | Capped | Counted / escalates |
| --- | --- | --- | --- |
| `timeout` (`work_deadline`) | model | yes | yes (unchanged) |
| `refused_deadline_exceeded` (`call_deadline`) | model: the call bound | yes | yes (unchanged) |
| `enhancer_startup_timeout` (`gpu_lease_timeout`, `readiness_deadline_exceeded`, `lease_deadline`, `shutdown_deadline` before entry) | infrastructure | yes | no |
| `enhancer_shutdown_timeout` (`cleanup_deadline`, `shutdown_deadline` after entry) | infrastructure | yes | no |
| `enhancer_failed` (child exit, `gpu_lease_conflict`, other) | not in the allowlist | no | no |
| `refused_overloaded` (backpressure) | not in the allowlist | no | no |
| cancellation (stage timer, job cancel) | re-raised, never returned | n/a | no (`test_a_cancelled_attempt_is_never_recorded_as_a_model_failure`) |

The planner and verification paths were not edited; their supervisor use keeps the original semantics (R1), and their `record_local` sites (`requirement_planner.py` 648/682/695, `generation_acceptance.py` 1362-1388, `visual_composition.py` 559, the Claude wrappers) never read an enhancer reason. The only consumer of the enhancer reason outside the enhancer is the cap at `generation_pipeline_runtime.py` (`ENHANCEMENT_OVERRUN_REASONS`).

## Configuration audit (attempt 2)

No setting added or changed; profiles and pinned digests unchanged (no digest recompute needed). Retained literals in the changed path:

| Literal | Class |
| --- | --- |
| `enhancer_startup_timeout`, `enhancer_shutdown_timeout`, `enhancement_off_fallback`, the new `timer_fired` labels | protocol-bound (lineage and telemetry vocabulary) |
| `SHARED_STARTUP_BUDGET` default `False` | protocol-bound internal flag (not a deployment choice; the enhancer is the only setter) |
| Test-only literals (0.4 s windows, scripted clocks) | test-only |

Existing rows from attempt 1 (`vlm.enhancement.timeout_seconds`, `deadline_margin_seconds`, stage deadline) keep their override and refusal tests; F6 adds the per-profile ones.

## Checks

| Check | Result |
| --- | --- |
| New file | 89 passed |
| Delta suite: new file, `test_auto_reference_off_golden`, `test_b3_cluster_smoke`, `test_claude_escalation`, `test_evidence_hash_scopes` (unchanged), `test_generation_enhancement`, all `test_generation_pipeline*`, `test_gpu_lease`, `test_json_depth`, `test_prompt_enhancement_modes`, `test_qwen_service`, `test_r3_gen_8gb_profile`, `test_requirement_planner`, `test_wp12_service_boundary`, `test_wp12_service_profiles`, `test_wp12_vlm`; `-n 2` | 1673 passed, 3 skipped (platform), 1 teardown error (run before the last added test). The error is `test_gpu_lease.py::test_sam_service_keeps_the_lease_when_unload_fails` (WinError 32 in fixture cleanup, test body passes). The same error occurs on a pristine `767efdef` tree, so it predates this task (untouched files) |
| `ruff format --check` on the 11 changed `.py` files | `11 files already formatted` |
| `ruff check` on the same files | `All checks passed!` |
| `mypy` (project config) | `Success: no issues found in 252 source files` |
| Mutants (copied allowlist tree, new file only) | 9 of 9 killed: gate skip-guard removed (the Opus m2 survivor; killed by the F2 test), startup reason added to the model-failure set, `SHARED_STARTUP_BUDGET` default True, shared budget ignored in readiness, startup reason not capped, work-deadline outcome overwritten by the shutdown reason (first survived, killed after adding `test_a_work_deadline_timeout_keeps_its_reason_when_the_teardown_hangs_too`), cleanup branch dead, fallback mode not recorded, lease pre-check branch dead |

## Residuals (record only)

- R2: with correction `after_generation`, a capped generation can still end `completed` when the bound correction fully passes. This is consistent with decision 253.
- R3: `_PriorityGate` orders only this process's heavy stages; it does not order the cross-process host GPU lease.
- R4: the root cause is shown by code reading and CPU doubles; the 8 GB end-to-end run will measure real GPU-wait and load seconds.
- The planner and verification startup deadlines keep their pre-task classification (out of scope, R1).

## not_run

- GPU, model, network, paid calls; the 8 GB measurement; full suite and CI (Ubuntu CI is canonical); Hypothesis `explore` profile; docs, README, `implementation-notes.md` and `LESSONS_LEARNED.md` updates (accepted attempt or PM, decision 113).

## Handoff (attempt 2)

- Current status: F1, R1, F2-F6 fixed, R2-R4 recorded; changes left unstaged for the PM to commit.
- What was already done: see the rulings table; tests in `tests/unit/test_r3_gen_enhance_deadline.py`.
- What the next agent must do: re-review only the delta (the `_local` branches, the supervisor flag, the fallback lineage); update docs and notes once at acceptance.
- What must not be repeated: do not add the infrastructure reasons to `_LOCAL_MODEL_FAILURE_REASONS`; do not let a non-enhancer caller set `SHARED_STARTUP_BUDGET`; do not widen evidence scopes.

# Attempt 3 (two P3 items from the Opus a2 re-review)

- N1: `test_the_enhancer_shares_the_startup_budget_only_while_it_runs` (success, failure, timeout, cancel). The flag read through `to_thread` inside the enhancer's start is `True`; after every exit it is `False`.
- N2: in `_local`, a work-deadline outcome is no longer relabelled by a later cleanup error (`elif timer == "work_deadline": pass` before the failure-reason branch). Test: `test_a_work_deadline_timeout_keeps_its_label_when_the_cleanup_overruns_its_reserve` (reason `timeout`, timer `work_deadline`, still counted and escalated).
- Checks: deadline file 94 passed. `ruff format --check`: `2 files already formatted`; `ruff check`: `All checks passed!`.
- Mutants (copied allowlist tree, deadline file): m3 reset removed KILLED (4 failed), m4 flag never set KILLED (4 failed), N2 guard removed KILLED (1 failed).
- not_run: other test files, mypy, full suite (nothing outside `_local` changed).
- Handoff: changes unstaged; nothing else touched; do not weaken the guard or the flag reset.

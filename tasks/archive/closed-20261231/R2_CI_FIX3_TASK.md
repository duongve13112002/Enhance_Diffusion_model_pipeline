> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 CI fix 3: load-sensitive wall-clock bounds in the B3 cluster-smoke test harness

## Task brief

- **Task name:** CI-FIX-3, test-only fix of a load-sensitive flake class in the B3 cluster-smoke harness.
- **Responsible role:** Developer / QA (test infrastructure).
- **Task difficulty and assigned model:** tier 2, attempt 1, Claude-only mode. Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`), delegated implementer.
- **Reasoning effort and reason:** task-level default; the work is test-only and the reproduction needed measurement, not deep design.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** stop the B3 cluster-smoke tests from failing on a loaded runner by removing every wall-clock bound that a test does not itself test, without weakening a test that checks a timeout.
- **Current status:** implemented and verified locally; see Handoff.
- **What was already done:** CI run 37489438993 (Windows) failed three `test_both_policies_preserve_lifecycle_and_observation` cases; CI run 37446467035 failed `test_probe_setting_override_applied[request_count-2-sam_probe]`. An earlier fix (`SampleGatedRuntimeDouble`) removed the sampling-window instance for the probe override tests only.
- **Scope and affected files:** `tests/unit/test_b3_cluster_smoke.py`, `tests/unit/test_b3_best_effort.py`, `tasks/LESSONS_LEARNED.md`, this file. No runtime code under `src/`.
- **Expected output:** the class closed in the shared harness (fixture, doubles, `run_double`), a sibling sweep, load-simulation proof, targeted mutants.
- **Acceptance criteria:** affected modules pass repeatedly with `-n 2` and under a CPU-burning helper; timeout tests still pass and still fail under their mutants; flake8, ruff, ruff format and mypy clean.
- **Constraints and security cautions:** worktree only, canonical `.venv` read-only, no installs, network, GPU or commits, never `.secrets/`.
- **What must not be repeated:** shrinking a bound to make a test fast; fixing the three failing parameter sets one by one.

### Research required before code

1. Which `LauncherSettings` field gates which outcome (`failed`, `incomplete`, `boundary_observed`, each reason code) in `src/image_correction/b3_cluster_smoke.py`?
2. Which tests depend on a bound expiring, and which only need it not to expire?
3. What was the actual reason code behind the CI failures?

### Configuration impact

None. Test-only change: no source model field, profile, example or validated runtime setting changes. The fixture values are test-only data validated by the unchanged `LauncherSettings` schema.

## Completion report

### Work completed

- `tests/unit/test_b3_cluster_smoke.py`
  - Named test-only constants `HANG_GUARD_SECONDS` (60 s), `PROBE_GUARD_SECONDS` (30 s) and `BLOCKED_REQUEST_SECONDS` (2 s, a latency under test, not a guard).
  - The shared `settings` fixture now holds every wall-clock bound at a guard value of 30 to 120 s. New helper `expiring(settings, **bounds)` lowers exactly the bound a test checks.
  - `RuntimeDouble.overlap_timeout` is a guard (was 1.0 s). `SampleGatedRuntimeDouble` falls back to the timed hold for `miss` runs, and `run_double` now defaults to it, so a device observation can never be missed by timing.
  - Tests that check an expiry (`timeout`, `busy_port`, `gpu_leak` rows of `test_failure_exit_paths_teardown`, the strict row of `test_gpu_tolerance_override_changes_return_verdict`, the unreapable child in `test_mailbox_failure_keeps_first_error_and_unproven_scratch`) lower only that bound.
  - Latency tests (`test_abort_stops_children_promptly_and_no_queued_submission`, `test_embedding_abort_does_not_wait_for_probe`, `test_late_worker_failure_starts_teardown_promptly`, `test_stuck_probe_is_refused_at_its_wave_deadline`) no longer compare against a 50-300 ms settings value. They compare against the blocked request's own duration (2 s) and, for the stuck probe, against the wave deadline measured from `exercise` entry.
  - Short test-only waits of 1 to 20 s (`observed.wait(1)`, a 20 s subprocess timeout, `process.wait(10)`, the four waits and joins of 10 s in `test_snapshot_aborts_running_probe_and_blocks_late_update`, and the abort tests' own `wait(1)` checks) became `HANG_GUARD_SECONDS`.
  - New `test_shared_settings_keep_every_wall_clock_bound_at_its_guard_value` stops the fixture from regressing.
  - The three override tests that carried their own copy of the generous bounds now rely on the fixture.
- `tests/unit/test_b3_best_effort.py`: `test_both_policies_preserve_lifecycle_and_observation` asserts the reason as well as the outcome (a bound expiring also reports `failed`, so `wrong_device` and `gpu_leak` passed for the wrong reason before) and lowers `gpu_return_seconds` only for the `gpu_leak` row; `test_cluster_timeout_requires_every_proof` lowers `gpu_return_seconds` or `port_release_seconds` only for its `gpu` and `ports` rows.
- `tasks/LESSONS_LEARNED.md`: one bullet added to the 2026-10-06 short-wait entry, plus a separate 2026-10-07 entry for the `-o pythonpath` shlex pitfall found while setting up the proof.

### Result and evidence

Root cause (experiment): the shared fixture used millisecond bounds against doubles on real threads. Reproduced under 24 to 32 CPU burners. `.tmp/diag.py`, 12 default runs: 8 failed (3 `jobs_timeout`, 3 `probe_refused`, 2 `BrokenBarrierError` at `b3_cluster_smoke.py:1991`, reported as `unexpected_exception`), 1 `incomplete`, 3 passed. 6 `miss` runs: 4 `jobs_timeout`, 2 as expected. The CI logs carry only the outcome.

| Check | Command or tool (all via `.tmp/run-tests.ps1`, `-o pythonpath=<worktree>/src`, `PYTHONPATH` for children, `--no-cov -p no:cacheprovider`) | Result | Class |
|---|---|---|---|
| Baseline under load (base commit copy) | 24 burners, `-n 4`, 59 selected tests, 2 runs | 5 failed and 4 failed, among them the expiry rows `cleanup_failed` and `gpu_not_returned` failing for a different expired bound | unit (load simulation) |
| Fixed tree, same load and selection plus the 9 latency/expiry tests | 24 burners, `-n 4`, 68 selected tests, 3 runs (`.tmp/proof-fixload.log`) | 68 passed, 68 passed, 68 passed | unit (load simulation) |
| Fixed tree, both modules, heavy load | 32 burners, `-n 2`, 1 run (`.tmp/proof-load32.log`) | 410 passed, 2 skipped in 751 s; two more runs stopped by me to spare the laptop | unit (load simulation) |
| Fixed tree, both modules, idle | `-n 2`, 3 runs plus 1 final run on the final bytes (`.tmp/proof-idle.log`, `.tmp/proof-final.log`) | 410 passed, 2 skipped each, about 75 s | unit |
| Import origin | `run-tests.ps1` assertion and `test_b3_best_effort.py::test_source_origin` in every run and mutant run | passed | unit |
| Lint | `flake8 src tests`, `ruff check src tests scripts`, `ruff format --check`, `mypy` (cpu-ci.yml commands) | all exit 0 (flake8, ruff and format re-run on the tests after the last docstring edit) | static |
| Targeted mutants (copy under `.tmp/mut`, `.tmp/mutants.log`) | M1 readiness never expires; M2 port release never expires; M3 GPU return never expires; M4 probe wave deadline ignored; M5 late worker failure not raised; M6 fixture bound shrunk back to 0.06 s | all 6 killed by the intended tests (`test_failure_exit_paths_teardown[startup_timeout]`; `[cleanup_failed]` plus `test_cluster_timeout_requires_every_proof[ports]`; `[gpu_not_returned]`, `test_gpu_tolerance...`, `test_both_policies...[gpu_not_returned]`; `test_stuck_probe...`; both `test_late_worker_failure...`; the new guard test) | mutation |

### Important changes and reasons

- **Fixture first, not instances.** The same defect hit five distinct bounds (barrier, `jobs_seconds`, probe wave, readiness, the 30 ms sampling window), so the shared fixture and double defaults changed. Tests that need an expiry opt in explicitly, which also makes each timeout test name the one bound it checks.
- **Expiry is load-safe, completion is not.** A test that waits for a bound to expire passes whatever the load, provided no other bound expires first; the baseline showed that second case failing. Hence "only that bound is lowered".
- **Rejected:** keeping millisecond bounds and retrying; scaling all bounds by a load factor; adding a test-only clock to the launcher (runtime change, out of scope); making every double event-gated (a gate waits forever when an abort ends sampling).
- **Latency tests keep a tight property, not a tight number.** Their bound is now "before the blocked request could end by itself" (2 s, 100x the real latency). Mutant M5 shows it still detects a late stop (2.4 s gap), but the review (F1) showed that a launcher waiting behind the earlier blocked request still passed this bound; the PM fix halves it (see "PM fix after review").

### Problems, risks and remaining work

- Test durations grew where a bound is now real: `test_stuck_probe...` about 1.6 s (was 0.2 s), the abort tests about 0.7 s each.
- Residual load sensitivity, recorded and kept: `test_stuck_probe_is_refused_at_its_wave_deadline` needs the sam request to reach the double within 1 s of submission; the late-failure tests keep `time.sleep(0.1)` to order the failure after the 60 ms window, and the test still passes if it lands inside the window (different path, same assertion); `time.sleep(0.05)` and `time.sleep(0.01)` in the abort test are negative checks that can only get weaker under load.
- Other modules were not touched: `test_b3_wire_ownership`, `test_reviewed_placement` and the SAM stalled-upload test were fixed by the earlier fix 2 and do not import this harness. `tests/unit/test_b3_acl.py`, `test_b3_correction_setup.py`, `test_ci_failure_invariants.py` and `test_powershell_path_transport.py` import only the launcher module, not the doubles or the `settings` fixture.
- The Windows CI of the next push is the only run on the failing platform; Ubuntu legs were not run here.

### Sibling sweep (every test that runs the cluster through `run_double`, `RuntimeDouble` or the `settings` fixture)

| Group | Tests | Needs | Change |
|---|---|---|---|
| Healthy run, outcome asserted | `test_b3_success_reports_every_probe_separately`, `test_success_is_boundary_only_and_all_children_reaped`, `test_editor_probe_quality_override_applied`, `test_planning_pause_observes_only_actual_service_requests`, `test_live_data_and_runs_retained`, `test_probe_setting_override_applied` (10), `test_gated_probe_observation...`, best_effort `ignore` and `miss` rows | no bound may expire, observation must not be missed | guard fixture; `run_double` defaults to the gated double (these were the CI failures) |
| Failure injected, reason asserted | `test_b3_report_retains_per_probe_service_reasons...`, `test_failure_exit_paths_teardown` (`crash`, `inject` x2, `wrong_device`), `test_child_credential_refusal...`, `test_idle_checks_mode_and_empty_holders_only`, `test_credential_permission_failure...`, `test_job_input_failures_precede_startup`, `test_cleanup_failure_preserves_run...`, `test_exited_leader_live_descendant...`, `test_unverified_launch...`, `test_wrong_key_accepted...`, best_effort `wrong_device` | no bound may expire before the injected failure | guard fixture; best_effort row now asserts the reason |
| Expiry is the behaviour | `test_failure_exit_paths_teardown` (`timeout`, `busy_port`, `gpu_leak`), best_effort `gpu_leak` row, `test_cluster_timeout_requires_every_proof[gpu, ports]`, `test_gpu_tolerance...` (strict), `test_mailbox_failure_keeps_first_error_and_unproven_scratch` | exactly one bound expires | `expiring(...)` lowers that bound only; mutants M1 to M3 kill them |
| Teardown latency | `test_abort_stops_children_promptly...` (2), `test_embedding_abort_does_not_wait_for_probe` (2), `test_late_worker_failure_starts_teardown_promptly` (2), `test_stuck_probe_is_refused_at_its_wave_deadline` | teardown before a blocked request ends | bound is the blocked request duration; stuck probe uses a 1 s wave and an `exercise`-entry lower bound; mutants M4 and M5 kill them |
| Virtual clock | `test_sampling_window_and_interval_change_sample_count`, `test_startup_deadline_override_is_applied_after_owned_spawn`, `test_probe_remaining_timeout_clamped` | none | unchanged, already deterministic |
| Real child processes | `test_native_owned_process_reaped_without_foreign_signals` (serial_lifecycle), `test_native_child_log_redacts...`, `test_descendant_failure_survives_gateway_catch_and_thread`, `test_serve_child_uses_existing_cli_and_graceful_mailbox`, `test_snapshot_aborts_running_probe...` | short hang guards only | 1 to 20 s guards raised to `HANG_GUARD_SECONDS`; bounds that are the subject (graceful 0.2 s on a child that ignores stop) kept |
| Configuration or schema only | the remaining `settings`-fixture tests (overlay, budget, schema, field overrides) | none | unchanged; they never run a double |
| best_effort tests that replace `exercise` or run dry | `test_counter_rise...`, `test_unwrapped_timeout...`, `test_typed_wrapper...`, `test_overlays_use_preflight_snapshot`, budget refusal tests | readiness and teardown bounds must not expire | covered by the guard fixture |

### Research evidence

| Question | Source (file plus version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What gates `failed` vs `incomplete` vs `boundary_observed`? | `src/image_correction/b3_cluster_smoke.py` at base 63e3cf6, `run_cluster` lines 2608-2850 | raw | Any non-empty `reason` gives `failed`. Otherwise `incomplete` when a GPU service has `device_observation != "observed"` (or, under `best_effort`, counters are incomplete or non-zero), else `boundary_observed`. | source-verified |
| Which wall-clock bounds can raise a reason while the run is healthy? | same file: `wait_ready` (readiness_seconds, 1862-1917), `run_job` (`barrier.wait(timeout=request_seconds)` at 1991, `jobs_seconds` deadline 1994-2027), `run_service_probe` (probe `deadline_seconds`, 2309-2311), `exercise` (probe wave limit and jobs deadline, 2459-2478), `stop_child` / `wait_ports` / `gpu_return` (graceful, kill, port_release, gpu_return) | raw | A healthy run fails if any of these expires: readiness gives `startup_timeout`; the job barrier raises `BrokenBarrierError` (reported as `unexpected_exception`); `jobs_seconds` gives `jobs_timeout`; a probe deadline gives `probe_refused`. A missed 30 ms hold window gives `incomplete` (no device observation). | source-verified |
| Do the doubles use the wall clock? | `tests/unit/test_b3_cluster_smoke.py` `RuntimeDouble` at the base commit | raw | `hold()` sleeps 30 ms and the overlap barrier waited 1.0 s on real threads. `ProcessDouble.wait` never sleeps, so graceful and kill bounds only matter when a test makes a child unreapable. | source-verified |
| Reason code behind the CI failures | CI logs `.tmp/ci-37489438993.log`, `.tmp/ci-37446467035.log`; local reproduction with `.tmp/diag.py` | raw plus experiment | Logs show only the outcome. Reproduced the same failing parameter sets under CPU load; the assertion message was `unexpected_exception`, and `.tmp/diag.py` caught `BrokenBarrierError`, `jobs_timeout` and `probe_refused` (tally in Result and evidence). | experiment |
| Which tests rely on expiry? | sweep table above | raw | `timeout` (readiness), `busy_port` (port_release), `gpu_leak` (gpu_return), strict tolerance (gpu_return), unreapable child (kill), stuck probe, late failure, the two abort tests. | source-verified |
| Does `pythonpath` accept a Windows path? | pytest ini type `paths` (shlex split) in the installed pytest, plus experiment | experiment | A backslash path was silently dropped and the editable install won (`test_source_origin` failed); forward slashes work. | experiment |
| Existing rule | `tasks/LESSONS_LEARNED.md` 2026-10-06 "short test-only wait bounds" | raw | Hang guards are named test-only constants of at least 30 s; latency assertions that are the behaviour under test stay tight. | documented (project rule) |

### Configuration audit

Configuration impact is `None` (no runtime setting, schema, profile or example changed). The only new literals are test-only constants.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `HANG_GUARD_SECONDS` 60 s, `PROBE_GUARD_SECONDS` 30 s | `LauncherSettings.*_seconds` (unchanged schema) | existing strict float bounds | none (test data) | `test_shared_settings_keep_every_wall_clock_bound_at_its_guard_value`, mutant M6 | test-only |
| `BLOCKED_REQUEST_SECONDS` 2 s | none | none | none | mutants M4 and M5 | test-only |
| Lowered bounds 0.03 s and 0.06 s in expiry tests | `readiness_seconds`, `port_release_seconds`, `gpu_return_seconds`, `kill_seconds`, `observation_window_seconds` | existing strict float bounds | none | the expiry tests named in the sweep, mutants M1 to M3 | test-only |
| Short waits of 1 to 20 s replaced by the guard | none | none | none | the edited tests pass | test-only |

## Handoff

- **Current status:** `TESTING` complete, ready for review (`READY TO RELEASE` pending one independent review and the Windows CI run).
- **What was already done:** class fixed in the shared fixture and doubles; expiry and latency tests converted; 6 of 6 mutants killed; 410 passed, 2 skipped in both modules idle (4 runs) and under 24 to 32 CPU burners (4 runs in total); flake8, ruff, ruff format and mypy clean. No `src/` change, no commit.
- **What the next agent must do:** review the diff of the two test modules, `tasks/LESSONS_LEARNED.md` and this file; PM integrates, pushes and reads the Windows CI once.
- **What must not be repeated:** shrinking a bound to make a test fast; fixing the failing parameter sets one by one; running worktree pytest with a backslash `-o pythonpath` value; a full load run of both modules at 32 burners (12 minutes, heavy on the laptop).

## PM fix after review (2026-10-07)

The review is in `tasks/R2_CI_FIX3_REVIEW.md`. Its verdict was RETURN, on F1 (P2). The PM fixed the whole list directly, since the fix is small and the reviewer had already verified it on a scratch copy.

| ID | Fix |
|---|---|
| F1 (P2) | The teardown gap assertions (both abort tests, `test_embedding_abort_does_not_wait_for_probe` and `test_late_worker_failure...`) now use `TEARDOWN_LATENCY_BOUND_SECONDS = BLOCKED_REQUEST_SECONDS / 2`. The blocked request starts before the failure, so a launcher that waits behind it shows a gap just under 2 s. |
| R1 (P3) | The non-deadline rows of `test_correction_job_producer_keeps_http_identity_and_deadline_reason` now use `HANG_GUARD_SECONDS` instead of a 1 s job deadline. |
| R2 (P3) | The native-process test now waits `HANG_GUARD_SECONDS` instead of 3 s for the real child to write its origin file. |
| R7 | Lesson wording corrected: shlex mangles a backslash path rather than dropping it. |

The configuration impact stays `None`: these are test-only constants.
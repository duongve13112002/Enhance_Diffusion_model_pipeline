> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX15: three CI failures of run 38992910350 (decisions 112, 130, 259; R-254)

Role: Sonnet implementer. Branch `r3-ci-fix15-20261017`, base `1daf3097` (the failing run tested the ancestor `26e96c16`). Step 0: `trivial` (brief). No Git writes, network, GPU, paid calls or installs.

## Result

| # | Failure | Root cause | Status |
|---|---------|------------|--------|
| 1 | Win shard 4 `test_b3_response_boundary::test_reflected_error_reaches_the_sdk_only_as_a_fixed_projection`: `inbound API key is unavailable` | Inferred: the Windows PowerShell ACL probe in `SecretLoader` hit its 30 s timeout on a starved runner | **Not reproduced, not marked fixed.** Diagnostic added; PM decision requested (below) |
| 2 | Win shard 4 `test_sqlite_driver::test_wired_owner_dbapi_failures[stdlib-ledger]`: `bootstrap exceeded its busy deadline` | Test set `busy_timeout_ms=25`; the ledger's first bootstrap (open, WAL, DDL) shares that one deadline | Reproduced; fixed (test-only bound) with sweep |
| 3 | Ubuntu shard 1 `test_automatic_recovery_and_stops::test_f02_restart_runs_each_resting_job_exactly_once`: `assert False` | Product defect: a second `DurableCorrectionDispatcher.recover()` on a dispatcher that already runs jobs fails its own running job | Reproduced deterministically; fixed in product code |

## Failure 3 (product defect)

- Evidence (CI): the failing line is `test_automatic_recovery_and_stops.py:192` (the `COMPLETED` assertion), after the `calls == [a, b]` assertion at 191 passed (each editor ran once). The captured log holds one `candidate_coordination_exception` (`correction_runtime.py:1784`). The log line shows no exception class (it is in `extra`, which the pytest format drops).
- Cause: `recover()` runs `store.recover_interrupted`, which treats every `PLANNING`/`CANDIDATE_RUNNING` job as interrupted by a restart (`correction_jobs.py:3717`). The test calls `recover()` twice on one live dispatcher. When the first call's owner task has already moved a job to `CANDIDATE_RUNNING`, the second call fails it as `restart_after_ambiguous_work`; the owner's next transition then raises `CorrectionJobConflictError`, which `_run_candidates` logs as `candidate_coordination_exception`. Windows scheduling hid the window (20 of 20 local passes before the fix); Linux CI under load hit it.
- Reproduction (scratch probe, editor double blocked on an event): after the second `recover()` the job is `failed / restart_after_ambiguous_work`, the editor ran once, and the log carried `candidate_coordination_exception` with `exception_class=CorrectionJobConflictError`. This matches every CI signal.
- Fix (`correction_jobs_api.py`, `recover()`): the store's interrupted-work recovery runs only while the dispatcher owns no task (`self._tasks`, `self._interrupts` empty). The first call of a process always runs it (the dispatcher owns nothing then); a retry after a refused startup still runs it (a refused startup starts no work); every later step (settle resting jobs, start runnable jobs) is unchanged and already skips owned jobs. Production calls `recover()` once at startup (`correction_jobs_api.py:971`).
- New tracked test: `test_f02_a_repeated_recover_never_settles_a_job_the_dispatcher_is_running` (editor double blocks on an `Event`, so the second `recover()` deterministically runs mid-edit; asserts the job stays `CANDIDATE_RUNNING`, then completes `COMPLETED` with one editor call).
- Sweep (bug class: a store-wide recovery reaching work a live owner runs): `recover()` has one production caller; the other tests that call `recover()` more than once on one dispatcher are `test_store_instance.py` (refused-then-retried and closed-dispatcher cases, which own no task and still run the store recovery; the file passed after the fix) and none other. `_recover_automatic_ambiguous` and `recover_interrupted` are reached only through `recover()`.

## Failure 2 (test bound, reproduced)

- Cause: `GeminiCallLedger._initialize` takes one deadline `busy_timeout_ms` before opening the connection (`gemini_call_ledger.py:531`) and refuses with this exact message when open + WAL leave no time (`:535`). The test used 25 ms only for setup and never exercises contention.
- Reproduction (scratch probe): `connect` wrapped with a 60 ms sleep makes `busy_timeout_ms=25` fail with the CI message; `5_000` passes.
- Fix (test-only; reason: the bound is a setup value, not behaviour under test; the product deadline is unchanged): `test_sqlite_driver.py` 25 -> 5_000.
- Sweep (every test whose ledger bootstrap must succeed under a small budget): `test_gemini_call_ledger.py` `nondefault_busy_timeout` 321 -> 4_321 (still non-default, assertion updated); `test_legacy_wal_bootstrap_waits_only_within_configured_budget` 500 -> 5_000 (blocker released after about 50 ms); `test_gemini_reference_smoke.py` `limits_and_busy_timeout_follow_profile` 77 -> 7_077 (observed connect timeout 7.077; config bound is `le=60_000`). Left as is: `test_gemini_call_ledger.py` 80 ms (expects a busy refusal, elapsed < 0.5 s), `test_gemini_call_ledger.py` 0 (refusal test), `test_sqlite_driver.py` `gemini_ledger_busy_timeout_ms=10` (a smoke helper reading an existing ledger under a held lock; no bootstrap), and the other stores' `busy_timeout_ms` values (plain SQLite timeouts, no bootstrap deadline; `_initialize` is the only deadline site in `src`).

## Failure 1 (not reproduced; diagnostic only)

- Evidence: the failing test took 30.16 s; `_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS` is 30.0 s (`secrets.py`); `SecretLoader.load` turns `subprocess.TimeoutExpired` (and every other OSError/ValueError/SubprocessError) into the redacted `SecretLoadError`, which `service_boundary.py:133` reports as "inbound API key is unavailable". The sibling test in the file took 19.58 s. Every `SecretLoader.load` on Windows starts PowerShell; this test loads the key several times. The step log has no PowerShell output, so the timeout is an inference, not a proof. It passes locally (also in the 20-run loops of the affected files).
- No deadline was widened and no retry added (brief). Added the narrowest diagnostic: `SecretLoader.load` now logs a WARNING `secret_load_refused stage=<path|permissions|read> exception_class=<class> elapsed_seconds=<n>` before raising the unchanged redacted error. Only a stage label, an exception class name and an elapsed time are logged (never the path, the text or the value); the message is formatted in-line so it shows in pytest's captured log. The next CI failure then says `stage=permissions exception_class=TimeoutExpired elapsed_seconds=30.0` or names the real cause.
- Tests: `test_windows_acl_probe_failures_are_redacted` (extended: stage, class, no command, file name or value in the log) and the new `test_a_missing_secret_logs_only_its_stage_and_class` (platform-neutral).
- Sweep: the same 30 s constant and PowerShell probe are used by `b3_cluster_smoke.py:406` and `knowledge_curator_pin.py:227`; they have the same exposure and were not changed. `SecretLoader.validate_file` also probes and logs nothing (not part of this failure).
- **Question for the PM/user (not decided here):** the class fix is to stop spawning PowerShell per credential load, for example by reading the DACL natively (`ctypes` against advapi32, the same way `windows_acl_adapter._system_directory` already uses `WinDLL`), which removes the cold-start and Defender stall surface. That is a security-sensitive redesign pinned by `test_powershell_path_transport.py` and `test_ci_failure_invariants.py`, so it needs an explicit decision and its own task. Until then failure 1 may recur on a starved Windows runner.

## Configuration impact and audit

- Configuration impact: **None.** No setting, default, model, path, device, limit or deadline was added or changed in runtime code; the dispatcher guard is control flow and the diagnostic is a log line. Test-only values changed as listed above.
- Literal classification (changed path): `_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS = 30.0` unchanged, `safety-bound` (hung-probe cap); log stage labels `path`/`permissions`/`read`: `protocol-bound` (log vocabulary); `4_321`, `5_000`, `7_077`, `7.077` in tests: `test-only`. No `defect` literal. Configuration audit rows: not applicable (no new or changed service or backend).

## Checks (each run once on these bytes; worktree, `test_slot`, `-o pythonpath=<worktree>/src`, basetemp under `.tmp/fix15/`, `ANTHROPIC_*` cleared, `-X faulthandler`)

- Baseline before the fix: `test_f02_restart_runs_each_resting_job_exactly_once` 20/20 passed on Windows (not reproducible there).
- Affected files, one run each group, `-n 2`: `test_secrets`, `test_b3_acl`, `test_ci_failure_invariants`, `test_powershell_path_transport`, `test_sqlite_driver`, `test_gemini_call_ledger`, `test_gemini_reference_smoke`, `test_b3_response_boundary`: 0 failures. `test_automatic_recovery_and_stops`, `test_store_instance`, `test_automatic_p3_lifecycle`, `test_automatic_dispatch`, `test_correction_jobs_api`: 0 failures.
- Stability loops of 20: `test_f02_restart_runs_each_resting_job_exactly_once` + the new regression test: 20/20; ledger group (`test_wired_owner_dbapi_failures` both drivers, `nondefault_busy_timeout`, `legacy_wal_bootstrap_waits...`, `canonical_ledger_limits_and_busy_timeout...`): 20/20.
- `ruff check` on the 7 changed files: `All checks passed!`; `ruff format --check`: `7 files already formatted`; `flake8` on the 7 files: no output; `mypy --platform win32` and `--platform linux` on the 2 changed `src` files (the configured scope is `src/image_correction`): `Success: no issues found in 2 source files` for both.
- Mutants (scratch copy, focused tests, killed unless noted): M1 remove the recover guard (`if True:`): the new regression test fails (job `FAILED` after the second `recover()`); M2 invert the guard: 7 tests fail (`test_store_instance`, `test_automatic_p3_lifecycle`, the new test); M3 drop `stage = "permissions"`: `test_windows_acl_probe_failures_are_redacted` fails; M4 log the configured path: both secrets log tests fail. All four killed.
- `not_run`: the full suite (worktrees never run it; the Ubuntu and Windows CI of the push is canonical); the 3 `test_b3_cluster_smoke.py` and 2 `test_r3_precision.py` child tests (known worktree artifact); any Linux run of the F02 race itself (no Linux here; the mechanism is reproduced deterministically instead); a mutant on the test-only bound changes (a bound is not behaviour).

## Changed files

`src/image_correction/correction_jobs_api.py`, `src/image_correction/secrets.py`, `tests/unit/test_automatic_recovery_and_stops.py`, `tests/unit/test_secrets.py`, `tests/unit/test_sqlite_driver.py`, `tests/unit/test_gemini_call_ledger.py`, `tests/unit/test_gemini_reference_smoke.py`, this file. Docs: none changed (the PM updates documents once at acceptance, decision 113).

## Handoff labels

- **Current status:** failures 2 and 3 fixed and proven; failure 1 explained by inference only, diagnostic in place, not fixed.
- **Already done:** root cause, fix, sweep, tests, lint, mutants as above; scratch deleted.
- **Next agent must do:** run the batch's CI; if failure 1 recurs, read the `secret_load_refused` line; decide the native-ACL question.
- **Must not be repeated:** the F02 and ledger investigations (reproduced); widening `_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS` or adding a retry for failure 1 (forbidden by the brief).

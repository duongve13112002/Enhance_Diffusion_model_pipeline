> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX15 review (decisions 112, 130, 384; R-254), single pass

Reviewer: Sonnet 5.5 (fresh, read-only). Scope: `git diff 1daf3097 f186fc36`, `tasks/R3_CI_FIX15_TASK.md`, CI logs of run 38992910350. Step 0: read-only role, so no plan stop; the questions below were answered from the code.

**Verdict: READY.** No P0-P2 finding. Five P3 notes (nonblocking, none needs a fix before merge).

## Checks run (once, on these bytes)

- Worktree, `test_slot`, `-n 2`, `-o pythonpath=<worktree>/src`, basetemp under `.tmp/fix15-rev/pt`, no `ANTHROPIC_*` set: `test_secrets`, `test_automatic_recovery_and_stops`, `test_sqlite_driver`, `test_gemini_call_ledger`, `test_gemini_reference_smoke`, `test_store_instance`, `test_automatic_p3_lifecycle`, `test_b3_response_boundary`, `test_ci_failure_invariants`: **821 passed, 4 skipped** (the skips are POSIX/symlink/open-file cases on Windows), 0 failed.
- Mutants on a scratch copy (import origin asserted: `.../.tmp/fix15-rev/mut/src/image_correction/__init__.py`), focused set `test_automatic_recovery_and_stops`, `test_store_instance`, `test_automatic_p3_lifecycle`, `test_automatic_dispatch`, `test_automatic_mint`, `test_correction_jobs_api` (269 tests + 2 skipped):
  - M1 guard replaced by `if True:` (this is the pre-fix behaviour): **killed**, only the new regression test fails (`rest-live` is `FAILED`, expected `CANDIDATE_RUNNING`, test line 247). This also proves the regression test is red before the fix; the old F02 test still passed under M1 on Windows, as the task file says.
  - M2 guard reduced to `if not self._tasks:` (drop `_interrupts`): **survived** (269 passed). See P3-1.
  - M3: `not_run` (a variant of M1 on the same test; no new information).
- Probe: `--tb=line` (the CI flag, `.github/workflows/cpu-ci.yml:173`) with a test that logs a WARNING and then raises: pytest prints the `Captured log call` section under the `E` line, so the new `secret_load_refused` line will be visible in a CI failure.
- Not run: full suite (worktree rule), 20-run loops (the author ran them; I ran once), Linux (none here). All probes and the scratch copy are deleted.

## Findings (all P3, nonblocking)

### P3-1 The `_interrupts` half of the ownership test is unpinned

- `src/image_correction/correction_jobs_api.py:563`, probe M2 above.
- Observed: dropping `or self._interrupts` leaves every test green. Expected: a test that fails if an interrupt task alone (owner task already gone, job cancel-requested and still `PLANNING`/`CANDIDATE_RUNNING`) no longer blocks the store recovery.
- Impact: none today (the condition is correct; `cancel()` at `:528-529` registers the interrupt before it returns, and `_interrupts` entries are popped under the same lock as `_tasks` entries). A later edit could remove it unnoticed.
- Fix: one test with a blocked `interrupt_cancelled` double, or drop the clause if the PM judges it dead. Not required for this fix.

### P3-2 The ownership test is all-or-nothing, exact only because production calls `recover()` first

- `correction_jobs_api.py:563`; sole production caller is the lifespan, `:976`, before any request is served (`ensure_store_instance` at `:556` also refuses a second process, so no other process can own live jobs).
- Verified the focus questions: (a) "owns tasks" is `self._tasks or self._interrupts`, read under `self._lock`; a task leaves `_tasks` only in its `finally` under the same lock (`:847-849`), and a pending successor is started inside that same locked section (`:850-870`), so `recover()` can never see the gap between an ended owner and its successor; (b) a task that has ended and left its job `PLANNING`/`CANDIDATE_RUNNING` cannot occur, because `owned()` records a background failure for every non-cancel exception and `CancelledError` happens only in `close`, after which `recover()` refuses (`_require_open_locked`); (c) a retried `recover()` after a refused startup owns nothing, so the store recovery runs again (`test_store_instance` passes); (d) decision 384 settlement (`settle_recovered_automatic`, the unverified delivery of a store-verified candidate) is inside `recover_interrupted` and is unchanged when it runs; the settle and start steps after the guard are unchanged and already skip owned jobs (`:614`, `:692`).
- Residual: a dispatcher that admitted work (`submit`, `approve`, `cancel`) before its first `recover()` would skip recovery of jobs a previous process left behind until a later call. No source path does this; the tests that call `recover()` more than once (`test_store_instance`, `test_automatic_p3_lifecycle`, this file) pass. A per-job exclusion (pass the owned job ids to the store) would be exact, but is a larger change and not needed now.

### P3-3 Sibling sweep of the bootstrap deadline is nearly complete

- Verified: `_initialize` at `gemini_call_ledger.py:531-537` is the only site in `src` with this message; the product deadline is unchanged (no `src` diff in that file; default 5_000 at `:112`, profile default `config.py:4617`, all committed configs 5000). The four raised values (5_000, 4_321, 7_077, 5_000) are test-only and justified: none of those tests exercises contention (the legacy-WAL test releases its blocker after about 50 ms), the smoke test's observed connect timeout follows the value, and 7_077 is under the profile bound `le=60_000`. `test_sqlite_driver.py:545` (`=10`) reads an existing ledger through a plain sqlite connection (`gemini_reference_smoke.py:1346`), no bootstrap.
- Same class, not changed: `tests/unit/test_gemini_call_ledger.py:768` uses `busy_timeout_ms=80` and matches `"bootstrap is busy"`; on a runner that stalls for 80 ms during open/WAL, it would get `"bootstrap exceeded its busy deadline"` instead. `tests/unit/test_sqlite_driver.py:413` and `tests/unit/test_vlm_diagnostic.py:1717` bootstrap with 1000 ms. None failed in run 38992910350; flake risk only. Fix if it recurs: widen to 250-1000 ms (the test asserts `elapsed < 0.5`, so match the bound to it) or accept either message.

### P3-4 `secrets.py` log: safe; two small notes

- No path, file name, value, key fragment or OS text reaches the log: the arguments are the stage literal, `type(error).__name__` and an elapsed float; no `exc_info`, no `extra`, `from None` kept (`secrets.py:105-114`). The refusal type, message and which exceptions are caught are unchanged. Both new tests assert the absence of the command, the file name and the value in `caplog.text`; M3/M4 in the task file cover them (not rerun).
- Note A: the log call is placed before `raise ... from None`; a logging filter that raises would chain the original exception as `__context__`. Not a realistic path here (the default handler swallows errors); no action.
- Note B: `stage=permissions exception_class=ValueError` covers both "ACL too broad" and "probe output unverifiable" (`secrets.py:158`, `:201`), distinguishable only by elapsed time. Enough for the failure at hand (a timeout is `TimeoutExpired`); a return-code field would separate the rest if wanted. Style: other log sites use a message name plus `extra=`; this one formats in-line on purpose so `--tb=line` output shows it (confirmed by the probe above).

### P3-5 Task-file line references drift

- `R3_CI_FIX15_TASK.md` names `correction_jobs_api.py:971` for the production `recover()` call; it is `:976` (`:971` is a comment). Cosmetic, fix at PM acceptance.

## Focus answers

1. `recover()` guard: correct and exact for the production order; no double run (the regression test shows the editor runs once and the job completes); decision 384 settlement unchanged; the test is red under M1 (= pre-fix). Only caller in `src` is `:976`; no periodic path calls it (`_maintain_auto_reference_retention` does not).
2. Secrets logging: clean (P3-4).
3. Test-only bound: justified, product deadline untouched, sweep complete except the P3-3 residuals.
4. Failure 1: the "not fixed, diagnosed by inference" claim is truthful. Evidence checked in `win-shard4.log`: the test took 30.16 s against a 30.0 s probe timeout; sibling tests in the same file took 11-21 s; no PowerShell output exists in the log, so it is an inference and the task file says so. The diagnostic will show in the next CI failure (probe: `--tb=line` prints captured logs) and will name stage, class and elapsed time, which is enough to confirm or refute a timeout. The native-ACL question is correctly left to the PM.

## Coverage

| Dimension | Result |
|---|---|
| Correctness / races of `recover()` | clean; P3-1, P3-2 |
| Edge and failure paths (refused startup, retry, closed dispatcher) | clean (`test_store_instance`, `test_automatic_p3_lifecycle` pass) |
| Security / secrets (log content, refusal unchanged) | clean; P3-4 notes |
| Evidence binding (decision 384 settlement) | unchanged, clean |
| Configuration audit | Impact `None` is true: no setting or default changed; literals classified; test values only |
| Lifecycle / cleanup | the new test releases its event and closes the dispatcher in `finally`; scratch deleted |
| Tests | new test deterministic (event-gated), red under M1; M2 survivor (P3-1) |
| Docs | none changed, per decision 113; P3-5 |
| Lint / typing | not rerun (author ran once; per decision 124) |

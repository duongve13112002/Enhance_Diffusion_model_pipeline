> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX8: CI run 38856663744 failures

R-IDs: R-261 (CI green before the GPU round). Decisions 259, 261, 277.

## Facts

CI run 38856663744 ran at batch `5344359c`, with the CI-FIX7 diagnostics in place. All 8 jobs failed; shard 4 did not hang this time. The full failed-job log is `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/ci-38856663744/failed.log` (19 MB; grep it, do not read it whole).

| # | Job | Failure |
|---|---|---|
| 1 | Ubuntu shard 1 | `test_text_encoding_guard.py::test_no_bare_text_read_or_write_in_the_project`: `tests/support/ci_heartbeat.py:60,61,64` call `read_text()` without `encoding='utf-8'` |
| 2 | Ubuntu shard 4 | `test_generation_keyword_gate_nofamily.py::test_the_letter_run_scan_is_linear_and_fail_closed_on_big_input`: `assert (1099.22 - 982.35) < 60` (117 s) |
| 3 | Ubuntu shard 2, serial_lifecycle pass | `test_editor_process.py::test_transient_process_reaps_each_generation_and_recovers`: `LocalEditorError: Editor compute cleanup is unverified.` |
| 4 | Ubuntu shard 3 | `test_ci_stall_diagnostics.py::test_the_pinned_pytest_has_the_exit_on_timeout_option`: `assert True is False` |
| 5 | Windows shards 1-4 | `2 workers [0 items]`, `no tests ran`, exit 1. The step is in `.github/workflows/cpu-ci.yml`: `$stall = if ($IsWindows) { @("-q") } ...` then `pytest ... @stall @cov $shardArgs` with `$shardArgs = "@.tmp/ci-shard.txt"` |

## Plan (trivial task, no stop)

Per row: find the root cause, red test first where possible, fix the class, record. Checks: the changed tests plus `test_ci_*`, `test_text_encoding_guard`, `test_editor_process`, `test_generation_keyword_gate*`; ruff, format, flake8, mypy once.

## Configuration impact

None for services or models: no new setting, path, model, device, worker or retry value. The only product edit is an exception subclass in `linux_process_ownership.py`; every deadline still comes from the configured `shutdown_seconds` and `kill_seconds`.

## Root causes and fixes

| # | Root cause | Fix | Regression test |
|---|---|---|---|
| 1 | `tests/support/ci_heartbeat.py` read three `/proc` files with bare `read_text()`. Sweep of `tests/support/`: the only offenders; every other `read_text`/`write_text` there names `encoding` (positional `"utf-8"` in `fake_ocr_backend.py:34`, `ocr_front_probe.py:57`). | `encoding="utf-8"` on the three reads. | `test_text_encoding_guard` (existing, covers `tests/`). |
| 2 | **Not non-linear.** Local CPU time of the three inputs at 1x/2x/4x: x1.97-2.07 per doubling (a_a 8.0/15.8/32.7 s, n_o 9.0/17.7/34.8 s, x_hat 3.8/7.8/15.8 s). The failed run measured wall time under `--cov` tracing on a shared 2-core runner (117 s for about 21 s of local work), so the absolute 60 s bound measured the runner. | Wall-clock bound replaced by a CPU-time (`time.process_time`) scale ratio: small input (best of 2) against 4x input, limit 8 (linear about 4, quadratic 16), clock floor 0.05 s. Split into three parametrised cases (single-letters, spaced-cue, long-tail); each still asserts the fail-closed result. Input sizes: 25k/100k chars (single letters, spaced cue), 12.5k/50k (long tail); the old test used 200k/200k/100k. | `test_the_scan_ratio_check_separates_linear_from_quadratic_growth` (synthetic costs: linear gives 4, quadratic is above the limit). Mutant: a wrapper adding `sum(range(i))` per token to `_spaced_letter_cues` makes the guard fail with "cost" (killed). |
| 3 | `LinuxOwnedProcess.wait(timeout=t)` with the caller's own short timeout (the adapter's graceful phase uses `shutdown_seconds`, 0.1 s in the test) raised `ProcessOwnershipError("... total deadline expired")` when the guardian exited right at the deadline: `Popen.wait` polls with sleeps clamped to the remaining time, returns at about the deadline, then `_finish` finds no time left to read the queued `done` frame. `_stop` suppresses only `subprocess.TimeoutExpired`, so a healthy cleanup was reported "unverified". Not a leak: the guardian had exited and its proof was queued. The `LinuxOwnedProcess` graceful `wait(timeout=...)` callers are `editor_process.py:1219` and `b3_cluster_smoke.py:2517` (the Linux path of `sam3_process.py:396-408` is a plain `Popen`, not `LinuxOwnedProcess`; the other users call `stop()`). | New `LinuxDeadlineError(ProcessOwnershipError)` raised by `_remaining` and the `_wait_until` lock timeout. `wait()` converts it to `subprocess.TimeoutExpired` only when the caller passed a timeout shorter than the configured bound; `wait()` without a timeout, `stop()`, `poll()` and every latched state keep raising `ProcessOwnershipError`. The adapter then escalates to `stop()`, which reads the queued proof and certifies under a fresh configured bound. The "cleanup unverified" refusal is unchanged. | Three mock tests in `test_linux_process_ownership.py`: the TimeoutExpired contract plus a following `stop()` that certifies (red first, reproduced the CI message), `wait()` without a shorter timeout still raises, a latched owner never turns into a timeout. |
| 4 | The test asserted the option's *value* `is False` (its default); the Ubuntu step passes `-o faulthandler_exit_on_timeout=true`, so `getini` returns `True` there. The option exists: `_pytest/faulthandler.py:28-30` registers it `type="bool", default=False`; `getini` raises `ValueError("unknown configuration value")` for an unknown key (`_pytest/config/__init__.py:1729`). The test expectation was inverted, not the pin. | Assert the key is registered and boolean: `isinstance(getini(...), bool)`. | The test itself; run with and without `-o faulthandler_exit_on_timeout=true`. |
| 5 | CI-FIX7 introduced it: `$stall = if ($IsWindows) { @("-q") } else {...}` unrolls the one-element array to the string `"-q"`, and `@stall` splats a string character by character, so pytest got `-` and `q` as arguments (0 items). Before CI-FIX7 `-q` was literal and `@stall` an empty array. Ubuntu has four elements, so it kept its array. Reproduced on Windows PowerShell 5.1 (pwsh 7 is not installed here; CI uses pwsh 7, and the CI log is consistent with the same splat): argv was `[..., '-', 'q', '@.tmp/ci-shard.txt']`. | `[string[]]` on `$cov`, `$stall`, `$covAppend`, with a comment. Ubuntu diagnostics unchanged. | `test_every_splatted_option_list_is_a_string_array` (static) and `test_the_splatted_options_reach_pytest_as_whole_arguments[True/False]` (runs the real workflow lines through pwsh or powershell; skipped when neither exists). Red before the fix on 5.1 (`'-'` instead of `'-q'`). |

Shard 4 hang question: this test does not explain the earlier 60-minute stalls. In run 38856663744 shard 4 finished in 35:47. The same file holds the slowest tests (307.6 s `test_no_code_point_with_an_empty_skeleton_ends_a_letter_run`, 116.9 s this one, 57.8 s and two 18 s `..._admits_it` cases), about 9 minutes on one worker, with heartbeats `in_test_s` 41/161/281 for the 307 s test and no frozen process. A 60-minute stall is not shown by this run; no claim beyond that.

## Report

**Current status:** all five rows fixed in the worktree, uncommitted. Checks below.

**Checks (each once, on these bytes):**
- `ruff check src tests scripts`: All checks passed. `ruff format --check src tests scripts`: `1114 files already formatted`. `flake8 src tests`: no output. `mypy --platform win32` and `--platform linux`: `Success: no issues found in 342 source files` each.
- pytest group (`-n 2`): `test_ci_*`, `test_text_encoding_guard`, `test_editor_process`, `test_linux_process_ownership`, `test_sam3_process`, `test_generation_keyword_gate*`: 2294 passed, 32 skipped, 1 failed (below), 346 s.
- Failure: `test_sam3_process.py::test_service_short_deadline_cannot_kill_valid_sibling_and_drain_is_reaped` (`['expired', 'expired']`). Windows Job path, which no edit touches; it passed in my first run of the file and alone afterwards. A timing flake under the 346 s parallel group. Out of scope, listed only.
- `test_editor_process.py` 20x: 20 of 20 runs `13 passed, 17 skipped`. **This is not evidence about the flake:** the 17 skips include the failing test (they need the project-root `.venv`, absent in a worktree), and Windows uses Job objects, never `LinuxOwnedProcess`. The evidence for row 3 is the mock red-to-green test; the real Linux confirmation is the CI run (no WSL here).
- Mutant: quadratic wrapper on `_spaced_letter_cues` killed by the row 2 guard (56 s). Other mutants `not_run`: the row 3 and 5 tests were written red first against the unfixed code.
- Not run: the full suite (CI is canonical), pwsh 7, any Linux execution.

**Configuration audit:** no service or backend changed. Literals in the changed path: `SCAN_GROWTH`, `SCAN_RATIO_LIMIT`, `SCAN_CLOCK_FLOOR` (`test-only`); `"linux-owned-worker"` in `TimeoutExpired` (`protocol-bound`, a non-secret label like `qwen_service.py:637`); deadlines `configurable` (unchanged). No row needs an override or refusal test: nothing new is user-configurable.

**What the next agent must do:** read the next CI run; if shard 2 passes `test_editor_process` on Ubuntu, row 3 is confirmed. PM: consider a lessons-learned entry (PowerShell `$x = if {..@("-q")}` unrolls a one-element array and `@x` then splats the string's characters; declare splatted lists `[string[]]`).

**What must not be repeated:** wall-clock bounds in scale tests; asserting an option's value where CI overrides it; local 20x runs of Linux-only lifecycle tests on Windows.

**Out of scope, seen:** the `test_sam3_process` flake above; `test_no_code_point_with_an_empty_skeleton_ends_a_letter_run` takes 307 s on Ubuntu under coverage (a 1.1M code point sweep).

## Review (fresh reviewer Sonnet 5.5, git diff 1d9aa30e 3753bfd9)

Step 0 (read-only role): unknowns none; plan = trace callers of `LinuxOwnedProcess.wait`, mock probes, ratio probes, PowerShell check. Checks run once each; probes were under `.tmp/ci-fix8-rev/` and are deleted. Not run: pwsh 7, any Linux execution, the full suite.

### Findings

| # | Sev | Where | Finding |
|---|---|---|---|
| F1 | P2 (sibling form of the row 3 root cause; fail-closed) | `linux_process_ownership.py:597-609` `_finish`, `:611-623` `_request` | The conversion covers a deadline that expires before the `done` frame is read. It does not cover one that expires after `_accept_done` set `_done_received=True` and before the final `self._process.wait(timeout=self._remaining(deadline))` (`:607`). `wait()` then raises `TimeoutExpired`, but the escalation does not certify: `_request` ignores `_done_received`, sends `stop`, finds the socket empty (the guardian has exited) and latches "Linux ownership proof is absent" (`:508`). Probe `test_d` (mock: `recv` returns DONE and moves the clock past the deadline, then EOF): `wait(timeout=0.1)` gives TimeoutExpired, `stop(timeout=0.4)` gives `ProcessOwnershipError: Linux ownership proof is absent`, owner permanently unverified. Expected, per the comment at `:680-682`: `stop()` certifies. Impact: the CI message "Editor compute cleanup is unverified" for a healthy cleanup. The window is small (deadline between `recv` return and the next call), so it is much rarer than the original race. The old code latched the same way, so this is not a regression; it is the instance-only part of the fix (decision 130). Minimal fix: in `_request`, after the `cleanup_verified` early return, `if self._done_received: self._finish(deadline); return {"kind": "done", "reaped": True, "code": self.returncode}`, plus a mock test where the deadline passes between `recv` and the final guardian wait. The real-socket EOF after guardian exit is an assumption (the mock returns `b""`). |
| F2 | P3 | task file row 3 | "The same graceful pattern is in `sam3_process.py:648`, so both adapters were exposed" is wrong: the Linux path of `sam3_process.py:396-408` is a plain `Popen` (`linux_session_parent_death`), not `LinuxOwnedProcess`. The `LinuxOwnedProcess` graceful `wait(timeout=...)` callers are `editor_process.py:1219` and `b3_cluster_smoke.py:2517`; the other users call `stop()`. Correct the text. |
| F3 | P3 | row 2 | The limit 8 is a coarse separator, see below: a quadratic stage that is at most about 40% of the small-input cost passes. A real quadratic scan (an inner pass per token) is far above that. Nonblocking. |
| F4 | P3 | row 5 | `[string[]]$cov = if ($IsWindows) { @() } ...` is `$null`, not an empty array (5.1: `$null -eq $cov` True, `.Count` 0). A splat of it passes no arguments (5.1: argv `['--first','-q','--last']`). The same `$cov = if { @() }` has been in the workflow since e3ee40c9 (2026-10-11), so null splat on pwsh 7 predates this change (that earlier Windows runs were green is an assumption, not checked). The task text "empty array" is inexact; behaviour is fine. |
| F5 | P3 | `ci_heartbeat.py:60-65` | `encoding="utf-8"` adds `UnicodeDecodeError` (a `ValueError`) that `except (OSError, IndexError)` does not catch. `/proc` text is ASCII in practice, so only a theoretical heartbeat crash. |

### Row 3 trace (callers of `wait(timeout=t)` on a `LinuxOwnedProcess`)

- `LinuxDeadlineError` is raised only by `_remaining` and the `_wait_until` lock timeout. Nothing is latched and `cleanup_verified` is never set by them; `wait()` converts it only for `timeout < bound`.
- `editor_process._stop` (`:1218-1222`): the graceful `TimeoutExpired` is suppressed, then `process.stop()` runs unconditionally for Linux. `cleanup_verified` is set only in `_finish` (done frame with `reaped:true`, int code, guardian exit 0). A real leak (missing or bad proof, guardian alive) still ends as `ProcessOwnershipError`, wrapped as "cleanup is unverified". `:1238` `wait(timeout=kill_seconds)` after a verified stop returns at once; a failure there is caught by `except BaseException`.
- `b3_cluster_smoke.stop_child` (`:2517`): the graceful `TimeoutExpired` is suppressed, then `tree_reaped()` (= `cleanup_verified`) is False, so `process.kill()` runs, reads the queued proof, and certifies or raises. A leak ends as `LauncherError("cleanup_failed")`. A healthy case is no longer carried as `first_error`, which is the intended change.
- `wp8_live_process`, `flux2_private_http`, `images_edit_qualification`: `stop(timeout=...)` only; unchanged. `poll()` and `stop()` keep `ProcessOwnershipError` (the subclass).
- Probes (`StopHarness` mocks, passed): A, EOF at proof read gives a latched `ProcessOwnershipError`, not a timeout, and `stop()` refuses ("permanently unverified"); B, late guardian exit plus `reaped:false` frame: `wait` gives TimeoutExpired, `stop()` raises, never verified; C, guardian that never exits: TimeoutExpired from `Popen.wait` (as before), `stop()` raises, never verified; E, `timeout` above the bound keeps `ProcessOwnershipError`; D, F1 above (failed, reproduced).

### Row 2 numbers (CPU-time ratio, small 6250 against 4x, best-of-2, local Windows)

- Baseline, 3 rounds x 3 inputs: 4.29/4.44/4.32, 4.12/4.39/4.03, 4.06/4.12/4.79 (limit 8; worst case 1.7x margin). The 0.05 s floor is inactive (small cost is about 1 s) and can only lower the ratio. Text is built outside the timed region.
- Injected O(n^2) burn (share about 40-100% of the small cost) in a stage: `_spaced_letter_cues` 7.57 / 8.73 FAIL / 7.14 (single, spaced, tail); `_zero_numerals` 6.81 / 7.33 / 5.10; `_views` 7.17 / 7.17 / 5.98. So only 1 of 9 mild mutants was caught; the guard separates strong quadratics (share above about 1/3 of the small cost) and the old 60 s wall bound could not have caught these either. This is the F3 note.
- Fail-closed asserts: the same three expected results (`None`, `NEGATION_CUE`, `None`) are asserted on both sizes for every run; none is lost. The largest inputs are half the old ones (100k/100k/50k chars against 200k/200k/100k); no length cap in `generation_keyword_gate.py` is reached by either.

### Coverage

| Dimension | Result |
|---|---|
| Row 3 correctness, latch/leak paths, callers | F1 (P2), F2 |
| Row 2 robustness, sensitivity, lost asserts | clean (F3 note) |
| Row 5 `[string[]]` on 5.1 | verified on 5.1 (`'-q'` stays whole, null splat empty); pwsh 7 not run (assumption, F4) |
| Row 1 | correct (F5 theoretical) |
| Row 4 | correct (`getini` raises for an unknown key; bool for both CI and default) |
| Configuration audit / literals | no new setting; classifications accepted |
| Lifecycle / cleanup | probes deleted, no process left running |

**Verdict: RETURN** for F1 only (fix the class: honour `_done_received` in `_request`, one test). F2-F5 are nonblocking. Re-review: the delta only.

## Fix round 1 report

**Current status:** F1 (P2), F2 and F5 fixed in the worktree, uncommitted. F3 and F4 are nonblocking notes, no change.

**What was already done / changed:**
- F1, class `proof consumed, then treated as absent`: readers of `_done_received` are `_finish` (loop guard, correct), `_request` (ignored it: fixed) and one test that sets it by hand. In `_request`, after the `cleanup_verified` early return, `if self._done_received: self._finish(deadline); return done`. `stop`, `terminate`, `kill` and `process_ids` go through `_request`; `wait` and `poll` go through `_finish`, which already skips the socket read once `done` was accepted. So no path reads the emptied socket after a valid proof.
- A real missing proof (EOF before `done`) still latches "proof is absent"; a bad `done` frame still latches in `_accept_done`; a guardian that never exits keeps `cleanup_verified` False and `stop()` raises `TimeoutExpired` from the guardian wait on every call (transient, as before; the proof stays in hand so a later call can certify once the guardian exits).
- F5: `ci_heartbeat.host_figures` catches `UnicodeDecodeError` with `OSError` and `IndexError`; all figures stay `n/a`.
- F2: the row 3 text now names the real `LinuxOwnedProcess` graceful callers (`editor_process.py:1219`, `b3_cluster_smoke.py:2517`) and says the Linux path of `sam3_process` is a plain `Popen`.

**Tests (red first, then green):** `test_a_received_done_proof_is_never_reported_absent_after_a_late_deadline_mock` (the reviewer's probe), `test_every_proof_reader_honours_a_received_done_proof_mock[stop|terminate|kill|process_ids|poll|wait]`, `test_a_received_done_proof_with_a_guardian_that_never_exits_still_refuses_mock`, `test_a_missing_done_proof_still_latches_as_absent_mock`, `test_host_figures_say_so_when_a_procfs_file_is_not_utf8`. Red run on the unfixed `_request`: 6 failed (probe, `stop`/`terminate`/`kill`/`process_ids` readers, the never-exits case), 3 passed (`poll`, `wait`, missing proof).

**Checks (each once):**
- pytest `-n 2`: `test_linux_process_ownership`, `test_editor_process`, `test_text_encoding_guard`, `test_ci_stall_diagnostics`, `test_ci_failure_invariants`, `test_ci_test_shard`: `492 passed, 32 skipped` (the skips are the existing `.venv`-absent editor tests of a worktree).
- Mutants (scratch copy, focused tests): M1 branch skips `_finish` killed (3 failed); M2 branch disabled killed (6 failed); M3 heartbeat drops `UnicodeDecodeError` killed (1 failed); M4 branch sets `cleanup_verified` without `_finish` killed (1 failed).
- `ruff check src tests scripts`: All checks passed. `ruff format --check src tests scripts`: `1114 files already formatted`. `flake8 src tests`: no output. `mypy --platform win32` and `--platform linux`: `Success: no issues found in 342 source files` each.
- `not_run`: the full suite (CI is canonical), any real Linux execution (no WSL; the real socket EOF after guardian exit stays an assumption, as in the review), `test_sam3_process` and `test_generation_keyword_gate*` (untouched by this round).

**Configuration audit:** no setting, path, model, device, worker or retry value added or changed; deadlines still come from the configured `shutdown_seconds` and `kill_seconds`. Literals in the changed path: none new except test-only values in the new tests (`test-only`).

**What the next agent must do:** re-review the delta only (`_request` branch, `host_figures` except clause, the new tests); read the next CI run for `test_editor_process` on Ubuntu.

**What must not be repeated:** reading the control socket again after a valid `done` frame was consumed; testing only the first `TimeoutExpired` of a deadline race without the following `stop()`.

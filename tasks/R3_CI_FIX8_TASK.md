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
| 3 | `LinuxOwnedProcess.wait(timeout=t)` with the caller's own short timeout (the adapter's graceful phase uses `shutdown_seconds`, 0.1 s in the test) raised `ProcessOwnershipError("... total deadline expired")` when the guardian exited right at the deadline: `Popen.wait` polls with sleeps clamped to the remaining time, returns at about the deadline, then `_finish` finds no time left to read the queued `done` frame. `_stop` suppresses only `subprocess.TimeoutExpired`, so a healthy cleanup was reported "unverified". Not a leak: the guardian had exited and its proof was queued. The same graceful pattern is in `sam3_process.py:648`, so both adapters were exposed. | New `LinuxDeadlineError(ProcessOwnershipError)` raised by `_remaining` and the `_wait_until` lock timeout. `wait()` converts it to `subprocess.TimeoutExpired` only when the caller passed a timeout shorter than the configured bound; `wait()` without a timeout, `stop()`, `poll()` and every latched state keep raising `ProcessOwnershipError`. The adapter then escalates to `stop()`, which reads the queued proof and certifies under a fresh configured bound. The "cleanup unverified" refusal is unchanged. | Three mock tests in `test_linux_process_ownership.py`: the TimeoutExpired contract plus a following `stop()` that certifies (red first, reproduced the CI message), `wait()` without a shorter timeout still raises, a latched owner never turns into a timeout. |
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

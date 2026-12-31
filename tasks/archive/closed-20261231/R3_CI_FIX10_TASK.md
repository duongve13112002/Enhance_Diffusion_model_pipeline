> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX10: hung test in Ubuntu shard 3 (CI run 38884831356)

Requirements: R-261 (the CI is the canonical gate). Decisions 259, 277.

## Current status

New. Worktree `.tmp/worktrees/r3-ci-fix10`, branch `r3-ci-fix10-20261016`, base `a54d6dbf`.

## What was already done

- CI run 38884831356 ran on `6bf874de`. Seven of eight shards passed. Ubuntu shard 3 (job 116919936750) hung, and the PM cancelled it after 95 minutes.
- The log is at `.tmp/ci-logs/run-38884831356-s3.log` in this worktree.
  - Lines 24170-24193 show xdist worker gw0 inside `tests/unit/test_qwen_client.py::test_async_managed_pool_bounds_client_close_before_lease_release` (the test is at line 1390) for 3689 s, with load 0.00. That means it is blocked, not busy.
  - The workflow sets `-o faulthandler_timeout=600 -o faulthandler_exit_on_timeout=true` on Linux (log line 673). Neither dumped a traceback nor ended the stall.
- Neither the test nor `qwen_client.py` changed recently (last change `f68db715`), so this is an intermittent race, not a new regression.

## What the next agent must do

This task is not trivial. Start with Step 0, then continue: it is CI hygiene, so you do not need to stop for a PM read unless product code must change semantics.

1. **Find the root cause of the hang.** Is it a race or deadlock in the test, or in the product close/lease code under test? Read the test and the code path it exercises (managed pool, client close, lease release).
   - Reproduce if you can: loop the single test with `test_slot` (for example 200 repeats). Try to reproduce under CPU load too.
   - If product code can block forever on close or lease release, that is a real lifecycle defect (CLAUDE.md section 8). Fix it with a bound taken from the existing configured deadline, never a new source constant (decision 315).
   - If only the test can block, fix the test so every wait is bounded.
2. **Find out why the stall guard did nothing.** Check whether `faulthandler_exit_on_timeout` exists in the pinned pytest version (verify in the installed package source). Check whether `faulthandler_timeout` applies inside xdist workers.
   - Fix the workflow or `conftest` so a stuck test fails with a traceback within the guard window, instead of idling until the job timeout.
   - Use only what is already installed. Adding a new dependency or pin needs user approval, so do not add one.
3. **Tests:** add a regression test that fails, with a bounded timeout, if close-before-lease-release can block. Add a test or check that proves the stall guard is active, if one is feasible on CPU.
4. **Checks:**
   - `test_slot` on `test_qwen_client.py` and the related files;
   - ruff, format, flake8 and mypy once;
   - 3 mutants on the fixed lines.
5. Write the handoff below. The PM commits; workers cannot write to Git.

## Configuration impact

None expected. If a timeout is needed in product code, take it from the existing profile deadline (name it). Classify every literal you add.

## What must not be repeated

Do not run the full suite. Do not change unrelated tests. Do not raise CI timeouts to hide the hang.

## Handoff

**Result.** Root cause found and reproduced; product defect and stall-guard gap both fixed. Research evidence is installed source only (pytest 9.1.1, xdist 3.8.0, CPython 3.12.10); no network.

**Root cause (reproduced on Windows, 120 s kill).**
1. `AsyncManagedQwenClientPool.lease` (`src/image_correction/qwen_client.py`, finally block) skipped `client_context.__aexit__` when the client-close budget (`deadline - maximum_stop_seconds`) was already spent: the client stayed open (`AsyncQwenClient.close()` never ran `begin_close()`), and the close generator stayed suspended. In the test the budget is 50 ms after `started`, so a slow runner (GC pause, thread start, cold config build) reaches it.
2. The test then failed on `assert client_close_cancelled.is_set()`. At loop teardown `shutdown_asyncgens()` calls `aclose()` on the suspended double, whose `finally` awaits `asyncio.Event().wait()` forever: nothing cancels it. This explains the idle worker (load 0.00) and the hung `gw0`.
3. Stall guard: pytest's own `pytest_exception_interact` (tryfirst, `_pytest/faulthandler.py`) calls `cancel_dump_traceback_later()` as soon as a test's call phase fails (`runner.py:257`). The teardown ran unguarded, so neither dump nor exit happened. `faulthandler_exit_on_timeout` exists in pytest 9.1.1, and xdist workers get the same `-o` options (`workermanage.py:setup` sends `invocation_params.args`); neither was the problem.

**Changes.**
- `qwen_client.py`: the client close always runs, under `asyncio.timeout(max(remaining, 0))`. At zero it runs to its first suspension and is then cancelled; `asyncio.wait_for` with `timeout <= 0` cancels before start in 3.12 (checked in `asyncio/tasks.py`), so it is not used. Bound = the existing absolute deadline minus `maximum_stop_seconds`; no new constant.
- `tests/support/pytest_safety.py` + `tests/conftest.py`: `rearm_stall_timer` plus a `trylast` `pytest_exception_interact` hook re-arm the timer for the teardown of a failed test (items only, never collectors; off when no timeout is configured, so Windows is unchanged).
- `tests/unit/test_qwen_client.py`: existing test made robust (hang-safe double released in `finally`, `asyncio.timeout(10)`, wider margins 0.15/0.4 s, config build pre-warmed because a cold single run spent the budget); new regression `test_async_managed_pool_closes_client_when_its_cleanup_budget_is_already_spent`.
- `tests/unit/test_ci_stall_diagnostics.py`: 4 new tests (re-arm values, off without timeout, items only, hook order after pytest's cancelling hook).

**Checks (once, same bytes).**
- `test_slot` pytest on `test_qwen_client.py`, `test_ci_stall_diagnostics.py`, `test_qwen_requirement_provider.py`: 125 passed, 1 skipped (nested-only).
- `ruff format --check`: `6 files already formatted`; `ruff check`: `All checks passed!`; flake8 exit 0; mypy: `Success: no issues found in 347 source files`.
- Mutants (scratch copy, focused tests): m1 (restore skip when budget spent) killed by the new regression, no hang (5.9 s); m2 (`wait_for` with `max(...,0)`) killed by the same test; m3 (`timeout <= 0` to `< 0`) killed (INTERNALERROR plus failing test); m4 (drop the Item check) killed. All 4 killed.
- Repeat loop: 3 cold single-test runs of the target test passed. The 200-repeat loop and CPU-load run are `not_run`: no repeat plugin installed, and the failure is made deterministic by the slow-start regression instead.

**Configuration audit.** Impact: none. No new setting; the bound is the existing absolute `deadline` minus the pool's configured `maximum_stop_seconds`. Literals added: `0.0` floor in `max(..., 0.0)` (`protocol-bound`, clamp of an elapsed budget); test-only: 0.15/0.4/0.08/0.03/10 s margins and 0.15 s slow start, 7.5/3 s fake timeouts.

**not_run.** A real-timer test of the re-arm (a nested pytest with `faulthandler_timeout`) is `not_run`: footer rule 6 forbids it and Windows CPython 3.12.10 crashes on it; the re-arm is proven with a labelled recording double and the hook-order check. Confirming it live needs the next Ubuntu CI run: a failing test whose teardown stalls must now show `Timeout (0:10:00)` and exit.

**Open / PM actions.**
- Delete `tests/unit/test_zz_repro_tmp.py` (my untracked scratch file; the shell guard denied `rm`, so I emptied it to a docstring). The scratch tree `.tmp/r3-ci-fix10/` is already removed.
- Sibling found, not changed (out of scope): `src/image_correction/gemini_flash_lite_planner.py:303-307` has the same "skip close when `cleanup_remaining <= 0`" pattern for the Gemini client. Recommend a follow-up task.
- Docs (CLAUDE.md section 9): LESSONS_LEARNED entry suggested: "pytest cancels `faulthandler_timeout` after a call-phase failure; teardown hangs are unguarded without the conftest re-arm". Left to the PM at acceptance.
- Worker-run facts: no servers or background processes started; none left.

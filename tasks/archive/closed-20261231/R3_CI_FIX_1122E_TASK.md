> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# CI fix 1122e: wait_idle/aclose before the runner's terminal write (R-261)

Branch `r3-ci-fix-1122e` from 3cd1d8b9. CI run 44991876808 (dispatch on f1740eb4): failure, 6 of 8 shards green.

| Node | Where | Evidence |
|---|---|---|
| `tests/unit/test_generation_resume_pipeline.py::test_a2_wait_idle_and_aclose_cover_the_terminal_write_of_a_runner[wait_idle]` and `[aclose]` | ubuntu shard 2 and windows shard 2 (both) | job id still in `_tasks` after `wait_idle`/`aclose`; the task is pending in `GenerationPipelineService._run` with callback `set.discard`. Ubuntu: 2 failed, 14016 passed, 100 skipped in 3446.62 s |

Suspect (unmeasured): 2760c06e (1122c round 1) made `_run` wrap `_run_job` and drop the `_tasks` entry only after the terminal write, while `wait_idle`/`aclose` wait through `_await_unowned`.

## Step 0 (decision 336; measured, no edit made)

### Measured root cause

1. **Reproduction (local, deterministic):** `pytest tests/unit/test_generation_resume_pipeline.py::test_a2_wait_idle_and_aclose_cover_the_terminal_write_of_a_runner` through the slot limiter: `2 failed in 6.93s`, both parametrizations, at `tests/unit/test_generation_resume_pipeline.py:1547`: `assert job.job_id not in service._tasks  # the runner is past its stage work` -> `AssertionError: ... _tasks == {'gen-...': <Task pending ... _run() ... cb=[set.discard()]>}`. This is the CI symptom (Ubuntu and Windows).
2. **The failing assertion is the test's own precondition, before the waiter is called.** Line 1548 (`pending = ensure_future(getattr(service, waiter)())`) is never reached, so `wait_idle`/`aclose` did not return early. The task note's wording ("job id still in `_tasks` after `wait_idle`/`aclose`") is not what happens.
3. **The waiters satisfy the contract.** A scratch probe (same scenario, the stale assertion replaced by measurements; `.tmp/fix1122e/probe_test.py`) printed for both `wait_idle` and `aclose`:
   - at the gated terminal write: `in _tasks=True, task.done=False, runners=1, finishing=True`;
   - 50 ms later: `waiter.done=False, terminal=False`;
   - after the release: `in _tasks=False, task.done=True, runners=0, terminal=True`.
   So both waiters return only after the terminal write, after the entry left `_tasks`, and after the runner left `_runners`.
4. **Why the test is stale.** Commit 2760c06e (1122c round 1, Sonnet F2) moved `self._tasks.pop(run.job_id, None)` from the end of `_run_job` into the `finally` of the new `_run` wrapper, so a runner stays in `_tasks` through its stage release and terminal write (`generation_pipeline.py:3460-3469`; the docstring says so). That is pinned the other way by `tests/unit/test_task_wait_no_spin.py:219-223` (`runner = service._tasks[job_id]; assert job_id in service._finishing` while the runner releases). The A2 test (from 643c06ce) and the comment at `generation_pipeline.py:2123-2124` ("a task leaves `_tasks` when its stage work ends, before its terminal write, so idling and closing wait on this set instead") still describe the pre-1122c ordering; 1122c did not update either. The CI shard that ran the A2 test failed on 1122c's ordering, not on a waiter bug.
5. **Exact await ordering today (no early return possible):** `_run` -> `await _run_job` (stage work, release, terminal write) -> `finally: _tasks.pop; _finishing.discard` -> task done -> done callbacks in registration order: `_runners.discard` (registered in `_start_runner`), then the `asyncio.wait` wake-up of the waiter. A waiter is released only by the task's completion, so it cannot see a pending `_run`.

### Unknowns

- Whether another test in the repo still asserts the pre-1122c ordering: grep of `service._tasks` in `test_generation_resume_pipeline.py`, `test_task_wait_no_spin.py`, `test_generation_pipeline*.py` found only line 1547 as stale (the others at `test_task_wait_no_spin.py:112, 219, 223, 245, 270` agree with 1122c). Other test files that import `generation_pipeline` are checked by the importer suite.
- Not measured: the exact CI scheduling; the failure needs no timing, it is a static precondition.

### Questions (ranked)

1. **Which ordering is the contract?** Proposal: the 1122c one (a runner stays in `_tasks` until its terminal write; this is what `cancel()` relies on, `generation_pipeline.py:2626-2640`, and what the no-spin tests pin). Then the production waiters need no change and the A2 test is corrected. The alternative (restore the pre-1122c pop before the terminal write) would undo Sonnet F2 and fail `test_task_wait_no_spin.py:219-223`.
2. **Is a test-only plus comment-only fix acceptable?** I could not find a production defect: `wait_idle`/`aclose` already return after the terminal write and the removal from `_tasks` (measured, point 3). I will not change production behaviour to satisfy a stale assertion, and I will not claim a waiter fix that was not needed.
3. **Keep `_runners`?** Proposal: yes, unchanged; it keeps the waiters off `_tasks` (a runner could in principle leave `_tasks` through another path) and the test name still holds.

### Plan (about 12 more tool calls)

1. Test (`tests/unit/test_generation_resume_pipeline.py::test_a2_...`): replace line 1547 by the 1122c precondition (`job_id in service._tasks and job_id in service._finishing` at the gated terminal write) and add, after the waiter returns, `job_id not in service._tasks`, `job_id not in service._finishing`, `not service._runners` (the contract "return only after the terminal write and the removal from `_tasks`"). Fix the docstring. No sleep is added beyond the existing 0.05 s the test already has; no poll, no skip.
2. Source, comments only: `generation_pipeline.py:2123-2124` (the `_runners` comment) to the 1122c ordering. No behaviour change, so no mutant on production logic is needed for the fix itself.
3. Class sweep, measured (no edit unless a gap is found): waiters over task sets in `generation_pipeline.py` (`aclose` 2252-2267, `wait_idle` 2308, `cancel` 2626-2640, stage waits 3457, 5007, 5554, 5559; `_concluding` events 2270, 5194-5200) and `qwen_client.py` (`_cleanup_tasks` 1835-1838, drain 1957-1966); every removal from such a set: `_tasks.pop` (3468), `_runners.discard` (done callback), `_finishing.discard` (3469), `_concluding` delete (5199-5200, after `done.set()`), `_cleanup_tasks.discard` (done callback). For each: waiter, removal point, whether a waiter can return before the owner's last write.
4. Mutants (3-5, scratch copy of the changed files, focused: the A2 test and `test_task_wait_no_spin.py`): (a) `wait_idle` returns without awaiting; (b) `_run` pops `_tasks` before `_run_job`; (c) `_run` skips `_finishing.discard`; (d) `aclose` skips `_await_unowned(self._runners)`; (e) `_runners.discard` callback removed.
5. Checks: 50 repeats of the 2 nodes and 50 of `test_task_wait_no_spin.py` (each one foreground command through the slot limiter, `-n 2`); the A2 file, `test_task_wait_no_spin.py` and the importers of `generation_pipeline.py` in one command; Ruff format/check and mypy on the changed files; scratch removed.

### Finish line

The 2 nodes pass 50 of 50; the no-spin tests pass; no sleep/poll/skip added; Ruff and mypy clean; mutants killed with the count quoted; class-sweep table filled with measured dispositions; change left in the worktree.

## Steps (PM rulings applied: 1122c ordering is the contract; test and comment fix; `_runners` kept)

1. **Test** (`test_generation_resume_pipeline.py::test_a2_...`): the stale line `assert job.job_id not in service._tasks` became `assert job_id in service._tasks and job_id in service._finishing` at the gated terminal write; after the waiter returns it now asserts `runner.done()`, `job_id not in _tasks`, `job_id not in _finishing`, `not service._runners` (stronger than before: the old test never checked the registries after the return). Docstring and comment updated. The 0.05 s wait and `assert not pending.done()` already existed; no sleep, poll or skip added.
2. **Source, comment only** (`generation_pipeline.py` `_runners` comment, 3 lines): states the 1122c ordering. No behaviour change.

### Class sweep (waiter / removal / can the waiter return before the owner's last write?)

| Waiter | Owner removal | Disposition (measured by reading the code, A2 probe and the mutants) |
|---|---|---|
| `aclose` -> `_await_unowned(_runners)` | `_runners.discard` done callback | ok: released only by task completion, which follows the terminal write (`_run` `finally`) |
| `wait_idle` loop -> `_await_unowned(_runners)` | same | ok (probe: returns after the write, `_tasks` and `_runners` empty) |
| `cancel` -> `_await_unowned((task,))`, `_concluding` event, then owner wait on `_tasks.get` | `_tasks.pop` in `_run` `finally` (after the write); `_conclude` `done.set()` then delete | ok: `_tasks` pop is last, pinned by `test_task_wait_no_spin.py:219-223` |
| stage waits over own stage tasks (`gather`, `asyncio.wait`) | stage tasks are local to the runner | ok: not a cross-owner wait; unchanged |
| `qwen_client` `_track_cleanup` / drain | `_cleanup_tasks` done callback; drain snapshots and `asyncio.wait`s pending, retrieves exceptions | ok: no early return, pinned by the no-spin drain tests |
| Stale test or comment that still states the pre-1122c ordering | n/a | **found and fixed**: A2 test line and the `_runners` comment; a grep of `service._tasks` in the resume, no-spin and `test_generation_pipeline*` files found no other |

### Why the 1122c targeted suite missed this file (lesson)

Read from `tasks/R3_CI_HANG_LIFE01_TASK.md`: the 1122c round 1 (2760c06e, which moved the `_tasks` pop) ran `test_task_wait_no_spin.py` + `test_generation_correction_stage.py` + `test_generation_correction_lifecycle.py` + `test_qwen_client.py` + `test_auto_reference_reader_inventory.py` (215 passed). `test_generation_resume_pipeline.py` was not in that set. The wider group (failures, resume_pipeline, degraded, attempt2/3, deliverable, batch_dispatch, concept_selection: 445 passed) had been run in the step before the pop was moved and was recorded `not_run` for round 1 on the reasoning that the round "changed only the wait helper, the `_run` wrapper and `drain_cleanup`". The `_run` wrapper change altered the registry ordering that the A2 test asserts, so that reasoning was wrong. Prevention: when a change alters registry or ordering semantics (`_tasks`, `_finishing`, `_runners`), run every test file that references those names (`grep -l "service._tasks\|_finishing\|_runners" tests`) rather than the files near the change.

### Checks (numbers)

- Reproduction before the fix: 2 failed in 6.93 s (Step 0). After: the 2 nodes pass.
- 5 mutants on a scratch copy (`.tmp/fix1122e/mroot`), each run with the A2 node and `test_task_wait_no_spin.py`, `-x`: (a) `wait_idle` returns at once: killed (A2 `[wait_idle]`); (b) `_tasks`/`_finishing` popped before `_run_job`: killed (A2 `[wait_idle]`); (c) `_finishing.discard` skipped: killed (A2 `[wait_idle]`); (d) `aclose` skips the runner wait: killed (A2 `[aclose]`); (e) `_runners.discard` callback removed: killed (A2 `[wait_idle]`). 5 of 5 killed; none survived.
- 50 repeats, `-n 2`, scratch parametrizing plugin (each repeat its own item): A2 nodes 100 passed in 21.25 s; `test_task_wait_no_spin.py` 900 passed in 134.69 s. (A first attempt with a plugin that duplicated item objects gave `KeyError: 'tmp_path'` on 9 of 100; that is the plugin reusing one item, not the test: with distinct items 100 of 100 passed, and 10 repeats in one process with `-n 0` passed 20 of 20.)
- Importers of `generation_pipeline` (62 test files incl. A2 file and no-spin file), one command, `-n 2`: 3065 passed, 2 skipped (Windows open-file), 3 failed, 2 collection errors, 435.76 s. Failures: `test_generation_correction_adapter.py::test_spy01_...`, `::test_exp01_...`, `test_generation_pipeline_gemini.py::test_the_committed_profile_refuses_the_labelled_reader_stamp`; errors: `test_int_ceilings.py` (AttributeError at import). Attribution: the same two adapter failures and the `test_int_ceilings.py` errors reproduce with the HEAD versions of the two changed files in the scratch copy (so they are not from this change; `test_int_ceilings` and the store/ledger setup issues were already seen in the 658 work). The Gemini reader-stamp test fails in the scratch copy with a different message (`Gemini call ledger path is outside project storage`, a root-containment effect of the copy), so its attribution to HEAD is not clean; it reads a committed profile and the 649 store, not the runner registries. Label: not caused by this change by inspection, not proven on a HEAD worktree.
- `ruff format --check`: `2 files already formatted`; `ruff check`: `All checks passed!`. mypy: no error in `generation_pipeline.py`; one error in the test file at line 385 (`resume_job` assignment, `type: ignore[method-assign]` code mismatch), a line this change did not touch.
- `not_run`: the full suite (decision 651); Windows/Ubuntu CI (PM).

### Handoff

- Current status: A2 test corrected to the 1122c ordering, `_runners` comment corrected, left uncommitted in the worktree; scratch removed.
- What was already done: measured root cause, test and comment fix, class sweep, 5 mutants killed, 50 repeats green, importer suite run with attribution.
- What the next agent must do: PM commits; Ubuntu and Windows CI shard 2 rerun; decide on the three importer-suite failures above (not from this change).
- What must not be repeated: the Step 0 probe, the mutant runs, the 50 repeats; no timeout was widened, nothing was skipped, retried or relaxed.

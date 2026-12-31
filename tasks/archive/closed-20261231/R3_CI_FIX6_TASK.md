> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX6: CI 38823578049 Windows failures and a Windows hang

Role: Sonnet implementer. Worktree branch `r3-ci-fix6-20261016` at `0219df0a`. Requirements: R-254, R-261. Decisions: 259, 269, 375, 382, 388, 390.

## Step 0 (decision 336; read-only inspection only, no edit yet)

### 1. Findings so far (code inspection and logs; nothing run yet)

| # | Failure | Cause (evidence) | Class |
|---|---|---|---|
| 1 | `test_only_the_label_function_names_passed_in_the_source_tree` reports `wp8_live_io.py:386` | Line 386 is `DeliverableLabel(label, tuple(reasons), tuple(unmet))` inside `_check_deliverable` (`wp8_live_io.py:361`). It is a **reader**: the live client re-validates a server receipt label and never decides a pass. The test already has a documented hand-kept reader table `READERS` (`test_deliverable_label.py:382`) for `correction_jobs.py`, `generation_http_client.py`, `generation_pipeline.py`; `wp8_live_io.py` is missing from it. | Missing reader entry; the source is correct. |
| 2 | `test_only_a_model_failure_is_recorded_and_escalated[hanging_call-timeout-work_deadline-True]` reason `enhancer_shutdown_timeout` | Real race in `prompt_enhancement.py:_local` (1065-1086). The inner `timeout_at(work_deadline)` (0.4 s) and the outer `timeout_at(shutdown_deadline)` (0.45 s) are only `cleanup_seconds` = 0.05 s apart. When one event-loop stall (Windows timer tick about 15.6 ms, or a loaded runner) makes both timers due in the same loop iteration, both call `task.cancel()`. The inner `Timeout.__aexit__` then sees `uncancel() > cancelling` and re-raises `CancelledError` instead of `TimeoutError`; the outer one converts it, `timer` is still `none`, `entered` is set, so the reason becomes `enhancer_shutdown_timeout`. A model that ran out of time first is mislabelled as an infrastructure overrun, and it is neither recorded nor escalated. This is **not** a test-only timing assumption; the same stall can happen in production. Always-image B2 (`0e51c059`, `fcf620a4`) touched this file; I will check by `git log -L` whether it changed the cause (hypothesis: it did not, since the timers and `timer` logic come from GEN-ENHANCE-DEADLINE a1-a3). A sibling test was already widened for this on a loaded runner (`test_..._keeps_its_label_when_the_cleanup_overruns...`, line 1263) without fixing the cause. | Real ordering defect (hypothesis, to reproduce deterministically before the fix). |
| 3 | `test_ensure_store_instance_keeps_a_valid_hold_and_replaces_a_released_one` `ServiceInstanceConflictError` at `store_instance.py:138` | The test takes the store in a child process (`_holder`), kills it at the `with` exit, then calls `ensure_store_instance` **immediately** (line 343). The tmp_path is per test (`tmp_path / "store"`), so no sharing with another test. The sibling `test_a_killed_holder_never_strands_the_store` already polls (10 s bound) because Windows releases a killed process's `LockFileEx` lock late; this test lacks that poll. `_reusable()`/release detection in-process is correct (the test's own `hold.release()` and the in-process checks passed). | Test timing assumption that Windows breaks; label: assumption until reproduced (LockFileEx release latency is stated by the sibling test's comment, not yet verified in a Microsoft document; no network allowed). |
| 4 | Shard 4 hang | `win4.log` is `-q` dots (no test names). Output stops at 96% (00:28:08); the job was cancelled 00:57:02 (90 min `timeout-minutes`, job started 23:26). `cpu-ci.yml:156` runs the first pass with `-n 2 -m "not serial_lifecycle"`; the hang is in that pass (no `[100%]`). Shard 4 also shows an `F` at 68% (23:59:58) that no summary reported (the run was cancelled); I will find which test it was. Both logs show 4-13 minute stalls with no progress (win4 00:01 to 00:14, win3 00:04 to 00:08), so the runner itself was heavily contended. Files are assigned alphabetically within a shard, so the tail files are `test_vast_kit`, `test_vlm_runtime`, `test_warm_resources`, `test_wp12_a2_profiles`, `test_wp13_phase_c_runbook`, `test_wp8_*`, plus `test_b3_cluster_smoke`. Candidates from that list that start subprocesses, servers or locks: `test_vast_kit`, `test_warm_resources`, `test_vlm_runtime`, `test_wp13_phase_c_runbook`, `test_b3_cluster_smoke`. Not yet proven. `pytest-timeout` is **not** installed (`pip list`: pytest 9.1.1, asyncio 1.4.0, cov 7.1.0, xdist 3.8.0), so no per-test timeout is available locally. | Unknown; to be found. |
| 5 | Durations | win3: first line 23:26-ish start to `[100%]` at 00:24:39 (about 58 min wall, 56 min reported). win4: 90-min cancel, 23:26:33 start. Both have long stalls that look like runner contention, not test time. To be computed per shard from the log time stamps and the `--durations` block of win3. | Report only (decision 390: no shard count change). |

### 2. Unknowns and failure modes

- Reproducing the same-tick double-timeout deterministically on Windows (block the loop with a synchronous sleep longer than `cleanup_seconds` while the call hangs). If it does not reproduce, I fall back to a reasoned proof with the exact `Timeout.__aexit__` code of Python 3.12.10 (read from the installed stdlib, not memory).
- The fix for 2 must not turn a real hanging teardown (calls done, cleanup overruns) into a `timeout`: the existing `cleanup_deadline` and `hanging_teardown` sweep rows must stay green.
- The hang may only occur under xdist and CI load; a local run of the suspect files may pass. Then I report candidates with evidence, and propose a per-test timeout only as a diagnostic (not installed, so not added).
- Hooks and docs that read the touched files: the hand-kept `READERS` table is test-owned; `docs/note` index only if I add a note.

### 3. Questions (ranked; each has a proposed answer, no blocking)

1. Fix 1 by adding `"wp8_live_io.py": frozenset({"_check_deliverable"})` to `READERS` (the documented exemption)? **Proposed: yes**; the comment says a new reader "is added here by hand" after a reviewer decision, so I ask the reviewer to confirm. The function builds no literal pass and the existing negative controls still catch a rogue writer there.
2. For 2, fix the source in `_local` (when the outer timeout fires with the calls unfinished and `loop.time() >= work_deadline`, the work deadline decided first, so `timeout`/`work_deadline`), plus a deterministic tracked test that holds the loop past both deadlines? **Proposed: yes**; this is a bug-class fix (same-tick timer race), and I also sweep sibling forms (startup overrun, `lease_deadline`, cancelled).
3. For 3, poll with the same bounded loop as the sibling test, extracted into one test helper both tests use? **Proposed: yes**; the poll has a 10 s bound and a failure after it still raises (not hiding a stuck lock).
4. For 4, may I run the five suspect files on this machine through `test_slot` with a hard wall-clock limit from the slot command (a `timeout` wrapper started and stopped by me by PID)? **Proposed: yes**; I stop what I start.
5. Is a CI-side change (for example `timeout-minutes`, `--timeout`) out of scope? **Proposed: yes**, report only (decision 390 forbids changing shard counts; the workflow file is not in the brief's scope).

### 4. Plan and finish checks

Configuration impact: **None**. Reasons: fix 1 and 3 change tests only; fix 2 changes the order in which two already-configured deadlines (`timeout_seconds`, `cleanup_seconds`) decide a label and adds no value, default or literal; fix 4 depends on the cause and is re-stated here if it needs a value. Every retained literal in the changed path is classified `test-only` (poll bound, loop-block seconds) or already `configurable`.

Steps:

1. Task file steps below; probe dir `<worktree>/.tmp/ci-fix6/` (shard4.txt already written there; the logs stay).
2. Fix 1 (`READERS`); run `test_deliverable_label.py`.
3. Fix 2: reproduce, fix `_local`, add the deterministic test, sweep siblings; run `test_r3_gen_enhance_deadline.py` and `test_prompt_enhancement*` neighbours.
4. Fix 3: poll helper; run `test_store_instance.py`.
5. Fix 4: count tests per tail file (`--collect-only` through the slot), run the suspects, identify the hang and the `F` at 68%, fix at the root or report candidates.
6. Shard duration report from the two logs.
7. Checks once on the final bytes: ruff, ruff format --check, flake8, mypy (win32 and linux); 3-6 mutants on a scratch `src` copy (candidates: the `loop.time() >= work_deadline` comparison, the reader-table entry, the poll deadline, any fix 4 line); the neighbour tests of every changed file; every failing test through `tools/agent-workflow/test_slot.py` with `-o pythonpath=<worktree>/src`.
8. Clean the probes under `.tmp/ci-fix6/` (keep the two logs); stop anything I started.

Done check: the three tests pass locally on Windows through the slot; the hang is fixed or its candidates are reported with evidence; no weakened assertion; lint, type and mutant results quoted exactly in the final report with `not_run` reasons.

## PM decisions (Step 0 answers, all proposals approved)

1. Add `wp8_live_io.py` `_check_deliverable` to `READERS`; a fresh reviewer confirms it afterwards.
2. Fix the same-tick race in `_local` as a bug class: reproduce first, keep `cleanup_deadline` and `hanging_teardown` rows green, sweep siblings (startup overrun, `lease_deadline`, cancelled); do not widen the loaded-runner sibling test; say whether its earlier widening became unnecessary.
3. One shared bounded poll helper (10 s); a failure after the bound still raises.
4. Run the suspects with a hard wall-clock limit, stop only what I started by PID; also find the unreported `F` at 68% in shard 4.
5. No CI-side change; report only. **Superseded by decision 6.**
6. **PM decision pending user review (reversible), faulthandler:** the hang is on both OSes, so the Linux leg names it. `tests/conftest.py` refuses a positive `faulthandler_timeout` only on `sys.platform == "win32"` (the rule is `tests/support/pytest_safety.py::faulthandler_timeout_refusal`; Linux has no CPython 3.12.10 crash); `-X faulthandler` stays everywhere. `test_pytest_safety.py` covers both cases (win32 refused with the unchanged message, linux accepted; the real-pytest subprocess test follows the host platform). `.github/workflows/cpu-ci.yml` adds `-o faulthandler_timeout=900` through `@stall`, empty on Windows (same `$IsWindows` form as `@cov`), to both Ubuntu passes. Lesson added to `tasks/LESSONS_LEARNED.md`. `tasks/AGENT_BRIEF_FOOTER.md` rule 6 is untouched: agents still never use the timer locally.

## Steps

- Step 1: fix 1. Added `wp8_live_io.py: {"_check_deliverable"}` to `READERS` (`test_deliverable_label.py`). The test passes (104 passed); the CI-FIX5 refusal tests are untouched.
- Step 2: fix 2. Reproduced the CI symptom deterministically with a new test (`test_a_loop_stall_past_both_deadlines_keeps_the_first_deadline_that_ran_out`, one blocking `time.sleep` of 0.6 s longer than the 0.4 s window plus the 0.05 s reserve). The cause is as written in Step 0 (both timers cancel the task in one loop iteration; the inner `Timeout` re-raises `CancelledError`, the outer one turns it into the shutdown reason). Fix in `prompt_enhancement.py:_local`: the outer `except TimeoutError` labels `timeout`/`work_deadline` when the context was entered and the calls neither returned (`calls_done`) nor raised (`calls_failed`); a failed call followed by a hanging teardown, a hanging teardown after successful calls and a startup overrun keep their infrastructure reasons (3 sibling rows in the same test; `cancelled` keeps its existing test). Always-image B2 did not cause it (the timers and `timer` logic date from GEN-ENHANCE-DEADLINE a1-a3). The earlier widening of `test_a_work_deadline_timeout_keeps_its_label_when_the_cleanup_overruns_its_reserve` (0.5/3.0 s) is now unnecessary because the race is closed in the source; I did not touch it or re-run it at 0.2/0.4 s (`not_run`, reasoned only).
- Step 3: fix 3. The test took the lock right after a killed child (Windows frees a dead process's lock late; the sibling test already polled). The same bug class was in four more tests (release then take at once). One helper `_wait_until_released` (bound `RELEASE_LATENCY_SECONDS` = 10 s, test-only) now runs at the exit of `_holder`, so every use is covered; a lock still held after the bound raises (new test `test_the_release_poll_still_refuses_a_store_that_stays_held`). The sibling `test_a_killed_holder_never_strands_the_store` now relies on it and asserts the lock is free by a probe. Not reproduced locally (the latency is load dependent); the cause is an assumption backed by the sibling test's comment.
- Step 4: fix 4 (see Hang analysis below): not reproduced; candidates reported; no source or CI change.
- Step 5: checks (below).

## Hang analysis (fix 4 and the shard report)

Evidence, all from `.tmp/ci-fix6/win4.log` and a faithful rebuild of CI's shard 4 (the `a1d69f85` test tree via `ci_test_shard.py --test-root`; the file counts match CI: shard 3 = 152, shard 4 = 153; `--collect-only -m "not serial_lifecycle"` gives 9972 tests, and 9576 done at "96%" confirms the count):

- The hang is in the first pass (`-n 2`); no `[100%]` line. The last printed row ended at 9576 of 9972 at 00:28:08; **the last line, 69 dots, appeared at 00:56:57, 5 s before the cancel**. Windows pwsh prints a native command's output by whole line, so the dots of a partial row only show at the pipe's end. That means at most 69 more tests completed after 00:28, and the other 327 never ran, so the second worker was stuck too, or it had finished the few tests left to it while the first held its queue (xdist load scheduling gives each worker a queue and does not take tests back).
- The unreported `F` was at completion index 6795, in the `test_ocr_*` files (`test_ocr_server`, `test_ocr_service`, `test_ocr_supervisor`, `test_ocr_text`, `test_ocr_worker_wire`, then `test_openai_embeddings`); the xdist completion order differs from the collection order by up to a queue length, so the exact test is not identifiable from a `-q` log without names. Most likely a real-subprocess OCR supervisor test under the loaded runner. No `-rfE` summary exists because the job was cancelled first.
- Row stalls: 774 s ending at index 6912 (the same OCR / `test_openai_embeddings` region, 13 min) and 209 s / 135 s at 9432-9576 (`test_windows_identity_binding`, `test_wp12_*`); then very fast bursts, so part of the pattern is runner line buffering and part is a slow runner.
- Local runs on this Windows machine, `-n 2 -m "not serial_lifecycle"`, no timeouts hit: tail files `test_vlm_identity`, `test_vlm_runtime`, `test_warm_resources`, `test_windows_identity_binding`, `test_wp12_*`, `test_wp8_contracts`, `test_wp8_dependencies`, `test_wp8_evaluation`, `test_wp8_grounding`, `test_wp8_report`: 674 passed in 229 s. `test_ocr_supervisor` + `test_openai_embeddings`: 109 passed in 16.5 s. `test_sam3_service`, `test_r3_sqlite_p2_fix1`, `test_requirement_planner`, `test_r3_memory_hooks_tools`, `test_r3_e2e_yield_licences`: 830 passed in 42 s.
- **Candidates (not proven):** (1) `tests/unit/test_ocr_supervisor.py::test_a_hard_killed_front_does_not_leave_a_busy_worker_behind` (`front.stdout.readline()` at line 825 has no deadline; a probe that never prints `WORKER` blocks it forever), plus the other real-worker tests in `test_ocr_supervisor.py`; (2) the runner itself (hosted 2-core Windows, tests at 2-3 s each in rows of 72). `pytest-timeout` is not installed (`pip list`: pytest 9.1.1, pytest-asyncio 1.4.0, pytest-cov 7.1.0, pytest-xdist 3.8.0), so I added no timeout.
- **Diagnostic proposals (no CI change made):** run the shard with `-v` (or `-o console_output_style=classic`) and `-rfE` on Windows so the log names the running test and the line is flushed per test; or, once the PM approves a dev dependency, `pytest-timeout` with a per-test limit as a diagnostic only.

Shard durations (decision 390, shard count unchanged):

| Shard | First pytest pass | Note |
|---|---|---|
| Windows 3 | 55:54 (3354 s, 11950 passed, 28 skipped; test step 23:28:43 to 00:24:39) | the failure exit skipped the `serial_lifecycle` pass, so its duration is unknown |
| Windows 4 | 59 min to 96% (23:29:02 to 00:28:08); cancelled at 90 min | tail 396 tests not run |

Is 90 minutes enough once the hang is fixed? **Not proven.** A healthy shard needs about 56-66 min for the first pass plus the unmeasured `serial_lifecycle` pass (62 tests deselected in shard 4) and about 3 min of setup; that leaves about 20 min for the second pass, and I have no log of it. The margin is thin on a runner with 4-13 min stalls. Recommendation: rerun the Windows shards once and read the `--durations` and the second-pass time before deciding; no shard-count change.

## Checks (each run once on the final bytes)

- Tests (Windows, through `test_slot.py`, `-o pythonpath=<worktree>/src`): `test_store_instance.py` + `test_deliverable_label.py` + `test_r3_gen_enhance_deadline.py`: 262 passed, 2 skipped (the two skips are existing Windows skips). Neighbours of `prompt_enhancement.py` (`test_generation_degraded`, `test_generation_enhancement`, `test_prompt_enhancement_modes`, `test_vlm_selection`, `test_vlm_selection_a2`, `test_claude_escalation`, `test_generation_pipeline_runtime`): 632 passed. Source-scanning gates (`test_config_effect_gates`, `test_config_key_effect`, `test_json_depth`): 224 passed.
- `ruff check src tests scripts`: `All checks passed!`. `ruff format --check src tests scripts`: `1055 files already formatted`. `flake8` on the 4 changed files: no output (clean); not run on all of `src tests`. `mypy` (win32): `Success: no issues found in 330 source files`. `mypy --platform linux`: `Success: no issues found in 330 source files`.
- Mutants (scratch copy, `PYTHONPATH` and `-o pythonpath` at the scratch `src`), all KILLED: M1 drop `calls_failed` from the guard; M2 ignore `entered`; M3 disable the same-tick branch; M4 `calls_done` never set; M5 reader entry names another function; M6 release poll never refuses.
- Not run: the second (`serial_lifecycle`) pass, the Ubuntu leg, the full suite (worktrees never run it), the sibling test at 0.2/0.4 s. No Ubuntu failure was forwarded to me.

## Configuration audit

Configuration impact: **None**. `prompt_enhancement.py` changes only the order in which the existing `timeout_seconds` and `cleanup_seconds` decide a label; no value, default, literal or path is added. Literals in the changed path: `"timeout"`, `"work_deadline"` (already-existing label vocabulary, `protocol-bound`); test-only: `RELEASE_LATENCY_SECONDS` = 10.0, `STALL_SECONDS` = 0.6, `STALL_START_SECONDS` = 0.05 (`test-only`). Override and refusal tests of existing configuration are unchanged; the new refusal test is `test_the_release_poll_still_refuses_a_store_that_stays_held`.

## PM notes

- Fix 1 needs the fresh reviewer's confirmation (PM decision 1).
- Changed files: `src/image_correction/prompt_enhancement.py`, `tests/unit/test_deliverable_label.py`, `tests/unit/test_r3_gen_enhance_deadline.py`, `tests/unit/test_store_instance.py`, this task file. No docs changed (no behaviour contract or setup text is affected; the label order was undocumented).

## Follow-up step (PM second round; done)

PM asks: (1) sweep `tests/` for unbounded waits on a child, pipe, queue or socket and bound each (clear failure, kill only what the test started, never skip), record file:line old -> new, report product-code waits unchanged; (2) add `-o faulthandler_timeout=900` to `.github/workflows/cpu-ci.yml`; (3) run changed tests once through the slot, ruff/format/flake8/mypy once. PM note: Ubuntu shard 4 also hangs at 96%; suspect a CI-vs-laptop environment difference; reproduce by masking GPU etc. for my own process only.

- **PM step 2 is NOT done, on purpose.** `tests/conftest.py:47` raises `pytest.UsageError("faulthandler_timeout must be <= 0 ...")` for any positive value (delayed `dump_traceback_later` timers crash Windows CPython 3.12.10; proven by `tests/unit/test_pytest_safety.py`; brief footer rule 6; LESSONS_LEARNED 2026-10-08/09). `-o faulthandler_timeout=900` would abort every CI pytest run at configuration. Needs a PM/user decision (alternatives: an external step-level watchdog; relaxing the guard per platform with the user's approval).
- **Ubuntu evidence (`ubu4.log`):** same printed row as Windows, 9576 of 9972 done (133 rows of 72), last row 00:01:02, cancelled 01:26:58. Ubuntu `F` at completion index 8586 (`test_r3_sqlite_p2_fix1.py` region). Cleanup orphans: pids 2293, 2294, 2297 (pytest and two workers) and 6129 (a later python child, probably a test's own subprocess). The stall is deterministic across OS.
- **Tail inspection:** the last 396 tests are `test_wp8_contracts/dependencies/evaluation/grounding/report`; none uses subprocess, socket, thread or sleep (grep) and all pass locally. xdist load scheduling gives each worker a queue, so the stuck test is the first unfinished one of the stuck worker's queue and cannot be named from a `-q` log.
- **Local reproduction result (no hang):** the whole rebuilt CI shard 4 (9972 tests, `-n 2 -m "not serial_lifecycle" -X faulthandler`, every `CLAUDE*`, `ANTHROPIC*`, `CODEX*`, `CUDA*`, `GIT_TERMINAL*` variable removed for that process only, `CUDA_VISIBLE_DEVICES=""`, `TEMP`/`TMP` and `--basetemp` under the project, no `.secrets/` use) ran to the end in 20:31: 9943 passed, 27 skipped, **2 failed**, passing 96% without a stall. The environment masks tried (no GPU, no Claude/Anthropic variables, project-local temp) therefore do not explain the CI stall; no stuck test was found. What the log does not exclude: a CI-only condition (a 2-core runner under `-n 2`, a missing binary, network). The slowest tests (`--durations`) are 68 s (`test_auto_reference_one_door`), 46 s, 46 s, 32 s, then the 20-27 s nested-pytest tests (`test_b3_tls_qualifier`, `test_language_tables`, `test_json_depth`, `test_auto_reference_authority`); every nested subprocess there has `timeout=60`.
- **The 2 local failures were a real timing defect, now fixed:** `test_support_preview_attempt2.py::test_real_route_timeout_rewrite_reaches_real_composer_without_sam[*-0.8-interaction-images]` raised `ValueError: support assembly SAM timeout is invalid` (`support_assembly.py:384`). The test started its 0.8 s support budget (`time.monotonic() + remaining`) before building the preview and request, so on a loaded machine the budget was spent before the route ran (it passes alone, 16 of 16). Fix: the budget now starts immediately before `executor.execute(context)` (comment cites this task); the assertions are unchanged. The file passes (42 passed). This is probably the unreported `F` of the Windows shard 4 only if CI was equally loaded; not proven.
- **Sweep result.** New helper `tests/support/bounded_io.py` (`bounded`, `bounded_readline`, `bounded_read`; 120 s `PIPE_DEADLINE_SECONDS`, `test-only`): the read runs on a daemon thread and `pytest.fail("<what> did not arrive within N s")` follows a miss; the caller's `finally` kills the child it started, which ends the thread at end of stream. Own tests: `tests/unit/test_bounded_io.py` (value, error propagation, deadline miss, a real silent child). Changed sites, old -> new:

  | file:line | old | new |
  |---|---|---|
  | `test_ocr_supervisor.py:825` | `front.stdout.readline()` | `bounded_readline(front.stdout, what="the OCR front's WORKER line")` |
  | `test_editor_process.py:201`, `test_sam3_process.py:154` | `process.stdout.readline().split()` | `bounded_readline(..., what="the owned interpreter's pid line")` |
  | `test_gpu_lease.py:182`, `test_store_instance.py:141` | `child.stdout.readline()` | `bounded_readline(...)` for the `held` line |
  | `test_windows_atomic_job_launch.py:827,868,910` | `stdout.read(4)` / `readline()` x2 | `bounded_read` / `bounded_readline` |
  | `test_qwen_smoke.py:732,737` | `child.stdout.readline()` x2 | `bounded_readline(...)` |
  | `test_vast_host_runtime.py:1917` | `process.stdout.readline()` | `bounded_readline(...)`; a miss `killpg`s the group the helper started (Linux-only test) |
  | `test_gemini_reference_smoke.py:1595,1671`, `test_ocr_live_round.py:455` | `child.wait()` / `done.wait()` | `wait(timeout=60)` in `try`, kill + `wait(timeout=10)` in `finally` |
  | `test_claude_escalation.py:942` | `child.communicate()` | `communicate(timeout=30)` |
  | `test_correction_deliverable.py:443` | `threading.Barrier(2)` | `threading.Barrier(2, timeout=30)` |

  Read and left unchanged (already bounded, or a labelled double): `test_auto_reference_a8.py:63,90`, `test_gpu_ledger.py:766` (queue lines read with a timeout), `test_b3_wire_ownership.py:172,183`, `test_b3_wire_lifecycle.py:280,291,821` (`peer.settimeout(5)`, `server.settimeout(10)`), `test_flux2_private_http.py:906` (select 5 s) and `:2087` (`reader.join(timeout=5)`), `test_windows_atomic_job_launch.py:239` (fake kernel), `test_vast_host_runtime.py:1005` (socket timeout 10), `test_gpu_lease_protocol.py` and `test_warm_resources_shared_gpu.py` (`join(timeout=10)`, `Barrier(timeout=10)`), `test_flux_global_route.py:238` (the jobs' gate acquire has a 5 s deadline), `test_auto_reference_dispatch_cost.py:241` (a pure call), `test_artifact_publish_race.py`, `test_knowledge_external_qualification.py`, `test_loopback_composition_security.py`, `test_candidate_coordinator.py:1307` (barriers with timeouts), `test_gemini_call_ledger.py`, `test_sqlite_driver.py` (`Queue.get(timeout=...)`, `join(timeout=...)`), `test_generation_jobs_api.py:285,379` (the gate is set before `wait_idle`). `test_linux_process_ownership.py` `process.wait()`: the project's own owned-process object, whose wait is product behaviour (Linux-only, not run here). Two polling loops (`test_candidate_coordinator.py` `while not context.cancel_requested()`) end when the test requests cancel right after a 1 s `started.wait`; a failure there leaves a worker thread, not a stuck read, so they are reported, not changed. Every other `test_ocr_*` file has no pipe, socket or queue wait.
- **Product-code waits:** none changed. Not searched exhaustively in `src` (the PM asked to report only what the sweep meets); `linux_process_ownership` waits belong to the product object and keep their own bounds.

## Handoff labels

- **Current status:** fixes 1-3 done and checked. Fix 4 (the shard 4 hang on Windows and Ubuntu) is NOT reproduced: the whole rebuilt shard 4 ran to the end locally in 20:31 (9943 passed, 2 failed, now fixed). The unbounded-wait sweep is done (table above, 12 test files changed plus the `tests/support/bounded_io.py` helper and its test). `-o faulthandler_timeout=900` is now added for Ubuntu only (PM decision 6): the conftest guard refuses the timer on Windows only, with tests for both cases (31 passed with `test_bounded_io`; ruff, format, flake8, mypy win32 and linux clean; the workflow parses as YAML, its Ubuntu run is unverified until CI). Nothing is committed.
- **What was already done:** fixes 1-3 with 6 killed mutants (round 1); the sweep; the local shard-4 run; the `test_support_preview_attempt2` deadline fix. Checks on the final bytes: the 13 changed test files plus `test_bounded_io.py`, `test_support_preview_attempt2.py` pass through `test_slot` (808 passed, 4 skipped in the main pass; 142 passed, 18 skipped in the `serial_lifecycle` pass, where editor-process tests skip because the worktree has no project-root `.venv`; 354 passed, 5 skipped after the last lint edits; 42 passed for the preview file); ruff, ruff format, flake8 clean on all changed files; mypy win32 and linux clean (330 files). No product code changed in this round, so no new mutants. Probes are deleted; the four CI logs remain in `.tmp/ci-fix6/`.
- **What the next agent must do:** the PM reads the Ubuntu shard 4 log after the next run (a stall now prints every thread's stack after 900 s); a fresh reviewer confirms the `READERS` entry and the `_local` delta; the PM reruns the Windows shard 4 and, if it stalls again, needs a way to name the stuck test (the `-q` log cannot; `-v` or the watchdog can). The Linux-only changes (`test_vast_host_runtime.py:1917`, the `serial_lifecycle` tests) are verified by the Ubuntu CI only.
- **What must not be repeated:** the diagnosis of failures 1-3; re-running the tail files locally (they pass); a full local shard-4 run (done, no hang); installing `pytest-timeout`; changing shard counts.

## AUTO PROGRESS 2026-10-16T08:34:00+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-ci-fix6):
  - `## r3-ci-fix6-20261016`
  - `M src/image_correction/prompt_enhancement.py`
  - `M tests/unit/test_claude_escalation.py`
  - `M tests/unit/test_deliverable_label.py`
  - `M tests/unit/test_editor_process.py`
  - `M tests/unit/test_gemini_reference_smoke.py`
  - `M tests/unit/test_gpu_lease.py`
  - `M tests/unit/test_ocr_live_round.py`
  - `M tests/unit/test_ocr_supervisor.py`
  - `M tests/unit/test_qwen_smoke.py`
  - `M tests/unit/test_r3_gen_enhance_deadline.py`
  - `M tests/unit/test_sam3_process.py`
  - `M tests/unit/test_store_instance.py`
  - `M tests/unit/test_vast_host_runtime.py`
  - `M tests/unit/test_windows_atomic_job_launch.py`
  - `... 2 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/tests/unit/test_vast_host_runtime.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/tests/unit/test_qwen_smoke.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/tests/unit/test_claude_escalation.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/tests/unit/test_ocr_live_round.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/tests/unit/test_gemini_reference_smoke.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/tests/unit/test_windows_atomic_job_launch.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/.tmp/ci-fix6/repro.ps1`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/tests/unit/test_store_instance.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/tests/unit/test_sam3_process.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix6/tests/unit/test_gpu_lease.py`
- last assistant text: Status: adding the remaining imports and fixing the Linux bash-group spawn helper, which had no deadline.

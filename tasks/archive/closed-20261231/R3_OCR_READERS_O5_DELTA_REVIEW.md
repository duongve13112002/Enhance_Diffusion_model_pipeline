> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-OCR-READERS O5 delta re-review (Claude, fresh reviewer 1 of 2; decision 112 step 4)

Scope: `git diff bea53812 58380a7b`, read-only. Findings under re-review: D1, D2, D3, D10, D4-D9 (Opus) and G1, G2 (= D1), G3 (Gemini). R-254, R-255; decisions 364, 366, 315, 110.

**Verdict: RETURN.** All 12 listed findings are fixed as a class. However, the D6 fix adds a P1 regression (N1): `close()` during an on-demand load hangs forever. It is reproduced, and the same root cause also hangs a two-worker start where one worker fails fast (pre-existing, also P1, reproduced). One fix covers both.

## Step 0 (read-only role; continued without waiting)

- **Unknowns:**
  - whether the D6 cancellation interacts safely with the real supervisor (the D6 test uses `FakeBackend`);
  - whether the Job assignment race and the all-retired lease release are covered by tests;
  - whether the D2 test goes through a real listener.
- **Questions:** none blocking.
- **Plan:**
  1. Read the delta and both first-round reviews.
  2. Run the changed tests once.
  3. Probe the D6 path and its siblings with the labelled fake worker on a scratch copy, comparing `58380a7b` with `bea53812`.
  4. Run at most 3 reviewer mutants.
- **Finish line:** this file, then scratch deleted.

## Evidence run

- **Environment:** canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the worktree `src`. The import origin was asserted as the worktree `src/image_correction/__init__.py`. Every command went through `tools/agent-workflow/test_slot.py`, with TEMP, TMP and basetemp under `<worktree>/.tmp/o5-delta-review/`.
- **Changed tests, run once with `-n 2`:** `test_ocr_server.py`, `test_ocr_service.py`, `test_ocr_settings.py`, `test_ocr_supervisor.py` and `test_ocr_worker_core.py`. Result: **310 passed** in 12.5 s.
- **Reviewer probes:** scratch copy of `src`, `tests`, `configs`, `contracts` and `prompts`; labelled doubles `slow_init_worker.py` (the adapter load sleeps 60 s) and `split_init_worker.py` (the first worker refuses at once, the second keeps loading). The `bea53812` copy was built from `git show` of the 6 changed sources plus `test_ocr_supervisor.py`.

| Probe | `58380a7b` | `bea53812` |
|---|---|---|
| `PROBE_D6_SUP`: supervisor `start()` cancelled 2 s into a 60 s load (close timeout 2 s, start timeout 20 s) | `hung=True elapsed=15.0s blocked_getters=[1]` | n/a (no cancel path) |
| `PROBE_D6_SVC`: `OcrService.close()` 1.5 s into an on-demand load (cleanup timeout 0.5 s) | `hung=True elapsed=15.0s blocked_getters=[1]` | `hung=False elapsed=18.8s blocked_getters=[0]` |
| `PROBE_SIB_START`: two-worker `start()`, one worker refuses at once, one loading | `hung=True elapsed=15.0s blocked_getters=[0, 1]` | `hung=True elapsed=15.0s blocked_getters=[0, 1]` |

Each probe unblocked its stuck thread afterwards (by putting `eof` into the frame queue) so that it could exit.

- **Reviewer mutants** (scratch copy, focused tests, restored after each):
  - **MR1:** `_owned_by_job` always returns true (`ocr_supervisor.py:215`). It **survived** `test_ocr_supervisor.py` (34 passed). See N3.
  - **MR2:** drop `or self._stranded` in `_retire_slot_locked` (`:639`). It **survived** the supervisor and service tests (72 passed). See N3.
  - **MR3:** drop the `OcrBoundary` decrement in `finally` (`ocr_server.py:190`). It was **killed** by `test_ready_counts_a_request_whose_body_is_still_uploading`.
- **Not run:**
  - Ruff, flake8 and mypy: the author's and PM's runs stand (decision 111).
  - Full suite: worktree rule.
  - Linux `prctl`: no Linux host. It was reviewed by reading only; the logic matches `sam3_process_ownership.establish_linux_parent_death`.
  - GPU: excluded by the brief.
  - Rerunning the new tests on `bea53812`: they use new attributes (`Release.reported`, `snapshot()["failure"]`), so they would fail trivially. The author's 17 mutants are the evidence that each test fails without its fix.

## Per-finding status

| ID | Status | Evidence |
|---|---|---|
| G1 P1 (all slots retired: still ready, lease held, requests hang) | **fixed** | All three retire sites go through `_retire_slot_locked` (`ocr_supervisor.py:631-651`). With no strand, the lease is released once, `_lease` is cleared before release (so there is no double release in `_stop_locked`), the `-1` sentinel wakes waiters and the waking passes on (`:561-565`), the code is sticky in `start()` (`:490`), and the service absorbs `failure`, so `/ready` and `/health` answer 503. Every child is reaped before release: each retire path reaps first or strands and returns. A residual sibling with a strand is P3 (N4). The `or self._stranded` guard is untested (MR2, N3). |
| D1 = G2 P2 (killed CUDA busy worker → `cleanup_failed`) | **fixed** | `Release.reported` is set only after a `closed` frame (`:325-327`). `kill_release` is never reported. A nonzero reported figure still fails (test). Widening: an idle CUDA worker that does not answer `shutdown` and is killed is now accepted on its proven exit. That matches `release_proof: process_exit` and the docstring at `:120`, so it is not a regression. |
| D2 P2 (uvicorn `limit_concurrency`) | **fixed** | `limit_concurrency` is removed (`ocr_server.py:357`). `test_signal_routes_answer_json_through_a_real_listener…` uses the exact kwargs that `serve` passes and a real loopback uvicorn, with `cap + 3` idle keep-alive connections and `cap` held requests. M6 is meaningful. P3 doc note: the task file says "backlog and keep-alive timeout bound sockets". `backlog` bounds only the accept queue, so open connections are now bounded only by the keep-alive timeout and the OS (hardening, not a finding). |
| D3 P2 (no Job or parent-death signal) | **fixed** | See the D3 detail below. P3s: N2 and N3. |
| D10 P2 (`share: exclusive` ignored on CUDA) | **fixed** | The refusal by name is in the `OcrSettings` validator (`ocr_settings.py:139-142`), so it applies at config load. No committed CUDA OCR profile uses `exclusive`; the three that do are CPU or VLM. |
| G3 P2 (two admission counters) | **fixed** | The shared `ActiveRequests` object is incremented and decremented in `try/finally`, so it is safe under exceptions and cancellation. `SIGNAL_PATHS` are not counted. `capacity()` uses `max()`. MR3 was killed. `create_task` sits before the `try` (pre-existing, unreachable in practice). |
| D4 P3 (venv case and links) | **fixed** | `casefold` applies at the settings level, and `check_resolved_venv` runs at config resolve and in `_start_locked` before the lease. `ProjectPaths.root` is resolved (`paths.py:114`). |
| D5 P3 (`/health` body) | **fixed** | The body matches the note. 503 carries a `reason` for failed, closed and stranded. |
| D6 P3 (close during load) | **fixed, but regressed** | See **N1 (P1)**. The test uses `FakeBackend`, so the real supervisor path was never exercised. |
| D7 P3 (admission while stranded) | **fixed** | `_require_room` refuses with `cleanup_failed`. |
| D8 P3 (frame bound reason) | **fixed** | The comment is corrected. |
| D9 P3 (stale row) | **fixed** | The task-file row is updated. |

**D3 detail (Windows Job and Linux parent-death):**
- The Job handle is created by `CreateJobObjectW(None, None)`, so it is not inheritable, and the front is never assigned. Kill-on-close therefore cannot hit the front or unrelated processes.
- The handle is closed on a failed `Popen`, on a failed assignment and on a proven reap. It stays open only for a stranded child, where front death then kills it (the desired behaviour).
- A front already inside a Job: a nested Job is created on an empty Job (Windows 8 and later). If the outer Job forbids it, assignment fails and `setup_refused` follows (fail closed). The test passed here.
- The ctypes signatures are the reused `WindowsJob` ones. `die_with_parent` checks the `prctl` return code and compares `getppid` after arming. `_spawn` runs only on the event-loop thread (`:539`, `:613`), so `PDEATHSIG` follows a thread that lives for the life of the process.
- The race with grandchildren (the venv launcher spawning the interpreter before assignment) is detected through `process_ids()`. The real launcher path is exercised: the tests use `.venv/Scripts/python.exe`, which is the launcher.

## New findings

### N1 P1 (regression from the D6 fix; reproduced): cancelling a load leaves two readers on one frame queue, and `close()` never returns while the lease stays held

- **Where:**
  - `ocr_service.py:419-421`: `dispatcher.cancel()`, then `gather(dispatcher)` with no bound.
  - `ocr_supervisor.py:496-497`: `start()` calls `_stop_locked()` on cancel.
  - `:689`: `child.close` for every non-busy child.
  - `:272-274`: `_receive` uses `self._frames.get()` with no timeout.
  - `:225-228`: the pump puts exactly one `eof`.
- **Input:**
  - CPU `ocr` profile (`worker_start_timeout_seconds 20`, `worker_close_timeout_seconds 2`, `cleanup_timeout_seconds 0.5`).
  - The reader is loading on demand (slow-init double).
  - `service.close()` is called 1.5 s into the load.
  - In production this is any SIGTERM, drain-and-close or front shutdown during a cold load longer than `cleanup_timeout_seconds` (10 s in the profiles; the O4 Surya cold first image was 26.9 s).
- **Observed (`PROBE_D6_SVC`):** `close()` had not returned after 15 s, with one thread blocked in `_frames.get()`. The sequence:
  1. Cancellation stops the `gather` but cannot stop the `to_thread` handshake thread, which keeps waiting on `_frames`.
  2. `_stop_locked` calls `child.close`, which sends `shutdown` and becomes a second waiter.
  3. The close watchdog kills the child, and the pump puts one `eof`.
  4. `threading.Condition` wakes the first waiter, which is the handshake thread. `close` waits forever.
- **Consequences:**
  - `start()` never ends and holds the supervisor `_lock` and the GPU lease, because `_stop_locked` blocks before the lease release.
  - The dispatcher never ends, so `close()` (and therefore lifespan shutdown) never returns.
  - The blocked executor thread is joined at interpreter exit, so the front process cannot exit on its own. On a GPU host, the lease is held until someone kills the front.
- **Before this round:** `bea53812` ends the same input in 18.8 s (bounded by the worker start timeout) with no stuck thread.
- **Expected:** close is bounded by `cleanup_timeout_seconds` plus the kill and reap time, and the lease is released after the reap.
- **Bug class:** a single-consumer channel (the frame queue) read by two threads, because a cancelled coroutine does not stop its `to_thread` worker.
- **Siblings probed:**
  - **(a) Pre-existing, P1, reproduced on both commits (`PROBE_SIB_START`):** in a start with `worker_count >= 2` where one worker fails fast, `gather` raises at the first failure while the other handshake threads still read, and `_stop_locked` calls `close` on them. `start()` hangs forever holding `_lock` and the lease. Example: one slot answers `resource_unavailable` while another loads. This is a first-round review miss on unchanged code; per decision 112 it blocks because it is P1.
  - **(b) Reasoned:** a second cancellation during `_replace`'s successor handshake leaves the successor registered with its handshake thread live. A later stop then reaches the same double read.
  - **(c) Clean:** the `run()` cancel path and `_replace` use `kill`/`reap`, which never read frames.
- **Minimal fix (one change closes the class):**
  - In `_stop_locked`, never send `shutdown` to a child whose handshake has not completed. Use `child.kill_release if child.spec.slot in busy or child.worker_pid is None else child.close`. The kill produces the `eof` that ends the handshake thread, so there is one reader.
  - Optionally give `_receive` a bounded `get(timeout=…)` as a backstop.
  - Tests:
    - a real-supervisor service test of close during a slow load, asserting it is bounded and that no thread is waiting on `_frames`;
    - a two-worker start where one worker refuses and one loads, asserting a bounded `start()` failure and the lease released.
  - The two scratch doubles above are ready-made shapes for these tests.

### N2 P3 (reasoned): a lost venv-launcher race at the Job assignment becomes a permanent service fault

- **Where:** `ocr_supervisor.py:302-303`, together with `ocr_service.py:325-326` (`worker_protocol_error` is not in `_TRANSIENT_START_CODES`) and `_replace`, which retires the slot.
- **Input:** the Windows launcher spawns the interpreter before `AssignProcessToJobObject` runs, for example under heavy host load.
- **Observed:** the refusal is correctly fail-closed, but the service then stays `failed` until the front restarts. With `worker_count 1`, a replacement that loses the race fails the instance as `reader_failed`.
- **Expected:** a retryable start, or no race at all.
- **Fix:** spawn suspended and assign before the first instruction (as `WindowsJob.spawn_project_python` does), or retry the start once on this specific refusal.

### N3 P3 (reproduced by mutants): two D3/G1 guards have no test

- **MR1:** with `_owned_by_job` forced true, all supervisor tests pass. The "worker pid outside the Job → `worker_protocol_error`" branch is untested.
  - Test fix: patch `child._job.process_ids` to return `()` before the handshake, and assert `worker_protocol_error` with every process reaped.
- **MR2:** without `or self._stranded`, all tests pass. The guard that keeps the lease while a stranded successor is alive is untested. The path is reachable: the handshake fails, then `successor.kill` returns false (`:624-626`).
  - Test fix: patch `reap` to return false for the successor, and assert the lease is still held and the state is `stranded`.

### N4 P3 (reasoned): with a strand, waiters for a slot still run to their deadline

- **Where:** `ocr_supervisor.py:604-607` (a stranded kill returns without a sentinel) and `:639` (no sentinel while stranded).
- **Input:** `worker_count 1`, a batch fails, and the old worker cannot be reaped while other requests wait in `run()`.
- **Observed:** `/ready` is 503 and new work is refused (D7), but the queued waiters block until `wait_seconds` and answer `request_timeout`. That can take up to the request deadline (1,500 s on the live profiles).
- **Expected:** they are refused by name at once (`cleanup_failed`), like the G1 path.
- **Fix:** when no live slot remains, put the `-1` sentinel even when stranded, and keep the lease.

## Coverage table

| Dimension | Result | Evidence |
|---|---|---|
| Lifecycle: start, stop, cancel, threads | **N1 (P1)**, N4 | probes D6_SUP, D6_SVC, SIB_START |
| Lease: all-retired release, double release, release while alive | clean; guard untested (N3) | `:646-651` clears `_lease` before release; every retire path reaps or strands first; MR2 |
| Windows Job: handles, inheritance, nesting, ctypes, grandchild race | clean; N2, N3 | not inheritable; closed on every exit path; kill-on-close covers only the worker tree; MR1 |
| Linux `PR_SET_PDEATHSIG` | clean (by reading) | return code checked; ppid compared after arming; event-loop-thread spawn; real call `not_run` |
| Admission counter (G3), signal routes | clean | try/finally under cancellation; `SIGNAL_PATHS` exempt; MR3 killed |
| uvicorn (D2) through a real listener | clean | the real-listener test uses the `serve` kwargs |
| `exclusive` refusal (D10) | clean | validator at load; no CUDA profile uses `exclusive` |
| Release evidence (D1) | clean | `reported` set only on `closed` |
| Config (decision 315), retained literals | clean | no new profile value; constants classified in the task file |
| Docs vs code | clean (two P3 wordings) | the note says the boundary counts "from its first body byte" (it counts at ASGI entry) and that `capacity()` "reads the same counter" (it takes `max` of both); `backlog` wording under D2 |
| PM blank line, `ocr_service.py:44` | clean | a `Protocol` stub spacing change only |

## Cleanup

- **Not deleted:** the scratch tree `<worktree>/.tmp/o5-delta-review/` (the scratch copies `copy/` and `base/`, the basetemps and `tmp/`). The `rm -rf` was denied by the permission mode and was not retried. The PM should delete it; it contains no links or junctions.
- No server was started. Probe workers were killed and reaped by the supervisor (each probe unblocked its stuck thread so `reap` could finish).

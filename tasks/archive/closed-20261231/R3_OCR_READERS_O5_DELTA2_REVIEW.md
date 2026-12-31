> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-OCR-READERS O5 fix round 2 delta re-review (Claude, fresh reviewer; decision 112 step 4, last round)

Scope: `git diff 58380a7b d7ab0541`, read-only. Findings under re-review: N1, N1b (P1), N2, N3 (MR1, MR2), N4 (P3) from [R3_OCR_READERS_O5_DELTA_REVIEW.md](R3_OCR_READERS_O5_DELTA_REVIEW.md). R-254, R-255.

**Verdict: ACCEPT.** Both P1 hangs are fixed: every replayed probe finishes in under 1 s and leaves no process, blocked reader, held lock or lease. MR1 and MR2 are killed now. N4 is fixed. The reason for leaving N2 unchanged holds. No regression was found in the changed lines. One new finding, N5, is a nonblocking P3 in unchanged code.

## Step 0 (read-only role; continued without waiting)

- **Unknowns:**
  - whether the `worker_pid is None` guard closes the two-reader race for every timing;
  - whether the marker put-back can loop or duplicate frames;
  - whether every path through `_retire_slot_locked` keeps the lease while a child is stranded.
- **Questions:** none.
- **Plan:**
  1. Read the delta.
  2. Run the changed tests once.
  3. Replay the N1 and N1b probes on a scratch copy.
  4. Run MR1, MR2 and one new mutant.
  5. Reason through the put-back and the lease paths.
- **Finish line:** this file written and the scratch deleted.

## Evidence

- **Environment:** canonical `.venv`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and `PYTHONPATH` and `-o pythonpath` set to the tree's `src`. Import origin asserted: the worktree `src/image_correction/__init__.py`. TEMP, TMP and basetemp were under `<worktree>/.tmp/r3-review/ocr2/`. Every pytest command went through `test_slot.py`.
- **Changed tests:** `test_ocr_supervisor.py` and `test_ocr_service.py`, run once with `-n 2` from the worktree: **80 passed** in 12.97 s.
- **Probes:** `test_review_probes.py` in the scratch copy (`src`, `tests`, `configs`, `contracts`, `prompts` and `pyproject.toml` for the pytest config), using the labelled fake worker. These are the previous review's inputs: close timeout 2 s, start timeout 20 s, cleanup timeout 0.5 s, cancel 2 s into the load (SUP), close 1.5 s into the load (SVC). Hang bound: 15 s. Each probe recorded:
  - `blocked_getters`: threads waiting on each child's `_frames`;
  - `alive`: the launcher or worker pid still alive;
  - `lock_held`: the supervisor `_lock`;
  - `lease`: the events from `RecordingManager`.

  The first run failed every probe on a bug in my own assertion (`not [0]`); I fixed it and the rerun below is the evidence.

| Probe on `d7ab0541` | hung | elapsed | blocked_getters | alive | lock_held | lease | outcome |
|---|---|---|---|---|---|---|---|
| D6_SUP cpu | False | 0.1 s | [0] | [] | False | n/a | idle |
| D6_SUP gpu | False | 0.2 s | [0] | [] | False | acquire, release | idle |
| D6_SVC cpu | False | 0.7 s | [0] | [] | False | n/a | read `service_closed`, service `closed` |
| D6_SVC gpu | False | 0.7 s | [0] | [] | False | acquire, release | read `service_closed`, service `closed` |
| SIB_START gpu refuse+slow | False | 0.4 s | [0, 0] | [] | False | acquire, release | `setup_refused`, idle |
| SIB_START gpu slow+refuse | False | 0.3 s | [0, 0] | [] | False | acquire, release | `setup_refused`, idle |
| SIB_START cpu refuse+slow | False | 0.3 s | [0, 0] | [] | False | n/a | `setup_refused`, idle |
| SIB_START gpu refuse+slow+slow | False | 0.5 s | [0, 0, 0] | [] | False | acquire, release | `setup_refused`, idle |

On `58380a7b`, the same inputs hung for at least 15 s, as recorded in the previous review.

- **Reviewer mutants** (scratch copy, focused tests, original restored and checked with `cmp` afterwards):
  - **MR1:** `_owned_by_job` always returns true (`ocr_supervisor.py:213`). **Killed** by `test_a_worker_outside_the_job_of_its_front_is_refused_and_reaped` (1 failed, 41 passed).
  - **MR2:** drop the `if self._stranded:` branch of `_retire_slot_locked` (`:659-661`), the successor of the old `or self._stranded`. **Killed** by both `test_a_strand_that_leaves_no_live_slot…` cases and by `test_a_slot_not_restored_because_another_child_is_stranded…` (3 failed, 77 passed). The command ran twice: the first output filter cut off the summary line.
  - **MR3:** drop `not self._started or` in `_retire_slot_locked` (`:653`). It **survived** (80 passed), and I judge it a near-equivalent mutant:
    - Inside the lock, every caller (sites 2-4) runs only after `_started` was checked true.
    - Site 1 (`:615-616`) runs only after a strand has been appended, so the mutant can only make the sticky `failure` read `cleanup_failed` after a stop. `start()` already refuses that state through `_stranded` (`:502`), and no lease release becomes reachable.
    - This is not a finding.
- **Not run:**
  - Ruff, flake8 and mypy: the author's runs stand (decision 111).
  - Full suite: worktree rule.
  - Linux execution: no Linux host.
  - GPU and live runs: excluded by the brief.

## Per-finding status

| ID | Status | Evidence |
|---|---|---|
| N1 P1 (close during an on-demand load hangs) | **fixed** | `WorkerChild.close` kills a child whose handshake is not complete (`:327-328`), so the handshake thread stays the only reader. Probes D6_SUP and D6_SVC (cpu and gpu) are bounded, with no blocked reader and the lease released. The race was reasoned: `worker_pid` is set (`:302`) only after `_receive` has returned. If `close` sees `None`, it kills (it never reads). If `close` sees a pid, the handshake thread has already stopped reading. |
| N1b P1 (two-worker start, one fails fast) | **fixed** | Same guard. All four SIB_START variants, in both slot orders and with 3 workers, end with `setup_refused`, every child reaped and the lease released. |
| N2 P3 (Job-escape not transient) | **left unchanged; the reason holds** | (1) The path is fail-closed (`:305-306`), and MR1 now proves it. (2) A retry count is a user or deployment value under CLAUDE.md section 5 and decision 315, so a source constant would be a defect. (3) A new retryable code changes the `ocr-v1` contract. (4) A suspended spawn needs the primary thread handle, which `Popen` does not keep; the separate `spawn_project_python` surface exists (`sam3_process_ownership.py:257`). The PM must record it as an accepted residual (front restart recovers). |
| N3 P3 (untested guards) | **fixed** | MR1 and MR2 are killed (above). |
| N4 P3 (waiters not refused when stranded) | **fixed** | All three `_replace` retire sites go through `_retire_slot_locked`. When no slot is left, that function puts the `-1` sentinel even while a child is stranded (`:657-661`). The service maps `cleanup_failed` to its fault (`ocr_service.py:379-380`). The tests cover the old-worker and successor strands. |

**Brief checks:**

- **The marker put-back cannot spin or duplicate frames** (`:275-279`):
  - Only a non-`frame` outcome is put back, and the pump returns right after putting `eof` or `wire_error` (`:226-231`), so no frame can follow it.
  - Each of `handshake`, `run` and `close` calls `_receive` exactly once and then raises, so nothing loops on the marker.
  - A child that has seen a marker is never reused: `run` failures go to `_replace`'s kill, and a failed handshake fails the start. In `close`, `poll()` skips the receive for a dead process.
- **The lease is kept while anything is stranded:**
  - `_retire_slot_locked` returns before releasing whenever `_stranded` is non-empty (`:659-661`), and `_stop_locked` releases only when `_stranded` is empty (`:718`).
  - A release in `_retire_slot_locked` needs every slot retired, and each retire site reaps its child first or strands it.
  - A slot is never retired twice: a retired slot is never put back in `_idle`.
  - The one exception is in unchanged code; see N5.

## New findings

### N5 P3 (reasoned; unchanged code, nonblocking): a spawn whose Job assignment fails does not prove the launcher's exit before the slot is retired

- **Where:** `ocr_supervisor.py:186-195`. `kill_tree`, then `wait(_REAP_SECONDS)` with `TimeoutExpired` suppressed, then `OcrError("setup_refused")`. This flows into `_replace` site 3 (`:627-629`) or into `_start_locked`, and from there into `_retire_slot_locked` or `_stop_locked`, which can release the lease.
- **Input:** `AssignProcessToJobObject` fails, and the launcher has not exited 15 s after `TerminateProcess`.
- **Observed (reasoned):** the slot is retired as if reaped. Nothing is stranded, so the lease can be released while that process may still be alive.
- **Expected:** the same exit proof as `reap`, or a strand.
- **Impact:** negligible. The process never received `init`, so it holds no model, and its pipes are closed, so it ends on stdin EOF. Not exit-proven, but nothing is resident.
- **Minimal fix:** if `wait` times out, keep the child as stranded (for example, raise a distinct internal error that `_replace` and `_start_locked` treat as a strand).
- **Residual for the PM:** P3, so it does not block (decision 112).

## Coverage table

| Dimension | Result | Evidence |
|---|---|---|
| Lifecycle: cancel, close, multi-worker start failure | clean | 8 probes; 3 new process tests |
| Single-reader frame queue, marker put-back | clean | reasoned above; `test_a_second_waiter_on_a_dead_stream…` |
| Lease while stranded; release only after reap | clean (N5 P3 in unchanged code) | MR2 killed; `:653-668`, `:718` |
| Job ownership guard | clean | MR1 killed |
| Release evidence for killed unhandshaken children | clean | `kill_release` is not `reported`, so it is not checked on CUDA (`:733-737`); process exit is the documented `process_exit` proof |
| Tests: bounded, cleanup in `finally` | clean | `asyncio.wait` bounds of 15-20 s; `unblock_and_reap`; `asyncio_mode = "auto"` covers the async test |
| Docs vs code | clean | the `docs/note/R3-ocr-readers.md:21-22` wording matches (strand means `cleanup_failed` with the lease kept; no slot means `reader_failed` with the lease released) |
| Config (decision 315) and retained literals | clean | no new value; the `-1` sentinel is protocol-bound internal |

## Cleanup

- The scratch tree `<worktree>/.tmp/r3-review/ocr2/` was deleted after this report (`Remove-Item -Recurse`).
- **Footer rule 8 deviation:** the same command counted 5 reparse points but did not stop to inspect them before deleting. They were the junctions that `test_a_venv_link_into_a_forbidden_area_is_setup_refused…` (`test_ocr_supervisor.py:822-828`) creates in each basetemp: one per supervisor-test run (`a`, `m1`, `m2`, `m2b`, `m3`). Each points to its own `tmp_path/runs/venv`, an empty directory inside the same deleted tree. Nothing outside the scratch tree could be affected.
- No server was started. Every probe worker was reaped by the supervisor (`alive=[]`), and `unblock_and_reap` ran in each probe.

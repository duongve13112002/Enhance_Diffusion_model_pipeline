> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 CI fix 3: independent review of commit ed132b6 (against 63e3cf6)

Reviewer: fresh Claude Code agent (Sonnet 5.5, Claude-only mode, agent review under user delegation). Single pass, first review. Scope: `tests/unit/test_b3_cluster_smoke.py`, `tests/unit/test_b3_best_effort.py`, `tasks/LESSONS_LEARNED.md`, `tasks/R2_CI_FIX3_TASK.md`. No source file was edited; mutants ran on copies of `src` under `.tmp/cifix3-review/` (deleted).

## Verdict: RETURN (one P2, minimal verified fix)

The flake class is closed in the shared fixture and the gated-double default hides no `miss` case. One lifecycle assertion was weakened: the new latency bound equals the blocked request's own duration, so a launcher that waits behind the blocked request still passes.

## Findings

### F1 (P2, blocking, reproduced): latency tests cannot detect "teardown waits behind the blocked request"

- Class: latency bound relaxed to the blocker's own duration (bound == block time), so a regression gap of `block - x` (x = delay between the blocked request start and the measured failure) is below the bound.
- Files and lines (`tests/unit/test_b3_cluster_smoke.py`): 2255 (`test_abort_stops_children_promptly_and_no_queued_submission`), 2311 (`test_embedding_abort_does_not_wait_for_probe`), 2828 (`test_late_worker_failure_starts_teardown_promptly`). Each asserts `0 <= stop - failure < BLOCKED_REQUEST_SECONDS` while the blocked request lasts `BLOCKED_REQUEST_SECONDS` (2.0 s) from a start that precedes the failure.
- Reproduction:
  1. Copy `src` to a scratch directory. In the copy of `src/image_correction/b3_cluster_smoke.py`, function `exercise`, `finally` block (line 2488-2489), change both `shutdown(wait=False, cancel_futures=True)` to `wait=True` (mutant A: teardown waits for the blocked request).
  2. Run the new tests against it: `PYTHONPATH=<copy>/src pytest -o pythonpath=<copy>/src tests/unit/test_b3_cluster_smoke.py -k "abort_stops_children or embedding_abort or late_worker_failure or stuck_probe"` (forward slashes in `-o pythonpath`).
  3. Mutant B (same class, other site): in the second `while True` loop of `exercise`, before the `worker_error` check, add `for earlier in [*probe_futures, *futures]: earlier.exception()` (surface failures only in submission order, behind the earlier blocked request).
- Observed (control with unchanged copy: 7 passed):
  - Mutant A, new tests: `late_worker_failure[editor_probe-probe_refused]` and `[job-jobs_refused]` PASS (gap about 1.9 s < 2.0). `abort_stops_children[device_mismatch]` and `[interrupted]` fail only by a 16 ms and 31 ms margin (`2524238.187 - 2524236.171`, i.e. gap 2.016, bound 2.0), so they detect it only while the teardown overhead exceeds the poll delay, and not reliably under load. Only `stuck_probe` kills it with a wide margin.
  - Mutant B, new tests: `late_worker_failure` x2 and `abort_stops_children` x2 PASS; only `stuck_probe` fails (by reason, `incomplete` instead of `probe_refused`).
  - The same mutants against the pre-change tests (63e3cf6 file, copied temporarily): mutant A fails `abort_stops_children` x2 (gap 1.0 s vs 0.2 s bound), `late_worker_failure` x2 (gap about 2.9 s vs 0.3 s) and `stuck_probe`; mutant B fails `late_worker_failure` x2 and `stuck_probe`. The fix therefore weakened the detection.
  - `embedding_abort` x2: not affected by mutants A or B (the embedding probe runs in `qualify_embedding`, not the `exercise` pools). Reasoned: its bound (2.0) equals the block time (2.0) and `failure_time` is recorded after the request started, so a wait-behind regression gives `2.0 - x`, below the bound. No mutant of mine exercised it (status: reasoned).
- Expected: all of these tests fail when teardown waits for the blocked request. This is the property the task and the 2026-10-06 lesson say must stay tight ("Latency assertions that are the behaviour under test stay tight").
- Concrete wrong outcome: a real regression in abort latency (teardown blocked behind an in-flight request) would pass the Windows and Ubuntu CI. The task file's claim that mutant M5 "still detects a late stop (2.4 s gap)" does not cover this regression (M5 removes the failure itself).
- Minimal fix: tighten the three gap assertions to half the block duration, `< BLOCKED_REQUEST_SECONDS / 2` (1.0 s, still about 100x the real millisecond latency, so load-safe), keeping the stuck-probe assertion (`stopped - started < BLOCKED_REQUEST_SECONDS`, measured from the wave start) unchanged. Verified on a scratch copy of the test file: control 7 passed; mutant A fails `abort_stops_children` x2, `late_worker_failure` x2, `stuck_probe`; mutant B fails `late_worker_failure` x2, `stuck_probe`. Add an embedding mutant (teardown waiting for `qualify_embedding`'s request) to confirm that row, or state it as reasoned.

## Non-blocking residuals (P3 or notes, unchanged code, none fails the attempt)

- R1 (P3, reasoned): `test_b3_cluster_smoke.py:3761`, `test_correction_job_producer_keeps_http_identity_and_deadline_reason` passes `time.monotonic() + 1` as the job deadline for the `http`, `identity` and `version` rows. A single-thread stall above 1 s before the first readback gives `deadline_exceeded` instead of the expected reason. Same class (a short bound that must not expire), single-threaded, so very unlikely. Fix: use `HANG_GUARD_SECONDS` for the non-deadline rows.
- R2 (P3, reasoned): `test_b3_cluster_smoke.py:1604` (native owned process test, Windows branch) waits only `time.monotonic() + 3.0` (and `cleanup_timeout_seconds=3.0`) for a real child Python to import `image_correction` and write a file. A loaded runner can exceed 3 s and then `origin_file.read_text()` raises. It passed in the loaded run here. Fix: raise to `HANG_GUARD_SECONDS`.
- R3 (note): `test_b3_wire_lifecycle.py` (`elapsed < deadline + 1.2`, `elapsed < 2.0`, 0.5 s and 0.8 s deadlines) and `test_b3_wire_ownership.py` (1.0 s deadlines) are real-socket deadline tests whose subject is the deadline. They do not use this harness, were not in either CI failure, and are not touched by this change.
- R4 (accepted, task residual): `test_stuck_probe_is_refused_at_its_wave_deadline` needs the sam request to reach the double within the 1 s wave; a starved probe thread would fail `assert started` with a clear message. Acceptable (passed under 24 to 32 burners per the author and 8 here).
- R5 (accepted, task residual): the `time.sleep(0.1)` ordering sleeps in the late-failure tests. If the failure lands inside the 60 ms window the same reason is raised through `future.result()`, so the assertion still holds; the sleeps `0.05` and `0.01` in the abort test are negative checks that only weaken under load.
- R6 (nit): `test_cluster_timeout_requires_every_proof[gpu, ports]` asserts the outcome and the timed-out service but not the reason code. Safe now (no other bound can expire) and unchanged in meaning.
- R7 (wording, PM can fix at integration): `tasks/LESSONS_LEARNED.md` 2026-10-07 entry says the backslash `pythonpath` entry "was dropped". `shlex.split(r'D:\a\b\src')` returns `['D:absrc']`, so the entry is mangled into a path that does not exist and is ignored. The prevention rule is correct.

## Coverage table

| Dimension | What was checked and how | Result |
|---|---|---|
| (a) Assertions weakened | Read the full diff; every timeout-path row (`timeout`, `busy_port`, `gpu_leak`, strict tolerance, unreapable child, best_effort `gpu_leak`, `cluster_timeout_requires_every_proof[gpu, ports]`) lowers only the bound under test and asserts the reason (`startup_timeout`, `cleanup_failed`, `gpu_not_returned`); best_effort `wrong_device` and `gpu_leak` now assert the reason too | No weakening there; F1 for latency bounds |
| (b) Flake class closed | Grepped both modules and every `test_b3_*.py` for short bounds; read the harness users; 410 passed idle and under 8 burners | Closed for the harness; R1, R2 are sibling residuals (P3), R3 out of scope |
| (c) Latency tests detect regression | Mutants A and B, new tests versus old tests, plus the verified half-bound fix | F1 (P2) |
| (d) Gated defaults hide `miss` | Read `SampleGatedRuntimeDouble.hold` (`miss` keeps the timed hold) and ran mutant C (`observe_devices` always "observed") | Killed by `test_missed_device_observation_is_fixed_incomplete` and best_effort `[incomplete]`; no hiding |
| (e) Task residuals | Read the stuck-probe and late-failure tests; the stuck probe's lower bound (`stopped - entered >= wave`) and upper bound are sound | Accepted (R4, R5) |
| (f) Lessons and task file | Compared the old fixture values (0.06, 0.05, 0.25, 0.2) with the lesson, the 410 passed, 2 skipped, 75 s claim, the config audit (`None`, test-only; `git diff --stat` shows no `src/` change) and the Research evidence table (present, all columns) | Accurate except R7 and the M5 claim (F1) |
| Lifecycle and cleanup | No lingering threads or 60 s tails (the `per_probe_service_reasons` test exits in 5 s wall; the whole module takes 75 to 86 s); my burners and processes stopped | No finding |
| Config audit | Test-only constants; no runtime setting, schema, profile or example changed | No finding |
| Secrets and paths | No `.secrets` access; everything under `.tmp/cifix3-review/` | No finding |

## Tests run (CPU only, `.venv` read-only, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, import origin asserted from the worktree or the mutant copy before every run)

- Idle, both changed modules, `-n 2`: 410 passed, 2 skipped, 75.28 s (unit).
- One loaded run, 8 CPU burners, both modules, `-n 2`: 410 passed, 2 skipped, 86.22 s (unit, load simulation); slowest test 11.2 s (real TLS), no 60 s tail.
- Mutants (3, each with an unchanged control, 5 latency tests selected): A (shutdown waits), B (submission-order wait), C (observation always "observed"); results above.
- `not_run`: lint and mypy (no suspicion), the author's 24 and 32 burner runs, Ubuntu legs, the Windows CI.

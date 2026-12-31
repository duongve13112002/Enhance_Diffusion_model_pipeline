> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 CI hang: LIFE01 cancel-during-correction (run 44978427151)

Branch `r3-ci-fix-1122c` from c134a033. R-IDs: R-261. Decisions 648, 651.

## Evidence (PM, 2026-11-22)

| Item | Fact |
|---|---|
| Test | `tests/unit/test_generation_correction_stage.py::test_life01_a_cancel_during_correction_stops_it_and_delivers_the_generation` (lines 408-431) |
| CI | run 44978427151 attempt 1: ubuntu shard 2 hung > 600 s (faulthandler exit, "worker gw1 crashed"); windows shard 2 step timed out after 80 min. The same shard hung on both OSes; the earlier runs on 8ddc7247 passed shard 2. |
| Stack | main thread at `src/image_correction/generation_pipeline.py:2205` (`wait_idle`: `await asyncio.gather(*list(self._runners), return_exceptions=True)`), called from the test's `await asyncio.wait_for(service.wait_idle(), timeout=30)` at line 423. The 30 s `wait_for` never returned. |
| Order on gw1 | it ran right after `test_a_correction_timeout_is_recorded_released_and_keeps_the_generation` (1 s timeout, `StubCorrector(mode="block")`), with about 6 s between the two starts (ubuntu log lines 9188-9190). |
| Local | 150 isolated repeats with `-n 2`: all pass in 30 s. Whole file with `-n 0`: 48 passed in 20 s. Not reproduced. |
| PM hypothesis (unconfirmed) | In Python 3.12, `wait_for` cancels the inner task on timeout and then waits for it to finish. If a runner task swallows `CancelledError` (a shielded finalisation) while the blocked corrector never gets cancelled, the 30 s timeout cannot end the wait. So the real defect would be a cancel-versus-stage race: `service.cancel` does not always reach the in-flight correction. |
| Rerun | the failed jobs were rerun as attempt 2 at 11:31; the result is pending (PM adds it here). |

## Step 0 (analysis agent, 2026-11-22; Python 3.12.10 locally; no tracked file changed; git not used)

**Verdict: the root cause is NOT proven.** The PM hypothesis is refuted on the paths I could exercise, and the
interleaving that produced the CI hang is still unknown. I name what is proven, what is refuted, and what would
prove the rest. Nothing below is claimed beyond its label.

### Unknowns, ranked (at most 5)

1. Which task was alive in the hung worker, and at which `await`? The CI dump shows only a frame. Ask: can the PM paste the full faulthandler dump (all threads, not only the main one) from run 44978427151?
2. What changed in `src/image_correction/generation_pipeline.py`, `tests/unit/test_generation_correction_stage.py` and its doubles between 8ddc7247 (shard 2 passed) and c134a033 (hung)? This is the cheapest discriminator. I did not run git (brief says forbidden). The PM or next agent should run the read-only diff.
3. Does the hang need cross-test state in one xdist worker? Isolated repeats cannot show it. Only the whole shard-2 file list, in CI order, with `-n 2`, can.
4. Is the event loop starved or blocked (a synchronous call on the loop thread, or default-executor exhaustion)? A pending-but-cancellable runner cannot explain a `wait_for` that never fires (see Refuted).
5. Python and OS patch level of the CI image versus 3.12.10 here. Not checked.

### Proven (code reading, file:line, this commit)

| # | Fact | Evidence |
|---|---|---|
| P1 | During `correcting` the job is always in `_concluding` and `run.correction_task` is assigned before the first `await` of `_run_correction`; there is no await between `run.correction_task = task` (5326) and the `run.cancel` check (5330). A `cancel` therefore either sees the task (2478-2479) or its flag is seen at 5330 (and earlier at 5226). No window lets `service.cancel` miss the correction in the test's order (entered, then cancel). | generation_pipeline.py:5326-5332, 2471-2479, 4972, 5226 |
| P2 | `wait_idle` is an unbounded `gather(..., return_exceptions=True)` on the runner tasks. On a caller timeout (3.12 `wait_for` is `asyncio.timeout` in the same task, not an inner task) gather cancels every runner. A runner mid-conclusion is thus cancelled by the test's bound, which contradicts the `aclose` rule "the owner task of a concluding job is never cancelled mid-conclusion" (2162-2167). It also makes `_run` (3324) swallow the cancel into a `cancelled` incident write. This can mask the real stall in a timeout, but cannot by itself create a stall. | 2201-2205, 3324-3325, 3375-3382 |
| P3 | `_run` pops `self._tasks[job_id]` (3353) BEFORE its shielded `stages.release` (3355), so `cancel`'s owner wait (2491-2493) can return while the runner is still alive. `wait_idle` then still sees it in `_runners`. Real ordering defect, minor (release is quick in the doubles). | 3353-3355, 2491-2493 |
| P4 | A runner cancel is swallowed in two places by design: `_run` (3324) and `_run_correction` (5333-5338, returns `("interrupted","service_closing")` and does not re-raise). A swallowed cancel followed by an unbounded await inside the swallow path is the only way I found for a runner to outlive a cancel. Candidate sites: `await asyncio.wait({task})` at 5337 (waits for the corrector task with no bound), `shield(corrector.release)` at 5358 and `shield(stages.release)` at 3355 (no bound). | 5333-5338, 5355-5358, 3354-3355 |
| P5 | The test awaits `service.cancel(...)` (line 422) with NO `wait_for`; only `wait_idle` is bounded. A `cancel` stalled in 2490/2493 would hang the test unbounded. The CI dump put the main thread at 2205 (wait_idle), so `cancel` had returned. | test:422-423, 2488-2493 |

### Refuted or not reproduced (probes under `.tmp/hang1/`, run through the root `test_slot.py`, foreground, `-n 0`)

| Probe | Result |
|---|---|
| `test_hang1_probe.py`: 60 seeds x {wait for `entered`, cancel without waiting}; every `asyncio.to_thread` randomly delayed by 1-5 loop yields or up to 20 ms; cancel after 0-40 extra yields; own bound 8 s with a task-stack dump on failure | 120 passed in 35 s. Every job terminal; when the corrector was called, `cancelled == 1` and `released == [job_id]`. No hang. |
| `test_hang1_release.py`: corrector `release` returns / never returns / swallows cancel, `cancel` sent, then `wait_for(wait_idle, 2)` | `none`: returns. `forever` and `swallow`: `wait_for` raises `TimeoutError` after 2 s with `runners=0` (the runner IS cancelled and ends; only the orphan shielded `release` coroutine stays alive). So the PM hypothesis ("a swallowed cancel keeps the runner alive so the 30 s bound cannot end") does NOT hold through `_run_correction`'s `release`. Side finding: the orphan `release` outlives its job (corrector released zero or one times, not "exactly once under cancel"). |
| Earlier PM runs | 150 isolated repeats with `-n 2` and the whole file with `-n 0` passed. |

Deterministic reproduction of the CI hang: **none exists yet.** Tried: jittered `to_thread` interleavings (above), blocked/swallowing `release`, cancel before and after `entered`. Not tried (budget): the full shard-2 file list in CI order, `PYTHONASYNCIODEBUG`, CPU contention, executor exhaustion, a forced yield at 3353 (see plan).

### Hypotheses left, in order of likelihood (all UNCONFIRMED)

- **H1 (cross-test state in one worker):** the earlier `timeout_seconds=1` test is not the culprit by itself (its service is closed), but an earlier test's un-awaited task, thread or sqlite handle may starve the next loop. Proof: run shard 2 in CI order with `-n 2` plus a task/thread dump hook; compare to 8ddc7247.
- **H2 (executor or loop starvation):** many `asyncio.to_thread` store calls plus a blocked default executor (6 workers on a 2-vCPU runner). Proof: dump `threading.enumerate()` and the executor queue in the hung state.
- **H3 (a regression between 8ddc7247 and c134a033):** proof: the diff of the generation pipeline and these tests.

### Fix plan (conditional; Step 1 may not start until the PM approves and the proof above exists)

Invariant (fail-closed): **a cancelled job always concludes within its bound, and the corrector is cancelled and released exactly once; no runner outlives a cancel because of an unbounded await on a swallow path.**

1. Prove first: obtain the full dump (unknown 1) and the diff (unknown 2); write the tracked reproduction as a deterministic test with an injected `asyncio.Event` at the racy await (for example a corrector whose `release`/`correct` waits on an event the test controls), never sleeps. If neither is available, run the shard-2 file list in CI order locally with a stack-dump hook and report.
2. Source changes that are justified by P2-P4 even without the CI proof (each one needs its own failing-first test): (a) `_run` pops `_tasks` only after `stages.release` (P3); (b) the corrector `release` and the post-cancel `asyncio.wait({task})` get a configured bound (profile value, with a refusal test; no source constant) so a hung corrector cannot keep a runner alive (P4); (c) `wait_idle` waits with `asyncio.wait` so a caller timeout never cancels a concluding runner (P2); (d) orphan `release` is awaited or its bound ends it, so `released` is exactly one per job.
3. Test side: bound `service.cancel` in the tests with `wait_for` (P5) only where the test would otherwise hang; this is diagnostic hygiene, not a timeout widening. No retry, skip, xfail or relaxed assertion.

Finish line: the named interleaving reproduced by a deterministic test that fails before the fix and passes after; `test_life01...` plus the new tests green with `-n 2` x 50 repeats; the class-sweep rows below all `fixed`, `ok` or `not_applicable`; config audit rows for the new bound; Ubuntu CI shard 2 green; the PM reads this plan first (high-risk lifecycle).

### Class sweep (service methods awaiting a stage while cancel or shutdown can arrive; every `CancelledError` catch and `shield` on a runner path)

| Site (generation_pipeline.py) | What | Disposition |
|---|---|---|
| `cancel` 2447-2494 | 4 branches (restored / pending / concluding / plain); owner wait 2491-2493 | P1 ok for the test order; P3 owner-wait gap: fix (2a) |
| `aclose` 2147-2193 | flags, cancels non-concluding tasks and correction tasks, then unbounded `gather(_runners)` 2177 and `_concluding` waits 2179 | unbounded on a stuck runner: bound or document; covered by (2b) |
| `wait_idle` 2201-2205 | gather cancels runners on caller timeout | P2: fix (2c) |
| `_run` 3318-3355 | swallows `CancelledError` (3324); pops `_tasks` before shielded `stages.release` (3355) | P3/P4: fix (2a), bound release (2b) |
| `_run_correction` 5309-5358 | swallow at 5333; `wait({task})` 5337 unbounded; shielded `corrector.release` 5358 unbounded | P4: fix (2b), (2d) |
| `_blocking` 3297-3311 | shield plus unbounded `wait({task})` after cancel (thread has its own client bound) | ok by design (comment 3297-3301); not exercised by this path |
| `_stage` / `_within_stage` 3270-3295 | `asyncio.timeout` scopes; cancel propagates | ok (read) |
| `_PriorityGate._acquire` 408-416 | cancelled waiter hands the slot on, never leaks | ok (read) |
| `_merge` shield 2865 | durable progress write shielded | not audited for cancel-during-shield; low risk, `not_run` |
| resume 2913 | `except CancelledError: raise` | ok |
| 4311, 4373, 4504, 4608 | `except (_DeadlineExceededError, CancelledError): raise` | ok (re-raise) |
| 4393, 4514, 4615, 4766, 4794 | `raise CancelledError` on `run.cancel` | ok; the flag is the cancel path of those stages |
| `_selection_timer` 4944 and `_restored_timer` | timers, cancelled by `cancel`/`aclose` | read only partly; `not_run` |
| Tests using `wait_for(service.wait_idle(), ...)` after a cancel | 14 files in `tests/unit/test_generation_*.py` (batch_dispatch, concept_selection, correction_adapter, correction_lifecycle, correction_stage, degraded, deliverable, http_client, pipeline_attempt2/3, pipeline_failures, gemini_evidence, reference_verification_pipeline, resume_pipeline) | NOT individually audited (budget); the next agent lists those whose cancel can land mid-conclusion |

### Scratch

`.tmp/hang1/test_hang1_probe.py` and `.tmp/hang1/test_hang1_release.py` (scratch, untracked; `bt` removed). Env used: `PYTHONPATH` = worktree `src;<worktree>;tests/unit;tests`, `TEMP`/`TMP` under `.tmp/hang1`, `-p no:cacheprovider`, `-n 0`, `--rootdir` worktree.

### Handoff labels

- Current status: Step 0 written; root cause unproven; PM hypothesis refuted on the `release` and jittered-interleaving paths.
- What was already done: code reading of the cancel/runner/correction path, two probes (122 cases) and the class sweep above.
- What the next agent must do: get the full CI dump and the 8ddc7247..c134a033 diff, run shard 2 in CI order with a task/thread dump hook, then write the deterministic reproduction; implement fixes (2a)-(2d) only after the PM approves the plan.
- What must not be repeated: single-test repeats and jittered `to_thread` probes (all green); do not widen the timeout, retry, skip or relax assertions.

## Step 0b (analysis agent, 2026-11-22; answers the PM's dump and shard-order questions; no source or test file changed)

**Verdict: root cause PROVEN and reproduced deterministically. It is a synchronous busy loop in `wait_idle`, not a cancel/stage race.** The Step 0 hypothesis (a cancel missing the correction, a swallowed `CancelledError`) is refuted; Step 0 P1/P2/P3 stay valid as contributing facts.

### What the CI dump shows (`.tmp/ci-logs/job-137073407574.log`, 9295-9396, Python 3.12.16, Ubuntu)

- Main thread (gw1): leaf `generation_pipeline.py:2205 wait_idle` under `tasks.py:520 wait_for`, the test (line 423), `events.py:88 _run`, `base_events.py:1999 _run_once`. The loop was executing the test task, not parked in `select`.
- All other threads are idle executor workers, the heartbeat thread and the execnet receiver. No thread is in a store or HTTP call, so there is no blocked thread to wait for: the loop thread itself never returned.
- Heartbeats: gw1 stays `in_test_s` 13 -> 493 with load1 2.5-2.9 while gw0 runs one test; a second busy process is consistent with gw1 burning one core (inference from load: consistent, not proof by itself).
- Timing: the LIFE01 start line is 03:21:07; the dump is at 03:31:01 (600 s). The 30 s `wait_for` never fired in those 590 s.

### Spin analysis (proven: source + installed CPython + reproduction)

1. `asyncio.gather` in 3.12 completes EAGERLY when all children are already done: `tasks.py:826-860` ("in the special case that *all* futures finished eagerly, this will effectively complete the gather eagerly"; it collects `done_futs` and runs their callbacks before returning). The returned `outer` is already done, so `await gather(done tasks)` does NOT yield to the loop. Verified in the installed `Lib/asyncio/tasks.py` lines 826-862.
2. `wait_idle` is `while self._runners: await asyncio.gather(*list(self._runners), return_exceptions=True)` (generation_pipeline.py:2204-2205). A runner leaves `_runners` only through `task.add_done_callback(self._runners.discard)` (2199), which the loop runs in a LATER iteration (`call_soon`).
3. So if `wait_idle` runs in the same loop iteration in which a runner task finished (done, discard still queued), `_runners` is non-empty, the gather is eager, nothing yields, and `while` re-tests a still non-empty set: an infinite synchronous loop on the loop thread. Timers, the `wait_for` deadline (`asyncio.timeout`'s `call_at`) and the queued `discard` can never run. That is why the 30 s bound cannot end it and why the dump shows `wait_idle:2205` as the leaf.
4. What lines the race up in the LIFE01 test: `_run` pops `self._tasks[job_id]` (3353) BEFORE its shielded `stages.release` (3355), so `cancel()` finds `owner is None` (2491) and skips the owner wait; its last await is `self.get` (`asyncio.to_thread`, 2494). The runner's final step and the thread-result wake-up of the test task then land in the same iteration if the thread completes at the right moment (the CI runner was loaded: the previous 1 s test took about 6 s between starts). On a fast machine the runner usually finishes iterations earlier, so 150 isolated repeats never aligned. Step 0 P3 is the trigger, the eager gather is the spin.

### Reproduction (deterministic, no sleeps, no threads; scratch under `.tmp/hang1/`)

| Probe | Result |
|---|---|
| `test_hang1_spin.py::test_unit_done_runner_without_discard_spins`: a finished task in `_runners` whose discard is queued, then `wait_idle()`; a counter on `gather` bounds it | PASS = spin proven: `Spin` raised after 5001 `gather` re-entries with no loop iteration |
| `test_hang1_spin.py::test_real_life01_alignment_sweep[hops=0..8]`: the REAL LIFE01 flow (real service, stub corrector `block`, real `cancel`), `asyncio.to_thread` replaced by "N loop yields, then run inline" | hops 0-2: `cancel` returns while the runner is still alive (P3), `wait_idle` ok. **hops 3: runner done and still in `_runners` after `cancel` returned, spin (5001 gathers).** hops 4-8: ok. Exactly one alignment, as expected for a same-iteration race. (The one `failed` in that run is my probe's own `gather` counter raising again inside `aclose`; not a product signal.) |
| `test_hang1_ci_shape.py`: the LIFE01 body verbatim (30 s `wait_for`), hops=3, no counter, watchdog plugin with a 10 s limit | The watchdog fired at 10 s while the 30 s `wait_for` did not: `dumps/dump-54116-*.txt` has `wait_for tasks.py:520 -> wait_idle generation_pipeline.py:2205 -> tasks.py gather` under `base_events.py:1999 _run_once`, the CI dump's shape. |

### Shard-order run (part b)

- Sharding: `scripts/ci_test_shard.py --index 2 --total 4`, then `pytest -n 2 --durations=30 -m "not serial_lifecycle"` (+ `-v -o faulthandler_timeout=600 -o faulthandler_exit_on_timeout=true` on Linux) (`.github/workflows/cpu-ci.yml:34-36,154-177`). Shard 2 ran 03:07 -> 03:31 and was only at 31 % when it hung, so a full shard exceeds the 25 min bound; I ran only the generation correction files that gw1 ran before LIFE01.
- Result: `test_generation_correction_stage.py` + `test_generation_correction_lifecycle.py`, `-n 2`, watchdog plugin (60 s, thread-based, no `faulthandler_timeout`): **99 passed in 26.4 s, no dump.** Green is expected: the hang needs the iteration alignment above, which this machine's thread timing does not produce naturally. That explains why local and earlier CI runs passed; it does not weaken the proof. The full shard-2 order was NOT run (`not_run`: over the time bound, and no longer needed to find the cause).
- Why the earlier commit passed shard 2: not determined. The diff shows no change to the pipeline or the test (PM), so it is a timing flake of the same race, more likely on a slower runner or a shifted shard set. Label: inference.

### Updated fix plan (awaiting PM approval; no change made)

Invariant (fail-closed): **a cancelled job always concludes within its bound, and the corrector is cancelled and released exactly once; additionally, no service coroutine may loop without yielding: a wait on tasks never goes through `gather` over possibly-done tasks inside a `while`.**

1. `wait_idle` (generation_pipeline.py:2201-2205): wait on the not-yet-done runners only and never spin: `while pending := [t for t in self._runners if not t.done()]: await asyncio.wait(pending)`. `asyncio.wait` does not cancel the runners when the caller's `wait_for` expires (closes Step 0 P2) and a done-but-not-discarded runner is ignored, so the discard callback is no longer load-bearing. `aclose` 2177 is a single gather (no loop, so no spin) but can use the same helper for consistency.
2. `_run` (3353-3355): pop `self._tasks[job_id]` only AFTER the shielded `stages.release`, so `cancel`'s owner wait (2491-2493) returns when the runner has ended (closes P3 and removes the alignment window).
3. Sibling: `qwen_client.py:1954-1959` has the same shape (`while self._cleanup_tasks: await gather(*(shield(t) ...))`; `shield` of a done task returns the task itself, so the gather is eager; discard in `finished`, 1839-1840). Disposition: `reasoned`, NOT reproduced; fix the same way and add a test with a done-but-not-discarded cleanup task.
4. Tests (each fails before the fix, passes after): (a) the unit case above as a tracked regression; (b) the real LIFE01 alignment (`to_thread` replaced by 3 yields) as a tracked test; (c) the Qwen cleanup analogue. Before the fix `wait_for` cannot bound a spin, so the tests run the coroutine under a gather-call counter (as in the probe) or in a helper thread with its own loop joined with a timeout; no `faulthandler_timeout`. A Hypothesis property: for any mix of done and pending runners `wait_idle` returns once all are done and yields to the loop on every iteration.
5. Class sweep, new rows: all `while <set>:` loops that await over tasks in `src/` were searched (`gather(*list(`, `.discard)` callbacks): `wait_idle` -> fix (1); `qwen_client` 1954 -> fix (3); `knowledge_api` 586-587 and 661-669 (one pass, no loop): ok; `concept_pool_binding` 95 and the two `Condition.wait` loops are synchronous/thread code: not applicable; `aclose` 2177: ok (no loop).
6. Config audit: none of these changes adds a deployment choice or a constant. The Step 0 proposal (2b) to bound the corrector release with a profile value is NOT needed for this hang; keep it as a separate optional follow-up (P4).

Finish line: the three tracked tests fail before and pass after; `test_life01...` and the two correction files green with `-n 2`; Ubuntu CI shard 2 green on re-run; the PM reads this plan first (high-risk lifecycle).

### Handoff labels

- Current status: root cause proven and reproduced (eager `gather` makes `wait_idle` a synchronous spin when a finished runner's discard is still queued; `_run` popping `_tasks` early lets `cancel` return in that window).
- What was already done: CI dump read, spin analysis against installed CPython, real-service reproduction at one alignment, CI-shape reproduction with watchdog dump, limited shard-order run (99 green), sibling sweep.
- What the next agent must do: after PM approval, implement fixes 1-3 and the tests in 4 (failing-first), then run only those tests plus the two correction files with `-n 2`.
- What must not be repeated: single-test repeats, jitter probes, `release`-hang probes; do not widen a timeout, retry, skip or relax an assertion; do not rely on `wait_for` to bound a spin (it cannot).

## Step 1 2026-11-22 (implementation, PM-approved Step 0b plan)

### Changes

| File | Change |
|---|---|
| `src/image_correction/generation_pipeline.py` `wait_idle` | waits with `asyncio.wait` on the runners that are not done (never `gather`, no spin; a caller timeout no longer cancels runners); runner exceptions are retrieved as before |
| same, `_run` finally | `self._tasks` is popped only AFTER the shielded `stages.release`, inside a nested `finally` (a cancel at the shield still clears the registry); new `self._finishing` set marks a runner that is releasing. **Superseded by Fix round 1:** the pop now happens after the terminal write too (wrapper `_run` around `_run_job`) |
| same, `cancel` branch 3 and `aclose` | a runner in `_finishing` is not `task.cancel()`led (cancelling it would skip its post-finally terminal write once it stays in `_tasks` longer); `cancel` still waits for it, so it returns only when the runner has ended. `aclose`'s rule "a concluding owner is never cancelled" is unchanged |
| `src/image_correction/qwen_client.py` `drain_cleanup` | same fix: waits with `asyncio.wait` on unfinished cleanup owners; the old `shield` is unnecessary because `wait` never cancels the awaited tasks; `finished` callback unchanged |
| `tests/unit/test_auto_reference_reader_inventory.py` | the seam row `("qwen_client.py","drain_cleanup","gather"): 1` is removed: the `gather` seam no longer exists (inventory must equal the actual seams) |
| `tests/unit/test_task_wait_no_spin.py` (new, 14 tests) | each scenario runs on its own loop in a daemon thread joined with a 60 s bound (a spin cannot be bounded from inside the loop; no `faulthandler_timeout`): (1) `wait_idle` with a finished runner whose discard is queued; (2) real LIFE01 with `to_thread` replaced by 0..8 loop yields (hops=3 is the CI alignment); asserts `cancel` returns only after the runner ended, `wait_idle` returns, `cancelled == 1`, `released == [job_id]`; (3) a failing job held in its stage release: `cancel` waits and returns the terminal job; (4) `aclose` during the release lets the runner write its terminal; (5) a runner cancelled while releasing still leaves `_tasks`/`_finishing`; (6) Qwen `drain_cleanup` with a finished owner still registered |

No new constant, profile key or timeout; no config impact (Configuration audit: none of the changed lines holds a deployment choice).

### Mutants (scratch copy of `src` under `.tmp/hang1/msrc`, new test file only, `-n 2`)

| Mutant | Result |
|---|---|
| M1 restore the old `while self._runners: await gather(...)` in `wait_idle` | killed (`test_wait_idle_returns...`, plus the hops=3 flow) |
| M2 restore the early `_tasks.pop` before the release | killed (hops 0-2 "cancel returned early", and the release test) |
| M3 late pop but cancel the finishing runner in `cancel` | killed (`test_a_cancel_that_meets_the_runner_releasing...`) |
| M4 restore the old gather/shield loop in Qwen `drain_cleanup` | killed (`test_the_qwen_cleanup_drain...`) |
| M5 `aclose` cancels a finishing runner | first survived; a test was added (`test_a_service_closing_while_the_runner_releases...`); now killed |
| M6 `_tasks.pop` outside the nested `finally` | first survived; a test was added (`test_a_runner_cancelled_while_releasing...`); now killed |

### Class sweep (src/ grep: `while ...:` followed by gather/wait/wait_for/shield, plus every done-callback removal)

| Site | Disposition |
|---|---|
| generation_pipeline.py `wait_idle` | fixed (the proven defect) |
| qwen_client.py `drain_cleanup` | fixed (same shape; reproduced by test_the_qwen_cleanup_drain... failing under M4) |
| generation_pipeline.py `aclose` gather of `_runners` | single pass, not a loop: no spin. **Superseded by Fix round 1:** replaced by `_await_unowned` (a cancelled `aclose` must not cancel a finishing runner) |
| generation_pipeline.py `cancel` `gather(task)` | single pass: no spin. **Superseded by Fix round 1 (review F1, P2):** it propagated a cancel of the `cancel` caller to a releasing runner; replaced by `_await_unowned` |
| knowledge_api.py `_requests.discard` (573) / `_draining.discard` (587) | the waits are `_drain_task_nonabandoning` (`while not task.done()`, exits on `done()`, not on the callback) and one pass over tuples: ok |
| knowledge_api.py `_drain_task_nonabandoning` | exit condition is `task.done()`: ok |
| `concept_pool_binding.py:95`, `openai_embeddings.py:1231`, `openai_images_editor.py:1600` | synchronous / thread `Condition.wait` loops: not applicable |
| any other `while` + gather/wait/shield in `src/` | none found by the multiline grep |

### Checks (each run once on the final bytes, ROOT `test_slot.py`, `-n 2`, `-p no:cacheprovider`, basetemp under `.tmp/hang1/bt`)

- New tests + `test_generation_correction_stage.py` + `test_generation_correction_lifecycle.py` + `test_qwen_client.py` + `test_auto_reference_reader_inventory.py`: 209 passed (161.9 s), run before the two extra tests were added; the new file alone afterwards: 14 passed.
- Other generation pipeline files that use `cancel`/`wait_idle` (failures, resume_pipeline, degraded, attempt2, attempt3, deliverable, batch_dispatch, concept_selection): 445 passed (104 s).
- 50 repeats (scratch plugin `repeat_plugin.py`, `HANG1_REPEAT=50`, `-n 2`, one command): the new file (14 tests) + `test_life01_a_cancel_during_correction_stops_it_and_delivers_the_generation`: 750 passed (114.8 s).
- `ruff format --check`: `4 files already formatted`; `ruff check`: `All checks passed!` (generation_pipeline.py, qwen_client.py, test_task_wait_no_spin.py, test_auto_reference_reader_inventory.py). mypy on the same modules: no error in them (the run reports 115 errors in other, untouched files that it follows through imports; none in the changed files).
- `not_run`: the full suite (decision 651); `test_prompt_enhancement`/`test_requirement_runtime`/`test_vlm_providers` (callers of `drain_cleanup`; the Qwen drain test and `test_qwen_client.py` cover the changed function); Windows/Ubuntu CI (PM runs it).

### Notes for the PM

- Deviation from the literal plan: the late `_tasks.pop` alone would let `cancel()`/`aclose()` cancel a runner that is releasing and so skip its terminal write (the early pop had hidden it). The `_finishing` guard prevents that; mutants M3 and M5 prove the guard is covered.
- (Superseded by Fix round 1: `aclose` now waits with `_await_unowned`.)
- Step 0 P4 (unbounded corrector `release`, orphan release after a caller timeout) is NOT fixed here; `wait_idle` no longer cancels runners, which removes the orphan-release path for that caller. Optional separate follow-up.

### Handoff labels

- Current status: implemented and verified locally; the hang's cause is fixed in `wait_idle` and in the identical Qwen loop; `_run` keeps the runner registered until it has ended.
- What was already done: source fixes, six new/extended test groups (14 tests), six mutants killed, 50 repeats green, class sweep, Ruff/mypy clean on changed modules.
- What the next agent (PM) must do: review, commit, run the Ubuntu CI shard 2 once; optionally decide on the P4 follow-up.
- What must not be repeated: the spin probes and the mutant runs; no timeout was widened and no test skipped, retried or relaxed.

## Fix round 1 2026-11-22 (Gemini hang-rev-1 FIX + Sonnet hang-rev-1 FIX; R-261)

### Changes

| Finding | Change |
|---|---|
| F1 (P2, both reviewers): `gather(task)` in `cancel` propagated a cancel of the `cancel` caller to a releasing runner, skipping its terminal write | new module helper `_await_unowned(tasks)` in `generation_pipeline.py`: `asyncio.wait` on the not-done tasks (never cancels them, always yields), then retrieves the exceptions of finished, non-cancelled tasks. Used by `cancel` branch 4, `aclose` and `wait_idle` |
| Sonnet F2 (P3): `cancel` in the window between the `_tasks` pop and the terminal write returned a stale non-terminal job | `_run` is now a wrapper: `try: await self._run_job(...) finally: pop `_tasks`, discard `_finishing``. The body (`_run_job`) only adds to `_finishing` before the release; the registry entry now lasts through the post-`finally` terminal tail (`_finalize_incident` / `_flush_record`), so `cancel` returns after the terminal write. `cancel`/`aclose` skip `task.cancel()` for a job in `_finishing` for the whole tail |
| Gemini F2 (P3): Qwen `drain_cleanup` left the exception of a finished owner unretrieved if the loop ended before the `finished` callback | `drain_cleanup` snapshots the owners, retrieves `exception()` of every finished non-cancelled one, then `asyncio.wait`s the unfinished; loops until none is pending |
| Sonnet F3 (P3): `cancel` latency includes `stages.release` | **open residual, not implemented** (see below) |

No new constant, profile key or timeout; no config impact.

### New tracked tests (`tests/unit/test_task_wait_no_spin.py`, 14 to 18 tests)

- `test_a_cancelled_cancel_caller_never_cancels_the_releasing_runner` (F1): the `cancel` caller is cancelled while the gated release is held; runner not cancelled, job terminal, `released == [job_id]` (exactly once).
- `test_a_cancelled_aclose_never_cancels_the_releasing_runner` (F1 sibling in `aclose`).
- `test_a_cancel_in_the_terminal_write_window_returns_the_terminal_job` (Sonnet F2): only `store.finalize` is gated (fake `asyncio.to_thread`); `cancel` stays pending, then returns a terminal job.
- `test_the_qwen_cleanup_drain_retrieves_the_failure_of_a_finished_owner` (Gemini F2): owner done with `_log_traceback` still true; the drain clears it without suspending.

### Mutants (scratch copy `.tmp/hang1/msrc`, new test file only, `-n 2`)

| Mutant | Result |
|---|---|
| M1 restore `gather(task, return_exceptions=True)` in `cancel` | killed (`..._cancelled_cancel_caller_never_cancels...`), 1 failed, 17 passed |
| M2 restore the early pop (pop right after `_finishing.add`, before the release) | killed, 8 failed (hops 0 and 2, release wait, registry, both cancelled-caller tests, tail window) |
| M3 drop the exception retrieval in Qwen `drain_cleanup` | killed (`..._retrieves_the_failure...`), 1 failed |
| M4 (extra) `aclose` back to `gather` | killed (`test_a_cancelled_aclose...`), 1 failed |

### Class sweep (every `src/` site that awaits a task the caller must not cancel)

| Site | Disposition |
|---|---|
| `GenerationPipelineService.cancel` branch 4 runner wait | fixed (F1) |
| `aclose` runner wait (`gather(*_runners)`) | fixed, same shape (cancelled `aclose` cancelled finishing runners); test added |
| `wait_idle` | already `asyncio.wait`; now shares `_await_unowned` |
| `aclose` wait on `_concluding` entries (Event waits) and `cancel` tail (`concluding.wait()`, `asyncio.wait({owner})`) | ok: events and `wait`, no propagation |
| `_blocking` shield / `_merge` shield / `generation_correction.py:142` shield | ok / deliberate: the inner work is meant to survive a caller cancel and is awaited by its owner |
| `corrector.release` shield and the stage release shield in `_run_job` | residual: an orphan release after a cancel at the shield is bounded by the supervisor; tied to F3 below |
| windowed generation `await task` / `gather` of tasks the same coroutine created (about 4796/4806) | ok: owner-created tasks, not shared; cancelling them with the owner is intended |
| Qwen `enter_task`, `cleanup`, `release_task` shields | deliberate: lifecycle work must finish even if the caller is cancelled |
| Qwen `drain_cleanup` | fixed (Gemini F2) |

### Open residual (not implemented, per the brief)

- **F3 / Step 0 P4:** `cancel` (and `aclose`, `wait_idle`) now wait for `stages.release` and the corrector release; they are unbounded if a custom stage release hangs. The real release only awaits `enhancer.close()` / `concept_stage.close()`, which are bounded by the supervisor stop (Sonnet found no unbounded wait). A configured release bound (profile value, refusal test) stays a separate follow-up task.
- Hazard accepted by the reviewers as unreachable: the wrapper's `_tasks.pop` could remove a successor runner's entry if two runners existed for one `job_id` (resume at startup and `submit` only).

### Checks (each once on the final bytes, ROOT `test_slot.py`, `-n 2`, `-p no:cacheprovider`, basetemp under `.tmp/hang1/bt`)

- One command: `test_task_wait_no_spin.py` + `test_generation_correction_stage.py` + `test_generation_correction_lifecycle.py` + `test_qwen_client.py` + `test_auto_reference_reader_inventory.py`: 215 passed (192.7 s). Two `type: ignore` comments were removed from the new test file afterwards (mypy said unused); the file alone was rerun: 18 passed.
- 50 repeats (`repeat_plugin.py`, `HANG1_REPEAT=50`, `-n 2`, one command): the 4 new tests + LIFE01: 250 passed (39.5 s).
- `ruff format --check`, `ruff check`: clean on `generation_pipeline.py`, `qwen_client.py`, `test_task_wait_no_spin.py`. mypy: no error in the three changed files (113 errors in other, untouched files).
- `not_run`: the full suite and the other generation pipeline files rerun in Step 1 (decision 651; this round changed only the wait helper, the `_run` wrapper and `drain_cleanup`, which the 215 tests cover); Windows/Ubuntu CI.

### Handoff labels

- Current status: fix round 1 done; F1, Sonnet F2 and Gemini F2 fixed with tracked tests and killed mutants; F3 recorded as an open residual.
- What was already done: `_await_unowned`, `_run`/`_run_job` split, `drain_cleanup` retrieval, 4 new tests, 4 mutants killed, 50 repeats green, class sweep, Ruff/mypy clean on changed modules.
- What the next agent (PM) must do: re-review the delta only, commit, run the Ubuntu CI shard 2 once; decide on the F3 release-bound follow-up.
- What must not be repeated: the spin analysis, the Step 1 mutants and the 50-repeat run of the 14 old tests; no timeout was widened and no test skipped or relaxed.

## AUTO PROGRESS 2026-11-22T12:13:17+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-afix-c34):
  - `## r3-ci-fix-1122c`
  - `D .secrets/README.md`
  - `M src/image_correction/generation_pipeline.py`
  - `M src/image_correction/qwen_client.py`
  - `M tests/unit/test_task_wait_no_spin.py`
  - `?? tasks/R3_CI_HANG_LIFE01_REVIEW_SONNET.md`
  - `?? tasks/R3_TREE_NATIVE_REVIEW_SONNET.md`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/tests/unit/test_task_wait_no_spin.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/src/image_correction/qwen_client.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/src/image_correction/generation_pipeline.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/tasks/R3_CI_HANG_LIFE01_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/tests/unit/test_auto_reference_reader_inventory.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/.tmp/hang1/test_hang1_ci_shape.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/.tmp/hang1/watchdog_plugin.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/.tmp/hang1/test_hang1_spin.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/.tmp/hang1/test_hang1_release.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/.tmp/hang1/test_hang1_probe.py`
- last assistant text: Adding the tests: F1 (cancel caller cancelled while releasing), F2 (cancel in the tail window), the 'aclose' sibling, and Qwen exception retrieval.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-POLICY-CHOICES review (Claude)

Reviewer `opus-policy-choices-rev` (opus-qa-high, Claude Opus 5.5, effort high). Scope: `git diff e5bb675a feecc8b9`
(149 files) plus merge `024a8c2f` against batch `e3f804c1` (17 conflicts, result_gate ordering fix, gpu_lease
marker race fix). R-257; decisions 314(3), 315, 319-322, 329, 333(3), 334(2). Single pass (decision 112).

**Verdict: RETURN** (F1 and F2 are P2 configuration-gate failures with a concrete wrong result; F3-F5 nonblocking).

## Findings

### F1 - P2 - hidden default / decision 315 - `policy.allow_partial_result`

- **Where:** `src/image_correction/config.py:5435` (`allow_partial_result: StrictBool = False`); the before-validator
  `require_explicit_preservation_permissions` (`config.py:5444-5450`) requires only `preservation_mode` and `allow_global_edit`.
- **Reproduction:** `grep -rln allow_partial_result configs` lists only `configs/evaluation/sprint4-cases.yaml` and
  `configs/evaluation/wp8.example.yaml`. None of the committed runtime profiles with a `policy:` block declares it. A profile
  without the key loads.
- **Observed vs expected:** the key is silently default-filled. The task audit (`tasks/R3_POLICY_CHOICES_TASK.md:420`,
  "all false in committed profiles") and decision 315 ("today's value goes into every committed profile and a missing field is refused")
  require it to be declared explicitly. The fail-closed value hides the drift but does not excuse it. CLAUDE.md treats a hidden
  default on a pass-policy choice, plus a false audit row, as a task failure.
- **Minimal fix:** add `allow_partial_result` to the required-key tuple in the before-validator, write
  `allow_partial_result: false` in every committed profile's `policy:` block, add a missing-key refusal test and repin the goldens
  (justified by the same key).

### F2 - P2 - ignored setting - execution warm pool

- **Where:** `config.py:5470-5530` (`ExecutionSettings.resource_residency / idle_grace_seconds / allow_warm_pool / warm_pool /
  gpu_sharing`, all required and validated); `resources.py:742` `residency_from_execution`.
- **Reproduction:** `grep -rn "residency_from_execution\|execution\.warm_pool\|execution\.resource_residency\|ResourceManager("
  src` finds only the definition in `resources.py`. No production code builds a `ResourceManager` or reads these keys.
  Its only caller is `tests/unit/test_warm_resources.py:412-419`.
- **Observed vs expected:** a profile with `execution.resource_residency: warm_pool` and an approved `warm_pool` block (accepted
  under `host_lease` since Slice 11) loads and validates, then has no runtime effect. Nothing stays warm, no budget is enforced and
  no lease is published under `EXECUTION_LEASE_LABEL`. The user's approved choice is silently ignored, which is an "ignored setting"
  under the CLAUDE.md gate. The audit (`TASK.md:396-400`) says the profile drives the manager, but nothing wires it.
- **Minimal fix:** either wire `residency_from_execution(settings.execution, paths)` into the production owner of the execution
  `ResourceManager`, with a test that a warm profile changes runtime behaviour, or refuse `execution.resource_residency: warm_pool`
  at load with a named "execution warm pool not wired" error and record it as unsupported.

### F3 - P3 - concurrency/protocol - waiter marker create-then-lock window

- **Where:** `gpu_lease.py` `_marker_enter`: the marker file is created, then locked.
- **Scenario (reasoned):** on Linux, a holder's `waiting_peers` scans between create and lock. Its test-lock succeeds, so it
  treats the marker as stale and unlinks it. The waiter still holds an fd on the unlinked inode. The holder no longer sees a
  contention waiter, so it releases only at its idle deadline instead of yielding. The waiter can hit its lease timeout. On Windows,
  `msvcrt` locking on an open handle blocks the unlink, so the window is Linux-only.
- **Fix:** create under a temp name, lock, then `os.replace` to the marker name; or have the holder skip markers younger than one poll.

### F4 - P3 - lifecycle - warm slot orphaned when another slot turns unhealthy

- **Where:** `sam3_service.py:573-583` (`_arm_warm` sets `_warm[slot]` at :654; the `finally` re-appends only `if not
  self._unhealthy`) and `_evict` :721. Mirrored in `editor_service.py`.
- **Scenario (reasoned, multi-slot):** slot A arms warm. Slot B's release fails and sets `_unhealthy` before A's `finally` runs.
  A is in `_warm` but never back in `_available_slots`, so `_evict` returns early forever. Past the deadline the monitor appends it
  to `due` on every loop with `timeout = 0.0`, which busy-spins. A's worker and GPU lease are held until `close()`, so peers starve on
  that GPU.
- **Fix:** in the `finally`, if unhealthy and `self._warm.get(slot)` is this arming, pop it and release; or let `_evict` release a
  warm slot that is not available while `_unhealthy`.
- **Test gap (mutant M3 survived):** dropping `or slot not in self._available_slots` at `sam3_service.py:721` passes all 41
  `test_sam3_warm_pool.py` tests. No test drives the arm-to-re-append window. Under the mutant, an eviction there raises
  `ValueError` on `.remove` and fails the monitor.

### F5 - P3 notes (nonblocking)

- `RequirementPlannerSettings.enabled: Literal[True] = True` remains a single-value Literal. The design said StrictBool; this is a
  decision 315 drift, but there is no wrong result today.
- The SAM and editor warm monitors are `daemon=False`. A host that never calls `close()` hangs at interpreter exit. Shutdown paths
  call it today.
- `protocol-<label>` files are never removed, so a decommissioned peer stays "protocol-ready" for `missing_protocol`. This is
  fail-open only for the readiness check; contention still needs a live marker.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Permissions: no default-fill, request within profile, gen→edit off | clean | `GenerationCorrectionPermissions` all required, pose needs layout; `validate_generation_permissions_within_deployment`; request bounded in `correction_runtime`; all false in profiles |
| Confused deputy (request widening deployment, generation widening policy) | clean | request ≤ deployment and permission ≤ policy both checked; `generation_correction` passes the settings, not the request |
| Partial result: automatic only, labelled, never passed, unverifiable never passes | clean (F1 config) | `validate_partial_result_needs_automatic_review`; `partial_result_record` trusted-verifier gate; `CorrectionPartialResult.passed: Literal[False]`; M1, M2 killed |
| Optional-check policy / result_gate ordering (merge fix) | clean | `BLOCK_OPTIONAL_CHECKS`, advisory reason sets, coordinator re-gate |
| SAM warm pool: budgets, host_lease allow, contention, cleanup | clean except F4 | unload before lease release in `_evict`; error/cancel unload in `finally`; `close` stops the monitor |
| Editor warm pool SDXL-only, qualification off | clean except F4 mirror | `editor_process.persistent`, `editor_capacity_wire` |
| Execution warm pool | **F2** | validated, never consumed |
| ResourceManager delayed stop (timers, generation, async close) | clean in unit scope | `test_warm_resources*.py` |
| gpu-lease/2: VLM/embedding labels, protocol publish, marker atomicity fix | clean except F3 | `_marker_enter/_exit` under `_state`; `peer_lease_labels` from the host service set |
| transport_retries default 0, `max_safe_transport_attempts` retired | clean | 8 profiles at 0; key refused; `max_attempts_per_call == 1+retries` |
| Gemini ledger worst case and Claude ledger after merge | clean | `_units_used` counts reservation + extra attempts; Claude files identical to the batch |
| Gemini approved models | clean | approved ∩ reviewed ∩ kind; output resolution checked |
| Planner chain matches old switches | clean (F5 Literal) | `PLANNER_CHAIN_COMBINATIONS`, `validate_planner_chain` |
| Decision 315: new keys required, no clamps, override tests | **F1**; rest clean | new keys required except `allow_partial_result` |
| Golden repins | justified | `test_auto_reference_off_golden.py` comment names the keys and prior digests |
| Merge `024a8c2f`: count settings moved to `count_verification` | clean | count keys only under `count_verification`; coordinator keeps the `gemini_editor` retries mapping |
| Secrets / security | clean | no credentials touched; `.secrets/` not opened |
| Docs | missing (expected at acceptance) | see below |

## Docs missing (write once at acceptance)

`docs/gpu-execution.md` (warm pool, gpu-lease/2, VLM/embedding labels, contention release); `docs/verification.md` (partial
result, optional-check policy); `configs/README.md` (`allow_partial_result`, permissions, transport_retries, planner chain,
warm keys); `docs/editors.md` (SDXL-only warm editor); notes N067/N068/N088; README tables; the R-257 row in `tasks/REQUIREMENTS.md`.

## Checks run

- Import origin asserted: `<worktree>/src/image_correction/__init__.py`.
- Focused tests via `test_slot.py`, `-n 2`, 13 branch test files: **355 passed, 1 skipped** (Linux mount-table test, `not_run`
  locally).
- Hypothesis `--hypothesis-profile=explore` on the 9 property-test files: **229 passed**.
- Mutants on a scratch copy (`.tmp/rev/`, focused tests only):
  - M1 `automatic_review.py:732` (dropped `trusted is True`): killed by `test_partial_result.py`.
  - M2 `config.py:8075` (disabled the automatic-review requirement): killed.
  - M3 `sam3_service.py:721` (dropped the available-slot guard): **survived** (see F4).

## not_run

- Live GPU warm pool, gpu-lease/2 across processes, Linux flock race (F3): no GPU and no Linux host.
- Full suite and CI: worktree rule; Ubuntu CI is canonical.
- `ruff format --check`, ruff and mypy: author/PM-owned; I had no concrete suspicion.
- Batch failures named in the brief (precision a2, reader inventory, b3 setup, dino): out of scope.

## Delta re-review (`git diff 024a8c2f 7092159d`, decision 112 step 4)

**Verdict: RETURN.** F1, F3 and F4 are fixed. The new F2 wiring adds a P1 and a P2 in the changed lines (N1, N2).

### Prior findings

| Finding | Status | Evidence |
|---|---|---|
| F1 `allow_partial_result` | fixed | No source default (`config.py:5457`). Required by both the model validator and `load_runtime_settings` (`config.py:10618`). 24 profiles add `allow_partial_result: false`. Missing-key refusal covered. |
| F2 execution warm pool | wired, but see N1 and N2 | `managed_qwen_supervisor_pool` builds a `ResourceManager` from `residency_from_execution`. `validate_execution_warm_pool_consumer` refuses a pool with no consumer. This is real runtime behaviour (`test_qwen_warm_pool.py`). |
| F2 pool-off | unchanged behaviour | `pooled` is false, so supervisors take the same per-replica lease path. The only addition is the protocol retraction on `stop()`, which is the intended P3 fix. |
| F3 marker race | fixed | `_open_locked_marker` does create, lock, then `_same_file` identity check, with a bounded 8 x 0.01 s retry on both platforms. The holder-unlinks-first and holder-locks-first interleavings both converge. |
| F4 stranded slot | fixed | `_evict` defers a healthy slot that a batch still owns (0.05 s retry, no spin) and unloads an unhealthy stranded slot, then releases its lease (SAM and editor mirror). M3 replay (deferral removed) is killed: 2 failures. |
| P3 planner `Literal[True]` | accepted | The user choice is planner on or off. It is expressed as `requirement_planner: <block>` or `null`, so `enabled` is a schema-bound presence marker; `enabled: false` is refused (`test_planner_chain.py`). The pre-existing `None` default of the block is unchanged code, outside this delta. |
| P3 daemon monitors, protocol files | fixed | Monitors are daemon threads and `close()` still joins them. `retract_protocol` runs on stop for SAM, the editor, the VLM, embedding and the execution pool. Fail-closed for a same-label sibling. |

### N1 - P1 - lifecycle / GPU lease - idle stop reuses an expired request deadline

- **Where:** `qwen_service.py` `_resident_lease` stores the caller's absolute `shutdown_deadline` in `_stop_deadline`; `resident_stop` uses it, as do the idle timer (`resources.py` `_idle_expired`) and `close()`. `qwen_client.py:1620` passes the request's absolute deadline.
- **Reproduction (probe, scratch copy):** CPU warm pool with `grace=0.3`. One lease with `shutdown_deadline=now+0.1`. The process double models Popen: `kill()` is asynchronous and the child is reaped only by `wait`. After 0.8 s the snapshot is `{'qwen-replica-0': STOP_FAILED}`, `supervisor.running` is True, and the next `pool.lease()` raises `ResourceLifecycleError: Resource is not available for a new lease.`
- **Observed vs expected:** the grace normally outlives the request deadline, so `_stop_process_locked` gets a timeout of 0. It runs terminate, then kill, sees `poll()` None and raises. The record is now `STOP_FAILED` for good, so every later request fails until `close()`. Under `shared_gpu_residency: allow` the pool's `execution` host lease is never dropped (`_drop_gpu_lease` runs only on success), so SAM and editor peers on that GPU starve. Expected: an idle or close stop gets its own configured shutdown budget and succeeds. The test double's synchronous `kill()` hides this.
- **Minimal fix:** a deferred stop (idle timer or close) must not use a request deadline. `resident_stop` should use `deadline=None` (the configured `shutdown_timeout_seconds`) unless it runs synchronously inside the releasing call. Add a regression test with an asynchronous-kill double and a grace longer than the request deadline.

### N2 - P2 - concurrency - the manager lock serialises replica start-up and couples requests

- **Where:** `resources.py:336-357`: `ResourceManager.acquire` holds the manager-wide `RLock` across `self._shared.leases.acquire()` (a host-lease wait) and `_run_sync(record.start)` (a full llama.cpp load, up to `startup_timeout_seconds`). `qwen_service.py` `_resident_lease` calls `manager.acquire(name)` with no deadline or cancel, and hands start arguments over in the shared `self._start_request` (last writer wins).
- **Scenario (reasoned, full path):**
  1. Two replicas. While replica 0 is cold-starting, a request routed to warm replica 1 blocks in `acquire`, and replica 1's releases and idle timers block too. The wait lasts the whole start, regardless of the request's own deadline, so the request can hit `deadline_exceeded` even though an idle warm replica existed. Pool-off starts outside every shared lock (`QwenSupervisorPool.lease`: "start outside the pool lock"), so this is a regression of section 8's concurrent execution on the pooled path.
  2. With three concurrent cold requests on two replicas, A and C both target replica 0 and C overwrites A's `_start_request`. A then starts with C's deadline and `cancel_event`. If C is cancelled, A fails with "startup was cancelled", and C, its request already consumed, starts again with `{}` (no cancel, no work deadline).
- **Pending-user-review answers:** the serialised start is a defect (above). The declared footprint is not a defect: it is an operator-declared, validated, documented deployment value checked against the budgets. Measuring it is a later improvement (P3).
- **Minimal fix:** run start (and the host-lease wait) outside the manager-wide lock, using a per-record `STARTING` state with a condition, so other records stay usable. Pass each caller's own start arguments into its acquire (for example `acquire(name, start=partial(...))`) instead of a shared mutable field, and bound the wait by the caller's deadline and cancel. Add a two-replica test where a warm replica serves while the other starts, and a cross-cancel test.

### Test gap (nonblocking)

- F2 mutant MA (`QwenSupervisorPool.stop` without `self._residency.close()`) failed only through Windows temp-dir teardown, because the leaked `gpu-0.lock` handle blocked cleanup. No assertion checks that `stop()` releases the pool's host lease or retracts `protocol-execution`, so it likely survives on Linux CI. Add both assertions.
- F2 mutant MB (each replica takes its own lease beside the pool's) is killed: 2 failures.

### Checks

- Import origin asserted (worktree `src`). Delta test files via `test_slot.py`, `-n 2`: 359 passed.
- Probe N1, mutants MA and MB, and the M3 replay ran on the scratch copy, which has been deleted.
- `not_run`: live GPU / real llama.cpp idle stop (no GPU), Linux flock interleaving (no Linux host), ruff and mypy (author/PM-owned, no concrete suspicion), full suite and CI (worktree rule).
- Docs: `docs/gpu-execution.md`, `docs/verification.md`, `configs/README.md`, `docs/editors.md`, N067/N068/N088 and the R-257 row now describe the delta accurately. After the N1/N2 fix, the execution-pool row should state the stop budget and the per-replica start isolation.

## Delta re-review 3 (`git diff d4eb2350 099ac85a`, final round under decision 336(3))

**Verdict: ACCEPT.** N1 and N2 are fixed, with no P0-P2 in the changed lines. One P3 residual remains.

| Check | Result | Evidence |
|---|---|---|
| Pooled stops use `vision.shutdown_timeout_seconds` | fixed | `resident_stop` calls `_stop_locked()` with no deadline. The pooled `start` is `partial(self.start, deadline, cancel_event)` without `shutdown_deadline`, so its failed-start cleanup also uses the configured budget. `_start_request` and `_stop_deadline` are removed. Covered by `test_an_idle_stop_after_the_request_deadline_uses_the_configured_budget` and `test_a_non_default_shutdown_budget_bounds_every_pooled_stop`. |
| Failed stop keeps the lease; next lease or close retries and releases | fixed | `_finish_stop` settles `STOP_FAILED` without a drop, and `_drop_gpu_lease` releases only when `_all_stopped`. `acquire` moves `STOP_FAILED` to `STOPPING`, reaps, then restarts. `close` marks every non-stopped record `STOPPING`, then drops once. `_drop_gpu_lease` swaps the lease under the lock, so it is never released twice. Covered by `test_a_failed_idle_stop_keeps_the_host_lease_and_the_next_lease_reaps_it`, which asserts held 1, then a retry, then held 0 after close. |
| Starts and stops outside the manager lock, per-caller args | fixed | `acquire` sets `STARTING` under the lock and runs `start` outside it. Waiters use `Condition.wait` bounded by their own deadline and cancel poll. The host-lease wait sits behind `_gpu_gate`, which is never taken under `_lock`. Lock order is manager then supervisor only; `_resident_lease` never holds the supervisor lock across manager calls. Covered by the two-replica serve-while-start test, the per-caller-args and cancelled-starter tests, and the seeded stress test. |
| Async parity | fixed | Same state machine. `_settle` never awaits and swaps the event. Waiters await the captured event, so they are cancellable. `_finish_stop` is shielded. `aclose` waits for transitions, then stops the marked records. Async tests cover leasable-while-starting and reap-on-acquire. |
| Tests prove the old bugs | confirmed | New tests against the HEAD~1 `resources.py`, `qwen_service.py` and `gpu_lease.py` (scratch copy): 4 failed in `test_qwen_warm_pool.py` (idle budget, shared idle stop, serve-while-start, own cancel), plus teardown errors. `test_warm_resources_transitions.py` fails to import (new API). On HEAD the 6 delta-related files pass: 138 passed, 1 skipped (Linux mount-table test). |
| MA gap | closed | `test_stopping_a_shared_pool_releases_its_host_lease_and_withdraws_its_label` asserts the lease is released and `protocol-execution` is withdrawn. |
| Docs | accurate | `docs/gpu-execution.md` documents the stop budget, the failed-stop lease retention and retry, and starts outside the lock with per-caller bounds. |

**Mutants (scratch copy, focused tests):**
- MX1: `_settle` also drops the lease on `STOP_FAILED`. It survived, but it is **equivalent**: `_drop_gpu_lease` requires `_all_stopped`, so the mutated branch is a no-op. The kept lease is asserted at `test_warm_resources_transitions.py:233,241`.
- MX2: sync `acquire` treats `STOP_FAILED` as `STOPPED` (no reap before restart). Killed: 1 failure.

**Residual (P3, nonblocking):** `_hold_gpu_lease` (both the gate wait and `leases.acquire(deadline=...)`) honours the caller's deadline and the lease timeout, but not its cancel signal. A cancelled cold start can therefore keep waiting for the host lease until the work deadline or lease timeout, and then `start` checks the cancel at once and fails. The wait is bounded and causes no wrong result or leak, and the pool-off path is the same (`_acquire_gpu_lease` inside `start` takes no cancel). Fix later by passing the cancel into a polled lease wait.

**`not_run`:** live GPU and real llama.cpp stop, Linux flock interleaving (no Linux host), ruff and mypy (author/PM-owned, no concrete suspicion), full suite and CI (worktree rule), Hypothesis explore (no property tests in the delta). The scratch copy was deleted.

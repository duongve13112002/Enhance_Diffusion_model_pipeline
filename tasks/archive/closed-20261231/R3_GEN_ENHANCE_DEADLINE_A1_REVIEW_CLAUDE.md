> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-ENHANCE-DEADLINE a1: first full review (Claude)

Reviewer `opus-review-enhdeadline` (QA, Claude Opus 5.5, effort high). Diff `767efdef..ef8e5a54`, branch `r3-gen-enhdeadline-20261011`. Single pass (decision 112), no code edits.

## Verdict

**FAIL (one P2).** The root cause, static budget, overrun path, cap and priority gate are correct. One P2 blocks: the new `timeout` classification of startup deadlines silently widens the decision 236 Claude escalation trigger. All other findings are P3 or residuals.

## Findings

| # | Sev | File:line | Input / command | Observed vs expected | Minimal fix | Proof | Bug class and sibling sweep |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F1 | P2 | `src/image_correction/prompt_enhancement.py:1069-1078` with `:1010-1018` and `_LOCAL_MODEL_FAILURE_REASONS` `:216-253` | Profile with `configs/overlays/claude-escalation.example.yaml` (prompt_enhancement on, per_request and failure_rate_window on); generation job without references (escalation is dropped only when references are sent, `:991`); another holder keeps the host GPU lease for longer than `gpu_sharing.lease_timeout_seconds` (60 s), or the managed server misses `startup_timeout_seconds`. | **Observed:** the supervisor reports `gpu_lease_timeout` / `readiness_deadline_exceeded`. `_local` now returns `"timeout"`, which is in `_LOCAL_MODEL_FAILURE_REASONS`. So `enhance` calls `record_local(failed=True)`, which counts toward the failure-rate window, and then makes a paid per-request Claude call. **Expected (pre-diff and decision 236 F5, quoted at `:212-215`):** "backpressure (refused_overloaded), setup ... record nothing". Before the diff this path returned `enhancer_failed`, which records nothing and makes no Claude call. GPU contention or a model that did not load is backpressure or setup, not "the local model answered nothing usable". | Keep the cap and fallback, but give the startup deadline its own reason (for example `startup_timeout`). Put it in `ENHANCEMENT_OVERRUN_REASONS` (cap, telemetry) and leave it out of `_LOCAL_MODEL_FAILURE_REASONS`. Alternatively, compute `model_failure` without startup-deadline outcomes. Add a test: a controller double with per_request on plus a startup `gpu_lease_timeout` gives no `record_local`, no Claude call, and the cap is present. If the PM wants this widening, amend decision 236 explicitly instead. | reasoned (full path: supervisor `start` `:448-456` sets `outcome`; `_local` `except Exception` `:1069`; `enhance` `:1010-1013`) | **Class:** reason-code reclassification leaking into a second consumer (the cap consumer was intended; the escalation allowlist was not). **Sweep:** all consumers of `_local`'s reason: the cap in `generation_pipeline_runtime.py:643` (intended), `_LOCAL_MODEL_FAILURE_REASONS` (leak), lineage `reason` (fine), `image_generation_client.py:360-372` (records lineage only). Other new outcomes: `shutdown_deadline` timeout (pre-existing `timeout`), `cancelled` (re-raised, no escalation), `refused_deadline_exceeded` (already in the allowlist before the diff). No other `enhancer_failed` reader exists in `src/` (grep). The tests at `test_generation_enhancement.py:844,1300,1352` still pin the generic path. |
| F2 | P3 | `tests/unit/test_r3_gen_enhance_deadline.py` (gate tests) vs `generation_pipeline.py:220-221` | Reviewer mutant m2 deletes `if best[2].done(): continue` in `_PriorityGate._release`. Focused gate tests (`-k "gate or priority or admitted or capacity or cancelled or arrival"`): **7 passed**, so the mutant survived. Probe: hold the slot, queue w1 (priority 0) and w2, call `w1.cancel()`, then leave the holder in the same tick. | Shipped code: `w2 got` (correct). Mutant: `InvalidStateError` in `_release`, a leaked slot, and a hung gate. The guard is correct but no tracked test covers it, because the cancel test yields a tick before the release. | Add a test for the same-tick cancel-then-release race (probe text below). | reproduced | **Class:** a cancellation race that is untested. **Sweep:** mutant m1 (barging: fast path without `not self._waiters`) also survived, but it is **equivalent**. `_release` drains until `value == 0` or the queue is empty, so a non-empty queue implies `value == 0`. Cancel-after-grant hand-on: the author's mutant killed it. |
| F3 | P3 | `generation_pipeline.py:1648` | Read the comment against `:1649-1655`. | The comment says "the fallback is bounded by the job deadline only". The code bounds it by `deadlines.enhancement_seconds` too (second `_stage`), and an overrun fails as `enhancement_fallback_timeout`. | Reword the comment. | reasoned | Comment truthfulness. Sweep: the other new comments (`_PriorityGate`, `_HEAVY_PRIORITY`, the qwen_service sink, the config validator docstring) match the code. |
| F4 | P3 | `generation_pipeline_runtime.py:543-557` | Stage-overrun fallback. | The persisted lineage says `"mode": "off"` (from the off path), while the configured mode was `vlm`. Only `stage_overrun` and `timing` show the overrun. A reader of `record.prompt.lineage.mode` sees "off". | Record `"mode": "<configured>"` plus `"path": "enhancement_off_fallback"`, or add `configured_mode`. | reasoned | Evidence truthfulness. Sweep: `enhanced_prompt=None`, `send_references`, `enhancer_saw` (over-records all references, Q-2 safe) and the caps are correct. |
| F5 | P3 | `prompt_enhancement.py:1078-1079` | `QwenClientError("deadline_exceeded")` raised by the lease pre-check (`qwen_client.py:1613-1616`) or by client cleanup past its reserve (`:1671-1677`). | `timer_fired` is `call_deadline`, but no call ran. | Label from the error site, or use `deadline_exceeded` generically. | reasoned | Telemetry labelling. Sweep: `work_deadline`, `shutdown_deadline`, `cancelled` and the startup labels are correct. |
| F6 | P3 | `config.py:7626-7633`; `test_r3_gen_enhance_deadline.py:113-120` | All five committed profiles keep `generation_pipeline.enhancement.mode: "off"` (dev `:1866`, h200 `:1193`, 8gb `:1848`, qwen-image `:619`, sglang `:794`). | The validator returns early on every committed profile. `test_committed_profiles_declare_the_static_budget_and_it_fits` checks hand constants (`>= 325`), not the validator. A profile whose mode is flipped to `vlm` is validated only through the dev-derived `vlm_payload`. The stage check also allows zero slack (`total > stage`), although the stage also runs `_prompt_budget` (tokenizer hashing) and Gemini staging before the enhancer. | Parametrize the committed-profile test to flip the mode to `vlm` and run `RuntimeSettings.model_validate`. Optionally require `total < stage`. | reasoned | Coverage of the validator. Sweep: per-profile values (startup 180 managed_local, cleanup 25, call 30, 1+1 calls, margin 30, timeout 300, stage 600/360) all satisfy it. The job-stage sum on h200 and the qwen-image examples is 3300 <= 3600. |

## Residuals and questions (non-blocking)

- **R1, correction behaviour change (decision 252 requalification):** `QwenServerSupervisor.start` now shares one `startup_timeout_seconds` between the GPU-lease wait and the model load. The planner and verifier in correction see this too. Before, the load got a fresh window after the lease. Now the load gets `startup - lease_wait`. The `GpuLeaseManager._limit` bounds the lease wait by `lease_timeout_seconds` (60 s on dev, `gpu_lease.py:305-311`), so the worst case drops the load window from 180 s to at least 120 s. This is not a wrong result on present evidence, but it is a semantic change in correction to record and requalify.
- **R2, Q4 wording:** with `generation_pipeline.correction.mode: after_generation`, a job capped `enhancement_timeout` can still end `completed` (`corrected_checks_passed`) through `_terminal_for_verdict` (`generation_pipeline.py:723-732`). This holds for every cap and predates the diff. Correction is `off` in all committed profiles. The handoff's "never completed" is true only without correction. PM: confirm that Q4 means the generation verdict.
- **R3, scope of "never waits behind the generator":** the gate orders in-process heavy stages only. A separately deployed generator that keeps the host GPU lease (idle grace, async unload) can still delay the enhancer, for at most `lease_timeout_seconds`. It then fails closed to the capped fallback with references kept. That outcome is truthful, but the claim should carry this bound.
- **R4, root cause is inspection-proven, not field-observed:** no job record in `runs/` shows the overrun (the two R3 8 GB records show `reason: disabled`). The user asked for a "deadline set from measurements". Per PM Q2, it comes from configured ceilings, and the measurement is honestly `not_run`. The task file says the 60 s timer "is the one that fired". It should say "would fire (by inspection; CPU reproduction)".

## Coverage

| Dimension | Result | Evidence |
| --- | --- | --- |
| Root cause | Correct by inspection: old `work_deadline = now + 60` was passed as the supervisor `deadline` and cut `min(clock + startup, deadline)`; lease, load and both calls shared it. Fix is structural (shared startup window, validated window covering startup + calls + margin), not only a bigger number. | `git show 767efdef:` qwen_service / prompt_enhancement; R4 |
| Deadline validation | Arithmetic correct: 180 + 2*30 + 30 = 270 <= 300; 300 + 25 <= 360 / 600; the Claude window is counted (over-counted when references disable escalation, which is safe). Cleanup equals `PromptEnhancer._cleanup_seconds` (`from_resolved` `:732`). No double count of the GPU wait. h200 / qwen-image change 300 -> 360 is required by the rule and documented in the profile comment. | F6 |
| Timeout classification | Cap consumer correct; escalation consumer leaks. | F1 |
| Overrun path | Same `_prepare_prompt(enhance=False)` path as off; references kept; refusal stands; caps `enhancement_timeout`; fallback overrun fails closed; Gemini re-staging idempotent (`:514-516`); timing sink popped on success, fallback or `release`. | F3, F4 |
| Priority gate | Bounded holders, FIFO within one priority, cancel-before and cancel-after-grant are safe. No pre-emption. Starvation is bounded by `max_concurrent_jobs` (one enhancement per job). No nested heavy acquire, so no deadlock. Correction uses the default priority. Residency is unchanged (the gate only reorders). | probes, F2, R3 |
| Lifecycle | Lease exit and stop paths unchanged; the `unload_when_idle` stop at `leases == 0` is untouched; the startup thread keeps its context copy (`to_thread`). | code read |
| Telemetry | Fixed keys, `_finite_seconds`, no paths, prompts or secrets; persisted in `record.prompt.lineage.timing`. | F5 |
| Evidence scopes / import closure | `test_evidence_hash_scopes.py` is unchanged and passes. | run below |
| Correction regression | One semantic change. | R1 |
| Config audit / literals | Rows complete; the priority ranks being `protocol-bound` is acceptable. `SelectionModel.explicit` relaxation: `PromptEnhancementSettings.deadline_margin_seconds` is the only optional field in all four subclasses (probe), so there is no blast radius. Pydantic 2.13.5 supports `exclude_if`. | probe |
| Tests / mutants | Delta tests pass. Author's 10 mutants are not replayed (sampled by reading). Reviewer mutants: m1 survived (equivalent), m2 survived (F2). | below |
| Docs | No live doc states the old drop rule; docs are deferred to acceptance (decision 113). | grep README/docs/configs README |
| Security / secrets | No secret access, no new network or path surface. | code read |

## Commands run

- `pytest -q -n 2 tests/unit/test_evidence_hash_scopes.py tests/unit/test_r3_gen_enhance_deadline.py` (slot limiter, origin = worktree `src`): **138 passed**.
- Mutants m1 and m2 (copied `src tests prompts configs contracts` under `.tmp/review-enhdeadline-claude/`, origin asserted), focused `-k` gate tests: m1 **7 passed (survived, equivalent)**, m2 **7 passed (survived)**.
- Race probe (F2): shipped code `w2 got`; m2 `InvalidStateError` at `_release`. Probe body: `async with gate.slot(1): w1=task(slot(0)); w2=task(slot(1)); await sleep(0); w1.cancel()` then `await w2`.
- `not_run`: ruff and mypy (author ran them; no suspicion); author mutants (not re-run, decision 110); Hypothesis `explore` profile; full suite (CI is canonical); any GPU or live run (not authorized).

## Attempt 2 delta re-review

Diff `d3b7d0a1..10edf6d0` (commit `10edf6d0`). Delta only (decision 112 step 5). No code edits.

### Verdict

**PASS.** F1 to F6 and R1 are fixed and none of the changed lines regresses. There are two new findings, both P3 and non-blocking: N1 is a test gap (mutants m3 and m4 survived) and N2 is a telemetry label (reproduced). Neither changes escalation, the cap or the prompt.

### Per-finding table

| # | Status | Concrete scenario checked |
| --- | --- | --- |
| F1 | **Fixed** | A GPU-lease timeout, readiness deadline, lease pre-check, hanging start, hanging teardown or cleanup past its reserve now returns `enhancer_startup_timeout` or `enhancer_shutdown_timeout`. Both reasons are in `ENHANCEMENT_OVERRUN_REASONS` (cap kept) and are not in `_LOCAL_MODEL_FAILURE_REASONS` (`prompt_enhancement.py:1019-1022`), so they give no `record_local` and no paid call. A call that times out (`timeout` / `work_deadline`) or a mid-call `refused_deadline_exceeded` is still counted and escalated. `child_exited_before_ready` and `gpu_lease_conflict` stay `enhancer_failed` and are not counted, as before a1. Pinned by the 11-row `SWEEP` and the set test. A cancel is re-raised and never recorded. |
| R1 | **Fixed** | Correction's path (`shared` False, `timed` False) is the base code: `_acquire_gpu_lease(deadline)` and a fresh `clock + startup` after the spawn (diffed against `767efdef`). Reviewer mutant m5 (use the shared limit without `shared`) is killed by `test_correction_startup_window_is_pinned_to_its_configured_value`. |
| F2 | **Fixed** | `test_a_waiter_cancelled_in_the_tick_of_the_release_neither_leaks_nor_crashes` is my a1 probe. It cancels w1 and leaves the holder in the same tick, then asserts `["second"]`, `_value == 1` and no waiters. |
| F3 | **Fixed** | The comment at `generation_pipeline.py:1645-1650` matches the code (its own stage timer, then `enhancement_fallback_timeout`). |
| F4 | **Fixed** | `fallback_prompt` records the configured mode and `path: enhancement_off_fallback`. The plain off path has no `path` (asserted). No contract or reader in `src/` keys on `lineage.mode`. |
| F5 | **Fixed** (sibling in N2) | The pre-check gives `lease_deadline`; the cleanup past its reserve after the calls gives `cleanup_deadline`. |
| F6 | **Fixed** | Each committed profile is parametrized: the mode is flipped to `vlm` and `RuntimeSettings.model_validate` runs; a window 1 s short and a stage 1 s short are refused. Zero slack is still allowed; acceptable as a residual. |
| R2-R4 | Recorded as residuals | Unchanged by the delta. |

### Context variable (`SHARED_STARTUP_BUDGET`)

| Question | Result | Evidence |
| --- | --- | --- |
| Reset on every exit path | Yes. `set` at `prompt_enhancement.py:1052` is synchronous and followed directly by `try`, so no await can come in between; the reset is in `finally` (`:1107`). | Probe: the job task and a child `to_thread` created afterwards both see `False` after success, `enhancer_failed`, a work timeout and an outside cancel (5 passed). |
| Leak into a later correction or verification start | No. Only `_local` sets the flag (grep). Tasks created inside `_local` are the lease's `enter_task`/`to_thread` (intended), `_finish_cancelled_startup` and the shielded release (both stop only). `QwenSupervisorPool` creates no tasks or threads. A context-free `threading.Thread` on 3.12 does not inherit the flag. | Code read: `qwen_service.py:635-750` and `qwen_client.py:1581-1679`. |
| Concurrent jobs | Isolated per task. A concurrent correction task reads `False` while an enhancement holds `True`. On a shared supervisor, a correction waiting on `_lock` behind an enhancer start either reuses the running server or, if that start failed, does its own start under the original semantics. That wait existed before (it used to be capped at 60 s). | Probe `concurrent_jobs_isolated` passed; code read `qwen_service.py:354-361`. |
| Correction window exactly as before | Yes, including under concurrency. Correction never sets `STARTUP_TIMING` either, so it reads the clock in the same order as before. | Diff against `767efdef`; m5 killed. |

### New findings

| # | Sev | File:line | Input / command | Observed vs expected | Minimal fix | Proof | Bug class and sibling sweep |
| --- | --- | --- | --- | --- | --- | --- | --- |
| N1 | P3 | `prompt_enhancement.py:1052,1107`; `tests/unit/test_r3_gen_enhance_deadline.py` | Reviewer mutants on a copied tree, running the whole deadline file: m3 deletes `SHARED_STARTUP_BUDGET.reset(shared_token)`; m4 changes `set(True)` to `set(False)`. | **Observed:** m3 89 passed and m4 89 passed (both survived). **Expected:** a test fails. The shipped code is correct (probes above). However, nothing pins that the enhancer turns on the shared budget, which is a1's root-cause invariant. Nothing pins that it turns it off again either, which is the R1 leak guard: a correction started later from the same job task would inherit a shared, shrunken window. The supervisor tests set the flag by hand, and the enhancer harness uses context doubles. | Add one test. Use a context double whose `__aenter__` records `await asyncio.to_thread(SHARED_STARTUP_BUDGET.get)` (expect `True`). After `enhance` returns, on success, failure and cancel, assert `SHARED_STARTUP_BUDGET.get() is False`. | reproduced (mutants) | **Class:** context-propagation invariant with no test. **Sweep:** `STARTUP_TIMING` set and reset is pinned indirectly by the timing tests; `ENHANCEMENT_TIMING_SINK` is pinned by the fallback test; m5 (the supervisor side) is killed. |
| N2 | P3 | `prompt_enhancement.py:1085-1104` | The model call runs past the work deadline (`hanging_call`), then the client cleanup raises `QwenClientError("deadline_exceeded")` (`cleanup_overrun`). This happens when cleanup runs past its reserve at `qwen_client.py:1671-1677` after a work timeout. | **Observed:** reason `refused_deadline_exceeded`, timer `call_deadline`. **Expected:** reason `timeout`, timer `work_deadline`, the invariant that `test_a_work_deadline_timeout_keeps_its_reason_when_the_teardown_hangs_too` pins for the `TimeoutError` form. Both reasons are counted, so escalation, the window and the cap are the same; only the telemetry is wrong (an F5 sibling). | In `except Exception`, keep the outcome when `timer == "work_deadline"`, or test `calls_done or timer == "work_deadline"` before the `call_deadline` branch. Add the combined row to `SWEEP`. | reproduced (probe printed `REASON refused_deadline_exceeded TIMER call_deadline REC [True] PAID 1`) | **Class:** a later teardown error overwrites an outcome that was already decided. **Sweep:** the `TimeoutError` form is guarded (`:1076`). A generic teardown exception after successful calls turns the prompt into `enhancer_failed`; that predates a1, fails closed and is out of the delta. `ValidationError` cannot come from teardown. |

### Regression checks (changed lines)

- **Cap:** every overrun reason caps `enhancement_timeout` (the `SWEEP` set assertion).
- **Fallback with references kept:** the F4 test asserts the same generator bytes and `send_references` as the off path.
- **Priority gate:** unchanged code; F2 is now tested.
- **Unload when idle:** the `lease`/`_stop_locked` at `leases == 0` is untouched.
- **WinError 32** in `test_gpu_lease.py::test_sam_service_keeps_the_lease_when_unload_fails`: the delta touches no GPU-lease or SAM file, so it is not made worse (not re-run).

### Commands run (a2)

- Delta tests through the slot limiter, origin = worktree `src`: `pytest -q -n 2 test_r3_gen_enhance_deadline.py test_evidence_hash_scopes.py test_generation_enhancement.py` gave **328 passed**.
- Mutants on copied allowlisted trees, origin asserted, whole deadline file: m3 **survived** (89 passed), m4 **survived** (89 passed), m5 **killed** (1 failed).
- Context-variable probes: 5 passed. N2 probe: reproduced.
- Scratch `.tmp/review-enhdeadline-claude-a2` removed.
- `not_run`: ruff and mypy (no suspicion); author mutants (decision 110); full suite (CI is canonical); GPU or live runs (not authorized).

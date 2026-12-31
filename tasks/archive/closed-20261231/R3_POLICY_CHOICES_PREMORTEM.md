> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Attack Catalogue & Design Analysis: R3-POLICY-CHOICES

**Document Version:** 1.0  
**Date:** 2026-10-14  
**Author:** Gemini (Fresh Pre-Mortem Author)  
**Task:** R3-POLICY-CHOICES (Requirement R-257; Decisions 130, 314(3), 315, 316(3))  
**Target Design:** `notes/TASK_AND_DESIGN.md` (Designer: `opus-policy-choices`, Rev 1)  
**Target Codebase:** `files/` (`config.py`, `resources.py`, `sam3_service.py`, `sam3_process.py`, `result_gate.py`, `requirement_planner.py`, `requirement_runtime.py`, `observation_audit.py`, `gemini_editor.py`, `claude_settings.py`, `correction_production.py`)

---

## Executive Summary

R3-POLICY-CHOICES transitions hardcoded policy and deployment choices (resource warm pools, advisory optional checks, requirement planner execution chains, model identities, placement limits, and editor backends) from hard-clamped source constants into validated profile configurations at today's default values (CLAUDE.md section 5, decision 315, N088 G5). 

Because this touches **GPU and process lifecycles, pass authorization, architecture, cloud expenditures, and evidence binding**, it is classified as a **high-risk task**. In accordance with AGENTS.md decision 130, this pre-mortem attack catalogue is formulated *before implementation* to identify every concrete failure mode, race condition, authorization bypass, and protocol violation that a naive or subtle implementation could introduce.

---

## Attack Catalogue by Class

```
Summary of Attack Classes:
  1. Concurrency and Lifecycle  [ATK-LIFECYCLE-01 to ATK-LIFECYCLE-09]
  2. Authorization              [ATK-AUTH-01 to ATK-AUTH-05]
  3. Architecture and Cloud     [ATK-ARCH-01 to ATK-ARCH-07]
  4. Identity and Binding       [ATK-BIND-01 to ATK-BIND-06]
  5. Negation and Quantity      [ATK-QUANT-01 to ATK-QUANT-04]
  6. Protocol and Platform      [ATK-PLAT-01 to ATK-PLAT-03]
  7. Failure Paths              [ATK-FAIL-01 to ATK-FAIL-05]
Total catalogued attacks: 39
```

---

### 1. Concurrency and Lifecycle

#### ATK-LIFECYCLE-01: Warm Pool Idle Unload Racing New Batch Acquisition
- **Class:** Concurrency and Lifecycle
- **Concrete Input / Sequence:**
  1. Profile enables warm pool: `resource_residency: warm_pool`, `idle_grace_seconds: 600`, `gpu_sharing.mode: dedicated`.
  2. Slot 0 finishes batch $N$ cleanly. Adapter remains resident, idle deadline armed at $T_{\text{idle}} = \text{now} + 600\text{s}$.
  3. At $t = T_{\text{idle}}$, the background monitor thread wakes, identifies Slot 0 as expired, and begins invoking `_release_adapter(0)`.
  4. Concurrently at $t = T_{\text{idle}} + \epsilon$, a new request arrives in `_process_batch`. It inspects `_available_slots`, pops Slot 0, observes `self._adapters[0]` is present, disarms the deadline, and immediately attempts `adapter.process_batch(work_items)`.
  5. Simultaneously, the monitor thread proceeds inside `_release_adapter(0)`: it closes the child process stdin/stdout, terminates the OS process, and releases the GPU lease.
- **Wrong Result (Naive Implementation):**
  The new batch write fails with `BrokenPipeError` or hangs in deadlock waiting on a killed worker IPC pipe; or worse, the worker is killed mid-inference, leaving output frames corrupted while `_process_batch` encounters an unhandled exception and marks the service permanently `_unhealthy`.
- **Fail-Closed Invariant:**
  Slot state transitions must be serialized through a strict state machine (`COLD`, `STARTING`, `BUSY`, `WARM_IDLE`, `UNLOADING`) protected by `_lifecycle_lock`. A slot cannot be popped from `_available_slots` for a new batch if unload has commenced; conversely, the monitor thread must atomically claim the slot from `WARM_IDLE` into `UNLOADING` while removing it from `_available_slots` under lock. If an unload is in flight, the new batch must either wait for clean cold initialization or route to another slot.
- **Proving Test:**
  `test_sam3_warm_pool_idle_unload_race_with_new_batch`: Use a controlled fake adapter clock. Advance clock to expiration; trigger concurrent `_process_batch` and monitor unload; verify no unhandled pipe errors occur, no double lease release occurs, and the batch either runs on a freshly initialized worker or cleanly queues without data corruption.

---

#### ATK-LIFECYCLE-02: Monitor Thread vs Service Close / Agent Handoff
- **Class:** Concurrency and Lifecycle
- **Concrete Input / Sequence:**
  1. SAM service runs with background idle monitor thread active.
  2. Execution finishes, test runner or service shutdown calls `sam3_service.close()`.
  3. `close()` acquires `_lifecycle_lock`, sets `_closed = True`, unloads adapters, and deletes entries from `_slot_leases`.
  4. Concurrently, the monitor thread wakes up from `sleep()`, accesses `self._adapters` or `self._slot_leases`, and attempts cleanup on deleted keys, or hangs sleeping for the remaining grace seconds.
  5. Agent finishes turn without joining the monitor thread, leaving a live background thread running into the next agent's session.
- **Wrong Result (Naive Implementation):**
  `KeyError` or `AttributeError` in background thread; or service `close()` hangs; or monitor thread survives turn boundary, violating CLAUDE.md section 8 ("Agents stop every server, worker and subprocess they start before handoff").
- **Fail-Closed Invariant:**
  The idle monitor must be an explicitly managed lifecycle component with a wake-up `threading.Event`. `service.close()` must set the stop event, disarm all timers, wait with a finite timeout (`worker_shutdown_seconds`) for the monitor thread to join, and assert thread termination before returning.
- **Proving Test:**
  `test_sam3_warm_pool_monitor_thread_terminates_on_close`: Start service with warm pool enabled; verify monitor thread is alive; call `service.close()`; assert monitor thread is joined and dead within 500ms; assert no unhandled exceptions logged in background.

---

#### ATK-LIFECYCLE-03: Failure or Timeout or Cancellation While Warm
- **Class:** Concurrency and Lifecycle
- **Concrete Input / Sequence:**
  1. Service is configured with warm pool enabled.
  2. Batch 1 executes, but during inference:
     - Case A: Child worker encounters CUDA error or malformed tensor and raises `WorkerProtocolError`.
     - Case B: Batch inference exceeds `request_timeout_seconds` (timeout).
     - Case C: The caller's async task is cancelled (`asyncio.CancelledError`).
     - Case D: Worker returns output, but `validate_sam_response` fails due to mask geometry mismatch.
  3. A naive implementation catches the exception in `_process_batch`, notes `allow_warm_pool == True`, and keeps the worker warm to avoid re-initialization overhead.
- **Wrong Result (Naive Implementation):**
  A desynchronized, poisoned, or cancelled worker remains resident in VRAM. Subsequent batch 2 sends work to the corrupted worker, receiving stale responses, misaligned frame IDs, or hanging the IPC pipe indefinitely.
- **Fail-Closed Invariant:**
  Invariant W1: Warm residency is permitted **strictly and only after a 100% clean, verified batch completion**. Any exception, timeout, cancellation, response count mismatch, or response schema validation failure MUST immediately mark the slot dirty and force an ungraceful cold teardown (`adapter.unload()` with SIGKILL / job object termination) and release the lease. It must never arm the warm idle timer.
- **Proving Test:**
  `test_sam3_warm_pool_unloads_immediately_on_error_or_cancel`: Parameterize over `[RuntimeError, TimeoutError, asyncio.CancelledError, ResponseValidationError]`. Execute batch with injected fault; assert child process PID is terminated, slot is empty, GPU lease is released, and slot is cold.

---

#### ATK-LIFECYCLE-04: Host GPU Lease Held by Warm Worker on Shared 8 GB GPU
- **Class:** Concurrency and Lifecycle
- **Concrete Input / Sequence:**
  1. User operates an 8 GB single-GPU laptop running both SAM 3 and local SDXL/FLUX editor.
  2. Profile declares `gpu_sharing.mode: host_lease` and sets `segmentation.resource_residency: warm_pool` with `idle_grace_seconds: 600`.
  3. SAM 3 runs a segmentation job for Step 1 of correction. Because warm pool is enabled, SAM 3 holds the OS GPU lock file (`.tmp/gpu-leases/gpu-0.lock`) and sleeps waiting for the 600s idle timeout.
  4. Step 2 requires local editor (SDXL inpainting). The editor attempts to acquire the GPU lease with `lease_timeout_seconds: 60.0`.
- **Wrong Result (Naive Implementation):**
  The editor waits 60s, fails to acquire the lease, raises `CorrectionProductionError("GPU lease acquisition timed out")`, and aborts the user's correction job. The 8 GB laptop is deadlocked/starved by its own warm pool.
- **Fail-Closed Invariant:**
  Invariant W2: `warm_pool` is **strictly forbidden when `gpu_sharing.mode == "host_lease"`**. Configuration validator must fail closed at load time with `ValueError("warm_pool_requires_dedicated_gpu")`. Dedicated GPU sharing alone may use warm pool.
- **Proving Test:**
  `test_config_refuses_warm_pool_with_host_lease`: Create configuration with `resource_residency: warm_pool` and `gpu_sharing.mode: host_lease`; assert `load_runtime_settings` raises `ValueError` matching `"warm_pool_requires_dedicated_gpu"`.

---

#### ATK-LIFECYCLE-05: Budget Overrun at Load Time
- **Class:** Concurrency and Lifecycle
- **Concrete Input / Sequence:**
  1. Warm pool configured with `ram_budget_bytes: 4294967296` (4 GB) and `vram_budget_bytes: 3221225472` (3 GB).
  2. Worker process spawns, loads model weights, and sends `ready` IPC handshake frame reporting RSS = 4.8 GB and `torch.cuda.memory_reserved()` = 3.8 GB.
- **Wrong Result (Naive Implementation):**
  Service accepts the worker, logs a warning, and retains it in warm pool indefinitely. Host system suffers memory thrashing or OOM in peer processes.
- **Fail-Closed Invariant:**
  Invariant W4: If memory usage reported at startup exceeds `ram_budget_bytes` or `vram_budget_bytes`, the worker MUST NOT be retained warm. It must process the immediate batch as cold, unload immediately upon batch completion, and set `residency: warm_refused_budget` in its lifecycle snapshot.
- **Proving Test:**
  `test_warm_pool_worker_refused_warmth_on_budget_overrun`: Mock worker `ready` frame reporting memory > budget; execute batch; assert worker unloads immediately after batch; assert `lifecycle_snapshot().residency == "warm_refused_budget"`.

---

#### ATK-LIFECYCLE-06: Inference Memory Leak Bypassing Startup Budget Check
- **Class:** Concurrency and Lifecycle
- **Concrete Input / Sequence:**
  1. Worker loads within budget at `ready` frame (RSS = 2 GB, VRAM = 2.5 GB vs 4 GB budget).
  2. During batch processing, native PyTorch/CUDA allocations expand cached memory to 5.5 GB (e.g. dynamic resolution expansion or attention cache leak).
  3. Batch finishes cleanly. The implementation only checked the budget at `ready` handshake.
- **Wrong Result (Naive Implementation):**
  Worker is placed into warm pool despite currently occupying 5.5 GB VRAM (exceeding budget by 1.5 GB). Subsequent batches push memory beyond device capacity, crashing the GPU driver.
- **Fail-Closed Invariant:**
  The worker IPC response frame must report memory usage *at batch completion*. The service must evaluate post-batch memory against budgets before arming the idle timer. If post-batch memory exceeds budget, the worker must be torn down cold.
- **Proving Test:**
  `test_warm_pool_worker_unloads_if_post_batch_memory_exceeds_budget`: Mock batch response reporting VRAM over budget; assert worker unloads cold instead of arming idle timer.

---

#### ATK-LIFECYCLE-07: VRAM Release Proof via `empty_cache()` Fallacy
- **Class:** Concurrency and Lifecycle
- **Concrete Input / Sequence:**
  1. Implementation uses an in-process adapter (or managed worker that calls `torch.cuda.empty_cache()` without process exit).
  2. Idle timer expires; `adapter.unload()` is invoked.
  3. The adapter deletes Python tensor references and calls `torch.cuda.empty_cache()`, but leaves the Python process running.
  4. Service claims VRAM is released and releases GPU lease.
- **Wrong Result (Naive Implementation):**
  CUDA context (300 MB - 1 GB) and memory held by native C++ allocators remain bound to the process. Another service acquires the lease, tries to allocate its maximum VRAM, and crashes with CUDA Out of Memory.
- **Fail-Closed Invariant:**
  Invariant W3: Proof of VRAM release requires **OS-level process exit** (verified via `process.poll() is not None` / job object / `waitpid`). In-process adapters are strictly forbidden from configuring warm pool (`warm_pool_requires_process_worker`).
- **Proving Test:**
  `test_in_process_adapter_refuses_warm_pool`: Configure `deployment_mode: in_process` with `resource_residency: warm_pool`; assert configuration validation fails with `ValueError("warm_pool_requires_process_worker")`.

---

#### ATK-LIFECYCLE-08: ResourceManager Delayed Stop Race with Re-Acquisition
- **Class:** Concurrency and Lifecycle
- **Concrete Input / Sequence:**
  1. `ResourceManager` configured with `allow_warm_pool: True`, `idle_grace_seconds: 10.0`.
  2. Consumer A acquires lease, executes, releases lease. Active lease count drops to 0.
  3. `ResourceManager` arms delayed stop callback for $T = \text{now} + 10\text{s}$.
  4. At $T - 1\text{s}$, Consumer B calls `acquire("res1")`. Lease count becomes 1.
  5. At $T$, the scheduled delayed stop callback fires.
- **Wrong Result (Naive Implementation):**
  The delayed stop callback executes `record.stop()`, killing the underlying resource while Consumer B is actively utilizing it!
- **Fail-Closed Invariant:**
  Any `acquire()` call on a resource with a pending delayed stop MUST cancel and disarm the stop timer under lock before granting the lease. A stop callback must verify under lock that lease count is still 0 before invoking `stop()`.
- **Proving Test:**
  `test_resource_manager_delayed_stop_cancelled_by_acquire`: Register resource in `ResourceManager`; acquire and release; verify stop is scheduled; acquire again before expiry; advance clock past expiry; assert resource `stop()` was never invoked.

---

#### ATK-LIFECYCLE-09: AsyncResourceManager Cancellation During Delayed Stop
- **Class:** Concurrency and Lifecycle
- **Concrete Input / Sequence:**
  1. `AsyncResourceManager` has an active delayed stop task (`asyncio.sleep(idle_grace_seconds)`).
  2. Service shutdown or outer async scope cancellation cancels the manager's task.
  3. A naive cancellation handler catches `CancelledError`, does not execute `stop()`, and exits.
- **Wrong Result (Naive Implementation):**
  Resources remain running in the background indefinitely after the async event loop shuts down.
- **Fail-Closed Invariant:**
  `AsyncResourceManager.close()` must be shielded and unconditionally execute `stop()` for all registered resources regardless of cancellation.
- **Proving Test:**
  `test_async_resource_manager_close_stops_resources_on_cancel`: Cancel the task calling `close()`; assert all registered resources have their async `stop()` callback executed to completion.

---

### 2. Authorization

#### ATK-AUTH-01: Advisory Policy Converting Mandatory Violation to Pass
- **Class:** Authorization
- **Concrete Input / Sequence:**
  1. Profile configures `correction.review.optional_check_policy: advisory`.
  2. Input to `result_gate.evaluate_result_gate` contains:
     - Mandatory requirement check $R_1$: `status = RequirementStatus.VIOLATED`.
     - Non-mandatory requirement check $R_2$: `status = RequirementStatus.UNVERIFIABLE`.
  3. A naive implementation checks `optional_check_policy == "advisory"` and overrides the gate decision to `PASSED_AUTOMATED_CHECKS` because it saw non-mandatory checks were advisory.
- **Wrong Result (Naive Implementation):**
  An image with an explicit failure of a mandatory requirement is automatically approved and delivered as a passing edit.
- **Fail-Closed Invariant:**
  Invariant O1: `optional_check_policy: advisory` affects **strictly and only** `optional_check_unresolved`. If ANY mandatory check is `VIOLATED` or `UNVERIFIABLE`, the gate MUST return `NOT_COMPLETED` (for violated) or `NEEDS_REVIEW` (for unverifiable mandatory).
- **Proving Test:**
  `test_result_gate_advisory_policy_never_bypasses_mandatory_failure`: Provide `ResultGateInput` with 1 violated mandatory requirement and 1 unverifiable optional requirement under `optional_check_policy: advisory`; assert status is `NOT_COMPLETED` and reason codes include `requirement_violated`.

---

#### ATK-AUTH-02: Advisory Policy Bypassing Verifier Disagreement (Decision 242)
- **Class:** Authorization
- **Concrete Input / Sequence:**
  1. Profile configures `correction.review.optional_check_policy: advisory`.
  2. Primary verifier and escalation verifier disagree on an optional requirement check (e.g. Primary: SATISFIED, Escalation: VIOLATED).
  3. `visual.provenance.escalation.disagreements` is populated.
  4. Naive implementation ignores disagreement because it pertained to an "optional" check.
- **Wrong Result (Naive Implementation):**
  A verifier disagreement is suppressed and passes automated checks, directly violating AGENTS.md decision 242 ("a verifier disagreement never passes, whatever checks the caller evaluates").
- **Fail-Closed Invariant:**
  Any verifier disagreement MUST unconditionally produce `FinalResultStatus.NEEDS_REVIEW` with reason `verifier_disagreement`. The advisory policy is strictly prohibited from clearing `verifier_disagreement`.
- **Proving Test:**
  `test_result_gate_advisory_policy_retains_verifier_disagreement`: Input with `verifier_disagreement` on an optional requirement under `advisory` policy; assert decision is `NEEDS_REVIEW` with `verifier_disagreement` in `reason_codes`.

---

#### ATK-AUTH-03: Advisory Policy Passing Untrusted or Uncertain Verifier Evidence
- **Class:** Authorization
- **Concrete Input / Sequence:**
  1. Visual verifier output has `is_trusted_verifier = False`, or contains `uncertainties` / `uncertain_new_issue`.
  2. Profile has `optional_check_policy: advisory`.
  3. Naive implementation clears review reasons if all mandatory checks passed.
- **Wrong Result (Naive Implementation):**
  Untrusted model outputs or hallucinated verification reports are accepted as automated passes.
- **Fail-Closed Invariant:**
  `visual_evidence_not_trusted`, `verifier_uncertainty`, and `uncertain_new_issue` MUST always force `NEEDS_REVIEW`.
- **Proving Test:**
  `test_result_gate_advisory_policy_blocks_untrusted_verifier`: Test matrix of untrusted/uncertain visual reports under `advisory` policy; assert all return `NEEDS_REVIEW`.

---

#### ATK-AUTH-04: Consumer Reading Advisory Pass as Full Automated Pass
- **Class:** Authorization
- **Concrete Input / Sequence:**
  1. Result gate evaluates a candidate with unresolved optional checks under `advisory` policy.
  2. Result gate returns status `PASSED_AUTOMATED_CHECKS`.
  3. Downstream consumer (e.g. `candidate_coordinator.py:2176` or `auto_references.py:90`) checks:
     `if decision.status == FinalResultStatus.PASSED_AUTOMATED_CHECKS:` and promotes candidate to an approved auto-reference.
- **Wrong Result (Naive Implementation):**
  A candidate with unresolved visual flaws is promoted to a golden reference asset for subsequent generation stages.
- **Fail-Closed Invariant:**
  Invariant O2: When `optional_check_policy == "advisory"` allows a pass with unresolved optional items, the decision record MUST NOT carry `all_automated_checks_passed`. It must carry reasons `("mandatory_checks_passed", "optional_checks_advisory")` and embed the unresolved IDs. Consumers that require zero unresolved defects (such as auto-references) must assert `"all_automated_checks_passed" in decision.reason_codes`.
- **Proving Test:**
  `test_advisory_pass_emits_distinct_reason_codes_and_rejected_by_auto_ref`: Evaluate advisory pass; assert reason codes are `("mandatory_checks_passed", "optional_checks_advisory")`; pass decision to `auto_references.qualify_candidate()`; assert it is rejected.

---

#### ATK-AUTH-05: Model-Forged `mandatory: false` Flag in Verifier Reply
- **Class:** Authorization
- **Concrete Input / Sequence:**
  1. Frozen ledger specifies requirement $R_1$ with `mandatory: True`.
  2. Visual verifier (Qwen or Claude) returns JSON payload where check $R_1$ has `"mandatory": false` or `"optional": true` injected into the payload.
  3. Result gate looks up check metadata from the verifier payload rather than the frozen input ledger.
- **Wrong Result (Naive Implementation):**
  A model hallucination or adversarial prompt injection converts a mandatory requirement into an optional one, allowing a violated core requirement to pass under advisory policy.
- **Fail-Closed Invariant:**
  The `mandatory` and `applicable` status of every requirement and preservation goal MUST be read exclusively from the immutable frozen ledger in `ResultGateInput.requirements` and `ResultGateInput.preservations`. Any conflicting flags in `visual.payload` must be ignored or flagged as `schema_coverage_mismatch`.
- **Proving Test:**
  `test_result_gate_ignores_model_emitted_mandatory_flag`: Craft verifier payload claiming `mandatory=False` for a mandatory requirement; assert gate evaluates it as mandatory.

---

### 3. Architecture and Cloud

#### ATK-ARCH-01: Planner Chain Execution Sequence Inversion
- **Class:** Architecture and Cloud
- **Concrete Input / Sequence:**
  1. Profile specifies `requirement_planner.chain: [{member: local_vlm, attempts: 2}, {member: gemini, attempts: 1}]`.
  2. Naive service implementation reads `chain` as a set or dict, iterating arbitrarily, or executes Gemini first to "save local GPU load".
- **Wrong Result (Naive Implementation):**
  Every planning request immediately invokes cloud Gemini, spending billable cloud quota and violating the core Qwen-first architecture.
- **Fail-Closed Invariant:**
  Invariant P2: `requirement_planner.chain` is a strictly ordered sequence. Execution must proceed sequentially from index 0 to $N-1$. Member at index $i+1$ can only be invoked if member at index $i$ has exhausted its configured `attempts` without producing a trusted, complete ledger.
- **Proving Test:**
  `test_planner_chain_executes_strictly_in_configured_order`: Mock both providers; verify local provider is called twice before Gemini fallback is called once.

---

#### ATK-ARCH-02: Unsupported Primary Planner (Gemini at Position 1)
- **Class:** Architecture and Cloud
- **Concrete Input / Sequence:**
  1. Profile configures `requirement_planner.chain: [{member: gemini, attempts: 1}, {member: local_vlm, attempts: 2}]`.
  2. No primary Gemini planner provider adapter exists in the codebase (only fallback adapter exists).
- **Wrong Result (Naive Implementation):**
  Configuration loads successfully, but crashes at runtime with `AttributeError` or unhandled dispatch error when handling user requests.
- **Fail-Closed Invariant:**
  Config validator must enforce capability constraints on chain positions: `gemini` at position 1 must be rejected at load time with `ValueError("gemini_planner_primary_unsupported")`.
- **Proving Test:**
  `test_config_refuses_gemini_at_chain_position_1`: Attempt to validate config with `gemini` as first chain member; assert `ValueError("gemini_planner_primary_unsupported")`.

---

#### ATK-ARCH-03: Duplicate or Multiple Cloud Members in Chain
- **Class:** Architecture and Cloud
- **Concrete Input / Sequence:**
  - Case A: `chain: [{member: gemini}, {member: gemini}]` (duplicate).
  - Case B: `chain: [{member: local_vlm}, {member: gemini}, {member: claude}]` (two cloud fallbacks).
- **Wrong Result (Naive Implementation):**
  Multiple cloud providers invoked per request, exceeding protocol evidence bounds (`PLANNER_ATTEMPT_PROTOCOL_LIMIT = 4`) and multiplying paid API usage.
- **Fail-Closed Invariant:**
  The chain length must be in $1..2$. All members must be unique. At most ONE cloud member (`gemini`, `claude`, `claude_escalation`) is permitted in the chain. Violations must fail config validation.
- **Proving Test:**
  `test_config_refuses_duplicate_and_multiple_cloud_chain_members`: Validate configs with duplicate members and multiple cloud members; assert load refusal.

---

#### ATK-ARCH-04: Claude Escalation at Invalid Position
- **Class:** Architecture and Cloud
- **Concrete Input / Sequence:**
  1. Profile configures `chain: [{member: claude_escalation}, {member: local_vlm}]` or `chain: [{member: gemini}, {member: claude_escalation}]`.
- **Wrong Result (Naive Implementation):**
  Claude escalation executes without local VLM failure, violating Decision 236 ("escalation only when local VLM fails").
- **Fail-Closed Invariant:**
  `claude_escalation` is valid ONLY at position 2 (fallback slot) AND ONLY when position 1 is `local_vlm`.
- **Proving Test:**
  `test_config_refuses_claude_escalation_in_invalid_slot`: Assert validation fails if `claude_escalation` is at index 0 or preceded by `gemini`.

---

#### ATK-ARCH-05: Silent Mapping of Legacy Planner Switches
- **Class:** Architecture and Cloud
- **Concrete Input / Sequence:**
  1. User profile supplies legacy keys: `gemini_fallback: {enabled: true}` or `claude: {roles: {planner_fallback: {enabled: true}}}` while omitting `chain`.
  2. Naive loader synthesizes a `chain` silently to maintain backward compatibility.
- **Wrong Result (Naive Implementation):**
  Violates CLAUDE.md section 5 ("never silently fall back when a field is absent; no hidden defaults"). Discrepancies between legacy switches and explicit settings lead to uninspected deployment behavior.
- **Fail-Closed Invariant:**
  Legacy switches `gemini_fallback.enabled`, `claude.roles.planner_primary.enabled`, `claude.roles.planner_fallback.enabled`, and `claude.escalation.allows("planner")` are REFUSED BY NAME at load time if present.
- **Proving Test:**
  `test_config_refuses_legacy_planner_switches_by_name`: Supply legacy keys in YAML; assert explicit `ConfigurationError` naming the forbidden legacy switch.

---

#### ATK-ARCH-06: Chain Attempt Sum Exceeding Max Attempts
- **Class:** Architecture and Cloud
- **Concrete Input / Sequence:**
  1. Profile configures `chain: [{member: local_vlm, attempts: 2}, {member: gemini, attempts: 2}]` with `max_attempts: 3`.
- **Wrong Result (Naive Implementation):**
  Local VLM uses 2 attempts; Gemini starts but is cut off after 1 attempt due to `max_attempts: 3`, or `max_attempts` is ignored and 4 attempts execute.
- **Fail-Closed Invariant:**
  Config validator must enforce `sum(m.attempts for m in chain) <= max_attempts <= PLANNER_ATTEMPT_PROTOCOL_LIMIT (4)`.
- **Proving Test:**
  `test_config_validates_chain_attempts_sum_against_max_attempts`: Set member attempt sum > `max_attempts`; assert `ValueError`.

---

#### ATK-ARCH-07: Cloud Planner Invoked Without `allow_cloud`
- **Class:** Architecture and Cloud
- **Concrete Input / Sequence:**
  1. Profile has `policy.allow_cloud: false`.
  2. Profile configures `chain: [{member: local_vlm}, {member: gemini}]`.
- **Wrong Result (Naive Implementation):**
  Config loads; when local planner fails, service calls Google Gemini API despite `allow_cloud == False`, violating offline/data boundaries.
- **Fail-Closed Invariant:**
  Invariant P1: If `chain` contains any cloud member, `policy.allow_cloud` MUST be `True` at config validation time. Furthermore, runtime invocation `invocation.allow_cloud` must be checked before calling the provider.
- **Proving Test:**
  `test_config_refuses_cloud_chain_member_without_allow_cloud`: Set `allow_cloud: false` with cloud member in chain; assert validation failure.

---

### 4. Identity and Binding

#### ATK-BIND-01: Gemini Model ID Outside Approved or Reviewed Tables
- **Class:** Identity and Binding
- **Concrete Input / Sequence:**
  - Case A: Profile specifies `editor.gemini.model: "gemini-1.5-pro"` (not in `gemini.approved_models`).
  - Case B: Profile specifies `editor.gemini.model: "gemini-custom-hack"` in both profile approved list and editor model, but it is absent from code table `GEMINI_REVIEWED_MODELS`.
- **Wrong Result (Naive Implementation):**
  Unreviewed model ID passes to SDK, causing syntax/payload failure, unexpected output format, or billing surprises.
- **Fail-Closed Invariant:**
  Invariant M1: A model ID is valid if and only if it exists in BOTH the profile `gemini.approved_models` list AND the code constant `GEMINI_REVIEWED_MODELS`. Missing from either must raise `gemini_model_not_approved` or `gemini_model_unreviewed`.
- **Proving Test:**
  `test_gemini_model_id_must_be_both_approved_and_reviewed`: Parameterize over unapproved and unreviewed IDs; assert specific refusal errors.

---

#### ATK-BIND-02: Gemini Model Kind Mismatch
- **Class:** Identity and Binding
- **Concrete Input / Sequence:**
  1. Profile configures `editor.gemini.model: "gemini-3.1-flash-lite"` (which is reviewed as `kind: "text"`).
  2. Gemini editor adapter dispatches image editing requests to this text-only model.
- **Wrong Result (Naive Implementation):**
  Google API rejects call with 400 Bad Request or adapter fails to decode non-existent image output.
- **Fail-Closed Invariant:**
  Model role in adapter must match model `kind` in `GEMINI_REVIEWED_MODELS`:
  - `editor.gemini` requires `kind == "image"`.
  - `requirement_planner.gemini_fallback` requires `kind == "text"`.
  - `vlm_diagnostic` requires `kind == "text"`.
  Mismatch must raise `gemini_model_kind_mismatch`.
- **Proving Test:**
  `test_gemini_model_kind_mismatch_refused`: Assign text model to editor; assert `gemini_model_kind_mismatch`.

---

#### ATK-BIND-03: Unsupported Gemini Output Resolution
- **Class:** Identity and Binding
- **Concrete Input / Sequence:**
  1. Profile configures `editor.gemini.output_resolution: 512` or `2048`.
  2. Model is `gemini-3.1-flash-lite-image`, whose `supported_output_resolutions` is `{1024}`.
- **Wrong Result (Naive Implementation):**
  API generates distorted image or fails at dispatch.
- **Fail-Closed Invariant:**
  `output_resolution` must be an element of `GEMINI_REVIEWED_MODELS[model_id].supported_output_resolutions`.
- **Proving Test:**
  `test_gemini_editor_output_resolution_validated_against_model`: Test resolution 512 with Flash Lite Image; assert validation failure.

---

#### ATK-BIND-04: Changed Model Reusing Old Qualification Evidence
- **Class:** Identity and Binding
- **Concrete Input / Sequence:**
  1. Profile switches `editor.gemini.model` to a new approved model.
  2. Profile retains previous `capability_evidence_sha256` and path.
- **Wrong Result (Naive Implementation):**
  Service starts and claims qualification based on an evidence file generated by a different model.
- **Fail-Closed Invariant:**
  Invariant M2: Qualification and capability evidence must bind the exact `model_id` and `model_revision`. Mismatch between configured model and evidence metadata must fail startup with `model_evidence_mismatch`.
- **Proving Test:**
  `test_model_change_invalidates_stale_capability_evidence`: Modify model ID while leaving old evidence file; assert startup fails.

---

#### ATK-BIND-05: Warm Pool Schema Additions Breaking Config Digest Invariance
- **Class:** Identity and Binding
- **Concrete Input / Sequence:**
  1. New fields `warm_pool` block added to `LocalEditorSettings` and `SegmentationSettings`.
  2. Serialization tuple in `config.py:2643` is altered naively, changing the hash digest for profiles running at today's default values (`warm_pool: null`).
- **Wrong Result (Naive Implementation):**
  Existing qualified profiles at today's values produce different config digests, invalidating all pre-computed evidence and frozen qualification manifests across the repository.
- **Fail-Closed Invariant:**
  Profiles with `resource_residency: unload_when_idle`, `idle_grace_seconds: 0`, `allow_warm_pool: False`, and `warm_pool: null` MUST produce byte-identical digest hashes to today's code. Only when `warm_pool` is non-null does the digest incorporate warm-pool parameters.
- **Proving Test:**
  `test_config_digest_stability_at_default_warm_pool_settings`: Compute digest of default profile before and after schema change; assert identical hex string.

---

### 5. Negation and Quantity

#### ATK-QUANT-01: `max_placements_per_audit > 1` Without Pairwise Disjointness Proof (I1)
- **Class:** Negation and Quantity
- **Concrete Input / Sequence:**
  1. Profile configures `placement_planning.max_placements_per_audit: 2`.
  2. Input prompt requests adding "two dogs and an animal".
- **Wrong Result (Naive Implementation):**
  Closed grammar generates two placement groups. Because no lexicon proof exists that "dogs" and "animal" are not disjoint, verification evaluates each independently, double-counting overlapping boxes and issuing a false pass.
- **Fail-Closed Invariant:**
  Invariant I1: `max_placements_per_audit > 1` is **strictly refused at configuration load time** with:
  `ValueError("placement_planning.max_placements_per_audit > 1 is not implemented: the closed grammar has no pairwise distinctness proof (invariant I1); multi-kind ADD uses automatic_add planner vlm_reading")`. Wire bound is widened to 8, but validator prevents load.
- **Proving Test:**
  `test_max_placements_per_audit_above_1_refused_with_capability_error`: Set `max_placements_per_audit: 2`; assert specific capability `ValueError`.

---

#### ATK-QUANT-02: Runtime Ambiguity with Multiple Groups
- **Class:** Negation and Quantity
- **Concrete Input / Sequence:**
  1. An internal caller or corrupted ledger passes `len(by_target) == 2` to `observation_audit.py:3736`.
- **Wrong Result (Naive Implementation):**
  Planner proceeds with multi-group closed grammar placement.
- **Fail-Closed Invariant:**
  Runtime check `len(by_target) > MAX_AUTONOMOUS_PLACEMENT_GROUPS` (1) must remain active as defense in depth, returning `PlacementCode.TARGET_AMBIGUOUS`.
- **Proving Test:**
  `test_runtime_observation_audit_refuses_multiple_placement_groups`: Call `plan_placements` with 2 groups; assert `TARGET_AMBIGUOUS`.

---

#### ATK-QUANT-03: Zero and Boundary Values for Warm Pool Settings
- **Class:** Negation and Quantity
- **Concrete Input / Sequence:**
  - Case A: `resource_residency: warm_pool` with `idle_grace_seconds: 0`.
  - Case B: `resource_residency: warm_pool` with `idle_grace_seconds: -10` or `float('nan')` or `float('inf')`.
  - Case C: `ram_budget_bytes: 0` or `max_resident_workers: 0`.
- **Wrong Result (Naive Implementation):**
  Zero grace seconds causes immediate load/unload thrashing; NaN/Inf causes deadlocks or timer crashes; zero budgets cause divide-by-zero or immediate process death.
- **Fail-Closed Invariant:**
  When `warm_pool` is enabled, `idle_grace_seconds` must be strictly positive, finite float (`gt=0`). Budgets must be strictly positive integers (`ge=1`).
- **Proving Test:**
  `test_warm_pool_numeric_bounds`: Validate zero, negative, NaN, Inf values; assert validation failure for each.

---

#### ATK-QUANT-04: Inconsistent Warm Pool Triples
- **Class:** Negation and Quantity
- **Concrete Input / Sequence:**
  - Case A: `resource_residency: unload_when_idle`, but `allow_warm_pool: True`.
  - Case B: `resource_residency: warm_pool`, but `warm_pool: null`.
  - Case C: `resource_residency: unload_when_idle`, but `idle_grace_seconds: 600`.
- **Wrong Result (Naive Implementation):**
  Conflicting configuration keys allow warm pool behavior without approval, or trigger silent fallbacks.
- **Fail-Closed Invariant:**
  The configuration model validator must assert strict bi-conditional consistency:
  `(resource_residency == "warm_pool") == allow_warm_pool == (idle_grace_seconds > 0) == (warm_pool is not None)`.
- **Proving Test:**
  `test_warm_pool_keys_consistency`: Test all 7 inconsistent truth-value permutations; assert all 7 are rejected.

---

### 6. Protocol and Platform

#### ATK-PLAT-01: Windows vs Linux Process Exit and Resource Cleanup
- **Class:** Protocol and Platform
- **Concrete Input / Sequence:**
  1. Warm pool worker runs on Linux. Monitor calls unload. Implementation calls `process.terminate()` but fails to kill descendant threads or process groups.
  2. Warm pool worker runs on Windows. Monitor calls unload. Implementation tries `os.killpg(process.pid, signal.SIGKILL)` which fails with `AttributeError`.
- **Wrong Result (Naive Implementation):**
  On Linux: Zombie child processes remain bound to GPU VRAM. On Windows: Unload crashes with `AttributeError`, leaving Job Object open and lease held.
- **Fail-Closed Invariant:**
  Process lifecycle must use platform-neutral abstraction (`sam3_process.py:550-575`): Windows Job Objects (`_job.terminate()`) on Windows; process groups (`os.killpg(process.pid, signal.SIGKILL)`) on Linux.
- **Proving Test:**
  `test_platform_process_cleanup_semantics`: Mock `sys.platform` as `"win32"` and `"linux"`; verify correct OS cleanup APIs are executed.

#### ATK-PLAT-02: Platform Memory API Querying Failure
- **Class:** Protocol and Platform
- **Concrete Input / Sequence:**
  1. Worker startup queries memory:
     - On Linux: tries Windows `GetProcessMemoryInfo` ctypes call.
     - On Windows: tries reading `/proc/self/statm`.
- **Wrong Result (Naive Implementation):**
  Crash on worker startup, or unhandled exception swallowed returning 0 memory, bypassing budget enforcement.
- **Fail-Closed Invariant:**
  Memory inspection must branch cleanly: `GetProcessMemoryInfo` on Windows, `/proc/self/statm` on Linux. If OS query fails, worker must fail closed and refuse warm pool.
- **Proving Test:**
  `test_platform_memory_query_fail_closed`: Force memory query failure; assert worker unloads as cold and flags `warm_refused_budget`.

---

#### ATK-PLAT-03: Unknown or Absent Editor Backend Falling Back to SDXL
- **Class:** Protocol and Platform
- **Concrete Input / Sequence:**
  1. Profile configures `editor.local` with `backend: "unknown_custom_backend"` or leaves `backend` attribute missing on a candidate route.
  2. `correction_production.py:1414` executes `backend = getattr(selected, "backend", "sdxl_inpainting")`.
  3. `correction_production.py:1471` executes `elif backend not in {"flux2_klein_native_mask", "qwen_image_2_1"}:` and routes to SDXL.
- **Wrong Result (Naive Implementation):**
  An unknown or misconfigured editor route silently runs SDXL inpainting with completely incompatible model weights, producing misleading error messages.
- **Fail-Closed Invariant:**
  Invariant B1: Editor backend dispatch must resolve strictly via an explicit `EDITOR_BACKEND_ADAPTERS` registry. An absent or unknown backend MUST raise `CorrectionProductionError("editor_backend_adapter_missing")` immediately.
- **Proving Test:**
  `test_unknown_backend_refuses_without_sdxl_fallback`: Dispatch request with `backend="invalid_route"`; assert explicit refusal `editor_backend_adapter_missing`.

---

### 7. Failure Paths

#### ATK-FAIL-01: Worker Startup Timeout Teardown
- **Class:** Failure Paths
- **Concrete Input / Sequence:**
  1. Worker process starts but hangs in PyTorch initialization, exceeding `worker_startup_timeout_seconds`.
- **Wrong Result (Naive Implementation):**
  Process is abandoned as orphan; GPU lease remains locked; service waits indefinitely.
- **Fail-Closed Invariant:**
  Startup timeout must kill the process via Job Object / SIGKILL, release the GPU lease, mark the slot unhealthy, and fail closed.
- **Proving Test:**
  `test_worker_startup_timeout_kills_process_and_releases_lease`: Inject sleep in worker startup; assert startup timeout triggers process kill and lease release.

---

#### ATK-FAIL-02: Monitor Thread Unhandled Exception Teardown
- **Class:** Failure Paths
- **Concrete Input / Sequence:**
  1. Monitor thread raises unhandled `Exception` during idle scan.
- **Wrong Result (Naive Implementation):**
  Thread dies silently; slots never unload; GPU leases remain held forever.
- **Fail-Closed Invariant:**
  Monitor thread must catch all exceptions, log structured errors, mark service `_unhealthy = True`, and invoke emergency `_unload_all()` before exiting.
- **Proving Test:**
  `test_monitor_thread_failure_marks_service_unhealthy_and_unloads`: Inject exception into monitor loop; assert service enters unhealthy state and unloads all slots.

---

#### ATK-FAIL-03: Result Gate Missing Technical or Visual Report
- **Class:** Failure Paths
- **Concrete Input / Sequence:**
  1. `ResultGateInput` is constructed with `visual_report: None` or `technical_report: None`.
- **Wrong Result (Naive Implementation):**
  Gate checks `optional_check_policy == "advisory"` and passes because no checks failed.
- **Fail-Closed Invariant:**
  Missing reports must immediately return `NOT_COMPLETED` with `visual_report_missing` or `technical_report_missing`.
- **Proving Test:**
  `test_result_gate_missing_reports_fail_closed`: Call gate with `None` reports; assert `NOT_COMPLETED`.

---

#### ATK-FAIL-04: Cancellation During Warm Idle Sleep
- **Class:** Failure Paths
- **Concrete Input / Sequence:**
  1. Warm pool service is idle, waiting in sleep. Process receives SIGINT / shutdown.
- **Wrong Result (Naive Implementation):**
  Service exits without terminating resident child processes, leaving orphaned CUDA processes.
- **Fail-Closed Invariant:**
  SIGINT / `close()` must break the idle sleep immediately and synchronously reap all child processes.
- **Proving Test:**
  `test_sigint_breaks_idle_sleep_and_reaps_children`: Signal service during idle; assert immediate termination.

---

#### ATK-FAIL-05: Planner Provider Exception Yields Needs Review
- **Class:** Failure Paths
- **Concrete Input / Sequence:**
  1. All chain providers fail with network / runtime errors.
- **Wrong Result (Naive Implementation):**
  Service returns empty ledger with `COMPLETE` decision or unhandled crash.
- **Fail-Closed Invariant:**
  Exhaustion of chain must return `NEEDS_REVIEW` with structured fallback ledger and full attempt diagnostics.
- **Proving Test:**
  `test_planner_exhaustion_returns_needs_review_structured_ledger`: Fail all chain providers; assert `NEEDS_REVIEW`.

---

## The 5 Most Important Invariants

1. **Invariant 1 (Pass Authorization Integrity - O1/O2):**
   No automated pass (`PASSED_AUTOMATED_CHECKS`) may ever be granted if any mandatory requirement or preservation goal is unverifiable or violated, if any verifier disagreement or uncertainty exists, or if evidence provenance is untrusted. Advisory policy applies strictly and exclusively to `optional_check_unresolved` and must record distinct reason codes `("mandatory_checks_passed", "optional_checks_advisory")`.

2. **Invariant 2 (Resource Lifecycle & GPU Exclusivity - W1/W2/W3):**
   Warm pool workers must never hold a shared GPU host lease (`host_lease` and `warm_pool` are mutually exclusive). Warm residency is permitted only after 100% clean batch execution within memory budgets; any failure, timeout, cancellation, or budget overrun must trigger immediate cold process termination and lease release. Proof of VRAM release requires OS-level process exit.

3. **Invariant 3 (Closed-Grammar Single Placement Floor - I1):**
   `placement_planning.max_placements_per_audit` values > 1 must be strictly refused at configuration load time with an explicit capability error until a verified pairwise distinctness proof is implemented. Multi-kind additions must route exclusively through `vlm_reading`.

4. **Invariant 4 (Cloud Boundary & Model Identity Provenance - P1/M1/M2):**
   No cloud model (Gemini or Claude) may be invoked without explicit configuration approval (`policy.allow_cloud: true`), strict membership in both profile `approved_models` and source-reviewed identity tables, matching model `kind` and resolution, and an approved USD price row for Claude.

5. **Invariant 5 (Deterministic Backend & Pipeline Routing - B1):**
   Editor backend dispatch must resolve strictly through an immutable adapter registry. Missing or unknown backends must fail closed immediately (`editor_backend_adapter_missing`) and must never silently default or fall through to SDXL inpainting.

---

## Design Flaws Identified in Phase 1 Design

### FLAW-01: Memory Budget Checked Exclusively at Startup Handshake
- **Severity:** **P1** (High)
- **Design Location:** `notes/TASK_AND_DESIGN.md` Section 2, paragraph 4 (line 79).
- **Reasoning:**
  The design states: *"The child reports in its `ready` frame its RSS and `torch.cuda.memory_reserved()` plus `torch.cuda.mem_get_info()`. Over budget -> that worker is unloaded after its batch as if cold..."*
  Checking memory *only* at the initial `ready` handshake captures only static weight footprint. It is completely blind to memory fragmentation, activation growth, or tensor leaks that occur *during* batch inference. If a worker leaks 500 MB per batch, it will remain warm across multiple batches until the host GPU crashes with an unhandled CUDA Out of Memory error.
- **Remediation:**
  The child worker MUST measure and report its memory usage in *every* batch completion frame (`responses`). The parent service must evaluate the post-batch memory report against `ram_budget_bytes` and `vram_budget_bytes` before arming the warm idle timer. If post-batch memory exceeds budget, the worker must be torn down immediately cold.

---

### FLAW-02: Missing State Synchronization Between Idle Monitor and Batch Acquisition
- **Severity:** **P1** (High)
- **Design Location:** `notes/TASK_AND_DESIGN.md` Section 2, paragraph 2 (lines 77-78).
- **Reasoning:**
  The design states: *"A monitor thread owned by the service unloads expired slots through the existing `_release_adapter` (unload, then lease release)."*
  In `sam3_service.py`, `_release_adapter` acquires `_slot_cleanup_locks[slot]`. However, in `_process_batch`, when a slot is assigned from `_available_slots`, `_process_batch` does NOT hold `_slot_cleanup_locks[slot]` during the transition. If the monitor thread inspects an idle slot at the exact moment a new batch arrives, the monitor may begin terminating the child process and releasing the GPU lease while `_process_batch` is writing IPC frames to it, corrupting data or causing broken pipe crashes.
- **Remediation:**
  Slot state must be governed by an explicit finite state machine under `_lifecycle_lock`. A slot transitioning to `UNLOADING` must be atomically removed from `_available_slots`. The monitor thread must hold the lock while changing the state from `WARM_IDLE` to `UNLOADING`. If a batch acquires the slot first, the monitor's unload attempt must gracefully abort.

---

### FLAW-03: Under-Budgeting of Claude Escalation Repair Attempts in Chain
- **Severity:** **P2** (Medium)
- **Design Location:** `notes/TASK_AND_DESIGN.md` Section 4, Schema & Rules (lines 106, 109).
- **Reasoning:**
  The design states: `attempts: 1 # cloud: exactly 1 logical call per position` and `max_attempts: must be >= sum(attempts) of the chain`.
  However, Decision 296b and `requirement_planner.py:833-871` explicitly implement a strict repair attempt for Claude escalation (`PlannerAttemptKind.REPAIR`) when the first escalated reply is readable but untrusted. This repair is a second distinct call to Claude. If the chain specifies `attempts: 1` for `claude_escalation`, the planner's internal check `self._attempt_allowed(attempts)` will block the repair because `len(attempts) >= self._max_attempts`.
- **Remediation:**
  The schema and validator must clarify whether `attempts` represents logical provider phases or physical HTTP dispatches. For `claude_escalation`, if `escalation.repair_attempts >= 1`, the chain member must require `attempts: 2`, and `max_attempts` must be validated to at least $\text{local\_attempts} + 2$.

---

### FLAW-04: Advisory Policy Clears Reason When Optional Check is Explicitly VIOLATED
- **Severity:** **P2** (Medium)
- **Design Location:** `notes/TASK_AND_DESIGN.md` Section 3, paragraph 3 (line 89).
- **Reasoning:**
  The design states: *"Advisory removes only `optional_check_unresolved`."*
  In `result_gate.py:315-324`, `optional_unresolved` is triggered if a non-mandatory requirement is `UNVERIFIABLE` OR `VIOLATED`, or preservation is `UNVERIFIABLE` OR `FAILED`. By completely removing `optional_check_unresolved`, an explicit requirement violation (e.g. an added object explicitly contradicts an optional styling prompt) is converted into an automated pass (`PASSED_AUTOMATED_CHECKS`).
- **Remediation:**
  The advisory policy should distinguish `UNVERIFIABLE` from `VIOLATED`/`FAILED`. Optional checks that are `UNVERIFIABLE` may be advisory, but explicit `VIOLATED` or `FAILED` checks must still trigger `NEEDS_REVIEW` under reason `optional_requirement_violated`.

---

### FLAW-05: Missing Lease Contention Eviction Mechanism for Shared 8 GB Profile
- **Severity:** **P3** (Low / Architectural Limitation)
- **Design Location:** `notes/TASK_AND_DESIGN.md` Section 2, Validators (line 73).
- **Reasoning:**
  Refusing `warm_pool` when `gpu_sharing.mode == "host_lease"` is fail-closed, but permanently prevents the 8 GB single-GPU laptop from benefiting from warm models. If SAM 3 runs 5 edits in a row, it must reload from scratch 5 times.
- **Remediation:**
  Acceptable for Phase 1 as a conservative safety measure. For Phase 2, a contention-driven lease release mechanism should be designed: if peer service requests the lease, the warm holder should gracefully unload early.

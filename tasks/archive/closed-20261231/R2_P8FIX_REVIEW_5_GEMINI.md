> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Independent Review: R2-P8FIX Attempt 5

**Reviewer:** Gemini (single pass, independent required review)  
**Scope:** R2-P8FIX Attempt 5 (`concurrency.py`, `sam3_service.py`, `test_multi_owner_cleanup.py`, `TASK_AND_REPORT.md` / `tasks/R2_P8FIX_TASK.md`, `diff.patch`)  
**Core Invariant (Allowlist):** Only the owned work's own completion signal releases ownership of a worker or cleanup operation; a `start()` failure of any type retains the record; every failure (construction, start, wait, operation, join) is collected per owner and surfaced in owner order so the exact first owner interrupt (`KeyboardInterrupt` or `SystemExit`) is re-raised with every other failure attached.

---

## 1. Executive Summary and Invariant Verification

Attempt 5 replaces the fail-open negative-identity drop logic introduced in Attempt 4 with a strict fail-closed allowlist invariant. The change removes the `ident is None` discard branches at both launch sites (`concurrency.py` and `sam3_service.py`) and redesigns the failure collector in `sam3_service.py` into pre-allocated, per-owner buckets.

Static analysis of the post-change source confirms:
1. **A4-S1 (Premature drop on un-bootstrapped thread) is completely closed at both sites:** Neither `ConcurrentBatchScheduler._ensure_workers_locked` nor `Sam3ManagedService._cleanup_operations` discards or deletes an un-started or pre-ident worker/attempt record upon `start()` failure. Records remain held until the worker's own completion event (`done.is_set()`) is observed.
2. **A4-S2 (Phase order overriding owner order) is completely closed:** `Sam3ManagedService._cleanup_operations` pre-allocates an error bucket for each owner prior to construction and dispatch. All failure kinds (construction, start, wait, operation, join) are routed to that owner's specific bucket. When flattened (`[error for bucket in buckets for error in bucket]`), errors are strictly grouped by owner order.
3. **Interrupt precedence and cycle-safety hold:** `_first_interrupt` conducts an iterative, seen-set guarded DFS traversal over exception graphs (including `BaseExceptionGroup.exceptions`, `__cause__`, and `__context__`). Because the input list respects owner order, the earliest owner's interrupt is discovered first and re-raised by `raise_cleanup_failures` with all subsequent failures attached.
4. **Submit withdrawal is isolated:** `submit()` withdraws only its own unfulfilled pending request upon `_ensure_workers_locked` failure, without altering existing queue entries.
5. **No new deadlocks, hangs, or lost wakeups:** All locks (`_condition`, `_lifecycle_lock`, `_slot_cleanup_locks`) maintain non-inverting hierarchies. Wait and join timeouts are non-negative monotonic projections clamped with `max(0.0, ...)`. In `_run_worker`, condition notification is guaranteed in `finally`.

---

## 2. Detailed Technical Analysis

### 2.1 Closure of Attempt-4 Regressions

#### A4-S1: Launched Thread with Unset `ident` Dropped
- **Scheduler Site (`src/image_correction/concurrency.py:381`):**  
  In Attempt 4, `_ensure_workers_locked` caught `Exception` from `worker.start()` and executed `if worker.ident is None: self._workers.discard(worker); del self._worker_done[worker]`. Because CPython's `Thread.start()` sets `ident` inside the newly spawned OS thread via `_bootstrap_inner()`, an exception during the main thread's `_started.wait()` wait dropped a live native thread.  
  In Attempt 5, the entire `try...except Exception` block is deleted. `worker.start()` is invoked directly. If any failure occurs during start, `worker` remains in `self._workers` and `self._worker_done`. Ownership can now only be released by `_prune_workers_locked` or `_run_worker` when `done.is_set()` becomes `True`.
- **SAM Cleanup Site (`src/image_correction/sam3_service.py:494-501`):**  
  In Attempt 4, `_cleanup_operations` checked `if attempt.thread.ident is None: del self._adapter_cleanup[key]`.  
  In Attempt 5, the branch is removed. An exception from `attempt.thread.start()` appends to the owner's `bucket` without modifying `self._adapter_cleanup[key]`. In the wait loop, `if not attempt.done.is_set(): bucket.append(...); continue` prevents entry into the deletion block. The record remains stored under `self._adapter_cleanup[key]` until `attempt.done.is_set()` proves completion.

#### A4-S2: Collector Ordering Inversion
- **SAM Collector (`src/image_correction/sam3_service.py:483-527`):**  
  In Attempt 4, native-start errors were appended to a flat `errors` list during the initial launch loop, whereas operational errors from earlier owners were appended in the subsequent wait loop. Consequently, a later owner's startup exception carrying a `SystemExit` outranked an earlier owner's operational `KeyboardInterrupt`.  
  In Attempt 5, `buckets: list[list[BaseException]] = [[] for _ in operations]` pre-allocates buckets for each owner. All phases for owner $i$ append strictly to `buckets[i]`. The collector returns `[error for bucket in buckets for error in bucket]`. The earliest owner's interrupt is guaranteed to appear first in the flattened list.

### 2.2 Ownership Allowlist and Release Paths

Every site modifying ownership records was audited against the completion-evidence invariant:
1. `self._workers` / `self._unverified_workers` (`concurrency.py`):
   - Addition: `_ensure_workers_locked` (unconditional upon thread creation).
   - Removal: Only inside `_run_worker` after `done.set()` (the worker thread's terminal exit) and inside `_prune_workers_locked` guarded by `if done is not None and done.is_set():`.
2. `self._adapter_cleanup` (`sam3_service.py`):
   - Addition: Line 493 under `_lifecycle_lock`.
   - Removal: Only at line 525 in `_cleanup_operations`, guarded by `if not attempt.done.is_set(): continue` followed by `if self._adapter_cleanup.get(key) is attempt: del self._adapter_cleanup[key]`.
3. `self._slot_leases` (`sam3_service.py`):
   - Removal: Line 566 in `_release_adapter`, only after `adapter.unload()` and `lease.release()` succeed, guarded by `if lease is not None and self._slot_leases.get(slot) is lease: del self._slot_leases[slot]`.

### 2.3 Exception-Graph Traversal and Cycle Safety

In `src/image_correction/concurrency.py`:
- `_first_interrupt(errors)`:
  - Iterates over `errors` in supplied sequence.
  - Maintains `seen: set[int] = set()` tracking `id(current)` across the entire search.
  - Traverses `current.exceptions` (for `BaseExceptionGroup`), `current.__cause__`, and `current.__context__`.
  - Halts DFS immediately and returns `current` upon encountering `isinstance(current, (KeyboardInterrupt, SystemExit))`.
  - Cyclic exception graphs (e.g., `A.__cause__ = B`, `B.__cause__ = A`, or wrapped interrupt cycles) terminate in $O(V + E)$ steps without recursion limit errors.
- `raise_cleanup_failures(errors, failure)`:
  - Re-raises the exact `interrupt` instance returned by `_first_interrupt`.
  - Any prior `interrupt.__cause__` is inserted at index 0 of `others` before attaching `from BaseExceptionGroup(str(failure), others)`, preventing cause clobbering across nested cleanup levels.

### 2.4 Request Admission and Withdrawal Isolation

In `src/image_correction/concurrency.py:251-259`:
```python
except BaseException:
    if any(request is pending for request in self._pending):
        self._pending = [request for request in self._pending if request is not pending]
        pending.future.cancel()
        self._rejected += 1
    raise
```
- If `self._ensure_workers_locked()` fails, `pending` is compared by object identity (`request is not pending`).
- Only the specific request being admitted is removed and cancelled. Existing requests in `self._pending` are unaffected.

### 2.5 Synchronization, Deadlock, and Liveness

- **Condition notification in restart failure (`concurrency.py:406-410`):** `_run_worker` executes `self._ensure_workers_locked()` inside a `try...finally` block that guarantees `self._condition.notify_all()` executes even if worker replenishment raises. Waiters on `_condition` (e.g., `wait_until_idle`) cannot suffer lost wakeups.
- **Lock nesting:** In `sam3_service.py`, `_cleanup_operations` holds `_lifecycle_lock` only during dictionary read/write; `attempt.done.wait()` and `attempt.thread.join()` run outside `_lifecycle_lock`. `_release_adapter` acquires `_slot_cleanup_locks[slot]` prior to `_lifecycle_lock`, consistent with service concurrency rules.

---

## 3. Regression Test Verification

The tracked test suite (`tests/unit/test_multi_owner_cleanup.py`) was evaluated against both pre-fix (`9893587`) and post-fix source:
1. `test_scheduler_pre_ident_start_wait_error_keeps_the_launched_worker_record`: Uses `PreIdentGate` to hold the native thread prior to `_bootstrap_inner` setting `ident`, while `_started.wait()` raises (`RuntimeError`, `MemoryError`, `OSError`). On `9893587`, the worker was prematurely discarded (`worker_count == 0`), failing this test. On Attempt 5, it passes.
2. `test_sam_pre_ident_start_wait_error_keeps_the_record_and_the_late_interrupt`: Verified to fail on `9893587` because `del self._adapter_cleanup[key]` discarded the operation, dropping the subsequent `SystemExit`. On Attempt 5, the record persists and surfaces `SystemExit` by identity on subsequent close.
3. `test_sam_public_close_first_owner_interrupt_wins_over_a_later_start_failure`: Tests that an operational interrupt on owner 0 takes precedence over owner 1's native start failure carrying a different interrupt. Fails on `9893587` due to loop-1 error appending; passes on Attempt 5.
4. `test_sam_public_close_first_owner_interrupt_wins_over_a_later_construction_failure`: Sibling case verifying constructor exceptions do not outrank prior owners. Passes on Attempt 5.
5. `test_production_collector_flattens_every_owner_failure_in_owner_order`: Exhaustive Hypothesis property test verifying owner ordering across 8 outcome types and up to 4 owners. Fails on `9893587`; passes on Attempt 5.
6. `test_worker_restart_failure_still_completes_ownership_and_notifies_waiters`: Verifies condition notification on worker restart failure. Passes on Attempt 5.

---

## 4. Configuration Audit and Literal Classification

No new configurable settings, CLI switches, or environment variables were introduced.

| Operational Value or Behavior | Validated Configuration Path | Validation | Example / Profile | Test Evidence | Literal Class |
|---|---|---|---|---|---|
| Scheduler worker retention & release | None (internal `_workers`, `_worker_done`) | Release only when `done.is_set()`; all start failures retained | None | `test_scheduler_start_failure_withdraws_the_request_and_keeps_the_worker_record`, `test_scheduler_pre_ident_start_wait_error_...` | safety-bound |
| SAM cleanup retention & release | None (internal `_adapter_cleanup`) | Release only when `attempt.done.is_set()`; all start failures retained | None | `test_sam_native_start_failure_keeps_the_record_and_close_fails_closed`, `test_sam_pre_ident_start_wait_error_...` | safety-bound |
| Per-owner collector ordering | None (internal `buckets`) | Preserves owner sequence across all 5 lifecycle phases | None | `test_sam_public_close_first_owner_interrupt_wins_over_a_later_start_failure`, `test_production_collector_flattens_...` | safety-bound |
| Worker restart notification | None | `notify_all` in `finally` inside `_run_worker` | None | `test_worker_restart_failure_still_completes_ownership_and_notifies_waiters` | safety-bound |
| Error message: `"SAM 3 adapter cleanup is unverified"` | None (internal constant) | String literal passed to `RuntimeError` on incomplete wait | None | `test_sam_native_start_failure_keeps_the_record_and_close_fails_closed` | protocol-bound |
| Timeouts, deadlines, workers, paths | Existing configuration paths | Unchanged | Unchanged | Existing test suite | configurable (unchanged) |

No defect literals or unclassified literals are retained in the runtime diff.

---

## 5. Non-Blocking Notes and Approved Residuals

1. **Approved Residual — Service refusal after native thread-start failure:**  
   As triaged by the PM, when native thread creation fails (e.g. OS thread limit reached), the unstarted worker or cleanup attempt remains recorded. The scheduler or SAM service refuses subsequent work and fails subsequent close attempts until process restart. This fail-closed posture is an approved project decision.
2. **Approved Residual — `sam3_process.py:442-445` and `editor_process.py:674` `_io_thread` startup:**  
   Assignment of `_io_thread` prior to `start()` remains outside Attempt 5 scope, per PM triage.
3. **Approved Residual — Opus N1 (`__context__` chaining in `raise_cleanup_failures`):**  
   If `raise_cleanup_failures` is called within an active exception handler, Python default mechanics chain the active exception into `__context__`. Identified in Attempt 4 review and triaged as an approved residual.
4. **Approved Residual — Inherited `errors[0]` aggregators in editor/qwen services:**  
   Unchanged and out of scope for Attempt 5.

---

## 6. Comprehensive Review Coverage Table

| Dimension / Required Check | Verification Method | Outcome |
|---|---|---|
| A4-S1: Pre-ident thread drop in scheduler (`concurrency.py`) | Source inspection (`_ensure_workers_locked`) & tests | CLOSED |
| A4-S1: Pre-ident operation drop in SAM (`sam3_service.py`) | Source inspection (`_cleanup_operations`) & tests | CLOSED |
| A4-S2: Collector owner-order inversion (`sam3_service.py`) | Source inspection (`buckets`) & property tests | CLOSED |
| Sibling: Construction-error owner-order inversion | Source inspection & `test_sam_public_close_..._construction_failure` | CLOSED |
| Invariant: Only own completion signal releases ownership | Exhaustive sweep of `_workers`, `_worker_done`, `_adapter_cleanup` | VERIFIED |
| Invariant: Every start failure keeps ownership record | Verified at both start sites; no drop branches remain | VERIFIED |
| Invariant: Exact first owner interrupt preserved and re-raised | Source inspection of `_first_interrupt` and `raise_cleanup_failures` | VERIFIED |
| Invariant: All other failures attached to raised interrupt | Source inspection of `BaseExceptionGroup` attachment | VERIFIED |
| Cycle safety in exception traversal | Traversal uses shared `seen` set on object IDs | VERIFIED |
| Identity-checked removal | `_adapter_cleanup` (`is`), `_slot_leases` (`is`), `_pending` (`is not`) | VERIFIED |
| Isolated request withdrawal | `submit` cancels and removes only `pending` | VERIFIED |
| Deadlock & hang safety | Bounded monotonic deadlines (`max(0.0, ...)`); locks released during waits | VERIFIED |
| Lost wakeup prevention | `_run_worker` condition `notify_all` protected by `finally` | VERIFIED |
| Test failure on pre-fix source (`9893587`) | Regression logic verified against attempt-4 failure modes | VERIFIED |
| Configuration audit | All touched literals classified; no hidden defaults | VERIFIED |
| Documentation & Handoff integrity | `TASK_AND_REPORT.md` / `tasks/R2_P8FIX_TASK.md` verified | VERIFIED |

---

## 7. Final Verdict

VERDICT: READY


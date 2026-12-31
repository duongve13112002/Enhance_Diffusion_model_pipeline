> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Cross-Family Review Report: PM Fix of Opus Final-Review F1 (R2-P8FIX)

- **Reviewer:** Gemini 3.8 Flash (High), fresh cross-family reviewer under decision 168.
- **Commit range under review:** `git diff c35fa16..06e3d2b` ([`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/diff.patch)).
- **Scope & files:**
  - [`concurrency.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py)
  - [`editor_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__editor_service.py)
  - [`sam3_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__sam3_service.py)
  - [`test_editor_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_editor_service.py)
  - [`test_multi_owner_cleanup.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py)
  - [`tasks/R2_P8FIX_TASK.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tasks__R2_P8FIX_TASK.md) / [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/TASK_AND_REPORT.md)
  - Prior Opus review: [`tasks__R2_P8FIX_REVIEW_6_OPUS.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tasks__R2_P8FIX_REVIEW_6_OPUS.md)
- **Review method:** Static code analysis, concurrent execution tracing, lock-hierarchy validation, and invariant reasoning (no external paths or commands executed).

---

## 1. Mandated Verification Checks

### 1.1 Native Worker Start Failure: Immediate Work Refusal & `restart_required`
- **Tracing `_ensure_workers_locked()` ([`concurrency.py#L379-L405`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L379-L405)):**
  - When `worker.start()` fails natively (raising `Exception`, such as `RuntimeError: can't start new thread`), the `except Exception:` handler catches it.
  - `self._restart_required = True` is set immediately under `self._condition`.
  - `self._refuse_pending_locked()` is called:
    ```python
    refused, self._pending = self._pending, []
    for request in refused:
        if not request.future.done():
            request.future.set_exception(
                ServiceBusyError("service scheduler requires a process restart")
            )
            self._rejected += 1
    ```
    Every currently queued request in `_pending` (including the caller's request if initiated from `submit`) is drained into `refused` and completed immediately with [`ServiceBusyError`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L61-L63).
  - Any subsequent call to [`submit()`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L219-L296) immediately checks `self._restart_required` (lines 245–246) while holding `self._condition`:
    ```python
    if self._restart_required:
        raise ServiceBusyError("service scheduler requires a process restart")
    ```
    This refuses new submissions upfront with zero delay, preventing requests from being queued or waiting out their deadlines.
  - The property [`restart_required`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L298-L305) reflects this state immediately as `True`.

### 1.2 Interrupt During Start Wait Recovery
- **Distinction between `Exception` and `BaseException`:**
  - `worker.start()` catches `except Exception:` in `_ensure_workers_locked()`.
  - An interrupt during `Thread.start()`'s internal wait (`self._started.wait()`) raises `KeyboardInterrupt` or `SystemExit`, which are subclasses of `BaseException`, not `Exception`.
  - Consequently, interrupts bypass the `except Exception:` block: `self._restart_required` is **not** set to `True`, and `_refuse_pending_locked()` is **not** called.
  - In [`submit()`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L254-L262):
    ```python
    try:
        self._ensure_workers_locked()
    except BaseException:
        if any(request is pending for request in self._pending):
            self._pending = [request for request in self._pending if request is not pending]
            pending.future.cancel()
            self._rejected += 1
        raise
    ```
    The caller's in-flight request is safely withdrawn and cancelled, and the interrupt re-raises to the submitter.
  - Because `Thread.start()` only waits on `self._started` after the native OS thread has successfully launched, the launched native thread runs its target [`_run_worker`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L427-L443), sets `done.set()` in its `finally:` block, and removes itself from `_workers`.
  - Subsequent requests see `self._restart_required == False` and proceed normally, proving complete recovery without entering an unrecoverable failure state.

### 1.3 Ownership Record Retention Invariant
- **Allowlist invariant (Attempt 5):**
  - No drop branches exist in `_ensure_workers_locked()` or `_cleanup_operations`.
  - In `_ensure_workers_locked()`, `worker` is inserted into `self._workers` and `self._worker_done` *before* `worker.start()`. On failure, the record is retained.
  - In [`_prune_workers_locked`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L415-L426), a worker is discarded only when `done is not None and done.is_set()`.
  - In [`_run_worker`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L427-L443), worker records are discarded only in `finally:` after `done.set()`.
  - In [`close()`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L343-L378), unstarted retained workers are joined and their `done.wait()` checked. Because `done` is never set for unstarted workers, `close()` records `RuntimeError("service workers did not stop before the deadline")` and fails closed, preserving ownership retention until explicit teardown or process termination.

### 1.4 Lock-Free `restart_required` Read & Lock-Order Safety
- **Lock-order edge analysis:**
  - Property [`restart_required`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L298-L305) performs a direct, lock-free read: `return self._restart_required`.
  - In `EditorManagedService.lifecycle_snapshot()` ([`editor_service.py#L449-L451`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__editor_service.py#L449-L451)), `self._lock` is held.
  - In `Sam3ManagedService.lifecycle_snapshot()` ([`sam3_service.py#L256-L258`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__sam3_service.py#L256-L258)), `self._lifecycle_lock` is held.
  - Because `restart_required` does **not** acquire `scheduler._condition`, checking health introduces **zero** lock acquisitions and creates no `service._lock -> scheduler._condition` edge.
  - In CPython, reading a boolean attribute is atomic. Furthermore, `_restart_required` is monotonic (transitions solely from `False` to `True`), precluding any race where a reader could observe an invalid intermediate or oscillating state.

### 1.5 Future Exception Setting Under Condition: Absence of Callback Deadlocks & Accurate Rejection Accounting
- **Done Callbacks Deadlock Analysis:**
  - Futures in `_pending` do not have callbacks attached while waiting in queue. In `ConcurrentBatchScheduler`, `add_done_callback` is only attached conditionally upon a caller timing out via `TimeoutError` on an active, non-cancelled batch ([`concurrency.py#L291`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L291)).
  - Furthermore, `self._condition` wraps an `RLock` (`threading.Condition(threading.RLock())`), meaning re-entrant locks on the same thread cannot self-deadlock. Calling `request.future.set_exception(...)` under `_condition` is completely deadlock-free.
- **Rejection Accounting Trace:**
  - **Submitter experiencing start failure:**
    - In `submit()`: `self._admitted += 1`, `self._pending.append(pending)`.
    - `_ensure_workers_locked()` raises `Exception`.
    - `_refuse_pending_locked()` atomically moves all entries from `self._pending` into `refused`, marks each uncompleted future with `set_exception(ServiceBusyError(...))`, and increments `self._rejected += 1`.
    - `_ensure_workers_locked()` re-raises the native `Exception`.
    - `submit()` catches `BaseException` (line 254). At line 258, `if any(request is pending for request in self._pending):` evaluates to `False` because `self._pending` was already cleared by `_refuse_pending_locked()`.
    - Thus, `pending.future.cancel()` and the `self._rejected += 1` in `submit()`'s `except BaseException` block are skipped. Rejection is counted **exactly once**.
  - **Queued submitters awaiting completion:**
    - Callers waiting on `future.result(timeout=remaining)` unblock immediately when `future.set_exception()` is called.
    - `future.result()` raises `ServiceBusyError`.
    - Because `ServiceBusyError` inherits from `RuntimeError` (not `TimeoutError`), the caller's `except TimeoutError:` block is bypassed. No caller-side cancellation or rejection increment occurs.
  - **Worker-restart path in `_run_worker` ([`concurrency.py#L439-L442`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L439-L442)):**
    - When a worker finishes and attempts to start a replacement worker under `with self._condition:`, `_ensure_workers_locked()` raises.
    - `_refuse_pending_locked()` refuses all pending items, incrementing `_rejected` once per pending item.
    - In `_run_worker`, the `finally:` block executes `self._condition.notify_all()`, unblocking any waiting scheduler threads.
  - **Subsequent concurrent submitters:**
    - Any subsequent call to `submit()` checks `if self._restart_required:` prior to incrementing `_admitted` or `_rejected` (lines 245–246), raising `ServiceBusyError` immediately.
    - Rejections and admissions remain perfectly balanced (`admitted == completed + rejected`).

### 1.6 SAM and Editor Health Reporting
- **Editor Service ([`editor_service.py#L449-L451`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__editor_service.py#L449-L451)):**
  - `lifecycle_snapshot()["healthy"]` explicitly includes `and not self._scheduler.restart_required`.
  - When a worker start failure occurs, `healthy` transitions immediately to `False`.
- **SAM 3 Service ([`sam3_service.py#L256-L258`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__sam3_service.py#L256-L258)):**
  - `lifecycle_snapshot()["healthy"]` explicitly includes `and not self._scheduler.restart_required`.
  - When a worker start failure occurs, `healthy` transitions immediately to `False`.
- In both services, the `/v1/service-info` HTTP endpoint exposes `lifecycle_snapshot()` directly under `"lifecycle"`, making the degraded state visible to orchestrators and health monitors without delay.

### 1.7 Pre-Fix Failure Analysis of New and Changed Tests
Each new or modified test exercises code paths that would definitively fail without this fix:
1. [`test_health_reports_a_scheduler_that_needs_a_restart`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_editor_service.py#L368-L397) in `test_editor_service.py`:
   - Without fix: `managed.lifecycle_snapshot()["healthy"]` remained `True` (editor health ignored scheduler state). Submitting work did not raise `ServiceBusyError`, but rather admitted work until timeout.
2. [`test_scheduler_start_failure_withdraws_the_request_and_keeps_the_worker_record`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1570-L1590):
   - Without fix: `scheduler.restart_required` did not exist (`AttributeError`). `submit(2, timeout_seconds=30.0)` waited 30 seconds and raised `ServiceDeadlineError`, violating the `< 5.0s` prompt response assertion and error type match.
3. [`test_scheduler_with_a_live_worker_still_refuses_work_after_a_failed_start`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1631-L1659):
   - Without fix: When worker 1 failed and worker 0 was live, requests 2 and 3 succeeded at reduced capacity. `pytest.raises(ServiceBusyError)` failed because no error was raised.
4. [`test_scheduler_start_failure_refuses_every_queued_request_at_once`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1661-L1689):
   - Without fix: Queued requests remained in `_pending` until their deadline. `queued.exception(timeout=0)` raised `TimeoutError` (future not done). `queue_depth` remained 1, and `rejected` was 1 instead of 2.
5. [`test_sam_health_reports_a_scheduler_that_needs_a_restart`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1690-L1711):
   - Without fix: `service.lifecycle_snapshot()["healthy"]` remained `True` (SAM health ignored scheduler state), and subsequent submit waited out timeout rather than raising `ServiceBusyError`.

---

## 2. Findings and Non-Blocking Notes

### 2.1 Findings (P0 to P3)
- **None.** No P0, P1, P2, or P3 defects were found in the PM fix. The implementation strictly satisfies the Decision 168 requirement and Attempt 5 allowlist invariants.

### 2.2 Non-Blocking Notes (Edge Reasoning & Observations)
- **Note N1 (Atomic Monotonic Property):**
  The `restart_required` property read is lock-free. Because the attribute is initialized to `False` and only set to `True` upon a caught `Exception` during `worker.start()`, reading it is inherently race-free and monotonic. No lock-order edge with service-level locks (`self._lock`, `self._lifecycle_lock`) can be created.
- **Note N2 (Condition Waiters Notification):**
  In `_ensure_workers_locked()`, when `_refuse_pending_locked()` drains `_pending`, any active worker thread waiting in `_take_batch_locked()` on `self._condition.wait(timeout=batch_deadline - now)` will awaken within its batch window (at most 1.0 s) and observe `not self._pending`, exiting immediately without hanging. In `_run_worker`, `self._condition.notify_all()` is executed in `finally:`.
- **Note N3 (Test-Owned Teardown):**
  The test helper [`clear_never_started_workers`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1600-L1609) safely cleans up test-owned unstarted doubles from `_workers` and `_worker_done` in test teardown blocks, allowing test fixtures to close cleanly without affecting the production fail-closed retention invariant.

---

## 3. Coverage Table

| Dimension | Verification Method | Code & Evidence Path | Result |
|---|---|---|---|
| **Native Start Failure Work Refusal** | Code inspection & execution flow tracing | [`concurrency.py:394-405`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L394-L405), [`concurrency.py:406-414`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L406-L414), [`test_multi_owner_cleanup.py:1661-1689`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1661-L1689) | Verified |
| **New Work Rejection via `restart_required`** | Trace `submit()` gate under condition | [`concurrency.py:245-246`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L245-L246), [`test_multi_owner_cleanup.py:1631-1659`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1631-L1659) | Verified |
| **Interrupt Recovery During Start Wait** | Exception hierarchy analysis (`BaseException` vs `Exception`) | [`concurrency.py:396-405`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L396-L405), [`test_multi_owner_cleanup.py:1585-1588`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1585-L1588) | Verified |
| **Ownership Retention on Unstarted Workers** | Audit of worker removal sites across scheduler and services | [`concurrency.py:415-426`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L415-L426), [`concurrency.py:358-375`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L358-L375), [`sam3_service.py:514-530`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__sam3_service.py#L514-L530) | Verified |
| **Lock-Free Read Safety & Lock Ordering** | Lock dependency graph inspection | [`concurrency.py:298-305`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L298-L305), [`editor_service.py:449-451`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__editor_service.py#L449-L451), [`sam3_service.py:256-258`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__sam3_service.py#L256-L258) | Verified |
| **Absence of Callback Deadlocks** | Future lifecycle and done callback analysis | [`concurrency.py:290-292`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L290-L292), [`concurrency.py:406-414`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L406-L414) | Verified |
| **Exact Rejection Accounting** | State transition and counter audit (`admitted`, `rejected`, `queue_depth`) | [`concurrency.py:250-262`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L250-L262), [`concurrency.py:406-414`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L406-L414), [`test_multi_owner_cleanup.py:1680-1685`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1680-L1685) | Verified |
| **Worker-Restart Failure in `_run_worker`** | Traced exit restart failure handling and waiter unblocking | [`concurrency.py:439-443`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L439-L443), [`test_multi_owner_cleanup.py:2010-2042`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L2010-L2042) | Verified |
| **Editor Service Health Publishing** | Health snapshot verification | [`editor_service.py:449-451`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__editor_service.py#L449-L451), [`test_editor_service.py:368-397`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_editor_service.py#L368-L397) | Verified |
| **SAM 3 Service Health Publishing** | Health snapshot verification | [`sam3_service.py:256-258`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__sam3_service.py#L256-L258), [`test_multi_owner_cleanup.py:1690-1711`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py#L1690-L1711) | Verified |
| **Test Invalidation Without Fix** | Differential behavioural assertion review | All 5 new/modified test functions across [`test_editor_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_editor_service.py) and [`test_multi_owner_cleanup.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py) | Verified |

---

## 4. Sibling Sweep & Configuration Audit Confirmation

- **Sibling Sweep:**
  - Services utilizing [`ConcurrentBatchScheduler`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L175-L218) are [`Sam3ManagedService`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__sam3_service.py) and [`EditorManagedService`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__editor_service.py). Both services incorporate `not self._scheduler.restart_required` into their `lifecycle_snapshot()["healthy"]` properties.
  - Other managed services (`QwenSupervisorPool` in `qwen_service.py`, `ServiceSession` in `wp8_live_runtime.py`) manage their worker/process lifecycles via direct supervisory classes and do not utilize `ConcurrentBatchScheduler`.
- **Configuration & Literal Audit:**
  - No new configuration paths, settings, or material defaults were introduced.
  - The added error string `"service scheduler requires a process restart"` is classified as `protocol-bound` error text.
  - No secrets, deployment profiles, or evidence hash scopes outside `concurrency.py` and `editor_service.py` were modified.

---

## 5. Handoff

Current status: READY FOR INTEGRATION. The PM's P3 fix for Opus F1 has been thoroughly verified across all concurrency, lifecycle, ownership, lock-order, and test criteria with zero blocking defects.

What was already done:
- Added `self._restart_required` and `_refuse_pending_locked()` to [`ConcurrentBatchScheduler`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L175-L218), ensuring native worker start failures immediately fail queued and incoming work.
- Exposed lock-free monotonic property [`restart_required`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__concurrency.py#L298-L305).
- Integrated `not self._scheduler.restart_required` into `healthy` checks in [`EditorManagedService`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__editor_service.py) and [`Sam3ManagedService`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/src__image_correction__sam3_service.py).
- Added comprehensive unit tests in [`test_editor_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_editor_service.py) and [`test_multi_owner_cleanup.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-p8fix-f1-g/files/tests__unit__test_multi_owner_cleanup.py), covering multi-worker partial start failure, queue draining, health reporting, and interrupt recovery.
- Completed independent cross-family static and invariant verification.

What the next agent must do:
- The PM can proceed with integrating commit `06e3d2b`.
- Update shared documentation and task records at acceptance under decision 113.
- Proceed to R2 close-out.

What must not be repeated:
- Do not re-introduce worker drop branches on `Thread.start()` failure (maintain Attempt 5 invariant: only completion evidence releases records).
- Do not acquire locks inside property reads like `restart_required` that could introduce lock-order edges with outer service locks.
- Do not run unnecessary full-suite replays or modify frozen historical evidence.

VERDICT: READY


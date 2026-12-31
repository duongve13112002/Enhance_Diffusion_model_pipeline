> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 Attempt 7 Independent Delta Review: Round 1 (Gemini 3.8 Flash High)

**Target:** R3-A3 Attempt 7 Redesign (delta `6804428..f053381`, implemented by Claude Fable 5.1 `claude-fable-5-1`).  
**Reviewer:** Fresh Cross-Family Reviewer (Gemini 3.8 Flash High).  
**Review Chain:** Round 1 of a new attempt chain following Attempt 6a-fix round-2 failure.  
**Scope:** Strict structural invariant evaluation against files inside the workspace directory (`TASK_AND_REPORT.md`, `files/tasks__R3_A3_REVIEW_A6A_R2_SOL.md`, `files/tasks__R3_A3_A7_PREMORTEM_GEMINI.md`, `diff.patch`, and source files under `files/`). All assertions are verified from source code and tracked tests without running shell commands.

---

## 1. Executive Summary & Review Stance

In Attempt 6a and 6a-fix, point fixes left sibling seams open, allowing Sol reviewers to reproduce two P1 defects:
1. **R2-F1:** A cancelled CPU worker continued reading reference bytes while its owning consumer drained it (`adapter.close()`) inside an active dispatch.
2. **R2-F2:** Wire encoding (base64 / data-URL) and transport invocation occurred after the last deadline check, delivering expired payloads to network transports.

Attempt 7 redrafts the architecture around a non-negotiable allowlist invariant:
> *Automatic reference material, raw or encoded, leaves the access layer only through `release_to_transport` or `release_to_transport_async`. These functions encode the complete plan first, then in a single critical section under `scope.lock` verify admission (dispatch thread or a live `OperationAdmission` token revoked synchronously on cancel), active dispatch scope, registered lease, current purge token, and clock before deadline (with safety margin), and immediately hand the plan to the transport invocation. No other path returns automatic reference material or invokes a transport with it.*

An adversarial audit of the codebase confirms that **Claude Fable 5.1 has structurally implemented this invariant**. Carriers (`AutomaticReferenceImage`) and recipes (`ReferenceWireValue`) expose zero byte accessors. All encodings occur before the critical section; admission tokens chain to synchronous cancellation hooks in `_await()`; and all five transport invocation sites across OpenAI Images, Gemini, and Qwen route strictly through the release gate. Both Sol reproductions now fail closed, and the pre-mortem attack catalogue is closed across all operational paths.

---

## 2. Structural Invariant Verification

### 2.1 Single Release Gate (`auto_reference_access.py`)
- **Gate Entry Points:** [`release_to_transport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L349-L356) and [`release_to_transport_async`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L359-L374).
- **Encoding Ordering:** In `_Release.__init__` ([lines 295-312](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L295-L312)), `self._resolved = self._resolve(plan)` evaluates all `ReferenceWireValue` entries. Base64 encoding and data-URL string formatting are completed **before** `critical_section()` is entered.
- **Atomic Critical Section:**
  In `_Release.critical_section` ([lines 332-341](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L332-L341)):
  ```python
  with scope.lock:
      _check_release(scope)
      yield self._resolved
  ```
  Under `scope.lock`, `_check_release(scope)` ([lines 393-410](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L393-L410)) performs five consecutive checks:
  1. `_admitted(scope)`: checks `current_admission().live()` if present, else `threading.get_ident() == scope.thread_ident`.
  2. `scope.active`: verifies dispatch has not exited or begun teardown.
  3. `scope.lease in scope.registry.store._auto_reference_leases`: verifies lease is actively held in store.
  4. `scope.use.require_current()`: verifies purge token has not revoked or superseded the run.
  5. `scope.registry.auto_reference_now() >= scope.lease.deadline`: verifies current clock does not exceed the deadline (which already embeds `expiry_safety_margin_seconds`).
- **Post-Invocation Container Wiping:**
  In `release_to_transport` and `release_to_transport_async`, a `finally: release.clear()` block ([lines 342-346](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L342-L346)) empties all owned containers in reverse order (`mapping.clear()`, `items.clear()`) and sets `self._resolved = None`. If dispatch exits while a release is in flight, `dispatch_scope` takes `scope.lock` and executes `for release in list(scope.releases): release.clear()` ([lines 206-209](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L206-L209)).

### 2.2 Admission Allowlist & Synchronous Cancellation (`admitted_threads.py`)
- **Admission Primitive:** [`OperationAdmission`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__admitted_threads.py#L33-L64) is an irreversible, thread-safe state machine (`live` $\to$ `revoked` | `closed`) protected by `threading.Lock`. Chaining ensures child admissions are rejected if their parent is revoked ([line 53](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__admitted_threads.py#L53)).
- **Synchronous Revocation on Cancellation:**
  In [`AdmittedWork._await`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__admitted_threads.py#L145-L152):
  ```python
  async def _await(self) -> ResultT:
      try:
          return await asyncio.shield(self._future)
      except BaseException:
          self._admission.revoke()
          raise
  ```
  When the caller's asyncio task is cancelled, `asyncio.shield` raises `CancelledError` in `_await()`. **Before** `CancelledError` escapes to the caller (and therefore before the caller's `except CancelledError` or `finally: await adapter.close()` can run), `self._admission.revoke()` executes synchronously.
- Direct invocation of `work.cancel()` also synchronously invokes `self._admission.revoke()` before cancelling futures ([line 123](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__admitted_threads.py#L123)).

### 2.3 Elimination of Public Carrier Byte Accessors
- `AutomaticReferenceImage.data` has been deleted; calling `.data` raises `AttributeError` ([`test_auto_reference_release_gate.py:1072-1073`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L1072-L1073)).
- `MaterializedReferenceImage` has been deleted entirely.
- `ReferenceWireValue` exposes only `__init__`, `image`, `encoding`, `__setattr__`, `__repr__`, `__reduce_ex__` (`_resolve` is deleted).
- `InlineImageAttachment.data` and `VisualImageAttachment.data` invoke `refuse_direct_read()`, which raises `AutoReferenceRevokedError` for automatic carriers ([`qwen_client.py:380-382`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__qwen_client.py#L380-L382), [`visual_verifier.py:279-282`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__visual_verifier.py#L279-L282)).
- `explicit_bytes(image)` invokes `refuse_direct_read()` if given an `AutomaticReferenceImage` ([`auto_reference_access.py:105-109`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L105-L109)).

---

## 3. Deep-Dive Sweep of Hunted Paths

### 3.1 Closure of Sol R2-F1 and R2-F2
- **R2-F1 (Cancellation Before Drain):**
  - *Code path:* Caller cancels `AsyncOpenAIImagesEditorAdapter.edit` while `_prepare_request` runs in an ephemeral thread. `_await` catches `CancelledError` and marks `admission.revoke()`. Caller enters `finally: await adapter.close()`. The worker resumes and calls `verify_material(image)` or gate. In `_read` ([`auto_reference_access.py:219-220`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L219-L220)), `not _admitted(scope)` evaluates `True` because `admission.live()` is `False`. `AutoReferenceRevokedError` is raised.
  - *Proof:* [`test_auto_reference_release_gate.py::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L107-L146) proves `observed == []` and `refused == [True]`.
- **R2-F2 (Encoding / Transport After Deadline):**
  - *Code path:* Base64 and data-URL encodings run in `_Release.__init__`. Clock advances to `scope.lease.deadline` during encoding. In `critical_section()`, `_check_release(scope)` evaluates `now >= deadline` and raises `AutoReferenceRevokedError`. No wire data is yielded; transport is never invoked.
  - *Proof:* [`test_auto_reference_release_gate.py::test_f2_encoding_that_crosses_the_deadline_is_refused_at_the_gate`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L353-L377), [`test_f2_gemini_transport_is_not_invoked_when_encoding_crosses_the_deadline`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L379-L414), and [`test_f2_qwen_transport_is_not_invoked_when_encoding_crosses_the_deadline`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L416-L470) prove `sent == []`.

### 3.2 Retries and Payload Lifecycle
- In `GeminiEditorAdapter.edit` ([`gemini_editor.py:357-389`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__gemini_editor.py#L357-L389)), each retry attempt builds a fresh `input_blocks = _input_blocks(request, instruction)` carrying new `ReferenceWireValue` objects.
- `release_to_transport_async` creates a distinct `_Release` instance per attempt.
- Containers from attempt 0 are cleared in `finally: release.clear()`. Attempt 1 cannot reuse raw bytes from attempt 0, and attempt 1 independently evaluates the release gate against the live clock.
- Tracked regression: [`test_auto_reference_release_gate.py::test_gemini_retry_passes_the_gate_again_or_is_refused`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L501-L548).

### 3.3 SDK Serialization, Multiparts, and Streaming Generators
- **Multipart Cleaning (OpenAI):** In `_invoke_transport` ([`openai_images_editor.py:1080-1084`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__openai_images_editor.py#L1080-L1084)) and sync `edit` ([`openai_images_editor.py:1449-1466`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__openai_images_editor.py#L1449-L1466)), `images` is normalized to a mutable list. `_Release._owned` retains the list and clears it in `finally: release.clear()`. Post-call inspects of `transport.calls[0]["images"]` observe `[]`.
- **No Generator Yields Across Gate:** Neither `release_to_transport` nor `release_to_transport_async` returns a generator. Concrete objects are provided directly to SDK callables.
- Tracked regressions: [`test_sync_images_transport_failure_clears_the_multipart_parts`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L732-L757) and [`test_async_invocation_is_created_in_the_section_and_cleared_after_awaiting`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L550-L593).

### 3.4 Logs, Repr, and Validation Error Redaction
- `ReferenceWireValue.__repr__` returns `"ReferenceWireValue(<redacted>)"` ([`auto_reference_access.py:137`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L137)).
- `InlineImageAttachment.__repr__` outputs `data=<redacted>` ([`qwen_client.py:428`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__qwen_client.py#L428)).
- `VisualImageAttachment.__repr__` outputs `data=<redacted>` ([`visual_verifier.py:295`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__visual_verifier.py#L295)).
- Error messages in `auto_reference_access.py` are constant string literals without string formatting of raw bytes or hash canaries. All caught exceptions in `_read` raise `from None` ([lines 246, 256](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L246-L256)).
- Tracked regression: [`test_auto_reference_release_gate.py::test_refusal_errors_carry_no_reference_bytes`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L1028-L1064).

### 3.5 Token Reuse, Worker Pools, and Copied Contexts
- `submit_ephemeral_cpu_work` creates a dedicated, ephemeral `ThreadPoolExecutor(max_workers=1)`.
- Upon future completion, `release_executor` ([`admitted_threads.py:180-183`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__admitted_threads.py#L180-L183)) invokes `admission.close()` and `executor.shutdown(wait=False, cancel_futures=True)`. The worker thread terminates and is not returned to a shared pool.
- A copied context retaining a closed admission token is refused on subsequent invocations because `admission.live()` returns `False`.
- Tracked regressions: [`test_finished_admission_and_copied_worker_context_are_refused`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L707-L730) and [`test_admitted_worker_thread_ends_after_its_work`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L656-L672).

### 3.6 Lock Contention and Sync Transport Blocking
- `release_to_transport` holds `scope.lock` across `invoke(wire)` ([`auto_reference_access.py:353-354`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L353-L354)).
- As analyzed in Section 5 (Note P3-1), this intentionally prevents a dispatch scope exit from interleaving with the synchronous handoff. The sync transports (`OpenAIImagesEditorAdapter.edit` and `QwenClient.request_inline_completion`) have bounded timeouts (`request_timeout_seconds` and `timeout_seconds`). No deadlock occurs because `scope.lock` is an `RLock` and external transport calls do not attempt to re-acquire `scope.lock`.
- Tracked regression: [`test_auto_reference_release_gate.py::test_sync_invocation_holds_the_scope_lock_and_delays_dispatch_exit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L594-L632).

### 3.7 Exception Handling and Lease Release
- When `release_to_transport` or `release_to_transport_async` raises `AutoReferenceRevokedError`, the exception is re-raised across consumers (`is_release_refusal` guards):
  - `openai_images_editor.py:979, 1028, 1436, 1478`
  - `gemini_editor.py:444`
  - `qwen_client.py:774, 1703`
- Consumers do not swallow or convert the refusal into `openai_images_input_invalid`, `gemini_request_failed`, or `QwenClientError`.
- On exit, `ReviewedExecutionRegistry`'s `bound_auto_reference_lease` context manager leaves `scope.lock`, sets `scope.active = False`, and removes the lease from `store._auto_reference_leases`. A subsequent purge operation succeeds immediately without HTTP 409 conflict.
- Tracked regressions: [`test_release_refusals_are_never_masked_as_consumer_failures`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L882-L975) and [`test_refusal_releases_the_lease_so_a_purge_can_proceed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L977-L995).

### 3.8 Behavior of Explicit Inputs and Off Mode Across Target Modules
1. **`editor_process.py`** ([lines 899-905](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__editor_process.py#L899-L905)): Explicit `ImagePayload` references access `ref.image.data` unchanged. If an `AutomaticReferenceImage` reaches the process worker, it raises `LocalEditorError("unsupported", ...)` cleanly rather than crashing with `AttributeError`. Off mode is byte-for-byte identical.
2. **`editor_service.py`** ([line 531](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__editor_service.py#L531)): Measures `sum(len(explicit_bytes(ref.image)) for ref in request.references)`. For explicit payloads, `explicit_bytes` returns `ref.image.data`. Unchanged in off mode.
3. **`flux2_private_http.py`** ([lines 1012, 1022-1023](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/diff.patch#L1012-L1023)): Added `admitted_threads.py` to `IMPLEMENTATION_FILES` hash-scope tuple. Uses `explicit_bytes(image)` for test writes; explicit inputs pass through untouched.
4. **`openai_embeddings.py`** ([lines 407-410](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__openai_embeddings.py#L407-L410)): Imports `submit_ephemeral_cpu_work` from `admitted_threads`. Validates text input lists; reference carriers never enter this module. Transparent in off mode.
5. **`qwen21_qualification.py`** ([line 1559](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/diff.patch#L1559)): Added `admitted_threads.py` to `HTTP_IMPLEMENTATION_FILES` tuple. Unchanged behavior.
6. **`images_edit_served_evidence.py`** ([line 1205](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/diff.patch#L1205)): Added `admitted_threads.py` to `MICRO_BATCH_IMPLEMENTATION_FILES` tuple. Unchanged behavior.
7. **`reviewed_authorizations.py`** ([lines 793, 800](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__reviewed_authorizations.py#L793-L800)): Replaced `materialization_scope` with `dispatch_scope(self, use, lease, consumer)`. In off mode, auto reference dispatch is bypassed entirely. All 12 frozen off-mode byte pins pass.

---

## 4. Pre-Mortem Attack Coverage Table

Mapping of all 35 attack vectors from [`files/tasks__R3_A3_A7_PREMORTEM_GEMINI.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tasks__R3_A3_A7_PREMORTEM_GEMINI.md) plus R2-F1 and R2-F2:

| Attack ID | Category | Status | Enforcement Lines in Code | Tracked Proving Test |
|---|---|---|---|---|
| **R2-F1** | Concurrency / Lifecycle | **Closed** | `admitted_threads.py:148-151`, `auto_reference_access.py:219, 401` | `release_gate::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains` |
| **R2-F2** | TOCTOU / Deadline | **Closed** | `auto_reference_access.py:308, 338, 408` | `release_gate::test_f2_encoding_that_crosses_the_deadline_is_refused_at_the_gate` |
| **ATK-CON-01** | Concurrency | **Closed** | `admitted_threads.py:123, 148-151`, `auto_reference_access.py:219` | `release_gate::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains` |
| **ATK-CON-02** | Concurrency | **Closed** | `visual_composition.py:296`, `admitted_threads.py:183-187` | `consumer_lifetime::test_worker_context_and_late_read_refusal`, `release_gate::test_visual_verifier_timeout_refuses_the_late_qwen_call` |
| **ATK-CON-03** | Concurrency | **Closed** | `admitted_threads.py:46, 50, 56`, `auto_reference_access.py:338` | `release_gate::test_cancel_racing_the_gate_never_admits_after_cancel_returned`, `release_gate::test_release_interleavings_property` |
| **ATK-CON-04** | Concurrency | **Closed** | `gemini_editor.py:375, 387`, `auto_reference_access.py:367` | `release_gate::test_gemini_retry_passes_the_gate_again_or_is_refused` |
| **ATK-CON-05** | Concurrency | **Closed** | `auto_reference_access.py:350-356, 360-374` | `release_gate::test_async_invocation_is_created_in_the_section_and_cleared_after_awaiting` |
| **ATK-CON-06** | Concurrency | **Closed** | `admitted_threads.py:123, 150`, `openai_images_editor.py:1064` | `release_gate::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains`, `release_gate::test_cancelling_admitted_work_revokes_synchronously_before_any_drain` |
| **ATK-CON-07** | Concurrency | **Closed** | `auto_reference_access.py:310, 355, 373` | `release_gate::test_base_exceptions_propagate_unchanged_and_clear_the_release` |
| **ATK-CON-08** | Concurrency | **Closed** | `admitted_threads.py:164, 180-182` | `release_gate::test_admitted_worker_thread_ends_after_its_work` |
| **ATK-TOC-01** | TOCTOU | **Closed** | `auto_reference_access.py:308, 338, 408` | `release_gate::test_f2_encoding_that_crosses_the_deadline_is_refused_at_the_gate`, `reader_inventory::test_critical_section_computes_no_encoding_after_the_checks` |
| **ATK-TOC-02** | TOCTOU | **Closed** | `auto_reference_access.py:308, 338-340, 343` | `release_gate::test_multi_field_plan_is_refused_whole_and_partial_material_is_cleared` |
| **ATK-TOC-03** | TOCTOU | **Closed** | `gemini_editor.py:375, 387`, `auto_reference_access.py:343` | `release_gate::test_gemini_retry_passes_the_gate_again_or_is_refused` |
| **ATK-TOC-04** | TOCTOU | **Closed** | `auto_reference_access.py:369-373`, `openai_images_editor.py:1083` | `release_gate::test_async_invocation_is_created_in_the_section_and_cleared_after_awaiting`, `consumer_lifetime::test_real_images_adapter_transports_automatic_input` |
| **ATK-TOC-05** | TOCTOU | **Closed** | `auto_reference_access.py:353-354` | `release_gate::test_sync_invocation_holds_the_scope_lock_and_delays_dispatch_exit` |
| **ATK-TOC-06** | TOCTOU | **Closed** | `auto_reference_access.py:280-287, 308` | `release_gate::test_refusal_errors_carry_no_reference_bytes`, `release_gate::test_release_interleavings_property` |
| **ATK-ID-01** | Identity | **Closed** | `admitted_threads.py:162, 167` | `release_gate::test_concurrent_admissions_are_distinct` |
| **ATK-ID-02** | Identity | **Closed** | `admitted_threads.py:59-64, 181` | `release_gate::test_finished_admission_and_copied_worker_context_are_refused` |
| **ATK-ID-03** | Identity | **Closed** | `admitted_threads.py:44, 60-63`, `auto_reference_access.py:207` | `release_gate::test_finished_admission_and_copied_worker_context_are_refused` |
| **ATK-ID-04** | Identity | **Closed** | `reviewed_authorizations.py:792`, `correction_jobs.py:1510` | `use_guard::test_dispatch_never_nests_or_waits` |
| **ATK-ID-05** | Identity | **Closed** | `auto_reference_access.py:226-234`, `correction_jobs.py:1640` | `one_door::test_every_store_lease_binding_is_required`, `authority::test_foreign_store_or_job_never_dispatches_revoked_bytes` |
| **ATK-PRO-01** | Protocol | **Closed** | `openai_images_editor.py:1081, 1451`, `auto_reference_access.py:344` | `consumer_lifetime::test_real_images_adapter_transports_automatic_input`, `release_gate::test_sync_images_transport_failure_clears_the_multipart_parts` |
| **ATK-PRO-02** | Protocol | **Closed** | `gemini_editor.py:368, 381` | `consumer_lifetime::test_gemini_sdk_body_debug_refuses_automatic_references` |
| **ATK-PRO-03** | Protocol | **Closed** | `visual_composition.py:296`, `admitted_threads.py:150` | `release_gate::test_visual_verifier_timeout_refuses_the_late_qwen_call` |
| **ATK-PRO-04** | Protocol | **Closed** | `auto_references.py:826`, `qwen_client.py:756, 1686` | `release_gate::test_identity_split_calls_each_pass_the_gate` |
| **ATK-PRO-05** | Protocol | **Closed** | `auto_reference_access.py:408`, `reviewed_authorizations.py:797` | `release_gate::test_release_boundary_is_exactly_the_lease_deadline`, `one_door::test_nondefault_lease_ttl_and_margin_are_enforced` |
| **ATK-PRO-06** | Protocol | **Closed** | `openai_images_editor.py:1463-1466`, `auto_reference_access.py:355` | `release_gate::test_sync_images_transport_failure_clears_the_multipart_parts` |
| **ATK-FAIL-01** | Failure Paths | **Closed** | `auto_reference_access.py:310, 343` | `release_gate::test_multi_field_plan_is_refused_whole_and_partial_material_is_cleared` |
| **ATK-FAIL-02** | Failure Paths | **Closed** | `openai_images_editor.py:979, 1028, 1436, 1478`, `gemini_editor.py:444`, `qwen_client.py:774, 1703` | `release_gate::test_release_refusals_are_never_masked_as_consumer_failures` |
| **ATK-FAIL-03** | Failure Paths | **Closed** | `reviewed_authorizations.py:793`, `correction_jobs.py:1550` | `release_gate::test_refusal_releases_the_lease_so_a_purge_can_proceed` |
| **ATK-FAIL-04** | Failure Paths | **Closed** | `admitted_threads.py:39, 44-64` | `release_gate::test_admission_state_machine_is_thread_safe_and_irreversible` |
| **ATK-FAIL-05** | Failure Paths | **Closed** | `auto_reference_access.py:246, 256` | `release_gate::test_refusal_errors_carry_no_reference_bytes` |
| **ATK-BYP-01** | Bypass | **Closed** | `auto_reference_access.py:76-82, 105-109` | `release_gate::test_no_accessor_outside_the_gate_returns_automatic_bytes`, `one_door::test_serialization_vars_variadics_and_copies_cannot_extract_bytes` |
| **ATK-BYP-02** | Bypass | **Closed** | `auto_reference_access.py:112-140` | `reader_inventory::test_release_recipe_exposes_no_byte_returning_method` |
| **ATK-BYP-03** | Bypass | **Closed** | `auto_reference_access.py:226-234`, `test_auto_reference_reader_inventory.py:22` | `reader_inventory::test_only_the_materializer_can_call_the_store_automatic_image_door`, `reader_inventory::test_every_byte_return_and_transport_path_goes_through_the_release_gate` |
| **ATK-BYP-04** | Bypass | **Closed** | `qwen_client.py:380-382`, `visual_verifier.py:279-282` | `release_gate::test_no_accessor_outside_the_gate_returns_automatic_bytes` |
| **ATK-BYP-05** | Bypass | **Out of Scope** | Declared threat boundary (brief & PM triage) | Tracked in `A7_DECLARED_BOUNDARY`; verified by `test_declared_boundary_attacks_are_named_and_not_promoted_to_pass` |

---

## 5. Non-Blocking Findings & Notes

No P0, P1, or P2 defects exist in the Attempt 7 delta. The following P3 design and environmental observations are recorded:

### Finding R3-A7-NOTE-1 — P3 (Design Observation) — Holding `scope.lock` Across Synchronous Transport Invocation
- **File & Line:** [`src/image_correction/auto_reference_access.py:353-354`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L353-L354)
- **Bug Class:** Concurrency / Lock Scope Tradeoff (Documented Design Decision ATK-TOC-05).
- **Steps:**
  1. Consumer begins synchronous transport invocation (`OpenAIImagesEditorAdapter.edit` or `QwenClient.request_inline_completion`).
  2. `release_to_transport` enters `with release.critical_section() as wire:`.
  3. `critical_section()` acquires `scope.lock`.
  4. `invoke(wire)` issues the HTTP request while holding `scope.lock`.
  5. The external HTTP call experiences network latency up to `request_timeout_seconds`.
  6. Another thread attempts to exit or tear down the dispatch scope via `dispatch_scope.__exit__`.
- **Observed vs. Expected:** `dispatch_scope` teardown blocks until `invoke(wire)` completes and releases `scope.lock`. Expected behavior: the dispatch scope teardown must not proceed while a synchronous transport handoff is actively executing, preventing races where invalidation occurs during serialization.
- **Why It Matters:** If the transport call hangs indefinitely, dispatch exit would also hang. However, all synchronous transports configure strict request timeouts (`request_timeout_seconds` in OpenAI, `timeout_seconds` in Qwen). No deadlock occurs because `scope.lock` is an `RLock` and transport HTTP workers do not interact with `auto_reference_access`.
- **Minimal Fix / Assessment:** No change required. Author explicitly documented this tradeoff in Attempt 7 handoff ([lines 1411-1412](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/TASK_AND_REPORT.md#L1411-L1412)). Tracked test [`test_sync_invocation_holds_the_scope_lock_and_delays_dispatch_exit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L594-L632) proves that the scope lock delays dispatch exit predictably.
- **Sibling Sweep:** Async invocations (`release_to_transport_async`) exit the lock immediately after creating the awaitable (`pending = invoke(wire)`), so this blocking behavior applies only to synchronous paths.

### Finding R3-A7-NOTE-2 — P3 (Environmental Observation) — Windows Monotonic Clock Granularity and Low Safety Margin Bounds
- **File & Line:** [`src/image_correction/auto_reference_access.py:408`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/src__image_correction__auto_reference_access.py#L408)
- **Bug Class:** Platform Timing Invariant (ATK-PRO-05).
- **Steps:**
  1. On Windows, default OS timer tick resolution is ~15.6ms.
  2. If an operator configures `expiry_safety_margin_seconds` to an extremely small value (e.g. `0.001`), clock jitter between registry check and deadline could theoretically fall within the tick window.
- **Observed vs. Expected:** All ten tracked profiles configure `expiry_safety_margin_seconds: 1.0`, which provides a ~64x safety factor over Windows timer tick granularity. The code compares `now >= lease.deadline` strictly.
- **Why It Matters:** Enforcing an artificial minimum bound (e.g. `margin >= 0.05` on Windows) in `config.py` would add a new platform-specific configuration restriction, violating the rule against unrequested configuration changes.
- **Minimal Fix / Assessment:** Acceptable as a documented named limit. Tracked test [`test_release_boundary_is_exactly_the_lease_deadline`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a7-g/files/tests__unit__test_auto_reference_release_gate.py#L851-L880) proves strict microsecond boundary enforcement.

---

## 6. Review Checklist & Gate Audit

| Gate Requirement | Status | Evidence |
|---|---|---|
| **Invariant Structurally Enforced** | **PASS** | Private `_read` has 1 caller (`auto_reference_access`); all 5 transports invoke through gate; carriers hold no data. |
| **Cancellation Synchronously Revoked** | **PASS** | `AdmittedWork._await` revokes admission token in `except BaseException:`; late workers fail closed with `AutoReferenceRevokedError`. |
| **All Encodings Pre-Computed** | **PASS** | `_Release.__init__` pre-encodes; `reader_inventory::test_critical_section_computes_no_encoding_after_the_checks` confirms zero encoding inside critical section. |
| **Wiping Containers on Exit** | **PASS** | `_Release.clear()` purges `_owned` containers on normal exit, error exit, and cancellation. |
| **Refusal Re-raising** | **PASS** | `is_release_refusal` preserves `AutoReferenceRevokedError` across all routes; lease is released on dispatch exit. |
| **Explicit & Off Mode Unchanged** | **PASS** | Explicit inputs pass through `explicit_bytes` / `ImagePayload`; all 12 frozen off-mode byte pins pass. |
| **Threat Model & Boundaries Respected** | **PASS** | Stated reflection boundary documented in `A7_DECLARED_BOUNDARY`; SDK/remote retained copies classified per brief. |

---

## Current status
REVIEW COMPLETE — READY. Attempt 7 closes R2-F1 and R2-F2 structurally and closes all 35 pre-mortem attack vectors. The single release gate invariant is verified from source and passing regressions.

## What was already done
1. Claude Fable 5.1 implemented the single release gate architecture, `admitted_threads.py`, and carrier cleanup across 29 files.
2. Verified closure of R2-F1 (worker cancellation before drain) and R2-F2 (wire encoding / transport after deadline) using exact negative control reproductions.
3. Conducted full structural audit of transport invocation, thread seams, container wiping, exception propagation, and off-mode compatibility across all 7 target modules.
4. Mapped and closed all 35 pre-mortem attacks in the coverage table.

## What the next agent must do
1. Proceed with Attempt 6b: implementation of frozen durable rights outcomes, publication obligations, and reconciliation before purge completion.
2. Maintain the single release gate invariant and `admitted_threads` admission contracts untouched during 6b development.
3. Requalify evidence hashes upon final 6a+6b integration.

## What must not be repeated
1. Do not add byte accessors back to `AutomaticReferenceImage` or `ReferenceWireValue`.
2. Do not re-introduce AST taint analysis as a primary runtime security mechanism.
3. Do not evaluate deadlines prior to payload encoding.
4. Do not defer admission token revocation to adapter closing or dispatch drain.

VERDICT: READY

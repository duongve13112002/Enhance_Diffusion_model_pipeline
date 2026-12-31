> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 Attempt 7 Pre-Mortem: Attack Catalogue Against the Single Release Gate Invariant

**Author:** Fresh Cross-Family Pre-Mortem Author (Gemini 3.8 Flash High)  
**Target:** R3-A3 Attempt 7 Redesign (Implementer: Claude Fable 5.1 `claude-fable-5-1`)  
**Scope:** Strict single release gate invariant for automatic reference material, evaluated against current source under [`files/`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files), [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/diff.patch), [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/TASK_AND_REPORT.md), and reproduced P1s in [`files/tasks__R3_A3_REVIEW_A6A_R2_SOL.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/tasks__R3_A3_REVIEW_A6A_R2_SOL.md).

---

## Executive Summary & Adversarial Stance

Earlier rounds failed because the implementation repeatedly applied point fixes to specific reproductions while leaving siblings open across consumer seams. Reviewers (including previous Gemini review rounds) previously returned `READY` while missing critical P1 classes that were subsequently reproduced by Sol:
1. **R2-F1:** A cancelled worker thread in [`submit_ephemeral_cpu_work`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_transport_safety.py#L43-L63) continues reading automatic reference bytes while its owning consumer drains it (`adapter.close()`) inside an active dispatch scope.
2. **R2-F2:** Base64 / data-URL encoding in [`ReferenceWireValue._resolve`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L208-L216) and transport invocation occur after the final deadline check, resulting in expired payloads reaching external network transports.

The Attempt 7 brief establishes a non-negotiable architectural invariant:
> *Automatic-reference material, raw or encoded, leaves the access layer only through one release gate that, as the last step before the transport call and in one critical section, checks live per-operation admission not cancelled or closed, active dispatch scope, unrevoked lease and clock before deadline minus margin, over the complete transport plan. Encodings are computed before the gate, never after it. No other path returns automatic material or invokes a transport with it.*

This pre-mortem catalogue attacks that invariant from every operational seam. Every attack below details the exact entry point, failure sequence, prohibited outcome, fail-closed contract, and a test specification that fails against the current code.

---

## Class 1: Concurrency and Lifecycle

### ATK-CON-01: Cancellation Before Drain in Ephemeral CPU Worker
- **ID:** `ATK-CON-01`
- **Entry Point:** [`src/image_correction/openai_transport_safety.py:submit_ephemeral_cpu_work`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_transport_safety.py#L43-L63) & [`src/image_correction/openai_images_editor.py:AsyncOpenAIImagesEditorAdapter.edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_images_editor.py#L965-L975)
- **Steps:**
  1. Consumer begins `AsyncOpenAIImagesEditorAdapter.edit()`. Inside dispatch, it submits request preparation to [`submit_ephemeral_cpu_work(self._prepare_request, ...)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_images_editor.py#L965).
  2. The parent asyncio task is cancelled while `_prepare_request` is running in the worker thread.
  3. `edit()` catches `asyncio.CancelledError` at line 972 and calls `self._detach_operation(preflight_future, cancel=False)` (explicitly passing `cancel=False`).
  4. The caller catches cancellation and enters `finally: await adapter.close()`, which awaits `_idle.wait()`.
  5. The dispatch block [`materialization_scope`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L161-L178) remains active throughout `close()`.
  6. The worker thread in `_prepare_request` evaluates [`image.data`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L67-L70) or `materialize(image)`. Because `_Scope.active` is still `True`, the worker reads reference bytes.
- **Prohibited Observable Outcome:** The cancelled worker thread successfully reads approved reference bytes into memory (`observed == [True]`) during the teardown interval before dispatch exits.
- **Expected Fail-Closed Result:** Task cancellation must synchronously revoke the operation admission token before draining starts. When the worker touches the gate/accessor, it must receive `AutoReferenceRevokedError` or operation-cancelled exception, observing zero bytes.
- **Concrete Test Idea:** Replicate Sol R2-F1: wrap `adapter._prepare_request` with threading events. Enter worker, pause before reference access, cancel the `adapter.edit()` task, await task cancellation, release worker, await `adapter.close()`, and assert `observed == []`. Fails on current code with `observed == [True]`.

### ATK-CON-02: Cancellation During `asyncio.to_thread` Seam
- **ID:** `ATK-CON-02`
- **Entry Point:** [`src/image_correction/visual_composition.py:QwenVisualVerifierTransport.__call__`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__visual_composition.py#L293)
- **Steps:**
  1. Visual verification invokes [`await asyncio.to_thread(self._execute, call)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__visual_composition.py#L293).
  2. The calling asyncio task is cancelled while `self._execute` is running in the thread pool.
  3. The asyncio coroutine raises `CancelledError`, but Python's `asyncio.to_thread` does not abort the OS thread.
  4. The caller catches cancellation inside dispatch and performs cleanup before dispatch exit.
  5. The detached worker thread enters [`client.request_inline_completion`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__qwen_client.py#L700) and unwraps the payload via [`transport_payload`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L219).
- **Prohibited Observable Outcome:** The cancelled `to_thread` worker extracts reference bytes and invokes the underlying sync Qwen client.
- **Expected Fail-Closed Result:** Operation admission token is bound to the task and checked at the release gate on the thread. Cancellation marks the token cancelled; the thread gate check fails immediately.
- **Concrete Test Idea:** Wrap `QwenVisualVerifierTransport._execute` with an event gate. Start `transport(call)`, wait for thread entry, cancel the asyncio task, release the thread, and await `adapter.close()`. Assert transport receives zero calls. Fails on current code.

### ATK-CON-03: Ephemeral Future Callback Race with Gate Evaluation
- **ID:** `ATK-CON-03`
- **Entry Point:** [`src/image_correction/openai_transport_safety.py:submit_ephemeral_cpu_work`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_transport_safety.py#L58-L62)
- **Steps:**
  1. A thread worker is about to enter the single release gate.
  2. Simultaneously on the asyncio loop thread, `future.cancel()` is called.
  3. If token revocation and gate admission checking lack an atomic lock (e.g., token cancellation callback on event loop races with gate admission check in the worker thread), the worker thread reads `token.is_cancelled == False` a microsecond before the event loop writes `token.is_cancelled = True`.
  4. The gate releases the payload to transport for an operation that was already cancelled by the caller.
- **Prohibited Observable Outcome:** Race condition allows a cancelled operation to pass the release gate and invoke transport.
- **Expected Fail-Closed Result:** Token cancellation and gate evaluation share a strict synchronization lock. If cancellation is triggered, the gate cannot pass; if the gate passes, cancellation waits or transport aborts.
- **Concrete Test Idea:** Use `threading.Barrier` to synchronize `future.cancel()` on Thread 1 and release gate entry on Thread 2. Assert that in 100 concurrent iterations, zero cancelled operations pass the gate.

### ATK-CON-04: Retries Sharing or Re-enabling Revoked Operation Tokens
- **ID:** `ATK-CON-04`
- **Entry Point:** [`src/image_correction/gemini_editor.py:GeminiEditorAdapter.edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__gemini_editor.py#L332-L415)
- **Steps:**
  1. Gemini route attempts transport call 0 in the retry loop ([line 332](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__gemini_editor.py#L332)).
  2. Attempt 0 fails with a retryable 429 status code.
  3. The clock advances past `lease.deadline - margin` during the retry backoff interval.
  4. Attempt 1 begins. If the operation token was created once for the outer `edit()` call, attempt 1 attempts to pass the gate using the same token.
  5. If the token was not revoked, but the clock expired, does the gate check fresh clock on attempt 1? If attempt 0's failure triggered a partial cleanup or token revocation, does attempt 1 crash with an unhandled state error?
- **Prohibited Observable Outcome:** Retry attempt 1 either reuses an expired token and releases material past deadline, or bypasses the gate because attempt 0 already "unlocked" the operation.
- **Expected Fail-Closed Result:** Every retry attempt requires a fresh atomic release gate evaluation. If deadline has passed or token was revoked, attempt 1 is rejected immediately.
- **Concrete Test Idea:** Set `max_safe_transport_attempts = 2`. In mock transport, fail attempt 0 with 429, advance clock to `lease.deadline`, and trigger attempt 1. Assert attempt 1 fails closed at the gate without invoking transport. Fails on current code.

### ATK-CON-05: Async Generator / Streaming Transport Exit Leaks
- **ID:** `ATK-CON-05`
- **Entry Point:** [`src/image_correction/auto_reference_access.py:transport_payload`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L219-L263) & streaming clients
- **Steps:**
  1. Transport payload yields unwrapped containers to a transport function that streams response chunks (e.g. streaming VLM or image generation).
  2. The caller breaks early from chunk consumption or cancels the generator.
  3. An async generator's `finally:` block in `transport_payload` does not run until the generator is closed via `aclose()` or garbage collected.
  4. Unwrapped plain containers remain in memory while other tasks run in the process.
- **Prohibited Observable Outcome:** Plain wire payloads survive indefinitely in un-closed generator frames.
- **Expected Fail-Closed Result:** The release gate must not yield across generator pause points. It must execute the transport invocation synchronously within its context and clear containers before returning control to the caller.
- **Concrete Test Idea:** Mock a streaming transport that yields one chunk and pauses. Cancel caller. Verify containers are cleared immediately without calling `aclose()` or awaiting GC.

### ATK-CON-06: Close Paths Draining In-Flight Gate Invocations
- **ID:** `ATK-CON-06`
- **Entry Point:** [`src/image_correction/openai_images_editor.py:AsyncOpenAIImagesEditorAdapter.close`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_images_editor.py#L916-L924)
- **Steps:**
  1. An operation prepares a request and is about to invoke the transport release gate.
  2. Concurrently, another coroutine calls `await adapter.close()`, setting `self._closed = True`.
  3. The operation enters the release gate. If the gate only checks `token.is_cancelled` and not `adapter.is_closed` / `operation.is_closed`, the gate admits the operation.
  4. The transport is invoked on an adapter that has already initiated shutdown.
- **Prohibited Observable Outcome:** Automatic reference material is released to an adapter that is closed or actively closing.
- **Expected Fail-Closed Result:** Calling `close()` on an adapter or client immediately revokes all associated operation tokens. The gate must check `not adapter.is_closed` and reject.
- **Concrete Test Idea:** Call `adapter.close()` while `adapter.edit()` is paused immediately prior to gate entry. Gate must raise `AutoReferenceRevokedError`.

### ATK-CON-07: BaseException and Interrupt Precedence During Gate Evaluation
- **ID:** `ATK-CON-07`
- **Entry Point:** Release gate critical section in [`src/image_correction/auto_reference_access.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py)
- **Steps:**
  1. An operation enters the release gate critical section.
  2. While evaluating admission, a `KeyboardInterrupt`, `SystemExit`, or `asyncio.CancelledError` is raised.
  3. If the gate uses `try ... except Exception:` to catch errors and map to `AutoReferenceRevokedError`, does it properly let `BaseException` escape?
  4. If `BaseException` escapes, does the `finally:` block properly release locks, revoke the token, and clear wire containers?
- **Prohibited Observable Outcome:** Gate catches and swallows `KeyboardInterrupt`/`SystemExit`, masking it as `AutoReferenceRevokedError`, or alternatively leaks locks/containers on `BaseException`.
- **Expected Fail-Closed Result:** T3 invariant: interrupts preserve exact type and propagate immediately; all locks and containers are cleanly wiped in `finally:`.
- **Concrete Test Idea:** Inject a mock that raises `KeyboardInterrupt` inside the release gate critical section. Verify `KeyboardInterrupt` is raised to caller, token is revoked, and all owned containers are empty.

### ATK-CON-08: Ephemeral Worker Thread Lingering Past Scope Exit
- **ID:** `ATK-CON-08`
- **Entry Point:** [`src/image_correction/openai_transport_safety.py:submit_ephemeral_cpu_work`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_transport_safety.py#L58-L60)
- **Steps:**
  1. Ephemeral work is submitted.
  2. The task is cancelled. `release_executor` calls `executor.shutdown(wait=False, cancel_futures=True)`.
  3. Because `wait=False`, the thread in the single-worker `ThreadPoolExecutor` continues running in the background until the Python callable exits.
  4. The dispatch scope exits.
  5. The lingering thread attempts to access reference data or write to logging handlers.
- **Prohibited Observable Outcome:** Background thread executes after dispatch exit and accesses invalidated memory or global state.
- **Expected Fail-Closed Result:** Thread execution must detect token revocation and abort before accessing any reference data.
- **Concrete Test Idea:** Track active thread count and thread completion. Assert worker thread terminates before dispatch exit.

---

## Class 2: Time of Check Versus Release (TOCTOU)

### ATK-TOC-01: Encoding Performed After the Final Deadline Gate
- **ID:** `ATK-TOC-01`
- **Entry Point:** [`src/image_correction/auto_reference_access.py:ReferenceWireValue._resolve`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L208-L215) & [`src/image_correction/gemini_editor.py:362`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__gemini_editor.py#L362)
- **Steps:**
  1. Implementer places the release gate *before* base64 / data-URL encoding, or computes encoding inside `_resolve()` after checking the deadline.
  2. Sol R2-F2 reproduction: clock is at `deadline - 1us`.
  3. The accessor checks `now < deadline - margin` and passes.
  4. Base64 encoding and data-URL string formatting take significant CPU time, advancing the clock past `deadline`.
  5. `_resolve()` returns the encoded data URL and yields to transport without rechecking.
- **Prohibited Observable Outcome:** Encoded reference material leaves the access layer and reaches the transport after the deadline minus margin.
- **Expected Fail-Closed Result:** "Encodings are computed before the gate, never after it." The gate must evaluate the already-encoded plan as the very last step immediately before the transport call.
- **Concrete Test Idea:** Wrap `base64.b64encode` to advance clock to `scope.lease.deadline`. In Gemini adapter, assert `FakeInteractions` transport is never called and outside observation is empty. Fails on current code (`sent == [(True, True)]`).

### ATK-TOC-02: Multi-Field Plan Piecewise Expiry
- **ID:** `ATK-TOC-02`
- **Entry Point:** [`src/image_correction/gemini_editor.py:_input_blocks`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__gemini_editor.py#L320-L337) & [`src/image_correction/openai_images_editor.py:_PreparedEdit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_images_editor.py#L161-L175)
- **Steps:**
  1. A request contains 3 automatic reference images.
  2. The gate checks field 1 at t0, field 2 at t1, field 3 at t2.
  3. The clock advances past `deadline - margin` between field 1 and field 3.
  4. If checking is piecewise, field 1 has already been released or unwrapped when field 3 fails.
- **Prohibited Observable Outcome:** Partial unwrapping leaves some references exposed while others fail, or the plan is dispatched with expired fields.
- **Expected Fail-Closed Result:** The gate must validate the entire transport plan atomically in a single critical section: all automatic fields are valid at the exact same instant, or the entire plan is refused.
- **Concrete Test Idea:** Construct a multi-reference plan. Advance clock during field 2 resolution. Assert zero references are released to transport and all containers are cleared.

### ATK-TOC-03: Retries Reusing Unwrapped Plain Wire Payloads
- **ID:** `ATK-TOC-03`
- **Entry Point:** [`src/image_correction/gemini_editor.py:GeminiEditorAdapter.edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__gemini_editor.py#L332-L376)
- **Steps:**
  1. Gemini transport attempt 0 enters `transport_payload` and unwraps `ReferenceWireValue` into plain base64 strings in `wire_blocks`.
  2. Attempt 0 fails with a rate-limit error (429).
  3. If the implementer caches `wire_blocks` or reuses the unwrapped dictionary across attempts, attempt 1 sends the cached payload without entering the release gate.
- **Prohibited Observable Outcome:** Transport attempt 1 uses raw bytes unlocked during attempt 0, bypassing the release gate.
- **Expected Fail-Closed Result:** Every transport invocation requires a newly gated plan. Unwrapped containers from attempt 0 must be purged immediately on attempt 0 exit.
- **Concrete Test Idea:** In Gemini retry loop, fail attempt 0, revoke lease before attempt 1, and verify attempt 1 fails closed with `AutoReferenceRevokedError`.

### ATK-TOC-04: Lazy SDK Body Serialization and Streaming Handoff
- **ID:** `ATK-TOC-04`
- **Entry Point:** [`src/image_correction/openai_images_editor.py:_invoke_transport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_images_editor.py#L1071-L1076)
- **Steps:**
  1. Gate releases a payload to `self._transport.edit_image(**wire)`.
  2. The transport or SDK internally wraps the bytes in a stream or generator (e.g. `io.BytesIO`) and awaits socket I/O.
  3. If the gate's context manager exits before the socket write completes, the bytes stream across the wire *after* the gate has closed.
- **Prohibited Observable Outcome:** Automatic material leaves the process after the release gate scope has exited.
- **Expected Fail-Closed Result:** Gate must only pass concrete immutable byte buffers directly to the network callable and verify handoff before exiting.
- **Concrete Test Idea:** Mock a transport where socket write blocks on an event. While blocked, exit dispatch. Verify socket write fails or is aborted.

### ATK-TOC-05: Preemption Seam Between Gate Return and Transport Entry
- **ID:** `ATK-TOC-05`
- **Entry Point:** [`src/image_correction/auto_reference_access.py:transport_payload`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L177)
- **Steps:**
  1. `transport_payload` yields `resolve(plan)` to the consumer.
  2. Before the consumer calls `await transport.call(...)`, Python switches threads or the async event loop pauses execution.
  3. Clock advances past `lease.deadline`.
  4. The consumer resumes and invokes transport with the already-resolved payload.
- **Prohibited Observable Outcome:** Transport invoked after lease deadline because check occurred before `yield`.
- **Expected Fail-Closed Result:** The release gate must wrap the transport invocation directly (e.g., `gate.invoke(transport_fn, plan)`), ensuring no user code or yield statement intervenes between gate validation and invocation.
- **Concrete Test Idea:** Inject a sleep/pause between gate yield and transport invocation, advancing clock. Assert transport call is blocked.

### ATK-TOC-06: Post-Gate URL Scheme or Metadata Manipulation
- **ID:** `ATK-TOC-06`
- **Entry Point:** [`src/image_correction/qwen_client.py:_build_inline_messages`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__qwen_client.py#L995-L1021)
- **Steps:**
  1. Gate checks the reference image and produces a base64 string.
  2. Outside the gate, string interpolation formats `f"data:{media_type};base64,{encoded}"`.
  3. A malformed `media_type` or string injection alters the wire payload after gate release.
- **Prohibited Observable Outcome:** Wire payload differs from the payload verified by the gate.
- **Expected Fail-Closed Result:** Gate validates the complete final wire object (including all URL prefixes and headers).
- **Concrete Test Idea:** Alter `media_type` after gate check; verify gate rejects or format cannot be manipulated.

---

## Class 3: Identity and Binding

### ATK-ID-01: Operation Token Confusion Across Concurrent Requests
- **ID:** `ATK-ID-01`
- **Entry Point:** [`src/image_correction/openai_images_editor.py:AsyncOpenAIImagesEditorAdapter.edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_images_editor.py#L960)
- **Steps:**
  1. Requests A and B execute concurrently on the same adapter instance.
  2. Request A mints Token A; Request B mints Token B.
  3. Due to shared mutable state or incorrect ContextVar scoping, Request A presents Token B to the release gate.
  4. Request A is cancelled, but uses Token B to pass the gate.
- **Prohibited Observable Outcome:** Cancelled Request A succeeds using active Request B's token.
- **Expected Fail-Closed Result:** Gate verifies that the token's operation ID matches the request ID and carrier ID. Mismatch raises `AutoReferenceRevokedError`.
- **Concrete Test Idea:** Concurrently run Request A (cancelled) and Request B. Swap tokens in mock. Assert Request A fails closed.

### ATK-ID-02: Operation Token Reuse Across Multiple Route Attempts
- **ID:** `ATK-ID-02`
- **Entry Point:** Candidate coordinator route attempt loop
- **Steps:**
  1. Route attempt 1 creates an operation token and fails or times out.
  2. Route attempt 2 begins on the same candidate.
  3. Route attempt 2 reuses the operation token from attempt 1.
- **Prohibited Observable Outcome:** Route attempt 2 runs under an expired or mismatched route authorization token.
- **Expected Fail-Closed Result:** Tokens are strictly single-use and consumed upon gate exit. Reusing a token raises `AutoReferenceRevokedError`.
- **Concrete Test Idea:** Call the release gate twice with the exact same token. Assert second invocation fails closed.

### ATK-ID-03: ContextVar Leakage Across Worker Pools
- **ID:** `ATK-ID-03`
- **Entry Point:** [`src/image_correction/openai_transport_safety.py:submit_ephemeral_cpu_work`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_transport_safety.py#L53)
- **Steps:**
  1. `submit_ephemeral_cpu_work` copies context via `copy_context().run`.
  2. Worker schedules a thread or coroutine that retains the copied context.
  3. The original operation completes and exits dispatch.
  4. The retained context is invoked in a subsequent operation.
- **Prohibited Observable Outcome:** Stale context enables access to automatic references in a subsequent unrelated operation.
- **Expected Fail-Closed Result:** Tokens and scopes have explicit `active` booleans invalidated upon exit; copied ContextVars holding expired tokens fail closed.
- **Concrete Test Idea:** Capture copied context from worker, exit dispatch, invoke callable using captured context. Assert gate rejects.

### ATK-ID-04: Nested Dispatch Scope Confusion
- **ID:** `ATK-ID-04`
- **Entry Point:** [`src/image_correction/auto_reference_access.py:materialization_scope`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L161)
- **Steps:**
  1. A consumer inside `dispatch()` calls `dispatch()` again, or calls a nested function that enters `materialization_scope`.
  2. The inner scope creates a new token and resets ContextVar on exit, clearing parent state.
- **Prohibited Observable Outcome:** Nested dispatch corrupts parent scope or inherits parent token illegally.
- **Expected Fail-Closed Result:** Nested dispatch raises `AutoReferenceUseNestedError` immediately.
- **Concrete Test Idea:** Call `prepared.use.dispatch` within an active `dispatch` block. Assert `AutoReferenceUseNestedError`.

### ATK-ID-05: Cross-Job Authorization / Tenant Mismatch
- **ID:** `ATK-ID-05`
- **Entry Point:** [`src/image_correction/auto_reference_access.py:materialize`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L265)
- **Steps:**
  1. A request carrying references for `job-1` presents a token minted for `job-2`.
  2. Gate checks token validity but omits verifying that `token.job_id == reference.blob.job_id`.
- **Prohibited Observable Outcome:** Cross-job data leak.
- **Expected Fail-Closed Result:** Gate checks full tuple: `job_id`, `bundle_id`, `blob_sha256`, `route`, `authorization_id`. Mismatch fails closed.
- **Concrete Test Idea:** Tamper with `token.job_id`. Assert gate rejects with `AutoReferenceRevokedError`.

---

## Class 4: Protocol and Platform

### ATK-PRO-01: OpenAI Multipart Tuple Immutability Leaks
- **ID:** `ATK-PRO-01`
- **Entry Point:** [`src/image_correction/openai_images_editor.py:_invoke_transport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_images_editor.py#L1071-L1076)
- **Steps:**
  1. OpenAI SDK requires `images` as a tuple of multipart tuples: `tuple[tuple[str, bytes, str], ...]`.
  2. In Python, tuples cannot be cleared in place via `.clear()`.
  3. In Attempt 6a fix ([line 173](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/diff.patch#L173)), `transport_payload` returned a `tuple(result)`.
  4. On exit, `container.clear()` cleared temporary lists, but the tuple passed to the transport retained raw `bytes`!
- **Prohibited Observable Outcome:** Transport invocation records or retained kwargs hold raw reference bytes after call completion.
- **Expected Fail-Closed Result:** The release gate must zero out underlying byte buffers or ensure transport wrapper discards tuples immediately upon exit.
- **Concrete Test Idea:** Inspect `transport.calls[0]["images"]` post-invocation; assert all byte containers are empty.

### ATK-PRO-02: Gemini Ambient Debug Logging Race
- **ID:** `ATK-PRO-02`
- **Entry Point:** [`src/image_correction/gemini_editor.py:_unsafe_reference_logging`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__gemini_editor.py#L311-L317)
- **Steps:**
  1. `_unsafe_reference_logging` checks `GOOGLE_GENAI_DEBUG` at preflight.
  2. An external thread sets `GOOGLE_GENAI_DEBUG=1` during execution.
  3. If the release gate does not re-check `_unsafe_reference_logging` inside its atomic pre-transport check, the call proceeds.
- **Prohibited Observable Outcome:** Gemini Interactions SDK logs complete request body containing automatic reference base64 data.
- **Expected Fail-Closed Result:** Gate critical section checks `GOOGLE_GENAI_DEBUG` immediately before transport call; rejects if set.
- **Concrete Test Idea:** Set `GOOGLE_GENAI_DEBUG=1` right before gate critical section; assert call rejected.

### ATK-PRO-03: Qwen Visual Verifier `to_thread` vs Sync Client Threading
- **ID:** `ATK-PRO-03`
- **Entry Point:** [`src/image_correction/visual_composition.py:QwenVisualVerifierTransport._execute`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__visual_composition.py#L295)
- **Steps:**
  1. Visual verifier runs sync Qwen client in `to_thread`.
  2. Asyncio task is cancelled.
  3. Worker thread continues executing and enters Qwen transport release gate.
- **Prohibited Observable Outcome:** Qwen transport called despite parent task cancellation.
- **Expected Fail-Closed Result:** Operation token cancellation event is shared with thread; gate refuses invocation.
- **Concrete Test Idea:** Cancel visual verifier task before transport completion; assert transport receives 0 calls.

### ATK-PRO-04: Qwen Identity Split Calls Crossing Lease Deadline
- **ID:** `ATK-PRO-04`
- **Entry Point:** [`src/image_correction/auto_references.py:finalize_result`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_references.py#L655)
- **Steps:**
  1. Identity judgement executes split calls across multiple keywords.
  2. Call 1 succeeds. Clock advances past lease deadline.
  3. Call 2 is initiated.
- **Prohibited Observable Outcome:** Identity split call 2 executed with expired lease.
- **Expected Fail-Closed Result:** Every split call passes through the release gate independently, checking live deadline.
- **Concrete Test Idea:** Advance clock past deadline between split call 1 and 2; assert call 2 fails closed.

### ATK-PRO-05: Windows 15.6ms Clock Granularity vs Margin Underflow
- **ID:** `ATK-PRO-05`
- **Entry Point:** [`src/image_correction/auto_reference_access.py:_check_scope`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L125-L132)
- **Steps:**
  1. On Windows, default timer tick resolution is ~15.6ms.
  2. If margin is configured low or clock jitter occurs, `now < deadline - margin` evaluates `True` when true time is past deadline.
- **Prohibited Observable Outcome:** Material released within the clock jitter window after effective deadline.
- **Expected Fail-Closed Result:** Clock reads use monotonic aware UTC sources; margin validated >= 0.05s on Windows.
- **Concrete Test Idea:** Test clock within 10ms of deadline with 50ms margin; gate must refuse.

### ATK-PRO-06: Sync OpenAI Editor Thread Preemption Seam
- **ID:** `ATK-PRO-06`
- **Entry Point:** [`src/image_correction/openai_images_editor.py:OpenAIImagesEditorAdapter.edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_images_editor.py#L1474)
- **Steps:**
  1. Sync adapter enters gate and unwraps images.
  2. `_sync_transport.edit_image` raises a custom exception.
- **Prohibited Observable Outcome:** Exception leaves unwrapped multipart image parts intact in memory.
- **Expected Fail-Closed Result:** Gate uses strict `try ... finally:` ensuring complete clearing of wire containers on all exceptions.
- **Concrete Test Idea:** Raise custom exception from `_sync_transport`; verify `wire_images` is cleared.

---

## Class 5: Failure Paths

### ATK-FAIL-01: Gate Refusal Mid-Plan Leaving Partial Materializations
- **ID:** `ATK-FAIL-01`
- **Entry Point:** [`src/image_correction/auto_reference_access.py:transport_payload`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L156-L181)
- **Steps:**
  1. Gate begins plan validation on a multi-reference request.
  2. Field 1 resolves. During field 2, deadline expires or token is revoked.
  3. Gate raises `AutoReferenceRevokedError`.
- **Prohibited Observable Outcome:** Field 1 remains materialized or un-cleared in memory.
- **Expected Fail-Closed Result:** Gate refusal purges all intermediate materializations immediately.
- **Concrete Test Idea:** Induce error on field 2; assert all field 1 buffers are cleared to `b""`.

### ATK-FAIL-02: Exception Masking at Route Boundaries
- **ID:** `ATK-FAIL-02`
- **Entry Point:** [`src/image_correction/openai_images_editor.py:AsyncOpenAIImagesEditorAdapter.edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__openai_images_editor.py#L976-L981)
- **Steps:**
  1. Gate raises `AutoReferenceRevokedError`.
  2. `edit()` catches `except Exception:` and maps to `openai_images_input_invalid`.
- **Prohibited Observable Outcome:** Pipeline records generic input error instead of `auto_reference_authority_revoked`.
- **Expected Fail-Closed Result:** `AutoReferenceRevokedError` is preserved as the terminal outcome reason.
- **Concrete Test Idea:** Make gate raise `AutoReferenceRevokedError`; assert pipeline status has reason `auto_reference_authority_revoked`.

### ATK-FAIL-03: Lease Leakage When Gate Refuses
- **ID:** `ATK-FAIL-03`
- **Entry Point:** Gate refusal cleanup handlers
- **Steps:**
  1. Gate refuses release due to deadline expiry or cancellation.
  2. Descriptor lease remains locked until outer dispatch timeout.
- **Prohibited Observable Outcome:** Job purge receives HTTP 409 while operation is inactive.
- **Expected Fail-Closed Result:** Gate refusal marks operation terminated so purge can proceed after dispatch drain.
- **Concrete Test Idea:** Gate refuses; assert purge can acquire lease after dispatch drain.

### ATK-FAIL-04: Token Revocation Idempotency and Race with Active Transport
- **ID:** `ATK-FAIL-04`
- **Entry Point:** Operation token `revoke()` / `close()`
- **Steps:**
  1. Concurrently call `token.cancel()` from event loop and `token.close()` from transport completion.
- **Prohibited Observable Outcome:** Race condition crashes cleanup or leaves token open.
- **Expected Fail-Closed Result:** Token state machine is thread-safe and idempotent.
- **Concrete Test Idea:** 10 threads call `cancel()` and `close()` concurrently; assert clean final state.

### ATK-FAIL-05: Chained Exceptions Leaking Reference Bytes in `__cause__`
- **ID:** `ATK-FAIL-05`
- **Entry Point:** Gate exception chaining
- **Steps:**
  1. Error occurs during encoding containing canary bytes.
  2. Gate raises `AutoReferenceRevokedError from error`.
- **Prohibited Observable Outcome:** Reference bytes leaked in exception traceback or `str(error)`.
- **Expected Fail-Closed Result:** Chained exceptions are sanitized or raised `from None`.
- **Concrete Test Idea:** Trigger encoding error with canary; assert canary absent from `repr(err)`.

---

## Class 6: Bypass

### ATK-BYP-01: Direct Read via `AutomaticReferenceImage.data` or `MaterializedReferenceImage.data`
- **ID:** `ATK-BYP-01`
- **Entry Point:** [`src/image_correction/auto_reference_access.py:AutomaticReferenceImage.data`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L67-L70) & [`MaterializedReferenceImage.data`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L111-L120)
- **Steps:**
  1. Consumer code bypasses the release gate and calls `image.data` directly.
- **Prohibited Observable Outcome:** Raw reference bytes returned without passing through the release gate.
- **Expected Fail-Closed Result:** Public `.data` property removed or strictly requires gate admission token.
- **Concrete Test Idea:** Call `image.data` without release gate; assert refusal.

### ATK-BYP-02: Direct Call to `ReferenceWireValue._resolve()`
- **ID:** `ATK-BYP-02`
- **Entry Point:** [`src/image_correction/auto_reference_access.py:ReferenceWireValue._resolve`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L208-L215)
- **Steps:**
  1. Consumer calls `wire_val._resolve()` directly outside `transport_payload`.
- **Prohibited Observable Outcome:** Base64 / data-URL string obtained without release gate.
- **Expected Fail-Closed Result:** `_resolve()` requires the gate's critical section token.
- **Concrete Test Idea:** Call `wire_val._resolve()` directly; assert `RuntimeError`.

### ATK-BYP-03: Direct Call to `store.read_auto_reference_image`
- **ID:** `ATK-BYP-03`
- **Entry Point:** [`src/image_correction/correction_jobs.py:CorrectionJobStore.read_auto_reference_image`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__auto_reference_access.py#L272)
- **Steps:**
  1. Consumer holding store and lease calls `store.read_auto_reference_image(...)`.
- **Prohibited Observable Outcome:** Direct blob read bypassing the access gate.
- **Expected Fail-Closed Result:** Store verifies caller frame or private door token.
- **Concrete Test Idea:** Directly invoke `store.read_auto_reference_image`; assert refusal.

### ATK-BYP-04: Attachment `.data` Property Bypass
- **ID:** `ATK-BYP-04`
- **Entry Point:** [`src/image_correction/qwen_client.py:InlineImageAttachment.data`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__qwen_client.py#L349-L354) & [`src/image_correction/visual_verifier.py:VisualImageAttachment.data`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/src__image_correction__visual_verifier.py#L706-L712)
- **Steps:**
  1. Consumer accesses `.data` on `InlineImageAttachment` or `VisualImageAttachment`.
- **Prohibited Observable Outcome:** Unrestricted byte extraction through attachment models.
- **Expected Fail-Closed Result:** Attachment `.data` refuses to return bytes for automatic references.
- **Concrete Test Idea:** Access `.data` on `InlineImageAttachment`; assert refusal.

### ATK-BYP-05: Fooling Structural AST / Visitor Tests via Dynamic Reflection
- **ID:** `ATK-BYP-05`
- **Entry Point:** [`tests/unit/test_auto_reference_reader_inventory.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files/tests__unit__test_auto_reference_reader_inventory.py)
- **Steps:**
  1. Code accesses `getattr(image, "_data")` or `vars(image)` or dictionary reflection.
- **Prohibited Observable Outcome:** AST reader inventory passes while bytes are extracted dynamically.
- **Expected Fail-Closed Result:** Architecture makes bytes non-existent until the release gate critical section.
- **Concrete Test Idea:** Property-based scan ensuring no byte extraction occurs outside the gate log hook.

---

## Design Pitfalls the Implementer Must Avoid

1. **Gate Checking a Copy Instead of the Transport Plan:** If the gate checks a copy of kwargs while the transport receives the original object, changes between check and call escape verification.
2. **Token Revocation Delayed Until Drain/Close:** Revoking the token only after awaiting `adapter.close()` reproduces R2-F1. Revocation must occur **synchronously inside the cancellation callback**, before any drain begins.
3. **Checking Deadline Before Encoding:** Checking deadline before base64 / data-URL encoding reproduces R2-F2. Encodings must be completed **before** the gate, and the gate checks deadline on the complete plan as the final step.
4. **Piecewise Multi-Field Checking:** Validating field 1, then doing work, then validating field 2 allows partial unwrapping or temporal drift. The entire plan must be validated **atomically in one critical section**.
5. **Reusing Tokens Across Retries:** Attempt 2 reusing Attempt 1's token bypasses admission or uses an expired deadline. Each transport retry requires an independent atomic gate pass.
6. **Confusing Dispatch Lifetime with Operation Lifetime:** Dispatch scope stays active during consumer error handling and close. An operation's admission token must be strictly bounded by that specific operation.
7. **Retaining Public Byte Accessors on Carriers:** Exposing `.data` or `_resolve()` as public methods allows any caller or helper to bypass the release gate.
8. **Swallowing BaseException:** `CancelledError`, `KeyboardInterrupt`, and `SystemExit` must not be converted to `AutoReferenceRevokedError`; they must propagate with exact types while wiping all containers.
9. **Leaving Mutable Containers Uncleared on Refusal:** If gate refuses mid-plan, any partially populated containers must be explicitly cleared (`.clear()`).
10. **Permitting Lazy SDK Serialization:** Passing generators or streams that read bytes after the gate's critical section exits allows material to leak after gate closure.

---

## Summary Status

### Current status
PRE-MORTEM COMPLETE. The attack catalogue against the Attempt 7 single release gate invariant is formulated, detailing 30 concrete attack vectors across 6 classes and 10 critical design pitfalls for the Claude Fable 5.1 implementer.

### What was already done
1. Analyzed Attempt 6a, Attempt 6a fix, Sol Round 2 review reproductions (R2-F1 and R2-F2), and PM triage leading to Attempt 7 redesign.
2. Inspected the complete delta in [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/diff.patch) and runtime code across [`src/image_correction/`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a3-a7/files).
3. Developed concrete attacks targeting concurrency, TOCTOU, binding, protocols, failure modes, and bypasses, with explicit test specifications.

### What the next agent must do
1. Implement Attempt 7 in accordance with the single release gate invariant.
2. Incorporate per-operation admission tokens with synchronous revocation on cancellation hooks before drain.
3. Position the release gate as the final critical section over pre-encoded payloads immediately preceding transport call.
4. Eliminate public `.data` and `_resolve()` bypass accessors.
5. Add regression tests covering all 30 attack vectors identified in this catalogue.

### What must not be repeated
1. Do not apply point-fixes to isolated call sites while leaving sibling consumers or retry loops open.
2. Do not check deadline before encoding operations.
3. Do not delay token invalidation until adapter draining or dispatch exit.
4. Do not evaluate multi-field plans piecewise.
5. Do not treat AST syntactic scanning as a primary runtime security boundary.

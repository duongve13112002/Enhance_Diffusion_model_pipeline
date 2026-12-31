> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Independent Review: R3-A3 Attempt 4 — Automatic Reference Retrieval

**Component Under Review:** R3-A3 Attempt 4 (`r3-a3-20261007` at `3b64212` plus diff)  
**Reviewer:** Gemini (Independent Reviewer, Single Pass)  
**Primary Focus:** Verification of the single guarded accessor invariant (`AutoReferenceUse`, `dispatch_auto_reference_use`), closure of bug class R3-SOL-F1, authority lifecycle and binding, structural test enforceability, revocation precedence, lease concurrency, and artifact integrity.

---

## 1. Executive Summary

In Round 2 of R3-A3 review, Sol identified that consumers of automatic reference image bytes could run after revocation or purge (bug class R3-SOL-F1; specifically, the visual verifier ran outside the previous lease guard, and purge reported completion while visual verification was active).

Attempt 4 fundamentally redesigns authorization around a single structural allowlist invariant:
- **Registry-Minted In-Process Authority:** `AutoReferenceUse` is instantiated only by `ReviewedExecutionRegistry.auto_reference_use`. It holds private fields for the job ID, exact frozen bundle SHA-256, expiry timestamp, monotonic clock, and the job store. It is never serialized, cannot be pickled, and is not restored across restarts.
- **Single Guarded Accessor:** `dispatch_auto_reference_use` serves as the sole gateway through which reference image bytes reach any consumer. Within `CorrectionPipeline`, `self._use` routes all calls (preflight, sent-edit planning, reference capping, prompt compilation, editor execution, technical verification, composite final verification, and visual verification) through this accessor. In route finalization, `finalize_auto_reference_result` dispatches the identity judgement as a single consumer, with per-split-call rechecks via `guarded_judge` / `use.require_current()`.
- **Pre- and Post-Call Invalidation with Error Precedence:** Every dispatch acquires a nonblocking OS descriptor lease on `auto-reference-use.lock`. Authority is checked prior to consumer invocation and immediately upon return (or error). A revocation committed during consumer execution raises `AutoReferenceRevokedError`, outranking any consumer return or internal failure. All stage evidence (candidate, technical report, visual report, composite) is dropped, returning `PipelineStatus.FAILED` with reason `auto_reference_authority_revoked`.
- **Structural Guardrails:** AST taint analysis (`TaintScan`) and exact call/route registries enforce that no code path reads automatic reference bytes without going through the accessor, backed by meta-tests that verify the AST tests fail if any consumer is unguarded or if new readers are introduced.

---

## 2. Dimension-by-Dimension Review

### Dimension 1: Guarded Accessor Coverage & Byte Read Paths
*Scope: Pipeline execution, routes, helpers, identity split calls, reply storage.*

- **Pipeline Consumer Inventory:**
  In [`correction_pipeline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__correction_pipeline.py), every consumer that can receive or process reference image bytes is dispatched via `self._use(work, consumer, *args, **kwargs)`:
  1. `CapabilityPreflight`: Dispatched in `_preflight_result` via `self._use(work, self._preflight, request)` (line 1333).
  2. `plan_sent_edit`: Dispatched in `_plan_sent_edit` via `self._use(work, plan_sent_edit, request, mask, ...)` (line 1362).
  3. `cap_request_references`: Dispatched in `_cap_references` via `self._use(work, cap_request_references, request, self._reference_cap)` (line 816).
  4. `InstructionCompiler`: Dispatched in `_run_edit` via `self._use(work, self._compiler, edit_request)` (line 861).
  5. `EditorExecutor`: Dispatched in `_run_edit` via `self._use(work, self._editor, edit_request, compiled)` (line 896).
  6. `TechnicalVerifier` (ordinary & transformed): Dispatched in `_run_edit` via `self._use(work, self._technical_verifier, request, editor_result, ...)` (lines 966, 974).
  7. `TechnicalVerifier` (composite final): Dispatched in `_verify_composite_final` via `self._use(work, self._technical_verifier, request, ...)` (line 1421), propagating `AutoReferenceRevokedError` to `_run_edit`.
  8. `VisualVerifier` (ordinary & composite): Dispatched in `_run_edit` via `self._use(work, self._visual_verifier, request, ...)` (lines 1082, 1086).

- **Non-Consumer Pipeline Steps:**
  - `_build_composite` only reads `request.source.data` and `candidate.data` alongside `mask`; it never touches `request.references` or reference image bytes.
  - `_exceeds_resolution`, `route_capability_preflight`, and `_editor_result_problem` inspect only `descriptor.size` or `reference_input_manifest(request)` (manifest of descriptor metadata), without reading `.data` bytes.
  - `_composite_precall` inspects `request.source`, `request.canvas`, `request.native_mask`, and `diagnostic_support_mask_png`, never reading reference bytes.

- **Identity Judgement & Split Calls:**
  In [`auto_reference_execution.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__auto_reference_execution.py) (`finalize_auto_reference_result`):
  - The entire `finalize_result` call is dispatched via `dispatch_auto_reference_use(use, carries_references, finalize_result, ...)`.
  - The VLM judge double/client is wrapped in `guarded_judge`, which calls `use.require_current()` before each split VLM call. If revocation committed while the overall dispatch lease was held, `use.require_current()` immediately raises `AutoReferenceRevokedError`.
  - In [`auto_reference_audit.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__auto_reference_audit.py) (`_run`), `except AutoReferenceRevokedError: raise` explicitly re-raises the error instead of treating it as a failed call or swallowing it.

- **Reply Storage:**
  Raw replies are stored via `record_replies`, which calls `registry.store_auto_reference_replies(authorization, replies)`. This executes inside `finalize_result` under the active use lease before final check. If revoked during storage, `store_auto_reference_use` post-check raises `AutoReferenceRevokedError`.

- **Route Seams:**
  In both `gemini_correction_route.py` and `openai_images_correction_route.py`, route executors obtain `prepared` and `routed` from `prepare_auto_reference_support` and hand the closures only to `CorrectionPipeline` and `finalize_auto_reference_result`. No route reads reference bytes directly outside these seams.

---

### Dimension 2: Authority Object Integrity & Lifecycle
*Scope: Forgery, serialization, cross-job reuse, restart survival, re-entrancy / nesting.*

- **Forgery Resistance:**
  - Constructing `AutoReferenceUse(store, job_id, ...)` directly requires a valid `CorrectionJobStore` instance.
  - During dispatch, `store.auto_reference_use` validates against the database:
    1. `store.auto_reference_purge_state(job_id) == "none"`.
    2. `expires_at > now()`.
    3. Exactly one `AUTO_REFERENCE_BUNDLE` artifact exists for `job_id` and matches `bundle_artifact_sha256`.
  - In runtime code, `ReviewedExecutionRegistry.auto_reference_use` is the sole callsite minting `AutoReferenceUse` (verified by AST scan in `test_automatic_references_enter_only_through_the_registered_calls`).
- **Serialization Immunity:**
  - `AutoReferenceUse` defines `__slots__ = ("_active", "_bundle_artifact_sha256", "_expires_at", "_job_id", "_now", "_store")` and contains a non-pickleable `threading.Lock`.
  - In [`support_assembly.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__support_assembly.py), `SupportAssemblyRequest.auto_reference_use` is typed `InstanceOf[AutoReferenceUse] | None`.
  - [`reviewed_authorizations.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__reviewed_authorizations.py) (`_encode_authorization`) explicitly raises `ReviewedAuthorizationError("an authorization cannot carry a route overlay")` if `auto_reference_use` is not None. In wire decoding, `_SupportWire` pins `auto_reference_use=None`.
  - In `CorrectionPipelineInput`, `_auto_reference_use` is a `PrivateAttr(None)`, which is excluded from model serialization and cannot be initialized via public kwargs.
- **Survival Across Restarts:**
  - `AutoReferenceUse` lives strictly in memory. On process termination or restart, memory state disappears.
  - A recovered job must reload materials via `ReviewedExecutionRegistry.auto_reference_material`. If the job was purged or expired, `auto_reference_material` refuses with `ReviewedAuthorizationError`.
- **Re-entrancy & Nesting:**
  - `AutoReferenceUse.dispatch` enforces `if not self._active.acquire(blocking=False): raise AutoReferenceUseNestedError("automatic reference use cannot nest")`.
  - If a second distinct `AutoReferenceUse` instance for the same job attempts concurrent dispatch, `store._auto_reference_lease` fails on `_lock_file` (nonblocking) and raises `AutoReferenceRevokedError("automatic reference use is unavailable")`. Leases never nest and never wait.
- **Cross-Job Reuse (Defense-in-Depth):**
  - On supported paths, `prepare_auto_reference_support` mints `prepared.use` using `authorization.job_id`, which matches `support.job_id`.
  - However, neither `SupportAssemblyRequest.__post_init__` nor `CorrectionPipeline._use` asserts that `auto_reference_use.job_id == self.job_id`. This is documented as a non-blocking finding (Finding 1) below.

---

### Dimension 3: Invalidation & Revocation Semantics
*Scope: Revocation before, during, and after consumer calls; outcome refusal; error precedence.*

- **Revocation Before Consumer Call:**
  - Purge state is `"started"` or `"completed"`.
  - `store.auto_reference_use` runs `check()` prior to `yield`. It detects `auto_reference_purge_state(job_id) != "none"` and raises `AutoReferenceRevokedError`.
  - The consumer is never invoked. Pipeline catches `AutoReferenceRevokedError` and returns `_revoked(work, stage, ...)`: status `FAILED`, reason `("auto_reference_authority_revoked",)`, with all intermediate reports and candidates omitted.
- **Revocation During Consumer Call:**
  - When revocation (`purge_auto_reference_images`) is triggered while a consumer holds the lease:
    1. `add_artifact` commits `AUTO_REFERENCE_PURGE` with state `"started"`.
    2. `_auto_reference_lease` fails nonblockingly because the consumer holds the descriptor lock, raising `AutoReferencePurgeError("automatic reference use is still active; retry")` (HTTP 409 in the API).
    3. The consumer call finishes.
    4. Upon consumer return: post-call `check()` in `auto_reference_use` detects `"started"` state and raises `AutoReferenceRevokedError`. Consumer output is discarded.
    5. Upon consumer error: `except Exception:` in `auto_reference_use` calls `check()`. Because purge state is `"started"`, `check()` raises `AutoReferenceRevokedError`, which replaces and outranks the consumer error.
    6. Pipeline catches `AutoReferenceRevokedError` and returns `_revoked()`.
    7. Exit from `auto_reference_use` context manager releases the OS lock, allowing subsequent purge requests or background sweeps to complete unlinking files and mark state `"completed"`.
- **Revocation After Consumer Call (Between Stages):**
  - No lease is held between stages.
  - Purge acquires the lease, unlinks reference blobs, and sets state to `"completed"`.
  - The subsequent consumer stage enters `self._use`, fails pre-call `check()`, and terminates the pipeline with `_revoked()`.
- **Acceptance Boundary Guarantees:**
  - In `CorrectionJobStore.record_candidate`, `self._auto_reference_purge_marked(connection, record.job_id)` is checked inside the SQLite write transaction; if marked, it raises `AutoReferenceRevokedError`.
  - In `transition_job`, transition to `COMPLETED` when purge is marked converts atomically to `FAILED` with reason `auto_reference_authority_revoked`.

---

### Dimension 4: Concurrency, Lease Lifecycle, & Deadlock / Leak Freedom
*Scope: Descriptor locks, nonblocking exclusion, failure/timeout/cancellation cleanup.*

- **Nonblocking Locking:**
  - In [`correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__correction_jobs.py) (`_auto_reference_lease`), `_lock_file(descriptor)` is nonblocking (delegating to platform-specific nonblocking locks in `gpu_lease.py`).
  - If already locked, it immediately raises `AutoReferencePurgeError`. It never blocks or sleeps.
  - In `AutoReferenceUse.dispatch`, `self._active.acquire(blocking=False)` is nonblocking, raising `AutoReferenceUseNestedError`.
  - Because no lock acquisition waits, deadlocks are mathematically impossible.
- **Descriptor & Lease Leak Freedom:**
  - In `_auto_reference_lease`:
    ```python
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            ...
            locked = _lock_file(descriptor)
            if not locked:
                raise AutoReferencePurgeError(...)
            ...
        except BaseException:
            os.close(descriptor)
            raise
    except OSError ...
    try:
        yield
    finally:
        try:
            try:
                _unlock_file(descriptor)
            finally:
                os.close(descriptor)
        except OSError ...
    ```
    Every acquisition path ensures that if `_lock_file` fails or raises, `descriptor` is closed immediately in `except BaseException:`.
    When locked, the outer `finally:` block executes `_unlock_file(descriptor)` followed by `os.close(descriptor)` in a nested `finally:`.
  - In `AutoReferenceUse.dispatch`:
    ```python
    if not self._active.acquire(blocking=False):
        raise AutoReferenceUseNestedError(...)
    try:
        ...
    finally:
        self._active.release()
    ```
    The thread lock release is guaranteed by `finally:`.
  - On process termination, OS kernels (Windows and Linux) automatically close open file handles and release associated file locks.

---

### Dimension 5: Structural & AST Taint Test Verification
*Scope: Pipeline AST taint scan, constructor registries, route/entry registries, meta-tests.*

- **Pipeline AST Taint Scan (`TaintScan`):**
  In [`tests/unit/test_auto_reference_use_guard.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/tests__unit__test_auto_reference_use_guard.py):
  - Tracks carriers: `EditRequest`, `CorrectionPipelineInput`, `SentEdit`, `EditorReferenceBinding`.
  - Only allowlisted attributes (`BYTE_FREE_ATTRIBUTES`) drop taint. Any access to `.references`, `.data`, or `.image` remains tainted.
  - Calling consumers outside `self._use` or calling functions with tainted parameters outside pure builtins or descriptor-only readers raises violations.
  - Directly reading `_auto_reference_use` outside `CorrectionPipeline._use` raises a violation.
  - Verified by meta-tests:
    - `test_the_scan_reports_each_unguarded_consumer`: Parametrized over all 7 consumer types (`self._visual_verifier` [2 sites], `self._technical_verifier` [3 sites], `self._editor`, `self._compiler`, `self._preflight`, `plan_sent_edit`, `cap_request_references`), using an AST transformer to remove `_use` and verifying that `_scan` catches each site.
    - `test_the_scan_reports_a_new_unguarded_read`: Injects direct byte reads or unmonitored assignments across 6 pipeline functions and verifies violation detection.
- **Constructor & Imported Readers Registries:**
  - `test_constructor_dependencies_are_classified` inspects `CorrectionPipeline.__init__` parameters and ensures any new dependency must be categorized as consumer or reference-free.
  - `test_every_imported_reader_of_a_reference_carrier_is_classified` verifies all imported functions taking carriers, asserting that `DESCRIPTOR_ONLY` functions contain no `.data` access.
- **Route-Level & Entry Registries:**
  - `test_automatic_references_enter_only_through_the_registered_calls` scans the entire `src/image_correction/` directory, confirming `AutoReferenceUse` and `prepare_auto_reference_support` are called only at registered sites.
  - `test_route_level_reference_reads_are_enumerated` checks reference-container accesses across 7 route-level modules against `ROUTE_LEVEL_SITES`.
  - `test_the_route_registry_reports_a_new_reader` verifies that injecting new reads into route modules triggers test failures.
  - `test_identity_bytes_reach_the_judge_only_through_the_accessor` verifies `dispatch_auto_reference_use` is called once in execution and that `judge` is called only inside `guarded_judge`.

---

### Dimension 6: Configuration Audit & Retained Literals
*Scope: Schema, defaults, profile invariants, literal classifications.*

- **Configuration Impact:**
  - Diff touches no configuration files (`config.py`, `configs/*.yaml`).
  - No new model variants, providers, endpoints, device settings, budgets, or defaults are introduced.
  - Tracked profiles retain `mode: off`, `synthesize_mismatch_edits: false`, and `synthesize_absent_add: false`.
- **Retained Literal Classifications:**
  - `AUTO_REFERENCE_AUTHORITY_REVOKED`: Protocol-bound constant.
  - `AutoReferenceRevokedError`, `AutoReferenceUseNestedError`: Protocol-bound store exceptions.
  - `auto-reference-use.lock`: Protocol-bound filename.
  - `0o600`: Safety-bound POSIX file mode.
  - `InstanceOf[AutoReferenceUse]`: Safety-bound schema type annotation.
  - No literal is classified as `defect`.

---

### Dimension 7: Test Suite & Mutation Verification
*Scope: Labelled doubles, regression suites, interleaving sweeps, mutants.*

- **Suite Execution & Scoping:**
  - 20 comprehensive test functions in `test_auto_reference_use_guard.py` (99 distinct collected tests), spanning unit tests, parametrized regressions, property-based tests, and HTTP ASGI tests.
  - Complete reproduction of the 16 Round 2 combinations on both ordinary and composite branches (32 tests in `test_revoked_references_never_reach_visual_verification`).
  - 32-point deterministic interleaving sweep (`test_every_revocation_point_is_refused`) rotating across selectors (`owner`, `record_ids`, `rights_policy_ids`, `blob_ids`) and operations (`ADD`, `REPLACE`).
  - Property test (`test_revocation_interleavings_never_dispatch_revoked_bytes`) using Hypothesis under CI profile.
  - Real store integration with labelled doubles (`ScriptedJudge`, `Editor`, `Visual`); no live network, GPU, or third-party provider calls.
- **Mutation Testing:**
  - 9 targeted mutants on changed lines (M1–M9) were verified killed by specific assertions:
    - M1 (visual unguarded): killed by structural scan.
    - M2 (no post-call check): killed by `active_visual` regression.
    - M3 (no failed-call check): killed by `test_a_failed_consumer_is_invalidated_by_a_revocation`.
    - M4 (busy lease not mapped): killed by `test_dispatch_never_nests_or_waits`.
    - M5 (nesting not refused): killed by `test_dispatch_never_nests_or_waits`.
    - M6 (missing authority runs): killed by `test_the_accessor_refuses_missing_or_foreign_authority`.
    - M7 (split judge unchecked): killed by `test_identity_split_calls_stop_once_a_revocation_commits`.
    - M8 (audit swallows revocation): killed by `test_lost_authority_ends_the_identity_judgement`.
    - M9 (no pre-call check): killed by `test_use_lease_coordinates_independent_store_instances`.

---

### Dimension 8: Documentation & Decision Record
*Scope: TASK_AND_REPORT.md, invariants, named limits.*

- `TASK_AND_REPORT.md` thoroughly documents Attempt 4:
  - Objective and allowlist invariant design.
  - Consumer inventory table classifying all consumers and revoked outcomes.
  - Research evidence table covering Pydantic `InstanceOf`, Python 3.12 typing, and nonblocking locking primitives.
  - Row-by-row configuration audit delta.
  - Sibling sweep across consumer timings, selectors, and structural scans.
  - Explicit documentation of named limits (planning-time audit sends pre-storage bytes; preparation/assembly read in-process before first dispatch; in-flight provider calls cannot be recalled but their returns are invalidated).

---

## 3. Detailed Findings

### Finding 1 (Non-blocking): Missing Cross-Job Authority ID Binding in `SupportAssemblyRequest` and `CorrectionPipeline._use`

- **Severity:** P2 (Non-blocking)
- **File & Line:**
  - [`files/src__image_correction__support_assembly.py:253-256`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__support_assembly.py#L253-L256)
  - [`files/src__image_correction__correction_pipeline.py:621-627`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__correction_pipeline.py#L621-L627)
  - [`files/src__image_correction__auto_reference_execution.py:146-174`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__auto_reference_execution.py#L146-L174)
- **Bug Class & Root Cause:**
  - *Class:* Authority Binding / Confused Deputy.
  - *Root Cause:* The validation checks in `SupportAssemblyRequest.__post_init__` and `dispatch_auto_reference_use` verify type correctness (`isinstance(use, AutoReferenceUse)`), but do not assert that the authority's bound `job_id` matches the request's `job_id`.
- **Sibling Sweep:**
  - Checked: `SupportAssemblyRequest.__post_init__`, `assemble_correction_pipeline_input`, `CorrectionPipelineInput`, `CorrectionPipeline._use`, `dispatch_auto_reference_use`, and `finalize_auto_reference_result`.
- **Exact Reasoning Path:**
  1. `AutoReferenceUse` binds `self._job_id`.
  2. In `SupportAssemblyRequest.__post_init__`, the code checks `if self.auto_reference_use is not None and not isinstance(self.auto_reference_use, AutoReferenceUse): raise ValueError(...)`, but does not verify `self.auto_reference_use.job_id == self.job_id`.
  3. In `CorrectionPipeline._use`, `dispatch_auto_reference_use` is called with `work._auto_reference_use` and `bool(work.auto_reference_assignments)`. It does not verify `work._auto_reference_use.job_id == work.job_id`.
  4. On all supported paths in the repository, `prepare_auto_reference_support` mints `prepared.use` from `authorization.job_id`, matching `support.job_id`. Thus, no mismatched authority occurs in normal execution.
  5. However, if a caller constructs `SupportAssemblyRequest(job_id="job-B", ..., auto_reference_use=use_A)` where `use_A` was minted for `job-A`, the dispatch would acquire `job-A`'s descriptor lease and verify `job-A`'s purge state, rather than `job-B`'s.
- **Observed vs. Expected Result:**
  - *Observed:* A foreign `AutoReferenceUse` belonging to another job is accepted if passed to `SupportAssemblyRequest` or `CorrectionPipeline._use`.
  - *Expected:* The accessor and request constructor reject any authority whose `job_id` does not match the carrying request/job ID.
- **Minimal Fix:**
  In [`support_assembly.py:256`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__support_assembly.py#L256):
  ```python
  if self.auto_reference_use is not None:
      if not isinstance(self.auto_reference_use, AutoReferenceUse):
          raise ValueError("support automatic reference use authority is invalid")
      if self.auto_reference_use.job_id != self.job_id:
          raise ValueError("support automatic reference use authority belongs to another job")
  ```
  And in [`correction_pipeline.py:623`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__correction_pipeline.py#L623):
  ```python
  if work._auto_reference_use is not None and work._auto_reference_use.job_id != work.job_id:
      raise AutoReferenceRevokedError("automatic reference use authority belongs to another job")
  ```

---

### Finding 2 (Non-blocking): Inconsistent Exception Type on Missing Authority in `finalize_auto_reference_result`

- **Severity:** P3 (Non-blocking)
- **File & Line:** [`files/src__image_correction__auto_reference_execution.py:145-146`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__auto_reference_execution.py#L145-L146)
- **Bug Class & Root Cause:**
  - *Class:* Exception Type Inconsistency.
  - *Root Cause:* `finalize_auto_reference_result` raises `AutoReferenceIntegrityError` (a `ValueError` subclass) when `carries_references and use is None`, whereas `dispatch_auto_reference_use` and `CorrectionPipeline` raise `AutoReferenceRevokedError` (a `CorrectionJobStoreError` subclass).
- **Sibling Sweep:**
  - Checked: `dispatch_auto_reference_use` in `correction_jobs.py` (raises `AutoReferenceRevokedError`), `CorrectionPipeline._use` (propagates `AutoReferenceRevokedError`).
- **Exact Reasoning Path:**
  1. If `carries_references` is True and `use is None`, `finalize_auto_reference_result` raises `AutoReferenceIntegrityError("automatic references require current use authority")`.
  2. If the check were omitted, `dispatch_auto_reference_use` would immediately raise `AutoReferenceRevokedError("automatic reference use authority is missing")`.
  3. While both fail closed, raising `AutoReferenceRevokedError` aligns error reporting with the rest of the guarded accessor subsystem.
- **Observed vs. Expected Result:**
  - *Observed:* Raises `AutoReferenceIntegrityError`.
  - *Expected:* Raises `AutoReferenceRevokedError` for consistency with `dispatch_auto_reference_use`.
- **Minimal Fix:**
  In [`auto_reference_execution.py:146`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a4-g/files/src__image_correction__auto_reference_execution.py#L146):
  ```python
  if carries_references and use is None:
      raise AutoReferenceRevokedError("automatic reference use authority is missing")
  ```

---

## 4. Coverage Table

| Dimension | Evaluated Status | Summary / Observations |
|---|---|---|
| **1. Guarded Accessor Coverage** | **PASSED** | All 8 pipeline consumers, sent-edit planning, reference capping, and identity split calls route exclusively through `_use` / `dispatch_auto_reference_use`. Non-consumers touch descriptors or source/mask only. |
| **2. Authority Object Integrity** | **PASSED** | Unforgeable against store state, unpickleable, never serialized, stripped by authorization encoders, dropped by public model rebuilds, cannot survive restarts, and strictly non-reentrant. (Finding 1 notes cross-job binding improvement). |
| **3. Invalidation & Revocation** | **PASSED** | Revocation before, during, or after any consumer stage immediately produces `PipelineStatus.FAILED` (`auto_reference_authority_revoked`). All evidence is dropped. Revocation outranks consumer exceptions. Purge returns HTTP 409 while active. |
| **4. Concurrency & Deadlock Freedom** | **PASSED** | All locks (`_active` threading lock and `_lock_file` descriptor lock) are strictly nonblocking. No deadlocks possible. Descriptors and locks reliably released in nested `finally:` blocks. |
| **5. Structural Tests & AST Scan** | **PASSED** | `TaintScan` and registry tests detect and fail on any unguarded reader, verified by meta-tests that strip `_use` or inject unmonitored reads. |
| **6. Configuration Audit** | **PASSED** | Zero configuration changes or profile edits. Retained literals are properly classified as protocol-bound, safety-bound, or test-only. |
| **7. Test Suite & Mutation Verification** | **PASSED** | 99 unit/property/ASGI tests in `test_auto_reference_use_guard.py`; 16 reproduced Round 2 combinations tested on both branches; 32-point sweep; 9/9 targeted mutants killed. |
| **8. Documentation & Decision Records** | **PASSED** | Task handoff, consumer inventory, research evidence, and named limits are fully updated and accurate in `TASK_AND_REPORT.md`. |

---

## 5. Review Verdict

Under the governing project rules, only a concrete wrong outcome blocks release (use of revoked bytes, kept output after revocation, wrong authorization on a supported path, data loss, false success, or crash on a supported path). No such defect exists in this implementation: all consumers are strictly guarded, revoked attempts fail closed with evidence dropped, and the structural verification prevents unguarded regressions.

VERDICT: **READY**


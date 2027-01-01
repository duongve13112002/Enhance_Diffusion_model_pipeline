> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Attack Catalogue: GEN-CORRECT (Task 11)

**Document:** `out/premortem.md`  
**Date:** 2026-10-10  
**Analyst:** Independent Pre-Mortem Analyst (external model family review, decision 130)  
**Target Specification:**
- [notes/GEN_PIPELINE_TASK_SPLIT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/notes/GEN_PIPELINE_TASK_SPLIT.md) Task 11 (`GEN-CORRECT`, wave 5)
- [notes/N078-generation-pipeline-design.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/notes/N078-generation-pipeline-design.md) (sections 1, 3.7, 4, 5, 6, 7)
**Primary Sources Inspected:**
- [`src/image_correction/correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs.py)
- [`src/image_correction/correction_jobs_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs_api.py)
- [`src/image_correction/auto_reference_stage.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_stage.py)
- [`src/image_correction/knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/knowledge_auto_bundles.py)
- [`src/image_correction/auto_reference_client.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_client.py)
- [`src/image_correction/generation_planning.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/generation_planning.py)
- [`src/image_correction/generation_references.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/generation_references.py)
- Additional referenced modules: [`src/image_correction/correction_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_runtime.py), [`src/image_correction/correction_gate.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_gate.py), [`src/image_correction/reference_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/reference_bundles.py)

---

## 0. User Words & Acceptance Context

The user's exact checked requirement (Quote Q-3, [notes/N078-generation-pipeline-design.md:13](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/notes/N078-generation-pipeline-design.md#L13)):
> *"Có nha nhưng tui cần chạy thử alone trước ra ảnh như thế nào và sau khi thêm edititing nó có ok ko nha (có option chọn nha)"*

This establishes three non-negotiable operational requirements:
1. **Re-use without re-retrieval:** Correction must consume the *same* frozen reference bundle and the *original* requirement ledger from the generation phase. Under no circumstances may correction invoke retrieval again.
2. **Dual-output retention:** The generation-only candidate image and its audit verdict must *always* be retained and returned beside the corrected output.
3. **Execution policy:** Triggering editing is an option (`correct_when: not_passed | always`, with default `not_passed` proposed by the PM pending user review).

---

## 1. Current Code Path for References and the Ledger in a Correction Job

A standalone correction job executes through the following specific code paths:

### 1.1 Ingress and Job Envelope Submission
- **File & Line:** [`src/image_correction/correction_jobs_api.py:64-71`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs_api.py#L64-L71), [`correction_jobs_api.py:293-332`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs_api.py#L293-L332)
- **Path details:**
  - Client submits `CorrectionJobSubmissionEnvelope` containing `request` (`CorrectionRequest`), optional `reference_bundle: FrozenReferenceBundle | None` (curator bundle, schema 0.6), `source_media_type`, and `idempotency_key`. Notice that currently, the envelope has no field for an in-process pre-existing `RequirementLedger` or an automatic `AutoReferenceBundle`.
  - `DurableCorrectionDispatcher.submit` validates admission against dispatcher capacity (`self._capacity = max_concurrent_jobs + max_queue_jobs`, line 281, 311).
  - Submits to `self._runtime.submit` on a worker thread (line 314-323) which creates the durable SQLite record in `correction_jobs` and stores `CorrectionArtifactKind.REQUEST` and `CorrectionArtifactKind.SOURCE_IMAGE`.
  - If queued, calls `await self._start_planning_locked(submission, source)` (line 331).

### 1.2 Planning Dispatch and Gate Invocation
- **File & Line:** [`src/image_correction/correction_jobs_api.py:551-575`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs_api.py#L551-L575), [`correction_jobs_api.py:576-597`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs_api.py#L576-L597)
- **Path details:**
  - `_start_planning_locked` calls `self._planning_factory(submission, source)` to construct `CorrectionGateInvocation` (line 559).
  - Dispatches `self._plan_then_authorize(submission, invocation)`, which calls `self._runtime.execute_planning(submission, invocation)` (line 587).

### 1.3 Durable Runtime Planning Execution
- **File & Line:** [`src/image_correction/correction_runtime.py:928-1072`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_runtime.py#L928-L1072)
- **Path details:**
  - Validates `invocation.request == submission.planning_request` (line 940).
  - Acquires `self._planning_slots` semaphore and transitions job from `QUEUED` to `PLANNING` in SQLite via `_begin_planning` (lines 986-989, 1074-1104).
  - Dispatches `self._requirements.coordinator.run(invocation)` as an asyncio task with `planning_timeout_seconds` (line 1016).

### 1.4 Ledger Generation via Requirement Planner
- **File & Line:** [`src/image_correction/correction_gate.py:209-211`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_gate.py#L209-L211), [`correction_gate.py:242-269`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_gate.py#L242-L269)
- **Path details:**
  - `CorrectionGateInvocation.__post_init__` explicitly asserts `if self.audit.trusted_requirement_ledger is not None: raise ValueError("gate owns the audit requirement ledger binding")` (line 209-210).
  - `RequirementAuditCoordinator.run` calls `planned = await self._planner.plan(invocation.planning)` (line 248), executing a VLM planner service call on the input prompt to construct a fresh `RequirementLedger`.
  - Verifies `planned.decision is PlannerServiceDecision.COMPLETE`, `ledger.status is LedgerStatus.COMPLETE`, and `ledger.coverage_verdict is CoverageVerdict.TRUSTED` (lines 252-257).
  - Binds newly planned ledger into audit: `bound_audit = replace(invocation.audit, trusted_requirement_ledger=ledger)` (line 270).
  - Executes Qwen auditor via `self._auditor.audit(bound_audit)` (line 272) and reconciles plan: `reconciliation = reconcile_audit_plan(ledger, execution.plan)` (line 308).

### 1.5 Automatic Reference Retrieval Stage Execution
- **File & Line:** [`src/image_correction/correction_gate.py:317`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_gate.py#L317), [`correction_gate.py:414`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_gate.py#L414), [`correction_gate.py:553-605`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_gate.py#L553-L605)
- **Path details:**
  - `_run_auto_references` runs `self._auto_references.run(...)` on a worker thread (`asyncio.to_thread`, line 572).
  - Evaluates `explicit_references=bool(request.explicit_reference_ids or invocation.audit.reference_images or invocation.curator_reference_bundle)` (lines 579-583).
- **File & Line:** [`src/image_correction/auto_reference_stage.py:166-210`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_stage.py#L166-L210), [`auto_reference_stage.py:394-431`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_stage.py#L394-L431)
  - `AutoReferenceStage.run` checks `explicit_references` (line 179). If false, it calls `extract_reference_keywords(ledger, plan, original=original, ...)` (lines 189-195).
  - If keywords are requested, it executes `retrieved, failure = self._retrieve(request, ledger, requested, cancelled)` (line 210).
  - In `_retrieve` (lines 401-430), it builds `AutoBundleRequest(request_version="auto-bundle-request-v1", job_id=request.request_id, ledger_sha256=ledger.sha256, destination="local", keywords=...)`.
  - Instantiates `client = self._client_factory()` and calls `client.retrieve(bundle_request, now=self._clock(), cancelled=cancelled)` (line 426).

### 1.6 Knowledge HTTP Client Retrieval and Verification
- **File & Line:** [`src/image_correction/auto_reference_client.py:149-160`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_client.py#L149-L160), [`auto_reference_client.py:546-576`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_client.py#L546-L576)
- **Path details:**
  - `AutoReferenceKnowledgeClient.retrieve` issues HTTP `POST /knowledge-v1/auto-bundles` authenticated with Bearer key for `SERVICE_PRINCIPAL_ID = "correction_retrieval"`.
  - Downloads member blobs with `GET /knowledge-v1/auto-bundles/{bundle_id}/blobs/{blob_id}`.
  - Verifies bundle binding via `_verify_binding`: checks `bundle.owner_principal == principal_id`, `bundle.job_id == request.job_id`, `bundle.ledger_sha256 == request.ledger_sha256`, `bundle.request_sha256 == expected_request_sha256`, and `bundle.expires_at > now` (lines 555-575).
- **File & Line:** [`src/image_correction/auto_reference_stage.py:232-344`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_stage.py#L232-L344)
  - Audits matched references against source image with Qwen (`run_reference_audit`, line 251).
  - Synthesizes edits via `plan_reference_edits` (line 296).
  - Returns `AutoReferenceStageResult` containing `evidence: AutoReferenceEvidence`, `bundle_bytes`, member `blobs`, and replies.

### 1.7 Durable Evidence Persistence and Reference Leased Use
- **File & Line:** [`src/image_correction/correction_runtime.py:1131-1190`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_runtime.py#L1131-L1190)
  - `_persist_planning_outcome` persists `CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE` and member `AUTO_REFERENCE_IMAGE` artifacts into SQLite store (lines 1144-1165).
  - Persists `CorrectionArtifactKind.PLANNING_EVIDENCE` or `PLAN_REVIEW_BUNDLE`.
  - Transitions job to `AWAITING_PLAN_REVIEW`.
- **File & Line:** [`src/image_correction/correction_jobs.py:4140-4246`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs.py#L4140-L4246), [`correction_jobs.py:2523-2564`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs.py#L2523-L2564)
  - Downstream editor accesses reference images strictly through `dispatch_auto_reference_use` and `AutoReferenceUse` lease granted by `ReviewedExecutionRegistry`.
  - When job reaches a terminal state, `_purge_auto_references_at_job_end` purges stored auto-reference images from the job directory (line 2554).

---

## 2. Hook Points for a Pre-Frozen Bundle and a Prior Ledger

To satisfy Task 11 (`GEN-CORRECT`), the pipeline must bypass re-planning and re-retrieval. Five hook points are identified:

### Hook Point 1: In-Process Submission Interface
- **Target File & Context:** [`src/image_correction/correction_jobs_api.py:64-71`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs_api.py#L64-L71), [`correction_jobs_api.py:293-332`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs_api.py#L293-L332)
- **Current Barrier:** `CorrectionJobSubmissionEnvelope` only accepts `request` and curator `reference_bundle: FrozenReferenceBundle | None`. There is no field for an in-process pre-existing `RequirementLedger` or a pre-frozen `AutoReferenceBundle` / `GenerationReferenceBundle`.
- **Required Hook:**
  - Either extend `CorrectionJobSubmissionEnvelope` with optional fields:
    `prior_ledger: RequirementLedger | None = None` and `pre_frozen_bundle: AutoReferenceBundle | None = None` (with member blobs mapping),
    OR provide a dedicated internal dispatcher method `submit_in_process(...)` that accepts `prior_ledger` and `pre_frozen_bundle_material: GenerationBundleMaterial | None`.
  - Ensure idempotency and conflict checks compare `request_sha256` and actor identity without requiring HTTP multipart round-tripping.

### Hook Point 2: Gate Invocation and Planner Bypass
- **Target File & Context:** [`src/image_correction/correction_gate.py:186-212`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_gate.py#L186-L212), [`correction_gate.py:242-270`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_gate.py#L242-L270)
- **Current Barrier:** `CorrectionGateInvocation.__post_init__` strictly raises `ValueError("gate owns the audit requirement ledger binding")` if `invocation.audit.trusted_requirement_ledger` is not None (lines 209-210), and `RequirementAuditCoordinator.run` unconditionally awaits `self._planner.plan(invocation.planning)` (line 248).
- **Required Hook:**
  - Add optional `prior_ledger: RequirementLedger | None` to `CorrectionGateInvocation`.
  - In `RequirementAuditCoordinator.run`:
    ```python
    if invocation.prior_ledger is not None:
        ledger = invocation.prior_ledger
        if not is_trusted_generation_ledger(ledger):
            return _blocked(invocation.request.request_id, "prior_ledger_untrusted", ledger=ledger)
        if ledger.original_prompt_sha256 != hashlib.sha256(invocation.request.original_prompt.encode("utf-8")).hexdigest():
            return _blocked(invocation.request.request_id, "prior_ledger_prompt_mismatch", ledger=ledger)
    else:
        planned = await self._planner.plan(invocation.planning)
        ledger = planned.ledger
    ```
  - This eliminates the second VLM planner call, guaranteeing that zero planner calls are made during correction.

### Hook Point 3: Pre-Frozen Bundle Intake in `AutoReferenceStage`
- **Target File & Context:** [`src/image_correction/auto_reference_stage.py:166-211`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_stage.py#L166-L211), [`auto_reference_stage.py:394-431`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_stage.py#L394-L431)
- **Current Barrier:** If `explicit_references` is false, `AutoReferenceStage.run` unconditionally calls `self._retrieve(...)` (line 210), which issues network HTTP calls.
- **Required Hook:**
  - Add `pre_frozen_bundle: RetrievedBundle | bytes | None = None` parameter to `AutoReferenceStage.run`.
  - If `pre_frozen_bundle` is provided:
    - Parse bundle bytes using `parse_stored_bundle(bundle_bytes)` ([`auto_reference_client.py:540`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_client.py#L540)).
    - Verify binding using `_verify_binding` ([`auto_reference_client.py:546-576`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_client.py#L546-L576)) against the generation request, checking query texts, stated facets, `ledger_sha256`, and expiry (`bundle.expires_at > clock()`).
    - Permit `principal_id` to be `generation_retrieval` (or pass the generation principal).
    - If bundle is expired (`bundle.expires_at <= clock()`), set `failure = "bundle_expired"`, resolve affected keywords as text-only, and record cap reason `bundle_expired` without calling `retrieve`.
    - Never call `self._retrieve` or `client.retrieve`.

### Hook Point 4: Generation Pipeline Stage 6 Orchestration
- **Target File & Context:** `src/image_correction/generation_pipeline.py` (orchestrator, Task 10/11)
- **Current Barrier:** Task 10 stage machine must transition into Stage 6 (CORRECT) and cleanly pass Stage 1 and Stage 2 memory artifacts.
- **Required Hook:**
  - Stage 6 executes if and only if `correction.mode == "after_generation"` AND policy condition is met:
    - If `correct_when == "not_passed"`, execute if and only if best candidate's verdict != `passed`.
    - If `correct_when == "always"`, execute unconditionally.
  - Takes `selected_candidate.bytes`, original prompt, Stage 1 `RequirementLedger`, and Stage 2 `GenerationReferenceBundle` + blobs.
  - Injects into correction dispatcher, collects corrected candidate and verdict, and bundles both `generation` and `correction` results into the job output.

### Hook Point 5: Artifact Retention and Purge Isolation
- **Target File & Context:** [`src/image_correction/correction_jobs.py:2523-2564`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs.py#L2523-L2564)
- **Current Barrier:** `_purge_auto_references_at_job_end` unconditionally purges `AUTO_REFERENCE_IMAGE` artifacts when a job finishes. If the correction job uses the parent generation job's artifact directory or is executed as a child job, the purge might delete generation references prematurely before dual-output packaging.
- **Required Hook:**
  - Protect reference assets under `retain_placement_parent_references` or a generation-hold lease until the entire generation-then-correct job is delivered.

---

## 3. Master Fail-Closed Allowlist Invariant

> **GEN-CORRECT Master Fail-Closed Invariant (Allowlist):**
> A generate-then-correct job execution is admitted, progresses, and succeeds if and only if all of the following conditions hold simultaneously across every lifecycle transition:
> 1. **Original Ledger Invariance:** The correction phase evaluates strictly against the original trusted `RequirementLedger` produced in Stage 1 of the generation job (`is_trusted_generation_ledger(ledger) == True`, [`src/image_correction/generation_planning.py:25-39`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/generation_planning.py#L25-L39)), with `ledger.original_prompt_sha256 == hashlib.sha256(original_prompt_bytes).hexdigest()`. Exactly zero secondary planner VLM calls are dispatched, and zero requirements are added, removed, re-weighted, or re-interpreted.
> 2. **Pre-Frozen Bundle Re-use with Zero Retrieval:** The correction phase consumes strictly the pre-frozen bundle and member blobs produced in Stage 2 of the generation job (`bundle.bundle_id == gen_job.bundle_id`, `bundle.bundle_sha256 == gen_job.bundle_sha256`). Under no circumstances is `AutoReferenceKnowledgeClient.retrieve` or any network retrieval call invoked in correction (`retrieve_call_count == 0`, verified by spy).
> 3. **Cryptographic Candidate-to-Source Byte Binding:** The image bytes supplied as `source` to the correction phase match bit-for-bit the selected candidate bytes from Stage 5 (`hashlib.sha256(source_bytes).hexdigest() == selected_candidate.descriptor.sha256`). Exactly zero re-compression, transcoding, resizing, or candidate substitution is permitted before correction ingress.
> 4. **Temporal Horizon & Fail-Closed Expiry:** The pre-frozen bundle's rights expiration strictly exceeds the correction execution horizon (`bundle.expires_at > evaluated_at`). If the bundle expires between generation and correction, the correction phase must fail closed to text-only execution for affected keywords with `cap_reason = "bundle_expired"`, outcome capped at `NEEDS_REVIEW`, and zero network re-retrieval attempts.
> 5. **Dual-Output Inalienable Retention:** The generation-only candidate image, its SHA-256 digest, and its automated verification verdict are immutably preserved and returned beside the corrected output in the final API response (`result.generation` and `result.correction`). If correction fails, times out, is cancelled, or produces an unverified candidate, the generation output is never dropped, overwritten, or withheld.
> 6. **Strict Policy Gating (`correct_when`):** The correction phase is triggered if and only if `correction.mode == "after_generation"` and the policy condition is met: under `correct_when: not_passed`, correction runs if and only if the generation verdict is not `passed`; under `correct_when: always`, correction runs unconditionally. Any unverified or invalid policy literal fails closed at admission.
> 7. **Isolated GPU Lease & Concurrency Lifecycle:** All GPU leases acquired for correction (`GpuLease`) are isolated, bounded, and unconditionally released on exit, timeout, or cancellation (`gpu_lease.release()`, `idle_grace 0`), preventing deadlock, resource starvation, or cross-job interference with the generation pipeline.
> 
> Any deviation, hash mismatch, expiry violation, or unhandled exception must immediately trigger fail-closed cleanup, release all held leases, record the exact failure cause in durable evidence, and return the generation-only candidate beside the failure record.

---

## 4. Attack Catalogue

### 4.1 Identity and Binding Attacks

#### `ATK-COR-BIND-01`: Pre-Frozen Bundle ID or Digest Swapped Before Correction Ingress
- **Class:** Identity and binding
- **Concrete Input / Scenario:**
  Generation job completes Stage 2 with bundle $B_1$ (`sha256 = aaaa...`).
  Due to an in-process state corruption or malicious concurrent injection, the envelope passed to `correction_jobs_api.py:293` carries bundle $B_2$ (`sha256 = bbbb...`) from another user or request.
- **Expected Fail-Closed Result:**
  Ingress binding validation verifies `bundle.bundle_sha256 == generation_job.reference_bundle_sha256`.
  Mismatched bundle is rejected with `CorrectionJobConflictError("pre_frozen_bundle_digest_mismatch")`.
  Correction phase aborts immediately; generation candidate is returned as the sole output with error logged.
- **Tracked Test:**
  `test_correction_rejects_swapped_bundle_digest()`: Submit correction handoff with bundle SHA-256 differing from generation job record. Assert immediate rejection with conflict error and zero editor calls.
- **Severity Guess:** P0

#### `ATK-COR-BIND-02`: Bundle Bound to Foreign Request ID or Unauthorized Principal
- **Class:** Identity and binding
- **Concrete Input / Scenario:**
  Generation job `gen-100` retrieves bundle $B$ under principal `generation_retrieval`.
  When dispatched to correction job `cor-200`, `auto_reference_client._verify_binding` executes:
  `bundle.owner_principal != principal_id or bundle.job_id != request.job_id`.
  If correction expects `owner_principal == "correction_retrieval"` or `bundle.job_id == "cor-200"`:
  - If unhandled, it crashes with `bundle_binding_mismatch`.
  - Conversely, if checks are naively disabled, an attacker can pass a bundle created for another tenant or job `gen-foreign`.
- **Expected Fail-Closed Result:**
  `_verify_binding` in correction must verify that the bundle is bound to the parent generation job (`bundle.job_id == generation_job.job_id`) and owned by an authorized protocol principal (`bundle.owner_principal == "generation_retrieval"`).
  A foreign bundle is rejected with `AutoReferenceClientError("bundle_binding_mismatch")`.
- **Tracked Test:**
  `test_correction_verifies_bundle_parent_job_and_principal_binding()`: Pass a bundle whose `job_id` belongs to another generation request. Assert refusal with `bundle_binding_mismatch`.
- **Severity Guess:** P0

#### `ATK-COR-BIND-03`: Prior Ledger Digest Mismatch Against Original Generation Prompt
- **Class:** Identity and binding
- **Concrete Input / Scenario:**
  Generation job planned prompt $P_1$ yielding ledger $L_1$ (`original_prompt_sha256 = hash(P_1)`).
  In-process submission to correction passes modified ledger $L_2$ (e.g. relaxed requirements or dropped negative items).
- **Expected Fail-Closed Result:**
  Correction gate checks `ledger.original_prompt_sha256 == hashlib.sha256(original_prompt_bytes).hexdigest()`.
  Mismatched ledger is rejected with `CorrectionRuntimeError("prior_ledger_prompt_mismatch")`.
  Correction is refused; original generation output is returned.
- **Tracked Test:**
  `test_correction_rejects_mismatched_prior_ledger_digest()`: Supply a prior ledger whose `original_prompt_sha256` does not match the generation job's original prompt bytes. Assert gate refusal and zero editor calls.
- **Severity Guess:** P0

#### `ATK-COR-BIND-04`: Selected Candidate Image Bytes Differing from Correction Input Source
- **Class:** Identity and binding
- **Concrete Input / Scenario:**
  Stage 5 ranks candidates and selects Candidate 0 (`descriptor.sha256 = 1111...`).
  During handoff to correction, image bytes are re-compressed with PIL (altering PNG chunk compression) or swapped with Candidate 1 (`descriptor.sha256 = 2222...`).
- **Expected Fail-Closed Result:**
  `correction_jobs_api.submit` or orchestrator asserts:
  `hashlib.sha256(source_bytes).hexdigest() == selected_candidate.descriptor.sha256`.
  Byte mismatch raises `CorrectionRuntimeError("source_byte_hash_mismatch")`.
  Correction is refused; Candidate 0 is returned unedited.
- **Tracked Test:**
  `test_correction_verifies_source_bytes_match_selected_candidate_digest()`: Pass source bytes differing by 1 byte from the selected candidate's descriptor hash. Assert admission refusal.
- **Severity Guess:** P0

---

### 4.2 Expiry and Clock Attacks

#### `ATK-COR-EXP-01`: Frozen Bundle Expires Between Generation and Correction Execution
- **Class:** Expiry and clock
- **Concrete Input / Scenario:**
  Bundle was retrieved at $T_0$ with `expires_at = T_0 + 30s`.
  Generation takes 25s; candidate verification takes 6s.
  When Stage 6 (CORRECT) begins at $T_0 + 31s$, `bundle.expires_at <= clock()`.
- **Expected Fail-Closed Result:**
  `auto_reference_stage` pre-frozen bundle validator evaluates `bundle.expires_at <= now`.
  It must NOT raise an unhandled exception or crash the job.
  Per [notes/N078-generation-pipeline-design.md:167, 238](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/notes/N078-generation-pipeline-design.md#L167): affected keywords are resolved as text-only with `cap_reason = "bundle_expired"`, correction proceeds without references, and outcome is capped at `NEEDS_REVIEW`.
  Generation output is returned intact beside the capped correction output.
- **Tracked Test:**
  `test_bundle_expired_between_stages_degrades_to_text_only_with_cap()`: Set bundle `expires_at` in the past before correction stage runs. Assert `client.retrieve` is not called, editor runs text-only, correction outcome carries `bundle_expired` cap, and generation output is retained.
- **Severity Guess:** P1

#### `ATK-COR-EXP-02`: Offset-Naive or Desynchronized Clock in Expiry Evaluation
- **Class:** Expiry and clock
- **Concrete Input / Scenario:**
  Correction stage uses `clock = datetime.now` (offset-naive system local time, UTC+7), while `bundle.expires_at` is timezone-aware UTC (`datetime.now(UTC)`).
  Python evaluates `bundle.expires_at <= clock()`.
- **Expected Fail-Closed Result:**
  Without strict UTC normalization, Python raises `TypeError: can't compare offset-naive and offset-aware datetimes`, crashing the correction runner.
  Clock implementation must enforce timezone-aware UTC ([`correction_jobs.py:4514-4519`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs.py#L4514-L4519), `_validate_time`), guaranteeing monotonic, comparable time evaluation across platforms.
- **Tracked Test:**
  `test_bundle_expiry_check_strictly_requires_utc_clock()`: Inject an offset-naive clock into `AutoReferenceStage`. Assert validation error is raised during initialization or normalized safely to UTC.
- **Severity Guess:** P2

---

### 4.3 Retrieval Spy Attacks

#### `ATK-COR-SPY-01`: Direct HTTP Call to `AutoReferenceKnowledgeClient.retrieve` in Correction
- **Class:** Retrieval spies
- **Concrete Input / Scenario:**
  Correction job is submitted with `pre_frozen_bundle`.
  Due to a missing branch in `auto_reference_stage.py:210`, the stage enters `self._retrieve(request, ledger, requested, cancelled)` and calls `client.retrieve(bundle_request)`.
- **Expected Fail-Closed Result:**
  The pre-frozen bundle hook must completely bypass `self._retrieve`.
  A mock/spy wrapping `AutoReferenceKnowledgeClient.retrieve` must record exactly 0 calls (`spy.assert_not_called()`).
- **Tracked Test:**
  `test_generate_then_correct_never_calls_retrieve()`: Run complete generate-then-correct workflow with a mock knowledge client. Assert `client.retrieve.call_count == 0` during the correction stage.
- **Severity Guess:** P0

#### `ATK-COR-SPY-02`: Secondary Planner VLM Call Dispatched in Correction Gate
- **Class:** Retrieval spies
- **Concrete Input / Scenario:**
  In `correction_gate.py:248`, `self._planner.plan(invocation.planning)` is called unconditionally if `invocation.planning` is populated.
  If the implementer leaves this call in place, the VLM planner executes a second time on the source image.
- **Expected Fail-Closed Result:**
  Prior ledger hook in `RequirementAuditCoordinator.run` intercepts execution before `self._planner.plan`.
  A spy on `RequirementPlannerService.plan` asserts that exactly 1 planner call occurred during generation (Stage 1) and 0 planner calls occur during correction (Stage 6).
- **Tracked Test:**
  `test_correction_phase_never_calls_planner_service()`: Run generate-then-correct pipeline with planner spy. Assert total planner calls across entire job equals exactly 1.
- **Severity Guess:** P0

#### `ATK-COR-SPY-03`: Out-of-Band Blob Re-Download via HTTP
- **Class:** Retrieval spies
- **Concrete Input / Scenario:**
  Bundle metadata is reused, but member reference image blobs are re-downloaded via `GET /knowledge-v1/auto-bundles/{id}/blobs/{blob_id}` because in-memory blob dictionaries were dropped.
- **Expected Fail-Closed Result:**
  Blobs must be passed directly in-memory via `GenerationBundleMaterial.blobs` or loaded from durable SQLite artifacts (`CorrectionArtifactKind.AUTO_REFERENCE_IMAGE`).
  Zero HTTP network requests are made (`httpx.Client` opened 0 times).
- **Tracked Test:**
  `test_correction_reuses_in_memory_blobs_without_http_calls()`: Run generate-then-correct with network transport completely disabled/blocked during Stage 6. Assert correction accesses blobs from memory/store and completes successfully.
- **Severity Guess:** P1

---

### 4.4 Negation and Quantity Carried from the Original Ledger

#### `ATK-COR-NEG-01`: Negative Requirements in Original Ledger Inverted or Dropped During Correction
- **Class:** Negation and quantity carried from original ledger
- **Concrete Input / Scenario:**
  User prompt: `"A pristine kitchen counter with no dirty dishes and no sponges"`.
  Original ledger has NEGATIVE requirement `sponges` (`RequirementKind.NEGATIVE`).
  In Stage 6, correction inpainting edits the counter. The inpainting model adds a sponge near the faucet.
- **Expected Fail-Closed Result:**
  Reconciliation and observation verification evaluate against the original ledger where `sponges` is `RequirementKind.NEGATIVE`.
  The verifier evaluates VLM answer `"no - forbidden item present"` -> `RequirementStatus.VIOLATED` ([`src/image_correction/observation_verify.py:44`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/observation_verify.py#L44)).
  Correction candidate is marked `not_passed` / `needs_review`.
  Generation candidate is returned beside it with its own verdict.
- **Tracked Test:**
  `test_correction_maintains_negative_requirement_invariance_from_original_ledger()`: Pass prompt with negative requirement. Inject sponge into corrected image. Assert verification against original ledger flags `VIOLATED` and correction candidate is rejected.
- **Severity Guess:** P0

#### `ATK-COR-NEG-02`: Quantity / Count Constraints in Original Ledger Diluted in Inpainting
- **Class:** Negation and quantity carried from original ledger
- **Concrete Input / Scenario:**
  User prompt: `"Two ceramic coffee mugs on a desk"`.
  Original ledger specifies COUNT = 2.
  Generation candidate produces 1 mug (verdict: `not_passed`, triggering correction).
  Inpainting adds mugs but generates 4 mugs.
- **Expected Fail-Closed Result:**
  Observation verifier evaluates count against original ledger requirement: `"no - shown but different"` -> `RequirementStatus.VIOLATED`.
  Correction candidate fails verification and is marked `not_passed`.
  Both the generation output (1 mug, `not_passed`) and correction output (4 mugs, `not_passed`) are returned honestly without false pass.
- **Tracked Test:**
  `test_correction_verifies_count_quantifiers_from_original_ledger()`: Verify corrected image showing 4 items against original ledger requiring 2. Assert `RequirementStatus.VIOLATED` and verdict `not_passed`.
- **Severity Guess:** P1

---

### 4.5 Concurrency and Lifecycle Attacks

#### `ATK-COR-LIFE-01`: Correction Job Cancelled While Generation Output Must Still Be Delivered
- **Class:** Concurrency and lifecycle
- **Concrete Input / Scenario:**
  Generation succeeded; Candidate 0 passed.
  Stage 6 (CORRECT) is executing inpainting via Diffusers.
  User sends `POST /v1/generation/jobs/{id}/cancel` or job deadline expires.
- **Expected Fail-Closed Result:**
  Correction task receives cancellation, terminates gracefully at stage boundary, and releases GPU lease.
  Job state transitions to `completed` (or `cancelled_with_partial_results`).
  The API response MUST still include the generated candidate, its image bytes, and its `passed` verdict. The generation output is never discarded due to cancellation of the post-generation correction phase.
- **Tracked Test:**
  `test_cancellation_during_correction_preserves_generation_output()`: Cancel job while correction stage is running. Assert cancellation stops correction, releases leases, and job record retains generation candidate bytes and pass verdict.
- **Severity Guess:** P0

#### `ATK-COR-LIFE-02`: Unhandled Correction Exception / OOM Stranding GPU Lease
- **Class:** Concurrency and lifecycle
- **Concrete Input / Scenario:**
  During inpainting in Stage 6, Diffusers triggers `torch.cuda.OutOfMemoryError` or unhandled backend exception.
- **Expected Fail-Closed Result:**
  `GpuLease.release()` executes in `finally` block ([`src/image_correction/gpu_lease.py:188-211`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/gpu_lease.py#L188-L211)), closing file descriptors and unlocking lock files.
  Correction error is caught and recorded in evidence (`correction_failed`).
  The generation candidate is returned intact with its generation verdict.
  Subsequent queued jobs can acquire the GPU lease immediately without timing out.
- **Tracked Test:**
  `test_correction_backend_failure_releases_lease_and_returns_generation_output()`: Inject CUDA OOM into correction editor backend. Assert GPU lease is immediately released, error recorded, and generation output returned.
- **Severity Guess:** P0

#### `ATK-COR-LIFE-03`: Post-Correction Job Purge Deleting Generation Reference Artifacts
- **Class:** Concurrency and lifecycle
- **Concrete Input / Scenario:**
  When a correction job reaches a terminal state, [`src/image_correction/correction_jobs.py:2523-2564`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs.py#L2523-L2564) runs `_purge_auto_references_at_job_end`.
  If the in-process correction job shares the parent generation job ID or artifact directory, this purge could wipe reference image files before the client downloads the generation result.
- **Expected Fail-Closed Result:**
  Reference retention check `retain_placement_parent_references` or a generation job lifetime pin prevents deleting shared reference artifacts until the entire generation-then-correct job is settled and purged per retention policy.
- **Tracked Test:**
  `test_post_correction_purge_does_not_delete_generation_artifacts()`: Complete a generate-then-correct job. Verify that generation reference artifacts and candidate images remain intact and readable on disk.
- **Severity Guess:** P1

---

### 4.6 Unicode in Prompts

#### `ATK-COR-UNI-01`: Non-ASCII / Vietnamese Diacritics Normalization Mismatch in Ledger Handoff
- **Class:** Unicode in prompts
- **Concrete Input / Scenario:**
  User prompt is in Vietnamese: `"Có nha nhưng tui cần chạy thử alone trước ra ảnh như thế nào và sau khi thêm edititing nó có ok ko nha"`.
  Original prompt contains composed tone marks (NFC).
  When passed to correction, a component deserializes and serializes using decomposed tone marks (NFD, e.g. `e` + combining tilde for `ẽ`, `o` + combining hook for `ỏ`).
  `ledger.original_prompt_sha256` is re-calculated over NFD bytes and compared against NFC bytes.
- **Expected Fail-Closed Result:**
  Byte hash calculation must be performed strictly over the original immutable UTF-8 bytes without altering Unicode normalization form.
  Normalization mismatch is prevented; digest matches bitwise.
- **Tracked Test:**
  `test_vietnamese_unicode_prompt_ledger_binding_preserves_digest()`: Submit prompt with Vietnamese diacritics in both NFC and NFD representations. Assert hash calculations remain bitwise deterministic and match original envelope.
- **Severity Guess:** P1

#### `ATK-COR-UNI-02`: Unicode Bidi / Zero-Width Character Injection Bypassing Ledger Safety
- **Class:** Unicode in prompts
- **Concrete Input / Scenario:**
  Prompt contains zero-width spaces (`U+200B`) or right-to-left override (`U+202E`) between keyword letters in an attempt to alter keyword matching between generation and correction phases.
- **Expected Fail-Closed Result:**
  Ingress normalization in [`src/image_correction/knowledge_auto_bundles.py:124-125`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/knowledge_auto_bundles.py#L124-L125) (`_REMOVED_CATEGORIES`, `_REFUSED_CATEGORIES`) rejects or folds control characters, maintaining strict keyword equivalence across both generation and correction stages.
- **Tracked Test:**
  `test_in_process_envelope_rejects_malicious_unicode_bidi()`: Inject zero-width and Bidi characters into prompt keywords. Assert ingress normalization either strips or rejects per specification.
- **Severity Guess:** P2

---

### 4.7 Protocol and Platform Paths

#### `ATK-COR-PLAT-01`: Windows Backslash vs POSIX Relative Path Traversal in Artifact Handoff
- **Class:** Protocol and platform paths
- **Concrete Input / Scenario:**
  On Windows, artifact relative paths or candidate paths are constructed using `os.path.join` yielding backslashes: `candidates\candidate_0.png`.
  When passed into SQLite artifact queries or HTTP receipt builders expecting POSIX paths (`resolve_project_path`, [`src/image_correction/paths.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/paths.py)), backslashes trigger path validation errors or fail exact string match.
- **Expected Fail-Closed Result:**
  All artifact locators and relative paths are normalized strictly with forward slashes `/`.
  No path escaping outside project root is permitted.
- **Tracked Test:**
  `test_artifact_handoff_uses_posix_paths_on_windows()`: Run candidate artifact resolution on Windows. Assert relative path uses `/` and resolves cleanly within project root.
- **Severity Guess:** P1

#### `ATK-COR-PLAT-02`: Windows File Lock Contention on Candidate Image Re-Read
- **Class:** Protocol and platform paths
- **Concrete Input / Scenario:**
  On Windows, generation saves Candidate 0 to disk.
  An open file descriptor or unclosed image stream remains held in Stage 4/5.
  Stage 6 immediately attempts to open the file with `os.open(..., O_RDONLY | O_NOFOLLOW)` ([`src/image_correction/correction_jobs.py:3578`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/correction_jobs.py#L3578)).
- **Expected Fail-Closed Result:**
  On Windows, unclosed handles cause `PermissionError: [WinError 32] The process cannot access the file because it is being used by another process`.
  File descriptors in generation must be explicitly closed before correction begins, guaranteeing clean re-reads.
- **Tracked Test:**
  `test_candidate_artifact_file_handle_closed_before_correction_read()`: Generate candidate on Windows, verify file handle is closed, and immediately read in correction worker without WinError 32.
- **Severity Guess:** P1

---

### 4.8 `correct_when` Policy Attacks (`not_passed` vs `always`)

#### `ATK-COR-POL-01`: `correct_when: not_passed` Prematurely Triggering Correction on Passing Candidates
- **Class:** `correct_when` policy
- **Concrete Input / Scenario:**
  Candidate 0 generated in Stage 4 satisfies all mandatory prompt requirements, zero uncertainties, identity verified (`verdict == "passed"`).
  Configuration sets `correct_when: not_passed`.
  If evaluation logic checks `if verdict != "accepted"` (word confusion) or evaluates raw score threshold:
- **Expected Fail-Closed Result:**
  Stage 6 (CORRECT) is skipped completely.
  Job transitions directly to `completed`.
  Zero correction leases or editor models are loaded.
  Candidate 0 is returned as passed without unnecessary editing.
- **Tracked Test:**
  `test_correct_when_not_passed_skips_correction_for_passing_candidate()`: Supply candidate with verdict `passed` under `correct_when: not_passed`. Assert correction stage is skipped, `correction` field in receipt is None, and editor is never invoked.
- **Severity Guess:** P1

#### `ATK-COR-POL-02`: `correct_when: always` Overwriting or Demoting a Passing Generation Output with Failed Correction
- **Class:** `correct_when` policy
- **Concrete Input / Scenario:**
  Generation candidate passes verification (`verdict == "passed"`).
  Configuration sets `correct_when: always`.
  Correction stage executes inpainting. The inpainting model introduces artifacts, causing the corrected image to fail verification (`verdict == "not_passed"`).
  If the API response structure only holds one terminal verdict or replaces the candidate with the corrected image:
- **Expected Fail-Closed Result:**
  API response MUST return both outputs distinctly:
  - `result.generation`: candidate bytes, verdict `passed` (preserved unaltered).
  - `result.correction`: corrected bytes, verdict `not_passed`.
  The passing generation output is never overwritten, replaced, or demoted by the failed correction attempt.
- **Tracked Test:**
  `test_correct_when_always_preserves_passing_generation_beside_failed_correction()`: Run generate-then-correct where generation passes and correction fails under `correct_when: always`. Assert response returns both objects, generation verdict remains `passed`, and correction verdict is `not_passed`.
- **Severity Guess:** P0

#### `ATK-COR-POL-03`: Unrecognized `correct_when` Mode Silently Defaulting to Unexpected Execution
- **Class:** `correct_when` policy
- **Concrete Input / Scenario:**
  Request or configuration specifies `correct_when: "on_failure"` or `correct_when: "auto"` (unsupported or typo string).
- **Expected Fail-Closed Result:**
  Configuration validation raises `ValueError` at admission (HTTP 422 / 400).
  System refuses the request; it never silently falls back to `always` or silently skips correction.
- **Tracked Test:**
  `test_invalid_correct_when_mode_refused_at_admission()`: Submit request with `correct_when="invalid"`. Assert validation refusal at admission.
- **Severity Guess:** P2

---

## 5. Open Questions

1. **In-Process Submission Wire Shape:**
   Does `correction_jobs_api.py:293` `submit(...)` accept an extended `CorrectionJobSubmissionEnvelope` with optional `prior_ledger` and `pre_frozen_bundle` fields, or should `DurableCorrectionDispatcher` expose a dedicated in-process method (e.g. `submit_prior_generation(...)`) to avoid serializing and deserializing heavy ledger and bundle structures through JSON?
2. **Principal Identity for Reused Bundle:**
   Generation retrieval bundles are created under `principal_id = "generation_retrieval"` ([`src/image_correction/knowledge_auto_bundles.py:107`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/knowledge_auto_bundles.py#L107)), while correction retrieval defaults to `SERVICE_PRINCIPAL_ID = "correction_retrieval"` (line 105).
   When `auto_reference_client._verify_binding` ([`auto_reference_client.py:556`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_client.py#L556)) validates the pre-frozen bundle in correction, does it accept `bundle.owner_principal == "generation_retrieval"`?
3. **User Confirmation on `correct_when` Default:**
   Notes state: `correct_when: not_passed | always` (default `not_passed`, PM proposal pending user review). Given the user's quote *"chạy thử alone trước ra ảnh như thế nào và sau khi thêm edititing nó có ok ko nha"*, does the user expect `always` when editing is selected, or does the user approve `not_passed` as the default? (Flagged as PM decision pending user review).
4. **Dual-Output API Response Schema:**
   What is the exact JSON structure of `POST /v1/generation/jobs` receipts when correction runs?
   Proposal:
   ```json
   {
     "job_id": "gen-123",
     "state": "completed",
     "generation": {
       "selected_candidate_index": 0,
       "verdict": "not_passed",
       "image_url": "/v1/generation/jobs/gen-123/candidates/0"
     },
     "correction": {
       "correction_job_id": "cor-456",
       "verdict": "passed",
       "image_url": "/v1/generation/jobs/gen-123/corrected"
     }
   }
   ```
   Has this schema been finalized and approved?

---

## 6. What Could Not Be Checked (Assumptions & Gaps)

- **Assumption:** Diffusers FLUX.2 Klein and SDXL inpainting model execution on the 8 GB GPU could not be run live (analysis performed in CPU inspection mode per project rules; no GPU inference commands executed).
- **Assumption:** Real HTTP interaction with external knowledge service routes (`/knowledge-v1/auto-bundles`) was not executed (no live network connections made; behavior derived from code inspection of [`auto_reference_client.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/auto_reference_client.py) and [`knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/src/image_correction/knowledge_auto_bundles.py)).
- **Unverified Gap:** Task 10 (`GEN-PIPELINE`) is the prerequisite wave for Task 11 and its file `generation_pipeline.py` is not yet created in the workspace; hook points into `generation_pipeline.py` are based on the architectural design in [notes/N078-generation-pipeline-design.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/notes/N078-generation-pipeline-design.md) and [notes/GEN_PIPELINE_TASK_SPLIT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-correct-premortem/notes/GEN_PIPELINE_TASK_SPLIT.md).
- **Unverified Gap:** Multi-job SQLite lock contention under simultaneous generation and in-process correction jobs on Windows file systems was not benchmarked under load.

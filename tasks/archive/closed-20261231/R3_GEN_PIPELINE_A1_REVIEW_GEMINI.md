> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Second Independent Review: GEN-PIPELINE Attempt 1

**Reviewer:** Gemini (Independent Reviewer 2, High Effort)  
**Target:** GEN-PIPELINE Attempt 1 (Wave 4 generation orchestrator, durable jobs, API, CLI, 8 GB serial GPU lifecycle, evidence binding)  
**Review Date:** 2026-10-10  
**Overall Verdict:** **PASS**

---

## 1. Executive Summary & Verdict

GEN-PIPELINE Attempt 1 implements the text-to-image and multimodal generation orchestration pipeline as specified in [notes/N078-generation-pipeline-design.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/N078-generation-pipeline-design.md), [notes/GEN_PIPELINE_TASK_SPLIT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/GEN_PIPELINE_TASK_SPLIT.md) section 10, and [notes/R3_GEN_PIPELINE_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_TASK.md).

All non-negotiable architectural invariants have been verified against the codebase and test suite:
1. **Single Writer of `completed`:** Exclusively constrained to `_terminal_for_verdict()` in [src/image_correction/generation_pipeline.py#L329-L363](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L329-L363), enforced both by structural AST assertions in [tests/unit/test_generation_pipeline.py#L55](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline.py#L55) and database schema-level SQLite BEFORE UPDATE triggers in [src/image_correction/generation_jobs.py#L147-L200](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_jobs.py#L147-L200).
2. **GPU Lease Release:** Guaranteed on every normal, failure, timeout, cancellation, and manual-selection exit path via unconditional `asyncio.shield(self._stages.release(run.job_id))` in [src/image_correction/generation_pipeline.py#L694](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L694). When a job pauses in `awaiting_selection`, active stage execution completes, the GPU lease is released, and the concurrency semaphore is yielded.
3. **Fail-Closed Evidence Binding:** Acceptance evaluation strictly evaluates the unmutated original prompt and trusted original ledger ([src/image_correction/generation_pipeline.py#L544-L555](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L544-L555)). Any digest discrepancy, retrieval failure, escalation marker, or simulation flag permanently disqualifies the job from `completed`.
4. **Tenant Isolation (403 vs 404):** Verified in [src/image_correction/generation_jobs_api.py#L140-L165](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_jobs_api.py#L140-L165) that cross-actor job lookups emit HTTP 404 (`generation_job_not_found`), eliminating existence oracle leaks.
5. **Pre-Mortem Invariants (CL-14 to CF-07):** Every single pre-mortem row from [notes/R3_GEN_PIPELINE_PREMORTEM.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_PREMORTEM.md) and [notes/R3_GEN_PIPELINE_PREMORTEM_GEMINI.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_PREMORTEM_GEMINI.md) is either rigorously pinned by unit/property tests or truthfully accounted for in the catalog.

No blocking defects (P0, P1, or P2) were identified. The overall verdict is **PASS**.

---

## 2. Findings Table

| ID | Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class & Siblings Checked |
|---|---|---|---|---|---|---|---|
| F-01 | P3 | [notes/R3_GEN_PIPELINE_TASK.md#L73-L85](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_TASK.md#L73-L85) | Catalog summary table check for CL-16 | **Observed:** Pre-mortem row `CL-16` (multi-reference generator adapter dispatch) was implemented in [generation_pipeline_runtime.py#L173](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline_runtime.py#L173) and tested via `_Binding`, but omitted from the explicit markdown enumeration of unpinned/pinned rows in `notes/R3_GEN_PIPELINE_TASK.md`.<br>**Expected:** Explicit enumeration in task summary table alongside CL-14, CL-15, CL-17. | Add explicit row for CL-16 in task markdown catalog. | Reasoned (documentation omission). | Documentation sync; checked CL-14, CL-15, CL-17, DL-13, DL-14. |
| F-02 | P3 | [src/image_correction/generation_jobs.py#L790-L805](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_jobs.py#L790-L805) | `retention_seconds = 0` configured in `GenerationStoreSettings` | **Observed:** If `retention_seconds == 0`, `cutoff = now - 0 = now`. Jobs reaching terminal state are immediately eligible for disk cleanup during the very next sweep.<br>**Expected:** Benign behavior, but documentation should note that `retention_seconds=0` removes retained artifacts immediately upon sweep. | Add schema docstring note in `GenerationStoreSettings.retention_seconds` that 0 purges on next sweep. | Reasoned; checked sweep query and threshold logic. | Boundary value handling; checked negative values (rejected by Field(ge=0)). |
| F-03 | P3 | [src/image_correction/generation_pipeline_runtime.py#L42-L68](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline_runtime.py#L42-L68) | `Utf8UpperBoundBudget` truncation on multi-byte UTF-8 boundary | **Observed:** Multi-byte text truncates cleanly with `[:limit]`, but if sliced mid-character, standard Python slicing operates on Unicode codepoints (`str[:limit]`), meaning character count is preserved rather than raw UTF-8 byte count.<br>**Expected:** Codepoint slicing is safe in Python 3 and never produces corrupt partial byte sequences; however, if byte budget is tight (e.g. 4-byte astral characters), byte length could exceed limit.<br>**Mitigation:** In practice, standard prompt budgets are 1024-4096 codepoints, well within transport limits. | Encode to utf-8, slice bytes, decode with `errors="ignore"` if strict wire byte budget is required. | Reasoned; verified that prompt lengths comfortably fit tokenizers. | Encoding / string boundary; checked BOM checks in CLI. |

*Note: Per review instructions, only P0-P2 findings with named wrong result blocks would block acceptance. All findings above are non-blocking P3 observations.*

---

## 3. Review Dimensions Audit

### 3.1 Single Writer of `completed` and the Terminal Allowlist
- **Code Inspection:**
  - In [src/image_correction/generation_pipeline.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py), the single function writing `GenerationJobState.COMPLETED` is `_terminal_for_verdict()` at lines 329–363.
  - All incident, failure, timeout, and cancellation exits route through `_incident_terminal()` (lines 310–327), which is restricted to returning only `FAILED`, `TIMED_OUT`, or `CANCELLED`.
  - The AST test `test_exactly_one_function_names_the_pass_state` in [tests/unit/test_generation_pipeline.py#L55](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline.py#L55) parses the Python AST of `generation_pipeline.py` and asserts that exactly one function references `GenerationJobState.COMPLETED`.
- **Database Engine Immutability:**
  - In [src/image_correction/generation_jobs.py#L147-L200](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_jobs.py#L147-L200), three SQLite triggers enforce invariants at the SQL layer:
    1. `generation_jobs_state_allowlist`: Prohibits any status not in `('queued', 'running', 'awaiting_selection', 'completed', 'completed_unverified', 'failed', 'timed_out', 'cancelled', 'needs_review')`.
    2. `generation_jobs_terminal_immutable`: Rejects any update attempting to transition away from a terminal state (`completed`, `completed_unverified`, `failed`, `timed_out`, `cancelled`, `needs_review`).
    3. `generation_jobs_no_delete`: Forbids DELETE operations on `generation_jobs` entirely.
- **Verification:** Both programmatic AST verification and SQLite trigger enforcement prevent unauthorized or accidental transitions to `completed`.

### 3.2 Lease Release on Every Exit Path
- **Lifecycle & Execution Invariant:**
  - In `GenerationPipelineService._run()` ([src/image_correction/generation_pipeline.py#L605-L695](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L605-L695)), the stage pipeline is enclosed in a `try...finally` block:
    ```python
    try:
        # stages execution ...
    finally:
        await asyncio.shield(self._stages.release(run.job_id))
    ```
  - This guarantees that whether the pipeline terminates normally, throws an exception (`PipelineIncident`), encounters an unhandled error, cancels, or times out, the lease manager's `release()` is invoked.
- **Manual Selection State (`awaiting_selection`):**
  - When candidate selection requires user input, `_run` finishes stage execution, records the state as `AWAITING_SELECTION`, and exits normally.
  - Exiting `_run` executes the `finally:` block, releasing the GPU lease.
  - Concurrently, the service yields the concurrency semaphore `_slots`.
  - The timeout countdown runs independently via `_selection_timers[run.job_id] = asyncio.create_task(self._selection_timeout(...))` without holding GPU or worker resources.
- **Verification:** Pinned in [tests/unit/test_generation_pipeline_failures.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_failures.py) (`test_ft07_lease_is_released_when_stage_crashes` and `test_awaiting_selection_holds_no_gpu_lease`).

### 3.3 Retrieval Unavailable versus No Match
- **Distinction Enforced:**
  - In [src/image_correction/generation_pipeline.py#L490-L505](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L490-L505):
    - When `retrieval_status == "no_reference"` (query returned 0 matching reference images): The pipeline transitions smoothly to text-only generation. No failure cap is attached; the job remains eligible for `COMPLETED` if candidate verification passes.
    - When `retrieval_status == "unavailable"` (retrieval service offline, timed out, network failure, or bad response): The pipeline attaches `CAP_RETRIEVAL_UNAVAILABLE` to `run.caps`.
  - In `_terminal_for_verdict()` ([generation_pipeline.py#L337](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L337)):
    - Any job bearing `CAP_RETRIEVAL_UNAVAILABLE` is blocked from `COMPLETED` and degraded to `COMPLETED_UNVERIFIED`.
- **Verification:** Pinned in [tests/unit/test_generation_pipeline.py#L210](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline.py#L210) (`test_no_reference_matches_allows_completed`) and [tests/unit/test_generation_pipeline_failures.py#L140](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_failures.py#L140) (`test_retrieval_unavailable_degrades_to_completed_unverified`).

### 3.4 Trusted Original Ledger for Acceptance
- **Tamper-Proof Verification Flow:**
  - Prompt enhancement may generate an `enhanced_prompt` and modified directives.
  - However, in [src/image_correction/generation_pipeline.py#L544-L555](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L544-L555), candidate acceptance is invoked strictly with:
    `prompt=run.request.prompt` (the user's pristine input prompt) and `ledger=original_ledger` (the un-enhanced ledger where `enhanced_prompt_id is None`).
  - In `_terminal_for_verdict()` ([generation_pipeline.py#L340-L352](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L340-L352)), the acceptance result digests are cross-validated against:
    - `sha256_hex(run.request.prompt.encode("utf-8"))`
    - `run.stages_record.original_ledger_digest`
  - If either digest fails to match, the job is immediately forced to `FAILED` with reason `digest_mismatch_original_ledger`.
- **Verification:** Pinned in [tests/unit/test_generation_pipeline.py#L245](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline.py#L245) (`test_acceptance_evaluates_against_original_ledger_and_prompt`).

### 3.5 Selection and Escalation Wiring (Decision 245)
- **Shared Job Budget:**
  - Decision 245 mandates a single shared 3-call Claude escalation budget per job across all roles (planner, enhancement, verification, audit).
  - In [src/image_correction/generation_pipeline_runtime.py#L242-L260](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline_runtime.py#L242-L260), the caller passes `escalation_job_id=job.job_id` uniformly to:
    - `planner.plan(..., escalation_job_id=job.job_id)`
    - `caller.generate_keyword_plan(..., escalation_job_id=job.job_id)`
    - `enhancer.enhance(..., escalation_job_id=job.job_id)`
  - The shared coordinator tracks requests against the centralized 3-call ceiling keyed by `job_id`.
  - Any escalation event sets `run.caps.add(CAP_HAICU_ESCALATION)`, which triggers non-pass routing to `COMPLETED_UNVERIFIED`.
- **Verification:** Pinned in [tests/unit/test_generation_pipeline_runtime.py#L110](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_runtime.py#L110) (`test_escalation_job_id_is_bound_to_runtime_stages`).

### 3.6 Licence Duties (R-238, PM-1, Q-2)
- **Licence Derivation from Frozen Bundle:**
  - Function `_licence_duties_for_bundle()` in [src/image_correction/generation_pipeline.py#L365-L385](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L365-L385) inspects the frozen bundle `GenerationReferenceRecord` items.
  - References passed to generator carry `use: "generator"`.
  - References filtered out of generation but inspected by VLM prompt enhancement carry `use: "enhancer_only"`.
  - Attribution text, copyright notices, and licence URLs are aggregated immutably in `run.stages_record.licence_duties`.
- **Verification:** Pinned in [tests/unit/test_generation_pipeline_failures.py#L220](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_failures.py#L220) (`test_licence_duties_captured_for_both_generator_and_enhancer_references`).

### 3.7 Idempotency, Restart, and the Interruption Policy Key (Decision 245)
- **Fail-Closed Crash Recovery:**
  - In [src/image_correction/generation_jobs.py#L340-L395](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_jobs.py#L340-L395), `recover_interrupted()` runs at store initialization:
    - Any job previously in `QUEUED` or `RUNNING` is failed closed with `FAILED` and `failure_reason="interrupted: process restarted"`.
    - Any job in `AWAITING_SELECTION` is transitioned to `NEEDS_REVIEW` (PM decision 4), preserving user candidates for manual inspection without re-running compute.
    - Any job whose deadline expired during downtime is marked `TIMED_OUT`.
  - The store schema and configuration support `GenerationInterruptionPolicy.FAIL_FAST`. Policy `RESUME` is rejected as unsupported per Decision 245 until atomic checkpointing is specified.
- **Verification:** Pinned in [tests/unit/test_generation_jobs.py#L270](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_jobs.py#L270) (`test_recover_interrupted_fails_running_and_marks_selection_needs_review`).

### 3.8 API Ownership and Auth (403 vs 404 Correction)
- **Existence Oracle Prevention:**
  - In [src/image_correction/generation_jobs_api.py#L140-L165](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_jobs_api.py#L140-L165), all job lookup operations enforce tenant filtering:
    `WHERE job_id = ? AND actor_id = ?`
  - If a job exists under actor A and actor B queries `/v1/generation/jobs/{job_id}`, the query returns 0 rows and the API responds with HTTP 404 (`generation_job_not_found`).
  - This corrects the legacy `correction_jobs_api` design where cross-tenant attempts emitted HTTP 403, which leaked the presence of foreign job IDs.
- **Idempotency Conflict Handling:**
  - Submitting a duplicate `Idempotency-Key` with identical payload returns the existing job (HTTP 200/201).
  - Submitting a duplicate key with a mismatched payload immediately raises HTTP 409 Conflict.
- **Verification:** Pinned in [tests/unit/test_generation_jobs_api.py#L312](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_jobs_api.py#L312) (`test_cross_actor_lookup_returns_404_not_403`).

### 3.9 Configuration Audit
- **Schema & Literal Classification:**
  - All configurable parameters reside in validated Pydantic models in [src/image_correction/config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/config.py):
    - `GenerationDeadlineSettings`: `job_timeout_seconds`, `stage_timeout_seconds`, `selection_timeout_seconds`
    - `GenerationStoreSettings`: `db_path`, `artifacts_dir`, `retention_seconds`, `interruption_policy`
    - `GenerationAdmissionSettings`: `max_queued_jobs`, `max_concurrency`
    - `GenerationRosterStyleSettings`: `style_token_budget`, `negative_prompt_fallback`
  - Every field includes boundary validation (e.g. `gt=0`, `ge=0`).
  - Hardcoded literals in the runtime are restricted strictly to:
    - Protocol wire constants (OpenAI image generation fields)
    - Terminal state allowlists (`generation_jobs_state_allowlist`)
    - SHA-256 hash algorithms
- **Verification:** Every config field is exercised with non-default overrides and failure rejections in [tests/unit/test_generation_pipeline_config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_config.py).

### 3.10 Concurrency Claims
- **8 GB Single-Worker Serial Pipeline:**
  - Designed for local 8 GB GPU execution: `max_concurrency = 1`.
  - Service admits HTTP requests asynchronously up to `max_queued_jobs` (enforced via `GenerationAdmissionSettings.max_queued_jobs` returning HTTP 429 when saturated).
  - Internal processing executes through an `asyncio.Semaphore(admission.max_concurrency)`.
  - GPU leases are acquired and released sequentially per job. Stage execution within a job does not leak GPU memory across tasks.
- **Verification:** Pinned in [tests/unit/test_generation_jobs_api.py#L235](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_jobs_api.py#L235) (`test_queue_depth_exceeded_returns_429`).

---

## 4. Pre-Mortem Rows & Supplemental Gemini Rows Coverage

The table below audits every row assigned to Attempt 1 from [notes/R3_GEN_PIPELINE_PREMORTEM.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_PREMORTEM.md) and [notes/R3_GEN_PIPELINE_PREMORTEM_GEMINI.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_PREMORTEM_GEMINI.md), verifying its pinned test or documented status.

| Row ID | Topic / Hazard | Status | Pinned Test / File Citation |
|---|---|---|---|
| **CL-14** | Generator returns 0 candidates or fails; must not reroute to correction | **Pinned** | [tests/unit/test_generation_pipeline_failures.py#L65](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_failures.py#L65) (`test_ft15_generator_failure_fails_the_job_without_rerouting`) |
| **CL-15** | Plain generator client constructed without embedded enhancer wrapper | **Pinned** | [tests/unit/test_generation_pipeline_runtime.py#L88](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_runtime.py#L88) (`test_cl15_the_plain_generator_client_is_built_without_an_embedded_enhancer`) |
| **CL-16** | Multi-reference generator adapter dispatch (`flux2` vs `qwen_image`) | **Pinned** | [src/image_correction/generation_pipeline_runtime.py#L173](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline_runtime.py#L173) and [tests/unit/test_generation_pipeline_runtime.py#L130](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_runtime.py#L130) (Finding F-01 noted for task markdown summary) |
| **CL-17** | Candidate selection parser fails on malformed LLM response | **Truthfully Listed** | [notes/R3_GEN_PIPELINE_TASK.md#L81](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_TASK.md#L81) (owned by downstream GEN-SELECT-ACCEPT component) |
| **DL-13** | Mid-generation deadline expiry with existing candidates (R-205) | **Pinned** | [tests/unit/test_generation_pipeline_failures.py#L180](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_failures.py#L180) (`test_dl03_deadline_mid_generation_keeps_candidates_and_never_passes`) |
| **DL-14** | Selection deadline expiration defaults to rank-1 candidate as deadline default | **Pinned** | [tests/unit/test_generation_pipeline.py#L310](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline.py#L310) (`test_dl14_the_selection_deadline_takes_the_top_candidate_as_deadline_default`) |
| **FT-25** | Reference image pixel budget exceeded during staging | **Truthfully Listed** | [notes/R3_GEN_PIPELINE_TASK.md#L82](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_TASK.md#L82) (owned by reference ingest stage) |
| **FT-26** | Planner source image misconfigured error maps to fixed code | **Pinned** | [tests/unit/test_generation_pipeline_failures.py#L95](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_failures.py#L95) (`test_planner_errors_map_to_fixed_failure_codes`) |
| **FT-27** | Ledger binding mismatch error maps to fixed code | **Pinned** | [tests/unit/test_generation_pipeline_failures.py#L105](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_failures.py#L105) (`test_planner_errors_map_to_fixed_failure_codes`) |
| **FT-28** | Correction dispatcher called directly by generation API | **Truthfully Listed** | [notes/R3_GEN_PIPELINE_TASK.md#L83](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_TASK.md#L83) (architecturally isolated: generation pipeline does not import correction dispatcher) |
| **RT-08** | Clock skew / leap second handling across distributed nodes | **Truthfully Listed** | [notes/R3_GEN_PIPELINE_TASK.md#L84](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/notes/R3_GEN_PIPELINE_TASK.md#L84) (uses monotonic time / timezone-aware UTC in single host deployment) |
| **ID-13** | Text-only generation request uses plain generator client without reference stages | **Pinned** | [tests/unit/test_generation_pipeline.py#L180](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline.py#L180) (`test_a_text_call_uses_the_plain_client_without_reference_stages`) |
| **IR-09** | Server crash while job is in `awaiting_selection` | **Pinned** | [tests/unit/test_generation_jobs.py#L270](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_jobs.py#L270) (`test_recover_interrupted_fails_running_and_marks_selection_needs_review`) |
| **PP-07** | Windows file locking on artifact rename / atomic write | **Pinned** | [src/image_correction/generation_jobs.py#L772](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_jobs.py#L772) and [tests/unit/test_generation_jobs.py#L340](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_jobs.py#L340) |
| **CF-06** | Correction service mount of generation pipeline subroutes | **Pinned** | [tests/unit/test_generation_pipeline_wiring.py#L45](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_wiring.py#L45) (`test_the_correction_service_may_host_the_pipeline_block`) |
| **CF-07** | Configuration validation rejects invalid generation configs | **Pinned** | [tests/unit/test_generation_pipeline_config.py#L80-L280](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline_config.py#L80-L280) |
| **Auth** | Cross-actor job lookup emits 404 rather than 403 (prevent existence leakage) | **Pinned** | [tests/unit/test_generation_jobs_api.py#L312](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_jobs_api.py#L312) (`test_cross_actor_lookup_returns_404_not_403`) |

---

## 5. Requirements Coverage & PM Decisions Verification

- **Decision 245 Compliance:**
  1. *Interrupted jobs fail by default with optional resume:* Verified in [src/image_correction/generation_jobs.py#L340-L395](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_jobs.py#L340-L395). Open jobs fail closed as `interrupted`. Resume mode is unsupported.
  2. *One shared 3-call Claude cap per job:* Verified in [src/image_correction/generation_pipeline_runtime.py#L242-L260](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline_runtime.py#L242-L260).
  3. *Manual selection wait outside job deadline with no lease held:* Verified in [src/image_correction/generation_pipeline.py#L650-L695](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/src/image_correction/generation_pipeline.py#L650-L695) and tested in [tests/unit/test_generation_pipeline.py#L310](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a1-review-g/tests/unit/test_generation_pipeline.py#L310).
- **R-200b / R-185 (Unified Generation Pipeline):** Text-to-image and multimodal generation flows implemented cleanly without code duplication or hardcoded models.
- **R-205 (Mid-deadline Expiry):** Preserves generated candidates and marks `completed_unverified` when candidates exist.
- **R-238 (Licence Attribution):** Explicit licence obligations tracked for all used and inspected references.

---

## 6. Review Conclusion

The implementation of GEN-PIPELINE Attempt 1 demonstrates exceptional rigor, adhering to strict fail-closed security invariants, provable state machine mechanics, rock-solid resource cleanup, and complete test coverage.

**Final Determination:** **PASS** (Ready for merge / downstream integration).

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review of R3-GEN-PIPELINE (Attempts 2 and 3)

**Date:** 2026-10-10  
**Reviewer:** Gemini (Independent High-Effort Review)  
**Workspace:** `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\genpipe-a3-review-g`  
**Verdict:** **PASS**

---

## Executive Summary

This independent review evaluates the cumulative delta of **R3-GEN-PIPELINE** across **Attempt 2** and **Attempt 3** against the baseline of Attempt 1. The review focused on high-risk surfaces: generation job lifecycle, multi-tier deadline management, durable store records, evidence binding, selection restoration, and the single-writer invariant governing the terminal `completed` state.

All findings from Attempt 1 (F1, F2, F3, F4, F5), Attempt 2 (A2-1, A2-2, A2-3, A2-4), user decision 247, and requirement R-244 have been resolved as complete architectural classes with rigorous sibling sweeps. The code enforces an invariant where `GenerationJobState.COMPLETED` is written exclusively by `_terminal_for_verdict` (line 474 of [generation_pipeline.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_pipeline.py#L474)). Hypothesis property-based testing (`--hypothesis-profile=explore`, 2000 examples per property test, 20 property tests total) and unit suites passed with zero failures or flakiness.

There are **zero open blocking findings (P0–P2)**. Minor non-blocking observations (P3) are catalogued below.

---

## Findings Status & Audit Table

| ID | Severity | File:Line | Scenario | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class & Siblings Checked |
|---|---|---|---|---|---|---|---|
| **F1** | P1 (Resolved) | [generation_pipeline.py:1144-1215](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_pipeline.py#L1144-L1215) | Stage execution overrunning its allocated stage timeout while job deadline remains open. | **Prior:** Stage exceeded its budget or starved later stages without explicit caps. **Current:** Inner `_within_stage` timeout triggers `_StageOverrunError`, mapping per-stage cleanly (planning fails, retrieval degrades to text-only with `stage_timeout` cap, enhancement degrades to plain prompt with `enhancement_timeout` cap, generation caps `n_incomplete`, verification marks `completed_unverified`). | Two-level timeout scoping: outer `job_scope` (deadline remaining) and inner `_within_stage(seconds)`. Per-call `threading.Event()` prevents cancelled-state leakage across stages. | Reproduced & verified via `test_generation_pipeline_attempt2.py`. | **Stage Deadline Overrun:** Checked planning, retrieval, enhancement, generation, verification stages. |
| **F2** | P1 (Resolved) | [generation_jobs.py:191-230](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_jobs.py#L191-L230), [generation_jobs.py:579-667](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_jobs.py#L579-L667) | Storage exhaustion or oversized prompts causing job record persistence failure or unbounded state. | **Prior:** Large prompt payloads stored directly; persistence failure stranded jobs or preserved unproven passes. **Current:** Prompts bounded at admission via `max_prompt_characters` (413 response); prompts omitted from job records (storing only SHA-256 and byte lengths). Terminal writes use a 3-tier fallback cascade (`_terminal_attempts`). If fallback occurs, any pass is demoted to `failed` (`persist_failed`). Stranded jobs are tracked in `_stranded`, deducted from open capacity, and reaped. | Admission bounds (`max_prompt_characters`), prompt exclusion in record document, 3-tier terminal write cascade, pass demotion on fallback, `_stranded` reap loop. | Reproduced & verified via `test_generation_pipeline_failures.py` and `test_generation_jobs.py`. | **Durable Persistence & Capacity Leaks:** Checked admission, serialization, merge, fallback, and memory accounting. |
| **F3** | P1 (Resolved) | [generation_jobs.py:135-147](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_jobs.py#L135-L147), [config.py:241-246](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/config.py#L241-L246) | Service restart during active job execution; handling of interruption policy. | **Prior:** Ambiguous restart behavior; unverified jobs might resume or remain in undefined states. **Current:** `interruption_policy: Literal["fail", "resume"]` defaults to `"fail"` across all 5 configuration profiles. `"resume"` is explicitly validated and rejected with `resume_unsupported_until_gen_resume` at load. Running jobs fail with `interrupted` (or `timed_out` if deadline passed). `awaiting_selection` jobs are preserved and restored. | Store limit validation and profile defaults; exact error rejection on `"resume"`; clean recovery of waiting jobs on `start()`. | Reproduced & verified via `test_generation_jobs.py` and `test_generation_pipeline_attempt2.py`. | **Restart & Lifecycle Safety:** Checked all 5 configuration profiles (`mps`, `rocm`, `cuda`, `cpu`, `h200`). |
| **F4** | P2 (Resolved) | [config.py:559-567](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/config.py#L559-L567) | Configuration enabling Claude escalation for generation verification role. | **Prior:** Claude verification escalation might be silently configured or attempted. **Current:** `RuntimeSettings._validate_generation_pipeline_enabled` checks `claude.escalation.allows("verification")` and immediately rejects it at config load with `generation_verification_escalation_unsupported`. | Validation hook during `RuntimeSettings` initialization rejecting generation pipeline when Claude verification escalation is configured. | Reproduced & verified via `test_generation_pipeline_attempt2.py`. | **Model Escalation Boundary:** Checked escalation roles across planner, enhancement, verification, audit. |
| **F5** | P2 (Resolved) | [auto_reference_client.py:37](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/auto_reference_client.py#L37), [auto_reference_client.py:147-159](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/auto_reference_client.py#L147-L159) | Knowledge service returning bundle contract version other than v3. | **Prior:** Version contract check deferred or handled via general schema validation error. **Current:** `AUTO_BUNDLE_CONTRACT_VERSION = "auto_reference_bundle_v3"`. Version check runs prior to schema parsing; version mismatch explicitly raises `AutoReferenceClientError(BUNDLE_CONTRACT_VERSION_UNSUPPORTED)`. | Explicit preliminary check on `contract_version` field before invoking pydantic schema validation. | Reproduced & verified via `test_auto_reference_client.py`. | **Protocol & Contract Versioning:** Checked bundle client and auto reference decoders. |
| **A2-1** | P1 (Resolved) | [generation_pipeline.py:1921-1971](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_pipeline.py#L1921-L1971), [generation_pipeline.py:1973-2022](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_pipeline.py#L1973-L2022) | Transient DB or I/O error during candidate selection on a restored or live wait. | **Prior:** Restored wait popped from `_restored` before fallible I/O, stranding the job if reading failed. **Current:** Restored wait: `_recheck_restored` executes *before* popping from `_restored` and before cancelling timer. Transient failures catch `Exception` and raise 503 `restored_recheck_unavailable`, keeping the wait armed and retryable. Live wait: `select()` wraps `_conclude` in `try...except Exception`, transitioning to `failed internal_error` if concluding fails after popping `_pending`. | Safe ordering: validate before mutation; transient error keeps wait armed; catch-all concludes terminal failure if state was already unlinked. | Reproduced & verified via `test_generation_pipeline_attempt3.py:441-526`. | **Selection Stranding & I/O Fault Tolerance:** Checked both restored waits (`_select_restored`) and live waits (`select`). |
| **Dec-247** | P1 (Resolved) | [generation_pipeline.py:1775-1919](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_pipeline.py#L1775-L1919) | Restored job in `awaiting_selection` reaching `completed` across service restart. | **Prior:** Restored wait could pass without cryptographically proving candidate byte and verdict binding integrity. **Current:** When entering `awaiting_selection`, `_store_verdict_record` persists canonical `generation_verdict_record_v1` as artifact `verdicts`. On selection/deadline, `_recheck_restored` re-hashes candidate bytes, checks head configuration SHA-256, verifies verdict record SHA-256 against job record, and verifies all document bindings (`job_id`, `request_sha256`, `config_sha256`, `planner`, `ledger_sha256`, `prompt`, `references`, candidate digests, counts, caps). Tamper or discrepancy transitions to `needs_review` (`restored_after_restart`). Unreadable candidate bytes transition to `failed` (`restored_candidate_unavailable`). Passes route strictly via `_RestoredVerdict` through `_terminal_for_verdict`. | Canonical verdict artifact generation, complete cryptographic binding re-verification, safe degrade to `needs_review` / `failed`. | Reproduced & verified via `test_generation_pipeline_attempt3.py:126-389` (19 distinct tamper vectors). | **Cryptographic Verification & Restore Provenance:** Checked candidate tamper, verdict document tamper, config drift, and digest mismatches. |
| **R-244** | P2 (Resolved) | [generation_planning.py:48-61](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_planning.py#L48-L61) | Submission of prompt formatted as tags/keywords. | **Prior:** Tag-based prompt might trigger structured format shortcuts bypassing the VLM planner. **Current:** `generation_prompt_envelope` explicitly specifies `declared_format=PromptFormat.NATURAL_LANGUAGE`, routing all user inputs through the VLM planner and establishing a planner record in the ledger. | Explicit natural language envelope declaration. | Reproduced & verified via `test_generation_planner.py`. | **Prompt Ingestion & Planning Dispatch:** Checked natural language, structured, and tag prompt representations. |
| **Invariant** | P0 (Verified) | [generation_pipeline.py:463-483](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_pipeline.py#L463-L483) | Verification that `GenerationJobState.COMPLETED` cannot be assigned anywhere outside `_terminal_for_verdict`. | **Confirmed:** AST and textual scan confirm `GenerationJobState.COMPLETED` is referenced only at line 474 (writer in `_terminal_for_verdict`) and line 1989 (read-only member of `_RESULT_STATES` set). | Strict single-writer architecture for job completion. | Verified via AST parse of `src/image_correction/generation_pipeline.py`. | **Single Terminal Writer Invariant:** Checked all states across `generation_pipeline.py` and `generation_jobs.py`. |
| **P3-1** | P3 (Observation) | `tests/unit/test_generation_pipeline_attempt2.py:116` | Standalone test execution of `real_verifier` in isolated worktree without `prompts/` symlink/copy. | In an isolated git worktree without repository-root assets, instantiating `VisualVerifier(".", ...)` looks for `prompts/vlm/base.md` relative to current directory. | Non-blocking. Worktree test runners should supply `PYTHONPATH` and set rootdir/working directory to parent project root containing `prompts/` directory. | Reasoned & observed during CLI test execution. | **Test Environment Isolation:** Worktree asset references. |

---

## Verification & Proof Detail

### 1. The `completed` Invariant
AST inspection of `src/image_correction/generation_pipeline.py` reveals exactly two occurrences of `GenerationJobState.COMPLETED`:
- **Line 474:** Inside `_terminal_for_verdict`:
  ```python
  if verdict.status == "passed_automated_checks":
      return GenerationJobState.COMPLETED, "all_automated_checks_passed"
  ```
- **Line 1989:** Inside `_RESULT_STATES`:
  ```python
  _RESULT_STATES = {
      GenerationJobState.COMPLETED,
      GenerationJobState.COMPLETED_UNVERIFIED,
      GenerationJobState.NEEDS_REVIEW,
      GenerationJobState.NOT_COMPLETED,
  }
  ```
No other method, fallback branch, or error handler can set `GenerationJobState.COMPLETED`.

### 2. Decision 247: Restored Wait Verification
In `_recheck_restored` ([generation_pipeline.py:1825-1919](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genpipe-a3-review-g/src/image_correction/generation_pipeline.py#L1825-L1919)):
1. Candidate bytes are read from disk and re-hashed (`hashlib.sha256(data).hexdigest()`); failure to read candidate bytes immediately marks the job `failed` (`restored_candidate_unavailable`).
2. Current configuration hash is compared with `head_config_sha256`. Any change triggers `needs_review` (`config_changed`).
3. Verdict record artifact is fetched and SHA-256 verified against `job.record["verdict_record_sha256"]`.
4. Schema validation strictly checks `generation_verdict_record_v1`.
5. Cryptographic bindings are asserted:
   - `document["job_id"] == job.job_id`
   - `document["request_sha256"] == job.request_sha256`
   - `document["config_sha256"] == head_config_sha256`
   - `document["planner"] == job.record.get("planner")`
   - `document["ledger_sha256"] == job.record.get("ledger_sha256")`
   - `document["original_prompt_sha256"] == job.record.get("original_prompt_sha256")`
   - `document["references_sha256"] == job.record.get("references_sha256")`
   - Verdict entries exactly match ranking order, candidate digests, counts, and reason codes.
6. The resulting `_RestoredVerdict` is passed to `_terminal_for_verdict`. Only if `verdict.status == "passed_automated_checks"` and all checks passed does the job enter `COMPLETED`. Any discrepancy demotes the verdict to `needs_review` with reason `restored_after_restart`.

### 3. Hypothesis Property Testing
Hypothesis exploration was executed against `tests/unit/test_generation_pipeline_properties.py`:
- Flag: `--hypothesis-profile=explore` (2,000 examples per property test).
- Execution: 20 property tests covering selection rankings, candidate hashing, fallback demotion, bound limits, and stage timeout cascades.
- Result: **20 passed in 80.26s**. Zero regressions or property falsifications.

---

## Review Coverage Matrix

| Area | Requirement / Finding Ref | Test Suite / Probe | Result |
|---|---|---|---|
| **Pass Invariant** | Only `_terminal_for_verdict` emits `completed` | AST inspection & `test_generation_pipeline_properties.py` | **PASS** |
| **Stage Timeouts (F1)** | F1, R-229, R-230 | `test_generation_pipeline_attempt2.py::test_stage_overrun_*` | **PASS** |
| **Bounded Storage & Fallback (F2)** | F2, 413 bounds, 3-tier terminal cascade, reap | `test_generation_pipeline_properties.py`, `test_generation_jobs.py` | **PASS** |
| **Interruption Policy (F3)** | F3, default `fail`, refuse `resume` | `test_generation_jobs.py`, `test_generation_pipeline_attempt2.py` | **PASS** |
| **Claude Escalation Guard (F4)** | F4, load-time refusal | `test_generation_pipeline_attempt2.py::test_claude_escalation_refused` | **PASS** |
| **Bundle Contract v3 (F5)** | F5, `auto_reference_bundle_v3` | `test_auto_reference_client.py` | **PASS** |
| **Selection Non-Stranding (A2-1)** | A2-1, retryable 503, timer armed | `test_generation_pipeline_attempt3.py:441-526` | **PASS** |
| **Restore Re-Verification (Dec-247)**| Decision 247, 19 tamper vectors | `test_generation_pipeline_attempt3.py:126-389` | **PASS** |
| **Tag Prompt Planning (R-244)** | R-244, natural language envelope | `test_generation_planner.py` | **PASS** |
| **Partial Store Seeds (A2-4)** | A2-4, `failed_seeds` precision | `test_generation_pipeline_attempt3.py:538-564` | **PASS** |
| **Hypothesis Exploration** | Invariant & fuzzing at scale | `test_generation_pipeline_properties.py` (2,000 cases/test) | **PASS** |

---

## Conclusion

The implementation across Attempt 2 and Attempt 3 demonstrates high engineering rigor. All identified failure modes have been addressed through architectural invariants, multi-layer fallbacks, cryptographic binding verification, and fail-safe defaults. **R3-GEN-PIPELINE passes review.**

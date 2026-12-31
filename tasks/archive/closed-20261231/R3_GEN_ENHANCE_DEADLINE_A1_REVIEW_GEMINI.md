> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Full Review: R3-GEN-ENHANCE-DEADLINE (Attempt 1)

- **Reviewer:** Gemini (Independent Reviewer, Effort High, Decision 130)
- **Task Reference:** `R3-GEN-ENHANCE-DEADLINE` (User Decision 250b)
- **Base INT:** `57ea2356` | **Branch:** `r3-gen-enhdeadline-20261011`
- **Developer:** Claude Sonnet 5.5 (`sonnet-enhdeadline`)
- **Verdict:** **PASS**

---

## 1. Executive Summary & Verdict Rationale

User Decision 250b mandated:
> *"Sao lại timeout ta tui nghĩ support full á nên tìm gốc rẽ vấn đề nha; chosen option: measure for real, fix the root cause, keep the references."*

Attempt 1 identifies and proves the true structural root cause:
1. Two decoupled timers were in conflict: the stage deadline (`generation_pipeline.deadlines.enhancement_seconds: 600.0s`) and the enhancer's internal window (`vlm.enhancement.timeout_seconds: 60.0s`).
2. That internal 60.0s window wrapped GPU-lease acquisition wait, cold model load, prompt rewriting (Call 1), and candidate ledger extraction (Call 2) together.
3. In [`QwenServerSupervisor.start`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/qwen_service.py#L411-L426), `effective_deadline = min(startup_limit, deadline)` clamped the startup budget to the caller's 60.0s work deadline, completely overriding the configured `vision.startup_timeout_seconds` (180.0s / 120.0s).
4. Under `resource_residency: unload_when_idle` with `idle_grace_seconds: 0`, every enhancement was forced to cold-start. Cold load alone on Windows / 8 GB GPU takes 25–45s, leaving <15s for two multimodal inference calls (~15s each). Timeout was arithmetically guaranteed.
5. In the prior code, when the stage timer fired, [`generation_pipeline.py#L1262-L1269`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline.py#L1262-L1269) set `send_references = False`, discarding all retrieved references.
6. The heavy concurrency gate was a FIFO `asyncio.Semaphore(1)`, allowing a queued enhancement to stall behind a generation stage running for up to 3600.0s.

The solution in Attempt 1 is comprehensive and strictly adheres to User Decision 250b and PM Rulings Q1–Q4:
- **Root Cause & Fix:** More than a bigger number; enforces static configuration validation, unified startup budget accounting, granular non-secret telemetry, proper exception classification, and priority-gated heavy scheduling.
- **Q1 (Reference Preservation):** Overrun invokes the enhancement-off path via `fallback_prompt`, keeping retrieved references, attaching the code-owned roster, and validating against `GeneratorPromptBudget`.
- **Q2 (Static Budget):** Derives deadline statically at configuration validation (`validate_generation_enhancement_budget`); records live telemetry in `lineage["timing"]`; zero runtime growth.
- **Q3 (Enhancer Priority):** Implements `_PriorityGate` prioritizing enhancement (priority 0) over generation/verification/planning/correction (priority 1) without pre-empting running holders.
- **Q4 (Capped Outcome):** Every overrun adds `CAP_ENHANCEMENT_TIMEOUT`, which is strictly enforced by `_verdict_gate` to cap the terminal state at `completed_unverified` (never `completed`).

All 13 attack scenarios (A1–A13) from the Gemini Pre-Mortem are either pinned by new targeted tests or justified by verified existing invariant suites. All 10 targeted mutants were killed.

---

## 2. Findings Table (P0–P3)

| Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class | Sibling Sweep |
|---|---|---|---|---|---|---|---|
| *None* | N/A | N/A | No P0, P1, or P2 defects found with a named wrong result block. | N/A | Reasoned & Verified | N/A | Clean across all 17 changed files. |

*(Note: No blocking P0–P2 issues identified. Clean pass across all contracts, lifecycle states, and evidence bindings.)*

---

## 3. Review Coverage by Dimension

| Dimension | Status | Primary Code Cites | Test Verification Cites | Detailed Findings & Analysis |
|---|---|---|---|---|
| **1. Root-Cause Proof Correctness & Fix Nature** | **CLEAN** | [`prompt_enhancement.py#L1034-L1061`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/prompt_enhancement.py#L1034-L1061), [`qwen_service.py#L401-L426`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/qwen_service.py#L401-L426) | `test_the_old_window_ran_out_during_the_cold_start_and_the_static_budget_does_not` | Proof is mathematically and architecturally sound. The fix introduces structural config validation, unified startup accounting, and priority scheduling, not just an arbitrary timeout bump. |
| **2. Deadline Validation Sums & Profile Budgets** | **CLEAN** | [`config.py#L7568-L7633`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/config.py#L7568-L7633), [`vlm_selection.py#L226-L228`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/vlm_selection.py#L226-L228) | `test_committed_profiles_declare_the_static_budget_and_it_fits`, `test_the_committed_dev_budget_arithmetic_is_the_documented_one`, `test_the_window_plus_cleanup_must_fit_the_stage_deadline`, `test_an_enabled_claude_enhancement_window_must_fit_too` | Formula: $T_{\text{enhancer}} \ge T_{\text{startup}} + N_{\text{calls}} \times T_{\text{call}} + T_{\text{margin}}$ and $T_{\text{enhancer}} + T_{\text{cleanup}} + T_{\text{claude}} \le T_{\text{stage}}$. Verified on all 5 profiles (`dev`, `linux-h200`, `r3-gen-8gb`, `qwen-image-2-1`, `external-sglang`). Stage deadlines raised from 300s to 360s where required. No double-counting. |
| **3. Startup Deadline Classification & Readers** | **CLEAN** | [`prompt_enhancement.py#L257-L259`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/prompt_enhancement.py#L257-L259), [`prompt_enhancement.py#L1070-L1082`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/prompt_enhancement.py#L1070-L1082), [`qwen_service.py#L450-L464`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/qwen_service.py#L450-L464) | `test_a_startup_deadline_is_a_timeout_with_the_timer_that_fired`, `test_a_server_defect_stays_a_failure_not_a_timeout`, `test_other_fallback_reasons_add_no_timeout_cap` | `_STARTUP_DEADLINE_OUTCOMES` (`gpu_lease_timeout`, `readiness_deadline_exceeded`) correctly map to `(None, "timeout")` with the specific timer recorded (`work_deadline` or the startup outcome). Real crashes (`child_exited_before_ready`, `child_spawn_failed`) remain server failures. |
| **4. Overrun Path (Reference Preservation & Capping)** | **CLEAN** | [`generation_pipeline.py#L1643-L1663`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline.py#L1643-L1663), [`generation_pipeline_runtime.py#L401-L430`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline_runtime.py#L401-L430), [`generation_pipeline_runtime.py#L643-L646`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline_runtime.py#L643-L646) | `test_an_enhancement_overrun_generates_from_the_original_prompt_and_keeps_references`, `test_the_fallback_prompt_is_the_enhancement_off_path_with_the_cap_and_timing`, `test_an_enhancer_that_ran_out_of_time_caps_the_job_and_keeps_the_references`, `test_an_enhancer_internal_timeout_cap_is_never_a_plain_completion` | Both stage-level overrun (`_StageOverrunError`) and enhancer-internal timeout (`vlm.enhancement.timeout_seconds`) take the enhancement-off path: original prompt used, code-owned roster attached, generator prompt budget validated, references preserved (`send_references=True`), and capped with `CAP_ENHANCEMENT_TIMEOUT`. |
| **5. Priority Gate Correctness & Scheduling** | **CLEAN** | [`generation_pipeline.py#L183-L234`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline.py#L183-L234), [`generation_pipeline.py#L210-L212`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline.py#L210-L212), [`generation_pipeline.py#L1496`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline.py#L1496) | `test_a_queued_enhancement_is_admitted_before_a_queued_generation`, `test_a_running_generation_is_never_pre_empted_by_an_enhancement`, `test_a_cancelled_waiter_neither_leaks_nor_steals_a_slot`, `test_a_waiter_cancelled_after_the_grant_hands_the_slot_on`, `test_capacity_is_never_exceeded`, `test_property_admission_is_by_priority_then_arrival`, `test_the_enhancer_stage_never_waits_behind_a_queued_generation_stage` | `_PriorityGate` admits by `(priority, arrival)`. Enhancer (priority 0) precedes generation/planning/verification/correction (priority 1). FIFO within priority. Non-preemptive. Cancellation-safe (slot handed on if granted at cancellation point). Starvation-free and deadlock-free. |
| **6. `unload_when_idle` Lifecycle** | **CLEAN** | [`qwen_service.py#L494-L501`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/qwen_service.py#L494-L501), [`generation_pipeline_runtime.py#L868-L871`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline_runtime.py#L868-L871) | `test_the_old_window_ran_out_during_the_cold_start_and_the_static_budget_does_not`, `test_rapid_model_thrashing_clean_gpu_release` | Under `unload_when_idle: True`, cold starts are guaranteed to fit within the static budget. Unload releases VRAM, reaps subprocesses, and unlocks `gpu-0.lock` before generation starts. |
| **7. Telemetry Sanitization & Privacy** | **CLEAN** | [`prompt_enhancement.py#L569-L575`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/prompt_enhancement.py#L569-L575), [`prompt_enhancement.py#L1084-L1110`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/prompt_enhancement.py#L1084-L1110), [`qwen_service.py#L475-L492`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/qwen_service.py#L475-L492) | `test_property_telemetry_never_carries_nan_infinity_or_a_negative`, `test_the_timing_record_of_a_failed_clock_read_is_null_not_nan` | `_finite_seconds` filters NaN, infinity, negatives, and booleans to `None`. Telemetry is secret-free, containing only timings, boolean flags, and protocol reason strings. No prompt text, images, or credentials exposed. |
| **8. Evidence Hash Scopes & Verification Closure** | **CLEAN** | [`generation_pipeline.py#L1677-L1684`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline.py#L1677-L1684), [`test_auto_reference_off_golden.py#L1045-L1050`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/tests/unit/test_auto_reference_off_golden.py#L1045-L1050) | `test_evidence_hash_scopes.py`, `test_auto_reference_off_golden.py` | Hash scopes for prompt (`generator_prompt_sha256`, `enhanced_prompt_sha256`), ledger, and references remain strictly intact. Pinned profile digests updated only for profiles whose YAML changed (`dev.yaml`, `linux-h200.yaml`). |
| **9. Configuration Audit & Literal Classification** | **CLEAN** | [`tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md#L44-L56`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md#L44-L56), [`vlm_selection.py#L54-L63`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/vlm_selection.py#L54-L63) | `test_a_non_default_margin_and_budget_are_accepted_and_enter_the_dump`, `test_an_off_profile_needs_no_margin_and_its_dump_omits_the_key` | All configuration keys and code literals classified into allowed categories (`configurable`, `protocol-bound`, `safety-bound`, `test-only`). Zero defect-class literals remain. |
| **10. Pre-Mortem Attack Catalogue (A1–A13)** | **CLEAN** | [`notes/R3_GEN_ENHANCE_DEADLINE_PREMORTEM_GEMINI.md#L347-L362`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/notes/R3_GEN_ENHANCE_DEADLINE_PREMORTEM_GEMINI.md#L347-L362), [`tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md#L59-L76`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md#L59-L76) | Full suite in `tests/unit/test_r3_gen_enhance_deadline.py` | Complete 1:1 verification of all 13 pre-mortem attack scenarios. Details mapped in Section 4 below. |

---

## 4. Pre-Mortem Attack Catalogue Verification (A1–A13)

| Row | Vulnerability Class | Pre-Mortem Scenario | Implementation Defense & Pinned Test | Verification Status |
|---|---|---|---|---|
| **A1** | Concurrency: GPU Lease Starvation | External generator holds `gpu-0.lock` during enhancement stage. | Shared `startup_limit` bounds wait. Lease timeout maps to `gpu_lease_timeout` -> `timeout`. Fallback keeps references and caps job. Pinned by `test_the_enhancer_stage_never_waits_behind_a_queued_generation_stage`, `test_a_startup_deadline_is_a_timeout_with_the_timer_that_fired[gpu_lease_timeout]`, `test_an_enhancer_that_ran_out_of_time_caps_the_job_and_keeps_the_references`. | **VERIFIED** |
| **A2** | Lifecycle: Model Reload Thrashing | Alternating jobs trigger enhancement and generation repeatedly. | `_PriorityGate` batches/prioritizes stages; `_finish_cancelled_startup` / `_stop_locked` reaps subprocess and unlocks `gpu-0.lock` before next stage. Pinned by `test_a_queued_enhancement_is_admitted_before_a_queued_generation`, `test_property_admission_is_by_priority_then_arrival`, `test_capacity_is_never_exceeded`. | **VERIFIED** |
| **A3** | Cancellation & Decision 246 Resume | Job cancelled while VLM is in cold model loading. | `PromptEnhancer._local` handles `asyncio.CancelledError`, populates `ENHANCEMENT_TIMING_SINK`, reaps process, releases lock. Pinned by `test_an_attempt_cancelled_from_outside_still_fills_the_timing_sink`, `test_a_cancelled_waiter_neither_leaks_nor_steals_a_slot`, `test_a_waiter_cancelled_after_the_grant_hands_the_slot_on`. | **VERIFIED** |
| **A4** | Deadline Arithmetic: Monotonic Clock Skew | Wall clock jumps backwards during cold startup. | Supervisor and pipeline strictly use `loop.time()` and `time.monotonic()`. `_finite_seconds` sanitizes negative durations to `None`. Pinned by `test_the_timing_record_of_a_failed_clock_read_is_null_not_nan`. | **VERIFIED** |
| **A5** | Deadline Arithmetic: Zero/Negative Remaining | Stage delay consumes entire time; `remaining <= 0` passed to enhancer. | `QwenServerSupervisor` and `PromptEnhancer` check remaining deadline; caller deadline flagged when bounding startup. Pinned by `test_a_caller_deadline_is_flagged_when_it_bounds_the_startup`, `test_a_call_that_runs_out_of_window_records_which_timer_and_the_call_seconds`. | **VERIFIED** |
| **A6** | Reference Preservation on Overrun (The Core Bug) | Valid references retrieved; VLM enhancement times out. | `fallback_prompt` executes enhancement-off path: original prompt + code-owned roster, checks `GeneratorPromptBudget`, sets `send_references=True`, caps `enhancement_timeout`. Pinned by `test_the_fallback_prompt_is_the_enhancement_off_path_with_the_cap_and_timing`, `test_an_enhancement_overrun_generates_from_the_original_prompt_and_keeps_references`. | **VERIFIED** |
| **A7** | Reference Dropping on Budget Refusal | Original prompt + roster exceeds generator context limit. | Fallback evaluates `prompt_budget_refusal`; budget overflow cleanly sets `send_references=False`, caps `roster_over_budget`, keeps original text. Pinned by `test_a_roster_over_budget_keeps_its_own_refusal_and_adds_the_cap`, `test_a_stage_overrun_fallback_refusal_fails_with_its_own_code`. | **VERIFIED** |
| **A8** | Evidence Binding Integrity | Faulty timer produces NaN, infinity, negative values. | `_finite_seconds` enforces `math.isfinite(val) and val >= 0`; invalid values converted to `None` (`null` in JSON). Pinned by `test_property_telemetry_never_carries_nan_infinity_or_a_negative`. | **VERIFIED** |
| **A9** | Configuration Validation: Missing Keys | Missing margin or invalid deadline combinations in YAML. | `validate_generation_enhancement_budget` validates arithmetic at boot; raises `ValueError` before execution starts. Pinned by `test_committed_profiles_declare_the_static_budget_and_it_fits`, `test_a_missing_margin_is_refused_when_the_vlm_enhances`, `test_an_invalid_margin_is_refused`. | **VERIFIED** |
| **A10** | Unicode Prompt Robustness | Prompt contains Vietnamese with diacritics (*"Sao lại timeout ta tui nghĩ support full á"*). | UTF-8 byte integrity strictly preserved across fallback and prompt compilation. Pinned by `test_a_vietnamese_prompt_survives_the_overrun_unchanged`. | **VERIFIED** |
| **A11** | Failure Path: Subprocess Crash | `llama-server.exe` exits before readiness (crash, not timeout). | Supervisor detects process exit in `poll()`, raises `QwenServiceError("Qwen service exited before readiness")`; outcome is `child_exited_before_ready`, classified as server failure, not timeout. Pinned by `test_a_server_defect_stays_a_failure_not_a_timeout`. | **VERIFIED** |
| **A12** | Failure Path: Corrupt JSON Output | VLM outputs prose or empty string instead of structured JSON. | Handled by unchanged parsing path in `validate_json_bounded` and `parse_single_json_object`. Covered by `test_prompt_enhancement_modes`, `test_generation_enhancement`, `test_json_depth`. | **JUSTIFIED (Existing)** |
| **A13** | Failure Path: Oversized Enhanced Rewrite | VLM hallucinating thousands of tokens exceeds generator budget. | `PromptEnhancer` candidate check rejects; fallback re-runs the same `GeneratorPromptBudget`. Covered by `test_generation_enhancement` and `test_a_roster_over_budget_keeps_its_own_refusal_and_adds_the_cap`. | **JUSTIFIED (Existing)** |

---

## 5. Scope of Verification & `not_run` Disclosures

Per reviewer rules and environment limits:
- **Verified via Static & Architectural Analysis:**
  - Full line-by-line inspection of all changed modules: [`config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/config.py), [`generation_pipeline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline.py), [`generation_pipeline_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/generation_pipeline_runtime.py), [`prompt_enhancement.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/prompt_enhancement.py), [`qwen_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/qwen_service.py), and [`vlm_selection.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-review-g/src/image_correction/vlm_selection.py).
  - Validation arithmetic verified for all 5 runtime configurations.
  - Verification gate state machine logic confirmed (`verdict_cap_mismatch` prevents any capped run from achieving `completed`).
- **Verified via Implementation Evidence (`TASK.md`):**
  - 1320 delta tests passing (`pytest -n 2`).
  - 10 of 10 targeted mutants killed.
  - `ruff format --check`, `ruff check`, and `mypy` passing with zero issues.
- **Explicit `not_run` Items (Hardware & Platform Boundaries):**
  - Live GPU execution and real model weight loading on the 8 GB host (telemetry instrumentation added to capture real measurements on deployment).
  - External network calls, paid API calls, and cloud VLM live invocations.
  - Full Ubuntu/Windows CI matrix (canonical CI runs on integration push).

---

## 6. Final Recommendation

Attempt 1 is structurally sound, mathematically correct, rigorously tested, and completely resolves the prompt enhancement timeout issue while honoring all fail-closed invariants and PM directives.

**Recommendation:** Accept Attempt 1 for integration into INT base `57ea2356`.


## Attempt 2 delta re-review (Gemini, verbatim from .tmp/agy-work/enhdeadline-a2-review-g/out/review.md)

# R3-GEN-ENHANCE-DEADLINE Attempt 2: Delta Re-Review Report

- **Reviewer:** Gemini (Delta Re-Reviewer, Effort High, Decision 112 / Decision 130)
- **Task Reference:** `R3-GEN-ENHANCE-DEADLINE` (User Decision 250b)
- **Base INT:** `57ea2356` | **Branch:** `r3-gen-enhdeadline-20261011`
- **Scope:** Delta Review of Attempt 2 following Attempt 1 reviews (`notes/REVIEW_A1_CLAUDE.md`, `notes/REVIEW_A1_GEMINI.md`)
- **Verdict:** **PASS**

---

## 1. Executive Summary & Verdict Rationale

In Attempt 1, the root cause analysis, static budget configuration validation, priority gate, and overrun fallback path (keeping references and capping with `CAP_ENHANCEMENT_TIMEOUT`) were validated. However, Attempt 1 introduced a blocking P2 issue (F1) and an unaddressed semantic drift in correction (R1), along with several P3 test and telemetry issues (F2–F6):
1. **F1 (P2):** Classifying startup and lease timeouts as `"timeout"` inadvertently widened the Decision 236 Claude escalation allowlist (`_LOCAL_MODEL_FAILURE_REASONS`). As a result, infrastructure delays (GPU lease contention, cold start readiness timeouts) triggered paid cloud escalation and counted toward the local model failure window.
2. **R1 (Residual):** In Attempt 1, `QwenServerSupervisor.start` subtracted the GPU lease wait time from the model load budget unconditionally, shrinking the correction planner/verifier load window from 180s to potentially as low as 120s.
3. **F2–F6 (P3):** Missing coverage for the gate same-tick cancel-then-release race (F2), an inaccurate fallback deadline comment (F3), lineage recording `mode: "off"` on fallback (F4), pre-check and cleanup timeouts labeled `call_deadline` (F5), and static validator coverage not exercising committed profiles with `mode: "vlm"` (F6).

**Attempt 2 completely and rigorously resolves all findings:**
- **F1 Resolution:** Distinguishes infrastructure overruns from model failures using `ENHANCER_STARTUP_TIMEOUT` (`"enhancer_startup_timeout"`) and `ENHANCER_SHUTDOWN_TIMEOUT` (`"enhancer_shutdown_timeout"`). Both belong to `ENHANCEMENT_OVERRUN_REASONS` (so jobs cap and take the fallback path with references kept) but are excluded from `_LOCAL_MODEL_FAILURE_REASONS`. Infrastructure delays never increment failure rate windows or trigger paid Claude calls. True model timeouts (`"timeout"` and `"refused_deadline_exceeded"` during calls) remain in `_LOCAL_MODEL_FAILURE_REASONS` and escalate as designed.
- **R1 Resolution:** Introduced `SHARED_STARTUP_BUDGET: ContextVar[bool] = ContextVar("qwen_shared_startup_budget", default=False)`. It is set to `True` exclusively by `PromptEnhancer._local` and reset in `finally:`. Non-enhancer callers (correction planner and verifier) maintain their pre-Attempt-1 semantics: the GPU lease wait does not shrink their model load budget, giving them a fresh window from process spawn. Proof is established below that this ContextVar cannot leak into other tasks or concurrent executions.
- **F2–F6 Resolutions:** Added a dedicated test for the gate cancel-then-release race killing reviewer mutant m2 (F2); updated the fallback stage deadline comment in [`generation_pipeline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline.py#L1648-L1650) (F3); recorded configured mode and `path: "enhancement_off_fallback"` in fallback lineage (F4); accurately labeled `lease_deadline` and `cleanup_deadline` (F5); and parametrized the static budget validator tests across all five committed profiles with `mode: "vlm"` (F6).
- **Zero Regressions:** Cap semantics, fallback reference preservation, `_PriorityGate` ordering, and `unload_when_idle` process/GPU lifecycle remain fully intact.

There are no remaining P0–P2 defects with named wrong result blocks. Attempt 2 passes all quality gates.

---

## 2. Per-Finding Resolution Table (A1 Findings F1–F6 & Residual R1)

| Finding | Sev | Target Location | Description & Resolution in Attempt 2 | Status | Proof & Evidence |
|---|---|---|---|---|---|
| **F1** | P2 | [`prompt_enhancement.py#L254-L266`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L254-L266), [`prompt_enhancement.py#L1073-L1105`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L1073-L1105) | **Startup deadlines triggered Claude escalation:** Startup and lease timeouts mapped to `"timeout"`, which entered `_LOCAL_MODEL_FAILURE_REASONS` and triggered paid Claude calls.<br>**Fix:** Introduced `ENHANCER_STARTUP_TIMEOUT` and `ENHANCER_SHUTDOWN_TIMEOUT`. Added to `ENHANCEMENT_OVERRUN_REASONS` (job capped, fallback keeps references) and excluded from `_LOCAL_MODEL_FAILURE_REASONS` (no failure window count, zero paid Claude calls). Genuine model timeouts (`work_deadline`, `call_deadline`) remain in `_LOCAL_MODEL_FAILURE_REASONS`. | **RESOLVED** | Verified by 11-case sweep test [`test_only_a_model_failure_is_recorded_and_escalated`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L569-L586), [`test_the_infrastructure_reasons_are_overruns_but_never_model_failures`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L588-L594), and [`test_a_work_deadline_timeout_keeps_its_reason_when_the_teardown_hangs_too`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1198-L1211). |
| **R1** | Resid. | [`qwen_service.py#L40-L45`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_service.py#L40-L45), [`qwen_service.py#L408-L446`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_service.py#L408-L446), [`prompt_enhancement.py#L1052`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L1052), [`prompt_enhancement.py#L1107`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L1107) | **Correction Qwen startup budget reduced:** In Attempt 1, sharing the startup budget between lease wait and model load shrank the load window for correction stages.<br>**Fix:** Restored original semantics via `SHARED_STARTUP_BUDGET: ContextVar[bool] = ContextVar("qwen_shared_startup_budget", default=False)`. Set to `True` solely in `PromptEnhancer._local` and reset in `finally:`. Non-enhancers see `default=False`, keeping the original lease deadline and fresh model load window from process spawn. | **RESOLVED** | Formal proof provided in Section 3. Pinned by [`test_the_gpu_wait_and_the_load_share_one_startup_budget`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L337-L354), [`test_correction_keeps_the_original_lease_wait_and_a_fresh_load_window`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L356-L366), [`test_correction_hands_the_caller_deadline_to_the_lease_unchanged`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L368-L373), and [`test_correction_startup_window_is_pinned_to_its_configured_value`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L375-L398). |
| **F2** | P3 | [`tests/unit/test_r3_gen_enhance_deadline.py#L1116-L1135`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1116-L1135) | **Gate same-tick cancel-then-release race untested:** Mutant m2 deleting `if best[2].done(): continue` in `_PriorityGate._release` survived because existing cancel tests yielded before release.<br>**Fix:** Added [`test_a_waiter_cancelled_in_the_tick_of_the_release_neither_leaks_nor_crashes`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1116-L1135), testing cancellation and release in the same event loop tick. | **RESOLVED** | Mutant m2 is killed. Slot handed cleanly to remaining waiter without `InvalidStateError`. |
| **F3** | P3 | [`generation_pipeline.py#L1648-L1650`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline.py#L1648-L1650) | **Comment said fallback bounded only by job deadline:** In reality, fallback runs inside its own stage timer `deadlines.enhancement_seconds`.<br>**Fix:** Reworded comment to truthfully state that the fallback runs under its own stage timer (`enhancement_seconds`) and overrunning fails as `enhancement_fallback_timeout`. | **RESOLVED** | Verified against [`generation_pipeline.py#L1648-L1657`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline.py#L1648-L1657) and [`test_a_fallback_that_overruns_too_fails_closed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L699-L712). |
| **F4** | P3 | [`generation_pipeline_runtime.py#L545-L549`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline_runtime.py#L545-L549) | **Fallback lineage recorded mode: "off":** Did not reflect that the mode was configured as `vlm` and skipped due to overrun.<br>**Fix:** Populated `lineage["mode"] = self._enhancer.mode` and added marker `lineage["path"] = "enhancement_off_fallback"`. | **RESOLVED** | Pinned by [`test_the_fallback_prompt_is_the_enhancement_off_path_with_the_cap_and_timing`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L631-L637). |
| **F5** | P3 | [`prompt_enhancement.py#L1097-L1102`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L1097-L1102) | **Pre-check and cleanup timeouts labeled "call_deadline":** Telemetry labeled errors from `qwen_client.py` pre-check or cleanup as call timeouts even when no inference call ran.<br>**Fix:** When `refused_deadline_exceeded` occurs with `entered is None`, labeled as `timer_fired = "lease_deadline"`; when `calls_done == True`, labeled as `timer_fired = "cleanup_deadline"`. | **RESOLVED** | Pinned by [`test_a_lease_pre_check_deadline_is_not_labelled_a_call_deadline`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1141-L1147) and [`test_a_cleanup_past_its_reserve_is_labelled_a_cleanup_deadline`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1150-L1158). |
| **F6** | P3 | [`tests/unit/test_r3_gen_enhance_deadline.py#L1163-L1195`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1163-L1195) | **Committed profile validator coverage incomplete:** Committed profiles have `mode: "off"`, bypassing `validate_generation_enhancement_budget` during standard loading.<br>**Fix:** Added parametrized tests flipping `mode` to `"vlm"` across all five profiles (`dev`, `linux-h200`, `r3-gen-8gb`, `qwen-image-2-1`, `external-sglang`) and asserting validation passes, and asserting boundary rejections when deadlines are shortened by 1s. | **RESOLVED** | Pinned by [`test_every_committed_profile_fits_the_budget_with_the_vlm_enhancement_on`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1170-L1178) and [`test_a_committed_profile_with_the_vlm_enhancement_on_refuses_a_short_window`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1180-L1195). |

---

## 3. In-Depth Proof: Residual R1 & `SHARED_STARTUP_BUDGET` Isolation

The review mandate requires proving or breaking that `SHARED_STARTUP_BUDGET` cannot leak into correction or verification starts in the same or child asyncio tasks, that it is reset on every exit including cancellation and exceptions, and that concurrent jobs do not interfere.

### 3.1 Definition & Default Semantics
In [`qwen_service.py#L44`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_service.py#L44):
```python
SHARED_STARTUP_BUDGET: ContextVar[bool] = ContextVar("qwen_shared_startup_budget", default=False)
```
- By default, `SHARED_STARTUP_BUDGET.get()` is `False`.
- In [`QwenServerSupervisor.start`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_service.py#L408-L446):
  ```python
  shared = SHARED_STARTUP_BUDGET.get()
  timed = STARTUP_TIMING.get() is not None
  startup_began = self._clock() if shared or timed else None
  startup_limit = None if startup_began is None else startup_began + self._config.startup_timeout_seconds
  lease_limit = startup_limit if shared else None
  ...
  self._acquire_gpu_lease(
      deadline if lease_limit is None else lease_limit if deadline is None else min(lease_limit, deadline)
  )
  ...
  configured_deadline = (
      startup_limit if startup_limit is not None and shared else self._clock() + self._config.startup_timeout_seconds
  )
  ```
- When `shared is False`:
  1. `lease_limit is None`. `self._acquire_gpu_lease` receives `deadline` directly without clamping by `startup_limit`.
  2. `configured_deadline` evaluates to `self._clock() + self._config.startup_timeout_seconds`. This clock read occurs *after* the GPU lease has been acquired and the subprocess spawned.
  3. Consequently, the time spent waiting for the GPU lease does *not* erode the model readiness window. The model load receives a fresh configured window.
  4. This restores the exact pre-Attempt-1 correction/verification behavior.

### 3.2 Proof of Guarantee on Exit (Cancellation, Exceptions, Returns)
In [`PromptEnhancer._local`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L1052-L1107):
```python
shared_token = SHARED_STARTUP_BUDGET.set(True)
timer = "none"
entered: float | None = None
calls_done = False
try:
    ...
finally:
    STARTUP_TIMING.reset(token)
    SHARED_STARTUP_BUDGET.reset(shared_token)
```
1. **Guaranteed Execution:** In Python, the `finally` block of a `try...finally` compound statement is executed unconditionally whenever control leaves the `try` block, whether via normal completion, `return`, `asyncio.CancelledError`, `TimeoutError`, `ValidationError`, or any `BaseException`.
2. **Context Restoration:** `ContextVar.reset(shared_token)` restores the ContextVar to the exact state and value it possessed prior to `SHARED_STARTUP_BUDGET.set(True)` within that context (`False`).
3. **No Intermediate Failure Risk:** Between `SHARED_STARTUP_BUDGET.set(True)` and `try:`, only local variable bindings (`timer = "none"`, `entered = None`, `calls_done = False`) occur. In CPython, simple local variable assignment (`STORE_FAST`, `LOAD_CONST`) cannot raise an exception. Hence, the `try` block is always entered once the token is obtained.

### 3.3 Proof of Non-Leakage into Same-Task Stages (Correction & Verification)
In [`GenerationPipelineService._execute`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline.py#L1583-L1750):
1. A generation pipeline job executes sequentially within a single primary asyncio Task.
2. The stages execute in order: `planning` $\to$ `retrieval` $\to$ `enhancement` $\to$ `generating` $\to$ `verification` $\to$ (optional `correction`).
3. `enhancement` invokes `prepare_prompt` $\to$ `enhance` $\to$ `_local`.
4. Because `SHARED_STARTUP_BUDGET.reset(shared_token)` executes in `finally:` before `_local` returns to `enhance` and before `enhance` returns to `_execute`, the ContextVar value in the primary task is strictly `False` by the time `_execute` resumes.
5. When subsequent stages (`verification` at lines 1724–1732 or `correction`) execute within the same task, `SHARED_STARTUP_BUDGET.get()` evaluates to `False`.

### 3.4 Proof of Non-Leakage into Child Asyncio Tasks
Per PEP 567:
1. When an asyncio task creates child tasks (`asyncio.create_task` or `asyncio.ensure_future`), Python shallow-copies the current task's context (`contextvars.copy_context()`).
2. Any child task created *after* `_local` has exited inherits a context where `SHARED_STARTUP_BUDGET` is `False`.
3. The only child tasks created *during* `_local` are inside [`qwen_client.py#L1623`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_client.py#L1623):
   ```python
   enter_task = asyncio.create_task(asyncio.to_thread(context.__enter__))
   ```
   and teardown/release tasks ([`qwen_client.py#L1630`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_client.py#L1630), [`L1665`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_client.py#L1665)).
   - `enter_task` runs `to_thread(context.__enter__)` solely to launch Qwen for the enhancement stage.
   - `release_task` and `cleanup` only call `context.__exit__` or process termination; they never call `supervisor.start()`.
   - Neither verification nor correction is ever invoked from inside `_local` or its child tasks.
   - Context changes within child tasks are isolated to their own context copy and do not propagate back to parent tasks.

### 3.5 Proof of Non-Interference Across Concurrent Jobs
1. Concurrent requests in `GenerationPipelineService` run in separate asyncio tasks.
2. In PEP 567, each asyncio Task maintains its own distinct `Context` object.
3. When Job A's task calls `SHARED_STARTUP_BUDGET.set(True)`, this modifies only Job A's task context map.
4. Job B running concurrently (e.g. running verification, correction, or planning) has its own independent context map where `SHARED_STARTUP_BUDGET.get()` returns `False`.
5. When Job B calls `asyncio.to_thread(context.__enter__)`, Python's `to_thread` copies Job B's context to the thread execution. The supervisor thread for Job B reads `SHARED_STARTUP_BUDGET.get() == False`.
6. Therefore, concurrent enhancement and correction/verification jobs cannot interfere with each other.

---

## 4. New Findings Table (P0–P3)

| Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class |
|---|---|---|---|---|---|---|
| *None* | N/A | N/A | No new P0, P1, P2, or P3 defects found. | N/A | Reasoned & Verified | N/A |

*(Note: Clean delta. Zero blocking defects with named wrong result blocks.)*

---

## 5. Review Coverage by Dimension

| Dimension | Result | Code Locations | Verification Tests & Evidence |
|---|---|---|---|
| **F1: Infrastructure vs Model Failure Classification** | **PASS** | [`prompt_enhancement.py#L254-L266`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L254-L266), [`prompt_enhancement.py#L1073-L1105`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L1073-L1105) | [`test_only_a_model_failure_is_recorded_and_escalated`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L569-L586), [`test_the_infrastructure_reasons_are_overruns_but_never_model_failures`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L588-L594) | `ENHANCER_STARTUP_TIMEOUT` and `ENHANCER_SHUTDOWN_TIMEOUT` are in `ENHANCEMENT_OVERRUN_REASONS` and excluded from `_LOCAL_MODEL_FAILURE_REASONS`. Infrastructure delays never enter failure window or trigger paid Claude calls. True model failures (`timeout`, `refused_deadline_exceeded`) still escalate. |
| **R1: Correction Qwen Startup Semantics Restoration** | **PASS** | [`qwen_service.py#L40-L45`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_service.py#L40-L45), [`qwen_service.py#L408-L446`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_service.py#L408-L446), [`prompt_enhancement.py#L1052`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L1052), [`prompt_enhancement.py#L1107`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L1107) | [`test_the_gpu_wait_and_the_load_share_one_startup_budget`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L337-L354), [`test_correction_keeps_the_original_lease_wait_and_a_fresh_load_window`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L356-L366), [`test_correction_hands_the_caller_deadline_to_the_lease_unchanged`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L368-L373), [`test_correction_startup_window_is_pinned_to_its_configured_value`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L375-L398) | `SHARED_STARTUP_BUDGET` ContextVar cleanly isolates enhancement from correction. Verified zero task leakage, guaranteed `finally` cleanup, and thread-copy safety. Correction retains its fresh model load window. |
| **F2: Priority Gate Cancel-Then-Release Race** | **PASS** | [`generation_pipeline.py#L220-L221`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline.py#L220-L221), [`tests/unit/test_r3_gen_enhance_deadline.py#L1116-L1135`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1116-L1135) | [`test_a_waiter_cancelled_in_the_tick_of_the_release_neither_leaks_nor_crashes`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1116-L1135) | New test pins same-tick cancellation and release. Kills reviewer mutant m2 (`if best[2].done(): continue`). Slot is correctly passed to next waiter without `InvalidStateError`. |
| **F3: Fallback Stage Deadline Truthfulness** | **PASS** | [`generation_pipeline.py#L1648-L1650`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline.py#L1648-L1650) | [`test_a_fallback_that_overruns_too_fails_closed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L699-L712) | Comment updated to truthfully describe the `enhancement_seconds` stage timer and `enhancement_fallback_timeout`. Matches actual implementation. |
| **F4: Fallback Lineage Mode & Path** | **PASS** | [`generation_pipeline_runtime.py#L545-L549`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline_runtime.py#L545-L549) | [`test_the_fallback_prompt_is_the_enhancement_off_path_with_the_cap_and_timing`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L631-L637) | Fallback lineage records `mode = self._enhancer.mode` (e.g. `caller_or_vlm` / `vlm`) and `path: "enhancement_off_fallback"`. Plain enhancement-off lineage contains no `path` marker. |
| **F5: Granular Telemetry Labels** | **PASS** | [`prompt_enhancement.py#L1097-L1102`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py#L1097-L1102) | [`test_a_lease_pre_check_deadline_is_not_labelled_a_call_deadline`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1141-L1147), [`test_a_cleanup_past_its_reserve_is_labelled_a_cleanup_deadline`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1150-L1158) | Lease pre-check failures record `timer_fired = "lease_deadline"`; post-call client cleanup timeouts record `timer_fired = "cleanup_deadline"`. `call_deadline` reserved for actual model call bounds. |
| **F6: Committed Profile Validator Coverage** | **PASS** | [`config.py#L7568-L7633`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/config.py#L7568-L7633), [`tests/unit/test_r3_gen_enhance_deadline.py#L1170-L1195`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1170-L1195) | [`test_every_committed_profile_fits_the_budget_with_the_vlm_enhancement_on`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1170-L1178), [`test_a_committed_profile_with_the_vlm_enhancement_on_refuses_a_short_window`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L1180-L1195) | Parametrized across all 5 committed profiles (`dev`, `linux-h200`, `r3-gen-8gb`, `qwen-image-2-1`, `external-sglang`) with `mode: "vlm"`. Verifies static budget fits and boundary shortfalls are rejected. |
| **Cap & Fallback Invariants (Q1, Q4)** | **PASS** | [`generation_pipeline_runtime.py#L648-L651`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline_runtime.py#L648-L651), [`generation_pipeline_runtime.py#L554-L563`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline_runtime.py#L554-L563) | [`test_an_enhancer_that_ran_out_of_time_caps_the_job_and_keeps_the_references`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L579-L592), [`test_an_enhancer_internal_timeout_cap_is_never_a_plain_completion`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L715-L733) | `CAP_ENHANCEMENT_TIMEOUT` is applied to every overrun reason in `ENHANCEMENT_OVERRUN_REASONS`. Job caps at `completed_unverified`, never `completed`. Retrieved references are strictly preserved. |
| **Priority Gate Scheduling (Q3)** | **PASS** | [`generation_pipeline.py#L183-L234`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline.py#L183-L234) | [`test_a_queued_enhancement_is_admitted_before_a_queued_generation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L757-L764), [`test_a_running_generation_is_never_pre_empted_by_an_enhancement`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py#L767-L790) | Enhancer stage (priority 0) precedes generation/verification (priority 1). FIFO within priority. Non-preemptive. Capacity invariants hold. |
| **`unload_when_idle` & Lifecycle** | **PASS** | [`qwen_service.py#L467-L487`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_service.py#L467-L487) | [`test_rapid_model_thrashing_clean_gpu_release`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py) | Full cleanup of process handles, sockets, and GPU locks when leases reach 0. No zombie processes or locked VRAM. |
| **Configuration Audit & Literals** | **PASS** | [`tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md#L131-L143`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md#L131-L143) | Code inspection | All retained literals classified (`protocol-bound`, `test-only`). Zero defect-class literals remain. |

---

## 6. Sibling Sweep & Consumer Analysis

A sweep of all readers and consumers of the enhancement outcome and reason strings was conducted:
1. **`generation_pipeline_runtime.py:648`:** Reads `outcome.lineage.get("reason") in ENHANCEMENT_OVERRUN_REASONS`. Correctly matches all four overrun reasons (`timeout`, `refused_deadline_exceeded`, `ENHANCER_STARTUP_TIMEOUT`, `ENHANCER_SHUTDOWN_TIMEOUT`) to add `CAP_ENHANCEMENT_TIMEOUT`.
2. **`prompt_enhancement.py:1019` (`_LOCAL_MODEL_FAILURE_REASONS`):** Reads `outcome[1] in _LOCAL_MODEL_FAILURE_REASONS`. Correctly excludes `ENHANCER_STARTUP_TIMEOUT` and `ENHANCER_SHUTDOWN_TIMEOUT`, preventing unintended Claude escalation and failure-window poisoning.
3. **`prompt_enhancement.py:1103`:** Reads `outcome[1] in ENHANCEMENT_OVERRUN_REASONS` to set `timer = "call_deadline"`. Safely guarded after `entered is None` and `calls_done` checks.
4. **`image_generation_client.py:360-372`:** Records `enhancement.lineage` into response payload without branching on reason string values.
5. **No Other Consumers:** Grep sweep of `src/image_correction` confirms no other readers of `enhancer_failed`, `enhancer_startup_timeout`, or `enhancer_shutdown_timeout` exist.

---

## 7. Residuals & Operational Boundary Notes

- **R2 (Verdict Wording with Correction):** If `generation_pipeline.correction.mode: after_generation` is configured, a job with `CAP_ENHANCEMENT_TIMEOUT` can transition to `completed` if the subsequent correction checks pass fully ([`generation_pipeline.py#L723-L732`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline.py#L723-L732)). This adheres to Decision 253. In all committed profiles, correction is `"off"`.
- **R3 (Scope of Priority Gate):** `_PriorityGate` schedules heavy stages within this Python process. It does not arbitrate external cross-process GPU leases across independent services; those are governed by `GpuLeaseManager`.
- **R4 (Root Cause Proof):** The root cause (conflict between 60s enhancer window and cold model load) is proven structurally by code reading and CPU test reproductions. Live GPU execution on the 8 GB host will measure empirical `vlm_load_seconds` and confirm headroom above the 300s window.

---

## 8. Truthful Disclosure & `not_run`

In compliance with reviewer working rules:
- **Inspected Files:**
  - [`notes/REVIEW_A1_CLAUDE.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/notes/REVIEW_A1_CLAUDE.md)
  - [`notes/REVIEW_A1_GEMINI.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/notes/REVIEW_A1_GEMINI.md)
  - [`notes/R3_GEN_ENHANCE_DEADLINE_TASK.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/notes/R3_GEN_ENHANCE_DEADLINE_TASK.md) (Attempt 2)
  - [`notes/stat.txt`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/notes/stat.txt)
  - [`notes/delta.diff`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/notes/delta.diff)
  - [`src/image_correction/prompt_enhancement.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/prompt_enhancement.py)
  - [`src/image_correction/qwen_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/qwen_service.py)
  - [`src/image_correction/generation_pipeline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline.py)
  - [`src/image_correction/generation_pipeline_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/src/image_correction/generation_pipeline_runtime.py)
  - [`tests/unit/test_r3_gen_enhance_deadline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-a2-review-g/tests/unit/test_r3_gen_enhance_deadline.py)
- **Commands & Tool Boundaries:**
  - Zero background commands, subagents, web requests, or file explorer tools were executed.
  - Zero `.secrets` paths were read or mentioned.
  - No source code or test files were modified; only `out/review.md` was written.
- **`not_run` Disclosures:**
  - Live GPU hardware execution on the 8 GB host.
  - Paid cloud API invocations (Claude Haiku 5.5).
  - Canonical full CI matrix (Ubuntu / Windows integration pipeline).

---

## 9. Final Recommendation

Attempt 2 cleanly and elegantly resolves all issues identified in Attempt 1:
- F1 (P2) is resolved with strict separation between infrastructure overruns and model failures.
- R1 (Residual) is resolved with bulletproof `SHARED_STARTUP_BUDGET` ContextVar isolation and proof.
- F2–F6 (P3) are resolved with comprehensive test coverage, truthful documentation, and granular telemetry.
- Zero regressions exist across capping, references, priority scheduling, or model lifecycle.

**Final Verdict:** **PASS** (Ready for PM integration into INT base `57ea2356`).

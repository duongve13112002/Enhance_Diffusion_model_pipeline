> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review: R3-POLICY-CHOICES

**Reviewer:** `opus-policy-choices-rev` (`opus-qa-high`, Claude Opus 5.5 simulation)  
**Target:** Branch work (`notes/delta.diff`, 149 files) & merge conflict resolution (`notes/merge-resolution.diff`) at feecc8b9  
**Verdict:** **ACCEPT**

---

### Findings (Decision 112)

- **P0–P2 Defects:** None.
- **P3 Observations / Workspace Notes:**
  - `tasks/R3_POLICY_CHOICES_TASK.md` was absent in this workspace; marked as not checked per brief line 67 instructions. All checks were conducted against `notes/delta.diff`, `notes/merge-resolution.diff`, and workspace configuration / source tree.
  - Docs: Task documentation updates deferred to PM acceptance per brief section 7.

---

### Coverage Table

| Area | Checks & Invariants | Status | Evidence / Notes |
| :--- | :--- | :---: | :--- |
| **1. Permissions (321(3), 329)** | Widening permissions (`pose_change`, `layout_change`, `global_edit`, `partial_result`) never default-filled; all required in `GenerationCorrectionPermissions`. Flow off by default (`generation_pipeline.correction.mode: "off"`). Checked against `policy.allow_*` at job submission. | CLEAN | `config.py:4460`, `correction_jobs_api.py:348`, `test_generation_correction_config.py:194` |
| **2. Partial Results (333(3))** | Requires `correction.review.mode == "automatic"`. Labelled on `_job_response` (`CorrectionPartialResult`). Enforces `passed: Literal[False]`. Unverifiable results never pass (`COMPLETED_UNVERIFIED`). | CLEAN | `config.py:4412`, `correction_jobs_api.py:410`, `result_gate.py:187`, `test_generation_correction_stage.py:706` |
| **3. Warm Pool (320(2), 334(2))** | `shared_gpu_residency` strictly `refuse`/`allow`. `allow` requires `host_lease` and `contention_poll_seconds`. Explicit RAM/VRAM/CPU budgets required. `ResourceManager` handles idle grace, stop timer cancellation on acquire/close, and host lease teardown. `gpu-lease/2` published for VLM, embedding, SAM3, and SDXL editor. FLUX.2/Qwen-Image refuse warm persistence. Worker releases memory by child process exit. `GpuLeaseManager` marker file ops atomic under `_state` lock. | CLEAN | `resources.py:340`, `gpu_lease.py:215`, `editor_service.py:180`, `sam3_process.py:239`, `test_warm_resources.py:14592`, `test_warm_resources_shared_gpu.py:15054` |
| **4. Retries & Planner** | `transport_retries: 0` default across all 8 profiles (321(2)). Gemini models verified against `approved_models` and `GEMINI_REVIEWED_MODELS` with kind validation. Planner chain strictly validated against Claude/Gemini switches. Claude ledger worst-case budget intact after merge. | CLEAN | `config.py:1410,2150,2308`, `test_gemini_reference_smoke.py:11100`, `test_verifier_select.py:62` |
| **5. Decision 315** | Every new residency, permission, and retry key is required without source clamps. Validated profile overrides reach services. Golden profiles explicitly updated with non-widening values. Non-default override tests verified. | CLEAN | `test_warm_pool_config.py:14530`, `test_generation_correction_config.py:13333`, `test_token_limit_config.py:14026` |
| **6. Merge Resolution** | `count_verification` block cleanly structures route (`claude`, `sam`, `agreement`, `none`, `vlm`), qualification, and enforcement; legacy count keys rejected. `result_gate.py` early check ensures editor-placed unverified results cannot pass. Marker race condition resolved. | CLEAN | `notes/merge-resolution.diff`: `candidate_coordinator.py`, `config.py`, `result_gate.py`, `gpu_lease.py` |
| **7. Tests Coverage** | Comprehensive unit, property (Hypothesis), contract, and failure tests present across permissions, warm pool lifecycle, memory metrics, lease contention, and planner chains. | CLEAN | `tests/unit/test_warm_resources*.py`, `test_process_memory.py`, `test_generation_correction*.py` |

---

### Conclusion

The changes introduce strict fail-closed authorization, robust warm-pool lifecycle controls with explicit resource budgets and atomic contention releases, compliant retry policies, and an error-free merge resolution. **Recommendation: ACCEPT.**

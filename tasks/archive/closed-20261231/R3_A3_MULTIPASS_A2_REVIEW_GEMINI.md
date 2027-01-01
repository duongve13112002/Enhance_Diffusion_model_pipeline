> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3-MULTIPASS Attempt a2 Delta Re-Review

### Files Inspected
- `notes/R3_A3_MULTIPASS_REVIEW_CLAUDE.md`
- `notes/R3_A3_MULTIPASS_REVIEW_SOL.md`
- `notes/a2-delta.diff`
- `src/reference_multipass.py` (context)
- `src/reference_pass_execution.py` (context)
- `src/correction_jobs.py` (context)
- `src/correction_pipeline.py` (context)

## 1. Verdict
**PASS**. All findings F1–F4 and S1–S6 are resolved as a class with tracked tests proving coverage. No P0–P2 regressions were introduced in the changed lines; all user requirements are satisfied in post-a2 code.

## 2. Findings Resolution Matrix (F1–F4, S1–S6)

| Finding | Fixed as Class | Diff Hunk & File:Line | Tracked Test(s) | Sibling Form Left Open |
|---|---|---|---|---|
| **F1** (P1, native preservation route fails) | Yes | `src/image_correction/correction_composition.py:107,115-116`<br>`src/image_correction/correction_pipeline.py:1198-1207` | `test_native_semantic_happy_chain_and_full_regions`<br>`test_original_preservation_detects_or_reconstitutes_raw_background_drift` | None. Native passes `diagnostic_support_mask_png`; `raw_support_mask_png` strictly gated on `is_composite`. |
| **F2** (P2, prompt protects later objects) | Yes | `src/image_correction/reference_multipass.py:96-121`<br>`src/image_correction/reference_pass_execution.py:197-224`<br>`src/image_correction/visual_composition.py:484-480` | `test_future_dependent_obligations_are_absent_from_editor_prompts`<br>`test_native_semantic_happy_chain_and_full_regions`<br>`test_real_visual_adapter_receives_whole_region_union` | None. Future/dependent obligations excluded from pass prompts; whole-region union supplied to final verifier. |
| **F3** (P2, dormant auto cap forces split) | Yes | `src/image_correction/reference_pass_execution.py:84-91` | `test_off_mode_ignores_dormant_auto_cap` | None. `total_reference_limit` applies only when `settings.mode == "auto"`; `ReferenceSupport.NONE` handled. |
| **F4** (P2, unconfigurable pass timeout) | Yes | `src/image_correction/config.py:5058` | `test_deadline_fit_only_when_enabled`<br>`test_execution_reserves_final_verification_time` | None. Candidate deadline envelope validation gated on `multipass.enabled`; profile default migration is separate (R-058). |
| **S1** (P2, native semantic verifier crash) | Yes | `src/image_correction/correction_composition.py:107,115-116`<br>`src/image_correction/correction_pipeline.py:1198-1207` | `test_native_semantic_happy_chain_and_full_regions`<br>`test_original_preservation_detects_or_reconstitutes_raw_background_drift` | None (same root as F1). Non-composite passes cumulative diagnostic mask without verifier crash. |
| **S2** (P2, scoped auto finalization refuses siblings) | Yes | `src/image_correction/auto_references.py:336-340,622,648-652`<br>`src/image_correction/reference_pass_execution.py:570-606` | `test_scoped_allocation_identity_keeps_original_evidence`<br>`test_enabled_auto_two_object_chain_real_scoped_allocation` | None. Identity scoped by `selected_edit_ids` per pass; terminal step verifies full expected edit coverage. |
| **S3** (P2, Gemini request ID collision) | Yes | `src/image_correction/reference_multipass.py:83-95`<br>`src/image_correction/correction_composition.py:492-494`<br>`src/image_correction/correction_pipeline.py:1074-1079` | `test_pass_ids_are_stable_distinct_and_real_gemini_ledger_replay_refuses`<br>`test_pass_call_identity_binding_property` | None. Deterministic request ID hashes ordinal, scope, source hash; verification request ID synced. |
| **S4** (P2, future object in mandatory preservation) | Yes | `src/image_correction/reference_multipass.py:96-121`<br>`src/image_correction/reference_pass_execution.py:197-224` | `test_future_dependent_obligations_are_absent_from_editor_prompts` | None (same root as F2). Pending requirements/preservation filtered from prompt during pass derivation. |
| **S5** (P2, unbound budget on explicit auto exit) | Yes | `src/image_correction/auto_reference_stage.py:8-15,23-30,464-477`<br>`src/image_correction/reference_pass_execution.py:124-131` | `test_explicit_auto_planning_exit_integrates_and_legacy_counter_refuses` | None. Planning short-circuits initialize `execution_extra_vlm_calls_remaining`; bundle-free material bypasses bundle check. |
| **S6** (P2, budget pool not job-owned) | Yes | `src/image_correction/correction_jobs.py:725-778,3519-3530`<br>`src/image_correction/reference_pass_execution.py:123-143` | `test_job_owned_atomic_budget_survives_reopen_failure_and_cancellation`<br>`test_candidate_continuation_cannot_recreate_spent_extra_pool`<br>`test_budget_claim_respects_single_record_transaction_profile` | None. Durable SQLite tables track initial/remaining budget and claimed normal calls across candidates/processes. |

## 3. Regressions in Changed Lines

| Severity | File:Line | Concrete Scenario | Observed vs Expected | Bug Class | Minimal Fix |
|---|---|---|---|---|---|
| None (P0–P2) | N/A | None reproduced or reasoned across changed lines | Matches expected specifications | None | None |

*Non-blocking observation (P3)*: `src/image_correction/reference_pass_execution.py:456-459` appends `"multipass_partial_candidate"` to `reason_codes` when `not multipass_whole_verified`. This intentionally addresses reviewer note N3 to label partial candidates on review surfaces without altering gate logic.

## 4. User Requirements Verification

| Requirement | Status | Post-a2 Implementation Evidence & Verification |
|---|---|---|
| **Optional multi-pass default off** | PASS | `config.py:4950` default `enabled: bool = False`; all committed profiles declare `false`; `reference_pass_execution.py:57-58` returns `None` for single-pass when disabled. |
| **Previous output is next source** | PASS | `reference_pass_execution.py:145,283` tracks `previous = result.final_candidate`; retargeted via `retarget_pass_source`; transport source updated per pass. |
| **Preservation judged against original** | PASS | `correction_pipeline.py:960,1075,1198-1207` retains original `request.source`; cumulative mask checked against original source in technical verification. |
| **Per-pass and final verification** | PASS | Passes execute technical (`:1198`), visual (`:1326`), and auto-identity (`:262`); final phase executes whole visual (`:353`) and terminal identity verifications (`:358`). |
| **Unverified intermediate halts chain** | PASS | `reference_pass_execution.py:278-282` halts on non-`PASSED_AUTOMATED_CHECKS` or missing candidate, immediately returning partial candidate with `multipass_partial_candidate`. |
| **Shared job extra VLM budget, normal required calls** | PASS | `correction_jobs.py:744-778` logs required pass/final calls in `correction_multipass_vlm_calls` for free; retries/extras atomically debit `remaining_calls` in SQLite. |
| **Default semantic, outside composite only with deterministic** | PASS | `correction_pipeline.py:1198-1207` & `correction_composition.py:156-160` route native to `diagnostic_support_mask_png`; zero-tolerance composite checks strictly gated on `is_composite`. |

## 5. What Could Not Be Checked
- **No command or test execution performed** per review instructions (`no code edits, run no commands`).
- **Live model/API inference**: No live VLM, SAM, editor (Gemini/SDXL/Qwen/FLUX), or network/GPU calls run.
- **Multiprocess SQLite concurrency under OS stress**: Inspected code and test doubles; multi-host stress unrun.
- **Linux OS / CI execution**: Analyzed statically on Windows workspace without remote dispatch.
- **Full suite regression**: Limited to static audit of named context files, diff, review notes, and tracked test definitions.

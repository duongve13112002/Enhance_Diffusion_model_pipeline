> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Code Review Report: R3-GEN-GEMINI-PIPELINE-WIRING (Attempt 1)

**Reviewer:** Gemini (first full reviewer, effort high, Decision 130)  
**Target:** `R3-GEN-GEMINI-PIPELINE-WIRING` attempt 1 (Developer: `sonnet-gengemwire`)  
**Verdict:** **PASS**  
**Date:** 2026-10-11  

---

## 1. Executive Summary and Verdict

- **Verdict:** **PASS**
- **Risk Assessment:** High risk (cloud API egress, billable call budgets, image rights and copyright enforcement, automatic acceptance without human approval, evidence integrity).
- **Core Invariant Verified:** A generation job targeting the hosted Gemini generator transitions to `COMPLETED` if and only if all of the following hold simultaneously:
  1. `policy.allow_cloud` is explicitly enabled at configuration load, runtime construction, job admission, and stage execution.
  2. All $n$ call slots are atomically reserved in the SQLite call ledger prior to provider dispatch; exhaustion aborts fail-closed with `cloud_budget_exhausted` and never falls back to local models.
  3. Every reference either passes verified frozen rights checking (`SEND_TO_CLOUD` + `USE_AS_EDITOR_INPUT` + retention grant + unexpired) or all references are withheld and the job is capped `cloud_references_forbidden` (forcing `COMPLETED_UNVERIFIED`).
  4. Generator identity (`provider_id`, `model`, `model_revision`, `runtime_revision`, `generator_route="cloud"`) is immutably bound and verified.
  5. Single-writer terminal evaluator (`_terminal_for_verdict`) strictly enforces that non-empty `job_caps` never reach `COMPLETED`.
- **Known Baseline Failures (Ignored per brief):**
  - `test_wp12_service_profiles.py::test_standalone_profile_must_own_its_role[vlm-vision-configs/external-qwen.example.yaml-managed gateway]` (`descriptor_connection_identity_mismatch`)
  - `test_r3_gen_8gb_profile.py::test_example_differs_from_dev_only_in_the_documented_fields`
  - `test_image_generation.py::test_active_managed_generation_refuses_safetensors_without_changing_disabled_edit` (`validate_generation_listener() missing 1 required positional argument: 'info'`)

---

## 2. Findings Table (P0–P3)

Per project gates, only P0–P2 findings with a named wrong result block release. Zero P0–P2 defects were identified. Three non-blocking P3 observations/residuals are catalogued below for PM awareness.

| Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class | Sibling Sweep |
|---|---|---|---|---|---|---|---|
| **P3** | `src/image_correction/generation_pipeline.py:1102` | `submit(submission)` with `n=1`, total budget in SQLite ledger already 0 remaining. | **Observed:** Job is admitted, transitions to `PLANNING` -> `GENERATING`, where `reserve_batch` fails closed with `cloud_budget_exhausted` (`FAILED`).<br>**Expected:** Acceptable per brief Residual 1; ideal would be early 400 rejection at `submit()`. | Keep current fail-closed behavior (reason: SQLite ledger reads are asynchronous and off-thread; checking durable usage during synchronous admission would add SQLite contention). | Reasoned (tested by `test_bq02`) | Quota / Admission | Verified `plan_calls` already checks `n <= max_calls_per_job` at admission. |
| **P3** | `src/image_correction/gemini_generator.py:386-391` | Stage overrun timeout during `interactions.create`. | **Observed:** In-flight call cancelled, settled as `cancelled` in SQLite (charged). Cancellation note carries egress JSON, but `run.record["cloud_generation"]` lacks chunk record.<br>**Expected:** Fully documented in task Residual 2; quota stays charged without leakage. | No change needed; preserve exception note as evidence for audits. | Reasoned | Lifecycle / Cancellation | Verified local stage overruns do not refund ledger slots. |
| **P3** | `src/image_correction/generation_pipeline_runtime.py:661` | Job requests `n=2` candidates from Gemini. | **Observed:** Output candidates bound to synthetic seeds `(call.seed + index)` (e.g. `0, 1`) because Google wire protocol carries no random seed.<br>**Expected:** Tracking seeds required for deterministic pipeline ranking and artifact index matching. | Maintained as documented in task Residual 5; seeds are explicitly synthetic. | Reasoned | Protocol / Artifact | Verified Diffusers generators still use model-produced seeds. |

---

## 3. Dimensional Review & Verification Coverage

| # | Dimension | Status | Primary Code Reference | Pinned Tests / Evidence |
|---|---|---|---|---|
| **D1** | **Reference Withholding & Rights Enforcement**<br>References withheld by default (`cloud_references="forbidden"`), keyword-matched jobs capped `cloud_references_forbidden` (`COMPLETED_UNVERIFIED`). In `rights_checked` mode, references sent only if every reference has `SEND_TO_CLOUD`, `USE_AS_EDITOR_INPUT`, retention, and valid expiry. | **PASS** | `generation_pipeline_runtime.py:387-405, 450-491, 519-525`; `gemini_generator.py:260-309` | `test_rr01_forbidden_default_sends_text_only_and_caps_the_job`, `test_rr02_to_rr04_one_missing_grant_withholds_every_reference_and_caps`, `test_rr_rights_checked_sends_the_granted_references_with_their_lineage`, `test_rr_rights_are_recovered_only_from_the_bundle_the_outcome_binds`, `test_a_record_whose_rights_cannot_be_proven_is_never_sent`, `test_unbound_reference_bytes_are_refused_before_any_provider_call`; Mutants M2, M3, M4, M7 killed. |
| **D2** | **Atomic Budget Reservation & Ledger Accounting**<br>Atomic reservation via SQLite `reserve_batch` under concurrency; `cloud_budget_exhausted` has zero local fallback; provider-reached calls stay charged. | **PASS** | `gemini_generator.py:356-375`; `generation_pipeline.py:1820-1838`; `gemini_call_ledger.py:269-286` | `test_bq01_a_job_above_the_per_job_budget_is_refused_before_any_work`, `test_bq02_an_exhausted_total_budget_fails_without_a_provider_call_or_fallback`, `test_bq04_a_rerun_of_the_same_job_id_is_refused_and_never_pays_twice`, `test_provider_failures_end_the_job_with_the_precise_cause_and_stay_charged` (`used == 1`), `harness.local_clients == []`. |
| **D3** | **Precise Cause Mapping for Provider Failures**<br>Safety blocks (`gemini_provider_blocked`), empty/missing responses (`gemini_image_missing`), invalid payloads (`gemini_image_data_invalid`), 429 rate limits (`gemini_rate_limited`), and timeouts (`gemini_timeout_ambiguous`). | **PASS** | `gemini_generator.py:490-502, 562-600`; `generation_pipeline.py:162-174, 1823-1833` | `test_provider_failures_end_the_job_with_the_precise_cause_and_stay_charged` (parametrized across all 5 failure modes; confirms precise `job.reason_code` and zero secret leaks). |
| **D4** | **All-or-Nothing $n$ Semantics**<br>Gemini requests are planned as single `GenerationCall(0, n)`; any single candidate failure fails the entire request with zero candidates accepted, preserving charged slots. | **PASS** | `generation_pipeline_runtime.py:448-464`; `gemini_generator.py:378-406`; `generation_pipeline.py:1802` | `test_a_gemini_job_is_one_request_of_n_calls_and_never_split`, `test_fp03_a_failed_candidate_discards_the_whole_request` ($n=2$, candidate 2 fails -> `chunks == []`, state `FAILED`, ledger `used == 2`). |
| **D5** | **Concurrency & Heavy GPU Slot Bypass (Decision 253(3))**<br>Gemini generation runs under `heavy=not limits.cloud` (`heavy=False`), taking zero local heavy-GPU leases. Bounded by dedicated `max_concurrent_requests` semaphore. Slots released on cancel, shutdown, and error. | **PASS** | `generation_pipeline.py:1408, 1785`; `generation_pipeline_runtime.py:309, 716-724`; `gemini_generator.py:196, 452` | `test_a_gemini_job_holds_no_local_heavy_slot_while_the_provider_call_runs` (`seen == [free]`), `test_a_local_job_holds_a_heavy_slot_while_it_generates` (`seen == [free - 1]`), `test_cl01_two_jobs_overlap_their_provider_calls_within_the_configured_limit`, `test_cl02_the_configured_concurrency_limit_bounds_the_in_flight_calls`, `test_release_drops_the_per_job_cloud_material`; Mutant M1 killed. |
| **D6** | **Cloud Policy Authorization (`allow_cloud`)**<br>`policy.allow_cloud` enforced at configuration validation, runtime construction, admission (403), and stage call. | **PASS** | `config.py:6580`; `gemini_generator.py:181, 232`; `generation_pipeline.py:1102`; `generation_pipeline_runtime.py:638` | `test_an_enabled_pipeline_may_register_an_enabled_gemini_generator` (refused when `allow_cloud: false`), `test_cloud_not_allowed_is_refused_at_admission_and_inside_the_stage`; Mutants M6, M10 killed. |
| **D7** | **Evidence Lineage & Integrity**<br>Evidence records `generator_route="cloud"`, `generator_identity`, `cloud_generation` receipts (`provider_response_ids`, `reserved_calls`, reference hashes). Evidence hash scopes unchanged. Zero local substitution. | **PASS** | `generation_pipeline.py:1457-1458, 1750-1753`; `generation_pipeline_runtime.py:658-672`; `test_evidence_hash_scopes.py` | `test_the_cloud_evidence_binds_provider_model_and_generator_kind`, `test_ib01_a_candidate_with_another_identity_fails_the_job`, `test_ib04_a_candidate_whose_digest_differs_from_its_bytes_fails_the_job`; `test_evidence_hash_scopes.py` untouched and passing. |
| **D8** | **Configuration Audit & Literal Classification**<br>All changed values audited; row-by-row mapping complete; every literal classified (`configurable`, `protocol-bound`, `safety-bound`, `test-only`). No `defect` literals. | **PASS** | `notes/R3_GEN_GEMINI_WIRING_TASK.md:59-78` | Verified against source; all wire constants name protocol/schema specifications; tests assert validation failures for invalid settings. |
| **D9** | **Committed Profiles Keep Pipeline Off (R-233)**<br>`generation_pipeline.enabled: false` in all committed profiles (`dev.yaml`, `linux-h200.yaml`, evaluation overlays). Explicit `roster_style.gemini: image_n` declared. | **PASS** | `configs/dev.yaml:1683`; `configs/linux-h200.yaml:1039`; `configs/overlays/gemini-generator.example.yaml:63` | `test_committed_profiles_keep_the_pipeline_off_and_name_a_gemini_roster_style`, `test_the_gemini_roster_style_is_a_validated_explicit_setting`. |
| **D10** | **Pre-Mortem Invariant & Attack Coverage**<br>All 8 attack classes (IB, BQ, RR, NQ, UN, CL, PP, FP) from `R3_GEN_GEMINI_WIRING_PREMORTEM_GEMINI.md` accounted for, tested, or justified. | **PASS** | `notes/R3_GEN_GEMINI_WIRING_TASK.md:79-108` | 50 dedicated unit tests in `test_generation_pipeline_gemini.py`, complemented by generator-level tests in `test_gemini_generator.py`. |

---

## 4. Deep-Dive Compliance Against Architectural Decisions

### 4.1 Decision 247: Call Budgets (`max_calls_total` and `max_calls_per_job`)
- `GeminiGeneratorSettings` explicitly validates `max_calls_per_job <= max_calls_total` (`generation_registry.py:317`).
- At job planning, `ProductionGenerationStages.plan_calls` verifies `n <= gemini.max_calls_per_job` (`generation_pipeline_runtime.py:324`), raising `cloud_budget_exhausted` (400) before any job execution begins.
- At execution, `GeminiGenerator.generate` verifies both `used + n <= limit` and runs atomic SQLite reservation `reserve_batch`.
- Tested and confirmed by `test_bq01_...` and `test_bq02_...`.

### 4.2 Decision 253(3): Concurrency and Local Heavy GPU Slot Isolation
- Local heavy diffusion and VLM models require the `self._heavy` semaphore (`max_concurrent_heavy_stages = 1` on 8 GB profiles) to prevent OOM.
- Remote Gemini calls require zero host VRAM. Holding `_heavy` during a network await would unnecessarily starve local verification, planning, and enhancement.
- In `generation_pipeline.py:1785`:
  ```python
  await self._stage(run, "generation", ..., heavy=not limits.cloud)
  ```
- Local stages (`planning`, `enhancement`, `verification`) continue to acquire `heavy=True` (`generation_pipeline.py:1467, 1508, 1588`).
- Probes in `test_a_gemini_job_holds_no_local_heavy_slot_while_the_provider_call_runs` confirm that `_heavy._value` remains unallocated during Gemini generation, while `test_a_local_job_holds_a_heavy_slot_while_it_generates` confirms it is decremented for local models.

### 4.3 Decision 253(4): Dedicated Gemini Enhancement Template
- The runtime maps `FAMILY_GEMINI = "gemini"` (`generation_pipeline_runtime.py:330`).
- Dedicated prompt template `PROMPT_ENHANCER_GEN_GEMINI_V01` is pinned in `GENERATION_ENHANCER_PROMPT_IDS` (`vlm_prompts.py`).
- Configuration schema enforces that all committed profiles define `enhancement.prompt_ids.gemini: "PROMPT_ENHANCER_GEN_GEMINI_V01"`.
- `test_the_enhancer_is_asked_for_the_gemini_family_and_the_hosted_budget` verifies that `enhancer.enhance` is invoked with `generator_family="gemini"` and the character-based prompt limit.

### 4.4 Prompt Budgeting for Unpublished Tokenizers
- Gemini does not publish a local tokenizer artifact.
- `GeminiCharacterBudget` (`generation_prompt_budget.py:237`) implements a documented character ceiling gate:
  $$\text{count} = \text{len}(\text{prompt}) \times \text{max\_tokens\_per\_character}$$
  $$\text{limit} = \min(\text{MAX\_PROMPT\_CHARACTERS}, \text{max\_prompt\_characters}) \times \text{max\_tokens\_per\_character}$$
- Rejects NUL bytes (`\x00`) and lone surrogates (`\ud800`) with `PROMPT_NOT_ENCODABLE_CODE`.
- Disallows silent truncation or estimation; binds rule name `gemini_character_gate` and unit in evidence.

---

## 5. Verification Status & Constraints

1. **Workspace Boundary:** All inspections conducted strictly within `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\gemwire-review-g`.
2. **Secrets Privacy:** No `.secrets` file or credentials inspected or disclosed.
3. **Live Cloud API Execution:** Not run (forbidden by task rules; verified via comprehensive labelled doubles and unit mocks).
4. **Platform/Hardware Runs:** Linux/GPU environments not executed in this Windows workspace; platform neutrality contracts verified by source inspection.

---

## 6. Conclusion and Handoff Recommendation

Attempt 1 of `R3-GEN-GEMINI-PIPELINE-WIRING` is robust, well-tested, and adheres strictly to the fail-closed allowlist invariant. All required pre-mortem attack vectors are mitigated. The implementation is ready for staging and commit by the PM.


## Attempt 2 delta re-review (Gemini, verbatim from .tmp/agy-work/gemwire-a2-review-g/out/review.md)

# Delta Re-Review Report: R3-GEN-GEMINI-PIPELINE-WIRING (Attempt 2)

**Reviewer:** Gemini (delta re-reviewer, effort high, Decision 112 / Decision 130)  
**Target:** `R3-GEN-GEMINI-PIPELINE-WIRING` Attempt 2 (Developer: `sonnet-gengemwire`)  
**Verdict:** **PASS**  
**Date:** 2026-10-11  

---

## 1. Executive Summary and Final Verdict

- **Final Verdict:** **PASS**
- **Risk Level:** High risk (cloud API calls, billable call budgets, copyright/image rights lineage, automatic acceptance without human intervention, evidence binding integrity).
- **Core Verification Summary:**
  Attempt 2 resolves the blocking evidence-binding defect **F1** (P2) identified in Attempt 1, along with all secondary findings **F2–F6** and the Gemini Attempt 1 admission pre-check observation (**P3**).
  1. **F1 Fixed:** A durable `cloud_generation` record is registered prior to dispatch and persists across all abnormal exit paths—stage overrun, caller cancellation, job deadline exceeded, and service shutdown—under both `cloud_references="forbidden"` and `cloud_references="rights_checked"` modes. The record immutably binds provider ID, model, reserved calls, dispatched calls, completed images, provider response IDs, outcome (`completed`, `partial`, `failed`, or `interrupted`), and sent reference lineage hashes.
  2. **F2 Fixed:** Partial-$n$ delivery preserves $k$ paid, valid candidates ($1 \le k < n$) upon generator failure, stage overrun, or job deadline, strictly capping the job `n_incomplete` (and `deadline_exceeded` on deadline), guaranteeing the job concludes `COMPLETED_UNVERIFIED` with zero automatic passes (`automatic_passes == []`). Strict structural validation rejects malformed partial chunks (out-of-bounds seeds, non-monotonic seed ordering, repeated seeds, ragged image/digest lengths). Caller cancellation and shutdown intentionally discard candidate images while retaining the `cloud_generation` audit trail.
  3. **F3 Fixed:** Reference image pixel dimensions are validated against `binding.reference_max_pixels` prior to cloud reservation or byte upload. Oversized references fail closed immediately with `gemini_reference_pixels_exceeded` with zero billable quota consumed and zero provider calls made.
  4. **F4–F6 Fixed:** Synthetic seeds are explicitly labelled with `seed_kind: "slot_index"`; documentation and task residual texts are corrected; surviving mutants R1 and R2 from Attempt 1 are eliminated and killed by targeted unit tests.
  5. **Admission Budget Pre-Check:** Synchronous admission pre-check (`_check_cloud_budget`) rejects jobs exceeding unspent total quota with `cloud_budget_exhausted` (400) without creating a job record. The pre-check is strictly advisory and cannot refuse any job that atomic reservation would admit, while SQLite `reserve_batch` inside `GeminiGenerator.generate` remains authoritative against concurrent races.
  6. **No Regressions:** Zero regressions in budget accounting, heavy GPU slot release (`heavy=False`), `allow_cloud` enforcement, evidence binding, or provider isolation (zero fallback to local models).
- **Known Baseline Failures Ignored Per Brief:**
  - `test_json_depth.py::test_closed_capability_inventory` (untouched capability inventory in `images_edit_served_evidence.py`).
  - `test_r3_gen_8gb_profile.py::test_example_differs_from_dev_only_in_the_documented_fields`.
  - `test_wp12_service_profiles.py::test_standalone_profile_must_own_its_role[vlm-vision-configs/external-qwen.example.yaml-managed gateway]`.
  - `test_image_generation.py::test_active_managed_generation_refuses_safetensors_without_changing_disabled_edit`.

---

## 2. Per-Finding Resolution Table (F1–F6 & Admission Pre-Check)

| ID | Sev in A1 | Target Code / Files | Concrete Scenario & Resolution Mechanism | Test Proof / Evidence | Status |
|---|---|---|---|---|---|
| **F1** | **P2** | `src/image_correction/generation_pipeline_runtime.py:658-705`<br>`src/image_correction/generation_pipeline.py:868-881, 1843-1879`<br>`src/image_correction/gemini_generator.py:389-420` | **Scenario:** Generation stage overrun, caller cancellation, job deadline, or service shutdown during an active Gemini API call.<br>**Fix:** A live `entry` dict is registered to `run.record["cloud_generation"]` via `StageContext.cloud_record` before `generate()` is awaited. `GeminiProgress` tracks live progress: `lineage` (before reservation), `reserved_calls` (after reservation), `dispatched_calls` (incremented on each claimed attempt), and `completed` (map of slot to image & response ID). The `finally` block in `_generate_hosted` calls `_sync_cloud_entry(entry, progress, outcome)`. All terminal transitions (`failed`, `cancelled`, `timed_out`) preserve `run.record["cloud_generation"]` containing reserved/dispatched counts, sent reference hashes, and provider response IDs. | `tests/unit/test_generation_pipeline_gemini_evidence.py`: `test_f1_a_stage_overrun_keeps_the_record_and_the_paid_candidates`, `test_f1_a_caller_cancel_keeps_the_record_and_drops_the_images`, `test_f1_a_shutdown_keeps_the_record`, `test_f1_the_job_deadline_keeps_the_record_and_caps_the_candidates`; tested across both `forbidden` and `rights_checked` modes. Mutants A2, A3, A4, A11 killed. | **FIXED** |
| **F2** | **P3** | `src/image_correction/gemini_generator.py:339, 430-438`<br>`src/image_correction/generation_pipeline.py:342-355, 1779-1827, 1843-1853`<br>`src/image_correction/generation_pipeline_runtime.py:688-715` | **Scenario:** $n=3$, two calls succeed and the third fails; or call cut off by overrun/deadline with $k < n$ completed.<br>**Fix:** `generate(allow_partial=True)` returns completed slots and `cloud["failure"]`. `ingest()` validates partial chunks (`1 <= len <= call.n`, seeds within `[call.seed, call.seed + call.n)`, strictly increasing, SHA-256 match, valid headers) and registers missing seeds in `failed_seeds`. Overrun and deadline execute `salvage()` to ingest completed candidates and cap `n_incomplete` (deadline also adds `deadline_exceeded`), guaranteeing `COMPLETED_UNVERIFIED` and `automatic_passes == []`. Caller cancel and shutdown do not call `salvage()`, dropping images while preserving the audit entry. If 0 slots finish, raises `StageFailureError`, job ends `FAILED`. | `tests/unit/test_generation_pipeline_gemini.py`: `test_fp03_a_failed_candidate_keeps_the_paid_ones_and_caps_the_job`. `tests/unit/test_generation_pipeline_gemini_evidence.py`: `test_f2_a_partial_chunk_must_stay_inside_its_call_and_increase`. `tests/unit/test_gemini_generator.py`: `test_allow_partial_delivers_the_finished_slots_with_the_failure`, `test_allow_partial_still_raises_when_no_slot_finished`. Mutants A1, A10 killed. | **FIXED** |
| **F3** | **P3** | `src/image_correction/generation_pipeline_runtime.py:479-486, 517`<br>`tasks/R3_GEN_GEMINI_WIRING_TASK.md:176` | **Scenario:** In `rights_checked` mode, a granted reference exceeds `max_output_pixels` (e.g. 16 px vs bound 12 px) but is within byte limits.<br>**Fix:** `_stage_cloud_references` checks each reference using `read_encoded_image_header(..., max_image_pixels=binding.reference_max_pixels)` before staging. Raises `StageFailureError("gemini_reference_pixels_exceeded")` prior to ledger reservation or provider dispatch. 0 calls charged, 0 bytes uploaded. Added configuration audit row for derived bound (`artifact-bound`). | `tests/unit/test_generation_pipeline_gemini_evidence.py`: `test_f3_an_oversized_reference_is_refused_before_any_call_is_paid`, `test_f3_a_reference_at_the_bound_is_sent`. Mutant A5 killed. | **FIXED** |
| **F4** | **P3** | `src/image_correction/generation_pipeline.py:2688`<br>`src/image_correction/generation_pipeline_runtime.py:676` | **Scenario:** Synthetic slot indexes `(call.seed + index)` recorded for Gemini candidates without distinguishing from true seeds.<br>**Fix:** `_generation_document` sets `"seed_kind": "slot_index"` when `generator_route == "cloud"`; `cloud_generation` entries declare `"seed_kind": "slot_index"`. | `tests/unit/test_generation_pipeline_gemini.py`: `test_fp03_...`. `tests/unit/test_generation_pipeline_gemini_evidence.py`: `check_entry`. Mutant A7 killed. | **FIXED** |
| **F5** | **P3** | `configs/overlays/gemini-generator.example.yaml:11-13`<br>`tasks/R3_GEN_GEMINI_WIRING_TASK.md:139-140` | **Scenario:** Stale documentation claiming cloud-destination retrieval and exception-note overrun storage.<br>**Fix:** Overlay documentation rewritten to state retrieval runs on local route and checks grant tuples at staging. Task residuals updated to reflect live `cloud_generation` dictionary registration. | Direct inspection of `configs/overlays/gemini-generator.example.yaml` and `tasks/R3_GEN_GEMINI_WIRING_TASK.md`. | **FIXED** |
| **F6** | **P3** | `tests/unit/test_generation_pipeline_gemini_evidence.py:1346-1389` | **Scenario:** Reviewer mutants R1 (`sent = staged`) and R2 (grant tuple checks bypassed) survived in Attempt 1.<br>**Fix:** Added `test_f6_r1_staged_references_are_never_sent_when_the_prompt_goes_text_only` (staged refs with prompt over budget assert 0 images sent and empty sent lineage) and `test_f6_r2_a_grant_that_is_not_the_frozen_rights_tuple_withholds_every_reference` (tampering policy_id, version_id, or payload_sha256 withholds all references and sets `CAP_CLOUD_REFERENCES_FORBIDDEN`). | Mutants A8 (R1) and A9 (R2) killed in Attempt 2. | **FIXED** |
| **Pre-Check** | **P3** | `src/image_correction/generation_pipeline.py:1146-1165, 1176`<br>`src/image_correction/generation_pipeline_runtime.py:631-639`<br>`src/image_correction/gemini_generator.py:464-475` | **Scenario:** Job submitted with $n=1$ when total budget in ledger is 0.<br>**Fix:** `submit()` calls `_check_cloud_budget(resolved)`. Invokes `stages.remaining_cloud_calls()`. If `remaining < resolved.n`, raises `GenerationPipelineError("cloud_budget_exhausted", 400)`. Strictly advisory: catches all exceptions and defers to atomic reservation; mathematical proof verifies `limit - used < n` can never refuse what SQLite `reserve_batch` would admit. Atomic reservation remains authoritative under concurrency. | `tests/unit/test_generation_pipeline_gemini.py`: `test_bq02_an_exhausted_total_budget_is_refused_at_admission_without_a_job_or_fallback`, `test_the_admission_budget_read_is_advisory_and_the_reservation_stays_authoritative`, `test_an_unreadable_budget_defers_to_the_reservation_and_a_local_job_never_asks`. `tests/unit/test_generation_pipeline_gemini_evidence.py`: `test_the_precheck_refuses_only_when_the_remaining_budget_is_below_n`. Mutant A6 killed. | **FIXED** |

---

## 3. Detailed Verification of Architectural Invariants

### 3.1 F1: Durable Evidence Binding on Abnormal Terminations
In Attempt 1, abnormal job terminations (overrun, cancellation, deadline, shutdown) lost the egress record because exception notes on `asyncio.CancelledError` were discarded by `_stage` and `_within_stage`.
In Attempt 2:
1. `_generate_hosted` initializes an `entry` dictionary containing all static binding metadata (`generator_kind`, `provider_id`, `model`, `seed_kind: "slot_index"`, `requested_calls: call.n`) and registers it via `context.cloud_record(entry)` (which appends `entry` to `run.record["cloud_generation"]`) **prior** to awaiting `generator.generate()`.
2. `GeminiProgress` receives `lineage` before ledger reservation and increments `reserved_calls` immediately upon successful `reserve_batch`. During execution, `dispatched_calls` increments upon each claimed transport attempt, and `completed[slot]` captures each completed `(image, response_id)` pair.
3. The `finally` block in `_generate_hosted` runs on every exit (success, `GeminiGeneratorError`, `CancelledError`, or unexpected exceptions), invoking `_sync_cloud_entry(entry, progress, outcome)` to update `entry` in-place.
4. When `_stage` cancels or aborts a task, `run.record["cloud_generation"]` retains this updated dictionary.
5. All 4 abnormal termination vectors are verified across both `forbidden` and `rights_checked` modes in `test_generation_pipeline_gemini_evidence.py`:
   - Stage overrun: `test_f1_a_stage_overrun_keeps_the_record_and_the_paid_candidates`
   - Caller cancel: `test_f1_a_caller_cancel_keeps_the_record_and_drops_the_images`
   - Service shutdown: `test_f1_a_shutdown_keeps_the_record`
   - Job deadline: `test_f1_the_job_deadline_keeps_the_record_and_caps_the_candidates`
   In every case, `check_entry` confirms that `requested_calls == reserved_calls == 2`, `dispatched_calls == completed + 1`, provider response IDs match, and sent reference lineage hashes accurately reflect the mode (0 for `forbidden`, 3 for `rights_checked`).

### 3.2 F2: Partial-$n$ Semantics, Salvage, and Validation
1. **Generator Delivery:** `GeminiGenerator.generate(..., allow_partial=True)` checks whether at least one call succeeded when a failure occurs. If so, it returns `cloud["slots"]` and `cloud["failure"]` rather than raising. If zero calls succeeded, it raises `GeminiGeneratorError` (fail-fast preserved).
2. **Chunk Validation in Ingest:** In `generation_pipeline.py:1779-1827`, `ingest()` verifies partial chunks against strict invariants:
   - All seeds must be within `[call.seed, call.seed + call.n)`.
   - Seeds must be strictly monotonically increasing (`chunk.seeds[i] < chunk.seeds[i+1]`).
   - Lengths of images, seeds, and sha256s must be identical and between 1 and `call.n`.
   - Digest hashes must match image bytes (`hashlib.sha256(data).hexdigest() == claimed`).
   - Decoded headers must not exceed `limits.candidate_max_pixels`.
   Any violation raises `StageFailureError("generator_output_invalid")`. Tested comprehensively in `test_f2_a_partial_chunk_must_stay_inside_its_call_and_increase`.
3. **Salvage vs. Discard Semantics:**
   - On stage overrun (`_StageOverrunError`) or job deadline (`_DeadlineExceededError`), `salvage()` ingests the partial chunk queued in `run.salvaged`, retaining paid candidates, recording missing seeds in `failed_seeds`, and capping the job `n_incomplete` (plus `deadline_exceeded` on deadline). The terminal evaluator guarantees the job concludes `COMPLETED_UNVERIFIED` and `automatic_passes == []`.
   - On caller cancel and shutdown, `salvage()` is not invoked. Candidates are discarded, preventing unrequested outputs from populating the job record, while `cloud_generation` audit receipts remain preserved.

### 3.3 F3: Pre-Upload Pixel Bound Validation
In `generation_pipeline_runtime.py:479-486`, `_stage_cloud_references` inspects each reference image using `read_encoded_image_header(images[record.blob_id], max_image_pixels=binding.reference_max_pixels)` before appending to `staged`.
If an image exceeds the pixel ceiling, it immediately raises `StageFailureError("gemini_reference_pixels_exceeded")`.
- This occurs before `generator.generate()`, before ledger reservation, and before any bytes are transmitted to the provider.
- Tested by `test_f3_an_oversized_reference_is_refused_before_any_call_is_paid`: asserts `job.reason_code == "gemini_reference_pixels_exceeded"`, `used == 0`, `calls == []`, and `"cloud_generation" not in job.record`.

### 3.4 Admission Budget Pre-Check Invariants
In `generation_pipeline.py:1146-1165`:
1. **Advisory / Non-Authoritative Contract:**
   `_check_cloud_budget` queries `self._stages.remaining_cloud_calls()`.
   If any exception occurs (e.g. SQLite read lock contention, I/O error), it logs a warning and returns cleanly, deferring to the authoritative ledger reservation in `generate()`. Tested by `test_an_unreadable_budget_defers_to_the_reservation_and_a_local_job_never_asks`.
2. **Mathematical Invariant (No False Rejection):**
   `remaining = max(0, limit - used)`.
   If `remaining < resolved.n`, then `limit - used < resolved.n`, meaning `used + resolved.n > limit`.
   Because `used` in SQLite only increases over time, `reserve_batch` inside `generate()` would unconditionally fail with `GeminiBudgetExhaustedError`. Therefore, the pre-check can never refuse a request that the atomic reservation would have admitted.
3. **Concurrency Race Resistance:**
   If the pre-check passes but another concurrent job consumes the remaining quota before `generate()` executes, `reserve_batch` raises `GeminiBudgetExhaustedError`, failing the job with `cloud_budget_exhausted` before dispatch. Tested by `test_the_admission_budget_read_is_advisory_and_the_reservation_stays_authoritative`.

### 3.5 Regression Verification
1. **Budget Accounting:** Every dispatched call is accounted for. `test_allow_partial_delivers_the_finished_slots_with_the_failure` confirms all 3 reserved slots stay counted even when slot 2 fails and slot 3 is never dispatched.
2. **Slot Release & Concurrency:** Remote Gemini calls continue to run with `heavy=not limits.cloud` (`heavy=False`), holding zero local heavy GPU slots. Generator concurrency remains bounded by `max_concurrent_requests` semaphore. Slots are reliably released on cancel, shutdown, and failure.
3. **Cloud Policy Authorization:** `allow_cloud` remains enforced at schema validation, generator construction, job admission, and stage dispatch.
4. **Zero Fallback:** Any Gemini failure (quota exhaustion, provider block, timeout, rate limit) terminates the job with its specific error code. `harness.local_clients == []` holds across all error paths.

---

## 4. New Findings (P0–P3)

Per project guidelines, only P0–P2 findings with a named wrong result block release. Zero P0–P2 defects were found. Zero P3 defects were found.

| Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class |
|---|---|---|---|---|---|---|
| *None* | — | — | No defects identified. | — | — | — |

### Documented Residuals & System Invariants (Non-Defects)
1. **Hard Process Termination (SIGKILL):** A sudden unhandled process termination during an active provider dispatch persists durable reservations in SQLite, but the in-memory `cloud_generation` dictionary of the active run cannot be flushed. This is an unavoidable operating system crash boundary and is documented in task residuals.
2. **Local Route Reference Pixel Bound:** On the local generator route, an oversized reference image raises `ValueError` in `reference_items` after generation, ending in `internal_error`. This affects local GPU pipelines only, does not incur billable provider costs, and was outside the scope of this hosted cloud task.
3. **Terminal Outcome Vocabulary:** The `entry["outcome"]` label `interrupted` denotes an aborted call without differentiating whether the interruption originated from stage overrun, caller cancellation, job deadline, or shutdown. The exact trigger is unambiguously recorded in the job's terminal state (`CANCELLED`, `FAILED`, `TIMED_OUT`) and `caps`.

---

## 5. Verification Coverage Table

| Dimension | Scope / Requirement | Status | Pinned Tests / Evidence | Findings |
|---|---|---|---|---|
| **D1: Evidence Persistence (F1)** | `cloud_generation` persists across overrun, cancel, deadline, shutdown in `forbidden` and `rights_checked` modes. | **PASS** | `test_f1_a_stage_overrun_keeps_the_record_and_the_paid_candidates`, `test_f1_a_caller_cancel_keeps_the_record_and_drops_the_images`, `test_f1_a_shutdown_keeps_the_record`, `test_f1_the_job_deadline_keeps_the_record_and_caps_the_candidates`; Mutants A2, A3, A4, A11. | None |
| **D2: Partial-$n$ Semantics (F2)** | Partial delivery preserves $k$ candidates, caps `n_incomplete`, never yields automatic pass; cancels/shutdown drop images; validates chunk structure. | **PASS** | `test_fp03_a_failed_candidate_keeps_the_paid_ones_and_caps_the_job`, `test_f2_a_partial_chunk_must_stay_inside_its_call_and_increase`, `test_allow_partial_delivers_the_finished_slots_with_the_failure`, `test_allow_partial_still_raises_when_no_slot_finished`; Mutants A1, A10. | None |
| **D3: Pixel Bound Check (F3)** | Pre-upload pixel bound validation; fail closed with `gemini_reference_pixels_exceeded` before ledger reservation or byte upload. | **PASS** | `test_f3_an_oversized_reference_is_refused_before_any_call_is_paid`, `test_f3_a_reference_at_the_bound_is_sent`; Mutant A5. | None |
| **D4: Seed Labelling (F4)** | Synthetic slot numbers explicitly labelled as `seed_kind: "slot_index"` in generation and cloud records. | **PASS** | `test_fp03_...`, `check_entry`; Mutant A7. | None |
| **D5: Documentation (F5)** | Stale overlay retrieval comment rewritten; task residual wording corrected. | **PASS** | `configs/overlays/gemini-generator.example.yaml:11-13`, `tasks/R3_GEN_GEMINI_WIRING_TASK.md:139-140`. | None |
| **D6: Mutant Elimination (F6)** | Surviving mutants R1 (text-only prompt drops staged refs) and R2 (grant tuple tamper withholds all refs) killed. | **PASS** | `test_f6_r1_staged_references_are_never_sent_when_the_prompt_goes_text_only`, `test_f6_r2_a_grant_that_is_not_the_frozen_rights_tuple_withholds_every_reference`; Mutants A8, A9. | None |
| **D7: Admission Pre-Check** | Advisory read-only check in `submit()` rejects unpayable jobs (400); cannot falsely refuse; atomic reservation stays authoritative. | **PASS** | `test_bq02_an_exhausted_total_budget_is_refused_at_admission_without_a_job_or_fallback`, `test_the_admission_budget_read_is_advisory_...`, `test_an_unreadable_budget_defers_...`, `test_the_precheck_refuses_only_when_the_remaining_budget_is_below_n`; Mutant A6. | None |
| **D8: Budget & Ledger Integrity** | All calls reserved atomically before dispatch; provider-reached calls stay counted; no refunds on failure. | **PASS** | `test_allow_partial_delivers_the_finished_slots_with_the_failure` (`used == 3`), `test_allow_partial_still_raises_when_no_slot_finished` (`used == 2`). | None |
| **D9: Heavy GPU Slot Isolation** | Gemini generation runs under `heavy=False`; local heavy slots unaffected; bounded concurrency. | **PASS** | `generation_pipeline.py:1860`, `test_a_gemini_job_holds_no_local_heavy_slot_while_the_provider_call_runs`, `test_cl01_...`, `test_cl02_...`. | None |
| **D10: Policy & Isolation** | `allow_cloud` strictly verified; zero fallback to local models on any hosted failure. | **PASS** | `test_cloud_not_allowed_is_refused_at_admission_and_inside_the_stage`, `harness.local_clients == []` across all test suites. | None |
| **D11: Configuration Audit** | All new/modified settings audited, validated, and classified (`artifact-bound`, `protocol-bound`, `configurable`). | **PASS** | `tasks/R3_GEN_GEMINI_WIRING_TASK.md:173-181`. No `defect` literals. | None |
| **D12: Code Quality & Types** | Formatting, linting, and type checking verified clean across all modified files. | **PASS** | `ruff check`, `ruff format --check`, `mypy src/image_correction` all clean per completion report. | None |

---

## 6. Review Constraints & Disclosures

1. **Workspace Boundary:** All file reads conducted strictly within `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\gemwire-a2-review-g`. Zero denied paths encountered.
2. **Privacy of Secrets:** No `.secrets` directory or real credentials inspected or referenced.
3. **Live Execution & Environment:** Live Google Gemini API calls were not run (strictly prohibited by task brief); all assertions verified via labelled doubles (`FakeInteractions`, `Staged`) and deterministic unit mocks.
4. **Excluded Baseline Failures:** Baseline INT suite failures noted in the task brief (`test_json_depth.py::test_closed_capability_inventory`, `test_r3_gen_8gb_profile.py`, `test_wp12_service_profiles.py`, and `test_image_generation.py`) are pre-existing, unrelated to this change, and excluded from this review.

---

## 7. Recommendation

Attempt 2 of `R3-GEN-GEMINI-PIPELINE-WIRING` is complete, resilient, and fully conforms to all project rules, architectural decisions (Decision 112, 247, 253), and safety invariants. The implementation is approved for merge and commit by the PM.

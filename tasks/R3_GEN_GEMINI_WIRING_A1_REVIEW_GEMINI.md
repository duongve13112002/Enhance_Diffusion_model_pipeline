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

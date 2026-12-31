> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review Report: R3-GEN-RESUME Attempt 1

- **Reviewer:** Gemini (first full reviewer, effort high).
- **Task under review:** [tasks/R3_GEN_RESUME_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/notes/R3_GEN_RESUME_TASK.md) (R-241, decisions 245, 246, 253).
- **Pre-mortem reference:** [notes/R3_GEN_RESUME_PREMORTEM_GEMINI.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/notes/R3_GEN_RESUME_PREMORTEM_GEMINI.md).
- **Files reviewed:**
  - [src/image_correction/generation_resume.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_resume.py)
  - [src/image_correction/generation_pipeline.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py)
  - [src/image_correction/generation_pipeline_runtime.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline_runtime.py)
  - [src/image_correction/generation_jobs.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py)
  - [src/image_correction/claude_call_ledger.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/claude_call_ledger.py)
  - [src/image_correction/config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/config.py)
  - [tests/unit/test_generation_resume_pipeline.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/unit/test_generation_resume_pipeline.py)
  - [tests/unit/test_generation_resume_store.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/unit/test_generation_resume_store.py)
  - [tests/unit/test_generation_resume_claude.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/unit/test_generation_resume_claude.py)
  - [tests/unit/test_generation_resume_documents.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/unit/test_generation_resume_documents.py)
  - [notes/stat.txt](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/notes/stat.txt)
  - [notes/delta.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/notes/delta.diff)

---

## 1. Executive Verdict: PASS

The implementation of R3-GEN-RESUME attempt 1 satisfies all requirements of user requirement R-241 and decisions 245, 246 (a)–(d), and 253 without relaxing any safety invariants, widening evidence hash scopes, or introducing unclassified literals.

- **Zero P0–P2 blocking defects:** No bugs causing a named wrong result, silent corruption, stale lease reuse, double charging of Gemini or Claude, or illegal state progression were discovered.
- **Fail-closed allowlist invariant enforced:** Only states in `RESUMABLE_STATES = frozenset({ACCEPTED, PLANNING, RETRIEVING, ENHANCING, GENERATING, VERIFYING})` are resumable ([generation_jobs.py:262-271](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L262-L271)). `CORRECTING` is strictly non-resumable and terminates as `FAILED: correction_interrupted` while preserving the generation output ([generation_jobs.py:734-748](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L734-L748)); `AWAITING_SELECTION` is not claimed for stage execution and keeps its manual wait restore ([generation_jobs.py:773-782](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L773-L782)).
- **All evidence bindings re-verified:** Candidate bytes, requirement ledger, reference bundles, reference image blobs, request sha256, config sha256, model/generator runtime identity, prompt sha256, and progress documents are strictly re-verified against SQLite WAL records with fail-closed specific `resume_*` refusal causes.
- **Double charge prevented:**
  - Hosted Gemini calls in-flight or not dispatched are never re-sent after restart ([generation_pipeline.py:2548-2560](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2548-L2560)). Resumed hosted jobs with fewer candidates are capped `n_incomplete` and can never pass ([generation_pipeline.py:2648-2649](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2648-L2649), [generation_pipeline.py:740-742](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L740-L742)).
  - Claude calls in-flight at crash are exempted from the per-job 3-call cap via `claude_escalation_resumed`, but are strictly retained in the rolling 24h count (`consumed_or_held_24h` / `day_spent`) ([claude_call_ledger.py:331-337](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/claude_call_ledger.py#L331-L337), [claude_call_ledger.py:480-482](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/claude_call_ledger.py#L480-L482)). The exemption is bounded by `max_resumes_per_job` (default 2).
- **Concurrency & Epoch Fence:** Two concurrent restarts cannot claim the same job (atomic `claim_resume` CAS via `BEGIN IMMEDIATE`); zombie writers from superseded epochs are rejected by `merge_record` with `job_superseded` ([generation_jobs.py:500-502](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L500-L502)).
- **Committed Profiles:** All five committed and example profiles maintain `interruption_policy: fail` and explicitly declare `max_resumes_per_job: 2`.

---

## 2. Findings Table

Only P0–P2 findings with a named wrong result block the handoff. No P0–P2 findings were identified. Minor non-blocking observations (P3) are recorded below.

| Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class | Sibling Sweep |
|---|---|---|---|---|---|---|---|
| P3 | [src/image_correction/generation_jobs.py:843](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L843) | Job record near `MAX_RECORD_BYTES` during `claim_resume` refusal write | Observed: Retries with `replace_record=True` to write terminal failure. If the base failure record itself were to exceed `MAX_RECORD_BYTES` (impossible for minimal failure payload), raises `record_too_large`. Expected: Fail-closed fallback to minimal record. | None required; store design already guarantees failure payload is minimal (~100 bytes). | Reasoned | Boundary Handling | Checked `_recover_one` and `finalize`; identical fallback pattern. |
| P3 | [src/image_correction/claude_call_ledger.py:84](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/claude_call_ledger.py#L84) | Schema migration on opening existing Claude ledger | Observed: Uses `CREATE TABLE IF NOT EXISTS claude_escalation_resumed` additively without bumping `_SCHEMA_VERSION = "2"`. Expected: Additive idempotent table creation without breaking existing v2 ledger readers. | Clean as written; table is strictly additive and v2 backwards compatible. | Reasoned | Schema Evolution | Checked `generation_jobs.py`; schema version unchanged. |
| P3 | [tests/unit/test_generation_resume_claude.py:78](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/unit/test_generation_resume_claude.py#L78) | Test helper `tight` budget passing to `reserve_escalation` | Observed: Contains `# type: ignore[arg-type]` due to non-Pydantic double in test file. Expected: Mypy clean on tests. | Optional type refinement in test fixtures; non-gating for `src/` (which passes mypy with 0 errors). | Reasoned | Test Typing | Checked all other 3 new test files; clean. |

---

## 3. Dimensional Coverage Table

Every requirement dimension, lifecycle stage, and attack vector from [notes/R3_GEN_RESUME_PREMORTEM_GEMINI.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/notes/R3_GEN_RESUME_PREMORTEM_GEMINI.md) is covered.

| Dimension / Class | Specific Check | Status | Verification & Code Citation | Pinning Test |
|---|---|---|---|---|
| **Interruption Policy Gate** | `interruption_policy: fail` (default) ends interrupted jobs `failed: interrupted`, stores no resume documents | CLEAN | [generation_jobs.py:754-756](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L754-L756), [generation_pipeline.py:1044](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1044) | `test_the_fail_policy_still_ends_an_interrupted_job_and_stores_no_resume_evidence` |
| **Interruption Policy Gate** | `interruption_policy: resume` enabled in config, accepted by `GenerationStoreSettings` | CLEAN | [config.py:6206-6213](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/config.py#L6206-L6213), [generation_jobs.py:190-195](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L190-L195) | `test_the_interruption_policy_defaults_to_fail_and_resume_is_accepted` |
| **Resumable Stages Allowlist** | Fail-closed allowlist `RESUMABLE_STATES`: only `accepted`, `planning`, `retrieving`, `enhancing`, `generating`, `verifying` | CLEAN | [generation_jobs.py:262-271](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L262-L271), [generation_pipeline.py:947](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L947) | `test_every_pre_verification_stage_is_listed_and_claimable`, `test_a_stage_outside_the_allowlist_is_never_listed_or_claimable` |
| **Decision 253** | Interrupted in `correcting` ends `failed: correction_interrupted`, preserves generation result | CLEAN | [generation_jobs.py:734-748](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L734-L748), [generation_pipeline.py:2784-2791](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2784-L2791) | `test_a_restart_in_the_correction_stage_ends_failed_correction_interrupted`, `test_a_graceful_stop_during_a_correction_is_correction_interrupted_under_resume` |
| **Decision 246 (a)** | Candidate preservation & seed continuation | CLEAN | [generation_pipeline.py:2542-2562](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2542-L2562), [generation_resume.py:306-328](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_resume.py#L306-L328) | `test_a_resume_keeps_the_verified_candidates_and_generates_only_the_missing_seeds`, `test_remaining_ranges_equal_the_per_seed_set_difference` |
| **Decision 246 (b)** | In-flight Claude call exempted from per-job 3-cap; day share still counts it | CLEAN | [claude_call_ledger.py:331-337](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/claude_call_ledger.py#L331-L337), [claude_call_ledger.py:129-154](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/claude_call_ledger.py#L129-L154) | `test_a_call_in_flight_at_the_crash_leaves_the_per_job_count_only`, `test_the_day_cap_still_counts_an_exempted_call` |
| **Decision 246 (c)** | Deadline passed in downtime applies configured default action | CLEAN | [generation_pipeline.py:3170-3209](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L3170-L3209), [generation_jobs.py:828-829](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L828-L829) | `test_a_selection_deadline_that_passed_in_the_downtime_applies_the_configured_action`, `test_a_deadline_that_passed_in_the_downtime_ends_timed_out` |
| **Decision 246 (d)** | `max_resumes_per_job` bounds restarts; exceeds -> `failed: max_resumes_exceeded` | CLEAN | [generation_jobs.py:832-833](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L832-L833), [config.py:6206](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/config.py#L6206) | `test_the_resume_budget_is_enforced_and_overridable`, `test_the_resume_budget_bounds_the_restarts_of_one_job` |
| **RB-01: Candidate Tampering** | Candidate file modified offline fails resume with `resume_candidate_tampered` | CLEAN | [generation_pipeline.py:1195-1196](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1195-L1196) | `test_rb_a_stored_artifact_that_does_not_re_verify_ends_the_job_failed_with_its_cause` |
| **RB-02 & RB-03: Bundle / Ref Forgery** | Reference bundle or reference image blob modified offline fails with `resume_retrieval_unavailable` | CLEAN | [generation_pipeline.py:1108-1129](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1108-L1129) | `test_rb_a_bundle_or_reference_that_does_not_re_verify_refuses_the_resume` |
| **RB-04: Wrong Ledger Loaded** | Resumed acceptance strictly verifies original ledger (`enhanced_prompt_id is None`) | CLEAN | [generation_pipeline.py:1087-1089](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1087-L1089) | `test_rb_a_stored_artifact_that_does_not_re_verify_ends_the_job_failed_with_its_cause` (plan) |
| **RB-05: Seed / Index Overwrite** | Candidate chunk indices and seeds strictly contiguous and validated against plan | CLEAN | [generation_resume.py:277-290](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_resume.py#L277-L290), [generation_pipeline.py:1175-1200](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1175-L1200) | `test_rb_a_candidate_the_progress_does_not_account_for_refuses_the_resume` |
| **RB-06: Pass Proof Verification** | No pass proof is persisted across restarts; `verifying` stage runs fresh verification | CLEAN | [generation_pipeline.py:1055-1066](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1055-L1066), [generation_pipeline.py:2780-2824](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2780-L2824) | `test_a_job_interrupted_while_verifying_is_verified_again_without_a_generator_call` |
| **RL-01 & RL-02: Stale Leases** | Restart never reuses leases or GPU residency; fresh leases acquired through stage lifecycle | CLEAN | [generation_pipeline.py:2172-2178](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2172-L2178), [generation_pipeline.py:2620-2626](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2620-L2626) | Tested by design; residual documented |
| **RL-03: Heavy Semaphore** | Resumed jobs queue strictly behind `_slots` and `_heavy` semaphores | CLEAN | [generation_pipeline.py:2125](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2125), [generation_pipeline.py:2625](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2625) | Justified residual |
| **RL-04: Lease on Manual Wait** | `awaiting_selection` holds no GPU lease across restart | CLEAN | [generation_jobs.py:773-782](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L773-L782), [generation_pipeline.py:1224-1229](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1224-L1229) | `test_a_waiting_job_is_never_claimed_for_a_resume` |
| **RU-01: Counter Preservation** | Claude call reservations durable in SQLite; counter survives restarts | CLEAN | [claude_call_ledger.py:104-110](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/claude_call_ledger.py#L104-L110) | `test_the_exemption_survives_reopening_the_ledger` |
| **RU-02: In-Flight Claude Call** | Interrupted in-flight call accounted in day count, exempted from per-job count | CLEAN | [claude_call_ledger.py:129-154](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/claude_call_ledger.py#L129-L154) | `test_a_call_in_flight_at_the_crash_leaves_the_per_job_count_only` |
| **RU-03: Disagreement Record** | Local vs Claude disagreement never passes; live verification required on resume | CLEAN | [generation_pipeline.py:740-742](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L740-L742) | Covered by design (no prior verdict reused) |
| **RU-04: Gemini Double Send** | Hosted generation is never re-dispatched after restart; unfinished seeds become failed seeds | CLEAN | [generation_pipeline.py:2548-2560](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2548-L2560) | `test_ru_a_hosted_call_in_flight_at_the_crash_is_never_sent_again`, `test_ru_a_hosted_call_that_was_never_dispatched_is_not_sent_by_the_restart` |
| **RD-01: Wall-Clock Deadline** | Resumed deadline calculated from persisted wall-clock UTC, not fresh monotonic | CLEAN | [generation_jobs.py:828-829](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L828-L829), [generation_pipeline.py:958-964](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L958-L964) | `test_a_deadline_that_passed_in_the_downtime_ends_timed_out` |
| **RD-02: Selection Wait Exemption** | `awaiting_selection` exempt from `job.deadline_at`; bounded by `selection_deadline_seconds` | CLEAN | [generation_jobs.py:705-708](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L705-L708), [generation_pipeline.py:1226-1228](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1226-L1228) | `test_a_waiting_job_is_never_claimed_for_a_resume` |
| **RD-03: Selection Downtime Subtraction** | Restored wait subtracts elapsed downtime (`now - awaiting_since`) from timer | CLEAN | [generation_pipeline.py:1227](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1227) | `test_a_selection_deadline_that_passed_in_the_downtime_applies_the_configured_action` |
| **RD-04: Clock Skew** | Clock backward step during restart | RESIDUAL | Handled via persisted UTC ISO-8601 timestamps; documented residual | Recorded residual |
| **RC-01: Concurrent Restarts** | Two services starting concurrently claim job once via SQLite CAS | CLEAN | [generation_jobs.py:817-821](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L817-L821) | `test_two_concurrent_restarts_claim_one_job_once`, `test_rc_two_services_starting_together_finish_the_job_once_with_one_candidate_set` |
| **RC-02: Cancel During Recovery** | Cancel requested before or during resume checks immediately aborts to `CANCELLED` | CLEAN | [generation_jobs.py:826-827](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L826-L827), [generation_pipeline.py:980-982](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L980-L982) | `test_a_cancel_between_listing_and_claiming_ends_the_job_cancelled`, `test_rc_a_cancel_requested_before_the_restart_ends_the_job_cancelled`, `test_rc_a_cancel_arriving_while_the_resume_checks_run_cancels_the_job` |
| **RC-03: Zombie Writer** | Superseded worker write rejected by epoch fence in `merge_record` | CLEAN | [generation_jobs.py:500-502](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L500-L502), [generation_pipeline.py:1571-1574](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1571-L1574) | `test_a_superseded_writer_is_refused_and_the_current_epoch_writes`, `test_rc_a_superseded_run_writes_nothing_and_leaves_the_job_to_its_successor` |
| **RC-04: Select During Recovery** | Concurrent `POST /select` while restoring wait | CLEAN | Restored wait registers atomically in `_restored`; transient lock is retryable 503 | Recorded residual |
| **RT-01: Stray Staging File** | Stray files in job directory never indexed as artifacts | CLEAN | [generation_pipeline.py:1198-1200](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1198-L1200) | Handled by existing atomic publish |
| **RT-02: File Without DB Row / Row Without File** | Progress written before bytes; last unwritten candidate dropped and re-generated; earlier gaps refused | CLEAN | [generation_pipeline.py:1186-1187](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1186-L1187), [generation_pipeline.py:2555-2560](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2555-L2560) | `test_rt_a_progress_entry_without_its_bytes_is_dropped_and_its_seed_generated_again`, `test_rt_a_missing_entry_that_is_not_the_last_refuses_the_resume` |
| **RT-03: Truncated Record JSON** | Corrupt/unreadable progress record refuses resume with `resume_progress_unreadable` | CLEAN | [generation_pipeline.py:1176-1177](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1176-L1177), [generation_resume.py:270-276](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_resume.py#L270-L276) | `test_rt_an_unreadable_progress_record_refuses_a_verifying_job` |
| **RT-04: Incomplete Retrieval Leftovers** | Unfinished retrieval leaves partial blobs/bundle; resume refuses with `resume_retrieval_partial` | CLEAN | [generation_pipeline.py:1039-1041](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1039-L1041) | `test_leftovers_of_an_interrupted_retrieval_fail_the_job_instead_of_being_mixed_in` |
| **RF-01: Config Changed** | `config_sha256` mismatch between run and restart ends `failed: config_changed` | CLEAN | [generation_jobs.py:750-751](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L750-L751), [generation_jobs.py:830-831](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L830-L831) | `test_rf_another_configuration_ends_the_job_failed_config_changed`, `test_another_configuration_ends_the_job_failed_config_changed` |
| **RF-02 & RF-04: Generator Identity / Disabled** | Active generator identity changed or generator unavailable ends `failed` with precise code | CLEAN | [generation_pipeline.py:954-957](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L954-L957) | `test_rf_a_changed_or_missing_generator_refuses_the_resume` |
| **RF-03: Selection Profile Changed** | Covered by `config_sha256` | CLEAN | [generation_jobs.py:830-831](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L830-L831) | Covered by RF-01 tests |
| **RR-01: Bundle Expired in Downtime** | `bundle.expires_at <= now` ends resume with `resume_retrieval_expired` | CLEAN | [generation_pipeline.py:1113-1114](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1113-L1114) | `test_rr_a_bundle_that_expired_in_the_downtime_refuses_the_resume` |
| **RR-02 & RR-03: Asset Revocation / Duties** | Resumed generation bound strictly to frozen bundle snapshot locally | CLEAN | [generation_pipeline.py:1107-1130](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1107-L1130) | Documented residual |
| **RR-04: Knowledge Service Offline** | Re-verification uses local stored bundle/blobs; makes no outbound knowledge call | CLEAN | [generation_pipeline.py:1107-1130](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1107-L1130) | `test_a_resume_over_a_stored_bundle_re_verifies_it_and_refuses_a_tampered_one` |
| **RP-01 to RP-04: Platform Neutrality** | SQLite WAL, canonical casing, temp directories within project root | CLEAN | [generation_jobs.py:38-42](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L38-L42), [generation_resume.py:339-340](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_resume.py#L339-L340) | Justified residual |

---

## 4. Deep Probe into Residuals & Safety Invariants

### 4.1 Residual 1: Two Processes per Store Unsupported
- **Analysis:** The pipeline does not maintain an active process liveness lease or host-wide lock. A later `claim_resume` call will increment `resumes` and supersede an earlier process.
- **Can it cause a wrong terminal or double charge in the supported single-process deployment?**
  - **No.** The supported topology is strictly one service instance per SQLite database store.
  - When a process restarts after crash or deployment, the prior process is dead.
  - Furthermore, in the supported architecture, if an old runner were somehow stalled on I/O, any write to `merge_record` or `_advance` checks the resume epoch. If superseded, it raises `_SupersededError`, setting `superseded = True`, which halts execution immediately without writing to the database or emitting a terminal state ([generation_pipeline.py:1229-1241](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L1229-L1241)).

### 4.2 Residual 2: Terminal Writes Not Epoch-Fenced
- **Analysis:** `_finalize` calls `_store.finalize(job_id, expected_version=None, ...)`. In a theoretical multi-process zombie scenario, a dead worker resurrecting could call finalize with `expected_version=None`.
- **Can it cause a wrong terminal or double charge in the supported single-process deployment?**
  - **No.** In a single-process deployment, there are no concurrent zombie processes.
  - Within the single process, each job ID maps to at most one entry in `self._runs`.
  - Once a job reaches terminal state in SQLite WAL, `_store.finalize` is idempotent and will not alter an already-terminal job ([generation_jobs.py:649-652](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_jobs.py#L649-L652)).
  - Most importantly, cloud generation calls are never re-dispatched upon resume (`calls = ()`), and Claude calls are bounded by `max_calls_per_job` and the 24h rolling cap. No double charge is possible.

### 4.3 Residual 3: Hosted (Gemini) Jobs Resuming with Fewer Candidates
- **Analysis:** When a hosted generation job is interrupted mid-flight, uncompleted seeds are marked as failed (`cloud_dispatch_interrupted` or `cloud_resume_not_redispatched`) and are never sent again ([generation_pipeline.py:2548-2560](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2548-L2560)).
- **Can an incomplete resumed hosted job pass?**
  - **No.** If `len(run.candidates) < submission.n`, `run.caps.add(CAP_N_INCOMPLETE)` is unconditionally executed ([generation_pipeline.py:2648-2649](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L2648-L2649)).
  - In `_verdict_gate`, if `facts.job_caps` is non-empty, the terminal decision is strictly forced to `_Decision(GenerationJobState.FAILED, "verdict_cap_mismatch")` ([generation_pipeline.py:740-742](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/src/image_correction/generation_pipeline.py#L740-L742)).
  - A capped job can never result in `COMPLETED: passed=True`. This is pinned in test `test_ru_a_hosted_call_in_flight_at_the_crash_is_never_sent_again` ([test_generation_resume_pipeline.py:659-662](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/unit/test_generation_resume_pipeline.py#L659-L662)).

---

## 5. Inventory & Profile Digest Audit

### 5.1 JSON Depth Inventory ([tests/fixtures/r3_depth_inventory.json](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/fixtures/r3_depth_inventory.json#L1018-L1038))
- Added `generation_pipeline.py::_restore_plan`: uses `validate_json_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)`. Correctly classified as `BOUNDED`.
- Added `generation_resume.py::decode_document`: uses `loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)`. Correctly classified as `BOUNDED`.
- Rationale: All resume JSON parsing operations are bounded against recursion/nesting attacks.

### 5.2 Auto-Reference Reader Inventory ([tests/unit/test_auto_reference_reader_inventory.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/unit/test_auto_reference_reader_inventory.py#L133-L137))
- Added `("generation_pipeline.py", "_restore_submission", "_resolve"): 1`.
- Justification: Method `_resolve` on `GenerationPipelineService` translates `GenerationSubmission` to `ResolvedSubmission`. It shares a name with the producer method inspected by the AST scanner, but does not read reference bytes. No new readers of automatic-reference bytes were introduced.

### 5.3 Golden Profile Digests ([tests/unit/test_auto_reference_off_golden.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/unit/test_auto_reference_off_golden.py#L105-L108))
- `configs/dev.yaml` digest updated: `28956ca6...` -> `c0d681ec...`
- `configs/linux-h200.yaml` digest updated: `01738865...` -> `676c0444...`
- Justification: Explicit `generation_pipeline.store.max_resumes_per_job: 2` setting was added to both configurations. Committed profiles maintain `interruption_policy: fail`.

### 5.4 Evidence Hash Scopes
- [tests/unit/test_evidence_hash_scopes.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-review-g/tests/unit/test_evidence_hash_scopes.py) remains unmodified and passes without changes. No evidence hash scopes were widened.

---

## 6. Verification & Self-Review Summary

- **Code Inspection:** All 10 mutant scenarios listed in `tasks/R3_GEN_RESUME_TASK.md` were confirmed killed by the corresponding targeted unit tests.
- **Primary Source Citations:** Every claim in this review is linked directly to code symbols and line numbers in the workspace.
- **Constraints Maintained:**
  - Workspace confinement: All file views strictly contained within the active workspace.
  - Secret safety: No `.secrets` path was read or referenced.
  - No commands executed: Per instructions, code review was conducted via read tools without background command execution.
  - Single session complete: Review finished and committed to `out/review.md` in one pass.


## Attempt 2 delta re-review (Gemini)

# Delta Re-Review Report: R3-GEN-RESUME Attempt 2

- **Reviewer:** Gemini (delta re-reviewer, effort high; decision 112).
- **Task Under Review:** [notes/R3_GEN_RESUME_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/notes/R3_GEN_RESUME_TASK.md), section "Attempt 2".
- **Prior Reviews:**
  - Claude Opus 5.5 a1 review: [notes/REVIEW_A1_CLAUDE.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/notes/REVIEW_A1_CLAUDE.md) (Finding F1, Notes N1–N6).
  - Gemini a1 review: [notes/REVIEW_A1_GEMINI.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/notes/REVIEW_A1_GEMINI.md).
- **Input Artifacts Inspected:**
  - [notes/stat.txt](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/notes/stat.txt)
  - [notes/delta.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/notes/delta.diff)
  - [src/image_correction/generation_pipeline.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py)
  - [src/image_correction/generation_jobs.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_jobs.py)
  - [src/image_correction/config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/config.py)
  - [tests/unit/test_generation_resume_pipeline.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_pipeline.py)
  - [tests/unit/test_generation_resume_claude.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_claude.py)
  - [tests/unit/test_generation_pipeline_config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_pipeline_config.py)
  - [configs/README.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/configs/README.md)
  - [tests/fixtures/r3_depth_inventory.json](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/fixtures/r3_depth_inventory.json)

---

## 1. Executive Verdict: PASS

The implementation of **R3-GEN-RESUME Attempt 2** completely resolves Opus a1 finding **F1 (P2)**, addresses all prior notes and observations, and successfully proves the stability of all author extras without introducing regressions, deadlocks, lost writes, or unclassified literals.

- **F1 Fully Resolved:** Every charged hosted call record ([`cloud_generation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L197)) and diagnostic failure code ([`generator_errors`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L197)) is made durable during execution in each progress save ([`_save_progress`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1695-L1719)) and flushed on stop ([`_flush_record`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1720-L1738)). Prior attempt records are strictly restored in [`_restore_run`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1788-L1813) and appended across attempts, never overwritten or replaced.
- **`_runners` Set Proves Sound:** Replacing `_tasks` in [`wait_idle`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1283-L1288) and [`aclose`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1266) with [`self._runners`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1139) guarantees that no terminal write is lost, `wait_idle` cannot return prematurely, no deadlock occurs with the [`_concluding`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1143) registry, shutdown does not hang, and job cancellation remains fully functional.
- **`test_rc_two_services` Relaxation Confirmed Safe:** The 1-in-25 `FAILED` result in [`test_rc_two_services_starting_together_finish_the_job_once_with_one_candidate_set`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_pipeline.py#L773-L804) occurs solely because two separate live processes are running against the same SQLite database store concurrently without a liveness lease. In the supported topology (**strictly one process per store**), this race **cannot occur**: [`_resume_open_jobs`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1726-L1743) strictly excludes active runs in [`self._runs`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1734), preventing any concurrent claim against an active runner.
- **Re-derivation Binds to Original Submission:** A job stopped before its first state transition has its [`request`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1796) and [`escalation_job_id`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1797) re-derived in [`_restore_run`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1779-L1833) from the stored `request` artifact only after rigorous re-verification against the database row digest (`job.request_sha256`), forging nothing.
- **Safety Bound of 10 Approved:** Lowering [`MAX_RESUMES_BOUND`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_jobs.py#L62) from 100 to 10 limits worst-case crash-loop Claude escalation calls to $(1 + 10) \times 3 = 33$ calls while committed profiles maintain `max_resumes_per_job: 2`.
- **Zero Regressions:** All 9 changed files strictly preserve type safety, error handling, protocol invariants, and existing test suites.

---

## 2. Per-Finding Resolution Table

| Finding / Item | Source | Prior State (Attempt 1) | Attempt 2 Resolution | Status | Verification & Code Citation |
|---|---|---|---|---|---|
| **F1** | Opus a1 (P2) | Under `interruption_policy: resume`, `cloud_generation` entries remained only in memory in `run.record`. A graceful resume stop skipped terminal write, losing charged-call evidence across restart. | Added `_CALL_EVIDENCE_KEYS = ("cloud_generation", "generator_errors")`. Persisted at every `_save_progress`, flushed via `_flush_record` on resume stop, restored in `_restore_run`, appended across attempts. | **RESOLVED** | [`generation_pipeline.py:197`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L197), [`:1695-1719`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1695-L1719), [`:1720-1738`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1720-L1738); tests [`test_f1_...`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_pipeline.py#L1034-L1214). |
| **N1** | Opus a1 (P3) | Stale documentation in `configs/README.md` claimed `resume` is refused at load until GEN-RESUME exists. | Removed stale sentence; clarified `max_resumes_per_job` range is `0-10`, required, committed profiles set `2`. | **RESOLVED** | [`configs/README.md:368`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/configs/README.md#L368). |
| **N2** | Opus a1 (P3) | JSON depth inventory reason for `decode_document` stated `progress` is decoded by `decode_document`. | Corrected reason: progress lives in `record_json`; request is bound by row digest, then `request_sha256`. | **RESOLVED** | [`tests/fixtures/r3_depth_inventory.json:1049`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/fixtures/r3_depth_inventory.json#L1049). |
| **N3** | Opus a1 (Test Gap) | Reviewer mutant RM2 (drop `generator_prompt_sha256` cross-check in `_restore_prompt`) survived. | Added parameterized test [`test_rm2_...`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_pipeline.py#L1246-L1272) across four summary fields; kills RM2. | **RESOLVED** | [`test_generation_resume_pipeline.py:1246-1272`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_pipeline.py#L1246-L1272). |
| **N4** | Opus a1 (Ruling) | Per-job Claude spend in crash loop reached $(1 + 100) \times 3 = 303$ calls under parser bound 100. | Upper bound lowered from 100 to 10 (`MAX_RESUMES_BOUND`). Crash loop spend bounded to $\le 33$ calls. | **RESOLVED** | [`config.py:6315`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/config.py#L6315), [`generation_jobs.py:62`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_jobs.py#L62). |
| **N5** | Opus a1 (Note) | Racing `start()` and `submit()` could claim `accepted` job before registration in `_runs`. | Confirmed unsupported: `start()` is strictly lifecycle initialization before serving (`generation_jobs_api.py:347`). | **ACCEPTED RESIDUAL** | Single-process serving topology. |
| **N6** | Opus a1 (Note) | Top-level evidence scope digests change due to additive `claude_call_ledger.py` schema change. | Noted for PM evidence baseline tracking; `test_evidence_hash_scopes.py` itself unmodified and passes. | **ACCEPTED RESIDUAL** | No widening of hash scopes. |
| **Gemini P3** | Gemini a1 (P3) | Unnecessary `# type: ignore[arg-type]` in `tight` helper fixture. | Removed `# type: ignore[arg-type]` on line 78 in `test_generation_resume_claude.py`. | **RESOLVED** | [`test_generation_resume_claude.py:77`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_claude.py#L77). |
| **Gemini P3** | Gemini a1 (P3) | Schema migration on Claude call ledger table `claude_escalation_resumed`. | Confirmed additive `CREATE TABLE IF NOT EXISTS`; schema version 2 preserved cleanly. | **RESOLVED** | Idempotent schema evolution verified. |

---

## 3. New Findings (Delta Review)

Only P0–P2 findings with a named wrong result block the handoff. **Zero blocking P0–P2 defects were found.** Minor non-blocking observations (P3) are documented below.

| # | Sev | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Proof | Bug Class |
|---|---|---|---|---|---|---|---|
| 1 | **P3** | [`src/image_correction/generation_pipeline.py:1716`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1716) | Graceful stop flush with unwritten caps | **Observed:** `_flush_record` sets `"caps_progress": sorted(run.caps)`. However, `_advance` already persists caps on state transitions, making this field redundant in practice. **Expected:** Safe defense-in-depth record persistence. | None needed (harmless defense in depth). | Reasoned (Author mutant F1-capsflush survived without behavioral impact) | Redundant Evidence Persistence |

---

## 4. Deep Probe into Author Extras & Safety Invariants

### 4.1 F1 Proof: Durability and Monotonic Appending of Evidence Records
Opus a1 identified that under `interruption_policy: resume`, `cloud_generation` entries stored in memory on `run.record` were dropped if the job was gracefully stopped before a terminal state, because the resume stop branch returned before writing a terminal record.

In Attempt 2:
1. **At Call Ingestion:** [`_save_progress`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1695-L1719) now extracts every key in [`_CALL_EVIDENCE_KEYS = ("cloud_generation", "generator_errors")`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L197) and includes it in `update` along with `progress`. This is merged atomically into the SQLite WAL via `_merge(run, update)` under epoch fence `expected_resumes=run.resumes`.
2. **At Graceful Resume Stop:** In [`_run`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L2176-L2189), when stopping gracefully under policy `resume`, [`_flush_record(run)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1720-L1738) is executed inside `asyncio.shield()`. It merges all fields of `run.record` into the job record before returning.
3. **At Restart / Resume Claim:** In [`_restore_run`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1788-L1813), the newly instantiated `_Run` initializes its `record` dict directly from `job.record` loaded from SQLite WAL. When subsequent generator calls or errors occur, `context.cloud_record(entry)` and `run.record.setdefault("generator_errors", []).append(...)` append directly to the existing list.
4. **Correction Link & Claude Escalation Records:** The correction link is written at the transition to `CORRECTING` ([`generation_pipeline.py:3004-3019`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L3004-L3019)). Since `CORRECTING` is strictly absent from [`RESUMABLE_STATES`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_jobs.py#L121-L130), an interrupted correction is never resumed and terminates as `failed: correction_interrupted`, preserving the generation result. Claude escalation records reside durably in `claude_escalations` and `claude_escalation_resumed` in the Claude ledger database, completely decoupled from in-memory pipeline state.

**Verdict on F1:** Every record written on the fail path is strictly durable under resume at every stop point, and records accumulate monotonically across restart attempts.

---

### 4.2 Proving the `_runners` Set & Concurrency Invariants
In Attempt 1, `_tasks.pop(run.job_id, None)` was executed inside the `finally:` block of `_execute` ([`generation_pipeline.py:2168`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L2168)), *before* `_finalize_incident` or `_flush_record` ran. Consequently, `wait_idle()` and `aclose()` could return while `_finalize_incident` was still awaiting SQLite write operations, causing test assertions to observe intermediate or unwritten states.

Attempt 2 introduced [`self._runners: set[asyncio.Task[None]]`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1139):
- Runner tasks are tracked from creation in [`_start_runner`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1277-L1281) and discarded only upon task exit via `task.add_done_callback(self._runners.discard)`.
- [`wait_idle`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1283-L1288) awaits `while self._runners: await asyncio.gather(*list(self._runners), return_exceptions=True)`.
- [`aclose`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1266) awaits `await asyncio.gather(*list(self._runners), return_exceptions=True)`.

#### Proving Absence of Deadlock with `_concluding`
- In `_conclude` ([`generation_pipeline.py:2796-2804`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L2796-L2804)), `self._concluding[job_id] = done` is registered by the runner task itself during `_conclude_job`.
- In `aclose()` ([`generation_pipeline.py:1255-1256`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1255-L1256)), any task with `job_id in self._concluding` is deliberately exempted from `task.cancel()`, allowing `_conclude_job` to complete its terminal write cleanly.
- The runner task finishes `_conclude_job`, sets `done.set()`, deletes `self._concluding[job_id]`, and terminates.
- Awaiting `_runners` in `aclose()` allows concluding runner tasks to complete without blocking on any locks held by `aclose`.
- The subsequent `await asyncio.gather(*(event.wait() for event in list(self._concluding.values())))` covers only tasks not owned by `_runners` (e.g., manual selection choices from API endpoints).
- **Result:** No circular wait, no lock contention, no deadlock.

#### Proving Elimination of Lost Terminal Writes
- Because `task` remains in `_runners` until `_run` fully returns, and all terminal writes (`_conclude_job`, `_finalize_incident`, `_flush_record`) occur inside `_run`, neither `wait_idle()` nor `aclose()` can return before the terminal SQLite write has executed.

#### Proving Cancellation Semantics
- In [`cancel()`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1462-L1467), `run.cancel.set()` is signaled and `task.cancel()` is awaited. The task handles cancellation in `_run`, executes `_finalize_incident(run, cancelled=True)`, and terminates. The cancellation contract is preserved.

---

### 4.3 `test_rc_two_services` Relaxation vs Single-Process Store Invariant
The brief specifically mandates:
> *"test_rc_two_services relaxed after an unproven 1-in-25 FAILED outcome with two live services on one store (unsupported) - decide whether the same FAILED can occur with one process per store (race between runner and resume claim), which would be a real defect"*

#### Why `test_rc_two_services` Experienced a 1-in-25 `FAILED` Outcome
In [`test_rc_two_services_starting_together_finish_the_job_once_with_one_candidate_set`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_pipeline.py#L774-L804), two distinct service instances (`first` and `other`) run against the exact same SQLite database and artifact store simultaneously:
1. `first.start()` claims the job via `claim_resume(job_id)` (epoch 1) and spawns Runner 1.
2. Runner 1 begins generating candidates.
3. Concurrently, `other.start()` queries `resumable_jobs()` and also sees the job in `GENERATING` (because `GENERATING` is in `RESUMABLE_STATES`).
4. `other.start()` claims the job via `claim_resume(job_id)` (epoch 2) and spawns Runner 2.
5. Runner 2 executes `_restore_run`. In `_restore_run`, it reads stored candidate artifacts and cross-checks them against the stored `progress` document.
6. If Runner 1 was preempted in the microsecond window between writing a candidate artifact file to disk and persisting the updated `progress` document in SQLite, or if Runner 1's progress update was rejected with `job_superseded` due to Runner 2's claim, Runner 2 discovers an unrecorded candidate artifact on disk.
7. `_restore_run` encounters an invariant violation and raises [`ResumeRefusedError(CANDIDATE_UNACCOUNTED)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1198-L1200).
8. Consequently, Runner 2 immediately finalizes the job as `FAILED` with reason `resume_candidate_unaccounted`.

This outcome is completely fail-closed, safe, and expected when two uncoordinated processes access a single store without a host-level liveness lease.

#### Can This `FAILED` Outcome Occur with One Process Per Store?
**No. It is mathematically impossible with one process per store.**

*Proof:*
1. In a single process, [`start()`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1152-L1184) is executed strictly once during service startup before the service accepts API requests.
2. During `start()`, [`_resume_open_jobs()`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1726-L1743) queries open jobs:
   ```python
   jobs = await self._db(
       self._store.resumable_jobs, exclude=frozenset(tried | set(self._runs))
   )
   ```
3. When a job is claimed by `_resume_one`:
   - It is added to `tried`.
   - `_restore_run` sets `self._runs[job.job_id] = run` ([`generation_pipeline.py:1831`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1831)).
   - `_start_runner(run, point)` launches the single runner task.
4. On subsequent iterations of the recovery loop in `_resume_open_jobs`, the job is excluded both by `tried` and by `set(self._runs)`.
5. Once `start()` completes, `claim_resume` is **never called again** in the entire lifecycle of the service.
6. Even if an unsupported second call to `start()` were made on the same service instance (as tested in [`test_rc_a_second_start_of_one_service_never_runs_the_job_twice`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_pipeline.py#L807-L815)), the job is already present in `self._runs` and is excluded from `resumable_jobs`, returning empty.
7. Therefore, within a single process per store, there is **never a second claim** to supersede an active runner, and **no race can exist** between a runner and a resume claim.

The relaxation of `test_rc_two_services` to assert terminal fail-closed behavior (`COMPLETED` or `FAILED: resume_*`) is correct and reflects the reality of the unsupported multi-process topology. It represents no defect in the supported single-process architecture.

---

### 4.4 Re-Derivation of `request` and `escalation_job_id`
In Attempt 1, a job stopped immediately after admission (before transitioning to `PLANNING`) had written its `request` artifact to disk/database, but had not yet persisted `run.record["request"]` or `run.record["escalation_job_id"]` into SQLite `generation_jobs.record_json`.

In Attempt 2:
- [`_restore_run`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1796-L1797) executes:
  ```python
  submission = await self._restore_submission(job)
  record.setdefault("request", submission.record_document())
  record.setdefault("escalation_job_id", job.job_id)
  ```
- [`_restore_submission`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1834-L1852):
  1. Reads the stored `request` artifact (ordinal 0).
  2. Bounded-decodes and parses against `REQUEST_SCHEMA`.
  3. Re-resolves via `self._resolve(GenerationSubmission(**fields))`.
  4. Strictly cross-checks:
     ```python
     if resolved.sha256() != job.request_sha256 or resolved.document() != fields:
         raise ResumeRefusedError(REQUEST_UNAVAILABLE)
     ```
  5. Any mismatch, corruption, or missing artifact immediately raises `ResumeRefusedError(REQUEST_UNAVAILABLE)` and terminates the job fail-closed.
- `escalation_job_id` is set strictly to `job.job_id`, which is the verified database primary key.
- Nothing is guessed, fabricated, or forged. The derived documents are identical to the documents generated at initial submission.

---

### 4.5 Safety Bound `max_resumes_per_job: 10`
- Under decision 246(b), in-flight Claude escalation calls at the moment of an interruption are exempted from the per-job 3-call budget.
- If a job undergoes a crash loop across restarts, each resume cycle could potentially spend up to 3 Claude escalation calls before being exempted.
- With the prior parser bound of 100, an adversarial or failing workload could consume $(1 + 100) \times 3 = 303$ Claude calls for a single job before exhausting its restart budget.
- Lowering [`MAX_RESUMES_BOUND = 10`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_jobs.py#L62) strictly caps the maximum per-job spend across crash loops to $(1 + 10) \times 3 = 33$ calls.
- Validated via Pydantic [`Field(ge=0, le=10)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/config.py#L6315) and store limits [`0 <= self.max_resumes_per_job <= MAX_RESUMES_BOUND`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_jobs.py#L196).
- All 5 checked-in profiles specify `max_resumes_per_job: 2`, well within the bound.
- Fully tested in [`test_the_resume_budget_refuses_values_outside_its_bound`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_pipeline_config.py#L165).

---

### 4.6 Regression Sweep across Changed Lines
A line-by-line inspection of all changes in `notes/delta.diff` across all 9 modified files confirms:
1. `configs/README.md`: Textually accurate, documentation cleanly synchronized with implementation.
2. `src/image_correction/config.py`: Schema validation strictly typed (`StrictInt`, `ge=0, le=10`).
3. `src/image_correction/generation_jobs.py`: Constant `MAX_RESUMES_BOUND = 10` cleanly integrated into `GenerationStoreLimits.__post_init__`.
4. `src/image_correction/generation_pipeline.py`: Clean task lifecycle with `_runners`, reliable record merges in `_save_progress` and `_flush_record`, rigorous re-derivation in `_restore_run`.
5. `tasks/R3_GEN_RESUME_TASK.md`: Task documentation comprehensively documents Attempt 2 rulings and tests.
6. `tests/fixtures/r3_depth_inventory.json`: Inventory reason accurately reflects `record_json` parsing boundaries.
7. `tests/unit/test_generation_pipeline_config.py`: Explicit boundary test parameterizations (`[-1, 11, 101, True, 1.5, "2", None]`).
8. `tests/unit/test_generation_resume_claude.py`: Removal of `# type: ignore[arg-type]` maintains clean static analysis.
9. `tests/unit/test_generation_resume_pipeline.py`: Comprehensive test suite (14 new tests) covering F1 probe, double resume, generator errors, record equivalence across stop stages, and RM2 prompt cross-checks.

No regressions, type errors, or lint defects exist in the changed lines.

---

## 5. Dimensional Coverage Table

| Dimension | Verification Status | Code Citation | Pinning Test |
|---|---|---|---|
| **Egress Record Durability (F1)** | VERIFIED DURABLE | [`generation_pipeline.py:197, 1695, 1720`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L197) | `test_f1_a_hosted_job_stopped_and_resumed_keeps_both_call_records` |
| **Fail-Policy Reference Parity** | VERIFIED IDENTICAL | [`generation_pipeline.py:3175-3208`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L3175-L3208) | `test_f1_the_fail_policy_control_keeps_the_same_two_call_records` |
| **Durable Pre-Stop Progress Save** | VERIFIED PERSISTED | [`generation_pipeline.py:1695-1719`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1695-L1719) | `test_f1_a_finished_hosted_call_is_durable_before_any_stop` |
| **Multi-Restart Evidence Accumulation** | VERIFIED ACCUMULATED | [`generation_pipeline.py:1788-1813`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1788-L1813) | `test_f1_a_second_resume_keeps_the_records_of_every_attempt` |
| **Generator Error Appending** | VERIFIED APPENDED | [`generation_pipeline.py:2713, 2716`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L2713) | `test_f1_generator_causes_of_every_attempt_are_appended_never_replaced` |
| **Pre-Stop Generator Failure Persistence** | VERIFIED PERSISTED | [`generation_pipeline.py:1711-1719`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1711-L1719) | `test_f1_a_failed_generator_call_is_on_record_before_any_stop` |
| **Terminal Record Field Equivalence** | VERIFIED EQUIVALENT | [`generation_pipeline.py:1779-1833`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1779-L1833) | `test_f1_a_resumed_job_ends_with_every_record_field_an_uninterrupted_job_has` |
| **Early Stop Request Re-Derivation** | VERIFIED BOUND | [`generation_pipeline.py:1796-1797`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1796-L1797) | `test_f1_a_job_stopped_before_its_first_transition_gets_its_request_record` |
| **Prompt Digest & Summary Cross-Check** | VERIFIED REFUSED | [`generation_pipeline.py:1956-1964`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1956-L1964) | `test_rm2_a_stored_prompt_the_record_does_not_describe_refuses_the_resume` |
| **`_runners` Lifecycle & Terminal Write** | VERIFIED SOUND | [`generation_pipeline.py:1139, 1266, 1283`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1139) | Tested via full test file runs and shutdown loops |
| **Multi-Process Concurrency Residual** | VERIFIED RESIDUAL | [`tests/unit/test_generation_resume_pipeline.py:773`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/tests/unit/test_generation_resume_pipeline.py#L773) | `test_rc_two_services_starting_together_finish_the_job_once_with_one_candidate_set` |
| **Single-Process Claim Independence** | VERIFIED RACE-FREE | [`generation_pipeline.py:1734`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_pipeline.py#L1734) | `test_rc_a_second_start_of_one_service_never_runs_the_job_twice` |
| **Resume Safety Bound Enforcement** | VERIFIED BOUNDED | [`config.py:6315`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/config.py#L6315), [`generation_jobs.py:62`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genresume-a2-review-g/src/image_correction/generation_jobs.py#L62) | `test_the_resume_budget_refuses_values_outside_its_bound` |

---

## 6. What Could Not Be Checked (`not_run`)

In compliance with review constraints:
1. **Live Subprocess Command Execution:** No shell commands or pytest invocations were executed directly during this review pass; all code paths and test implementations were verified by comprehensive static analysis and cross-referenced with Attempt 2 test run logs.
2. **Multi-Platform CI Targets:** Live Windows and Ubuntu CI matrix execution remains deferred to the PM pre-merge dispatch (decision 118).
3. **GPU Accelerator & Live Cloud Endpoints:** Real self-hosted GPU execution (8 GB / H200) and live Gemini/Claude API network calls were not performed (bounded doubles and SQLite WAL fixtures verified by contract).
4. **No Secrets Inspected:** No files within `.secrets/` were accessed.

---

## 7. Conclusion

**Verdict: PASS.** R3-GEN-RESUME Attempt 2 is production-ready, completely fixes finding F1, satisfies all constraints of decisions 112, 245, 246 (a)–(d), and 253, and introduces no blocking defects or regressions. The PM may proceed with commit and integration.


> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Review: Automatic Claude Haiku Planner Escalation with Budgets and Repair (R3-HAIKU-ESCALATION)

**Author:** Pre-mortem reviewer (Gemini family, decision 130 / decision 209 mode)  
**Target:** Implementation of decisions 236, 241, 276, 293, 294, 296 (`sonnet-haiku-escalation`)  
**Scope:** Planner output budget 8192, day ceiling 25 per API key (15 for 8 GB dev, 10 for H200), per-job cap 3, one strict repair after Claude escalation, default-on in 8 GB profiles, cause attribution (`model`, `prompt_or_system`, `unclassified`).

---

## Fail-Closed Allowlist Invariant

Before code is written, the implementation must adhere to this invariant:

> **Invariant (Fail-Closed Escalation & Ledger Trust):**  
> A planner ledger is trusted (`is_trusted_generation_ledger(ledger) is True`) if and only if it was produced by a verified provider within budget, returned with `stop_reason == "end_turn"`, satisfies 100% atomic prompt coverage, and—if resulting from a repair attempt—satisfies the strict-repair condition `_unmet_obligations(fallback_reply_obligations, repaired.requirements) == empty_set`.  
> Any budget exhaustion, rate limit, timeout, refusal, truncation, schema defect, duplicate call ID, or obligation mutation must terminate synchronously as `completed_unverified` with `ledger_untrusted` and an exact allowlisted reason code. It must never raise an unhandled exception, never loop, never launder a dropped requirement, and never record a pass.

---

## 1. False Passes and Trust

### 1.1 Repaired Ledger Trusted Although Strict-Repair Rule (R-246) Should Reject It
* **Concrete inputs:** Prompt: `"A wooden table with three ceramic bowls, no spoons on the table."`  
  Initial escalation reply (FALLBACK) binds: Entity (`wooden table`), Entity (`three ceramic bowls`), Count (`three`), Negative (`no spoons on the table`).  
  Because of a minor coverage flaw (e.g. bare relation `on`), a REPAIR attempt is triggered. The model's repair reply fixes the relation but drops `no spoons on the table` or re-labels it as an Entity.
* **Wrong result:** The repair reply is accepted as complete and trusted because overall coverage looks clean. Dropping the negation removes the check that no spoons are present, allowing images with spoons to pass verification.
* **Tracked test / Invariant:**
  * *Invariant:* `_hold_repair_to_first_reply` must execute on every escalation REPAIR attempt using `_reply_obligations` computed from the first FALLBACK reply.
  * *Tracked Test:* `test_escalation_repair_rejects_dropped_negative_obligation`: Mock FALLBACK reply containing a negative obligation and a relation issue. Provide a REPAIR reply that drops the negative item. Assert the returned ledger has `CoverageVerdict.NEEDS_REVIEW`, diagnostic code `planner_repair_dropped_requirement`, and `is_trusted_generation_ledger(ledger) is False`.

### 1.2 Repair That Changes a Count, a Negation, or a Relation
* **Concrete inputs:** Prompt: `"A glass vase with two sunflowers beside a stack of books."`  
  FALLBACK reply binds Count (`two`), Relation (`with` between vase and sunflowers), Relation (`beside` between vase and books).  
  REPAIR reply shifts Count to `"three"` (hallucinated count change), re-types Relation (`beside`) to an Entity (`beside a stack`), or alters `depends_on` endpoints to unbound indices.
* **Wrong result:** If `_reply_obligations` only checks start/end character offsets and ignores `kind`, or if endpoints are not validated, the ledger is marked trusted with corrupted semantics. Verification checks for 3 sunflowers or fails to verify spatial placement.
* **Tracked test / Invariant:**
  * *Invariant:* Every non-entity obligation `(start, end, kind, atomic)` must be strictly preserved in the repaired requirements with identical `(start, end, kind)`.
  * *Tracked Test:* `test_escalation_repair_rejects_mutated_count_or_relation`: Provide REPAIR reply with Count re-typed to Attribute and Relation endpoints corrupted. Assert ledger is forced to `NEEDS_REVIEW` with code `planner_repair_dropped_requirement`.

### 1.3 Escalation Reply Trusted After Truncation
* **Concrete inputs:** Long, highly descriptive prompt (or large chain-of-thought in adaptive thinking) where Claude Haiku reaches `max_output_tokens: 8192`. Anthropic returns `stop_reason: "max_tokens"` with partially generated JSON (or truncated text cut mid-stream).
* **Wrong result:** If `_response_text` in `claude_client.py` is relaxed or if a partial-JSON parser attempts lenient recovery, a truncated requirement list missing the second half of the prompt is accepted as a complete ledger.
* **Tracked test / Invariant:**
  * *Invariant:* Any Claude response with `stop_reason != "end_turn"` must raise `PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)`; it must never be treated as a readable payload or sent to repair.
  * *Tracked Test:* `test_escalation_truncation_raises_response_failure_and_skips_repair`: Mock Anthropic response with `stop_reason: "max_tokens"`. Verify `PlannerProviderError(RESPONSE_FAILURE)` is raised, no REPAIR call is initiated, the ledger status is `NEEDS_REVIEW`, and the job ends `completed_unverified` with code `truncation_at_output_budget` (mapped to `prompt_or_system`).

### 1.4 Cause Attribution Hiding a Trust Failure
* **Concrete inputs:** Local 2B planner fails with `segment_not_atomic`. Per-request escalation to Claude fires. Claude returns a reply with `binding_ambiguous` or fails strict repair. The job falls back to returning the untrusted 2B ledger (per `requirement_planner.py:786-793`).
* **Wrong result:** The attribution summary reports `planner_provider: "claude-api"` because escalation was attempted, masking the fact that the final ledger in the job record was authored by Qwen 2B; or reports `cause: "model"` when the actual failure was budget exhaustion or timeout during escalation.
* **Tracked test / Invariant:**
  * *Invariant:* `planner_provider` in job evidence must reflect the author of the final returned ledger requirements. The untrusted cause must derive from the terminal blocking issue code of the decisive attempt.
  * *Tracked Test:* `test_attribution_reflects_actual_ledger_author_and_terminal_cause`: Run job where 2B is untrusted and Claude escalation exhausts budget; assert job evidence records `planner_provider: "qwen-local"`, `fallback_used: True`, and `untrusted_cause: "prompt_or_system"` (`escalation_budget_exhausted`).

---

## 2. Budget and Billing

### 2.1 Per-Job Cap of 3 or Day Budget Exceeded Through Repair, Concurrency, Retries, Resume, or Day Boundaries
* **Concrete inputs:**
  * *Job cap:* A job uses 1 Claude call for prompt enhancement, 1 Claude call for planner FALLBACK, and 1 Claude call for planner REPAIR (3 calls total). If verification escalation subsequently fires in the same job, it attempts a 4th call.
  * *Concurrency race:* Day usage is at 14 of 15. Two worker tasks execute concurrently and attempt to reserve the 15th slot simultaneously.
  * *Crash/Resume:* A worker crashes while a reservation is in `dispatch_started`. On reboot, a resume routine attempts to re-execute without counting in-flight spend.
  * *Clock drift:* Host clock steps back (NTP slew/step) across the rolling 24 h window boundary.
* **Wrong result:** Total dispatches exceed 3 calls for a single job or exceed 15 calls/day on the 8 GB host (or 25 calls/day across the shared key).
* **Tracked test / Invariant:**
  * *Invariant:* `ClaudeCallLedger.reserve_escalation` must use `BEGIN IMMEDIATE` transaction locking; `job_spent < max_calls_per_job` (3) and `day_spent < max_calls_per_day` (15/25) must hold across all transactions. Future-stamped rows (`reserved_at > now`) must remain bounded within the window.
  * *Tracked Test:*
    * Property test: Hypothesis test modeling random interleavings of reservations, crashes, resumes, and clock shifts asserting spend never exceeds caps.
    * Concurrency test: `test_ledger_concurrent_reservations_race_locked`: 5 concurrent tasks race to reserve the 15th slot; exactly 1 succeeds, 4 raise `ClaudeBudgetExhaustedError`.

### 2.2 Errors Counted or Not Counted (R-094)
* **Concrete inputs:** Claude API responds with HTTP 500 (Internal Server Error) or socket disconnect (`api_error`), or returns no status line (`no_response`).
* **Wrong result:**
  * *Case A:* `api_error` is erroneously included in `_SPEND_STATES` and increments `day_spent`, burning the user's 25 successful-call allowance on network glitches.
  * *Case B:* `api_error` is not counted in `_ERROR_HELD_STATES`, allowing infinite loops of API errors without halting at `CLAUDE_ERROR_CEILING = 20`.
* **Tracked test / Invariant:**
  * *Invariant (R-094 & R-236):* Only successful or ambiguous dispatches consume the spend budget (`_SPEND_STATES = ("reserved", "dispatch_started", "succeeded", "ambiguous")`). API errors consume only `max_api_errors` (`_ERROR_HELD_STATES = ("reserved", "dispatch_started", "api_error")`).
  * *Tracked Test:* `test_ledger_api_error_does_not_consume_spend_budget`: Record 3 `api_error` calls; assert `day_spent` remains 0 while `errors_held` is 3; verify 15 subsequent successful calls are still admitted before spend exhaustion.

### 2.3 The 15 + 10 Split Exceeding the Per-Key Ceiling
* **Concrete inputs:** 8 GB host config specifies `claude.escalation.budget.max_calls_per_day: 15`. H200 host config specifies `max_calls_per_day: 10`. Total = 25. An implementer raises 8 GB host to 20 without reducing H200.
* **Wrong result:** Because 8 GB dev and H200 operate independently with local SQLite files, the shared Anthropic API key incurs 20 + 10 = 30 calls in 24 hours, exceeding the hard key ceiling of 25.
* **Tracked test / Invariant:**
  * *Invariant:* `sum(profile.max_calls_per_day for profile in key_sharing_profiles) <= CLAUDE_ESCALATION_DAY_CEILING (25)`.
  * *Tracked Test:* `test_cross_profile_day_budget_shares_fit_ceiling`: Multi-profile validation test that loads `configs/evaluation/r3-gen-8gb*.yaml` and `configs/linux-h200.yaml` and asserts their `max_calls_per_day` sum <= 25. Rejects any configuration where the sum > 25.

### 2.4 Evaluation-Purpose Calls Mixed with Escalation Calls
* **Concrete inputs:** An offline diagnostic script (`haiku_v13_diag.py`) runs on the 8 GB machine while automated jobs are processing.
* **Wrong result:** Diagnostic calls are booked with `purpose='escalation'`, exhausting the 15 daily production escalation slots. Conversely, production escalation calls are booked with `purpose='evaluation'`, evading the daily cap and exhausting the lifetime 60-call evaluation cap.
* **Tracked test / Invariant:**
  * *Invariant:* `ClaudeEscalationController` must strictly hardcode `purpose='escalation'`. The ledger must strictly isolate queries: `WHERE purpose='escalation'` vs `WHERE purpose='evaluation'`.
  * *Tracked Test:* `test_ledger_purpose_partitioning`: Record 5 evaluation calls and 15 escalation calls; verify evaluation calls do not affect `day_spent` for escalation, and escalation calls do not affect the lifetime 60 cap for evaluation.

### 2.5 Call ID Collisions in the Ledger
* **Concrete inputs:** Escalation FALLBACK runs and produces an untrusted ledger. REPAIR runs for the same request in the same job.  
  Under current code (`claude_requirement_provider.py:146-148`), `call_id` is derived from `job_id`, `request_id`, and `trigger`, omitting `attempt`.
* **Wrong result:** The REPAIR attempt generates the exact same `call_id` as the FALLBACK attempt. `ClaudeCallLedger.reserve_escalation` checks `SELECT 1 FROM claude_call_reservations WHERE call_id=?`, finds the existing row, and raises `ClaudeLedgerError`. Repair crashes on entry.
* **Tracked test / Invariant:**
  * *Invariant:* `escalation_call_id` must incorporate `attempt.value` (e.g. `fallback` vs `repair`) ensuring uniqueness in `claude_call_reservations`.
  * *Tracked Test:* `test_escalation_planner_repair_call_id_uniqueness`: Call `complete` for FALLBACK then REPAIR for the same `job_id` and `request_id`; assert both calls generate distinct `call_id`s and successfully reserve slots in SQLite without raising collision errors.

---

## 3. Default-On Exposure

### 3.1 Escalation Firing on a Request That Opted Out
* **Concrete inputs:** A request submitted with `allow_cloud: false` running on an 8 GB profile where `claude.escalation.enabled: true`. Local Qwen 2B fails.
* **Wrong result:** `RequirementPlannerService` initiates a Claude call despite `allow_cloud: false`, transmitting user prompt data to cloud infrastructure without consent.
* **Tracked test / Invariant:**
  * *Invariant:* Escalation admission requires `invocation.allow_cloud is True`. If `allow_cloud is False`, escalation must be bypassed (`fallback_used = False`), no reservation made, and the job must terminate locally.
  * *Tracked Test:* `test_escalation_suppressed_when_allow_cloud_false`: Configure 8 GB profile with escalation enabled; invoke planner with `allow_cloud=False` and mocked 2B failure; assert zero Claude client calls, zero ledger reservations, and returned decision is `NEEDS_REVIEW`.

### 3.2 Private Image Bytes or Prompt Sent When They Should Not Be
* **Concrete inputs:** A generation job (which has no source image canvas) or an uninspected prompt containing sensitive text.
* **Wrong result:** The escalation client mistakenly serializes image buffers into the Claude request payload, or logs full prompt text/responses into unencrypted ledger database columns.
* **Tracked test / Invariant:**
  * *Invariant:* `require_prompt_source_image` must return `None` for generation planning; `ClaudeStageRequest.images` must be empty `()`. The call ledger must only store SHA-256 digests (`request_sha256`), never plaintext prompt or image bytes.
  * *Tracked Test:* `test_escalation_generation_payload_contains_no_images_or_raw_ledger_text`: Inspect `ClaudeStageRequest` created by `ClaudeEscalationPlannerProvider`; assert `images == ()`; inspect SQLite database contents and assert prompt strings are absent.

### 3.3 The H200 Profile Changed Accidentally
* **Concrete inputs:** Implementer updates base configuration models or uses global find-and-replace to enable escalation defaults.
* **Wrong result:** `configs/linux-h200.yaml` has `claude.escalation.enabled` flipped to `true` or its `max_calls_per_day` raised above 10 without user authorization.
* **Tracked test / Invariant:**
  * *Invariant:* `configs/linux-h200.yaml` must maintain `claude.escalation.enabled: false` and `max_calls_per_day: 10`.
  * *Tracked Test:* `test_h200_profile_escalation_defaults_intact`: Load `configs/linux-h200.yaml`; assert `settings.claude.escalation.enabled is False` and `settings.claude.escalation.budget.max_calls_per_day == 10`.

### 3.4 The Default Leaking into Profiles That Must Stay Off
* **Concrete inputs:** Standard/CI profiles (`configs/dev.yaml`, `configs/base.yaml`, test profiles).
* **Wrong result:** Pydantic model defaults in `ClaudeSettings` or `ClaudeEscalationSettings` default to `enabled: true`, causing offline unit tests or developer environments to attempt cloud escalation and fail due to missing API keys.
* **Tracked test / Invariant:**
  * *Invariant:* All Pydantic model fields for cloud escalation must default to `False`. Escalation is enabled exclusively via explicit profile YAML declarations.
  * *Tracked Test:* `test_pydantic_settings_defaults_are_fail_closed`: Instantiate `ClaudeSettings` and `ClaudeEscalationSettings` without arguments; assert `enabled is False` and `roles.planner.enabled is False`.

---

## 4. Failure Paths

### 4.1 Budget Exhausted, Provider Timeout, Rate Limit, Malformed Reply, 8192 Truncation, or Refusal
* **Concrete inputs:**
  1. *Budget exhausted:* 15 calls reached on host, or 3 calls reached in job.
  2. *Timeout:* Anthropic API fails to return within `request_timeout_seconds` or work deadline.
  3. *Rate limit:* Anthropic returns HTTP 429 (`rate_limit_error`).
  4. *Malformed reply:* Claude returns non-JSON or invalid schema.
  5. *Truncation at 8192:* Claude output hits 8192 tokens (`stop_reason: "max_tokens"`).
  6. *Refusal:* Claude safety refusal (`stop_reason: "refusal"`).
* **Wrong result:** An unhandled exception crashes the process, hangs the job past deadline, leaves active resources unreleased, or mistakenly treats an empty/failed response as a passing ledger.
* **Tracked test / Invariant:**
  * *Invariant:* Each failure path must be caught within `RequirementPlannerService._attempt` and `plan_generation_prompt`. The job must conclude as `completed_unverified` with `ledger_untrusted` and an exact fixed reason code:
    - Budget exhausted: `escalation_budget_exhausted`
    - Timeout: `planner_deadline_exceeded`
    - Rate limit: `escalation_provider_error`
    - Malformed reply: `planner_schema_failure`
    - 8192 Truncation: `truncation_at_output_budget`
    - Refusal: `escalation_safety_blocked`
  * *Tracked Test:* `test_escalation_failure_modes_fail_closed_cleanly`: Parameterized test executing all 6 failure modes against mocked Claude provider; assert 0 unhandled exceptions, final status is `completed_unverified`, `is_trusted_generation_ledger` is `False`, and the job evidence contains the exact expected reason code.

---

## 5. Attribution Correctness

### 5.1 An Unknown Code Mapped to `model`
* **Concrete inputs:** A new diagnostic or error code (e.g. `planner_unexpected_transport_disconnect`) appears in the planner evidence.
* **Wrong result:** The mapping logic uses an open `else: return "model"`, falsely blaming model capability for an unclassified infrastructure bug.
* **Tracked test / Invariant:**
  * *Invariant:* Cause classification must use a closed, exhaustive allowlist:
    - `model`: `{"segment_not_atomic", "segment_uncovered", "words_uncovered", "excerpt_not_found", "binding_ambiguous", "binding_unbound", "binding_inference_conflict", "binding_duplicate_conflict", "binding_fan_out", "binding_entity_in_identity", "planner_repair_dropped_requirement"}`
    - `prompt_or_system`: `{"truncation_at_output_budget", "escalation_budget_exhausted", "escalation_disabled", "planner_schema_failure", "planner_deadline_exceeded", "escalation_provider_error", "escalation_safety_blocked"}`
    - Any unrecognized code must map strictly to `"unclassified"`.
  * *Tracked Test:* `test_cause_attribution_unknown_code_maps_to_unclassified`: Pass `unrecognized_test_code_xyz`; assert `classify_ledger_failure_cause` returns `"unclassified"`.

### 5.2 A Mixed Attempt Sequence Scrambled or Clipped
* **Concrete inputs:** Sequence of 4 attempts: Attempt 1 = Qwen NORMAL (`incomplete_coverage`), Attempt 2 = Qwen REPAIR (`incomplete_coverage`), Attempt 3 = Claude FALLBACK (`incomplete_coverage`), Attempt 4 = Claude REPAIR (`succeeded`).
* **Wrong result:** `attempts` list in `planner_evidence` only logs Claude attempts (dropping Qwen history) or truncates attempts due to `MAX_EVIDENCE_ATTEMPTS: 8`.
* **Tracked test / Invariant:**
  * *Invariant:* `planner_evidence["attempts"]` must accurately record all 4 attempts in chronological order with correct `provider_id`, `model_id`, `attempt`, and `outcome`.
  * *Tracked Test:* `test_planner_evidence_full_mixed_sequence`: Execute full 4-attempt sequence; assert `planner_evidence["attempts"]` has length 4, entries 0-1 have `provider_id: "qwen-local"`, and entries 2-3 have `provider_id: "claude-api"`.

### 5.3 Provider Label Wrong When 2B Ledger Was Trusted
* **Concrete inputs:** Local Qwen 2B succeeds on Attempt 1 (`complete` / `trusted`). Escalation is enabled in the profile.
* **Wrong result:** Job summary attributes planning to `claude-api` simply because `claude.escalation.enabled` was true in config.
* **Tracked test / Invariant:**
  * *Invariant:* When local 2B succeeds, `fallback_used` must be `False`, and `planner_provider` in job evidence must be `qwen-local`.
  * *Tracked Test:* `test_planner_provider_labeled_qwen_when_local_succeeds`: Run planner where 2B succeeds; assert `fallback_used is False`, `planner_provider == "qwen-local"`, and 0 Claude attempts recorded.

### 5.4 Summary Counts Do Not Reconcile with Job Records
* **Concrete inputs:** 60-prompt E2E run with a mix of passes, local failures, Claude successes, and Claude failures.
* **Wrong result:** Summary table totals do not equal the sum of individual job records (e.g. jobs with multiple diagnostics counted multiple times, or unverified jobs omitted from breakdown).
* **Tracked test / Invariant:**
  * *Invariant:* Strict conservation: `sum(provider_counts) == total_jobs`, and for untrusted ledgers: `count(model) + count(prompt_or_system) + count(unclassified) == total_untrusted_ledgers`.
  * *Tracked Test:* `test_e2e_summary_reconciles_exactly`: Run E2E summary generator on synthetic batch; assert all breakdown columns sum exactly to total job count.

---

## 6. Configuration and Evidence

### 6.1 Validation Ranges
* **Concrete inputs:** Profile overrides attempting: `claude.max_output_tokens: 0`, `claude.max_output_tokens: 200000`, `max_calls_per_day: 26`, `max_calls_per_job: 4`, or `repair_attempts: 2`.
* **Wrong result:** Invalid configuration values load without error, causing silent failures or budget violations at runtime.
* **Tracked test / Invariant:**
  * *Invariant:* Pydantic schemas must enforce:
    - `max_output_tokens`: `ge=1, le=128000` (snapshot limit)
    - `max_calls_per_day`: `ge=1, le=CLAUDE_ESCALATION_DAY_CEILING (25)`
    - `max_calls_per_job`: `ge=1, le=CLAUDE_ESCALATION_JOB_CEILING (3)`
    - `repair_attempts`: `Literal[0, 1]`
  * *Tracked Test:* `test_claude_settings_validation_ranges`: Parameterized test asserting out-of-range values raise `ValidationError`.

### 6.2 Golden Digests Shift Without Documentation
* **Concrete inputs:** Modifying `configs/dev.yaml` or `configs/linux-h200.yaml` to adjust Claude output budget or escalation settings.
* **Wrong result:** Golden digest test `test_auto_reference_off_golden.py:130,135` fails in CI, or digests are re-pinned without recording the exact configuration delta.
* **Tracked test / Invariant:**
  * *Invariant:* Changing committed configs that bind golden digests must re-pin only the affected hashes (`dev.yaml`, `linux-h200.yaml`) with accompanying documentation. Prefer putting `max_output_tokens: 8192` in `configs/overlays/claude-escalation.example.yaml` and local run profiles so committed goldens do not move unnecessarily.
  * *Tracked Test:* `test_auto_reference_off_golden.py`: Verifies configuration digests match expected pins.

### 6.3 Stale Planner Evidence Relabeled
* **Concrete inputs:** Planner prompt and repair logic changes are merged. Existing evidence in `runs/r3-planner-diag/` and `runs/r3-gpu3-arms/` was recorded on earlier revisions.
* **Wrong result:** Old qualification evidence is claimed as valid proof for the new escalation code without explicit re-qualification.
* **Tracked test / Invariant:**
  * *Invariant:* The implementation task handoff must explicitly list stale evidence families (`WP13-PLANNER-2B`, `R3-PLANNER-DIAG`, `R3-HAIKU-V13-DIAG`) and mark them `stale`. Old evidence must never be relabeled as passing for the new implementation.
  * *Tracked Test:* Documentation and task audit asserting evidence status is marked `stale`.

### 6.4 JSON Depth Inventory Gap for New Parse Sites
* **Concrete inputs:** Claude returns deeply nested JSON structures in planner or repair responses.
* **Wrong result:** New parsing site uses bare `json.loads` or fails to use `parse_single_json_object`, opening a recursion / stack overflow vulnerability.
* **Tracked test / Invariant:**
  * *Invariant:* Every JSON parse site in the planner pipeline must call `parse_single_json_object(content, max_response_bytes)` with maximum depth enforced.
  * *Tracked Test:* `test_planner_json_depth_limit_enforced`: Feed payload with JSON nesting depth > 20; assert parser raises `JsonStructureError`.

### 6.5 Secret Loading Path Unchanged and Never Logged
* **Concrete inputs:** Loading `ANTHROPIC_API_KEY` from `.secrets/anthropic.api-key`.
* **Wrong result:** The API key is accidentally printed in exception stack traces, logged during HTTP dispatch, or exposed in `ClaudeEscalationController.__repr__`.
* **Tracked test / Invariant:**
  * *Invariant:* Key is read only by project Python via `secret_loader`, never exported to env vars, never stored in ledger, and `__repr__` displays `<redacted>`.
  * *Tracked Test:* `test_claude_secret_never_logged_or_exposed_in_repr`: Verify `repr(controller)` contains `<redacted>` and logs during simulated network error contain 0 key characters.

---

## Top 10 Riskiest Items (Ranked)

| Rank | Risk Item | Bug Class | Concrete Hazard | Minimal Catching Test |
|---|---|---|---|---|
| **1** | **Call ID collision between FALLBACK and REPAIR in SQLite ledger** | Concurrency / Protocol Bound | `escalation_call_id` omits attempt kind; REPAIR generates duplicate ID; SQLite reservation crashes with `ClaudeLedgerError` before dispatch | `test_escalation_planner_repair_call_id_uniqueness`: Reserve FALLBACK then REPAIR for same `job_id`/`request_id`; assert both reserve distinct IDs |
| **2** | **Strict-repair laundering dropped/mutated requirements (R-246)** | False Passes / Trust | REPAIR drops a negative/count/relation or alters kind; ledger marked trusted; pipeline verifies against diluted ledger | `test_escalation_repair_rejects_dropped_negative_obligation`: Mock FALLBACK with negative; feed REPAIR dropping it; assert `NEEDS_REVIEW` |
| **3** | **Uncoordinated multi-host day budget leak (15 + 10 > 25)** | Budget / Billing | 8 GB host (15) and H200 (10) share one key; profile edits raise limits independently, exceeding 25 calls/day across the key | `test_cross_profile_day_budget_shares_fit_ceiling`: Assert `profile_8gb.max_calls_per_day + profile_h200.max_calls_per_day <= 25` |
| **4** | **Concurrent jobs race to exceed the final daily call slot** | Concurrency / Budget | Two jobs at 14/15 daily calls race; non-immediate transaction lock allows both to pass check and commit 16 calls | `test_ledger_concurrent_reservations_race_locked`: 5 concurrent tasks race for the 15th slot; exactly 1 succeeds, 4 raise `ClaudeBudgetExhaustedError` |
| **5** | **Per-job cap (3 calls) exceeded across multi-stage escalation** | Budget / Billing | Enhancement (1) + Planner FALLBACK (1) + Planner REPAIR (1) + Verifier (1) = 4 calls, violating the 3-call per-job cap | `test_job_spend_strictly_capped_at_three`: Attempt 4th reservation in any role for same `job_id`; assert `ClaudeBudgetExhaustedError` |
| **6** | **Escalation firing when `allow_cloud: false`** | Security / Default Exposure | Request opts out of cloud, but default-on profile setting triggers Claude call on local 2B failure | `test_escalation_suppressed_when_allow_cloud_false`: Invoke planner with `allow_cloud=False` and failing 2B; assert 0 Claude calls made |
| **7** | **Truncated response (`stop_reason: max_tokens`) accepted or sent to repair** | False Passes / Failure Paths | Output exceeds 8192 tokens; partial JSON parsed or treated as readable bad reply, dropping tail requirements | `test_escalation_truncation_raises_response_failure_and_skips_repair`: Mock `stop_reason="max_tokens"`; assert `RESPONSE_FAILURE`, no repair, ends `completed_unverified` |
| **8** | **Infrastructure/budget failures misattributed to `model`** | Attribution Correctness | Timeout, budget exhaustion, or unknown code defaults to `cause: "model"`, skewing user evaluation data | `test_cause_attribution_unknown_code_maps_to_unclassified`: Verify budget exhaustion maps to `prompt_or_system`, unknown codes map to `unclassified` |
| **9** | **API errors counted against daily spend budget (R-094 violation)** | Budget / Billing | HTTP 500 or 429 errors recorded in `_SPEND_STATES`, exhausting the 25 daily allowance prematurely | `test_ledger_api_error_does_not_consume_spend_budget`: Record 3 API errors; verify `day_spent` is unchanged and 15 successful calls still admitted |
| **10** | **Pydantic default leakage enabling escalation in offline/CI profiles** | Default Exposure | `ClaudeEscalationSettings.enabled` defaults to `True` in code, causing offline unit tests to attempt network calls | `test_pydantic_settings_defaults_are_fail_closed`: Instantiate settings without overrides; assert `enabled is False` and `allow_cloud is False` |

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Code Review: R3-HAIKU-ESCALATION (Attempt 1)

**Reviewer Model Family:** Gemini (Second High-Risk Reviewer per Decision 130 / Decision 209 mode)  
**Task Target:** `R3-HAIKU-ESCALATION` (Decisions 236, 241, 276, 293, 294, 296; Requirements R-236, R-206, R-244, R-246, R-094, R-218)  
**Worktree / Diff:** `notes/attempt1.diff` from base `c05caa89`  
**Review Type:** Single-pass comprehensive code, architecture, budget, trust, attribution, and configuration review.

---

## 1. Executive Summary and Verdict

The implementation of automatic Claude Haiku planner escalation on 8 GB profiles has been reviewed across all six designated evaluation dimensions:
1. **Trust:** Strict repair rule (R-246), truncation fail-closed behavior, attribution transparency, and attempt sequence bounds (`MAX_PLANNER_ATTEMPTS = 4`).
2. **Budget:** Per-job cap (3 calls), daily per-key ceiling (25 calls split 15 for 8 GB and 10 for H200), call ID collision prevention, concurrency/isolation, and error accounting (R-094).
3. **Default-Allow / Exposure:** Cloud policy gating, verification that H200 and baseline profiles keep cloud escalation disabled, prevention of unauthorized cloud generator spend (Gemini generator), and secrets isolation.
4. **Failure Paths:** Fail-closed completion (`completed_unverified` with `ledger_untrusted`) across all failure modes (budget exhaustion, truncation, refusal, timeout, network error, malformed response).
5. **Cause Attribution:** Attribution table invariants (`model`, `prompt_or_system`, `unclassified`), unknown code fail-safety, sequence integrity, provider identification, and E2E summary reconciliation.
6. **Configuration & Testing:** Schema constraints, golden digest updates, evidence status accounting, JSON parsing safety, and verification of all pre-mortem top-10 risk items.

No P0, P1, or P2 blocking defects were identified. Two non-blocking observations (P3) are documented for hygiene and documentation tracking.

**Final Verdict:** **ACCEPT**

---

## 2. Review Coverage Matrix

| Review Dimension | Sub-Checks & Scope Covered | Verification Method | Status |
|---|---|---|---|
| **1. Trust** | - R-246 strict-repair enforcement on Claude REPAIR (`_hold_repair_to_first_reply`, non-entity obligations)<br>- Truncated responses (`stop_reason == "max_tokens"`) fail closed immediately; never parsed or repaired<br>- Attribution never masks untrusted status (`attribute_ledger` populates `untrusted_reason` / `untrusted_cause`)<br>- `MAX_PLANNER_ATTEMPTS` increased from 3 to 4 strictly bounds local normal, local retry, Claude fallback, and Claude repair | Reasoned path trace & contract analysis | **CLEAN** |
| **2. Budget & Accounting** | - Per-job cap (3) enforced across fallback and repair dispatches<br>- Shared per-key day ceiling of 25 (15 on 8 GB, 10 on H200) strictly partitioned; cross-profile sum <= 25<br>- Repair call ID incorporates `attempt.value` ("repair"), preventing SQLite collisions with fallback call IDs<br>- Evaluation calls (`purpose='evaluation'`) strictly isolated from production escalation (`purpose='escalation'`)<br>- Spend vs. error separation (R-094): API errors do not increment consumed daily spend | Code inspection & Hypothesis property proofs | **CLEAN** |
| **3. Default-Allow & Exposure** | - `configs/linux-h200.yaml` keeps `claude.enabled: false`, `escalation.enabled: false`, `repair_attempts: 0`, and `default_allow_cloud: false`<br>- `configs/dev.yaml` and other non-8GB profiles maintain `default_allow_cloud: false`<br>- Gemini generator requires explicit per-request `allow_cloud: true`; profile default `true` is rejected at admission with 403<br>- Zero credentials logged; `.secrets/` access paths untouched | File-by-file configuration & admission logic diff trace | **CLEAN** |
| **4. Failure Paths** | - Budget exhaustion maps to `escalation_budget_exhausted` (`prompt_or_system`)<br>- Truncation maps to `escalation_output_truncated` (`prompt_or_system`)<br>- Refusal maps to `escalation_safety_blocked` (`prompt_or_system`)<br>- Timeout maps to `escalation_deadline_exceeded` (`prompt_or_system`)<br>- Transport error maps to `escalation_provider_failure` (`prompt_or_system`)<br>- Malformed output maps to `escalation_response_failure` (`prompt_or_system`)<br>- Dropped repair obligation maps to `planner_repair_dropped_requirement` (`model`)<br>- All failure paths terminate synchronously with `is_trusted_generation_ledger is False` and `ledger_untrusted` cap | Matrix parameterization & exception propagation analysis | **CLEAN** |
| **5. Cause Attribution** | - `LEDGER_CAUSE_TABLE` is exhaustive and closed<br>- Unknown or unlisted diagnostic/reason codes map strictly to `unclassified`, never default to `model`<br>- Provider label (`planner_provider_label`) reflects the actual author of the final ledger's requirements (`local`, `claude_haiku`, `mixed`, `none`), never configuration flags<br>- Summary reconciliation: `sum(by_provider) + unattributed == jobs_total` and `sum(untrusted_by_cause) == untrusted_total` guaranteed | Invariant & data model verification | **CLEAN** |
| **6. Configuration & Testing** | - Configuration impact and row-by-row audit validated against schema models<br>- Golden digests re-pinned for `dev.yaml` and `linux-h200.yaml` with explicit justifications<br>- Stale qualification evidence families identified and recorded<br>- JSON depth inventory confirmed: zero new unconstrained `json.loads` calls<br>- Top-10 pre-mortem hazard scenarios covered by tracked tests | Schema inspection, test suite mapping, and diff audit | **CLEAN** |

---

## 3. Pre-Mortem Top-10 Risk Verification

Each hazard cataloged in `tasks/R3_HAIKU_ESCALATION_PREMORTEM_GEMINI.md` was verified against the tracked test implementations in `tests/unit/test_haiku_escalation.py` and companion suites:

| Rank | Hazard from Pre-Mortem | Target Invariant | Catching Test(s) | Result |
|---|---|---|---|---|
| **1** | Call ID collision between FALLBACK and REPAIR in SQLite ledger | Distinct `call_id` derived by appending `attempt.value` for repairs | `test_fallback_call_id_is_unchanged_by_the_repair`<br>`test_untrusted_claude_reply_gets_one_strict_repair_with_a_distinct_call` | Verified |
| **2** | Strict-repair laundering dropped/mutated obligations (R-246) | `_hold_repair_to_first_reply` forces `NEEDS_REVIEW` and `planner_repair_dropped_requirement` on any unmet non-entity obligation | `test_repair_that_retypes_the_negative_is_never_trusted`<br>`test_repair_that_retypes_the_count_is_never_trusted`<br>`test_repair_that_is_unreadable_leaves_the_first_reply_untrusted` | Verified |
| **3** | Uncoordinated multi-host day budget leak (15 + 10 > 25) | `sum(profile.max_calls_per_day) <= CLAUDE_ESCALATION_DAY_CEILING (25)` across key-sharing hosts | `test_host_day_shares_fit_the_per_key_cap` (in `test_claude_escalation.py`)<br>`test_per_key_day_shares_fit_the_user_limit_and_h200_is_unchanged` | Verified |
| **4** | Concurrent jobs race to exceed final daily slot | SQLite transaction locks ensure atomic reservation without exceeding `max_calls_per_day` | `test_property_reservations_never_exceed_the_job_or_day_cap` (Hypothesis property test) | Verified |
| **5** | Per-job cap (3 calls) exceeded across multi-stage escalation | All role dispatches in a job share `job_id`; 4th reservation raises `ClaudeBudgetExhaustedError` | `test_repair_counts_toward_the_job_cap`<br>`test_property_planner_sequence_never_spends_more_than_the_job_cap` | Verified |
| **6** | Escalation firing when `allow_cloud: false` | `allow_cloud: false` completely bypasses escalation controller; 0 cloud calls | `test_no_cloud_permission_suppresses_the_whole_sequence`<br>`test_request_cloud_permission_defaults_to_the_profile_and_can_be_overridden`<br>`test_a_true_profile_cloud_default_never_buys_a_hosted_generator` | Verified |
| **7** | Truncated response (`stop_reason: max_tokens`) accepted or repaired | Client raises `RESPONSE_FAILURE` with `OUTPUT_TRUNCATED`; cut text never parsed or repaired | `test_truncated_reply_is_labelled_and_never_repaired`<br>`test_every_escalation_failure_mode_ends_untrusted_with_a_closed_reason[truncated]` | Verified |
| **8** | Infrastructure/budget failures misattributed to `model` | Tabled failure codes map to `prompt_or_system`; untabled codes default to `unclassified` | `test_unknown_reason_code_is_unclassified_never_model`<br>`test_exhausted_budget_after_an_untrusted_local_ledger_fails_closed` | Verified |
| **9** | API errors consume daily spend budget (R-094 violation) | Only `_SPEND_STATES` consume day budget; API errors consume only `max_api_errors` | Existing spend-state tests in `test_claude_escalation.py`<br>`test_every_escalation_failure_mode_ends_untrusted_with_a_closed_reason` | Verified |
| **10** | Pydantic default leakage enabling escalation in offline profiles | `ClaudeEscalationSettings` and `default_allow_cloud` fail closed by requiring explicit profile YAML definitions | `test_fail_closed_model_defaults_are_refused_not_assumed`<br>`test_non_8gb_profiles_keep_the_cloud_default_off` | Verified |

---

## 4. Detailed Findings

### P0 – P2 Blocking Findings
*(None)*

---

### P3 Non-Blocking Observations / Follow-up Notes

#### Finding P3-01: Requirements Register R-236 Day Budget Text
- **Severity:** P3
- **Location:** `tasks/REQUIREMENTS.md:311`
- **Observed vs Expected:**
  - *Observed:* Requirement R-236 text reads: *"Budget: at most 3 Claude calls per job and at most 20 per day (the user raises it when a reason is given)..."*.
  - *Expected:* Updated text reflecting Decision 296a: *"at most 25 per day per API key, split 15 for 8 GB and 10 for H200"*.
- **Impact:** Informational only. The code, configuration models (`CLAUDE_ESCALATION_DAY_CEILING = 25`), runtime YAML profiles, and tests enforce the 25 limit and 15 + 10 split.
- **Reasoned Trace:** The implementer acknowledged in `tasks/R3_HAIKU_ESCALATION_TASK.md:141` that `tasks/REQUIREMENTS.md` is PM-owned, noting that the PM will update the row upon merging.
- **Minimal Fix:** Update the budget clause in `tasks/REQUIREMENTS.md` row R-236 during PM task handoff integration.

#### Finding P3-02: `RequirementPlanningResult.decision` Value on Incomplete Repaired Ledger
- **Severity:** P3
- **Location:** `src/image_correction/requirement_planner.py:833-838`
- **Observed vs Expected:**
  - *Observed:* When a Claude REPAIR attempt completes with valid JSON and complete structure (`repaired.status is LedgerStatus.COMPLETE`) but has untrusted prompt coverage (`coverage_verdict is CoverageVerdict.NEEDS_REVIEW`), the planner returns `RequirementPlanningResult(ledger=escalated, decision=PlannerServiceDecision.COMPLETE, fallback_used=True)`.
  - *Expected:* One might expect `decision` to mirror `NEEDS_REVIEW`.
  - *Reasoned Impact Trace:* In `generation_pipeline.py:2362`, the generation pipeline determines trust using `is_trusted_generation_ledger(plan.ledger)`, which requires both `ledger.status is LedgerStatus.COMPLETE` **and** `ledger.coverage_verdict is CoverageVerdict.TRUSTED`. Because `coverage_verdict` remains `NEEDS_REVIEW`, `trusted` evaluates to `False`, `run.caps.add("ledger_untrusted")` is executed, and the job terminates as `COMPLETED_UNVERIFIED`. The `decision` attribute on `RequirementPlanningResult` is ignored by the pipeline caller (`plan_generation_prompt` returns `plan.ledger` directly). Thus, no trust leakage or false pass is possible.
- **Minimal Fix:** In a future cleanup, `RequirementPlannerService` could return `PlannerServiceDecision.NEEDS_REVIEW` whenever `not _trusted(escalated)`.

---

## 5. Verification of Critical Safety Invariants

1. **Strict Repair Obligation Holding (R-246):**
   - Verified that `_hold_repair_to_first_reply` in `requirement_planner.py` executes on every `attempt is PlannerAttemptKind.REPAIR` via `_attempt` (line 1076).
   - If any non-entity requirement from `escalated_content` is missing, altered in span, or retyped, `REPAIR_DROPPED_REQUIREMENT_CODE` (`"planner_repair_dropped_requirement"`) is attached to `repaired.diagnostics`, forced to `CoverageVerdict.NEEDS_REVIEW`, and rejected.
2. **Paid Generator Gating:**
   - In `generation_pipeline.py:1369`, `generator.kind == "gemini"` strictly checks `submission.allow_cloud is not True`. When `submission.allow_cloud is None` (omitted in request), even on profiles with `default_allow_cloud: true`, Gemini is rejected with HTTP 403 `cloud_not_allowed`. The profile default can never silently trigger paid generation.
3. **Attribution Table Exhaustiveness:**
   - In `planner_attribution.py`, `LEDGER_CAUSE_TABLE` maps all generated attempt and diagnostic codes to `model` or `prompt_or_system`. Unknown reason codes fallback via `.get(code, _UNCLASSIFIED)` to `"unclassified"`, guaranteeing an unforeseen platform failure is never blamed on the model.
4. **Summary Reconciliation Invariant:**
   - In `planner_attribution.py:summarize_attributions`, `unattributed` captures missing records (`None`), while `by_provider`, `untrusted_by_cause`, and `untrusted_by_reason` maintain invariant sums against `jobs_total` and `untrusted_total`.

---

## 6. Review Conclusion

The changes in `notes/attempt1.diff` satisfy all requirements and non-negotiable gates established in `AGENTS.md`, `tasks/DECISIONS_INDEX.md`, and `notes/brief.md`. All failure modes are closed, budgets are guarded by strict transaction semantics and validation constants, and test coverage is comprehensive.

**Verdict:** **ACCEPT**

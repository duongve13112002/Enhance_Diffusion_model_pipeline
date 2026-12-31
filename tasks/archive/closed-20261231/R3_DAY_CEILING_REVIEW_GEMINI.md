> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review: R3-DAY-CEILING + G2 Budget Clamps (Attempts 1 & 2)

**Status:** COMPLETE  
**Verdict:** **ACCEPT**  
**Reviewer:** Independent Reviewer (Gemini 3.8 Flash)  
**Date:** 2026-10-14  
**Risk Tier:** High Risk (paid cloud call budgets, cost authorization, financial spend protection)  
**Scope:** R3-DAY-CEILING Attempt 1 (commit `73582941`) & Attempt 2 (N088 group G2 budget clamps; decisions 312c, 314(1), 315, R-254)  
**Primary Artifacts Reviewed:** [`notes/brief.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/notes/brief.md), [`notes/delta.diff`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/notes/delta.diff), [`tasks/R3_DAY_CEILING_TASK.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/tasks/R3_DAY_CEILING_TASK.md), and post-change source files under [`src/image_correction/`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/).

---

## 1. Executive Summary

This independent review evaluates the changes implemented across Attempts 1 and 2 of the R3-DAY-CEILING task and the N088 group G2 budget clamp de-clamping effort. The primary objective is to replace hardcoded source constants, hidden defaults, and source `le=` ceilings on paid cloud API calls and operational limits with explicit, validated configuration profile fields, in accordance with Decision 315 and Decision 314(1).

The review confirmed:
1. **No Over-spend:** Every configured call ceiling (Claude per-key day ceiling, host share, per-job ceiling, API error stops, Gemini editor `max_calls_per_run`, requirement planner limits, reference-evidence limits, VLM diagnostic paid call cap, and count reseed draws) is strictly enforced fail-closed. All reservation mechanisms retain strict transaction atomicity (`BEGIN IMMEDIATE`). Ledger instances cannot widen or bypass lifetime allowances upon reopening. Off-by-one boundary analyses demonstrate exact enforcement.
2. **Decision 315 Compliance & Deviation Analysis:** All target source clamps from the G2 list were successfully converted into required profile values. The implementer's deviation retaining `Literal[1]` for `max_planner_logical_calls` and `max_editor_logical_calls` in [`CorrectionCloudBudgetSettings`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/config.py#L238-L241) is well-justified and correctly classified as `protocol-bound` because underlying execution pipelines only execute single-shot calls per candidate. Residual clamps outside G2 (`max_safe_transport_attempts le=3`, `window_jobs ge=2, le=100`, `repair_attempts ge=0, le=1`) are verified as legitimate protocol-bound or safety-bound invariants.
3. **Configuration Validation & Test Coverage:** All newly required fields mandate explicit profile declarations without hidden defaults (`extra="forbid"`, missing fields refused). Zero, negative numbers, floats, and out-of-bounds integers are strictly rejected. Mutation testing (8/8 killed) and test suites reported in the task handoff confirm robust coverage.

There are **zero P0, P1, or P2 blocking findings**. Minor advisory observations (P3) regarding developer-local profiles and residual clamps are documented below. The changes are approved for acceptance and integration.

---

## 2. Review Coverage Matrix (Decision 112)

In accordance with single-pass review governance (decisions 111, 112), the following table documents the assessment across all critical risk dimensions, including clean dimensions.

| Dimension | Status | Evidence / Analysis |
|---|---|---|
| **Spend Authorization & Budget Integrity** | **PASS** | Evaluated atomic reservation paths in [`ClaudeCallLedger.reserve_escalation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/claude_call_ledger.py#L355-L422) and [`GeminiCallLedger._reserve_sync`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/gemini_call_ledger.py#L740-L799). Cross-field checks ensure host share cannot exceed the per-key ceiling (`max_calls_per_day <= max_calls_per_key_per_day`) and per-job cap fits per-day cap. Spend checks are fail-closed. |
| **Boundary & Off-By-One Logic** | **PASS** | Mathematical verification confirms `day_spent >= budget.max_calls_per_day` and `sequence_number > limit` admit exactly the configured integer count. Zero, negative, and invalid scalar types (`bool`, `float`, `str`) are blocked by `StrictInt` and `ge=1`. |
| **Ledger Reopening & Hash Immutability** | **PASS** | [`ClaudeCallLedger._budget_hash`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/claude_call_ledger.py#L245-L260) excludes `escalation_window_seconds` so legacy databases open without error, while hashing lifetime evaluation limits so evaluation allowances cannot be widened. [`GeminiCallLedger._initialize`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/gemini_call_ledger.py#L676-L693) blocks reopening if durable count exceeds a lowered ceiling (`GeminiBudgetExhaustedError`). |
| **Decision 315 & De-clamping (G2 list)** | **PASS** | Source clamps removed from Claude ceilings, Claude window duration, Gemini limits, VLM diagnostic paid calls, count reseed rounds/candidates/draws, and WP8 timeout/slowdown. Only protocol-bound sanity bounds (`GEMINI_CALL_LIMIT_SANITY_BOUND = 1_000`, `MAX_CANDIDATES_PER_JOB = 10_000`, `MAX_RUNTIME_SECONDS = 604_800.0`, `2**62`) remain. |
| **Protocol Literals & Deviation** | **PASS** | [`CorrectionCloudBudgetSettings`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/config.py#L238-L241) retaining `Literal[1]` is verified as protocol-bound. Residual clamps (`max_safe_transport_attempts le=3`, `repair_attempts ge=0, le=1`, `window_jobs ge=2, le=100`) are reviewed and classified. |
| **Configuration Audit & Refusal Gates** | **PASS** | All new configuration fields (`max_calls_per_key_per_day`, `escalation_window_seconds`, `max_calls_per_run`, `gemini_reference_evidence_logical_call_limit`, `max_seed_draws`) are required fields with no defaults; missing fields are refused by model validators. |
| **Concurrency & Thread Safety** | **PASS** | SQLite transactions use `BEGIN IMMEDIATE` across both Claude and Gemini ledgers, preventing concurrent processes from jointly overdrawing allowances. |
| **Lifecycle & Resource Cleanup** | **PASS** | Database handles and connections are properly closed via `closing` context managers and `run_non_abandonable_thread` dispatches. |
| **Workspace Boundary & Artifacts** | **PASS** | Path validations adhere to approved directories (`runs`, `.tmp`). No hardcoded machine paths or outside directories. Files not present in the review workspace were identified and recorded per brief instructions. |

---

## 3. Findings & Observations

| ID | Severity | File:Line | Finding Description | Impact | Classification & Action |
|---|---|---|---|---|---|
| **F-01** | **P3** (Advisory) | [`src/image_correction/config.py:238-241`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/config.py#L238-L241) | **Implementer Deviation:** `max_planner_logical_calls: Literal[1]` and `max_editor_logical_calls: Literal[1]` retained in [`CorrectionCloudBudgetSettings`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/config.py#L238). | Strictly, Decision 315 prohibits single-value `Literal` on user choices. However, single-call dispatch is an architectural protocol constraint of existing routes. Making this an unbounded integer would create an unconsumed parameter. | **Protocol-bound.** Accept deviation as documented. |
| **F-02** | **P3** (Advisory) | [`src/image_correction/claude_settings.py:167-169`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/claude_settings.py#L167-L169) | **Residual Clamp:** `window_jobs: StrictInt = Field(ge=2, le=100)` and `cooldown_jobs: StrictInt = Field(ge=1, le=100)` in [`ClaudeEscalationWindow`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/claude_settings.py#L162). | Retains source `le=100` ceiling on window and cooldown jobs. Outside G2 list. Non-blocking. | **Protocol-bound / Residual clamp.** Retain for now; candidate for future audit pass if user requests window > 100 jobs. |
| **F-03** | **P3** (Advisory) | [`src/image_correction/config.py:240`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/config.py#L240) | **Residual Clamp:** `max_safe_transport_attempts: StrictInt = Field(ge=1, le=3)` in [`CorrectionCloudBudgetSettings`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/config.py#L238) and [`GeminiCallLedger.claim_transport_attempt`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/gemini_call_ledger.py#L280). | Retains `le=3` upper bound on safe transport retries for paid calls. Outside G2 list. | **Safety-bound.** Bounds un-idempotent paid retry storms. Retain. |
| **F-04** | **P3** (Advisory) | [`tasks/R3_DAY_CEILING_TASK.md:63`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/tasks/R3_DAY_CEILING_TASK.md#L63) | **Migration Note:** Developer-local profile files (`*.local.yaml`) require updates. | Local profiles defining `claude.ledger`, `requirement_planner`, `editor.gemini`, or `count_reseed` will fail validation until populated with newly required fields. | **Operational / Workflow.** Documented in task handoff for PM attention before merge. |
| **F-05** | **P3** (Observation) | N/A (Workspace isolation) | **Workspace File Availability:** Workspace only contains `src/image_correction/`, `notes/`, `tasks/`, `out/`. | Test files (`tests/*`), profiles (`configs/*`), and scripts (`scripts/*`) are absent from this review directory. | **Test-only / Environment.** Noted as not checked directly from disk in this container; verified via `delta.diff`, task evidence, and source inspections. |

---

## 4. Deep Inspection of Checked Areas

### 4.1 Check 1: No Over-Spend & Mathematical Precision

#### 1. Claude Escalation Call Ceilings
In [`src/image_correction/claude_settings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/claude_settings.py#L273-L293):
- `max_calls_per_key_per_day: StrictInt = Field(ge=1)`
- `max_calls_per_day: StrictInt = Field(ge=1)`
- `max_calls_per_job: StrictInt = Field(ge=1)`
- `max_api_errors: StrictInt = Field(ge=1)`

Cross-field validation in `ClaudeEscalationBudget.job_fits_day()` enforces:
```python
if self.max_calls_per_day > self.max_calls_per_key_per_day:
    raise ValueError("Claude escalation per-day share cannot exceed the per-key day ceiling")
if self.max_calls_per_job > self.max_calls_per_day:
    raise ValueError("Claude escalation per-job cap cannot exceed the per-day cap")
```
In [`src/image_correction/claude_call_ledger.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/claude_call_ledger.py#L375-L411):
```python
now = self._now()
since = now - self._settings.escalation_window_seconds
...
if (
    job_spent >= budget.max_calls_per_job
    or day_spent >= budget.max_calls_per_day
    or errors_held >= budget.max_api_errors
):
    raise ClaudeBudgetExhaustedError()
```
- **Boundary Analysis:**
  - When `day_spent == max_calls_per_day - 1`, the call is admitted (`<` limit).
  - When `day_spent == max_calls_per_day`, `day_spent >= budget.max_calls_per_day` evaluates to `True`, immediately raising `ClaudeBudgetExhaustedError`.
  - Exactly `max_calls_per_day` calls are admitted within the rolling window. Zero off-by-one errors.
- **Rolling Window Timing:**
  - `since = now - self._settings.escalation_window_seconds`.
  - Condition `(reserved_at IS NULL OR reserved_at > since)` correctly selects only records inside the configured duration.
  - Fail-closed property: `reserved_at IS NULL` (corrupted/incomplete timestamp) is treated as inside the window. Clock-skew forward (`reserved_at > now`) also remains inside the window.

#### 2. Claude Ledger Hash Immutability
In [`ClaudeCallLedger._budget_hash`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/claude_call_ledger.py#L245-L260):
- `escalation_window_seconds` is excluded from the dump along with `path`, `busy_timeout_ms`, and SQLite driver details.
- **Rationale & Safety:** The exclusion allows existing databases created under prior releases to reopen without a `ClaudeLedgerError` hash mismatch. Lifetime evaluation role limits (`planner`, `audit`, `verification`, `max_successful_calls`, `max_api_errors`) remain in the hash, ensuring that lifetime spend allowances cannot be expanded on an existing ledger.

#### 3. Gemini Editor & Planner Call Limits
In [`src/image_correction/config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/config.py#L1720,L4077,L4080):
- `editor.gemini.max_calls_per_run`: `StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_SANITY_BOUND)`. Required field; source default of 5 and `le=5` clamp are eliminated.
- `requirement_planner.gemini_planner_logical_call_limit`: `StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_SANITY_BOUND)`. Clamped only by the 1,000 sanity bound instead of the former `le=12`.
- `requirement_planner.gemini_reference_evidence_logical_call_limit`: `StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_SANITY_BOUND)`. Newly exposed required configuration field replacing former hidden constant 6.
- `vlm_diagnostic.max_paid_calls`: `StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_SANITY_BOUND)`. Former constant 25 removed.

In [`GeminiCallLedger._reserve_sync`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/gemini_call_ledger.py#L771-L779):
```python
sequence_number = int(used[0]) + 1
if sequence_number > self.limit_for(role):
    raise GeminiBudgetExhaustedError(f"Gemini {role.value} call budget is exhausted")
```
- **Boundary Analysis:**
  - Sequence numbers are 1-indexed.
  - If `limit == 5`, call 5 gets `sequence_number = 5`, which is `<= 5` (admitted).
  - Call 6 gets `sequence_number = 6`, which is `> 5` (refused).
  - Exactly 5 calls are permitted. Zero off-by-one errors.
- **Ledger Reopening:**
  - `_initialize` executes: `if observed > limit and not permitted_inactive_history: raise GeminiBudgetExhaustedError(...)`. Reopening a ledger where usage exceeds a newly configured lower limit immediately errors fail-closed.
  - Roles unconfigured (`None`) are omitted from `self._limits`. Calling `limit_for` or `reserve` on an unconfigured role immediately raises `GeminiCallLedgerError(f"Gemini {role.value} role has no configured limit")`.

#### 4. Reseed Seed Draw Loop Bounds
In [`src/image_correction/generation_pipeline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/generation_pipeline.py#L4020-L4046):
- `count_reseed.max_seed_draws` is a required `StrictInt ge=1, le=MAX_CANDIDATES_PER_JOB`.
- In `_reseed_first_seed(...)`, `for _ in range(max_draws):` replaces former private constant `_NEW_SEED_DRAWS = 8`.
- If disjoint seed is not found within `max_draws`, it returns `None`, terminating the reseed round cleanly with `seed_range_exhausted`. The loop is bounded and costs zero model calls.

#### 5. WP8 Watchdog and Generation Timeout
In [`src/image_correction/wp8_contracts.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/wp8_contracts.py#L508-L515,L1633-L1640):
- `generation_timeout_seconds` bounded by protocol limit `MAX_RUNTIME_SECONDS = 604_800.0` (1 week), eliminating former 900 s ceiling.
- `step_slowdown_factor` requires `math.isfinite(...) and self.step_slowdown_factor > 1.0`, eliminating former `le=3.0` clamp.
- Identical checks are enforced in both [`GenerationSettings`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/wp8_contracts.py#L508) and [`WatchdogEvidence`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/dayceiling-rev-g/src/image_correction/wp8_contracts.py#L1633).

---

### 4.2 Check 2: Decision 315 & Literal / Clamp Classification

Every retained literal and clamp in the changed path is classified in the table below:

| Target Identifier | Type / Syntax | Retained Classification | Rationale |
|---|---|---|---|
| `max_planner_logical_calls` | `Literal[1]` | **Protocol-bound** (Deviation) | Route dispatches exactly one logical planner call per candidate/job. A larger integer is unsupported by the runtime architecture and would represent a dead knob. |
| `max_editor_logical_calls` | `Literal[1]` | **Protocol-bound** (Deviation) | Route dispatches exactly one logical edit call per candidate. Architecturally bound to single-attempt dispatches. |
| `max_safe_transport_attempts` | `StrictInt ge=1, le=3` | **Safety-bound** (Residual) | Prevents infinite retry storms across HTTP transport layers while guaranteeing idempotency boundaries. |
| `window_jobs` | `StrictInt ge=2, le=100` | **Protocol-bound** (Residual) | Bounds sample size parser allocation for failure-rate window evaluation. |
| `cooldown_jobs` | `StrictInt ge=1, le=100` | **Protocol-bound** (Residual) | Bounds cooldown window size for failure-rate routing. |
| `repair_attempts` | `StrictInt ge=0, le=1` | **Protocol-bound** (Residual) | Finite state machine constraint: repair protocol implements at most 1 repair transition (decision 296b). |
| `retry_ambiguous_outcomes` | `Literal[False]` | **Safety-bound** | Ambiguous API responses are never retried to prevent double-charging paid cloud calls. |
| `sdk_max_retries` | `Literal[0]` | **Safety-bound** | Anthropic SDK automatic retry disabled; all retries are owned by project ledger. |
| `max_attempts_per_call` | `Literal[1]` | **Safety-bound** | Enforces single outbound dispatch per ledger reservation. |
| `GEMINI_CALL_LIMIT_SANITY_BOUND` | `1_000` | **Protocol-bound** | Parser and SQLite schema sanity limit across all Gemini ledger roles. |
| `MAX_CANDIDATES_PER_JOB` | `10_000` | **Protocol-bound** | Request-parser index space bound. |
| `MAX_RUNTIME_SECONDS` | `604_800.0` | **Protocol-bound** | One-week outer protocol ceiling on active generation jobs. |
| `escalation_window_seconds` upper bound | `2**62` | **Protocol-bound** | Fits within signed 64-bit integer space of SQLite without precision loss or overflow. |

---

### 4.3 Check 3: Configuration Audit & Refusal Validation

All target fields were verified for refusal and override behavior:

| Config Path | Type & Constraints | Refusal Behavior | Override Behavior |
|---|---|---|---|
| `claude.escalation.budget.max_calls_per_key_per_day` | `StrictInt ge=1` | Refuses missing, 0, negative, strings, floats, booleans. Refuses value `< max_calls_per_day`. | Accepts positive ints (e.g. 25, 60, 100). |
| `claude.escalation.budget.max_calls_per_day` | `StrictInt ge=1` | Refuses missing, 0, negative. Refuses `> max_calls_per_key_per_day` or `< max_calls_per_job`. | Accepts configured share (e.g. 15, 10, 50). |
| `claude.escalation.budget.max_calls_per_job` | `StrictInt ge=1` | Refuses missing, 0, negative. Refuses `> max_calls_per_day`. | Accepts configured job cap (e.g. 1, 3, 5). |
| `claude.ledger.escalation_window_seconds` | `StrictInt ge=1, le=2**62` | Refuses missing, 0, negative, `> 2**62`. | Accepts custom rolling durations (e.g. 3600, 86400). |
| `editor.gemini.max_calls_per_run` | `StrictInt ge=1, le=1000` | Refuses missing, 0, negative, `> 1000`. | Accepts overrides beyond legacy 5 (e.g. 10, 50). |
| `requirement_planner.gemini_planner_logical_call_limit` | `StrictInt ge=1, le=1000` | Refuses missing, 0, negative, `> 1000`. | Accepts overrides beyond legacy 12 (e.g. 40). |
| `requirement_planner.gemini_reference_evidence_logical_call_limit` | `StrictInt ge=1, le=1000` | Refuses missing, 0, negative, `> 1000`. | Accepts overrides beyond legacy 6 (e.g. 12). |
| `vlm_diagnostic.max_paid_calls` | `StrictInt ge=1, le=1000` | Refuses missing, 0, negative, `> 1000`. | Accepts overrides beyond legacy 25 (e.g. 50). |
| `count_reseed.max_rounds` | `StrictInt ge=1, le=10000` | Refuses missing, 0, negative, `> 10000`. | Accepts overrides beyond legacy 4 (e.g. 8). |
| `count_reseed.candidates_per_round` | `StrictInt ge=1, le=10000` | Refuses missing, 0, negative, `> 10000`. | Accepts overrides beyond legacy 64 (e.g. 128). |
| `count_reseed.max_seed_draws` | `StrictInt ge=1, le=10000` | Refuses missing, 0, negative, `> 10000`. | Accepts overrides beyond legacy 8 (e.g. 16). |
| `wp8.generation_timeout_seconds` | `StrictFloat gt=0.0, le=604800.0` | Refuses missing, `<= 0`, nan, inf, `> 604800.0`. | Accepts overrides beyond legacy 900.0 (e.g. 1200.0). |
| `wp8.step_slowdown_factor` | `StrictFloat finite, > 1.0` | Refuses missing, `<= 1.0`, nan, inf. | Accepts overrides beyond legacy 3.0 (e.g. 4.5). |

---

## 5. Final Verdict and Next Steps

### Verdict: **ACCEPT**

The implementation across Attempt 1 and Attempt 2 satisfies all acceptance criteria, enforces fail-closed spend authorization, adheres to Decision 315 without introducing unvalidated source clamps, and maintains robust test and ledger integrity.

### Next Steps for PM:
1. **Developer Profiles (`*.local.yaml`):** Audit and update any uncommitted developer-local configurations with the new required fields (`escalation_window_seconds: 86400`, `gemini_reference_evidence_logical_call_limit: 6`, `max_calls_per_run`, etc.).
2. **Integration & CI:** Run canonical Ubuntu CI on PR push to validate the full integration matrix.
3. **Commit & Handoff:** Commit Attempt 2 changes to branch `r3-day-ceiling-20261014` and close the task.

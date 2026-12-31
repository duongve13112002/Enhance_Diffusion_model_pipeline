> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Code Review: R3-HAIKU-USD-BUDGET Attempt 1

- **Reviewer:** Independent Reviewer (Gemini family)
- **Role:** Second reviewer, high-risk USD spend guard
- **Date:** 2026-10-13
- **Reviewed Commit / Diff:** `notes/attempt1.diff` (incorporating `requirements.txt` with `tzdata==2026.5`)
- **Scope:** Monthly USD spend guard with daily pacing on cloud Claude Haiku escalation calls (decisions 296a, 297c; requirements R-094, R-236, R-246).

---

## 1. Finding Table

| ID | Severity | File:Line | Summary | Blocking |
|---|---|---|---|---|
| F-01 | P3 | `src/image_correction/claude_call_ledger.py:596` | `_settled_usage` catches `ValueError` but not `TypeError` on `json.loads` if `receipt_json` is `None` | No |
| F-02 | P3 | `scripts/claude_usd_status.py:35` | `load_runtime_settings` called outside `try` block in CLI status entrypoint | No |

---

## 2. Detailed Findings

### Finding F-01
- **Severity:** P3 (non-blocking, defense-in-depth)
- **File:Line:** `src/image_correction/claude_call_ledger.py:596`
- **Exact input or path:** `_settled_usage(receipt_json)` invoked when `receipt_json` is `None` or non-string in a corrupt or externally-modified ledger row with `state == "succeeded"`.
- **Observed vs Expected:**
  - *Observed:* `json.loads(None)` raises `TypeError: the JSON object must be str, bytes or bytearray, not NoneType`, which bypasses `except ValueError:` and propagates.
  - *Expected:* Return `None` cleanly so that `_usd_spends` falls back to charging `worst_case_cost`.
- **Impact:** Minimal. In normal operation, `settle()` guarantees that any row transitioning to `succeeded` has `receipt_json` serialized as a valid JSON string (`raw = json.dumps(...)`). If the database was externally modified or corrupted with `state == 'succeeded'` and `receipt_json IS NULL`, a query would raise `TypeError` instead of gracefully treating it as usage-less.
- **Minimal fix:**
  ```python
  def _settled_usage(receipt_json: str | None) -> tuple[int, int, int, int] | None:
      if not isinstance(receipt_json, str):
          return None
      try:
          record = json.loads(receipt_json)
      except (ValueError, TypeError):
          return None
  ```
- **Reasoned:** Code inspection of `claude_call_ledger.py:587-598`. In Python standard library `json.loads`, passing `None` raises `TypeError`. Because `json.JSONDecodeError` inherits from `ValueError` but not `TypeError`, unhandled `TypeError` propagates if a non-string reaches `json.loads`.

---

### Finding F-02
- **Severity:** P3 (non-blocking CLI hygiene)
- **File:Line:** `scripts/claude_usd_status.py:35`
- **Exact input or path:** `python scripts/claude_usd_status.py --project-root . --config <invalid_or_missing_path>`
- **Observed vs Expected:**
  - *Observed:* `load_runtime_settings` is called at line 35 prior to the `try ... except Exception as error:` block at lines 36-40. If the configuration path does not exist or fails validation, an uncaught Python traceback is emitted to stderr.
  - *Expected:* Emit a structured JSON error string `{"status": "unreadable", "error_type": "..."}` and return exit code 1, consistent with runtime exceptions in `usd_report`.
- **Impact:** CLI readability and automated runner integration; no money safety or runtime pipeline impact.
- **Minimal fix:**
  ```python
  def main() -> int:
      parser = argparse.ArgumentParser(description=__doc__)
      parser.add_argument("--project-root", type=Path, required=True)
      parser.add_argument("--config", required=True)
      args = parser.parse_args()
      try:
          resolved = load_runtime_settings(args.config, args.project_root)
          report = usd_report(resolved)
      except Exception as error:
          print(json.dumps({"status": "unreadable", "error_type": type(error).__name__}))
          return 1
      print(json.dumps(report, sort_keys=True))
      return 0
  ```
- **Reasoned:** Code inspection of `scripts/claude_usd_status.py:29-42`.

---

## 3. Coverage Table (Clean Dimensions)

| Dimension | Scope & Invariants Verified | Status | Evidence & Reasoning |
|---|---|---|---|
| **1. Money Safety: Worst-case bounding** | Input-token bound (`text_upper` + `image_upper`), `max_output_tokens`, thinking tokens, cache-write pricing. | **CLEAN** | UTF-8 bytes strictly upper-bound BPE tokens (every BPE token is $\ge 1$ byte). Images use documented $\lceil w/28 \rceil \times \lceil h/28 \rceil$ tile patch bounds (`claude_client.py:642-645`). Output tokens are capped at `max_output_tokens` (8192); Anthropic includes `thinking_tokens` in `usage.output_tokens`. `worst_case_cost` evaluates dearest input rate $\max(\text{input}, \text{write}_{5\text{m}}, \text{write}_{1\text{h}})$ plus `max_output_tokens` at output rate. |
| **1. Money Safety: Exact Arithmetic** | Fractional accounting, float rounding, US multiplier. | **CLEAN** | All rates, costs, and allowances use `fractions.Fraction` (`_fraction` uses `Fraction(repr(float(val)))`, preventing binary float inaccuracies). `us_inference_multiplier` (1.1x) is validated $\ge 1$ and uniformly applied across standard and long prompt tiers. Zero floating-point drift in accounting logic. |
| **1. Money Safety: Concurrency & Atomicity** | Concurrent reservation races, `BEGIN IMMEDIATE`, double-spend prevention. | **CLEAN** | `reserve_escalation` runs in SQLite `BEGIN IMMEDIATE` transaction. Unsettled calls (`reserved`, `dispatch_started`, `ambiguous`, `no_response`) are evaluated at `worst_case_cost` before inserting the new reservation and spend row. Multithreaded barrier tests (`test_the_race_for_the_last_dollars_admits_exactly_what_fits` and `test_the_race_also_holds_across_the_daily_allowance`) prove serialization admits exactly what fits and refuses the remainder. |
| **1. Money Safety: Settlement & Crashes** | Process crash between reserve and settle; interrupted calls on job resume; repair calls. | **CLEAN** | If a process crashes before settle, row remains in flight and is indefinitely charged at `worst_case_cost`. `claude_escalation_resumed` exemptions only exempt interrupted calls from the per-job call count (decision 246b), never from `_usd_spends`. Resumed attempt `<call_id>.rN` is charged separately at worst case. Planner strict repair is an independent reservation and charged against the same monthly credit and daily allowance. |
| **1. Money Safety: Call States** | `api_error`, `cancelled`, `no_response`, `succeeded` without usage. | **CLEAN** | `api_error` (unbilled 4xx/5xx) and `cancelled` (unsent) cost $0. `no_response` (network timeout after send) is charged at worst case. Succeeded calls lacking valid token counts in receipt fall back to worst-case charge. |
| **2. Calendar: Zone & Boundary Computation** | Configured IANA time zone vs UTC; month and day rollover. | **CLEAN** | `evaluate_usd` constructs timezone-aware `datetime(year, month, 1, tzinfo=zone)` and `datetime(year, month, day, tzinfo=zone)` timestamps. Spend before `month_start` does not leak into the new month. On the last day of the month ($D = \text{days\_in\_month}$), $\text{days\_left} = 1$, making allowance equal all remaining credit. `calendar.monthrange` correctly handles leap years (e.g., 2028-02 has 29 days). |
| **2. Calendar: Clock Tampering & Shifts** | Stepped-back clock, future timestamps, missing timestamps. | **CLEAN** | Rows with `reserved_at IS NULL` or `reserved_at >= today_start` (including future timestamps from a stepped-back clock) are counted toward both `month_spend` and `today_spend`. Spend cannot be hidden by altering system time. |
| **2. Calendar: Zone Resolution Failure** | Missing zone database, unknown zone string. | **CLEAN** | `resolve_time_zone` raises `ClaudeUsdSetupError`. In `claude_client.py` and `claude_requirement_provider.py`, this fails closed (converted to `PROVIDER_FAILURE`, no HTTP call made, no reservation recorded). With `tzdata==2026.5` added to `requirements.txt`, `Asia/Ho_Chi_Minh` resolves natively on Windows without reliance on OS tzdata. |
| **3. Configuration: Schema & Validation** | Validation of `ClaudeUsdBudget`, `ClaudeUsdModelPrice`, `ClaudeUsdTier`. | **CLEAN** | Strict regex validation for month keys (`\d{4}-(?:0[1-9]|1[0-2])`) and model IDs (`claude-[a-z0-9.-]{3,64}`). Finite non-negative amount validator `_usd_amount`. `over_prompt_tokens` validated $\ge 1$. `us_inference_multiplier` validated $\ge 1$. Missing settings reject silently-invented defaults. |
| **3. Configuration: Model Binding & Profiles** | Model binding; price table requirement; 6 profile states. | **CLEAN** | `ClaudeSettings.coherent_profile` enforces that if escalation is enabled, `escalation.model_id` must have a row in `prices_usd_per_mtok`. At runtime, `price_for` fails closed if model is missing. All 6 profiles carry the full `usd` block: `r3-gen-8gb.example.yaml`, `r3-gen-8gb-correction.example.yaml`, `claude-vlm.example.yaml`, and `overlays/claude-escalation.example.yaml` set $100.0 for 2026-10; `dev.yaml` and `linux-h200.yaml` set $0.0 with escalation disabled. |
| **4. Failure Paths & Attribution** | Refusal error codes, precedence over wrappers, system attribution. | **CLEAN** | Refusal raises `ClaudeUsdBudgetExhaustedError` with closed reason (`usd_no_credit_for_month`, `usd_hard_cap`, `usd_daily_pacing`). Client raises `PlannerProviderError(RATE_LIMITED, escalation_failure_code=USD_BUDGET_EXHAUSTED)`. In `planner_attribution.py`, `escalation_usd_budget_exhausted` and `claude_usd_budget_exhausted` map to `_SYSTEM` (`prompt_or_system`). Tested to beat all wrapper diagnostics (`trusted_ledger_incomplete`, `planner_deadline_exceeded`). |
| **5. Reporting & Privacy** | `scripts/claude_usd_status.py`, e2e snapshot, credential isolation. | **CLEAN** | `usd_report` and `ClaudeLedgerCounter.usd` query the local ledger only; neither loads secrets nor performs network dispatches. `_claude_snapshot` encapsulates errors into `{"status": "unreadable", "error_type": ...}` without leaking credentials or context. |
| **6. Tests & Mutants** | Unit suite, property testing, mutation testing, docs. | **CLEAN** | 1031 lines in `test_claude_usd_budget.py` plus updates across 6 test modules. Hypothesis property tests `test_admitted_worst_cases_never_exceed_the_credit_or_a_days_allowance` and `test_settling_below_the_worst_case_never_breaks_the_credit` verify invariant preservation under fuzzing. All 12 listed mutants (M1-M12) killed. Docs updated once across 5 locations. |

---

## 4. Reviewer's View on Pending Decisions

1. **Inclusion of `tzdata==2026.5` in `requirements.txt`:**
   - *View:* **Endorse.** Windows has no native system IANA tz database; without `tzdata`, `zoneinfo.ZoneInfo("Asia/Ho_Chi_Minh")` raises `ZoneInfoNotFoundError`. Under Section 4 (Windows and Linux both supported), pinning `tzdata==2026.5` in `requirements.txt` is the correct, platform-neutral solution.
2. **USD credit is scoped per ledger (per host):**
   - *View:* **Endorse.** In accordance with Section 8, services are independently deployed without shared filesystems. Distributing a single credit pool across independent hosts without an external consensus network would breach isolation and invite race conditions. Allocating $100.0 to the active 8 GB machine and $0.0 to `dev.yaml` and `linux-h200.yaml` (where escalation is disabled) is safe, conservative, and reversible.
3. **Only escalation rows are priced; evaluation rows remain unpriced:**
   - *View:* **Endorse for current scope.** Evaluation rows (`purpose='evaluation'`) have no timestamp and are governed by the legacy 60-call evaluation cap. Escalation calls are the active paid cloud invocation path. However, as noted in Decision 297c, the 60-call evaluation cap is replaced by this monthly budget. The PM should ensure that any future evaluation roles are either routed through escalation accounting or explicitly prevented from making unbudgeted calls.
4. **`no_response` charged at worst case; `api_error` and `cancelled` cost 0:**
   - *View:* **Endorse.** Anthropic does not bill for HTTP errors or requests cancelled prior to dispatch. A `no_response` (e.g. transport drop after request submission) may have been processed and billed upstream by Anthropic; treating it as worst case is strictly money-safe.
5. **Settled cache-write tokens charged at the dearer of 5m/1h prices:**
   - *View:* **Endorse.** The Anthropic API receipt does not indicate the TTL tier used for `cache_creation_input_tokens`. Billing at $\max(\text{write}_{5\text{m}}, \text{write}_{1\text{h}})$ ensures the guard cannot under-count costs.
6. **Missing cache counter in settled receipt counts as 0, but missing input or output counter charges worst case:**
   - *View:* **Endorse.** The Anthropic SDK omits cache counters when prompt caching is not enabled, so treating absent cache fields as 0 is accurate. Omission of core `input_tokens` or `output_tokens` indicates missing usage metadata, where falling back to worst case is fail-closed.
7. **Legacy pre-guard escalation rows charged at current call's worst case in `reserve_escalation`, but 0 in `usd_status`:**
   - *View:* **Endorse.** Prevents pre-existing unsettled rows from allowing an overspend during reservation, while avoiding fabricated history in status reporting.
8. **Rows with NULL `reserved_at` or stamped in future count toward month and today:**
   - *View:* **Endorse.** Prevents any backward clock adjustments from evading daily or monthly spend caps.

---

## 5. Verdict

**ACCEPT**

The implementation is complete, mathematically exact, fail-closed, and strictly adheres to user rules and project constraints. No P0, P1, or P2 blocking defects were found. The two P3 findings are non-blocking defense-in-depth suggestions. Attempt 1 satisfies all requirements for R3-HAIKU-USD-BUDGET.

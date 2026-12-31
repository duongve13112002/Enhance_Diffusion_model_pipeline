> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-USD-ALL-CALLS attempt 1 review (Claude, opus-usdall-rev)

Reviewer: Claude Opus 5.5, effort high. Diff `2b2d6827..9efa98aa` (17 files, +1147/-95). R-094, R-095; decisions 296, 297c, 298b, 299b, 301b. Single pass (decision 112).

**Verdict: ACCEPT.** No P0-P2 findings.

## Findings

| ID | Sev | file:line | Input | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P3 | `src/image_correction/claude_call_ledger.py:494-498` | A v1 or pre-pricing v2 ledger with a priced `succeeded` evaluation row (`reserved_at` NULL; v1 has no time column) | The row counts toward every future month and toward "today" in every day's pacing, permanently. Expected: count once, in its own month. | Over-count only (fail-closed). Bounded by the 60-call ledger cap at Haiku prices, against a day-1 allowance of about $3.2. | None needed. Optionally document it in `docs/` and in `claude_usd_status` output. | reasoned, plus the tracked test `test_history_without_a_timestamp_counts_toward_the_month_and_today` |
| N1 | note | `scripts/claude_vlm_smoke.py:136-142` | Smoke Models request | Costs USD 0 and is refused only when the month has no credit or is overspent. | The PM accepted this ("billing unconfirmed"). Not a defect. | none | reasoned |
| N2 | note | `configs/*.yaml` | Calls in November 2026 | Only `2026-10` has a credit, so every call refuses after October (fail-closed). This predates this task. | An operator must add a month row. | none (operator config) | reasoned |

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Bypass | Clean | Grep found only three SDK touch points: `claude_client.py:758` `messages.create` (reached only via `complete` after `reserve`/`reserve_escalation`), `:161` `models.retrieve` (smoke script, after `areserve` with `models_request`) and `official_claude_client` (construction makes no network call). No streaming; `sdk_max_retries` is `Literal[0]`. The other `.reserve(` hits are Gemini ledgers. Tracked tests `test_every_ledger_reserve_call_in_the_product_carries_a_usd_budget` and `test_only_the_chokepoint_and_the_smoke_models_request_touch_the_sdk` guard this. |
| Arithmetic | Clean | `Fraction` math. The worst case uses the dearest input-side price (cache write at the dearer TTL), takes the long-context tier from the upper bound, includes thinking inside `max_output_tokens` and applies the US multiplier. Settling uses actual usage, with absent cache keys counted as 0 and invalid usage falling back to the worst case. Month and day boundaries come from the configured zone. Pricing matches the claude-api skill (Haiku 5.5 $0.10/$0.50, $0.50/$2.50 over 100K tokens). |
| Concurrency and crash | Clean | The caps, then `_admit_usd`, then the INSERT and the admission record all run in one `BEGIN IMMEDIATE`. Unsettled, `dispatch_started` and `ambiguous` rows are charged the worst case. The Hypothesis interleaving property passed under `explore`. |
| Migration | Clean (F1 is P3) | v1 and pre-pricing v2 ledgers open and accept both purposes. A legacy evaluation row is priced from receipt usage at the US multiplier, otherwise reported in `unpriced_history_rows`; no cost is invented (301b). |
| Refusal before I/O | Clean | The call and role caps (`ClaudeBudgetExhaustedError`) are checked first, then the per-day and monthly USD checks. `ClaudeUsdBudgetExhaustedError` maps to `RATE_LIMITED`/`USD_BUDGET_EXHAUSTED` without any row, settle or network call. Hypothesis `test_a_refused_call_makes_no_network_request_whatever_the_purpose` passed under `explore`. |
| Configuration | Clean | The `claude_settings.py` validator requires a price row for `model_id` when Claude is enabled. The example, overlay and both `r3-gen-8gb*` profiles price Haiku 5.5. `dev`/`linux-h200` keep Claude disabled at credit 0. The task file has a Configuration audit (`tasks/R3_USD_ALL_CALLS_TASK.md:57`). |
| Tests and docs | Clean | See the commands below. |
| Security and secrets | Clean | I did not open `.secrets/`. The smoke loads the key only after `--live` and the reserve. No paid calls. |
| Lifecycle | Clean | The smoke settles and closes the metadata client in a non-abandonable `finally`. |

## Commands (all through `test_slot.py`, `-n 2`, worktree `src`, import origin asserted)

- `pytest --hypothesis-profile=explore tests/unit/test_claude_usd_all_calls.py tests/unit/test_claude_usd_budget.py`: **141 passed** in 142.85s.
- Mutants (scratch copies under `.tmp/rev/`, now deleted), each run against `test_claude_usd_all_calls.py` and `test_claude_call_ledger.py`:
  - M1, `_legacy_evaluation_cost` with `us_inference=False`: **killed** (`test_priced_history_uses_the_us_multiplier...`).
  - M2, `_admit_usd` skipped in `reserve`: **killed** (at least 5 tests, including credit, refusal, pacing and two purposes).
  - M3, `ambiguous` costs 0 in `_usd_spends`: **killed** (2 `test_history_is_priced...` cases). The mutant's extra `"dispatched"` token is not a real state, so it had no effect.
- `ruff format --check` on the 11 changed `.py` files: `11 files already formatted`.

`not_run`:
- Full suite (decision 111; Ubuntu CI is the canonical run).
- `ruff check` and mypy (the author and PM each run them once; no suspicion).
- Live or paid calls (out of scope).
- `test_claude_escalation.py` and `test_claude_ledger_smoke.py` (no delta-specific suspicion).

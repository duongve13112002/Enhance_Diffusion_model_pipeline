> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-USD-ALL-CALLS task file

## Task brief

- **Task name:** R3-USD-ALL-CALLS (every Claude request is priced into the monthly USD credit).
- **Responsible role:** `sonnet-usd-all`, implementer. Opus reviews (budget/authorization-adjacent).
- **Task difficulty and assigned model:** `sonnet-implementer-high`, Claude Sonnet 5.5.
- **Reasoning effort and reason:** high; money guard in a concurrency-sensitive ledger.
- **Requirements:** R-094, R-095. **Decisions:** 296, 297c, 298b, 299b, 301b.
- **Objective:** the evaluation budget (planner, verification, smoke) joins the escalation budget in the monthly USD guard: reserve the worst case before the call, settle the actual cost after, refuse with a typed reason before any network I/O.
- **Branch / worktree:** `r3-usd-all-20261013` from `2b2d6827`, `.tmp/worktrees/r3-usd-all`.
- **Scope and affected files:** `claude_call_ledger.py`, `claude_usd_budget.py`, `claude_client.py`, `claude_settings.py` (one validator), `scripts/claude_vlm_smoke.py`, `scripts/claude_usd_status.py` (read-out only through `as_record`), the hash-scope lists that name `claude_call_ledger.py`/`claude_usd_budget.py`, docs, tests.
- **Constraints:** no paid call, no `.secrets`, never `runs/claude-provider/call-ledger.sqlite3`.

### Research required before code

1. Which code paths can send a Claude request, and does each pass the priced reserve? 2. What do v-previous ledger rows hold (timestamp, admission bound, receipt usage)? 3. Is the Models API billed per token? Answers are in `Research evidence`.

### Configuration impact

- **No new setting.** The existing validated block `claude.escalation.budget.usd` (`time_zone`, `pacing`, `monthly_credit_usd`, `prices_usd_per_mtok`) now governs every Claude call, evaluation roles included. Its location stays (moving it would re-key every profile, digest and golden, and collide with the parallel tasks).
- **One validator changes** (`ClaudeSettings.coherent_profile`): when `claude.enabled`, `claude.model_id` must have a price row (before: only when escalation was enabled). A profile that enables evaluation roles with an unpriced model is a setup error.
- Profiles (`dev.yaml`, `linux-h200.yaml`, `claude-vlm.example.yaml`, overlay, the two `r3-gen-8gb*.example.yaml`): unchanged bytes; all already carry the Haiku 5.5 row and a credit key. Only comments in `claude-vlm.example.yaml` are not touched either, to keep the profile digests; the documentation lives in `configs/README.md`.
- Models, endpoints, devices, workers, retries, timeouts, paths and lifecycle: not touched.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Call-path inventory | `grep` over `src`, `scripts`, `tools`, `deploy` for `anthropic`, `messages.create`, `ClaudeStageClient`, `.reserve(`, `official_claude_client` | raw | See `Inventory`. The only transports are `ClaudeStageClient.complete` (`claude_client.py`) and the smoke script's Models request. | source-verified |
| Evaluation rows before this change | `claude_call_ledger.py` `reserve`/`settle` at `2b2d6827` | source | Evaluation rows have `reserved_at` NULL, `settled_at` NULL, no `claude_escalation_spend` row; their receipt holds `model_id` and usage keys when a message arrived (`claude_client.py` `prepare` + `_safe_receipt`). | source-verified |
| Models API billing | `scripts/claude_vlm_smoke.py` report field `models_api_billing: unconfirmed_by_documentation`; decision N070 | source | Not documented as token-billed; a request carries no tokens. Priced at USD 0 and still gated by the credit (no fabricated cost). | documented (by the repo's own note) / assumption |
| Haiku 5.5 prices, US multiplier, thinking billing | `tasks/R3_HAIKU_USD_BUDGET_TASK.md` Research evidence (pricing page read 2026-10-13) | reused | Unchanged; not re-researched. | documented |
| SQLite `BEGIN IMMEDIATE` serialises writers | existing ledger transaction (`_transaction`) and the reviewed race tests in `test_claude_usd_budget.py` | source | The USD check and the insert share one transaction, for both purposes. | source-verified |

## Inventory: every code path that can send a Claude request

| # | Path (`file:line` at `2b2d6827`) | Purpose / role | Before | After |
|---|---|---|---|---|
| 1 | `claude_client.py:752` `client.messages.create` inside `ClaudeStageClient.complete` (only SDK `create` call in the repo) | all | reserved by `ledger.reserve_escalation` (priced) or `ledger.reserve` (**unpriced**) | both reserve through the priced chokepoint |
| 2 | Callers of `complete`: `claude_requirement_provider.py:82,164` (planner primary, fallback, strict repair), `claude_escalation.py:144,250` (controller: planner, prompt enhancement, verification), `claude_visual_transport.py:114,116,195,200` (verification), `claude_audit.py:128,149,183` (audit: refused in `complete`, `audit` role unsupported, before any I/O) | evaluation + escalation | via 1 | via 1 (no direct transport) |
| 3 | `scripts/claude_vlm_smoke.py:134,152` Models `retrieve_model` after `budget.areserve` (**unpriced**) | evaluation | unpriced | priced reserve (`ClaudeUsdCall.models_request`, USD 0, billing unconfirmed) |
| 4 | `scripts/claude_vlm_smoke.py:213` `client.complete` | evaluation | via 1 | via 1 |
| 5 | `scripts/r3_e2e/run_generation_e2e.py:1330`, `scripts/claude_usd_status.py:23` | read-only counters | no call | no call |
| 6 | `tools/agent-workflow/cli_worker.py` launches the Claude Code CLI for PM worker sessions | not the project's API key | n/a | out of scope: not a project runtime request and not on the project ledger (open question for the PM) |
| 7 | "R3-E2E comparison", "draft rater" | no Claude code path exists (`generate_label_page.py` is a human rater page) | n/a | nothing to route |

A regression test walks `src/` and `scripts/` and fails when `ClaudeCallLedger.reserve` or `.areserve` is called without a USD budget or when any module other than `claude_client.py` and the smoke script touches the SDK.

## Decisions (PM decision pending user review)

- **Evaluation rows carry an admission record** in the existing `claude_escalation_spend` table (name kept: renaming is a schema change; it is purpose-agnostic, joined by `call_id`) and a `reserved_at`. No DDL change, no schema-version bump: a v1 or v2 ledger opens unchanged.
- **Legacy evaluation rows** (no admission record, `reserved_at` NULL): priced from the receipt's `model_id` and usage when the model has a price row, at the US-multiplier upper bound (the receipt does not record the geography, the guard may only over-count); every other legacy evaluation row (in flight, ambiguous, no usage, unpriced model) costs 0 and is **counted and reported** as `unpriced_history_rows` in the read-out. A priced legacy row has no timestamp, so it counts toward the month and today (existing rule). Legacy escalation rows without an admission record keep their old meaning (charged the current worst case at reserve). The two histories differ on purpose: the brief forbids a fabricated cost for evaluation history.
- **A refused evaluation call** raises `ClaudeUsdBudgetExhaustedError` (typed `reason`), maps to the existing closed code `usd_budget_exhausted`.
- **Credit is still per ledger (per host)**, as in the escalation task: one USD 100 across dev and Vast cannot be enforced across two ledgers (PM decision from the earlier task stands).

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Credit, pacing, zone, prices applied to evaluation calls | `claude.escalation.budget.usd.*` (unchanged) | existing | all profiles | evaluation call refused with no credit / hard cap / pacing; credit override admits | configurable |
| Price row required for `claude.model_id` when Claude is enabled | `claude.model_id` vs `usd.prices_usd_per_mtok` | new validator | all profiles carry the row | `test_an_enabled_claude_model_without_a_price_row_is_refused` | configurable |
| Evaluation worst-case bound (input upper bound, `max_output_tokens`, geography) | `claude.max_output_tokens`, `claude.inference_geo`, request size | existing | profiles | evaluation US-multiplier test | configurable / derived |
| Models API request price | none (USD 0, gated) | n/a | n/a | smoke refusal test | protocol-bound (no tokens; billing unconfirmed) |
| Evaluation call caps (lifetime, per role, API errors) | `claude.ledger.*` | existing | profiles | existing + cap-before-USD ordering test | configurable |
| Legacy price upper bound (US multiplier) | price row `us_inference_multiplier` | existing | profiles | migration test | safety-bound (never under-count) |
| Models, endpoints, devices, workers, timeouts, paths, lifecycle | not touched | n/a | n/a | n/a | n/a (no new service or backend) |

(Completion report, stale list, checks and the four labels are appended below once the work is done.)

## Completion report

**Result.** Every Claude request now reserves its worst-case USD before any network I/O and settles the actual cost after, through `ClaudeStageClient.complete` (`claude_client.py`) and the smoke Models request (`scripts/claude_vlm_smoke.py`). A call the credit or the day's pacing cannot cover is refused with `ClaudeUsdBudgetExhaustedError` (client maps it to `RATE_LIMITED` / `USD_BUDGET_EXHAUSTED`). Per-day and per-job caps are unchanged and checked first. The unpriced `reserve` no longer exists. Requirements R-094, R-095; decisions 296, 297c, 298b, 299b, 301b.

**Changed files (15).** `src/image_correction/`: `claude_usd_budget.py`, `claude_call_ledger.py`, `claude_client.py`, `claude_settings.py`; `scripts/claude_vlm_smoke.py`; tests `claude_fixtures.py`, `test_claude_call_ledger.py`, `test_claude_ledger_smoke.py`, `test_claude_escalation.py`, `test_claude_usd_budget.py`, new `test_claude_usd_all_calls.py` (33 tests); `tests/fixtures/r3_depth_inventory.json`; docs `configs/README.md`, `docs/generation-pipeline.md`, `docs/note/N070-claude-provider-implementation.md`, `implementation-notes.md`; this file. Profiles and examples are byte-unchanged (they already price the evaluation model).

**Commands and results (worktree, project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, through `test_slot.py`, `-n 2`).**
- Focused set (ledger, budget, escalation, smoke, new file, evidence hash scopes): 360 passed. Earlier wider run, adding golden, JSON depth and R3 depth attempt2/3 tests: 579 passed.
- `ruff check`: all checks passed. `ruff format --check` on the 11 changed Python files: `11 files already formatted`; on `src tests scripts`: `818 files already formatted`. flake8 clean. `python -m mypy` (no arguments, `MYPY_CACHE_DIR=.cache/mypy`): `Success: no issues found in 273 source files`.
- Hypothesis (default `ci` profile): sum of reserved plus settled never exceeds the credit across purpose interleavings; a refused call makes no network request. Labelled doubles only.

**Targeted mutants** (scratch copy under `.tmp/r3-usd-all/m`, baseline 278 passed, focused tests only, `-n 2`): all 11 KILLED.

| Mutant | Killed by |
|---|---|
| M1 evaluation reserve skips the USD admission | `test_an_evaluation_reservation_stops_at_the_monthly_credit` |
| M2 no admission record for evaluation | same |
| M3 legacy evaluation row priced at zero | `test_history_is_priced_from_usage_or_reported_unpriced_never_invented[v1-file]` |
| M4 unpriced history not counted | same |
| M5 `api_error` charged | `test_an_unbilled_evaluation_call_frees_its_reserve[api_error]` |
| M6 legacy receipt priced without the US multiplier | `test_priced_history_uses_the_us_multiplier_because_the_receipt_has_no_geography` |
| M7 admission checks a zero worst case | `test_an_evaluation_reservation_stops_at_the_monthly_credit` |
| M8 client undercounts the input bound | `test_an_admitted_evaluation_call_is_priced_and_settled_at_its_usage` |
| M9 client ignores the US inference setting | `test_us_inference_raises_the_worst_case_by_the_configured_multiplier` |
| M10 price-row rule dropped for evaluation | `test_an_enabled_model_without_a_price_row_is_refused_even_for_evaluation_only` |
| M11 legacy escalation row costs nothing | `test_a_row_written_before_the_guard_is_charged_the_current_worst_case` |

The final edit after the mutant run (typing of `_settled_usage` for mypy) is behaviour-neutral; the focused tests above ran after it.

**Stale evidence families.** Each hashes `claude_call_ledger.py`, `claude_client.py`, `claude_settings.py`, `claude_usd_budget.py`, so these need regeneration: FLUX private HTTP (`flux2_private_http`), Gemini reference smoke (`gemini_reference_smoke`), images-edit served micro-batch and capacity-one evidence (`images_edit_served_evidence`), Qwen-Image-2.1 qualification (`qwen21_qualification`). `tests/unit/test_evidence_hash_scopes.py` passes.

**`not_run`.** Live Claude calls (no paid calls, `.secrets/` untouched); Windows plus Ubuntu CI; full suite in the worktree (Ubuntu CI is canonical); confirmation that the Models API request is unbilled (documentation does not state it; priced USD 0 but gated by the credit); `tools/agent-workflow/cli_worker.py` (Claude Code CLI sessions, outside the product ledger).

**Open questions for the PM (pending user review).** (1) Credit is per ledger, i.e. per host: dev and Vast hosts each keep their own ledger, so the shared USD 100 per month is not enforced across hosts. (2) Legacy evaluation rows are priced at the US-multiplier upper bound because receipts record no geography; unrecoverable rows are reported in `unpriced_history_rows`, never invented. (3) Should `cli_worker.py` sessions count toward the credit? (4) Add a Models API billing check to the next live smoke.

**Four labels.**
- Current status: implemented and self-reviewed; ready for Opus review; nothing committed (the PM commits).
- What was already done: inventory (7 rows) with `file:line`, priced reserve and settle for every purpose, ledger migration (v1 and pre-pricing v2 copies built in the test), 33 new tests, 11 mutants killed, docs once.
- What the next agent must do: review the delta; regenerate the four stale evidence families when live runs are allowed; settle the open questions above; integrate and commit.
- What must not be repeated: do not reintroduce an unpriced `reserve`; do not add a setting or schema bump for this; do not rerun the 11 mutants unless the changed lines change; do not touch `runs/claude-provider/call-ledger.sqlite3` or `.secrets/`.

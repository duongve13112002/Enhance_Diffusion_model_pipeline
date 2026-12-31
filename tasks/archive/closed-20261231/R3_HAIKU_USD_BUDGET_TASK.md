> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HAIKU-USD-BUDGET task file

## Task brief

- **Task name:** R3-HAIKU-USD-BUDGET (monthly USD spend guard for the Claude Haiku escalation calls).
- **Responsible role:** `sonnet-usd-budget`, implementer.
- **Task difficulty and assigned model:** `sonnet-implementer-high` tier, Claude Sonnet 5.5.
- **Reasoning effort and reason:** high; money guard in a concurrency-sensitive ledger.
- **Requirements:** R-094, R-236, R-246. Decisions 296a, 297c.
- **Objective:** refuse an escalation reservation (including the strict repair) when it would break the month's USD credit or the day's even-pacing allowance.
- **Current status:** implemented; CPU checks green; awaiting review and integration (no live call made).
- **Scope and affected files:** `claude_settings.py`, `claude_usd_budget.py` (new), `claude_call_ledger.py`, `claude_client.py`, `requirement_ledger.py`, `planner_attribution.py`, the e2e summary, profiles, tests.

### Research required before code

1. Haiku 5.5 prices and thinking billing. 2. What the ledger stores at settle and how un-settled rows count. Answers are in `Research evidence`.

### Configuration impact

New validated block `claude.escalation.budget.usd`: `time_zone` (IANA), `pacing` (`off` or `even_daily`), `monthly_credit_usd` (`YYYY-MM` -> USD), `prices_usd_per_mtok` (model id -> price row with an optional long-prompt tier). The geo multiplier for `claude.inference_geo: us` is a price-row field. Profiles that change: `dev.yaml`, `linux-h200.yaml`, `claude-vlm.example.yaml`, `overlays/claude-escalation.example.yaml`, the two `r3-gen-8gb*.example.yaml`. The `prepare` receipt gains `input_tokens_upper_bound` (protocol-bound evidence field).

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Haiku 5.5 prices | https://platform.claude.com/docs/en/about-claude/pricing (docs.claude.com redirects here), read 2026-10-13 | raw table rows | Prompt up to 100,000 tokens: input $0.10, 5m cache write $0.125, 1h cache write $0.20, cache hit $0.01, output $0.50 per MTok. Prompt over 100,000 tokens: $0.50, $0.625, $1, $0.05, $2.50. The prompt length counts input, cache reads and cache writes; each request is priced on its own. | documented |
| US inference multiplier | same page, "Data residency pricing" | raw | `inference_geo` "us" costs 1.1x on every category, including the over-100k tier on Haiku 5.5; global is standard. | documented |
| Thinking billing | https://platform.claude.com/docs/en/build-with-claude/extended-thinking, read 2026-10-13 | raw | `usage.output_tokens_details.thinking_tokens` "reports how many of the billed output tokens were internal reasoning": thinking is billed as output and counts toward `max_tokens`. | documented |
| Ledger settle content | `claude_call_ledger.py:385-455`, `claude_client.py:868-894` | source | settle stores `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens` in `receipt_json` only when a message object arrived; `ClaudeHttp200Error` and API-validation errors settle `succeeded` with no tokens. | source-verified |
| Un-settled rows | `claude_call_ledger.py:49` | source | `reserved`, `dispatch_started`, `ambiguous`, `succeeded` are spend states; `api_error` (non-200), `cancelled` are not billed; `no_response` is dispatched with no status line. | source-verified |
| Time zone data on this machine | `zoneinfo.ZoneInfo('UTC')` and `('Asia/Ho_Chi_Minh')` in the project `.venv` | experiment | Attempt 1 found no tz database. The PM then pinned `tzdata==2026.5` in `requirements.txt` and installed it; `ZoneInfo('Asia/Ho_Chi_Minh')` resolves and the real-zone test passes (reviewer-confirmed). | experiment |

## Decisions and deviations (PM decision pending user review)

- **`tzdata==2026.5` is pinned** in `requirements.txt` (PM) and installed. Config validates the zone name syntactically; the guard resolves it with `zoneinfo` and fails closed with a setup error when absent. CPU tests use a fixed +07:00 stand-in (Ho Chi Minh has no DST) through a labelled resolver patch; one real-zone test runs against the installed data.
- **USD credit is per ledger (per host).** The 8 GB host and the H200 keep separate ledger DBs, so one shared USD 100 cannot be enforced across them. 8 GB example: 100.0; `dev.yaml` and `linux-h200.yaml`: 0.0 (fail closed while escalation is off) until the user splits the credit.
- **Only escalation rows are priced.** Evaluation-purpose rows have no timestamp (lifetime budget, at most 60 calls) and are not part of the month's spend.
- **`no_response` is charged at worst case** (the request may have been processed); `api_error` and `cancelled` cost 0.
- **Settled cache-write tokens** are charged at the dearer of the 5m/1h prices; all profiles run with `prompt_cache: off`.

## Decisions added during implementation (PM decision pending user review)

- A missing cache counter in a settled receipt counts as 0 (the SDK leaves it unset when caching is unused); a missing input or output counter means the call is charged at its worst case.
- An escalation row with no admission record (written before the guard) is charged at the current call's worst case; `usd_status` counts it as 0.
- A row with NULL `reserved_at` counts in the month and in today; a row stamped later than now counts in today.
- Side fix choice: `test_every_committed_runtime_profile_declares_verifier_trust` skips `*.local.yaml` (untracked per-machine copies) instead of calling `git ls-files`, so it needs no git subprocess.
- Prompt enhancement goes through the same `controller.complete`, so the guard covers it.
- At Haiku 5.5 prices a call is about USD 0.004 to 0.006 for typical prompts, so the 25 calls a day stay far under the roughly USD 3.3 daily share; the USD guard is a backstop, not the usual limiter.

## Configuration audit

| Item | Source of value | Validated config | Example/profile | Non-default override test | Class |
|---|---|---|---|---|---|
| Time zone | `usd.time_zone` | pattern, max 64; zone resolved at reserve (fail closed) | all 6 profiles (`Asia/Ho_Chi_Minh`) | `test_usd_value_override_and_refusal[time_zone]`, unknown-zone test | configurable |
| Pacing mode | `usd.pacing` | `off` or `even_daily` | all 6 (`even_daily`) | `[pacing]`, pacing on/off ledger tests | configurable |
| Monthly credit | `usd.monthly_credit_usd` | `YYYY-MM` keys, finite non-negative | 100.0 (8 GB, claude-vlm, overlay), 0.0 (dev, H200) | `[monthly_credit_usd.2026-10]`, no-credit-month test | configurable |
| Price rows | `usd.prices_usd_per_mtok` | model-id keys, finite non-negative, row required for the escalation model | Haiku 5.5 table in all 6 | 14 price leaves in `USD_ROWS`, missing-row tests | configurable (committed values artifact-bound: pricing page 2026-10-13) |
| Long-prompt tier threshold | `long_prompt.over_prompt_tokens` | integer at least 1 | 100000 | `[...over_prompt_tokens]`, tier boundary test | configurable (value artifact-bound) |
| US multiplier | `us_inference_multiplier` | finite, at least 1 | 1.1 | `[...us_inference_multiplier]`, client-level US test | configurable (value artifact-bound); lower bound 1 is safety-bound (never under-count) |
| Call caps, API-error stop | existing `budget.*` | unchanged | unchanged | existing + `test_the_call_caps_still_apply...` | configurable |
| Worst-case output bound | `claude.max_output_tokens` | existing | 8192 | client-level repair test (4000) | configurable |
| Worst-case input bound | computed in `prepare`, stored in the receipt and side table | n/a (derived) | n/a | image-bound test | protocol-bound |
| Models, endpoints, devices, paths, workers, retries, lifecycle | not touched | n/a | n/a | n/a | n/a (no new service or backend) |

Retained literals: `_MTOK = 1_000_000` (price unit, protocol-bound); `CLAUDE_USD_MONTH` and `CLAUDE_MODEL_ID` patterns and the zone pattern (schema, protocol-bound; the 64 limit is a parser bound); `"UTC"` special case (protocol-bound, needs no tz database); `USD_REFUSALS` labels (protocol-bound); 6-decimal USD strings in the read-out (protocol-bound); Haiku price values in profiles (artifact-bound); test amounts, UNIT_ROW and the +07:00 stand-in (test-only). No `defect`.

## Completion report

- **Work done:** hard monthly cap and even-daily pacing in the same `BEGIN IMMEDIATE` transaction as the call caps, before every escalation reservation (repair and prompt enhancement included); closed code `usd_budget_exhausted` (`RATE_LIMITED`, `prompt_or_system`, in the precedence sweep); e2e summary `claude.before/after.usd`; `scripts/claude_usd_status.py`; six profiles; docs once (configs/README, generation-pipeline, N070, scripts README, r3_e2e README).
- **Checks run once (CPU, no network):**
  - `tests/unit/test_claude_usd_budget.py` plus the 10 Claude/attribution/e2e/profile files: 669 passed, 1 skipped when attempt 1 ran (real-zone test, before `tzdata` was installed; it now passes).
  - 11 config/profile test files: 549 passed, 24 skipped (existing skips).
  - `ruff format --check` (16 changed Python files): `16 files already formatted`.
  - `ruff check` (same files): `All checks passed!`.
  - `mypy` (project config, 271 source files): `Success: no issues found in 271 source files`.
  - Hypothesis properties ran on the default `ci` profile.
- **Mutants (scratch copy, focused tests):** 12, all killed (M1 hard cap `>=`; M2 days left without `+1`; M3 month start ignored; M4 tier boundary; M5 cache write at the cheaper TTL; M6 pacing ignoring the call; M7 cancelled rows charged; M8 guard never refuses; M9 pre-guard row costs 0; M10 input bound drops images; M11 US never priced; M12 US skipped when settled). M10 and M11 first survived; two client-level tests were added and both are now killed.
- **not_run:** live Claude call, full suite (the Ubuntu CI is canonical), Windows CI.
- **Problems and risks:** no tz data here; credit is per host; evaluation rows are unpriced; the prices are a point-in-time read of the pricing page (see Decisions).

## Handoff

- **Current status:** implemented and self-reviewed; waiting for review. Nothing committed (the PM commits).
- **What was already done:** everything in the completion report; scratch trees under `.tmp/r3-usd-budget` removed.
- **What the next agent must do:** review the delta; (`tzdata` is now pinned); decide the per-host credit split and whether evaluation rows are priced; record decisions 296a/297c outcome in STATUS and the plan; run the Ubuntu CI.
- **What must not be repeated:** the price research, mutant replay (all 12 killed) and ruff/mypy runs on these bytes.

## Attempt 2 (`sonnet-usd-a2`, Claude Sonnet 5.5, medium): review P3 fixes

| Finding | Fix |
|---|---|
| F1 | `test_a_row_between_local_midnight_and_utc_midnight_counts_today` (row at 00:30 +07 counts in today). |
| F2 | `test_a_resume_exempted_crash_row_still_costs_its_worst_case_but_the_job_cap_applies`: exemption frees the job cap, spend unchanged, the credit still refuses. |
| F3 | `prompt_enhancement.py` `_escalated` records `claude_{escalation_failure_code or outcome}`; `generation_acceptance.py` records `failed_{code}` (label `claude_escalation_failed_usd_budget_exhausted` / `..._budget_exhausted`). Tests: `test_prompt_enhancement_records_the_closed_budget_code` (3 cases) and `test_a_claude_budget_refusal_keeps_its_closed_code_...` (2 cases, candidate stays `UNVERIFIED`). |
| F4 | Documented, not computed: `UsdStatus` docstring says `refusal` is the verdict for a zero-cost call. A next-call worst case depends on the model and request size, which the read-out does not have. Test asserts the wording. |
| F5 | PM; no `*.local.yaml` touched. |
| F6 | Stale tzdata rows updated above; one `tzdata` line in `docs/dependencies-and-environments.md`. |
| Gemini F-01 | `_settled_usage(object)` returns `None` for a non-string receipt (worst case is charged). Test: 4 receipts. |
| Gemini F-02 | `scripts/claude_usd_status.py` loads the config inside the `try`: JSON `unreadable`, exit 1. Test with a missing config. |

- **Checks (once):** `test_claude_usd_budget.py`, `test_generation_verification_escalation.py`, `test_haiku_escalation.py`, `-n 2`: 225 passed. `ruff check`: All checks passed. `ruff format --check`: 7 files already formatted. mypy on the changed `src` files: no error; the test files carry old errors on unchanged lines only, none on the new lines (the script is not checkable with `src` in one run: duplicate module name, pre-existing layout).
- **Mutants (scratch copy, focused tests), 5 of 5 killed:** m1 enhancement uses `outcome` only; m2 verification always `failed_escalation_error`; m3 drop the non-string guard in `_settled_usage`; m4 UTC day start; m5 config load moved outside the `try` (a first m5 that removed the load was invalid and was discarded).
- **not_run:** live Claude call, full suite (Ubuntu CI), Windows CI, replay of the 12 attempt-1 mutants (targets unchanged), F4 computed next-call worst case (by design).
- **Current status:** all 8 items done; no source behaviour change except the two labels, the `_settled_usage` guard and the script `try`. **What was already done:** see attempt 1. **What the next agent must do:** PM handles F5 (local profiles) and November's credit key; run the Ubuntu CI. **What must not be repeated:** the above mutants, ruff, and focused tests on these bytes.

## Attempt 3 (`sonnet-usd-a3`, Claude Sonnet 5.5, high): evidence hash scopes, depth inventory and digest pins

Defect: the PM trial merge into `99fea7ba` failed 18 tests in `test_evidence_hash_scopes.py` (`missing: ['claude_usd_budget.py']`). Attempts 1-2 and both reviews never ran that suite, the depth inventory or the profile-digest golden.

| # | Change |
|---|---|
| 1 | `"claude_usd_budget.py"` declared after `claude_settings.py` in `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` and `qwen21_qualification` (`BASE_`/`SERVICE_`/`HTTP_` lists; the capacity-one list derives). All four sit beside `claude_call_ledger.py`, which imports the new module; no scope was widened beyond its closure. |
| 2 | `test_evidence_hash_scopes.py` 82 passed. |
| 3 | `tests/unit/test_claude_usd_budget.py:124` split (`fields = {...}` then `store.settle(...)`); flake8 clean. |
| 4 | Found by the brief's depth run: `claude_call_ledger._settled_usage` used a bare `json.loads` (new depth-inventory site). It now uses `loads_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)`; a `JsonDepthError` is a `ValueError`, already caught, so a too-deep receipt is missing usage (charged at worst case, fail closed). Inventory row added (`BOUNDED`) to `tests/fixtures/r3_depth_inventory.json`; test `test_a_too_deep_receipt_is_missing_usage_not_a_crash`. `json_depth.py` is already in every scope. |
| 5 | Found by the brief's golden run: the new `usd_budget` config block changed the pinned profile digests. Re-pinned in `test_auto_reference_off_golden.py`: `configs/dev.yaml` `3b69b255...` -> `d4ab34dc...`, `configs/linux-h200.yaml` `a86d59a9...` -> `d1762709...` (both computed with `runtime_config_sha256`). |
| 6 | `tasks/LESSONS_LEARNED.md`: extended the existing hash-scope rule with one sentence (a module-adding task runs the scope suite, the depth inventory, the digest golden); condensed three nearby phrases without dropping a rule to stay at 19998 of 20000 characters. |

### Stale evidence (never relabelled; no evidence file edited)

The implementation hash of each family below now covers `claude_usd_budget.py` and `claude_call_ledger.py`'s changed bytes, so every report bound to the old hashes is `stale`:

- FLUX private HTTP qualification (`flux2_private_http.IMPLEMENTATION_FILES`);
- Gemini reference smoke and the capability-evidence suffix that binds its report hash (`gemini_reference_smoke.IMPLEMENTATION_FILES`);
- images-edit served micro-batch evidence and capacity-one evidence (`images_edit_served_evidence`), for every route that uses them;
- Qwen-Image-2.1 qualification, base, service and HTTP reports (`qwen21_qualification`);
- every report that binds `runtime_config_sha256` of `configs/dev.yaml` or `configs/linux-h200.yaml` (new `usd_budget` block).

Per 280 the SDXL and Qwen rows stay `stale` on this machine; FLUX rows are requalified in the next GPU round. `editor_concurrency_smoke`, `flux2_service_concurrency_smoke` and `embedding_live_smoke` scopes do not import the new module (suite green), so they are unaffected.

### Checks (once, `-n 2`)

- `test_evidence_hash_scopes.py`, `test_claude_usd_budget.py`, `test_auto_reference_off_golden.py`, `test_json_depth.py`, `test_r3_depth_attempt2.py`, `test_r3_depth_attempt3.py`, `test_claude_call_ledger.py`: 424 passed before the last test strengthening; the new test then re-run alone: passed.
- `ruff check`: All checks passed. `ruff format --check`: 7 files already formatted (the last test edit re-checked: 1 file already formatted). flake8 clean on all changed files. mypy on `claude_call_ledger.py`: no issues.
- Mutants (scratch copy, focused tests), 2 of 2 killed: m1 drop the declaration from `qwen21_qualification` -> hash-scope suite fails. m2 widen the ledger depth bound to `10**6` -> first survived (the test used a deep bare array, which is not a dict); strengthened to a valid usage object with one deep value and a shallow twin, then killed.
- `not_run`: full suite (Ubuntu CI), Windows CI, live and paid calls, GPU requalification.

### Process note

I patched source files with short Python scripts with asserted match counts (LF preserved), the allowed form in LESSONS_LEARNED, and used the Edit tool for the lesson file. Scratch `.tmp/usd-a3` removed.

- **Current status:** done, awaiting PM trial merge. **What was already done:** items 1-6. **What the next agent must do:** rerun the four suites on the merge; requalify FLUX rows. **What must not be repeated:** the replayed attempt 1-2 mutants.

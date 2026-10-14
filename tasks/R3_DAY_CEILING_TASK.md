# R3-DAY-CEILING + G2 budget clamps

## Task brief

- **Task name:** R3-DAY-CEILING + G2 budget clamps (decision 312c, requirement R-254; attempt 2 = user decision 314(1) "1 ok", N088 group G2; related R-093, decisions 236/296a).
- **Responsible role:** implementer `sonnet-day-ceiling`.
- **Task difficulty and assigned model:** medium, budget guard (spend authorization) - Claude Code CLI worker, Claude Sonnet 5.5 (`sonnet-implementer-high` profile). Review: Opus + Gemini.
- **Reasoning effort and reason:** high; a spend guard must stay fail-closed.
- **Preloaded skills:** none.
- **Objective:**
  - Attempt 1 (committed as 73582941): the user's words (2026-10-14) "làm config giới hạn ngày luôn"; "tui nghĩ hằng số này dc config thì ok nha nhưng 25 thì ok". The per-key rolling-24 h limit (source constant `CLAUDE_ESCALATION_DAY_CEILING = 25`) became the required profile value `claude.escalation.budget.max_calls_per_key_per_day` (25 in six profiles). The PM confirmed that no sanity bound is wanted.
  - Attempt 2 (decision 314(1)): the same pattern for the N088 group G2 budget clamps. Source `le=` clamps and hidden numbers become required, validated profile values holding TODAY's numbers; no behaviour change. Real wire, parser and ledger-schema limits stay and are classified `protocol-bound`. Fixed by decision 314(3): Claude `sdk_max_retries: Literal[0]`, `max_attempts_per_call: Literal[1]`.
- **Current status:** attempt 2 implemented and self-reviewed; review pending. Branch `r3-day-ceiling-20261014`, worktree `.tmp/worktrees/r3-day-ceiling`. Nothing committed in attempt 2 (PM commits).
- **What was already done:** attempt 1 (committed); attempt 2 as in the report below.
- **Acceptance per G2 item:** refusal tests (missing field, out of range), a non-default override test, profiles updated, `configs/README.md` and owning docs, audit rows here, R-254 row widened, targeted mutants (3-10), ruff/flake8/mypy clean on changed source.
- **Constraints:** no provider/network calls, no paid calls, no GPU; never read `.secrets/`; tests use temp ledgers; no git writes; ignored `*.local.yaml` are not edited.
- **What must not be repeated:** do not restore a source ceiling constant, do not change the USD guard or the Claude retry literals (314(3)), do not re-research decision 296a.

### Research required before code

None external: project-owned settings, ledger and pipeline code. Read each clamp site and its consumers; record file:line evidence (table below).

### Configuration impact

Required profile fields added or de-clamped (details in the audit): `claude.escalation.budget.max_calls_per_key_per_day`; `claude.ledger.escalation_window_seconds`; `editor.gemini.max_calls_per_run` (required, no default); `requirement_planner.gemini_reference_evidence_logical_call_limit`; `count_reseed.max_seed_draws`. Source `le=` clamps removed from Claude job/success/error ceilings, VLM diagnostic `max_paid_calls`, the planner limit, count reseed rounds/candidates and WP8 deadline/slowdown. Gemini ledger role limits are keyword-only with no default.

## Completion report

**Result (attempt 1):** see commit 73582941: `max_calls_per_key_per_day` required (`StrictInt ge=1`, no upper literal); `max_calls_per_day` must not exceed it; per-job cap and USD guard untouched.

**Result (attempt 2), per N088 item:**

- **Claude job/success/error ceilings:** `max_calls_per_job`, `max_successful_calls`, `max_api_errors` keep their required profile fields and `ge=1`; the source `le=` clamps and their constants are removed. Cross-field checks stay (job <= share <= per-key ceiling; successes and errors fit).
- **Claude day window:** `CLAUDE_ESCALATION_DAY_SECONDS` removed; new required `claude.ledger.escalation_window_seconds` (`StrictInt ge=1 le=2**62`) = 86400 in the five Claude-ledger profiles. `claude_call_ledger.py` uses it at both window sites.
- **`VLM_DIAGNOSTIC_PAID_CALL_CEILING`:** removed; `max_paid_calls` is `ge=1, le=GEMINI_CALL_LIMIT_SANITY_BOUND`.
- **Gemini call limits 5/6/12/6/25:** the constants and the ledger defaults are removed. `GeminiCallLedger(image_edit_limit=, planner_limit=)` are keyword-only `int | None` without defaults; `None` keeps the role refused ("no configured limit"). `GeminiEditorSettings.max_calls_per_run` is required (`ge=1`, sanity bound). The planner limit `le=12` is dropped; the hidden reference-evidence number 6 is the new required `requirement_planner.gemini_reference_evidence_logical_call_limit` (20 profiles = 6). `gemini_smoke.py` and `gemini_reference_smoke.py` schemas use the sanity bound instead of their own `le=`; `requirement_runtime.py` fallback now reads the configured limit. The scripts (`wp9_gemini_diagnostic.py`) pass the limits explicitly.
- **`CorrectionCloudBudgetSettings` `Literal[1]`:** KEPT as `protocol-bound` (deviation for the PM): `max_planner_logical_calls` and `max_editor_logical_calls` are enforced as exactly one by the routes (`gemini_correction_route.py:270`, `openai_images_correction_route.py:465`, `candidate_coordinator.py:376`, `correction_runtime.py:190`); a larger configurable value would be a knob without a consumer. A comment states this. `max_safe_transport_attempts le=3` and `retry_ambiguous_outcomes: Literal[False]` unchanged.
- **Count reseed:** `max_rounds` and `candidates_per_round` are `ge=1, le=MAX_CANDIDATES_PER_JOB` (10,000, the request-parser index space); `_NEW_SEED_DRAWS = 8` is replaced by the required `count_reseed.max_seed_draws` (same bounds), passed to `_reseed_first_seed`. No committed profile enables `count_reseed`; the commented example in `evaluation/r3-gen-8gb.example.yaml` gained `max_seed_draws: 8`.
- **WP8:** `MAX_GENERATION_TIMEOUT_SECONDS` and `MAX_STEP_SLOWDOWN_FACTOR` removed. The deadline is bounded by `MAX_RUNTIME_SECONDS` (one week); slowdown must be finite and `> 1.0`; `WatchdogEvidence` applies the same check. `wp8.example.yaml` already carried 900.0 / 3.0.

**Ledger/hash statement:**

- `ClaudeCallLedger._budget_hash` hashes `ClaudeLedgerSettings`; `escalation_window_seconds` is added to its exclusion set, so the hash input is identical to before and existing `call-ledger.sqlite3` files reopen (`test_driver_switch_preserves_pre_selection_budget_hash_and_history` covers it).
- Gemini role limits are not hash-bound.
- `count_reseed` is optional and omitted from dumps when absent.
- The effective settings dump of a profile gains `escalation_window_seconds` and `gemini_reference_evidence_logical_call_limit`, so a runtime-recomputed profile/config hash changes for profiles carrying them. No committed golden pin failed in the tests run.

**Changes:** source `claude_settings.py`, `claude_call_ledger.py`, `gemini_call_ledger.py`, `config.py`, `generation_pipeline.py`, `generation_registry.py`, `gemini_generator.py`, `gemini_smoke.py`, `gemini_reference_smoke.py`, `requirement_runtime.py`, `wp8_contracts.py`, `scripts/wp9_gemini_diagnostic.py`; 21 committed profiles under `configs/` (list in `git status`); docs `configs/README.md` (count_reseed row, `max_paid_calls`, Claude job-cap text, new "Budget clamps are profile values" paragraph), `scripts/README.md`, `docs/generation-pipeline.md`, `tasks/REQUIREMENTS.md` R-254 (widened); about 30 test files (132 `GeminiCallLedger(` calls got explicit limits through an AST script; new refusal/override tests in `test_config.py`, `test_claude_escalation.py`, `test_claude_call_ledger.py`, `test_gemini_call_ledger.py`, `test_generation_count_reseed.py`, `test_wp8_contracts.py`, `test_vlm_diagnostic_config.py`).

**Checks:**

- pytest, canonical `.venv`: WP8 set (`test_wp8_contracts`, `_live`, `_live_runtime`, `_evaluation`) 536 passed; related set (config, generation_pipeline_runtime, count_reseed, claude_config/escalation, haiku_escalation, claude_call_ledger, gemini_call_ledger, vlm_diagnostic*, requirement_runtime, gemini_reference_smoke, gemini_generator) 1349 passed, 1 skipped (directory symlinks unavailable), 1 failed (`test_config` planner test, 13 now valid), fixed and the 9 selected `test_config` tests rechecked: passed; earlier wp9 script 62 passed; earlier combined run 1725 passed.
- About 13 of the focused runs called pytest directly instead of through `tools/agent-workflow/test_slot.py` (21 runs used the limiter); all at `-n` <= 2 or single process.
- One flaky Windows `PermissionError` on teardown of `test_concurrent_admissions_are_distinct` (sqlite handle); passed on rerun.
- `ruff format --check` and `ruff check` clean, flake8 clean, mypy win32 and linux "no issues" on the 12 changed source files (run on `.py` only; one earlier run that included a `.md` file gave a bogus E999 and was discarded). Tests are outside the mypy gate.

**Mutants (scratch copy, cwd = scratch, focused tests, limiter):** 8 run, 8 killed. M1 drop `escalation_window_seconds` from the `_budget_hash` exclusion; M2 hardcode 86_400 in the window; M3 remove the Gemini `_validate_limit` upper bound; M4 WP8 slowdown `>` to `>=`; M5 `range(max_draws)` to `range(8)`; M6 `requirement_runtime` fallback hardcoded 5; M7 `max_rounds` `le` plus 1; M8 `max_calls_per_run` `ge=0`. A ninth attempt was a typo in my helper (assertion before any write), not a mutant. Attempt 1 mutants are in commit 73582941.

**Not run:** full suite and CI (CI is canonical), live or paid calls, GPU, Linux pytest (mypy linux only).

**Open points for the PM:**

1. Ignored `*.local.yaml` (none exist in the worktree; the main checkout `configs/` holds about 150, e.g. `claude-vlm.local.yaml`, `evaluation/{b3-*,d2-reference,r1-*,r2-*,r3-e2e-*,r3-gen-8gb*-e2e*,wp8*,wp9*,wp10*,wp13*,zz-2bdec-*}.local.yaml`). I did not determine which hold which block; grep them. A file with a `claude.ledger` or escalation block needs `escalation_window_seconds: 86400`; a `requirement_planner` Gemini block needs `gemini_reference_evidence_logical_call_limit: 6`; `editor.gemini` needs `max_calls_per_run`; `count_reseed` needs `max_seed_draws`.
2. Deviation: `Literal[1]` cloud logical-call counts kept (protocol-bound, above).
3. Residual clamps outside the G2 list, left as is: `max_safe_transport_attempts le=3`, `window_jobs 2..100`, `repair_attempts le=1`.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Where is each clamp read? | `rg` for the constants over src, tests, configs, docs, scripts | raw | sites listed in the audit; remaining hits are historical task files | code inspection |
| Are the budgets in a ledger hash? | `claude_call_ledger.py::_budget_hash` | raw | hashes `ClaudeLedgerSettings` only; window field excluded explicitly; no escalation field | code inspection + legacy-hash test |
| Are Gemini role limits hash-bound? | `gemini_call_ledger.py` | raw | no; a `None` limit refuses the role | code inspection + test |
| Can cloud logical-call counts exceed 1? | `gemini_correction_route.py:270`, `openai_images_correction_route.py:465`, `candidate_coordinator.py:376`, `correction_runtime.py:190` | raw | each executes and enforces exactly one logical call | code inspection |
| Is the reseed draw loop bounded? | `generation_pipeline.py::_reseed_first_seed` | raw | loops `range(max_draws)` inside the deadline share; `MAX_CANDIDATES_PER_JOB` caps the index space | code inspection + scripted test |
| WP8 profile values | `configs/evaluation/wp8.example.yaml` | raw | already 900.0 / 3.0 | code inspection |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Per-key rolling-24 h call ceiling | `claude.escalation.budget.max_calls_per_key_per_day` | `StrictInt ge=1`, required, at least the share | 6 profiles = 25 | `test_escalation_value_override_and_refusal[budget.max_calls_per_key_per_day]` (60; refuses 0, -1, 14, True, "25", 25.0); `test_per_key_day_ceiling_is_required_and_bounds_the_share`; 60-call ledger test refuses call 61 | configurable |
| Host share of the ceiling | `claude.escalation.budget.max_calls_per_day` | `ge=1`, `<=` ceiling, `>=` per-job cap | 15 / 10 | `[budget.max_calls_per_day]` (12; refuses 2, 26) | configurable |
| Claude per-job / success / error ceilings | `max_calls_per_job`, `max_successful_calls`, `max_api_errors` | `ge=1` plus cross-field; source `le=` removed | existing profile values | `test_claude_escalation.py` value-override and refusal rows | configurable |
| Claude rolling window (was `CLAUDE_ESCALATION_DAY_SECONDS`) | `claude.ledger.escalation_window_seconds` | `StrictInt ge=1 le=2**62`, required, excluded from `_budget_hash` | 5 profiles = 86400 | `test_claude_config.py` value row (3600; refuses 0); `test_configured_window_length_replaces_the_24_hour_default`, `test_window_length_is_required_and_refuses_invalid_values` and `test_driver_switch_preserves_pre_selection_budget_hash_and_history` (legacy hash without the window field) in `test_claude_escalation.py` / `test_claude_call_ledger.py` | configurable; `2**62` protocol-bound (SQLite integer range) |
| `VLM_DIAGNOSTIC_PAID_CALL_CEILING` | `vlm_diagnostic.max_paid_calls` | `ge=1, le=sanity bound` | existing | `test_vlm_diagnostic_config.py`, `test_wp9_diagnostic_script.py` (0 and sanity+1 refused, non-default loads) | configurable |
| Gemini image-edit limit (was 5, constructor default) | `GeminiCallLedger(image_edit_limit=)` from `editor.gemini.max_calls_per_run` | required, `ge=1`, `<=` sanity bound | profiles with `editor.gemini` | `test_gemini_image_edit_ceiling_is_a_required_profile_value`, `test_gemini_call_ledger.py` | configurable |
| Gemini planner limit (was 6, `le=12`) | `requirement_planner` Gemini call budget | `ge=1`, `<=` sanity bound | existing | `test_config.py` planner test (limit 40 loads; sanity+1 refused) | configurable |
| Gemini reference-evidence logical calls (hidden 6, fallback in `requirement_runtime.py`) | `requirement_planner.gemini_reference_evidence_logical_call_limit` | required, `ge=1`, sanity bound | 20 profiles = 6 | missing / invalid / override checks in `test_config.py`; `test_requirement_runtime.py` | configurable |
| Gemini smoke `le=` limits | smoke schemas in `gemini_smoke.py`, `gemini_reference_smoke.py` | sanity bound | n/a | `test_gemini_smoke.py`, `test_gemini_reference_smoke.py` | protocol-bound |
| `GEMINI_CALL_LIMIT_SANITY_BOUND = 1_000` | `gemini_call_ledger.py` | upper bound for all Gemini limits | n/a | refusal at sanity+1 | protocol-bound (ledger schema and report parser) |
| `CorrectionCloudBudgetSettings` logical-call counts | `max_planner_logical_calls`, `max_editor_logical_calls` | `Literal[1]` | existing | existing refusal tests | protocol-bound (routes enforce exactly one) |
| `max_safe_transport_attempts le=3` | correction cloud budget | `le=3` | existing | unchanged | safety-bound (out of G2 list; flagged residual) |
| `retry_ambiguous_outcomes` | correction cloud budget | `Literal[False]` | existing | unchanged | safety-bound |
| Claude `sdk_max_retries` 0, `max_attempts_per_call` 1 | claude settings | `Literal[0]`, `Literal[1]` | existing | unchanged | safety-bound (decision 314(3)) |
| Count reseed rounds / candidates per round | `count_reseed.max_rounds`, `candidates_per_round` | `ge=1, le=MAX_CANDIDATES_PER_JOB` | commented example | `test_generation_count_reseed.py` (overrides, 0 and cap+1 refused) | configurable; cap protocol-bound |
| Reseed seed draws (was `_NEW_SEED_DRAWS = 8`) | `count_reseed.max_seed_draws` | required, `ge=1, le=MAX_CANDIDATES_PER_JOB` | example = 8 | missing / invalid / override and scripted draw-budget test | configurable |
| `MAX_CANDIDATES_PER_JOB` 10**4 | `config.py` import | request-parser index space | n/a | n/a | protocol-bound |
| WP8 generation timeout (was `MAX_GENERATION_TIMEOUT_SECONDS` 900) | WP8 profile deadline | `gt 0`, `<= MAX_RUNTIME_SECONDS` | `wp8.example.yaml` = 900.0 | `test_wp8_contracts.py` (901 s loads; over a week refused) | configurable |
| WP8 step slowdown (was `MAX_STEP_SLOWDOWN_FACTOR` 3.0) | WP8 profile and `WatchdogEvidence` | finite and `> 1.0` | `wp8.example.yaml` = 3.0 | `test_wp8_contracts.py` (3.5 loads; 1.0, nan, inf refused) | configurable; `> 1.0` protocol-bound (semantics) |
| `MAX_RUNTIME_SECONDS` one week | `wp8_contracts.py` | absolute upper bound | n/a | refusal row | protocol-bound |
| Smoke matrix minimum of 2 cases | `gemini_smoke.py` | `>= 2` | n/a | `test_gemini_smoke.py` | protocol-bound |
| Literal numbers in tests | tests | n/a | n/a | n/a | test-only |

## Handoff

- **Current status:** attempt 2 implemented, self-reviewed, focused tests green, 8/8 mutants killed; review pending (Opus + Gemini). Nothing committed in attempt 2 (PM commits). `.tmp/` holds only `haiku` (not mine) and `pm-state` (limiter state).
- **What was already done:** attempt 1 (commit 73582941); attempt 2 source, 21 profiles, tests, docs, R-254 widened, audit, mutants, scratch removed.
- **What the next agent must do:** review the delta; the PM updates ignored `*.local.yaml` (open point 1), decides on the `Literal[1]` deviation and the residual clamps (points 2-3), runs CI for the full suite and Linux, commits, and records the decision.
- **What must not be repeated:** do not restore source ceiling constants, do not add the new fields to `_budget_hash`, and do not rerun the mutants unless the validators change.

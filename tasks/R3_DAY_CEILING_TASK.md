# R3-DAY-CEILING: configurable Claude escalation per-key day ceiling

## Task brief

- **Task name:** R3-DAY-CEILING (decision 312c; requirement R-254, new; related R-093, decision 236/296a).
- **Responsible role:** implementer `sonnet-day-ceiling`.
- **Task difficulty and assigned model:** medium, budget guard (spend authorization) - Claude Code CLI worker, Claude Sonnet 5.5 (`sonnet-implementer-high` profile). Review: Opus + Gemini.
- **Reasoning effort and reason:** high; a spend guard must stay fail-closed.
- **Preloaded skills:** none.
- **Objective:** the user's words (2026-10-14): "làm config giới hạn ngày luôn"; earlier "tui nghĩ hằng số này dc config thì ok nha nhưng 25 thì ok". Today the per-key rolling-24 h limit is the source constant `CLAUDE_ESCALATION_DAY_CEILING = 25` (`src/image_correction/claude_settings.py:40-42`), and `ClaudeEscalationBudget.max_calls_per_day` is `Field(le=CLAUDE_ESCALATION_DAY_CEILING)` (line 278). Raising it needed a source edit. Make the per-key ceiling a validated configuration value, with 25 in every committed profile.
- **Current status:** not started. Branch `r3-day-ceiling-20261014` from `a93fc227`, worktree `.tmp/worktrees/r3-day-ceiling`.
- **What was already done:** nothing in code. On 2026-10-14 the PM raised the constant locally for one user-approved evaluation run and reverted it (decision 312b); do not repeat that.
- **Scope and affected files:**
  - `src/image_correction/claude_settings.py`: add an explicit, required budget field for the per-key day ceiling (suggested name `max_calls_per_key_per_day`; pick a clear name and document it). `max_calls_per_day` (this host's share) must be `<=` it; per-job cap `<=` the share (existing). Keep an absolute upper bound as a `protocol-bound`/`safety-bound` literal only if you can justify it (for example the ledger schema or a sane parser limit); classify it. No hidden default: a profile that omits the new field fails with a clear error.
  - Every place that reads `CLAUDE_ESCALATION_DAY_CEILING` (settings, tests `test_claude_escalation.py:52,470-471`, `test_haiku_escalation.py:34,552,654`) and anything else you find (`rg CLAUDE_ESCALATION_DAY_CEILING`, ledger, USD budget, doctor, docs).
  - Committed profiles that set `max_calls_per_day` (all get the new field = 25): `configs/claude-vlm.example.yaml`, `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/evaluation/r3-gen-8gb-correction.example.yaml`, `configs/evaluation/r3-gen-8gb.example.yaml`, `configs/overlays/claude-escalation.example.yaml`, plus any other committed profile with a `claude.escalation.budget` block. Do NOT edit ignored `*.local.yaml` files; list them in the handoff for the PM.
  - Check whether the escalation budget is part of any ledger/budget hash (`claude_call_ledger.py::_budget_hash`, `claude_usd_budget.py`, golden pins under `tests/`): if adding a field changes a pinned hash or a ledger meta binding, state exactly what changes and whether an existing ledger file (`runs/claude-provider/call-ledger.sqlite3`) would be refused after the change. An existing ledger must keep working, or report the blocker before code.
  - Docs: the owning doc for the Claude escalation budget (find it: `docs/` and `configs/` comments), `tasks/REQUIREMENTS.md` add row R-254 in the existing format with the user's words above (allowed edit), `docs/note/` only if you research something new.
- **Expected output:** code, tests, profile edits, docs; this task file filled in (completion report, research evidence, configuration audit, handoff).
- **Acceptance criteria:**
  1. The per-key day ceiling is a required, validated config value; committed profiles set 25; behaviour with 25 is unchanged (existing tests pass).
  2. `max_calls_per_day > ceiling` is refused at load with a clear message; ceiling `< 1` refused; a non-default override (for example ceiling 60, share 60) loads and the ledger admits up to it (CPU test with the existing ledger test doubles), and refuses call 61.
  3. A profile without the field is refused (no silent default).
  4. The comment at `claude_settings.py:36-37` ("raising a cap needs the user's instruction, never a profile edit alone") is updated truthfully: the ceiling is now the user's configured value.
  5. Ruff format/check, flake8, mypy (win32 and linux) clean on changed files; targeted mutants (3-6) on the new validation lines.
- **Constraints and security cautions:** no provider/network calls, no paid calls, no GPU; never read `.secrets/`; never touch the real ledger file (tests use temp ledgers under `<worktree>/.tmp/r3-day-ceiling/`). No git writes.
- **What must not be repeated:** do not change the per-job ceiling (3) or the USD guard; do not re-research decision 296a (it is the user's own 25 per key).

### Research required before code

None external: project-owned settings and ledger code. Read `claude_settings.py`, `claude_call_ledger.py` (day count, `_budget_hash`), `claude_usd_budget.py`, `claude_escalation.py`, and the tests named above; record file:line evidence.

### Configuration impact

New required field under `claude.escalation.budget` (per-key rolling-24 h ceiling), schema in `claude_settings.py`, profiles listed above; `max_calls_per_day` validation changes from a source bound to the configured bound.

## Completion report

**Result:** the per-key day ceiling is now required configuration `claude.escalation.budget.max_calls_per_key_per_day` (`StrictInt`, `ge=1`, no default, no upper literal). `CLAUDE_ESCALATION_DAY_CEILING` is removed from source. `max_calls_per_day` (host share) is `ge=1` and refused above the ceiling (`job_fits_day`: "per-day share cannot exceed the per-key day ceiling"); per-job cap (3) and the USD guard are untouched. Comment at `claude_settings.py:36-39` rewritten (per-job cap stays the user's source cap; the day ceiling is the configured value). A missing field is refused by the existing `explicit_profile` validator ("must declare every setting explicitly").

**Changes:** `src/image_correction/claude_settings.py`; six profiles (`claude-vlm.example`, `dev`, `linux-h200`, `overlays/claude-escalation.example`, `evaluation/r3-gen-8gb-correction.example`, `evaluation/r3-gen-8gb.example`) get `max_calls_per_key_per_day: 25`; tests `test_claude_escalation.py` (VALUE_ROWS override/refusal row, required-field and share-over-ceiling test, 60-call ledger test that refuses call 61 and reopens under ceiling 25, committed-profile ceiling = 25, overlay) and `test_haiku_escalation.py` (constant import removed, ceilings read from profiles); docs `configs/README.md`, `docs/generation-pipeline.md`, `tasks/REQUIREMENTS.md` R-254. `docs/note/` untouched; N070 and older task files keep their historical "20" wording.

**Ledger/hash:** `ClaudeCallLedger._budget_hash` (`claude_call_ledger.py:246-257`) hashes `ClaudeLedgerSettings` only (path, driver and timeout excluded), not `ClaudeEscalationBudget`. No pinned hash or ledger meta binding changes; an existing `runs/claude-provider/call-ledger.sqlite3` is not refused (the 60-call test reopens the same file under the default settings). `claude_usd_budget.py` and `reserve_escalation` read only `max_calls_per_day`, so enforcement is unchanged.

**Checks (all run once):** pytest (slot limiter, `-n 2`) `test_claude_escalation` + `test_haiku_escalation` + `test_claude_usd_budget`: 294 passed before the last test additions, `test_claude_escalation` 123 passed after; 13 other Claude/config/generation test files: 801 passed. `ruff format --check`: "3 files already formatted"; `ruff check`: "All checks passed!"; flake8: no output; mypy `claude_settings.py` win32 and linux: "Success: no issues found in 1 source file". mypy on the two test files reports pre-existing union-attr errors (72 lines in those files, tests are outside the mypy gate); I did not triage them against my lines. Full suite: `not_run` (CI is canonical).

**Mutants (scratch copy, focused tests):** M1 `>` to `>=` in share check: killed; M3 share check removed: killed; M4 `dev.yaml` ceiling 26: killed (profile ceiling pin); M5 overlay ceiling 24: killed; M2 ceiling `ge=1` to `ge=0`: survived, equivalent (a ceiling below the share, which is at least 1, is already refused by the share check). M1/M3 ran with cwd at the worktree (configs from the original), source from the mutant; valid because they mutate source only.

**Not run:** live or paid calls, GPU, full suite, CI. Ignored `*.local.yaml`: none found in the worktree (the main checkout may hold `configs/evaluation/*.local.yaml` such as `r3-gen-8gb-e2e.local.yaml`; they need the new field before they load, PM to edit).

**Open question:** I set no absolute upper bound on the ceiling (nothing in the ledger or SQLite limits it; the USD guard is the independent spend cap). Say if you want a sanity bound, as Gemini uses `GEMINI_CALL_BUDGET_SANITY_BOUND`.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Where is the ceiling read? | `rg CLAUDE_ESCALATION_DAY_CEILING` over src, tests, configs, docs | raw | `claude_settings.py:42,278` and the two test files only; other hits are historical task files | code inspection |
| Is the escalation budget in a ledger hash? | `claude_call_ledger.py:246-257` | raw | `_budget_hash` dumps `ClaudeLedgerSettings`; no escalation field | code inspection |
| What enforces the day count? | `claude_call_ledger.py:396-410` | raw | compares `day_spent` with `max_calls_per_day` and `errors_held` with `max_api_errors` (in-flight rows count toward the error stop, so the test settles each call) | code inspection |
| Does a missing field fail? | `claude_settings.py:73-81`, new test | raw + test | `explicit_profile` rejects any absent field | code + test |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Per-key rolling-24 h call ceiling | `claude.escalation.budget.max_calls_per_key_per_day` | `StrictInt ge=1`, required, at least the share | 6 committed profiles = 25 | `test_escalation_value_override_and_refusal[budget.max_calls_per_key_per_day]` (60; refuses 0, -1, 14, True, "25", 25.0); `test_per_key_day_ceiling_is_required_and_bounds_the_share`; `test_ledger_admits_up_to_a_raised_per_key_ceiling_and_refuses_the_next` | configurable |
| Host share of the ceiling | `claude.escalation.budget.max_calls_per_day` | `ge=1`, `<=` ceiling, `>=` per-job cap | 15 / 10 | `[budget.max_calls_per_day]` (12; refuses 2, 26); `test_host_day_shares_fit_the_per_key_cap` | configurable |
| Per-job cap 3 | `max_calls_per_job` | `le=CLAUDE_ESCALATION_JOB_CEILING` | 3 | unchanged (`test_haiku_only_and_cross_field_refusals`) | safety-bound |
| `CLAUDE_ESCALATION_DAY_SECONDS` 86400 | source | n/a | n/a | unchanged | safety-bound (rolling 24 h) |
| Literal `25` in tests | tests | n/a | n/a | n/a | test-only |

## Handoff

- **Current status:** implemented, self-reviewed, tests green; review pending (Opus + Gemini). Nothing committed (PM commits).
- **What was already done:** schema, six profiles, tests, docs, R-254, five mutants, scratch removed.
- **What the next agent must do:** review the delta; PM adds `max_calls_per_key_per_day: 25` to any ignored `*.local.yaml` with a `claude.escalation.budget` block, answers the upper-bound question, commits, and records the decision.
- **What must not be repeated:** do not restore the source constant, change the per-job cap or USD guard, or rerun the mutants unless the validators change.

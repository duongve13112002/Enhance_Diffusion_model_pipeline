> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DOCS-LEAN, attempt 1

Agent `sonnet-docslean` (Developer/BA, Sonnet 5.5, medium). Documentation only; decisions 165 and 263. **Configuration impact: None** (no runtime code, config or defaults changed). User request (2026-10-11): CLAUDE.md, AGENTS.md and memory must stay lean; explain why they grew, record it and fix it.

## Why each file grew (measured)

| File | Measured | Cause |
|---|---|---|
| CLAUDE.md = AGENTS.md | 30,664 vs "about 30K"; obsolete R2 push-hold text, a stale "Claude-minimal" default, repeated CI and review wording | Rules appended per decision; budget was approximate |
| STATUS.md | 69,551; 149 lines, avg 466, max 1,282 chars | Budget counted lines (300), so long rows passed; closed history kept inline |
| LESSONS_LEARNED.md | 164,772; 70 entries, one of 67,275 and one of 7,201 | No budget; dated narrative appended, never archived |
| DECISIONS_INDEX.md | 92,727; 265 rows, 82 over 300 chars, max 1,245 | No budget; rule cells carried full provenance prose |
| PM_POLICY.md | 23,847; about 6.3K superseded modes and review tables | Superseded modes (209, 172, 168) never archived |
| PROJECT_CONTEXT.md | 4,944 but stale (user away, CI 90 min, Codex) | Not refreshed after R3 freeze |

Root causes: line budgets instead of characters; no budget for three files; history appended, not archived; no automatic check. Fix: character budgets in `tools/agent-workflow/doc_budgets.json`, checked by `session_context.py` (decision 263); LESSONS entry "live documents grew far past their budgets".

## Sizes (characters)

| File | Before | After | Budget |
|---|---|---|---|
| CLAUDE.md = AGENTS.md | 30,664 | 29,967 | 30,000 |
| tasks/STATUS.md | 69,551 | 8,582 | 20,000 |
| tasks/PM_POLICY.md | 23,847 | 19,204 | 20,000 |
| tasks/LESSONS_LEARNED.md | 164,772 | 27,106 | 30,000 |
| tasks/DECISIONS_INDEX.md | 92,727 | 59,714 | 60,000 |
| tasks/PROJECT_CONTEXT.md | 4,944 | 6,183 | 12,000 (refreshed) |

## Archives (verbatim, `tasks/archive/`, suffix 20261011)

`STATUS-to-`, `DECISIONS_INDEX-full-to-` (full original; condensed rows link here), `PROJECT_CONTEXT-to-`, `LESSONS_LEARNED-entries-to-` (74 moved entries + original intro line), `PM_POLICY-superseded-modes-to-` (old lines 85-127, 129-138), `CLAUDE-to-` (full original).

## Checks (`.tmp/docslean/verify.py`, removed after handoff)

| File | Removed lines | Found in archive | Missing |
|---|---|---|---|
| STATUS | 143 | 143 | 0 |
| DECISIONS_INDEX | 168 | 168 | 0 |
| PROJECT_CONTEXT | 14 | 14 | 0 |
| LESSONS | 883 | 882 | 1 (intro line 3, deliberately rewritten; original quoted in the archive) |
| PM_POLICY | 38 | 36 | 2 (release line 0.22 -> 0.23; "Stricter than Claude-light mode" -> "the archived Claude-light mode"); originals in git HEAD |
| CLAUDE.md | 22 | 22 | 0 (against `CLAUDE-to-20261011.md`) |

- `CLAUDE.md` == `AGENTS.md`: byte-identical (compared).
- Relative links: none broken, except `R3_DOCS_LEAN_TASK.md` (this file, now present).
- STATUS references to `R3_KNOWLEDGE_IMPORT_TASK.md` and `R3_PLANNER_CONTRACT_DESIGN.md` are plain code text (files live in other worktrees), not links.

## Rules moved or condensed

| Rule | Where now |
|---|---|
| Superseded PM modes (Claude+Gemini 209, Claude-minimal 172, Claude-light 168) and old review tables | `archive/PM_POLICY-superseded-modes-to-20261011.md`; current mode in PM_POLICY (Sonnet-first, 213, 232, 233) |
| Review principles, quota (110), reviewer out of quota (111, 243), PM economy (101) | PM_POLICY "Independent review routing, quota and PM economy" (kept) |
| CLAUDE.md section 13 "Default: Claude-minimal (172)" | Replaced by "Sonnet-first with CLI workers (213, 232, 233)": **stale-text fix**, flagged for review |
| CLAUDE.md section 13 CI paragraph (R2 push-hold) | Rewritten to the decision 258 go-ahead rule and R3 single merge (166, 260): **consistency change** |
| Section 9 "Closed history archived verbatim" | Merged into the token-economy bullet (link kept) |
| Token-economy budgets | Point to `doc_budgets.json`, characters (263) |
| Sections 4, 5, 6, 8, 9, 11, 13 wording | Shortened in place, no rule dropped (diff: `git diff HEAD -- CLAUDE.md`) |
| DECISIONS_INDEX long rule cells (138) | First clause + link to the full archive; **readers needing full text must open the archive** |
| LESSONS entries (74) | Archive file; digest and 5 recent entries kept |

## Tests

`pytest -q -n 2` via `test_slot.py`, basetemp under `.tmp/docslean/`, on the 8 files found by the `rg` pattern (session_context, b3_cluster_smoke, editor_process, flux2_private_http, gemini_reference_smoke, three generation config tests): **930 passed, 19 skipped** (worktree has no own `.venv`, no procfs). Ruff/mypy: not applicable (no code).

## not_run

Full suite (CI is canonical); `session_context.py` live hook run at a PM session start; Ubuntu run of the doc tests.

## Handoff

- **Current status:** all six files at or under budget; verification clean; uncommitted (the PM commits).
- **What was already done:** condensation, archives, decision 263, LESSONS entry, STATUS and PROJECT_CONTEXT refresh from the plan audit and PM note; the four step-3 items marked "not started, PM decision pending user review: do or defer".
- **What the next agent must do:** PM reviews the two flagged consistency changes in CLAUDE.md section 13, commits, and refreshes the stale IMPLEMENTATION_PLAN and REQUIREMENTS status (PM-owned, untouched). Verify the GEN-RESUME A2-1 residual (INT-FIX6 says fixed).
- **What must not be repeated:** line-count budgets; appending dated narrative to live files; re-condensing DECISIONS_INDEX cells (read the archive for full text).

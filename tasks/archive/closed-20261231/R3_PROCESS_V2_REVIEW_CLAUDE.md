> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PROCESS-V2 review (Claude) — `opus-process-v2-rev`

Reviewer: Claude Opus 5.5, effort high, fresh, read-only. Scope: `git diff 6dbef73d 161de04f` (27 files). Decisions 112, 165, 336, 337(3).

## Step 0

### Unknowns and failure modes

1. A "merge/move" that silently drops a condition, number or modal ("must"/"never") from a rule (P1 per brief).
2. Archive not verbatim (whitespace or partial copy), so a removed line cannot be recovered.
3. Rows marked cut/proposed applied anyway (C4, C11, C19, C23, C24, C39, C41, A16).
4. Decision 336 wording drift: "never block" exception too broad; fix-round cap conflicting with decision 130 or the PM_POLICY ladder; read-only roles told to stop.
5. Mechanics: AGENTS != CLAUDE, CI-asserted headings gone, budget overflow, double quote in Gemini line, frontmatter change, broken links.

### Questions

None blocking; read-only role continues (decision 336).

### Plan

1. Read the diff per file; for each removed line, locate it in the archive (`grep -F`) and the surviving owner.
2. Read PM_WORKFLOW_RULES, PM_POLICY, footer, template, CLAUDE sections 2/5/13 for 336 content and contradictions.
3. Mechanical checks by a scratch script (budgets, cmp, headings, frontmatter, links); hook tests once through `test_slot.py`.
4. Finish line: findings table, coverage table, verdict in this file.

## Findings

### P1-1 — Row F9 "move" drops the refusal-test requirement (weakened rule, decision 165)

- **Where:** `tasks/AGENT_BRIEF_FOOTER.md:15`.
- **Old (archive `tasks/archive/AGENT_BRIEF_FOOTER-to-20261015.md`, rule 9):** "no hardcoded deployment/user choice; each new or changed setting is validated, in the example/profile, with **override and refusal tests**; classify every retained literal."
- **New:** "CLAUDE.md section 5 and the template's audit."
- **The surviving owners are weaker:**
  - `CLAUDE.md:46` requires only "a non-default override test";
  - `tasks/AGENT_TASK_TEMPLATE.md:66,70` requires a "Non-default override **or** failure test";
  - `.claude/skills/config-audit/SKILL.md:34` also says "**or** a test that an invalid value fails".
- **Origin of the old wording:** footer rule 9 carried "and refusal" since R3-DOCS-LEAN2 (`git log -G"refusal tests"`: 01b9f298 onward). No live file keeps the conjunction.
- **Concrete wrong result:** a worker adds a profile field with an override test but no test that a missing or invalid value is refused (decision 315: "missing fields refused"). Under the old footer that fails the handoff. Under the new links it passes every live gate.
- **Proposal row F9 is wrong:** it says the old text "restated CLAUDE.md section 5". That is untrue for "refusal".
- **Evidence:** `reasoned`, from full-text reads of all three owners plus `grep -i refus` over CLAUDE.md, the template and the skill.
- **Minimal fix:** in `CLAUDE.md:46`, change "and a non-default override test" to "a non-default override test and a refusal test". Apply it to AGENTS.md too: 25,566 of 27,000 characters, so it fits. Then fix the F9 reason. Alternatively, append "; override and refusal tests" to footer 9 (3,949 + about 30 characters, under 4,000).

### P2-1 — New PM_WORKFLOW_RULES section scopes unrelated rules to "tasks briefed after" decision 336

- **Where:** `tasks/PM_WORKFLOW_RULES.md:11`.
- **What changed:** the heading `## Plan gate and fix-round cap (decision 336; tasks briefed after it)` was inserted in the middle of the preamble bullet list. The old bullets at lines 17-20 now sit under it:
  - the PM procedure for single-pass review (112);
  - the 130 acceptance after two rounds;
  - the verbatim LESSONS rule "never `git add`/`git commit` while `MERGE_HEAD` is staged".
- **Old:** these were top-level preamble bullets with no scope qualifier.
- **Wrong result:** read literally, a PM integrating a running pre-336 task (decision 336(5): "running ones finish as they are") finds the MERGE_HEAD safety rule and the 112/130 procedures inside a section that applies only to tasks briefed after 336. That narrows the scope of the rules. The text is intact, so this is P2, not P1.
- **Evidence:** `reproduced` by reading `PM_WORKFLOW_RULES.md:9-20`.
- **Minimal fix:** move lines 11-15 below line 20, just before the `## Moved verbatim from CLAUDE.md` heading.

### P3 (non-blocking)

1. **Restated, not linked (decision 165):**
   - `PM_POLICY.md:20` restates who reads plans and the cap, although the plan said "one-line link ... with no restated text".
   - `PM_WORKFLOW_RULES.md:9` repeats line 7 ("full suite once at code freeze").
   - The cap is now worded in four places (CLAUDE 13, PM_POLICY, PM_WORKFLOW_RULES, agent-workflow). They agree today, but they can drift.
2. **"Tier attempt budgets ... stay as tighter limits inside the cap" (`PM_WORKFLOW_RULES.md:15`) is inaccurate.** The budgets of 3, 4 and 2 attempts are looser than 3 rounds in total. One consequence, consistent with 336(3) but unstated: from tier 2, Opus gets at most one round and tier 4 (Fable) is unreachable.
3. **Fix rounds against 112(4):** a return caused by a first-review miss "never ... consumes an attempt" (112), but it does count as a fix round under the new definition. The PM should say whether review-miss returns count toward the cap.
4. **Gemini one-line form (`AGENT_BRIEF_FOOTER.md:24`):** an implementation job always stops, with no `trivial` exemption. That is stricter than 336(1), but harmless.
5. **Severity scale:** row A6 removed "P0 release blocker to P3 minor" from the 3 reviewer definitions. No live file defines the P0-P3 scale now.
6. **Template:** "Acceptance criteria" is replaced by "Done check ... checkable without the user". A user-judged acceptance item (R3-E2E) has no slot now. The PM assignment list (`PM_WORKFLOW_RULES.md:26`) still names "acceptance".
7. **`PM_WORKFLOW_RULES.md:3`** still says "Moved verbatim from CLAUDE.md" for the whole file, although it now holds new rules.

## Coverage

| Dimension | How checked | Result |
|---|---|---|
| Archives verbatim | Script: each `tasks/archive/*-to-20261015.md` == `git show 6dbef73d:<file>`; each old agent file contained in `agents-to-20261015.md` | All 4 archives equal, all 12 agents archived |
| Removed lines recoverable | Every `-` line of the diff in the 8 edited live paths searched in the archives | 0 missing |
| Applied rows: same strength | C15 vs `PLATFORM_GPU_RULES.md:5-6` + `PM_WORKFLOW_RULES.md:30`; F13 vs `ctx_nudge.py:170-200`; F15 vs CLAUDE L36/L93 and `cli_worker.py:366` (CLAUDE.md stays loaded); A1-A7 vs footer 1/2/7/8, CLAUDE sections 4/6/7/8/13 and launcher deny rules | C15, F13, F15, A1-A5 and A7 hold; **F9 weakened (P1-1)**; A6 lost the scale wording (P3-5) |
| Cut/proposed rows not applied | C4/C11/C19/C23/C24/C39/C41 lines present in CLAUDE.md; A16 frontmatter unchanged | Not applied |
| Decision 336 content | Template header and Step 0, footer line 5, CLAUDE section 2 (Step 0 + exception), section 13 cap, PM_WORKFLOW 11-15, agents | Present. The exception is narrow ("only that task waits"; criteria in PM_WORKFLOW). Read-only roles continue. Gemini Step 0 applies only to implementation jobs |
| 337(3) | `PM_WORKFLOW_RULES.md:9`; target set at `LESSONS_LEARNED.md:27` | Present (duplicate, P3-1) |
| Contradictions | "Never block" vs plan wait; cap vs 130 and the ladder; 111/112/113/120/124/183/263 | No blocking conflict; P3-2 and P3-3 |
| AGENTS == CLAUDE, CI line 190 | `cmp`; local replay of the `cpu-ci.yml:190` assertions | Identical; assertions pass; 13 sections |
| Budgets | Character count vs `doc_budgets.json` | CLAUDE/AGENTS 25,566/27,000; PM_POLICY 13,753/14,500; footer 3,949/4,000; agent-workflow 5,691/6,000 |
| Gemini line | `grep '"'`; `gemini-launch.ps1:14-15` rules | One line, no double quotes; `-Conversation` param exists (`:8`) |
| Agent frontmatter | Script: text between `---` markers old == new | 12/12 unchanged |
| Workflow page | Lifecycle table links; relative-link script over 8 edited files | Links resolve (0 broken); matches the rule files |
| Hook/doc tests | `test_slot.py -- python -m pytest -q -n 2 test_session_context.py test_hook_robustness.py` (origin `<worktree>/src` asserted) | `54 passed in 1.62s` |
| Security/secrets | No `.secrets` access; diff contains no credentials | Clean |

`not_run`:
- CI workflow (runs on a PM push);
- Ruff/mypy (no Python changed);
- mutants (docs only).

Scratch `.tmp/r3-process-v2-rev/` was removed.

## Verdict

**RETURN.**
- One P1 blocks: row F9 lost the "refusal tests" condition.
- One P2: the PM_WORKFLOW_RULES heading placement.

Both fixes are one-line edits. Everything else checked is sound.

## Round 2 (delta re-review of fix round 1, `git diff 161de04f 6fe941df`)

| Check | Evidence | Result |
|---|---|---|
| P1-1 refusal tests | `CLAUDE.md:45` (= AGENTS) "a non-default override test and a refusal test (missing or invalid value refused)"; template column and blocker sentence "both an override test and a refusal test"; `config-audit/SKILL.md` column and step 3 "and a test that a missing or invalid value is refused"; old lines in `tasks/archive/R3_PROCESS_V2-fix1-to-20261015.md` | Fixed, now stronger in all three owners |
| P2-1 heading scope | `PM_WORKFLOW_RULES.md`: the 112/130 bullets and MERGE_HEAD rule now precede `## Plan gate…`; the scoped section holds only the plan-gate bullets | Fixed |
| P3 single cap owner | Number 3, counting and `BLOCKED` only in `PM_WORKFLOW_RULES.md` "Fix-round cap"; CLAUDE 13, PM_POLICY:20 and agent-workflow link to it | Fixed |
| P3 "tighter limits" | Now "still apply, but the cap usually ends a task first: going past tier 3 needs the user's answer". From tier 2 that is Sonnet 3 attempts then Opus 1 attempt, 3 rounds in all; from tier 3 it is the Opus budget of 4 | Fixed, accurate |
| P3 review-miss | "a return caused only by a finding an earlier review missed in unchanged code does not count (decision 112(4))". This matches 112(4) "never … consumes an attempt unless it fails for another reason" ("only") | Fixed, consistent |
| 338: C19 | Line removed from CLAUDE and AGENTS; verbatim in the fix1 archive; proposal row updated | Applied |
| 338: C23 | "Comments: concise English…" still present (1 hit) | Unchanged |
| 338: A16 | Five `description` values say "Inactive since decision 209 (Codex ended, may return)" and keep the Sol/Luna/Astra text. Active routing points to PM_POLICY, whose reviews line 54 is unchanged. The `sonnet-qa-high` text "high-risk work going to opus-qa-high" is now marked inactive, which matches PM_POLICY:54 (sonnet-qa-high plus Gemini for high-risk work), so routing is unchanged | Applied |
| Frontmatter | YAML `safe_load` old vs new per agent: only `description` differs (5 files), 7 files have no change | OK |
| Other rules lost or weakened | Every removed line of the delta is in an archive or is a 336 restatement deduplicated to its owner, which keeps the full text | None |
| Budgets | CLAUDE/AGENTS 25,406/27,000; PM_POLICY 13,536/14,500; footer 3,949/4,000; agent-workflow 5,687/6,000; others within budget | OK |
| AGENTS == CLAUDE, CI line 190 | `cmp`; local replay of the assertions | Identical; pass |
| Hook tests (once) | `test_slot.py -- python -m pytest -q -n 2 test_session_context.py test_hook_robustness.py` (origin `<worktree>/src` asserted) | `54 passed in 1.48s` |

Residual P3 (non-blocking):
- Decision 338 is not yet a row in `tasks/DECISIONS_INDEX.md` (worktree or main). That file is PM-owned, so the PM should add the row at integration.
- Round-1 items P3-4 to P3-7 stay open, as the task file records.

`not_run`: CI (runs on a PM push). Scratch `.tmp/r3-process-v2-rev2/` was removed.

**Verdict round 2: ACCEPT.** No P0-P2 findings remain.

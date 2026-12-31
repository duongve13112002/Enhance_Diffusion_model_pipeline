> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PROCESS-V2 — pre-implementation process and rule pruning (decision 336)

Owner `opus-process-v2` (Claude Opus 5.5, effort high); worktree `.tmp/worktrees/r3-process-v2`, branch `r3-process-v2-20261015` at `6dbef73d`. Docs/process only: Configuration impact `None` (no runtime code, setting or profile changes). Research: project files only (no external API); evidence is the file reads below.

## Step 0

### Facts read (2026-10-14)

| File | Characters (LF, no CRLF) | Budget | Readers that parse it |
|---|---|---|---|
| CLAUDE.md = AGENTS.md | 25,157 | 27,000 | CI `cpu-ci.yml:190`: byte equality, `## Non-negotiable gates`, `**Configuration audit gate.**` |
| tasks/AGENT_TASK_TEMPLATE.md | 2,816 | none | CI `cpu-ci.yml:190`: `### Configuration impact`, `### Configuration audit`; `config-audit` skill step 1 |
| tasks/AGENT_BRIEF_FOOTER.md | 3,855 | 4,000 | none (appended verbatim by the PM) |
| tasks/PM_POLICY.md | 13,429 | 14,500 | none |
| tasks/PM_WORKFLOW_RULES.md | 3,451 | none | none |
| .claude/agents/*.md (12) | 896-2,252 | none | Claude Code frontmatter (`name`, `model`, `effort`, `skills`) |

`hooks/session_context.py` reads only `doc_budgets.json` sizes, the PM note (`## USER AGREEMENTS`, `## NOW`) and `DECISIONS_INDEX.md` rows; no hook parses the files above. No test under `tests/` or `tools/` checks AGENTS==CLAUDE; the only check is CI line 190. Recall (`recall.py search "fix rounds"`) found no earlier ruling on a fix-round cap.

### Unknowns and failure modes

1. **Footer budget:** 145 characters left; a Step 0 rule (about 250) overflows unless other footer text is merged or moved.
2. **AGENTS/CLAUDE drift:** edit once and copy byte-for-byte; check with `cmp` and the CI line-190 assertions.
3. **Contradictions:**
   - The 3-round cap against the PM_POLICY ladder (Sonnet 3, Opus 4, Fable 2 attempts, then `BLOCKED`) and decision 130 (at most two review rounds per attempt chain).
   - The STOP after Step 0 against section 2 (user away: never block).
   - Step 0 against "Research required before code" and the hazard pipeline (decision 213): risk of duplicate pre-code steps (decision 165).
4. **Hooks and CI:** renaming or removing the CI-asserted headings breaks CI. Agent frontmatter must stay intact.
5. **Gemini one-line form:** must stay one line with no double quotes. Gemini review and pre-mortem jobs are single-turn ("finish in this session"), so a STOP may not fit them.
6. **Pruning risk:** a "merge" that is really a cut (a rule left with no owning file) would silently drop a rule. Every merge/move row must name the surviving text's file and line, and the moved text is archived verbatim.
7. **Scope:** `doc_budgets.json`, `DECISIONS_INDEX.md` and `STATUS.md` are not in my allowed list. I will not edit them.

### Questions (ranked by impact)

1. **What is a "fix round", and does the cap replace the ladder?** My proposal: a fix round is one return to a builder after a failed review or verification, counted per task across attempts and tiers. The ladder still picks each round's model. After the third failed round the PM asks the user one question, and the task waits as `BLOCKED`. The tier attempt budgets and decision 130's two-round rule stay as tighter limits inside the cap.
2. **What if a plan needs the user's reading and the user is away?** My proposal: the task waits on that plan (other independent work continues). The PM asks in chat and logs it in STATUS. This would be an exception to section 2's "never block" for plans that touch product semantics, edit permissions or spend.
3. **Do reviewers, scouts, checkers and researchers STOP after Step 0?** My proposal: read-only roles write Step 0 at the top of their report and continue without stopping. Only tasks that change files stop.
4. **The footer has about 145 characters free. Which is acceptable:**
   - (a) I shorten footer rule 9 (Configuration) to a link to CLAUDE.md section 5 plus the template, which is a move; or
   - (b) the PM raises the footer budget in `doc_budgets.json`?
5. **Gemini:** should the one-line form add Step 0 for Gemini implementation jobs only? It would read: "first write unknowns, at most 5 questions and a plan, then stop". Review and pre-mortem jobs would stay single-turn.

Assumption, if not overruled: Step 0 reuses the brief's `Research required before code` and the hazard map instead of adding a new research step. One proposal row covers a rule repeated across the agent files and names every file it appears in.

### Plan

1. **Template:** add a brief header (task, done check, scope, run limit, `trivial` yes/no) and `## Step 0` (unknowns and failure modes, at most 5 ranked questions, a plan covering what exists, what is missing, the steps and a checkable finish line, then STOP). Keep both CI-asserted headings.
2. **Footer:** add one Step 0 line ("do Step 0 and stop unless the brief says `trivial`"). Make room per Q4. Gemini line per Q5.
3. **PM_WORKFLOW_RULES:** add the PM plan-read step, who reads which plan, the user-away handling and the 3-round cap with its question. **PM_POLICY:** a one-line link plus the ladder interaction per Q1, with no restated text.
4. **CLAUDE.md and AGENTS.md:** short "(decision 336)" lines in sections 2 and 13 that link to the owning files. Archive the old file verbatim as `tasks/archive/CLAUDE-to-20261015.md`.
5. **Agent definitions:** one Step 0 habit bullet in each of the 12 files. Archive the old bodies verbatim as `tasks/archive/agents-to-20261015.md`.
6. **Pruning proposal:** write `docs/note/R3-rule-pruning-proposal.md` (keep / merge / move / cut, reason, guard) and index it in `docs/note/README.md`. Apply only the merge/move rows, each archived verbatim. Cut rows stay proposals.
7. **Verify**, with two lines in this file after each step.

### Finish checks

- Character sizes are within `doc_budgets.json` (python count script).
- `cmp AGENTS.md CLAUDE.md`, and the CI line-190 one-liner passes locally.
- Agent frontmatter parses: each file has `name`, `model`, `effort` and `skills` unchanged (`git diff` shows body-only edits).
- The Gemini form is one line with no `"`.
- Every applied merge/move row has a surviving file:line and verbatim archive text.
- The doc-related tests `tools/agent-workflow/tests/test_session_context.py` and `test_hook_robustness.py` pass through the limiter.
- Scratch is removed and `git add` is left to the PM, since the footer forbids Git writes. The brief says "leave staged": does it allow `git add`? This is Q6 if needed. By default I do not stage.

## PM answers (turn 2)

- Q1-Q3 and Q5 were accepted as proposed. Q4: option (a).
- No `git add`.
- Added scope:
  - a workflow page for developers and agents;
  - decision 337(3) (no full suite after every merge) in PM_WORKFLOW_RULES.

## Steps

1. **Archives:** copied the pre-edit CLAUDE.md, footer, template and `docs/agent-workflow.md` verbatim to `tasks/archive/*-to-20261015.md`, and the 12 agent files to `agents-to-20261015.md`.
   PM_POLICY and PM_WORKFLOW_RULES were only appended to, so they have no archive.
2. **Template:** now opens with `## Brief header` (goal, done check, scope, run limit, trivial) and `## Step 0` (unknowns, at most 5 questions, plan, stop or continue, build summaries, delivery). Goal, scope and acceptance moved out of `Task brief` into the header.
   Both CI-asserted headings are kept.
3. **Footer:** added the Step 0 line. Rule 9 is now a link (move). Rule 13 was shortened and the Triggers line removed (merges, rows F13 and F15).
   The Gemini line gains Step 0 for implementation jobs only. It is still one line with no double quotes. Size 3,949/4,000.
4. **PM files:** PM_WORKFLOW_RULES gained the decision 337(3) bullet and a `Plan gate and fix-round cap` section: plan read, user-read plans with the one "never block" exception, and the fix-round definition.
   PM_POLICY gained one ladder bullet that links to it.
5. **CLAUDE.md = AGENTS.md (release 0.30):**
   - section 2: Step 0 line and the user-away exception;
   - section 13: fix-round cap, with 336 added to the heading;
   - section 4: worktree and build detail merged into the PLATFORM_GPU_RULES link (row C15).
6. **Agents:** all 12 gained the Step 0 habit. Build roles stop; read-only roles continue.
   Merge rows A1-A7 were applied: duplicates of footer and CLAUDE rules were removed, and the reviewer protocol became one linked line. Frontmatter is unchanged.
7. **Workflow page and note:**
   - `docs/agent-workflow.md` Lifecycle now shows the 7-step flow (brief, Step 0, plan read, build, verifier, 3 fix rounds, delivery) as links only, with no restated rules;
   - `docs/note/R3-rule-pruning-proposal.md` was written and indexed.

## Checks

- **Verify script** (passed, now deleted):
  - every `doc_budgets.json` project budget holds: CLAUDE/AGENTS 25,566/27,000; PM_POLICY 13,753/14,500; footer 3,949/4,000; agent-workflow 5,691/6,000;
  - AGENTS == CLAUDE (bytes); the CI `cpu-ci.yml:190` headings are present; 13 numbered sections;
  - the template starts with the header; the Gemini line has no `"`;
  - all 12 agent frontmatters equal `HEAD`, LF only;
  - every relative link in the edited files resolves.
- **Hook tests:** `image_correction` origin was asserted as `<worktree>/src`. Then `test_slot.py -- python -m pytest -q tools/agent-workflow/tests/test_session_context.py tools/agent-workflow/tests/test_hook_robustness.py` gave `54 passed in 1.05s`.

## not_run

- **CI workflow:** not run here (it runs on a PM push).
- **Ruff/mypy:** not applicable; no Python was changed.
- **Mutants:** not applicable; docs only.
- **The "half the rules" model trial** (needed as evidence for any `cut` row): not run; it needs the user's approval and a model run.
- **Cut rows C19, C23 and A16, and the unapplied merge rows C4, C11, C24, C39 and C41:** these are proposals waiting for the user or PM.
- **`docs/README.md`:** its existing entry for `agent-workflow.md` already names the lifecycle, so it was not changed.

## Fix round 1 (review `R3_PROCESS_V2_REVIEW_CLAUDE.md`, decision 338)

1. **P1-1:** the override and refusal requirement now reads "and" in three places: CLAUDE.md = AGENTS.md section 5 ("a non-default override test and a refusal test"), the template (column header and the blocker sentence) and the `config-audit` skill (column and step 3).
   The skill sits outside the original scope list; I edited it because the PM named it and leaving it alone would contradict CLAUDE.md. Proposal row F9 is corrected.
2. **P2-1:** the `## Plan gate` section moved below the 112 and 130 procedures and the MERGE_HEAD rule. Its "(tasks briefed after it)" scope now covers only the plan gate.
3. **P3 items:**
   - The cap is stated once, in PM_WORKFLOW_RULES. PM_POLICY links to it; CLAUDE.md section 13 and agent-workflow name it and link.
   - The "tighter limits" wording now reads "still apply, but the cap usually ends a task first; past tier 3 needs the user".
   - Returns caused by a finding an earlier review missed in unchanged code do not count (112(4)).
4. **Decision 338:**
   - C19 is cut from CLAUDE.md and AGENTS.md; no footer or agent copy existed.
   - C23 is kept.
   - A16: five `description` lines now mark Codex routes "inactive since decision 209, may return" and point active routing to PM_POLICY. The other frontmatter fields are unchanged, and the YAML parses.
   - The old lines are in `tasks/archive/R3_PROCESS_V2-fix1-to-20261015.md` (verbatim from `161de04f`), and the note rows are updated.
5. **Checks:**
   - budgets pass (CLAUDE/AGENTS 25,406; PM_POLICY 13,536; footer 3,949; agent-workflow 5,687);
   - AGENTS==CLAUDE; the CI line-190 asserts and the links pass;
   - hook tests via `test_slot.py`: `54 passed in 0.84s`.
   - **Not run:** CI (on a PM push).
   - **Not fixed:** review P3-4 to P3-7 were not in the PM's list.

## Handoff

- **Current status:** done. All changes are unstaged for the PM; nothing is running and scratch is removed.
- **What was already done:** steps 1-7 and the checks above.
- **What the next agent must do:**
  - the PM reviews, stages and commits;
  - the user decides the cut rows;
  - the PM may fix the duplicate "never claim a model" clause in PM_WORKFLOW_RULES line 18 (note row C42).
- **What must not be repeated:** the archives `*-to-20261015.md` already exist and must not be re-archived.

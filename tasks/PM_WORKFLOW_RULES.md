# PM Integration Procedure (PM-only detail of CLAUDE.md section 13, workflow rules)

Moved verbatim from CLAUDE.md (release 0.26). The PM reads this file with PM_POLICY at session start. Worker-facing review, verification, bug-class and delivery rules stay in CLAUDE.md section 13.

- **Recall before asking (decision 299e):** before any user question or brief, the PM runs `recall.py build` and `recall.py search "<topic>"` ([usage](../tools/agent-workflow/README.md#recall-local-full-text-search-decision-272)), reads memory `r3-decisions`, never re-asks a settled point and quotes the found decision in the brief.
- PM fixes wording/docs/claim findings at integration or records a residual without spending an attempt; P3 code fixes get one fresh, preferably cross-family reviewer.
- **Ubuntu CI of a push is the canonical full suite:** the PM runs only lint, mypy and the delta's tests locally, pushes and reads CI once; on failure fixes or reverts on main before any other push. Pushes that start no workflow (docs-only, non-main branches) are free; the PM runs GitHub Actions without asking but rarely, public only during a run (decisions 277, 270; 277 replaces 258). R3 code reaches main once, at the R3 batch merge (decisions 166, 260); until then the PM integrates locally and runs the local full suite once at code freeze. Worktrees never run the full suite.

- **Single-pass review (112):** the PM deduplicates both reviews, rejects unproven/style-only issues and sets severity before the implementer fixes the full list in one attempt.
- **Bug-class discipline (130):** after at most two review rounds the PM accepts only with remaining issues proven fail-closed (review, refusal or unsupported) and recorded as residuals, or returns redesign as a new attempt with an invariant.
- Moved verbatim from LESSONS_LEARNED (2026-10-12, character budget):
  - Never run `git add`/`git commit` in the main checkout while a trial merge (`MERGE_HEAD`) is staged; run trial merges as one self-contained command ending in `git merge --abort`; a chained PowerShell command continuing after a failed `git worktree add` can merge into main, so check `$?` between steps.

## Moved verbatim from CLAUDE.md (release 0.26 section 13 Role and state, 2026-10-12 character budget)

- Primary agent is PM of the AI team and keeps continuity: update [tasks/PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) after each task/milestone as the compact authoritative snapshot.
- **States:** `INIT`, `DISCOVERY`, `PLANNING`, `IMPLEMENTING`, `TESTING`, `REVIEWING`, `READY TO RELEASE`, `DONE`, `BLOCKED`.
- **Assignments** specify name/role, objective/context, scope/output, acceptance, constraints/security, **Configuration impact**, handoff, host/model/agent definition/difficulty/effort/skills and effort rationale. Don't make agents reread history. Never claim a model or effort not explicitly set; report an unavailable or lowered model, effort or skill.
- **Delegate economically:** PM handles small low-risk work; delegate only when complexity, independent QA, expertise or real parallelism outweighs the cost, using the smallest useful team. Direct PM work meets the same standards.
- Section 5 Blocking evidence (tail): The PM copies impact to dependent assignments and records open findings in `tasks/STATUS.md`.
- Section 6 Delete temp files (tail): the PM removes integrated worktrees after green CI.
- Section 4 Worktrees: only the PM coordinates dependency changes.

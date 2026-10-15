# R3 rule-pruning proposal (decision 336 (4))

Owner `opus-process-v2` (R3-PROCESS-V2), 2026-10-15. Status: proposal. Only `merge` and `move` rows marked **applied** were made, plus the user's decision 338 on C19, C23 and A16. Every other `cut` and unapplied row waits for the user. The replaced text is archived verbatim: [CLAUDE-to-20261015](../../tasks/archive/CLAUDE-to-20261015.md), [AGENT_BRIEF_FOOTER-to-20261015](../../tasks/archive/AGENT_BRIEF_FOOTER-to-20261015.md), [agents-to-20261015](../../tasks/archive/agents-to-20261015.md).

**Method:** one row per rule. AGENTS.md is byte-identical to CLAUDE.md, so each `C` row covers both files. Line numbers refer to commit `161de04f`; the decision-338 cut of C19 shifts the later CLAUDE.md lines up by one. Applied rows cite the archive.

**Classes:**
- `keep`: the rule still changes the result.
- `merge`: a duplicate that is stated in full elsewhere.
- `move`: detail goes to its owning file, with a link left behind.
- `cut`: drops or weakens a rule, so the user decides.

The **guard** is what still enforces the rule after a merge, move or cut: a hook, a test, CI, a launcher or the owning file. The user's "new_model" check (rerun with half the rules) is the evidence a `cut` needs. No such trial has run yet; it is `not_run`.

## CLAUDE.md and AGENTS.md (C)

| ID | Line | Rule | Class | Reason | Guard |
|---|---|---|---|---|---|
| C1 | 3-4 | Release line; AGENTS == CLAUDE; parent-workspace reconciling; provenance | keep | Identity and sync rule | CI `cpu-ci.yml:190` (byte equality) |
| C2 | 6-11 | Non-negotiable gates (impact before runtime edit, audit before completion) | keep | Repeats L46/L48 and the template note, but it is the top gate and CI asserts its heading | CI `cpu-ci.yml:190` |
| C3 | 15-16 | Language: user's language in chat, English elsewhere; verbatim exceptions | keep | Changes output | Review |
| C4 | 20 | Analyse first, short analysis and plan | merge (proposed) | Largely Step 0 now (L22); it also covers PM and research work, so it is not an exact duplicate | Template Step 0 |
| C5 | 21 | Ask before ambiguous semantics; never guess model, permissions or API | keep | Core safety | Footer 3 |
| C6 | 22 | Step 0 (decision 336) | keep | New rule | Template, footer, agent definitions |
| C7 | 23 | User away: never block, plus the decision-336 exception | keep | User rule | PM_WORKFLOW_RULES |
| C8 | 24 | Research primary sources; notes and index | keep | Evidence discipline | Template `Research evidence` |
| C9 | 28 | Read code, callers and tests before changing; never invent modules | keep | Changes the result | Step 0 "what exists" |
| C10 | 29 | Plan in IMPLEMENTATION_PLAN; keep STATUS current | keep | PM continuity | — |
| C11 | 30 | Research gate (2026-10-06) | merge (proposed) | Fully restated in the template (`Research required before code`, `Research evidence`); a user-dated rule, so the headline stays until the user confirms | Template; reviewers check the table first |
| C12 | 31 | Verify every external API in the selected version | keep | Changes the result | Footer 3 |
| C13 | 35 | Project `.venv` only | keep | Environment safety | Footer 1 |
| C14 | 36 | Read PLATFORM_GPU_RULES before worktrees, builds, CI, cleanup or GPU | keep | Read trigger for the owning file | — |
| C15 | archive line 37 | Worktree and build detail | **merge, applied** | Stated in full in PLATFORM_GPU_RULES lines 5-6 and footer 1; L36 keeps a headline | PLATFORM_GPU_RULES, footer 1 |
| C16 | 37 | Separate CPU and GPU profiles; no fabricated lockfile | keep | Changes the result | docs/dependencies-and-environments.md |
| C17 | 38 | Windows and Linux supported; platform-neutral contracts | keep | Product requirement | CI matrix |
| C18 | 39 | CI cadence | keep | Headline of PLATFORM_GPU_RULES | PLATFORM_GPU_RULES |
| C19 | 43 | Readable typed Python, contracts, retries, logs, no needless frameworks | **cut, applied (decision 338)** | A strong model does this by default; archived in [R3_PROCESS_V2-fix1-to-20261015](../../tasks/archive/R3_PROCESS_V2-fix1-to-20261015.md) | Ruff, strict mypy in CI, review |
| C20 | 44-45 | No hardcoded choices; configurable, never clamped (decision 315) | keep | Recurring defect class (N088) | `config-audit` skill, review |
| C21 | 46-48 | Configuration audit gate, allowed literals, blocking evidence | keep | Release blocker; CI asserts `**Configuration audit gate.**` | CI `cpu-ci.yml:190`, template |
| C22 | 49 | No stubs | keep | Changes the result | Review |
| C23 | 50 | Comment style | keep (decision 338) | The user keeps it | Review (nits non-blocking) |
| C24 | 51 | Self-review before handoff | merge (proposed) | Same as L126 (113), which points back to this line | CLAUDE.md section 13 |
| C25 | 55-57 | Everything under the root; path containment; model artifacts | keep | Safety and storage | docs/model-storage.md |
| C26 | 58 | Delete temp files (decision 109) | keep | Stated in full in PLATFORM_GPU_RULES line 9 and footer 8, but the never-delete list is safety-bound and stays always-loaded | PLATFORM_GPU_RULES, footer 8 |
| C27 | 59 | Secrets | keep | Safety | Footer 2, launcher deny rules |
| C28 | 63-64 | CPU-only default; bounded default suite | keep | Spend and safety | — |
| C29 | 65 | Targeted mutation testing (decision 110) | keep | Bounds cost | Footer 5 |
| C30 | 66 | Tiny CPU smoke-training test | keep | Changes the result when training is in scope | — |
| C31 | 67 | GPU smoke scripts | keep | Headline of PLATFORM_GPU_RULES | PLATFORM_GPU_RULES |
| C32 | 71-76 | Multi-GPU, queues, concurrency, independent deployment, scaling, lifecycle | keep | Product requirements | docs/gpu-execution.md |
| C33 | 80-82 | Docs with every change; requirements.txt; implementation notes | keep | — | — |
| C34 | 83 | Read LESSONS_LEARNED; record recurring mistakes | keep | Prevents recurrence | — |
| C35 | 84 | Token economy and character budgets (decision 165) | keep | User rule | `session_context.py` budget check |
| C36 | 88-96 | Product scope, quality, VLM, SAM 3, editors, semantics, pixel integrity, boundaries | keep | Product semantics; user-owned | EDITOR_VLM_RULES, REQUIREMENTS |
| C37 | 100-102 | Commit and push; visibility; no attribution trailer | keep | Outward-facing safety | Footer 2, launcher deny rules |
| C38 | 106 | Start: read listed files | keep | — | — |
| C39 | 107 | Finish report contents | merge (proposed) | Overlaps the template delivery and the `handoff-report` skill | Template, skill |
| C40 | 111, 115 | Pointers to PM_POLICY, PM_WORKFLOW_RULES, brief footer | keep | Links | — |
| C41 | 116 | Completed-task report and four handoff labels | merge (proposed) | Restated in the template `Handoff` and the `handoff-report` skill | Template |
| C42 | 117 | Keep payloads out; separate proposals from requirements; never claim a model not set | keep | The last clause is also in PM_WORKFLOW_RULES line 18 (a duplicate there, outside this proposal's scope) | — |
| C43 | 123 | No redundant verification | keep | Bounds cost | — |
| C44 | 124 | Single-pass review (112) | keep | Owner of the review protocol; agent definitions now link here | — |
| C45 | 125 | Bug-class discipline (130) | keep | Recurring classes | Hypothesis `ci` profile |
| C46 | 126 | Lean delivery (113) | keep | — | — |
| C47 | 127 | Fix-round cap (336) | keep | New rule | PM_WORKFLOW_RULES |
| C48 | 129 | Implementation only after an explicit user command | keep | User rule; Step 0 runs before it | — |

## Brief footer (F)

| ID | Item | Class | Reason | Guard |
|---|---|---|---|---|
| F0 | Step 0 first (new) | keep | Decision 336 | Template |
| F1 | 1 Environment | keep | Exact environment variables and paths; a recurring failure source | — |
| F2 | 2 Never `.secrets`, Git writes, PM-owned files | keep | Safety | Launcher deny rules |
| F3 | 3 No assumptions | keep | Also C5 and C12, but the footer reaches workers who skim CLAUDE.md | — |
| F4 | 4 Report truthfully | keep | — | — |
| F5 | 5 Mutants on a scratch copy | keep | A past incident reached `.secrets` | — |
| F6 | 6 Faulthandler | keep | Windows CPython crash class | — |
| F7-F8 | 7-8 Leave nothing running; clean up | keep | Short; also C26 and section 8 | `process_guard.py` |
| F9 | 9 Configuration | **move, applied** | Now a link to section 5 and the template audit. The old text's "override and refusal tests" was not in those owners (review P1-1), so fix round 1 put "a non-default override test and a refusal test" into CLAUDE.md section 5, the template and the `config-audit` skill | CLAUDE.md section 5, template, `config-audit` skill |
| F10-F12 | 10-12 Test slots, economy, process safety | keep | Machine limits and PID rule | `test_slot.py`, `process_guard.py` |
| F13 | 13 Hooks | **merge, applied** | The hooks' own text says what to do; shortened to "do what they say" | `ctx_nudge.py:169-173, 197-200` |
| F14 | 14 Recall first | keep | — | — |
| F15 | Triggers line | **merge, applied** | Same read triggers as CLAUDE.md L36 and L93, which every Claude worker loads; Gemini gets only the one-line form | CLAUDE.md sections 4 and 10 |
| F16 | Gemini one-line form | keep, edited | Adds Step 0 for implementation jobs (PM answer 5); still one line with no double quotes | `gemini-launch.ps1:14` rejects double quotes |

## Agent definitions (A; `.claude/agents/*.md`)

Implementers: fable-escalation-high, haiku-implementer-medium, opus-implementer-high, opus-implementer-xhigh, sonnet-implementer-high, sonnet-implementer-low, sonnet-implementer-medium. Reviewers: opus-qa-high, sonnet-qa-high, sonnet-qa-medium.

| ID | Rule (files) | Class | Reason | Guard |
|---|---|---|---|---|
| A0 | Step 0 habit (all 12; build roles stop, read-only roles continue) | keep (new) | Decision 336 | Template, footer |
| A1 | `.venv`, project-local `TEMP`/`TMP`/`PIP_CACHE_DIR`, no global installs (implementers) | **merge, applied** | Footer 1 plus CLAUDE.md sections 4 and 6 (no global caches) | Footer 1 |
| A2 | Never open, print, hash or copy `.secrets` (implementers) | **merge, applied** | Footer 2 and CLAUDE.md section 6 ("never inspect") | Launcher deny rules (PM_POLICY), footer 2 |
| A3 | Stop services you start; Haiku: also remove `.tmp` scratch (implementers) | **merge, applied** | Footer 7-8 and CLAUDE.md section 8 lifecycle | `process_guard.py`, footer 7-8 |
| A4 | No commit, push or history rewrite (implementers) | **merge, applied** | Footer 2 | Launcher denies git commit and push |
| A5 | Self-review plus docs-once and one-page detail (implementers) | **merge, applied** | Kept as one line linking CLAUDE.md section 13 (decision 113) | CLAUDE.md section 13 |
| A6 | Review protocol detail: first review, re-review, finding format, nits (reviewers) | **merge, applied** | Condensed to one line linking CLAUDE.md section 13 (decision 112), which states each part | CLAUDE.md section 13 |
| A7 | Reviewer testing: delta only, at most 3 mutants, 2 workers, no author-suite rerun, delete temp trees | **merge, applied** | Kept "delta, own probes, at most 3 mutants"; workers in footer 1 and section 7; no rerun in decision 111; temp in footer 8 | Footer 1 and 8, CLAUDE.md sections 7 and 13 |
| A8 | Read the task file first; work only in scope; one owner per file | keep | Builder rule from the user's template | — |
| A9 | No Bash heredoc for patches (implementers) | keep | Also LESSONS_LEARNED line 12, but a recurring mistake; it stays where the worker sees it | LESSONS_LEARNED |
| A10 | English repository content; handoff-report final message | keep | Short pointer to the preloaded skill | Skill |
| A11 | Blocker: stop and report, never weaken a gate or stub | keep | Changes the result | CLAUDE.md sections 5 and 10 |
| A12 | Haiku: stop on high-risk scope | keep | Tier routing (decision 171) | — |
| A13 | Reviewers: verify claims yourself; dimension list; no source edits unless asked | keep | The verifier role from the user's template | — |
| A14 | Advisor: read-only, answer shape, advisory only | keep | It may run without the footer, so it keeps its own `.secrets` line | — |
| A15 | Researcher: primary sources, versions, `.cache/research`, note plus index | keep | — | — |
| A16 | Stale frontmatter: opus-qa-high, sonnet-qa-high and sonnet-qa-medium mention Sol 6.1 or Luna; fable-escalation-high pairs with Astra and cites "AGENTS.md section 13"; fable-advisor-high routes to "Codex Astra" | keep, reworded (decision 338) | The user may add Codex back to the flow. Each `description` now marks the Codex route as inactive since decision 209 and says it may return; active routing points to PM_POLICY (Claude and Gemini). There is no routing change, and the other frontmatter fields are unchanged. Old text: [R3_PROCESS_V2-fix1-to-20261015](../../tasks/archive/R3_PROCESS_V2-fix1-to-20261015.md) | PM_POLICY ladder |

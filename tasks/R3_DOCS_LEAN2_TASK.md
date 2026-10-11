# R3-DOCS-LEAN2, attempt 1 (task file)

Goal: cut the always-loaded docs without dropping a rule (decisions 165, 263). Only change outside docs: `tools/agent-workflow/doc_budgets.json`. Configuration impact: None, documentation only. No git writes; no code.

## Before / after (characters; before = git HEAD)

| file | before | after | budget |
|---|---|---|---|
| CLAUDE.md = AGENTS.md (byte-identical, checked with `cmp`) | 29,967 | 23,996 | 24,000 |
| tasks/AGENT_BRIEF_FOOTER.md | 4,911 | 3,490 | 3,500 |
| tasks/PM_POLICY.md | 19,204 | 13,996 | 14,000 |
| tasks/LESSONS_LEARNED.md | 27,106 | 19,981 | 20,000 |
| tasks/DECISIONS_INDEX.md | 59,962 | 16,215 | 35,000 |

`doc_budgets.json` lowered to these budgets (STATUS 20000, PROJECT_CONTEXT 12000, pm_note, memory unchanged).

## Where content went

| new or archived file | content |
|---|---|
| archive/CLAUDE-to-20261011b.md, AGENT_BRIEF_FOOTER-to-20261011.md, PM_POLICY-to-20261011b.md, LESSONS_LEARNED-to-20261011b.md | full pre-edit copies, byte-equal to git HEAD (checked) |
| archive/DECISIONS_INDEX-001-200.md | rows 1-200 verbatim (live file keeps two pointer rows and rows 201-264) |
| archive/LESSONS_LEARNED-entries-2026-10-09-to-11.md | the six "Recent entries" verbatim |
| PM_WORKFLOW_RULES.md (new, live, on demand) | CLAUDE.md 13: No redundant verification, Single-pass review, Bug-class discipline, Lean delivery, moved verbatim |
| EDITOR_VLM_RULES.md (new) | CLAUDE.md 10: Qwen-Image-2.1, Editor model loading, Stronger-model simulation, VLM bullets, verbatim |
| PLATFORM_GPU_RULES.md (new) | CLAUDE.md 4/6/7/8: Worktrees, Builds, CI, Delete temp files, GPU smoke scripts, Scaling, Training bullets, verbatim |

CLAUDE.md keeps a headline plus link for each moved block (13: "Workflow rules"). These three files are not in the budget list; they are read on demand, not at session start.

## Verbatim check (script `.tmp/docslean2/verify.py`, output cited below)

- Every non-blank line removed or changed in the five edited files exists verbatim in a live file or an archive: 0 missing (CLAUDE 73 lines changed, footer 16, PM_POLICY 79, LESSONS 70, DECISIONS 202).
- Decision rows: 266 in HEAD, 0 missing from live plus archive.
- Caveat: this check is weak by design because the full pre-edit copies are archived; the meaningful check is the rules map below.

## Rules mapping (script plus manual review)

Full table: [archive/R3_DOCS_LEAN2_RULES_MAP.md](archive/R3_DOCS_LEAN2_RULES_MAP.md), 437 sentences of the old CLAUDE.md, footer and PM_POLICY, each mapped to its closest new sentence. Classes: verbatim 199, condensed 165, manual 73 (similarity < 0.6, reviewed by hand).

Manual review result (all read against old and new text):
- Footer rules 1-13 keep their numbers; reworded only. Dropped rationale only: "(another agent may be reading the worktree)", "lesson 2026-10-09" for the copy allowlist, "the PM enforces the limit by scheduling at most 4 test-running agents" (PM side, covered by PM_POLICY "Concurrency").
- PM_POLICY: dropped items are measurements and tool inventories (cache hit figures, 164K agy context, 44K tool tokens, tool list), kept only in archive/PM_POLICY-to-20261011b.md; the rules they support remain (cache reuse, resume within the hour, agy new-conversation handoff).
- CLAUDE.md: dropped detail is the parenthetical list in the plan bullet (modules, interfaces, configuration, failure handling, tests, docs, risks, steps), the Dispatch phrase "consultation", and "superseded modes are archived". All other sentences are verbatim, reworded, or moved with a headline.
- Two rules dropped during the work were restored: "Test concurrency separately from acceptance" and "Do not make a new agent reread the whole history" (now "Don't make a new agent reread history").
- Required CI strings present: `## Non-negotiable gates`, `**Configuration audit gate.**`; sections 1-13 numbered.

## Checks

| check | result |
|---|---|
| `cmp CLAUDE.md AGENTS.md` | identical |
| relative links in live files and new files | all resolve; archived verbatim rows (DECISIONS_INDEX-001-200, LESSONS entries) keep their original `tasks/`-relative links and do not resolve from `archive/` (exempt by the verbatim rule) |
| `pytest -q -n 2` via test_slot.py: tools/agent-workflow/tests/test_session_context.py plus tests/unit test_b3_cluster_smoke, test_editor_process, test_flux2_private_http, test_generation_{acceptance,correction,pipeline}_config | 662 passed, 19 skipped (worktree has no own .venv, Linux procfs), 1 warning |

## not_run

- CI workflow (docs-only; starts no workflow locally), Windows/Linux matrix, full suite, mutation tests (no code changed), a second reviewer pass.
- `session_context.py` hook run live against the new budgets (covered by test_session_context only).

## Handoff

- **Current status:** all targets met; waiting for PM review. Nothing committed.
- **What was already done:** edits above; archives; budgets lowered; AGENTS.md synced; scratch `.tmp/docslean2/` removed.
- **What the next agent must do:** PM review of the rules map manual rows; commit; update STATUS/PROJECT_CONTEXT (PM-owned); optionally add the three new files to the PM's start-up reading list.
- **What must not be repeated:** re-condensing CLAUDE.md in place (little left to cut without moving blocks); renumbering footer rules; editing the archived copies.

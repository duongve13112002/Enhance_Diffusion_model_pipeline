# R3-DOCS-LEAN3 report

Agent `sonnet-docslean3` (Claude Sonnet 5.5, effort high), documentation developer. Branch `r3-docslean3-20261012` from `4ed49102`. Decision 291b. Configuration impact: none (documentation only; `doc_budgets.json` unchanged). R-IDs: none touched (no behaviour change).

## Sizes (characters)

| File | Before | After | Target | Budget |
|---|---|---|---|---|
| CLAUDE.md = AGENTS.md (byte-identical) | 27,000 | 23,996 | 24,000 | 27,000 |
| tasks/STATUS.md | 19,946 | 15,429 | 15,500 | 20,000 |
| tasks/LESSONS_LEARNED.md (incl. new FIX-282 lesson) | 19,979 | 17,496 | 17,500 | 20,000 |
| tasks/PM_POLICY.md | 14,446 | 12,496 | 12,500 | 14,500 |
| tasks/DECISIONS_INDEX.md | 33,461 | 24,336 | 28,000 | 35,000 |
| tasks/AGENT_BRIEF_FOOTER.md | 3,723 | 3,392 | 3,400 | 4,000 |
| tasks/PM_WORKFLOW_RULES.md (not budgeted) | - | 3,123 | - | - |

## Archives (verbatim old text, all in `tasks/archive/`)

- `CLAUDE-to-20261012.md` (whole old CLAUDE.md), `STATUS_R3_2026-10-12.md` (Done section, two closed bullets, old header), `LESSONS_LEARNED-digest-to-20261012.md`, `PM_POLICY-to-20261012.md` (includes the Codex ladder), `AGENT_BRIEF_FOOTER-to-20261012.md`, `DECISIONS_INDEX-201-250.md` (50 rows + old header paragraph; live index keeps a pointer row `201-250`).
- Archived DECISIONS/STATUS rows keep their original `tasks/`-relative links (LEAN2 precedent, noted in the archive headers); those links resolve only from `tasks/`.
- Moved rules: CLAUDE.md section 13 PM-only bullets -> `tasks/PM_WORKFLOW_RULES.md`; CLAUDE.md section 10 Qwen-Image-2.1 / Editor model loading / Stronger-model simulation keep a headline and point to `tasks/EDITOR_VLM_RULES.md` (full text already there, lines 5-7); platform/GPU detail points to `tasks/PLATFORM_GPU_RULES.md`.

## Verbatim check (scratch script, run on final bytes)

| File | Removed or reworded lines | Found in an archive | Missing |
|---|---|---|---|
| CLAUDE.md | 53 | 53 | 0 |
| STATUS.md | 27 | 27 | 0 |
| LESSONS_LEARNED.md | 39 | 39 | 0 |
| PM_POLICY.md | 43 | 43 | 0 |
| DECISIONS_INDEX.md | 51 | 51 | 0 |
| AGENT_BRIEF_FOOTER.md | 12 | 12 | 0 |

TOTAL MISSING 0. Decision rows 201-250: 50 original, 50 archived, identical set; rows 251+: 41 in both. The first run found two header paragraphs missing (STATUS, DECISIONS_INDEX); I appended the old headers verbatim to their archives.

## Rules mapping

[archive/R3_DOCS_LEAN3_RULES_MAP.md](archive/R3_DOCS_LEAN3_RULES_MAP.md): 394 old sentences (CLAUDE.md, footer, PM_POLICY) -> 310 verbatim, 65 condensed (similarity >= 0.6), 19 manual with a written location note; "manual without note" is empty. Two rules I found dropped by the first draft and restored: "Reuse existing notes" (section 3) and the `requirement.txt` keep-or-migrate clause (section 9). The manual rows 157-159 are moved to EDITOR_VLM_RULES.md; row 247 (Codex sandbox lock sentence) and the Codex ladder are dropped because Codex ended (decision 209), old text archived.

## Checks

- CI byte-identity and heading check from `.github/workflows/cpu-ci.yml:190`: AGENTS.md == CLAUDE.md, `## Non-negotiable gates`, `**Configuration audit gate.**`, sections 1-13 numbered: OK. `cmp CLAUDE.md AGENTS.md`: identical.
- Relative links in the six edited files, PM_WORKFLOW_RULES.md and CLAUDE.md/AGENTS.md: all resolve after one fix (my own appended bullet in PM_WORKFLOW_RULES.md linked `tasks/PROJECT_CONTEXT.md` from inside `tasks/`).
- `rg` for anchors and references into moved text: `docs/agent-workflow.md` and `CLAUDE_CLI_SUBAGENTS.md` anchors/headings still exist; `tools/agent-workflow/CODEX_JOBS.md` lines 8 and 26 pointed to the removed Luna/Sol/Astra ladder text and now cite the archive. Review files `tasks/R3_DOCS_LEAN2_*` are historical and left as is.
- `recall.py`: built an index in a scratch state dir (128 files, 4,573 chunks); `search "decision 243 reviewer out of quota"` returns `tasks/archive/DECISIONS_INDEX-201-250.md:49`; `search "decision 236 Haiku escalation"` returns the older full archive row; `search "Codex GPT-6 Luna"` finds `PM_POLICY-to-20261012.md`. Archived rows remain findable; no code changed.
- Tests, via `test_slot.py`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, `-n 2 -p no:cacheprovider`, `--basetemp` under the worktree `.tmp/`, `ANTHROPIC_*` unset: `tools/agent-workflow/tests/test_session_context.py test_hook_robustness.py test_recall.py test_ctx_nudge.py test_precompact_snapshot.py`: 108 passed in 7.32s. The `tests/unit` hits for the file names are comments or a literal string, not readers of these docs.

## not_run

- Full suite (worktrees never run it; Ubuntu CI is canonical); ruff and mypy (no Python changed); a second Gemini or fresh-agent review; Windows plus Ubuntu manual-dispatch CI.
- Mutants: not applicable (no code).

## Conflict note

`AGENT_BRIEF_FOOTER.md` rule 2 forbids editing the PM-owned STATUS.md and DECISIONS_INDEX.md; the brief explicitly assigns those edits, so I made them (STATUS rows moved verbatim, DECISIONS_INDEX rows 201-250 replaced by a pointer row, both with the original text in archives). The PM may want to confirm.

## Handoff

- **Current status:** all targets met; verbatim check 0 missing; tests green; nothing committed (PM commits). Scratch `.tmp/docslean3/` deleted.
- **What was already done:** the six condensations, five new archives plus the rules map, PM_WORKFLOW_RULES.md additions, CODEX_JOBS.md repoint, CLAUDE.md release 0.27.
- **What the next agent must do:** PM reviews the diff (especially shortened wording in CLAUDE.md sections 5, 9, 10, 13 and the LESSONS digest), commits, and lets Ubuntu CI confirm. Later edits to CLAUDE.md must update AGENTS.md too and stay under the budget.
- **What must not be repeated:** the verbatim and rules-map scans (they ran on the final bytes), the doc tests, and the recall check.

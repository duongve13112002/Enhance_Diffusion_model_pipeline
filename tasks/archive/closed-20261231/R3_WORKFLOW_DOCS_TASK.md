> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-WORKFLOW-DOCS, attempt 1 (sonnet-wfdocs, docs only)

Configuration impact: None (docs and a placeholder template).

## Research evidence

| Source | Raw/summary | Finding | Class |
|---|---|---|---|
| `tasks/PM_POLICY.md` | raw | Models, tiers, Codex limits, quota, `cancel`/`status` foreground rule, Gemini rules | repo doc |
| `tools/agent-workflow/README.md` | raw | Hook table, hook snippet, ECC reimplementation note | repo doc |
| `pm-supervisor.ps1` header | raw | agents.json job format, companion lookup order | code inspection |
| `hooks/session_context.py` | raw | Budget check runs automatically at SessionStart; no `--check-budgets` flag exists | code inspection |
| `cli_worker.py` `hook_settings()` | raw | Hook entry shape used in the template | code inspection |
| DECISIONS_INDEX 267 | raw | Curator `decide`/`set-pin` rule | repo doc |

Codex launch/cancel command syntax: not documented in the repo; written as such.

## Changed files

- New: `docs/agent-workflow.md`, `tools/agent-workflow/CODEX_JOBS.md`, `tools/agent-workflow/settings.example.json`, this file.
- Edited: `tools/agent-workflow/README.md` (links, template line, archive links), `docs/README.md`, `tasks/PM_POLICY.md` (one line), `tools/agent-workflow/doc_budgets.json` (two entries).
- Moved to `tasks/archive/agent-workflow/` (plain `mv`; PM stages as renames): `REVIEW_GEMINI_A1.md`, `REVIEW_GEMINI_A2.md`, `REVIEW_GEMINI_WFTOOLS3_A1.md`, `REVIEW_GEMINI_WFTOOLS3_A2.md`, `TASK_WFTOOLS3.md`.

## Checks

- Budgets: no `--check-budgets` flag exists; hook runs at SessionStart. Sizes: PM_POLICY 14373/14500, agent-workflow.md 4869/6000, CODEX_JOBS.md 2155/3000.
- `test_session_context.py`: 5 passed.
- Relative-link script over 5 changed docs: no broken links. `settings.example.json` parses as JSON.
- `ruff`, `mypy`: not_run (no Python changed).

## Notes

- Plain-text mentions of `tools/agent-workflow/TASK_WFTOOLS3.md` remain in historical `tasks/R3_*` reports (not links; left verbatim).
- The README hook script path in the template for SessionStart/PreCompact has no args beyond the script; matches the hook modules (not run live).

## Handoff

- **Current status:** done, uncommitted; no git writes.
- **What was already done:** all six scope items.
- **What the next agent must do:** the PM stages the moves and files and commits.
- **What must not be repeated:** the budget and link checks above on the same bytes.

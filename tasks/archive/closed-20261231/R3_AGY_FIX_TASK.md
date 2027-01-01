> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AGY-FIX: Gemini (agy) launches fail loudly

Source: [R3-agy-failures-20261022](../docs/note/R3-agy-failures-20261022.md), fixes F1-F6. Windows-only tooling (PowerShell 5.1). No runtime/service code, so Configuration impact: `None`: tooling scripts only, no model, provider, device, budget or path choice; the one new value (review `-TimeoutMinutes` 20) stays a parameter.

## Step 0 (PM-read plan; brief says work without stopping)

- **Unknowns and failure modes:** lint false positives (the mandatory Rules text says ".secrets"; task files copied into `notes/` cite worktree paths); `@($null).Count` is 1 in PowerShell; stale `REVIEW.md` from an earlier run; `-ExtraNotes` pointing at `.secrets` or through a junction; Get-ScheduledTask semantics. Pester 3.4 only, project tests are Python.
- **Questions (proposed answers, no wait):** (1) `.venv`/`.secrets` flagged only when path-like (next to a separator), bare words allowed; (2) task file in `notes/` is linted like any note, so the PM must sanitize it; (3) F6 start time = task `LastRunTime`, job id = `.tmp/agy-jobs/job.json`.
- **Plan:** pure helper `scripts/agy-runner/agy-lib.ps1` (path lint, extra-note resolve, busy message, incomplete reasons); wire it into `gemini-launch.ps1`, `gemini-ws.ps1`, `invoke-job.ps1`; Python test drives the helper through a driver script with fake inputs (no agy, no task); docs once.
- **Finish line:** tests pass; lint of the four scripts; docs updated; no agy run.

## Steps

1. Added `scripts/agy-runner/agy-lib.ps1`: path lint (F1), extra-note resolver (F2), review suffix (F4), busy message and `Assert-AgyIdle` (F6), `Get-AgyIncompleteReason` (F3).
2. `invoke-job.ps1`: `-ExpectFile`, `Assert-AgyIdle`, INCOMPLETE status and exit 2; `gemini-launch.ps1`: idle check, lint, suffix via temp prompt file (removed after), default 20 min, `-ExpectFile REVIEW.md`; `gemini-ws.ps1`: idle check, `-ExtraNotes` validated before the workspace is created.
3. `tests/test_agy_lib.py` + `agy_lib_driver.ps1` (fake inputs, no agy, no task). Docs: PM_POLICY, tools README, scripts README, note + note index.

## Checks

- `pytest tools/agent-workflow/tests/test_agy_lib.py tools/agent-workflow/tests/test_clean_checkout.py` through the limiter: 29 + existing passed (first run 1 wiring-test failure, fixed). `ruff format --check`/`ruff check`/`mypy` on the new test: clean.
- All five `.ps1` parsed with the PowerShell parser: 0 errors, ASCII. `gemini-launch.ps1 -TaskName NoSuchTaskXyz` fails loudly at the idle check (read-only).
- `not_run`: any live agy/job run (brief forbids); Pester (3.4 only, project tests are Python); mutants (tooling only, wiring asserted by tests); full suite (worktree rule).

## Fix round 1 (review `sonnet-agy-fix-rev`: 1 P2, 4 P3; bug class: lint rules and inputs checked by shape of the first example only)

Rules chosen from the 60 newest prompts and the `notes/*.md` of the 60 newest workspaces (`.tmp/` corpus, scratch script removed):

- **`..`:** a path-like token (has a separator, not a URL) with a `..` segment is flagged; a Markdown link target `](../docs/x.md)` passes in a note only (leading `..` count <= 1, none after); prompts have depth 0. `%VAR%\`, `$env:VAR\`, `${env:VAR}` flagged; bare `$env:TEMP`, `%TEMP%`, `/tmp` in Rules text pass.
- **Absolute path:** drive letter, UNC, or `/` + OS top-level or workspace directory name + separator. Evidence: every one of the 11 route hits in prompts (`/ready`, `/v1/drain`, `/service-info`, `/knowledge-v1/concept-pool`) is an HTTP route. Trailing period after `.tmp/agy-work` passes; `.tmp/agy-work.bak` still flagged.
- **False-positive rate (prompts):** before 6 of 60 flagged, all route false positives; after 0 of 60. Notes: before 75 of 78 flagged, after 70 of 78; the rest are true positives (worktree, drive-letter, `.tmp/`, `../../configs` text) and 8 doc-link lines no longer flagged. Residual: `<worktree>/tests/...` placeholder paths and `/proc/...` in notes stay flagged (unreadable paths).
- **`-ExtraNotes`:** every path segment checked (`.secrets`, `models`, `.venv`, `.git`, case-insensitive); `.md` only (chosen over linting all text notes: the lint reads `notes/*.md`).
- **`-ExpectFile`:** `Assert-AgyExpectFile` runs first in `invoke-job.ps1` and `gemini-launch.ps1` (relative, no `..`, no drive/colon, no invalid chars); `Get-AgyExpectFileNotice` prints one line in `gemini-launch.ps1` when the `REVIEW.md` default is in force. Found by test: an invalid character threw an unclear .NET message; the invalid-char check now runs first.
- **Checks:** `test_agy_lib.py` 53 passed (first run 52 + 1 failure above, fixed, rerun once); ruff format/check clean on the test; five `.ps1` parse with 0 errors, ASCII. `not_run`: mypy (test file only gained plain functions), live agy.
- **Config audit:** unchanged, impact `None`; new literals (OS directory list, protected names) `safety-bound`.

## Configuration audit

Impact `None`: no deployment choice added. Retained literals: suffix text and path rules `protocol-bound`/`safety-bound` (runner read root); `AgyRunner` default task name stays a parameter (`configurable`); review timeout 20 is a parameter default (`configurable`); protected top-level dirs in `Resolve-AgyExtraNote` `safety-bound`.

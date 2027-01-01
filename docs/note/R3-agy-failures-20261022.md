# R3 agy (Gemini) review failures, 2026-10-22

Read-only investigation (brief R3-AGY-INVESTIGATE, decision 377 F routing). No code, config or Gemini run; nothing outside the project read. Labels: **documented** (tool message or project note), **code inspection** (our scripts), **assumption**.

## Step 0

- Unknowns: the denied `read_file` target and the pytest command are not logged in the job results. They sit in the runner account's `.gemini` conversation store, which this brief forbids reading.
- Plan: read the runner scripts, the three jobs' results and workspaces, and the prompts; match timestamps; propose fixes. Finish line: each failure has an id, time, evidence, cause owner and fix.

## Failed runs

All times are local, 2026-10-22; `agy-job.ps1` wrote exit code `0` (`.done`) for every run, and `invoke-job.ps1` reports `Status SUCCESS` from the JSON.

| Run | Time | Result and last log lines | Cause | Label |
|---|---|---|---|---|
| `pf-fallback-r2` | 11:14:32 prompt, done 11:16:53 (131 s, 1 turn) | `response:""`, `denied_actions:[read_file]`, no `REVIEW.md`. stderr: `a tool required the "read_file" permission that headless mode cannot prompt for, so it was auto-denied. Add an allow-rule under permissions.allow ...` | The delta review read a path outside the allowed read root `.tmp/agy-work`; the denial ends the turn. Most likely target: `notes/PM-FIX1.md` line 1 sends the reviewer to `.tmp/cli-jobs/sonnet-pf-fallback-rev/001.result.md` (the copy `notes/SONNET-REVIEW-r1.md` was in the workspace). **Ours** (brief/notes content); the tool's part is that the denial is silent in the result (status SUCCESS, exit 0). | Denial: documented (stderr, N053 line 9). Target: code inspection + inference; the target path is not recorded in `denied_actions`. |
| `pf-fallback-r2b` | rerun, done 11:18:44 (73 s) | Identical `denied_actions` and stderr. | Same prompt and same notes, so the same denial. The rerun changed nothing and was wasted. **Ours** | As above. |
| `ref-downscale-r1` | 11:28:55 to 12:09:00 (about 40 min wall, agy turn 186 s) | `response`: "Running focused pytest ... waiting for the background run ... Standing by for its completion." stderr: `agy.exe : root agent idle; waiting up to 40m0s for 1 background task(s)` then `terminating 1 background task(s) on exit`. No `REVIEW.md`. | The agent started pytest as an agy background task and ended its turn. Headless `-p` does not wake the agent when the task ends; it idled for the whole `--print-timeout` (40m, from `invoke-job.ps1 -TimeoutMinutes 40`), then killed the task. The prompt gave no test command and no instruction on foreground runs (N053 line 57 says to give the exact command). **Ours** (prompt) plus **tool** behaviour. Whether pytest hung or was merely slow is unknown: `.agy-tmp-ref-downscale-r1` holds no pytest basetemp. | Wait and kill: documented (agy stderr). Prompt gap: code inspection. Pytest state: assumption/unknown. |

Earlier same-day jobs (`ipv6-canon-g` to `pf-fallback-r1`) finished with a `REVIEW.md` in 7 to 20 min; `pf-fallback-r1` ran pytest in the foreground (pytest temp dirs inside its `.agy-tmp-*`).

## "AgyRunner is already running a job"

- Source: `scripts/agy-runner/invoke-job.ps1:33` throws when `Get-ScheduledTask AgyRunner` is `Running` (by design, N053 line 52).
- Why it fired: the task stayed `Running` for the 40 min that agy idled on the background task (11:28:55 to 12:09:00). The workspace `multiref-r1` was built at 11:47:14 inside that window and never submitted (no `.json` or `.done`; `job.json` still names `ref-downscale-r1`). **Consequence of the background-task failure**, not a separate defect. Task state is `Ready` now.
- The guard runs before `job.json` is written, so the refused submit did not overwrite the running job. Code inspection.

## What could not be read

`C:\Users\agy-runner\.gemini\...` (conversation `eaefe2a8-...`, `1487906b-...`, `a9240b5d-...`; `antigravity-cli\settings.json`): would give the exact denied path and the pytest command. Not opened, per the brief. The settings content is known from `scripts/agy-runner/agy-job.ps1:41-47`: allow `read_file(<project>\.tmp\agy-work)`, `write_file(<same>)`, `command(*)`; deny `read_file(.secrets)`. Any other read is auto-denied.

## Fix proposals

**Status: applied (brief R3-AGY-FIX, [task](../../tasks/archive/closed-20261231/R3_AGY_FIX_TASK.md)), not yet used on a live agy run.** Windows-only PowerShell 5.1 tooling; tests use fake inputs only (`tools/agent-workflow/tests/test_agy_lib.py`). Helpers: `scripts/agy-runner/agy-lib.ps1`; the tool-folder `agy-job.ps1` is unchanged. Deviations: `.venv`, `.secrets` and `/tmp` are flagged only as paths (a separator next to them), because the mandatory Rules text names them; absolute paths are a drive letter, UNC, or `/` plus an OS top-level or workspace directory name followed by a separator, so HTTP routes (`/ready`, `/knowledge-v1/concept-pool`) pass (fix round 1: 6 of the 60 newest prompts were route false positives, now 0 of 60); a `..` segment in any path-like token is flagged (`../x`, `notes/../..`, `.tmp/agy-work/../x`), except a Markdown link target `](../docs/x.md)` in a note whose leading `..` count is at most 1 (workspace root) with none after; `%VAR%\`, `$env:VAR\` and `${env:VAR}` are flagged; `.tmp/agy-work.` with a trailing period passes; a task file copied into `notes/` is linted like any note, so it must not cite worktree or absolute paths; `-ExtraNotes` accepts `.md` files only (the lint reads only `notes/*.md`) and refuses a path segment named `.secrets`, `models`, `.venv` or `.git` at any depth; `-ExpectFile` is validated before submit (relative, no `..`, no drive or colon); `gemini-launch.ps1` defaults `-ExpectFile` to `REVIEW.md` and prints a notice when that default is in force (pass `''` for non-review jobs); the expected file must be newer than the submit time; F6 start time is the task's last run time and the job id comes from `.tmp/agy-jobs/job.json`, never from the runner profile.

| # | Cause | Change | File |
|---|---|---|---|
| F1 | Brief or notes cite paths outside `.tmp/agy-work` | Lint before launch: scan the prompt and every `notes/*.md` in the workspace for `.tmp/` paths not under `agy-work`, drive-letter paths, `.venv`, `.secrets`, `~`; throw with the line. Fail closed. | `tools/agent-workflow/gemini-launch.ps1` (add after the quote check, line 15) |
| F2 | PM writes fix lists that point at `.tmp/cli-jobs/...` | Let `gemini-ws.ps1` take `-ExtraNotes <files>` and copy them into `notes/`, so notes cite `notes/<name>` only | `tools/agent-workflow/gemini-ws.ps1` |
| F3 | Silent denial and `SUCCESS` with an empty reply | After the result is read, report `INCOMPLETE` (non-zero exit) when `denied_actions` is non-empty, `response` is empty, or `.stderr.txt` contains `auto-denied` or `background task`; add `-ExpectFile <workspace-relative>` (for reviews `REVIEW.md`) and fail when it is missing. Do not change the tool-folder `agy-job.ps1` (needs elevated `update.ps1`). | `scripts/agy-runner/invoke-job.ps1:54-62` |
| F4 | Agent backgrounds pytest and idles to the timeout | Append a fixed English suffix to every review prompt: run no background or detached commands; run tests only as one foreground command; never end a turn while waiting. Preferred for review-only roles: the PM runs the focused tests first and puts the output in `notes/test-output.txt`, and the prompt says "do not run tests". If the agent must run tests, give the exact command (project `.venv` python, workspace `PYTHONPATH`, `-p no:cacheprovider`, focused files). | `tools/agent-workflow/gemini-launch.ps1` (suffix at read, line 13); docs line in `tasks/PM_POLICY.md` Gemini section |
| F5 | Idle wait burns the whole `--print-timeout` | Default `-TimeoutMinutes` for review-only jobs to about 20 min (the same-day successes took 7 to 20) so a stall costs less and the task frees sooner. Value stays a parameter. | `tools/agent-workflow/gemini-launch.ps1:7` |
| F6 | "Already running" blocks the next launch | Check task state at the start of `gemini-ws.ps1`/`gemini-launch.ps1` and print the running job id and start time, so the PM does not build a workspace for a job that cannot start. Manual stop, if ever needed: `schtasks /end /tn AgyRunner` as the operator. N053 line 24 says the operator may start and read the task; whether it may end it is **not verified**. Check for a leftover `agy` process afterwards (PM_POLICY line 66). | `tools/agent-workflow/gemini-launch.ps1` |

Cleanup left to the PM (decision 109): workspaces `pf-fallback-r1/r2`, `ref-downscale-r1`, `multiref-r1` and the result files, once the chains are closed.

## Launch checklist

1. `Get-ScheduledTask AgyRunner` is `Ready`; no `agy` process left over.
2. Build the workspace with `gemini-ws.ps1`; every file the reviewer needs is inside it, including earlier reviews and fix lists (`notes/`). Never cite `.tmp/cli-jobs`, `.tmp/worktrees`, an absolute path or the project `.venv` in the prompt or in a note.
3. Prompt: one line, no double quotes (the launcher checks); names files as `notes/<name>` or workspace-relative; says where to write `REVIEW.md`.
4. Tests: the PM supplies results in `notes/`, or the prompt carries the exact foreground command and forbids background or detached commands.
5. `-TimeoutMinutes` sized to the job (about 20 for a delta review).
6. After the run, do not trust `Status SUCCESS`: check `REVIEW.md` exists, `denied_actions` is empty and stderr has no `auto-denied` or `background task`. On a denial, fix the cause (the paths) before any rerun; an identical rerun (`r2b`) repeats the failure.
7. Clean the workspace and results when the chain closes.

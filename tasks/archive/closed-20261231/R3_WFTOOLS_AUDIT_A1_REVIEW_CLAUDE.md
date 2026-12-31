> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-WFTOOLS-AUDIT attempt 1: review (Claude Sonnet 5.5, effort high, single pass, decision 112)

Reviewer `sonnet-review-wfaudit`. Commit `bdcfb0e3` against base `3d7cda41`. Worktree only; no git writes; no real worker, supervisor or canonical registry/note/settings touched.

## Verdict

**PASS: no P0, P1 or P2 finding.** The guard is not weakened (0 regressions over 75 old-vs-new encodings, 11 improvements). Hooks behave as intended for PM, root-worker and worktree-worker sessions. `purge_tmp.py` never followed a junction in 5 probes. Five P3 findings (R-01..R-05) and two pre-existing observations are listed for the PM to record as residuals; none needs an attempt.

## Findings (all P3, nonblocking)

| ID | Sev | File:line | Class | Probe, observed vs expected | Minimal fix | Evidence |
|---|---|---|---|---|---|---|
| R-01 | P3 | `cli_worker.py` `live_log` (the `event.get("type")` line) and `context_of` | Malformed-event crash, sibling of the author's F-08 that was fixed only in `ctx_nudge` | `live_log` on a log whose tail has a line `null`, `[1,2]`, `0` or `"x"` raises `AttributeError`; a `usage` with `"input_tokens":"x"` or `[1]` raises `ValueError`/`TypeError`. Expected: skip the line. `status`, `status --json` and so the supervisor's CLI watch then fail for every worker (the supervisor reports `cli_status_failed` once and stays blind) | `if not isinstance(event, dict): continue`; wrap `context_of` in `try/except (TypeError, ValueError): continue` | reproduced (`probe_live.py`) |
| R-02 | P3 | `cli_worker.py` `send` (busy branch) / `run_turn` | Orphan worker after hard launcher kill | Only `launcher_pid` is recorded. If the launcher is killed without its tree (`taskkill /F` without `/T`, Windows keeps children), the `claude` child may still run; `status` shows `launcher=DEAD`, the supervisor text says "cli_worker.py send resumes it", and `send` then starts a second `--resume` on the same session. Expected: refuse while the worker process is alive | record the child PID (`worker_pid`) after `Popen`, refuse `send` and show `worker_alive` while it is alive | full-path reasoned (no live `claude`; Windows child survival is documented process semantics) |
| R-03 | P3 | `cli_worker.py` `break_stale` | Lock break by age only | Windows: a live holder is protected by file sharing (probe: a held lock with mtime -1 h was not moved). Linux/POSIX: `rename` succeeds on an open file, so a holder that stalls over 30 s (suspended laptop, I/O stall) loses its lock; the `stat`-then-`replace` pair also lets a slow breaker move a lock another process just created. Window is tiny | acceptable residual; optional: store the holder PID in the lock and test `pid_alive` before breaking | probe on Windows; Linux full-path reasoned |
| R-04 | P3 | `purge_tmp.py` `purge_children`, `archive_remove`, `_archive_reports`, README row | Cleanup guard gaps and overclaims | (a) `purge-children <root>/.tmp '*'` removes `pm-state`, `worktrees`, `pm-archive` (only `.secrets` and manifest-bound trees are kept); no check against busy workers' `cwd`, so a tree a running task uses can be deleted (CLAUDE.md section 6). (b) A top-level junction child is reported `removed` but stays (shutil refuses the link; sentinel intact, message misleading). (c) `_archive_reports` uses `os.walk`, which descends into junctions on Windows (read and copy only). (d) README says it "never touches `.secrets`", but a `.secrets` nested inside a removed tree goes with it (docstring says so). Behaviour is unchanged from the PM's old copy | refuse names `pm-state`, `pm-archive`, `models`, `.venv`, `runs`; refuse a target containing a busy worker's `cwd`; print `kept (link)` for links; `os.walk` with link filtering; reword README | reasoned from code; (b) reproduced |
| R-05 | P3 | `cli_worker.py` `live_log`, `ctx_nudge.context_tokens`, `run_turn` parse | `str.splitlines()` splits JSON lines at U+2028, U+0085, form feed | The author fixed this class in `precompact_snapshot` only. A log line holding a raw U+2028 (JSON.stringify does not escape it) is cut, fails to parse and is skipped: `live_context_tokens` falls back to the previous assistant event; in `run_turn` a `result` line with such a character would be lost | `split("\n")` | reasoned |

## Pre-existing, outside this diff (record as residual)

- **Guard time is quadratic in command length.** `process_guard.py` (unchanged `classify`): 2K chars 0.12 s, 10K 0.5 s, 20K 2 s, 40K 7-12 s, 100K 44-50 s (old and new alike). The hook `timeout` is 30 s and Claude Code treats a hook timeout as non-blocking, so a Bash/PowerShell command of about 80K characters or more (large heredoc) is not checked. Not introduced here; the guard is not weaker than before. Suggested follow-up: linear-time classification or a size cap that blocks.
- Invalid JSON on stdin still returns 0 (fail-open) in old and new; with `errors="replace"` a decode error can no longer occur, so this is only reachable with a truncated payload.

## Coverage table

| Dimension | Result |
|---|---|
| Guard not weakened (focus 1) | Clean. `probe_guard.py`: 15 commands (by-name, image, pattern, PowerShell pipelines, non-ASCII) x 5 encodings (UTF-8, ASCII-escaped, BOM, cp1252, CRLF tail), old (`3d7cda41`) vs new through `python -B -I`: 0 block-to-allow regressions, 11 allow-to-block improvements (all BOM cases, which the old text layer rejected and so allowed). Odd stdin old/new: empty 0/0, whitespace 0/0, garbage bytes 0/0, array/null/string 1/0 (traceback to clean pass, same effect: exit 1 never blocks), `tool_input` string 1/0, invalid byte inside a kill command 2/2, BOM plus invalid byte 0/2 |
| Hooks per session type (focus 2) | Clean. Run on the worktree copy with the real hook scripts: PM (`CLAUDE_CODE_DISABLE_AUTO_MEMORY` unset): `session_context` injects the AGREEMENTS and NOW sections of a BOM+CRLF note; `precompact_snapshot` writes exactly one snapshot, a second run keeps one; `ctx_nudge --role pm` fires and writes `pm-<session>.json`. Worker (flag set): `session_context` silent, `precompact_snapshot` leaves the note byte-identical (md5), `ctx_nudge --role pm` silent and writes no state, `--role worker` fires and writes `<session>.json`. Settings: `settings.local.json` (read only) wires guard, PM nudge, session_context, PreCompact once each; `hook_settings()` adds the worker guard and nudge, so a root worker runs the guard twice (both block identically; harmless) and everything else once. The dependence on the env flag is safe: the flag is absent from `.claude/` and `~/.claude/settings.json` |
| Lifecycle (focus 3) | Windows clean: dead-launcher `send`, error marking, log numbering, atomic save and bounded tail covered by tests (392 passed in the 5 touched files). Live holder not broken on Windows (probe). Findings R-01, R-02, R-03, R-05. Linux branches `not_run` |
| Supervisor (focus 4) | Clean on PowerShell 5.1: a fixture registry (worktree-local, own temp logs, a recorded sleeper PID that I stopped) gave `dead_launcher` for a dead PID, `stalled` for a 90-minute-idle log, `running` for a live launcher with a fresh log, then `STATE` and `exit=0` after 1 s with `-ExitOnEvent`; `-MaxMinutes 1` with an idle registry printed `HEARTBEAT` and exited 0 after 61 s. A blob with BOM is committed. Note for the PM: in the worktree there is no `.venv`, so pass `-Python` there |
| purge_tmp (focus 4) | No delete outside the target: junction inside a removed tree (`archive-remove`), inside a matching child (`purge-children`), as child (`purge-children`, `purge-older -1`) all left the sentinel and its subfolder intact on Python 3.12.10; out-of-project, project-root and sibling-of-`.tmp` paths refused. See R-04 for the guard gaps |
| Tests and mutants (focus 5) | Tests pin the invariants above (BOM/decode, stale lock, replace fallback, junction, containment, supervisor events). Gaps: no test for non-dict lines in `live_log` (R-01) |
| Docs and configuration | README matches code except the R-04 wording. Configuration audit rows are complete; constants classified; no `defect` literal found |
| Secrets, scope | `.secrets` not opened; no network; no PM-owned file edited |

## Mutants (copy of `tools/agent-workflow` under `.tmp/review-wfaudit/mut`, focused tests, `-x`)

| # | Mutation | Result |
|---|---|---|
| G1 | `process_guard.read_event` decodes `utf-8` instead of `utf-8-sig` | killed (`test_every_hook_decodes_stdin_as_utf8_and_strips_a_bom[process_guard]`, JSONDecodeError) |
| G2 | `break_stale` breaks any lock (`age > -1`) | killed (`test_stale_registry_lock_is_broken_and_a_fresh_one_is_not`) |
| G3 | `_inside_project` drops the `.tmp` containment check | killed (`test_paths_outside_the_project_tmp_are_refused[..]`, `[.]`) |
| A1 (author's M1, sampled) | `pid_alive` always true | killed (`test_pid_alive_distinguishes_a_running_and_an_exited_process`) |

A first run of G1-G3 was invalid (my mutation script failed, tests ran unmutated and passed); it was rerun and only the second results are reported.

## Commands

- `pytest -q -n 2 -p no:cacheprovider --basetemp=.tmp/review-wfaudit/bt` through `test_slot.py` on `test_cli_worker_live.py`, `test_hook_robustness.py`, `test_pm_supervisor.py`, `test_purge_tmp.py`, `test_process_guard.py`: 392 passed (8.5 s). Mutant runs: 355 passed unmutated for the guard files, 16 for purge, as baselines in the first invalid run.
- Probes: `probe_guard.py`, `probe_scale.py`, `probe_live.py`, `probe_lock.py`, junction probes, hook probes, supervisor smoke (scripts were in `.tmp/review-wfaudit`, deleted).

## not_run

- Linux/POSIX branches (`killpg`, `os.kill(pid, 0)`, rename-on-open-file lock behaviour).
- Full 798-test suite (focused tests only, per the brief); ruff and format (the author reported clean, not re-run: no concrete suspicion).
- A live compaction, live `claude -p` launcher crash, live PM session hook firing.
- Hypothesis exploration (no new grammar).

## Handoff

**Current status:** review complete, verdict PASS with P3 residuals.
**Already done:** every focus item probed; scratch is deleted except this file.
**PM next:** record R-01..R-05 and the two pre-existing observations as residuals; R-01 is a one-line fix worth folding into integration; after the merge, start the new supervisor and repoint the stale `.tmp/pm-scripts` callers as the task file lists.
**Do not repeat:** the guard encoding corpus, the junction probes and the hook-per-session probes.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-WFTOOLS-AUDIT, attempt 1 (workflow tooling audit and fixes)

Worker: `sonnet-wfaudit` (Claude Sonnet 5.5, effort high, DevOps). Worktree `r3-wfaudit` (branch `r3-wfaudit-20261011`, base 3d7cda41). No git writes; the PM commits. Requirements: this is PM tooling (no R-ID of the product; user request 2026-10-11 "check for remaining workflow bugs and fix them", and 2026-10-10 "hooks for agents and PM must fully work, avoid forgetting").

## Current status

All proven bugs below are fixed with regression tests. `tools/agent-workflow/tests`: 798 passed. `ruff check` clean. Ten mutants run: 9 killed, 1 equivalent (M7). README updated once. Scratch deleted.

## Research evidence

| Source and version | Raw or summary | Finding | Class |
|---|---|---|---|
| Claude Code hooks (installed `claude` 2.1.296; `.claude/settings.local.json` read only; `hook_settings()` in `cli_worker.py`) | summary + code inspection | Hooks run as `python -B -I script`; `-I` ignores `PYTHON*` variables (so `PYTHONUTF8` is not honoured) and omits the script directory from `sys.path` | code inspection + experiment (`LocaleStdin` test double that raises on text reads) |
| Windows file semantics (CPython 3.12.x, Windows 11) | experiment | `os.replace` onto a file another process holds open raises `PermissionError`; `os.kill(pid, 0)` terminates the process; `OpenProcess(0x1000)` + `GetExitCodeProcess` (259 = running) is safe; directory enumeration reports stale size/mtime of a file being written, while `os.stat`/`Get-Item` are exact | experiment |
| PowerShell 5.1 | experiment | `Start-Process -PassThru` leaves `ExitCode` `$null` unless `$p.Handle` is read; `Get-Content` needs `-Encoding UTF8` for non-ASCII JSON | experiment |
| Registry and logs on this machine (read only) | live data | `cli-workers.json` 121 entries; `agents.json` is `[]`, so the supervisor watched no CLI worker; hook state files: 4 of 6 workers rooted in the canonical checkout have PM-role `ctx-nudge/pm-*.json`, 0 of 38 worktree workers | live data |
| `.tmp/pm-scripts` vs `tools/agent-workflow` | diff by content (CR-insensitive SHA-1) | see stale-copy table | experiment |

Hooks proven, by state-file evidence only (no live model call is allowed here):
- **PM session:** `.claude/settings.local.json` wires hook A, the PreCompact hook and the PM `ctx_nudge` entry (once each); `ctx-nudge/pm-<session>.json` files exist.
- **Worker in a worktree:** loads only the worktree's `--settings` hooks: single firing, worker role (0 of 38 had PM state).
- **Worker in the canonical root:** loads both the `--settings` hooks and the project-local PM settings: hook A can fire twice (`process-guard.log`, harmless) and the PM `ctx_nudge` and PreCompact hooks also run (F-06, F-12 below).

## Findings

| ID | Bug class | Evidence | Sev | Fixed | Regression test |
|---|---|---|---|---|---|
| F-01 | Status blindness: `status` printed `ctx=None` for busy workers | code + live registry (busy rows have no context until the turn ends) | P2 | yes: `live_log` reads a bounded tail (`LOG_TAIL_BYTES`) of the current log for context, last event and idle age | `test_cli_worker_live.py` (live-log, tail bounded, partial last line) |
| F-02 | Stuck state: launcher crash or Ctrl-C left a worker `busy` forever and `send` refused it | code path; reproduced with a launcher that cannot start `claude` | P1 | yes: `run_turn` marks `error <ExcType>`, kills only its own child tree; `send` accepts a busy worker whose recorded `launcher_pid` is dead (WARNING) | `test_a_launcher_that_cannot_start_the_worker_leaves_it_in_error_not_busy`, dead-launcher send tests |
| F-03 | Torn write and stale lock: registry written in place; a crashed holder left `cli-workers.lock` forever | code + reproduction | P1 | yes: pid-unique temp + retried `os.replace`; lock older than `STALE_LOCK_SECONDS` is moved aside | `test_stale_registry_lock_is_broken_and_a_fresh_one_is_not`, atomic save tests |
| F-04 | Data loss: a worker name started again after `retire` restarted log numbering at 001 and overwrote the predecessor's logs | code + reproduction | P2 | yes: `next_log_number` | `test_next_log_number_never_reuses_a_log_of_a_retired_namesake` |
| F-05 | Fail-open decode: under a non-UTF-8 locale `sys.stdin.read()` raised, the guard's `ValueError`-only handler did not match and the hook errored, or a non-ASCII command was mangled; `-I` disables `PYTHONUTF8` | experiment with `LocaleStdin` | P1 (process guard allowed commands) | yes: `read_event()` reads bytes as `utf-8-sig`, replace, in all four hooks (duplicated on purpose: `-I` has no sibling imports); non-dict event or `tool_input` passes | `test_every_hook_decodes_stdin_as_utf8_and_strips_a_bom`, `test_process_guard_ignores_malformed_events_without_a_traceback` |
| F-06 | Role leak: a worker rooted in the PM checkout loaded the PM PreCompact hook and wrote the PM's note | settings inspection + code | P2 | yes: skip when `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` (set only for workers by `child_env`) | `test_a_worker_rooted_in_the_pm_checkout_does_not_write_the_note` |
| F-07 | Note handling: BOM hid the first heading; a stray non-UTF-8 byte or a CRLF note made the whole snapshot fail; `os.replace` blocked by an editor lost the snapshot; `splitlines()` split the PM text at U+2028 | reproduction | P2 | yes: `utf-8-sig` + `surrogateescape`, `split("\n")`, replace retry then in-place write, tmp always removed, catch-all so compaction is never blocked | `test_snapshot_keeps_a_bom_note_stray_bytes_and_unicode_line_separators`, `test_snapshot_falls_back_to_an_in_place_write_when_replace_stays_blocked` |
| F-08 | Brittle state: damaged `ctx-nudge` state, non-dict `usage`, a non-numeric token field, a malformed budget file, or a failing budget check made a hook raise (a nudge or the agreements injection silently missing) | reproduction | P2 | yes: sanitising `load_state`, atomic `save_state`, skip malformed usage (`TypeError`/`ValueError`), `over_budget` type guards, "budget check failed" line | `test_ctx_nudge_damaged_state_degrades_to_nothing_fired`, malformed-usage (3 spellings), `test_malformed_budget_file_cannot_drop_the_agreements` |
| F-09 | Monitoring gap: `pm-supervisor.ps1` watched only `agents.json` (`[]`), so finished, stalled or dead CLI workers were never reported; also no clean exit code, `agents.json` read without `-Encoding UTF8` | live data + code | P1 (the reason the PM "forgot") | yes: CLI watch via `cli_worker.py status --all --json` (bounded 45 s), events `dead_launcher`/`stalled`/`finished`, one-shot fault events, `-CliStallMinutes`, `-Python`, `exit 0` | `test_pm_supervisor.py` (5 tests; skip without PowerShell) |
| F-10 | Untracked tool: `purge_tmp.py` (PM cleanup) existed only in `.tmp/pm-scripts`, no tests, no argv validation | file listing | P3 | yes: tracked copy with usage errors and tests | `test_purge_tmp.py` (16) |
| F-11 | Documentation drift: README "Not moved" line, PM-hook description, guard claim | README vs code | P3 | yes (README once, at the end) | n/a |
| F-12 | `process_guard` can log twice for a worker rooted in the canonical checkout | settings inspection | P3 | no, documented (README Guard hooks) | n/a |
| F-13 | `test_slot.py` reclaim race when two waiters reclaim the same dead slot | code inspection, not reproduced | P3 | no, residual | n/a |
| F-14 | PID reuse could make a recycled `launcher_pid` look alive | reasoning | P3 | no, residual (a dead-launcher worker then stays `busy` until the PID is free; the supervisor also reports `stalled`) | n/a |
| F-15 | Registry reader treats a worker literally named `workers` as the wrapper key | code inspection | P3 | no, residual | n/a |

Sibling sweep (bug-class discipline). Decode class: all four hooks and every `stdin`, `read_text` and `open` of hook state/note/budget files. Non-atomic write class: registry, `ctx-nudge` state, PM note. Unbounded state class: busy status. Not changed because no defect was found: `gemini-launch.ps1`, `gemini-ws.ps1`, `int_delta_tests.ps1`, `cache_check.py`, `usage_breakdown.py`, `context_audit.py`, `workflow_metrics.py`, `test_slot.py` (read and exercised by their existing tests).

## Stale-copy table (`.tmp/pm-scripts` vs tracked `tools/agent-workflow`, compared on the base commit)

| File | Relation | Canonical | PM action |
|---|---|---|---|
| `test_slot.py` | identical | tracked | delete the copy |
| `cli_worker.py` | differs (296 lines, older) | tracked | delete the copy |
| `context_audit.py`, `usage_breakdown.py`, `cache_check.py` | differ, older | tracked | delete; repoint the wake checklist `cache_check.py` path |
| `pm-supervisor.ps1`, `gemini-launch.ps1`, `gemini-ws.ps1`, `int_delta_tests.ps1` | differ, older | tracked | delete; repoint the memory `gemini-launch.ps1` path |
| `purge_tmp.py` | the origin of the new tracked copy (this task adds validation and tests) | tracked after merge | delete after merge; repoint the callers to `tools/agent-workflow/purge_tmp.py` |
| `purge-locked.ps1` | not in scope, untracked | none | keep until reviewed |

PM cleanup list (nothing was deleted by this task): after merging, repoint the paths above, then delete the nine copies named in the table (all but `purge-locked.ps1`). Task-specific scripts, prompts and `verify_any.py` stay. Both `cache_check.py` and `purge_tmp.py` belong in `tools/agent-workflow`: `cache_check.py` was already tracked (the copy was stale), `purge_tmp.py` is now tracked with tests.

## Configuration impact and audit

Impact: PM tooling only; no product service, model, GPU or provider setting. New user-facing settings: `status --all`, `status --json`, supervisor `-CliStallMinutes` and `-Python`.

| Item | Config path | Validation | Example/doc | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `cli_worker.py status --all/--json` | CLI flags | argparse | README "Starting workers" | `test_cli_worker_live.py` status tests (non-default `--all`, `--json`) | configurable |
| `-CliStallMinutes` (default 60; 0 disables) | supervisor param | `[int]` | README "Supervisor" | `test_pm_supervisor.py` stalled test (non-default) and disabled test | configurable |
| `-Python` (default project `.venv`) | supervisor param | path checked by the child start; failure reported as `cli_status_failed` | README | `test_pm_supervisor.py` (a stub interpreter) | configurable |
| `STALE_LOCK_SECONDS = 30`, `REPLACE_ATTEMPTS = 40`, `REPLACE_WAIT_SECONDS = 0.05` | module constants | tests patch them | comments in source | stale-lock and replace-retry tests | protocol-bound (local file-lock mechanics; no deployment choice) |
| `LOG_TAIL_BYTES = 262144` | module constant | n/a | comment | tail-bound test | protocol-bound (bounded parser limit) |
| Supervisor status call bound 45 s | script literal | n/a | comment | `cli_status_timeout` test | safety-bound (a hung child must not stall the poll loop) |
| `0x1000`, `259` in `pid_alive` | literals | n/a | named in the docstring | pid tests | protocol-bound (Win32 constants) |
| Precompact `GIT_TIMEOUT_SECONDS` 20, `GIT_STATUS_LINES` 15 (unchanged) | constants | n/a | comment | n/a | safety-bound / test-only unchanged |

No `defect` literal remains in the changed path.

## Tests

Commands (all through the slot limiter, `-n 2`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, basetemp/TEMP/TMP under `.tmp/wfaudit`):
`D:/.../.venv/Scripts/python.exe -B D:/.../tools/agent-workflow/test_slot.py -- <venv python> -m pytest -q -n 2 -p no:cacheprovider --basetemp=... tools/agent-workflow/tests` gives **798 passed**.

New or changed test files: `test_cli_worker_live.py`, `test_hook_robustness.py`, `test_pm_supervisor.py`, `test_purge_tmp.py` (new); `test_cli_worker.py` and `test_precompact_snapshot.py` (+2 lines each, `delenv` of the worker switches because the suite runs inside workers).

`image_correction` import origin: the venv resolves `image_correction` to the canonical checkout `D:\Project_github\Enhance_Diffusion_model_pipeline\src\image_correction\__init__.py` (the canonical `.venv` is shared read-only). These tools do not import it.

Lint: `ruff check tools/agent-workflow` printed `All checks passed!`. `ruff format --check tools/agent-workflow` printed:

```text
31 files already formatted
```

## Mutants (copy of `tools/agent-workflow` under `.tmp/wfaudit/mut`, focused tests, `-x`)

| # | Mutation | Result |
|---|---|---|
| M1 | `pid_alive` always true | killed (`test_pid_alive_distinguishes_a_running_and_an_exited_process`) |
| M2 | stale lock never broken | killed (`test_stale_registry_lock_is_broken_and_a_fresh_one_is_not`) |
| M3 | log number ignores existing logs | killed (`test_next_log_number_never_reuses_a_log_of_a_retired_namesake`) |
| M4 | launcher crash does not mark the worker | killed (`test_a_launcher_that_cannot_start_the_worker_leaves_it_in_error_not_busy`) |
| M5 | `process_guard.read_event` decodes cp1252 | killed (`test_every_hook_decodes_stdin_as_utf8_and_strips_a_bom`) |
| M6 | precompact ignores the worker switch | killed (`test_a_worker_rooted_in_the_pm_checkout_does_not_write_the_note`) |
| M7 | `removesuffix("\r")` removed in `without_snapshots` | **survived: equivalent for the real path** (`read_text` already translates CRLF; the strip only guards a direct call). Not a test gap worth a test of internals |
| M8 | no in-place fallback after blocked replace | killed (`test_snapshot_falls_back_to_an_in_place_write_when_replace_stays_blocked`) |
| M9 | supervisor ignores `launcher_alive == false` | killed (`test_a_busy_worker_whose_launcher_died_is_reported`) |
| M10 | `ctx_nudge` catches `KeyError` instead of `TypeError` | first run **survived** (test used only a string value); fixed by parametrising the test with `[1]` and `{"n": 1}`; killed on rerun |

## not_run

- Linux branches (`killpg`, `os.kill(pid, 0)` in `pid_alive`/`kill_tree`): no Linux host here.
- `test_pm_supervisor.py` skips without PowerShell, so it does not run on Ubuntu CI unless `pwsh` exists; it ran locally on PowerShell 5.1.
- A live hook probe in a real PM session, worktree worker and root worker: model calls are forbidden; hook activity was proven from state files and logs only. The SessionStart events seen in worktree logs may come from a plugin, so they are not conclusive.
- A real compaction and a real `claude -p` launcher crash: not provoked; simulated with test doubles.
- mypy: the project config covers `src/image_correction` only (`strict`); `tools/` is outside it, so it was not run.
- Mutants beyond the ten above; Hypothesis property tests (no new grammar or parser was added).

## Handoff

**Current status:** the audit is complete and the fixes are in the worktree, uncommitted. Files: `cli_worker.py`; `hooks/{ctx_nudge,precompact_snapshot,process_guard,session_context}.py`; `pm-supervisor.ps1` (CRLF in the working copy, LF in the index like its siblings); `purge_tmp.py` (new); `README.md`; the four new test files; two small edits to existing tests; this file.

**What was already done:** findings F-01..F-11 fixed with regression tests; full suite 798 passed; ruff clean; mutants run; README updated once; scratch `.tmp/wfaudit` removed.

**What the next agent (PM) must do:** review and commit; do not run the CI-starting push without the user's go-ahead (decision 258, R3 code reaches main once at the batch merge). After the merge: repoint `cache_check.py`, `gemini-launch.ps1` and `purge_tmp.py` callers, then delete the stale copies in `.tmp/pm-scripts` (list above). Start the supervisor so it watches CLI workers (the old process, if running, has the old code). Decide whether the root-checkout worker double hook (F-12) deserves a settings change; record F-13..F-15 as residuals.

**What must not be repeated:** do not re-audit the eight unchanged scope files; do not use `os.kill(pid, 0)` on Windows; do not write the registry or note in place; do not add sibling imports to hooks (`-I`); do not call the live registry, `agents.json` or `settings.local.json` in tests.

# Attempt 2

`sonnet-wfaudit2` (DevOps/Developer, Claude Sonnet 5.5, effort high), on `bdcfb0e3` + reviews `e74c466e`, `3375397d`. Uncommitted in the worktree.

## Findings

| ID | Sev | Status | Fix and evidence |
|---|---|---|---|
| F-01 = R-04a | P1 | fixed | `purge_children`/`purge_older`/`archive_remove` refuse `pm-state`, `pm-archive`, `models`, `.venv`, `runs`, `.secrets`, `cli-jobs`, `agy-work/_results` at any depth, and any target that is, contains or lies inside a busy worker's cwd; unreadable/malformed registry refuses all; refusals printed, `archive-remove` exits 1. Tests: per-name × 3 entry points, Gemini pair, target-as-protected, busy cwd equal/inside/contains, malformed registry ×5, Hypothesis property. |
| F-02 | P2 | fixed | `retire` refuses a live launcher/worker; `--force` only for busy entries with no recorded PID; `start` refuses reusing a retired name with a live process; `run_turn` writes its result only if the registry session id still matches. |
| F-03 = R-01, R-05 | P2 | fixed | `live_log`/`context_of` skip non-dict events and non-numeric/Infinity/huge usage; deep nesting caught; split on `"\n"` only (U+2028 safe). |
| F-04 = R-02 | P2 | fixed | `worker_pid` recorded right after `Popen`; `status` shows `worker_alive`/`worker=alive/DEAD`; `send` refuses while it lives. |
| F-05 = R-03 | P2 | fixed | Lock file holds `"<pid> <token>"`; live owner never broken; dead owner broken at once; ownerless broken by age; `(st_ino, st_mtime_ns)` re-check after rename with `os.link` restore; `__exit__` unlinks only its own token. |
| F-06 | P3 | fixed | `pm-supervisor.ps1` reads Gemini results `-Raw -Encoding UTF8` (CRLF kept). |
| F-07 | P3 | fixed | `precompact_snapshot.py` honours `AGENT_WORKFLOW_STATE_DIR`. |
| F-08 + R-04b | P3 | fixed | Junction/link removal via `os.rmdir`/`os.unlink`, success only if the entry is gone; counts and "kept (link)" truthful. |
| R-04c | P3 | fixed | Walks never follow links/junctions (reparse-point attribute on Windows). |
| R-04d | P3 | fixed | README wording. |

None rejected.

## Sweep (bug classes)

- **Deletion entry points:** `purge_children`, `purge_older`, `archive_remove`, `_archive_reports`, `_size`, `_remove`/`_remove_link` share one protected/busy check and one link-safe walk.
- **Registry writers:** `update_entry`, `mark_error`, `run_turn`, `retire`, `start`, `send` all guard on live processes or session id.
- **Stream-log readers:** `live_log`, `status`, `ctx_nudge`, `run_turn`, `session_context`, `cache_check`, `usage_breakdown`, `workflow_metrics` use `split("\n")` and dict/number guards.

## Configuration impact and audit

| Item | Class | Evidence |
|---|---|---|
| `PROTECTED_NAMES`, `PROTECTED_PAIRS`, placeholder rule (`README.md` only) | safety-bound | refusal tests per name |
| `AGENT_WORKFLOW_STATE_DIR` in `precompact_snapshot.py` | configurable | override test in `test_hook_robustness.py` |
| registry `worker_pid`, lock `"<pid> <token>"` | protocol-bound | lifecycle and lock tests |
| `STALE_LOCK_SECONDS` (30), `LOG_TAIL_BYTES` | protocol-bound (unchanged) | ownerless-by-age test |

No runtime or product configuration changed.

## Tests

- `tools/agent-workflow/tests`: **869 passed** (one run, `-n 2`, through `test_slot.py`; `image_correction` imported from the worktree `src`).
- `test_purge_tmp.py`: 49 passed at the final mutant baseline.
- Windows junction tests ran. POSIX-only branches use platform monkeypatches.

## Lint

`ruff check`: All checks passed. `ruff format --check`: 13 files already formatted. flake8: only pre-existing E203 at `ctx_nudge.py:178`. mypy: Success, no issues in 2 source files (`tools/` is outside the configured mypy scope).

## Mutants (scratch copy, 11)

M1 busy cwd inside target, M2 `runs` dropped, M3 registry fails open, M4 any nested dir is placeholder, M6 live lock broken, M7 foreign lock removed, M8 send ignores worker, M9 session id unchecked, M10 retire ignores process, M11 `splitlines`: all KILLED. M5 (link removal always "success") first SURVIVED; added `test_remove_link_reports_success_only_when_the_entry_is_really_gone`; re-run KILLED. Baseline unmutated: green.

## Residuals

- PID reuse could make a recycled PID block `send` or a lock (fail-closed).
- Check-then-delete race with a worker starting concurrently.
- Cloud-placeholder reparse points are treated as links.
- Numeric-field malformedness in offline analysis scripts (P3).
- `purge-children`/`purge-older` CLI exit 0 even when refusing (only `archive-remove` exits 1).

**PM decision pending user review:** a nested `.secrets`/`models` containing only `README.md` is treated as a checkout placeholder and does not block worktree removal; entry names are listed, contents never opened or printed.

## not_run

- Real POSIX run of the lock and `killpg` branches (monkeypatched tests only).
- A real `claude` process (doubles only).
- Ubuntu CI.

## Handoff

**Current status:** all fix-list items implemented in the worktree, uncommitted; tools suite 869 passed; lint clean; scratch `.tmp/wfaudit2` removed.

**What was already done:** F-01..F-08 and R-01..R-05 fixed with regression tests, a Hypothesis property, and 11 mutants; README updated once.

**What the next agent (PM) must do:** review and commit. At merge keep canonical `--advisor` and `model_usage_summary` in `cli_worker.py` from `e5417055`; do not reimplement them. No CI-starting push without the user's go-ahead (decision 258). Record the residuals above and the pending placeholder decision in `tasks/STATUS.md`. Restart the supervisor so it runs the new code.

**What must not be repeated:** do not re-audit unchanged files; no `os.kill(pid, 0)` on Windows; no real `purge_tmp.py` against the canonical `.tmp`; do not open `.secrets/`; do not re-run the mutants that are killed.

## PM integration fix after the a2 delta re-review (Gemini RETURN, round 2 of 2)

| Finding | Fix (`tools/agent-workflow/purge_tmp.py`) | Test |
|---|---|---|
| NF-01 P1 (data loss): purging inside a protected tree (`purge-older .tmp/pm-state 0`) deleted ledgers | `_protected_ancestor` checks the target and every ancestor up to the project root; `purge_children`/`purge_older` refuse a protected parent; `_refusal` checks ancestors before the link shortcut | `test_purging_inside_a_protected_tree_is_refused`, `test_a_link_inside_a_protected_tree_is_refused` |
| NF-02 P2: `archive_remove` used `shutil.rmtree`; also found by the PM's new test: `_inside_project` resolved a junction worktree, so the command archived and deleted the tree behind the link | `_link_location` keeps a link's own (contained) location; removal goes through `_remove`; a tree left partially counts as refused | `test_archive_remove_removes_a_junction_worktree_as_a_link_only`, `test_archive_remove_counts_a_tree_left_partially` |
| NF-03 P3: case-sensitive protected names on NTFS | names case-folded (stricter on POSIX, fail closed) | `test_a_case_variant_of_a_protected_name_at_depth_is_refused`, parametrised `PM-State`, `.Secrets` |

Checks: `tools/agent-workflow/tests` 881 passed (`-n 2`); ruff check/format clean; mypy clean on `purge_tmp.py`. Mutants 6/6 killed (case fold, ancestor check, link location, parent refusal, partial count, ancestor-before-link). Sweep: every entry point (`archive-remove`, `purge-children`, `purge-older`) now resolves links without following them and checks ancestors. Two review rounds used; accepted by the PM with these fixes (decision 112 limit).
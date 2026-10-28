# T-GUARD: three PM guards that print only on violation (decision 503)

R-IDs: none (workflow tooling); decisions 165, 500, 501, 503. Risk class: process lifecycle and tool authorization.
Worktree `.tmp/worktrees/r3-guard-503`, branch `r3-guard-503-20261028`. No git writes, no `.claude/settings*.json` edit.

## Step 0

**Unknowns (none changes the user-visible behaviour; each has a conservative default)**

| # | Unknown | Evidence | Choice |
|---|---|---|---|
| 1 | Input shape of the `ArtifactData` tool | PM transcript `96764d52-...jsonl` lines 141488, 142425, 142715: `tool_input` = `{action, url, collection, doc_id, data, if_version}`; `action: "batch"` carries `writes: [{op, collection, doc_id, data, if_version}]`. Not an `mcp__` name. | The guard checks single `set` AND every `batch` write with `op: set` (the PM creates most questions through `batch`; checking only top-level `set` would leave the main path open). |
| 2 | Name of the PM's lint script | No such script is tracked (grep `prepush`: none) | `push_guard.lint_command` is a config text; today's value describes the step and names `prepush_mark.py`. The PM must put the real command there. |
| 3 | Process names of the watchers | `pm-supervisor.ps1` (tracked); `ci_wait_private.ps1` is untracked (continuation note: "`ci_wait_private` (bg ...)") | Matched as substrings of the process command line (config list), so it works for `pwsh -File ...\x.ps1` on Windows and Linux. |
| 4 | `git push --dry-run` / `-n` | git-push(1) | Not blocked (it pushes nothing). |
| 5 | Push target undeterminable (`git -C $dir push`, `--git-dir`, git failure) | brief: block only when the marker is *provably* missing | Fail open, one crash-log line where an exception occurred. |

**Plan.** (1) `hooks/pm_invariants_config.json` + loader/validator in `hooks/pm_invariants.py` (reuses `guard_config` validators). (2) `pm_invariants.py` PostToolUse hook: rate-limited, state `.tmp/pm-state/pm-invariants.json`, four rules (a)-(d), records Read of `*.result.md`. (3) `push_guard` section in `guard_config.json` + `guard_config.py` schema; `check_push` in `tool_guard.py`; `prepush_mark.py`. (4) `ArtifactData` question guard as a new `hooks/question_guard.py` (own PreToolUse entry; the `tool_guard.py` shell matcher stays untouched). (5) Tests, mutants, ruff, mypy, docs line in `tools/agent-workflow/README.md`.
Finish line: new tests green through `test_slot.py`, ruff/mypy clean, 3-6 mutants killed, settings snippet below.

**Configuration impact.** New user/deployment values: check interval, unpushed age, note age, watcher process markers, git/process-list timeouts (`pm_invariants_config.json`); push guard mode, marker dir, lint command (`guard_config.json` `push_guard`); question guard mode + required field name (`question_guard` in `guard_config.json`). Each: validated, in the committed profile, missing value refused, non-default override test. Literals kept in source: state/registry file locations and result-file suffix `.result.md` (artifact-bound: paths written by `cli_worker.py`, `pm-supervisor.ps1`, agy runner), hook JSON output shape (protocol-bound).

**Bug classes.** False positives that block work: only guard 2 can block, only `git push`, never dry-run, undeterminable target passes; guards 1 and 3 never block on their own errors (3 blocks only a malformed question). Hook crash: whole `main()` wrapped, exit 0, nothing printed (guard 1 prints "pm_invariants config invalid: ..." for a bad config only). Windows process names: command-line match, `.exe`/`pwsh`/`powershell` agnostic; listing by `Get-CimInstance` via PowerShell on Windows, `/proc` on Linux, `ps -eo args` as the fallback. Push-target spelling: `git -C a -C b push`, `cd d && git push`, `& git.exe push`, chained `commit && push`, `git -c k=v push`, `--git-dir`. Chained commit+push needs the marker of the post-commit HEAD, which cannot exist before the commit, so it blocks (intended).

## Progress log

1. Config: `hooks/pm_invariants_config.json` (+ validator in `pm_invariants.py`); `push_guard` and `question_guard` sections in `guard_config.json`/`guard_config.py`.
2. `hooks/pm_invariants.py` rules (a)-(d), rate limit (stamp before check), Read markers (mtime of `pm-invariants-reads/<hash>`, no shared-state race).
3. `tool_guard.py` `check_push` (`_git_call`, `_push_reasons`, `HEAD_MOVERS`), `prepush_mark.py`.
4. `hooks/question_guard.py`; the observed `ArtifactData` input shape is in its docstring and Step 0 row 1.
5. Tests: `test_pm_invariants.py` (96), `test_push_guard.py` (42), `test_question_guard.py` (39); `test_tool_guard.py` sets `push_guard` mode `off` in its `CFG` (its `git push` cases test the force rules).
6. README rows; mutants; ruff/mypy.

## Settings snippet for the PM (not applied; `.claude/settings.local.json`)

Add to `PreToolUse`:
```json
{
  "matcher": "ArtifactData",
  "hooks": [{
    "type": "command",
    "command": "D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe",
    "args": ["-B", "-I", "D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/hooks/question_guard.py"],
    "timeout": 30
  }]
}
```
Add to the `hooks` list of the existing `PostToolUse` `"*"` matcher (60 s: the Windows process listing can take several seconds):
```json
{
  "type": "command",
  "command": "D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe",
  "args": ["-B", "-I", "D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/hooks/pm_invariants.py"],
  "timeout": 60
}
```
Guard 2 needs no wiring: `tool_guard.py --git-mode pm` is already registered. Before wiring, set `push_guard.lint_command` in `guard_config.json` to the real prepush lint command, and make that script call `python -B -I tools/agent-workflow/prepush_mark.py <repo>` only when every section is clean. Until the lint writes markers, every PM `git push` is blocked (intended).

## Configuration audit

| Value | Class | Where | Override test | Refusal test |
|---|---|---|---|---|
| check interval, unpushed age, note age (10/30/60) | configurable | `pm_invariants_config.json` | `test_interval_override`, `test_unpushed_age_override`, `test_note_age_and_marker_overrides` | `test_invalid_value_is_refused_...`, `test_missing_value_is_refused` |
| result lookback (240), max paths listed (3) | configurable | same | `test_old_results_are_outside_the_lookback`, `test_listing_is_capped_...` | same |
| git and process-list timeouts (10/20) | configurable | same | refusal only (timeouts are not observable in a fast test) | same |
| supervisor / CI watcher process markers | configurable | same | `test_note_age_and_marker_overrides` | `ci_watcher_markers`/`supervisor_markers` rows |
| push guard mode, marker dir, lint command | configurable | `guard_config.json` `push_guard` | `test_mode_off_and_warn_overrides`, `test_override_marker_dir_and_lint_command` | `test_invalid_push_guard_config_is_refused`, `test_missing_or_unknown_push_guard_field_is_refused` |
| question guard mode, collection, verified field | configurable | `guard_config.json` `question_guard` | `test_override_collection_and_field`, `test_mode_warn_and_off` | `test_invalid_question_guard_config_is_refused`, `test_missing_question_guard_section_is_refused` |
| registry/result file names, `.result.md`, `CREATE_NO_WINDOW`, tool name `ArtifactData`, ops `set`/`update` | artifact-bound / protocol-bound | source | n/a | n/a |
| `HEAD_MOVERS`, `COMMIT_ID` | safety-bound / protocol-bound | `tool_guard.py` | n/a | n/a |
| workers' silence flag `CLAUDE_CODE_DISABLE_AUTO_MEMORY` | protocol-bound (as `ctx_nudge.py`) | source | `test_process_ignores_worker_sessions` | n/a |

## Checks (run once)

- Tests through `test_slot.py`: `test_pm_invariants.py test_push_guard.py test_question_guard.py test_tool_guard.py test_guard_config.py test_guard_settings.py test_clean_checkout.py` (plus `test_hook_robustness.py test_write_guard_nested.py` earlier, unchanged since): 841 passed (771 in the earlier batch). The Linux `/proc` branch of `process_command_lines` is `not_run` here (Windows); Ubuntu CI exercises it through `test_process_listing_finds_a_real_child_by_its_command_line`.
- Mutants (copied tree, focused file, `-x`): M1 marker check inverted, M2 `commit` removed from `HEAD_MOVERS`, M3 clock-backwards guard dropped, M4 note-age `>=` to `>`, M5 whitespace evidence accepted, M6 state stamped after the check: all 6 killed.
- `ruff format --check` on the 9 touched Python files: `9 files already formatted`; `ruff check --config tools/agent-workflow/ruff.toml`: `All checks passed!`.
- mypy on the same files: 2 errors, both in untouched lines (`hooks/process_guard.py:1171` no-any-return, `tests/test_tool_guard.py:651` `tg.subprocess`); none in new code.
- Real Windows process listing (PowerShell CIM) is exercised by two tests (child found by command line; end-to-end hook output).

## Residual risks / decisions for QA

- A `cd` inside the pushing command adds candidate directories (parser limitation, `shell_targets.cwd_candidates`): the push is blocked only when no candidate repository has a marker, so `cd marked && ...` plus a push in another repository can pass.
- Rule (c) uses a 240 min lookback to avoid nagging forever about results the PM read through another channel; a result older than that is never reported.
- `pm_invariants` prints the "config invalid" line on every tool call while the config stays broken (by design: it is loud).
- `question_guard` also covers `batch` writes and `update` calls that set `options` (the brief named only `set`); the PM creates most questions through `batch`.
- Marker files are never pruned (a few bytes each).
- Scratch left behind: `.tmp/guard503/tmp2` and `tmp3` (pytest basetemp of the `guard_repo` fixture). Each holds a test junction `popen-gw*/guard-repo0/.tmp/junction_to_root` pointing at its own fixture repository; the write guard refused `rmdir` on it (it resolves the junction), so I did not retry. The PM can remove them with `purge_tmp.py` or `cmd /c rmdir` on the four junctions, then the directory. All other scratch (mutant tree, basetemp, runner) is removed.

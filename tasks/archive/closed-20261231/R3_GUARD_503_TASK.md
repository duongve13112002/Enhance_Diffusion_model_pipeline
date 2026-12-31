> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

- (Fixed in Part A, Review 1 finding 1.) A `cd` before the push used to let the start directory's marker satisfy the check; every candidate repository now needs its own marker.
- Rule (c) uses a 240 min lookback to avoid nagging forever about results the PM read through another channel; a result older than that is never reported.
- `pm_invariants` prints the "config invalid" line on every tool call while the config stays broken (by design: it is loud).
- `question_guard` also covers `batch` writes and `update` calls that set `options` (the brief named only `set`); the PM creates most questions through `batch`.
- Marker files are never pruned (a few bytes each).
- Scratch left behind: `.tmp/guard503/tmp2` and `tmp3` (pytest basetemp of the `guard_repo` fixture). Each holds a test junction `popen-gw*/guard-repo0/.tmp/junction_to_root` pointing at its own fixture repository; the write guard refused `rmdir` on it (it resolves the junction), so I did not retry. The PM can remove them with `purge_tmp.py` or `cmd /c rmdir` on the four junctions, then the directory. All other scratch (mutant tree, basetemp, runner) is removed.

## Review 1

Reviewer: Sonnet 5.5, single pass (decision 112), diff `e744c6c8..6945fd5a`. Verdict: **changes requested (1 blocking P2)**.
Checks: `test_push_guard.py test_question_guard.py test_pm_invariants.py test_tool_guard.py` through `test_slot.py`, `-n 2`: **680 passed**. `test_guard_config.py`, `test_guard_settings.py`, `test_clean_checkout.py` not rerun (implementer reports green). Mutants `not_run`: finding 1 is already pinned by an existing test, so a mutant adds nothing. Probes: 58 push spellings against a marked project repo and an unmarked second repo, plus 14 stdin cases through the real `question_guard.py` and `pm_invariants.py` processes. Scratch removed.

### Findings

| # | Sev | Where | Probe | Observed vs expected | Impact / minimal fix | Evidence |
|---|---|---|---|---|---|---|
| 1 | **P2** | `tool_guard.py:791` (candidates from `shell_targets.cwd_candidates:1996`) | cwd = marked project root; `cd <unmarked repo> && git push`, `cd X; git push origin main`, `(cd X && git push)`, PowerShell `Set-Location X; git push`, `Push-Location X; git push`, `cd X; git push` | Observed allowed for all six. Expected blocked: the pushing repo is X and its HEAD has no marker. The cwd stays a candidate, so the root's marker satisfies `any(...)`. | The usual PM cwd is the project root, whose HEAD was just marked. So `cd .tmp/worktrees/<x> && git push` (the worktree push the brief asked about) pushes an unlinted HEAD silently. `git -C X push` is blocked correctly, so only the `cd` spelling leaks. The residual-risk note calls this a parser limitation, but a normal command reaches it. Fix: when `ctx.writes().cwd_changes` is non-empty, require a marker for every candidate that is a git work tree (`all` instead of `any`) and name `git -C <dir> push` in the message. It false-blocks only a `cd` command while the cwd repo is itself unmarked, and the message says what to do. Update `test_c_dir_selects_the_pushing_repository` (it asserts the leak: `cd other && git push` == "A"). | reproduced |
| 2 | P3 | `tool_guard.py:719-732` `_push_dry_run` | `git push -o -n origin` | Observed allowed; expected blocked. `-o` takes the next word as its value, here `-n`, which is not dry-run. Same for `--push-option -n`. | Contrived. Fix: skip the value after `-o`/`--push-option`/`--receive-pack`/`--repo`. | reproduced |
| 3 | P3 | `tool_guard.py:703-713` | `git --namespace=x push`; `GIT_DIR=<other>/.git git push`; `python -c "subprocess.run(['git','push'])"` | Allowed. Redirected repository (documented fail-open), `GIT_*` environment and interpreter-run git are not covered. | The guard stops forgetting, not a deliberate bypass; add one README sentence. | reproduced |
| 4 | P3 | `_push_reasons` | `git push origin HEAD~3:main`, or a branch other than HEAD pushed from the root | The marker of HEAD is checked, not of the pushed ref. A marked HEAD lets another ref through; an unmarked root HEAD blocks the push of a worktree branch from the root. | Edge; state in README that the marker binds the repository's HEAD, not the refspec. | reasoned |
| 5 | P3 | `tool_guard.py` `HEAD_MOVERS` | `git checkout -- f && git push`, `git reset -- f && git push` | Blocked with "moves HEAD" though HEAD does not move. | Rare false block; the message tells the PM to split the command. | reasoned |
| 6 | P3 | `pm_invariants.py:185` `marker_running` | any process whose command line holds `pm-supervisor.ps1` as a word (editor, `grep`, a worker prompt) | Counts as "supervisor running", so rule (a) stays silent. | Fails silent, never a false alarm. Accept. | reasoned |
| 7 | P3 | `question_guard.py:70`; docs | `verified: ["x"]` for 3 options; field name `verified` | Decision 503 says "per-option" evidence; one non-empty string for the whole question passes and the text is not judged. The field name `verified` is in no tracked file and Step 0 does not list it as an assumption. `settings.example.json` does not list the two new hooks (the wiring snippet lives only in this task file). | Intended leniency; record `verified` as an assumption; add the hooks to the example settings at integration. | reasoned |
| 8 | P3 | marker dir | the PM can write `.tmp/pm-state/prepush-ok/<sha>` itself (allowed by `write_guard`) | The marker proves a file, not a lint run. | By design for a reminder guard; say so in README. | reasoned |

### Residual risks judged

1. `cd` candidates: **not acceptable as written** (finding 1).
2. 240 min lookback for rule (c): accepted; results read through Bash or Grep are not recorded and re-nag for up to 240 min.
3. Config-invalid line on every tool call: accepted (loud by design, only when the file is broken).
4. `question_guard` covers `batch` and `update` with `options`: accepted; a `batch` write with a missing or unknown `op` passes (fail-open).
5. Markers never pruned: accepted.
6. Leftover scratch `.tmp/guard503/tmp2`, `tmp3` (junctions): not touched by this review; the PM removes them.

### Coverage

| Dimension | Result |
|---|---|
| Push bypass: `git -C`, nested `-C`, wrappers (`env`, `command`, `time`, `nohup`, `xargs`), `bash -c`/`sh -c`/`eval`, `powershell -c`/`pwsh -c`/`cmd /c`, `&`, `iex`, `Start-Process`, quoted or split `push`, `.exe` and full paths, `$g='git'; & $g push` | clean (all blocked) |
| Alias | clean: aliases that run a push are refused by the existing `git_guard` in PM mode; a failed alias lookup also blocks |
| Marker for another HEAD / stale after a new commit / prefix or other name / other repository | clean (keyed by the full id; `test_marker_is_per_head`, `..._prefix_or_other_name...`, `test_c_dir_selects...`) |
| `cd x && git push` | **finding 1** |
| False blocks: `--dry-run`/`-n`/`--dry`, `stash push`, `log --grep push`, `commit -m 'push fix'`, `echo git push`, status/log, worker mode | clean (all allowed); commit+push in one command blocks by design (finding 5 for path-only checkout/reset) |
| Hook robustness: empty, `{`, `[]`, `null`, non-dict `tool_input`, bad `cwd`/`file_path` types | clean: exit 0, no output, for both new hooks; `tool_guard` keeps its existing behaviour (invalid config exits 2, a crash in its own check fails open and is logged to `guard-crash.log`) |
| Silent when nothing is wrong | clean (fake root: empty output; push guard silent when allowed) |
| Windows | clean: PowerShell/`cmd` spellings, drive-letter and `.exe` paths, CIM process listing, `CREATE_NO_WINDOW`, `ctypes` `pid_alive`; Linux `/proc` branch `not_run` here (Ubuntu CI) |
| Timeouts | clean: git 10 s and process list 20 s inside a 60 s hook budget; state stamped before the check |
| Configuration audit (section 5) | clean: every row has a profile value, an override test and a refusal test; the two timeouts have refusal tests only (stated) |
| Tests | clean: 680 passed; the test asserting the finding 1 leak must change with the fix |
| Docs `tools/agent-workflow/README.md` | three rows present and accurate; add the caveats of findings 3, 4, 8; `settings.example.json` (finding 7) |

## Part A (Review 1 fixes)

| Finding | Result |
|---|---|
| 1 P2 | Fixed. `_push_reasons` (`tool_guard.py`) requires a marker for every distinct candidate HEAD: the start directory's marker no longer covers a repository entered by `cd`, `Set-Location`, `sl`, `chdir`, `pushd`/`Push-Location` or a subshell. The block message hints `git -C <dir> push` after a directory change. Tests: `test_push_guard.py` (cd forms in bash and PowerShell, all-marked pass, start-repo-unmarked block, same-repo subdirectory, absolute `-C` after `cd`); the old leak assertion is gone. Known over-block: `cd sub; cd ..; git push` in one repository still needs the marker of every directory it passed through. |
| 2 P3 | Fixed: `-o`/`--push-option`/`--receive-pack`/`--repo` values are skipped, so `git push -o -n origin` is not a dry run (`PUSH_VALUE_OPTIONS`). |
| 5 P3 | Fixed: `_moves_head` ignores path-only `checkout -- f` and `reset -- f`; head-moving forms still block. |
| 7 P3 | `settings.example.json` now lists `question_guard.py` (PreToolUse, `ArtifactData`) and `pm_invariants.py` (PostToolUse, timeout 60); `test_guard_settings.py` pins both. The field name `verified` is **an assumption** (no tracked file names it): it is the `question_guard.verified_field` profile value, so the PM changes it without code. |
| 3, 4, 6, 8 P3 | Residual, by design (README states 3, 4, 8): 3 redirected repository (`--namespace`, `GIT_DIR`) and interpreter-run git are not covered; 4 the marker binds the repository's HEAD, not the pushed refspec; 6 a process whose command line merely mentions `pm-supervisor.ps1` counts as the supervisor, so rule (a) stays silent (fails silent, never a false alarm); 8 the marker is a file, not proof that a lint ran (a reminder guard, not a gate). Finding 7's leniency (one string per question is enough) is intended. |

## Part B (PID reuse in `cli_worker.py`)

**Problem.** After a reboot Windows reuses PIDs: a recorded `launcher_pid`/`worker_pid` pointed at an unrelated `cmd.exe`, so `status` showed a live worker and `send`/`start`/`retire` refused. Acting on such a PID (the only action ever taken on one is `kill_tree`) would end another program.

**Invariant.** Nothing acts on a PID unless it is provably ours: a process with that PID exists AND its creation time equals the one recorded beside the PID (within `PROCESS_TIME_TOLERANCE_SECONDS`). Any doubt is `unknown`, which refuses and never kills.

- Recording: `launcher_pid` + `launcher_created` (written with the registry update that starts a turn), `worker_pid` + `worker_created` (written right after `Popen`). All four are dropped together wherever the PIDs were dropped (`PROCESS_KEYS`), and a new turn drops stale ones.
- Creation time: Windows `GetProcessTimes` on a `PROCESS_QUERY_LIMITED_INFORMATION` handle (`windows_process_start`; a process that cannot be opened or has exited is `None`); Linux `/proc/<pid>/stat` field 22 counted after the last `)` plus `btime` from `/proc/stat`, ticks from `SC_CLK_TCK` (`posix_process_start`, `parse_stat_start`; a zombie is `None`); other platforms: existence only, so `unknown`. No psutil.
- States (`process_state`): `alive` (matching time), `gone` (no process, or another creation time = reused PID), `unknown` (identity unreadable, damaged recorded time).
- Legacy entries (PID without `*_created`, written before this change) are judged against `last_used`, which the launcher writes after it starts and before it starts the worker: launcher created after `last_used + tolerance` is `gone`, created before is `alive` (it was alive at that instant and PIDs are unique among live processes; this only makes `send`/`retire` refuse); worker created before `last_used - tolerance` is `gone`, a later one cannot be told from a reused PID and is `unknown`; no readable `last_used` is `unknown`.
- Behaviour: `status` shows `launcher=alive|DEAD|unknown`, `worker=...`, and `--json` adds `launcher_state`/`worker_state` (`alive|gone|unknown|none`); `launcher_alive`/`worker_alive` stay `true|false|null` (null = none or unknown), so `pm-supervisor.ps1` is unchanged. `send` and `start` (reused retired name) refuse an `unknown` PID with one line naming the PID, the check (`Get-Process -Id` / `ps -p`) and the remedy `send --pid-checked` or `retire --name <w> --force`; `retire` refuses it without `--force`. `--force` never overrides an `alive` process.
- Kill: `kill_tree(pid, created)` acts only when `process_state(...) == alive` and returns whether it killed; `run_turn` stops its child through `stop_worker`, which falls back to `Popen.kill()` (the handle keeps that PID ours) when no creation time could be read. The check and the kill are not atomic (microseconds).

| Value | Class | Where | Override test | Refusal test |
|---|---|---|---|---|
| `PROCESS_TIME_TOLERANCE_SECONDS` = 2.0 | safety-bound: an identity-integrity limit, not a deployment choice (it absorbs the 1 s granularity of Linux `btime` and tick rounding; a larger value only weakens the reuse check), so no profile value | `cli_worker.py` | `test_the_same_pid_and_creation_time_is_ours_within_the_tolerance`, `test_property_alive_exactly_when_...` (both sides of the bound) | n/a (constant) |
| `WINDOWS_EPOCH_OFFSET_100NS`, `STILL_ACTIVE`, `0x1000` access mask, `/proc` layout | protocol-bound | `cli_worker.py` | `test_filetime_conversion_...`, `test_linux_stat_parsing_...` | `test_linux_stat_parsing_treats_a_zombie_as_exited_and_refuses_damage` |
| `launcher_created`/`worker_created`, `--pid-checked` | registry names, operator override | registry, CLI | `test_send_refuses_an_unverifiable_pid_...` | same test (refusal without the flag) |

Tests (`test_cli_worker_identity.py`, 27, plus 9 changed fixtures in `test_cli_worker_live.py` that now record creation times): reused PID with another creation time is not alive and survives `kill_tree` (a real sleeping child is checked afterwards), same PID and time alive, boundary property (hypothesis), damaged time `unknown`, legacy launcher/worker fallback, `status` text and JSON, `send`/`retire`/`start` refusals and `--pid-checked`/`--force`, reused PID resumes without touching the stranger, Linux `stat` fixture (comm with spaces and parentheses, zombie, damage), procfs tree fixture, no-procfs fallback, FILETIME conversion, `run_turn` records `worker_created` and kills only that identity.

Checks: `test_cli_worker.py test_cli_worker_live.py test_cli_worker_identity.py test_guard_settings.py test_push_guard.py` through `test_slot.py`: **256 passed**. Mutants (copied tree, identity file only, `-x`): ignore recorded time, tolerance x5000, kill on `unknown`, legacy launcher inverted, legacy worker inverted, wrong `stat` field, `partition` instead of `rpartition`, `send` skips the unknown refusal: **8 of 8 killed** (unmutated copy: 27 passed). ruff format/check: clean on the changed files; mypy: clean on `cli_worker.py` and `test_cli_worker_identity.py` (the older `test_cli_worker_live.py` and `test_guard_settings.py` keep their pre-existing strict-mode findings). The live Linux `/proc` read is `not_run` on this Windows host (fixtures only; Ubuntu CI).

Residual risks: (1, 2: closed in Part B2 below.) (3) A legacy launcher entry across a DST fall-back hour can be judged `gone` (naive local `last_used`); new entries use epoch times. (4) A reused PID created within 2 s of the original's creation would match (the original would have to die that fast). (5) On macOS identity is unavailable, so every recorded PID is `unknown`.

## Part B2 (same bug class: registry lock and `pm_invariants.py`)

- **Registry lock** (`cli_worker.py` `RegistryLock`, `lock_owner_holds`, `boot_time`, `proc_btime`): the lock file is now `<pid> <token> <creation time>`. The lock is held only if that PID runs with that creation time (`process_state`); a reused PID is stale and is broken at once; an unreadable identity counts as held (never steal). A legacy lock (no time, or a damaged one) whose PID runs is held only if the file's mtime is not before the system boot (Windows `GetTickCount64`, Linux `btime`; tolerance 2 s, `safety-bound` as above); with no boot time known it is held. A dead PID and an ownerless lock keep the earlier behaviour (immediate / 30 s by age).
- **`hooks/pm_invariants.py`**: the duplicate `pid_alive` is removed; `launcher_gone` (and `load_cli_worker`) load `cli_worker.py` from the sibling path and use `entry_process_state(entry, "launcher")`. A busy entry whose launcher is `gone` (dead or reused PID) is not running work; `alive`, `unknown` and no-PID count as running. If `cli_worker.py` cannot be loaded the hook stays quiet (fail open). The hook has no supervisor PID check (the supervisor is found by command-line marker), so the launcher is the only PID it judges.
- **Config audit:** no new profile value; boot comparison reuses `PROCESS_TIME_TOLERANCE_SECONDS` (safety-bound). Override/refusal tests: `test_a_lock_of_its_real_owner_is_never_broken_...` (held at the bound), `test_a_legacy_lock_...` (both sides of the boot), `test_a_lock_of_a_reused_pid_...`.
- **Tests:** 8 new in `test_cli_worker_identity.py` (lock records creation time; reused-PID lock broken and acquired while the stranger keeps running; real owner never broken however old; legacy lock before/after boot; unknown boot time and damaged time; unreadable identity held; dead owner broken; boot time and `proc_btime`), 2 in `test_pm_invariants.py` (replacing the `pid_alive` test: dead, reused, matching, legacy, no PID, and `busy_cli_workers`; loader failure is quiet).
- **Checks:** `test_cli_worker.py test_cli_worker_live.py test_cli_worker_identity.py test_pm_invariants.py` through `test_slot.py`: **260 passed**. Mutants (copied tree): creation-time lock always held, legacy boot comparison inverted, unknown boot time breaks the lock, `launcher_gone` inverted: **4 of 4 killed** (unmutated copy 132 passed). ruff format/check clean, mypy clean on the 4 changed files, `eol_check` clean. Scratch removed (only the earlier `tmp2`/`tmp3` junction directories remain).
- **Residuals (recorded only, per PM):** DST fall-back hour can misjudge a legacy launcher entry as `gone` (naive local `last_used`); macOS has no identity source, so recorded PIDs are `unknown` and the legacy lock rule falls back to "held" when the boot time is unknown.

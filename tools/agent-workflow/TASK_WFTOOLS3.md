# TASK_WFTOOLS3 attempt 1 (sonnet-wftools3, Sonnet 5.5, effort high)

Tooling only (`tools/agent-workflow/**`, no R-ID, CI ignores it). Branch `agent-workflow-20261010c`. Not staged: footer rule 2 (PM stages) was followed over the brief's `git add`; the PM runs `git add tools/agent-workflow`.

## Result
- **Item 1:** `cli_worker.py start --autocompact-window N|off` (default `230000`), env `CLAUDE_CODE_AUTO_COMPACT_WINDOW` in that worker's child process only, stored as `autocompact_window` in the registry (`null` for `off`), applied on every `send`, never changed by `send`; legacy entries stay unset. `--ctx-nudge` default `170000`; nudge text rewritten (task-file checkpoint, names the window, keeps "Nothing was compacted.", no "retire" advice); `start` refuses a nudge at or above the window. Optional PreCompact marker: **skipped** (reason in README "Context policy": PreCompact cannot add context for the model and the channel that can is not in the research notes, so it would be a guess).
- **Item 2:** `hooks/process_guard.py` classifies command positions only. Heredoc bodies, comments, PowerShell here-strings, quoted arguments of data commands and string-literal assignments are skipped; text a shell executes is parsed again (shell-fed heredoc, `<<<`, pipe into a shell, `bash -c`, `eval`/`iex`/`Start-Process -ArgumentList '-Command',...`, `$(...)`/backticks in double quotes and in unquoted-delimiter heredocs). The 3 logged false positives pass; negative twins and all 250 prior tests still pass. F-09..F-11 were not fixed (not cheap in this parser change; still documented).
- Live evidence of the bug class: the canonical (old) guard blocked three of my own heredoc/probe commands while I worked (`.Kill()`, `.Terminate()` in file text).

## Research evidence
| Source and version | Raw/summary | Finding | Class |
|---|---|---|---|
| `claude --version` = 2.1.296 | raw | installed CLI version | experiment |
| `claude --help` | raw | `--autocompact <auto\|tokens>` exists ("auto, or 100k-1M tokens") | documented (CLI) |
| installed binary strings (read-only `grep -a` of `claude`) | raw | `CLAUDE_CODE_AUTO_COMPACT_WINDOW`, `autoCompactWindow` present; text "CLAUDE_CODE_AUTO_COMPACT_WINDOW is set and takes precedence", "threshold is the minimum of this setting and your model's maximum context window", accepted values `auto` or 100k-1M | code inspection |
| `.tmp/context-policy/docs-research.md` (Claude Code 2.1.296 docs) | summary | env var highest precedence, range 100000-1000000, per-process, never `/autocompact` | documented |
| `.tmp/context-policy/data-report.md` | summary | 13 auto-compactions at 366-384K (mean 371K) with a 400K window; retire 2.5-5x costlier than compact | experiment |
| `.tmp/pm-state/process-guard.log` | raw | 3 false positives (first 300 characters logged; rest of the bodies reconstructed in the tests, labelled) | experiment |
| Bash/PowerShell grammar (heredoc `<<`/`<<-`/quoted delimiter, `<<<`, `$((`, `@'`/`@"` here-strings, `#`/`<# #>`) | summary | from shell knowledge, not re-read from a manual this session | **assumption**, checked by the tests |

## Configuration audit
| Config path | Validation | Example/profile | Override or refusal test | Literal class |
|---|---|---|---|---|
| `start --autocompact-window` (`230000`) | int in 100000-1000000 or `off`, else `SystemExit` | README flag table, `CLAUDE_CLI_SUBAGENTS.md` | `test_start_stores_the_default_window_and_a_custom_one`, `..._off_stores_null_and_out_of_range_is_refused`, `test_validate_autocompact_window_*` | `DEFAULT_AUTOCOMPACT_WINDOW`: configurable (derived, **assumption** until a live run: 200K + 29K observed offset) |
| `AUTOCOMPACT_MIN/MAX` 100000/1000000 | the validator | README | boundary cases in `test_validate_autocompact_window_*` (M9) | protocol-bound (documented range) |
| `AUTOCOMPACT_ENV` name | n/a | README | `test_child_env_sets_the_window_only_for_this_process` | protocol-bound (binary string verified) |
| registry `autocompact_window` | start only; `send` untouched | README | `test_send_keeps_the_stored_window_and_legacy_workers_stay_unset` (M11) | configurable |
| `start --ctx-nudge` (`170000`) | existing grammar + must stay below the window | README | `test_start_refuses_a_nudge_at_or_above_the_window`, `test_default_window_is_in_range_and_above_the_default_nudge` | configurable (user decision) |
| hook arg `--autocompact-window` | `int`, 0 = unset | n/a (internal) | `test_nudge_text_states_the_configured_window` (M12), `test_nudge_hook_receives_the_window` | configurable |
| `DATA_HEADS`, `DATA_HEAD_PATTERN`, `ASSIGN_OPS` in `process_guard.py` | n/a (fixed list) | README "Command positions only" | `CONTEXT_ALLOWED`, `NEGATIVE_TWINS` | safety-bound (classifier allowlist; narrowing only drops the skip) |
Ignored settings: none. Hidden defaults: none (the new default is a named constant with its derivation).

## Tests and mutants
Commands (limiter, `-n 2`, from the worktree; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP under `.tmp/wftools3`):
- `D:/.../.venv/Scripts/python.exe -B D:/.../tools/agent-workflow/test_slot.py -- D:/.../.venv/Scripts/python.exe -m pytest -q -n 2 -p no:cacheprovider --basetemp <wt>/.tmp/wftools3/bt3 tools/agent-workflow/tests` -> **390 passed** (guard file 250 -> 321: 71 new tests incl. 3 Hypothesis properties; new launcher/registry tests in `test_cli_worker.py`, 2 new nudge tests).
- `ruff format --check --config tools/agent-workflow/ruff.toml tools/agent-workflow` -> `21 files already formatted`; `ruff check ...` -> `All checks passed!`; `mypy --ignore-missing-imports` on the 3 changed scripts -> `Success: no issues found in 3 source files`.
- Hypothesis: derandomized `ci` settings in the tests (300/300/200 examples); exploration pass on a scratch copy, randomized, 5000 examples each: 5 property tests passed. Properties: any heredoc body (quoted delimiter; unquoted without `$`/backtick) or here-string body never changes the verdict of the surrounding command; a shell-fed heredoc with a guarded verb always blocks.
- Mutants (12, scratch copy of `tools/agent-workflow`, focused test file each, `-x`): M1 shell-fed heredoc unscanned, M2 unterminated heredoc hidden, M3 double-quote substitutions ignored, M4 heredoc skipped inside executed text, M5 data-command strings not blanked, M6 comments not skipped, M7 `((`-shift read as heredoc, M8 pipeline producer arguments not scripts, M9 window lower bound exclusive, M10 env var always set, M11 `send` rewrites the window, M12 nudge omits window: **all 12 killed**. Runner: scratch `mutate.py` (deleted).

## not_run
- Live `claude` worker with the new env var (PM smoke): confirm compaction fires near 200K with `230000`, and the 170K nudge text arrives.
- Linux branch of `venv_python()` / `killpg`; Ubuntu CI (does not cover `tools/`).
- Process-guard against a real PowerShell/Bash execution of the heredoc forms (the classifier is text-only); `--autocompact` flag path (not used).
- Mutants beyond the 12; mypy on tests.
- Residuals F-09..F-11 and process substitution `bash <(echo ...)` remain open.

## Residual risks (all fail-open only in the documented "not inspected" classes)
- Command text built in a variable and run later; interpreter code; `sudo -u root bash` is covered for heredocs (any-word shell test) but not as a word-level wrapper.
- A heredoc misread by the parser stays code only when it has no terminator line; a deliberately forged terminator (`echo ${x:-<<EOF}` plus a line `EOF}`) could hide text (needs intent; the hook is an accident guard).
- The 230000 default rests on the measured offset being constant.

## Follow-up: PM role for the context nudge and loop warning (user, 2026-10-10)
- `hooks/ctx_nudge.py --role worker|pm` (default `worker`, behaviour unchanged). PM role: nudge at the passed thresholds (`300000,350000` in the README block) naming `.tmp/pm-state/pm-continuation.md`, asking for a rewrite of the snapshot (decisions, running workers and Gemini jobs, pending user questions, next steps), saying compaction is near 370K and the PreCompact hook only appends a mechanical snapshot; no "retire", no "task file". Loop warning window defaults to 4 for PM (explicit `--loop-window` wins, `0` disables), text suggests polling and waiting for the supervisor or task notification; warns only. State file `ctx-nudge/pm-<session>.json` (worker files unchanged).
- New arg `--compaction-near` (default 370000, the user's 400K window minus the measured ~30K offset) so the figure is configurable; `DEFAULT_LOOP_WINDOW`/`PM_COMPACTION_NEAR` classified configurable (override and zero tests).
- README "PM session hooks" bullet has the ready-to-copy `PostToolUse` block (JSON parses; args `--role pm --thresholds 300000,350000 --loop-window 4`). `.claude/settings.local.json` not touched.
- Tests (6 new in `tests/test_ctx_nudge.py`): PM text, PM thresholds/once-per-threshold and `--compaction-near` override, PM loop default 4 / override / disabled, worker defaults unchanged (5-call window, original texts, explicit `--role worker` identical), PM/worker state separation. Full tooling suite: **396 passed**; ruff format/check and mypy clean.
- Mutants P1-P6 (pm loop default, state prefix, PM nudge text, PM loop text, worker default window, compaction-near ignored): all 6 killed.
- not_run: the PM hook in a live PM session (needs the user's settings edit); whether the PM's real compaction point is 370K.

## Attempt 2 (Gemini review FAIL, PM triage)
Bug classes fixed, each with a sibling sweep (probe lists in `tests/test_process_guard_consumers.py`):
| Id | Result | Fix |
|---|---|---|
| F-01 line continuation | Not a bypass by the PM's inputs, but only by luck: after `` ` `` + newline the pipe flag was lost (`Get-Process p \| `+newline+`Stop-Process` was **allowed**, reproduced) | Continuation consumed by the tokenizer (bash joins, PowerShell breaks the word; `
` and `
`); both PM inputs plus `
`, pipe, glued-word and numeric-target twins are tests |
| F-02 string piped into an evaluator | Fixed (also old bug) | `_reader()`: `iex`/`Invoke-Expression`, `source`, `.`, `eval`, shells (incl. `powershell -Command -`, `pwsh -`) run their input; a bare string/here-string piped to any code reader is parsed; `echo`/`printf`/`Write-Output` arguments only for a known executor (keeps `echo "$msg" \| gh ...` data); `[scriptblock]::Create('...')` / `.InvokeScript('...')` literals parsed |
| F-03 assignment prefix | Fixed (also old bug) | `_strip_assignments()`: `$x=`, `$x =`, `$x =cmd`, `[type]$x=`, `$env:X=`, `$script:x=`, `$x+=`, `${x}=` (tokenizer keeps `${name}` one token), `$h.Name=`, `$null =`, chains; the right-hand side is a command position, a lone literal stays data |
| F-04 `source /dev/stdin <<EOF` (regression) | Fixed | Invariant inverted: a heredoc/`<<<` body is skipped only when **every reader in the pipeline is a known data command or an interpreter** (`DATA_CONSUMERS`, `INTERPRETER_NAMES`); every other consumer (unknown names, `xargs`, `awk`, `ssh`, `ksh`, `sudo -u root bash`, `sed -e e` / `s///e` / `w`) gets the body parsed as code |
| F-05 parse-failure verbs | Confirmed gap: `LOOSE_VERB` lacked `kill`, `.Kill(`, `.Terminate(`, `Invoke-Cim/WmiMethod`, `iwmi`, `Remove-Cim/WmiInstance/Object`, `killall5`, `pskill64`, `terminate` | Pattern extended; test forces `_parse` to raise for **every** blocked example in the suite (`BLOCKED_BASH`/`BLOCKED_PS`) and checks every classifier verb name is covered; nesting deeper than `MAX_DEPTH` now also fails closed on a guarded verb (was fail-open) |
| F-06 audit rows | Added below | |

**Deviation to confirm (PM):** the PM list put `python`/`python3` among consumers whose heredoc is code. They run stdin as *Python*, which the guard never inspects; parsing the body as a shell script would block the logged false positive 3 (README text with the method-call words) that this task must keep allowed. Interpreters therefore stay a separate, documented skip class (`INTERPRETER_NAMES` + `python*`), outside the data allowlist and excluded from the Hypothesis property. Change `_reader()` if the PM prefers the stricter reading and accepts losing replay 3.

Configuration audit additions (F-06):
| Config path | Validation | Example/profile | Override or refusal test | Literal class |
|---|---|---|---|---|
| `ctx_nudge.py --role worker\|pm` (default `worker`) | argparse `choices` | README PM block | `test_pm_*`, `test_worker_defaults_are_unchanged_by_the_pm_role` | configurable |
| `--compaction-near` (default `PM_COMPACTION_NEAR` 370000) | int | README PM block | `test_pm_nudge_fires_once_per_threshold_and_names_a_configured_compaction_point` (385000) | configurable (user's 400K window minus measured ~30K offset) |
| PM loop window default (`DEFAULT_LOOP_WINDOW["pm"]` = 4; worker 5) | int, `0` disables | README PM block (`--loop-window 4`) | `test_pm_loop_warning_defaults_to_four_and_only_warns`, `test_pm_loop_window_can_be_overridden_or_disabled` | configurable |
| PM thresholds `300000,350000` | existing grammar | README PM block | `test_pm_nudge_*` | configurable (passed by PM settings, not a default) |
| PM state prefix `pm-` | n/a | n/a | `test_pm_and_worker_state_do_not_collide` | protocol-bound (file naming) |
| `PM_NOTE` path text | n/a | n/a | `test_pm_nudge_names_the_continuation_note_and_never_the_worker_advice` | protocol-bound (the continuation-note path) |
| guard `DATA_CONSUMERS`, `INTERPRETER_NAMES`, `EVALUATORS`, `STDIN_EXECUTORS`, `SED_EXECUTES`, `LOOSE_VERB` | fixed lists | README "Command positions only" | `test_process_guard_consumers.py` | safety-bound (classifier allowlists; adding a name only widens what is skipped, tested per list) |

Checks (all on the final bytes): `test_slot.py ... pytest -q -n 2 tools/agent-workflow/tests` -> **718 passed**; `ruff format --check` -> `22 files already formatted`; `ruff check` -> `All checks passed!`; `mypy --ignore-missing-imports` on the 3 scripts -> `Success: no issues found in 3 source files`.
- New file `tests/test_process_guard_consumers.py` (322 tests incl. 4 Hypothesis properties: non-allowlisted consumer gets a heredoc / `<<<` / pipeline body as code; non-allowlisted consumer gets a piped literal as code; data consumers skip the heredoc; an assignment prefix never hides a command). Exploration: randomized, 4000 examples each, 9 property tests (both guard files) passed.
- Mutants A1-A10 (unknown consumer as data, interpreter parsed as code, evaluators unrecognised, assignments unstripped, continuation unconsumed, `kill` dropped from `LOOSE_VERB`, depth fail-open, `sed` e/w check removed, embedded script blocks ignored, piped literal ignored): **all 10 killed** (scratch runner, deleted).
- not_run: live PowerShell/Bash execution of the forms; `$s='...'; iex $s` and `Get-Content f | iex` (unknowable text, documented); process substitution `<(...)`; F-09..F-11 unchanged.

## Labels
- **Current status:** attempt 2 implemented (Gemini F-01..F-06 triaged and fixed), tested, self-reviewed; awaiting delta re-review and the PM live smoke.
- **What was already done:** Items 1 and 2 as above, docs in `README.md` and `CLAUDE_CLI_SUBAGENTS.md`, 12 mutants, Hypothesis exploration.
- **What the next agent must do:** review the parser (`_parse`, `_stream_scripts`, `_is_data_segment`) for false negatives with the pre-mortem classes (quoting, heredoc forms, PowerShell here-strings); PM runs the live smoke and confirms or corrects `DEFAULT_AUTOCOMPACT_WINDOW`.
- **What must not be repeated:** the 12 mutants and the 5000-example exploration (already clean); do not reintroduce whole-text scanning of heredoc bodies; do not use `/autocompact` or touch `~/.claude`.

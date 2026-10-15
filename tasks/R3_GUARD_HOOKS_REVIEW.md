# R3-GUARD-HOOKS review (decisions 352, 353): single pass (decision 112)

**Verdict: RETURN.** Two P1 parser bypasses (F1, F2) defeat every PreToolUse guard, and one P1 false lock (F11) hits every session start on the user's host. Fix the full list below in one attempt.

Reviewer: fresh Claude reviewer (Sonnet 5.5), commit `be70de85` vs base `9db4eb2f`, high-risk. Read-only except this file; no network, no GPU, no Git writes, `.secrets/` untouched. Probe scripts lived in `.tmp/r3-review/guardhooks/` and are removed.

## Step 0 (read-only role)

- Unknowns: live harness events (not run live); 8.3 short names (disabled on this volume, so untestable); Linux behaviour (no Linux host; CI not run).
- Plan: (1) bypass hunting through `tool_guard.evaluate` in-process, about 1,600 table probes in 8 case files; (2) false-block sweep of normal PM and worker commands; (3) hook JSON on stdin to the real scripts (crash, malformed, config-invalid, streak and flag paths); (4) P-01 lock logic, P-04, CI, WP-14, docs; (5) Hypothesis `explore` once.
- Finish line: findings with reproduction, coverage table, verdict.

## recall.py queries run

`recall.py build`, then `search`: "guard hooks block bash write", "tool_guard git argv", "streak lock reset", "interpreter inline".

## Findings index

| ID | Sev | Summary | Evidence |
|---|---|---|---|
| F1 | P1 | Unquoted bash backtick substitution is invisible to every guard | reproduced |
| F2 | P1 | `find -exec ... {} \;` and `xargs -I{}` lose their write targets | reproduced |
| F11 | P1 | SessionStart probe runs `bash` = WSL launcher here: Bash is flagged and blocked at every session start | reproduced |
| F3 | P2 | `>& file`, `<> file` redirections ignored | reproduced |
| F4 | P2 | sed `w file` command not seen as a write | reproduced |
| F5 | P2 | `cmd //c` (Git Bash form) and `powershell -NoProfile "cmd"` not read as inner shells | reproduced |
| F6 | P2 | `iwr/irm -o file`, `-O file`: single-letter parameter names ignored | reproduced |
| F7 | P2 | `Get-Item f \| Move-Item -Destination .tmp`: pipeline source not a target | reproduced |
| F8 | P2 | Worker `& (Get-Command git) commit`, `& (gcm git) commit` never see `git` as head | reproduced |
| F9 | P2 | Computed command names (`iex ('Set-'+'Content f x')`, `& ('Set-'+'Content') f x`) pass | reproduced |
| F10 | P2 | Program on stdin into `& $PY` (`"code" \| & $PY -`, here-string, `<`, `Get-Content \| & $PY`) passes | reproduced |
| F12 | P3 | `pytest --help` / `python -m pytest --help` blocked; `--help` is not in `exempt_flags` | reproduced |
| F13 | P3 | Any format character (ZWJ emoji, Persian ZWNJ, soft hyphen, RLM) in a command that mentions git or a write token is blocked | reproduced |
| F14 | P3 | Safe-but-dynamic targets under the allowlist are false-blocked (`.tmp/$name`, `$PWD/.tmp/x`, pipeline `Remove-Item`, top-level globs, `mkdir -p runs`) | reproduced |
| F15 | P3 | Worker `git stash list` / `git stash show` blocked; PM `git config alias.pf "push -f"; git pf` in one command passes | reproduced |
| F16 | P3 | Residual bypass classes not listed in the README residuals | reproduced / reasoned |
| F17 | P3 | `eol_check.py --fix` drops file mode and replaces a symlink on Linux | reasoned |
| F18 | P3 | README says `eol_check` runs at session start; the SessionStart hook only probes Bash | reproduced (code) |
| F19 | P3 | Tests: no property over construct-wrapped writes; probe test uses a fake command | reasoned |

## P1 findings

### F1 (P1, correctness/security) Unquoted bash backticks are not command substitution
- Where: `hooks/process_guard.py` `_parse` (backtick handled only inside double quotes via `_substitutions`), consumed by `hooks/shell_targets.py` `walk`.
- Input (Bash, PM or worker): `` echo `rm README.md` ``, `` x=`git commit -m x` ``, `` ls `touch README.md` ``, `` echo `pytest tests` ``.
- Observed: allowed. `dbg.py` shows one `echo` command with words `` `rm `` and `` README.md` ``; no target, no inner command.
- Expected: block (write outside the allowlist; worker git commit; pytest outside the slot). `$(rm README.md)` is blocked; the backtick form is the same construct. `` echo `echo x > README.md` `` is blocked only because the `>` token trips the trigger.
- Impact: any guard (write, worker git, pytest, inline interpreter) is bypassed with one pair of backticks.
- Minimal fix: in `_parse`, treat an unquoted backtick pair as `$( )` and recurse (same path as the double-quoted case); add the construct to the wrapper property test (F19).
- Bug class: nested-command construct not parsed. Siblings probed: `$(...)` (blocked), `"…`…`"` (blocked), `<(...)`, `eval`, `bash -c` (blocked), here-doc `$(...)` (blocked).

### F2 (P1, correctness/security) `{}` placeholders drop the targets of `find -exec` and `xargs -I`
- Where: `process_guard._parse` splits at `{}`; `shell_targets` `_external_targets` / `find` handling then sees `;` or an empty argv.
- Input: `find src -name '*.py' -exec sed -i s/a/b/ {} \;`, `... -exec sed -i s/a/b/ {} +`, `find . -type f -exec chmod 644 {} \;`, `find . -name '*.orig' -exec mv {} .tmp/ \;` (source moved out), `find . -name x | xargs -I{} rm {}`, `... | xargs -I {} sh -c 'rm {}'`, `git ls-files | xargs -I{} rm {}`, `cat list | xargs -I{} cp {} README.md`.
- Observed: allowed. `-exec rm -f {} \;` is blocked, but only because `rm` has no usable path; `sed -i`, `mv`, `chmod`, `cp`, `touch` forms pass.
- Expected: block. `{}` stands for an unknown file, so a find or xargs placeholder target must be treated as run-time built (blocked), as `$f` already is.
- Impact: in-place edits (`sed -i`), moves and deletes of tracked files by a very ordinary idiom.
- Minimal fix: parse `{}` as a literal word (it is not a shell brace group when glued/standalone in an argument position) and map a `{}` target to the run-time-target problem.
- Bug class: placeholder tokens. Siblings probed: `find -exec ... +`, `-ok`, `-execdir`, `xargs -I{}`, `-i`, `-n1`, `parallel`.

### F11 (P1, platform/lifecycle) The SessionStart probe picks the WSL `bash.exe` and locks Bash for the session
- Where: `hooks/tool_health.py:162-170` (`subprocess.run(["bash", "-c", "echo ok"])`), `guard_config.json` `tool_broken.probe_command`.
- Input: run `python -B -I hooks/tool_health.py session-start` on this host (`probe_bash.py`, `e2e` run).
- Observed: `CreateProcess` searches System32 before PATH, so `bash` is `C:\Windows\System32\bash.exe` (WSL launcher, "Windows Subsystem for Linux must be updated"), exit 1, UTF-16 output. `shutil.which("bash")` says Git Bash, but `subprocess` does not use it. `session_start` then calls `flag(..., "Bash", ...)` (mode `block`) and `tool_guard` answers every Bash call with exit 2 (verified by feeding the real hook JSON: rc=2, `[tool-broken] Bash`). The message text is also garbled (NULs of the UTF-16 stderr).
- Expected: the probe tests the Bash the harness uses; a launcher problem of another binary does not lock Bash.
- Impact: every session start, resume and compaction (SessionStart re-fires and `flag()` writes a newer `flagged_at`, so an earlier reset no longer applies; reasoned) locks Bash until a reset is written. Every worker starts with its Bash locked.
- Minimal fix: resolve the probe executable with `shutil.which` (or configure an absolute path per host), decode UTF-16 output or use `bash.exe` from Git for Windows explicitly; and make a failed probe a warning (`[tool-health]`), not a flag, unless the probe proves the harness cannot spawn.
- Bug class: PATH resolution differs between `subprocess` and the shell. Siblings probed: other `subprocess` calls use `git` (resolves the same way as the harness, fine).

## P2 findings

- **F3** `hooks/process_guard.py` `_strip_redirects`: `echo x >& README.md` (target is the next word; `rest == "&"` is taken for a stream copy), `1<> README.md`, `exec 3<>README.md`. Observed allowed, expected block (`>&file` writes). Fix: treat a bare `>&` followed by a non-digit word as a file target; give `<>` a write target. Class: redirection grammar. Siblings: `&>`, `>|`, `2>`, `*>` (handled).
- **F4** `hooks/shell_targets.py` `_sed_targets`: `sed -n 'w README.md' x`, `sed '/a/w README.md'`, `sed -e '1w f'`. Only the `s///w` flag is read (via `pg.SED_EXECUTES`). Expected block. Fix: parse the `w`/`W` command and the `w` flag file operand. Siblings: `sed -i` (blocked), `sed -s`, `s///w` (blocked).
- **F5** `hooks/shell_targets.py` shell launchers: Git Bash `cmd //c "del README.md"`, `cmd.exe //k`; positional `powershell -NoProfile "sc README.md x"` (no `-Command`). Expected block. Fix: accept `//c`, `//k` and a first non-option positional as the command text. Class: launcher argument forms.
- **F6** `_param_values` requires `len(name) >= 2`: `iwr http://x -o README.md`, `irm ... -O README.md`. `-OutFile` is blocked. Fix: allow one-letter names for cmdlets where they are documented aliases.
- **F7** `_ps_targets` Move-Item: `Get-Item README.md | Move-Item -Destination .tmp` ignores the pipeline source when `-Destination` is given, so the tracked file is removed. Fix: a Move-Item with no literal source is a pipeline source target; block.
- **F8** `& (Get-Command git) commit -m x`, `& (gcm git) commit` (worker mode): split into two commands, `git` never a head. Fix: a parenthesised head expression that mentions `git` plus a following write word is a dynamic head.
- **F9** Names built by concatenation or `-f`: `iex ('Set-'+'Content README.md x')`, `& ('Set-'+'Content') README.md x`, `$c='Set-'+'Content'; & $c README.md x`. The trigger regex sees `Set-` and `Content` apart. Fix: a dynamic head or `iex` argument containing `+`/`-f` and a quote is a run-time-built command; block when any write verb fragment (`Set-`, `Out-`, `Remove-`, `-Content`) appears.
- **F10** `hooks/tool_guard.py` `check_inline`: `elif not cmd.name.startswith("$") and _reads_program_from_stdin(...)` skips `$` heads, so `"print(1)" | & $PY -`, `$code | & $PY -`, `Get-Content x.py | & $PY -`, `& $PY - < x.py` and a here-string pipe all pass. The task treats `& $PY` as python (deviation), but only for `-c`. `python -` with the same forms is blocked. Fix: drop the `$` exclusion for stdin (keep it for `$PY script.py`).

## P3 findings

- **F12** `pytest --help` and `python -m pytest --help` are blocked ("outside the test slot"). The task file (I-5) says `--help` passes; `guard_config.json` `pytest_slot.exempt_flags` has `--collect-only`, `--co`, `--version` only. Fix: add `--help`, `-h` to the config, or correct the task note.
- **F13** `tool_guard.evaluate` blocks any command with a `Cf` character when a guarded trigger matches: `git commit -m "emoji 👨‍💻"` (U+200D), Persian text with U+200C, `co­operate` (U+00AD), `cli_worker send --prompt` with U+200F (all blocked, reproduced). The rule exists against hidden verbs; it is safe but blocks legitimate text. Workaround: message file plus `git commit -F`. Fix: block only when the Cf character sits inside a word that, with the character removed, forms a guarded verb.
- **F14** False blocks, all safe-direction: `Set-Content ".tmp/$name.txt"`, `echo x > "$PWD/.tmp/x"`, `$p=".tmp\x"; Remove-Item -Recurse -Force $p`, `Get-ChildItem .tmp -Filter *.log | Remove-Item`, `rm -rf .tmp/r3-*`, `rm .tmp/*.log`, `Remove-Item .tmp\*.log` (top-level glob), `mkdir -p runs`, `mv x.log runs/`. The temp-cleanup rule (section 6) makes the glob and pipeline cases common. Fix: resolve variables assigned a literal earlier in the same command, treat a glob whose directory part is allowlisted as below it, and accept `mkdir -p <allowed dir>`. Not blocking.
- **F15** Worker `git stash list` / `git stash show` are read-only but not in `readonly_subcommands`. PM mode: `git config alias.pf "push -f"; git pf` in one command passes (alias set and used in the same command), as do `git push $a` and `git push @('-f')`. Both are fail-open edge cases of the PM-only force-push rule; the permission deny layer (`settings.example.json`) does not catch them either.
- **F16** Residual bypass classes, all probed and passing: `awk` (`print > f`, `-i inplace`, `system()`), formatters that rewrite tracked files (`ruff format`, `ruff check --fix`, `black`), BITS and downloaders (`Start-BitsTransfer`, `WebClient.DownloadFile`, `certutil -urlcache`, `bitsadmin`, `reg export`, `expand.exe`), metadata tools (`attrib`, `icacls`, `takeown`, `fsutil`, `.IsReadOnly =`, `.Attributes =`), `Set-Alias z Set-Content; z README.md x`, `$f=[IO.File]; $f::WriteAllText(...)`, reflection/`Add-Type`, `eval 'echo x' '>' f`, `busybox rm`, `uv run python -c "a\nb"`/`poetry run python -`, `python -c "$code"`, nested `bash -c "python <<EOF..."`, dynamic pytest heads (`x=pytest; $x tests`, `` `echo pytest` tests ``, `& (gcm pytest)`), worker `cp $(which git) .tmp/g; .tmp/g commit`, `[Diagnostics.Process]::Start`, `WScript.Shell.Run`, `git.cmd`. The README residual list names only interpreter internals, launcher spoof, 8.3 and `cd`. Fix: add these to the README residuals (or close the cheap ones: `ruff`/`black` as write verbs).
- **F17** `eol_check.fix` writes a new file and `os.replace`s it: on Linux a tracked `755` script loses its mode (shows as a mode change in `git diff`) and a tracked symlink becomes a regular file. Fix: `shutil.copymode` before the replace and skip symlinks (`path.is_symlink()`).
- **F18** `tools/agent-workflow/README.md` says `eol_check.py` "runs at session start (hook F) and in CI". Hook F's SessionStart command is `tool_health.py session-start` (Bash probe and PATH length only); the EOL check runs after Write/Edit/shell. Fix the sentence.
- **F19** Tests: the Hypothesis properties cover quoting, read-then-write chaining, git subcommand names, crash handling and case variants. None wraps a known write in each supported construct (backtick, `find -exec`, `xargs`, `cmd //c`, redirect spellings), which would have found F1-F5. `test_session_start_probe` monkeypatches the probe command, so the real `bash` resolution (F11) is untested. Fix: add a wrapper-table property and one test that runs `probe()` with the config's `probe_command`.

## Deviations (task file) assessed

| Deviation | Fail-closed? |
|---|---|
| Worker merge job needs `--no-commit --no-ff`, `--squash` or `--abort`, built-in strategies, `git add` only in `--worktree` | Yes. Narrower than a plain merge; `git merge x`, `-c`, `-C`, other strategies blocked (probed). |
| `& $PY` treated as python | Yes for `-c`, multi-line code and runner forms; **No for the stdin forms (F10)**. |
| Reset file must be strictly newer than the flag | Yes. A same-tick reset does not clear; cannot lock forever (rewrite the file). `reset > flagged_at` also re-locks after F11's re-flag. |
| 8.3 names via `realpath`, no `GetLongPathNameW` | Reasoned yes: `os.path.realpath` expands an existing short name to the long path before the tracked-file check; not testable here (8.3 disabled), documented as untested. |

## Coverage table

| Dimension | Result |
|---|---|
| P-03 write guard (aliases, `-LiteralPath`/`-FilePath`, subexpressions, `[IO.File]`, `Copy-Item -Destination`, junctions, case, `/` vs `\`, `..`, UNC, drive-relative, Git Bash `/c/`) | About 450 forms blocked correctly; gaps F1-F9 |
| P-05 git argv (`-c alias`, `-C`, `--git-dir`, env, `;`, `&&`, `\|\|`, `\|`, subshell, `&`, `git.exe`, quoting, PM force-push spellings) | Strong; gaps F8, F15, F16 |
| P-13 inline interpreters | Static `-c`, multi-line, heredoc, `python -` blocked; gaps F10, F16 |
| P-15 pytest via `test_slot.py` / `int_delta_tests.ps1` | Launchers allowed; static forms blocked; dynamic heads F16; `--help` F12 |
| False blocks (Read/Edit/Write/Grep/Glob, `.tmp`, `runs`, `cli_worker`, `test_slot`, git reads, PM `git -C <wt> commit`, here-string commit messages) | Never blocked: Read/Edit/Write/Grep/Glob (e2e), `.tmp` literal writes, commit with heredoc/here-string. False blocks F12-F15 |
| P-01 streak/lock/reset | Streak counts harness errors only (ordinary `Exit code N` and interrupts do not count), per tool and session; Monitor depends on Bash; PowerShell, Write, other sessions unaffected (e2e); strict reset; no lock-forever. F11 |
| Hook crash/invalid input (e2e) | Malformed, empty, binary, non-object, null `tool_input`, int `command`/`cwd` pass; invalid config or `--git-mode` blocks shell tools only; Write/Read pass; oversize command blocks only with a guarded trigger. Clean |
| Merge job (`worker-merge`) | Requires `--worktree`; `cli_worker` validates cwd under `worktrees_dir`. Clean |
| P-04 `eol_check.py`, CI steps | `eol_check` clean on the worktree; `-z`, `:(literal)` pathspecs correct; F17. `cpu-ci.yml` step shard 1 only; `agent-workflow-ci.yml`: SHA-pinned actions, `contents: read`, concurrency, 15 min, 6 pins match `requirements-dev.txt`, no secrets, no heavy work. Not run: the Ubuntu job |
| WP-14 `worker_progress.py` | Worker-only flag, `.md` inside the root, atomic replace with retry, never blocks, replaces only its section. Clean |
| P-07 `[ps-error-hidden]`, P-12 read router | Warn-only, configurable, tests present. Clean |
| `cli_worker.py` changes | `--tool-guard`, `--git-guard`, `--task-file` validated; legacy deny fallback; merge needs tool guard. Clean |
| Configuration audit | Every field required, unknown keys refused, `--config` contained, override and refusal tests exist. F12/F11 show config defaults that disagree with the task note or the host |
| Windows vs Linux | Windows probed; Linux not run (F11, F17 are platform-dependent); path forms `/c/`, `//c`, UNC tested on Windows |
| Hypothesis `explore` (2000 examples) on `test_tool_guard`, `test_process_guard`, `test_process_guard_consumers` | 937 passed in 51 s, once through `test_slot.py` |
| Docs (`docs/agent-workflow.md`, tools README, `settings.example.json`) | Consistent with code except F18; no `WORKFLOW_GUARD.md` exists in the tree (the guard text is in the tools README) |

## not_run

Live harness events and a live worker; Linux and the Ubuntu CI job; 8.3 short names; mutants (reviewer sample not needed after F1-F11).

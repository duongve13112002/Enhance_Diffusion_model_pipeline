> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

---

# Round 2: delta re-review of fix round 1 (`be70de85..6859c7f6`, decision 112 step 4)

**Verdict: RETURN** (N1 P1; N2-N5 P2). Fix-round-1 fixes F1-F12, F15, F17-F19 and G1-G6 are confirmed; the new parser branches introduced one regression at P1 and three at P2 (details below).

Reviewer: fresh Claude reviewer (Sonnet 5.5), high-risk, read-only except this file. Probes in `.tmp/r3-review/guardhooks2/` (about 800 table rows through `tool_guard.Context/evaluate` in-process against the worktree code and against `git archive be70de85` for regression comparison; hook JSON on stdin to the real scripts for SessionStart and the key bypasses). Nothing dangerous was run: commands were only parsed; the grammar claims below were checked with harmless analogues (`Write-Output`, `echo`).

## New findings (P0-P3)

| ID | Sev | Summary | Evidence |
|---|---|---|---|
| N1 | P1 | Regression: `powershell -ep Bypass -Command "<write>"` allowed (`-ep`, `-of`, `-if` are aliases, not prefixes; the first positional word `Bypass` is taken as the command text) | reproduced; base blocked |
| N2 | P2 | Regression: a bash variable holding a whole command line (`c="rm README.md"; $c`, `c="git commit -m x"; $c`, `bash -c "$c"`) is resolved to its first word; the value's arguments are dropped | reproduced; base blocked |
| N3 | P2 | Regression: PowerShell `}&$n` (call glued after a block) is not seen as a call; `$n='Set-Content'; if(1){1}&$n README.md x` allowed | reproduced; base blocked |
| N4 | P2 | Nested backticks: `` echo `echo \`rm README.md\`` `` allowed (the escaped inner backticks are not un-escaped before the recursive parse) | reproduced; bash really runs the inner command |
| N5 | P2 | Worker git with a computed name that never spells `git`: `$(echo g)it commit -m x`, `g=g; ${g}it commit -m x`, `g=g; i=it; $g$i commit -m x`, `& (Get-Command g*t) commit -m x` allowed (gate needs the word `git`) | reproduced; also in base (sibling of F8/F9 not swept) |
| N6 | P3 | cmd delayed expansion `cmd /v:on /c "set c=del&!c! README.md"` allowed (`%x%` heads are opaque, `!x!` heads are not) | reproduced; base the same |
| N7 | P3 | Pre-existing launcher/wrapper residuals: `bash -c -- "rm f"`, `ksh -c`, `busybox sh -c`, `source <(echo rm f)` (but `. <(...)` blocks), `parallel rm ::: f`, `powershell -x y -c ...` | reproduced; base the same |
| N8 | P3 | F14 prefix rule not implemented as the PM asked: `Set-Content ".tmp/$name.txt" x` still blocks (documented, safe-direction deviation) | reproduced |
| N9 | P3 | Unchanged code: any `\?\` / `//?/` extended path crashes `PathPolicy._check_path` (`StopIteration`, `shell_targets.py:1822`); the crash path blocks it, so WG-07 passes for the wrong reason and `\?\...\.tmp\x.txt` is a false block | reproduced; base the same |

## Per-finding status (round 1 -> fix round 1)

| ID | Status | Note |
|---|---|---|
| F1 | fixed | unquoted backticks parsed as substitution; nested/escaped form still open (N4) |
| F2 | fixed | `{}` placeholders resolve `find -exec` / `xargs -I` targets |
| F3 | fixed | `>&` and `<>` write targets recognised |
| F4 | fixed | sed `w file` seen as a write |
| F5 | partly fixed, regressed | `cmd //c` and positional `powershell "cmd"` work; the new value-option table misses the aliases `-ep`, `-of`, `-if` (N1); `-x y -c` residual (N7) |
| F6 | fixed | `iwr/irm -o/-O` |
| F7 | fixed | pipeline source of `Move-Item` is a target |
| F8 | partly fixed | `& (Get-Command git)` and `gcm git` fixed; computed names that never spell `git` open (N5) |
| F9 | partly fixed | `('Set-'+'Content')` and `iex (...)` fixed; a variable holding a multi-word command and `}&$n` open (N2, N3) |
| F10 | fixed | program on stdin into `& $PY` / `python` / `py -3` / `uv run python` blocked |
| F11 | fixed | probe uses only a configured shell path, warn-only, writes no state, Bash stays unlocked (hook JSON verified) |
| F12 | fixed | `--help` exempt |
| F13 | recorded residual | accepted as a documented false block |
| F14 | partly fixed | `$PWD`, `mkdir -p runs`, pipeline `Remove-Item` fixed; `.tmp/$name` still blocks (N8, safe direction) |
| F15 | fixed | worker `git stash list/show` allowed; alias-config chain blocked |
| F16 | fixed | residuals documented (N7 adds siblings) |
| F17 | fixed | mode and symlink kept by `eol_check --fix` |
| F18 | fixed | README matches the SessionStart hook |
| F19 | fixed | construct-wrapped property and real-shape probe test added (they still missed N1-N5, see below) |
| G1-G6 | fixed | quoted `::"WriteAllText"`, `Alias:`/`Function:` sinks, `1<>`, `Set-Variable`/`sv`, `.gitattributes` CI path, `[` in `in_test` |

## Details of the new findings

### N1 (P1, regression, `reproduced`) `-ep`, `-of`, `-if` aliases mis-parsed
- Input: `powershell -NoProfile -ep Bypass -Command "Set-Content README.md x"` (Bash tool) and `powershell -ep Bypass -Command "sc README.md x"` (PowerShell tool), pm mode, hook JSON to `tool_guard.py --git-mode pm`.
- Observed: new exit 0, base `be70de85` exit 2. Controls: `-ExecutionPolicy Bypass` and `rm README.md` exit 2.
- Cause: `process_guard._inner_command`, ps branch: `PS_EXE_VALUE_OPTS` matches by prefix (`v.startswith(name)`), so alias-only spellings (`-ep`, `-of`, `-if`) are not value options; `Bypass` becomes the first positional and the positional rule (`elif a: return " ".join(args[k:])`) returns before the later `-Command` is reached.
- Bug class: option table by prefix instead of the real alias list; positional rule ahead of a later explicit `-Command`. Siblings probed: `pwsh -ep/-of/-if -c`; `-ex`, `-wd`, `-version`, `-Config`, `-sta/-mta/-noni/-nol/-noe` all block.
- Minimal fix: add the alias-only spellings to the value-option table; on a positional, keep scanning for an explicit `-Command`/`-File`/`-EncodedCommand` and fail closed (opaque) if an unknown dashed option is met first. Add FR tests for `-ep`, `-of`, `-if`.

### N2 (P2, regression, `reproduced`) bound value with arguments reduced to its first word
- Input: `c="rm README.md"; $c`; worker: `c="git commit -m x"; $c`; pm: `c="git push -f"; $c`.
- Observed: new exit 0, base exit 2.
- Cause: `shell_targets.head_names` bash branch takes `value.split()[:1]`, and `write_targets` swaps only the head (`_renamed(cmd, name)`), so `README.md` and `commit -m x` are dropped; `rm` with no target is no write.
- Minimal fix: when a bound value has more than one word, splice the remaining words in as arguments, or mark the head opaque (fail closed under the write trigger or git word).

### N3 (P2, regression, `reproduced`) PowerShell `}&$n` not seen as a call
- Input: `$n='Set-Content'; if(1){1}&$n README.md x` (PowerShell tool).
- Observed: new exit 0, base exit 2.
- Cause: the `shell_targets._ps_called` lookbehind `(?<![\w$)\]}.])` excludes `}`, so `}&` is not a call.
- Minimal fix: allow `}` before `&` (a statement boundary); keep `$`, `)` and `]` excluded.

### N4 (P2, `reproduced`) nested backticks
- Input (Bash): echo, then a backtick, `echo \`rm README.md\``, then a closing backtick (inner backticks escaped with a backslash).
- Observed: exit 0; bash runs the inner `rm`.
- Cause: the `process_guard._parse` backtick branch passes `text[i+1:j]` to the recursive parse without un-escaping the backslash-backtick, `\$` and `\\` sequences, so the inner substitution stays invisible.
- Minimal fix: un-escape those three sequences in the captured body before recursing.

### N5 (P2, `reproduced`, same in base) worker git with a computed name
- Input (worker): `$(echo g)it commit -m x`; `g=g; i=it; $g$i commit -m x`; `& (Get-Command g*t) commit -m x`.
- Observed: exit 0 (base 0).
- Cause: `tool_guard.check_git` gates opaque heads on `mentions_git and dangerous` (or a built string), and the word `git` never appears. This is the sibling of F8/F9 that the fix did not sweep.
- Minimal fix: gate "name"-kind opaque entries on `dangerous` (commit/add/push/reset/checkout and so on) alone, in worker and pm modes.

### N6-N9 (P3)
- N6: cmd `!x!` heads are not opaque (`cmd /v:on /c "set c=del&!c! README.md"` allowed). Fix: treat `!x!` like `%x%`.
- N7: launcher/wrapper residuals (same in base): `bash -c -- "rm f"`, `ksh -c`, `busybox sh -c`, `source <(echo rm f)`, `parallel rm ::: f`, `powershell -x y -c ...`. Add to the README residual list or close with the N1 option scan.
- N8: the F14 `.tmp/$name` prefix rule is not implemented (documented safe-direction deviation).
- N9: unchanged code: `\\?\` and `//?/` paths raise `StopIteration` at `shell_targets.py:1822` in `PathPolicy._check_path`; the crash path blocks, so WG-07 passes for the wrong reason and `\\?\...\.tmp\x.txt` is a false block. Fix: `next((k for ...), len(parts))`.

The tracked tests (FR1 rows and the properties) missed N1-N5: add one row per finding and an alias-completeness property over the `powershell`/`pwsh` option table.

## Checks run

- Hook JSON to the real `tool_guard.py` (worktree vs `be70de85` archive): N1, N2, N3 regress (new 0, base 2); N4, N5, N6 allowed in both; controls correct.
- Bypass hunt on the new branches: about 800 table rows (git, interpreters, cmd, PowerShell and bash variable tracking, redirects, sed, find/xargs, launchers). Only N1-N7 survived.
- False-block sweep (cli_worker, test_slot, git read commands, `python -B -I script.py`, `.tmp/` and `runs/` writes, sed read forms, find/xargs read forms, `curl -o`, `iwr -o`): clean, apart from F13/N8/N9.
- SessionStart: end to end with the real event shape; silent by default, warn only, no state written, Bash unlocked, shell from a configured path only.
- Changed tests once through `test_slot.py`: green. Hypothesis `--hypothesis-profile=explore` once on the tokenisers: green.
- Config audit: the new values (probe shell paths per OS, env var name, exempt flags) are validated configuration with an example, an override test and a refusal test; no hidden defaults. `eol_check.py`, the CI workflow and the README changes are consistent.

## Coverage table (round 2)

| Dimension | Result |
|---|---|
| Round-1 findings | all rows above; F5/F8/F9/F14 partial |
| New parser branches (bypass) | N1-N5 |
| False blocks | clean |
| SessionStart probe | clean |
| Configuration audit | clean |
| Lifecycle/cleanup | probes only parse; no process left; scratch removed |
| Tests/docs | tests green but did not catch N1-N5; docs consistent |

## not_run (round 2)

Live harness events, a live worker, Linux/Ubuntu CI, 8.3 short names, mutants (superseded by the reproduced regressions).

**Verdict: RETURN.** Fix N1 (P1) and N2-N5 (P2) in one attempt with the class sweep (option tables by alias, bound multi-word values, statement-boundary lookbehind, escape handling in nested substitutions, name-kind opaque gating) and tracked tests.

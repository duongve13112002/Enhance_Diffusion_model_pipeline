> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review: R3-GUARD-HOOKS Fix Round 1 (Commit `6859c7f6` on `be70de85`)

**Reviewer:** Independent Cross-Family Security Reviewer (Gemini, Decision 112 Step 4 Single Pass)  
**Target:** Claude Code Hook Guards for Agent Sessions  
**References Reviewed:** [notes/delta.diff](notes/delta.diff), [notes/R3_GUARD_HOOKS_TASK.md](notes/R3_GUARD_HOOKS_TASK.md), [tasks/R3_GUARD_HOOKS_REVIEW.md](tasks/R3_GUARD_HOOKS_REVIEW.md), [tasks/R3_GUARD_HOOKS_REVIEW_GEMINI.md](tasks/R3_GUARD_HOOKS_REVIEW_GEMINI.md), and workspace source files under `tools/agent-workflow/`.

---

## 1. First-Round Findings Verification (F1–F19 & G1–G6)

Every first-round finding was re-examined against the new code in commit `6859c7f6`:

| ID | Status | Exact Input Traced | Mechanism & Verification Result |
|---|---|---|---|
| **F1** | **Fixed** | `Bash`: ``echo `rm README.md` `` | [`process_guard.py:545-555`](tools/agent-workflow/hooks/process_guard.py#L545-L555) extracts unquoted backticks into `seg_subs`. The walker recurses via `self.text`, identifying `rm` with target `README.md`. BLOCKED. |
| **F2** | **Fixed** | `Bash`: `find src -name '*.py' -exec sed -i s/a/b/ {} \;` | [`process_guard.py:557-566`](tools/agent-workflow/hooks/process_guard.py#L557-L566) keeps `{}` as word text. `_find_exec` extracts `sed -i s/a/b/ {}`; `_sed_targets` records target `{}`. [`PathPolicy._check_path`](tools/agent-workflow/hooks/shell_targets.py#L1817-L1847) inspects `{}` outside allowed directories. BLOCKED. |
| **F3 / G3** | **Fixed** | `Bash`: `echo x >& docs/a.md` and `echo x 1<> docs/a.md` | [`process_guard.py:618-647`](tools/agent-workflow/hooks/process_guard.py#L618-L647) sets `pending_dup` for bare `>&` and records non-digit targets; `_strip_redirects` preserves `<>`. [`shell_targets.py:1530`](tools/agent-workflow/hooks/shell_targets.py#L1530) matches `">" in r.op`, capturing `docs/a.md` for both `>&` and `1<>`. BLOCKED. |
| **F4** | **Fixed** | `Bash`: `sed -n 'w docs/a.md' x` and `sed -f script.sed x` | [`shell_targets.py:1163-1231`](tools/agent-workflow/hooks/shell_targets.py#L1163-L1231) implements GNU sed script scanner `_sed_writes`; `w`, `W`, `e`, uninspected `-f`, or unparsed commands fail closed into `writes.problems`. BLOCKED. |
| **F5** | **Fixed** | `Bash`: `cmd //c "del docs\a.md"`; `PowerShell`: `powershell -NoProfile "sc docs/a.md x"`; `Bash`: `bash -xc 'rm docs/a.md'` | [`process_guard.py:97`](tools/agent-workflow/hooks/process_guard.py#L97) `CMD_COMMAND_OPT` accepts `//?[ckr]`; line 947 accepts first positional argument after value options for `powershell`; line 949 matches clusters `-[A-Za-z]*c[A-Za-z]*`. BLOCKED. |
| **F6** | **Fixed** | `PowerShell`: `iwr http://x -o docs/a.md` | [`shell_targets.py:1088-1093`](tools/agent-workflow/hooks/shell_targets.py#L1088-L1093) dropped the `len(name) >= 2` constraint, allowing prefix `-o` to match `outfile` for `iwr`/`irm`. BLOCKED. |
| **F7** | **Fixed** | `PowerShell`: `Get-Item docs/a.md \| Move-Item -Destination .tmp` | [`shell_targets.py:1060-1064`](tools/agent-workflow/hooks/shell_targets.py#L1060-L1064) checks `cmd.piped_in` with empty path values on `Move-Item` and records `writes.problems`. BLOCKED. |
| **F8** | **Fixed** | `PowerShell`: `& (Get-Command git) commit -m x` | [`shell_targets.py:1495`](tools/agent-workflow/hooks/shell_targets.py#L1495) `PS_COMPUTED_HEAD` classifies `& (...)` as opaque; [`tool_guard.py:650-654`](tools/agent-workflow/hooks/tool_guard.py#L650-L654) blocks opaque code combined with `mentions_git` and `dangerous` subcommands. BLOCKED. |
| **F9** | **Fixed** | `PowerShell`: `iex ('Set-'+'Content docs/a.md x')` and `& ('Set-'+'Content') docs/a.md x` | [`shell_targets.py:1323`](tools/agent-workflow/hooks/shell_targets.py#L1323) `trigger_text` strips `'+'`, matching `WRITE_TRIGGER`; `BUILT_STRING` matches concatenation; `head_names` returns `None` for expressions. [`tool_guard.py:1698-1701`](tools/agent-workflow/hooks/tool_guard.py#L1698-L1701) blocks on opaque constructs + trigger. BLOCKED. |
| **F10** | **Fixed** | `PowerShell`: `"print(1)" \| & $PY -` | [`tool_guard.py:756-758`](tools/agent-workflow/hooks/tool_guard.py#L756-L758) removed `not cmd.name.startswith("$")`; `_reads_program_from_stdin` applies universally to all interpreter invocations. BLOCKED. |
| **F11** | **Fixed** | `SessionStart` with broken / unconfigured Bash | [`tool_health.py:1853-1863`](tools/agent-workflow/hooks/tool_health.py#L1853-L1863) `probe_shell()` uses strictly explicit configured paths (`probe_shell.windows.paths` or `CLAUDE_CODE_GIT_BASH_PATH`), never searching PATH. Lines 1907–1931 make failed probes warn-only (`[tool-health]`), completely removing `flag()`. Bash is NEVER locked by probe failure. |
| **F12** | **Fixed** | `PowerShell`: `pytest --help`; `Bash`: `python -m pytest -h` | [`guard_config.json:730`](tools/agent-workflow/guard_config.json#L730) added `"--help"` and `"-h"` to `exempt_flags`. [`tool_guard.py:801`](tools/agent-workflow/hooks/tool_guard.py#L801) skips commands containing exempt flags. ALLOWED. |
| **F13** | **Documented Residual** | `Bash`: `git commit -m "emoji 👨‍💻"` | Task file lines 438, 558, and README lines 656 document fail-closed blocking of `Cf` format characters next to guarded verbs as an accepted safety invariant (workaround: `git commit -F <file>`). Documented residual. |
| **F14** | **Fixed** | `PowerShell`: `$name='a'; Set-Content ".tmp/scratch/$name.txt" x`; `Bash`: `echo x > "$PWD/.tmp/scratch/x"`; `Bash`: `rm .tmp/*.log`; `PowerShell`: `mkdir runs` | [`shell_targets.py:1440-1469`](tools/agent-workflow/hooks/shell_targets.py#L1440-L1469) `_expand_target` resolves literal variable bindings and unbound leading `$PWD`; line 1825 verifies wildcards directly in allowlisted directories match-by-match (cap 200); line 1839 allows `mkdir`/`md` of the allowlisted directory itself. ALLOWED. |
| **F15** | **Fixed** | `Bash`: `git stash list` (worker); `Bash`: `git config alias.pf "push -f"` (PM); `Bash`: `git push $a` (PM) | [`tool_guard.py:432`](tools/agent-workflow/hooks/tool_guard.py#L432) allows only `stash list` and `stash show` for workers; line 545 blocks runtime push arguments (`$`, `` ` ``, `%`, `@`); line 570 blocks `git config alias.*` definitions running shell (`!`) or `push`. ALLOWED / BLOCKED as expected. |
| **F16** | **Fixed** | `Bash`: `git.cmd commit -m x`; `Bash`: `eval 'echo x' '>' docs/a.md` | [`process_guard.py:725-729`](tools/agent-workflow/hooks/process_guard.py#L725-L729) `_head` strips PATHEXT (`.cmd`, `.bat`, `.com`, `.exe`); [`shell_targets.py:202-206`](tools/agent-workflow/hooks/shell_targets.py#L202-L206) joins bash `eval` words and reparses them. Remaining unmodeled tools (`awk`, `ruff`, etc.) are documented in [tools/agent-workflow/README.md#L655](tools/agent-workflow/README.md#L655). BLOCKED / Documented. |
| **F17** | **Fixed** | `eol_check.py --fix` on 0o755 script and symlink | [`eol_check.py:105-116`](tools/agent-workflow/eol_check.py#L105-L116) checks `if path.is_symlink() or not path.is_file(): return False`, and calls `shutil.copymode(path, tmp)` before atomic replace. Mode preserved, symlinks skipped. |
| **F18** | **Fixed** | Review tools README on `eol_check.py` lifecycle | [tools/agent-workflow/README.md#L26-L88](tools/agent-workflow/README.md#L26-L88) updated: `eol_check.py` runs in CI, and Hook F emits `[eol-warning]` after Write/Edit/shell. |
| **F19** | **Fixed** | Review property tests in `test_tool_guard.py` & `test_tool_monitor.py` | Added Hypothesis wrapper-table properties ([`test_tool_guard.py:1178-1209`](tools/agent-workflow/tests/test_tool_guard.py#L1178-L1209)) and unmocked probe tests ([`test_tool_monitor.py:2510-2545`](tools/agent-workflow/tests/test_tool_monitor.py#L2510-L2545)). |
| **G1** | **Fixed** | `PowerShell`: `[System.IO.File]::"WriteAllText"('tasks/STATUS.md', 'x')` | [`shell_targets.py:1587-1591`](tools/agent-workflow/hooks/shell_targets.py#L1587-L1591) `DOTNET_STATIC` accepts quoted/escaped method names; line 1700 checks against `raw` instead of `masked`. Target extracted and BLOCKED. |
| **G2** | **Fixed** | `PowerShell`: `Set-Content Alias:sc2 -Value Set-Content; sc2 tasks/STATUS.md 'x'` | [`shell_targets.py:991`](tools/agent-workflow/hooks/shell_targets.py#L991) removed `alias` and `function` from `PS_SINK_DRIVES`. Drive targets resolve as drive paths and fail closed in `PathPolicy`; [`tool_guard.py:1703`](tools/agent-workflow/hooks/tool_guard.py#L1703) blocks `ALIAS_HEADS` on write triggers. BLOCKED. |
| **G4** | **Fixed** | `PowerShell`: `Set-Variable c Set-Content; & $c tasks/STATUS.md 'x'` | [`shell_targets.py:1382-1416`](tools/agent-workflow/hooks/shell_targets.py#L1382-L1416) `_bindings` encounters bare variable name `c` from cmdlet assignment and returns `None`; `head_names` returns `None`; `opaque_constructs` adds `name`; `check_write` blocks. BLOCKED. |
| **G5** | **Fixed** | Review `.github/workflows/agent-workflow-ci.yml` paths | [`.github/workflows/agent-workflow-ci.yml:9,15`](.github/workflows/agent-workflow-ci.yml#L9-L15) added `".gitattributes"` to paths for both `push` and `pull_request`. |
| **G6** | **Fixed** | `Bash`: `test a > docs/a.md` and `[ a > docs/a.md ]` | [`shell_targets.py:1527`](tools/agent-workflow/hooks/shell_targets.py#L1527) removed `test` from `in_test`. Only `[[` suppresses redirections. Redirection `>` targets `docs/a.md`. BLOCKED. |

---

## 2. Deep Hunt: New Parser Branches Audit

### A. Security Bypasses of the Stated Invariant

The stated invariant (PM Invariant I-6) specifies:
> Any construct the parser cannot fully resolve, inside a command with a write or Git-write trigger, is blocked.

Auditing the newly added branches revealed a **critical P1 parser bypass** in [`process_guard.py:_inner_command`](tools/agent-workflow/hooks/process_guard.py#L870-L902):

#### Finding 1: `powershell /c`, `powershell /command`, and `pwsh /c` Evade Inner Command Parser
- **Severity:** `P1` (High - Security Bypass / Guard Evasion)
- **File & Line:** [`tools/agent-workflow/hooks/process_guard.py:883-898`](tools/agent-workflow/hooks/process_guard.py#L883-L898)
- **Exact Input:**
  - `powershell /c "Remove-Item tasks/STATUS.md"` (or `powershell.exe /c "sc tasks/STATUS.md 'corrupt'"`)
  - `powershell //c "Remove-Item tasks/STATUS.md"` (Git Bash POSIX slash escape)
  - `pwsh /c "Remove-Item tasks/STATUS.md"`
- **Mechanism & Trace:**
  1. In Windows PowerShell (`powershell.exe`), parameters can be indicated with a hyphen (`-`) or a forward slash (`/`) per Microsoft documentation (*"You can use a hyphen (-) or a forward slash (/) to indicate a parameter"*).
  2. In Fix Round 1, the new branch for `shell_kind == "ps"` in `_inner_command` was added:
     ```python
     elif shell_kind == "ps":
         matched, glued = _ps_opt(a, PS_COMMAND_NAMES, PS_COMMAND_ALIASES)
         if matched and (glued or rest):
             return " ".join(([glued] if glued else []) + rest)
         name = a.lower().partition(":")[0]
         if (
             _ps_opt(a, PS_FILE_NAMES, set())[0]
             or _ps_opt(a, PS_ENCODED_NAMES, PS_ENCODED_ALIASES)[0]
         ):
             return None
         if name.startswith("-") and len(name) > 1:
             if any(v.startswith(name) for v in PS_EXE_VALUE_OPTS) and ":" not in a:
                 k += 1
         elif a:
             return " ".join(args[k:])
     ```
  3. When an agent runs `powershell /c "Remove-Item tasks/STATUS.md"`:
     - `a` is `"/c"`.
     - `_ps_opt("/c", PS_COMMAND_NAMES, PS_COMMAND_ALIASES)` is called.
     - In `_ps_opt(arg, names, aliases)`, line 846 requires:
       `len(name) >= 2 and name.startswith("-") and any(n.startswith(name) for n in names)`
     - Because `name` starts with `"/"` (or `"//"`), `name.startswith("-")` is `False`. `matched` is `False`.
     - Next, `name.startswith("-") and len(name) > 1` is `False`.
     - Execution falls directly into `elif a:`!
     - `_inner_command` returns `" ".join(args[k:])`, which evaluates to:
       `"/c Remove-Item tasks/STATUS.md"`
  4. `_Walker.cmd` receives `inner = "/c Remove-Item tasks/STATUS.md"` and invokes `self.text(inner, "ps", depth + 1, True)`.
  5. In `_Walker.cmd` for this inner command:
     - `cmd.words[0]` is `Word("/c")`.
     - `cmd.head` is `0`.
     - `cmd.name` is `pg._head("/c")` $\rightarrow$ `"c"`.
     - `cmd.args` are `[Word("Remove-Item"), Word("tasks/STATUS.md")]`.
  6. In `write_targets(walked)`:
     - `_cmd_targets` calls `_ps_targets(cmd, writes)`.
     - In `_ps_targets`: `cmd.name` is `"c"`.
     - `"c"` is absent from `PS_CMDLETS`, `PS_TEMP_WRITERS`, and `PS_OUTPUT_PARAMS`.
     - `_ps_targets` does not inspect `cmd.args`.
     - `writes.targets` remains empty; `writes.problems` remains empty.
  7. In `tool_guard.check_write(ctx)`:
     - `ctx.trigger_text` matches `Remove-Item` (`triggered = True`).
     - `head_names` on `"c"` returns `["c"]` (not `None`).
     - `ctx.opaque()` is empty.
     - Because `writes.targets` is empty and `writes.problems` is empty, `check_write` returns `[]`.
  8. `tool_guard.evaluate` exits with `0` (`ALLOW`).
  9. Windows spawns `powershell.exe /c "Remove-Item tasks/STATUS.md"`, which executes `Remove-Item` and destroys `tasks/STATUS.md`.
- **Observed:** `ALLOW` (Exit 0).
- **Expected:** `BLOCK` (Exit 2).
- **Minimal Fix:**
  In [`process_guard.py:_inner_command`](tools/agent-workflow/hooks/process_guard.py#L883), normalize option prefixes (`/`, `//`) to `-` for PowerShell options before calling `_ps_opt` and testing `PS_EXE_VALUE_OPTS`:
  ```python
  elif shell_kind == "ps":
      a_opt = re.sub(r"^//?", "-", a)
      matched, glued = _ps_opt(a_opt, PS_COMMAND_NAMES, PS_COMMAND_ALIASES)
      if matched and (glued or rest):
          return " ".join(([glued] if glued else []) + rest)
      name = a_opt.lower().partition(":")[0]
      if (
          _ps_opt(a_opt, PS_FILE_NAMES, set())[0]
          or _ps_opt(a_opt, PS_ENCODED_NAMES, PS_ENCODED_ALIASES)[0]
      ):
          return None
      if name.startswith("-") and len(name) > 1:
          if any(v.startswith(name) for v in PS_EXE_VALUE_OPTS) and ":" not in a_opt:
              k += 1
      elif a:
          return " ".join(args[k:])
  ```

---

### B. False Block Audit of Normal Developer & CI Workflows

Every standard development tool and invocation required by the prompt was verified against the codebase:

1. **Core Non-Shell Tools (`Read`, `Edit`, `Write`, `Grep`, `Glob`):**
   - [`tool_guard.py:951-954`](tools/agent-workflow/hooks/tool_guard.py#L951-L954) explicitly short-circuits:
     ```python
     if not isinstance(event, dict) or event.get("tool_name") not in SHELL_TOOLS:
         return 0
     if event.get("tool_name") in NEVER_BLOCKED:
         return 0
     ```
   - These tools exit `0` immediately before any parsing, command analysis, or config checks occur. They can never be false-blocked.
2. **Writes Under Project `.tmp` and `runs` Directories:**
   - Evaluated under [`PathPolicy._check_path`](tools/agent-workflow/hooks/shell_targets.py#L1838-L1847).
   - `echo x > .tmp/file.txt`, `echo x > runs/out.log`, `Set-Content ".tmp/scratch/a.txt" "x"`, and `mkdir -p runs` all yield `rel_parts[0] in self.allowed` without tracked-file conflicts. ALLOWED.
3. **Git Read-Only Commands:**
   - In worker and PM modes, `git status`, `git diff`, `git log`, `git show`, `git stash list`, `git stash show`, `git branch -l`, `git tag -l` match `readonly_subcommands` or explicit read handlers. ALLOWED.
4. **`python -B -I script.py` Executions:**
   - In [`shell_targets.py:python_code`](tools/agent-workflow/hooks/shell_targets.py#L404), `-B` and `-I` are recognized as non-code flags; `python_code` returns `code=None, module=None, stdin=False`.
   - In [`tool_guard.py:check_inline`](tools/agent-workflow/hooks/tool_guard.py#L740), no code length or stdin violations are recorded.
   - `head_names` returns `["python"]` (not opaque). ALLOWED.
5. **`test_slot.py` Runs:**
   - Direct runner: `python -B tools/agent-workflow/test_slot.py -- python -m pytest tests/`
   - In `_Walker.cmd`, `test_slot.py` matches `self.launchers`; the launcher command sets `cmd.launcher = True` and the inner command sets `cmd.launched = True`.
   - In [`tool_guard.py:774, 799`](tools/agent-workflow/hooks/tool_guard.py#L774), `_runs_pytest` returns `False` for `cmd.launcher`, and `check_pytest` continues on `cmd.launched`. ALLOWED.
6. **`cli_worker` Commands:**
   - `python -B tools/agent-workflow/cli_worker.py notify "msg"` evaluates as a clean script execution without inline code or write targets. ALLOWED.

---

## 3. SessionStart Probe Audit

The SessionStart hook and probe logic was verified in [`tools/agent-workflow/hooks/tool_health.py`](tools/agent-workflow/hooks/tool_health.py#L1845-L1932):

1. **Shell Path Resolution (`probe_shell`):**
   - On Windows: Checks `$CLAUDE_CODE_GIT_BASH_PATH` only if it names an existing absolute file (`os.path.isabs(named) and os.path.isfile(named)`). If unset, checks the configured candidate list (`["C:/Program Files/Git/bin/bash.exe"]`).
   - On POSIX: Checks `$SHELL` only if an absolute file, else configured paths (`["/bin/bash", "/usr/bin/bash"]`).
   - If an environment variable is relative (e.g. `"bash"`), it is rejected (`names no file`).
   - It **never searches PATH** via `shutil.which` or bare `CreateProcess`, preventing resolution of `C:\Windows\System32\bash.exe` (WSL launcher).
2. **Never Locks Bash:**
   - In `session_start(event, cfg)`:
     ```python
     problem = probe(cfg)
     if problem:
         notes.append(
             f"[tool-health] Bash probe failed: {problem}. Bash may be broken; prefer PowerShell, Read, Grep or Glob "
             "if a Bash call fails with a harness error (two in a row flag it)."
         )
     return "\n".join(notes) or None
     ```
   - The probe failure path has had `flag()` completely removed.
   - It only emits a diagnostic warning (`[tool-health]`) in `additionalContext`.
   - Flagging and lockout are strictly reserved for consecutive real harness errors during agent execution via `tool_monitor.py`.
   - Verified: **The SessionStart probe never locks Bash and uses only a configured shell path.**

---

## 4. Defect Inventory

### Finding 1: `powershell /c`, `powershell /command`, and `pwsh /c` Bypasses Inner Command Parser
- **Severity:** `P1` (High - Security Bypass)
- **File & Line:** [`tools/agent-workflow/hooks/process_guard.py:883-898`](tools/agent-workflow/hooks/process_guard.py#L883-L898)
- **Exact Input:** `powershell /c "Remove-Item tasks/STATUS.md"` (or `powershell.exe /c "sc tasks/STATUS.md 'corrupt'"`)
- **Observed:** `ALLOW` (Exit 0). `_inner_command` fails to match `/c` or `/command` as an option for `shell_kind == "ps"` because `_ps_opt` requires `-`. It falls into `elif a:` and returns `"/c Remove-Item tasks/STATUS.md"`, causing the inner command head to be identified as `'c'`. Cmdlet inspection is bypassed.
- **Expected:** `BLOCK` (Exit 2).
- **Minimal Fix:** In `process_guard.py:_inner_command`, normalize slash-prefixed options:
  `a_opt = re.sub(r"^//?", "-", a)` and evaluate `a_opt` against `_ps_opt` and `PS_EXE_VALUE_OPTS`.

### Finding 2: Duplicate Parametrize Case ID in Test Suite
- **Severity:** `P3` (Low - Test Suite Hygiene)
- **File & Line:** [`tools/agent-workflow/tests/test_tool_guard.py:1056`](tools/agent-workflow/tests/test_tool_guard.py#L1056)
- **Exact Input:** `FR1_CASES` list contains two entries with ID `"F15-10"`:
  - Line 1045: `("F15-10", "pm", "Bash", "git config alias.y '!sh x.sh'", "B")`
  - Line 1056: `("F15-10", "pm", "Bash", "git push origin main", "A")`
- **Observed:** Duplicate test IDs generated by `ids=[c[0] for c in FR1_CASES]`, causing pytest test ID collisions.
- **Expected:** Unique case IDs across all parameterized test rows.
- **Minimal Fix:** Rename line 1056 case ID to `"F15-12"` or `"F15-push"`.

---

## Verdict

FAIL

*(One P1 security bypass in the new parser branch in `process_guard.py:_inner_command` allows shell write-guard evasion via `powershell /c`, `powershell /command`, or `pwsh /c`).*

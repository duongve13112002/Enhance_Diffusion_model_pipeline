> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Security Review: R3-GUARD-HOOKS (Commit `be70de85` on `9db4eb2f`)

**Reviewer:** Independent Cross-Family Reviewer (Gemini, Single-Pass)  
**Target:** Claude Code Hook Guards for Agent Sessions (High-Risk Authorization Code)  
**Key References Reviewed:** [notes/delta.diff](notes/delta.diff), [notes/stat.txt](notes/stat.txt), [notes/R3_GUARD_HOOKS_TASK.md](notes/R3_GUARD_HOOKS_TASK.md), [tasks/R3_GUARD_HOOKS_PREMORTEM.md](tasks/R3_GUARD_HOOKS_PREMORTEM.md), [tools/agent-workflow/guard_config.json](tools/agent-workflow/guard_config.json), [tools/agent-workflow/hooks/tool_guard.py](tools/agent-workflow/hooks/tool_guard.py), [tools/agent-workflow/hooks/shell_targets.py](tools/agent-workflow/hooks/shell_targets.py), [tools/agent-workflow/hooks/tool_monitor.py](tools/agent-workflow/hooks/tool_monitor.py), [tools/agent-workflow/hooks/tool_health.py](tools/agent-workflow/hooks/tool_health.py), [tools/agent-workflow/hooks/worker_progress.py](tools/agent-workflow/hooks/worker_progress.py), [tools/agent-workflow/hooks/guard_config.py](tools/agent-workflow/hooks/guard_config.py), [tools/agent-workflow/eol_check.py](tools/agent-workflow/eol_check.py), [tools/agent-workflow/cli_worker.py](tools/agent-workflow/cli_worker.py).

---

## 1. Executive Summary

The changeset implements a comprehensive defense-in-depth authorization guardrail system for Claude Code agent sessions, replacing prefix-based permission denies with AST/argv tokenizers and PreToolUse/PostToolUse hooks.

The architectural foundation is robust: the parser correctly tracks nested subshells, here-strings, encoded commands, launcher wrappers, and environment prefixing; `Read`, `Edit`, `Write`, `Grep`, and `Glob` tools are strictly exempted from all blocking hooks; and configuration validation enforces schema integrity without source-clamped defaults.

However, deep threat hunting reveals **two P0 Critical bypasses** and **two P1 High-risk bypasses** in the shell write guard:
1. **Quoted .NET Static Methods:** PowerShell allows method names after `::` to be quoted (e.g. `[System.IO.File]::"WriteAllText"(...)`), which evades `DOTNET_STATIC` regex extraction and bypasses the `masked` text pre-check.
2. **PowerShell `Alias:` / `Function:` PSDrive Sink Misclassification:** Treating `alias:` and `function:` drives as harmless output sinks allows arbitrary command alias definitions (e.g. `Set-Content Alias:sc2 Set-Content`), giving uninspected write primitives.
3. **POSIX Read-Write Redirection Operator (`<>`):** In Bash, `1<> file` opens `file` read-write for stdout, but is ignored because `shell_targets.py` checks `r.op.startswith(">")`.
4. **PowerShell Variable Assignment via Cmdlet (`Set-Variable` / `sv`):** Dynamic command name writer tracking only inspects `$c = ...` assignments, allowing `Set-Variable c Set-Content; & $c ...` to pass uninspected.

Because these flaws allow concrete shell writes to tracked files and outside-root destinations, the changeset requires remediation before integration.

---

## 2. Implementer Deviations Analysis

| # | Stated Deviation | Mechanism in Code | Fail-Closed Assessment |
|---|---|---|---|
| **1** | **GG-10 / GG-MJ-02: Plain `git merge` $\rightarrow$ BLOCK** | [`tool_guard.py#L554-L557`](tools/agent-workflow/hooks/tool_guard.py#L554-L557): In `worker-merge` mode, `git merge` requires `--no-commit --no-ff`, `--squash`, or `--abort`. | **Fail-Closed.** Prevents automatic commits on clean merges. Workers stage changes but never commit; commits remain exclusively PM-owned. |
| **2** | **Dynamic interpreter heads (`& $PY ...`) treated as Python** | [`shell_targets.py#L198`](tools/agent-workflow/hooks/shell_targets.py#L198) and [`tool_guard.py#L649-L650`](tools/agent-workflow/hooks/tool_guard.py#L649-L650): Any command head starting with `$` is classified into the `python` family for inline inspection and test-slot verification. | **Fail-Closed.** Prevents evading inline code character limits, newline prohibitions, and launcher requirements simply by storing `python` in a variable. |
| **3** | **Reset file must be strictly newer than flag (`>` instead of `>=`)** | [`tool_health.py#L88`](tools/agent-workflow/hooks/tool_health.py#L88): `if reset is not None and reset > entry["flagged_at"]: return None`. | **Fail-Closed.** Defeats race conditions and coarse timestamp granularity on Windows NTFS/FAT filesystems where a pre-existing reset file or a tie within the same clock tick could prematurely unblock a broken tool. |
| **4** | **8.3 Short Names without `GetLongPathNameW`** | [`shell_targets.py#L1518-L1530`](tools/agent-workflow/hooks/shell_targets.py#L1518-L1530): Targets pass through `os.path.realpath()`, and are checked against the fail-closed allowlist (`.tmp/`, `runs/`). | **Fail-Closed (for outside writes).** Any write to a short name outside `.tmp/` or `runs/` (e.g. `STATUS~1.MD`) fails the 2-part allowlist prefix check and blocks. For existing files under `.tmp/`, `os.path.realpath()` resolves via `GetFinalPathNameByHandle` to the canonical long name. |

---

## 3. Security Findings & Defect Inventory

### Finding 1: Quoted .NET Static Method Invocation Bypasses Write Guard
- **Severity:** `P0` (Critical - Security Bypass)
- **File & Line:** [`tools/agent-workflow/hooks/shell_targets.py#L1290`](tools/agent-workflow/hooks/shell_targets.py#L1290) and [`tools/agent-workflow/hooks/shell_targets.py#L1396-L1419`](tools/agent-workflow/hooks/shell_targets.py#L1396-L1419)
- **Bug Class:** Parser / Regex Evasion via Quoted Identifiers.
- **Root Cause:**
  1. In PowerShell, static method names after `::` can be single- or double-quoted (e.g. `[System.IO.File]::"WriteAllText"(...)` or `[System.IO.File]::'Delete'(...)`).
  2. `DOTNET_STATIC = re.compile(r"\[\s*(?:System\.)?IO\.(?:Compression\.)?(?P<cls>File|Directory|ZipFile|Path)\s*\]\s*::\s*(?P<meth>\w+)", re.I)` requires `\w+`, which never matches a quoted token starting with `'` or `"`.
  3. Furthermore, line 1396 enforces:
     ```python
     if not (DOTNET_STATIC.search(masked) or DOTNET_CTOR.search(masked)):
         return
     ```
     Because `_parse()` replaces all quoted string literals with whitespace in `masked`, `[System.IO.File]::"WriteAllText"` becomes `[System.IO.File]::             ` in `masked`. The search returns `None`, and `_dotnet_targets()` returns immediately without inspecting `raw`.
- **Sibling Sweep:** All methods in `DOTNET_PATH_ARGS`: `File::'WriteAllText'`, `File::'WriteAllLines'`, `File::'WriteAllBytes'`, `File::'AppendAllText'`, `File::'Delete'`, `File::'Move'`, `File::'Copy'`, `File::'Replace'`, `Directory::'Delete'`, `Directory::'Move'`, `ZipFile::'CreateFromDirectory'`. All evade detection when the method name is quoted.
- **Reasoning Path:**
  - *Exact Input:* `powershell -Command "[System.IO.File]::\"WriteAllText\"('tasks/STATUS.md', 'corrupt')"`
  - *Trace:*
    1. `process_guard._parse` parses `"WriteAllText"` as a quoted string and masks it out in `masked`.
    2. `shell_targets._dotnet_targets` tests `DOTNET_STATIC.search(masked)`. Matches `None`. Returns at line 1397.
    3. No targets or problems recorded in `writes`.
    4. `check_write` finds `writes.targets` empty and returns `[]`.
    5. `tool_guard.evaluate` exits 0 (ALLOW).
  - *Observed:* `ALLOW` (Exit 0).
  - *Expected:* `BLOCK` (Exit 2).
- **Minimal Fix:**
  In [`shell_targets.py`](tools/agent-workflow/hooks/shell_targets.py):
  1. Update `DOTNET_STATIC` regex to accept optional quotes around `meth`:
     ```python
     DOTNET_STATIC = re.compile(
         r"\[\s*(?:System\.)?IO\.(?:Compression\.)?(?P<cls>File|Directory|ZipFile|Path)\s*\]\s*::\s*['\"]?(?P<meth>\w+)['\"]?",
         re.I,
     )
     ```
  2. Perform the pre-filter check against `raw` or `trigger_text(raw)` instead of `masked` at line 1396:
     ```python
     if not (DOTNET_STATIC.search(raw) or DOTNET_CTOR.search(raw)):
         return
     ```

---

### Finding 2: PowerShell `Alias:` and `Function:` PSDrives Misclassified as Safe Sinks
- **Severity:** `P0` (Critical - Privilege Escalation / Guard Evasion)
- **File & Line:** [`tools/agent-workflow/hooks/shell_targets.py#L52`](tools/agent-workflow/hooks/shell_targets.py#L52), [`tools/agent-workflow/hooks/shell_targets.py#L1471-L1473`](tools/agent-workflow/hooks/shell_targets.py#L1471-L1473), and [`tools/agent-workflow/hooks/tool_guard.py#L94`](tools/agent-workflow/hooks/tool_guard.py#L94)
- **Bug Class:** Insecure Output Sink / Cmdlet Aliasing Bypass.
- **Root Cause:**
  1. [`shell_targets.py#L52`](tools/agent-workflow/hooks/shell_targets.py#L52) declares:
     `PS_SINK_DRIVES = {"env", "variable", "function", "alias"}  # PowerShell drives that hold no files`
  2. [`shell_targets.py#L1471-L1473`](tools/agent-workflow/hooks/shell_targets.py#L1471-L1473) treats any path targeting `PS_SINK_DRIVES` as an allowed sink:
     ```python
     drive = re.match(r"^([A-Za-z][\w]+):", text)
     if target.shell == "ps" and drive:
         if drive.group(1).lower() in PS_SINK_DRIVES:
             return None
     ```
  3. In PowerShell, writing to `Alias:` or `Function:` defines or redefines commands in the running process (e.g. `Set-Content Alias:sc2 -Value Set-Content`).
  4. Once `sc2` is defined, executing `sc2 tasks/STATUS.md 'payload'` is not caught: `sc2` is not in `PS_CMDLETS`, `Cmd.dynamic_head` is False, and `_external_targets` does not inspect unknown tokens.
  5. Sibling flaw: `ALIAS_HEADS` in [`tool_guard.py#L94`](tools/agent-workflow/hooks/tool_guard.py#L94) (`Set-Alias`, `New-Alias`, `sal`, `nal`, `alias`, `function`) is only evaluated inside `check_git` against `GIT_TRIGGER`, leaving `check_write` entirely blind to alias creation for write cmdlets (`Set-Alias sc2 Set-Content`).
- **Sibling Sweep:** `Set-Content Alias:x ...`, `Set-Item Alias:x ...`, `New-Item -Path Alias:x ...`, `Set-Item Function:x ...`, `Set-Alias x Set-Content`, `sal x Set-Content`.
- **Reasoning Path:**
  - *Exact Input:* `powershell -Command "Set-Content Alias:sc2 -Value Set-Content; sc2 tasks/STATUS.md 'corrupt'"`
  - *Trace:*
    1. First segment: `Set-Content` target is `Alias:sc2`.
    2. `PathPolicy.check` observes `drive == 'Alias'`, which matches `PS_SINK_DRIVES`. Returns `None` (ALLOWED).
    3. Second segment: `sc2 tasks/STATUS.md 'corrupt'`.
    4. Head is `sc2`. `sc2` is absent from `PS_CMDLETS` and `WRITE_VERBS`.
    5. `writes.targets` is empty.
    6. Command exits 0 (ALLOWED).
    7. PowerShell executes `Set-Content` via alias `sc2`, overwriting `tasks/STATUS.md`.
  - *Observed:* `ALLOW` (Exit 0).
  - *Expected:* `BLOCK` (Exit 2).
- **Minimal Fix:**
  1. Remove `"function"` and `"alias"` from `PS_SINK_DRIVES` in [`shell_targets.py#L52`](tools/agent-workflow/hooks/shell_targets.py#L52):
     ```python
     PS_SINK_DRIVES = {"env", "variable"}
     ```
  2. Explicitly block `alias:` and `function:` drive targets in [`shell_targets.py#L1473`](tools/agent-workflow/hooks/shell_targets.py#L1473):
     ```python
     if drive.group(1).lower() in ("alias", "function"):
         return f"{target.verb} target `{text}` writes to the PowerShell `{drive.group(1)}:` drive"
     ```
  3. In [`tool_guard.py#L287`](tools/agent-workflow/hooks/tool_guard.py#L287), check `ALIAS_HEADS` against `st.WRITE_TRIGGER`:
     ```python
     for cmd in walked.cmds:
         if cmd.head is not None and cmd.name in ALIAS_HEADS and any(st.WRITE_TRIGGER.search(str(w)) for w in cmd.args):
             reasons.append(f"`{cmd.name}` defines an alias for a write command")
     ```

---

### Finding 3: Bash Read-Write Redirection Operator (`<>` / `1<>`) Bypasses Write Guard
- **Severity:** `P1` (High - Security Bypass)
- **File & Line:** [`tools/agent-workflow/hooks/shell_targets.py#L1238`](tools/agent-workflow/hooks/shell_targets.py#L1238)
- **Bug Class:** Shell Redirection Operator Grammar Omission.
- **Root Cause:**
  In [`shell_targets.py#L1237-L1241`](tools/agent-workflow/hooks/shell_targets.py#L1237-L1241):
  ```python
  for r in cmd.redirects:
      if r.op.startswith(">") and not in_test:
          if r.target is None:
              continue
          writes.targets.append(Target(str(r.target), "redirection", cmd.shell))
  ```
  In POSIX shells and Bash, `[n]<>word` opens `word` for reading and writing on file descriptor `n` (default fd 0). If the file does not exist, it is created; if it exists, it is opened in `O_RDWR` mode.
  When an agent runs `echo corrupt 1<> tasks/STATUS.md`:
  - `_strip_redirects()` in `process_guard.py` matches `1<>` via `REDIRECT`, setting `r.op = "<>"`.
  - In `write_targets()`, `r.op.startswith(">")` evaluates to `False` because `"<>"[0] == '<'`.
  - The target is discarded. Because `echo` is not in `WRITE_VERBS`, `writes.targets` remains empty.
  - Bash opens `tasks/STATUS.md` on fd 1 (stdout) and `echo` overwrites the file contents.
- **Sibling Sweep:** `1<>`, `2<>`, `<>`, `3<>`.
- **Reasoning Path:**
  - *Exact Input:* `bash -c "echo corrupt 1<> tasks/STATUS.md"`
  - *Trace:*
    1. `_parse` separates `1<>` and target `tasks/STATUS.md`.
    2. `_strip_redirects` creates `Redirect('<>', Word('tasks/STATUS.md'))`.
    3. `write_targets` tests `r.op.startswith(">")`. `"<>"[0]` is `'<'`. Condition fails.
    4. Target is omitted from `writes.targets`.
    5. `check_write` returns `[]`.
    6. Evaluates to ALLOW (Exit 0).
  - *Observed:* `ALLOW` (Exit 0).
  - *Expected:* `BLOCK` (Exit 2).
- **Minimal Fix:**
  In [`shell_targets.py#L1238`](tools/agent-workflow/hooks/shell_targets.py#L1238), match any operator containing `>`:
  ```python
  if (">" in r.op or r.op == "<>") and not in_test:
  ```

---

### Finding 4: PowerShell `Set-Variable` / `sv` Cmdlet Bypasses Dynamic Writer Inspection
- **Severity:** `P1` (High - Security Bypass)
- **File & Line:** [`tools/agent-workflow/hooks/shell_targets.py#L1225`](tools/agent-workflow/hooks/shell_targets.py#L1225)
- **Bug Class:** Incomplete Variable Assignment Grammar.
- **Root Cause:**
  `_dynamic_writer` prevents executing write cmdlets stored in variables (e.g. `& $c ...`).
  Line 1225 uses regex:
  ```python
  assign = re.compile(rf"(?i)(?<![\w$])\$?(?:env:)?{re.escape(var.group(1))}\s*=\s*([^;|&\r\n]*)")
  ```
  This pattern strictly expects `=`. In PowerShell, variables can be initialized via `Set-Variable` or its alias `sv`:
  `Set-Variable c Set-Content; & $c tasks/STATUS.md 'corrupt'`
  `assign.finditer` finds no `=`, so `_dynamic_writer` returns `False`.
  Line 1262: `if cmd.dynamic_head and _dynamic_writer(cmd, walked):`
  Because `_dynamic_writer` returned `False`, `writes.problems` is not appended. The command passes without write analysis.
- **Sibling Sweep:** `Set-Variable`, `sv`, `Set-Item Variable:c ...`.
- **Reasoning Path:**
  - *Exact Input:* `powershell -Command "Set-Variable c Set-Content; & $c tasks/STATUS.md 'corrupt'"`
  - *Trace:*
    1. Segment 1: `Set-Variable c Set-Content`.
    2. Segment 2: `& $c tasks/STATUS.md 'corrupt'`.
    3. `cmd.dynamic_head` is True (`head` is `$c`).
    4. `_dynamic_writer` searches for `c\s*=`. Does not match `Set-Variable`. Returns False.
    5. No problems or targets recorded.
    6. `check_write` returns `[]`.
  - *Observed:* `ALLOW` (Exit 0).
  - *Expected:* `BLOCK` (Exit 2).
- **Minimal Fix:**
  In [`shell_targets.py#L1225`](tools/agent-workflow/hooks/shell_targets.py#L1225), expand `assign` or fail closed for dynamic head invocations when write verbs exist in the command:
  ```python
  assign = re.compile(
      rf"(?i)(?<![\w$])(?:\$?(?:env:)?{re.escape(var.group(1))}\s*=\s*|\b(?:set-variable|sv)\s+(?:-Name\s+)?['\"]?{re.escape(var.group(1))}['\"]?\s+(?:-Value\s+)?)([^;|&\r\n]*)"
  )
  ```

---

### Finding 5: `.gitattributes` Omitted from Agent Workflow CI Trigger Paths
- **Severity:** `P3` (Low - Non-blocking Note)
- **File & Line:** [`.github/workflows/agent-workflow-ci.yml#L14-L23`](.github/workflows/agent-workflow-ci.yml#L14-L23)
- **Bug Class:** CI Trigger Configuration Inconsistency.
- **Root Cause:**
  In [`notes/R3_GUARD_HOOKS_TASK.md`](notes/R3_GUARD_HOOKS_TASK.md) Step 0 Q4 (line 61), the specification states:
  > `.github/workflows/agent-workflow-ci.yml`, triggered on push/PR for `tools/agent-workflow/**`, `.gitattributes` and itself.
  In `.github/workflows/agent-workflow-ci.yml`, `paths:` lists `tools/agent-workflow/**`, `.claude/**`, and `.github/workflows/agent-workflow-ci.yml`, but omits `.gitattributes`.
- **Reasoning Path:** A PR modifying `.gitattributes` will not trigger `agent-workflow-ci.yml`. (Note: `cpu-ci.yml` shard 1 does run `eol_check.py` on main builds, mitigating the risk).
- **Minimal Fix:** Add `".gitattributes"` to the `paths:` list in `.github/workflows/agent-workflow-ci.yml`.

---

### Finding 6: POSIX Single-Bracket Test (`[`) Omitted from `in_test` Redirection Mask
- **Severity:** `P3` (Low - Non-blocking Note)
- **File & Line:** [`tools/agent-workflow/hooks/shell_targets.py#L1236`](tools/agent-workflow/hooks/shell_targets.py#L1236)
- **Bug Class:** Parser Completeness.
- **Root Cause:**
  Line 1236 specifies `in_test = cmd.name == "[[" or (cmd.shell == "bash" and cmd.name == "test")`. POSIX single-bracket test `[` is omitted. In the rare case of `[ "$a" \> "$b" ]`, an unescaped or misparsed `>` could be misidentified as a file redirection rather than a string comparison.
- **Minimal Fix:** Change to `in_test = cmd.name in ("[[", "[") or (cmd.shell == "bash" and cmd.name == "test")`.

---

## 4. False Block Analysis

An exhaustive audit of legitimate development and review workflows confirmed that false blocks are cleanly prevented:

1. **Non-Shell Core Tools are Completely Immune:**
   - In [`tool_guard.py#L951-L954`](tools/agent-workflow/hooks/tool_guard.py#L951-L954), `main()` checks:
     ```python
     if not isinstance(event, dict) or event.get("tool_name") not in SHELL_TOOLS:
         return 0
     if event.get("tool_name") in NEVER_BLOCKED:
         return 0
     ```
   - `Read`, `Edit`, `Write`, `Grep`, `Glob`, `NotebookEdit`, and MCP tools exit 0 unconditionally. Even if `guard_config.json` is deleted or corrupted, the tool check precedes configuration loading; the file repair path can never be locked.
2. **Scratch and Output Directory Writes Pass:**
   - Targets under `<tree>/.tmp/...` and `<tree>/runs/...` resolve with `rel_parts[0]` in `allowed_dirs`.
   - `test_tool_guard.py` explicitly verifies `echo data > .tmp/scratch/output.log` (`WG-17`: ALLOW) and `echo x > runs/log.txt` (`X-W01`: ALLOW).
3. **Read-Only Inspection Tools Pass:**
   - `cat`, `head`, `tail`, `grep`, `Select-String`, and `Get-ChildItem` are not write verbs.
   - In `check_read()`, file inspection commands only produce warnings prefixed with `[read-router]`. Warnings are emitted via `additionalContext` in JSON and exit 0.
4. **Valid Script Execution and Python Tooling Pass:**
   - `python -B -I script.py` and `.venv/Scripts/python.exe tools/script.py` evaluate to `code=None, module=None, stdin=False` and are allowed.
   - `python -c "print(1)"` ($\le 200$ chars, single-line) passes.
   - Pytest execution through `python -B tools/agent-workflow/test_slot.py -- python -m pytest` marks the inner command `launched=True` and passes.
   - Safe pytest flags (`--collect-only`, `--co`, `--version`) pass outside the slot via `exempt_flags`.

---

## 5. Tool Error-Streak Lockout, Reset & Lifecycle

1. **Harness Error vs Non-Zero Exit Differentiation:**
   - [`tool_health.py#L102-L110`](tools/agent-workflow/hooks/tool_health.py#L102-L110) extracts the first line of `error`.
   - If `ordinary_exit_pattern` (`^Exit code -?\d+`) matches, `harness_signature()` returns `None`.
   - In `record()`, `signature is None` clears the current streak for unflagged tools. A worker executing failing test runs (`pytest` returning exit code 1) will never trigger `[tool-broken]`.
   - Only errors matching `harness_error_patterns` (`ENAMETOOLONG`, `uv_spawn`, wrapper `unexpected EOF`, `spawn ENOENT`) increment the streak counter.
2. **Lockout Immunity (No Permanent Lockout):**
   - The flag state is per-session (`streak-<session_id>.json`).
   - A flagged tool can be reset at any time by creating `<root>/.tmp/pm-state/tool-health/reset-<Tool>`.
   - Because `Write` is never blocked, the agent or user can immediately clear a `Bash` lock by creating `reset-Bash` using `Write`.
   - `tool_health.py reset <Tool>` provides the CLI alternative.

---

## 6. Path Handling & Platform Neutrality (Windows vs Linux)

- **Root Containment:** [`PathPolicy._check_path`](tools/agent-workflow/hooks/shell_targets.py#L1508-L1549) resolves paths with `os.path.realpath()` and compares against `os.path.normcase(str(self.root))` using `startswith(root.rstrip("\\/") + os.sep)`.
- **Git Bash POSIX Path Traps on Windows:** Line 1495 specifically detects `/c/...`, `/d/...`, `/cygdrive/...`, and `/mnt/...` and converts them to drive letters. Bare POSIX paths like `/tmp/...` are caught and blocked before Git Bash can remap them to the host's `%TEMP%`.
- **Case Normalization:** On Windows, `git ls-files` runs with `:(literal,icase)` to prevent casing evasion (e.g. `TASKS/status.md`).
- **Junction / Symlink Evaluation:** `PathPolicy._check_path` resolves links via `os.path.realpath()`. If an agent creates a junction `.tmp/junction_to_root` pointing to `<root>`, writing to `.tmp/junction_to_root/tasks/STATUS.md` resolves to `<root>/tasks/STATUS.md` (`rel_parts[0] == 'tasks'`) and blocks.
- **Git Worktree Resolution:** [`PathPolicy._tree`](tools/agent-workflow/hooks/shell_targets.py#L1551-L1559) dynamically finds the innermost worktree holding `.git` (file or directory). Tracked status is checked within that worktree's specific index.

---

## 7. Configuration Validation, EOL Check & CI Audit

1. **Configuration Audit (`guard_config.py`):**
   - Strict validation: unknown keys, missing fields, single-line heading violations, or invalid regex patterns raise `ConfigError`.
   - Path containment: `--config` must reside strictly inside `ROOT.resolve()`.
   - All 31 configuration entries match the Configuration Audit table in `notes/R3_GUARD_HOOKS_TASK.md`.
2. **Line Ending Lint (`eol_check.py`):**
   - Uses `git ls-files --eol -z`. Flags `eol=lf` files checked out as CRLF or mixed, index copies committed as CRLF, and lone CR characters causing Git to treat text as binary (`-text`).
   - `--fix` safely restricts rewrites to files where `e.staged == "lf"` (never touches legacy files committed as CRLF in the index).
3. **CI Workflow (`agent-workflow-ci.yml`):**
   - Fast, isolated Ubuntu workflow installing strictly the 6 pinned test dependencies from `requirements-dev.txt` (`hypothesis`, `pytest`, `pytest-asyncio`, `pytest-xdist`, `ruff`, `sortedcontainers`).
   - Runs `ruff check`, `ruff format --check`, the guard test suite, and `eol_check.py`.

---

## 8. Threat Model & Verification Coverage Table

| Component / Attack Class | Case IDs / Probes | Policy & Invariant Tested | Source Reference | Evaluation Result |
|---|---|---|---|---|
| **Write Guard: Quoted Cmdlets & Escapes** | `WG-01`, `WG-02`, `WG-QTE-01..03` | Cmdlet identification past quotes/backticks | `shell_targets.py:791` | **PASS** |
| **Write Guard: Quoted .NET Methods** | **Finding 1** | `[IO.File]::"WriteAllText"` evasion | `shell_targets.py:1290` | **FAIL (Bypass P0)** |
| **Write Guard: Alias / Function PSDrive** | **Finding 2** | `Alias:` / `Function:` drive alias creation | `shell_targets.py:52` | **FAIL (Bypass P0)** |
| **Write Guard: POSIX `<>` Redirection** | **Finding 3** | Bash `1<> file` read-write redirection | `shell_targets.py:1238` | **FAIL (Bypass P1)** |
| **Write Guard: Variable Assign Cmdlets** | **Finding 4** | `Set-Variable c Set-Content; & $c ...` | `shell_targets.py:1225` | **FAIL (Bypass P1)** |
| **Write Guard: Unicode & Homoglyphs** | `WG-UNI-01`, `WG-UNI-02` | Cyrillic lookalikes & zero-width spaces | `shell_targets.py:1466` | **PASS** |
| **Write Guard: Path Traversal & Links** | `WG-PTH-01..05`, `X-W27..28` | Relative dots, junctions, symlinks, UNC | `shell_targets.py:1518` | **PASS** |
| **Write Guard: OS Temp & Tilde Expansion** | `WG-PTH-07..09`, `X-W39` | OS `/tmp`, `$env:TEMP`, `~` expansion | `shell_targets.py:1488` | **PASS** |
| **Write Guard: Subshells & Chaining** | `WG-CHN-01..02`, `X-W32..33` | Compound `(...)`, `eval`, `bash -c` | `shell_targets.py:160` | **PASS** |
| **Write Guard: In-Place Editors (`sed -i`)** | `WG-OS-01`, `WG-16`, `X-W48` | `sed -i`, `perl -i`, `ruby -i` | `shell_targets.py:1068` | **PASS** |
| **Write Guard: Pipe & Wildcard Targets** | `X-W19..21`, `X-W34` | Unresolved `$VAR`, `*`, `xargs` stdin | `shell_targets.py:1260` | **PASS** |
| **Git Guard: Option Evasion (`-c`, `-C`)** | `GG-01..04`, `GG-OPT-01..03` | Argv parsing past global options | `tool_guard.py:483` | **PASS** |
| **Git Guard: Plumbing Commands** | `GG-05..08`, `GG-OPT-04..08` | Direct ref/object modification blocked | `tool_guard.py:547` | **PASS** |
| **Git Guard: Environment Variables** | `GG-09`, `GG-ENV-01..02` | `GIT_DIR=`, `$env:GIT_DIR=` | `tool_guard.py:604` | **PASS** |
| **Git Guard: Worktree Merge Jobs** | `GG-MJ-01..03`, `X-M01..17` | `--no-commit --no-ff` & cwd bounds | `tool_guard.py:554` | **PASS** |
| **Git Guard: PM Force Push Protection** | `X-G01..08`, `test_example_denies` | `--force`, `-f`, `+refspec` | `tool_guard.py:430` | **PASS** |
| **Inline Interpreter: Newlines & Limit** | `IG-04..08`, `IG-UNI-01` | Unicode linebreaks (`\u2028`), >200 chars | `tool_guard.py:715` | **PASS** |
| **Inline Interpreter: Stdin / Heredocs** | `IG-STD-01..04` | Piped code, heredocs, here-strings, `-` | `tool_guard.py:684` | **PASS** |
| **Test Slot: Pytest Invocation Forms** | `TS-01..03`, `TS-QTE-01..02` | Direct binary, `-m pytest`, runners | `tool_guard.py:734` | **PASS** |
| **Test Slot: Compound Command Chaining** | `TS-CHN-01` | `test_slot.py ... && pytest` | `tool_guard.py:759` | **PASS** |
| **Tool Streak: Harness Errors & Reset** | `ES-01..03`, `ES-FB-01` | 2 consecutive harness errors; reset file | `tool_health.py:113` | **PASS** |
| **False Block Immunity: Core Tools** | Invariant I-1 tests | `Read`, `Edit`, `Write`, `Grep`, `Glob` | `tool_guard.py:951` | **PASS** |
| **False Block Immunity: Allowlist Writes**| `WG-17`, `X-W01`, `X-W04` | Scratch writes in `.tmp/` and `runs/` | `shell_targets.py:1528` | **PASS** |
| **False Block Immunity: Read Commands** | `WG-QTE-FB-01`, `GG-13`, `TS-FB-01` | `grep`, `git diff`, `--collect-only` | `tool_guard.py:849` | **PASS** |
| **Hook Crash & Robustness Policy** | Unit tests in `test_tool_guard.py` | Fail-closed on trigger match; no lock | `tool_guard.py:877` | **PASS** |

---

## 9. Conclusion & Verdict

The R3-GUARD-HOOKS architecture represents a substantial advancement in agent containment and execution safety. However, because the write guard contains critical bypasses via quoted .NET method invocations (`[System.IO.File]::"WriteAllText"`), PowerShell `Alias:` / `Function:` drive definitions, and Bash read-write redirection (`1<>`), the security boundary is currently incomplete.

Applying the minimal remediations detailed in Findings 1–4 will fully close these escape vectors while preserving zero false blocks on legitimate development tools.

FAIL


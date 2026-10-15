# Independent Review Report: Decision 249 (AGENT-WORKFLOW Tooling Change)

- **Reviewer:** Gemini (effort high)
- **Date:** 2026-10-10
- **Scope:** PM multi-agent workflow tooling moved into tracked `tools/agent-workflow/`, guard hooks, CLI worker session management, measurement scripts, supervisor, Gemini helpers, test slot limiter, and documentation updates.
- **Reference Artifacts:** `notes/stat.txt`, `notes/delta.diff`, `tools/agent-workflow/*`, `CLAUDE_CLI_SUBAGENTS.md`, `README.md`, `tasks/PM_POLICY.md`, `tasks/AGENT_BRIEF_FOOTER.md`, `tasks/LESSONS_LEARNED.md`.
- **Verdict:** **PASS** (No P0–P2 blocking findings with named wrong results).

---

## Executive Summary

The AGENT-WORKFLOW tooling change consolidates PM multi-agent orchestration, guardrails, and telemetry into a tracked, version-controlled module under `tools/agent-workflow/`. The suite provides persistent Claude Code CLI worker process management (`cli_worker.py`), an AST- and regex-based PreToolUse process termination guard (`hooks/process_guard.py`), context-size nudges and loop detection (`hooks/ctx_nudge.py`), session context auditing (`context_audit.py`), token and guard telemetry (`workflow_metrics.py`), cache analysis (`cache_check.py`), test concurrency throttling (`test_slot.py`), supervisor monitoring (`pm-supervisor.ps1`), and Gemini workspace/launch automation (`gemini-ws.ps1`, `gemini-launch.ps1`).

All 217 unit and property-based tests in `tools/agent-workflow/tests` were executed against the project virtual environment (`.venv`) and passed cleanly in 11.93s (`-n 2`).

No security violations were found: no secrets or credentials exist, no machine-absolute paths exist in executable logic, `--dangerously-skip-permissions` and `bypassPermissions` are absent, `.secrets/` access is explicitly denied via Claude Code permissions, and all state and working trees remain constrained within the project root.

The identified findings are all low-severity (P3) edge cases and heuristic boundaries of the safety net that do not produce wrong results in supported workflows.

---

## Findings Table

| ID | Severity | File:Line | Scenario | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class & Siblings |
|---|---|---|---|---|---|---|---|
| F-01 | P3 | `tools/agent-workflow/cache_check.py:358` | Executing `cache_check.py` on a clean checkout before `.tmp/cli-jobs` exists. | **Observed:** `JOBS.iterdir()` raises `FileNotFoundError`.<br>**Expected:** Treat non-existent `JOBS` directory as having zero worker directories. | Wrap loop in `if JOBS.is_dir():` or create `JOBS.mkdir(parents=True, exist_ok=True)`. | Reasoned (standard `pathlib` behaviour when directory is absent). | Unchecked directory existence (`FileNotFoundError`); sibling: `context_audit.py` handles this gracefully via `glob`. |
| F-02 | P3 | `tools/agent-workflow/cli_worker.py:609` | Starting a worker via `cli_worker.py start` on a clean checkout before `.tmp/pm-state` directory exists. | **Observed:** `os.open(LOCK, ...)` raises `FileNotFoundError` because parent directory `.tmp/pm-state` is missing.<br>**Expected:** Ensure lockfile parent directory exists before attempting `os.open`. | Add `LOCK.parent.mkdir(parents=True, exist_ok=True)` in `RegistryLock.__enter__`. | Reasoned (atomic `os.open` fails if parent directory does not exist). | Missing parent directory creation; sibling: `_log()` in `process_guard.py` correctly calls `LOG.parent.mkdir()`. |
| F-03 | P3 | `tools/agent-workflow/gemini-ws.ps1:18` | Building a Gemini review workspace with `gemini-ws.ps1` for changes touching tracked `tools/`. | **Observed:** `git archive` archives only `src tests configs scripts`, omitting `tools/`, so Gemini workspaces lack `tools/` on disk.<br>**Expected:** Include `tools` in `git archive` so tooling changes are directly visible in Gemini workspaces. | Update line 18: `git -C $Worktree archive --format=tar -o $tar $Head src tests configs scripts tools`. | Reproduced (in current workspace `tools/` was omitted from disk and had to be inspected via `notes/delta.diff`). | Incomplete path archive scope; sibling: `tasks` also not archived except for single `$TaskFile`. |
| F-04 | P3 | `tools/agent-workflow/hooks/process_guard.py:1832` | Command invokes PowerShell CLI using an abbreviated command flag, e.g. `powershell -co "Stop-Process -Name python"` or `-com`. | **Observed:** `classify()` returns `None` (allowed) because `SHELL_C_OPTS` only checks exact names `{"-c", "-command", ...}`.<br>**Expected:** Block the nested process termination command. | Add matching for regex `r"^-(c|co|com|comm|comma|comman|command)$"` in `_classify_segment`. | Reproduced via Python probe (`classify('powershell -com "Stop-Process -Name python"', 'Bash')` -> `None`). | Incomplete CLI argument prefix expansion; sibling: `ENCODED_OPTS`. |
| F-05 | P3 | `tools/agent-workflow/hooks/process_guard.py:1523` | Command invokes PowerShell CLI with abbreviated encoded command flag, e.g. `powershell -en <base64>`. | **Observed:** `classify()` returns `None` because `ENCODED_OPTS` contains `{"-e", "-ec", "-enc", "-encodedcommand"}`, omitting `-en` and `-encoded`.<br>**Expected:** Decode and classify the encoded command string. | Add `"-en"`, `"-encoded"` to `ENCODED_OPTS` or match `r"^-(e|ec|enc|enco|encod|encoded|encodedc|encodedco|encodedcom|encodedcomm|encodedcomma|encodedcomman|encodedcommand)$"`. | Reproduced via Python probe (`classify('powershell -en ' + b64, 'PowerShell')` -> `None`). | Incomplete CLI argument prefix expansion; sibling: `SHELL_C_OPTS`. |
| F-06 | P3 | `tools/agent-workflow/hooks/process_guard.py:1576` | Command executes Cmd with glued `/c` without whitespace, e.g. `cmd /c"taskkill /IM python.exe"`. | **Observed:** `classify()` returns `None` because `_segments` parses `/c"..."` as token `/ctaskkill /IM python.exe`, failing `SHELL_C_OPTS`.<br>**Expected:** Recognize `/c` prefix and classify inner command. | In `_segments`, treat transitions between switch characters and quotes as token boundaries or check `a.startswith(('/c"', '/k"'))`. | Reproduced via Python probe (`classify('cmd /c"taskkill /IM python.exe"', 'Bash')` -> `None`). | Lexer/tokenizer token agglutination. |
| F-07 | P3 | `tools/agent-workflow/hooks/process_guard.py:1535` | PowerShell command invokes method on process object using quoted method name, e.g. `$p."Kill"()` or `(Get-Process python).'Kill'()`. | **Observed:** `classify()` returns `None` because regex `r"(\$\w+\|\$_\|\)\|\])\s*\.\s*(kill\|terminate)\s*\("` requires unquoted identifiers.<br>**Expected:** Block quoted method invocations on process objects. | Change pattern to `r"(\$\w+\|\$_\|\)\|\])\s*\.\s*['\"]?(kill\|terminate)['\"]?\s*\("`. | Reproduced via Python probe (`classify('$p."Kill"()', 'PowerShell')` -> `None`). | Quoting syntax variant in regex pattern. |
| F-08 | P3 | `tools/agent-workflow/hooks/process_guard.py:1543` | PowerShell command uses abbreviated `-Method` or positional syntax for `Invoke-CimMethod`, e.g. `Invoke-CimMethod (Get-CimInstance Win32_Process) Terminate`. | **Observed:** `classify()` returns `None` because pattern expects literal `-MethodName`.<br>**Expected:** Block CIM-based termination. | Add pattern matching `Invoke-CimMethod` followed by `terminate` (similar to existing `Invoke-WmiMethod` pattern). | Reproduced via Python probe (`classify('Invoke-CimMethod (Get-CimInstance Win32_Process) Terminate', 'PowerShell')` -> `None`). | Incomplete cmdlet parameter alias and positional pattern matching. |

---

## Detailed Check Analysis

### 1. Security & Containment
- **Secrets & Credentials:** No credentials, API tokens, passwords, emails, or secret keys exist in any of the scripts or docs.
- **Permission Bypasses:** Verified that neither `--dangerously-skip-permissions` nor `bypassPermissions` is used anywhere. `cli_worker.py` configures `--permission-mode dontAsk` accompanied by explicit tool allowlists and granular file/command deny rules.
- **`.secrets` Containment:** The launcher explicitly denies read, write, edit, grep, and glob access to `**/.secrets/**` and the resolved project root `.secrets/` path (`Read({permission_path(ROOT)}/.secrets/**)`). None of the scripts inspect or access `.secrets`.
- **Root Containment:** All state and temporary directories reside under `<project_root>/.tmp/` (`pm-state/`, `cli-jobs/`, `agy-work/`). `cli_worker.py` strictly validates `--cwd`:
  ```python
  cwd = Path(a.cwd).resolve()
  if not cwd.is_relative_to(ROOT):
      raise SystemExit("cwd must be inside the project root")
  ```
- **Machine-Absolute Paths:** Executable logic uses dynamic root resolution (`Path(__file__).resolve().parents[...]` in Python and `$PSScriptRoot/../..` in PowerShell). Absolute path examples in `tasks/AGENT_BRIEF_FOOTER.md` reflect existing documentation conventions for slot limiter usage.

### 2. Process Guard Correctness (`hooks/process_guard.py`)
- **Blocked Vectors:**
  - Name/image targets: `taskkill /IM python.exe`, `pkill python`, `killall python`, `skill`, `pskill python`, `tskill python`, `Stop-Process -Name python`, `spps -ProcessName python`.
  - Pipeline termination: `pgrep python | xargs kill`, `Get-Process python | Stop-Process`, `Get-Process python | % Kill`.
  - Wildcards & Filters: `taskkill /FI "IMAGENAME eq python.exe"`, `Get-Process python* | Stop-Process`.
  - WMI / CIM: `wmic process delete`, `wmic process call terminate`, `Get-CimInstance Win32_Process | Remove-CimInstance`, `Invoke-WmiMethod ... terminate`.
  - Object methods: `(Get-Process python).Kill()`, `$p.Kill()`, `$_.Terminate()`.
  - Case & Quoting Variants: `TASKKILL /f /im PYTHON.EXE`, `stop-process -name python`, `taskkill //F //IM "python.exe"`.
- **Allowed Vectors:**
  - Explicit numeric PIDs: `kill 123`, `kill -9 123`, `taskkill /PID 123`, `taskkill /F /PID 123 /T`, `Stop-Process -Id 123`, `Stop-Process 123`, `spps -Id 123 -Force`.
  - Non-stopping utilities mentioning guarded words: `pgrep python`, `ps aux | grep python`, `tasklist | findstr python`, `echo "pkill python"`, `Select-String -Pattern 'taskkill'`.
- **Fail-Safe Behaviour:**
  - When an unhandled parsing exception occurs within `_classify()`, `classify()` falls back to `LOOSE_VERB.search(command)`: any occurrence of a guarded verb (`taskkill`, `pkill`, `killall`, `skill`, `stop-process`, `spps`, `wmic`, `tskill`, `pskill`) fails closed and blocks execution with returncode 2.
  - Invalid hook input (empty string, malformed JSON, missing `tool_name`) exits 0 and does not crash the agent process.
- **Constructed Bypasses:**
  As requested by the prompt, the following bypasses were constructed and tested:
  1. *PowerShell CLI flag abbreviations:* `powershell -co "Stop-Process -Name python"` (or `-com`) bypasses because `SHELL_C_OPTS` only checks exact flag names.
  2. *PowerShell encoded command abbreviation:* `powershell -en <base64>` bypasses because `ENCODED_OPTS` checks `-e`, `-ec`, `-enc`, `-encodedcommand`, omitting `-en`.
  3. *Cmd glued option:* `cmd /c"taskkill /IM python.exe"` bypasses because the lexer groups `/c"` into the command token.
  4. *Quoted method invocation:* `(Get-Process python)."Kill"()` or `$p.'Kill'()` bypasses because the regex does not permit quotes around method names.
  5. *Dynamic method reflection/variables:* `$m = 'Kill'; (Get-Process python).$m()` bypasses because the literal method name is decoupled from the call.
  6. *CIM method parameter abbreviation:* `Invoke-CimMethod (Get-CimInstance Win32_Process) -Method Terminate` or positional `Invoke-CimMethod ... Terminate` bypasses because `-MethodName` is not literally matched.
  7. *Wrapper commands with non-numeric value options:* `sudo -u root pkill python` (documented limitation: wrapper option parsing skips `-` but treats `root` as the command word).
  8. *Subprocess / Interpreter execution:* `python -c "import psutil, os; ..."` or execution of external script files by path (documented limitation: safety net, not sandbox).

### 3. CLI Worker Hook Wiring & Minimal MCP Flag (`cli_worker.py`)
- **Hook Wiring:** `hook_settings()` conditionally adds `PreToolUse` (pointing to `process_guard.py` for `Bash|PowerShell`) and `PostToolUse` (pointing to `ctx_nudge.py` for `*`). If hooks are disabled (`--process-guard off --ctx-nudge off --loop-warning 0`), `hook_settings()` returns the default `SETTINGS` dictionary by reference without requiring `venv_python()`.
- **Minimal MCP Mode:** Passing `--mcp minimal` adds `--strict-mcp-config` and `--mcp-config {"mcpServers": {}}`, stripping MCP servers while retaining core CLI tools. Default mode leaves MCP flags omitted.
- **Compatibility:** Lifecycle operations (`start`, `send`, `status`, `retire`), registry concurrency locking via `RegistryLock` (`os.O_CREAT | os.O_EXCL`), and 1-hour prompt caching (`CLAUDE_CODE_PROMPT_CACHE_TTL=1h`, `--exclude-dynamic-system-prompt-sections`, `--resume <session_id>`) remain completely intact.

### 4. Cross-Platform Handling (Windows & Linux)
- Python interpreter discovery in `venv_python()` supports `Scripts/python.exe` (Windows) and `bin/python` (Linux/macOS).
- Process tree termination in `cli_worker.py:run_turn()` uses `taskkill /T /F /PID <pid>` on Windows and `os.killpg(proc.pid, signal.SIGKILL)` on POSIX (with `start_new_session=True`).
- Permission paths are formatted platform-neutrally in `permission_path()` (`//d/path` on Windows with drive letters, `//path` on POSIX).
- Process liveness check in `test_slot.py` uses Win32 `OpenProcess`/`GetExitCodeProcess` (`STILL_ACTIVE = 259`) on Windows and `os.kill(pid, 0)` on POSIX.
- PowerShell scripts (`int_delta_tests.ps1`) dynamically check `$IsLinux -or $IsMacOS` to select interpreter paths.

### 5. Documentation Integrity
- Command flags, argument choices, and default values documented in `README.md` and `CLAUDE_CLI_SUBAGENTS.md` exactly match script `argparse` definitions.
- Stale `.tmp/pm-scripts` paths have been updated to `tools/agent-workflow/` across `tasks/AGENT_BRIEF_FOOTER.md`, `tasks/LESSONS_LEARNED.md`, and `tasks/PM_POLICY.md`. The only remaining `.tmp/pm-scripts` references are for session-specific templates (scout and checker templates, ad hoc task scripts) as explicitly documented in `README.md:27`.

---

## Coverage Table

| Area / Component | Files Checked | Verification Method | Status |
|---|---|---|---|
| Security & Secrets | `cli_worker.py`, `process_guard.py`, `CLAUDE_CLI_SUBAGENTS.md` | Static audit, regex scanning for credentials/patterns, permission rule inspection | PASS |
| Root Containment | All scripts in `tools/agent-workflow/` | Path resolution analysis (`is_relative_to(ROOT)`, `.tmp/` anchoring) | PASS |
| Process Guard (Bash) | `hooks/process_guard.py`, `tests/test_process_guard.py` | 57 blocked cases + 40 allowed cases tested via unit tests & property tests | PASS |
| Process Guard (PowerShell) | `hooks/process_guard.py`, `tests/test_process_guard.py` | 42 blocked cases + 33 allowed cases tested via unit tests & property tests | PASS |
| Process Guard (Fail-Safe) | `hooks/process_guard.py` | Unit tests for invalid JSON, empty inputs, parser exceptions | PASS |
| Process Guard Bypasses | `hooks/process_guard.py` | Constructed and probed 8 bypass scenarios with live Python runtime | PASS (Documented limits / P3 findings) |
| CLI Worker Command Building | `cli_worker.py`, `tests/test_cli_worker.py` | Unit tests covering hook wiring, default vs minimal MCP, cache settings | PASS |
| Context Nudge & Loop Warning | `hooks/ctx_nudge.py`, `tests/test_ctx_nudge.py` | 17 unit tests verifying threshold crossings, streak detection, sidechain filtering | PASS |
| Context Audit | `context_audit.py`, `tests/test_context_audit.py` | Unit test with synthetic log, frontmatter block scalar parsing | PASS |
| Workflow Metrics & Cache Check | `workflow_metrics.py`, `cache_check.py`, `tests/test_workflow_metrics.py` | Unit tests for deduplication, cost aggregation, replay logic | PASS |
| Test Slot Limiter | `test_slot.py`, `int_delta_tests.ps1` | Code review of atomic slot acquisition, stale PID cleanup, exit code forwarding | PASS |
| Supervisor & Gemini Automation | `pm-supervisor.ps1`, `gemini-ws.ps1`, `gemini-launch.ps1` | Static review, prompt quote validation, archive extraction analysis | PASS |
| Documentation Accuracy | `README.md`, `CLAUDE_CLI_SUBAGENTS.md`, `tasks/PM_POLICY.md`, `tasks/AGENT_BRIEF_FOOTER.md` | Cross-verification of flags, defaults, markdown links, and paths against code | PASS |
| Test Suite Execution | `tools/agent-workflow/tests` | Executed 217 tests using project `.venv` python (`-q -n 2`) | PASS (217 passed in 11.93s) |

---

## Limitations & Items Not Checked

1. **Live Claude Code Worker Execution:** Live interactive or headless `claude -p` sessions were not spawned, as Claude Code CLI requires active interactive user credentials/tokens not provisioned in this automated test environment. Command generation, `--settings` payload construction, and hook wiring were validated via unit tests.
2. **Native Linux Runtime Execution:** Tests and validation were conducted on the Windows host. Linux-specific execution branches (`bin/python`, `os.killpg`, and `$IsLinux` handling in PowerShell) were verified by static analysis and unit tests rather than native execution on an Ubuntu kernel.
3. **Local Workspace Extraction Scope:** Files under `tools/agent-workflow/*` were not directly populated in the current workspace directory by `gemini-ws.ps1` due to its `git archive` path filter (`src tests configs scripts`); all files were inspected via `notes/delta.diff` and verified against the worktree repository.

# Delta Review Report: AGENT-WORKFLOW Attempt 2

- **Reviewer:** Gemini (effort high)
- **Date:** 2026-10-10
- **Scope:** Verification of AGENT-WORKFLOW Attempt 2 fixes for P3 findings F-01 through F-08 ([notes/REVIEW_GEMINI_A1.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/notes/REVIEW_GEMINI_A1.md)) in [tools/agent-workflow/](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow), PM regex neutralization fix in [gemini-ws.ps1](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/gemini-ws.ps1) and [int_delta_tests.ps1](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/int_delta_tests.ps1), AST parsing and runtime check of all PowerShell scripts under [tools/agent-workflow/](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow), test suite execution under `.venv` with `-n 2`, and search for regressions and remaining bypass classes.
- **Reference Artifacts:** [notes/delta.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/notes/delta.diff), [notes/REVIEW_GEMINI_A1.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/notes/REVIEW_GEMINI_A1.md), [tools/agent-workflow/](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/).
- **Verdict:** **PASS** (All F-01..F-08 findings and the PM `-replace` regex bug are verified resolved; no P0–P2 blocking findings with named wrong results exist; all 293 tests pass cleanly).

---

## Executive Summary

AGENT-WORKFLOW Attempt 2 successfully addresses all 8 previous findings (F-01 through F-08) from Attempt 1, implements clean-checkout directory handling, widens the workspace archive allowlist, expands PowerShell argument parsing (unique-prefix matching and `-opt:value`), covers cmd glued switches (`/c`, `/k`, `/r`), handles quoted `.Kill()`/`.Terminate()` method invocations, and blocks CIM/WMI `Terminate` method invocations across argument spellings and positional usages.

In addition, the post-A1 regression where an invalid regex `-replace '\', '/'` broke [gemini-ws.ps1](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/gemini-ws.ps1) and [int_delta_tests.ps1](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/int_delta_tests.ps1) has been completely resolved via `-replace '\\', '/'`. All PowerShell scripts under [tools/agent-workflow/](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow) were validated using the official PowerShell AST parser (`[System.Management.Automation.Language.Parser]::ParseFile`) with zero syntax or parse errors detected, and all runtime regex evaluations were verified.

All 293 tests in [tools/agent-workflow/tests](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/tests) were executed using the project virtual environment (`.venv`) and passed in 13.08s (`-q -n 2`). Numeric-PID termination commands across Bash, Cmd, and PowerShell remain allowed as required.

Three low-severity (P3) edge cases in process guard heuristic patterns were identified during deep probing (PowerShell Windows-style `/` switch delimiters, pipeline `ForEach-Object Terminate`, and the `iwmi` alias); none produce wrong results in supported workflows or block normal operations.

---

## Findings Table

| ID | Severity | File:Line | Scenario | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class & Siblings |
|---|---|---|---|---|---|---|---|
| F-09 | P3 | [`tools/agent-workflow/hooks/process_guard.py:337`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L337) | Invoking PowerShell using Windows switch delimiter `/`, e.g. `powershell /c "Stop-Process -Name python"`, `powershell /command "..."`, or `powershell /encodedcommand <b64>`. | **Observed:** `classify()` returns `None` (allowed) because `_inner_command` handles `shell_kind == "ps"` by delegating exclusively to `_ps_opt`, which requires `name.startswith("-")`, and fails to fall through to `SHELL_C_OPTS` where `"/c"` resides.<br>**Expected:** Extract inner command when PowerShell uses Windows-standard `/` parameter switch delimiter. | In `_ps_opt`: allow `name.startswith(("-", "/"))` and strip leading `[-/]` when prefix-matching against `names` and `aliases`. | Reproduced via Python probe (`classify('powershell /c "Stop-Process -Name python"', 'Bash')` -> `None`). | CLI switch delimiter parser omission; siblings: F-04, F-05, F-06. |
| F-10 | P3 | [`tools/agent-workflow/hooks/process_guard.py:105`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L105) | Piping process objects into `ForEach-Object` / `%` invoking `Terminate`, e.g. `Get-CimInstance Win32_Process \| % Terminate` or `Get-Process python \| ForEach-Object -MemberName Terminate`. | **Observed:** `classify()` returns `None` because the pipeline regex at line 105 strictly matches `kill\b`, omitting `terminate`.<br>**Expected:** Block piping process objects into `ForEach-Object` / `%` with `Terminate`. | Change pattern at line 105 to: `r"\|\s*(%\|foreach(-object)?)\s+(-memberName\s+)?(kill\|terminate)\b"`. | Reproduced via Python probe (`classify('Get-CimInstance Win32_Process \| % Terminate', 'PowerShell')` -> `None`). | Incomplete method name alternation in regex pattern; siblings: F-07, F-08. |
| F-11 | P3 | [`tools/agent-workflow/hooks/process_guard.py:113`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L113) | PowerShell command invoking CIM/WMI process termination using built-in cmdlet alias `iwmi` (`Invoke-WmiMethod`), e.g. `iwmi -Class Win32_Process -Name Terminate`. | **Observed:** `classify()` returns `None` because regex at line 113 specifically matches `\bInvoke-(Cim\|Wmi)Method\b`, omitting built-in alias `iwmi`.<br>**Expected:** Block WMI process termination invoked via `iwmi` alias. | Update regex at line 113 to: `r"\b(Invoke-(Cim\|Wmi)Method\|iwmi)\b.{0,400}?\bterminate\b"`. | Reproduced via Python probe (`classify('iwmi -Class Win32_Process -Name Terminate', 'PowerShell')` -> `None`). | Cmdlet alias omission in regex pattern; siblings: F-08. |

---

## Detailed Verification of Attempt 2 Fixes

### 1. F-01: Missing-Directory Handling in `cache_check.py`
- **Location:** [`tools/agent-workflow/cache_check.py:55`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/cache_check.py#L55)
- **Implementation:** Loop iteration is safely guarded: `for worker in sorted(p for p in (JOBS.iterdir() if JOBS.is_dir() else ()) if p.is_dir()):`.
- **Validation:** When `.tmp/cli-jobs` does not exist on a clean checkout, `JOBS.is_dir()` returns `False` and an empty tuple `()` is traversed. No `FileNotFoundError` is raised. Verified via unit test [`test_clean_checkout.py::test_log_scanners_treat_missing_jobs_dir_as_empty`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/tests/test_clean_checkout.py#L386).
- **Status:** **PASS** (Resolved with zero regressions).

### 2. F-02: Missing-Directory Handling in `cli_worker.py`
- **Location:** [`tools/agent-workflow/cli_worker.py:176`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/cli_worker.py#L176) and [`tools/agent-workflow/cli_worker.py:198`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/cli_worker.py#L198)
- **Implementation:**
  - In `RegistryLock.__enter__`: `LOCK.parent.mkdir(parents=True, exist_ok=True)`.
  - In `save()`: `REGISTRY.parent.mkdir(parents=True, exist_ok=True)`.
- **Validation:** On a clean checkout before `.tmp/pm-state` exists, `RegistryLock` ensures the parent directory exists before `os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)`. Similarly, `save()` ensures the parent directory exists before writing `REGISTRY`. Verified via unit test [`test_clean_checkout.py::test_registry_lock_and_save_create_missing_state_dir`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/tests/test_clean_checkout.py#L371).
- **Status:** **PASS** (Resolved with zero regressions).

### 3. F-03: Workspace Archive Scope in `gemini-ws.ps1`
- **Location:** [`tools/agent-workflow/gemini-ws.ps1:18-23`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/gemini-ws.ps1#L18-L23)
- **Implementation:**
  Replaced hardcoded path list with dynamic allowlist filtering:
  ```powershell
  $allow = 'src', 'tests', 'configs', 'scripts', 'tools', 'docs', 'tasks', 'contracts', 'prompts'
  $tracked = @(git -C $Worktree ls-tree --name-only $Head)
  $paths = @($allow | Where-Object { $tracked -contains $_ })
  if ($paths.Count -eq 0) { throw 'no reviewable directories in Head' }
  git -C $Worktree archive --format=tar -o $tar $Head @paths
  ```
- **Validation:** `tools` is now explicitly archived, allowing tooling changes under `tools/` to be extracted directly into Gemini review workspaces (including the current workspace). Excluded directories (`.secrets`, `models`, `.venv`, `.tmp`) remain strictly excluded. Verified via unit test [`test_clean_checkout.py::test_gemini_workspace_archive_allowlist`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/tests/test_clean_checkout.py#L409).
- **Status:** **PASS** (Resolved with zero regressions).

### 4. F-04: PowerShell `-Command` Prefixes and `-opt:value`
- **Location:** [`tools/agent-workflow/hooks/process_guard.py:85-86, 282-295, 333-340`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L85-L86)
- **Implementation:** Added `PS_COMMAND_NAMES = ("-command", "-commandwithargs")`, `PS_COMMAND_ALIASES = {"-cwa", "-ec"}`. Created `_ps_opt()` to match any unique prefix of `-command` or `-commandwithargs` and parse `-opt:value` glued syntax. Added `_inner_command()` to extract inner shell commands.
- **Validation:** Blocked commands include `powershell -c "Stop-Process -Name python"`, `-co`, `-com`, `-comm`, `-comma`, `-comman`, `-command`, `-cwa`, `-commandwithargs`, and colon syntax `-co:"Stop-Process -Name python"`. Numeric PID commands (e.g. `powershell -co "Stop-Process -Id 123"`) remain allowed. Tested via [`test_process_guard.py::test_powershell_command_parameter_prefixes_are_inspected`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/tests/test_process_guard.py#L438).
- **Status:** **PASS** (Resolved; minor edge case F-09 noted).

### 5. F-05: PowerShell `-EncodedCommand` Prefixes and `-opt:value`
- **Location:** [`tools/agent-workflow/hooks/process_guard.py:87-88, 333-358`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L87-L88)
- **Implementation:** Added `PS_ENCODED_NAMES = ("-encodedcommand",)`, `PS_ENCODED_ALIASES = {"-ec"}`. Updated `_decode_encoded(args, ps=True)` to use `_ps_opt` and decode base64 UTF-16LE payloads from either space-separated arguments or glued `-opt:value`.
- **Validation:** Blocks `-e`, `-en`, `-enc`, `-enco`, `-encod`, `-encoded`, `-encodedcommand`, `-ec`, and `-e:<b64>`. Numeric PID payloads remain allowed. Tested via [`test_process_guard.py::test_powershell_encoded_parameter_prefixes_are_decoded`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/tests/test_process_guard.py#L445).
- **Status:** **PASS** (Resolved; minor edge case F-09 noted).

### 6. F-06: Cmd Glued Switches `/c`, `/k`, `/r`
- **Location:** [`tools/agent-workflow/hooks/process_guard.py:82, 89, 365-367`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L82)
- **Implementation:** Added `/r` to `SHELL_C_OPTS`. Added `CMD_COMMAND_OPT = re.compile(r"^/[ckr]", re.I)`. In `_inner_command`, matching cmd switches unpack the remainder of the token (`a[2:]`) glued directly to `/c`, `/k`, or `/r`.
- **Validation:** Blocks `cmd /c"taskkill /IM python.exe"`, `cmd /k"..."`, `cmd /r"..."`, `cmd /C"..."`, `cmd /ctaskkill /IM python.exe`, and `cmd.exe /s /c"..."`. Commands targeting literal numeric PIDs (`cmd /c"taskkill /PID 123"`) remain allowed. Tested via [`test_process_guard.py::test_cmd_glued_and_spaced_switches_are_inspected`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/tests/test_process_guard.py#L453).
- **Status:** **PASS** (Resolved with zero regressions).

### 7. F-07: Quoted `.Kill()`/`.Terminate()` Method Names
- **Location:** [`tools/agent-workflow/hooks/process_guard.py:101`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L101)
- **Implementation:** Updated pattern to `r"(\$\w+|\$_|\)|\]|\})\s*\.\s*['\"]?(kill|terminate)['\"]?\s*\("`. Added support for `'` and `"` around method names and added `\}` as a valid receiver token.
- **Validation:** Blocks `$p."Kill"()`, `$p.'Kill'()`, `(Get-Process python).'Kill'()`, `$_."Kill"()`, `${proc}."Kill"()`, and `@(...).ForEach({ $_.Kill() })`. Unrelated method invocations (`$p.'Name'()`) remain allowed. Tested via [`test_process_guard.py::test_powershell_method_spellings_are_blocked`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/tests/test_process_guard.py#L476).
- **Status:** **PASS** (Resolved with zero regressions).

### 8. F-08: `Invoke-CimMethod`/`Invoke-WmiMethod` Terminate Method
- **Location:** [`tools/agent-workflow/hooks/process_guard.py:113-114`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L113-L114)
- **Implementation:** Added multiline regex `re.compile(r"\bInvoke-(Cim|Wmi)Method\b.{0,400}?\bterminate\b", re.I | re.S)`.
- **Validation:** Blocks positional method calls (`Invoke-CimMethod $p Terminate`), abbreviated parameters (`-Method Terminate`, `-Me Terminate`), quoted method names (`-MethodName 'Terminate'`), and multiline calls (`Invoke-CimMethod $x\nTerminate`). Unrelated methods (`Invoke-CimMethod $x -MethodName Create`) remain allowed. Tested via [`test_process_guard.py::test_powershell_method_spellings_are_blocked`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/tests/test_process_guard.py#L484-L490).
- **Status:** **PASS** (Resolved; minor edge case F-11 noted).

---

## PowerShell Scripts Syntax and Runtime Audit

### 1. AST Parser Validation
Every PowerShell script under [tools/agent-workflow/](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow) was parsed using `[System.Management.Automation.Language.Parser]::ParseFile`:

| Script Path | Error Count | Parse Status | Notes |
|---|---|---|---|
| [`tools/agent-workflow/gemini-launch.ps1`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/gemini-launch.ps1) | 0 | **PASS** | Valid syntax, single-line prompt assertion intact. |
| [`tools/agent-workflow/gemini-ws.ps1`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/gemini-ws.ps1) | 0 | **PASS** | Valid syntax, allowlist filtering intact. |
| [`tools/agent-workflow/int_delta_tests.ps1`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/int_delta_tests.ps1) | 0 | **PASS** | Valid syntax, platform interpreter discovery intact. |
| [`tools/agent-workflow/pm-supervisor.ps1`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/pm-supervisor.ps1) | 0 | **PASS** | Valid syntax, missing-state directory creation intact. |

### 2. Runtime Regex and Path Neutralization Check
The invalid `-replace '\', '/'` pattern from A1 was previously causing runtime exceptions:
`System.Management.Automation.RuntimeException: parsing "\" - Illegal \ at end of pattern.`

In the current tree:
- In [`tools/agent-workflow/gemini-ws.ps1:13`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/gemini-ws.ps1#L13): `$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path -replace '\\', '/'`
- In [`tools/agent-workflow/int_delta_tests.ps1:5`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/int_delta_tests.ps1#L5): `$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path -replace '\\', '/'`
- In [`tools/agent-workflow/pm-supervisor.ps1:21`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/pm-supervisor.ps1#L21): `[version]($_.Directory.Parent.Name -replace '[^0-9.].*$', '')`

All `-replace` regex patterns were executed against test inputs and verified to execute without runtime errors or parse warnings.

### 3. Missing-Directory Handling in `pm-supervisor.ps1`
- [`tools/agent-workflow/pm-supervisor.ps1:17`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/pm-supervisor.ps1#L17): `New-Item -ItemType Directory -Force -Path $state | Out-Null` ensures `.tmp/pm-state` is created before use.
- [`tools/agent-workflow/pm-supervisor.ps1:49`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/agentwf-a2-review-g/tools/agent-workflow/pm-supervisor.ps1#L49): `if (-not (Test-Path -LiteralPath $reg)) { return @() }` gracefully returns empty list if `agents.json` does not exist yet, preventing false `REGISTRY_ERROR` events.

---

## Numeric-PID Kills Verification

Numeric-PID process termination remains allowed across all supported shells and tools as mandated:
- **Bash:** `kill 123`, `kill -9 123`, `kill -s TERM 123`, `kill -- 123` -> **ALLOWED** (`None`).
- **PowerShell:** `Stop-Process -Id 123`, `Stop-Process 123`, `spps -Id 123 -Force`, `powershell -c "Stop-Process -Id 123"`, `powershell -co "Stop-Process -Id 123"` -> **ALLOWED** (`None`).
- **Cmd:** `taskkill /PID 123`, `taskkill /F /PID 123 /T`, `cmd /c "taskkill /PID 123"`, `cmd /c"taskkill /PID 123"` -> **ALLOWED** (`None`).

---

## Coverage Table

| Component / Area | Primary Files | Verification Method | Status |
|---|---|---|---|
| F-01 Directory Handling | `cache_check.py` | Clean-checkout simulation unit tests | **PASS** |
| F-02 State Lock Directory | `cli_worker.py` | Missing `.tmp/pm-state` unit tests | **PASS** |
| F-03 Archive Allowlist | `gemini-ws.ps1` | Allowlist inspection & extraction validation | **PASS** |
| F-04 PS `-Command` Prefixes | `hooks/process_guard.py` | Unit tests & prefix permutations | **PASS** |
| F-05 PS `-Encoded` Prefixes | `hooks/process_guard.py` | Unit tests & base64 decode tests | **PASS** |
| F-06 Cmd Glued Switches | `hooks/process_guard.py` | Glued switch unit tests (`/c"..."`, `/k"..."`, `/r"..."`) | **PASS** |
| F-07 Quoted Methods | `hooks/process_guard.py` | Unit tests on single/double quoted `.Kill` / `.Terminate` | **PASS** |
| F-08 CIM/WMI Terminate | `hooks/process_guard.py` | Unit tests on positional and multiline arguments | **PASS** |
| PM Regex Neutralization | `gemini-ws.ps1`, `int_delta_tests.ps1` | Live PowerShell `-replace` runtime evaluation | **PASS** |
| Supervisor State Handling | `pm-supervisor.ps1` | Clean checkout static & runtime analysis | **PASS** |
| PowerShell Script ASTs | All `.ps1` in `tools/agent-workflow` | Official PowerShell AST parser validation | **PASS** (0 errors across 4 scripts) |
| Test Limiter & Concurrency | `test_slot.py` | Code review and slot directory logic | **PASS** |
| Unit & Regression Suite | `tools/agent-workflow/tests` | Executed 293 tests via `.venv` Python (`-q -n 2`) | **PASS** (293 passed in 13.08s) |

---

## Limitations & Items Not Checked

1. **Native Linux Execution:** Tests and PowerShell AST validations were executed on the Windows host. Linux-specific paths (`bin/python` vs `Scripts/python.exe` and `$IsLinux` conditionals) were verified via static analysis and existing cross-platform unit tests rather than native execution on an Ubuntu kernel.
2. **Interactive Claude Code Subagent Turns:** Real live API calls to Claude Code CLI were not dispatched, as the test environment does not provision interactive human credentials. Hook settings, payload generation, and CLI parameter assembly were validated via unit tests.
3. **Workspace Cleanup Verification:** Reclaimed disk space by removing the pytest temporary directory (`.tmp/pytest`) created during test execution. No background tasks or temporary processes were left running.

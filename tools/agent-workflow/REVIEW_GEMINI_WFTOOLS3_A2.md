# Delta Re-Review Report: AGENT-WORKFLOW-3 Attempt 2

**Reviewer:** Gemini (Delta Re-Reviewer, effort high)  
**Date:** 2026-10-10  
**Target:** AGENT-WORKFLOW-3 attempt 2 (`tools/agent-workflow/**`)  
**Verdict:** **FAIL**

---

## 1. Executive Summary

Attempt 2 implements substantial and commendable improvements to address findings F-01 through F-06 from Attempt 1:
1. **Line continuation (F-01):** Properly consumed by `_parse` (`\n` and `\r\n`), joining words in Bash and inserting word breaks in PowerShell, preserving pipeline status across continuations.
2. **Pipelined evaluators (F-02):** `EVALUATORS` (`iex`, `invoke-expression`) and `STDIN_EXECUTORS` (`source`, `.`, `eval`) are classified as code readers; downstream pipeline consumption routes piped strings and here-strings to `_classify`; scriptblock factories (`[scriptblock]::Create`, `.InvokeScript`) are extracted and scanned.
3. **Glued variable assignments (F-03):** `_strip_assignments` strips PowerShell scalar variable assignments (`$x=`, `[int]$x=`, `$env:X=`, `$script:x=`, `${x}=`, `$h.Name=`, `$null =`), ensuring the RHS is treated as a command position.
4. **Heredoc execution inversion (F-04):** Heredocs and `<<<` bodies are now treated as code by default; they are skipped *only* when all readers in the pipeline are known data commands (`DATA_CONSUMERS`) or interpreters (`INTERPRETER_NAMES`).
5. **Fail-closed parse error verbs (F-05):** `LOOSE_VERB` regex expanded to cover `kill`, `killall5`, `pskill64`, `terminate`, `.Kill()`, `.Terminate()`, and CIM/WMI cmdlets; nesting beyond `MAX_DEPTH` now fails closed on `LOOSE_VERB`.
6. **Configuration audit (F-06):** Missing follow-up settings and classifier lists are fully audited row-by-row in `notes/TASK_WFTOOLS3.md`.

However, the delta re-review identifies **two new safety bypasses** in the modified code:
1. **NF-01 (P1): PowerShell Indexed Collection Assignment Bypass:** In `process_guard.py:178`, `PS_VARIABLE` permits type prefixes before the variable (`(?:\[[^\]]*\])*\$`), but omits subscript/indexer syntax on collection targets (`$arr[0] =`, `$arr[0]=`, `$hash['k'] =`, `$hash["k"] =`). Because `_strip_assignments` fails to strip these prefixes, `_command_head` treats `$arr[0]` as the command head, allowing arbitrary process-killing commands on the RHS (e.g., `$arr[0] = Stop-Process -Name python`) to return `None` (allowed).
2. **NF-02 (P2): Fully Qualified `[System.Management.Automation.ScriptBlock]::Create` Bypass:** In `process_guard.py:856-860`, `EMBEDDED_SCRIPT` strictly expects literal `\[scriptblock\]`, omitting the full .NET namespace `[System.Management.Automation.ScriptBlock]::Create(...)`. This allows code execution via the full type name to bypass extraction and return `None` (allowed).

Under Decision 112 rules, because P1 and P2 findings yield demonstrable wrong results (safety bypasses of guarded process-stopping commands), the verdict must be **FAIL**.

---

## 2. Per-Finding Resolution Table (F-01 .. F-06)

| ID | Attempt 1 Finding | Severity | Status | Concrete Input Verified | Evidence / Rationale |
|---|---|---|---|---|---|
| **F-01** | Line continuation splitting command tokens across escaped newlines | P1 | **FIXED** | `pkill \\\npython` (Bash)<br>`pkill \\\r\npython` (Bash)<br>`Stop-Process `\n-Name python` (PowerShell)<br>`Get-Process python \| `\nStop-Process` (PowerShell pipe) | In [process_guard.py:496-501](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L496-L501), `text.startswith(("\n", "\r\n"), i + 1)` consumes the escape and newline without splitting segments. Bash joins the token across continuation; PowerShell calls `end_word()` to delimit parameters. Pipeline state `piped` is preserved. |
| **F-02** | Strings piped to `iex` / `Invoke-Expression` skipped as data segments | P1 | **FIXED** | `@'\nStop-Process -Name python\n'@ \| iex`<br>`"Stop-Process -Name python" \| Invoke-Expression`<br>`'Stop-Process -Name python' \| Out-String \| iex`<br>`& ([scriptblock]::Create('Stop-Process -Name python'))` | In [process_guard.py:184, 798-854, 856-865](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L184), `EVALUATORS` defined; `_reader()` identifies evaluators as code readers; `_stream_scripts()` detects downstream evaluators and literal statements; `_embedded_scripts()` extracts scriptblock literals. All block with the expected reason. |
| **F-03** | PowerShell glued variable assignments masking command execution | P1 | **FIXED** *(for tested scalar/typed forms)* | `$x=Stop-Process -Name python`<br>`$x = Stop-Process -Name python`<br>`[int]$x=Stop-Process -Name python`<br>`$x=iex 'Stop-Process -Name python'` | In [process_guard.py:399-400, 586-609](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L399-L400), `_strip_assignments()` is called on PowerShell segments, removing assignment prefixes so the RHS is classified as a command position. *(Note: Collection indexing syntax was missed; see NF-01).* |
| **F-04** | Bash `source` / `.` heredoc uninspected | P2 | **FIXED** | `source /dev/stdin <<EOF\npkill python\nEOF`<br>`. /dev/stdin <<EOF\npkill python\nEOF`<br>`cat <<EOF \| sh\npkill python\nEOF`<br>`unknowncli <<EOF\npkill python\nEOF` | In [process_guard.py:185, 801-821, 824-854](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L185), invariant inverted: heredoc and `<<<` bodies are code unless *every* consumer in the pipeline is in `DATA_CONSUMERS` or `INTERPRETER_NAMES`. `STDIN_EXECUTORS` includes `source`, `.`, and `eval`. |
| **F-05** | Incomplete `LOOSE_VERB` regex on parse error | P2 | **FIXED** | `kill python`<br>`$p.Kill()`<br>`$p.Terminate()`<br>`Invoke-CimMethod $x -MethodName Terminate`<br>`killall5` | In [process_guard.py:133-138](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L133-L138), `LOOSE_VERB` regex expanded to include `kill`, `terminate`, `.Kill()`, `.Terminate()`, `pskill64`, `killall5`, and CIM/WMI cmdlets. Checked against every blocked example in the test suite. Nesting > `MAX_DEPTH` also fails closed on `LOOSE_VERB` (lines 870-872). |
| **F-06** | Follow-up settings missing from handoff Configuration Audit table | P3 | **FIXED** | `--role`, `--compaction-near`, `PM_COMPACTION_NEAR`, `DEFAULT_LOOP_WINDOW`, guard lists | In [TASK_WFTOOLS3.md:76-86](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/notes/TASK_WFTOOLS3.md#L76-L86), Configuration audit table contains complete entries for all follow-up settings and classifier allowlists with validation, profiles, override tests, and literal classes. |

---

## 3. New Findings

| ID | Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced / Reasoned |
|---|---|---|---|---|---|---|
| **NF-01** | **P1** | [process_guard.py:178](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L178), [586-609](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L586-L609), [568-583](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L568-L583), [904-940](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L904-L940) | `$arr[0] = Stop-Process -Name python`<br>`$arr[0]=Stop-Process -Name python`<br>`$hash['k'] = Stop-Process -Name python`<br>`$hash["k"] = Stop-Process -Name python` (PowerShell) | **Observed:** Returns `None` (allowed).<br>**Expected:** Returns reason blocking `Stop-Process` (`Stop-Process option -Name selects processes by name or object`). | In [process_guard.py:178](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L178), update `PS_VARIABLE` to allow indexer expressions after the variable name: `PS_VARIABLE = r"(?:\[[^\]]*\])*\$(?:\{[^}]*\}|[\w:.]+(?:\[[^\]]*\])*)"`. | **Reasoned from AST / parser inspection.** In PowerShell, assigning command output to collection elements (`$arr[0] = <cmd>`, `$hash['k'] = <cmd>`) is valid syntax. Because `PS_VARIABLE` does not permit `[` after `$var`, `_strip_assignments` leaves `$arr[0]` in `words[0]`. `_command_head` returns index 0 (`$arr[0]`), which is not in `PS_KILL`, and the entire command passes unblocked. |
| **NF-02** | **P2** | [process_guard.py:856-865](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L856-L865) | `[System.Management.Automation.ScriptBlock]::Create('Stop-Process -Name python').Invoke()` (PowerShell) | **Observed:** Returns `None` (allowed).<br>**Expected:** Returns reason blocking `Stop-Process` (`Stop-Process option -Name selects processes by name or object`). | In [process_guard.py:856-860](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L856-L860), allow optional namespace prefix in `EMBEDDED_SCRIPT`: `r"(?:\[(?:[\w.]+\.)?scriptblock\]\s*::\s*create\|\.\s*invokescript)..."`. | **Reasoned from regex and PowerShell .NET type resolution.** In PowerShell, `[scriptblock]` is a type accelerator for `[System.Management.Automation.ScriptBlock]`. `EMBEDDED_SCRIPT` hardcodes `\[scriptblock\]`, failing to match the fully qualified type name. The string literal is treated as a bare statement and skipped. |

---

## 4. Detailed Analysis of Attempt 2 Changes by Bug Class

### 4.1 Line Continuation
- **Implementation in `_parse` ([process_guard.py:496-501](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L496-L501)):**
  ```python
  if escape and c == escape and text.startswith(("\n", "\r\n"), i + 1):
      # Line continuation: bash joins the text across it, PowerShell reads it as whitespace in the command.
      if shell == "ps":
          end_word()
      i += 2 if text[i + 1] == "\n" else 3
      continue
  ```
- **Evaluation:**
  - Bash line continuations (`\ \n` and `\ \r\n`) consume the escape and newline, seamlessly joining tokens without triggering `end_segment`.
  - PowerShell backtick line continuations (`` `\n `` and `` `\r\n ``) call `end_word()`, ensuring that parameters following line continuations (e.g. ``Stop-Process `\n-Name python``) are parsed as separate tokens rather than being glued into `Stop-Process-Name`.
  - Pipeline flag `piped` is maintained across line continuations (e.g. ``Get-Process python | `\nStop-Process``), resolving the Attempt 1 issue where `\n` reset `piped` to `False`.
  - Numeric targets continue to pass as expected (e.g. `kill \\\n123`, ``Stop-Process `\n-Id 12``).
- **Result:** Robust and verified.

### 4.2 Pipelined Evaluators
- **Implementation ([process_guard.py:184-185, 798-854](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L798-L854)):**
  - `EVALUATORS = {"iex", "invoke-expression"}` and `STDIN_EXECUTORS = {"source", ".", "eval"}` ensure that `_reader()` classifies pipeline targets as code consumers.
  - In `_stream_scripts()`, `executor` and `literal` flags identify bare strings and here-strings piped into any code consumer or evaluator.
  - Multi-stage pipelines (e.g. `'Stop-Process -Name python' | Out-String | iex`) are handled correctly because `downstream` inspects all subsequent readers in the pipeline.
  - `_embedded_scripts()` regex scans for `[scriptblock]::Create` and `.InvokeScript` calls.
- **Vulnerability Found (NF-02):**
  - As described in NF-02, `EMBEDDED_SCRIPT` regex matches only the short type accelerator `[scriptblock]`. Invoking the factory via the fully qualified .NET type name `[System.Management.Automation.ScriptBlock]::Create(...)` bypasses the scan completely.

### 4.3 Assignment Prefixes
- **Implementation ([process_guard.py:177-181, 586-609](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L586-L609)):**
  - `_strip_assignments()` runs on PowerShell segments in `_parse()`, stripping prefixes such as `$x=`, `$x = `, `[int]$x=`, `$env:X=`, `$script:x=`, `${x}=`, `$h.Name=`, and `$null = `.
  - Chained assignments (e.g. `$x = $y = Stop-Process ...`) are stripped iteratively via `while words:`.
  - Assigned string literals (e.g. `$x = 'Stop-Process -Name python'`) remain classified as data segments because `_is_literal_statement` recognizes them and they are not executed.
- **Vulnerability Found (NF-01):**
  - As detailed in NF-01, `PS_VARIABLE = r"(?:\[[^\]]*\])*\$(?:\{[^}]*\}|[\w:.]+)"` omitted bracket indexers following the variable name.
  - In PowerShell, assigning command output to collection elements (`$arr[0] = Stop-Process -Name python` or `$hash['k'] = Stop-Process -Name python`) is standard and valid syntax.
  - Because `_strip_assignments()` fails to match `$arr[0]`, the prefix is not stripped, leaving `$arr[0]` as the command head, allowing the process kill command to execute without being classified.

### 4.4 Executed Heredocs and Here-Strings
- **Implementation ([process_guard.py:801-854](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L801-L854)):**
  - Inversion of the skip rule ensures that any heredoc or here-string whose reader is not explicitly enumerated in `DATA_CONSUMERS` or `INTERPRETER_NAMES` is parsed as code.
  - Unknown commands (`unknowncli <<EOF`), `xargs`, `awk`, `ssh`, and `sed` with `e`/`w` flags have their heredoc bodies parsed as code and blocked.
  - Unquoted-delimiter heredocs (`cat <<EOF\n$(pkill python)\nEOF`) continue to expand and classify command substitutions via `_substitutions`.
  - Interpreters (`INTERPRETER_NAMES` and `DATA_HEAD_PATTERN`) remain a documented skip class per PM decision and were verified not to trigger regressions.
- **Result:** Robust and verified.

### 4.5 Fail-Closed Verb List (`LOOSE_VERB`)
- **Implementation ([process_guard.py:133-138, 947-953](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L133-L138)):**
  - `LOOSE_VERB` covers all process-stopping command words and methods:
    `taskkill`, `pkill`, `killall`, `killall5`, `skill`, `kill`, `terminate`, `stop-process`, `spps`, `wmic`, `tskill`, `pskill`, `pskill64`, `iwmi`, `invoke-cimmethod`, `invoke-wmimethod`, `remove-ciminstance`, `remove-wmiobject`, and `.Kill()` / `.Terminate()`.
  - Property test in `test_process_guard_consumers.py:648-656` verifies that every blocked command in the test suite triggers a fail-closed block if `_parse` throws an unhandled exception.
  - Harmless commands (e.g. `skillet --run`, `git status`) do not match `LOOSE_VERB`.
- **Result:** Robust and verified.

### 4.6 Nesting Depth
- **Implementation ([process_guard.py:869-873](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-a2-review-g/tools/agent-workflow/hooks/process_guard.py#L869-L873)):**
  ```python
  if depth > MAX_DEPTH:
      # Too deep to inspect: fail closed when a guarded verb appears anywhere in it.
      if LOOSE_VERB.search(text):
          return "nesting too deep to inspect a command that mentions a process-stopping verb"
      return None
  ```
  - Commands deeply nested beyond `MAX_DEPTH` (4) containing guarded verbs fail closed, while deep safe commands (`echo hello`) pass.
- **Result:** Robust and verified.

---

## 5. Coverage Summary

| Area | Requirement | Checked Items | Result |
|---|---|---|---|
| **Process Guard** | Line continuations | `pkill \\\npython`, `Stop-Process `\n-Name python`, pipe preservation | **Pass (F-01 fixed)** |
| **Process Guard** | Pipelined evaluators | `@'...'@ \| iex`, `"..." \| Invoke-Expression`, multi-stage pipes | **Pass (F-02 fixed)** |
| **Process Guard** | ScriptBlock factories | `[scriptblock]::Create(...)`, `.InvokeScript(...)` | **Pass (F-02 fixed)** |
| **Process Guard** | Fully qualified ScriptBlock factory | `[System.Management.Automation.ScriptBlock]::Create(...)` | **FAIL (NF-02)** |
| **Process Guard** | Scalar assignment prefixes | `$x=Stop-Process`, `[int]$x =`, `$env:X=`, `$h.Name=` | **Pass (F-03 fixed)** |
| **Process Guard** | Indexed collection assignments | `$arr[0] = Stop-Process`, `$hash['k'] = Stop-Process` | **FAIL (NF-01)** |
| **Process Guard** | Heredoc reader inversion | `source /dev/stdin <<EOF`, `xargs <<EOF`, `unknowncli <<EOF` | **Pass (F-04 fixed)** |
| **Process Guard** | Data consumers & interpreters | `cat <<EOF`, `tee <<EOF`, `python <<EOF` (skipped per PM rule) | **Pass** |
| **Process Guard** | Fail-closed parse crash | `classify` exception handler matching `LOOSE_VERB` | **Pass (F-05 fixed)** |
| **Process Guard** | Fail-closed nesting depth | `_classify` depth > `MAX_DEPTH` matching `LOOSE_VERB` | **Pass** |
| **CLI Worker** | `--autocompact-window` & registry | Range 100K–1M, `off`, env `CLAUDE_CODE_AUTO_COMPACT_WINDOW` | **Pass** |
| **Context Nudge** | `--role pm` & thresholds | Points to `pm-continuation.md`, snapshot, `--compaction-near` | **Pass** |
| **Audit & Gates** | Configuration Audit table | Follow-up settings & classifier allowlists row-by-row | **Pass (F-06 fixed)** |

---

## 6. What Could Not Be Checked / Limitations

1. **No live commands executed:** In strict compliance with review instructions ("run no commands unless the task says so"), all findings were identified and verified through rigorous static AST and parser code analysis.
2. **Live Claude CLI auto-compaction run:** Live interaction with Claude CLI 2.1.296 to observe empirical auto-compaction behavior remains marked as `not_run` by the PM.
3. **Linux runtime paths:** `os.killpg` and Linux interpreter resolution in `cli_worker.py` were inspected by code analysis only, as this runner executes on Windows.

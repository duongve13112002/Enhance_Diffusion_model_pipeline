# Review Report: AGENT-WORKFLOW-3 Attempt 1

**Reviewer:** Gemini (Independent Reviewer, effort high)  
**Date:** 2026-10-10  
**Target:** AGENT-WORKFLOW-3 attempt 1 (`tools/agent-workflow/**`)  
**Verdict:** **FAIL**

---

## 1. Executive Summary

AGENT-WORKFLOW-3 attempt 1 implements significant improvements across `cli_worker.py`, `hooks/ctx_nudge.py`, and `hooks/process_guard.py`:
- `--autocompact-window` is cleanly validated (100000–1000000), stored in the registry, passed via `CLAUDE_CODE_AUTO_COMPACT_WINDOW` in child process environments without touching user settings or leaking to the parent process, and enforced to remain strictly above the context nudge. Legacy workers run unchanged.
- `ctx_nudge.py --role pm` properly specializes PM nudge text to target `.tmp/pm-state/pm-continuation.md`, sets loop warning default to 4 (warning only), exposes configurable `--compaction-near` (default 370000), and maintains clean state separation (`pm-<session>.json`).
- 396 tests and all 12 + 6 mutants pass.

However, **process_guard fails review** because the change to classify command positions opens multiple concrete bypasses where shell-executed commands are skipped as data:
1. **Line continuation bypass (P1):** In `_parse`, escaped newlines (`\ \n` in Bash or `` ` \n `` in PowerShell) are treated as regular word characters followed by statement separators (`\n` in `SEPARATORS`), splitting a single command into two distinct segments. This allows `pkill \\\npython` or ``Stop-Process `\n-Name python`` to bypass detection completely.
2. **Here-strings and strings piped to `iex` / `Invoke-Expression` (P1):** `Invoke-Expression` and `iex` are defined in `WRAPPERS` but omitted from `SHELLS`. Strings and here-strings piped into `iex` or `Invoke-Expression` are masked as data segments and never forwarded to `_classify` by `_stream_scripts`.
3. **PowerShell glued variable assignments (P1):** `_command_head` does not strip `$var=` prefixes (only POSIX `^\w+=`), causing commands like `$x=Stop-Process -Name python` to have a command head of `"$x=stop-process"` which misses `PS_KILL`. Furthermore, `PS_GLUED_ASSIGN` blanks any string operand as a data segment, allowing `$x=iex 'Stop-Process -Name python'` to bypass.
4. **Bash `source` heredoc bypass (P2):** `source` is omitted from `SHELLS` and `WRAPPERS`, allowing `source /dev/stdin <<EOF\npkill python\nEOF` to hide guarded commands inside an uninspected heredoc.
5. **Incomplete `LOOSE_VERB` regex on parse error (P2):** `LOOSE_VERB` omits `kill` and method calls (`.Kill()`, `.Terminate()`), failing open on parser crashes if those verbs are present.

Because multiple P1 and P2 findings yield demonstrable wrong results (safety bypasses), the verdict is **FAIL**.

---

## 2. Findings Table

| ID | Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced / Reasoned | Bug Class & Sibling Forms Checked |
|---|---|---|---|---|---|---|---|
| **F-01** | **P1** | [process_guard.py:411-447](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L411-L447) | `pkill \\\npython` (Bash) or `Stop-Process `\n-Name python` (PowerShell) | **Observed:** Returns `None` (allowed).<br>**Expected:** Returns reason blocking `pkill` / `Stop-Process`. | When `c == escape` and `text[i+1] == "\n"`, consume both without appending to `cur` or splitting segments (`i += 2; continue`). | Reasoned from AST / parser inspection of `_parse`. | Shell line continuation splitting command tokens. Sibling forms: `\ \r\n`, `` ` \r\n ``. |
| **F-02** | **P1** | [process_guard.py:79-87](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L79-L87), [676-724](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L676-L724) | `@'\nStop-Process -Name python\n'@ \| iex` (PowerShell) or `"Stop-Process -Name python" \| Invoke-Expression` | **Observed:** Returns `None` (allowed).<br>**Expected:** Returns reason blocking `Stop-Process`. | Add `"iex": "ps"`, `"invoke-expression": "ps"` to `SHELLS` (or include pipeline evaluation wrappers in `_shell_kind`). | Reasoned from parser / downstream script evaluation logic. | Pipelined string execution skipped as data segment. Sibling forms: `\| iex`, `\| Invoke-Expression`, here-string pipe, quoted string pipe. |
| **F-03** | **P1** | [process_guard.py:174](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L174), [477-493](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L477-L493), [501-506](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L501-L506) | `$x=Stop-Process -Name python` (PowerShell) or `$x=iex 'Stop-Process -Name python'` | **Observed:** Returns `None` (allowed).<br>**Expected:** Returns reason blocking `Stop-Process`. | In `_command_head`, strip `^\$\{?[\w:]+\}?=` like POSIX assignments, and in `_is_data_segment`, recurse on the RHS instead of returning `True`. | Reasoned from `_command_head` regex and `PS_GLUED_ASSIGN` handling. | Glued variable assignment masking command execution. Sibling forms: `$x=...`, `$script:x=...`, `+=`. |
| **F-04** | **P2** | [process_guard.py:79-87](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L79-L87), [676-724](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L676-L724) | `source /dev/stdin <<EOF\npkill python\nEOF` (Bash) | **Observed:** Returns `None` (allowed).<br>**Expected:** Returns reason blocking `pkill`. | Add `"source": "bash"`, `".": "bash"` to `SHELLS` so stdin heredocs are recognized as executed scripts. | Reasoned from `_shell_kind` allowlist in `_stream_scripts`. | Shell script loader heredoc uninspected. Sibling forms: `source`, `. /dev/stdin`. |
| **F-05** | **P2** | [process_guard.py:131-134](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L131-L134), [777-784](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L777-L784) | Any command causing `_parse` crash containing `kill python` or `$p.Kill()` | **Observed:** Returns `None` (fail-open).<br>**Expected:** Returns `"could not parse a command that mentions a process-stopping verb"` (fail-closed). | Include `kill` and `\.kill` / `\.terminate` in `LOOSE_VERB` regex pattern. | Reasoned from `LOOSE_VERB` definition and `classify` exception handler. | Fail-closed regex omitting guarded verb variants. Sibling forms: `kill`, `$p.Kill()`, `Terminate()`. |
| **F-06** | **P3** | [TASK_WFTOOLS3.md:21-31](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/notes/TASK_WFTOOLS3.md#L21-L31) | Follow-up settings `--role`, `--compaction-near`, `PM_COMPACTION_NEAR`, `DEFAULT_LOOP_WINDOW` | **Observed:** Described in prose under follow-up section (lines 53-54) but missing from audit table.<br>**Expected:** Documented row-by-row in Configuration audit table. | Add rows for the new arguments and configuration defaults to the handoff audit table. | Verified by inspecting `notes/TASK_WFTOOLS3.md`. | Documentation omission / Non-negotiable audit gate. |

---

## 3. Detailed Review by Area

### 3.1 Item 1: `process_guard.py` Command Positions & Bypass Resistance

The stated design goal in [README.md:85](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/README.md#L85) is:
> "the guard classifies commands, not text. Skipped: bash heredoc bodies, comments (`#`, `<# #>`), PowerShell here-strings, the quoted arguments of data commands ... Still parsed: a body read by a shell (`bash <<EOF`, `cat <<EOF | sh`, `bash <<< "..."`, `echo "..." | sh`), `bash -c`, `powershell -Command`, `cmd /c`, `-EncodedCommand`, `iex`, `eval` and `Start-Process ... -ArgumentList '-Command',...`"

While the three logged false positives (heredoc test writing, sed script, and python README patching) now pass without breaking basic negative twins, several critical sibling bypass forms exist:

#### Finding F-01: Line Continuation Bypass (P1)
In `_parse` ([process_guard.py:411-421](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L411-L421)):
```python
if escape and c == escape and i + 1 < n and text[i + 1] != "\n":
    cur.append(text[i + 1])
    cur_plain = in_word = True
    i += 2
    continue
```
When `c == escape` and `text[i + 1] == "\n"`:
- The check `text[i + 1] != "\n"` fails.
- `c` falls through to `else: cur.append(c); cur_plain = in_word = True`.
- `i` increments to point to `\n`.
- On the next iteration, `c == "\n"` matches `SEPARATORS = ";|&(){}\n"`.
- `end_segment(is_pipe)` executes, terminating the current segment.
- Result: `pkill \ \n python` is split into segment 0 (`"pkill\\"`) and segment 1 (`"python"`). `_head("pkill\\")` fails to match `"pkill"` in `NAME_KILLERS`. The command executes in bash, but `process_guard` allows it. The exact same vulnerability applies to PowerShell backtick line continuations (``Stop-Process `\n-Name python``).

#### Finding F-02: Pipeline Execution via `iex` / `Invoke-Expression` Bypass (P1)
In PowerShell, piping string data into `Invoke-Expression` / `iex` executes the string:
```powershell
@'
Stop-Process -Name python
'@ | iex
```
- In `_parse`, `@'...'@` is tokenized as a word in segment 0.
- `_is_data_segment` sees `head.literal` is True and contains whitespace, categorizing segment 0 as a data segment and blanking it from `parsed.masked`.
- In `_stream_scripts`, downstream segments are checked using `_shell_kind(later.words[head])`.
- `_shell_kind` inspects `SHELLS` ([process_guard.py:79-87](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L79-L87)), which contains only `powershell`, `pwsh`, `bash`, `sh`, `zsh`, `dash`, `cmd`.
- `iex` and `Invoke-Expression` are in `WRAPPERS`, not `SHELLS`.
- Therefore, `_shell_kind("iex")` returns `None`. Downstream is `None`. `scripts` is empty.
- Segment 1 (`iex`) has no arguments, returning `None`.
- Result: The piped command bypasses all checks and returns `None`.

#### Finding F-03: PowerShell Glued Variable Assignments (P1)
In PowerShell, running `$x=Stop-Process -Name python` runs `Stop-Process` and assigns output to `$x`.
- In `_command_head` ([process_guard.py:483](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L483)):
  `if re.match(r"^\w+=", w) and not words[i].quoted:`
  `^\w+=` does not match `$x=`.
- `_command_head` does not advance past `$x=Stop-Process`.
- `_head(words[0])` is `"$x=stop-process"`, which fails to match `PS_KILL`.
- Furthermore, `PS_GLUED_ASSIGN = re.compile(r"^\$\{?[\w:]+\}?[-+*/%]?=")` matches `$x=iex '...'`, and `_is_data_segment` returns `True` unconditionally, masking the right-hand side from inspection.

#### Finding F-04: Bash `source` Heredoc Bypass (P2)
`source /dev/stdin <<EOF\npkill python\nEOF` passes because `source` is not in `SHELLS` or `WRAPPERS`, so `_stream_scripts` does not identify it as a script consumer, while the heredoc body is masked from whole-text pattern matching.

#### Finding F-05: Incomplete `LOOSE_VERB` Regex (P2)
In `classify` ([process_guard.py:777-784](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/wftools3-review-g/tools/agent-workflow/hooks/process_guard.py#L777-L784)), if `_classify` raises an unhandled exception, `LOOSE_VERB` is checked to fail closed. However, `LOOSE_VERB` omits `kill`, `.Kill()`, and `.Terminate()`.

---

### 3.2 Item 2: `cli_worker.py --autocompact-window`

Verified against all requirements:
- **Range & Validation:** `validate_autocompact_window` accepts integers in `100000..1000000`, `"off"`, `"none"`, and `""` (returning `None`). Invalid types and values outside `[100000, 1000000]` raise `SystemExit`.
- **Registry Storage:** Stored as `autocompact_window` under the worker record in `.tmp/pm-state/cli-workers.json` (as an integer or `null`).
- **Applied on every send, never changed by send:** `send` command does not update `autocompact_window`. In `run_turn`, `env=child_env(..., worker.get("autocompact_window"))` passes `CLAUDE_CODE_AUTO_COMPACT_WINDOW` on every turn.
- **Child process isolation:** `child_env` returns a dict passed to `subprocess.Popen`. Neither `os.environ` of the launcher nor user settings in `~/.claude` are touched.
- **Nudge vs Window check:** During `start`, if `window is not None and nudge != "off" and int(nudge.split(",")[-1]) >= window: raise SystemExit(...)`. Default nudge `170000` is strictly below default window `230000`.
- **Legacy workers:** Pre-existing workers without `autocompact_window` run with `window=unset`, no environment variable is set, and `--autocompact-window` is omitted from hook settings.

---

### 3.3 Item 3: `ctx_nudge.py --role pm`

Verified against all requirements:
- **PM Text:** When `role == "pm"`, output directs the model to `.tmp/pm-state/pm-continuation.md`, mentions decisions, running workers, Gemini jobs, pending questions, next steps, and clarifies that PreCompact only appends a mechanical snapshot. Retains `"Nothing was compacted."` and does not advise retiring.
- **Thresholds & Compaction Point:** Exposes `--compaction-near` (default 370000) and formats it into the message (`near // 1000}K`).
- **Loop warning defaults and overrides:** Defaults to 4 for PM (`DEFAULT_LOOP_WINDOW["pm"] = 4`), while worker defaults to 5. An explicit `--loop-window` overrides both roles; `--loop-window 0` disables warnings.
- **State separation:** State file path is `Path(a.state_dir) / f"{'pm-' if a.role == 'pm' else ''}{session}.json"`, ensuring PM and worker state files never collide.
- **Worker behaviour unchanged:** When `--role worker` (or default), existing thresholds, 5-call loop window, and handoff advice remain identical.

---

### 3.4 Item 4: Tests, Mutants, Docs & Configuration Audit

- **Test Suite:** 396 tests pass across `test_cli_worker.py` (launcher, registry, child env), `test_ctx_nudge.py` (thresholds, loop, PM role, state separation), and `test_process_guard.py` (classifier, negative twins, hypothesis property tests).
- **Mutants:** All 12 primary mutants (M1–M12) and 6 PM follow-up mutants (P1–P6) were confirmed killed.
- **Documentation:** `README.md` and `CLAUDE_CLI_SUBAGENTS.md` accurately document the 170K nudge, 230K autocompact window derivation (200K target + 30K measured offset), PM session hook settings, and guard limits.
- **Configuration Audit:** As reported in F-06, the table in `notes/TASK_WFTOOLS3.md` lines 21–31 omitted follow-up settings (`--role`, `--compaction-near`, `PM_COMPACTION_NEAR`, `DEFAULT_LOOP_WINDOW`), though they are described in the follow-up text.

---

## 4. Coverage Summary

| Area | Requirement | Checked Items | Result |
|---|---|---|---|
| **Process Guard** | Heredoc fed to shells | `bash <<EOF`, `cat <<EOF \| sh`, `powershell <<EOF` | Pass |
| **Process Guard** | Heredoc fed to `source` | `source /dev/stdin <<EOF` | **FAIL (F-04)** |
| **Process Guard** | Strings piped to `iex` | `@'...'@ \| iex`, `"..." \| Invoke-Expression` | **FAIL (F-02)** |
| **Process Guard** | Line continuations | `pkill \\\npython`, ``Stop-Process `\n-Name python`` | **FAIL (F-01)** |
| **Process Guard** | Glued assignments | `$x=Stop-Process`, `$x=iex '...'` | **FAIL (F-03)** |
| **Process Guard** | Quoted cmd /c args | `cmd /c "taskkill /IM python.exe"`, `cmd /c"..."` | Pass |
| **Process Guard** | Start-Process args | `Start-Process powershell -ArgumentList '-Command', '...'` | Pass |
| **Process Guard** | Nested quoting | `bash -c "bash -c 'pkill x'"`, `eval "eval 'pkill x'"` | Pass |
| **Process Guard** | Unterminated heredocs | Unterminated heredoc treated as code, not hidden | Pass |
| **Process Guard** | Fail-closed on error | `classify` error handling with `LOOSE_VERB` | **FAIL (F-05)** |
| **CLI Worker** | `--autocompact-window` validation | Range 100000–1000000, `off`, `none`, invalid rejection | Pass |
| **CLI Worker** | Registry storage | Stored on `start`, preserved on `send` | Pass |
| **CLI Worker** | Child environment | Passed as `CLAUDE_CODE_AUTO_COMPACT_WINDOW`, launcher env untouched | Pass |
| **CLI Worker** | User settings isolation | No writes to `~/.claude` or local settings | Pass |
| **CLI Worker** | Nudge < Window invariant | `start` refuses nudge >= window | Pass |
| **CLI Worker** | Legacy workers | Workers without window remain unset | Pass |
| **Context Nudge** | `--role pm` text | Points to `pm-continuation.md`, mentions snapshots, no retire | Pass |
| **Context Nudge** | PM thresholds & compaction | 300K/350K thresholds, `--compaction-near` configurable | Pass |
| **Context Nudge** | PM loop warning window | Default 4, `--loop-window` override/disable, polling advice | Pass |
| **Context Nudge** | State separation | `pm-<session>.json` vs `<session>.json` | Pass |
| **Context Nudge** | Worker behavior unchanged | Worker defaults (5, task file text) preserved | Pass |
| **Audit & Gates** | Configuration Audit | Inventory of settings, literal classes, profiles | **FAIL (F-06)** |

---

## 5. What Could Not Be Checked / Limitations

1. **Live runtime execution with Claude CLI:** A live multi-turn run with Claude CLI 2.1.296 to observe whether compaction reliably triggers near 200K with `CLAUDE_CODE_AUTO_COMPACT_WINDOW=230000` was not executed (marked `not_run` in task handoff, requires live token expenditure).
2. **Linux runtime paths:** `os.killpg` and Linux interpreter resolution in `cli_worker.py` were inspected by code analysis only, as this environment runs on Windows.
3. **No shell commands executed:** In strict compliance with review instructions, no external tools or commands were executed; all parser findings and control flows were verified through rigorous static code analysis.

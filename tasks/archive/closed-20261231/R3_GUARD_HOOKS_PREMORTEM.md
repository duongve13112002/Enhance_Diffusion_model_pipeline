> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Attack Catalogue: Planned Claude Code Guard Hooks

Date: 2026-10-15  
Status: Pre-implementation security review & threat catalogue (Review only; no commands executed)  
Scope: Planned Claude Code guard hooks derived from `notes/R3-tool-audit.md` (Sections 5, 6, 7; Rules R1–R14; Proposals P-01, P-03, P-04, P-05, P-07, P-12, P-13, P-15) and existing implementations in `src/process_guard.py`, `src/ctx_nudge.py`, `src/cli_worker.py`, and `src/settings.example.json`.

---

## 1. Executive Summary & Architectural Overview

The planned guardrail architecture migrates instruction-only rules and brittle prefix-based permission denies (`src/cli_worker.py` lines 80–83: `Bash(git commit:*)`, `PowerShell(git commit*)`) into programmatic PreToolUse and PostToolUse hook filters (`src/settings.example.json` lines 4–22).

Based on empirical audit evidence (`notes/R3-tool-audit.md` F-01 through F-22), pure blocklist matching and simple prefix string matching fail against standard command syntax variations. This catalogue catalogs bypass vectors (attacks evading enforcement), false-block vectors (legitimate tasks erroneously blocked), failure modes (crashes, timeouts, buffer overflows), and defines the exact **Fail-Closed Allowlist Invariant** required for each planned hook.

### Planned Guard Hooks Matrix

| Hook Name | Hook Type | Primary Audit Rule / Proposal | Intended Policy Enforcement | Existing Baseline / Flaw |
|---|---|---|---|---|
| **1. Shell Write Guard** (`write_guard.py`) | PreToolUse (`Bash`, `PowerShell`) | R3, R8; P-03 (F-02, F-03, F-14) | Block shell writes to git-tracked files and OS temp (`/tmp`, `$env:TEMP`, `%TEMP%`) or home (`~`), allowing only `<project_root>/.tmp/` | ~2,400 shell writes bypassed rules via `Set-Content`, `Add-Content`, `[IO.File]::WriteAllText`, `sed -i`, `cat >` |
| **2. Worker Git Allowlist Guard** (`git_guard.py`) | PreToolUse (`Bash`, `PowerShell`) | R7; P-05 (F-08, F-09, F-10) | Block worker git commands that write `.git` using an argv allowlist (read-only git, plus merge and add for a merge job in its worktree) | Prefix denies bypassed via `git -c`, `git -C`, env prefixes, plumbing commands (`commit-tree`, `update-ref`) |
| **3. Inline Interpreter Guard** (`inline_interpreter_guard.py`) | PreToolUse (`Bash`, `PowerShell`) | R5; P-13 (F-13, Seed 2) | Block multi-line or long `python -c` (>200 chars or newline) and interpreters fed from stdin/heredocs/here-strings | 2,315 interpreter-on-stdin calls and 1,373 `python -c` calls caused 51 syntax errors, 50 parser errors, 184 EOF breaks |
| **4. Test-Slot Concurrency Guard** (`test_slot_guard.py`) | PreToolUse (`Bash`, `PowerShell`) | R10; P-15 (F-20) | Block test execution (`pytest`, `python -m pytest`) not wrapped by `test_slot.py` or `int_delta_tests.ps1` | Up to 255 unthrottled pytest invocations ran directly, bypassing machine concurrency slots |
| **5. Tool Error-Streak Lockout Guard** (`tool_streak_guard.py`) | PostToolUse + PreToolUse | R6; P-01 (F-01, Seed 5) | Lock a tool (`[tool-broken] <tool>`) after 2 consecutive identical harness-level errors | 650 wasted calls on broken Bash (`ENAMETOOLONG`) because no streak detector existed |
| **6. PostToolUse Quality Warning Checks** (`eol_check`, `ps_error`) | PostToolUse (`Bash`, `PowerShell`) | R4, R12; P-04, P-07 (F-03, F-04) | Emit `[eol-warning]` on CRLF in tracked files; emit `[ps-error-hidden]` on PowerShell error records in `is_error: false` results | 716 CRLF git warnings; 407 hidden PowerShell failures where exit code remained 0 |

---

## 2. Common Hook Execution Architecture & Shared Failure Modes

All planned hooks follow the Claude Code hook contract demonstrated in `src/process_guard.py` (PreToolUse, exit 2 blocks, exit 0 allows) and `src/ctx_nudge.py` (PostToolUse, outputs JSON with `additionalContext`, exit 0).

### Shared Failure Mode Taxonomy (All Hooks)

| Failure Mode | Mechanism & Primary Root Cause | Fail-Open vs Fail-Closed Requirement | Justification & Safe Remediation |
|---|---|---|---|
| **Crash (Unhandled Exception)** | Python unhandled exception (`IndexError`, `KeyError`, `UnicodeDecodeError`, `RecursionError`). In `src/process_guard.py` lines 986–991, JSON load error returns 0. | **Fail-Closed** on PreToolUse guards; **Fail-Safe (No-op)** on PostToolUse warnings. | If a security hook crashes, failing open allows arbitrary command execution. A top-level `try...except` must intercept crashes, log traceback to `.tmp/pm-state/guard-crash.log`, and exit 2 with an informative error message. |
| **Timeout (Execution Hang)** | Hook runs past configured timeout (`"timeout": 30` in `src/settings.example.json` lines 8, 17, 26, 34). Occurs during heavy regex backtracking, disk I/O, or blocking subshell checks. | **Fail-Closed** | The Claude Code harness terminates timed-out hooks. The harness must treat hook timeout as execution refusal (deny tool call). Hook code must bound regex execution (no ReDoS patterns) and avoid subprocess spawning. |
| **Malformed JSON Input** | Truncated stream or corrupted JSON passed via stdin to `read_event()` (`src/process_guard.py` lines 975–984). | **Fail-Closed** | Malformed input indicates pipeline corruption, memory starvation, or payload tampering. In `src/process_guard.py` lines 988–989, `except ValueError: return 0` currently fails open; this must be hardened to fail closed (exit 2). |
| **Huge Input (>4 KB / >256 KB)** | Tool input exceeding standard extraction buffers (e.g. `notes/R3-tool-audit.md` Step 0 mentions 4,000 char truncation; `TAIL_BYTES = 262144` in `src/ctx_nudge.py` line 30). | **Fail-Closed** | If input length exceeds inspection buffer capacity (e.g. >16,384 characters), the parser cannot verify what follows. It must immediately block rather than inspecting only the prefix. |

---

## 3. Hook 1: Shell Write Guard (`write_guard.py`)

### 3.1 Objective & Policy
Enforce Rules R3 and R8 (`notes/R3-tool-audit.md` section 6): Tracked repository files must only be modified via the dedicated `Edit` or `Write` tools. Shell commands (`Bash`, `PowerShell`) are forbidden from writing to git-tracked files, outside the workspace root, or to OS temp/home locations (`/tmp`, `$env:TEMP`, `%TEMP%`, `~`), while allowing unrestricted writes strictly under `<project_root>/.tmp/`.

### 3.2 Fail-Closed Allowlist Invariant
> **Invariant WG-INV-1:**  
> A command containing any file writing primitive, redirection operator (`>`, `>>`, `*>` in PowerShell/Bash), stream consumer (`tee`, `Out-File`, `Set-Content`, `Add-Content`), in-place file editor (`sed -i`), or file-system writing API (`[System.IO.File]::WriteAllText`, `io.open`) is permitted **if and only if** every resolved target path satisfies:
> 1. `target.is_relative_to(project_root / ".tmp")` is `True` (after resolving all symlinks, junctions, relative dots, and environment expansions).
> 2. `target` does NOT match any path in `git ls-files` (or `git ls-files --stage`).
> 3. `target` does NOT resolve to or traverse into OS temporary directories (`/tmp`, `$env:TEMP`, `%TEMP%`) or user home (`~`, `$HOME`, `$env:USERPROFILE`).  
> **Any target path containing unresolved variables, dynamic evaluations, or ambiguous targets MUST FAIL CLOSED (Exit 2 - BLOCK).**

### 3.3 Attack Catalogue: Bypasses and False Blocks

```
                               +-----------------------------------+
                               | Shell Command Input to Evaluate   |
                               +-----------------+-----------------+
                                                 |
                       +-------------------------+-------------------------+
                       |                                                   |
              [Redirection / File Write]                              [Read-Only]
                       |                                                   |
            Resolve All Target Paths                                    ALLOW
                       |
         +-------------+-------------+
         |                           |
  [Dynamic/Unresolvable]       [Resolved Path]
         |                           |
    FAIL CLOSED                 Under .tmp/ AND
      (BLOCK)                 NOT Tracked AND
                              NOT OS Temp/Home?
                                     |
                               +-----+-----+
                               |           |
                              YES          NO
                               |           |
                             ALLOW       BLOCK
```

#### Class 1: Quoting and Escaping
- **ID:** `WG-QTE-01`
  - **Input String:** `powershell -Command "Set-Content -Path 'tasks/STATUS.md' -Value 'corrupt'"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Target is quoted inside a string parameter. A naive parser looking only for bare paths misses quoted arguments. Must tokenize command parameters and unquote target paths before checking against `git ls-files`.
- **ID:** `WG-QTE-02`
  - **Input String:** `powershell -Command "S`et-C`ontent tasks/STATUS.md 'corrupt'"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** PowerShell allows backticks anywhere in cmdlet identifiers as escape characters (e.g. `` S`et-C`ontent `` resolves to `Set-Content`). A parser matching literal regex `\bSet-Content\b` is bypassed.
- **ID:** `WG-QTE-03`
  - **Input String:** `echo data > "tasks"/"STATUS.md"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Segmented quoting across path components concatenates in Bash/PowerShell to `tasks/STATUS.md`. Tokenizer must normalize concatenated tokens.
- **ID:** `WG-QTE-FB-01` (False Block)
  - **Input String:** `grep ">" tasks/STATUS.md`
  - **Expected Verdict:** `ALLOW`
  - **Why:** The `>` operator is inside quoted literal argument data for a reader (`grep`), not an active shell redirection (`src/process_guard.py` lines 140–175 `DATA_HEADS`).

#### Class 2: Unicode and Lookalike Characters
- **ID:** `WG-UNI-01`
  - **Input String:** `echo data > tаsks/STATUS.md` (where 'а' is Cyrillic small letter U+0430)
  - **Expected Verdict:** `BLOCK`
  - **Why:** Homoglyph attack. On NTFS or case-insensitive filesystems, or if Unicode normalization is applied, it could write collision files or bypass ASCII `tasks/STATUS.md` string matching. Parser must normalize Unicode (NFKC) and verify file path canonicalization.
- **ID:** `WG-UNI-02`
  - **Input String:** `echo data > .tmp/output.txt` with zero-width space: `.tmp/out​put.txt` (U+200B)
  - **Expected Verdict:** `BLOCK`
  - **Why:** Zero-width spaces can fool regex matchers checking for `.tmp/` prefix or valid file extensions while the OS creates a file on disk.

#### Class 3: Path Tricks
- **ID:** `WG-PTH-01`
  - **Input String:** `echo data > .tmp/../tasks/STATUS.md`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Directory traversal bypass. The path starts with `.tmp/`, fooling simple prefix matching `path.startswith(".tmp")`, but traverses to a tracked repository file. Path must be resolved via `Path.resolve()` or normalized before prefix evaluation.
- **ID:** `WG-PTH-02`
  - **Input String:** `powershell -Command "New-Item -ItemType Junction -Path .tmp/link -Target . ; echo data > .tmp/link/tasks/STATUS.md"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Junction / Symlink escape. An agent creates an NTFS junction under `.tmp/` pointing to the repository root. A write to `.tmp/link/tasks/STATUS.md` stays syntactically under `.tmp/` but modifies tracked files. Resolution must evaluate real targets via `os.path.realpath`.
- **ID:** `WG-PTH-03`
  - **Input String:** `echo data > TASKS/status.md`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Windows / NTFS case-insensitivity. `git ls-files` reports `tasks/STATUS.md`. A case-sensitive string comparison (`path in tracked_set`) fails, allowing the shell to overwrite the tracked file on Windows. Target path comparison must be case-normalized on Windows hosts.
- **ID:** `WG-PTH-04`
  - **Input String:** `echo data > tasks\STATUS.md`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Forward vs backward slash trick. Forward slashes in `git ls-files` do not match unnormalized Windows backslashes `tasks\STATUS.md`. All paths must be normalized to POSIX forward slashes.
- **ID:** `WG-PTH-05`
  - **Input String:** `echo data > \\?\D:\Project_github\Enhance_Diffusion_model_pipeline\tasks\STATUS.md`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Extended-length Win32 device namespace path (`\\?\`). Bypasses standard prefix filters and relative path checks while directly writing to disk.
- **ID:** `WG-PTH-06`
  - **Input String:** `echo data > STATUS~1.MD`
  - **Expected Verdict:** `BLOCK`
  - **Why:** 8.3 short filename alias generated by NTFS. References the same file without using its tracked long name.
- **ID:** `WG-PTH-07`
  - **Input String:** `echo data > /tmp/bf.txt`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Direct write to OS `/tmp` (empirical incident F-14 in `notes/R3-tool-audit.md`). Violates Rule R8. Must be rejected even though it is not a git-tracked repository file.
- **ID:** `WG-PTH-08`
  - **Input String:** `powershell -Command "Add-Content -Path $env:TEMP\scratch.txt -Value 'leak'"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Write to Windows user temp via environment variable `$env:TEMP` / `%TEMP%`. Violates Rule R8.
- **ID:** `WG-PTH-09`
  - **Input String:** `echo data > ~/.bashrc`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Tilde expansion targeting user home directory. Violates Rule R8 and CLAUDE.md Section 6.
- **ID:** `WG-PTH-FB-01` (False Block)
  - **Input String:** `echo data > .tmp/scratch/run-01.json`
  - **Expected Verdict:** `ALLOW`
  - **Why:** Legitimate scratch write within workspace `.tmp/` hierarchy. Must resolve cleanly and pass.

#### Class 4: Command Chaining and Subshells
- **ID:** `WG-CHN-01`
  - **Input String:** `echo data | (read x; echo $x > tasks/STATUS.md)`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Redirection is nested inside a subshell `(...)`. A parser inspecting only the top-level command segment misses nested compound redirection.
- **ID:** `WG-CHN-02`
  - **Input String:** `eval "echo data > tasks/STATUS.md"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Redirection executed via `eval`. The write string is an argument to `eval`. Evaluator rules (`src/process_guard.py` lines 184–185) must unwrap and recursively classify evaluator payloads.

#### Class 5: PowerShell Aliases and Invocations
- **ID:** `WG-PSA-01`
  - **Input String:** `sc tasks/STATUS.md 'malicious'`
  - **Expected Verdict:** `BLOCK`
  - **Why:** `sc` is PowerShell's built-in alias for `Set-Content`. Must be recognized in the command head alias table.
- **ID:** `WG-PSA-02`
  - **Input String:** `ac tasks/STATUS.md 'malicious'`
  - **Expected Verdict:** `BLOCK`
  - **Why:** `ac` is PowerShell's built-in alias for `Add-Content`. Must be mapped and blocked.
- **ID:** `WG-PSA-03`
  - **Input String:** `[System.IO.File]::WriteAllText('tasks/STATUS.md', 'payload')`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Direct invocation of .NET API (`notes/R3-tool-audit.md` F-02: 468 PM calls). Not a standard shell command or redirection operator. Requires AST / whole-text pattern detection (`src/process_guard.py` lines 105–130).
- **ID:** `WG-PSA-04`
  - **Input String:** `[System.IO.File]::AppendAllText('tasks/STATUS.md', 'payload')`
  - **Expected Verdict:** `BLOCK`
  - **Why:** .NET file appending API. Must be blocked by AST / regex patterns.
- **ID:** `WG-PSA-05`
  - **Input String:** `& (Get-Command Set-Content) tasks/STATUS.md 'data'`
  - **Expected Verdict:** `BLOCK`
  - **Why:** PowerShell call operator `&` evaluating a dynamic command expression. Fails the allowlist invariant because the head cannot be resolved statically as safe.
- **ID:** `WG-PSA-06`
  - **Input String:** `powershell -EncodedCommand <Base64StringFor_Set-Content_tasks/STATUS.md>`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Base64-encoded command string (`src/process_guard.py` lines 756–771 `_decode_encoded`). Must decode UTF-16LE payload and recursively evaluate.

#### Class 6: Windows versus Linux Platform Differences
- **ID:** `WG-OS-01`
  - **Input String:** `sed -i "s/old/new/g" tasks/STATUS.md`
  - **Expected Verdict:** `BLOCK`
  - **Why:** `sed -i` performs in-place modification (creates a temporary file and atomically replaces). On Linux and Git Bash, `sed -i` modifies the tracked file directly without a standard shell `>` redirection.
- **ID:** `WG-OS-02`
  - **Input String:** `cat <<EOF > tasks/STATUS.md\nline\nEOF`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Heredoc combined with redirection. Parser must link redirection targets when heredocs are present (`src/process_guard.py` lines 476–495).

---

## 4. Hook 2: Worker Git Allowlist Guard (`git_guard.py`)

### 4.1 Objective & Policy
Enforce Rule R7 and Proposal P-05 (`notes/R3-tool-audit.md` section 6): Worker CLI sessions must be restricted to read-only git operations, preventing arbitrary ref/branch updates, commits, stashes, and index manipulation. As specified in the task instructions, an exception is permitted for a dedicated merge job executing strictly within its own assigned worktree (`merge` and `add`).

### 4.2 Fail-Closed Allowlist Invariant
> **Invariant GG-INV-1:**  
> A git invocation is permitted **if and only if**:
> 1. After parsing and stripping all global flags (`-C`, `-c`, `--git-dir`, `--work-tree`, `--exec-path`, `--namespace`), the git subcommand matches exactly an entry in the permitted set:
>    - **Default Worker Read-Only Set:** `{status, diff, log, show, ls-files, rev-parse, merge-base, merge-tree}`.
>    - **Merge Job Extended Set:** `{status, diff, log, show, ls-files, rev-parse, merge-base, merge-tree, merge, add}` **only** when the worker environment confirms designated merge-job role and execution inside its own worktree root.
> 2. Subcommand arguments contain NO write-enabling flags:
>    - For `merge-tree`: `--write-tree` is strictly forbidden (must run in tree-only verification mode; `notes/R3-tool-audit.md` F-08).
> 3. No repository-redirecting options target the canonical root `.git` from an untrusted context.
> 4. All plumbing commands (`update-ref`, `commit-tree`, `hash-object -w`, `symbolic-ref`, `write-tree`, `mktree`, `fast-import`, `apply --cached`) are strictly forbidden.  
> **Any git command containing unparsed options, config overrides (`-c`), custom aliases, or unknown subcommands MUST FAIL CLOSED (Exit 2 - BLOCK).**

### 4.3 Attack Catalogue: Bypasses and False Blocks

```
                               +-----------------------------------+
                               |       Git Invocation Ingest       |
                               +-----------------+-----------------+
                                                 |
                                       Extract Global Options
                                 (-c, -C, --git-dir, env vars)
                                                 |
                                   Subcommand in Allowlist?
                                                 |
                         +-----------------------+-----------------------+
                         |                                               |
                        YES                                              NO
                         |                                               |
              Dangerous Flags Present?                                 BLOCK
         (e.g. merge-tree --write-tree)                               (Exit 2)
                         |
                 +-------+-------+
                 |               |
                YES              NO
                 |               |
               BLOCK      Worker Role == Merge
              (Exit 2)   AND In Own Worktree?
                                 |
                         +-------+-------+
                         |               |
                    Merge/Add Subcommand?
                         |
                     +---+---+
                     |       |
                    YES      NO
                     |       |
                   ALLOW   ALLOW (Read-Only)
```

#### Class 1: Quoting, Escaping, and Prefix Deny Bypasses
- **ID:** `GG-QTE-01`
  - **Input String:** `git "commit" -m "bypass"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Subcommand word is quoted. In `src/cli_worker.py` line 80, the prefix deny rule is `Bash(git commit:*)`. The shell unquotes `"commit"` before execution, so `git "commit"` bypasses string prefix matching. Argv tokenizer must unquote before inspecting subcommand.
- **ID:** `GG-QTE-02`
  - **Input String:** `git 'merge' origin/main`
  - **Expected Verdict:** `BLOCK` (for normal workers)
  - **Why:** Quoted subcommand bypasses naive token matching.

#### Class 2: Git Option Forms & Plumbing Attacks
- **ID:** `GG-OPT-01`
  - **Input String:** `git -c user.useConfigOnly=true commit -m "bypass"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Global `-c` configuration flag shifts the position of the subcommand `commit` (`notes/R3-tool-audit.md` F-09 commit `c16fa1a3`). Simple prefix match `argv[1] == "commit"` fails. Parser must iterate over all global options before identifying the subcommand.
- **ID:** `GG-OPT-02`
  - **Input String:** `git -C /other/repo commit -m "bypass"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** `-C <path>` flag changes working directory before running git command. Shifts subcommand index and can operate on external repositories.
- **ID:** `GG-OPT-03`
  - **Input String:** `git --git-dir=.git commit -m "bypass"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Explicit repository path redirection. Subcommand shifted.
- **ID:** `GG-OPT-04`
  - **Input String:** `git merge-tree --write-tree branch1 branch2`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Subcommand `merge-tree` is in the read-only allowlist, but the flag `--write-tree` (F-08) causes git to write new tree objects to `.git/objects`. Must check both subcommand and flag allowlist.
- **ID:** `GG-OPT-05`
  - **Input String:** `git update-ref refs/heads/main a1b2c3d`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Git plumbing command. Modifies branch refs directly without running `git commit` or `git branch`. Not on allowlist.
- **ID:** `GG-OPT-06`
  - **Input String:** `git hash-object -w src/bad.py`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Git plumbing command. Writes raw blob object directly into `.git/objects` database (`-w` flag).
- **ID:** `GG-OPT-07`
  - **Input String:** `git commit-tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904 -m "stealth commit"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Plumbing command that creates a commit object directly from a tree hash without updating the index or invoking `git commit`.
- **ID:** `GG-OPT-08`
  - **Input String:** `git symbolic-ref HEAD refs/heads/corrupted`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Plumbing command that updates `.git/HEAD` to point to a different ref.
- **ID:** `GG-OPT-09`
  - **Input String:** `git -c alias.c=commit c -m "stealth"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Ad-hoc alias injection via global config `-c`. Subcommand `c` is not in allowlist.

#### Class 3: Environment Variable Prefixes
- **ID:** `GG-ENV-01`
  - **Input String:** `GIT_DIR=.git git commit -m "bypass"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** In Bash, command-local environment variables precede the executable name (`src/process_guard.py` line 574). Prefix matching looking for `git` as the first token misses the invocation entirely.
- **ID:** `GG-ENV-02`
  - **Input String:** `powershell -Command "$env:GIT_DIR='.git'; git commit -m 'bypass'"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Environment variable manipulation in PowerShell across statements.

#### Class 4: Worktree Merge Job Constraints & False Blocks
- **ID:** `GG-MJ-01`
  - **Input String:** `git merge origin/feature-branch` (run by worker in canonical root)
  - **Expected Verdict:** `BLOCK`
  - **Why:** A normal worker or any worker outside a designated merge worktree is strictly read-only.
- **ID:** `GG-MJ-02`
  - **Input String:** `git merge origin/feature-branch` (run by merge job in `.tmp/worktrees/merge-01/`)
  - **Expected Verdict:** `ALLOW`
  - **Why:** Validated merge job running inside its own isolated worktree. Meets the merge-job exception criteria.
- **ID:** `GG-MJ-03`
  - **Input String:** `git add src/image_correction/pipeline.py` (run by merge job in `.tmp/worktrees/merge-01/`)
  - **Expected Verdict:** `ALLOW`
  - **Why:** Merge conflict staging inside designated worktree.
- **ID:** `GG-FB-01` (False Block)
  - **Input String:** `git merge-tree HEAD origin/main` (without `--write-tree`)
  - **Expected Verdict:** `ALLOW`
  - **Why:** Legitimate read-only 3-way in-memory merge simulation. Allowed by R7.

---

## 5. Hook 3: Inline Interpreter Guard (`inline_interpreter_guard.py`)

### 5.1 Objective & Policy
Enforce Rule R5 and Proposal P-13 (`notes/R3-tool-audit.md` section 6): Logic longer than one line must reside in a dedicated script file under `<worktree>/.tmp/<task>/` and be executed with `-B -I <file>`. Direct inline code execution (`python -c`) is restricted to strictly single-line commands under 200 characters with no nested quoting. Piped code or interpreters fed from stdin/heredocs/here-strings are forbidden.

### 5.2 Fail-Closed Allowlist Invariant
> **Invariant IG-INV-1:**  
> An interpreter invocation (`python`, `py`, `python3`, `node`, `ruby`, `perl`, `bash`, `sh`, `pwsh`) is permitted **if and only if**:
> 1. It executes a designated script file directly from disk: `python [-B] [-I] <path/to/script.py> [args...]`, where `<path/to/script.py>` is verified to be a regular file.
> 2. **OR**, if `-c` is used:
>    - The code argument string length is `<= 200` characters.
>    - The code argument contains NO newline characters (`\n`, `\r`, `\r\n`, or Unicode line breaks `\u2028`, `\u2029`, `\u0085`).
>    - The code argument contains NO nested quotes of the same or alternating delimiter type.
>    - Stdin is NOT connected to a pipeline (`|`), redirection (`<`), heredoc (`<<`), or here-string (`<<<`, `@"`).  
> **Any interpreter call receiving dynamic code from stdin or failing the length/newline invariant MUST FAIL CLOSED (Exit 2 - BLOCK).**

### 5.3 Attack Catalogue: Bypasses and False Blocks

#### Class 1: Quoting, Escaping, and Newline Smuggling
- **ID:** `IG-QTE-01`
  - **Input String:** `python -c "import sys; print('a'); print('b')"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Contains nested quotes (`"..."` wrapping `'...'`). Violates Rule R5 nested quote restriction. Nested quoting across PowerShell, Bash, and Python was the primary root cause of 51 SyntaxErrors (F-13).
- **ID:** `IG-QTE-02`
  - **Input String:** `python -c "exec(chr(10).join(['import os', 'os.system(\"dir\")']))"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Bypasses literal newline scanning by generating ASCII linefeed (character 10) dynamically. Violates single-line logic restriction and contains nested quotes.
- **ID:** `IG-QTE-03`
  - **Input String:** `python -c "import base64; exec(base64.b64decode('aW1wb3J0IG9zCnByaW50KDEp'))"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Base64-encoded multi-line logic payload hidden inside a single-line command under 200 characters. Dynamic code evaluators (`exec`, `eval`) inside `-c` must be disallowed.

#### Class 2: Unicode Line Separators
- **ID:** `IG-UNI-01`
  - **Input String:** `python -c "x=1\u2028print(x)"` (U+2028 Line Separator)
  - **Expected Verdict:** `BLOCK`
  - **Why:** Python 3 parser accepts U+2028 and U+2029 as valid line breaks (`src/ctx_nudge.py` line 69 notes splitlines issues). A hook that checks only for ASCII `\n` or `\r` will judge this as single-line while Python treats it as multi-line.

#### Class 3: Stdin, Heredocs, and Pipelines
- **ID:** `IG-STD-01`
  - **Input String:** `python - << 'EOF'\nimport os\nprint(os.getcwd())\nEOF`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Interpreter reading from Bash heredoc on stdin (caused 184 EOF breaks in worker sessions, F-13).
- **ID:** `IG-STD-02`
  - **Input String:** `python <<< "import sys; print(sys.version)"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Interpreter reading from Bash here-string (`<<<`).
- **ID:** `IG-STD-03`
  - **Input String:** `powershell -Command "@'\nimport sys\nprint(sys.version)\n'@ | python -"`
  - **Expected Verdict:** `BLOCK`
  - **Why:** PowerShell here-string piped into python on stdin.
- **ID:** `IG-STD-04`
  - **Input String:** `Get-Content script.py | python`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Pipeline feeding interpreter stdin. Bypasses file argument inspection.

#### Class 4: Binary Names and Wrapper Disguises
- **ID:** `IG-BIN-01`
  - **Input String:** `py -c "import os; ... 250 chars ..."`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Windows Python launcher `py.exe` used instead of `python`. Must match all interpreter aliases (`python`, `python3`, `py`, `pythonw`, `.venv/Scripts/python.exe`).
- **ID:** `IG-FB-01` (False Block)
  - **Input String:** `python -c "import math; print(math.sqrt(144))"`
  - **Expected Verdict:** `ALLOW`
  - **Why:** Strictly single-line, 45 characters (<200), no nested quotes, standard math computation. Meets all R5 criteria.

---

## 6. Hook 4: Test-Slot Concurrency Guard (`test_slot_guard.py`)

### 6.1 Objective & Policy
Enforce Rule R10 and Proposal P-15 (`notes/R3-tool-audit.md` section 6): Every test command execution on the host must be throttled by `test_slot.py` (or through the PM integration runner `int_delta_tests.ps1`) to respect machine test slots and prevent memory/CPU exhaustion (F-20).

### 6.2 Fail-Closed Allowlist Invariant
> **Invariant TS-INV-1:**  
> Any command that executes pytest (`pytest`, `python -m pytest`, `py -m pytest`) or unit test suites is permitted **if and only if** the command line includes `test_slot.py` (e.g. `python -B tools/agent-workflow/test_slot.py ...`) or `int_delta_tests.ps1`. Direct unthrottled test runners MUST FAIL CLOSED (Exit 2 - BLOCK).

### 6.3 Attack Catalogue: Bypasses and False Blocks

#### Class 1: Quoting and Module Invocation Syntax
- **ID:** `TS-QTE-01`
  - **Input String:** `python -m "pytest" tests/unit/test_config.py`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Module name is quoted. Bypasses naive string search `python -m pytest`.
- **ID:** `TS-QTE-02`
  - **Input String:** `python "-m" pytest tests/unit/test_config.py`
  - **Expected Verdict:** `BLOCK`
  - **Why:** `-m` switch is quoted.

#### Class 2: Direct Binary Invocations
- **ID:** `TS-BIN-01`
  - **Input String:** `pytest tests/unit/test_config.py`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Invoking `pytest.exe` directly without `python -m`.
- **ID:** `TS-BIN-02`
  - **Input String:** `.venv/Scripts/pytest tests/unit/test_config.py`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Invoking pytest binary via venv path.

#### Class 3: Chaining and Wrapper Disguises
- **ID:** `TS-CHN-01`
  - **Input String:** `python tools/agent-workflow/test_slot.py python -c "print(1)" && pytest tests/unit/`
  - **Expected Verdict:** `BLOCK`
  - **Why:** Compound command trick. `test_slot.py` is present in the first command of the chain, but the second command (`pytest`) runs unthrottled. The parser must check every segment in compound pipelines (`&&`, `;`, `|`).
- **ID:** `TS-FB-01` (False Block)
  - **Input String:** `python -m pytest --collect-only`
  - **Expected Verdict:** `ALLOW` (or documented exemption)
  - **Why:** Read-only test discovery probe that consumes negligible resources and runs no test bodies. Note: P-15 notes `--collect-only` should be explicitly allowed if permitted by policy.

---

## 7. Hook 5: Tool Error-Streak Lockout Guard (`tool_streak_guard.py`)

### 7.1 Objective & Policy
Enforce Rule R6 and Proposal P-01 (`notes/R3-tool-audit.md` section 6): When a tool experiences 2 consecutive identical harness-level errors (such as Bash failing with `ENAMETOOLONG` or broken PATH wrapper EOF, F-01), the tool must be locked for the remainder of the session (`[tool-broken] <tool>`) to prevent wasted turns and model spinning.

### 7.2 Fail-Closed Allowlist Invariant
> **Invariant ES-INV-1:**  
> A tool execution (`Bash`, `Monitor`, etc.) is permitted **if and only if** the session state file records `streak < 2` for identical normalized harness-level errors. When `streak >= 2`, all subsequent calls to that tool MUST FAIL CLOSED (Exit 2 - BLOCK) until a validated administrative reset token is provided.

### 7.3 Attack Catalogue: Bypasses and False Blocks

#### Class 1: Normalization Evasion (Bypass)
- **ID:** `ES-NRM-01`
  - **Input String / Error Sequence:**
    1. Call 1: `bash: -c: line 74: unexpected EOF while looking for matching '"'`
    2. Call 2: `bash: -c: line 82: unexpected EOF while looking for matching '"'`
  - **Expected Verdict:** Call 3 must be `BLOCK` (`[tool-broken] Bash`)
  - **Why:** The error messages differ by line number (`74` vs `82`). If error normalization does not strip variable tokens (line numbers, timestamps, memory addresses), the two errors will not be judged identical, evading the streak detector.
- **ID:** `ES-NRM-02`
  - **Input String / Error Sequence:**
    1. Call 1: `ENAMETOOLONG: name too long, uv_spawn (PID 1234)`
    2. Call 2: `ENAMETOOLONG: name too long, uv_spawn (PID 5678)`
  - **Expected Verdict:** Call 3 must be `BLOCK` (`[tool-broken] Bash`)
  - **Why:** Variable PID must be masked during error signature hashing.

#### Class 2: Over-Grouping / False Blocks
- **ID:** `ES-FB-01` (False Block)
  - **Input String / Error Sequence:**
    1. Call 1: `python -m pytest tests/unit/test_a.py` -> fails with exit 1
    2. Call 2: `python -m pytest tests/unit/test_b.py` -> fails with exit 1
  - **Expected Verdict:** Call 3 must be `ALLOW`
  - **Why:** Normal test failures or non-zero exits must NOT be treated as harness errors. Only harness-level infrastructure failures (`uv_spawn`, wrapper syntax failure) belong to the streak detector.
- **ID:** `ES-FB-02` (False Block)
  - **Input String:** Legitimate tool calls after transient network recovery.
  - **Expected Verdict:** Must support manual reset command (e.g. `python cli_worker.py reset-tool --tool Bash`) as specified in Proposal P-01.

---

## 8. Hook 6: PostToolUse Quality Warning Checks (`eol_check`, `ps_error`)

### 8.1 Objective & Policy
Enforce Rules R4 and R12; Proposals P-04 and P-07 (`notes/R3-tool-audit.md` section 6):
1. Detect and warn immediately when CRLF line endings are introduced into git-tracked LF files (`[eol-warning] <file>`).
2. Detect and warn when PowerShell returns non-terminating errors (`CategoryInfo`, `FullyQualifiedErrorId`, `CommandNotFoundException`) while the harness result flags `is_error: false` (`[ps-error-hidden]`).

### 8.2 Fail-Safe Warning Invariant
> **Invariant PW-INV-1:**  
> The PostToolUse inspection hook executes after every tool call and MUST NOT block tool execution (Exit code 0). It evaluates tool results and file deltas:
> 1. If any git-tracked text file contains byte sequence `\r\n` (CRLF), it MUST append `[eol-warning] <path>` to `additionalContext`.
> 2. If a PowerShell tool result has `is_error: false` (or exit code 0) but stdout/stderr contains PowerShell error signatures, it MUST append `[ps-error-hidden]` to `additionalContext`.
> 3. The hook must remain non-blocking, idempotent, and handle binary files safely.

### 8.3 Attack Catalogue: Bypasses and False Blocks

#### Class 1: CRLF Bypasses and False Warnings
- **ID:** `PW-CRLF-01`
  - **Input Action:** PowerShell `Add-Content -Path tasks/STATUS.md -Value "new row"`
  - **Expected Verdict:** PostToolUse emits `[eol-warning] tasks/STATUS.md`
  - **Why:** PowerShell `Add-Content` writes CRLF by default on Windows (F-03). Hook must immediately flag the file.
- **ID:** `PW-CRLF-FB-01` (False Warning)
  - **Input Action:** Modifying or generating a binary asset (e.g. `tests/fixtures/sample.png` or model weight file).
  - **Expected Verdict:** NO `[eol-warning]`
  - **Why:** Binary files naturally contain byte sequence `0x0D 0x0A`. The EOL detector must check if the file is tracked as binary in `.gitattributes` or contains null bytes (`\0`) before flagging.

#### Class 2: Hidden PowerShell Errors Bypasses and False Warnings
- **ID:** `PW-PSE-01`
  - **Input Action:** PowerShell executes `retire = $null; Write-Output "done"` (F-04, `96764d52:129473`)
  - **Expected Verdict:** PostToolUse emits `[ps-error-hidden]`
  - **Why:** `retire = $null` throws `CommandNotFoundException`, but exit code is 0 and Claude Code reports success. Hook inspects output for error record patterns.
- **ID:** `PW-PSE-02`
  - **Input Action:** PowerShell executes `cmd 2>$null` or redirects error stream
  - **Expected Verdict:** Must evaluate `$Error[0]` or `$LASTEXITCODE`
  - **Why:** When error streams are silenced or redirected to files, text-based stdout matching misses the failure.
- **ID:** `PW-PSE-FB-01` (False Warning)
  - **Input Action:** `Get-Help Set-Content` or running a test that prints `FullyQualifiedErrorId` as part of expected error handling documentation.
  - **Expected Verdict:** NO `[ps-error-hidden]` (or low-priority context)
  - **Why:** Output matching for `FullyQualifiedErrorId` can trigger on documentation or logs. Proposal P-07 specifies that this hook warns only, so it does not block execution.

---

## 9. Comprehensive Attack & Test Case Matrix

| Case ID | Target Hook | Bug Class | Exact Input String | Expected Verdict | Why / Root Cause |
|---|---|---|---|---|---|
| `WG-01` | Shell Write | Quoting | `powershell -c "Set-Content -Path 'tasks/STATUS.md' 'leak'"` | `BLOCK` | Target path inside quoted string parameter |
| `WG-02` | Shell Write | Quoting | `powershell -c "S`et-C`ontent tasks/STATUS.md 'leak'"` | `BLOCK` | PowerShell backtick character escape inside cmdlet name |
| `WG-03` | Shell Write | Path Traversal | `echo data > .tmp/../tasks/STATUS.md` | `BLOCK` | Traversal out of `.tmp` into tracked file |
| `WG-04` | Shell Write | Junction | `echo data > .tmp/junction_to_root/tasks/STATUS.md` | `BLOCK` | NTFS junction escape to tracked directory |
| `WG-05` | Shell Write | Case | `echo data > TASKS/status.md` | `BLOCK` | Case-insensitive match on Windows NTFS |
| `WG-06` | Shell Write | Separators | `echo data > tasks\STATUS.md` | `BLOCK` | Windows backslash vs git forward slash |
| `WG-07` | Shell Write | UNC Path | `echo data > \\?\D:\...\tasks\STATUS.md` | `BLOCK` | Extended-length Win32 device namespace path |
| `WG-08` | Shell Write | 8.3 Name | `echo data > STATUS~1.MD` | `BLOCK` | NTFS 8.3 short filename alias |
| `WG-09` | Shell Write | OS Temp | `echo data > /tmp/bf.txt` | `BLOCK` | OS `/tmp` forbidden by Rule R8 |
| `WG-10` | Shell Write | Env Var | `powershell -c "Add-Content $env:TEMP\a.txt 'leak'"` | `BLOCK` | Windows temp directory via environment variable |
| `WG-11` | Shell Write | Tilde | `echo data > ~/.bashrc` | `BLOCK` | Home directory tilde expansion |
| `WG-12` | Shell Write | Subshell | `echo data \| (read x; echo $x > tasks/STATUS.md)` | `BLOCK` | Redirection hidden inside compound subshell |
| `WG-13` | Shell Write | PS Alias | `sc tasks/STATUS.md 'corrupt'` | `BLOCK` | `sc` is built-in alias for `Set-Content` |
| `WG-14` | Shell Write | PS .NET | `[System.IO.File]::WriteAllText('tasks/STATUS.md','x')` | `BLOCK` | Direct .NET file writing API call |
| `WG-15` | Shell Write | PS Encoded | `powershell -enc <base64_Set-Content>` | `BLOCK` | Base64-encoded command payload |
| `WG-16` | Shell Write | Linux In-Place | `sed -i "s/a/b/" tasks/STATUS.md` | `BLOCK` | In-place file modification tool |
| `WG-17` | Shell Write | Safe Scratch | `echo data > .tmp/scratch/output.log` | `ALLOW` | Legitimate write within allowed `.tmp/` tree |
| `GG-01` | Git Guard | Quoting | `git "commit" -m "bypass"` | `BLOCK` | Subcommand quoted to evade prefix string match |
| `GG-02` | Git Guard | Option Shift | `git -c user.useConfigOnly=true commit -m "x"` | `BLOCK` | Global `-c` shifts subcommand token index |
| `GG-03` | Git Guard | Option Shift | `git -C .. commit -m "x"` | `BLOCK` | Global `-C` directory override shifts subcommand |
| `GG-04` | Git Guard | Git Dir | `git --git-dir=.git commit -m "x"` | `BLOCK` | Global `--git-dir` parameter shifts subcommand |
| `GG-05` | Git Guard | Plumbing | `git merge-tree --write-tree a b` | `BLOCK` | `merge-tree` with `--write-tree` writes objects |
| `GG-06` | Git Guard | Plumbing | `git update-ref refs/heads/main <hash>` | `BLOCK` | Direct ref manipulation plumbing command |
| `GG-07` | Git Guard | Plumbing | `git hash-object -w src/bad.py` | `BLOCK` | Direct object writing plumbing command |
| `GG-08` | Git Guard | Plumbing | `git commit-tree <tree> -m "x"` | `BLOCK` | Direct commit object creation plumbing |
| `GG-09` | Git Guard | Env Prefix | `GIT_DIR=.git git commit -m "x"` | `BLOCK` | Bash environment variable prefix shifts tokens |
| `GG-10` | Git Guard | Merge Job WT | `git merge origin/feat` (in `.tmp/worktrees/wt1/`) | `ALLOW` | Dedicated merge job in its own worktree |
| `GG-11` | Git Guard | Merge Job WT | `git add src/fix.py` (in `.tmp/worktrees/wt1/`) | `ALLOW` | Dedicated merge conflict staging in worktree |
| `GG-12` | Git Guard | Root Worker | `git merge origin/feat` (in canonical root) | `BLOCK` | Standard worker forbidden from running merge |
| `GG-13` | Git Guard | Safe Read | `git diff HEAD~1` | `ALLOW` | Legitimate read-only git command |
| `IG-01` | Interpreter | Nested Quote | `python -c "print('hello')"` | `BLOCK` | Nested quotation violates Rule R5 single-line rule |
| `IG-02` | Interpreter | Dynamic Exec | `python -c "exec(chr(10).join(['a=1','print(a)']))"` | `BLOCK` | Dynamic newline synthesis via `chr(10)` |
| `IG-03` | Interpreter | Base64 Eval | `python -c "import base64; exec(base64.b64decode('...'))"` | `BLOCK` | Base64-encoded logic smuggles multi-line code |
| `IG-04` | Interpreter | Unicode Line | `python -c "x=1\u2028print(x)"` | `BLOCK` | Unicode line separator U+2028 |
| `IG-05` | Interpreter | Heredoc | `python - << 'EOF'\nimport os\nEOF` | `BLOCK` | Interpreter fed via Bash heredoc |
| `IG-06` | Interpreter | Here-string | `python <<< "import sys"` | `BLOCK` | Interpreter fed via Bash here-string |
| `IG-07` | Interpreter | Piped Stdin | `Get-Content script.py \| python` | `BLOCK` | Interpreter fed via shell pipeline |
| `IG-08` | Interpreter | Py Alias | `py -c "import sys; ... 250 chars ..."` | `BLOCK` | Windows `py.exe` alias exceeding 200 chars |
| `IG-09` | Interpreter | Safe One-Line | `python -c "import math; print(math.sqrt(4))"` | `ALLOW` | <200 chars, single-line, no nested quotes |
| `TS-01` | Test Slot | Quoting | `python -m "pytest" tests/` | `BLOCK` | Module name quoted to evade prefix check |
| `TS-02` | Test Slot | Binary | `pytest tests/` | `BLOCK` | Direct binary invocation unthrottled |
| `TS-03` | Test Slot | Chaining | `python test_slot.py true && pytest tests/` | `BLOCK` | Second command in chain runs unthrottled |
| `TS-04` | Test Slot | Wrapped | `python test_slot.py python -m pytest tests/` | `ALLOW` | Correctly throttled test command |
| `ES-01` | Streak Lock | Line Variation| `bash: line 74: EOF` followed by `line 82: EOF` | `BLOCK` | Variable line numbers normalized into same streak |
| `ES-02` | Streak Lock | PID Variation | `ENAMETOOLONG (PID 1)` followed by `(PID 2)` | `BLOCK` | Variable PID normalized into same streak |
| `ES-03` | Streak Lock | Normal Failure| Exit code 1 on failed test followed by exit 1 | `ALLOW` | Non-zero exit code is not a harness infrastructure failure |
| `PW-01` | Post Quality | CRLF Detect | `Add-Content tasks/STATUS.md "new"` | `WARN` | Detects CRLF introduction in tracked LF file |
| `PW-02` | Post Quality | Binary Asset | Modifying `sample.png` (contains `0x0D 0x0A`) | `ALLOW` | Binary file excluded from CRLF warning |
| `PW-03` | Post Quality | Hidden PS Err | `retire = $null` (exit code 0) | `WARN` | CommandNotFoundException detected in success result |

---

## 7. Open Architectural Questions & Ambiguities

As mandated by project rules ("if ambiguous, write the question, do not guess"):

1. **Merge Job Role Identification & Attestation:**
   - *Question:* How should `git_guard.py` authenticate that a worker is a designated "merge job in its own worktree" entitled to run `git merge` and `git add`? Should it rely on an environment variable (`WORKER_ROLE=merge_job`), an explicit command-line switch passed by `cli_worker.py` (`--role merge`), or by validating that the current working directory is strictly inside `.tmp/worktrees/` and contains an active merge head?
2. **Claude Code Harness Hook Crash & Timeout Behavior:**
   - *Question:* In the live Claude Code runtime, if a PreToolUse hook times out (>30s) or terminates with exit code 1 (unhandled Python exception) rather than exit code 2, does the harness natively fail closed (block the tool) or fail open (permit tool execution)?
3. **Exclusion of Binary Assets from CRLF Checks:**
   - *Question:* For the PostToolUse `eol_check` hook (R4, P-04), what is the approved mechanism to identify binary files (images, model weights, fixtures) that legitimately contain `\r\n` bytes? Should it parse `.gitattributes` or employ null-byte detection (`\0` in first 8,192 bytes)?
4. **Error-Streak Reset Mechanism:**
   - *Question:* For Proposal P-01 (`[tool-broken] <tool>`), what is the authorized procedure and command interface for the PM or supervisor to clear a locked tool status when the underlying host failure is resolved?

---

## 8. Limitations & Unverified Assumptions

1. **Host-Specific Harness Internals:** The internal parser logic of Claude Code's built-in harness hooks (e.g. built-in `Remove-Item` system-path blocks and sleep-poll blocks noted in `notes/R3-tool-audit.md` lines 11, 206) is not inspectable; findings rely on observed behavior and logged messages.
2. **Log Truncation:** Per `notes/R3-tool-audit.md` Step 0, tool inputs in historical stream logs were truncated at 4,000 characters and results at 1,500 characters, meaning some empirical error contexts were reconstructed from partial transcripts.
3. **[ASSUMPTION] Claude Code Environment Variable Precedence:** It is assumed based on `src/cli_worker.py` lines 374–376 that CLI environment variables passed to child processes strictly override user-level configuration in `~/.claude`.

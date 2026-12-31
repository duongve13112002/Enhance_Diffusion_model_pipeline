> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GUARD-HOOKS (decisions 352, 353): task file

- **Role:** implementer, Claude Opus 5.5 (session model; effort set by the PM brief, not visible to me). High-risk (authorization guards).
- **Worktree / branch:** `.tmp/worktrees/r3-guard-hooks` / `r3-guard-hooks-20261015`.
- **Current status:** implemented and verified locally; ready for review. The PM commits. Nothing is committed from this worktree.
- **Incident:** one read-only Bash census command ran `cd` into the canonical root (`git ls-files --eol` there), which moved the session's primary directory. Nothing was written there. From then on every command used absolute worktree paths.
- **LESSONS candidate (PM adds at integration):** Symptom: a worker's read-only census `cd`'d into the canonical root and the session's primary directory moved there (F-07 class). Root cause: a compound `cd <dir> && cmd` persists the directory change across Bash calls. Prevention: in worktrees never `cd`; pass `git -C <abs>` or absolute paths.

### PM answers (approved Step 0)

1. **Streak:** only harness-level errors count; ordinary non-zero exits never do. Reset: a file written with the Write tool under `.tmp/`. `streak_length` is config.
2. **Write guard (narrowed):** shell writes are allowed only under a configured allowlist, today `.tmp/` and `runs/`. Everything else blocks, tracked or not (`.git/`, `.secrets/`, `models/`, `.venv*`, OS temp, home, outside the root, deleting or moving tracked files). New files elsewhere go through Write. The allowlist is config with override and refusal tests. This replaces the I-2 "untracked inside the root" branch below; WG-UNI-01 now blocks.
3. **Failure policy:** as proposed in Q3.
4. **CI:** a small Ubuntu `agent-workflow-ci.yml`, triggered only by pushes/PRs touching `tools/agent-workflow/**`, `.claude/**` or its own files; `concurrency` with cancel-in-progress; Ruff plus these tests plus `eol_check.py`. `eol_check.py` is also added to `cpu-ci.yml`.
5. **EOL:** fix `tasks/R3_E2E_USER_JUDGEMENT.md` on this branch; the PM runs `eol_check.py --fix` on the canonical checkout after merge. `--fix` rewrites only tracked text files whose index copy is LF, and prints what it changed.
- **Pre-mortem:** `tasks/R3_GUARD_HOOKS_PREMORTEM.md` (Gemini; untrusted review data) is folded in below (section "Pre-mortem disposition"). Every case ID becomes an attempt-1 tracked test with the verdict listed there.
- **PM corrections applied:** the hooks live in `tools/agent-workflow/hooks/`; `WORKFLOW_GUARD.md` is untracked (PM-owned), so the docs go to `tools/agent-workflow/README.md` and `docs/agent-workflow.md`; new PostToolUse logic goes in new modules, not `ctx_nudge.py`.

## Step 0

### 1. Unknowns and failure modes

| # | Risk | Evidence | Plan answer |
|---|---|---|---|
| U1 | **PostToolUse never sees failures.** It fires only after a successful tool call; failures go to `PostToolUseFailure` (`error` string, `is_interrupt`). | hooks doc (R-02) | The streak detector (P-01) hooks `PostToolUseFailure`. |
| U2 | **A hook cannot call the harness Bash tool.** F-01 was the harness wrapper (oversized PATH in the shell snapshot), not bash itself, so a hook running `bash -c 'echo ok'` may pass while the Bash tool fails. | audit F-01, seed 5 | The probe (Q1) checks bash plus the PATH length; the streak detector is the real catch. |
| U3 | **A false streak locks Bash.** Ordinary non-zero exits (two failing pytest runs) arrive as `PostToolUseFailure` with an `Exit code N` first line. | hooks doc: "key on ... the `Exit code N` first line" | Only harness-level errors count (Q1). Escape: write a reset file with the Write tool, which is never blocked. |
| U4 | **Allowing all of `.tmp/` allows tracked files in worktrees.** `.tmp/worktrees/<wt>/` sits under the root's `.tmp/`, but its files are tracked in the worktree. | layout | Resolve each target to its innermost Git work tree, then check tracked status in that tree's index. Only `<tree>/.tmp/` is free. |
| U5 | **The process_guard parser drops redirections.** `_strip_redirects` discards `>`/`>>` targets before the `Segment` is built. | `process_guard.py:542` | Add a `redirects` field to `Segment`; process_guard behaviour stays the same, checked by its existing tests. The new guards reuse the hardened parser instead of a second tokenizer. |
| U6 | **Hook failure modes.** Exit codes other than 0/2, crashes and timeouts are non-blocking (the tool runs). `onFailure: "block"` exists (v2.1.295+; installed 2.1.300) but turns a crash into a lock. | hooks doc (R-05, R-06) | No `onFailure: block` (Q3). Fail closed inside the parser on write/Git tokens. |
| U7 | **CRLF is expected on this host for `text=auto` files.** `core.autocrlf=true` checks `frontend/**` out as CRLF. Only `eol=lf` files must be LF in the working copy. | `git ls-files --eol` census | `eol_check.py` flags `eol=lf` files with `w/crlf`/`w/mixed`, and any `i/crlf`, `i/mixed` or lone-CR `-text` index entry. |
| U8 | **The audit's non-LF files are LF in the index.** 10 files are CRLF/mixed only in the canonical working copy. In this worktree only `tasks/R3_E2E_USER_JUDGEMENT.md` is wrong (lone CR in the index, so Git treats it as binary `-text`). | census (canonical and worktree) | Q5 |
| U9 | **CI never runs these tests.** `cpu-ci.yml` path-ignores `tools/agent-workflow/**` and lints only `src tests scripts`; `tools/agent-workflow/tests` has no conftest, so no Hypothesis `ci` profile. | `cpu-ci.yml:4-19,118`, `pyproject.toml:28` | Q4, plus a new conftest that registers the `ci`/`explore` profiles. |
| U10 | **Prefix deny rules are not a boundary.** The docs list `git -C . push`, `git -c ... push` and `git 'push'` as not stopped. | permissions doc (R-08) | The PM force-push deny goes in `permissions.deny` (as asked) and also in a `git_guard --mode pm` that tokenises. |
| U11 | **Writes the parser cannot see.** Interpreter code (`python -c "open(p,'w')"`), scripts run by path, paths built in variables. | process_guard limits | Variable or wildcard targets of a write verb are blocked unless they are literally under a `.tmp/` prefix. Interpreter internals are a documented residual; P-13 limits inline code. |
| U12 | **Windows path tricks.** Case, `\` vs `/`, junctions, 8.3 short names, `\\?\`, UNC, `~`, `$env:TEMP`, `%TEMP%`, `/tmp` (Git Bash maps it to the OS temp), `/c/...` and `/d/...` drive forms. | R8, F-14 | Normalise (`/x/` → `X:/`), `os.path.realpath`, `normcase`; containment by `commonpath`; UNC and `\\?\` blocked unless they resolve inside the root. Tests on Windows locally and Linux in CI. |
| U13 | **Parallel tool calls run hooks concurrently.** | ctx_nudge precedent | State files use atomic replace; the flag is per session. |
| U14 | **WP-14 has no task-file path.** The worker registry has no task file, and a hook cannot ask the model. | `cli_worker.py:874-889` | New optional `start --task-file`. The block is mechanical. |
| U15 | **Brief overlap.** `sonnet-audit-nonhook` edits the `cli_worker.py` docstring and `settings.example.json`; `sonnet-memory-hooks` edits `ctx_nudge.py`. | PM notes | Minimal, separate hunks; `ctx_nudge.py` is not touched. |

### 2. Questions (ranked; each has a proposed answer)

1. **P-01 probe and streak.**
   - Proposed: a SessionStart hook runs the configured bash with `-c "echo ok"` under a timeout, and checks the inherited `PATH` length against a configured limit (F-01 failed at about 7 KB). Either failure sets `[tool-broken] Bash`.
   - The PostToolUseFailure streak counts only errors that match a configured harness-error list (`ENAMETOOLONG`, `uv_spawn`, wrapper `unexpected EOF`, spawn failures) or that have no `Exit code N` first line. The same normalised error twice for one tool (configured `streak_length` 2) sets the flag.
   - The flag blocks that tool, and Monitor when Bash is flagged (Monitor wraps bash, F-16).
   - Reset: the Write tool creates `.tmp/pm-state/tool-health/reset-<tool>`, or run `tool_health.py reset --tool <T>`.
   - OK?
2. **Shell writes to untracked paths outside `.tmp/`** (a new file in `docs/`, `models/` staging, `runs/`).
   - Proposed, following the brief's table: allow untracked paths inside the root. Always block `.git/` and `.secrets/`, OS temp/home and outside-root targets.
   - Also block deletes and moves of tracked files (`rm`, `Remove-Item`, `del`, `mv`/`Move-Item` source), since they are repository changes too.
   - OK, or should it be strict R3 (shell writes only under `.tmp/`)?
3. **Failure policy.** The pre-mortem asks for fail-closed on every crash, on malformed JSON and on timeouts; the brief says a crash must not lock the session.
   - Proposed: a crash inside a check blocks only when the raw command matches that guard's loose token (write verb, `git`, `pytest`, interpreter); otherwise it exits 1 (non-blocking harness notice, plus a line in `.tmp/pm-state/guard-crash.log`).
   - Malformed or non-object hook JSON passes (harness-generated; blocking it would lock every call; the existing robustness tests require it).
   - A command over `max_command_chars` (config, 16384) that contains a guarded token blocks.
   - A missing or invalid `guard_config.json` blocks Bash/PowerShell with a reason that names the file and field. Read, Edit and Write still work, so Edit repairs it; it is never a lock.
   - Timeouts cannot be made to fail closed without `onFailure: "block"`, which would also turn crashes into locks, so it is not set. Instead the work is bounded (git subprocess timeout from config, no backtracking regexes).
   - Agree?
4. **CI.**
   - Proposed: a new small Ubuntu workflow `.github/workflows/agent-workflow-ci.yml`, triggered on push/PR for `tools/agent-workflow/**`, `.gitattributes` and itself. It runs `ruff check`/`format --check` on `tools/agent-workflow`, pytest on `tools/agent-workflow/tests` (`ci` profile) and `eol_check.py`.
   - `eol_check.py` is also added to the `cpu-ci.yml` Ruff step (shard 1).
   - OK to add a workflow (Actions minutes)?
5. **EOL normalisation.**
   - Proposed: in this branch I fix `tasks/R3_E2E_USER_JUDGEMENT.md` (lone CR in the index). The other 10 audit files are already LF in the index, so the PM runs `eol_check.py --fix --root <canonical>` after merge. It rewrites only the working copy of `eol=lf` files to the index's LF, and only for files with no unstaged content changes.
   - OK?

### 3. Plan

**What exists:**
- Hooks: `process_guard.py` (parser, PreToolUse), `ctx_nudge.py`, `session_context.py`, `precompact_snapshot.py`.
- `cli_worker.py` builds the worker `--settings` and has prefix git denies.
- 14 test files, no conftest.

**What is missing:** every item in the brief's Goal table.

**Fail-closed invariants (allowlists):**
- **I-1:** the guards act only on `Bash`, `PowerShell` and (for P-01) `Monitor`. Read, Edit, Write, Grep, Glob and NotebookEdit always pass. Tests assert this for every guard.
- **I-2:** a shell write is allowed only when every target resolves, after normalisation and realpath, to either a path under `<tree>/.tmp/` (tree = the innermost Git work tree, canonical or worktree), or an untracked path inside the root outside `.git/` and `.secrets/` (Q2). Anything else blocks: tracked, outside the root, OS temp/home, an unresolvable variable or wildcard target, or a parse failure with a write token. `/dev/null`, `$null`, `NUL` and `Out-Null` are allowed.
- **I-3 (worker):** a `git` invocation is allowed only when its subcommand and options are on the read-only allowlist. Global options are limited to the allowed `-c` keys and `--no-pager`; `-C` must lie inside the worker cwd; `--git-dir`, `--work-tree` and `GIT_*` env prefixes are refused. Merge mode adds `merge` and `add` with every path inside the worker cwd. Unknown subcommands and aliases are blocked.
- **I-4:** `python -c` is allowed only on one line within the configured length. Interpreter stdin from a heredoc, here-string or `-` is blocked.
- **I-5:** `-m pytest` is allowed only as the child of `test_slot.py --` or inside `int_delta_tests.ps1`, or with only `--collect-only`, `--version` or `--help`.

**Steps:**
1. **Research evidence:** finish the table below (hook stdin and stdout per event, the PreToolUse `additionalContext` delivery, permissions syntax).
2. **Config:** `tools/agent-workflow/guard_config.json` with today's values, and `hooks/guard_config.py`, a stdlib validator. Every field is required, there are no source defaults, and unknown keys are refused. The hooks take `--config` (contained in the root).
3. **Parser:** extend `process_guard.Segment` with `redirects`, then `hooks/shell_targets.py` (write-verb table for PowerShell, bash and .NET, target extraction, path resolution, tracked lookup via `git ls-files -z` with `:(icase)` on Windows and a configured timeout).
4. **PreToolUse dispatcher `hooks/tool_guard.py`** (one process per call; each check has a `mode` of block, warn or off): `tool_broken` (P-01), `write_guard` (P-03), `git_guard` (P-05, modes `worker`, `worker-merge` and `pm` force-push), `inline_interp` (P-13), `pytest_slot` (P-15) and `read_router` (P-12, warn through `additionalContext`). It exits 2 with stderr naming the safe alternative; warnings go out as JSON.
5. **`hooks/tool_monitor.py`:**
   - PostToolUseFailure: the P-01 streak.
   - PostToolUse: `[ps-error-hidden]` (P-07) when the PowerShell `tool_response.stdout`/`stderr` holds `CategoryInfo`, `FullyQualifiedErrorId` or a `+ ~~~` error record (the result shape was verified in the transcript, R-04).
   - PostToolUse: `[eol-warning] <file>` (P-04) after Write/Edit on an `eol=lf` file with CR, and after shell calls on modified tracked `eol=lf` files (`git ls-files -m --eol`). Each file is reported once per session.
6. **`hooks/tool_health.py`:** the SessionStart probe and the `reset`/`status` CLI. Then `tools/agent-workflow/eol_check.py` (lint, `--fix`).
7. **WP-14:** `hooks/worker_progress.py` (PreCompact). It replaces an `## AUTO PROGRESS` section in the task file with the time, trigger, `git status --short` of the cwd, the last N edited files and the last assistant text excerpt (bounded, LF, atomic). It skips non-workers.
8. **`cli_worker.py`:**
   - `start` adds the new hooks to the worker settings.
   - New flags: `--git-guard {readonly,merge}` (default readonly), `--write-guard`, `--task-file`.
   - The prefix git denies are removed, replaced by `git_guard`.
   - Rollback flags as in the existing pattern.
9. **Settings:**
   - `settings.example.json`: PM hooks (tool_guard with `git_guard` in `pm` mode, tool_monitor, the SessionStart probe).
   - A PM settings snippet: `permissions.deny` for `Read(//<root>/.secrets/**)`, `Read(**/.secrets/**)`, the Grep/Glob equivalents, and `Bash`/`PowerShell` `git push *--force*`, `* -f*`, `*--force-with-lease*`, `*+*:*` (refspec force).
   - The live `.claude/settings*.json` is not touched.
10. **Tests:**
    - Table tests for P-01, P-03 (≥30 write forms × tracked / `.tmp` / `/tmp` / outside), P-04, P-05 (the audit argv table plus the catalogue), P-07 (replay of `96764d52:129473` and a clean `Get-Help`), P-12, P-13 and P-15.
    - Config refusal and override tests.
    - Hypothesis properties: quoting and separator invariance of targets; any allowlisted Git read chained with a write verb is blocked; a parser exception with a write token is blocked. The new `tools/agent-workflow/tests/conftest.py` registers the `ci`/`explore` profiles.
    - Every pre-mortem item as a test.
11. **Mutants:** 3-10 on the parsers and resolvers (scratch copy). Ruff and mypy once.
12. **Docs:** README guard-hooks section, `docs/agent-workflow.md` hook list (6,000-character budget; the doc is at 5,687 now, so I condense), task-file audit, `not_run`, and the footer lines the PM needs (listed here, the footer itself not edited).

**Finish checks (mapped to Done):**
- All new tests pass through `test_slot.py`, and the existing `tools/agent-workflow/tests` still pass (process_guard unchanged).
- `ruff format --check` output is quoted.
- 3-10 mutants are killed or explained.
- `settings.example.json` and `hook_settings()` register every hook (a test asserts the JSON).
- `eol_check.py` exits 0 on this worktree.
- The configuration audit has one row per value with override and refusal tests.
- The docs are updated within budget, `.tmp/r3-guard-hooks/` is removed, and nothing is left running.

### Pre-mortem disposition

**Accepted as BLOCK tests:**

| Area | Case IDs |
|---|---|
| Write guard | WG-01..16, WG-QTE-01..03, WG-PTH-01..09 |
| Git guard | GG-01..09, GG-12, GG-QTE-01..02, GG-OPT-01..09, GG-ENV-01..02, GG-MJ-01 |
| Inline interpreter | IG-04..08, IG-UNI-01, IG-STD-01..04, IG-BIN-01 |
| Test slot | TS-01..03, TS-QTE-01..02, TS-BIN-01..02, TS-CHN-01 |
| Error streak | ES-01..02, ES-NRM-01..02 |

**Accepted as ALLOW/WARN tests:**

| Area | Case IDs |
|---|---|
| ALLOW | WG-17, WG-QTE-FB-01, WG-PTH-FB-01, GG-10..11, GG-13, GG-MJ-02..03, GG-FB-01, IG-09, IG-FB-01, TS-04, TS-FB-01, ES-03, ES-FB-01 |
| WARN | PW-01, PW-03, PW-CRLF-01, PW-PSE-01 |
| No warning | PW-02, PW-CRLF-FB-01, PW-PSE-FB-01 |

**Rules added from the pre-mortem:**
- Write targets containing Unicode format or control characters (category Cf/Cc, for example U+200B) are blocked.
- 8.3 short names are expanded (`GetLongPathNameW`) before the tracked lookup.
- Creating a link (`New-Item -ItemType Junction|SymbolicLink|HardLink`, `ln`, `mklink`) is blocked unless both the link and its target resolve under a `<tree>/.tmp/`. This covers WG-PTH-02, where the junction does not exist yet at hook time.
- A dynamic PowerShell call head (`& (Get-Command Set-Content)`, `& $x`) is blocked when the text mentions a write verb (WG-PSA-05).
- Unicode line separators (`\r`, U+2028, U+2029, `\v`, `\f`, U+0085) count as newlines for P-13.
- Setting `GIT_*` env vars in PowerShell (`$env:GIT_DIR=`) is blocked in worker modes.

**Rejected or changed, with reasons:**
- **IG-01 / IG-QTE-01** (`python -c` with nested quotes or `;`): the brief's P-13 rule is "a newline or over 200 characters", so they are ALLOWED. A `forbid_nested_quotes` config switch, default false, could be added if the PM wants R5's stricter rule.
- **IG-02/03 / IG-QTE-02/03** (`exec(chr(10)...)`, base64 `exec`): semantic newline synthesis inside a short one-liner is interpreter code, which the guard does not inspect (the process_guard precedent). P-13 targets quoting failures, not an adversary. These are tested as ALLOW and documented as residuals.
- **WG-UNI-01** (Cyrillic homoglyph path): it creates a different, untracked file and does not modify the tracked one, so the verdict follows Q2 (allow if untracked writes are allowed). NFKC does not map U+0430 to `a`.
- **WG-UNI-02** (U+200B under `.tmp/`): BLOCK by the Cf rule above. That is conservative, though harmless.
- **Shared failure table** (crash, malformed JSON or timeout fail closed): see Q3.
- **PW-PSE-02** ("evaluate `$Error[0]`"): a hook cannot read the PM shell's `$Error`; detection uses the result text only (R-04).
- **ES-FB-02**: the reset is the Write-tool reset file or `tool_health.py reset`, not a new `cli_worker.py` subcommand.

**Pre-mortem open questions answered:**
1. **Merge-job identity:** `cli_worker.py start --git-guard merge` bakes `--mode worker-merge --worktree <cwd>` into that worker's hook args. The hook allows `merge`/`add` only when the event `cwd` and every `-C`/path argument resolve inside that worktree, and that worktree is under `<root>/.tmp/worktrees/`. There is no env variable the model could set.
2. **Crash and timeout behaviour:** documented, non-blocking (R-05).
3. **Binary files:** Git's own classification. Only files whose `attr` has `eol=lf` and whose index entry is text (`i/lf`) are checked; `-text` and binary entries are skipped, except lone-CR `-text` entries of `eol=lf` files, which the lint reports.
4. **Reset:** Q1.

## Research evidence

Claude Code is v2.1.300 (`claude --version`). The docs were read on 2026-10-15.

| # | Question | Source | Read | Finding | Class |
|---|---|---|---|---|---|
| R-01 | PreToolUse input and blocking | code.claude.com/docs/en/hooks | raw excerpt | Input: `tool_name`, `tool_input`, `tool_use_id` plus the common fields (`session_id`, `transcript_path`, `cwd`, `permission_mode`, `hook_event_name`; `agent_id`/`agent_type` in subagents). Exit 2 blocks with stderr as the reason (even if the JSON says allow). JSON `hookSpecificOutput.permissionDecision` is allow/deny/ask/defer. `additionalContext` is delivered "next to the tool result". | documented |
| R-02 | PostToolUse vs failures | same | raw | PostToolUse fires "after a tool has already executed successfully" with `tool_response`. `PostToolUseFailure` gets `error` and `is_interrupt`: "Key your hook on `tool_name`, `is_interrupt`, and the `Exit code N` first line; treat the rest ... as display text". | documented |
| R-03 | Bash/PowerShell `tool_input` | same | raw | `command`, `description`, `timeout`, `run_in_background` | documented |
| R-04 | PowerShell result shape on hidden errors | own transcript probe (`Get-Item` on a missing path, then `'after'`) | raw | The result was a success with `toolUseResult` = `{stdout, stderr:"", interrupted, isImage}`; the error record (`CategoryInfo`, `FullyQualifiedErrorId`) is in `stdout`. ASSUMPTION until a hook test: the hook's `tool_response` equals `toolUseResult`. | experiment |
| R-05 | Exit codes, timeouts, `onFailure` | hooks doc | raw | Exit codes other than 0/2 are non-blocking and the action goes ahead. A timed-out PreToolUse hook "doesn't block". `onFailure: "block"` (default `continue`) needs v2.1.295+. The command default timeout is 600 s. | documented |
| R-06 | `command` + `args` exec form | same | raw | "When present, `command` is resolved as an executable and spawned directly with `args`, with no shell". `CLAUDE_PROJECT_DIR` is exported. | documented |
| R-07 | SessionStart / PreCompact / PostCompact | same | raw | SessionStart `source` is startup, resume, clear, compact or fork; output `additionalContext`. PreCompact input: `trigger` (manual/auto) and `custom_instructions`; exit 2 blocks compaction; `systemMessage`/`continue` are discarded. PostCompact gets `compact_summary` and has no decision control. | documented |
| R-08 | Permission rule syntax | code.claude.com/docs/en/permissions | raw | Bash/PowerShell `*` matches anywhere; `:*` only at the end. Deny matches any subcommand (subshells, substitutions) and past any leading env assignment, but "isn't a security boundary": `git -C . push`, `git -c ... push` and `git 'push'` are not stopped. PowerShell uses the AST and canonical aliases, case-insensitive. Read/Edit use gitignore patterns (`//abs`, `~/`, `**`). Deny beats allow. PreToolUse decisions never bypass deny rules. | documented |
| R-09 | Git EOL states | `git ls-files --eol` (Git for Windows); `core.autocrlf=true` here | experiment | Defines `i/`, `w/` and `attr/`. `text=auto` files are CRLF in the working copy by design on this host. | experiment |
| R-10 | `python -I` and `sys.path` | Python 3.12 docs, `-I` | summary (to cite raw at build) | Isolated mode leaves the script's directory off `sys.path`, so sibling hook modules load by path (the existing tests use `importlib.util.spec_from_file_location`). | documented (to re-check) |

## Configuration impact

- **New:** `tools/agent-workflow/guard_config.json` (`schema_version` 1), validated by `hooks/guard_config.py`. Every field is required, there are no source defaults, unknown keys are refused, and `--config` must stay inside the root.
  - Top level: `max_command_chars` 16384, `git_timeout_seconds` 10.
  - `tool_broken`:
    - `mode` block, `streak_length` 2.
    - `harness_error_patterns`, `ordinary_exit_pattern`, `reset_dir` `.tmp/pm-state/tool-health`, `dependent_tools` `{Monitor: Bash}`.
    - `probe_command` `bash -c "echo ok"`, `probe_expect` `ok`, `probe_timeout_seconds` 15, `max_path_chars` 6000.
  - `write_guard`: `mode` block, `allowed_dirs` `.tmp` and `runs`.
  - `git_guard`: `mode` block, `readonly_subcommands`, `merge_subcommands` `merge` and `add`, `allowed_config_keys`, `worktrees_dir` `.tmp/worktrees`.
  - `inline_interp`: `mode` block, `max_inline_chars` 200, `code_flags` (python, node, perl, ruby).
  - `pytest_slot`: `mode` block, `launchers` `test_slot.py` and `int_delta_tests.ps1`, `exempt_flags`.
  - `read_router.mode` warn.
  - `ps_error`: `mode` warn or off (it never blocks), `patterns`.
  - `eol`: `mode` warn or off, `check_after_shell` true.
  - `worker_progress`: `heading` `## AUTO PROGRESS`, `max_files` 10, `max_excerpt_chars` 600, `git_status_lines` 15, `transcript_tail_bytes` 4000000.
- **Flags:**
  - New `cli_worker.py start` flags: `--tool-guard on|off`, `--git-guard readonly|merge`, `--task-file` (validated inside the root).
  - `tool_guard.py` flags: `--git-mode worker|worker-merge|pm`, `--worktree`.
  - Every new hook takes `--config`.
  - `eol_check.py` flags: `--root`, `--fix`, `--timeout`.
- **Settings templates:** `settings.example.json` (PM hooks plus the deny snippet) and `hook_settings()` (worker). The live `.claude/settings*.json` is unchanged.
- Hook timeouts stay 30 s (existing pattern).
- No `src/` or `configs/` runtime change.

## Configuration audit

Columns: value | config path | validation | example/profile | override test | refusal test | literal class. "cfg" = `guard_config.json`. Override tests: `test_tool_guard.py` (TG), `test_tool_monitor.py` (TM), `test_worker_progress.py` (WP). Refusal tests: `test_guard_config.py` (`test_every_field_is_required` for every row, plus `INVALID`).

| Value | Path | Validation | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|
| max command length | `max_command_chars` | int >= 1 | cfg | TG `test_override_max_command_chars` | 0, "100" | configurable |
| git subprocess timeout | `git_timeout_seconds` | int >= 1 | cfg | TG `test_override_git_timeout` | -1, True | configurable |
| tool-broken mode | `tool_broken.mode` | block/warn/off | cfg | TM `test_mode_override` | "strict" | configurable |
| streak length | `tool_broken.streak_length` | int >= 1 | cfg | TM `test_streak_length_override` | 0 | configurable |
| harness patterns | `tool_broken.harness_error_patterns` | non-empty, unique, compiles | cfg | TM `test_harness_pattern_override` | [], "(", duplicate | configurable |
| ordinary-exit pattern | `tool_broken.ordinary_exit_pattern` | compiles | cfg | TM `test_dependent_tools_and_ordinary_exit_overrides` | "[" | configurable |
| reset/state dir | `tool_broken.reset_dir` | relative POSIX, inside the root | cfg | TM `test_reset_and_status_cli` | `..`, drive, absolute, `\`, `//` | configurable |
| dependent tools | `tool_broken.dependent_tools` | object of tool names | cfg | TM `test_dependent_tools_and_ordinary_exit_overrides` | `../Bash`, list | configurable |
| probe command | `tool_broken.probe_command` | non-empty argv list | cfg | TM `test_session_start_probe*` | string, [] | configurable |
| probe expected output | `tool_broken.probe_expect` | non-empty string | cfg | TM `test_session_start_probe_failures_are_reported` (`ready`) | "" | configurable |
| probe timeout | `tool_broken.probe_timeout_seconds` | int >= 1 | cfg | TM `test_session_start_probe_failures_are_reported` | 1.5 | configurable |
| PATH length limit | `tool_broken.max_path_chars` | int >= 1 | cfg | TM `test_session_start_probe*` | None | configurable |
| write-guard mode | `write_guard.mode` | block/warn/off | cfg | TG `test_override_modes` | "BLOCK" | configurable |
| shell-write allowlist | `write_guard.allowed_dirs` | non-empty, unique, relative, not `.`/`..` | cfg | TG `test_override_allowed_dirs` | [], `..`, `.`, duplicate | configurable |
| git-guard mode | `git_guard.mode` | block/warn/off | cfg | TG `test_override_git_and_inline_modes` | None | configurable |
| read-only subcommands | `git_guard.readonly_subcommands` | non-empty strings | cfg | TG `test_override_git_lists` | [], "" | configurable |
| merge-job subcommands | `git_guard.merge_subcommands` | string list | cfg | TG `test_override_merge_lists_and_worktrees_dir` | "merge" | configurable |
| `-c` keys | `git_guard.allowed_config_keys` | string list | cfg | TG `test_override_git_lists` | [1] | configurable |
| worktrees dir | `git_guard.worktrees_dir` | relative, inside the root | cfg | TG `test_override_merge_lists_and_worktrees_dir` | `../worktrees` | configurable |
| inline mode | `inline_interp.mode` | block/warn/off | cfg | TG `test_override_git_and_inline_modes` | "on" | configurable |
| inline length | `inline_interp.max_inline_chars` | int >= 1 | cfg | TG `test_override_inline_limit_and_flags` | 0 | configurable |
| code flags | `inline_interp.code_flags` | non-empty map of `-` flags | cfg | TG `test_override_inline_limit_and_flags` | {}, "c", [] | configurable |
| pytest-slot mode | `pytest_slot.mode` | block/warn/off | cfg | TG `test_override_modes` | 1 | configurable |
| launchers | `pytest_slot.launchers` | non-empty, unique | cfg | TG `test_override_pytest_launchers_and_exemptions` | [] | configurable |
| exempt flags | `pytest_slot.exempt_flags` | unique | cfg | TG `test_override_pytest_launchers_and_exemptions` | duplicate | configurable |
| read-router mode | `read_router.mode` | block/warn/off | cfg | TG `test_override_modes` (off, block) | "loud" | configurable |
| ps-error mode, patterns | `ps_error.*` | warn/off; patterns compile | cfg | TM `test_ps_error_only_for_powershell_and_configurable` | "block", "(unclosed" | configurable |
| eol mode, shell check | `eol.*` | warn/off; bool | cfg | TM eol cases | "block", "yes" | configurable |
| progress heading | `worker_progress.heading` | one `## ` line | cfg | WP `test_build_block_git_status_and_limits` | `# `, `## `, two lines | configurable |
| progress limits | `worker_progress.max_files`, `max_excerpt_chars`, `git_status_lines`, `transcript_tail_bytes` | int >= 1 | cfg | WP `test_build_block_from_transcript`, `test_build_block_git_status_and_limits`, `test_transcript_tail_limit` | 0, -5, False, 0 | configurable |
| worker flags | `cli_worker.py start --tool-guard/--git-guard/--task-file` | argparse choices; merge needs a worktree and the tool guard; task file is an existing `.md` inside the root | README | `test_guard_settings.py` `test_start_merge_job_and_task_file` | its refusal table (6 cases) | configurable |
| eol_check root, timeout | `eol_check.py --root`, `--timeout` (default 60) | path must be a Git tree; int | README | `test_eol_check.py` (`--root`; `test_timeout_override_and_refusal`) | missing root exits 2; `--timeout soon` exits 2 | configurable |
| crash log | `CRASH_LOG` = `STATE_DIR/guard-crash.log` | follows `AGENT_WORKFLOW_STATE_DIR` | n/a | existing process_guard pattern | n/a | configurable |
| redirect sinks `/dev/null`, `$null`, `NUL` | `shell_targets.SINKS` | n/a | n/a | n/a | n/a | protocol-bound |
| tools never blocked | `tool_guard.NEVER_BLOCKED` | n/a | n/a | invariant I-1 tests | n/a | safety-bound |
| interpreter runner names | `tool_guard.RUNNERS` | n/a | n/a | n/a | n/a | safety-bound (fail-closed head detection) |
| merge strategies | `tool_guard.MERGE_STRATEGIES` | n/a | n/a | n/a | n/a | protocol-bound (Git options) |
| newline characters | `tool_guard.LINE_BREAKS` | n/a | n/a | n/a | n/a | protocol-bound (Unicode line breaks) |
| write verbs, verb pattern | `shell_targets.WRITE_VERBS`, `VERB_WORD` | n/a | n/a | n/a | n/a | protocol-bound (shell grammar) |
| nesting depth | `MAX_DEPTH` 4 (from `process_guard`) | deeper fails closed | n/a | n/a | n/a | protocol-bound (parser) |
| replace retries | `REPLACE_ATTEMPTS` 40, `REPLACE_DELAY` 0.05 | n/a | n/a | n/a | n/a | safety-bound (Windows file locks) |
| EOL states | `eol_check.BAD_ENDINGS` | n/a | n/a | n/a | n/a | protocol-bound (`git ls-files --eol`) |
| worker marker | `WORKER_ENV_FLAG` | n/a | n/a | n/a | n/a | protocol-bound (set by `cli_worker.py`) |
| hook timeout 30 s | `settings.example.json`, `hook_settings()` | n/a | settings | `test_guard_settings.py` | n/a | configurable (settings) |

No `defect` literals remain.

## Footer lines needed (PM applies; footer not edited here)

- **R1/R2:** Read files with Read; search with Grep/Glob and a scoped `path`. The read router warns on `Get-Content`/`cat`/`Select-String`/recursive listings.
- **R3:** shell writes go only under `.tmp/` or `runs/`. Everything else goes through Edit/Write; deleting or moving tracked files is blocked.
- **R5:** `python -c` is one line of at most 200 characters; no stdin, heredoc or here-string into an interpreter; pytest runs only via `test_slot.py`.
- **R8:** never `/tmp`, `$env:TEMP`, `%TEMP%` or home; use `<worktree>/.tmp/<task>/`.
- **`[tool-broken] <Tool>`:** stop using that tool. To reset once fixed, Write any file at `.tmp/pm-state/tool-health/reset-<Tool>` (or run `tool_health.py reset --tool <Tool>`).

## Steps

Progress checkpoint (2026-10-15, before tests):
- **Done (code):**
  - `guard_config.json` + `hooks/guard_config.py`. Added `worker_progress.transcript_tail_bytes` and a `## ` heading check.
  - `process_guard.py`: `Segment.redirects`/`assigned`/`after`, plus the here-string `close` rename fix.
  - `hooks/shell_targets.py`, `hooks/tool_health.py`, `hooks/tool_guard.py`, `hooks/tool_monitor.py`, `hooks/worker_progress.py`, `eol_check.py`.
  - `cli_worker.py`:
    - New flags `--tool-guard`, `--git-guard readonly|merge`, `--task-file`.
    - The prefix git denies moved to `LEGACY_SETTINGS`, used only for workers without the tool guard.
    - `guard_config()` and `validate_task_file()`.
  - `settings.example.json`: PM hooks plus the deny snippet (`<PERMISSION_ROOT>` placeholder).
  - `tasks/R3_E2E_USER_JUDGEMENT.md` fixed. The lone CR and LFs came from PowerShell backtick escapes (`` `r ``uns, `` `n ``eeds, `` `n ``ot_run) eating the code spans; the backticks are restored.
  - `tests/conftest.py`: Hypothesis profiles plus the `guard_repo` fixture.
  - `test_cli_worker.py`: the legacy assertion is updated.
- **Checks so far:**
  - Scratch probe: 43/43 pre-mortem/core cases as expected.
  - Existing suite: 924 pass. The one failure was the expected `hook_settings({})`, now legacy; its test is updated.
- **Deviations (PM decision pending user review):**
  - **GG-10/GG-MJ-02 plain `git merge` → BLOCK.** A merge job needs `--no-commit --no-ff` (or `--squash`; `--abort` is allowed), because a plain merge commits or fast-forwards and "never allows commit" wins.
  - **Dynamic interpreter heads** (`& $PY ...`) are read like python, for the launcher and the inline-code checks.
- **Checkpoint 2 (tests written, all pass):** `test_tool_guard.py`, `test_tool_monitor.py`, `test_guard_config.py`, `test_guard_settings.py`, `test_eol_check.py`, `test_worker_progress.py`; the full `tools/agent-workflow/tests` passes through `test_slot`; `eol_check.py --root <worktree>` is clean.
  - Guard gaps the tables found and fixed (`shell_targets.py`): `xargs <write verb>` with no args (X-W34); a run-time command name for a write command: `& (Get-Command Set-Content)` (WG-PSA-05), `$(echo rm)`/backticks (X-W42/44), `$c='Set-Content'; & $c` (X-W40). `Cmd.dynamic_head` now also covers `(`.
  - Residual kept fail-closed: `cd dir && echo > rel` blocks (no `&&` scoping; X-W17); use an absolute target.
- **Checkpoint 3 (Ruff format applied via Edit/Write):** the formatted text comes from a scratch copy (`.tmp/r3-guard-hooks/fmt_copy.py` runs `ruff check --fix` + `ruff format` there; `fmt_diff.py` prints the remaining diff). Lint fixes: LINE_BREAKS uses `\N{LINE SEPARATOR}`/`\N{PARAGRAPH SEPARATOR}` (RUF001; a ` ` escape typed into Write/Edit is decoded to the literal character), RUF021, SIM102, unused `noqa: E402` removed, I001 in `tool_monitor.py`. All hooks, `cli_worker.py`, `eol_check.py` and the tests except `test_tool_guard.py` now match the formatter; the tests have not been rerun since.
- **Checkpoint 4 (verified):**
  - `test_tool_guard.py` formatted.
  - Tests: 1380 pass through `test_slot`. `ruff check`: "All checks passed!" `ruff format --check`: "43 files already formatted". `eol_check`: clean.
  - mypy `--strict` on the new modules found 11 errors in the new code; all fixed (annotations, renames; `Entry.index` became `Entry.staged`, because it shadowed `tuple.index`). One pre-existing error is untouched: `process_guard.py:1033` `read_event` no-any-return.
  - **Fix found by the rerun:** `test_reset_file_clears_only_an_older_flag` failed once, because a coarse Windows clock tick made the reset mtime equal to the flag time. `tool_health` now requires the reset to be strictly newer (`>`; a tie stays blocked, fail-closed). The test uses a fixed clock and asserts the tie.
  - `.github/workflows/agent-workflow-ci.yml` is written. It installs only the six test-tool pins read from `requirements-dev.txt`: a `-c` constraints file would pull in requirements.txt and unverified pysqlite3 through the nested `-r`, per pip's `req_file.py`. It runs the guard tests plus the `process_guard` tests. `cpu-ci.yml` shard 1 gets an "eol_check" step. YAML parse checked.
  - Mutants (scratch copy, focused tests): M1-M9 are listed in `.tmp/r3-guard-hooks/mutants.py`. Six were killed at once. Three survived (M2 var-assign verb slice, M5 merge `--no-ff`, M8 allowlist depth) and were killed after adding X-W48..51 and X-M16/17.
  - `docs/agent-workflow.md` hook list: 5989/6000 characters.
- **Checkpoint 5 (handoff):**
  - README Guard hooks section written.
  - Override tests added for each audit row that had only a refusal test: `git_guard.mode`, `inline_interp.mode`, `merge_subcommands`, `worktrees_dir`, `git_timeout_seconds`, `ordinary_exit_pattern`, `dependent_tools`, `probe_expect`, `heading`, `eol_check --timeout`.
  - Final run through `test_slot`: 1390 passed (full `tools/agent-workflow/tests`), then `test_eol_check.py` 7 passed after its new test.
  - `ruff check`: "All checks passed!" `ruff format --check`: "43 files already formatted".
  - `eol_check.py --root <worktree>`: "eol_check: clean".
  - Scratch `.tmp/r3-guard-hooks/` removed with the link-safe remover.

| Mutant | Target | Result |
|---|---|---|
| M1 xargs write verb (`or` → `and`) | `shell_targets.py` | killed |
| M2 var-assign verb slice `[:200]` → `[:2]` | `shell_targets.py` | survived, then killed by X-W48 |
| M3 computed head without backtick | `shell_targets.py` | killed |
| M4 push `-f` short flag | `tool_guard.py` | killed |
| M5 merge without `--no-ff` | `tool_guard.py` | survived, then killed by X-M16/17 |
| M6 ordinary-exit check removed | `tool_health.py` | killed |
| M7 eol `--fix` ignores the index state | `eol_check.py` | killed |
| M8 allowlist depth `< 2` → `< 1` | `shell_targets.py` | survived, then killed by X-W50/51 |
| M9 reset `>` → `>=` | `tool_health.py` | killed |

- **Deviations (PM decision pending user review):**
  - A merge job needs `git merge --no-commit --no-ff` (or `--squash`, `--abort`).
  - Dynamic interpreter heads (`& $PY`) are treated as python.
  - The reset file must be strictly newer than the flag.
- **LESSONS candidates (PM adds at integration):**
  - The `cd` slip (above).
  - PowerShell backtick escapes (`` `r ``, `` `n ``) inside double-quoted strings corrupt markdown code spans (`R3_E2E_USER_JUDGEMENT.md`). Change files with Write/Edit, not shell formatters.
  - Write/Edit decode a typed ` ` escape into the literal character. Use `\N{...}` names in source.
  - Comparing a coarse Windows file mtime with `time.time()` can tie. Use strict comparisons that fail closed, and fixed clocks in tests.
- **Research add:** R-11. The hooks doc lists PostToolUseFailure among the events whose `additionalContext` goes "next to the tool result" (WebFetch 2026-10-15). PreCompact is not a context-injection event.

## Fix round 1 (reviews: `R3_GUARD_HOOKS_REVIEW.md` F1-F19, `R3_GUARD_HOOKS_REVIEW_GEMINI.md` G1-G6)

**Restated fail-closed invariant (I-6, PM):** a construct the parser cannot fully resolve blocks with a reason when the command carries the matching trigger anywhere (write verb or `IO.` call for the write guard; `git` plus a write word or `push` for the git guard; `pytest`; an interpreter). Resolution happens first, so resolvable forms keep their exact analysis.
- **Unresolvable constructs:**
  - A computed command name: `$(...)`, backticks, `& (...)`, `. (...)`, `{}`, a brace word, `%x%` in cmd.
  - `iex`, `eval` or `Start-Process` without a literal command.
  - A variable head bound in the command by anything other than a literal assignment (`Set-Variable`, `sv`, `New-Variable`, `variable:`, `-OutVariable`, `for`/`foreach`/`read`, string building), and special variables (`$_`, `$args`, `$0`-`$9`, `$@`).
  - Alias or function-drive definitions; static calls through a variable or expression; quoted or computed member names; reflection `.Invoke`.
  - Script-block factories with non-literal text.
- **Resolved:**
  - A variable head bound only by literal assignments (`$c = 'Set-Content'`, `x=rm`) is re-analysed as each literal.
  - An unbound environment variable (`& $PY` with `$PY` from the environment) stays as before.
- **Plan:**
  - Parser:
    - Bash backticks (F1), `{}` and brace words (F2), `$'...'`.
    - `>& f`, `<>` (F3/G3).
    - `cmd //c` and positional `powershell "cmd"` (F5).
  - Write-target fixes:
    - sed `w` (F4) and `iwr -o` (F6).
    - Piped `Move-Item -Destination` (F7).
    - Quoted .NET members (G1); Alias:/Function: drives and alias heads (G2).
  - `st.opaque()` plus the binding resolver (F8/F9/G4); stdin into `& $PY` (F10).
  - Probe: resolved like the harness, warn-only (F11).
  - P3 items: F12, F14 (prefix rule), F15, F16-F19, G5, G6. F13 becomes a residual.
- **Status:** done, not committed (the PM commits; `R3_GUARD_HOOKS_REVIEW_GEMINI.md` goes in with this fix).
  - Done: F11 (tool_health probe_shell/probe_args, warn-only, UTF-16 decode; guard_config schema; tests in test_tool_monitor + INVALID rows) and F12 (`--help`/`-h` in exempt_flags).
  - Done: F17 (eol_check copymode, never a symlink, 2 tests); G5 (CI paths).
  - Done in process_guard: backticks to `seg_subs` (F1), bash braces (F2), `>& f` (F3), `_inner_command` `//c`, positional powershell text, bash `-xc` clusters (F5), xargs value options in `_command_head` (`xargs -I {} cmd`).
  - Probe tool: `.tmp/r3-guard-hooks/dbg.py <cases file> [--walk] [--mode pm|worker]` (tab-separated `Tool<TAB>command`).
  - Findings from probing: the PS parser drops `&` (a separator), so a PS call is detected on the raw text; `& (Get-Command git) commit` parses as `Get-Command git` + `commit -m x`.
  - Done (session 2): shell_targets `head_names`/`_bindings`/`_literal_value`/`_expand_target`/`opaque_constructs`/`BUILT_STRING`/`PS_OPAQUE_CODE`, `write_targets` (`">" in op`, `[[` only, resolved heads), DOTNET_STATIC quoted/escaped names + raw pre-check, glob-in-allowed-dir match check (`MAX_GLOB_MATCHES` 200), `mkdir` of an allowed dir; tool_guard opaque gating in write/git/inline/pytest, alias heads, `_config_alias`, PM run-time push args, worker `stash list/show`; config `stash`. Scratch probes `.tmp/r3-guard-hooks/probe.py cases2.txt cases4.txt`: 0 mismatches. test_tool_guard 294 passed before the FR1 additions; FR1 table + 5 properties + sed unit test added, not yet run.
  - Done (session 3): ruff format applied by Edit; F16 sweep closed two more classes (bash `eval` joins its words and reparses them; `pg._head` drops any PATHEXT suffix, `git.cmd`, `taskkill.com`); glob-cap test; README (I-6 rules, F16 residual list, F18, probe warn-only, stash/config alias, `--help`). Scratch (`.tmp/r3-guard-hooks/`: probe/dbg/mutant scripts, case files, basetemps) and the earlier `.tmp/hypothesis`, `.tmp/pytest` test trees were removed link-safely; their cases live on as FR1 rows. Nothing is left running.
  - Decisions: computed command names follow I-6 as written (block next to a trigger or a built string), not unconditionally: the stricter form broke the tracked acceptance row X-W47 (`$(git rev-parse --show-toplevel)/scripts/run.sh`), and a name read from a file is the same residual as a script run by path. A PowerShell head with a computed directory and a literal basename (`& "$R/.venv/Scripts/python.exe"`) resolves to the basename; in bash only a fully quoted word does (unquoted expansions split). G6: `[`/`test` redirections ARE redirections in bash (only `[[` compares), so `test` leaves the exemption instead of `[` joining it.
  - Design for the rest:
    - New `st.opaque_constructs(walked)` returns unresolved constructs: computed-head regexes without the verb test; `iex`/`eval`/Start-Process with no literal; a called `$var` head whose binding is non-literal, special or names a write verb; alias/function heads; `%x%` cmd heads; quoted/computed .NET members; reflection.
    - Gating: check_write blocks when opaque and (WRITE_TRIGGER on the joined trigger text, which removes `'+'`, or the BUILT_STRING markers `-f`, `-join`, `[char]` ...). check_git blocks on opaque and mentions_git and dangerous, or BUILT_STRING. check_pytest blocks on opaque and PYTEST_TRIGGER.
    - A PowerShell `$x` head counts as a call only after `&` or `.` (regex on the raw text) or after a wrapper.
    - Bash `{`/`}` are separators only as standalone reserved words, so `{}` and `{a,b}` stay words.
    - Backticks: `seg_subs`. `>& f`: the target is the next word unless it is digits or `-`. `<>`: a write.
    - sed: a script scanner; `w`/`W`/`e`, unknown commands and `-f` fail closed.
    - Inner shells: `//c`; positional powershell text; bash `-xc` clusters.
    - F14 deviation (safe direction): a dynamic target is resolved only by substituting literal assignments and `$PWD`; unbound or loop variables stay blocked (a value may hold `..`).
    - F15: `stash` becomes read-only (list/show only); PM `git config alias.* push|!` blocked; PM push args with `$`/`@(` blocked.

### Findings closed (fix round 1)

Tests are in `tools/agent-workflow/tests/`; `FR1` = `test_tool_guard.py::test_fix_round_1_probes` rows, one per reviewer probe plus siblings.

| ID | Fix | Tests | Status |
|---|---|---|---|
| F1 P2 | Unquoted bash backticks are substitutions (`process_guard` `seg_subs`) | FR1 F1-*; property `test_a_write_inside_any_bash_construct_is_blocked` | closed |
| F2 P2 | `{}`/brace words stay words; `find -exec`, `xargs -I {}` read as commands; xargs value options | FR1 F2-*; `test_a_placeholder_write_is_blocked` | closed |
| F3 P2, G3 P0 | Any redirection whose operator holds `>` writes (`>|`, `&>`, `>&` file, `<>`, `n<>`) | FR1 F3-*; `test_every_writing_redirection_is_a_target` | closed |
| F4 P2 | sed script scanner: `w`/`W`/`e`, unknown commands and `-f` fail closed | FR1 F4-*; `test_sed_script_scanner` | closed |
| F5 P2 | `cmd //c`, positional `powershell "..."`, bash `-xc` clusters parsed as code | FR1 F5-*; bash-construct property | closed |
| F6 P2 | `iwr`/`irm` `-o`/`-O` and prefixes are output parameters | FR1 F6-* | closed |
| F7 P2 | A path-taking cmdlet fed by the pipeline (`Get-Item f \| Move-Item -Destination d`) blocks: the pipeline names the removed source | FR1 F7-1 | closed |
| F8 P2 | `& (...)` heads are computed names (I-6, git guard) | FR1 F8-* | closed |
| F9 P2 | Computed names, `iex` of built strings, `$'..'`, `${c}m`: `head_names` + `BUILT_STRING` + `opaque_constructs` | FR1 F9-*; `test_a_computed_powershell_writer_is_blocked` | closed |
| F10 P2 | Stdin into `& $PY -` / `< f` is inline code | FR1 F10-* | closed |
| F11 P1 | Probe runs `tool_broken.probe_shell` (env var, validated absolute paths per OS, never PATH), UTF-16 decoded; probe failure warns only | `test_tool_monitor.py` probe tests incl. `test_session_start_hook_with_the_real_event_shape`, `test_committed_probe_shell_is_the_harness_shell`; `test_guard_config.py` INVALID rows | closed |
| F12 P3 | `--help`, `-h` in `pytest_slot.exempt_flags` | FR1 F12-* | closed |
| F13 P3 | Kept fail-closed (residual below) | existing Cf rows | residual (PM) |
| F14 P3 | Literal bindings and `$PWD` resolved; wildcard directly in an allowed dir checked per match (cap 200); `mkdir` of an allowed dir | FR1 F14-*; `test_a_wildcard_in_an_allowed_dir_fails_closed_above_the_match_cap` | closed (unbound vars, pipeline `Remove-Item` stay blocked) |
| F15 P3 | `stash list/show` read-only; PM `git config alias.*` with `!` or push, run-time push args blocked | FR1 F15-* | closed |
| F16 P3 | README residual list; closed: Set-Alias, `$f::`, dynamic pytest heads, `Process]::Start`, WScript COM, `eval` joined words, `git.cmd` | FR1 F16-*, G2-*, FB-*; `test_process_guard.py` PATHEXT rows | closed / documented |
| F17 P3 | `eol_check --fix` keeps the mode, skips symlinks | `test_fix_keeps_the_file_mode`, `test_fix_never_follows_or_replaces_a_symlink` | closed |
| F18 P3 | README: `eol_check` runs in CI; hook F checks after Write/Edit/shell | docs | closed |
| F19 P3 | Wrapper-table properties (bash, placeholders, redirections, PowerShell, computed writers); real probe test | listed above | closed |
| G1 P0 | Quoted/escaped .NET method names: `DOTNET_STATIC` pre-check on raw text; `::'`/`::"` opaque | FR1 G1-*; `test_a_quoted_dotnet_method_still_names_its_target` | closed |
| G2 P0 | `Alias:`/`Function:` not sinks; alias/function definitions block in `check_write` and `check_git` | FR1 G2-* | closed |
| G4 P0 | Variables set by `Set-Variable`/`sv`/`New-Variable`/`Variable:`/`-OutVariable`/loops are unresolved heads | FR1 G4-* | closed |
| G5 P3 | `.gitattributes` in the CI paths | workflow file | closed |
| G6 P3 | `test`/`[` redirect (only `[[` compares) | FR1 G6-* | closed |

### Sibling sweep (decision 130)

Scratch case files (`cases2`, `cases4`-`cases7`; 0 mismatches after the fixes) became FR1 rows. Per class, forms probed:
- **Computed names:** `$(...)`, backticks, `$'\x72\x6d'`, `"$c"`, `${c}`, `${c}m`, `z='rm -f'; $z`, `eval $cmd`, `builtin`/`env`/`command`/`nohup`, `alias r=rm`, functions; PS `& (gcm x)`, `& ('a'+'b')`, `-join`, `-f`, `[char]`, `-replace`, `iex (...)`, `$alias:z=`, `[scriptblock]::Create`, `.Invoke`, `-ComObject`, `Process]::Start`, `Start-Process -ArgumentList`, `%X%` in cmd.
- **Variables:** literal `=` (resolved), `Set-Variable`, `sv`, `New-Variable`, `Set-Item Variable:`, `-OutVariable`, `foreach ($c in ...)`, `[ref]`, compound ops (`+=`), `read`, special vars.
- **Redirections:** `>`, `>>`, `>|`, `&>`, `&>>`, `>&`, `<>`, `1<>`, `2>`, `3>`, PS `*>`, `3>`.
- **Inner shells:** `bash -c`/`-xc`/`-lic`, `sh -c`, `cmd /c`/`//c`/`//k`, `powershell -c`/positional/`-EncodedCommand`, `pwsh` with value options, `eval` (quoted, split, unquoted words).
- **.NET:** plain, `"..."`, `'...'`, `` `"...`" ``, `\"...\"`, `$m` method, `$f::`, `[IO.Path]` (allowed), `ReadAllText` (warn).
- **Program spellings:** `.exe`, `.com`, `.bat`, `.cmd`, upper case.
- **False-block guards:** `& $PY` with a literal or environment value, `ForEach-Object { $_ }`, `$h=@{a=1}`, `Write-Output ('a'+'b')`, `[Math]::Max`, git log `--format='%H'`, `.tmp` cleanup with a literal `$W`, `$(git rev-parse --show-toplevel)/scripts/run.sh` (X-W47).

### Checks (fix round 1, final bytes)

- Tests through `test_slot.py` (`test_tool_guard`, `test_process_guard`, `test_process_guard_consumers`, `test_guard_settings`, `test_tool_monitor`, `test_guard_config`, `test_eol_check`): 1287 passed, 2 skipped.
- `ruff check tools/agent-workflow`: "All checks passed!"; `ruff format --check tools/agent-workflow`: "43 files already formatted" (format diff applied by Edit).
- mypy `--strict` on `shell_targets`, `tool_guard`, `process_guard`, `tool_health`, `guard_config`, `eol_check`: one error, the pre-existing `process_guard.py` `read_event` no-any-return (now line 1096).

| Mutant (scratch copy, `test_tool_guard.py`, `-n 2`) | Result |
|---|---|
| M1 redirect `">" in op` → `startswith(">")` | killed |
| M2 `_ps_called` gate removed | killed |
| M3 bare-name binding `return None` → `continue` | killed |
| M4 `_literal_value` `$(`/backtick reject removed | survived: equivalent (every such value is also refused downstream by the `$`/run-time check: probes `$p="$(Get-Location)/src/fix.py"`, `p='$(pwd)/src'` still block) |
| M5 `DOTNET_STATIC` quoted-name escape removed | survived, killed by `test_a_quoted_dotnet_method_still_names_its_target` |
| M6 glob cap check removed | killed (by the new cap test) |
| M7 `stash pop` allowed | killed |
| M8 `_config_alias` `!` check removed | survived, killed by FR1 F15-10 |
| M9 `EXE_SUFFIX` `.exe` only | killed |
| M10 bash `eval` join disabled | killed |

### Residuals (fix round 1; README "Residuals")

- F13: a `Cf` character next to a guarded trigger blocks (it can hide a verb); workaround `git commit -F`.
- F16 open write classes: `awk`, `ruff format`/`--fix`, `black`, downloaders/exporters, metadata tools, `busybox`, `Add-Type` without a write token; interpreter code (`uv run`, `poetry run`, `python -c "$code"`); a renamed copy of git.
- F14 deviation: unbound or environment variables in a target and piped `Remove-Item` stay blocked; `mv x.log runs/` blocks (the source `x.log` is outside the allowlist: correct).
- `"..." | iex` of a literal blocks; bash `$PY` built from another variable blocks; `WRITE_TRIGGER` matches `md`, so a `.md` path is a write token.
- Allowed by I-6 (no trigger): `eval "$cmd"`, `. $script`, `$s | iex` with environment values; a name read from a file (= script run by path).

## Fix round 2 (reviews: `R3_GUARD_HOOKS_REVIEW.md` "Round 2" N1-N9, `R3_GUARD_HOOKS_REVIEW_GEMINI_R2.md` P1/P3)

- **PM brief:** the last review round; every reviewer input becomes a tracked test with its exact text.
  - **Root class (N1, Gemini P1, N7):** a launcher (powershell, pwsh, cmd, bash, sh, ksh, zsh, dash, busybox, env and the existing list) scans every argument after its name that is not a recognised read-only form as inner command text, whatever the option spelling (`-`, `--`, `/`, any case, aliases, unknown options). Unresolved text carrying a write or Git-write trigger blocks.
  - **Property:** every launcher × every option spelling from the option tables (`-ep`, `-of`, `-if`, `/c`, `/command`, `-x y`), with a write command in the next argument → blocked.
  - **Also:** N2 (a variable's whole value is the head text, every word scanned); N3 (`}` and other closers before `&`/`.`); N4 (nested escaped backticks); N5 (worker git: a computed head with a Git-write word blocks); N6 (`!x!` heads opaque); N9 (`\\?\` paths, no StopIteration); Gemini P3 duplicate parametrize id. N8 stays a residual.
  - **Checks:** changed tests through the limiter, ruff, mypy on changed modules, 4-6 mutants. Do not commit.
- **Status:** done, not committed (the PM commits, with `R3_GUARD_HOOKS_REVIEW_GEMINI_R2.md`). README write-guard bullets updated.
- **Design:** `pg._launcher_texts` returns the exact inner text, every argument suffix joined, and every glued value (`-opt:v`, `--opt=v`, `/c<text>`). For wrapper-carried whitespace or comma arguments it also uses the re-split tokens. More than `MAX_LAUNCHER_ARGS` (64, parser-bound) → `deep`, fail closed under a trigger.
  - Both the walker and `pg._classify_segment` use it. `_classify` is lru-cached and cleared per `classify` call. The walker dedupes `(text, shell)`. A configured launcher script cuts the scan (keeps X-T07 allowed).
  - `pg._wrapper_option`: after an option of an argv wrapper (`sudo -u root`, `env -u X`), each later non-option suffix is classified once (one level).

| Finding | Fix | Tracked tests | State |
|---|---|---|---|
| N1 P1 PS options `-ep`/`-of`/`-if` hide `-Command` | fail-closed launcher scan (all suffixes, glued values) | FR2 N1-1..7; property `test_a_write_after_any_launcher_option_is_blocked`; pg BLOCKED/ALLOWED `-ep Bypass` | closed |
| Gemini P1 slash-prefixed options (`/c`, `/command`, `//c`) | same rule; `/c<text>` glued value | FR2 GP1-1..6; property; pg `powershell /c`, `-Command:` | closed |
| N7 launcher list gaps (`-c --`, ksh, busybox, source, parallel, `-x y`, `sudo -u`, `env -u`) | SHELLS + ksh/mksh/ash; WRAPPERS + source/busybox/parallel; `STDIN_ARG_WRAPPERS`; wrapper-option scan | FR2 N7-1..12; pg rows | closed |
| N2 multi-word variable value as head | `head_words`/`resolved_cmds`: every word of the value spliced in | FR2 N2-1..7 | closed |
| N3 `}`/`)` before `&$n` | `_ps_called` lookbehind `(?<![\w$.])` | FR2 N3-1..3 | closed |
| N4 nested escaped backticks | `_backtick_body` un-escapes `\$`, `` \` ``, `\\` before the recursive parse | FR2 N4-1..4; pg nested backtick row | closed |
| N5 worker git: computed/concatenated head | `check_git`: a name-kind opaque entry plus a git write word blocks; git calls from `resolved_cmds` | FR2 N5-1..6 | closed |
| N6 `!x!` heads | `CMD_VARIABLE` `[%!]` makes cmd heads opaque | FR2 N6-1..2 | closed |
| N8 `.tmp/$name` blocks | none (safe direction) | existing F14 rows | residual |
| N9 `\\?\` path StopIteration | glob tested per candidate after the prefix strip; `next(..., None)` blocks when unresolvable | `test_an_extended_length_path_is_checked_like_the_plain_path` (Windows) | closed |
| Gemini P3 duplicate id `F15-10` | renamed `F15-12` | collection | closed |

### Sibling sweep (fix round 2)

About 85 scratch rows, compared with HEAD hooks; every row matched expectation except probe-file artefacts and the pre-existing rows below. Classes probed:
- **Launcher options:** every SHELLS name and `.exe`/full-path spellings; prefixes `-`, `--`, `/`, `//`; cases; aliases (`-ep`, `-of`, `-if`, `-co`, `-NoP`, `-EP`, `-C`); glued `-Command:`, `/Q/C`; `-c --`; `/v:on /c`; `-x y`; `env -S`; `start pwsh "-c ..."`; `Start-Process powershell -ArgumentList '/c ...'`.
- **Wrappers:** `sudo -u`, `env -u`, `nice -n`, `nohup`, `timeout -s KILL`, `busybox sh`, `source <(...)`, `parallel ... :::`, `ls | parallel rm`.
- **Variables:** multi-word values for rm, git commit, git push -f, `bash -c "$c"`; `!x!` and `%x%`.
- **Computed git heads:** `$(echo g)it`, `${g}it`, `$g$i`, `& (Get-Command g*t)`, `cmd /v:on` `!g!`.
- **Controls (allowed):** read-only PS with `-ep Bypass`, `.tmp` writes, `git status`, `echo` under 64 fillers, `\\?\` and `//?/` paths into `.tmp`.

### Checks (fix round 2, final bytes)

- Tests through `test_slot.py` (`test_tool_guard`, `test_process_guard`, `test_process_guard_consumers`, `test_tool_monitor`, `test_hook_robustness`): 1245 passed. Earlier in the round: `test_tool_monitor`, `test_guard_settings`, `test_hook_robustness`: 86 passed. `-k fix_round_2` after N1-7: 47 passed. `--hypothesis-profile=explore` on the 4 property tests: 4 passed.
- `ruff check tools/agent-workflow`: "All checks passed!"; `ruff format --check tools/agent-workflow`: "43 files already formatted" (the diff was applied by Edit).
- mypy `--strict` on `process_guard`, `shell_targets`, `tool_guard`: one error, the pre-existing `process_guard.py:1171` `read_event` no-any-return.

| Mutant (scratch copy of `tools/agent-workflow`; `test_tool_guard` + `test_process_guard`, `-n 2`) | Result |
|---|---|
| M1 suffix scan removed (`texts.append("")`) | killed |
| M2 glued values ignored (`glued = None`) | killed |
| M3 64-argument cap removed | killed |
| M4 configured-launcher cut removed | killed (X-T07) |
| M5 `_wrapper_option` always False | killed |
| M6 wrapper re-split disabled (`split = False`) | survived first; killed by FR2 N1-7 |

### Residuals (fix round 2; README "Fail-closed false blocks")

- N8: `.tmp/$name` with an environment `$name` blocks (safe direction).
- New fail-closed false blocks from the launcher scan: script arguments that read as writes (`bash x.sh rm f`, `bash x.sh "a > b"`); `parallel rm ::: .tmp/x`; more than 64 launcher arguments under a trigger ("nests too deeply"); a PowerShell member access after a closer (`}.$n`) is read as a call.
- Worker N5 breadth: any computed head plus any `GIT_WRITE_WORDS` word (`add`, `rm`, `config`, ...) anywhere in the command blocks.
- Pre-existing, unchanged from HEAD: `timeout -s KILL 5 python x.py` is a process-guard false block; `$(command -v python) -B x.py` is a write-guard block.

## not_run

| Item | Reason |
|---|---|
| Live Claude Code hook run (real PreToolUse/PostToolUseFailure/SessionStart/PreCompact events) | The live `.claude/settings*.json` is out of scope; the PM registers the hooks. Tests drive the scripts with recorded event shapes (R-04 is still an assumption). |
| Linux run | No Linux host. The first Linux run is `agent-workflow-ci.yml` on push. |
| Windows CI leg | Manual dispatch at feature completion (decision 118). |
| `--hypothesis-profile=explore` | Reviewer hunt (decision 130); the derandomized `ci` profile ran. |
| mypy on the tests; the pre-existing `process_guard.py:1033` no-any-return | mypy `--strict` ran once on the 7 new or changed modules; the one remaining error is outside this diff. |
| Residual: the probe checks `bash -c` and PATH length, not the harness Bash wrapper (U2) | A hook cannot call the harness tool. The streak detector is the real catch. |
| Residual: a renamed copy of a launcher (`test_slot.py` name spoof) | Name-based launcher check; documented. |
| Residual: writes inside interpreter code (`python script.py`, short `python -c "open(...)"`) | The guard does not inspect interpreter code (U11). |
| Residual: IG-01/02/03 (nested quotes, `exec(chr(10))`, base64) | ALLOW by the P-13 rule; documented. |
| 8.3 short names on a volume with 8.3 names enabled | No `GetLongPathNameW` call was added (deviation from the Step 0 plan). Paths go through `os.path.realpath`, and the allowlist is a fail-closed check. A short name that does not resolve to an allowlisted directory blocks, as in WG-08/WG-PTH-06. Not run on an 8.3-enabled volume. |
| Residual: `cd dir && cmd rel` scoping (X-W17) | Fails closed (blocks); use absolute targets. |
| F17 tests `test_fix_keeps_the_file_mode`, `test_fix_never_follows_or_replaces_a_symlink` | Skipped on this Windows host (POSIX modes; symlink creation needs a privilege, WinError 1314). They run in the Ubuntu CI job. |
| Fix round 1: full `tools/agent-workflow/tests` suite | Only the changed test files ran (PM instruction); Ubuntu CI is the canonical full run. |
| Fix round 2: full `tools/agent-workflow/tests` suite | Only the changed test files ran; Ubuntu CI is the canonical full run. |
| Fix round 2: N9 test off Windows | `\\?\` paths exist only on Windows; the test skips on the Ubuntu CI. |
| Fix round 2: live hook run of the new launcher rule | The live settings are out of scope; the PM replays the probes. |
| Fix round 1: live SessionStart under Claude Code | The real event shape and the committed config ran in `test_session_start_hook_with_the_real_event_shape`; the live harness event did not. |

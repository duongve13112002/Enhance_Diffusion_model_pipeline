# Agent workflow tools (PM tooling, not product code)

Launcher, guard hooks and measurement scripts for Claude Code CLI workers (decisions 232, 249). The guard ideas were
reimplemented from the evaluation in `.tmp/ecc-research/report.md`; no external code was copied and the external package is not installed.
How to run Claude CLI sessions as subagents, check prompt caching and usage, and run Gemini jobs: [CLAUDE_CLI_SUBAGENTS.md](CLAUDE_CLI_SUBAGENTS.md).
Overview for new developers and agents: [docs/agent-workflow.md](../../docs/agent-workflow.md). Codex jobs: [CODEX_JOBS.md](CODEX_JOBS.md). Hook template: [settings.example.json](settings.example.json). Closed reviews and task files: [tasks/archive/agent-workflow/](../../tasks/archive/agent-workflow/).
Policy lives in [tasks/PM_POLICY.md](../../tasks/PM_POLICY.md); brief rules in [tasks/AGENT_BRIEF_FOOTER.md](../../tasks/AGENT_BRIEF_FOOTER.md).

All scripts derive the project root from their own location (`tools/agent-workflow/` is two levels below it) and keep runtime state
under `<root>/.tmp/` (`pm-state/`, `cli-jobs/`, `agy-work/`). Run them from the canonical checkout: a worktree copy would use the worktree's own `.tmp`
(and has no `.venv`). Nothing here reads or writes `~/.claude` settings or `.secrets/`.

## Tools

| Tool | Purpose | Platform |
|---|---|---|
| `cli_worker.py` | Start, continue (`send`), list (`status`) and `retire` persistent `claude -p` workers; tool allowlist, deny rules, guard hooks, cache TTL | Windows, Linux (`killpg` branch untested) |
| `hooks/process_guard.py` | PreToolUse hook A: blocks stopping processes by name or pattern | stdlib, both |
| `hooks/ctx_nudge.py` | PostToolUse hooks B (context nudge) and D (loop warning); `--role worker\|pm` | stdlib, both |
| `hooks/precompact_snapshot.py` | PM PreCompact hook: replaces the previous snapshot in the continuation note with a new one, including a copy of the note's `## IN-FLIGHT` section | stdlib, both |
| `hooks/session_context.py` | PM SessionStart hook: re-injects the agreements sections of the continuation note, a compact newest-decisions index (`--decisions N`) and reports live documents over their character budget; also injects `## IN-FLIGHT`, unmerged branches and worktrees, pending decisions and the head of `settled.md` within `total_inject_chars` ([Session memory hooks](#session-memory-hooks-decision-353)) | stdlib + git, both |
| `memory_hooks.json` / `memory_hooks_config.py` | Required settings of the session-memory hooks and their validating loader | stdlib, both |
| `decisions_applied.py` | Lint for the `applied:` marker of decision rows | stdlib, both |
| `supervisor_events.py` | `poll`: queues "turn done" events for the PM inbox | stdlib, both |
| `recall.py` | Local full-text recall (`build`, `search`, `build --settled`) over decisions, archives, notes, status, lessons, requirements and an explicit memory directory; privacy filter before storage ([Recall](#recall-local-full-text-search-decision-272)) | stdlib `sqlite3`, both |
| `context_audit.py` | Read-only report of what a worker session loads and what it costs | both |
| `workflow_metrics.py` | Per-worker token, cost, cache-miss and guard metrics from transcripts (evaluation baseline) | both |
| `cache_check.py`, `usage_breakdown.py` | Prompt-cache hit rate and misses; token totals per model (workers vs one PM transcript) | both |
| `purge_tmp.py` | PM disk cleanup: `archive-remove <worktree>...`, `purge-children <dir> <glob>...`, `purge-older <dir> <hours>`; refuses paths outside `<root>/.tmp`, keeps trees that hold a candidate-manifest file; also refuses (and reports) any target that holds a protected directory at any depth (`pm-state`, `pm-archive`, `models`, `.venv`, `runs`, `.secrets`, `cli-jobs`, `agy-work/_results`; a nested `.secrets` or `models` holding only `README.md` is the tracked placeholder and does not count) or that is, contains or lies inside the `cwd` of a busy CLI worker; an unreadable worker registry refuses everything; links and junctions are never followed and are removed as links only; `archive-remove` exits 1 when it refused a target. Never reads a file under `.secrets` | both |
| `test_slot.py` | Machine-wide limiter for test commands (max 4, 2 during GPU jobs; limit in `.tmp/pm-state/test-slots/max`) | both |
| `int_delta_tests.ps1` | Run delta tests of an integration worktree through `test_slot.py` | PowerShell 5.1 or 7 |
| `pm-supervisor.ps1` | One line per agent-job event (Codex, Gemini, Claude) and per CLI-worker event (`dead_launcher`, `stalled`, `finished`); `-Companion` or `$env:CODEX_COMPANION` locates the Codex plugin script | PowerShell |
| `gemini-ws.ps1`, `gemini-launch.ps1` | Build a Gemini workspace from a committed head; validate a one-line prompt before `scripts/agy-runner/invoke-job.ps1` | PowerShell |

Not moved (still `.tmp/pm-scripts`, session-specific or ad hoc): task scripts, review prompts, scout and checker templates, `verify_any.py`. Every tool that also exists there is older in `.tmp/pm-scripts`; use the tracked one.

## Starting workers

```text
python -B tools/agent-workflow/cli_worker.py start --name w1 --model sonnet --effort high --cwd <worktree> \
    --message-file <brief> --cache-ttl 1h --label "TASK a1"        # run with the shell tool's background mode
python -B tools/agent-workflow/cli_worker.py send --name w1 --message-file <msg> [--effort xhigh]
python -B tools/agent-workflow/cli_worker.py status [--all] [--json]
python -B tools/agent-workflow/cli_worker.py retire --name w1 [--force]
```

| `start` flag | Default | Effect |
|---|---|---|
| `--cache-ttl 5m\|1h` | required | `1h` for multi-turn chains or long tool runs; `5m` for one-shot jobs |
| `--process-guard on\|off` | `on` | Hook A |
| `--ctx-nudge T1,T2\|off` | `170000` | Hook B thresholds (strictly ascending token counts); the last one must stay below the window |
| `--autocompact-window N\|off` | `230000` | Auto-compact window of this worker only (100000-1000000), passed as `CLAUDE_CODE_AUTO_COMPACT_WINDOW` in the child environment; `off` leaves Claude Code's own window. See [Context policy](#context-policy) |
| `--loop-warning N` | `5` | Hook D window; `0` disables |
| `--advisor off\|opus\|fable\|sonnet` | `off` | adds `claude --advisor <model>` (decision 266 pilot). Advisor calls read the whole transcript uncached and are billed under the advisor model; the turn's per-model tokens and cost are stored as `last_model_usage` in the registry |
| `--mcp default\|minimal` | `default` | `minimal` adds `--strict-mcp-config` with an empty server list (no MCP tools or instructions; see Evaluation) |

`status` hides retired workers (a note counts them); `--all` lists them and `--json` prints machine-readable rows. A `busy` row reads the tail of the live log (`LOG_TAIL_BYTES`, bounded) for `ctx=`, the log name and its age, and shows whether the launcher process (`launcher=`) and the `claude` child (`worker=`, recorded as `worker_pid` right after it starts) are alive. `send` is refused while either recorded process lives, even when the launcher was killed without its tree; only when both are gone (crash, closed terminal) does it print a WARNING and resume the session. `retire` is refused while the launcher or the worker process lives (stop its tree by PID first); a `busy` entry that recorded no PID cannot be judged and needs `--force` once nothing runs; `start` refuses to reuse a retired name while a process of the old worker lives; a finishing turn writes its result only if the registry entry still has its session id. A launcher that dies on an exception marks the worker `error <ExcType>` instead of leaving it `busy`; a worker name started again after `retire` continues the log numbering, so older logs are never overwritten. The registry is written atomically (temp file plus retried `os.replace`) and the lock file holds its owner's PID: a lock of a live owner is never broken, one of a dead owner is broken at once, one without a readable owner is broken after 30 s (a lock created between the check and the move is put back, and a holder removes only its own lock). Stream logs are split on LF only and lines that are not JSON objects, or have non-numeric usage, are skipped.

Flags are stored in the registry entry (`.tmp/pm-state/cli-workers.json`) and apply to every turn of that worker; `send` never changes them (a changed window can change the cache prefix). The `cwd` must be inside the root.
Developers who want a hand-run worker use the same commands; the registry, logs (`.tmp/cli-jobs/<name>/NNN.jsonl`) and results (`NNN.result.md`) are shared with the PM.
Run tests through the limiter: `python -B tools/agent-workflow/test_slot.py -- <interpreter> -m pytest ...` (footer rule 10).

## Context policy

User decision 2026-10-10: workers compact near 200K tokens, and a nudge at 170K asks them to write their state into the task file first, so compaction loses nothing. Evidence: `.tmp/context-policy/data-report.md` (82 worker sessions; retiring a worker mid-task cost 2.5-5 times more than letting it compact at 120-200K) and `.tmp/context-policy/docs-research.md`.

- **Mechanism:** `CLAUDE_CODE_AUTO_COMPACT_WINDOW=<N>` in that worker's child process only. Verified in the installed binary (`claude` 2.1.296): the string exists and its message says it "takes precedence" over the `autoCompactWindow` setting, so it also beats an ambient value or the user's setting. The documented flag `--autocompact <auto|tokens>` (`claude --help`) was not used because its precedence against the variable is undocumented. Nothing touches `~/.claude`; `/autocompact` (writes user settings) is never run.
- **Default 230000 (assumption until a live run confirms it):** with the user's 400K window the 13 measured auto-compactions fired at 366-384K (offset 16-34K, mean 29K), so compaction fires about 30K below the window; 200K + 30K = 230K. If the offset is proportional rather than constant, the trigger lands elsewhere; read the `context=` figure of the first compacted turn and adjust `DEFAULT_AUTOCOMPACT_WINDOW`.
- **Per-role windows (decision 256, measured 2026-10-11):** the offset is constant (window 180000 compacted at 146-160K, 230000 at 191-202K). Sonnet implementers pass `--autocompact-window 180000` (input-eq per call 22.8K → 15.5K on 300-call tasks); Opus reviewers pass `--autocompact-window off` (at 230000 the delta reviews compacted near their end with no per-call gain). Keep monitoring with `workflow_metrics.py`.
- **Nudge:** one line at 170K naming the configured window, asking for progress, decisions, open findings and the next step in the task file; it says "Nothing was compacted". It no longer advises retiring.
- **Registry:** the value is stored as `autocompact_window` (integer, or `null` for `off`). Workers registered before the flag have no entry and run unchanged; `status` shows `window=unset` for them.
- **Not done (optional item):** a worker PreCompact marker hook. PreCompact cannot add context for the model, and the channel that can (a SessionStart hook for the compact source) is not covered by the research notes; adding it unverified would be a guess. The nudge already puts the state in the task file, which the worker re-reads after the summary.

## Guard hooks

| Hook | Event and matcher | Effect | Log or state |
|---|---|---|---|
| A. Process guard | PreToolUse `Bash\|PowerShell` | Blocks stopping processes by name, image, filter, wildcard, pipeline or command-line match; allows literal numeric PIDs only (`Stop-Process -Id 123`, `taskkill /PID 123`, `kill 123`). Exit 2 with a reason citing footer rule 12 | `.tmp/pm-state/process-guard.log` (JSON lines) |
| B. Context nudge | PostToolUse `*` | One `[ctx-nudge]` line per threshold per session (asks for a task-file checkpoint); never compacts | `.tmp/pm-state/ctx-nudge/<session>.json` |
| B2. PM inbox | PostToolUse `*` (worker role) | Delivers a `cli_worker.py notify` message once as `[pm-message]` (claimed by atomic rename; at most 20,000 characters) | `.tmp/pm-state/inbox/<session>.md` |
| D. Loop warning | PostToolUse `*` | `[loop-warning]` after N identical consecutive tool calls (name and input, ignoring `description`), repeated at each multiple of N; warns only | same state file |

- The hooks run as `python -B -I <script>` (project `.venv`, stdlib only) through `--settings`; `-I` ignores `PYTHONUTF8`, so each hook reads stdin as UTF-8 bytes (BOM tolerated) and a non-object event or `tool_input` passes instead of raising; set `AGENT_WORKFLOW_STATE_DIR` to move their state (used by the tests).
- Hook evidence per session: a worker started in a worktree loads the worktree's own hook settings; a worker whose `cwd` is the canonical checkout also loads `.claude/settings.local.json`, so the process guard can log twice for it (the second entry is harmless). `ctx-nudge/pm-<session>.json` marks the PM role, `ctx-nudge/<session>.json` the worker role.
- Context size comes from the last assistant `usage` in the transcript (Claude Code gives hooks no token count); the transcript is written asynchronously, so the figure can lag by one call.
- Hook output is not echoed in the `stream-json` log, except a block, which appears as a tool result containing `BLOCKED by process_guard`.
- **Rollback:** new workers: `--process-guard off --ctx-nudge off --loop-warning 0 --autocompact-window off`. Everywhere: make `hook_settings()` in `cli_worker.py` return `SETTINGS` unchanged. Workers started before the hooks existed have no `hooks` entry and are unaffected.
- **PM session hooks (user-approved 2026-10-10):** machine-local `.claude/settings.local.json` (git-ignored, absolute `.venv` interpreter path) wires hook A for every interactive session in the canonical checkout, plus a PreCompact hook, `hooks/precompact_snapshot.py` (state directory: `AGENT_WORKFLOW_STATE_DIR`, default `.tmp/pm-state`, like the other hooks), that appends an `AUTO SNAPSHOT` section (trigger, `git status --short --branch`, busy cli workers, Gemini jobs without a result) to `.tmp/pm-state/pm-continuation.md`; sessions recorded as cli workers, and any process with `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` (set only for workers; a worker rooted in the PM checkout loads this hook too), are skipped and the hook always exits 0. The note is read with BOM tolerance and written atomically; if `os.replace` stays blocked (the PM has the note open in an editor) the snapshot is written in place instead. Template: the `hooks` block of `hook_settings()` with `PreCompact` added; rollback: delete the file. **Context nudge and loop warning for the PM (user, 2026-10-10; differs from workers):** copy [settings.example.json](settings.example.json) to `.claude/settings.local.json` and fill the placeholders (`<PROJECT_ROOT>`, `<VENV_PYTHON>`); the snippet below is its context-nudge entry. Add this entry to the `PostToolUse` list of `.claude/settings.local.json` (use your absolute `.venv` interpreter and script path; the PM sets this file, not the repository):

```json
{"matcher": "*", "hooks": [{"type": "command", "timeout": 30,
  "command": "D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe",
  "args": ["-B", "-I", "D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/hooks/ctx_nudge.py",
           "--role", "pm", "--thresholds", "300000,350000", "--loop-window", "4"]}]}
```

`--role pm` changes three things against the worker default: the nudge (300K and 350K; the user's PM setting compacts near 370K, the 400K window minus the measured offset of about 30K, `--compaction-near` overrides the figure named) asks for a rewrite of `.tmp/pm-state/pm-continuation.md` (decisions, running workers and Gemini jobs, pending user questions, next steps) and says the PreCompact hook only appends a mechanical snapshot; the loop warning window is 4 (default when `--loop-window` is omitted) and suggests waiting for the background supervisor or the task notification; the state file is `ctx-nudge/pm-<session>.json`. Both only warn. Verified: a `taskkill /IM` probe in the PM session was blocked; snapshot tested by `tests/test_precompact_snapshot.py`. Not run: a real compaction.
- **Command positions only (WFTOOLS3):** the guard classifies commands, not text. Skipped, only when the **consumer is a known data command** (`DATA_CONSUMERS`: `cat`, `echo`, `printf`, `tee`, `sed` without the `e`/`w` command or flag, `head`, `grep`, `git`, `gh`, `Set-Content`, `Out-File`, ...) or an interpreter (`python*`, `node`, `perl`, `ruby`, ...): bash heredoc and `<<<` bodies, PowerShell here-strings and strings piped on. Also skipped: comments (`#`, `<# #>`), PowerShell here-strings, the quoted arguments of data commands (`echo`, `printf`, `cat`, `sed`, `awk`, `grep`, `rg`, `git`, `python`, `node`, `Write-Output`, `Set-Content`, `Select-String`, ...; see `DATA_HEADS`) and string literals assigned to a variable. Still parsed: a body read by **any other consumer** (a shell, `source`, `.`, `eval`, `xargs`, `awk`, `ssh`, `iex`/`Invoke-Expression`, `powershell -Command -`, `sed -e e`, an unknown command; `cat <<EOF | sh` is code because one reader in the pipeline is), `echo`/`printf`/`Write-Output` arguments piped into a shell or evaluator, `[scriptblock]::Create('...')` and `.InvokeScript('...')` literals, the command after a PowerShell assignment prefix (`$x=Stop-Process ...`, `[int]$x =`, `$env:X=`), `bash -c`, `powershell -Command`, `cmd /c`, `-EncodedCommand`, `iex`, `eval` and `Start-Process ... -ArgumentList '-Command',...` (a heredoc inside such a string is code: `bash -c "$(cat <<'EOF' ...)"` runs its body), `$(...)` and backticks inside double quotes and in unquoted-delimiter heredocs (they execute), and the quoted text of any command that is not a data command. A heredoc without a terminator line is treated as code, not hidden. The three false positives logged on 2026-10-10 (a heredoc writing a test file, a `sed` script plus heredoc, a `python - <<'EOF'` body quoting the method calls) are tracked tests, each with negative twins.
- **Limits (safety net, not a sandbox):** it does not inspect interpreter code (`python -c "os.kill(...)"`, a `python - <<'EOF'` body, `psutil`, scripts run by path; an interpreter body is skipped on purpose, otherwise the logged README-text false positive would return); command text built in a variable and run later (`$s = '...'; iex $s`) is not seen, nor is text produced by another command (`Get-Content f | iex`); wrappers with a value-taking option (`sudo -u root kill x`) are not unwrapped; the method-call patterns (`.Kill()` and its `Terminate` twin, also with a quoted method name) are caught only on `$var`, `$_`, `)`, `]` or `}` receivers, and a method name built at run time is not; PowerShell options are matched by its unique-prefix rule (`-co`, `-en`), cmd's glued `/c"..."` is read, and `Invoke-CimMethod`/`Invoke-WmiMethod` followed by `terminate` in any parameter spelling is blocked; a classifier parse failure, or nesting deeper than 4 levels, blocks when a guarded verb appears anywhere in the raw command (`LOOSE_VERB` covers every verb and method call the classifier blocks, checked by a test over all blocked examples); bad hook input passes. A worker with shell access can always do harm another way. Known open bypass classes (Gemini a2 review, P3, accepted as residuals): `powershell /c` or `/command` slash switches, `% Terminate` / `ForEach-Object -MemberName Terminate` pipelines, and the `iwmi` alias ([REVIEW_GEMINI_A2.md](../../tasks/archive/agent-workflow/REVIEW_GEMINI_A2.md) F-09..F-11); process substitution (`bash <(echo ...)`) is not read; AGENT-WORKFLOW-3 residuals (PM accepted after two review rounds, decision 130; both also allowed by the previous guard): assignments to indexed or keyed targets (`$arr[0] = Stop-Process ...`, `$hash['k'] = ...`) and the fully qualified `[System.Management.Automation.ScriptBlock]::Create(...)` ([REVIEW_GEMINI_WFTOOLS3_A2.md](../../tasks/archive/agent-workflow/REVIEW_GEMINI_WFTOOLS3_A2.md) NF-01, NF-02), plus text built in a variable or produced by another command before `iex` (`$s=...; iex $s`, `Get-Content f | iex`).
- Verified: a live haiku worker through `cli_worker.py` had a name-based kill blocked (nothing was killed) and the model received the reason. Not run: the Linux interpreter branch of `venv_python()` and CI on Ubuntu for these scripts (the repository CI lints and tests `src tests scripts` only).

## Context audit

`python -B -I tools/agent-workflow/context_audit.py [--worker NAME | --log FILE] [--usage-logs N] [--out FILE] [--json]` reads the first `system/init` event and first call of a worker log and reports
measured first-call tokens, loaded plugins, skills, agents, MCP servers and tools, estimated cost per plugin (4 characters per token, an assumption) and plugins with no recorded use.
It changes nothing; turning plugins or connectors off is the user's decision.

## Evaluation method

`workflow_metrics.py` treats one registry worker as one task and reads `.tmp/pm-state/cli-workers.json` plus `.tmp/cli-jobs/*/*.jsonl`.

| Column | Meaning |
|---|---|
| First call | Input + cache read + cache write tokens of the first call (fixed start cost) |
| Input-eq | Sum of input x1 + cache read x0.1 + cache write x2 (`--read-weight`, `--write-weight`) |
| Cost USD | Largest `total_cost_usd` (cumulative per session; checked on a two-turn worker) |
| Resume / call miss, miss write | Calls whose cache read is more than 4096 tokens below the previous context; tokens they rewrote |
| Blocked | Tool results with `BLOCKED by process_guard` (guarded workers only) |
| Would-block, Nudge, Loop | The hook rules replayed on the transcript with the worker's own settings (defaults for unguarded workers), so a baseline shows what the guard would have done |

```text
# baseline: the last 10 completed unguarded workers before the guard
python -B tools/agent-workflow/workflow_metrics.py --guarded no --last 10 --until 2026-10-10T19:07:02 --out .tmp/wfguard/metrics-baseline.md
# comparison: tasks started after the guard
python -B tools/agent-workflow/workflow_metrics.py --since 2026-10-10T19:30:00 --guarded yes
# both groups in one report
python -B tools/agent-workflow/workflow_metrics.py --split 2026-10-10T19:30:00 --last 10
```

`--since` is inclusive and `--until` exclusive on the worker's `created` time; `AGENT_WORKFLOW_ROOT` points the script at another root's data (read-only).
Compare like with like (same model, effort and task kind): tasks differ far more than the hooks do, so use medians and at least 10 workers per group, and treat nudges and loop warnings as behaviour signals, not savings.
Unmeasured: output tokens, wall-clock time, and whether a nudge improved handoff quality (needs review of the handoffs).

Token lever measured: `--mcp minimal` cut the first call of a trivial haiku worker from 34.3K to 32.1K tokens (about 6%; 2K to 6K depending on the plugin and connector inventory that run) and all of Bash, PowerShell, Read, Grep, Write and Edit still worked.
It removes the allowlisted research connectors (Context7, Hugging Face search, Claude Docs read), so use it only for workers that do not need them. The PM decides per profile; the default is unchanged.

## Recall: local full-text search (decision 272)

Two ideas from the claude-mem evaluation (`.tmp/claude-mem-research/report.md`, section 7), re-implemented locally; claude-mem is not installed and no code was copied.

- **Decision index at SessionStart (idea 1).** `hooks/session_context.py --decisions N` (default 8, `0` turns it off, capped at 50, an invalid value falls back to 8) adds the newest N rows of `tasks/DECISIONS_INDEX.md` as `- <id> (<date>): <first 100 characters>` plus the search command. A missing or malformed index file leaves the index out; the agreements and budget lines are unchanged. The default needs no settings change; to change the size add `"--decisions", "12"` to the `SessionStart` entry's `args` in `.claude/settings.local.json` (PM step; [settings.example.json](settings.example.json) is unchanged because the default works without arguments).
- **Search (idea 2).** `python -B -I tools/agent-workflow/recall.py build [--memory-dir DIR] [--db PATH] [--chunk-chars N]` then `recall.py search "<words>" [--limit K]` (all words must occur; hits print as `path:line [kind] excerpt`, ranked by FTS5 bm25). The database is `.tmp/pm-state/recall.sqlite` (rebuildable, git-ignored); a full build of the current tree takes about 3 s, later builds are incremental by file mtime and size.
- **Indexed:** `tasks/DECISIONS_INDEX.md`, `tasks/archive/*.md`, `docs/note/*.md`, `tasks/STATUS.md`, `tasks/LESSONS_LEARNED.md`, `tasks/REQUIREMENTS.md` and `--memory-dir` (never guessed). Chunks are decision rows, R-rows and markdown sections (at most `--chunk-chars`, default 1500). **Limit:** `--memory-dir` must be inside the project root like every other path, so the PM memory directory under `~/.claude/projects/...` cannot be indexed in place; index a project-local copy or the PM decides otherwise (recorded as a pending decision in the task file).
- **Privacy filter (idea 4), before anything is stored:** `<private>...</private>` spans (an unterminated one runs to the end of the file), private-key blocks, `sk-`/`hf_`/`AIza`/`ghp_`/`github_pat_`/`AKIA`/`xox*-` tokens, `Bearer` headers, `api_key|secret|token|password = <12+ characters with a digit>` and long mixed-case high-entropy strings become `[REDACTED]`. The whole file is redacted first with newlines kept (so a span crossing a chunk border cannot leak and line numbers stay true), then each chunk again. A file or chunk whose redaction raises is skipped. Known false positives: long URL paths; known gap: lowercase hex digests and short secrets without a known prefix are kept. Paths are resolved (links and junctions followed) and must stay inside the project root; anything under `.secrets` is refused as a source, memory directory or database location.
- **Storage:** SQLite FTS5 when the interpreter has it (checked: the project `.venv` Python 3.12.10, SQLite 3.49.1); otherwise a plain table with `LIKE` search. A change of storage mode, schema or redactor version rebuilds the database.
- **Not adopted now:** idea 3 (per-call journal hook) would add a hook process to every tool call of every session for a summary the PreCompact snapshot and transcripts already approximate. Idea 5 (quota-aware supervisor): the premise that the quota check already exists is **not true**: `cache_check.py` measures prompt-cache misses and `usage_breakdown.py` token totals per model; neither reads account quota or rate-limit state, and no tool here does. It stays a candidate if the user wants quota-based pausing (needs a verified source for the usage figure first).

## Session memory hooks (decision 353)

Every threshold, size and name is a required field of [memory_hooks.json](memory_hooks.json), validated by `memory_hooks_config.py` (bool, text, out-of-range and unknown-field values are refused). A missing or invalid field switches off only the block that needs it and the SessionStart text says `not configured: <field> (<reason>)`. `total_inject_chars` (committed 9500) is at most 10000, the documented harness cap on hook `additionalContext`, and `inbox_max_chars` is at most 9000 (the same cap minus 1,000 for the nudge and loop lines); both maxima are protocol-bound. Every other validator is a minimum. A missing or broken file never removes the base injection: the agreements, `## IN-FLIGHT` and `## NOW` still arrive (headings and a cut of 8,000 characters fixed in the hook as a safety-bound fail-safe) with a `not configured` line; only the new blocks switch off.

- **IN-FLIGHT (WP-02).** The PM keeps a `## IN-FLIGHT` section in `pm-continuation.md` (running workers and tasks, open user questions, next step). PreCompact copies it, indented, into the snapshot (`inflight_snapshot_chars`; a cut says so); the snapshot's `git status` uses `precompact_git_timeout_seconds` and `precompact_git_status_lines`. PreCompact cannot inject context, so SessionStart injects the section from the note itself (`inject_headings`, `note_inject_chars`, committed 8000 as approved). When the total leaves less room than `note_inject_chars` a `configuration problems` line says so; lower blocks are dropped first and a cut of the note is named.
- **Branches and worktrees (WP-07).** SessionStart runs read-only `git branch --no-merged <batch_branch>` and `git worktree list --porcelain` (shared deadline `git_timeout_seconds`, `GIT_OPTIONAL_LOCKS=0`, at most `max_branch_lines` and `max_worktree_lines` lines, then `... N more`; worktrees on an unmerged branch come first, then the rest with the last registered first). A timeout, a missing git or an unknown branch prints `unavailable (reason)`. Options checked on git 2.55.0.windows.3.
- **Settled index (WP-09, WP-10).** `recall.py build --settled` writes `.tmp/pm-state/settled.md` from the decision index and its numbered archives: `keywords | decision | first words of the rule`, newest first, rows replaced by a later row are dropped (only `replaces|supersedes|amends [decision] N` whose id list ends the clause with `.`, `,`, `;`, `:`, `(` or the end of the cell counts, so "replaces 2 flaky tests" removes nothing; `188` never names `188a` or `188b`), a partial `N(k)` reference annotated, redacted, at most `settled_max_chars`. SessionStart injects its first `settled_head_chars`. The newest decisions index follows `decisions_default`, `decisions_max` and `decision_text_chars` (`--decisions N` is capped by `decisions_max`). Limit: the line is the start of the rule, so some rows open with boilerplate; use `recall.py search` for detail.
- **Budget.** Blocks are added in priority order (note, configuration problems, pending decisions, branches and worktrees, settled head, newest decisions, document budgets); a block that does not fit is cut with `[cut: ...]` or named as `[not injected: ...]`, and the note is never cut by a lower block. Email-like text becomes `[email]`.
- **Applied marker (WP-15).** From `applied_from_decision` on, a decision row ends a cell with exactly one marker, `applied: <path>[, <path>]` or `applied: pending` (`**applied:**` is accepted). Paths are relative, existing files inside the repository: a second marker, a placeholder (`none`, `todo`, `n/a`), an absolute, drive or `..` path or a missing file is an error. `python -B -I tools/agent-workflow/decisions_applied.py check [--index P] [--config P] [--root P]` exits 1 for a missing, malformed or unresolved marker and 2 for an unconfigured field; SessionStart lists the `pending` ids (`pending_rows_max`) and counts bad rows. The markers are filled by the PM.
- **Turn events for the PM (WP-12).** `supervisor_events.py poll` compares `cli-workers.json` with `supervisor-events.json` and appends `- HH:MM [Step 0 ready / ]turn done: <worker> <task> (turn N)` (`Step 0 ready` when `turns` is 1; `turn ended with error: ...` for an `error` status) to `.tmp/pm-state/inbox/pm.events.md`, bounded by `inbox_max_chars` (at most 9000). `ctx_nudge.py --role pm` delivers the file once, prefixed `[supervisor-event]` and cut at 9000 characters (`PM_EVENTS_MAX_CHARS`, equal to the config maximum); `--role worker` ignores it. The first poll is a baseline. A turn that began and ended between two polls is detected by the registry `turns` counter (idle and `turns` grew; a new or restarted idle worker with `turns` >= 1 also counts). Delivery is at-most-once on the hook side (a claimed file is deleted even if the call fails) and a full inbox drops the oldest new events with a one-line count. Supervisor wiring: add `try { & $Python -B -I (Join-Path $root 'tools/agent-workflow/supervisor_events.py') poll | Out-Null } catch {}` as the first line of `Check-Cli` (one supervisor only).

Tests: `tests/unit/test_r3_memory_hooks_session.py` and `tests/unit/test_r3_memory_hooks_tools.py`; not run: a live compaction and the supervisor wiring.

## Tests

`python -B <slot limiter> -- <venv python> -m pytest -q -n 2 -p no:cacheprovider --basetemp <dir> tools/agent-workflow/tests` (see `tests/` for the current count: guard classifier and hook exit codes, nudge and loop rules, context audit, command building, metrics).
Lint and types: `ruff format --check tools/agent-workflow`, `ruff check tools/agent-workflow` (local `ruff.toml` extends the project rules without the line-length rule) and `mypy` on the scripts. Not part of CI.

## Supervisor

`pm-supervisor.ps1 [-MaxMinutes 25] [-PollSeconds 60] [-StallMinutes 30] [-CliStallMinutes 60] [-ExitOnEvent] [-Python <path>] [-Companion <path>]` prints one line per event and exits 0 when `-MaxMinutes` elapsed or, with `-ExitOnEvent`, after the first event. Agent jobs come from `.tmp/pm-state/agents.json`; CLI workers come from `cli_worker.py status --all --json`, run through the project `.venv` interpreter (`-Python` overrides it) with a 45 s bound. Events: `dead_launcher` (busy, launcher process gone), `stalled` (busy, log idle for `-CliStallMinutes`; `0` disables), `finished` (busy to idle or error). A persistent fault (`cli_watch_unavailable`, `cli_status_timeout`, `cli_status_failed`, `cli_status_unreadable`) is reported once, not every poll. Tests need PowerShell (`tests/test_pm_supervisor.py` skips without it).

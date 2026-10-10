# Agent workflow tools (PM tooling, not product code)

Launcher, guard hooks and measurement scripts for Claude Code CLI workers (decisions 232, 249). The guard ideas were
reimplemented from the evaluation in `.tmp/ecc-research/report.md`; no external code was copied and the external package is not installed.
How to run Claude CLI sessions as subagents, check prompt caching and usage, and run Gemini jobs: [CLAUDE_CLI_SUBAGENTS.md](CLAUDE_CLI_SUBAGENTS.md).
Policy lives in [tasks/PM_POLICY.md](../../tasks/PM_POLICY.md); brief rules in [tasks/AGENT_BRIEF_FOOTER.md](../../tasks/AGENT_BRIEF_FOOTER.md).

All scripts derive the project root from their own location (`tools/agent-workflow/` is two levels below it) and keep runtime state
under `<root>/.tmp/` (`pm-state/`, `cli-jobs/`, `agy-work/`). Run them from the canonical checkout: a worktree copy would use the worktree's own `.tmp`
(and has no `.venv`). Nothing here reads or writes `~/.claude` settings or `.secrets/`.

## Tools

| Tool | Purpose | Platform |
|---|---|---|
| `cli_worker.py` | Start, continue (`send`), list (`status`) and `retire` persistent `claude -p` workers; tool allowlist, deny rules, guard hooks, cache TTL | Windows, Linux (`killpg` branch untested) |
| `hooks/process_guard.py` | PreToolUse hook A: blocks stopping processes by name or pattern | stdlib, both |
| `hooks/ctx_nudge.py` | PostToolUse hooks B (context nudge) and D (loop warning) | stdlib, both |
| `hooks/precompact_snapshot.py` | PM PreCompact hook: appends a state snapshot to the continuation note | stdlib, both |
| `context_audit.py` | Read-only report of what a worker session loads and what it costs | both |
| `workflow_metrics.py` | Per-worker token, cost, cache-miss and guard metrics from transcripts (evaluation baseline) | both |
| `cache_check.py`, `usage_breakdown.py` | Prompt-cache hit rate and misses; token totals per model (workers vs one PM transcript) | both |
| `test_slot.py` | Machine-wide limiter for test commands (max 4, 2 during GPU jobs; limit in `.tmp/pm-state/test-slots/max`) | both |
| `int_delta_tests.ps1` | Run delta tests of an integration worktree through `test_slot.py` | PowerShell 5.1 or 7 |
| `pm-supervisor.ps1` | One line per agent-job event (Codex, Gemini, Claude); `-Companion` or `$env:CODEX_COMPANION` locates the Codex plugin script | PowerShell |
| `gemini-ws.ps1`, `gemini-launch.ps1` | Build a Gemini workspace from a committed head; validate a one-line prompt before `scripts/agy-runner/invoke-job.ps1` | PowerShell |

Not moved (still `.tmp/pm-scripts`, session-specific or ad hoc): task scripts, review prompts, scout and checker templates, `verify_any.py`.

## Starting workers

```text
python -B tools/agent-workflow/cli_worker.py start --name w1 --model sonnet --effort high --cwd <worktree> \
    --message-file <brief> --cache-ttl 1h --label "TASK a1"        # run with the shell tool's background mode
python -B tools/agent-workflow/cli_worker.py send --name w1 --message-file <msg> [--effort xhigh]
python -B tools/agent-workflow/cli_worker.py status
python -B tools/agent-workflow/cli_worker.py retire --name w1
```

| `start` flag | Default | Effect |
|---|---|---|
| `--cache-ttl 5m\|1h` | required | `1h` for multi-turn chains or long tool runs; `5m` for one-shot jobs |
| `--process-guard on\|off` | `on` | Hook A |
| `--ctx-nudge T1,T2\|off` | `120000,150000` | Hook B thresholds (strictly ascending token counts) |
| `--loop-warning N` | `5` | Hook D window; `0` disables |
| `--mcp default\|minimal` | `default` | `minimal` adds `--strict-mcp-config` with an empty server list (no MCP tools or instructions; see Evaluation) |

Flags are stored in the registry entry (`.tmp/pm-state/cli-workers.json`) and apply to every turn of that worker. The `cwd` must be inside the root.
Developers who want a hand-run worker use the same commands; the registry, logs (`.tmp/cli-jobs/<name>/NNN.jsonl`) and results (`NNN.result.md`) are shared with the PM.
Run tests through the limiter: `python -B tools/agent-workflow/test_slot.py -- <interpreter> -m pytest ...` (footer rule 10).

## Guard hooks

| Hook | Event and matcher | Effect | Log or state |
|---|---|---|---|
| A. Process guard | PreToolUse `Bash\|PowerShell` | Blocks stopping processes by name, image, filter, wildcard, pipeline or command-line match; allows literal numeric PIDs only (`Stop-Process -Id 123`, `taskkill /PID 123`, `kill 123`). Exit 2 with a reason citing footer rule 12 | `.tmp/pm-state/process-guard.log` (JSON lines) |
| B. Context nudge | PostToolUse `*` | One `[ctx-nudge]` line per threshold per session; never compacts | `.tmp/pm-state/ctx-nudge/<session>.json` |
| D. Loop warning | PostToolUse `*` | `[loop-warning]` after N identical consecutive tool calls (name and input, ignoring `description`), repeated at each multiple of N; warns only | same state file |

- The hooks run as `python -B -I <script>` (project `.venv`, stdlib only) through `--settings`; set `AGENT_WORKFLOW_STATE_DIR` to move their state (used by the tests).
- Context size comes from the last assistant `usage` in the transcript (Claude Code gives hooks no token count); the transcript is written asynchronously, so the figure can lag by one call.
- Hook output is not echoed in the `stream-json` log, except a block, which appears as a tool result containing `BLOCKED by process_guard`.
- **Rollback:** new workers: `--process-guard off --ctx-nudge off --loop-warning 0`. Everywhere: make `hook_settings()` in `cli_worker.py` return `SETTINGS` unchanged. Workers started before the hooks existed have no `hooks` entry and are unaffected.
- **PM session hooks (user-approved 2026-10-10):** machine-local `.claude/settings.local.json` (git-ignored, absolute `.venv` interpreter path) wires hook A for every interactive session in the canonical checkout, plus a PreCompact hook, `hooks/precompact_snapshot.py`, that appends an `AUTO SNAPSHOT` section (trigger, `git status --short --branch`, busy cli workers, Gemini jobs without a result) to `.tmp/pm-state/pm-continuation.md`; sessions recorded as cli workers are skipped and the hook always exits 0. Template: the `hooks` block of `hook_settings()` with `PreCompact` added; rollback: delete the file. Verified: a `taskkill /IM` probe in the PM session was blocked; snapshot tested by `tests/test_precompact_snapshot.py`. Not run: a real compaction.
- **Limits (safety net, not a sandbox):** it does not inspect interpreter code (`python -c "os.kill(...)"`, `psutil`, scripts run by path); a line starting with the bare word `kill` followed by a non-number is blocked even inside a heredoc (write prose with the Write tool); wrappers with a value-taking option (`sudo -u root kill x`) are not unwrapped; `.Kill()`/`.Terminate()` (also with a quoted method name) is caught only on `$var`, `$_`, `)`, `]` or `}` receivers, and a method name built at run time is not; PowerShell options are matched by its unique-prefix rule (`-co`, `-en`), cmd's glued `/c"..."` is read, and `Invoke-CimMethod`/`Invoke-WmiMethod` followed by `terminate` in any parameter spelling is blocked; a classifier parse failure blocks only when a guarded verb appears; bad hook input passes. A worker with shell access can always do harm another way. Known open bypass classes (Gemini a2 review, P3, accepted as residuals): `powershell /c` or `/command` slash switches, `% Terminate` / `ForEach-Object -MemberName Terminate` pipelines, and the `iwmi` alias (`REVIEW_GEMINI_A2.md` F-09..F-11).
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

## Tests

`python -B <slot limiter> -- <venv python> -m pytest -q -n 2 -p no:cacheprovider --basetemp <dir> tools/agent-workflow/tests` (see `tests/` for the current count: guard classifier and hook exit codes, nudge and loop rules, context audit, command building, metrics).
Lint and types: `ruff format --check tools/agent-workflow`, `ruff check tools/agent-workflow` (local `ruff.toml` extends the project rules without the line-length rule) and `mypy` on the scripts. Not part of CI.

# Agent workflow overview

For a new developer or agent; facts live in their owner files, this page maps and links (decision 165).
Rules: [CLAUDE.md section 13](../CLAUDE.md#13-project-management-and-multi-agent-policy). Dispatch: [PM_POLICY](../tasks/PM_POLICY.md). Integration: [PM_WORKFLOW_RULES](../tasks/PM_WORKFLOW_RULES.md).

## Roles

| Role | Who | Owner file |
|---|---|---|
| PM | The primary agent: plans, briefs, dispatches, integrates, commits | [PM_POLICY](../tasks/PM_POLICY.md) |
| Claude CLI workers | Haiku, Sonnet, Opus 5.5 and Fable 5.1 as persistent `claude -p` sessions | [CLAUDE_CLI_SUBAGENTS](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md) |
| Codex workers | GPT-6 Luna, GPT-6.1 Sol, GPT-6 Astra | [CODEX_JOBS](../tools/agent-workflow/CODEX_JOBS.md) |
| Gemini via agy | Gemini 3.8 Flash high: pre-mortems, reviews, easy/medium work that is not high-risk | PM_POLICY "Gemini through Antigravity" |

**Find past decisions first:** search decisions, lessons, notes, status and requirements with `<.venv python> -B -I tools/agent-workflow/recall.py build`, then `recall.py search "<words>"` ([usage](../tools/agent-workflow/README.md#recall-local-full-text-search-decision-272)); settled points are never re-asked (decision 299e).

Tiers, attempt budgets and review routing: PM_POLICY. Every brief ends with [AGENT_BRIEF_FOOTER](../tasks/AGENT_BRIEF_FOOTER.md) and uses [AGENT_TASK_TEMPLATE](../tasks/AGENT_TASK_TEMPLATE.md).

## Lifecycle (decision 336, tasks briefed after it)

```mermaid
flowchart LR
    B[Brief] --> S[Step 0, stop] --> P[Plan read] --> I[Build step by step]
    I --> V[Fresh verifier]
    V -->|fail: fix round| I
    V -->|cap reached| Q[PM asks user one question: BLOCKED]
    V -->|pass| D[Delivery, PM merge, CI, cleanup]
```

| Step | What happens | Rule source |
|---|---|---|
| 1. Brief | Goal, done check, scope, run limit, `trivial` flag; footer appended | [template header](../tasks/AGENT_TASK_TEMPLATE.md), [footer](../tasks/AGENT_BRIEF_FOOTER.md), CLAUDE.md sections 3, 5, 13 |
| 2. Step 0 | Unknowns, at most 5 ranked questions, plan with finish checks; file-changing tasks stop, read-only roles continue | [template Step 0](../tasks/AGENT_TASK_TEMPLATE.md) |
| 3. Plan read | PM reads every plan; the user reads plans touching product semantics, edit permissions or spend | [PM_WORKFLOW_RULES](../tasks/PM_WORKFLOW_RULES.md) |
| 4. Build | One step at a time inside scope, two-line summary per step; pre-mortem first for high-risk work (decision 130) | template, CLAUDE.md section 13 |
| 5. Verify | A fresh agent that never saw the build: single-pass review, then delta re-reviews (decision 112) | CLAUDE.md section 13, [PM_POLICY](../tasks/PM_POLICY.md) |
| 6. Fix rounds | Capped; then the PM asks the user one question | PM_WORKFLOW_RULES (definition and count) |
| 7. Delivery | Output, plan, verifier report, `not_run`; PM merges, CI runs, `.tmp` and worktrees are cleaned (decision 109) | CLAUDE.md sections 6, 13 |

## Tool map

| Tool | Location | Does |
|---|---|---|
| `cli_worker.py` | `tools/agent-workflow/` | Starts, continues, lists and retires Claude CLI workers |
| `test_slot.py` | `tools/agent-workflow/` | Machine-wide test limiter |
| `pm-supervisor.ps1` | `tools/agent-workflow/` | One event line per worker or Gemini job |
| `gemini-ws.ps1`, `gemini-launch.ps1` | `tools/agent-workflow/` | Build a Gemini workspace; launch a validated one-line prompt |
| `scripts/agy-runner/` | `scripts/` | Restricted-account runner for Gemini jobs |
| `purge_tmp.py` | `tools/agent-workflow/` | Safe cleanup under `.tmp/` |
| `workflow_metrics.py`, `cache_check.py`, `usage_breakdown.py`, `context_audit.py` | `tools/agent-workflow/` | Token, cost and cache measurements |
| Hooks | `tools/agent-workflow/hooks/` | Guards below; [settings template](../tools/agent-workflow/settings.example.json) |
| Agent and skill definitions | `.claude/agents/`, `.claude/skills/` | Worker profiles; `config-audit`, `gpu-live-run`, `handoff-report` |
| Doc budgets | `tools/agent-workflow/doc_budgets.json` | Character limits checked at session start |

Flags and rollback: [tools README](../tools/agent-workflow/README.md).

## Guard hooks

ECC and claude-mem ideas re-implemented with the standard library; **neither installed** ([details](../tools/agent-workflow/README.md#guard-hooks)).

| Hook | Effect |
|---|---|
| `process_guard.py` (PreToolUse) | Blocks process kills by name or pattern; literal PIDs pass |
| `tool_guard.py` (PreToolUse) | Shell writes only below `.tmp/`, `runs/`; worker Git read-only (merge jobs: merge, add); pytest via `test_slot.py`; no multi-line interpreter code; read-router warnings |
| `tool_monitor.py` (PostToolUse, Failure) | Harness-error streak: `[tool-broken]`; `[ps-error-hidden]`, `[eol-warning]` |
| `tool_health.py` (SessionStart) | Bash probe; `reset <Tool>` |
| `worker_progress.py` (worker PreCompact) | Task-file progress block |
| `ctx_nudge.py` (PostToolUse) | Token nudge, loop warning; worker turn-done events to the PM |
| `precompact_snapshot.py` (PreCompact) | Snapshot (with `## IN-FLIGHT`) in the PM continuation note |
| `session_context.py` (SessionStart) | Re-injects agreements, `## IN-FLIGHT`, unmerged branches, pending and settled decisions; documents over budget |

`eol_check.py`: line-ending lint (also CI). A safety net, not a sandbox (decisions 352-354, [tool audit](note/R3-tool-audit.md)).

## Hard rules

- Agents never run `set-pin` and never approve knowledge records or run `decide` or a non-dry-run `set-concept-labels` (decisions 267, 438); only the user does.
- Agents never open, list, copy or print `.secrets/` (footer rule 2).
- Agents never bypass permissions: no `--dangerously-skip-permissions`, no `bypassPermissions` ([CLAUDE_CLI_SUBAGENTS section 6](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md#6-safety-rules)).
- Agents do not commit or push; the PM does. Nothing leaves the project root.
- Workflow improvements are pushed to GitHub for other developers and agents (decision 272).

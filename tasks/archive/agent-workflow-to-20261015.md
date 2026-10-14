# Agent workflow overview

For a new developer or agent. Each fact is owned elsewhere; this page maps and links (token economy, decision 165).
Rules: [CLAUDE.md section 13](../CLAUDE.md#13-project-management-and-multi-agent-policy). Dispatch: [PM_POLICY](../tasks/PM_POLICY.md). Integration: [PM_WORKFLOW_RULES](../tasks/PM_WORKFLOW_RULES.md).

## Roles

| Role | Who | Owner file |
|---|---|---|
| PM | The primary agent: plans, briefs, dispatches, integrates, commits | [PM_POLICY](../tasks/PM_POLICY.md) |
| Claude CLI workers | Haiku 5.5, Sonnet 5.5, Opus 5.5, Fable 5.1 as persistent `claude -p` sessions (agents in `.claude/agents/`) | [CLAUDE_CLI_SUBAGENTS](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md) |
| Codex workers | GPT-6 Luna, GPT-6.1 Sol, GPT-6 Astra | [CODEX_JOBS](../tools/agent-workflow/CODEX_JOBS.md) |
| Gemini via agy | Gemini 3.8 Flash high: pre-mortems, reviews, easy/medium work, never high-risk implementation | PM_POLICY "Gemini through Antigravity" |

**Find past decisions first:** devs, agents and the PM search decisions, lessons, notes, status and requirements with `<.venv python> -B -I tools/agent-workflow/recall.py build`, then `recall.py search "<words>"` ([usage](../tools/agent-workflow/README.md#recall-local-full-text-search-decision-272)); settled points are never re-asked (decision 299e).

Tiers, attempt budgets and review routing: PM_POLICY. Every brief ends with [AGENT_BRIEF_FOOTER](../tasks/AGENT_BRIEF_FOOTER.md) and uses [AGENT_TASK_TEMPLATE](../tasks/AGENT_TASK_TEMPLATE.md).

## Lifecycle

```mermaid
flowchart LR
    B[Brief + footer] --> P[Pre-mortem, high-risk only]
    P --> I[Implement in worktree]
    B --> I
    I --> R[Single-pass review]
    R -->|P0-P2 findings| F[Fix full list once]
    F --> D[Delta re-review]
    D -->|more findings| F
    R -->|clean| M[PM merge]
    D -->|clean| M
    M --> C[CI on push]
    C --> X[Cleanup .tmp and worktree]
```

| Step | Rule source |
|---|---|
| Brief | Requirement IDs, Configuration impact, Research required before code; CLAUDE.md sections 3, 5, 13 |
| Pre-mortem | Bug-class discipline (decision 130): fresh other-family agent catalogues attack classes |
| Implement | Own worktree, project `.venv`, footer rules 1-14 |
| Single-pass review | One review lists all findings with a coverage table (decision 112) |
| Delta re-review | Only the listed findings and the changed lines |
| Merge, CI | PM only; Ubuntu CI is the canonical full suite (PM_WORKFLOW_RULES) |
| Cleanup | Agents remove their `.tmp/` trees (decision 109); the PM removes integrated worktrees via `purge_tmp.py` |

## Tool map

| Tool | Location | Does |
|---|---|---|
| `cli_worker.py` | `tools/agent-workflow/` | Starts, continues, lists and retires Claude CLI workers |
| `test_slot.py` | `tools/agent-workflow/` | Machine-wide limiter for test commands |
| `pm-supervisor.ps1` | `tools/agent-workflow/` | One event line per Codex, Gemini or CLI-worker job |
| `gemini-ws.ps1`, `gemini-launch.ps1` | `tools/agent-workflow/` | Build a Gemini workspace; launch a validated one-line prompt |
| `scripts/agy-runner/` | `scripts/` | Restricted-account runner for Gemini implementation jobs |
| `purge_tmp.py` | `tools/agent-workflow/` | Safe cleanup under `.tmp/` |
| `workflow_metrics.py`, `cache_check.py`, `usage_breakdown.py`, `context_audit.py` | `tools/agent-workflow/` | Token, cost and cache measurements |
| Hooks | `tools/agent-workflow/hooks/` | Guards below; template [settings.example.json](../tools/agent-workflow/settings.example.json) |
| Agent and skill definitions | `.claude/agents/`, `.claude/skills/` | Worker profiles; `config-audit`, `gpu-live-run`, `handoff-report` |
| Doc budgets | `tools/agent-workflow/doc_budgets.json` | Character limits checked at session start |

Full flag tables and rollback: [tools README](../tools/agent-workflow/README.md).

## Guard hooks

The ideas come from an evaluation of ECC (everything-claude-code) and claude-mem. **Neither is installed**; the hooks were re-implemented here with the standard library and no copied code ([tools README](../tools/agent-workflow/README.md#guard-hooks)).

| Hook | Effect |
|---|---|
| `process_guard.py` (PreToolUse) | Blocks stopping processes by name or pattern; literal PIDs pass |
| `ctx_nudge.py` (PostToolUse) | Context nudge at token thresholds and loop warning on repeated identical calls; warns only |
| `precompact_snapshot.py` (PreCompact) | Appends a mechanical snapshot to the PM continuation note |
| `session_context.py` (SessionStart) | Re-injects the user agreements and reports documents over budget |

They are a safety net, not a sandbox.

## Hard rules

- Agents never run `set-pin` and never approve knowledge records or run `decide` (decision 267); only the user does.
- Agents never open, list, copy or print `.secrets/` (footer rule 2).
- Agents never bypass permissions: no `--dangerously-skip-permissions`, no `bypassPermissions` ([CLAUDE_CLI_SUBAGENTS section 6](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md#6-safety-rules)).
- Agents do not commit or push; the PM does. Nothing leaves the project root.
- Improvements to this workflow are pushed to GitHub so other developers and agents see them (decision 272).

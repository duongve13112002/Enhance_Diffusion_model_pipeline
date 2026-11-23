# Agent workflow overview

For a new developer or agent; facts live in their owner files, this page maps and links (decision 165).
Rules: [CLAUDE.md section 13](../CLAUDE.md#13-project-management-and-multi-agent-policy). Dispatch: [PM_POLICY](../tasks/PM_POLICY.md). Integration: [PM_WORKFLOW_RULES](../tasks/PM_WORKFLOW_RULES.md).

## Roles

| Role | Who | Owner file |
|---|---|---|
| PM | The primary agent: plans, briefs, dispatches, integrates, commits | [PM_POLICY](../tasks/PM_POLICY.md) |
| Claude CLI workers | Haiku, Sonnet, Opus 5.5 and Fable 5.1 as persistent `claude -p` sessions | [CLAUDE_CLI_SUBAGENTS](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md) |
| Codex workers | `cli_worker.py --backend codex`, roles `codex-*` (596, 612) | [CODEX_JOBS](../tools/agent-workflow/CODEX_JOBS.md) |
| Gemini via agy | [Windows worker candidate](note/R3-agy-parity.md); Linux unsupported | PM_POLICY |

**Find past decisions first:** `recall.py build`, then `recall.py search "<words>"` ([usage](../tools/agent-workflow/README.md#recall-local-full-text-search-decision-272)); settled points are never re-asked (decision 299e).

Tiers, attempts, review routing: PM_POLICY. Every brief ends with [AGENT_BRIEF_FOOTER](../tasks/AGENT_BRIEF_FOOTER.md) and uses [AGENT_TASK_TEMPLATE](../tasks/AGENT_TASK_TEMPLATE.md).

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

## Tools

All tools incl. `decisions_archive.py`, flags, rollback: [tools README](../tools/agent-workflow/README.md#tools). Also `scripts/agy-runner/` (Gemini runner), `.claude/agents/`, `.claude/skills/` (`config-audit`, `gpu-live-run`, `handoff-report`) and `doc_budgets.json`.

## Orchestration flow (decisions 500-510)

Full rules: [.agents/ORCHESTRATION.md](../.agents/ORCHESTRATION.md). Mode `DELEGATE`: the PM delegates; state in `.agents/registry.json`, log `.agents/log.md`.

- **Reuse:** a warm agent inside its cache TTL (dev 1 h, QA 5 min) gets the next task before a new one starts; at most 5 busy per project (613); retire with `cli_worker.py retire --name <w> --purge-transcript`.
- **Worker limits:** `worker_profiles.json` (`--profile`), `--mcp minimal`, `TOOLS` / `DENIED_TOOLS` in `cli_worker.py`; no per-turn cost or time cap (510).
- **Review:** freeze a commit; Gemini first through a review workspace (`gemini-ws.ps1`, `-Sanitize` for path-lint-safe notes), otherwise Sonnet; high-risk work gets a pre-mortem and 2 reviewers; re-reviews cover the delta only.
- **Push:** the PM push guard needs a clean `prepush_lint` marker for the HEAD ([`prepush_mark.py`](../tools/agent-workflow/README.md#tools)).
- **After a reboot:** (1) CI visibility, (2) the supervisor, (3) `cli_worker.py status`, then `send` (a recorded PID counts only with the same creation time; `--pid-checked` after a manual check), (4) relaunch Gemini jobs.
- **GPU peers:** other Claude sessions on this machine share the GPU. Run `nvidia-smi`, post a start and a free message, never kill another session's job ([PLATFORM_GPU_RULES](../tasks/PLATFORM_GPU_RULES.md)).

- **Memory gates:** [rules, lint, gate, audit](../tools/agent-workflow/README.md#memory-gates-t-mem-2026-10-29).
- **Run gate (S08, S25):** a GPU driver refuses to start while an earlier job lacks its `pm_verdict.py` record ([gate](../scripts/r3_e2e/README.md#pre-run-verdict-gate-previous_job_gatepy-pm_verdictpy-t-audit-gates-g2-r-261-r-028)). **Question guard** (S03, S06): [README](../tools/agent-workflow/README.md#question-guard-t-audit-gates-g4).

## Guard hooks

ECC and claude-mem ideas re-implemented with the standard library; **neither installed**.

Hook table, events and registration: [tools README](../tools/agent-workflow/README.md#guard-hooks). Shell writes only below `.tmp/`, `runs/`; worker Git is read-only; pytest only through `test_slot.py`.

`eol_check.py`: line-ending lint (also CI). A safety net, not a sandbox (decisions 352-354, [tool audit](note/R3-tool-audit.md)).

## Hard rules

- Agents never run `set-pin` and never approve knowledge records or run `decide` or a non-dry-run `set-concept-labels` (decisions 267, 438); only the user does.
- Agents never open, list, copy or print `.secrets/` (footer rule 2).
- Agents never bypass permissions: no `--dangerously-skip-permissions` or `bypassPermissions` ([safety rules](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md#6-safety-rules)).
- Agents do not commit or push; the PM does. Nothing leaves the project root.
- Workflow improvements are pushed to GitHub for other developers and agents (decision 272).

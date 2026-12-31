> OUTDATED (audit 2026-12-31, decision 1229): describes an earlier worker setup and is NOT in force; kept in place only because tests, tools or documents still read this path. Rules in force: AGENTS.md, tasks/PM_POLICY.md, .agents/ORCHESTRATION.md.

# Agent workflow overview

For a new developer or agent; facts live in their owner files, this page maps and links (decision 165).
Rules: [CLAUDE.md section 13](../CLAUDE.md#13-project-management-and-multi-agent-policy). Dispatch: [PM_POLICY](../tasks/PM_POLICY.md). Integration: [PM_WORKFLOW_RULES](../tasks/PM_WORKFLOW_RULES.md).

## Current roles

Decision 1026 retains [CLI and cross-agent support](../tasks/PM_POLICY.md). The user selected native Codex for the current work.

| Role | Who | Owner file |
|---|---|---|
| PM | The primary agent: plans, briefs, dispatches, integrates, commits | [PM_POLICY](../tasks/PM_POLICY.md) |
| Native Codex workers | Model and effort chosen by task, separate fresh reviewer | [Codex jobs](../tools/agent-workflow/CODEX_JOBS.md) |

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
| 2. Step 0 | Unknowns (at most 5 ranked questions), plan with finish checks; large changes stop, other tasks continue (878) | [template Step 0](../tasks/AGENT_TASK_TEMPLATE.md) |
| 3. Plan read | PM reads every plan; the user reads plans touching product semantics, edit permissions or spend | [PM_WORKFLOW_RULES](../tasks/PM_WORKFLOW_RULES.md) |
| 4. Build | One step at a time in scope, two-line summary each; implementer lists risks first for high-risk tasks (130) | template, CLAUDE.md section 13 |
| 5. Verify | A fresh agent that never saw the build: single-pass review, then delta re-reviews (decision 112) | CLAUDE.md section 13, [PM_POLICY](../tasks/PM_POLICY.md) |
| 6. Fix rounds | Capped; then the PM asks the user one question | PM_WORKFLOW_RULES (definition and count) |
| 7. Delivery | Output, plan, verifier report, `not_run`; PM merges, CI runs, `.tmp` and worktrees are cleaned (decision 109) | CLAUDE.md sections 6, 13 |

## Tools

See [tools README](../tools/agent-workflow/README.md#tools) for command references. Native Codex assignments use the project skills in `.agents/skills/`.

## Orchestration flow (1021–1022)

- [Orchestration](../.agents/ORCHESTRATION.md) covers native Codex, reuse and cleanup. The PM tracks work in `.tmp/pm-state/task-tracker.md` and the continuation note.
- The PM selects model and effort by task, inspects evidence and assigns a fresh independent Codex reviewer. Follow [PM_POLICY](../tasks/PM_POLICY.md) for escalation and quotas.
- The PM push guard needs a clean `prepush_lint` marker for HEAD ([prepush_mark.py](../tools/agent-workflow/README.md#tools)).
- Shared laptop GPU work follows [S07](../tasks/USER_STANDING_RULES.md). Check availability and notify the two peer PMs when starting and releasing the GPU.

- **Memory gates:** [rules, lint, gate, audit](../tools/agent-workflow/README.md#memory-gates-t-mem-2026-10-29).
- **Run gate (S08, S25):** a GPU driver refuses to start while an earlier job lacks its `pm_verdict.py` record or sent 0 references with no allowed reason and no `pm-resolution.json` (728) ([gate](../scripts/r3_e2e/README.md#pre-run-verdict-gate-previous_job_gatepy-pm_verdictpy-t-audit-gates-g2-r-261-r-028)). **Question guard** (S03, S06): [README](../tools/agent-workflow/README.md#question-guard-t-audit-gates-g4).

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

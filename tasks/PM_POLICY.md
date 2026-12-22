# PM dispatch policy

Updated 2026-12-19. [Decisions 1021–1022 and 1026](DECISIONS_INDEX.md) govern all project assignments until the user changes them. [Previous policy](archive/PM_POLICY-before-1022.md) is historical.

## Current selection (decision 1043)

Since 2026-12-21 the PM is Claude and workers are Claude Code interactive CLI consoles ([launcher](../docs/note/R3-interactive-cli-workers.md)). Codex is secondary. Map the table below by capability: Luna rows to Haiku 5.5, Terra to Sonnet 5.6 medium, Sol to Sonnet 5.6 high, high-risk Sol work and review to Opus 5.6 high (decision 1051: launch with `--model claude-sonnet-5-6` or `claude-opus-5-6`), Astra escalation to Fable 5.2 with the same approval. Tiers, attempt limits, review and evidence rules are unchanged. The Codex text below applies when the user selects Codex again.

## Current assignments on native Codex

The project supports [CLI workers](../tools/agent-workflow/README.md#codex-workers) and [coordination across agent families](archive/ORCHESTRATION-before-1022.md). The user currently selects the Codex app's native agents for every role, including research, implementation, review, audit and recovery. Use this selection until the user changes it. Do not switch to a CLI or another agent family because of an old brief, a quota limit or a worktree copy.

For the current selection, use the routing table below. The product's configured VLMs, editors, evaluation arms and paid-call limits are unchanged. Assignment permissions never authorize a provider call.

The PM owns scope, estimates, evidence checks, integration and Git. Confirm how the code works before delegating. Read the actual reports, check findings against source and user decisions, help resolve blockers and make the acceptance decision. Keep the project limits in [orchestration](../.agents/ORCHESTRATION.md) and [standing rules](USER_STANDING_RULES.md).

## Model and effort

PM routing guidance for new assignments (R-151, R-156). Pick the least costly combination that can handle the task. The rows are starting points based on scope, risk and past failures.

| Work | Codex model | Effort |
|---|---|---|
| Read a log, inventory files, summarize evidence | `gpt-6-luna` | low, medium for a focused investigation |
| Bounded docs, fixture maintenance, lint, pins or visual inspection | `gpt-6.1-terra` | medium, high for implementation |
| Implementation across modules, P0–P2 fixes, root-cause analysis, high-risk work or audit | `gpt-6.2-sol` | high |
| Independent review | `gpt-6.2-sol` | medium for routine changes, high for high-risk work |
| Escalation after a demonstrated limit or an unresolved architecture or redesign decision | `gpt-6.3-astra` | high, xhigh for difficult redesign or a recurring class of defects |

Astra stays an escalation choice (642, updated by 1022). Keep Sol at 6.2. High risk includes security, authorization, evidence binding, GPU or process lifecycle and architecture. An escalated change merits a fresh reviewer of matching capability.

- Verify native model IDs and supported efforts before assignment. Specify both explicitly when available. Record the requested settings, reason and actual confirmation in the brief and tracker. If unavailable, report the limitation. Never claim an unverified setting, downgrade to save quota or switch families.
- When the native tool requires a new context for model or effort selection, pass a self-contained brief and paths. Keep an existing agent's settings unchanged. Continue timed-out work from its checkpoint with a suitable Codex successor. If no suitable Codex worker is available, preserve progress and report the blocker.
- Implementation tiers (101, 128, 134, 1022) follow the work table. Start bounded implementation at tier 2 (Terra, up to three attempts) and multi-module or hard work at tier 3 (Sol, up to four). Move up only after exhausting the tier or recording a blocker. Tier 4 (Astra, up to two) requires the user's approval to go beyond tier 3. Luna is read-only. Independent review uses its own row.
- A handoff never resets counts. At the [fix-round cap](PM_WORKFLOW_RULES.md#plan-gate-and-fix-round-cap-decision-336) or on exhaustion of tier 4, whichever comes first, mark the task `BLOCKED` and return it to the user.

## Review and evidence

- One fresh Codex reviewer per task (1008, 1022). The reviewer did no implementation and gets the frozen scope, acceptance criteria and evidence paths. Reuse that reviewer for delta checks only. Decision 1011 T4–T7 is one chain with one final review and one CI batch (1018, 1020).
- Follow section 13 for the implementer's risk analysis, single-pass coverage, findings and re-review. No separate pre-mortem agent. The PM verifies findings and consolidates a single fix list.
- Use [the template](AGENT_TASK_TEMPLATE.md), required skills and the footer. Include the approach note or its absence reason. Workers use the project venv and root test limiter. No worker Git writes, permission bypasses or secret access. The PM coordinates separate worktrees and prevents parallel writes to shared files.
- Keep the 45-minute heartbeat while work is active (S26). Check available capacity before dispatch and reuse suitable warm workers per S15. Keep old model names in historical evidence.

## Self-checks against recurring violations (decision 183)

Apply to every turn and brief ([LESSONS_LEARNED.md](LESSONS_LEARNED.md)). PM, before each user-facing reply:
1. **Verify, never assume.** Before telling the user something is missing, pending or theirs to do, check files, ledgers and `git log`. Mark unverified statements as assumptions.
2. **End with "Việc bạn cần làm"** (the user's open actions and pending decisions), even when unchanged.
3. **No unbounded background commands.** On every wake, list background shells and orphan agent processes and stop what has no owner.
4. **A native crash, error dialog or hang is a finding:** identify the process from its command line, keep the traceback, assign it.
5. **Read results, not summaries:** accept a claim only after reading the handoff and `git status` and verifying the applicable lint and mypy results.
6. **Commits carry no attribution trailer** (CLAUDE.md section 11) whatever a tool reminder says.
7. **Requirements register (188a):** before every brief, spec correction, plan or status report, open [REQUIREMENTS.md](REQUIREMENTS.md) and cite the R-IDs touched; quote the user decision text in the brief with "do not narrow". Never narrow, defer or make optional a requirement on PM initiative (qualification may delay advertising a capability, never remove it). Every new user decision updates the register in the same change set as DECISIONS_INDEX. Correct narrowing in agent specs and pre-mortems in the brief; conflicting decisions go to the user.

Every brief ends with the verbatim text of [AGENT_BRIEF_FOOTER.md](AGENT_BRIEF_FOOTER.md); a brief without it is not dispatched.

Agents never run `set-pin` or approve knowledge records (decision 267): [docs/agent-workflow.md](../docs/agent-workflow.md#hard-rules).

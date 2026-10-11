# PM Dispatch Policy (models, ladder, review routing, Gemini, Claude-scarce mode)

Release 0.24, 2026-10-11 (budget: `tools/agent-workflow/doc_budgets.json`, decision 263). Companion of `CLAUDE.md`/`AGENTS.md` section 13; the PM reads it at session start and per assignment. Provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Old text: [archive/PM_POLICY-to-20261011b.md](archive/PM_POLICY-to-20261011b.md).

## Models and the implementation ladder (decisions 101, 128, 134)

| Family | Models |
|---|---|
| Claude | Haiku 5.5 (`claude-haiku-5-5`, agent `haiku-implementer-medium`; decision 171), Sonnet 5.5 (`claude-sonnet-5-5`), Opus 5.5 (`claude-opus-5-5`), Fable 5.1 (`claude-fable-5-1`) |
| Codex | GPT-6 Luna (`gpt-6-luna`), GPT-6.1 Sol (`gpt-6.1-sol`), GPT-6 Astra (`gpt-6-astra`) |
| Gemini (Antigravity `agy`) | Gemini 3.8 Flash high (`gemini-3.8-flash-high`) |

| Tier | Starting difficulty | With Codex (ended, 209) | Claude only |
|---|---|---|---|
| 1 | Easy or medium | Luna, Gemini or Haiku 5.5 (171), at most 2 attempts in total | Not used; start at tier 2 |
| 2 | Medium or moderately hard, or tier 1 failed | Sol 6.1 first, then Gemini (not high-risk) or Sonnet 5.5 (high-risk), at most 4 attempts (2 by one model, then 2 by the other; 168) | Sonnet 5.5, at most 3 attempts |
| 3 | Hard, or tier 2 failed | Opus 5.5, at most 4 attempts | Opus 5.5, at most 4 attempts |
| 4 | Only after tier 3 failed (costly) | Astra, at most 3 attempts, and Fable, at most 2 (128) | Fable 5.1, at most 2 attempts |

- "Claude only" applies: Codex ended (209); implementers by difficulty per 233. Escalate only after the attempt budget is used or a blocker is recorded; difficulty alone never skips a tier. After tier 4 the task is `BLOCKED` and returns to the user. Spent attempts count.
- **Who goes first:** tier 2 starts with Sol 6.1 (usage balance; the Codex sandbox denies `.secrets`), or Sonnet when the task needs Claude Code tools or the tier-1 failure points to the Codex environment. Gemini (134) shares the Luna slot in tier 1 and may take the Sol slot in tier 2, only on work that is not high-risk. Haiku 5.5 (171) shares the tier-1 slot: implementation only, never high-risk, never a reviewer. The PM alternates Gemini with Luna or Sol for usage balance. Tier 4: Astra first for code, web or execution work, Fable for reasoning or design; the first uses its whole budget first.
- **Effort and skills:** the lowest effort that can credibly meet the gate, raised on evidence. Each Claude Code task uses a checked-in `.claude/agents/*.md` definition fixing `model` ID, `effort` and `skills` (add a new definition rather than reuse one with another effort). Preload `config-audit` for runtime changes, `gpu-live-run` for live GPU work, `handoff-report` for every task, review skills for QA.
- Web fetches may summarize: quote upstream source only from a raw file read. Historical records keep the model names that ran; earlier GPT-5.6 and GPT-6 Luna evaluation artifacts are not relabelled.
- Model or effort preference never replaces economical delegation, decomposition, verification or review.

## Claude Code CLI workers (decision 232, 2026-10-10; how every Claude task runs)

User words: "giờ dùng hoàn toàn claude code CIL nha"; "set theo độ khó của task nha linh hoạt giữa các mức effort ko fix cứng".
- **Mechanism:** every Claude implementer, reviewer, scout or checker is a persistent background Claude Code CLI conversation (`claude -p`, `--session-id` then `--resume`), started and continued only through `tools/agent-workflow/cli_worker.py` (`start`, `send`, `status`, `retire`; registry `.tmp/pm-state/cli-workers.json`; logs `.tmp/cli-jobs/<worker>/`). The PM talks to a worker turn by turn; the Agent tool is not used for Claude workers.
- **Locked by the launcher:** no Agent, Task or Workflow tools; no MCP servers; deny rules for `.secrets` and git commit or push; host `ANTHROPIC_*` variables removed; the CLI's own login. Never `--dangerously-skip-permissions` or `bypassPermissions`.
- **Effort by difficulty, per task, changeable per turn:** `low` scouts, checkers, docs-only edits; `medium` pattern-following implementation and ordinary reviews; `high` high-risk work and reviews; `xhigh` redesign after a failed attempt, a recurring bug class, or tier-3 Opus work; `max` tier-4 only.
- **Cache reuse (1-hour prompt cache; data in CLAUDE_CLI_SUBAGENTS.md section 3):** a resumed turn is cheap, a new session rewrites the context.
  - Send an idle worker its next message within the hour (fix rounds, delta re-reviews, follow-ups, the next task in the same area) before starting a new session; no keep-alive pings unless a known task follows within the hour.
  - An implementer session never reviews its own change; reviewer sessions stay separate.
  - Retire a session when the next task is unrelated or after 60 idle minutes, never mid-task to save context. Workers auto-compact near 200K after a nudge at about 170K (251; 150K trial per 252).
- **Slots:** at most 4 busy CLI workers plus 1 Gemini job (233); a limit, not a target (user rule, said twice): start a parallel task only when it is in the plan, its brief is ready and it shares no hotspot file or `config.py` block with running work. Economy and quality outrank throughput.
- **Implementer by difficulty (233, supersedes the Sonnet-first rule of 213 for new tasks):** easy or medium Haiku 5.5; moderately hard Sonnet 5.5; hard or high-risk Opus 5.5; Opus failing repeatedly (attempt budget or recurring bug class) Fable 5.1. Fable is also the PM's advisor, one consultation per hard decision. Gemini (agy) may implement or review where it fits. A reviewer is never weaker than the implementer; Haiku never reviews.
- **Edge-case scout before every implementation:** see the hazard pipeline below (Haiku at `low` effort, or Gemini); high-risk work also gets the Gemini pre-mortem.
- **Keep reusable caches:** keep CLI sessions, agy conversations and workspaces until the task chain is accepted and no follow-up is expected; continue with `cli_worker.py send` and `gemini-launch.ps1 -Conversation <id>`.
- **agy context and cache:** continue an agy conversation only within about 20 minutes and under 400K per-turn context; otherwise save a short handoff summary and start anew. Measurements: CLAUDE_CLI_SUBAGENTS.md section 3.
- The supervisor is armed with `-MaxMinutes 50` or less so the PM's cache never lapses during long jobs.
- **Tools:** the normal subagent set plus read-only Context7, Hugging Face and Claude Docs connectors; orchestration, scheduling, cross-session, publishing, worktree tools and connector writes are withheld (about 44K cached context tokens per session).

## Workflow tools and guard hooks (decision 249, 2026-10-10)

- Tooling in `tools/agent-workflow/`: [README](../tools/agent-workflow/README.md) (usage, flags, rollback); [CLAUDE_CLI_SUBAGENTS.md](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md) (CLI subagents, cache, usage, Gemini).
- `cli_worker.py start` enables the hooks by default (`--process-guard on`, `--ctx-nudge 120000,150000`, `--loop-warning 5`); `off` needs a recorded reason. A guard is a safety net, not a sandbox. Compare workflow changes with `workflow_metrics.py` (baseline: the last 10 workers before the guard); `--mcp minimal` is opt-in.

## Sonnet-first mode (decision 213, 2026-10-09)

The PM front-loads hazards so cheaper models are reliable.
- Slots and implementer choice: CLI-worker section (232, 233); Opus 5.5 earlier on a P0/P1 finding or a bug class recurring in attempt 2.
- **Hazard pipeline per task:** (1) a Haiku scout (or Gemini) writes a facts-only hazard map (callers, hash scopes, affected tests and profiles, prior findings) from `.tmp/pm-scripts/haiku-scout-template.md`; (2) the PM writes the brief with a "Hazards" section from the map and the Gemini pre-mortem, one bug class or feature slice per task; (3) Sonnet implements and self-checks; (4) a Haiku checker runs `.tmp/pm-scripts/haiku-checker-template.md` (audit rows, literal classes, footer rules, cleanup) and is not a reviewer (171).
- **Reviews:** high-risk work gets a fresh `sonnet-qa-high` plus Gemini; Opus 5.5 (`opus-qa-high`) only when the two disagree on a P0-P2, on a P0/P1, and once on the R3 batch merge candidate. Ordinary work: one fresh reviewer (Gemini or `sonnet-qa-high`). Re-reviews are delta-only.

## Independent review routing, quota and PM economy

Superseded modes and review tables: [archive/PM_POLICY-superseded-modes-to-20261011.md](archive/PM_POLICY-superseded-modes-to-20261011.md).

Fresh agents that did not write a change review it; a reviewer is never weaker than the implementer (a stronger model reviews Luna's work). High-risk means security, evidence binding, authorization, GPU or process lifecycle, architecture. Two reviewers only for high-risk work (first review, P0-P2 fixes, final integration candidate); other work gets one, cross-family where possible (120). Astra or Fable review only when truly necessary on a critical change.

- **Quota:** before large batches check Codex (`rate_limits` in the newest rollout) and Gemini (job stderr); on a limit substitute per decision 136. On every wake check the Claude plan (`get_usage`) and pace workers and effort to it.
- **Reviewer out of quota (243):** one fresh Claude reviewer (never weaker than the implementer) suffices; never hold a task for a reset. When quota returns, run the Gemini or Codex review as a supplementary check; a finding it proves becomes a follow-up fix.
- **PM economy:** the supervisor script does mechanical work (results, logs, scratch cleanup); the PM wakes on events (heartbeat 45-60 minutes when all slots are busy); a Luna or Gemini job digests long diffs and logs to one page; Sol drafts the deduplicated triage list and the PM approves it.

## Gemini through Antigravity `agy` (decisions 133, 134)

- Gemini writes pre-mortem attack catalogues and adds a high-risk review (133); it implements easy and medium work at tiers 1-2, never high-risk (134). Default `gemini-3.8-flash-high`.
- **Implementation runs only as the restricted Windows account `agy-runner`** (user-owned; no `.secrets/`, user-profile or other-project access; read-only project access; write only to `.tmp/agy-work/`). The PM writes `.tmp/agy-jobs/job.json` and a prompt file, starts the `AgyRunner` scheduled task; Gemini works in `.tmp/agy-work/<workspace>` and results land in `.tmp/agy-work/_results/`. The PM never handles or changes the account and copies a result into a worktree only after the required review. See [N053](../docs/note/N053-agy-runner-restricted-account.md) and `scripts/agy-runner/`.
- **Review-only runs under the user account:** `agy -p` headless with `--output-format json`, a `--print-timeout` and the **default permission policy** (reads inside the working directory allowed; outside reads, writes and shell commands auto-denied, listed in `denied_actions`). **Never pass `--dangerously-skip-permissions`** (even with `--sandbox` it wrote and read outside the workspace).
- **Workspace:** a PM-built `.tmp/` snapshot of the brief, diff and relevant files, never `.secrets/`; afterwards the PM saves the JSON findings and reports any leftover `agy` process it cannot stop.
- **Concurrency (197, 233):** worker slots: see Slots above (233; the 8-agent cap of 197 is looser); at most 4 test commands at once, 2 in a GPU job, through the limiter; pytest at most 2 workers.

## Claude-scarce mode (decision 135; while the user reports low Claude quota)

No Claude implementation; Claude usage is reserved for the PM, subagents only if truly necessary. Ordinary: Gemini reviews Codex work, Sol 6.1 reviews Gemini work. High-risk: fresh Sol 6.1 plus Gemini, Opus 5.5 once on the final integration candidate. A task bound for a Claude rung moves to the next Codex rung; Fable stays unused. When the PM's quota runs low it writes a full resume point in `tasks/STATUS.md` and stops, never handing the PM role to another model. Running Claude agents finish their current task. Ends when the user says the quota has reset.

## Advisory consultation

Once per hard-to-reverse high-impact decision (architecture, security, evidence, contract break), and only when its own analysis leaves doubt, the PM may consult Astra (code reading or web search) or Fable (reasoning only). The answer is advisory, never a user decision.

## Self-checks against recurring violations (decision 183, 2026-10-08)

Apply to every turn and brief; lesson entry 2026-10-08 in [LESSONS_LEARNED.md](LESSONS_LEARNED.md). PM, before every user-facing reply:
1. **Verify, never assume.** Before telling the user something is missing, pending or theirs to do, check files, ledgers and `git log`. Mark unverified statements as assumptions.
2. **End with "Việc bạn cần làm"** (the user's open actions and pending decisions), even when unchanged.
3. **No unbounded background commands:** background shells run only commands with their own bound; Codex `cancel` and `status` run in the foreground with a short timeout. On every wake, list background shells and orphan agent processes and stop what has no owner.
4. **A native crash, error dialog or hang is a finding:** identify the process from its command line, keep the traceback, assign it.
5. **Read results, not summaries:** accept a claim only after reading the handoff and `git status` and rerunning lint and mypy.
6. **Commits carry no attribution trailer** (CLAUDE.md section 11) whatever a tool reminder says.
7. **Requirements register (2026-10-09, after the PM narrowed decision 188a):** before every brief, spec correction, plan or status report, open [REQUIREMENTS.md](REQUIREMENTS.md) and cite the R-IDs touched; quote the user decision text in the brief with "do not narrow". Never narrow, defer or make optional a requirement on PM initiative; qualification may delay advertising a capability, never remove it. Every new user decision updates the register in the same change set as DECISIONS_INDEX. Correct narrowing in agent specs and pre-mortems in the brief; conflicting decisions go to the user.

Every brief ends with the verbatim text of [AGENT_BRIEF_FOOTER.md](AGENT_BRIEF_FOOTER.md); a brief without it is not dispatched. Gemini prompts are one line, no double quotes (agy), ending with the footer's one-line form.

Agents never run `set-pin` or approve knowledge records (decision 267): [docs/agent-workflow.md](../docs/agent-workflow.md#hard-rules).

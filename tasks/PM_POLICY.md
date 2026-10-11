# PM Dispatch Policy (models, ladder, review routing, Gemini, Claude-light and Claude-scarce modes)

Release 0.22, 2026-10-07. Normative companion of `CLAUDE.md`/`AGENTS.md` section 13; both files point here. These rules were section 13 subsections in release 0.21 and moved here unchanged in substance so that implementers and reviewers do not load PM-only dispatch rules every turn. The PM reads this file at session start and before every assignment. Provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md).

## Models and the implementation ladder (decisions 101, 128, 134)

| Family | Models |
|---|---|
| Claude | Haiku 5.5 (`claude-haiku-5-5`, verified 2026-10-08 from the Claude Platform model docs; agent `haiku-implementer-medium`; decision 171), Sonnet 5.5 (`claude-sonnet-5-5`), Opus 5.5 (`claude-opus-5-5`), Fable 5.1 (`claude-fable-5-1`) |
| Codex | GPT-6 Luna (`gpt-6-luna`), GPT-6.1 Sol (`gpt-6.1-sol`), GPT-6 Astra (`gpt-6-astra`) |
| Gemini (Antigravity `agy`) | Gemini 3.8 Flash high (`gemini-3.8-flash-high`) |

| Tier | Starting difficulty | With Codex (default) | Claude only |
|---|---|---|---|
| 1 | Easy or medium | Luna, Gemini or Haiku 5.5 (decision 171), at most 2 attempts in total | Not used; start at tier 2 |
| 2 | Medium or moderately hard, or tier 1 failed | Sol 6.1 first, then Gemini (work that is not high-risk) or Sonnet 5.5 (high-risk work), at most 4 attempts (2 by one model, then 2 by the other; decision 168) | Sonnet 5.5, at most 3 attempts |
| 3 | Hard, or tier 2 failed | Opus 5.5, at most 4 attempts | Opus 5.5, at most 4 attempts |
| 4 | Only after tier 3 failed (costly) | Astra, at most 3 attempts, and Fable, at most 2 attempts (decision 128) | Fable 5.1, at most 2 attempts |

- "With Codex" is the default; "Claude only" applies when Codex is unavailable. Escalate only after the attempt budget is used or a concrete blocker is recorded; difficulty alone never skips a tier. After tier 4 the task is `BLOCKED` and returns to the user.
- **Who goes first:** tier 2, Sol 6.1 by default (it balances usage and the Codex sandbox denies `.secrets`), Sonnet first when the task needs Claude Code tools or the tier-1 failure points to the Codex environment. Gemini (decision 134) shares the Luna slot in tier 1 and may take the Sol 6.1 slot in tier 2, only on work that is not high-risk; Haiku 5.5 (decision 171) also shares the tier-1 slot, implementation only, never high-risk work and never as a reviewer (a reviewer is never weaker than the implementer); budgets do not grow; the PM alternates Gemini with Luna or Sol to balance usage and picks Codex when the task needs Codex-only tools. Tier 4: Astra first for code, web or execution work, Fable for reasoning or design; the first model uses its whole budget before the other starts.
- Both hosts have web, shell, file, browser and subagent tools. Claude web fetches may summarize, so quote exact upstream source only from a raw file read.
- **Effort and skills:** the lowest effort that can credibly meet the gate, raised when evidence shows the need. On Claude Code each delegated task uses a checked-in `.claude/agents/*.md` definition whose frontmatter fixes an exact `model` ID, the `effort` and the `skills`; add a new definition rather than reuse one with a different effort. Preload `config-audit` for runtime changes, `gpu-live-run` for live GPU work, `handoff-report` for every delegated task, review skills for QA.
- Attempts already spent count toward the matching tier. Historical records keep the model names that actually ran (for example GPT-6 Sol, `gpt-6-sol`); earlier GPT-5.6 and GPT-6 Luna evaluation artifacts are not relabelled. Model or effort preference never replaces economical delegation, decomposition, verification or review.

## Claude Code CLI workers (decision 232, 2026-10-10; how every Claude task runs)

The user's words: "giờ dùng hoàn toàn claude code CIL nha"; "bạn sẽ tương tác trực tiếp giống tui"; "set theo độ khó của task nha linh hoạt giữa các mức effort ko fix cứng"; "tiết kiệm token và có thể sử dụng lại chúng trong khoảng 1 hour".
- **Mechanism:** every Claude implementer, reviewer, scout or checker is a persistent Claude Code CLI conversation (`claude -p`, `--session-id` then `--resume`), started and continued only through `tools/agent-workflow/cli_worker.py` (`start`, `send`, `status`, `retire`; registry `.tmp/pm-state/cli-workers.json`; logs and results `.tmp/cli-jobs/<worker>/`), run in the background. The PM talks to a worker turn by turn as the user talks to the PM. The Agent tool is no longer used for Claude workers.
- **Locked by the launcher:** a tool allowlist without Agent, Task or Workflow (no subagents); no MCP servers; deny rules for `.secrets` and for git commit or push; the host's `ANTHROPIC_*` variables removed; the CLI's own login. Never `--dangerously-skip-permissions` or `bypassPermissions`.
- **Effort by difficulty, chosen per task and changeable per turn:**

| Effort | Use |
|---|---|
| `low` | Scouts, mechanical checkers, docs-only edits. |
| `medium` | Ordinary implementation that follows an existing pattern; ordinary reviews. |
| `high` | High-risk implementation and high-risk reviews (security, evidence binding, lifecycle, architecture). |
| `xhigh` | A redesign after a failed attempt, a recurring bug class, or tier-3 Opus work. |
| `max` | Tier-4 escalation only. |

- **Cache reuse (measured 2026-10-10, CLI 2.1.296):** the CLI writes a 1-hour prompt cache. A resumed turn read 16.9K cached tokens and wrote 0.6K; a new session rewrote about 13.6K. So:
  - The PM sends an idle worker its next message within the hour: fix rounds, delta re-reviews, follow-up questions and the next task in the same area go to the same session before a new session starts.
  - An implementer session never reviews its own change; reviewer sessions stay separate from implementer sessions, so review independence holds.
  - Retire a session when the next task is unrelated or after 60 idle minutes (the cache is gone); never mid-task to save context. Workers auto-compact near 200K after a checkpoint nudge at about 170K (decision 251; a 150K trial runs per decision 252).
  - No keep-alive pings unless a known task follows within the hour.
- **Slots:** at most 4 busy CLI workers plus 1 Gemini job (decision 233); test slots are unchanged. A limit, not a target (user rule, 2026-10-10, said twice): start a parallel task only when it is in the plan, its brief is ready and it shares no hotspot file or `config.py` block with running work; never spawn agents to fill slots. Usage economy and production quality outrank throughput.
- **Tiers by difficulty (decision 233, supersedes the Sonnet-first rule of decision 213 for new tasks):**

| Task | Implementer |
|---|---|
| Easy or medium | Haiku 5.5 |
| Moderately hard | Sonnet 5.5 |
| Hard or high-risk | Opus 5.5 |
| Opus fails repeatedly (its attempt budget or a recurring bug class) | Fable 5.1 |

  - Fable is also the PM's advisor: one consultation per hard decision.
  - Gemini (agy) may implement or review where it fits.
  - A reviewer is never weaker than the implementer. Haiku never reviews.
- **Edge-case scout before every implementation:** a small worker writes a facts-only list of edge cases, callers, hash scopes and prior findings for the implementer. Haiku CLI at `low` effort does this, or Gemini. High-risk work still gets the Gemini pre-mortem.
- **Do not delete what a cache can reuse:** keep CLI sessions, agy conversations and their workspaces until the task chain is accepted and no follow-up is expected. Continue them with `cli_worker.py send` and `gemini-launch.ps1 -Conversation <id>`.
- **agy context and cache (measured 2026-10-10, conversation f2426b65):**
  - `usage` in the result JSON is cumulative. The real per-turn context is Δ`input_tokens` plus Δ`cache_read_tokens` between two consecutive results; it was about 164K when the cumulative input showed 655K.
  - Cache: a follow-up about 2 minutes later was 96% cached. One about 24 minutes later read nothing from cache.
  - Print-mode `/compact` does not shrink the context. agy answers it with a summary, and the next turn still sent about 164K. agy 1.3.1 has no context-limit setting.
  - Rule:
    - Continue a conversation only within about 20 minutes and while its per-turn context is under 400K.
    - Otherwise ask it for a short handoff summary, save the summary in the workspace, and start a new conversation from it.
- **PM stays active within the hour:** the supervisor is always armed with `-MaxMinutes 50` or less, so the PM's own cache never lapses while long jobs run.
- **Tools:** workers have the normal subagent tool set: file, shell, web, Monitor, NotebookEdit, ToolSearch, Skill, ReportFindings and the read-only research connectors (Context7, Hugging Face search and details, Claude Docs read). Orchestration, scheduling, cross-session, publishing and worktree tools are withheld, as are Google Drive and connector writes. The full set costs about 44K context tokens per session, cached; it was about 17K with only Read/Grep/Glob.

## Workflow tools and guard hooks (decision 249, 2026-10-10)

- The PM tooling is tracked in `tools/agent-workflow/` (worker launcher, process-guard and context-nudge hooks, context audit, supervisor, Gemini helpers, test-slot limiter, metrics). Usage, flags, rollback, the evaluation method and limits are in [tools/agent-workflow/README.md](../tools/agent-workflow/README.md); the how-to for CLI subagents, prompt-cache and usage checks and Gemini jobs is [tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md). Do not restate them here.
- Workers started through `cli_worker.py start` get the hooks by default (`--process-guard on`, `--ctx-nudge 120000,150000`, `--loop-warning 5`); pass the `off` values only with a recorded reason. A guard is a safety net, not a sandbox.
- Compare workflow changes with `workflow_metrics.py` (baseline: the last 10 completed workers before the guard); `--mcp minimal` is opt-in per worker and costs the allowlisted research connectors.

## Sonnet-first mode (decision 213, 2026-10-09; current default)

Refines decision 209. **Why:** Sonnet and Haiku cost less quota, so more agents can run at once; Opus is kept for escalation. The PM makes Sonnet reliable by front-loading the hazards.
- **Slots:** at most 4 Sonnet agents plus short Haiku helpers, and 1 Gemini job (test slots unchanged: 4, or 2 during GPU jobs). Opus agents already running finish and count toward the 4.
- **Implementation:** Sonnet 5.5 first for every task, high-risk included, at most 2 attempts; escalate to Opus 5.5 earlier on a P0/P1 finding or when the same bug class recurs in attempt 2. Tier 4 Fable unchanged.
- **Hazard pipeline per task:** (1) a Haiku scout writes a facts-only hazard map (callers, evidence-hashed files and digest scopes, affected tests and profiles, prior review findings and lessons for the touched modules; no judgments) from `.tmp/pm-scripts/haiku-scout-template.md`; (2) the PM writes the brief with a "Hazards" section built from the map and the Gemini pre-mortem, and keeps each task to one bug class or feature slice; (3) Sonnet implements and self-checks; (4) a Haiku checker runs the mechanical checklist `.tmp/pm-scripts/haiku-checker-template.md` (audit rows, literal classes, footer rules, cleanup, line endings). The Haiku checker is not a reviewer (decision 171).
- **Reviews:** high-risk work gets a fresh `sonnet-qa-high` plus Gemini; Opus 5.5 (`opus-qa-high`) only when the two disagree on a P0-P2, when a P0/P1 is found, and once on the R3 batch merge candidate. Ordinary work gets one fresh reviewer (Gemini, or `sonnet-qa-high`). Delta-only re-reviews unchanged.

## Claude+Gemini mode (decision 209; refined by decision 213, 2026-10-09; the default once the running Codex jobs finish)

The user's Codex subscription ends after the jobs running on 2026-10-09; no new Codex task starts. Supersedes Claude-minimal mode as the default.
- **Slots:** at most 2 Claude agents and 1 Gemini job at a time (test slots unchanged).
- **Implementation:** tier 2 is Sonnet 5.5 (`sonnet-implementer-*`, at most 3 attempts); tier 3 Opus 5.5 (`opus-implementer-high`/`-xhigh`, at most 4); tier 4 Fable 5.1 (at most 2). Gemini implements only easy or medium work that is not high-risk. Attempts already spent by Sol or Astra count toward tier 2.
- **Reviews:** high-risk work gets a fresh Opus 5.5 (`opus-qa-high`) plus Gemini (cross-family) in its first round and on P0-P2 fixes; delta-only on re-review. Ordinary work gets one fresh reviewer, never weaker than the implementer (Gemini for Sonnet work that is not high-risk, else `sonnet-qa-high`). Gemini keeps pre-mortems. Opus 5.5 reviews the R3 batch merge candidate once.
- **Advisory consultation:** Fable 5.1 (`fable-advisor-high`) replaces Astra.

## Claude-minimal mode (decision 172, 2026-10-08; superseded as the default by decision 209)

Codex carries most implementation and review, Gemini is always busy, Claude is used only when truly needed. **Why:** the user wants to save Claude quota; Codex has an extra reset available, so its weekly usage is not a constraint. Where this section differs from the ladder or from Claude-light mode, it wins.
- **Tier 1:** Luna and Gemini alternate; Haiku 5.5 only when the task needs Claude Code tools.
- **Tier 2:** Sol 6.1, then Gemini (work that is not high-risk) or Astra (high-risk work); Sonnet 5.5 only when Codex is unavailable.
- **Tier 3:** Astra first (at most 2 attempts), then Opus 5.5. Tier 4 unchanged; Fable is the last resort.
- **Reviews:** high-risk rounds get Sol 6.1 plus one Claude reviewer (Opus 5.5 `opus-qa-high` for hard high-risk work, Sonnet 5.5 `sonnet-qa-high` when the change is moderate; Haiku never reviews), used economically: one Claude reviewer per round, delta-only on re-review (decision 176c; Gemini missed reproduced P1s five times on A3). Gemini keeps pre-mortems and reviews of work that is not high-risk. Opus 5.5 also reviews once on the R3 batch merge candidate. Advisory consultation goes to Astra; Fable only for a pure reasoning question.
- **Slots:** Codex 3 kept full, Gemini 1 kept busy; Claude subagents 0 by default, at most 1 when truly needed (the Haiku slot of decision 171 is inside this limit).
- **PM economy:** the supervisor script does mechanical work (saving results, logs, scratch cleanup) and the PM wakes on events; heartbeat 45-60 minutes when all slots are busy; long diffs and logs are digested by a Luna or Gemini job (about one page) instead of read by the PM; Sol drafts the deduplicated triage list from two reviews and the PM approves it; lean turns, no rereading large files.
- **Decision-170c research round:** Astra leads; Fable gives one advisory consultation; the PM synthesizes.

## Claude-light mode (decision 168, 2026-10-07; superseded as the default by decision 172)

Codex and Gemini carry most implementation and review; Claude subagents are the exception. **Why:** the user saw Opus and Sonnet doing most of the work while Codex and Gemini sat idle or produced reviews that did not count.
- **Slots:** at most 4 agents at once with at most 1 Claude subagent (normally Codex up to 3), plus one Gemini job kept busy (implementation or review). Never leave Gemini idle when a fitting job is queued. A Haiku 5.5 tier-1 implementer does not count toward the 1-Claude-subagent limit: one extra Haiku slot, still inside the 4-agent total (decision 171).
- **Gemini counts:** a Gemini review is a required cross-family review, never an "extra" one.
- **Small fixes:** P3 and test-only fixes go to the PM or Gemini, each with one fresh cross-family reviewer.
- **Quota:** check Codex (`rate_limits` in the newest rollout) and Gemini (job stderr) before large batches; on a limit, substitute per decision 136. Check the Claude plan (5-hour and weekly percent, `get_usage`) on every wake and pace worker count and effort to it.
- **Reviewer out of quota (decision 243):** when Gemini or Codex is out of quota, one fresh Claude reviewer (never weaker than the implementer) is enough to proceed; never hold a task waiting for the reset. When quota returns, start the Gemini or Codex review as a supplementary check on already-accepted work; a finding it proves becomes a follow-up fix.

## Independent review routing

Under Claude-minimal mode (decision 172, with its review rules above) and Claude-light mode (decision 168) this table applies:

| Implementer | Required review |
|---|---|
| Luna (easy or medium) | Gemini, or a fresh Sol 6.1 when moderately hard |
| Gemini (easy or medium, never high-risk) | Sol 6.1 (cross-family) |
| Haiku 5.5 (easy or medium, never high-risk) | Sol 6.1 or Gemini (cross-family) |
| Sol 6.1 or Astra | Gemini (cross-family); for high-risk work, a fresh Sol 6.1 plus Gemini in every round and Opus 5.5 once, on the final integration candidate |
| Sonnet 5.5 or Opus 5.5 | Sol 6.1 (cross-family); for high-risk work, Sol 6.1 plus Gemini in every round and a fresh Opus 5.5 once, on the final integration candidate |
| Any model, Claude-only mode | A fresh Claude agent at least as strong as the implementer |

The table below is the earlier default (before decision 168), kept for records and for when the user ends Claude-light mode:

Every delegated change is reviewed by fresh agents that did not write it; a reviewer is never weaker than the implementer, and a stronger model reviews Luna's work. High-risk work means security, evidence binding, authorization, GPU or process lifecycle, architecture.

| Implementer | Required review |
|---|---|
| Luna (easy or medium) | Sonnet 5.5 (cross-family) |
| Gemini (easy or medium, never high-risk) | Sonnet 5.5 (cross-family); Opus 5.5 when the task is moderately hard |
| Sol 6.1 | Sonnet 5.5 (cross-family); for high-risk work, a fresh Sol 6.1 and Opus 5.5 |
| Sonnet 5.5 or Opus 5.5 | Sol 6.1 (cross-family), plus a fresh Opus 5.5 for high-risk work |
| Astra or Fable | As for the implementer's family |
| Any model, Claude-only mode | A fresh Claude agent at least as strong as the implementer |

Two reviewers only for high-risk work (its first review, P0-P2 fixes and final integration candidate); other work gets one fresh reviewer, cross-family where possible (decision 120). Use Astra or Fable as a reviewer only when truly necessary on a critical change.

## Gemini through Antigravity `agy` (decisions 133, 134)

- Gemini writes pre-mortem attack catalogues and adds a review for high-risk work (133); it implements easy and medium work at tiers 1-2, never high-risk (134). Default model `gemini-3.8-flash-high`.
- **Implementation runs only as the restricted Windows account `agy-runner`** (user-owned setup: no access to `.secrets/`, the user profile, other projects or other user folders on the data drive; read-only access to the project; write access only to `.tmp/agy-work/`). The PM writes `.tmp/agy-jobs/job.json` and a prompt file there (`agy-runner` can only read that folder), then starts the `AgyRunner` scheduled task, which runs a read-only wrapper and agy copy under `C:\Tools\agy`; Gemini edits and runs tests in `.tmp/agy-work/<workspace>` and results land in `.tmp/agy-work/_results/`. The PM never handles the account password and never changes the account (the user owns setup, sign-in, undo), and copies a workspace result into a worktree only after the required review. See [N053](../docs/note/N053-agy-runner-restricted-account.md) and `scripts/agy-runner/`.
- **Review-only runs under the user account:** `agy -p` headless with `--output-format json`, a `--print-timeout` and the **default permission policy** (reads inside the working directory allowed; reads outside, writes and shell commands auto-denied and reported in `denied_actions`). **Never pass `--dangerously-skip-permissions`** (even with `--sandbox` it let the agent write and read outside the workspace).
- **Workspace:** a PM-built snapshot under `.tmp/` with only the brief, diff and relevant files, never `.secrets/`; Gemini returns findings in its JSON response and the PM saves them. After each run the PM checks for leftover `agy` processes and reports any it cannot stop (may need elevation).
- **Concurrency (decisions 146, 167, 168):** at most 4 agents at once (at most 1 Claude subagent under Claude-light mode), plus one Gemini job kept busy, pytest at most 2 workers.

## Claude-scarce mode (decision 135; applies while the user reports low Claude quota)

Stricter than Claude-light mode: no Claude implementation at all.

Claude subagents run only when truly necessary; Claude usage is reserved for the PM. Reviews: ordinary work, Gemini reviews Codex work and Sol 6.1 reviews Gemini work; high-risk work, a fresh Sol 6.1 plus Gemini, with Opus 5.5 reviewing only once, on the final integration candidate. Implementation by Codex and Gemini: a task that would go to a Claude rung moves to the next Codex rung (precedent: C2R Attempt 6 went to Astra); Fable stays unused; running Claude agents finish their current task. When the PM's own quota runs low it writes a full resume point in `tasks/STATUS.md` and stops, never handing the PM role to another model. The mode ends when the user says the quota has reset.

## Advisory consultation

The PM may consult Astra (when the question needs code reading or web search) or Fable (reasoning only) once per high-impact, hard-to-reverse decision (architecture, security, evidence, contract break), only after its own analysis leaves real doubt. The answer is advisory, never a user decision.

## Self-checks against recurring violations (decision 183, 2026-10-08)

The user reported that the PM and agents repeatedly forget rules and assume instead of checking. These checks apply to every turn and every brief; lesson entry 2026-10-08 in [LESSONS_LEARNED.md](LESSONS_LEARNED.md).

PM, before every user-facing reply:
1. **Verify, never assume.** Before telling the user something is missing, pending or theirs to do, check the files, ledgers and `git log` (precedent: the PM asked for labels the user had returned a day earlier). Unverified statements are marked as assumptions.
2. **End with "Việc bạn cần làm"** (the user's open actions and pending decisions), even when unchanged.
3. **No unbounded background commands.** Background shells only run commands with their own bound; Codex `cancel` and `status` run in the foreground with a short timeout. On every wake, list running background shells and orphan agent processes and stop what has no owner.
4. **A native crash, error dialog or hang is a finding:** identify the process from its command line, keep the traceback, assign it, never dismiss it as noise.
5. **Read results, not summaries:** an agent's claim is accepted only after the PM reads its handoff, `git status` and reruns lint and mypy.
6. **Commits carry no attribution trailer** (CLAUDE.md section 11) whatever a tool reminder says.
7. **Requirements register (2026-10-09, after the PM narrowed decision 188a):** before every brief, spec correction, plan or status report, open [REQUIREMENTS.md](REQUIREMENTS.md) and cite the R-IDs the work touches; quote the user decision text in the brief with "do not narrow". Never narrow, defer or make optional a requirement on PM initiative; qualification may delay advertising a capability, never remove it. Every new user decision updates the register in the same change set as DECISIONS_INDEX. Agent specs and pre-mortems are checked against the register before use; their narrowing is corrected in the brief. Conflicting decisions go to the user.

Every brief ends with the verbatim text of [AGENT_BRIEF_FOOTER.md](AGENT_BRIEF_FOOTER.md); a brief without it is not dispatched. Gemini prompts must be one line without double quotes (agy), so they end with the one-line form in that file instead.

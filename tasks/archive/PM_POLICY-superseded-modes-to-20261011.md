# PM_POLICY: superseded modes and review tables archived 2026-10-11 (verbatim)

Moved unchanged from `tasks/PM_POLICY.md` by R3-DOCS-LEAN (decision 263): Claude+Gemini mode (209), Claude-minimal mode (172), Claude-light mode (168) and the per-implementer review routing tables. Three bullets stayed in the live file (Quota, Reviewer out of quota, PM economy).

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


| Implementer | Required review |
|---|---|
| Luna (easy or medium) | Sonnet 5.5 (cross-family) |
| Gemini (easy or medium, never high-risk) | Sonnet 5.5 (cross-family); Opus 5.5 when the task is moderately hard |
| Sol 6.1 | Sonnet 5.5 (cross-family); for high-risk work, a fresh Sol 6.1 and Opus 5.5 |
| Sonnet 5.5 or Opus 5.5 | Sol 6.1 (cross-family), plus a fresh Opus 5.5 for high-risk work |
| Astra or Fable | As for the implementer's family |
| Any model, Claude-only mode | A fresh Claude agent at least as strong as the implementer |


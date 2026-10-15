# R3-PROCESS-V2 fix round 1: replaced lines, verbatim from 161de04f

Decision 338 (C19 cut, A16 reworded) and review P1-1 (override and refusal tests).

## CLAUDE.md

- Readable typed Python, explicit contracts, validated inputs, useful errors, bounded retries, structured logs, cleanup and tests; no needless frameworks.

## CLAUDE.md

- **Configuration audit gate.** For every new or changed service or backend, inventory: model family/variant/task/format; provider/path/endpoint; device topology/dtype/RAM/VRAM; workers/concurrency/batch; geometry/steps/guidance/strength/seed; retries/deadlines; cache/temp/output paths; lifecycle. Each user value needs validated config, an example/profile and a non-default override test. Material cost/resource/quality/deployment defaults live in config, not hidden source defaults.

## tasks/AGENT_TASK_TEMPLATE.md

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |

## tasks/AGENT_TASK_TEMPLATE.md

An unclassified runtime literal, ignored configured field, hidden material default or missing override/failure test is a release blocker.

## .claude/skills/config-audit/SKILL.md

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |

## .claude/skills/config-audit/SKILL.md

3. Every configurable row needs a test that sets a non-default value and observes its effect, or a test that an invalid value fails. Name the test function.

## .claude/agents/opus-qa-high.md

description: Independent review of a hard or high-risk delegated change (security, evidence binding, authorization, GPU or process lifecycle, architecture). It covers Sol 6.1 work in place of Sonnet 5.5, and Claude work as the extra review beside Sol 6.1.

## .claude/agents/sonnet-qa-high.md

description: Independent cross-family review of a moderately hard Codex change (Sol 6.1 or medium Luna work) that is not high-risk. High-risk work goes to opus-qa-high instead.

## .claude/agents/sonnet-qa-medium.md

description: Independent cross-family review of an easy or medium delegated change, including every Luna task.

## .claude/agents/fable-escalation-high.md

description: Tier-4 implementer. Use only after Opus 5.5 has used its tier-3 attempts on the same task and the concrete blocker is recorded in the task handoff. It pairs with one Astra attempt, in either order (AGENTS.md section 13).

## .claude/agents/fable-advisor-high.md

description: Read-only advisor for the PM, used only for a high-impact, hard-to-reverse decision or plan (architecture, security, evidence, contract break) after the PM's own analysis still leaves real doubt. One consultation per decision, for reasoning-only questions; questions that need code reading or web search go to Codex Astra instead.

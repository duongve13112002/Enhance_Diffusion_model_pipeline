# Agent orchestration and reuse

Updated 2026-12-19 (decisions 1021–1022, 1026). [CLI and cross-agent procedures](../tasks/archive/ORCHESTRATION-before-1022.md) remain available. [PM_POLICY](../tasks/PM_POLICY.md) governs current routing and review.

## 0. Scope

Since decision 1153 (2026-12-28, replaces the order of 1099) the PM hands development tasks to Codex and Claude Code in turn, and each one's work is reviewed by the other (Opus for high-risk work; decisions 1104, 1107, 1109 and 1110 stay); only Codex and Claude Code run (no Antigravity), always as interactive CLI consoles, and every backend follows the same rules. Fill free slots only with work that is really needed. At most four busy workers per project (818), subject to available host slots and resources. Idle agents do not count. Prefer warm agents for related work within S15. Each task has a fresh independent reviewer. Only the same task's delta review returns to that reviewer.

## 1. Working mode

The current mode is the `CURRENT MODE` line in the `ORCHESTRATION` block of CLAUDE.md and AGENTS.md (section 12). If it is missing, the default is **DELEGATE**.

- **DELEGATE (default):** delegating to Codex agents is allowed; every rule in this file applies.
- **SOLO:** the orchestrator does every task itself, creates no agent and delegates nothing. A running agent may finish its current work; it gets nothing more and is retired per section 4 when it is no longer used.

Changing the mode:
- **Permanent:** only when the user says so clearly (for example "switch to SOLO", "do everything yourself from now on", "delegate to agents again", "back to DELEGATE"). Confirm in one sentence, update the `CURRENT MODE` line in **both CLAUDE.md and AGENTS.md**, tell the user. It applies at once in the current session.
- **One-off:** the user says "do this task yourself" or "delegate this task". Only that task; no file change.
- If it is unclear whether the change is permanent or one-off, ask one question before editing files.
- Only the user changes the mode; the orchestrator never does.

## 2. Start-up

Read the task tracker, current handoff, user agreements and latest decisions. Check pending cleanup and ownership before acting. Verify the selected worker family's models and efforts; invoke only the selected families. Resume only by exact agent identity. Do not infer cache settings, quota, model or effort.

## 3. Agent state

Live agents and tasks are tracked in `.tmp/pm-state/task-tracker.md` and the continuation note; `.agents/registry.json` and `.agents/log.md` are no longer kept (decision 1008). Per agent track: name, platform, role, model, handle (agent, session or conversation ID), worktree, branch, status (`busy | waiting_qa | ready`), current task, code area. Per task: id, type, status (`queued | in_progress | waiting_qa | qa_pass | qa_fail | done`), dev, QA, QA rounds. Unmerged worktrees and branches wait in `pending_cleanup` with a reason. Remove a task once it is `done` and its worktree is cleaned up. Use `Get-Date` on Windows or `date +%s` on Linux; never estimate it.

## 4. Retiring agents (remove from the tracker and delete leftovers)

Applies to agents retired because their context is large or the area changed (user rule S15, section 9) or because they are no longer used. **Never clean up a `busy` agent.**

In order:

**Step 1: remove from the tracker.**
- Delete the agent from the live list.
- Never call that agent again.
- If the agent has a `waiting_qa` or `qa_fail` task, the task stays in `tasks`. A later fix follows section 5 with a full handoff.

**Step 2: worktree and git branch** (only if the agent had its own worktree).
- **Delete only when every task on that worktree is `done` and its changes are merged or fully handed over.**
- Not yet eligible: put the worktree and branch in `pending_cleanup` with the reason; delete after the task is done.
- Eligible:
  - `git worktree remove <path>`, **never `--force`**;
  - then `git worktree prune`;
  - delete the branch with `git branch -d <branch>`, **never `-D`**.
- If git refuses (uncommitted changes or an unmerged branch): do not force; keep it in `pending_cleanup` and tell the user.
- **Never delete the repository's main worktree or the worktree the orchestrator is using.**

**Step 3: native sessions.** Stop assigning retired agents. Leave session storage and cache expiry to the host.

**Step 4:** note the cleanup result in the tracker (what was deleted, what was kept and why).

When to clean up:
- At step 1 of every assignment (sections 5 and 7).
- At session start (section 2).
- Whenever a task becomes `done` (check `pending_cleanup`).

## 5. Assigning a task to a DEV (every new task or bug-fix task)

**Step 1: retire unused agents** per section 4.

**Step 2: filter dev candidates.** A candidate is warm (context within the S15 limits) and has `status = ready`: QA confirmed PASS on its previous task. Assign at once. A `waiting_qa` agent is **kept**, with no new task, so it is ready to fix bugs if QA finds any.

**Step 3: fit.** The task's difficulty and code area must suit the agent (model, area it holds). Use the difficulty/model criteria already agreed with the user; never change them. Drop unsuitable candidates.

**Step 4: choose among the remaining candidates**, in priority order:
1. The agent holding the same code area or one directly related to the task (least re-reading).
2. The agent idle longest, to use its warm cache first; a newer agent stays usable later.

**Step 5: no candidate:**
- Fewer than 4 `busy` agents: create a new agent.
- 4 `busy` agents: queue the task (`queued`). Rerun this procedure whenever an agent finishes.

**Step 6: assign** with the template in section 8. Update the tracker: agent `busy`, task `in_progress`.

## 6. Handling QA results

**QA PASS:** the task becomes `done`. A dev agent in `waiting_qa` becomes `ready`. Check `pending_cleanup` (section 4).

**QA FAIL:** create a bug-fix task (`type = bugfix`) with QA's finding list verbatim.
- The original dev is `waiting_qa` and still warm: **send the feedback to that same dev at once** (template 8.2).
- The original dev is `busy` with another task: **do not interrupt**. Queue the bug fix; when that dev finishes and is still warm, give it the fix first, because it still holds the context.
- The original dev was retired: the bug fix follows section 5 like a normal task, with a **full handoff**: the original task description, the worktree/branch and changed files (or the diff), and the QA report.

## 7. Assigning work to QA

Reuse a QA agent only for a delta review of the same task (S15, S18).

When there is something to evaluate (a task just finished, or a retest after a fix):
1. For a new task, assign a fresh independent Codex reviewer. For a retest, prefer the same reviewer and send only the delta.
2. If no suitable slot is free, queue the review. Never let the author review their own work.
3. The PM checks the report and evidence before accepting or returning findings.

## 8. Assignment message templates (always say clearly to the agent)

### 8.1 New task for an existing agent

```
[NEW TASK: T-13]
Previous task (T-12): <QA PASSED | QA is reviewing; any findings will be sent separately>.
T-13 is a NEW task, separate from T-12.
Goal: ...
Context you need: ...
Allowed scope: <files/modules>
Do not: change T-12's work again unless T-13 requires it (if so, give the reason in the report).
Done when: ...
Self-check before reporting: <test/lint/build commands>
Report in the section 8.4 format.
```

### 8.2 QA feedback to a dev

```
[QA FEEDBACK: T-12, round <n>] Verdict: FAIL.
Findings (verbatim from QA):
1. ... (reproduction steps / expected / actual / files)
Fix exactly these findings; do not widen the scope. Self-check, then report in the section 8.4 format.
```

### 8.3 Evaluation for an existing QA agent

```
[EVALUATE: T-13 | RETEST: T-12 round <n>]
Your previous work: <done>. This is a NEW evaluation.
Check: ... | PASS criteria: ... | (Retest: only confirm the findings from the previous round are fixed and nothing new broke in the related area.)
Report: PASS/FAIL + findings (reproduction steps, expected, actual, file, severity).
```

### 8.4 Dev report format (agents must use it)

```
Status: DONE | BLOCKED (reason)
Files changed: ...
Self-checked: <command + result>
Risks / notes for QA: ...
```

## 9. Keeping the cache when reusing (very important)

- **Never change the model, effort or tool set** of a reused agent; that loses the cache. A task that needs another model goes to another agent.
- When resuming, keep the same working directory and the same flags and configuration as at creation.
- Send only **what is new** (new task, new feedback). Never re-paste context the agent already has.
- An agent that reports a nearly full context, or that has been compacted several times, is retired after its current work (section 4); the next task goes to another agent.
- **Related tasks go to one agent (decisions 481, 550).** Tasks in the same code area (same files, modules or feature) go to one dev agent as one batch, with one Step 0, instead of one agent each: it keeps the warm cache and keeps the parts consistent. Limits: the review is always done by a different, fresh agent; split the batch when the agent's context would pass about 150K tokens or the tasks touch unrelated code; a high-risk part gets its own commit inside the batch; independent batches still run in parallel within the busy-worker limit.

## 10. Checklist before every assignment (self-check, not printed)

- [ ] DELEGATE mode (or the user allowed delegation for this task)?
- [ ] Unused agents retired per section 4 (tracker, worktree, local session)?
- [ ] Warm old agents preferred over a new agent?
- [ ] A `waiting_qa` agent kept, with no new task?
- [ ] At most 4 busy agents?
- [ ] The message says clearly "new task / feedback / retest" and the state of the previous work?
- [ ] Tracker updated?

## 11. Reporting to the user

After each round of assignments, report in 1-3 lines:
- which task went to which agent;
- **reused or new** (with the reason);
- the number of running agents out of 4;
- which agents were retired, and the reason for any worktree kept.

No long explanations.

## 12. Saving the rules (FIRST when these rules are received)

Goal: the rules survive compaction and new sessions without bloating worker agents' context.

### 12.1 Single source

The whole rule text lives in `.agents/ORCHESTRATION.md` (this file), with the update date on the first line; a new version overwrites it. Never copy the full rules into CLAUDE.md, AGENTS.md, memory or any other file. CLAUDE.md and AGENTS.md hold only the two short blocks below.

### 12.2 The two blocks in BOTH `CLAUDE.md` and `AGENTS.md` at the project root

Never use `@import` to include this file; that would load it into every agent.

Block 1 (orchestrator, carries the mode line) and Block 2 (worker agents) are the `ORCHESTRATION` and `AGENT-WORKER` marker blocks in CLAUDE.md/AGENTS.md; their text there is authoritative.

### 12.3 Writing rules

- Use the `START`/`END` markers. If the markers exist, replace only the text between them; never insert a duplicate or touch the rest of the file.
- The two blocks are **identical** in CLAUDE.md and AGENTS.md; a change in one is made in the other.
- If CLAUDE.md imports AGENTS.md (an `@AGENTS.md` line), still write both, and tell the user the text is loaded twice.
- Never commit these files on your own; the user decides.

### 12.4 Report to the user after writing

Report changed rules, model availability, mode and any unresolved issue. The mode stays DELEGATE unless the user changes it.

## 13. Project bindings

- Follow [PM_POLICY](../tasks/PM_POLICY.md) and [PM_WORKFLOW_RULES](../tasks/PM_WORKFLOW_RULES.md). Workers use the approved brief, skills, footer, scope and test limiter. Include an approach note or a reason for its absence. Treat advice as input for verification.
- Workers never commit or push. The PM owns Git, the clean prepush marker (503), CI and repository visibility. After a restart check visibility, supervisor and process ownership. Verify PID and creation time before cleanup.
- **Files outside `.tmp` (501):** delete only after asking the user, or after a written analysis that the file is garbage (owner, purpose, no reference, not evidence); never `models/`, `.venv*/`, `.secrets/`, `runs/` evidence, ledgers or app data.
- Shared GPU notices follow S07. Verify the two Claude PM sessions by title and project using the local handoff. Notify reachable peers before use and on release. Never stop another project's job.

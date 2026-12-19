Updated: 2026-12-18 (stale rules pruned, decision 1008). Source: the user's agent-reuse rules (pasted 2026-10-28), translated to English (decision 500: documents stay English). Project bindings are in section 13.

# Agent orchestration and reuse rules (apply now, to every task from here on)

**Worker launch (decision 907, overrides any print-mode or `cli_worker.py` recipe below):** start workers as interactive CLI sessions in their own consoles per `docs/note/R3-interactive-cli-workers.md`. The old print-mode route returns only when the user asks.

**Order when this file is first received:**
1. Do section 12 (save the rules to files so they persist).
2. Do section 2 (start-up, CLI checks).
3. Apply all rules from the next task on, in the mode from section 1.

## 0. Why

Each time an old agent is dropped and a new one is created, the new agent reloads the whole system prompt, rules and context and rewrites the prompt cache from scratch. That costs far more usage than giving the next task to the old agent while its cache is still warm.

Goal: **prefer giving tasks to agents whose cache is still within its TTL**, create a new agent only when really needed, and clean up expired agents so they cost no context.

Scope:
- Every agent the orchestrator coordinates: Claude, Antigravity (CLI `agy`), any model.
- Dev agents and QA agents.
- At most **5 busy agents at once** per project (decision 613). Idle agents waiting for work do not count. The total number of agents is unlimited.

## 1. Working mode

The current mode is the `CURRENT MODE` line in the `ORCHESTRATION` block of CLAUDE.md and AGENTS.md (section 12). If it is missing, the default is **DELEGATE**.

- **DELEGATE (default):** delegating to agents is allowed; every rule in this file applies.
- **SOLO:** the orchestrator does every task itself, creates no agent and delegates nothing. A running agent may finish its current work; it gets nothing more and is retired per section 4 when it is no longer used.

Changing the mode:
- **Permanent:** only when the user says so clearly (for example "switch to SOLO", "do everything yourself from now on", "delegate to agents again", "back to DELEGATE"). Confirm in one sentence, update the `CURRENT MODE` line in **both CLAUDE.md and AGENTS.md**, tell the user. It applies at once in the current session.
- **One-off:** the user says "do this task yourself" or "delegate this task". Only that task; no file change.
- If it is unclear whether the change is permanent or one-off, ask one question before editing files.
- Only the user changes the mode; the orchestrator never does.

## 2. Start-up (once at the start of every orchestration session)

### 2.1 Check whether each CLI can set the prompt-cache TTL

Run real commands; never guess:
- Claude: `claude --version`. Look in `.claude/settings.json`, `~/.claude/settings.json` and the frontmatter of `.claude/agents/` for `subagentPromptCacheTtl`, `promptCacheTtl`, `experimental.cacheTtl`.
- Antigravity: `agy --version`, `agy --help`. Look at `~/.gemini/antigravity-cli/settings.json` (see section 13 for this project).
- Filter output with `| grep -i -E "cache|ttl|retention|delete|remove|session|conversation"` to save tokens.

Rules:
- **If the CLI has a real cache-TTL option** (in `--help` output or official docs): set it from the worker profile; no fixed dev/QA TTL number exists. Reuse and retirement follow context size (user rule S15).
- **If not:** set nothing.
- **Never invent a setting or flag name.** If unsure, treat it as absent.

### 2.2 Resume

Workers start and resume as interactive CLI sessions per `docs/note/R3-interactive-cli-workers.md` (decision 907).
- **Always resume by a specific ID.** Never `--last` or `--continue`; they can resume the wrong conversation.
- A platform that cannot resume always gets a new agent; note it.

### 2.3 Check how each CLI deletes a conversation or session

Look in `--help` for an official command that deletes a session or conversation by ID. If it exists, use it in section 4; otherwise use the path-based deletion in section 4.

### 2.4 Clean up what the previous session left

Read the tracker and continuation note. Retire unused agents at once per section 4. Delete every `pending_cleanup` entry that is now eligible.

## 3. Agent state

Live agents and tasks are tracked in `.tmp/pm-state/task-tracker.md` and the continuation note; `.agents/registry.json` and `.agents/log.md` are no longer kept (decision 1008). Per agent track: name, platform, role, model, handle (agent, session or conversation ID), worktree, branch, status (`busy | waiting_qa | ready`), current task, code area. Per task: id, type, status (`queued | in_progress | waiting_qa | qa_pass | qa_fail | done`), dev, QA, QA rounds. Unmerged worktrees and branches wait in `pending_cleanup` with a reason. Remove a task once it is `done` and its worktree is cleaned up. Get the current time with `date +%s`; never estimate it.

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

**Step 3: local conversation or session data of the CLI.**
- With an official delete command (section 2.3): use it with the exact ID.
- Without one:
  - Antigravity: delete exactly `~/.gemini/antigravity-cli/brain/<conversation-id>/`.
  - Claude CLI worker (its own session): delete exactly `<session_id>.jsonl` in the matching project folder under `~/.claude/projects/`.
  - Claude subagent (Agent tool, part of the orchestrator's session): **never delete by hand**; the transcript belongs to the running orchestrator session and Claude Code cleans it up by its retention period.
- Safe deletion:
  - find the path first, for example `find ~/.gemini/antigravity-cli/brain -name "*<ID>*"`;
  - delete only when the ID is non-empty and the path contains the **full** ID;
  - never use a wildcard wider than the ID;
  - never delete the orchestrator's own session.

**Step 4: server-side prompt cache.** It cannot and need not be deleted; it expires by itself. Do not try.

**Step 5:** note the cleanup result in the tracker (what was deleted, what was kept and why).

When to clean up:
- At step 1 of every assignment (sections 5 and 7).
- At session start (section 2.4).
- Whenever a task becomes `done` (check `pending_cleanup`).

## 5. Assigning a task to a DEV (every new task or bug-fix task)

**Step 1: retire unused agents** per section 4.

**Step 2: filter dev candidates.** A candidate is warm (context within the S15 limits) and has `status = ready`: QA confirmed PASS on its previous task. Assign at once. A `waiting_qa` agent is **kept**, with no new task, so it is ready to fix bugs if QA finds any.

**Step 3: fit.** The task's difficulty and code area must suit the agent (model, area it holds). Use the difficulty/model criteria already agreed with the user; never change them. Drop unsuitable candidates.

**Step 4: choose among the remaining candidates**, in priority order:
1. The agent holding the same code area or one directly related to the task (least re-reading).
2. The agent idle longest, to use its warm cache first; a newer agent stays usable later.

**Step 5: no candidate:**
- Fewer than 5 `busy` agents: create a new agent.
- 5 `busy` agents: queue the task (`queued`). Rerun this procedure whenever an agent finishes.

**Step 6: assign** with the template in section 8. Update the tracker: agent `busy`, task `in_progress`.

## 6. Handling QA results

**QA PASS:** the task becomes `done`. A dev agent in `waiting_qa` becomes `ready`. Check `pending_cleanup` (section 4).

**QA FAIL:** create a bug-fix task (`type = bugfix`) with QA's finding list verbatim.
- The original dev is `waiting_qa` and still warm: **send the feedback to that same dev at once** (template 8.2).
- The original dev is `busy` with another task: **do not interrupt**. Queue the bug fix; when that dev finishes and is still warm, give it the fix first, because it still holds the context.
- The original dev was retired: the bug fix follows section 5 like a normal task, with a **full handoff**: the original task description, the worktree/branch and changed files (or the diff), and the QA report.

## 7. Assigning work to QA

QA agents are reused like dev agents (same S15 rules).

When there is something to evaluate (a task just finished, or a retest after a fix):
1. Retire unused QA agents per section 4.
2. Find a QA agent that is `ready` and warm (just finished an evaluation).
3. Prefer giving a **retest to the QA agent that reviewed that task before**; then the oldest item in the queue.
4. No suitable QA agent: create one if fewer than 5 agents are `busy`, otherwise queue.
5. When a QA agent finishes and the evaluation queue still has work, give it the next item at once.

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
- [ ] At most 5 busy agents?
- [ ] The message says clearly "new task / feedback / retest" and the state of the previous work?
- [ ] Tracker updated?

## 11. Reporting to the user

After each round of assignments, report in 1-3 lines:
- which task went to which agent;
- **reused or new** (with the reason);
- the number of running agents out of 5;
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

- Files written or changed.
- The section 2 CLI results: which platform can set a TTL, which resume and session-cleanup commands work.
- The current mode (default DELEGATE) and how to change it ("switch to SOLO" / "back to DELEGATE").
- Note: a CLAUDE.md change takes effect after `/clear`, `/compact` or a Claude Code restart; in the current session the rules apply at once.

## 13. Project bindings (decision 500 and earlier standing rules)

- **Claude workers** are interactive CLI sessions per `docs/note/R3-interactive-cli-workers.md` (decision 907), never the Agent tool (decisions 232/233).
- **Antigravity (500.1):** the orchestrator never reads `C:\Users\agy-runner\` and never edits `~/.gemini`; version checks and conversation cleanup run only through the existing runner scripts (`tools/agent-workflow/gemini-launch.ps1`, `scripts/agy-runner/*`). One `AgyRunner` job at a time; read-only jobs run through agy-runner (**Gemini 4**, next bullet), not the suspended user-account `gemini-review.ps1`.
- **Gemini 4 through agy-runner (708-710, user 2026-11-24):** the target is a full peer of Claude (build included). The `cli_worker --backend agy` code exists ([R3-agy-parity](../docs/note/R3-agy-parity.md), decisions 606/618) but is not accepted, is not requalified for Gemini 4, and shell commands under agy-runner fail with 0xC0000142. Gemini builds only after that acceptance and a bake-off against a Claude build (708 stays pending). Meanwhile Gemini 4 scouts, checks documents and writes approach notes now: `scripts/agy-runner/invoke-job.ps1 -Model gemini-4-neon-high` (the default). Reviews follow decision 1008 (model tiers bullet below). Limits: at most 3 concurrent agy jobs per PM (decision 765) and 6 machine-wide across the three sessions; no spam. `AgyRunner` itself runs one job at a time per project (`invoke-job.ps1` refuses a second while one runs, measured 2026-11-24), so through agy-runner the effective limit is 1. The PM grep-verifies every quoted line of a report. On a warning or HTTP 403 stop agy and ask the user. `gemini-review.ps1` (user account) stays suspended until a fail-closed PreToolUse hook passes review. Prompt-file rule (no double quotes): [README](../tools/agent-workflow/README.md) agy section. Dispatch: [PM_POLICY](../tasks/PM_POLICY.md).
- **Approach scout (582):** before each non-trivial implementation a read-only Gemini job turns the requirement and a code snapshot into a short approach note (order, smallest change, reuse, risks, ambitious option first); the PM filters it and attaches it to the brief as advice the implementer verifies, never a decision or evidence; `brief_lint` refuses a feature or code brief without `Approach note:` (a path or `none: <reason>`). Haiku and Gemini only advise; the implementer may change anything it finds wrong.
- **Claude transcripts (500.2, 501):** delete a worker's `<session_id>.jsonl`, its `<session_id>/` directory and its emptied project folder (never the main project folder; links never followed) with `cli_worker.py retire --name <worker> --purge-transcript` (exact canonical UUID only), as soon as the worker is no longer used (user 2026-10-31); its turn logs in `.tmp/cli-jobs` (the `cache_check.py` input) stay.
- **Files outside `.tmp` (501):** delete only after asking the user, or after a written analysis that the file is garbage (owner, purpose, no reference, not evidence); never `models/`, `.venv*/`, `.secrets/`, `runs/` evidence, ledgers or app data.
- **Platforms:** Gemini (agy) follows these rules (reuse a conversation by id).
- **Antigravity = Claude workers (581, user 2026-11-06):** every rule for calling a Claude worker binds an agy job too: read this file first; a brief with `Kind:`, R-IDs, the user's words, task file and footer, linted before launch (`gemini-launch.ps1`, or its `-LintWaive <reason>`); Step 0 for file-changing jobs; `Root cause:` and `Class sweep:` in fix briefs; explicit scope and a short report; decision 112 findings format; related work batched; reuse before new; it counts in the 5 busy; model and effort stated; no Git writes (the PM records the work); finished conversations cleaned up. Differences: scouts and digests run read-only through the single `AgyRunner` (`invoke-job.ps1`, one job at a time, limits in the Gemini 4 bullet; the 2026-11-06 `gemini-review.ps1` user-account route is suspended); jobs that write files or run commands also use it (`gemini-launch.ps1`, shell reads, file-view tool denied); workspace from `gemini-ws.ps1` (`-Sanitize`), never hand-built; one-line prompt without double quotes; no network, GPU or paid calls; implements only work that is not high-risk.
- **Claude weekly use:** from 90% no new Claude worker; from 95% PM only.
- **Limit (613):** at most 5 busy agents per project; tests run through `tools/agent-workflow/test_slot.py`. 5 is a ceiling, not a target.
- **Model tiers and review routing:** `tasks/PM_POLICY.md` (Haiku easy, Sonnet medium/moderately hard, Opus hard and whenever needed (592); Fable 5.2 if and only if Opus 5.5 cannot do it (593)). Reviews: one fresh Claude Sonnet reviewer per task (decision 1008); Opus only when truly needed; a reviewer never reviews its own work.
- **Workers never commit;** the PM commits and merges. Flow overview for developers: [docs/agent-workflow.md](../docs/agent-workflow.md).
- **PID identity and reboot:** a recorded worker PID counts as alive only with the same process creation time (`cli_worker.py status`; after a manual check, `retire --force`, then start again; a `tree_unverified` row: `recover-tree --name X` (refuses unless launcher and worker are gone and the receipt binds them), then `retire`. An Agy row also needs its retained worktree lease to name the recorded launcher and releases the worktree only after the post-turn ACL check and scratch cleanup pass; when that is refused the user fixes the named folder's permissions and `recover-tree --name X --worktree-only` finishes it; a native row whose lease is gone is not recoverable by the tool). After a reboot: CI visibility, supervisor, `status`/`send`, then relaunch Gemini jobs.
- **Push marker:** the PM push guard blocks `git push` unless `prepush_mark.py` wrote a marker for HEAD, which only a clean `prepush_lint` run does (decision 503).
- **Gemini workspace:** `tools/agent-workflow/gemini-ws.ps1` builds `.tmp/agy-work/<ws>` from a frozen commit; `-Sanitize` runs `agy_sanitize.py` over `notes/*.md` so the runner path lint passes.
- **GPU peers:** other Claude sessions share this machine's GPU: check `nvidia-smi`, post a start and a free message, never kill another session's job.

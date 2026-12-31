> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# C7 audit fixes: fresh review (R-261)

Reviewer: Sonnet 5.5 (`claude-sonnet-5-5`), one of two (Gemini reads the diff only). Range `git diff feadf79d 6e74b8bf`, read per file. No code edits, no Git writes.

## Step 0 (read-only role, plan atop the report)

1. Read the task file, the scout catalogue and the diff of the launcher, guards, hooks, profiles, scripts and tests.
2. Probe by hook stdin or a scratch registry only; cite file:line for the rest. No attack fixtures, no `.secrets/`.
3. Run once through `test_slot.py`: the C7 contract plus the suites for the changed question guard, metrics and brief lint. Run the outside-scope importers once to check the blocker claim.
4. Sweep the classes: exception-to-allow, unknown identity, operational values, prose-as-meaning, evidence binding, platform paths.
5. Report P0-P3 with a coverage table and a verdict.

## Verdict: RETURN

Three reproduced or fully reasoned P2 defects, and the configuration audit still lists consumer-proof gaps the done check forbids (S23: every key needs an override and a refusal test). The listed blockers are real and correctly scoped; they do not hide a defect, but they leave the work unaccepted.

## Findings

| ID | Sev | File:line | Summary |
|---|---|---|---|
| C7R-01 | P2 | `workflow_metrics.py:83-88`, `cli_worker.py:2645` | The metrics report crashes on any Agy worker row with logs. |
| C7R-02 | P2 | `hooks/question_guard.py:29-42,285-316` | A closed allowlist over an undocumented tool vocabulary blocks other ArtifactData calls, even in `warn` mode. |
| C7R-03 | P2 | `cli_worker.py:806`, `:2349`, `:2466`, `README.md:67` | One `tree_unverified` row refuses every start/send, and that row cannot be retired. |
| C7R-04 | P3 | `pm-supervisor.ps1:101`, `tests/test_pm_supervisor.py:204` | Remedy text names the removed `--pid-checked` flag. |
| C7R-05 | P3 | `memory_hooks_config.py:76,95`, `hooks/standing_rules.py:123-140` | The documented 10,000-character hook cap is no longer validated. |
| C7R-06 | P3 | `recall.py:459-478` | With supersession dropped, replaced decisions show as live in the settled index. |
| C7R-07 | P3 | `hooks/question_guard.py:203-246`, `README.md:312` | The evidence store is PM-written; the quote binds to it, not to a user-message source. |
| C7R-08 | P3 | `CLAUDE_CLI_SUBAGENTS.md:46`, `cli_worker.py:2263-2277` | Stale defaults in docs and `--help` (170K, default 5, default off). |
| C7R-09 | P3 | task file `:172`; worktree | The report cites a missing test file; the worktree has an uncommitted `.secrets/README.md` deletion. |
| C7R-10 | P3 | `hooks/tool_guard.py:1323-1326`, `hooks/process_guard.py:1176-1183`, `hooks/ctx_nudge.py:308-310` | Sibling input-failure paths are inconsistent with the new question-guard invariant. |
| C7R-11 | P3 | `cli_worker.py:320-322,2747,2761,1078` | The advisor is any non-empty text passed to `claude --advisor`. |
| C7R-12 | P3 | `hooks/session_context.py:368-382` | One bad note setting drops the whole session injection, agreements included. |
| C7R-13 | P2 (process) | task file configuration audit | Rows marked "pending" leave S23 override/refusal evidence missing for several keys. |

### C7R-01 (P2, reproduced)

`analyse_worker` now raises `ValueError` unless `hooks.ctx_nudge` exists and `hooks.loop_window` is a non-negative int. The launcher itself creates Agy rows with `"hooks": {"task_file": task_file}` only (`cli_worker.py:2645`), and Agy turns log to `JOBS/<name>` like the others.

- Input: registry `{"ag": {"backend":"agy","status":"idle","hooks":{"task_file":null},"agy":{}}}` plus `cli-jobs/ag/001.jsonl`, run with `AGENT_WORKFLOW_ROOT` on a scratch tree and `workflow_metrics.py --json`.
- Observed: exit 1, `ValueError: worker ag: missing or invalid stored hook settings` from `workflow_metrics.py:297`.
- Expected: Agy and Codex rows are skipped or analysed on their own terms, and one row never aborts the report.
- Impact: one Agy worker with logs makes the whole workflow report unusable.
- Minimal fix: apply the check only to `backend == "claude"` rows and isolate per-row errors. Add a test with an Agy-shaped row; `test_workflow_metrics.py` passes today without one.
- Bug class: migrating a required-field check without enumerating row shapes of the three backends. Siblings probed: Codex rows carry `ctx_nudge:"off"` and `loop_window:0` (`cli_worker.py:2663`), so they pass; Agy is the broken shape.

### C7R-02 (P2, reproduced)

`writes_of` raises for any action outside `{set, update, batch, get, list}` and for a batch item whose `op` is not `set` or `update`. `main` maps every exception to exit 2, and it does so after the mode is known (committed mode is `warn`, decision 509). The action vocabulary is "observed, not documented" (the module's own earlier docstring).

- Input (stdin JSON): `{"tool_name":"ArtifactData","tool_input":{"action":"delete","collection":"board","doc_id":"x"}}`.
- Observed: exit 2, `BLOCKED by question_guard: validation unavailable (ValueError: unknown or malformed ArtifactData action)`. `query` also gives exit 2; a `batch` with a `delete` op gives exit 2. A `set` on another collection gives exit 0.
- Expected: a call that cannot touch the guarded collection is not blocked, and a classification failure in `warn` mode warns.
- Impact: if the tool has any other action (delete, query, history, ...), the PM loses it for every collection.
- Minimal fix: fail closed only when the call can write the guarded collection or the vocabulary is configured. Put the action list in `question_guard` config, and honour `mode` for classification failures.
- Bug class: closed allowlist over an unverified external vocabulary. Siblings: batch items, `data` not a dict (already handled), `tool_input` not a dict (blocks, acceptable).

### C7R-03 (P2, reasoned)

`require_admission` refuses every start/send when any row has `tree_unverified` (`cli_worker.py:806`). `retire` refuses that row with no `--force` path (`cli_worker.py:2349` and `:2466`, unchanged lines), and `README.md:67` tells operators to "retire and restart incompatible rows".

- Path: a turn ends with the process tree unproven (`cli_worker.py:1998-2001` sets `tree_unverified`). From then on every `start` and `send` for all backends exits "process identity unknown; admission refused", and `retire --name <that row>` exits "owned tree exit unverified".
- Impact: the whole launcher is wedged until someone hand-edits `cli-workers.json`, outside the lock. The earlier behaviour only blocked that one worker.
- Minimal fix: count a `tree_unverified` row as occupying one slot instead of refusing everyone, and document the manual ownership recovery (or add an explicit acknowledged retire). Add a test of the wedge.
- Bug class: global refusal on one row's unknown state. Siblings: legacy rows with no `backend` also refuse globally, but `retire` works for them; busy rows with no PID retire with `--force`.

### P3 details

- **C7R-04.** `send` lost `--pid-checked` (`cli_worker.py` main), but `pm-supervisor.ps1:101` still says "send refuses until --pid-checked or retire --force", and `test_pm_supervisor.py:204` pins that text. `.agents/ORCHESTRATION.md:318` names it too (outside scope, already listed by the worker). Fix: change the text and test to `retire --force` only.
- **C7R-05.** `total_inject_chars` and `pm_events_max_chars` lost their upper bounds. The worker's own research row cites the documented SessionStart 10,000-character cap (`R3_MEMORY_HOOKS_TASK.md:56`), unverified for PostToolUse. A value above the documented cap is now accepted, and the host truncates the tail silently. Fix: keep the documented SessionStart cap as a protocol-bound source limit, or record the measurement that retires it.
- **C7R-06.** `settled_text` no longer drops or marks replaced rows. No structured supersession field exists, so the session-start index shows a replaced rule as live. Accepted by decision 630, but add a structured `Supersedes` column or a visible note.
- **C7R-07.** The guard compares the reopening quote with a PM-authored JSON file. Nothing proves the quote occurs in a user message, so a PM can author both sides. This is stronger than the old `user words:` regex but still self-attested; the README states it. Decision 631 binds model-quoted spans in the product, so this is a design residual.
- **C7R-08.** `CLAUDE_CLI_SUBAGENTS.md:46` still says "else 170K". `--loop-warning` help prints `default None` and `--advisor` says "default off", although both are now required via the profile or the flag.
- **C7R-09.** The task file (`:172`) lists `test_c7_probes.py` among the 25 suites behind "1,947 passed"; no such file exists in the tree or the index, so that count cannot be checked. `git status` also shows an uncommitted ` D .secrets/README.md` in this worktree; it is not in the reviewed diff and the PM must not commit it.
- **C7R-10.** `tool_guard.py:1323-1326` and `process_guard.py:1176-1183` still return 0 for unparsable hook stdin, while `question_guard` now blocks. `ctx_nudge.py:308-310` returns 1 on a bad setting, which the harness treats as non-blocking, so the worker sees nothing; the pending PM message is retained, which is correct. Pre-existing for the first two; record the invariant per hook.
- **C7R-11.** `advisor` accepts any non-empty text and passes it as the next argument of `claude --advisor`. A value starting with `-` is read as an option. Fix: refuse a leading `-`, as `--model` should also.
- **C7R-12.** When any of `inject_headings`, `note_inject_chars`, `total_inject_chars` is invalid, `session_context.py:371-382` prints only the diagnostic and skips every block. The old fail-safe still delivered the agreements. This is a deliberate tradeoff under the no-hidden-default rule; the diagnostic is visible.

### C7R-13 (process)

The configuration audit marks these rows as lacking consumer, override or effect proof: `claude_projects`, `recall_excerpt_chars`, `pm_compaction_near` (runtime), `inbox_max_chars` (shared override), native temp/cache override, `note_inject_chars`, `total_inject_chars`, and the native ACL commands. CLAUDE.md section 5 makes a row without an override and a refusal test a failed row. The worker admits this; the blocker is real.

## Class sweep over the 31 findings

| Finding(s) | Verdict |
|---|---|
| P6-01/02/10/17/18, W2-F6 (worker settings) | Fixed as a class: advisor, nudge, window, loop and timeout come from required profile keys; the negative clamp is removed (`cli_worker.py:312-322,2747-2764`). C7R-11 is a residual on advisor text. |
| P6-04 (admission) | Reservation sits under the registry lock for start and send of all three backends (`cli_worker.py:2577-2580`); two-thread contention test passes. C7R-03 is the wedge. |
| P6-07/08/09/19/20/21/22/23 (budgets) | Moved to `memory_hooks.json` and `guard_config.json` with refusal tests. C7R-05 and C7R-13 remain. `workflow_metrics` fix introduced C7R-01. |
| P6-13/14, W2-F1/F2/F8 (error to allow) | Fixed in `question_guard`, `pm_invariants`, `shell_targets`. Sibling gap C7R-10. C7R-02 is a regression from the fix. |
| P6-15/16 (backend default, silent omission) | Fixed (`cli_worker.py:2052-2060,2576-2582`); diagnostic present. |
| P6-03/05/06/11/12, W2-F3/F4/F5 (platform, home, scripts) | Profiles carry placeholders and a contained home, scripts require parameters. P6-06 stays unverified by design. Native temp/cache gap in C7R-13. |
| W2-F7 (prose cues in `brief_lint`) | Replaced by structured fields. No natural-language word list or cue regex remains in the owned `.py` files (grep of cue words over non-test sources found none). `TEST_SET_IDS` and `KINDS` are protocol-bound vocabularies. |

## Coverage

| Dimension | Result |
|---|---|
| Correctness and failure paths | Launcher lock, admission, registry parse and process identity checked; C7R-01/02/03. |
| Fail closed, no weaker gate | `question_guard`, lint gate, shell stat, `OpenProcess` identity are stricter; `--pid-checked` removal is stricter; C7R-05 relaxes a documented cap. |
| Admission, lock, containment | Mutex plus record lock correct on both platforms by inspection; Codex home strictly contained and canonical; child storage links refused. Clean apart from C7R-03. |
| Secrets | No `.secrets/` access by the reviewer; the hooks refuse private authority paths (`question_guard.authority_path`, `brief_lint.read_task_file`, `effective_home`). Clean. |
| Word lists and prose meaning | Clean in owned sources; `is_brief_message` keeps protocol tag markers only. |
| Hidden defaults and S23 | Source defaults removed; override and refusal coverage incomplete (C7R-13). |
| Exact NFC binding | Compared with NFC equality, no folding (`question_guard.py:237-241`); test covers it. Residual C7R-07. |
| Tests red then green | Three red proofs and three mutants are claimed in the task file and were not replayed here (`not_run`, superseded by the claimed runs). The tracked tests exercise the contracts. Gaps: no Agy-row metrics test, no wedge test, no unknown-action test. |
| Docs match code | C7R-04, C7R-08, C7R-09. |
| Blockers listed by the worker | Reproduced: the three outside importer files give 67 failed, 195 passed. The listed callers, P6-06 and P6-21 evidence, host checks and consumer-proof gaps are real and correctly scoped; none hides a defect. Not run: `test_pm_supervisor.py` (11 tests, PowerShell host). |

## Checks run (once each)

- `test_c7_contract.py`, `test_question_guard.py`, `test_workflow_metrics.py`, `test_brief_lint.py` through the slot limiter: 193 passed.
- `tests/unit/test_r3_audit_nonhook.py`, `test_r3_memory_hooks_session.py`, `test_r3_memory_hooks_tools.py`: 67 failed, 195 passed (the worker's outside-scope blocker).
- Probes: metrics with an Agy-shaped row (exit 1); `question_guard.py` stdin with four ArtifactData shapes (three exit 2, one exit 0).
- `not_run`: ruff, mypy, mutants, Linux, live workers, `test_pm_supervisor.py`.
- Scratch under `.tmp/c7-review/` removed; no process left running; no GB of note written.

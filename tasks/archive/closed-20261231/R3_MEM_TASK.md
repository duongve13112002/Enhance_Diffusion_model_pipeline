> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-MEM: PM memory across sessions and compactions (PM tooling only)

## Brief header (decision 336)

- **Goal:** the PM keeps the user's standing rules across sessions and compactions through one injected list, refusing gates, a periodic audit and a shared peer-rules file. User approval: 2026-10-29 14:14, "tui nghĩ làm cả 4 nha và áp dụng ngay sau đó nha".
- **Done check:** see "Finish line" below.
- **Scope:** `tools/agent-workflow/**` (hooks, linter, new gate, tests, README), `tasks/USER_STANDING_RULES.md`, `docs/shared/AGENT_PEER_RULES.md`, `tools/agent-workflow/doc_budgets.json`, `docs/agent-workflow.md` (pointer only). No `src/`, no product config, no live `.claude/settings.json`.
- **Run limit:** CPU only, no network, no paid calls, no GPU. Trivial: no.
- **R-IDs:** none (PM tooling, no product feature).

## Step 0

### 1. Unknowns and failure modes

| # | Unknown or failure mode | How I will settle it |
|---|---|---|
| U1 | Injection room. `total_inject_chars` is 9,500 (harness cap 10,000 per hook, `memory_hooks_config.py:17`). The note alone is cut at 8,000, peer rules are 3,560 characters, a standing list will be about 5-6K. All three do not fit in one hook output. | Second SessionStart hook command (own cap). Needs the live settings entry, which is PM-owned. Ordering of two hooks in one matcher group is an assumption until checked in the hooks doc. |
| U2 | `brief_lint.py` already exists (Git-write rule, optional `--require-footer`) but nothing calls it: `cli_worker.py start/send` has no lint call. | Extend it, wire the call into `start` and `send`. |
| U3 | A brief has no machine-readable kind (feature, code, review, docs). Rules "R-IDs for a feature task" and "mistake-#25 sets for a code task" cannot be decided from prose. | Require a `Kind:` header line (see Q2). Guessing the kind from words would be a hidden classifier. |
| U4 | Run profiles (`*.local.yaml`) are Git-ignored, so an approved-profile manifest cannot live in Git. Resolved profile is about 2,400 lines. | Tracked tool, untracked data (Q3). |
| U5 | `gpu_preflight.py` (+ `src/image_correction/gpu_preflight.py`) checks artifacts, GPU, leases, credentials, outputs. `scripts/r3_e2e/preflight_check.py` checks one finished job's record. Neither compares the resolved profile with values the user approved (mistake #8, #9). | Reuse both unchanged; add only the missing diff. |
| U6 | Hook failure modes: missing or BOM file, file over budget, file with CRLF, unreadable `doc_budgets.json`, worker session (must be skipped), a second hook crashing. | Fail open with a visible warning line, exit 0; Hypothesis tests on the rule-line parser and on budget cut/no-cut. |
| U7 | Audit agent reads transcripts. A raw `.jsonl` holds tool output, so secrets or large payloads could reach the agent. | A tracked stdlib extractor writes a user-messages-only digest; the agent reads the digest and never the raw file. |
| U8 | Windows and Linux (CLAUDE.md s4): paths, CRLF, `python -I` (no sibling imports, no PYTHONUTF8). | Load siblings by file path as `session_context.py` does; read bytes as `utf-8-sig`; tests use `tmp_path`. |
| U9 | Editing CLAUDE.md/AGENTS.md is not needed: the new file is linked from `docs/agent-workflow.md` and the README table only. Both copies stay byte-identical. | No edit to the pair (flag if a pointer is wanted: Q4). |

### 2. Questions (ranked, with recommendation)

1. **Where does the whole-injection go?** Recommend a second hook `hooks/standing_rules.py`: peer rules, then standing list, whole; over its budget it prints a loud `OVER BUDGET` line and still prints the file uncut, up to its own 10,000 cap. `session_context.py` then loses the USER AGREEMENTS heading from `inject_headings`; the note keeps `IN-FLIGHT` and `NOW`. The PM adds the entry to the live settings file (`settings_drift.py` then shows 0 drifts). Alternative: one hook, cut NOW to about 1,500 characters. That loses state, so no.
2. **How does the linter know a brief's kind?** Recommend a required header line `Kind: feature|code|review|docs|scout|trivial` plus `R-IDs:` for `feature`. `cli_worker.py start` and `send` run the lint before launching and refuse (exit 2, findings printed); `--lint-waive "<reason>"` is logged in the job record. Reject `build_briefs.ps1` as the home (untracked, bypassable); it stays unchanged.
3. **Approved-profile manifest: where and how big?** Recommend untracked `.tmp/pm-state/approvals/<run>.json` (flattened resolved profile at approval time + `approved_changes: [{key, from, to, source}]`), made by `run_approval_gate.py record` after the user's OK; `check` refuses on any added, removed or changed key not listed. Tool and tests tracked, data local. Alternative: watch-list of about 30 outcome keys; it misses the keys I do not think of, so no.
4. **Standing list size and content.** Recommend budget 6,000 characters (peer rules 3,560 + list 6,000 + notices stay under 10,000), about 35 one-line rules from the continuation note, the 58 memory files and the mistake log. Only rules the user stated; PM habits stay in memory. A rule already in CLAUDE.md is a link only (decision 165). Rules with no mechanical check say `remembered only` and are the audit's first targets. Do you want a pointer line in CLAUDE.md/AGENTS.md? Recommend no (those files are near their 29,000 budget).
5. **Audit agent profile.** Recommend `scout` profile (150K window, 5m TTL, git-guard readonly), Sonnet, effort high, one-shot, started by the PM once a day while work is active and before every GPU round; output only `.tmp/pm-state/audit/audit-<date>.md`.

### 3. Plan (files)

| Item | New or changed file | Check |
|---|---|---|
| 1 | `tasks/USER_STANDING_RULES.md` (new); `hooks/standing_rules.py` (new); `doc_budgets.json` (+2 entries); `settings.example.json` (+1 hook); `session_context.py` and `memory_hooks.json` (drop the agreements heading, note points to the file); `tests/test_standing_rules.py`; continuation note reduced to a pointer by the PM (untracked) | Hook output contains the file whole; over-budget file prints the OVER BUDGET line and is not cut; missing file prints a warning, exit 0; worker session prints nothing |
| 2a | `brief_lint.py` (+ rules below), `cli_worker.py` (call in start and send), `tests/test_brief_lint.py` | Each rule has a failing and a passing brief; Hypothesis: the wording rule and the Git-write rule never raise and are stable under whitespace/Unicode changes |
| 2b | `tools/agent-workflow/run_approval_gate.py` (`record`, `check`), `tests/test_run_approval_gate.py`, `.agents`-free; README row; `gpu-live-run` skill text gets one line naming the gate | Unlisted change refused; listed change passes; missing manifest refused; resolved through `load_runtime_settings` |
| 3 | `tools/agent-workflow/audit_brief.md`, `audit_extract.py`, procedure section in `docs/agent-workflow.md` (pointer), tests for the extractor | Extractor emits user text only (a tool-result line, a `.secrets` path and an assistant line are dropped in the fixture) |
| 4 | `docs/shared/AGENT_PEER_RULES.md` (byte copy), `tests/test_peer_rules.py`, injected by `standing_rules.py` | SHA-256 equals `E4F83671...03559`; text unedited |

Lint rules from `pm-mistake-log.md` that have a mechanical check: #25 (code brief names the five test sets and importers), #26 (every slice id of the task file's table appears in the brief or is named as left for later; needs `Task file:` header), #27 (`ANTHROPIC_BASE_URL` followed by "empty", "blank" or "=" is refused; "unset" required), #12/#18 (absolute `-PromptPath`/`-Workspace` for gemini scripts), #14 (heredoc or `python -c` with newlines in a brief), footer (verbatim `tasks/AGENT_BRIEF_FOOTER.md`, hash compared), #8/#9 (a brief that starts a multi-job GPU or paid run must name the one-job smoke and the approved-profile manifest). Not mechanical, so they go to the standing list as `remembered only`: #1-#7, #10, #11, #15-#17, #19-#24.

Config audit: Configuration impact is **None** for product runtime (no `src/`, no profile). New tooling values (budgets, lint waiver) live in `doc_budgets.json`, `memory_hooks.json` and the CLI flags; retained literals: the peer-rules SHA (artifact-bound), the harness cap 10,000 (protocol-bound, already in `memory_hooks_config.py`), the standing-list line grammar (protocol-bound).

### 4. Finish line (checkable)

1. `USER_STANDING_RULES.md` exists, one line per rule with source and check, within its budget in `doc_budgets.json`; `session_context.py --budgets` style check shows no new over-budget file.
2. Running `standing_rules.py` with a sample event prints the peer rules and the whole list; with the list padded over budget it prints the OVER BUDGET line and the full text.
3. `brief_lint.py` refuses fixtures for each rule above and passes the real footer-bearing briefs I sample from `.tmp/pm-state/briefs/` that were accepted; `cli_worker.py start --message-file <bad brief>` exits non-zero before any process starts.
4. `run_approval_gate.py check` refuses a profile with one unlisted change and passes after `record`.
5. `audit_brief.md` + extractor test pass; one dry run of the extractor on a copy of a real transcript produces a user-only digest (no secret path, no tool output).
6. `sha256(docs/shared/AGENT_PEER_RULES.md)` equals the pinned value; test passes.
7. Focused tests through `test_slot.py` at `-n 2` with `ANTHROPIC_BASE_URL` unset; Ruff, flake8, mypy once on the changed files, outputs quoted.

## PM answers (2026-10-29, Step 0 approved)

Q1-Q4 as recommended. Q5 changed by the user ("gọi agent kiểm tra định kỳ ... tui suggest dùng haiku 5.5"): audit model Haiku 5.5, effort high, profile `scout`, one-shot, read-only; daily while work is active, before every GPU round, once after T-MEM; input = extractor digest + `tasks/USER_STANDING_RULES.md`; per rule met / not met / cannot tell + evidence path; the PM verifies every "not met". Standing list gets a line at the top pointing to `tasks/DECISIONS_INDEX.md`.

## Steps

1. Peer rules: `docs/shared/AGENT_PEER_RULES.md` written; SHA-256 `E4F83671...03559`, 3560 bytes, equal to the source copy (PowerShell `Get-FileHash`). Pin test in `tests/test_standing_rules.py`.
2. Standing list `tasks/USER_STANDING_RULES.md` (28 rules S01-S28, 5.5K chars, budget 6000 in `doc_budgets.json`); hook `hooks/standing_rules.py` (own cap, OVER BUDGET line, uncut); `settings.example.json` has the entry first in the SessionStart group; `test_guard_settings.py` updated (3 hooks, index 2 for tool_health). `session_context.py` unchanged: the note's `## USER AGREEMENTS` heading stays injected, the PM reduces it to a pointer.
3. Brief gate: `brief_lint.py` extended (`lint_message`, `Finding`, rules below); `cli_worker.py` `lint_gate` called by `start`/`send` before the registry lock, `--lint-waive` logs to `.tmp/pm-state/lint-waivers.jsonl`; four existing cli_worker test files get an autouse fixture that stubs `lint_gate` (they start workers with one-word briefs).
4. Run gate: `run_approval_gate.py record|approve|check` (JSON-pointer diff of `load_runtime_settings(...).settings`), manifest under `.tmp/pm-state/approvals/`. Tests: `tests/test_run_approval_gate.py`, includes a real profile (`configs/evaluation/r3-gen-8gb.example.yaml`).
5. First focused run: `test_standing_rules` + `test_guard_settings` + `tests/unit/test_r3_audit_nonhook.py` + `test_brief_lint` + `test_run_approval_gate` all pass (131 + 55).
6. TODO: audit brief + extractor + tests; docs (README rows, `docs/agent-workflow.md` procedure, brief header section below, gpu-live-run line); Ruff/flake8/mypy; mutants; cleanup of `.tmp/t-mem`, `.tmp/approval-gate-tests`.

## Brief header for the PM (accepted `Kind:` values)

Put these lines at the top of every brief (after the `[NEW TASK: X]` line). `cli_worker.py start` always lints; `send` lints fully when a line opens with `[NEW TASK` (any case) or a `Kind:` header stands outside a fence (T-INV-FIX A1), other messages get the always-rules.

| Kind | Use for | Extra requirement |
|---|---|---|
| `feature` | new or changed behaviour tied to requirements | `R-IDs:` line with at least one `R-<n>`; class test sets |
| `code` | code, config, contract or tool change | class test sets |
| `review` | review of a diff | class test sets |
| `docs` | documentation only | none |
| `scout` | read-only discovery or audit | none |
| `run` | GPU, paid or multi-job live run | text names the one-job smoke, `run_approval_gate.py check` and `gpu_preflight` |
| `trivial` | wording or one config value | none (a `configs/` change is `code`) |

Class test sets (mistake #25) for `feature`/`code`/`review`: name `rg -l "configs/" tests` (or "configs sweep"), `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, the digest-pin suites, and every test importing a changed module. A diff with none of these effects writes one line `Test sets: not applicable: <reason, at least 10 characters>`.

```
[NEW TASK: T-X]
Kind: code
R-IDs: R-261, R-225        (feature only)
Task file: tasks/R3_X_TASK.md      (optional; every id of its `Slice` table must then appear in the brief)
Test sets: not applicable: tooling only, no configs, no src module      (or name the six sets in the text)
```

Other rules on every message: no worker Git writes; `ANTHROPIC_BASE_URL` never "empty" (write "`ANTHROPIC_BASE_URL` unset (remove the variable, never set it to empty)"); gemini script paths relative; no multi-line inline Python. A complete brief also carries `tasks/AGENT_BRIEF_FOOTER.md` verbatim.

## Completion report

1. **Work completed.** New: `tasks/USER_STANDING_RULES.md` (28 rules, 5,560 of 6,000 characters), `hooks/standing_rules.py` (second SessionStart hook, own 10,000 cap), `docs/shared/AGENT_PEER_RULES.md` (byte copy, SHA-256 `E4F83671...03559`), `run_approval_gate.py` (`record|approve|check`), `audit_extract.py` and `audit_brief.md` (Haiku 5.5 audit digest and brief), four test files. Changed: `brief_lint.py` (Kind, R-IDs, class test sets, run gates, slice ids, footer, `ANTHROPIC_BASE_URL`), `cli_worker.py` (`lint_gate`, `--lint-waive` on start/send, waivers logged), `doc_budgets.json`, `settings.example.json`, `test_guard_settings.py`, autouse `no_brief_lint` fixtures in three cli_worker test files, `tools/agent-workflow/README.md`, `docs/agent-workflow.md` (5,997 of 6,000).
2. **Result and evidence.**
   - unit: 339 passed (`test_standing_rules`, `test_brief_lint`, `test_run_approval_gate`, `test_audit_extract`, `test_guard_settings`, three cli_worker files, `tests/unit/test_r3_audit_nonhook.py`) via `test_slot.py` at `-n 2`, `ANTHROPIC_BASE_URL` removed. One test was added after that run (`test_the_class_sets_are_required_for_feature_code_and_review_only`); `test_brief_lint` and `test_run_approval_gate` then ran 56 passed in the mutant baseline.
   - CPU live: the hook run as the harness runs it (`python -B -I`) injects 9,248 characters; a worker session injects nothing. The extractor dry run read 19 real user messages with no tool output, assistant text or secret.
   - `ruff format --check`: `13 files already formatted`. `ruff check`: `All checks passed!` (config `tools/agent-workflow/ruff.toml`). mypy `--strict` win32: `Success: no issues found in 5 source files`. mypy linux: one error, `cli_worker.py:589 Module has no attribute "WinDLL"`, in code from commit 457d302bc, not this task, left as is.
   - flake8 (default 100-column config): E501 only, also on the pre-existing `cli_worker.py`; no other code. The project gate for `tools/` is ruff.
   - Mutants (scratch copy, focused tests, `-n 2`): 7 of 7 killed (footer check off, feature without R-ID, `ANTHROPIC_BASE_URL` unset check off, review without class sets, gate accepts no source, gate ignores removal value, gate misses changed values). The first run left the review-kind mutant alive; the test named above killed it.
   - Real briefs: 25 recent files in `.tmp/pm-state/briefs` linted: `kind` 25, `footer` 21, `inline-python` 2, `base-url-unset` 2, `git-write` 2. They predate the `Kind:` header and are stored without the footer, so those two counts are expected.
   - `not_run`: full suite, Windows+Linux CI, any GPU or paid call, the live Haiku audit run (needs the PM's go and the settings entry first).
3. **Important changes.** A second hook, not a bigger first one, because the harness drops anything past 10,000 characters per hook. The approval gate reuses `gpu_preflight` and `preflight_check` and adds only the profile-vs-approval diff. Rejected: a pointer in CLAUDE.md/AGENTS.md (user rule), editing the peer rules text.
4. **Problems and risks.** The edit adding one gate line to `.claude/skills/gpu-live-run/SKILL.md` was denied; not retried. Nothing is active until the PM adds the settings entry below. `send` lints fully only when the first line starts with `[NEW TASK`.
5. **Configuration audit.** Configuration impact: None for product runtime (PM tooling only). Literals: 10,000 cap `protocol-bound`; `Sxx | rule | source | check` grammar `protocol-bound`; peer SHA-256 `artifact-bound`; 1,500 / 40,000 / 3-day digest defaults are CLI flags (`configurable`, override tested); brief kinds `protocol-bound` (table above). Budgets (6,000, 3,600) live in `doc_budgets.json`.
6. **Current status:** REVIEWING (built, tested, uncommitted).
7. **Already done:** everything above is on disk, uncommitted, in worktree `r3-mem`.
8. **The next agent must do:**
   - (a) Add the settings entry: file `.claude/settings.local.json`, key `hooks.SessionStart[0].hooks`, FIRST in the group with matcher `startup|resume|compact`: `{"type":"command","timeout":30,"command":"<VENV_PYTHON>","args":["-B","-I","<PROJECT_ROOT>/tools/agent-workflow/hooks/standing_rules.py"]}` with the real paths; `settings_drift.py` must then report 0 drifts.
   - (b) Shorten the continuation note's `## USER AGREEMENTS` to one pointer line.
   - (c) Add the gate line to the `gpu-live-run` skill.
   - (d) Run the first audit once after T-MEM lands (`audit_extract.py`, then the `audit_brief.md` brief to Haiku 5.5, effort high, profile `scout`).
   - (e) Commit.
9. **Must not be repeated:** the format/ruff/mypy checks and the mutants on these bytes; the pre-existing `WinDLL` mypy error is not this task's.
10. **Lessons learned:** none recurring.

## Handoff

Current status: REVIEWING (built, tested, uncommitted). Already done: Completion report items 1-2. The next agent must do: item 8. Must not be repeated: item 9. Evidence: 339 passed, 7/7 mutants killed, ruff and mypy results as written above.

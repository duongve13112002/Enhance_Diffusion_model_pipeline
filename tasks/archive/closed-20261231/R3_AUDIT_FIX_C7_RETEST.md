> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# C7 fix round 1: fresh retest (R-261)

Reviewer: Sonnet 5.5 (`claude-sonnet-5-5`), diff only (`git diff 8aec9330 a9a8720c`, read through git). One of two retesters (Gemini is the other). No code edits, no Git writes, no network, no `.secrets/` access.

## Step 0 (read-only role, plan atop the report)

1. Read the dispositions (task file from line 179), both finding lists and the diff of each fixed file.
2. Probe G-1 (rule regex plus normaliser) and the P2 fixes by calling functions with inputs, scratch under `.tmp/c7-retest/`.
3. Run once through `test_slot.py` the C7 contract and the three importer suites.
4. Sweep the listed sibling classes and check the changed lines for regressions only.
5. Write the per-finding table, new findings P0-P3, verdict.

## Verdict: ACCEPT

All 18 findings are fixed or not a defect. No new P0-P2. Three new P3 notes (none blocks). Acceptance still depends on PM-owned items (see "Open, not code").

## Per-finding table

| ID | Disposition | Evidence |
|---|---|---|
| C7R-01 P2 | **Fixed** | Probe (`probe2.py`, scratch registry with Agy, Codex, valid Claude, Claude with `+00:00` timestamp, empty hooks, no-backend, bad timestamp, non-object rows; `workflow_metrics.py --json`, three runs incl. `--since` with offset and plain date): exit 0 each time. Agy and Codex rows are skipped (`workflow_metrics.py:79-82`); the four bad rows each print `skipped worker <name>: <reason>` on stderr and the report still lists the valid rows. Test `test_review_metrics_skips_nonclaude_and_reports_bad_rows` passes. |
| C7R-02 P2 | **Fixed** | Probe `writes_of(tool_input, "questions")`: delete/query/set on `board` -> `([], [])`; batch with a `delete` op on `board` -> `([], [])`; delete/history on the guarded collection and batch `delete` item -> a problem string (follows mode, `question_guard.py:318-331`: warn prints `additionalContext`, exit 0); explicit item collection overrides the inherited one; missing collection -> problem; `get` -> `([], [])`. Test `test_review_artifact_action_scope_and_mode` passes. |
| C7R-03 P2 | **Fixed (wedge removed), residual P3 (N-3)** | `require_admission` counts a `tree_unverified` row as one occupied slot (`cli_worker.py:808-811`) instead of refusing everybody; send/resume/retire/name reuse of that row are refused (`:2359-2361`, `:2594-2595`, `:2607-2608`). Tests `test_review_unverified_tree_reserves_one_slot_without_global_wedge[claude/codex/agy]` and `test_review_quarantined_target_cannot_be_reused_or_retired[start/send/retire]` pass. README `:67` states the quarantine. |
| C7R-04 P3 | **Fixed** (owned files) | `pm-supervisor.ps1:101` now says "verify no owned process remains before retire --force"; `--pid-checked` appears only in the new test that asserts its absence. `.agents/ORCHESTRATION.md` is PM-owned; the worktree shows it modified now by another task, not in this diff, not verified here. |
| C7R-05 P3 | **Fixed** | `HOOK_CONTEXT_MAX_CHARS = 10_000` caps `total_inject_chars`, `standing_rules_chars`, `worker_inbox_max_chars`, `pm_events_max_chars` (`memory_hooks_config.py:71-95`); `bound_context` applied in `ctx_nudge.emit_context`, `standing_rules.build_context` and the `session_context` diagnostic path. The 10,000 figure is the worker's cited host limit; not re-verified here (no network). Test `test_review_hook_budget_cannot_exceed_transport` passes. |
| C7R-06 P3 | **Fixed** (disclosure) | `settled_text` header now reads "Decision index (newest first; historical rows may be superseded)"; recall docstring and README agree. Test `test_review_settled_index_explicitly_labels_historical_rows` passes. |
| C7R-07 P3 | **Fixed** (disclosure) | README `:314` states that the guard binds to the PM record and does not authenticate it; test `test_review_question_evidence_documents_its_trust_boundary` passes. Design residual stays accepted. |
| C7R-08 P3 / G-5 P2 | **Fixed** | `CLAUDE_CLI_SUBAGENTS.md` no longer says 170K; lists the six profile keys; `--loop-warning` and `--advisor` help drop "default %(default)s"/"default off"; `PM_POLICY.md` drops "`--loop-warning 5`" default. Test `test_review_claude_help_and_guide_use_profile_semantics` passes. |
| C7R-09 P3 | **Fixed** (citation) / PM item | `test_c7_probes` is no longer cited in the task file at `a9a8720c` (`git show` + grep: no match). ` D .secrets/README.md` still appears in `git status` of this worktree; not in the diff; PM must not commit it. I did not open the path. |
| C7R-10 P3 | **Fixed** | `process_guard.main` and `tool_guard.main` now refuse malformed/nameless events and empty shell commands with exit 2 (`process_guard.py:1175-1202`, `tool_guard.py:1322-1344`); `ctx_nudge` emits a visible diagnostic and returns 0 without consuming the inbox. Siblings: `pm_invariants`, `tool_monitor`, `worker_progress` are PostToolUse observers with a documented fail-open policy (`pm_invariants.py:19-22`); `codex_guard`/`agy_guard` have their own failure replies. Test `test_review_enforcement_hooks_refuse_invalid_event[process_guard/tool_guard]` passes. |
| C7R-11 P3 | **Fixed** | `model_id` (`cli_worker.py:267-275`) refuses empty, leading `-`, whitespace and non-printable; applied to profile `advisor`/`model`, `claude_entry`, `build_command` and the stored-row resume check (`:2686-2689`). Tests `test_review_claude_option_like_ids_are_refused[advisor/model]` pass. |
| C7R-12 P3 | **Fixed** | A bad note setting keeps the user-agreements section within `room` (`session_context.py:372-402`); only a missing total yields the diagnostic alone. The fallback heading `"## USER AGREEMENTS"` is a source literal that matches the committed heading; classify as `safety-bound` (agreements must survive). |
| C7R-13 P2 (process) | **Fixed** (evidence present) | Consumer/override/refusal tests now exist: `claude_projects` (`test_review_transcript_root_override_is_used_by_purge`), `recall_excerpt_chars`, `pm_compaction_near`, `inbox_max_chars`, `note_inject_chars`, `total_inject_chars`, scratch root to TEMP/cache (`test_configured_scratch_root_binds_temp_and_cache`), git/PowerShell/icacls commands (`test_configured_absolute_acl_command_reaches_runner_and_invalid_is_refused`). Real ACL qualification stays `not_run` (host), listed by the worker. |
| G-1 P1 | **Not a defect (not reproduced; confirmed)** | The committed `rule_row_pattern` is `(?m)^(S\d{2})\s*\|` at `feadf79d`, `6e74b8bf`, `8aec9330` and `a9a8720c` (`git show <rev>:...guard_config.json`); the pattern Gemini quotes (`^S(\d{2})\b`) is in none of the four. Probe (`probe1.py`, real config and real `tasks/USER_STANDING_RULES.md`): `known_ids` returns `['s01'...'s06']`, n=31 (S included, casefolded); `checked_against_problem` for rules `["S03"]` -> `None`, `["S03","S01"]` -> `None`; lowercase `["s03"]`, bare `["03"]`, `["S3"]` -> `invalid typed ID` (intended, typed IDs are `S\d\d`); absent `["S99"]` -> `names ids that do not exist: S99`. Decisions: 635 ids read, `299` accepted, unknown `99999`/`299e` refused. Both sides use the same `casefold`, so no mismatch arises. |
| G-2 P2 | **Fixed** | `recall.py:413` is now `re.compile(r"[^\W_]+")`; test `test_review_settled_keywords_are_individual_unicode_words` passes. Sibling sweep: grep for a doubled-backslash class escape inside a raw string (`r"...[^\\W...`) over all `tools/agent-workflow/*.py`: no match. |
| G-3 P2 | **Fixed** | `_has_footer` requires a non-empty `_clean(footer)` (`brief_lint.py:67-69`); main's `--require-footer` uses it. Tests `test_review_empty_canonical_footer_cannot_pass["", "   \n\t"]` pass. |
| G-4 P2 | **Fixed** | Slice coverage searches `_strip_footer(text)` (`brief_lint.py:272-278`); `_has_footer` returns False when no footer heading exists (`text[len(text):]` is empty). Test `test_review_slice_id_in_footer_does_not_cover_task_slice` passes. |

## New findings (changed lines only)

| ID | Sev | File:line | Summary | Evidence |
|---|---|---|---|---|
| N-1 | P3 | `hooks/question_guard.py:41-42` | The guarded collection is matched by exact string. A write to `"questions "` (trailing space) or `"QUESTIONS"` is classified "outside" and skipped silently. | `reproduced` (probe: `writes_of({"action":"set","collection":"questions ","data":{}}, "questions")` -> `([], [])`; same for upper case). Impact: only if ArtifactData folds case/space, which is unverified; the PM is the only caller and the mode is `warn`. Minimal fix: treat a target whose `strip().casefold()` equals the guarded name, but is not equal to it, as unclassified. |
| N-2 | P3 | `cli_worker.py:808-811`, `README.md:67` | Recovery of a quarantined `tree_unverified` row has no supported command; `retire` refuses even with `--force`. With `project_busy_cap` 5, five such rows block every start again (the wedge returns after the cap). The README says "before registry recovery" without naming the procedure. | `reasoned`: path = five turns end with `tree_unverified` -> `occupied` reaches the cap -> every `start`/`send` refused, rows cannot be retired. Minimal fix: document the manual registry edit under the lock or add an explicit acknowledged retire. |
| N-3 | P3 | `workflow_metrics.py:79-84` | A registry row without `backend` is skipped with a stderr line instead of being analysed as before. | `reproduced` (probe row `legacy`: `skipped worker legacy: unrecognized stored backend`). Consistent with admission, which also treats a missing backend as unknown identity; nonblocking. |

## Class sweep check

| Class | Siblings listed by the implementer | Result |
|---|---|---|
| Row shapes per backend (C7R-01) | task-file-only Agy row, Codex row, valid Claude, missing hook config, bad timestamp | All probed again above; also non-object row and a timezone-aware timestamp. No sibling missed. |
| Closed allowlist over unverified vocabulary (C7R-02) | out-of-scope ops, unknown single and batch ops in warn/block, set/update/read | Probed. Missed sibling: collection spelling (N-1). |
| Global refusal on one row (C7R-03) | three backends, malformed and missing PID, reservation contention | Tests present; residual N-2. |
| Fail-open on bad input (C7R-10) | PreToolUse guards, PostToolUse nudge, monitors | Verified; `pm_invariants`/`tool_monitor`/`worker_progress` fail open by documented design. |
| Raw-string class escape (G-2) | normalizer, recall query split, ticked term, decision row regex | Grep over all `tools/agent-workflow/*.py` found none left. |
| Empty-string "in" checks (G-3/G-4) | brief parser guards | Footer and slice checks both go through `_strip_footer`/`_has_footer`; no other `"" in text` use found in the changed lines. |

## Checks run (once each)

- One pytest through `test_slot.py`: `tools/agent-workflow/tests/test_c7_contract.py`, `tests/unit/test_r3_audit_nonhook.py`, `tests/unit/test_r3_memory_hooks_session.py`, `tests/unit/test_r3_memory_hooks_tools.py` with `-n 2 --dist loadfile`: **349 passed in 13.17 s**. The tree under test is the current worktree (it also carries other tasks' uncommitted edits, `git status`: `.agents/ORCHESTRATION.md`, two Codex hook-probe tests), not byte-identical `a9a8720c`.
- Two probe scripts (`probe1.py`, `probe2.py`) through the limiter, by calling functions and `workflow_metrics.py` against a scratch registry. No attack fixtures.
- `not_run`: ruff/mypy (author's claims not replayed), mutants (author's five claimed, not replayed), `test_pm_supervisor.py`, `test_config_key_effect`, hash-scope, JSON-depth, digest-pin suites and the configs sweep (not applicable: no application profile or pin changed), Linux, live workers.

## Open, not code

- `.agents/ORCHESTRATION.md:308,313,314,318` is PM-owned; the author reports it stale. Do not accept until the PM has migrated it.
- ` D .secrets/README.md` must not be committed (PM verifies).
- P6-06 offline bootstrap evidence and host ACL/transport qualification remain with the PM, as the author states.

## Handoff labels

- **Current status:** all C7R-01..13 and G-2..G-5 fixed, G-1 confirmed not a defect; verdict ACCEPT with three P3 notes.
- **What was already done:** diff read, G-1 probed with real config, metrics and question-guard probes, 349-test run.
- **What the next agent must do:** PM migrates `.agents/ORCHESTRATION.md`, verifies the `.secrets/README.md` status, decides on N-1..N-3 (optional).
- **What must not be repeated:** re-probing G-1 (the regex has been `^(S\d{2})\s*\|` in every revision) and rerunning the 349 tests on the same bytes.

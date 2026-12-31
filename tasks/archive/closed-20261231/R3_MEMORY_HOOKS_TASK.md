> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MEMORY-HOOKS: session memory hooks (decision 353)

Developer `sonnet-memory-hooks` (Claude Sonnet 5.5, effort high). Worktree `r3-memory-hooks`, branch `r3-memory-hooks-20261015`, base `9db4eb2f`. Requirements: none (PM tooling; no R-ID applies). Brief: WP-02, WP-07, WP-09, WP-10, WP-12, WP-15 of [R3-fable-workflow-review](../docs/note/R3-fable-workflow-review.md).

## Brief header

- **Goal:** the six hook/tool changes below, each with unit tests, in one run.
- **Done check:** new tests in `tests/unit/` pass under the test slot; `ruff format --check` and `ruff check` clean on changed files; replaying the hooks on a fixture note, fixture repo and fixture index gives the expected output; every injected block fits the documented 10,000-character cap.
- **Scope:** `tools/agent-workflow/hooks/{session_context,precompact_snapshot,ctx_nudge}.py` (ctx_nudge only if Q3 is approved), `tools/agent-workflow/recall.py`, new `tools/agent-workflow/supervisor_events.py`, new `tools/agent-workflow/memory_hooks.json`, `tools/agent-workflow/README.md`, `docs/agent-workflow.md`, `tests/unit/test_r3_memory_hooks*.py`, this file. Not touched: `cli_worker.py`, `settings.example.json`, live `.claude/settings*.json`, `tasks/DECISIONS_INDEX.md`, `.tmp/pm-scripts/`, `doc_budgets.json` limits.
- **Run limit:** CPU only; no network beyond official docs; no GPU, no paid calls.
- **Trivial:** no.

## Step 0

### Unknowns and failure modes

- **Path correction (PM message):** hooks live in `tools/agent-workflow/hooks/`, not `tools/agent-workflow/`; `WORKFLOW_GUARD.md` is untracked, so hooks are documented in `tools/agent-workflow/README.md` and `docs/agent-workflow.md`.
- **10,000-character cap.** Documented: a hook's `additionalContext` and plain stdout are capped at 10,000 characters; the excess is saved to a file and replaced by a path plus a 2,000-character preview, and Claude is not asked to read the file. `session_context.py` today allows 8,000 for the note sections alone, plus the decision index and budget lines, so adding IN-FLIGHT, branches, pending rows and the settled head can push the total over the cap and silently lose the tail (possibly the agreements).
- **PreCompact cannot inject.** Documented: PreCompact receives `trigger` and `custom_instructions`; its `systemMessage` and `continue` fields are discarded. The snapshot reaches the model only because SessionStart (`compact`) re-reads the note, and `session_context.py` injects only `## USER AGREEMENTS` and `## NOW`. A copied `## IN-FLIGHT` inside `## AUTO SNAPSHOT` would be written but never injected.
- **PM inbox is not delivered today.** `ctx_nudge.py:264` reads the inbox only for `--role worker`; `cli_worker.py notify` also refuses a worker that is not `busy`. WP-12 needs the PM side of the hook to read an inbox file.
- **"Step 0 ready" is not a registry state.** `cli-workers.json` rows carry `status`, `turns`, `label`, `last_used`, no turn type. A busy-to-idle transition is detectable only with remembered previous status.
- **Batch branch changes per batch** (`r3-batch-20261011` now); hardcoding fails, a missing value must not be silently guessed.
- **Decision rows** have four columns (`| N | date | text | link |`), suffix ids (`188a`), "Amends 330." / "Amends 333(1)." phrasing, and no `applied:` marker yet (rows 340-353 will fail the lint until the PM fills them).
- **Hostile input:** U+2028 in the note, BOM, CRLF, huge or non-UTF-8 files, missing git, git hang (timeout), detached HEAD, worktree paths with spaces or non-ASCII, rows with `|` inside backticks, hook running in a worker (must stay silent, existing switch).
- **CI:** `cpu-ci.yml` ignores `tools/agent-workflow/**`; changes there trigger no CI, but `tests/unit/` changes do, and CI is Ubuntu: tests must not assume Windows paths or a `.venv` layout.

### Questions (ranked, each with a proposed answer)

1. **Total injection budget and priority.** Proposal: new validated `total_inject_chars` (default 9,500, hard maximum 10,000 as the documented cap) in `memory_hooks.json`. Blocks in priority order: note sections (agreements, NOW, IN-FLIGHT; existing 8,000 cap becomes a config value), pending-`applied` rows, unmerged branches and worktrees, settled head, newest decisions, budget warnings. Each lower block is clipped to the remaining space with a visible "[cut]" marker; the note block is never cut by a lower block. If you prefer a fixed per-block split, say so.
2. **IN-FLIGHT delivery.** Proposal: do both: `precompact_snapshot.py` copies the PM's `## IN-FLIGHT` into the snapshot (dated record, as briefed) and `session_context.py` injects `## IN-FLIGHT` directly from the note (added to the configured injected headings, not to the snapshot, so nothing is injected twice). An absent section is reported once as "no IN-FLIGHT section" in the snapshot.
3. **PM inbox delivery (WP-12).** Proposal: `supervisor_events.py` appends to `.tmp/pm-state/inbox/pm.events.md` (atomic, same claim-by-rename protocol), and `ctx_nudge.py --role pm` delivers it once with a `[supervisor-event]` prefix. This is a small change to `ctx_nudge.py` that the brief does not list; it needs no settings change if the live PM hook already runs `--role pm` (I will only read the live setting, not edit it). "Step 0 ready" = a worker that went busy to idle with `turns == 1`; later turns say "turn done". The PM-supervisor line I give you is the one call that runs `supervisor_events.py` on each poll. Alternative without touching `ctx_nudge.py`: none that delivers to the PM, so please approve the edit or say to stop.
4. **Config location.** Proposal: new tracked `tools/agent-workflow/memory_hooks.json` holding `batch_branch`, `git_timeout_seconds`, `max_branch_lines`, `max_worktree_lines`, `settled_max_chars`, `settled_head_chars`, `applied_from_decision` (340), `pending_rows_max`, `total_inject_chars`, `inbox_max_chars`; every field required and validated, a missing or invalid field makes the affected block print a visible "not configured: <field>" line (the hook still exits 0), no source default. The PM edits `batch_branch` when the batch changes. Alternative: read the batch branch from the first `git branch --no-merged` line in `.tmp/pm-state/branches.md` (untracked, so not testable in CI): I prefer the JSON.
5. **WP-15 marker and lint.** Proposal: marker `applied: <path>[, <path>...]` or `applied: pending`, written anywhere in the row; no column is added (I may not edit `DECISIONS_INDEX.md`, and a column would break `recall.py` and `session_context.py` row parsing). Lint = `supervisor_events.py`-independent module `tools/agent-workflow/decisions_applied.py` with CLI exit 1 when a row at or above `applied_from_decision` lacks the marker; session start lists `pending` ids and one count line for unmarked rows. Unit tests use fixture indexes only, so CI does not fail on the live index before the PM fills the markers.

### Plan

What exists: `session_context.py` (note sections, newest 8 decisions, budgets), `precompact_snapshot.py` (git status, busy workers, Gemini jobs), `recall.py` (sqlite FTS; `DECISION_ROW`), `ctx_nudge.py` (worker inbox), `cli_worker.py notify`, `cli-workers.json` registry. Missing: everything in the goal table.

| Step | Work | Finish check |
|---|---|---|
| 1 | `memory_hooks.json` + a shared loader/validator (one function used by hooks, recall, helper); refusal and override tests | tests: missing field, wrong type, negative, above-cap each refused with a named field; override changes output |
| 2 | WP-07 branch and worktree block (read-only `git branch --no-merged <branch>`, `git worktree list --porcelain`, bounded by timeout, line caps, `--` and a validated ref name, `-C ROOT`) | fixture repo with merged and unmerged branches and a second worktree; timeout test with a fake `git` command; no git writes |
| 3 | WP-02 snapshot copy of `## IN-FLIGHT` (+ injected by session_context, Q2) | replay on a fixture note: section present in the snapshot and in the injected text, once |
| 4 | WP-09 `recall.py build --settled` -> `settled.md` | 10 fixture rows incl. an amends/supersedes pair: newer wins, older marked `superseded by N`, size bound holds, deterministic output |
| 5 | WP-10 injection of the settled head + the total-cap assembler (Q1) | total never above `total_inject_chars` for oversized inputs; agreements never cut |
| 6 | WP-15 `decisions_applied.py` lint + pending listing | pass fixture, fail fixture (missing marker, empty `applied:`), pending listing, suffix ids (`340a`) |
| 7 | WP-12 `supervisor_events.py` + `ctx_nudge.py --role pm` delivery (Q3) + the one-line `pm-supervisor.ps1` change for the PM | fake registry: busy->idle posts one event, repeated polls post nothing, `turns==1` says Step 0 ready, retired/unknown ignored, PM role delivers once |
| 8 | Docs (`README.md`, `docs/agent-workflow.md` within its 6,000-character budget, now 5,687), mutants (3-10, changed lines), self-review, Configuration audit | `ruff format --check`, `ruff check`, mypy on new files, focused tests only |

Finish line: Done check above plus a written Configuration audit row per config field.

## Research evidence

| Question | Source | Raw or summary | Finding | Class |
|---|---|---|---|---|
| SessionStart input and output, `additionalContext` limit | https://code.claude.com/docs/en/hooks (fetched 2026-10-15, SessionStart section) | summary by the fetch tool of characters 0-100000 | `source` is startup/resume/clear/compact/fork; `session_id`, `transcript_path`, `cwd` are common fields; output `hookSpecificOutput.additionalContext`; plain stdout also added; cap of 10,000 characters on `additionalContext`, `systemMessage`, `initialUserMessage` and plain stdout, excess saved to a file with a 2,000-character preview and not read automatically | documented |
| PreCompact input and output | same page, PreCompact section, raw lines 386-414 of the saved fetch | raw | matcher `manual`/`auto`; input adds `trigger` and `custom_instructions`; exit 2 or `decision: block` blocks; `systemMessage` and `continue` are discarded; no context injection | documented |
| Hook timeout default | same page | summary | 600 s for `command`; the repository's `settings.example.json` sets 30 s for SessionStart and PreCompact, so git calls must total well under 30 s | documented (default), code inspection (example) |
| PostToolUse `additionalContext` | same page | summary | delivered next to the tool result; same 10,000 cap | documented |
| Existing hook, inbox and registry behaviour | `hooks/session_context.py`, `precompact_snapshot.py`, `hooks/ctx_nudge.py:204-264`, `cli_worker.py:702-740`, registry keys from `cli-workers.json` | raw | see Unknowns | source-verified |
| Decision row format and amends phrasing | `tasks/DECISIONS_INDEX.md` rows 22-44, `recall.py:72` | raw | four columns; "Amends N." | source-verified |
| Git `branch --no-merged`, `worktree list --porcelain` options | `git --version`, `git branch -h`, `git worktree -h` on the installed Git; fixture-repo tests in `tests/unit/test_r3_memory_hooks_session.py` | raw | `git version 2.55.0.windows.3`; `branch` lists `--no-merged <commit>` and `--format`; `worktree` lists `list [-v | --porcelain [-z]]`; a real fixture repo (merged and unmerged branch, second worktree with a space in its path) gives the expected output | verified on 2.55.0 only; Ubuntu CI git is not_run here |

## Configuration impact

New operational values, all in `tools/agent-workflow/memory_hooks.json` (validated by one loader; fields listed in Q4): batch branch, git timeout and line caps, settled size and head size, `applied_from_decision`, pending-row cap, total injection cap, inbox message cap. Existing `MAX_INJECT_CHARS`, `DEFAULT_DECISIONS`, `MAX_DECISIONS`, `DECISION_TEXT_CHARS`, `GIT_TIMEOUT_SECONDS`, `GIT_STATUS_LINES` literals in the changed path moved into this file (fix round 1) or are classified (protocol-bound: the documented 10,000 cap). Paths come from `AGENT_WORKFLOW_STATE_DIR` or the existing root-relative `.tmp/pm-state`, all inside the project root.

## Steps

PM approved Q1-Q5 as proposed (cap 9,500 with the 10,000 harness limit `protocol-bound`; ctx_nudge change isolated in `pm_event_lines`; "turn done" on every busy->idle, "Step 0 ready" when `turns == 1`; Git options verified on `git version 2.55.0.windows.3`).

Done: `memory_hooks.json` + `memory_hooks_config.py`; `decisions_applied.py` (WP-15); `hooks/session_context.py` rewritten (WP-07, WP-10, IN-FLIGHT injection, pending list, total-cap assembler, email scrub); `hooks/precompact_snapshot.py` `inflight_copy` (WP-02); `hooks/ctx_nudge.py` `pm_event_lines` (WP-12 hook side); `supervisor_events.py` (WP-12 helper); `recall.py` `settled_text`/`build_settled`/`build --settled` (WP-09). Docs: `tools/agent-workflow/README.md` (new section "Session memory hooks"), `docs/agent-workflow.md` (5,861 of 6,000 characters). Existing tests adapted: `test_session_context.py` (config fixture), `test_hook_robustness.py` (`note_sections` signature).

Defects found by the new tests and fixed: (1) `decisions_applied.py` used a `@dataclass`, which fails when a hook loads the file by path (no `sys.modules` entry), so the pending block silently vanished; now a `NamedTuple`. (2) `recall.py main` passed the default `CONFIG` bound at definition time; it now passes the module `CONFIG`. (3) A marker like `(applied: x.py)` was accepted with the path `x.py)`; parentheses in a path are now refused.

Limits: the settled line is the start of the rule, so some rows open with boilerplate ("User answers ..."); at 90 characters, 4 keywords and 4,000 characters it lists 25 rows (328-353) of the live index. The first supervisor poll is a baseline.

Deviations from the approved Step 0:

- **Inbox file name (R12):** the PM events file is `inbox/pm.events.md`, not `inbox/pm.md` as Q3 proposed: the dot cannot occur in a sanitized session id, so it never collides with a worker's `<session>.md`.
- **Note cap (R1):** the first delivery committed `note_inject_chars` 6000; the approved default is 8,000 (the base hook's cap). Fix round 1 restores 8000 in `memory_hooks.json` (and as `FALLBACK_NOTE_CHARS` when the file is unusable). The note stays inside `total_inject_chars` 9500: when the total leaves less room than the cap a `configuration problems` line says so, lower-priority blocks are dropped first and a cut of the note is named (`[cut: continuation note over the injection budget]`). Live-size check: a 6,200-character agreements section arrives whole (`test_note_cap_default_keeps_a_long_note_whole_and_a_cut_is_named`).

## Tests and checks

| Check | Result |
|---|---|
| `tests/unit/test_r3_memory_hooks_session.py` + `_tools.py` + all of `tools/agent-workflow/tests` (one run through the limiter, fix round 1) | `1083 passed in 40.85s` |
| `ruff format --check` (11 changed files: 9 source/test files of this task plus `test_session_context.py`, `test_hook_robustness.py`) | `11 files already formatted` |
| `ruff check` (same set) | `All checks passed!` |
| `mypy` on the 7 changed source files | `Found 5 errors in 3 files (checked 7 source files)`; the same 5 as the base: `session_context.py:91`, `ctx_nudge.py:266` (`Returning Any`), `precompact_snapshot.py:51`, `:138` (`dict` without type arguments), `:203` (`Returning Any`); no error in a line of this task |

## Configuration audit

Every field is required in `memory_hooks.json`. Refusal of a missing field: `test_every_missing_field_is_refused_by_name` (parametrized over all 21 fields) plus the visible `not configured:` line per consumer. Invalid values: `test_invalid_values_are_refused`. Override: `test_values_override_and_the_documented_cap_is_accepted` and the per-field tests below. Example/profile: the committed file. Validators are minimums only (decision 315); the two maxima are protocol-bound (`total_inject_chars` 10,000; `inbox_max_chars` 9,000).

| Value | Validation | Override test | Consumer refusal test | Literal class |
|---|---|---|---|---|
| `batch_branch` | `_branch` regex, no `..`, no leading `-` | `test_unknown_batch_branch_and_exhausted_deadline_are_reported` | `test_unconfigured_git_field_switches_off_only_the_git_block[batch_branch]` | configurable |
| `git_timeout_seconds` | int >= 1 | `test_git_timeout_is_the_configured_value` | same test, `[git_timeout_seconds]` | configurable |
| `max_branch_lines`, `max_worktree_lines` | int >= 1 | `test_branch_and_worktree_line_caps_are_configurable` | same test, `[...]` | configurable |
| `total_inject_chars` | int 1..10000 | `test_total_budget_cuts_lower_blocks_never_the_note` | `test_unconfigured_note_and_total_fields_follow_the_documented_fallbacks` | configurable; ceiling `HARD_INJECT_CAP` 10000 = protocol-bound (harness limit on hook `additionalContext`, https://code.claude.com/docs/en/hooks) |
| `note_inject_chars` (8000), `inject_headings` | int >= 1; text list, each starting `## ` | `test_long_section_is_cut_and_flagged`, `test_note_cap_default_keeps_a_long_note_whole_and_a_cut_is_named` | `test_unconfigured_note_and_total_fields_follow_the_documented_fallbacks` (R2: agreements, NOW and IN-FLIGHT still injected, `not configured` line shown) | configurable |
| `decisions_default` (>= 0), `decisions_max` (>= 1), `decision_text_chars` (>= 20) | int | `test_newest_decisions_follow_the_configured_default_cap_and_text_length` | same test (`decisions_max` removed: block off, line shown); `test_invalid_values_are_refused` | configurable |
| `precompact_git_timeout_seconds`, `precompact_git_status_lines` | int >= 1 | `test_git_status_limits_are_configured_and_a_missing_value_is_named` | same test (value named, snapshot continues); `test_invalid_values_are_refused` | configurable |
| `inflight_snapshot_chars` | int >= 1 | `test_copy_is_bounded_and_says_so` | `test_missing_section_and_missing_setting_are_reported_not_hidden` | configurable |
| `settled_max_chars`, `settled_line_chars` (>= 20), `settled_keywords_per_row`, `settled_stopwords` | int, text list | `test_settled_limits_are_configurable`, `test_settled_size_bound_holds_for_any_limits` | `test_build_refuses_a_missing_setting_by_name[...]` | configurable |
| `settled_head_chars` | int >= 1 | `test_settled_head_is_cut_at_a_line_and_a_missing_file_says_how_to_build_it` | fallback: block omitted with the `not configured` line | configurable |
| `applied_from_decision`, `pending_rows_max` | int >= 1 | `test_override_of_the_first_decision_changes_the_result`, `test_pending_decisions_are_listed_with_a_count_of_unmarked_rows` | `test_cli_passes_fails_and_refuses` (exit 2) | configurable |
| `inbox_max_chars` | int 1..9000 | `test_inbox_is_bounded_and_says_how_much_was_dropped` | `test_inbox_limit_is_required`, `test_inbox_limit_above_the_hook_maximum_is_refused` (exit 2, no state written) | configurable; ceiling `HARD_EVENTS_CAP` 9000 = protocol-bound |

Retained literals in the changed path: `HARD_INJECT_CAP` 10000 (config) and `HARD_EVENTS_CAP` 9000 (config; equal to `PM_EVENTS_MAX_CHARS` in `ctx_nudge.py`, pinned by `test_pm_event_cap_equals_the_config_maximum_and_stays_below_the_hook_limit`): protocol-bound (the 10,000 hook limit; events share it with the nudge and loop lines). `INBOX_MAX_CHARS` 20000 in `ctx_nudge.py` (existing worker-inbox message cap, unchanged): protocol-bound. `FALLBACK_HEADINGS` and `FALLBACK_NOTE_CHARS` 8000 in `session_context.py` (the base behaviour kept when `memory_hooks.json` cannot supply the note settings): safety-bound, they exist so a broken file never removes the agreements. `REPLACE_ATTEMPTS`, `REPLACE_WAIT_SECONDS` in `precompact_snapshot.py` (about 2 s of retries when an editor holds the note): protocol-bound (OS file locking). `PM_EVENTS_NAME`, `INFLIGHT_HEADING`, `SETTLED_TAIL` text, the read-only `git` argument lists: protocol-bound (writer and reader, or wire, must agree). `NOTICE_RESERVE` 160, `MIN_CUT_KEEP` 40, `GIT_LINE_CHARS` 200, `FIELD_CHARS` 100: protocol-bound layout of the injected text (not a deployment choice). `.tmp/pm-state` file names, `tasks/DECISIONS_INDEX.md` and the archive glob: artifact-bound paths inside the root. Fixture values: test-only. Defects: none left. Removed from source: `MAX_INJECT_CHARS`, `INJECT_HEADINGS`, `DEFAULT_DECISIONS`, `MAX_DECISIONS`, `DECISION_TEXT_CHARS`, `GIT_TIMEOUT_SECONDS`, `GIT_STATUS_LINES` and the section-size literals (now configuration).

## Mutants

Scratch copy under `.tmp/r3-memory-hooks/mut/` (tools/agent-workflow without its tests, the `tests` package without test files, the two new test files); focused tests only, one worker. The first harness run was invalid (a missing `tests.fixture_cleanup` made every mutant "fail"); it was discarded and rerun after a green unmutated baseline (101 passed).

| # | File | Mutant | Result |
|---|---|---|---|
| 1 | session_context | `keep >= MIN_CUT_KEEP` -> `>= 0` | survived, then killed by `test_a_head_too_small_to_be_useful_is_omitted_and_named` |
| 2 | session_context | `--no-merged` -> `--merged` | killed |
| 3 | session_context | deadline check weakened | survived, then killed by `test_exhausted_deadline_never_starts_git` |
| 4 | session_context | `len(lines) > limit` -> `>=` | survived, then killed by `test_line_clip_marks_only_real_overflow` |
| 5 | session_context | block room ignores the notice reserve | killed |
| 6 | decisions_applied | `< from_decision` -> `<=` | killed |
| 7 | decisions_applied | parentheses allowed in a path | killed |
| 8 | supervisor_events | `turns == 1` -> `!= 1` | killed |
| 9 | supervisor_events | inbox bound disabled | killed |
| 10 | recall | replaced rows kept | killed |
| 11 | recall | forward references accepted | killed |
| 12 | precompact_snapshot | copied line altered | killed |
| 13 | ctx_nudge | wrong events file name | killed |

Replay of 1, 3, 4 after the new tests: all killed. 13 of 13 killed.

Fix round 1 (same scratch copy, rebuilt; green baseline `158 passed`; two test files, one mutant at a time):

| # | File | Mutant | Result |
|---|---|---|---|
| 14 | recall | clause terminator `(?=\s*(?:[.,;:(]|$))` removed | killed |
| 15 | recall | a suffix-less reference also hits suffixed rows | killed |
| 16 | memory_hooks_config | `inbox_max_chars` maximum removed | killed |
| 17 | session_context | `FALLBACK_HEADINGS` loses `## NOW` | killed |
| 18 | decisions_applied | a second marker accepted (`> 1` -> `> 2`) | killed (`test_parse_marker[... malformed ...]`) |
| 19 | supervisor_events | `turns` growth ignored | killed |

6 of 6 killed.

## Change for the PM (`pm-supervisor.ps1`, not edited here)

Tracked `tools/agent-workflow/pm-supervisor.ps1`: add as the first line of `function Check-Cli` (line 70), before `$rows = Get-CliRows`:

`try { & $Python -B -I (Join-Path $PSScriptRoot 'supervisor_events.py') poll | Out-Null } catch {}`

The helper prints nothing on success (`--verbose` prints the lines), exits 2 when `inbox_max_chars` is not configured, and must run from one supervisor only. `.tmp/pm-scripts/pm-supervisor.ps1` has no `Check-Cli`; there the same call goes at the top of `Check-Once` with `$root/.venv/Scripts/python.exe` and `$root/tools/agent-workflow/supervisor_events.py`.

## not_run

- Ubuntu CI run of the new tests (git behaviour on Linux; the tests use `git init -b`, `branch`, `worktree add`, `commit`).
- A real compaction, a real SessionStart in a PM session, and the supervisor wiring (needs the PM's one-line change and `settings.local.json`).
- The five mypy errors that exist in the base: not touched.
- The full test suite: not run in a worktree (CI is canonical).
- Mutation replays beyond the 13 + 6 above; the Hypothesis `explore` profile.
- A live `decisions_applied.py check` of the real index (the PM fills the markers; rows 340-353 are expected to fail until then).

## Fix round 1 (review RETURN, `tasks/R3_MEMORY_HOOKS_REVIEW.md`)

| Finding | Closed by | Evidence |
|---|---|---|
| R1 (P2) note cap | `note_inject_chars` 8000 in `memory_hooks.json`; the total still binds; a cut and an over-large cap are named; deviation recorded in Steps | `test_committed_config_is_complete_and_valid`, `test_note_cap_default_keeps_a_long_note_whole_and_a_cut_is_named` |
| R2 (P2) base injection survives a bad config | `session_context.main` always injects the note with `FALLBACK_HEADINGS` / `FALLBACK_NOTE_CHARS` when the file or the two fields are missing or broken; only the new blocks degrade to `not configured` | `test_unconfigured_note_and_total_fields_follow_the_documented_fallbacks` (changed: asserts agreements, IN-FLIGHT and NOW stay for missing fields, broken JSON and a missing file) |
| R3 (P2) supersession | `recall.SUPERSEDE` needs the id list to end the clause (`.`, `,`, `;`, `:`, `(` or end of cell); a suffix-less id matches only the unsuffixed row. Real index: `331` replaces `330`, `334` amends `333` in part, unchanged | `test_a_number_after_the_verb_that_is_not_a_decision_reference_removes_nothing`, `test_a_reference_ending_the_clause_still_replaces`, `test_a_suffixless_reference_never_touches_suffixed_rows`, Hypothesis `test_a_number_followed_by_a_word_never_removes_that_row`, mutants 14, 15 |
| R4 (P2) literals | `DEFAULT_DECISIONS`, `MAX_DECISIONS`, `DECISION_TEXT_CHARS`, git timeout and status lines moved to 5 config fields; retained literals classified in the audit | override and refusal tests in the audit table |
| R5 (P3) missed turns | `supervisor_events.py` stores `turns`; an `idle` worker whose `turns` grew, or a new or restarted idle worker with `turns` >= 1, yields an event; busy-to-idle and the error path kept; old state without `turns` works | `test_a_turn_between_two_polls_is_detected_by_the_turns_counter`, `test_a_new_or_restarted_worker_that_finished_its_first_turn_is_announced`, `test_state_written_by_an_older_version_without_turns_still_works`, mutant 19 |
| R6 (P3) marker | one marker per row (a second is `malformed`); `**applied:**` accepted; value `pending` or relative path-shaped existing files inside the root (`unresolved` otherwise); placeholders, absolute, drive, backslash and `..` paths rejected; CLI `--root`, hook passes `ROOT` | `test_parse_marker` (new cases), `test_unresolved_files_are_an_error_only_with_a_root`, `test_cli_passes_fails_and_refuses`, mutant 18 |
| R8 (P3) PM event cap | `ctx_nudge.PM_EVENTS_MAX_CHARS` 9000 (protocol-bound, equal to `memory_hooks_config.HARD_EVENTS_CAP`); `inbox_max_chars` validated 1..9000; classification corrected | `test_pm_event_cap_equals_the_config_maximum_and_stays_below_the_hook_limit`, `test_pm_events_are_truncated_at_the_inbox_limit`, `test_inbox_limit_above_the_hook_maximum_is_refused`, mutant 16 |
| R11 (P3) worktree order | worktrees on unmerged branches first, then the others, last registered first | `test_worktrees_on_unmerged_branches_come_first_then_newest_first` |
| R12 (P3) task file | inbox name corrected and R1 recorded in the deviations list (Steps) | this file |

Residuals (recorded, not fixed):

- **R7:** the settled head repeats rows that the "Newest decisions" block also shows, keywords are weak for rows that open with boilerplate, and the file carries no build date. Mitigation: `recall.py search`.
- **R9:** PM event delivery is at-most-once on the hook side (the claimed file is deleted even when the tool call fails afterwards) and a full inbox drops the oldest new events (a one-line count says so, stderr of the supervisor).
- **R10:** the git timeout on Windows relies on `subprocess.run(timeout=)`, which kills the child but not a process tree it started; the shared deadline bounds the total.

## Fix round 2 (delta re-review, Round 2 of `tasks/R3_MEMORY_HOOKS_REVIEW.md`)

| Finding | Closed by | Evidence |
|---|---|---|
| N1 (P2) "(supersedes 125)." no longer superseded 125 | `recall.SUPERSEDE` ends the id list with `_CLAUSE_END = (?=\s*(?:(?![.,-]\w)[^\w\s]\|$))`: any punctuation or the end of the cell, except `.`, `,` or `-` glued to a word or digit. Bug class: a closed allowlist of closing characters fails open for every unlisted one. Sibling forms swept: `amends`, `supersedes`, `replaces` share the pattern and are all in the parametrized and property tests; a passive "replaced by N" / "superseded by N" is not a recognised form by design (the later row carries the verb, as row 131 does for 125) | Real index and numbered archives (331 rows): 6 supersessions found before and after (131->125, 196->194a, 320->319, 326->325, 331->330, 334->333 partial); row 125 is dropped, 131 listed. Tests: `test_the_real_row_131_form_supersedes_125`, `test_a_reference_ending_the_clause_still_replaces` (adds `)`, closing quote, en dash, em dash, hyphen, `!`, `]`), `test_a_number_glued_to_a_word_or_digit_is_not_a_reference` (`1.5`, `1,000`, `1-minute`, `1st`, `1%`, "1 old habit"), Hypothesis `test_a_reference_closed_by_any_punctuation_removes_its_row_unless_glued_to_a_word`; the round-1 tests ("replaces 2 flaky tests", `188` vs `188a`) still pass |
| N2 (P3) NUL in a marker path crashed `check` | `exists_inside` catches `(OSError, ValueError)`; the row is `unresolved` | `test_a_nul_in_a_marker_path_is_unresolved_not_a_crash` (scan, helper and CLI: exit 1, no traceback) |

Checks: the two R3 test files plus all of `tools/agent-workflow/tests` ran through the limiter: `1101 passed in 40.98s`. `ruff format --check`: `3 files already formatted`; `ruff check`: `All checks passed!` (`recall.py`, `decisions_applied.py`, the tools test file). `mypy` on `recall.py` and `decisions_applied.py`: `Success: no issues found in 2 source files`. Mutants (scratch copy, green baseline `176 passed`): 20 terminator back to `[.,;:(]` killed (`test_a_reference_ending_the_clause_still_replaces[Amends 1)]`); 21 glued-punctuation guard removed killed (`...[replaces 1.5 seconds]`); 22 `exists_inside` catches only `OSError` killed (`test_a_nul_in_a_marker_path_is_unresolved_not_a_crash`). 3 of 3 killed. Not run: the full suite (CI), the Hypothesis `explore` profile.

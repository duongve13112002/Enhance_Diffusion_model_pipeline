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
3. **PM inbox delivery (WP-12).** Proposal: `supervisor_events.py` appends to `.tmp/pm-state/inbox/pm.md` (atomic, same claim-by-rename protocol), and `ctx_nudge.py --role pm` delivers it once with a `[supervisor-event]` prefix. This is a small change to `ctx_nudge.py` that the brief does not list; it needs no settings change if the live PM hook already runs `--role pm` (I will only read the live setting, not edit it). "Step 0 ready" = a worker that went busy to idle with `turns == 1`; later turns say "turn done". The PM-supervisor line I give you is the one call that runs `supervisor_events.py` on each poll. Alternative without touching `ctx_nudge.py`: none that delivers to the PM, so please approve the edit or say to stop.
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

New operational values, all in `tools/agent-workflow/memory_hooks.json` (validated by one loader; fields listed in Q4): batch branch, git timeout and line caps, settled size and head size, `applied_from_decision`, pending-row cap, total injection cap, inbox message cap. Existing `MAX_INJECT_CHARS`, `DEFAULT_DECISIONS`, `GIT_TIMEOUT_SECONDS` literals in the changed path move into this file or are classified (protocol-bound: the documented 10,000 cap). Paths come from `AGENT_WORKFLOW_STATE_DIR` or the existing root-relative `.tmp/pm-state`, all inside the project root.

## Steps

PM approved Q1-Q5 as proposed (cap 9,500 with the 10,000 harness limit `protocol-bound`; ctx_nudge change isolated in `pm_event_lines`; "turn done" on every busy->idle, "Step 0 ready" when `turns == 1`; Git options verified on `git version 2.55.0.windows.3`).

Done: `memory_hooks.json` + `memory_hooks_config.py`; `decisions_applied.py` (WP-15); `hooks/session_context.py` rewritten (WP-07, WP-10, IN-FLIGHT injection, pending list, total-cap assembler, email scrub); `hooks/precompact_snapshot.py` `inflight_copy` (WP-02); `hooks/ctx_nudge.py` `pm_event_lines` (WP-12 hook side); `supervisor_events.py` (WP-12 helper); `recall.py` `settled_text`/`build_settled`/`build --settled` (WP-09). Docs: `tools/agent-workflow/README.md` (new section "Session memory hooks"), `docs/agent-workflow.md` (5,861 of 6,000 characters). Existing tests adapted: `test_session_context.py` (config fixture), `test_hook_robustness.py` (`note_sections` signature).

Defects found by the new tests and fixed: (1) `decisions_applied.py` used a `@dataclass`, which fails when a hook loads the file by path (no `sys.modules` entry), so the pending block silently vanished; now a `NamedTuple`. (2) `recall.py main` passed the default `CONFIG` bound at definition time; it now passes the module `CONFIG`. (3) A marker like `(applied: x.py)` was accepted with the path `x.py)`; parentheses in a path are now refused.

Limits: the settled line is the start of the rule, so some rows open with boilerplate ("User answers ..."); at 90 characters, 4 keywords and 4,000 characters it lists 25 rows (328-353) of the live index. `supervisor_events.py` cannot see a worker that went busy and idle between two polls. The first poll is a baseline.

## Tests and checks

| Check | Result |
|---|---|
| `tests/unit/test_r3_memory_hooks_session.py` + `_tools.py` | passed (config, git fixture repo, assembler property, precompact copy, settled, lint, supervisor, ctx_nudge pm) |
| Existing hook tests (session_context, precompact_snapshot, recall, ctx_nudge, hook_robustness, clean_checkout, pm_supervisor, context_audit) with the new files | 229 passed in one run |
| `ruff format --check` (tools/agent-workflow + the 2 new test files) | `34 files already formatted` |
| `ruff check` (same set) | `All checks passed!` |
| `mypy` on the new files | no issues in `decisions_applied.py`, `memory_hooks_config.py`, `supervisor_events.py`; 5 errors remain in `precompact_snapshot.py`, `session_context.py`, `ctx_nudge.py`, all on lines that exist in the base (`dict` without type arguments, `stream.read()` returning Any) |

## Configuration audit

Every field is required in `memory_hooks.json`. Refusal of a missing field: `test_every_missing_field_is_refused_by_name` (parametrized over all 16 fields) plus the visible `not configured:` line per consumer. Invalid values: `test_invalid_values_are_refused`. Override: `test_values_override_and_the_documented_cap_is_accepted` and the per-field tests below. Example/profile: the committed file. Validators are minimums only (decision 315); the one maximum is the protocol-bound 10,000.

| Value | Validation | Override test | Consumer refusal test | Literal class |
|---|---|---|---|---|
| `batch_branch` | `_branch` regex, no `..`, no leading `-` | `test_unknown_batch_branch_and_exhausted_deadline_are_reported` | `test_unconfigured_git_field_switches_off_only_the_git_block[batch_branch]` | configurable |
| `git_timeout_seconds` | int >= 1 | `test_git_timeout_is_the_configured_value` | same test, `[git_timeout_seconds]` | configurable |
| `max_branch_lines`, `max_worktree_lines` | int >= 1 | `test_branch_and_worktree_line_caps_are_configurable` | same test, `[...]` | configurable |
| `total_inject_chars` | int 1..10000 | `test_total_budget_cuts_lower_blocks_never_the_note` | `test_unconfigured_note_and_total_fields_follow_the_documented_fallbacks` | configurable; ceiling `HARD_INJECT_CAP` 10000 = protocol-bound (harness limit on hook `additionalContext`, https://code.claude.com/docs/en/hooks) |
| `note_inject_chars`, `inject_headings` | int >= 1; text list, each starting `## ` | `test_long_section_is_cut_and_flagged` | same fallback test (note omitted) | configurable |
| `inflight_snapshot_chars` | int >= 1 | `test_copy_is_bounded_and_says_so` | `test_missing_section_and_missing_setting_are_reported_not_hidden` | configurable |
| `settled_max_chars`, `settled_line_chars` (>= 20), `settled_keywords_per_row`, `settled_stopwords` | int, text list | `test_settled_limits_are_configurable`, `test_settled_size_bound_holds_for_any_limits` | `test_build_refuses_a_missing_setting_by_name[...]` | configurable |
| `settled_head_chars` | int >= 1 | `test_settled_head_is_cut_at_a_line_and_a_missing_file_says_how_to_build_it` | fallback: block omitted with the `not configured` line | configurable |
| `applied_from_decision`, `pending_rows_max` | int >= 1 | `test_override_of_the_first_decision_changes_the_result`, `test_pending_decisions_are_listed_with_a_count_of_unmarked_rows` | `test_cli_passes_fails_and_refuses` (exit 2) | configurable |
| `inbox_max_chars` | int >= 1 | `test_inbox_is_bounded_and_says_how_much_was_dropped` | `test_inbox_limit_is_required` (exit 2, no state written) | configurable |

Retained literals in the changed path: `HARD_INJECT_CAP` 10000 and `INBOX_MAX_CHARS` 20000 in `ctx_nudge.py` (existing message cap): protocol-bound. `PM_EVENTS_NAME`, `INFLIGHT_HEADING`, `SETTLED_TAIL` text, the read-only `git` argument lists: protocol-bound (writer and reader, or wire, must agree). `NOTICE_RESERVE` 160, `MIN_CUT_KEEP` 40, `GIT_LINE_CHARS` 200, `FIELD_CHARS` 100: protocol-bound layout of the injected text (not a deployment choice). `.tmp/pm-state` file names, `tasks/DECISIONS_INDEX.md` and the archive glob: artifact-bound paths inside the root. Fixture values: test-only. Defects: none left. Removed from source: `MAX_INJECT_CHARS`, `INJECT_HEADINGS` and the section-size and git-time literals (now configuration).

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

## Change for the PM (`pm-supervisor.ps1`, not edited here)

Tracked `tools/agent-workflow/pm-supervisor.ps1`: add as the first line of `function Check-Cli` (line 70), before `$rows = Get-CliRows`:

`try { & $Python -B -I (Join-Path $PSScriptRoot 'supervisor_events.py') poll | Out-Null } catch {}`

The helper prints nothing on success (`--verbose` prints the lines), exits 2 when `inbox_max_chars` is not configured, and must run from one supervisor only. `.tmp/pm-scripts/pm-supervisor.ps1` has no `Check-Cli`; there the same call goes at the top of `Check-Once` with `$root/.venv/Scripts/python.exe` and `$root/tools/agent-workflow/supervisor_events.py`.

## not_run

- Ubuntu CI run of the new tests (git behaviour on Linux; the tests use `git init -b`, `branch`, `worktree add`, `commit`).
- A real compaction, a real SessionStart in a PM session, and the supervisor wiring (needs the PM's one-line change and `settings.local.json`).
- The five mypy errors that exist in the base: not touched.
- The full test suite: not run in a worktree (CI is canonical).
- Mutation replays beyond the 13 above; the Hypothesis `explore` profile.

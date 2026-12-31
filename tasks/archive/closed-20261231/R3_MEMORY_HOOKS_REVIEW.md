> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MEMORY-HOOKS review (decision 353, single pass per decision 112)

Reviewer: fresh Claude Sonnet 5.5 (model id claude-sonnet-5-5; effort not set by the brief). Target: commit `a8f65b72` against base `9db4eb2f`, read-only. No code edited, no Git write, no network, no GPU.

## Step 0 (read-only role)

- **Unknowns:** live-note size vs the shipped caps; whether `settled.md` is useful on the real index; delivery races between `supervisor_events.py` and `ctx_nudge.py --role pm`; Windows `subprocess` timeout behaviour with the `cmd/git.exe` wrapper (not testable here).
- **Plan / finish line:** read the diff and sources, replay the hooks on the real PM state (read-only) and on hostile fixtures, run the new tests once through the slot, probe the parsers (Hypothesis, 3000 examples), then list findings with a coverage table. Finish = this file plus the findings index.

## Verdict: RETURN

Four P2 findings (R1-R4), each with a small fix. No P0/P1. The code is otherwise sound: the new tests pass, the hooks never exit non-zero, the total cap holds, and no secret or email reaches the injected text.

## Findings

### R1 - P2 - Shipped `note_inject_chars` (6000) cuts the live note, losing the tail of `## IN-FLIGHT`; deviates from the approved proposal - `reproduced`

- **Where:** `tools/agent-workflow/memory_hooks.json:8` (`"note_inject_chars": 6000`); `session_context.py:103-119` (`note_sections` cut).
- **Input:** the real `.tmp/pm-state/pm-continuation.md` (read-only). Sections: USER AGREEMENTS 1,884, NOW 2,765, IN-FLIGHT 1,550 = 6,197 characters of injected sections. `.tmp/r3-review/probe_sizes.py` and `probe_real.py` (hook run with `AGENT_WORKFLOW_STATE_DIR` = the real state).
- **Observed:** the injected text ends the note block with `[cut at 6000 characters: the section is over budget]`; the last IN-FLIGHT bullets are lost. The whole injection was 8,955 of 9,500 characters, so the room existed. Base value was 8,000 (`MAX_INJECT_CHARS = 8000`); Step 0 Q1, approved by the PM, said "existing 8,000 cap becomes a config value". The task file does not record the change to 6,000.
- **Expected:** the note sections of the live note arrive whole (WP-02 exists to inject IN-FLIGHT). IN-FLIGHT is the last of the three sections in the real note, so it is the first thing a too-small cap removes; the note budget is 15,000, so growth is expected.
- **Impact:** after the next compaction the PM loses the end of the in-flight list, the exact item WP-02 and WP-10 are meant to protect. The cut is announced, but the PM cannot recover the lost lines without reading the note.
- **Minimal fix:** set `note_inject_chars` to at least 8,000 (the approved value) and record any deviation. Add a cross-field check (or a visible `[cut: ...]` line) for `note_inject_chars` above `total_inject_chars - NOTICE_RESERVE`: today such a note block is cut by `assemble` with `[cut: continuation note ...]`, which contradicts "the note block is never cut by a lower block" (`memory_hooks_config.py:78-79`, no relation between the two fields).

### R2 - P2 - A missing, broken or typo'd `memory_hooks.json` silently removes the user agreements from the injection - `reproduced`

- **Where:** `session_context.py:366-394` (`headings`/`note_chars` gate the whole note block); base `9db4eb2f` injected the agreements unconditionally (`git show 9db4eb2f:...session_context.py`, main()).
- **Input:** `memory_hooks.json` containing `{broken` (a trailing comma after a hand edit), or without `inject_headings`/`note_inject_chars`. The task's own test asserts the loss: `tests/unit/test_r3_memory_hooks_session.py:401-403` (`"ask before CI" not in text`).
- **Observed:** output has only `memory_hooks.json unusable: ...` / `not configured: inject_headings` lines; the agreements, NOW and IN-FLIGHT are absent, and no "note has no sections" line either (the `elif` at `:388` needs both settings).
- **Expected:** the pre-existing guarantee (agreements reach the session after every compaction) survives a config error; only the new blocks switch off. The PM edits this file by hand each batch (`batch_branch`), so a JSON typo is likely, and the failure arrives exactly at the moment the PM has just lost its context.
- **Impact:** the PM restarts without the standing user agreements, the most important injected block, because of an unrelated field.
- **Minimal fix:** when `inject_headings` or `note_inject_chars` is unavailable, still inject the note block with a protocol-bound minimum (the heading `## USER AGREEMENTS`, the previous 8,000 cut) plus the `not configured` line; or move these two fields out of the "switch off the block" rule. Update the test at `:398-410`. (PM approved "missing field = visible line"; this finding is about the blast radius, not the visibility.)

### R3 - P2 - `settled.md` drops a decision when a later row merely contains "replaces/amends/supersedes <number>" followed by a count - `reproduced`

- **Where:** `recall.py:397-398` (`_REF`, `SUPERSEDE`), `:478-481` (targets).
- **Input (synthetic, `.tmp/r3-review/probe_settled2.py`):** rows `| 2 | ... | Use model A for captions |` and `| 3 | ... | Retry policy: replaces 2 flaky tests with a fixture |`.
- **Observed:** output lists `3 ... [replaces 2]` and row 2 is gone from the index.
- **Expected:** row 2 stays; "2 flaky tests" is a quantity. The same class: "supersedes 3 files", "amends 4 rows". A second sibling: an unsuffixed reference ("Amends 188") also drops every suffix sibling (`188a`, `188b`), because `not ref_suffix` matches all suffixes (`:481`).
- **Real data:** no false positive today (the six real matches, rows 131, 196, 320, 326, 331, 334, are genuine; `probe_settled.py`).
- **Impact:** a settled decision silently vanishes from the quick-lookup file that exists so agents "never re-ask a settled point" (decision 299e); the only visible trace is the later row's `[replaces 2]` tag. Free-text rows make this likely over time.
- **Minimal fix:** require the phrase `Amends|Supersedes|Replaces <id>` to be followed by `.`, `,`, `;`, `:`, `(` or the end of the cell (not by a word), and only for an id that is an earlier row. For suffix families, resolve an unsuffixed id only to the row with no suffix. Add a property test: a row citing `replaces <n> <word>` never removes row n.

### R4 - P2 - Retained literals in the changed hooks are unclassified; Configuration impact promised they would move or be classified - `reproduced` (by inspection)

- **Where:** `session_context.py:52-54` (`DEFAULT_DECISIONS = 8`, `MAX_DECISIONS = 50`, `DECISION_TEXT_CHARS = 100`); task file line 66 ("Existing `MAX_INJECT_CHARS`, `DEFAULT_DECISIONS`, `GIT_TIMEOUT_SECONDS` literals in the changed path move into this file or are classified") against the retained-literal list at line 105, which names none of them. Also unclassified: `precompact_snapshot.py` `GIT_TIMEOUT_SECONDS = 20`, `GIT_STATUS_LINES = 15`, `REPLACE_ATTEMPTS` (existing lines in a changed file).
- **Observed:** `DEFAULT_DECISIONS` (how many decisions are injected) is a deployment choice that stays a source default; `--decisions` is the only override and lives in a settings argument. CLAUDE.md section 5: "an unclassified literal fails the task".
- **Impact:** gate failure, not a runtime defect.
- **Minimal fix:** move the three decision-index values into `memory_hooks.json` (fields, validators, refusal and override tests), or classify them (`configurable`/`defect` with reason) in the audit; classify the `precompact_snapshot.py` literals the same way.

### R5 - P3 - `supervisor_events.py` cannot see a turn that starts and ends between two polls - `reasoned`

- **Where:** `supervisor_events.py:67-95`: the state stores only `status` and `session_id`, and an event needs `before.status == "busy"`.
- **Input:** poll sees `idle` (turns 0); the worker runs a 40-second turn (`cli_worker.py:~690` sets `turns=1, status=idle` in one save); the next poll (60 s supervisor interval) sees `idle` (turns 1).
- **Observed:** no event, so no "Step 0 ready". The task file states this limit.
- **Expected:** the PM is told. The registry already carries `turns` and `last_used`.
- **Minimal fix:** store `turns` in the state; emit an event when `turns` increased and the status is `idle` (still `turns == 1` for Step 0). Keep the busy-to-idle rule for the error path.

### R6 - P3 - The `applied:` lint accepts placeholders, and a later marker in the same row overrides `pending` - `reproduced`

- **Where:** `decisions_applied.py:26` (`MARKER`), `:41-54`.
- **Input (`probe_marker.py`):** `applied: none`, `applied: TODO`, `applied: yes`, `applied: n/a` -> state `applied`; `applied: pending | link applied: x.py` -> `applied` (the last marker wins); `applied: ../../etc/passwd` and `C:\x\y.py` -> `applied`. `**applied:** pending` -> `malformed` (fail-closed, fine but easy to hit).
- **Impact:** the lint can pass a row whose work is not recorded. It checks shape only.
- **Minimal fix:** reject a short word list (`none`, `todo`, `tbd`, `yes`, `n/a`, `done`) and check that each item exists relative to the root (or contains `/` or `.`); decide whether the first or the last marker wins and document it; accept `**applied:**`.
- **Hypothesis:** `probe_marker.py` (3000 examples, alphabet of marker characters): `parse_marker` never raises, `applied` always has non-empty path-shaped files, no other state returns files. No counterexample.

### R7 - P3 - The injected settled head repeats the "Newest decisions" block and its keywords are weak - `reproduced`

- **Where:** `session_context.py:287-295`, `:439-451`; `recall.py:421-440` (`_keywords`).
- **Observed (settled built from the real index, `probe_settled2.py`):** the first 2,000 characters list rows 353-340 only (14 rows), the same rows that the "Newest decisions" block (8 rows, same hook) already prints; keywords such as `merge, add, crlf` (353), `marks, themselves, equivalents, come` (345) do not name the decision; lines open with "User answers ...". `settled.md` has no build date, and nothing rebuilds it, so it silently goes stale (`settled.md` did not exist in the real state at review time).
- **Impact:** about 2,000 injected characters carry no new information; WP-10's goal (recall of settled points) is not met by the head. Not a wrong result.
- **Minimal fix:** inject only the keyword -> number pairs of rows older than the "Newest" block, or skip rows already shown; add a `generated:` line with the index row count and warn in the hook when the index has a newer row than `settled.md`.

### R8 - P3 - PM events: delivered size cap is 20,000, above the 10,000 PostToolUse cap; `inbox_max_chars` has no ceiling - `reasoned`

- **Where:** `ctx_nudge.py:252-254` (reuses `INBOX_MAX_CHARS = 20000`), `memory_hooks_config.py:89` (`_int(1)`), task file line 105 (classifies 20000 `protocol-bound`).
- **Impact:** with `inbox_max_chars` above 10,000 the harness would store the excess in a file and show a 2,000-character preview (per the cited hooks page); with the committed 4,000 nothing happens.
- **Minimal fix:** cap the PM delivery at the 10,000 documented limit (leave room for the nudge lines) and give `inbox_max_chars` the same maximum; correct the literal's classification.

### R9 - P3 - PM event delivery is at-most-once on the hook side and drops silently when the inbox is full - `reasoned`

- **Where:** `ctx_nudge.py:234-254` (claim by rename, then `unlink`, before the output is written; a crash or a later exception in `nudge_lines` loses the events and leaves `pm.events.<pid>.claimed`); `supervisor_events.py:98-120, 148-151` (events beyond `inbox_max_chars` are dropped; the count goes to stderr of the supervisor only).
- **Also:** on POSIX a writer that opened `pm.events.md` just before the rename can append to the claimed inode after the hook read it (narrow window; on Windows the rename of an open file fails and is retried at the next call). A subagent of the PM that runs a tool call inside the same session would consume the events (reasoned from the shared `session_id`, not verified against the harness).
- **Impact:** a lost "Step 0 ready" delays the PM; not data loss of work. The worker inbox has the same properties.
- **Minimal fix:** write the output first and delete the claimed file after (or leave a `.claimed` older than N minutes to be re-delivered); put the dropped count into the inbox file itself when the file is full.

### R10 - P3 - Git block relies on `subprocess.run(timeout=)` killing git; the hook prints once at the end - `reasoned`

- **Where:** `session_context.py:196-210`, `memory_hooks_config.py:75` (`git_timeout_seconds` min 1, no maximum against the 30 s hook timeout of the live `settings.local.json`).
- **Reasoning:** on Windows, `subprocess.run` after `kill()` calls `communicate()` without timeout; if the git wrapper (`cmd/git.exe`) left a child that holds the pipe, the call blocks past the deadline until the harness kills the hook, and then nothing is injected at all (the single `print` is at the end). Not reproduced: no hanging git is available here (assumption about the wrapper).
- **Minimal fix:** write git output to files, or use `Popen` + `communicate(timeout)` and terminate the process tree; validate `git_timeout_seconds` against a documented hook timeout; print the note block before running git (two stdout writes are not allowed for JSON output, so build the note first and give the git step a hard overall limit).

### R11 - P3 - Worktree list shows the 12 oldest of 30 worktrees; the newest, most relevant ones are the ones hidden - `reproduced`

- **Where:** `session_context.py:224-238, 217-221`; real output: `... 18 more` after 12 lines in git's registration order. The unmerged-branch list (2 lines) is useful; the worktree list mostly names merged, finished worktrees.
- **Minimal fix:** list worktrees whose branch is in the unmerged list first (or only those), then count the rest.

### R12 - P3 - Task file and docs disagree with the code on names and values - `reproduced`

- Step 0 Q3 proposes `.tmp/pm-state/inbox/pm.md`; code and README use `inbox/pm.events.md` (`ctx_nudge.py:44`, `supervisor_events.py:32`), with no "deviations" line. The note cap change in R1 is not recorded either.
- **Minimal fix:** one line in the task file.

## Checks that found nothing (evidence)

- **Tests:** `tests/unit/test_r3_memory_hooks_session.py` + `_tools.py` through `test_slot.py`, `-n 2`: `104 passed in 7.22s` (log `.tmp/r3-review/tests.log`). Existing tools tests and the mutants were not rerun (the task reports 229 and 13/13; no concrete suspicion).
- **Real-state replay:** `session_context.py` against the real state: rc 0, 8,955 characters (under 9,500), no `@`, no `not configured` line.
- **Hostile states** (`probe_hostile.py`, scratch state dir): non-UTF-8 bytes in the note, BOM + CRLF, U+2028 (no fake heading), missing note, a 5 MB single token, 300,000 lines, a 5,000-character agreement token, git missing from PATH (`FileNotFoundError` reported, other blocks intact): all rc 0, 0.1-0.3 s, output 2.9-9.1k characters, no email left.
- **Total cap:** `assemble` reserves the notice; size bound proven by the task's Hypothesis test and by the replay above.
- **Secrets/email:** `git diff` has no email, key or `.secrets` read (only a refusal test path); `EMAIL.sub` runs on every block before cutting; recall applies `redact` and the email scrub to `settled.md`.
- **ctx_nudge:** worker delivery unchanged (`inbox_lines` not touched); `pm.events.md` cannot collide with a sanitized session id (no dot); the PM role stays silent for cli workers in the canonical root (existing switch).
- **Registry semantics:** `cli_worker.py:~690` updates `turns` and `status` in one save, so `turns == 1` at the busy-to-idle edge means the first turn; retire and error handling match `event_lines`.
- **PM one-line change:** the target `function Check-Cli`, `$Python` and `$PSScriptRoot` exist in `tools/agent-workflow/pm-supervisor.ps1` (lines 13, 21-24, 70); `Out-Null` keeps `Check-Cli` output clean. Live PM hook: `.claude/settings.local.json` runs `ctx_nudge.py --role pm` as PostToolUse, so no settings change is needed.

## Coverage table

| Dimension | Result |
|---|---|
| WP-02 snapshot copy + IN-FLIGHT injection | works; R1 (cut), R2 (config blast radius) |
| WP-07 branches/worktrees (read-only, bounded, config branch) | works, read-only argv, validated ref; R10, R11 |
| WP-09 settled index (supersession, size, real rows) | size bound and determinism hold; R3, R7 |
| WP-10 injection within `total_inject_chars` | holds; notes never cut by lower blocks; R1 (note vs total), R7 |
| WP-12 `supervisor_events.py` + `ctx_nudge --role pm` | works, worker path intact; R5, R8, R9 |
| WP-15 `decisions_applied.py` | works; R6 |
| Hook failure modes (config, git, timeouts, size, encoding, paths) | clean except R2, R10 |
| Secrets / user email in injected text | clean |
| Configuration audit rows | rows complete for the new fields; R4 (retained literals), R8 (classification) |
| Tests | 104 pass; property tests present for `assemble`, settled size, marker; gaps listed in R3, R6 |
| Docs | within budget (`docs/agent-workflow.md` 5,861 of 6,000); R12 |
| Windows vs Linux | tests use `git init -b`/real git, no OS paths; Ubuntu run `not_run` (as the task states) |

## `recall.py search` queries run (after `recall.py build`)

`memory hooks IN-FLIGHT settled index`, `supervisor inbox pm delivery`, `decision 353 hooks injection cap`, `applied marker decisions lint` (only the decision 353 row matched; nothing contradicts a settled point).

## not_run

Ubuntu CI run; a real compaction/SessionStart in a PM session; `ruff`/`mypy` (author ran them; no suspicion); the existing 229-test group and the mutants; a hanging-git test on Windows (R10); the Hypothesis `explore` profile on `assemble` and `settled_text` (the marker parser was probed with 3000 examples).

## Cleanup

Scratch under `.tmp/r3-review/` (probe scripts kept as the cited evidence; logs and state removed).

# Round 2 - delta re-review of fix round 1, commit `9edcf00b` (decision 112(4))

Scope: `git diff a8f65b72 9edcf00b` (read-only) against the PM fix list `msg-memory-hooks-3.md`. Unchanged code not re-reviewed.

## Verdict: RETURN

One new P2 regression (N1) introduced by the R3 fix, on a real index row. Every listed finding is otherwise fixed. No P0/P1.

## Closed findings

| ID | Fixed? | Evidence |
|---|---|---|
| R1 | fixed | `memory_hooks.json` `note_inject_chars` 8000. Real-state replay (`probe_real.py`): 9,340 characters, the note block is whole (no `[cut at ...]`), the lower `newest decisions` block is the one cut (`[cut: newest decisions over the injection budget]`). `main()` adds a visible line when `note_inject_chars` exceeds the room left by `total_inject_chars`. Deviation recorded in the task file (Steps, line 81). |
| R2 | fixed | `session_context.py` uses `FALLBACK_HEADINGS`/`FALLBACK_NOTE_CHARS` and a 10,000 total when the file is missing, broken or lacks the fields, plus the `not configured`/`unusable` line, and always emits the note block. The test that asserted the loss now asserts the agreements, IN-FLIGHT and NOW survive for each removed field, `{broken` and a deleted file. |
| R3 | partly fixed -> N1 | "replaces 2 flaky tests" and "Amends 188" vs `188a` are fixed (`probe_round2.py`: no reference for `replaces 2 flaky tests`, `Amends 188 only`; suffix targets exact). But the new look-ahead breaks a real form, see N1. |
| R4 | fixed | `decisions_default`, `decisions_max`, `decision_text_chars`, `precompact_git_timeout_seconds`, `precompact_git_status_lines` are validated fields in the committed file; the `DEFAULT/MAX_DECISIONS`, `DECISION_TEXT_CHARS`, `GIT_*` literals are gone from the hooks; `REPLACE_ATTEMPTS` is classified protocol-bound in a comment and the audit; override and refusal tests are listed in the audit rows (lines 103-104) and exist. |
| R5 | fixed | `supervisor_events.py` stores `turns` and emits on `idle` with a larger counter, on a new or restarted idle worker with `turns >= 1`; an older state file without `turns` does not crash. Probe: `idle/0 -> idle/1` gives `Step 0 ready / turn done`; unchanged `turns` gives nothing; `error` without a prior `busy` gives nothing; busy to idle still works. |
| R6 | fixed (one edge: N2) | Placeholders (`none`, `todo`, `yes`, `n/a`), absolute, `..` and drive paths are `malformed`; a second marker is `malformed` (first-wins is replaced by an error); `**applied:** pending` is accepted; with a root, a file that does not exist inside it is `unresolved`, and `session_context` passes `ROOT`. |
| R8 | fixed | `PM_EVENTS_MAX_CHARS` 9000 in `ctx_nudge.py`; `inbox_max_chars` validated to at most `HARD_EVENTS_CAP` 9000; a test pins both values and checks the refusal above the maximum. |
| R11 | fixed | `worktree_lines` lists worktrees on unmerged branches first, then the rest newest-registered first; real output now starts with `r3-a2-digest-v2` and `r3-memory-hooks`. |
| R12 | fixed | Task file Q3 names `inbox/pm.events.md`; the Steps section records the name and the R1 value change. |
| R7, R9, R10 | residual, recorded | Task file lines 181-183. |

## New findings

### N1 - P2 - The supersession look-ahead no longer matches "(supersedes 125)." - the real row 131 stopped replacing 125 - `reproduced`

- **Where:** `tools/agent-workflow/recall.py:398-401` (`SUPERSEDE`, look-ahead `(?=\s*(?:[.,;:(]|$))`).
- **Input:** the real index row 131 ("... as a separate resumable phase (supersedes 125).", live archive) and `probe_round2.py`. Before the fix `probe_settled.py` found 6 real supersessions; now 5. `_references("x (supersedes 125).") == []`.
- **Observed:** with a large limit the settled index lists both `| 125 |` and `| 131 |`; row 125 ("WP8 excludes Qwen-Image-2.1 for that batch (superseded by 131)") is shown as a live settled decision.
- **Expected:** 125 is dropped (or marked replaced by 131), as before the fix.
- **Same class:** a reference closed by `)`, a quote, an em dash or a hyphen (`Replaces 5 - user words`, `Amends 5" ...`) matches nothing. The allowlist of closing characters is too small; an unlisted punctuation fails open (the old row stays live).
- **Fix:** end the clause on any non-word, non-space character or the end of the cell: `(?=\s*(?:[^\w\s]|$))`; this still rejects `replaces 2 flaky tests` and `Amends 188 only` (a word follows). Add a test with `(supersedes 125).` and a hyphen/dash form.

### N2 - P3 - `exists_inside` raises `ValueError` for a path with a NUL character - `reproduced`

- **Where:** `decisions_applied.py` `exists_inside` catches only `OSError`; `PATH_ITEM` allows `\x00`.
- **Input:** `scan("| 400 | 2026-01-01 | x applied: a\x00b.py | l |", 340, root)` -> `ValueError: stat: embedded null character in path`. The hook shields it (`Pending-decision check failed`), but the `check` CLI ends with a traceback instead of a row error.
- **Fix:** catch `(OSError, ValueError)` and treat it as `unresolved`.

## Regression check of the changed lines (no finding)

`parse_options` returns `None` for a bad `--decisions` and the default comes from config; a count above `decisions_max` is clipped; `0` still turns the block off. `assemble` unchanged. `precompact_snapshot` reads the module per field (three small loads), and a missing field prints `git status skipped: not configured: ...` while the snapshot continues. `ctx_nudge` worker delivery untouched. 158 tests pass in the changed set (`test_r3_memory_hooks_session.py` + `_tools.py`, through `test_slot.py`, `-n 2`, 9.60 s). Not run: ruff, mypy, mutants, Ubuntu CI, `explore` profile (the author reports them; no suspicion).

## `recall.py search` queries

None in round 2 (no question to settle; the PM fix list is the authority).

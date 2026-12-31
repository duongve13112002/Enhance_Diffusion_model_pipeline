> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MEM-IDEAS: claude-mem ideas 1, 2, 4 in the agent workflow (decision 272)

Developer `sonnet-memideas` (Claude Sonnet 5.5, effort medium). Worktree `r3-memideas`, base `2760f6df`. Requirements: none (PM tooling; no R-ID applies). Configuration impact: new CLI options and paths for `tools/agent-workflow` only; no `src/` or `configs/` change.

## Result

- `hooks/session_context.py`: SessionStart also injects the newest N decisions from `tasks/DECISIONS_INDEX.md` (`--decisions N`, default 8, `0` off, cap 50, invalid value falls back to 8), one line each (id, date, first 100 characters) plus the search command. Missing, empty or malformed index: no index, hook still exits 0. Existing USER AGREEMENTS/NOW and budget output unchanged (existing tests pass untouched).
- `recall.py` (new): `build` / `search`; FTS5 with a `LIKE` fallback; incremental by mtime and size; full build of this tree 2.7 s (116 files, 4381 chunks), incremental 0.1 s.
- Privacy filter before storage: `<private>` spans, private-key blocks, `sk-`/`hf_`/`AIza`/`ghp_`/`github_pat_`/`AKIA`/`xox*-` tokens, bearer headers, `key|secret|token|password = value` assignments, long mixed-case high-entropy strings. File-level pass first (newlines kept), chunk-level pass second, fail closed (file or chunk skipped on error). `.secrets` refused as source, memory directory and database path; all paths resolved and contained in the root.
- README section "Recall" (usage, indexed set, privacy, PM wiring, ideas 3 and 5 not adopted). `settings.example.json` unchanged: the default works without hook arguments.
- Idea 5 premise checked and **false**: `cache_check.py` (prompt-cache misses) and `usage_breakdown.py` (token totals per model) read no account quota or rate-limit state; grep for quota/rate-limit/resets in `tools/agent-workflow/*.py|*.ps1` found nothing. Recorded in the README.

## Research evidence

| Source and version | Raw or summary | Finding | Class |
|---|---|---|---|
| `tools/agent-workflow/hooks/session_context.py`, `precompact_snapshot.py`, `tests/test_session_context.py`, README "Guard hooks" at `2760f6df` | raw | hooks read UTF-8 JSON on stdin, print `hookSpecificOutput.additionalContext`, never fail; settings matcher/args come from `.claude/settings.local.json` | code inspection |
| Canonical `.venv` Python 3.12.10, `sqlite3` 3.49.1, `CREATE VIRTUAL TABLE ... USING fts5` probe | raw (one run) | FTS5 available; `LIKE` fallback still implemented and tested via labelled monkeypatch | experiment |
| `.tmp/claude-mem-research/report.md` section 7 | raw | ideas 1-5 as briefed | summary by PM |
| `tasks/DECISIONS_INDEX.md` format | raw | rows `\| id \| date \| rule \| where \|`, ids like `188a` | code inspection |

## Configuration audit

| Setting | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Decision index size | hook arg `--decisions` (default 8) | int, clamped 0..50, invalid falls back to 8 | README (settings.example.json needs no arg) | `test_decision_index_lists_newest_rows_clipped` (3), `..._default_size_and_off_switch` (0), `test_bad_decision_option_never_fails_the_hook` | default 8: configurable; cap 50 and 100-character clip: protocol-bound |
| Database path | `recall.py --db` (default `.tmp/pm-state/recall.sqlite`, `AGENT_WORKFLOW_STATE_DIR`) | resolved, inside root, not under `.secrets` | README | `test_paths_outside_the_root_are_refused`, `test_secrets_directory_is_refused_everywhere`, `test_cli_build_and_search` | configurable |
| Memory directory | `--memory-dir` (no default, never guessed) | resolved, inside root, not under `.secrets`, must exist | README | `test_memory_dir_inside_root_is_indexed`, outside/secrets refusals | configurable |
| Chunk size | `--chunk-chars` (default 1500) | at least 200 | README | `test_private_span_across_chunk_border...` (300), CLI refusal at 10 | configurable |
| Search limit | `search --limit` (default 10) | at least 1 | README | `test_search_errors_are_clear`, `test_build_and_search...` (1) | configurable |
| Indexed source list | module constants `SOURCE_FILES`, `SOURCE_GLOBS` | existing files only; links leaving root skipped | README | `test_build_and_search...`, link tests | artifact-bound (project layout fixed by the brief) |
| Redaction patterns, entropy 4.0 bits, 32-char token, 20-char run, `[REDACTED]` marker, excerpt 160 chars | module constants | n/a | README | redaction tests, 8 mutants | safety-bound (patterns, entropy); excerpt length: protocol-bound |
| `REDACTOR_VERSION`, `SCHEMA` | module constants | mismatch rebuilds the database | n/a | fts5-absent/mode-switch test | protocol-bound |
| Test fake secrets, fixture text | tests | n/a | n/a | n/a | test-only |

No literal is classified `defect`.

## Checks

- `pytest -q -n 2` (through `test_slot.py`): `test_recall.py` (new, 22 collected cases incl. 7 parametrized secret classes), `test_session_context.py` (+11 collected cases), `test_hook_robustness.py`: 76 passed, 0 skipped (link tests use a Windows junction when symlinks are not permitted); re-run once after `ruff format`: 76 passed.
- `ruff check --config tools/agent-workflow/ruff.toml` on the four changed files: `All checks passed!`. `ruff format --check`: `4 files already formatted` (after `ruff format` on those four files only).
- `mypy` on `recall.py` and `hooks/session_context.py`: one error, `session_context.py:53 Returning Any from function declared to return "str"` in `read_event`; it exists at `HEAD` (line 43 there) and is not touched.
- Real hook run on the worktree: index of decisions 278-271 injected next to the existing note line.

## Mutants (scratch copy `.tmp/memideas/mut`, recall.py + test_recall.py only; baseline unmutated copy passes)

| Mutant | Result |
|---|---|
| containment check `is_relative_to` replaced by `False` | killed |
| `has_secrets_part` always `False` | killed |
| `<private>` stripping removed | killed |
| unterminated key block no longer runs to the end | killed |
| `hf_` pattern length raised to 60 | killed |
| entropy rule disabled | killed |
| chunk redaction failure stores raw text | killed |
| blanked spans drop their newlines | killed |

## Pending PM decision (conservative choice taken)

`--memory-dir` must be inside the project root (brief: all paths inside the root; CLAUDE.md section 6). The real PM memory directory lives outside it (`~/.claude/projects/...`), so it cannot be indexed in place. Choice taken: refuse; the PM may mirror the memory files into the project (for example `.tmp/pm-state/memory-copy/`, mirrored after secret filtering) or approve an explicit outside-root exception. Not decided here.

## not_run

- Linux execution and Ubuntu CI of the new files (Windows only; junction fallback is Windows-specific, symlink path is the Linux branch).
- Wiring `--decisions` into `.claude/settings.local.json` (PM step; file not touched).
- Full test suite (CI is canonical); idea 3 and idea 5 (not adopted).
- A real-secret corpus test of the entropy rule (only the project's own documents and synthetic fakes were used).

## Handoff

- **Current status:** implementation, tests, lint, mutants and README done in worktree `r3-memideas`, uncommitted (the PM commits). Scratch `.tmp/memideas/` deleted.
- **What was already done:** ideas 1, 2, 4 implemented and tested; ideas 3 and 5 documented as not adopted (idea 5 premise false); FTS5 probe recorded.
- **What the next agent must do:** the PM reviews, commits and pushes with `session_context.py` / `recall.py` / tests / README / this file; optionally adds `"--decisions", "N"` to the SessionStart entry in `.claude/settings.local.json`; runs `recall.py build` once; decides the memory-directory question above; adds the doc line to `docs/agent-workflow.md` if wanted (it is budgeted to 6000 characters, so not touched here).
- **What must not be repeated:** the FTS5 probe, the idea-5 quota grep, and the baseline/mutant runs (all recorded above).

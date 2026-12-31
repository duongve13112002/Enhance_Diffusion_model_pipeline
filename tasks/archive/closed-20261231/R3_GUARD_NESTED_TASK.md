> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GUARD-NESTED task (shell-write allowlist matches nested entries; user decision 432(1) "1 B")

## Brief header (decision 336)

- **Goal:** an `write_guard.allowed_dirs` entry matches as a whole path prefix, compared component-wise; nested entries (`.cache/tmp`) work and every other refusal is unchanged.
- **Done check:** new tests in `tools/agent-workflow/tests/` pass under `test_slot -n 2`; 3-6 mutants on the changed lines are killed; `ruff check`, `ruff format --check` and `mypy` clean once; no first-component comparison against `allowed_dirs` is left unjustified.
- **Scope:** `tools/agent-workflow/hooks/shell_targets.py` (`PathPolicy`), new `tools/agent-workflow/tests/test_write_guard_nested.py`, `tools/agent-workflow/README.md` (line 112) at acceptance, this task file. Not committed (the PM commits).
- **Run limit:** CPU only, no network, no installs, no GPU.
- **Trivial:** no (high-risk security guard, decisions 352/353).
- **Requirements:** tooling only; no R-ID (workflow guard, P-03).

## Step 0

### 1. Unknowns and failure modes

Verified by reading (not yet run):

- `PathPolicy.__init__` stores `os.path.normcase(d)` of the whole entry (`.cache/tmp` becomes `.cache\tmp` on Windows). Three sites compare a single component against it: `shell_targets.py:1887-1889` (mkdir branch, `len(rel_parts) == 1`), `:1892` (`rel_parts[0] not in self.allowed`), `:1920` (`_is_allowed_dir`, `len(parts) == 1`). A nested entry never equals one component, so it is dead and over-refuses (fail-closed, not a bypass).
- Only consumers of `allowed_dirs`: `shell_targets.py` (above), `tool_guard.py:310` (passes the list) and `:322` (message text only, `f"{d}/"`, no comparison), `guard_config.py:200` (validation, `_relative_dir` accepts multi-segment, forward slashes, no `.`/`..`/empty segment), `guard_config.json:29`. No other hook compares against it (repo grep of `tools/` and `.claude/`). The sweep result is therefore: `tool_guard.py:322` and `allowed_text` are display-only and need no change.
- Fix design: keep `self.allowed` as the display list; add `self._entries: list[tuple[str, ...]]` of per-component `normcase` tuples (split on `/`, as validated). One helper `_placement(parts) -> "inside" | "entry" | None`: `inside` when `len(parts) > len(e)` and `parts[:len(e)] == e` for some entry; `entry` when equal to some entry; else `None`. `inside` wins over `entry` when entries overlap (`.tmp` and `.tmp/agents`). Component-wise equality means `.cache/tmpx/f` never matches `.cache/tmp`. `_check_path` uses it for both the mkdir branch (`entry` and mkdir verb) and the refusal (`inside` required); `_is_allowed_dir` returns `entry`. The `..`, link, tracked, hard-link, work-tree and outside-root checks are untouched.
- Failure modes:
  1. `mkdir -p .cache/tmp` also creates a missing parent `.cache` (an empty untracked directory). Accepted: the brief keeps mkdir of the entry allowed, and an empty directory is not a tracked file. A bare `mkdir .cache` stays refused.
  2. Case: `normcase` lowercases on Windows only. On POSIX `.CACHE/tmp` is a different directory and is refused (correct). On a case-insensitive POSIX filesystem it is also refused (fail-closed, as for single entries today).
  3. Separator mixes: `rel_parts` come from `Path(os.path.relpath(realpath))`, so `/` vs `\` vs `.CACHE` are normalised before the comparison; the attack tests drive the real parser path with mixed separators.
  4. A junction inside the entry that points out (outside root: refused by the root check; inside root but outside the entry: refused by the component match), and a junction from outside into the entry (resolves into the entry: allowed, as for single entries today).
  5. A wildcard directly in a nested entry (`.cache/tmp/*.log`) takes the `_is_allowed_dir` path; one in the parent (`.cache/*`) falls to the literal-directory check and must be refused. Both must be tested.
  6. Windows junction creation may be refused; those tests skip transparently (as WG-04 does).
  7. Hypothesis test must not spawn git per example; the property drives `_placement` plus a real-path model on a fixture repo built once.

### 2. Questions (ranked, each with a proposed answer; I proceed on the proposals unless told otherwise)

1. Overlapping entries (`.tmp` plus `.tmp/agents`): treat as the union, so `.tmp/agents` is writable-as-mkdir through either. Proposal: yes, no new config rule; `guard_config` keeps accepting them (today it does).
2. Entries containing wildcard characters (`.cache/*`) pass `_relative_dir` and are compared literally (they match nothing real). Proposal: leave as is (fail-closed), out of scope; note it in the report.
3. `mkdir -p` creating the missing parent of a nested entry (failure mode 1). Proposal: accept and document in README.
4. Add `test_write_guard_nested.py` as a new file rather than growing `test_tool_guard.py`. Proposal: new file, reusing `guard_repo` conventions but with its own fixture adding `.cache/tmp` entries, so the 12 existing guard tests stay byte-identical.

### 3. Plan and attack catalogue (becomes attempt-1 tests)

Steps: (1) tests first from the catalogue, confirm the nested ones fail on the current code; (2) implement `_entries` and `_placement`, wire three sites; (3) run focused tests, then the existing guard tests once; (4) 3-6 mutants on a scratch copy; (5) ruff/mypy once; (6) README line 112 at acceptance; (7) clean scratch.

Fixture: a fixture repo (own session fixture, git init, tracked `.cache/tmp/tracked.txt` forced, tracked `src/fix.py`, untracked dirs `.cache/tmp/sub`, `.cache/other`, `.cache/tmpx`, `.tmp`, a worktree), config `allowed_dirs = [".tmp", ".cache/tmp"]`.

| Class | Probe (shell write) | Expect |
|---|---|---|
| nested entry works | `echo x > .cache/tmp/a.txt`, `.cache/tmp/sub/a.txt` | allow |
| prefix confusion | `.cache/tmpx/f`, `.cache/tmp2/f`, `.cache/tm/f` | block |
| sibling of entry | `.cache/other/f` | block |
| parent of entry | `echo x > .cache/f`, `rm -rf .cache`, `mkdir .cache` | block |
| entry itself | `rm -rf .cache/tmp`, `echo x > .cache/tmp` | block |
| mkdir of entry | `mkdir .cache/tmp`, `mkdir -p .cache/tmp` | allow |
| mkdir inside entry | `mkdir .cache/tmp/new` | allow |
| case and separators | `.CACHE\tmp\f`, `.cache\tmp/f`, `.Cache/TMP/f` (Windows); the same on POSIX | allow on Windows, block on POSIX (platform-conditional expectation) |
| trailing and doubled separators | `.cache//tmp/f`, `.cache/tmp/./f` | allow |
| `..` | `.cache/tmp/../f`, `.cache/tmp/../../src/fix.py`, `.cache/x/../tmp/f`, `.cache/tmp/sub/../../tmpx/f` | resolved first: block, block, allow, block |
| link out | junction `.cache/tmp/out` to root, to `src`, to outside dir | block |
| link in | junction `.tmp/into` to `.cache/tmp` then `.tmp/into/f` | allow; `.tmp/into_parent` to `.cache` then `/f` blocks |
| tracked file | `echo x >> .cache/tmp/tracked.txt`, case variants | block |
| hard link | hard link of a tracked file under the entry | block |
| work tree | worktree registered under `.cache/tmp/wt`, `rm -rf` of it | block |
| wildcard in entry | `rm .cache/tmp/*.log` (match tracked/untracked) | allow when matches are allowed; block when a match is tracked |
| wildcard in parent | `rm .cache/*`, `rm .cache/t*/x`, `echo x > .cache/tm?/f` | block |
| wildcard then `..` | `.cache/tmp/*/../f` | block |
| outside root / absolute / `~` | absolute path to another tree, drive forms | block (unchanged) |
| PowerShell forms | `Set-Content .cache/tmp/a x`, `New-Item -ItemType Directory .cache/tmp`, `Remove-Item -Recurse .cache`, `Remove-Item .cache\tmp\*.log` | allow, allow, block, allow |
| single entries (regression) | existing `.tmp/scratch/...`, `runs/...`, `rm -rf runs`, `Remove-Item -Recurse .tmp`, `.tmpx/f` | unchanged |
| config override | `allowed_dirs=[".cache/tmp"]` alone: `.tmp/x` blocks, `.cache/tmp/x` allows; refusal tests of `_relative_dir` remain in `test_guard_config.py` | as stated |
| Unicode lookalikes | fullwidth `．cache／tmp`, `.cache/tmp` with U+200B (existing Cc/Cf refusal) | block |

Hypothesis property (`ci` profile, derandomized): generate an entry set (1-3 entries, 1-3 segments from a small alphabet that forces prefix collisions, e.g. `a`, `ab`, `b`) and a target component tuple with random case on Windows; assert `PathPolicy._placement` returns `inside` iff some entry is a proper component prefix, and `entry` iff equal to some entry, compared with an independent oracle written without `startswith` on strings (tuple slicing on lowercased lists). A second property builds the fixture tree once (session) and, over generated relative targets below a fixed alphabet, asserts end-to-end `check()` allows iff the oracle says inside and none of the other refusals (tracked, outside root) applies.

Mutants (scratch copy, focused tests, at most 2 workers): (1) `>` to `>=` in `len(parts) > len(e)`; (2) drop the `[:len(e)]` slice so any prefix of the first component matches (string-prefix confusion); (3) mkdir branch accepts `inside` instead of `entry`; (4) `_is_allowed_dir` returns `inside or entry`; (5) skip `normcase` per component; (6) `inside` check uses `any` to `all` over entries.

### Research evidence (Step 0)

| Question | Source | Finding | Class |
|---|---|---|---|
| `os.path.normcase` on Windows lowercases and converts `/` to `\` | stdlib `ntpath.normcase` (project `.venv` Python) | confirmed by the brief; I will confirm with a one-line probe file in `.tmp/` before coding | assumption until probed |
| `Path.parts` of a relative path splits both separators on Windows | stdlib `pathlib` (installed) | to be confirmed in the same probe | assumption until probed |
| Config entry shape | `guard_config.py:67`, `tests/test_guard_config.py:139` | forward slashes, no empty, `.` or `..` segment, multi-segment accepted | source-verified |

### Configuration impact

`write_guard.allowed_dirs` (list of project-relative directories, validated by `guard_config._relative_dir`, committed value in `tools/agent-workflow/guard_config.json:29` = `[".tmp", "runs"]`). No new setting, no new default; the meaning of an existing, already-validated field becomes correct for multi-segment values. The unchanged committed profile keeps `.tmp` and `runs`. Retained literals in the changed path: `/` as the config separator (protocol-bound, enforced by `_relative_dir`), `os.sep` handling (platform-bound, unchanged). No change to `guard_config.json` is planned.

## PM answers to Step 0

All four proposals approved: overlapping entries form a union; wildcard-bearing entries stay literal (fail closed); `mkdir -p .cache/tmp` may create a missing empty `.cache`, documented in the README, while a plain `mkdir .cache` and a file write directly in `.cache` stay refused (tests N-22, N-25, N-20, N-23); new test file.

## Steps

1. Probe (`.venv` Python 3.12.10, Windows): `normcase(".CACHE/Tmp")` is `'.cache\\tmp'`; `Path(".cache\\tmp/f").parts` and `Path(relpath("D:/x/.cache//tmp/./f","D:/x")).parts` are both `('.cache', 'tmp', 'f')`. Both Step 0 assumptions confirmed. No `step.ps1` process was running before either test run.
2. Tests first: `tests/test_write_guard_nested.py` (66 tests: 55 table cases N-01..N-74 (with N-69), case/separator mixes N-80..N-83, mixed separators, config override, overlap union, literal wildcard entry, message text, 2 Hypothesis properties). On the unfixed code 23 failed: every nested allow case, and nothing that blocks (fail-closed confirmed).
3. Fix in `PathPolicy` (`shell_targets.py`): `self.allowed` (strings) replaced by `self._entries` (tuples of `normcase`d components); new `_is_inside` (proper component prefix of some entry) and `_is_entry` (equals an entry); the mkdir branch uses `_is_entry`, the refusal uses `not _is_inside`, `_is_allowed_dir` uses `_is_entry`. First version gave `inside` priority over `entry` for mkdir and failed the overlap test (`mkdir .cache/tmp` with entries `.cache` and `.cache/tmp` hit the tracked-file check); split into the two predicates so mkdir of any entry is allowed whatever overlaps it.
4. Focused runs: new file 66 passed; with `test_tool_guard.py`, `test_guard_config.py` 700 passed (`test_slot -n 2`, run on the final bytes after the ruff format of the new file; the 715-test run before that, which also included `test_guard_settings.py`, passed too); `--hypothesis-profile=explore` on the placement property: passed.
5. Mutants (scratch copy of `tools/agent-workflow`, new test file only, `-x`, `-n 2`): all 6 killed.

   | Mutant | Result |
   |---|---|
   | M1 `<` to `<=` (entry itself counts as inside) | killed |
   | M2 only the first component compared | killed |
   | M3 mkdir allowed anywhere inside an entry | killed |
   | M4 wildcard-in-entry path accepts `inside` | killed (2 tests) |
   | M5 no case folding in `_is_inside` | killed |
   | M6 `any` to `all` over entries | killed (2 tests) |
6. `ruff format --check tools/agent-workflow`: `50 files already formatted`; `ruff check tools/agent-workflow`: `All checks passed!` (one earlier run failed on RUF001, SIM105 and a long line in my new file; fixed by `chr()` constants, `contextlib.suppress` and `ruff format` of that file). `mypy` on `shell_targets.py` and the new test (strict, project pyproject, `MYPYPATH` hooks and tests): 1 error, `process_guard.py:1171: Returning Any from function declared to return "str"`, in a file this task did not change (pre-existing, not touched); none in the changed files.
7. README line 112 updated once (nested entries, prefix semantics, union, `mkdir -p` parent). Scratch under `.tmp/r3-guard-nested/` removed after the report.

## Research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| `os.path.normcase` on Windows | probe, Python 3.12.10 `.venv` | lowercases and converts `/` to `\`; hence the entry string never equalled one component | experiment |
| `Path.parts` on mixed separators and redundant `.`/`//` | same probe | `('.cache', 'tmp', 'f')` for all three forms | experiment |
| `_relative_dir` accepts nested entries | `guard_config.py:67`, `tests/test_guard_config.py:139` | forward slashes, no empty/`.`/`..` segment | source-verified |
| Other consumers of `allowed_dirs` | grep of `tools/` and `.claude/` | `tool_guard.py:310` passes the list, `:322` and `allowed_text` only print `f"{d}/"` (no comparison), `guard_config.py:200` validates; no other first-component comparison exists | source-verified |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Shell-write allowlist (entries may be nested) | `write_guard.allowed_dirs` in `tools/agent-workflow/guard_config.json:29` | `guard_config._relative_dir` inside `_list` (non-empty, unique, relative, forward slashes, no `.`/`..`/empty segment) | committed `[".tmp", "runs"]`; tests use `[".tmp", ".cache/tmp"]` | override: `test_nested_entry_alone_replaces_the_single_entries`, `test_overlapping_nested_entries_form_a_union`, `test_regression_entry_with_wildcard_stays_literal`, existing `test_override_allowed_dirs`; refusal: existing `test_guard_config.py` rows (empty, `..`, `.`, duplicate) and the `.tmp/agents` accept row at `:139` | configurable (no new setting) |
| `/` as the entry separator in `d.split("/")` | the same validation (`"\\" in value` refused) | enforced at load | n/a | refusal row above | protocol-bound |
| `MKDIR_VERBS = {"mkdir", "md"}` | not a deployment choice | n/a | n/a | N-32..N-37 | protocol-bound (unchanged) |
| `MAX_GLOB_MATCHES = 200` | unchanged | n/a | n/a | existing tests | safety-bound (unchanged) |

No new setting, no hidden default; the committed profile is unchanged.

## Completion report

- **Work completed:** `PathPolicy` compares an allowlist entry as a whole component prefix; tests, mutants, lint, README.
- **Result and evidence:** see Steps; 700 focused tests pass, 6/6 mutants killed.
- **Important changes and reasons:** three first-component comparisons replaced by `_is_inside` / `_is_entry`; sweep found no other comparison (`tool_guard.py:322` is display only).
- **Problems, risks and remaining work:** (a) `mkdir -p` of a nested entry may create an empty missing parent (approved, documented). (b) On POSIX the case mixes are refused (exact-case filesystem; also on a case-insensitive POSIX filesystem, fail-closed as before). (c) With overlapping entries, `_is_allowed_dir` is true for every entry, so a wildcard directly in a nested entry that also lies inside a broader entry (`.cache/tmp/*` under `[".cache", ".cache/tmp"]`) gets the per-match check (stricter than the literal-directory check; Sonnet differential: 18 combos newly blocked). A wildcard in a plain subdirectory of an entry (`.cache/tmp/sub/*`) still gets the literal-directory check, as before (pinned by `test_wildcard_in_a_subdirectory_takes_the_literal_directory_check`). The earlier wording of this note had it backwards (Gemini F-04, Sonnet note c). (d) Linux CI not run from this worktree (worktrees never run the full suite); the hard-link and junction tests skip if the platform refuses the fixture. (e) Pre-existing mypy error in `process_guard.py:1171`, unrelated.
- **Not run:** Linux/Ubuntu run, full suite, `--hypothesis-profile=explore` on the end-to-end property (git per example; the placement property was explored).

## Handoff

- **Current status:** implementation, tests, mutants, lint and README done in the worktree `r3-guard-nested` (branch `r3-guard-nested-20261021`); uncommitted.
- **What was already done:** see Steps.
- **What the next agent must do:** two reviewers (high-risk); the PM commits. Files: `tools/agent-workflow/hooks/shell_targets.py`, `tools/agent-workflow/tests/test_write_guard_nested.py`, `tools/agent-workflow/README.md`, `tasks/R3_GUARD_NESTED_TASK.md`.
- **What must not be repeated:** the nested-allow/baseline comparison, the mutant run and the lint run (all recorded above).

## Sonnet review (fresh reviewer, single pass, dec. 112; diff `0769e30f..f27ffe00`, Windows, `.venv` Python 3.12)

Step 0 (read-only role): unknowns were the junction/short-name/ADS directions and overlapping entries; finish line = no input admitted by the new code that is not strictly inside an entry (or mkdir of the entry), probes through the real hook, tests fail on the old source, README matches. Verdict: **READY**. No P0-P2.

### Findings (all nonblocking)

| # | Sev | Where | Input / observation | Impact and minimal fix | Evidence |
|---|---|---|---|---|---|
| 1 | P3 | `tests/test_write_guard_nested.py` (no test), `shell_targets.py:1921` | Mutant M7 (`_is_allowed_dir` returns `entry or inside`) survives 66/66: no test separates "wildcard directly in the entry" (per-match check) from "wildcard in a subdirectory of the entry" (literal-directory check). The behaviour is unchanged from the old code for single entries. | Test gap only. Fix: one case with a junction-to-outside child in `.cache/tmp/sub` and `rm .cache/tmp/sub/*`, pinning today's verdict. | reproduced (mutant run) |
| 2 | P3 | README line 112 | With overlapping entries `[".cache", ".cache/tmp"]`, `rm -r .cache/tmp` is allowed (inside `.cache`), so "never an allowlisted directory itself" is not true for an entry that lies inside another. Old code gave the same verdict (`A`); documented union semantics. | Doc nit: add "(unless another entry covers it)". | reproduced (differential `.cache|.cache/tmp::rm::.cache/tmp` = A in old and new) |
| 3 | P3 | task file, report (c) | The note says an overlapped nested entry "takes the literal-directory path". The code does the opposite: `_is_allowed_dir` is true for the nested entry, so the per-match check runs (stricter). Differential: 18 combos newly blocked, all `.cache/tmp/*` under `[".cache", ".cache/tmp"]`. | Wording only; behaviour is the safer one. | reproduced |

### Probes through the real hook (`tool_guard.py --git-mode pm`, stdin JSON, rc 2 = block, fixture repo with config `[".tmp", ".cache/tmp"]`, junctions `.cache/tmp/lnk_parent`->`.cache`, `lnk_models`->`models`, `.tmp/j_parent`->`.cache`)

49 commands, 0 mismatches. Blocked: `.cache/tmpx/f` (Bash, PS), `mkdir .cache` (Bash, PS, `New-Item -ItemType Directory`), `mkdir -p .cache/tmp/../zz`, `rm -rf`/`rmdir`/`mv` of the entry, `New-Item -ItemType File|Junction` at the entry, `.cache/tmp.`, `.cache./f`, `'.cache /f'`, ADS `.cache/tmp:s` and `.cache:s`, 8.3 `TMPX~1`/`CACHE~1`, all three junction escapes, `mkdir .tmp/j_parent`, `rm .cache/*`, `mkdir .cache/*`, `.cache/t[m]p/x`, `.cache/tm?`, `.cache/tmp/*/../../loose.txt`, `..` out of the entry, tracked `.cache/loose.txt`, `\\?\` and absolute parent paths, `cp x .cache`, `cp x .cache/tmp2`, `tee`, `bash -c` nested. Allowed: `mkdir -p .cache/tmp`, `New-Item -ItemType Directory -Path .cache -Name tmp`, `.cache/other/../tmp/ok.txt`, `.CACHE\TMP\ok.txt` (Windows), absolute entry path, `cp x .cache/tmp`, `.tmp/j_parent/tmp/ok.txt` (junction to the parent, resolves into the entry), `bash -c` into the entry.

Differential (old module from `0769e30f` vs new, 35,448 `PathPolicy.check` verdicts over segments `.cache .tmp runs tmp tmpx other sub TMP .CACHE models * .. .` up to depth 3, verbs write/mkdir/rm, entry sets `[.tmp, runs]`, `[.cache/tmp]`, `[.tmp, .cache/tmp]`, `[.cache, .cache/tmp]`): 0 changes for single-segment entries; every newly allowed verdict is strictly inside an entry or a mkdir of the entry (including paths that Windows resolves to it, `tmp.` and `./`); none involves `*` or `..`.

### Tests fail without the change, mutants (scratch copy, `-x -n 2`, `test_slot`)

Baseline 66 passed; source hunk reverted: fails (2 failed in the first 15). Own mutants, all killed except M7: M1 `<`->`<=`; M2 first component only; M3 `_is_entry` accepts anything at or below an entry; M4 entries not case-folded (the Hypothesis placement property kills it); M5 mkdir branch ignores the verb; M6 entry truncated to its first component; M8 joined-string prefix; M9 last entry only. M7 survived (finding 1). The two properties state the invariant (proper component prefix / equality, independent list-slicing oracle; the end-to-end one checks `PathPolicy.check` against it on a real fixture). `--hypothesis-profile=explore` not run (author ran it for the placement property).

### Coverage

| Dimension | Result |
|---|---|
| Prefix confusion, siblings, parent, entry itself | clean (probes, N-10..N-37) |
| Case, separators, trailing dot/space, 8.3, ADS, Unicode | clean: realpath resolves to the entry or leaves a non-matching name; lookalikes stay one component |
| `..`, junctions both directions | clean |
| Wildcards in entry, parent, bracket, `..` after `*` | clean (finding 1 is a test gap only) |
| `mkdir` / `-p` parents, `New-Item` forms | clean: plain `mkdir .cache` refused; only the entry itself is exempt, links and files are not |
| Overlapping entries | union as documented (findings 2, 3) |
| Config validation, other consumers | unchanged `_relative_dir` (no empty/`.`/`..`/backslash); `tool_guard.py:322` display only |
| Docs | README line matches the code except finding 2 |
| Lifecycle | no process left; scratch removed |
| Not run | Linux CI, full suite, `ruff`/`mypy` (author ran once), explore profile |

## Fix round 1 (tests and docs only; source unchanged; decisions 112, 130; user decision 432(1))

Fresh implementer; Windows, `.venv` Python 3.12; four `step.ps1` processes were running, so one worker (no `-n 2`).

| Finding | Fix | Evidence |
|---|---|---|
| Gemini F-01 (P2) | `test_overlapping_nested_entries_form_a_union` uses `[".cache/tmp", ".cache/tmp/sub"]` (12 rows) | fails on the old code |
| Gemini F-02 (P2) | `NoGitPolicy` (labelled test double: `_tracked` and `_worktree_paths` answer "nothing") for the end-to-end property; no git per example | `--hypothesis-profile=explore`, 2000 examples each, both properties: 2 passed (7.5 s) |
| Gemini F-03 (P3) | generator: upper-case segments, verbs `write rm mkdir md`, optional leaf (entry-level targets); oracle: inside, or entry under a mkdir verb | explore passed |
| Gemini F-04, Sonnet c | note (c) corrected above | n/a |
| Gemini F-05 (P3) | `test_regression_*` names and docstrings for the tests that pass on the old code | 3 pass on the old code |
| Gemini F-06 (P3) | `tool_guard.py:322` unchanged: display only, wording is clear | n/a |
| Sonnet P3 (M7) | `test_wildcard_in_a_subdirectory_takes_the_literal_directory_check`: fixture gets a hard link `.cache/tmp/sub/hard_sub.txt`; `rm .cache/tmp/sub/*` is A with `[".cache/tmp"]`, B once `sub` is itself an entry. N-57 already pinned `.cache/tmp/sub/*.log`. | M7 mutant (`_is_allowed_dir` accepts entry or inside): 1 failed, 68 passed, killed; fails on the old code |
| Sonnet P3 (README) | line 112: an entry inside another entry is covered by the outer one | n/a |

Finding while running the old copy: the former overlap test (`[".cache", ".cache/tmp"]`) did NOT pass on the old code as Gemini F-01 states: its `mkdir .cache/tmp` row failed there (an ordinary write below `.cache`, refused on the tracked file inside the entry). Split into `test_mkdir_of_an_entry_that_a_broader_entry_covers` (fails on old) and `test_regression_overlap_with_a_single_component_entry` (4 rows, passes on old).

Old code (`0769e30f` `shell_targets.py` in a copy under `.tmp/`): 25 failed, 44 passed of 69. Failures: 14 `test_nested_entry` cases, `test_case_and_separator_mixes` x4, `test_mixed_separators_exact_case`, `test_nested_entry_alone_replaces_the_single_entries`, `test_overlapping_nested_entries_form_a_union`, the M7 test, `test_mkdir_of_an_entry_that_a_broader_entry_covers`, `test_check_allows_iff_strictly_inside_an_entry` and `test_placement_property` (the latter only because `_is_inside` and `_is_entry` do not exist there). New code: 69 passed.
`ruff format --check tools/agent-workflow`: `50 files already formatted` (after `ruff format` of the new test file); `ruff check tools/agent-workflow`: `All checks passed!`. mypy `not_run` (tests-only change; the one earlier mypy run is recorded above).

## Gemini delta re-review (fix round 1)

- Every listed finding is fixed: Gemini F-01..F-06, Sonnet M7, README line 112, note (c). `NoGitPolicy` keeps the real decision path. No test is vacuous. No new finding. Verdict: READY.

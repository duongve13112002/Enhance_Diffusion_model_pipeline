> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-INV-FIX: review fixes for T-MEM (Part A) and pm_invariants silent misses (Part B)

Kind: code. Test sets: not applicable: PM tooling only (tools/agent-workflow), no configs, no src module. R-IDs: none (tooling). Branch `r3-mem-fix-20261029`, root `4f4e78a7`.

## Step 0

### Read so far (code, not assumptions)

- `cli_worker.py:407-457` `lint_gate`: `full = command == "start" or first.startswith("[NEW TASK")`, `first` = first non-empty line, case-sensitive. A4: `(ROOT / task_row[1]).read_text(...)` with no containment (an absolute `Task file:` replaces `ROOT` in `Path.__truediv__`).
- `brief_lint.py:425,430`: CLI reads `utf-8` and joins `footer.parents[1] / task_row[1]` without containment.
- `run_approval_gate.py:175,233,256`: `manifest["profile"]` and `--profile` are compared and stored as raw strings.
- `hooks/pm_invariants.py:189-223,333-349`: `process_command_lines` lists every process on the machine; `marker_running` matches a bare file name; `unpushed_age_minutes` (l.286-295) uses `@{u}..HEAD`, and `_run_lines` turns the git failure into `None`, so rule (b) is silent.
- Two supervisor scripts exist: tracked `tools/agent-workflow/pm-supervisor.ps1` (158 lines, root from `$PSScriptRoot`, tested by `test_pm_supervisor.py`) and PM-owned untracked `.tmp/pm-scripts/pm-supervisor.ps1` (98 lines, root hardcoded, older). `ci_wait_private.ps1` already writes `ci-watch-<run>.json` with `pid` + `created` (epoch seconds, from `(Get-Process -Id $PID).StartTime`), read by `ci_watch_alive` through `cli_worker.process_state` (tolerance 2 s).

### Unknowns (ranked, at most 5)

1. **Which supervisor file gets the heartbeat?** Recommendation: the tracked `tools/agent-workflow/pm-supervisor.ps1` (maintained, tested, portable root) and, only if the PM still launches the `.tmp/pm-scripts` copy, the same ~8 lines there (PM backs it up first). Which one does the PM launch?
2. **Config schema.** The heartbeat replaces `supervisor_markers`. Recommendation: bump `schema_version` to 2, replace `supervisor_markers` with `supervisor_heartbeat_file` (file name under the state directory, today's value `pm-supervisor.json`), keep `ci_watcher_markers`; the old key is refused with the field named (the loader already refuses unknown keys). Does the peer port read this config file? If it does, it must bump in step.
3. **Command-line fallback.** Recommendation: a marker line counts for the supervisor or the CI watcher only if the SAME line also names this project (the root path in either slash form, case-folded on Windows; for the CI watcher also the `owner/repo` parsed from `git remote get-url origin`). A relative-path start names neither, so only the heartbeat or `ci-watch` record counts. Accept?
4. **Old supervisor still running when the hook lands** has no heartbeat, so rule (a) warns "start the supervisor" until it is restarted. Recommendation: accept (the warning is true for the new contract) and say so in the README line.
5. **Never-pushed fallback.** Recommendation: when `@{u}` fails, run `git log HEAD --not --remotes --format=%ct`; if the repository has no remote at all (`git remote` empty) stay silent (counting all history would be noise). Accept?

### PM answers (2026-10-29, Step 0 read, build go): PM decision pending user review

1. The PM launches `.tmp/pm-scripts/pm-supervisor.ps1`: the heartbeat goes into the tracked `tools/agent-workflow/pm-supervisor.ps1` (with tests) AND the same lines in the `.tmp` copy (backup: `.tmp/pm-state/pm-supervisor.ps1.bak-20261029`); written only under this project's `.tmp/pm-state/`.
2. Accepted: `schema_version` 2 with `supervisor_heartbeat_file`; the peer repository has its own copy and config.
3. Accepted: a marker line counts only if it also names this project (root path in either slash form, or `owner/repo` from `git remote get-url origin`).
4. Accepted: an old supervisor without a heartbeat warns until restarted (README says so); the PM restarts it after the land.
5. Accepted: no remote at all = silent.
6. A1, A2, A4 accepted. `scripts/agy-runner/update.ps1`: listed in the sweep, no change.

### Progress (build log)

- Done, tests green (`test_pm_invariants.py` 166 passed; `test_pm_supervisor.py` 9 passed, 1 failed at base too): Part B in `hooks/pm_invariants.py` (schema 2, `supervisor_heartbeat_file`, `record_alive`/`supervisor_alive`, `Identity`/`project_identity`/`names_project`, `marker_running(lines, markers, identity)`, upstream fallback), config JSON, supervisor heartbeat in the tracked `pm-supervisor.ps1` and the `.tmp/pm-scripts` copy (both parse; the `.tmp` copy not run), tests incl. 3 Hypothesis properties.
- Decision: `supervisor_markers` is KEPT in schema 2 (PM answer 3 applies the project-naming rule to supervisor markers too); the new field adds the heartbeat. Pre-existing failure at base `4f4e78a7`: `test_pm_supervisor.py::test_a_dead_launcher_with_a_live_worker_process_says_send_refuses` (same assertion failure on a pristine copy of HEAD).
- Part A in progress: `brief_lint.py` has `is_brief_message`, `read_task_file`, `task_file_findings`, CLI `utf-8-sig`; still to do: `cli_worker.lint_gate` use them, `run_approval_gate` profile normalization, tests, docs, checks, mutants, report.

### Decisions I will take unless told otherwise

- **A1 invariant (allowlist):** a `send` message is linted as a full brief iff, after NFKC folding (fullwidth brackets), BOM removal and CRLF normalization, some line (leading whitespace, `#`, `>`, `<!--`, `*` markup allowed before it) matches `[NEW TASK` case-insensitively, anywhere including inside a fence (fail closed), OR `header_fields` finds a `Kind:` header outside fenced code. Everything else keeps the always-rules. `start` stays always full. Tests: tag case, leading comment/heading/blank lines/BOM/CRLF, fullwidth `［NEW TASK］`, `Kind:` first line, `Kind:` only inside a fence (not full), `[QA FEEDBACK]`, `[RETEST]`, `[EVALUATE]` without `Kind:` (not full), plus a Hypothesis property: any prefix of whitespace/markup/BOM before a valid tag still classifies as a brief; and a message with neither never does.
- **A2:** one `normalize_profile(root, text)` used by `record` and `check`: resolve against the root, require containment, store/compare the root-relative POSIX form; an outside path is a gate error (exit 2). Old manifests with a raw slash form still match after normalizing the stored value too.
- **A3:** `utf-8-sig` in the `brief_lint.py` CLI.
- **A4:** one shared `read_task_file(root, text)` in `brief_lint.py` (resolve, `is_relative_to(root.resolve())`); both callers use it; an outside path becomes a finding `task-file` (not a read), so `start/send` refuses and the CLI prints it.
- **B1/B2 sibling sweep (preliminary):**

| Place | Verdict |
|---|---|
| `pm_invariants.py` `process_command_lines`/`marker_running` (supervisor, CI watcher) | same defect: fix |
| `pm_invariants.py` `unpushed_age_minutes` `@{u}` | same defect: fix |
| `cli_worker.py` liveness (`process_state`, `entry_process_state`) | not affected: PID plus creation time, never a command line |
| `hooks/process_guard.py` | not affected: parses the text of a pending tool call, no process list, no upstream |
| `scripts/agy-runner/update.ps1:37` `Get-Process -Name agy` | same class (machine-wide by name), outside `tools/agent-workflow/`; a foreign `agy` only delays an update (conservative direction): list, no change unless you say so |
| prepush scripts, `push_guard` | no `@{u}` or process matching found by grep; reconfirm in step 6 |

### Plan (checkable finish line)

1. Part A: `lint_gate` classifier, shared `read_task_file`, CLI `utf-8-sig`, `normalize_profile`; tests per bug class.
2. Part B1: `ProjectIdentity` (root forms, `owner/repo`), heartbeat reader (`pid`, `created`, via `cli_worker.process_state`), `marker_running(lines, markers, identity)`; supervisor heartbeat write (and remove in `finally`); config schema 2.
3. Part B2: upstream fallback.
4. Tests in `tests/test_pm_invariants.py` and new cases for A: foreign supervisor line, stale heartbeat (dead PID; live PID with another creation time), live heartbeat, foreign `gh run watch`, own `gh run watch` naming the repo, branch without upstream (real temp git repo), one Hypothesis property on the marker/heartbeat decision.
5. Docs: README hook row, `docs/agent-workflow.md` pointer only if budget allows (6000 limit, now 5997: no growth), `implementation-notes.md` line stays with the PM.
6. Checks once: ruff format/check, mypy win32 and linux on changed files, focused tests through `test_slot.py` `-n 2` with `ANTHROPIC_BASE_URL` removed, 3-5 mutants (classifier tag test, containment check, creation-time compare, upstream fallback, identity match).

Finish line: every test above passes; each of A1-A4, B1, B2 has a test that fails on the old code; mutants killed or listed; sibling table complete; scratch removed.

## Completion report

**1. Work completed (by file).** Kind: code, PM tooling only. Test sets: not applicable.
- `tools/agent-workflow/brief_lint.py`: `is_brief_message` (A1), `read_task_file` and `task_file_findings` (A4), CLI reads `utf-8-sig` (A3).
- `tools/agent-workflow/cli_worker.py`: `lint_gate` uses both helpers; `FULL_BRIEF_TAG` removed.
- `tools/agent-workflow/run_approval_gate.py`: `canonical_text`, `normalize_profile`; `record` and `check` compare the repo-relative POSIX form (A2).
- `tools/agent-workflow/hooks/pm_invariants.py` and `pm_invariants_config.json`: schema 2, `supervisor_heartbeat_file`; `record_alive`, `supervisor_alive`, `project_identity`, `names_project`, `marker_running`; never-pushed fallback in `unpushed_age_minutes` (B1, B2).
- `tools/agent-workflow/pm-supervisor.ps1` (tracked) and `.tmp/pm-scripts/pm-supervisor.ps1` (PM-owned copy, authorized): `-HeartbeatFile`, heartbeat `{pid, created, root}` under `.tmp/pm-state/`, removed in `finally` (own record only).
- Tests: `test_pm_invariants.py`, `test_pm_supervisor.py`, `test_brief_lint.py`, `test_run_approval_gate.py`. Docs: `tools/agent-workflow/README.md` (old supervisor without heartbeat warns until restarted), `tasks/R3_MEM_TASK.md` line 74.

**2. Result and evidence (all unit, CPU; run once on the final bytes).**
- `run_tests.py` of the four files, through `test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` removed: 291 passed, 1 failed in 28.97s. The failure is `test_pm_supervisor.py::test_a_dead_launcher_with_a_live_worker_process_says_send_refuses`; it fails identically on a pristine HEAD copy, so it is pre-existing (not caused here).
- `ruff format --check`: `8 files already formatted`. `ruff check`: `All checks passed!` (the fullwidth test strings carry `# noqa: RUF001`).
- mypy --strict win32: `Success: no issues found in 4 source files`. linux: 1 error, `cli_worker.py:585 Module has no attribute "WinDLL"`, pre-existing from commit 457d302bc, not touched.
- Mutants on a scratch copy, focused tests only:

| # | Mutant | Result |
|---|---|---|
| M1 | marker ignores project identity | killed (1 failed) |
| M2 | heartbeat creation time not compared | killed (2 failed) |
| M3 | no never-pushed fallback | killed (1 failed) |
| M4 | `[NEW TASK` tag recognised on line 1 only | killed (2 failed) |
| M5 | task-file containment removed | killed (2 failed) |
| M6 | profile `normpath` removed | killed (1 failed) |

  Equivalent on Windows (not a survivor): dropping only `.replace("\\", "/")` in `canonical_text`, because `os.path.normcase` already maps `\` there; Linux CI is the canonical run, and I did not run Linux (`not_run`).
- `not_run`: full suite (forbidden in worktrees), Linux/CI, the `.tmp/pm-scripts` supervisor copy (parses OK, never started), live supervisor restart, GPU, network, paid calls.

**3. Important changes and reasons.**
- B1: a heartbeat record (PID plus creation time) is trusted first; a marker line counts only if the same line also names this project (root path in either slash form, or `owner/repo` from `git remote get-url origin`; a local-path remote gives no slug). Rejected: a PID-only file (PID reuse), command-line matching alone (the defect).
- B2: `git log HEAD --not --remotes` when `@{u}` fails; silent when there is no remote at all (PM answer 5).
- A1 allowlist invariant: a `send` is a full brief iff, after NFKC fold, format-character strip and CRLF normalization, some line opens with `[NEW TASK` (any case; comment/markup prefix allowed; a fence does not hide it) or a `Kind:` header stands outside a fenced block; everything else keeps the always-rules. `start` is always full. Hypothesis property covers the prefix, case and spacing classes.
- A2: lexical canonical form, `/` only, `normcase` on Windows; an outside path exits 2. A4: `resolve()` then `is_relative_to(root.resolve())` (junction test passes).

**4. Problems, risks, remaining work.** The pre-existing test failure and `WinDLL` mypy error above. The old running supervisor writes no heartbeat, so the hook warns until the PM restarts it; the PM must also keep `supervisor_heartbeat_file` and `-HeartbeatFile` equal. No Git writes were made; the PM commits.

**5. Configuration audit.**

| Item | Class | Config / example | Override test | Refusal test |
|---|---|---|---|---|
| `supervisor_heartbeat_file` | configurable | `pm_invariants_config.json` | yes | yes (missing, non-string, path separators) |
| `supervisor_markers`, `ci_watcher_markers` | configurable | same file | yes (existing) | yes (existing) |
| `SCHEMA_VERSION` 2 | protocol-bound | n/a | version-1 file refused | yes |
| `REMOTE_URL` regex (GitHub URL forms) | protocol-bound | n/a | https, ssh, `.git`-less forms | local-path remote gives no slug |
| Heartbeat fields `pid`, `created`, `root` | artifact-bound | n/a | live and stale cases | damaged file ignored |
| `_TAG_LINE`, `KINDS` | protocol-bound | n/a | variants in tests | n/a |
| 2 s creation-time tolerance | protocol-bound (cli_worker, unchanged) | n/a | n/a | n/a |

No `defect` literals remain. No model, GPU, path-outside-root or secret handling is involved.

**Sibling sweep (decision 130), grep-confirmed on `tools/agent-workflow` (non-test) and `scripts/`.**

| Place | Verdict |
|---|---|
| `pm_invariants.py` supervisor and CI-watcher process matching | same defect, fixed |
| `pm_invariants.py` `@{u}` | same defect, fixed |
| `cli_worker.py` liveness (`process_state`, `entry_process_state`) | not affected: PID plus creation time, no command line |
| `hooks/process_guard.py` | not affected: parses a pending tool call's text; no process list, no upstream |
| `pm-supervisor.ps1` `Get-Process -Id $PID` | not affected: own PID only |
| `scripts/agy-runner/update.ps1:37` `Get-Process -Name 'agy'` | same class, outside `tools/agent-workflow/`; a foreign `agy` only delays an update; no change per PM |
| prepush scripts, `push_guard` | not affected: no `@{u}` and no process matching |

**6. Current status:** REVIEWING (ready for PM review; nothing committed).

## Handoff

- **Current status:** build and self-review done; uncommitted in worktree `r3-mem`, branch `r3-mem-fix-20261029`.
- **What was already done:** Part A (A1-A4) and Part B (B1, B2) implemented with tests; static checks, focused tests and 6 mutants run once on the final bytes; sibling sweep complete; scratch cleaned.
- **What the next agent must do:** PM reviews and commits; restart the supervisor from `.tmp/pm-scripts/pm-supervisor.ps1` (edited, never run) so the heartbeat appears; a fresh reviewer checks the delta; investigate the pre-existing `test_a_dead_launcher_with_a_live_worker_process_says_send_refuses` failure and the `WinDLL` linux mypy error as separate tasks.
- **What must not be repeated:** do not rerun the four test files or ruff/mypy on these bytes; do not replay M1-M6 unless the target changes; do not match processes by marker alone.
- **Lessons learned:** (1) writing a test file through Python `read_text`/`write_text` on Windows turned LF into CRLF (symptom: eol warning) - use Edit, or `newline="\n"`. (2) An escaped fullwidth character in an Edit call was normalized back to the literal character (symptom: "No changes to make") - use `# noqa: RUF001` for intentional ambiguous test strings.

## T-INV-FIX2

- **Root cause:** the supervisor was wrong, the test fixture was legacy. `pm-supervisor.ps1` printed "send resumes it" for every dead launcher unless `worker_alive` was true. `cli_worker.py send` refuses on a worker that is ALIVE and also on one it cannot verify (UNKNOWN, a PID recorded without `worker_created`, no `last_used`), unless `--pid-checked`. The old test recorded `worker_pid` with no `worker_created`, so `entry_process_state` gave UNKNOWN, `worker_alive` was null, and the wrong "resumes" text appeared.
- **Fix:** `pm-supervisor.ps1` line 96 gains a `worker_state -eq 'unknown'` branch: "...worker pid N cannot be verified; send refuses until --pid-checked or retire --force". `.tmp/pm-scripts/pm-supervisor.ps1` has no dead-launcher code (older script), so no change there.
- **Tests:** the existing test now records `worker_created` (ALIVE path: "still runs; send refuses"); a new test keeps the legacy record (UNKNOWN path). `test_pm_supervisor.py` + `test_cli_worker.py` + `_identity` + `_live`: 176 passed (`test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` removed). `ruff format --check`: `1 file already formatted`.
- **Mutant (1, scratch copy):** `worker_state -eq 'unknown'` changed to `'zzz'`: killed (the new test fails). Linux/CI `not_run`.
- Scratch removed; no Git writes; nothing left running.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 flow docs and tooling P3s (task file)

- **Trivial:** no. Role: dev. Worktree `.tmp/worktrees/r3-flow-docs`, branch `r3-flow-docs-20261028`, base `7188224b`.
- **Requirements:** none of R-261; process documentation and PM/agent tooling only. Decisions 500-510, 503, 165.
- **Configuration impact:** None for runtime: no service, model or backend code changes. Tooling values stay in `guard_config.json` / `pm_invariants_config.json`; the new watcher-state path is added there, not hardcoded.

## Step 0 (decision 336)

### 1. Unknowns and failure modes

| # | Unknown | Evidence now | Failure mode |
|---|---|---|---|
| U1 | `tools/agent-workflow/gemini-ws.ps1` is **already tracked** and already has what B4 asks for: `tools/` is in its unconditional `$allow` list, `-ExtraNotes`, `Assert-AgyIdle`. The PM-local copy `.tmp/pm-scripts/gemini-ws.ps1` is the older 1494-byte version. Only `agy_sanitize.py` is untracked. | `tools/agent-workflow/gemini-ws.ps1:25-35`; references in `test_agy_lib.py:370`, `test_clean_checkout.py:63`, `CLAUDE_CLI_SUBAGENTS.md:103`, `README.md:44`, `PM_POLICY.md:67`, `docs/agent-workflow.md:47` | A rename to `agy_review_ws.ps1` breaks 6 references and two tests; a second script duplicates the first. |
| U2 | `docs/agent-workflow.md` is 6035 chars against a 6000 budget (already over). The new section needs about 2000 chars. | `doc_budgets.json`, `wc -c` | Over budget fails the PM hook at the next session start. |
| U3 | `pm_invariants` finds the CI watcher by `ci_watcher_markers: ["ci_wait_private.ps1"]` in process command lines (`pm_invariants.py:305`). A watcher started through the Claude tool has no marker. A state file needs PID identity (PID reuse) and a stale-file rule (watcher killed, file left). | `pm_invariants_config.json:11` | False "no CI watcher" nags (today) or, with a naive file, a stale file hides a real missing watcher. |
| U4 | `_moves_head` treats `checkout`/`reset` with `--` as path-only even when nothing follows `--` (`tool_guard.py:754-760`). | code read | `git checkout main -- && git push` slips past the push guard as "path-only". |
| U5 | `pid_alive` on Windows calls `kernel32.OpenProcess` without `restype`/`argtypes` (`cli_worker.py:399-410`). | code read | 64-bit handle truncated to a C int. |
| U6 | The sanitizer must match the runner's path lint in `scripts/agy-runner/agy-lib.ps1` (not yet read). The test has to run the real lint patterns, not a copy. | not yet read | A copied regex drifts from the runner. |
| U7 | The docs must state "decisions 500-510", but `DECISIONS_INDEX.md` has 500-509 and no 510 yet (PM-owned). | `DECISIONS_INDEX.md:94-103` | A wrong decision claim. I will take 510 (no cost cap) only from `ORCHESTRATION.md` and cite it as briefed. |

### 2. Questions (ranked, each with a proposed answer)

1. **B4 versus the tracked `gemini-ws.ps1` (U1).** Proposed: do **not** rename or duplicate. Promote only `agy_sanitize.py` to `tools/agent-workflow/agy_sanitize.py`. Add a `-Sanitize` switch to the existing `gemini-ws.ps1` that runs it over `notes/*.md`. Keep `tools/` in the archive as it is today, so the "include `tools/`" option is already met and needs no switch. Tests: sanitizer against the real `agy-lib.ps1` path lint (via the existing `agy_lib_driver.ps1` pattern). If you want the `agy_review_ws.ps1` name anyway, say so and I will rename it and fix all 6 references.
2. **Budget (U2).** Proposed: keep 6000. Move the tools table rows in `docs/agent-workflow.md` to a link into `tools/agent-workflow/README.md`, which already holds them, to free about 2000 chars for the new section. If that cannot fit without dropping a rule, I stop and ask before raising the budget.
3. **CI watcher signal (U3).** Proposed: `ci_wait_private.ps1` writes `.tmp/pm-state/ci-watch.json` (`run_id`, `pid`, process creation time) at start and removes it in a `finally`. `pm_invariants` counts the watcher as running only if the file parses, the PID is alive and its creation time matches (`cli_worker.pid_alive`/`windows_process_start`); a stale file is deleted and counts as not running. The command-line marker stays as a fallback. Needs the PM-local script edit (untracked), which I list in the task file and hand over as a patch since it is outside git.
4. **`CLAUDE.md`/`AGENTS.md`.** Proposed: no change. `CLAUDE.md` already points to `.agents/ORCHESTRATION.md`, and the budget is 28216 of 29000.
5. **Mutants.** Proposed: 3 on the B fixes: empty-`--` check, `pid_alive` argtypes, watcher identity check. Each runs on a scratch copy with focused tests only.

### 3. Plan

| Step | Work | Done check |
|---|---|---|
| 1 | Read `ORCHESTRATION.md`, `agy-lib.ps1` lint, the existing tests for each B target | notes in this file |
| 2 | B2: `_moves_head` requires at least one word after `--`, plus tests (`git checkout main -- && git push`, `git reset HEAD~1 -- && git push`, `-- file` stays path-only) | focused tests pass |
| 3 | B3: `pid_alive` restype/argtypes, plus a Windows test of the declared types | focused tests pass |
| 4 | B1: watcher state file in `pm_invariants` and the PM-local script, with tests: live, stale PID, reused PID, bad JSON, missing | focused tests pass |
| 5 | B4: tracked `agy_sanitize.py`, `-Sanitize` switch, lint-pattern tests | focused tests pass |
| 6 | A1-A3: the docs section, ORCHESTRATION section 13 one-liners, two link lines; budgets checked | `wc -c`, `session_context` budget check |
| 7 | ruff format/check and mypy once each; 3 mutants; audit; clean `.tmp/r3-flow-docs/` | results in this file |

Finish line: all test files above green through `test_slot.py`, ruff/mypy clean, the budget script shows no over-budget file, `Configuration audit` rows filled below.

## PM answers (accepted 2026-10-28)

B4 keep the `gemini-ws.ps1` name, promote only `agy_sanitize.py` (start from the PM-local newer rules), add `-Sanitize`; budget stays 6000 (link the tools table to the tools README); watcher: edit `.tmp/pm-scripts/ci_wait_private.ps1`; no CLAUDE.md/AGENTS.md change; cite decision 510.

## Steps

1. **B2 done.** `tool_guard._moves_head`: `checkout`/`reset` with `--` are path-only only when a non-empty word follows `--`. Tests added to `test_push_guard.py` (empty `--`, `-- ""`, two-path form stays allowed).
2. **B3 done.** `cli_worker.pid_alive` on Windows: private `WinDLL`, `restype`/`argtypes` for OpenProcess/GetExitCodeProcess/CloseHandle, handle closed in `finally`, pid range check. Test with a fake kernel32 and a handle above 32 bits.
3. **B1 done.** Signal: `ci_wait_private.ps1` writes `.tmp/pm-state/ci-watch-<RunId>.json` (`run_id`, `pid`, `created` epoch s) and removes it in `finally`. `pm_invariants.ci_watch_alive` counts a record only when `cli_worker.process_state(pid, created) == ALIVE` (PID alive and same creation time); stale or reused-PID or damaged files are ignored and never deleted by the hook; the command-line marker stays as fallback. Deviations from Step 0: file name is per run (`ci-watch-*.json`, so two parallel watchers cannot remove each other's record); the hook does not delete stale files (a delete could race a new watcher writing its record). Verified live: the PowerShell creation time equals `process_start` to 0.1 ms (scratch probe `.tmp/r3-flow-docs/probe_check.py`).
4. **B4 done.** `tools/agent-workflow/agy_sanitize.py` (module with `sanitize()`/`main()`), `gemini-ws.ps1 -Sanitize [-Python]`, `tests/test_agy_sanitize.py` (real lint through `agy_lib_driver.ps1`). The lint test found a real bug that the PM-local copy also has: a placeholder ending in `>` before `/` (`<venv>/Scripts/x`, `<scratch>/tests/x`) is read by the lint as an absolute path (`/Scripts/`); fixed by running the `SYS/` rule after all placeholders (output `<venv>SYS/Scripts/x`). Also added rules the PM copy lacked: UNC, `~/`, `%VAR%`/`$env:` paths, `..` segments, `.tmp\` with backslash. The PM-local `.tmp/pm-scripts/agy_sanitize.py` stays the older copy; use the tracked one.
5. **A done.** `docs/agent-workflow.md` (5973 of 6000 characters): the Tool map table became a link to the tools README, the Guard hooks table a short paragraph with a link, and the section "Orchestration flow (decisions 500-510)" was added (links `.agents/ORCHESTRATION.md`, copies none of its rules). `.agents/ORCHESTRATION.md` section 13: five one-line bindings (flow link, PID identity and reboot, push marker, Gemini workspace, GPU peers). Link lines in `tools/agent-workflow/README.md` and `docs/README.md`; `-Sanitize` and the real allowlist in the README `gemini-ws.ps1` row and in `CLAUDE_CLI_SUBAGENTS.md` (its "src, tests, configs, scripts" was stale). `CLAUDE.md`/`AGENTS.md` unchanged (PM). Decision 510 is cited from the brief; `DECISIONS_INDEX.md` (PM-owned) has no row 510 yet.
6. **PM-local, untracked:** `.tmp/pm-scripts/ci_wait_private.ps1` was rewritten (writes and removes `.tmp/pm-state/ci-watch-<RunId>.json`; `RunId` validated as digits). It is not in git; the PM keeps it. Until a watcher is started through it, `pm_invariants` still falls back to the command-line marker.

## Checks

| Check | Result |
|---|---|
| Focused tests (`test_push_guard`, `test_cli_worker_live`, `test_pm_invariants`, `test_agy_sanitize`, `test_agy_lib`, `test_clean_checkout`), `-n 2`, through `test_slot.py` | 361 passed in 45.64 s |
| `ruff format --check tools/agent-workflow` | `60 files already formatted` |
| `ruff check tools/agent-workflow` | `All checks passed!` |
| mypy on the 9 changed Python files | no error in a changed line; 22 older errors remain in `test_cli_worker_live.py` (lines 37-593) and 1 in `hooks/process_guard.py:1171`, none from this task; CI does not run mypy on `tools/` |
| Mutant 1: `_moves_head` empty-`--` check replaced by `if True:` | killed (4 `test_push_guard` failures) |
| Mutant 2: `pid_alive` OpenProcess `restype`/`argtypes` removed | killed (2 failures in `test_pid_alive_on_windows_declares_the_kernel32_types`) |
| Mutant 3: watcher identity `process_state(...) == ALIVE` replaced by `pid_alive(pid)` | killed (`test_record_with_a_reused_pid_is_ignored`) |
| Flake `test_read_of_the_result_silences_it_until_it_changes` | failed once in a parallel run, passed in the final run; test untouched |
| Full suite, CI | `not_run`: worktrees never run the full suite (rule 111); the Ubuntu CI of the push is canonical. The Windows-only tests (kernel32 types, real path lint) skip on Ubuntu. |
| Linux/POSIX branch of the new code | `not_run`: no Linux host |
| Live `gemini-ws.ps1 -Sanitize` with a Gemini job | `not_run`: only the wiring test and the lint test over `notes/*.md` ran; no agy job was started |

## Open for the PM

- Commit and push (workers do not). `DECISIONS_INDEX.md` has no row 510; the docs cite it as briefed.
- `.tmp/pm-scripts/ci_wait_private.ps1` is untracked; its change is already in place.
- Optional: replace the PM-local `gemini-ws.ps1` and `agy_sanitize.py` copies with the tracked ones.

## Configuration audit

Configuration impact: None for runtime (no model, service or backend code changed; agent tooling, hooks and documents only). The values below are tooling values, not deployment or user choices.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| CI watcher record glob `ci-watch-*.json` (`CI_WATCH_GLOB`) | none: shared name between `ci_wait_private.ps1` and `pm_invariants.py` | counts only a JSON object with valid `pid`, valid `created` and `process_state == ALIVE` | the PM-local script writes it | refusal: `test_damaged_watch_records_are_no_signal` (10 variants), exited-watcher and reused-PID tests; override: `test_only_ci_watch_records_by_run_count`, `test_one_live_record_among_stale_ones_is_enough` | artifact-bound (file name contract between two tools) |
| PID identity tolerance (2 s on the creation time) | `cli_worker.process_state` (existing) | reused by the new check | n/a | `test_record_with_a_reused_pid_is_ignored` | safety-bound (guards against PID reuse) |
| `ci_watcher_markers` command-line fallback | `pm_invariants_config.json` (existing, unchanged) | existing config validation | `pm_invariants_config.json` | existing tests | configurable |
| Push guard: `--` with no word after it still moves HEAD | `HEAD_MOVERS` / `HEAD_MOVING_FLAGS` in `tool_guard.py` (existing) | n/a | n/a | `test_head_moving_checkout_and_reset_still_block` (4 new rows); `git checkout main -- a.txt b.txt` stays allowed | safety-bound |
| `pid_alive` pid range (`0 < pid < 2**32`) and kernel32 prototypes | none | returns False outside the range | n/a | `test_pid_alive_on_windows_declares_the_kernel32_types` (exit codes 259 and 0, 64-bit handle) | protocol-bound (Win32 `DWORD`/`HANDLE` types) |
| Sanitizer placeholders (`ROOT/`, `DRIVE/`, `UNC/`, `SYS/`, `UP`, `<scratch>/`, `<venv>`, `<secrets-dir>`, `<home>`) and the top-level directory list | none: they mirror `Get-AgyPathRule` in `scripts/agy-runner/agy-lib.ps1` | the real lint runs over the output | n/a | `test_sanitized_offending_text_passes_the_real_path_lint`, `test_corpus_covers_every_rule_the_runner_lint_defines` (a new lint rule without a corpus line fails), Hypothesis idempotence property | protocol-bound (to the runner lint) |
| `gemini-ws.ps1` directory allowlist; `-Sanitize`, `-Python` | script parameters (`-Python`); the allowlist is existing code | throws if the Python path is missing or the sanitizer exits non-zero | `.venv/Scripts/python.exe`, then `.venv/bin/python` | `test_scripts_are_wired_to_the_helpers` (order: check, `New-Item`, copy, sanitize) | safety-bound (no `.secrets`, `models`, `.venv`) |

Retained literals in changed code classed `defect`: none.

## Review 1

Independent single pass (decision 112), diff `7188224b..326d48f2`. Verdict: **returns for F1-F3** (P2); F4-F5 nonblocking. Probes ran against the real `tool_guard.evaluate`, the real `agy-lib.ps1` lint (through `tests/test_agy_lib.violations`) and the real `pm_invariants.ci_watch_alive`; scratch removed afterwards.

| # | Sev | File:line | Probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P2 | `hooks/tool_guard.py:760` | repo with a valid marker for HEAD, then `git checkout other -- $EMPTY && git push`; also `-- "$EMPTY"`, `-- $(true)`, `` -- `true` ``, `-- ${EMPTY}`, `-- $env:EMPTY ; git push`, `-- @() ; git push` | verdict `A` (allowed); expected `B`: an unquoted variable or substitution that expands to nothing leaves a bare `--`, and `git checkout other --` switches branch. `any(rest[cut+1:])` takes any non-empty token as a path | the empty-`--` fix is bypassed by the common `git checkout $BRANCH -- $FILES` shape with an empty `$FILES`; the push then goes out for an unlinted HEAD | treat a word after `--` that contains `$`, a backtick or `@(` as possibly empty (so it counts as HEAD-moving); add rows to `test_head_moving_checkout_and_reset_still_block` | reproduced |
| F2 | P2 | `agy_sanitize.py:42-43` (rule order) | real lint over the sanitized text of: `D:\\proj\\.venv\\Scripts\\python.exe`, `path .secrets\\key and .venv\\lib`, `[.venv]\\\\lib`, `.VENV/x and .SECRETS\y`, plus 1500-line random fuzz (seeds 1-3, 6 residual hits, all this class) | lint still reports `UNC path` (`<venv>\\Scripts`: `>` before `\\`), `drive-letter path` (`.venvc:/` becomes `<venv>c:/`), `home path` (`.venv~user/`), `.venv path`/`.secrets path` (upper case; the lint is `(?i)`, the rules are not). The second pass changes the text again, so it is not idempotent. Expected: a passing lint, as `-Sanitize` promises | the runner refuses the workspace (fail-closed, no leak); `-Sanitize` does not guarantee a launchable workspace for JSON-escaped Windows paths (`\\`) or upper-case names. The Hypothesis property did not find it | run `RULES` to a fixpoint (loop until the text stops changing), make the `.venv`/`.secrets` patterns `(?i)`; add the four lines above to `OFFENDING` | reproduced |
| F3 | P2 (guard bypass, **pre-existing**, not in this delta; separate task, does not fail this attempt) | `hooks/tool_guard.py:59-62` | `git config alias.co checkout` in the repo: `git co other -- && git push` and `git co other -- a.txt && git push` verdict `A`; alias `sw = checkout other --`: `git sw && git push` `A`; `git update-ref HEAD other && git push` `A`; `git symbolic-ref HEAD refs/heads/other && git push` `A` | expected `B` (HEAD moved in the same command). `HEAD_MOVERS` is matched on the literal subcommand; `_git_alias` is used only for the pushing alias | the push marker can be bypassed by an alias, `update-ref` or `symbolic-ref` | resolve aliases through `_git_alias` before `_moves_head`; add `update-ref`, `symbolic-ref`, `branch -f`/`-M` to the movers | reproduced |
| F4 | P3 | `hooks/pm_invariants.py:142,155-166` | records `ci-watch-1.json` = `[` x 100000 (RecursionError) or `{"pid":5,"created":<400 digits>}` (`as_time` raises OverflowError in `math.isfinite`), then a valid live `ci-watch-2.json` | `ci_watch_alive` returns `False`; expected `True`. The outer `except Exception` ends the loop, so one damaged file hides a live record | a spurious "push and run CI" nag; contradicts the docstring "damaged files count as no record". The test's 10 damaged variants never sit beside a live one | move the `try` inside the loop (`continue` on error) | reproduced |
| F5 | P3 | `docs/agent-workflow.md:51` | compare with `.agents/ORCHESTRATION.md`, `tasks/PM_POLICY.md`, `DECISIONS_INDEX` row 260 | the line '"Merge" means into the working branch; `main` only after decision 260' is not in ORCHESTRATION or PM_POLICY, and decision 260 is a one-time authorization (merge `r3-batch-20261011` into main after green CI), not a standing rule. Decision 510 ("no per-turn cost or time cap", the "Worker limits" bullet of the same file) has no `DECISIONS_INDEX` row, and ORCHESTRATION section 13 does not state it (acknowledged in U7) | the doc states two rules that no owning file holds | drop the "main only after decision 260" sentence or cite the file that owns it; add the 510 row (PM) before accepting | reasoned |

Checked and clean (probes all `B` as expected): `git checkout|reset <ref> --` with nothing after, `-- ''`, `'--'`, `;`, `|`, `&`, `&&`, `||`, newline, `# c`, `-C <dir>`, `-c k=v`, `-c alias.x=...`, `cmd /c`, `bash -c`, `sh -c`, `powershell -Command`, `pwsh -c`, PowerShell `&` and `& "git"`, `iex`/`Invoke-Expression`, `git.exe`, `GIT`, `/usr/bin/git`, `command`, `env`, `xargs`, `eval`, quoted `g''it`/`"push"`, `{ }`, subshell, trailing `&`. Allowed by design: `-n`, `--git-dir`, `--work-tree`. CI watcher: stale PID, reused PID (3 s off), ms instead of s, PID 0/-1, top-level list, BOM, directory named like a record, wrong file names all give `False`; 1.5 s off, a string PID and a record whose name and `run_id` differ give `True` (by design; the hook cannot tell which run a watcher watches, so a live watcher of an older run also silences rule (b), like the old marker).

| Dimension | Result |
|---|---|
| Push guard (`--` variants, quoting, separators, `-C`, `-c`, alias, `cmd /c`, `&`) | F1, F3 |
| CI-watcher record (stale, reused PID, malformed, other run) | F4; the rest clean |
| Sanitizer vs real lint | F2; the 14 `OFFENDING` and 9 `HARMLESS` lines pass; `.venv/Scripts` gives `<venv>SYS/Scripts` as documented, no other text corruption found |
| Docs vs ORCHESTRATION / PM_POLICY / code | F5; `docs/agent-workflow.md` is 5973 of 6000 (the only changed file with a budget); the removed tool and hook tables still exist in the tools README (25 hits); flags `--pid-checked`, `--purge-transcript`, `--profile`, `--mcp`, `DENIED_TOOLS`, `worker_profiles.json`, `prepush_mark.py` all exist; no rule dropped |
| `pid_alive` ctypes types | clean (private `WinDLL`, handle closed in `finally`, range check) |
| Tests and configuration audit | the audit rows hold; gaps are F1, F2 and F4 (no test puts a damaged record beside a live one, no JSON-escaped `\\` or upper-case line in `OFFENDING`) |

Checks run: `test_agy_sanitize`, `test_push_guard`, `test_pm_invariants`, `test_agy_lib`, `test_cli_worker_live` through `test_slot.py` with `-n 2`: 356 passed in 45.56 s. Mutant 1 (rule (b) uses the command-line marker instead of `watcher_running()`): killed (2 failures in `test_pm_invariants.py`). Mutants 2 and 3: `not_run` (the author's three already cover `_moves_head`, `pid_alive` and the identity check). ruff and mypy: `not_run` (the author ran them once on the same bytes; no new code from me).

## Round 1 fixes (done, 2026-10-29)

- F1+F3 `tool_guard._moves_head` (class: a call that may move HEAD must not pass the push guard): a word after `--` makes a checkout/reset path-only only if it is non-empty and free of `$`, backtick, `@(` / `@{` / a bare `@` (the parser drops `()`), `%x%`. Fail-closed allowlist: `NON_MOVING_GIT` (known built-ins); every other subcommand (alias, `git-<x>` program, now also parsed as `git <x>`, so `git-push` is a push) and any `-c alias.*` / `--config-env=alias.*` counts as moving HEAD. `update-ref`, `stash`, `bisect`, `filter-branch`, `fast-import` added to `HEAD_MOVERS`; `symbolic-ref` moves only when it sets or deletes. Sweep: `git --list-cmds` (main, others, builtins) against both sets: no overlap; uncovered built-ins (lfs, read-tree, merge-*, checkout-index, ...) count as movers on purpose. Residual: an expansion BEFORE `--` (`git checkout $REF -- a.txt`) is not treated as a flag.
- F4 `ci_watch_alive`: `try` inside the loop; 5 raising records (deep nesting, 400-digit created and pid, NUL bytes, truncated) beside a live one.
- F2 `agy_sanitize`: fixpoint loop (`MAX_PASSES` 8, `RuntimeError` -> `main` returns 1, file untouched), every rule case-insensitive where the lint is. Tests parse the real 8 patterns from `agy-lib.ps1`, port `Test-AgyTraversal`, and run a Hypothesis property (sanitized text passes the lint, second run changes nothing); a Windows-only test compares the port with the real lint line by line.
- F5 `docs/agent-workflow.md`: decision 510 citation kept; the sentence about "Merge" and `main` after decision 260 dropped (260 is a one-time pre-approval for `r3-batch-20261011`; no standing rule in PM_POLICY, PM_WORKFLOW_RULES or ORCHESTRATION). 5902 characters.
- Literals: `NON_MOVING_GIT`, `HEAD_MOVERS`, `MAYBE_EMPTY`, `GIT_PROGRAM` safety-bound; `MAX_PASSES` safety-bound.
- Checks: `test_push_guard`, `test_pm_invariants`, `test_agy_sanitize`, `test_agy_lib`, `test_cli_worker_live`, `test_clean_checkout` through `test_slot.py` `-n 2`: 437 passed. `ruff format --check tools/agent-workflow`: `60 files already formatted`; `ruff check`: `All checks passed!`; mypy on the 6 changed files: only the old `hooks/process_guard.py:1171` error. Mutants (scratch copy, focused tests), all killed: (1) F1 guard ignores `MAYBE_EMPTY`; (2) F2 one pass; (3) F3 unknown subcommand trusted; (4) F3 `-c alias.*` ignored; (5) F4 `try` back outside the loop.
- Found on the way: a literal NUL byte and real newlines inside string literals (shell heredoc escaping) were fixed before the first run; a 100000-character parametrize id broke `PYTEST_CURRENT_TEST` (ids added).

## Review 2 (delta `326d48f2..18c41ee3`, decision 112)

**PASS.** No new P0-P2 finding. Probes ran against the real `tool_guard.evaluate`, the real `agy-lib.ps1` lint and the real `ci_watch_alive`; scratch removed.

| Finding | Status | Evidence |
|---|---|---|
| F1 possibly-empty word after `--` | fixed | with a valid marker: `-- $v`, `"$v"`, `${v}`, `$env:V`, `(Get-Item nothing*)`, `$(...)`, `%FILES%` all `B`; `-C x checkout -- $v` `B`; redirections after `--` (`2>&1`, `>nul`, `<nul`, `&>`, `\|`) `B`; `-- a.txt` and `-- a.txt 2>&1` stay `A` |
| F2 sanitizer (rule order, case) | fixed | real lint over JSON-escaped `.venv\\lib`, `.secrets\\\\srv`, `.VENV/`, `.SECRETS\`, `.venvc:/`, `.venv~user/`, `[.venv]\\\\lib`: 0 violations; fuzz seeds 1-3 (4500 lines): 0 violations (round 1: 6); 300000 random strings: 0 `RuntimeError` (no spurious refusal); ordinary text keeps its meaning |
| F3 alias / `update-ref` / `symbolic-ref` | fixed | `git co other && git push`, `git sw`, `git co -- x`, `git-co`, `git-checkout(.exe)`, `git-switch`, `GIT-CO`, `update-ref`, `symbolic-ref HEAD refs/heads/x` (also `-m why`, `--`, `--no-recurse`) all `B`; reads (`symbolic-ref HEAD`, `--short`, `-q`) `A`; `git-push` without a marker `B`; `-c alias.*` `B` through git_guard |
| F4 damaged watcher record | fixed | deep nesting, 400-digit `created` or `pid`, `NaN`/`Infinity`, invalid UTF-8, each beside a live record: `True`; damaged only: `False` |
| F5 docs | fixed | the "main after decision 260" sentence is gone; `docs/agent-workflow.md` 5902 of 6000 characters. Decision 510 still has no `DECISIONS_INDEX` row (PM-owned, acknowledged) |

Residual, nonblocking (P3):
- R1: an allowlisted built-in that carries `-c alias.*` or `--config-env=alias.*` (`git -c alias.x=y push`) is treated as a mover, so `_push_reasons` skips its own marker check (`tool_guard.py` `_moves_head` then `continue`). Today the `-c` form is blocked by git_guard and `--config-env` is `redirected` (allowed before this delta too), so no new bypass; it would matter only if git_guard were set to `warn` or `off`. Fix: check `sub == "push"` before the mover branch.
- R2: over-blocking. `git stash list && git push` and `git read-tree`/`git merge-file`/`git svn` before a push are refused as "maybe an alias" or HEAD movers (reason shown). Fix: add read-only stash forms and the plumbing names to `NON_MOVING_GIT` if it gets in the way.
- R3: `symbolic-ref --del HEAD` and `-qd HEAD` (abbreviated or clustered delete) count as a read; git refuses to delete HEAD, so no effect.
- R4: on several files, `agy_sanitize.main` rewrites the earlier files before it refuses a later unsettled one (a failed run leaves a part-sanitized `notes/`; `gemini-ws.ps1` then throws, so no job starts).

Mutants (scratch copy, focused tests, `-n 2`): M1 `MAYBE_EMPTY` without `$`/backtick: killed (8 failed); M2 `alias_cfg` ignored for built-ins: killed (2 failed); M3 `MAX_PASSES` 8 to 1: killed (55 failed). `not_run`: the author's 437 tests, ruff and mypy (no suspicion; the author ran them once on these bytes); Linux branch (no host).

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX7: Ubuntu shard 4 hang and failure (CI run 38840579565)

Brief: `.tmp/pm-state/briefs/ci-fix7.full.md`. Requirements: R-261 (process), decisions 159, 259, 261, 111.

## Step 0 (decision 336)

### Evidence so far (read-only; no edit made)

| Fact | Source | Label |
|---|---|---|
| Shard 4 = `scripts/ci_test_shard.py --index 4 --total 4` (greedy by file size; 154 files, same count as the log). Reproduced locally: 9883 tests collected for `-m "not serial_lifecycle"`, ids in `.tmp/ci-fix7/ids.txt`. | script + local `--collect-only` | reproduced |
| The log has **two** `F`, not one: line 730 (02:51:39, 31%) and line 765 (03:00:05, 56%). Both follow long gaps (10.5 min at 29-30%; 1-2 min gaps at 57-59%). | log | observed |
| Last progress 03:27:37 = 131 lines x 72 = 9432 of 9883 done; then 61 min silence to the 120 min job timeout (04:28:43). 451 tests never reported. | log | observed |
| Under `-n 2` xdist load scheduling hands out chunks, so percent maps to collection index only roughly. 29-31% is about index 2953-3100 (`test_editor_warm_pool`, `test_embedding_gemma2_backend`, ...); 56% is about 5545-5700 (`test_placement_replan*`); the hang is after 9432 (`test_verifier_select` ... `test_wp12_*`, or later files). These are candidates, not culprits. | local mapping | reasoned |
| `faulthandler_timeout=900` arms `faulthandler.dump_traceback_later(timeout, file=dup(stderr fd))` per item in `pytest_runtest_protocol`. Source: `_pytest/faulthandler.py`, pytest 9.1.1. | installed source | documented |
| On Linux an xdist worker keeps its real fd 2: execnet `init_popen_io` redirects fd 2 to devnull only `if os.name == "nt"`, and `Popen(args, stdout=PIPE, stdin=PIPE)` leaves stderr inherited. So a dump from a worker should reach the job log. Source: `execnet 2.1.2` `gateway_base.py:1765-1799`, `gateway_io.py:34`. | installed source | documented |
| No dump appeared, so: (a) no single item ran 900 s inside a worker, i.e. the stall is outside a test body (master/xdist/coverage teardown, worker crash with the controller waiting, or a worker stuck between items), or (b) something closed or redirected fd 2, or (c) the stalled code holds the timer thread. A grep of `src`, `tests`, `scripts` finds no `faulthandler.cancel/dump_traceback_later` and no `dup2` onto fd 2 in the product path (matches are probe fixtures and a monkeypatched test). | grep + reasoning | reasoned |
| `pytest-timeout` is **not** in `requirements-dev.txt` (pins: pytest 9.1.1, xdist 3.8.0, asyncio 1.4.0, cov 7.1.0). Not installed in `.venv` either. | requirements-dev.txt, `.venv` listing | verified |
| pytest-timeout README (latest 2.5.0): `signal` method dumps other threads' stacks to stderr then `pytest.fail()`s (run continues; conflicts with SIGALRM users; main thread only); `thread` method dumps all stacks then `os._exit()` (kills the worker; xdist reports a crashed worker and replaces it). README does not discuss xdist. Minimum pytest version is stated inconsistently (8.0 vs 8.4); needs the package metadata. | README (public page) | documented, version not yet verified |

### 1. Unknowns and failure modes

1. **Which tests stalled and failed.** Windows cannot reproduce a Linux-only stall; the 2 `F` names are not in the log (job cancelled before the summary). Failure mode: guessing a culprit from the percent window and fixing the wrong class.
2. **Why no faulthandler dump.** The two documented paths above say it should print; (a)/(b)/(c) are unresolved without a Linux run.
3. **Stall outside test bodies.** If the hang is in the controller or at worker/session teardown (coverage combine, orphan child holding a pipe; orphan pid 14838 was a late-spawned process), no per-test timer can see it. Only a CI-level guard (step timeout, a wall-clock watchdog) would.
4. **Safety rule conflict.** Footer rule 6 forbids `faulthandler_timeout`/`dump_traceback_later` in my runs; CI-FIX6 already uses `faulthandler_timeout=900` on Ubuntu only (guarded by `tests/conftest.py`). `pytest-timeout`'s thread method is a timer-thread design, and its signal method uses SIGALRM; both need the same Linux-only guard and neither can be run locally on Windows.
5. **New dependency.** `pytest-timeout` is not pinned. Adding it changes `requirements-dev.txt` and the CI install; I may not install it.

### 2. Questions (ranked)

1. **May I add `pytest-timeout==<latest verified>` to `requirements-dev.txt`** (test-infra only, Ubuntu-only activation, mirroring the CI-FIX6 guard, value in the workflow, not in source)? Proposed: yes, with `timeout_method=thread` so a hang kills only the stuck worker and prints all stacks, and a per-test value such as 300 s (checked against `--durations` of the passing shards before choosing). Without a new pin, the alternative is only `faulthandler_timeout` + `faulthandler_exit_on_timeout` (already installed), which I can implement now; it dumps and exits the worker, which xdist reports as a crash.
2. **Is a second CI run on a diagnostic-only branch acceptable** (the PM dispatches it) to get the stacks, if the static review does not name the stall? Proposed: yes, with the new per-test timeout so the run self-diagnoses within minutes, plus a workflow `timeout-minutes` for the pytest step so the job dies earlier than 120 min with the stacks printed.
3. **Scope of the fix at 31% and 56%:** the brief names one failure; the log has two. Proposed: treat both as the same open item; name them by a local Windows run of the candidate files (`test_editor_warm_pool`, `test_embedding_gemma2_backend`, `test_placement_replan*`) under `-n 2`, plus a code review for Linux-only branches; if they pass locally, label them `reasoned` and fix by class.
4. **Gap tests as the class:** treat any test with a wait of more than about 60 s on a loaded 2-vCPU runner as a defect candidate and bound it with an injected clock or small configured deadline? Proposed: yes, only for tests I can tie to the gaps.
5. **Windows-side local reproduction limit:** accept `reasoned` for the Linux-only part? Proposed: yes.

### 3. Plan and finish line

1. Map the three windows to concrete tests and read them for Linux-only branches, long waits, signals, subprocess, `fork`, sockets, event loops (read-only). Finish: a table of candidate tests with the suspect mechanism and the `reproduced` or `reasoned` label.
2. Run the candidate files locally (CPU, `test_slot.py`, `-n 2`, timeout-wrapped, no `faulthandler_timeout`) with `--durations=30` to find tests with waits over about 60 s. Finish: durations list in this file.
3. Fix the root cause of the class in the product or test code; sweep sibling tests with the same pattern (grep). Hypothesis not needed unless a parser is touched.
4. Make the next hang self-diagnosing (depends on question 1): per-test timeout with stacks in the job log on Ubuntu only, a value in `cpu-ci.yml`, a refusal guard on Windows as in `tests/conftest.py`, and a step-level `timeout-minutes` below the job limit. Finish: a unit test for the guard (non-default value accepted, invalid value refused), `ruff check`, `ruff format --check`, `flake8`, `mypy` once each.
5. Mutants (3-5) only if product code changes; focused tests only.
6. Docs once at acceptance: `docs/note/` entry for the plugin evidence, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md` (symptom, root cause, rule), and the doc budget check. `tasks/STATUS.md` stays PM-owned.

Finish line (checkable): the two `F` tests are named (or labelled `reasoned` with the code path) and fixed or explained; the stall candidate is fixed or the self-diagnosing timeout is in place and tested; lint, types and focused `test_slot` runs are green; scratch under `.tmp/ci-fix7/` deleted; no process left running.

### Configuration impact (provisional)

Test-infra only: the timeout value and method live in `cpu-ci.yml` / `requirements-dev.txt`, not in product code. Product configuration: none, unless the root cause is found in product code, in which case the audit rows are added before that edit.

## PM decision (Step 0 approved)

No new dependency. Ubuntu: lower `faulthandler_timeout` plus `faulthandler_exit_on_timeout` (both verified in `_pytest/faulthandler.py`, pytest 9.1.1: `addini("faulthandler_exit_on_timeout", type="bool", default=False)`, passed as `exit=` to `dump_traceback_later`), `-v`, a step `timeout-minutes` below the job limit; Windows guard kept. Value chosen from `--durations` of earlier Ubuntu logs (slowest passing test seen: 353 s, `test_auto_reference_use_guard` / `test_json_depth`, `.tmp/ci-logs/ubuntu-24-04-Python-3-12-shard-1.txt`), so **600 s**, in the workflow only.

## Progress (context checkpoint)

- Earlier run (R3-CI-FIX6 task, "Hang analysis"): Windows AND Ubuntu shard 4 stalled at the same relative point (9576/9972, 96%); a local whole-shard run passed in 20 min. Today: Ubuntu stalls at 9432/9883 (95.4%). Not one test; the gaps also grow with run time (10.6 min at 29%, 1-3 min at 57-93%). Hypothesis (reasoned, unproven): memory or resource starvation of the 2-core hosted runner late in the run. Local probe: `.tmp/ci-fix7/memprobe.py` (RSS, threads, handles, children per 100 tests per process) over the whole shard 4; output `.tmp/ci-fix7/full.log`, `.tmp/ci-fix7/probe/*.tsv`.
- Candidate files around the three windows (`.tmp/ci-fix7/cand.txt`, 1692 tests, `-n 2`, Windows): 1692 passed, 31 skipped, 407 s, slowest 26 s. No slow or failing test there.
- Edits so far: `.github/workflows/cpu-ci.yml` (Ubuntu `-v`, `faulthandler_timeout=600`, `faulthandler_exit_on_timeout=true`, `CI_HEARTBEAT_SECONDS=120`, step `timeout-minutes` 105/80; Windows keeps `-q`), `tests/support/ci_heartbeat.py` (new), `tests/conftest.py` (heartbeat hooks), `tests/unit/test_ci_stall_diagnostics.py` (new).
## Completion report (R-261)

**Result.** The two `F` tests and the stalled test are NOT named: the `-q` log has no ids or summary, and nothing reproduces locally (whole shard 4, Windows, `-n 2`: 9783 passed; the three windows around 31%, 56% and 95%: 1692 passed, slowest 26 s). Root cause stays `reasoned`: late-run starvation or a runner freeze outside a test body (no dump fired; growing gaps; same relative stall point on both OSes in CI-FIX6). The change makes the next failure or stall name itself.

**Changes.** `.github/workflows/cpu-ci.yml` (Ubuntu `-v`, `faulthandler_timeout=600`, `faulthandler_exit_on_timeout=true`, `CI_HEARTBEAT_SECONDS=120`; step `timeout-minutes` 105/80 under the job limits 120/90; Windows keeps `-q`), `tests/support/ci_heartbeat.py` (new), `tests/conftest.py` (configure, unconfigure, logstart, logfinish hooks), `tests/unit/test_ci_stall_diagnostics.py` (new), `docs/note/ci-stall-diagnostics.md` and its index line, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md` (one entry rewritten; the file was 20192 characters at HEAD, over its 20000 budget, and is now about 20.2k: the overage predates this task, the PM condenses).

**Local probe.** Whole shard 4 with a psutil sampler: worker RSS 835 to 999 MB and 872 to 1135 MB, threads 21 to 28, handles 756 to 1472, no child growth (Windows). No leak that starves 7 GB. That first run exported an empty `CUDA_VISIBLE_DEVICES` and 29 tests failed with "ambient GPU visibility remapping" (my probe artifact, not CI; CI sets no such variable).

**Checks (each once, final bytes).** New tests plus `test_pytest_safety.py` via `test_slot`: 52 passed, 1 skipped. `ruff check` clean; `ruff format --check`: "3 files already formatted"; flake8 no output; mypy "Success: no issues found in 330 source files". Mutants (scratch copy, focused tests): 3 of 3 killed (`value <= 0` to `< 0`; `// 1024` to `// 1000`; the "(between tests)" label). No product code changed, so no product mutants. Linux run, the diagnostic CI run: `not_run` (the PM dispatches it).

**Configuration audit (test infra only).**

| Value | Class | Where | Override test | Refusal test |
| --- | --- | --- | --- | --- |
| `faulthandler_timeout=600`, `faulthandler_exit_on_timeout=true` | configurable (workflow, Ubuntu) | `cpu-ci.yml` `$stall` | contract test reads the line | Windows still refuses a positive timeout (`test_pytest_safety.py`) |
| `CI_HEARTBEAT_SECONDS=120` | configurable (workflow) | `cpu-ci.yml` | nested pytest prints lines at 0.2 | `abc`, `0`, `-1`, `nan`, `inf` refused; bad value gives USAGE_ERROR |
| step `timeout-minutes` 105/80 | configurable (workflow) | `cpu-ci.yml` | contract test: below the job limit | n/a |
| `/proc` paths, `n/a`, line format | protocol-bound | `ci_heartbeat.py` | fake procfs test | missing procfs gives `n/a` |
| thread join `interval + 5` | safety-bound | `ci_heartbeat.py` | thread closes test | n/a |

**Current status.** Code, tests, docs done and checked on Windows; not committed; scratch deleted. Awaiting review and the PM's one diagnostic Ubuntu CI run on this branch.
**What was already done.** Step 0 approved; reproduction attempts (shard, windows, whole shard) failed to show a defect; option verified in pytest 9.1.1 source; diagnostics implemented, tested and mutated.
**What the next agent must do.** After the diagnostic CI run, read the last `-v` ids and the last `[heartbeat]` lines per worker (`gw0`, `gw1`, `main`) and any 600 s stack dump; name the two `F` tests from `-rfE`; then fix that class and sweep siblings. A heartbeat that stops on all processes means the runner froze, not a test.
**What must not be repeated.** Do not re-run the whole shard 4 on Windows (passes, nothing to learn); do not export `CUDA_VISIBLE_DEVICES` for pytest; do not add `pytest-timeout` (no download needed); do not lengthen `faulthandler_timeout` over 600 s without new `--durations`.

## AUTO PROGRESS 2026-10-16T12:12:22+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-ci-fix7):
  - `## r3-ci-fix7-20261016`
  - `M .github/workflows/cpu-ci.yml`
  - `M tests/conftest.py`
  - `?? tasks/R3_CI_FIX7_TASK.md`
  - `?? tests/support/ci_heartbeat.py`
  - `?? tests/unit/test_ci_stall_diagnostics.py`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix7/tests/unit/test_ci_stall_diagnostics.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix7/tests/conftest.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix7/tasks/R3_CI_FIX7_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix7/.github/workflows/cpu-ci.yml`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix7/tests/support/ci_heartbeat.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix7/.tmp/ci-fix7/memprobe.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix7/.tmp/ci-fix7/files_in.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix7/.tmp/ci-fix7/window.py`
- last assistant text: Status: ruff, ruff format and flake8 are clean on the new and changed files, and mypy passes on 330 files. I'm waiting on the slot-limited test runs: the new tests and the full-shard memory probe.

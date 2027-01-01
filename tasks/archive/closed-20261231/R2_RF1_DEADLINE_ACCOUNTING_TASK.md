> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 R-F1: deterministic deadline accounting in the shared scheduler and the service qualification harnesses

- **Assigned:** 2026-10-02 by the PM, after the user chose "fix now".
- **Responsible role:** Developer.
- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2, attempt 1 of 2.
- **Difficulty:** moderately hard. The scheduler is shared by every service, and the change sits on an evidence-hashed code path.
- **Effort:** high, because a mistake silently breaks live qualification or changes service counters.
- **Worktree:** `.tmp/worktrees/rf1-20261002`, branch `rf1-20261002`, base `84bd13d`.

## Objective

Make the outcome of a queued request that expires deterministic in the scheduler's counters and in every live qualification harness. Remove the unlocked cancel/`set_exception` window. Make every harness failure record name the failing check. Then list exactly which bound reports become stale.

## Context (read these, not the whole history)

- `tasks/R2_P4B_LIVE_REQUAL_TASK.md`:
  - "PM decision on F1";
  - "PM triage of the P4b reviews" (Opus R1).
- The probe `runs/r2-p4b/20261002-075438/checks/f1-scheduler-race-probe.py` and its `.txt` output.
- `.tmp/pm-archive/p4b/P4B_REVIEW_OPUS55.md` (R1, R2) and `P4B_REVIEW_SOL61.md` (the F1 answers and N3 on the invalidation scope).
- `tasks/LESSONS_LEARNED.md`, last entry: "a live qualification asserted one side of a deadline race".

## Defects to fix

1. **Accounting race.** In `ConcurrentBatchScheduler.submit` (`src/image_correction/concurrency.py`), a caller whose `future.result(timeout)` expires cancels a still-queued future, and `rejected` is not incremented. If the scheduler worker, or another caller's `submit`, runs `_discard_unrunnable_locked` first, the expiry is counted (`rejected += 1`). The caller sees `ServiceDeadlineError` either way.
   - **Goal:** one queued request that expires is counted exactly once, whichever thread observes it first. It is never counted twice, and it is never counted after it started running.
   - Choose and document the semantics, with one of two approaches:
     - count every pre-execution expiry in `rejected`, consistently, which is likely the smallest change;
     - or add a separate counter.

     If `ConcurrencySnapshot` changes, update every consumer and its schema.
2. **Unlocked cancel window (Opus R1).** `_discard_unrunnable_locked` checks `future.cancelled()` and then calls `set_exception`. The caller's `future.cancel()` runs outside the scheduler lock, so it can land in between and raise `InvalidStateError`.
   - **Goal:** no `InvalidStateError` can escape into the worker or into an unrelated caller's `submit`, whatever the interleaving.
   - Also check that the late-completion and admission-release callbacks still fire exactly once.
3. **Harness assertions.** Update every live qualification harness that asserts the scheduler counters for its deadline case so that it asserts the new deterministic value and nothing order-dependent:
   - `editor_concurrency_smoke.py` (`_build_report`, the schema `scheduler_rejected`);
   - `flux2_service_concurrency_smoke.py`;
   - `qwen21_qualification.py` (service);
   - `flux2_private_http.py`;
   - the served Images Edit evidence, if it asserts counters.

   Grep `src/` for `rejected`, because the PM's list may be incomplete. Old reports must not validate as new ones unless their recorded counters are still correct under the new semantics; if a schema version must change, change it.
4. **Failure records.** Each such harness's failure record gains a non-sensitive `failed_check` code (a short enum, no payloads or paths) that names the predicate that failed. The SDXL `_build_report` currently raises one generic message for eleven predicates, and `_write_failure` keeps only the exception type.

## Scope

- **In scope:**
  - `concurrency.py`, the harness modules above and their tests;
  - `tasks/` records, plus doc updates once at acceptance (`docs/gpu-execution.md` or `docs/editors.md` where they describe counters).
- **Out of scope:**
  - any GPU or live run (the PM schedules the requalification afterwards);
  - `configs/` rebinding;
  - changes to deadline or batch-window values.

## Expected output and acceptance criteria

- **Deterministic CPU regression tests on the real scheduler** for these cases, using barriers or events, not sleeps-and-hope:
  - the caller cancels first;
  - the scheduler expires first;
  - another caller's `submit` expires it;
  - the cancel lands between the check and `set_exception`. Inject it deterministically, for example with a future subclass or a test seam that is labeled test-only.

  Each case asserts the counter value and that no exception escapes.
- **Harness tests** that drive the SDXL harness through both orderings with a fake service and assert the report and `failed_check`. Do the same for every other changed harness.
- **Existing counter tests:** every existing test asserting counters still passes, or is updated with a stated reason.
- **Hash-scope impact table.** For each bound report in `configs/dev.yaml` and the example profiles, say whether its implementation hash closure includes a changed file. Derive this from each module's `*_IMPLEMENTATION_FILES` or the equivalent; do not guess. That gives the exact list of reports the PM must requalify. Run `scripts/verify_evidence_bindings.py configs/dev.yaml` and `scripts/check_evidence_composition.py configs/dev.yaml`; their staleness failures must match the table.
- **Checks:**
  - ruff, ruff format, flake8 and mypy (CI scope) clean;
  - only the focused test files that cover the change, run serially;
  - 3-10 targeted mutants on a copied tree.

## Constraints

- AGENTS.md sections 4-7.
- Interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, read-only.
- Set `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert that `image_correction` is imported from the worktree's `src`.
- Put TMP, TEMP and TMPDIR under `<worktree>/.tmp/rf1/`.
- Run pytest with `-p no:cacheprovider` and a unique `--basetemp`.
- Never use `-n`; run one pytest process at a time, because the laptop overheats.
- Copied-tree mutants use `PYTHONPATH=<copy>/src` and `-o pythonpath=<copy>/src`.
- No full suite in the worktree.
- Delete your own scratch before handoff.

## Security cautions

- Never open, list, search, copy or hash anything under `.secrets/`.
- No installs, network, GPU, providers or Gemini.
- No broad `git status` from the main checkout. In the worktree, `git status` is fine.
- No commit and no push; the PM integrates.
- Do not edit `runs/` or `configs/` bindings.

## Configuration impact

None expected, for these reasons:
- The fix changes scheduler accounting semantics and harness assertions, not an operational value.
- The deadline-case timeout `batch_window_milliseconds / 4000` in the SDXL harness stays a harness-derived test input. Classify it in the audit as test-only, or as configurable if you move it into settings.
- If you add any new literal, for example a `failed_check` enum or a schema version, classify it as protocol-bound in the audit.
- If you find that a real setting is needed, stop and report it instead of adding it.

## Required handoff

Keep the handoff to about one page. It must contain:
- the result;
- a table of checks;
- the Configuration audit table, with every changed literal classified;
- the hash-scope impact table;
- not_run items;
- **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Put full commands and mutant lists in this file under "Attempt 1".

## Attempt 1

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 R-F1 deadline accounting.
- **Responsible role:** Implementer; assigned Codex GPT-6.1 Sol, moderately hard, high effort.
- **Reasoning effort and reason:** High; shared scheduler state, callback ownership and evidence closure require interleaving analysis.
- **Preloaded skills:** No matching project config-audit/handoff-report skill is exposed in this session; their mandatory fields are taken from the project template directly. No GPU skill is applicable.
- **Objective:** Count every pre-execution deadline expiry once, serialize cancellation, identify qualification failures and enumerate stale evidence.
- **Current status:** REVIEWING; see completion report below.
- **What was already done:** Read AGENTS.md including section 13, last three lessons, task, P4b decision/triage, both archived reviews and the kept race probe/output. Inspected scheduler, callers, harnesses, tests and CI checks.
- **Scope and affected files:** Scheduler and five qualification harnesses, focused tracked regressions and this task record.
- **Expected output / acceptance criteria:** All acceptance criteria above; CPU-only evidence, copied-source mutants and a one-page handoff.
- **Constraints and security cautions:** Canonical read-only environment, serial pytest, local scratch, opaque secrets, no runtime/live/network/install/binding/publication actions.
- **What must not be repeated:** Historical probabilistic probe and GPU attempts, full suite, unchanged mutants or rebinding.

### Configuration impact

None: accounting and qualification protocol predicates change, with no operational setting, timeout, batch window, profile or default change. Existing `/ 4000` deadline fixture stays test-only. Rejection count 1 and any failure-check codes/schema identity are protocol-bound evidence constants. All model/provider/path/device/resource/quality/lifecycle settings remain unchanged.

### Implementation plan

1. Hold the scheduler condition for caller cancellation and count successful first cancellation once. Keep scheduler-generated expiry distinct from a running timeout so queued expiry does not defer admission release. Atomically claim a future before setting its expiry exception to tolerate the forced check/cancel seam.
2. Preserve ConcurrencySnapshot fields. Require SDXL rejected=1 and reject old counter=0 reports; successful-only FLUX/Qwen/HTTP/served exercises keep rejected=0. Separate every combined final-check predicate and persist only fixed failure codes.
3. Add event/future-controlled scheduler interleavings, late-completion/release checks, fake harness success/failure and old-report refusal tests. Run focused files serially and targeted mutants against copied source.
4. Derive the profile report inventory from YAML bindings and implementation-file closures, then run both checkers with main evidence read-only and candidate source. Run CI-scoped static checks, inspect diff and every acceptance gate, remove owned scratch and hand off. Repository acceptance docs are deferred to PM per section 13 Lean delivery.

### API/environment evidence

Canonical Python 3.12.10 interpreter and pip prefix verified; image_correction import asserted below this worktree/src. Inspected installed standard-library Future.cancel/set_exception: cancel returns True even if already cancelled, and set_exception rejects CANCELLED/FINISHED. set_running_or_notify_cancel is the atomic pending-state claim. No dependency, device or dtype changes.


### Completion report

- **Work completed / result:** READY for independent CPU/source review. The scheduler counts every pre-execution deadline expiry exactly once in `rejected`, regardless of observer; running timeouts and shutdown cancellation are not deadline rejections. Caller cancellation holds the scheduler condition, and expiry claims Future state atomically before `set_exception`. The queued-expiry marker prevents spurious late-completion/admission-release callbacks. `ConcurrencySnapshot` fields are unchanged.
- **Harness behavior:** SDXL's final predicate, emitted counter and report schema all require `scheduler_rejected=1`. Legacy counter-zero reports fail validation without relying only on a hash mismatch. FLUX/Qwen service, private HTTP and served Images Edit exercise successful-only scheduler batches, so their required count remains zero. They have no queued-deadline ordering to replay. Their fake-service success cases still pass, and injected rejection/cleanup/batch failures assert specific codes. All eleven SDXL final predicates have individual runner/failure-record regressions; served final predicates are also individually covered.
- **Failure records:** All five harness modules' failure writers emit a fixed `failed_check` enum value. Named final scheduler/lifecycle/batch predicates retain their exact code; unclassified execution exceptions use `execution`, publication validation uses `report_validation` in the Qwen HTTP writer, and teardown without an exception uses `teardown`. Arbitrary exception attributes or strings cannot enter this field. Existing redacted error messages remain compatible. No successful-report version bump is needed: SDXL's literal constraint rejects the obsolete value; other old recorded zero counters still have the correct meaning, while implementation-hash checks reject stale artifacts.
- **Important changes:** `test_queued_deadline_is_explicit_and_frees_admission_capacity` changes its expected counter from zero to one because the caller-first expiry now has the same accounting as scheduler-first expiry. No deadline, batch-window, configuration, binding, dependency or model value changed.
- **Problems corrected during this attempt:** A scratch audit initially assumed capability evidence had `report_path`; it does not. The final audit selects the actual served implementation closure by the evidence's `concurrency_mode`. A generated Qwen failure-dictionary edit had invalid syntax and was corrected before tests. Six new served tests initially expected a returned failure summary; the runner intentionally raises, and the assertions were corrected without changing runtime behavior. The unmodified launcher test lacks a worktree `.venv`; it was then exercised successfully with the real canonical root/environment and worktree scratch, without modifying its function or weakening containment.
- **Risks / remaining work:** This is CPU contract and source evidence only. Eleven dev report identities are intentionally stale; no requalification, config rebinding, GPU/provider use, quality acceptance, release, commit or push occurred. Parent-workspace rules have newer decisions 120/124 about review and delayed end-of-R2 CI; their high-risk review requirement still calls for fresh Sol 6.1 and Opus 5.5. PM applies acceptance documentation and integration policy after review. AGENTS.md and CLAUDE.md remain synchronized and unchanged.

### Checks and full commands

Working directory is this worktree. Every Python command uses the absolute read-only interpreter `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` (below: `$python`). Common PowerShell environment:

```powershell
$python = 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = Join-Path $PWD 'src'
$env:TMP = Join-Path $PWD '.tmp/rf1/temp'
$env:TEMP = $env:TMP
$env:TMPDIR = $env:TMP
$env:MYPY_CACHE_DIR = Join-Path $PWD '.tmp/rf1/mypy'
$env:RUFF_CACHE_DIR = Join-Path $PWD '.tmp/rf1/ruff'
& $python -c "import sys,pathlib,image_correction,pip; assert sys.prefix != sys.base_prefix; assert pathlib.Path(image_correction.__file__).resolve().is_relative_to(pathlib.Path.cwd()/'src'); assert pathlib.Path(pip.__file__).is_relative_to(pathlib.Path(sys.prefix)); print(sys.version, sys.executable, image_correction.__file__)"
```

The temporary `run.ps1` applied this environment to each invocation and forwarded the arguments below. No pytest processes overlapped; no `-n` was used. Standard `project_tmp` fixtures also created uniquely named scratch under the worktree `.tmp/tests`; Qwen's test-owned `runs/test-qwen21-*` fixtures removed their synthetic outputs in teardown. Existing main-checkout evidence was read only. In-process HTTP tests exercised localhost doubles, not external/provider traffic or live inference.

| Command after `$python` | Actual result | Retained log |
|---|---|---|
| `-m pytest tests/unit/test_concurrency.py tests/unit/test_editor_concurrency_smoke.py tests/unit/test_editor_service.py -p no:cacheprovider --basetemp=.tmp/rf1/pytest-first --no-cov -q` | 45 passed; initial scheduler/SDXL/service coverage | `first-tests.txt` |
| `-m pytest tests/unit/test_editor_concurrency_smoke.py tests/unit/test_flux2_service_concurrency_smoke.py tests/unit/test_qwen21_qualification.py tests/unit/test_flux2_private_http.py tests/unit/test_images_edit_qualification.py -p no:cacheprovider --basetemp=.tmp/rf1/pytest-harnesses --no-cov -q` | 233 passed, 7 failed, 2 skipped; six new test expectation errors corrected below, one canonical-env launcher mismatch tested below | `harness-tests.txt` |
| `-m pytest tests/unit/test_concurrency.py tests/unit/test_images_edit_qualification.py -k 'deadline_accounting_is_once or running_timeout_releases or served_final_predicate_is_recorded' -p no:cacheprovider --basetemp=.tmp/rf1/pytest-delta --no-cov -q` | 11 passed, 117 deselected; changed interleaving seam and corrected served assertions only | `delta-tests.txt` |
| `-m pytest tests/unit/test_concurrency.py -p no:cacheprovider --basetemp=.tmp/rf1/pytest-scheduler-final --no-cov -q` | 21 passed; final worker guards and both late-completion orderings | `scheduler-final.txt` |
| `-m pytest tests/unit/test_concurrency.py -k failure_check_codes -p no:cacheprovider --basetemp=.tmp/rf1/pytest-codes --no-cov -q` | 1 passed, 21 deselected; new enum/redaction test only | `codes-tests.txt` |
| `.tmp/rf1/launcher_check.py` | PASS: unchanged `test_windows_venv_launcher_and_real_child_share_the_owned_job`, canonical root passed as its `project_root`, scratch at `<worktree>/.tmp/rf1/launcher-check`; real owned child exited/reaped | `launcher-check.txt` |
| `.tmp/rf1/evidence_audit.py --check` | 56 binding occurrences, 35 unique paths; binding checker exit 0 (15 OK), composition checker exit 1 (8 expected staleness failures) | `evidence-checks.txt`, `hash-scope.json` |
| `.tmp/rf1/mutants.py` | 8/8 killed by the intended failure, one node/process per mutant, source origin asserted from each copy | `mutant-run.txt`, `mutants.json`, `M*.txt` |
| `-m ruff check src tests scripts` | Clean | `ruff.txt` |
| `-m ruff format --check src tests scripts` | 383 files already formatted | `format.txt` |
| `-m flake8 src tests` | Clean | `flake8.txt` |
| `-m mypy` | Success: no issues in 154 source files (CI scope) | `mypy.txt` |
| `git diff --check`; rule byte equality assertion | Clean; AGENTS.md = CLAUDE.md | self-review record |

All listed logs live under `.tmp/rf1/reports/`. Counts above are invocation results and must not be summed as independent coverage. The worktree-root launcher test's original failure is preserved, not relabeled as a pass. The equivalent canonical-context call proves the unchanged test function with the authorized environment. The two skips are Linux procfs and absent ignored historical diagnostic runs; neither covers changed deadline accounting. Mypy used the pinned canonical environment, with no installation.

The launcher adapter loaded the unchanged test module using `runpy.run_path`, after adding this worktree and its `tests/unit` to `sys.path`; asserted candidate `image_correction` origin; and invoked the original function with `(Path('D:/Project_github/Enhance_Diffusion_model_pipeline'), Path.cwd()/'.tmp/rf1/launcher-check')`. The child executes only `os,time` and has bytecode disabled; it does not import an alternate application implementation or write to the canonical checkout.

Evidence checker command equivalents:

```powershell
& $python scripts/verify_evidence_bindings.py --project-root D:\Project_github\Enhance_Diffusion_model_pipeline configs/dev.yaml
```

The audit called that script's real `main` through `runpy.run_path`. Composition used the real `scripts/check_evidence_composition.py` `main` with the same arguments, replacing only `require_checkout_source` with an assertion that `image_correction.__file__` is under this worktree's `src`. This is the required split of candidate code and read-only main storage: the unmodified CLI guard otherwise incorrectly demands that candidate source live under the evidence-storage root. No validator, hash calculation, profile, report, artifact or policy check was replaced. Digest verification is expected to pass because the reports were never edited; implementation staleness belongs to composition. All four listeners and four routes fail exactly as predicted below. FLUX/Qwen HTTP failures are masked by earlier stale dependencies in composition, but their own closures independently include changed files.

### Targeted mutant list

Copied trees contained only `src`, not models, secrets, dependencies or immutable evidence. Each subprocess sets `PYTHONPATH=<copy>/src` and passes `-o pythonpath=<copy>/src`. A test-only `rf1_origin` plugin asserts both package and scheduler origins below that copy and prints `COPY_ORIGIN_OK`. The runner requires exit 1, one failed test and the named intended failure; collection/import/setup errors do not qualify as kills.

| ID | Exact changed expression / defect reintroduced | Focused node | Result |
|---|---|---|---|
| M1 | Caller-first `self._rejected += 1` becomes `+= 0` | `test_concurrency.py::test_deadline_accounting_is_once_for_every_observer[caller]` | Killed: rejected must equal 1 |
| M2 | Insert `future.cancel()` before the timeout path's `with self._condition` | same caller node | Killed: test-only cancellation-lock assertion |
| M3 | Expiry `if request.future.set_running_or_notify_cancel():` becomes `if True:` | `test_concurrency.py::test_deadline_accounting_is_once_for_every_observer[cancel_window]` | Killed: captured InvalidStateError violates single deadline outcome |
| M4 | Timeout `if pending.expired_before_execution:` becomes `if False:` | `test_concurrency.py::test_deadline_accounting_is_once_for_every_observer[worker]` | Killed: work_continues must be False |
| M5 | SDXL `scheduler.rejected == 1` becomes `== 0` | `test_editor_concurrency_smoke.py::test_service_gate_accepts_both_deadline_observers[caller]` | Killed: deterministic report refused |
| M6 | FLUX HTTP `failed_check=QualificationCheck(failed[0])` becomes `QualificationCheck.EXECUTION` | `test_flux2_private_http.py::test_injected_http_runner_failure_reaps_child_without_live_report[rejected]` | Killed: failed_check must name rejected |
| M7 | Qwen service `(QualificationCheck.REJECTED, scheduler.rejected == 0)` becomes `(QualificationCheck.REJECTED, True)` | `test_qwen21_qualification.py::test_base_service_and_route_binding_contract[1]` | Killed: missing required refusal |
| M8 | Served `failed_check=QualificationCheck(strict[0])` becomes `QualificationCheck.EXECUTION` | `test_images_edit_qualification.py::test_served_final_predicate_is_recorded[rejected]` | Killed: failed_check must name rejected |

For each row, the complete command is `$python -m pytest <worktree>/tests/unit/<focused-node> -o pythonpath=<worktree>/.tmp/rf1/mutants/<ID_name>/src -p rf1_origin -p no:cacheprovider --no-cov -q --basetemp=<worktree>/.tmp/rf1/mutants/<ID_name>/basetemp`, with that copy also in PYTHONPATH. Exact expanded command arrays and names are retained in `mutants.json`.

### Configuration audit

There is no changed operational setting; all profiles and validated configuration sources are untouched. Every new/changed retained runtime literal or behavior is classified below. Model family/variant/task/format, provider, endpoints, paths, devices/topology, dtype, RAM/VRAM, workers/queues/batches, inference geometry/quality/seed, retry/deadline/cache/output and residency settings are unaffected. Example/profile is N/A for protocol/internal-state constants, not an omitted operational override.

| Value or behavior | Configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Every first pre-execution expiry increments rejected by `1` | None; scheduler counter invariant | First cancel only; lock; pending-expiry marker | All existing profiles unchanged | Four observer tests; M1-M4; existing overflow test | safety-bound |
| `expired_before_execution=False`, then `True` at queue expiry | None; private request state | Set under condition; checked before timeout cancellation | N/A | Worker/sibling expiry; caller release once; running timeouts never rejected | safety-bound |
| SDXL report/predicate counter `1`, legacy `0` refused | None; `SdxlServiceConcurrencyReport.scheduler_rejected` | `Literal[1]` and real snapshot predicate | Existing SDXL profile's timeout unchanged | Both fake gate orderings; schema legacy refusal; M5 | protocol-bound |
| Successful-only FLUX/Qwen/HTTP/served counter `0` retained | None; report exercise contract | Final real snapshot checks / existing schemas | Existing profiles unchanged | Fake positive and injected rejected=1 runner cases; M7 | protocol-bound |
| Existing exercise cardinalities `4/3/2/1` retained in named checks | None; fixed evidence case shape | Typed reports and final predicates | Existing profiles unchanged | Full focused harness files; all SDXL final-predicate cases | protocol-bound |
| Healthy/cleanup/closed/nonresident/worker-zero predicates retained | Existing validated lifecycle settings unchanged | Final state must prove cleanup | Existing profiles unchanged | Eleven SDXL / six served final-predicate cases; editor-service tests | safety-bound |
| Error literal `qualification check failed` and field `failed_check` | None; failure-record wire labels | Fixed enum serialization only | N/A | Individual predicate tests, redaction test, M6/M8 | protocol-bound |
| Deadline fixture divisors `/ 4000`, minimum `0.001` unchanged | Existing `batch_window_milliseconds`; no change | Harness-derived short deadline | Existing dev profile unchanged | Fake deadline outcome and injected real scheduler clocks | test-only |
| New test values, five-second event guards, fake times/counters/images, import/lock seams | None; tracked tests only | Bounded events and exact origin/lock assertions | N/A | Focused regressions and mutants | test-only |
| Failure enum `execution` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `report_validation` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `teardown` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `healthy` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `cleanup_verified` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `service_closed` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `model_resident` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `resource_returned` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `admitted` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `completed` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `rejected` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `max_active_batches` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `max_batch_size` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `worker_count` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `active_batches` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `queue_depth` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `service_info_shape` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `batch_count` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `batch_requests` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |
| Failure enum `batch_admission` | None; `QualificationCheck` | Trusted enum value; foreign values fall back to execution | N/A | `test_failure_check_codes_accept_only_the_protocol_enum`; runner predicate tests where exercised | protocol-bound |

No unclassified changed literal, ignored setting, new material default, platform value or required operational override remains. No defect-class literal is retained. Existing failure-schema versions stay unchanged; enum fields are additive redacted diagnostics, not capability evidence.

### Hash-scope impact table

Derived from actual `*_IMPLEMENTATION_FILES` constants, served evidence kind selected by concurrency mode, and the two base hash functions. `hash-scope.json` retains every profile/binding trail, including YAML alias occurrences. Here duplicates are grouped by exact report path. All paths below are resolved read-only against the main checkout.

Closure legend: SDXL base = `editor_smoke._implementation_sha256` (`editor_smoke.py`, `local_editor.py`); FLUX base = `flux2_smoke._implementation_sha256` (`flux2_smoke.py`, `flux2_editor.py`, `editor_safetensors.py`, `editor_package_identity.py`). Other closure names are the actual module constants, shown in each row. Direct closure intersections, rather than assumed transitive invalidation, determine the verdict.

The 13 unique dev reports contain 11 stale and 2 unchanged identities (15 YAML occurrences because SDXL aliases repeat). Across dev and every `*.example.yaml` profile there are 22 stale report identities, 6 unaffected base identities, 6 intentionally unqualified placeholder paths, and one external embedding contract-example path with no implementation closure (35 unique paths / 56 occurrences). This inventory includes standalone service examples. Linux-H200 is not an example profile and is outside this requested inventory.

| Exact bound report / path | Profiles | Implementation closure and changed-file intersection | Result |
|---|---|---|---|
| `./runs/r2-p4b/20261002-075438/sdxl-images-edit/images-edit-capability.json` | dev.yaml | `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, images_edit_qualification.py, qwen21_qualification.py | STALE |
| `./runs/r2-p4b/20261002-075438/flux-images-edit/images-edit-capability.json` | dev.yaml | `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, images_edit_qualification.py, qwen21_qualification.py | STALE |
| `./runs/r2-p4b/20261002-075438/qwen-images-edit/images-edit-capability.json` | dev.yaml | `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, images_edit_qualification.py, qwen21_qualification.py | STALE |
| `./runs/r2-p4b/20261002-075438/qwen-2048-images-edit/images-edit-capability.json` | dev.yaml | `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, images_edit_qualification.py, qwen21_qualification.py | STALE |
| `./runs/r2-p4b/20261002-075438/sdxl-base/sdxl-editor-qualification.json` | dev.yaml | `editor_smoke._implementation_sha256`; none | unchanged |
| `./runs/r2-p4b/20261002-075438/sdxl-service-diag/sdxl-editor-service-concurrency.json` | dev.yaml | `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py | STALE |
| `./runs/r2-p4b/20261002-075438/flux-base/flux2-qualification.json` | dev.yaml | `flux2_smoke._implementation_sha256`; none | unchanged |
| `./runs/r2-p4b/20261002-075438/flux-service/flux2-service-concurrency.json` | dev.yaml | `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`; concurrency.py, flux2_service_concurrency_smoke.py | STALE |
| `./runs/r2-p4b/20261002-075438/qwen-base-1536x1024/qwen21-qualification.json` | dev.yaml | `qwen21_qualification.BASE_IMPLEMENTATION_FILES`; qwen21_qualification.py | STALE |
| `./runs/r2-p4b/20261002-075438/qwen-service-1536x1024/qwen21-service-concurrency.json` | dev.yaml | `qwen21_qualification.SERVICE_IMPLEMENTATION_FILES`; concurrency.py, qwen21_qualification.py | STALE |
| `./runs/r2-p4b/20261002-075438/qwen-base-2048/qwen21-qualification.json` | dev.yaml | `qwen21_qualification.BASE_IMPLEMENTATION_FILES`; qwen21_qualification.py | STALE |
| `./runs/r2-p4b/20261002-075438/flux-http/flux2-http-qualification.json` | dev.yaml | `flux2_private_http.IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, qwen21_qualification.py | STALE |
| `./runs/r2-p4b/20261002-075438/qwen-http/qwen21-http-qualification.json` | dev.yaml | `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, qwen21_qualification.py | STALE |
| `./runs/external-editor-qualification/project-editor-capability.json` | external-editor.example.yaml | `No qualified implementation closure`; none | placeholder; not qualified |
| `./configs/evidence/external-knowledge-embedding.example.json` | external-knowledge.example.yaml, services/knowledge.example.yaml | `No qualified implementation closure`; none | external contract example; no implementation closure |
| `./runs/capability-evidence/openai-images.json` | external-openai-images.example.yaml | `No qualified implementation closure`; none | placeholder; not qualified |
| `./runs/capability-evidence/sglang-qwen-image-2-1.json` | external-sglang-qwen-image-2-1.example.yaml | `No qualified implementation closure`; none | placeholder; not qualified |
| `./runs/capability-evidence/vllm-omni-flux2-klein-9b.json` | external-vllm-omni-flux2-klein-9b.example.yaml | `No qualified implementation closure`; none | placeholder; not qualified |
| `./runs/capability-evidence/vllm-omni-flux2-klein.json` | external-vllm-omni-flux2-klein.example.yaml | `No qualified implementation closure`; none | placeholder; not qualified |
| `./runs/r2-wp12b2/flux-base-dev/flux2-qualification.json` | flux2-klein-native-mask.example.yaml, r1-c06-three-route-evaluation.example.yaml | `flux2_smoke._implementation_sha256`; none | unchanged |
| `./runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json` | flux2-klein-native-mask.example.yaml, r1-c06-three-route-evaluation.example.yaml | `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`; concurrency.py, flux2_service_concurrency_smoke.py | STALE |
| `./runs/r2-d76-g1/20260928-093818/flux-http-native-mask/flux2-http-qualification.json` | flux2-klein-native-mask.example.yaml | `flux2_private_http.IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, qwen21_qualification.py | STALE |
| `./runs/r2-wp4-qwen-base-reference-v2/qwen21-qualification.json` | qwen-image-2-1.example.yaml | `qwen21_qualification.BASE_IMPLEMENTATION_FILES`; qwen21_qualification.py | STALE |
| `./runs/r2-wp4-qwen-service-reference-v2/qwen21-service-concurrency.json` | qwen-image-2-1.example.yaml | `qwen21_qualification.SERVICE_IMPLEMENTATION_FILES`; concurrency.py, qwen21_qualification.py | STALE |
| `./runs/r2-wp4-qwen-http-reference-v3/qwen21-http-qualification.json` | qwen-image-2-1.example.yaml | `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, qwen21_qualification.py | STALE |
| `./runs/r2-wp12b1/sdxl-base/sdxl-editor-qualification.json` | r1-c06-three-route-evaluation.example.yaml, r1-gemini-planner-e2e.example.yaml, r1-private-flux-evaluation.example.yaml, r1-white-mug-e2e.example.yaml | `editor_smoke._implementation_sha256`; none | unchanged |
| `./runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json` | r1-c06-three-route-evaluation.example.yaml, r1-gemini-planner-e2e.example.yaml, r1-private-flux-evaluation.example.yaml, r1-white-mug-e2e.example.yaml | `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py | STALE |
| `./runs/r2-d76-g1/20260928-093818/flux-http-c06/flux2-http-qualification.json` | r1-c06-three-route-evaluation.example.yaml | `flux2_private_http.IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, qwen21_qualification.py | STALE |
| `./runs/r2-d76-g1/20260928-093818/flux-images-edit-reference/images-edit-capability.json` | r1-private-flux-evaluation.example.yaml | `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, images_edit_qualification.py, qwen21_qualification.py | STALE |
| `./runs/r2-wp12b2/flux-base-reference/flux2-qualification.json` | r1-private-flux-evaluation.example.yaml | `flux2_smoke._implementation_sha256`; none | unchanged |
| `./runs/r2-wp12b2b/flux-service-reference/flux2-service-concurrency.json` | r1-private-flux-evaluation.example.yaml | `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`; concurrency.py, flux2_service_concurrency_smoke.py | STALE |
| `./runs/r2-d76-g1/20260928-093818/flux-http-reference/flux2-http-qualification.json` | r1-private-flux-evaluation.example.yaml | `flux2_private_http.IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py, flux2_private_http.py, flux2_service_concurrency_smoke.py, qwen21_qualification.py | STALE |
| `./runs/capability-evidence/editor-images-edit.json` | services/correction.example.yaml | `No qualified implementation closure`; none | placeholder; not qualified |
| `./runs/r2-wp5-sdxl-requal/qualification/sdxl-editor-qualification.json` | services/editor-sdxl.example.yaml | `editor_smoke._implementation_sha256`; none | unchanged |
| `./runs/r2-wp4-sdxl-service/sdxl-editor-service-concurrency.json` | services/editor-sdxl.example.yaml | `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`; concurrency.py, editor_concurrency_smoke.py | STALE |

The dev staleness set is exactly: SDXL service; FLUX service and HTTP; Qwen 1536x1024 base, service and HTTP; Qwen 2048 base; all four served Images Edit reports/capabilities. SDXL base and FLUX base remain current. No report was rewritten/rehashed/rebound. Example reports that were already old are still marked by their direct changed-file closure; this is not a claim that all were current before this attempt.

### Lean delivery single-pass self-review

| Dimension / acceptance criterion | Check and conclusion |
|---|---|
| Correctness and shared consumers | Read scheduler state transitions and editor admission finally/deferred-callback ownership; grep src for rejected; snapshot fields unchanged. Separate overflow/expiry/running/close semantics documented in scheduler docstring. Other rejection counters belong to separate schedulers and are unaffected. |
| Four deterministic real-scheduler cases | Caller-first, real-worker-first, unrelated submit-first and check/cancel/set_exception injection each assert rejected=1, queue empty, one deadline outcome, no escaping worker/caller exception, done callback once and caller admission release once. Future and clock seams are test-only. |
| Execution/lifecycle races | Running timeout before and after completion gives zero rejections and one late release. Existing editor-service admission tests pass. All event waits and joins have finite guards; frozen-clock worker completion uses a real Event rather than a logical-clock idle loop. |
| Harness report and failure acceptance | Both deadline observers tested for SDXL; all eleven final guards name a code; old counter zero refused. Successful-only other harnesses retain zero, with fake-service positive and rejected failure coverage; served final predicates checked individually. |
| API / platform contracts | Python 3.12.10 Future state API inspected/used; no new external library, backend, OS-specific runtime path, topology, dtype or inference parameter. Windows child ownership check passed using canonical environment; Linux remains separately not_run. |
| Configuration | Template impact completed before runtime edits; every retained changed literal/invariant appears above; no configs or operational choices changed. |
| Security / credentials | No real secret file was opened, enumerated, searched, copied, hashed or exposed; no model/dependency install or provider call. Only fixed enum codes enter the new field; arbitrary exception detail cannot enter it. New test fixtures are explicitly synthetic. |
| Evidence binding | Exact closure inventory with aliases and examples; old reports retained; content hashes still match; composed capabilities fail closed at the eight expected endpoints. Neither HTTP 200 nor CPU doubles are live qualification. |
| Tests / defect detection | Focused serial files only; failures corrected/revalidated without broad replay; 8 targeted source mutants killed at intended failures with copied origins asserted. CI-scoped lint/format/flake8/mypy pass. |
| Documentation / delivery | Only task record updated for this attempt under Lean delivery. Source docstrings/comments describe the new contract. Public docs and project status/snapshot changes are PM acceptance work; no README/counter document was found asserting the obsolete mandatory count. No commit/push. |
| Cleanup | All commands and mutant subprocesses exited; tests own/reap their CPU children and localhost servers. Cleanup report below removes owned scratch only, retains cited reports/manifest and leaves main evidence, models, environment, real credentials and ledgers untouched. |

### not_run

- Full suite, Linux tests, remote/hosted CI and Windows+Ubuntu dispatch: not_run by scope and current PM policy.
- GPU/live/editor/provider/Gemini runs, visual/semantic acceptance, physical multi-GPU and performance qualification: not_run; explicitly forbidden or outside this accounting task.
- Config rebinding, report rewriting, dependency installation, commit and push: not_run; forbidden. Branch remains `rf1-20261002`, HEAD `84bd13d7a99cc4afa60178821ca7a61268f6e77c`.
- Historical probabilistic F1 probe and older author/reviewer mutant runners: not_run; replaced by tracked deterministic cases, and their unaffected targets do not justify replay.
- Broad successful-harness replay after the six assertion fixes: not_run; only changed served assertions/interleaving and new enum/late-release tests were rerun. Existing passing results and source hashes are reused.
- Acceptance documentation (`README`, docs/research index, implementation-notes, LESSONS, STATUS/PROJECT_CONTEXT): deferred to PM after independent review, per section 13. The implementation plan and attempt state are recorded here; no intermediate global-document churn.

### Handoff

- **Current status:** REVIEWING; implementer result READY for scoped CPU/source review. Release/integration qualification is NOT READY while the 11 dev bindings are stale.
- **What was already done:** Runtime fixes, named harness diagnostics, deterministic tracked regressions, focused serial checks, eight killed mutants, CI-scope static checks, exact evidence inventory and Lean delivery self-review. Full commands/results and limitations are preserved above and in the cited logs.
- **What the next agent must do:** PM freezes/verifies the candidate manifest, obtains the required fresh high-risk reviews, resolves proven findings in one pass, updates acceptance documentation once, and schedules the exact stale evidence requalification after the final hash-scope freeze. Rebind only newly qualified reports. Integrate under decisions 120/124; do not spend a new live run on unfrozen source.
- **What must not be repeated:** No full worktree suite, same-byte author lint/mypy replay by reviewers, historical race probe, whole mutation runner, retry-until-pass GPU qualification, N=3 attempt, failure-report rebinding, secret inspection, or unrelated scratch deletion. Reviewer samples and PM integration checks follow the Lean delivery policy.

### Final self-review delta

Self-review strengthened the SDXL fake service so its deadline `edit` invokes the controlled real-scheduler observer **inside the harness caller**, and consumes that scheduler's actual rejection count. This makes both report and failure-record tests exercise each ordering through the runner, rather than juxtaposing a scheduler probe with a fixed fake outcome. Only tests changed; runtime bytes, hash-scope intersections and all eight mutation targets stayed unchanged.

- `$python -m pytest tests/unit/test_editor_concurrency_smoke.py -k 'both_deadline_observers or rejected_predicate' -p no:cacheprovider --basetemp=.tmp/rf1/pytest-sdxl-final --no-cov -q`: **4 passed, 17 deselected**, `sdxl-final.txt`.
- `$python -m ruff check tests/unit/test_editor_concurrency_smoke.py`: clean, `ruff-delta.txt`.
- `$python -m ruff format --check tests/unit/test_editor_concurrency_smoke.py`: clean, `format-delta.txt`.
- `$python -m flake8 tests/unit/test_editor_concurrency_smoke.py`: clean, `flake8-delta.txt`.
- Full lint/format/flake8/mypy and M1-M8 replay: `not_run` for this test-only delta; source targets did not change, and the affected test file's static and baseline checks above cover its new bytes. No broader successful test replay was needed.

### Cleanup and frozen candidate

Removed 106 owned scratch entries, including copied mutants, pytest basetemps, tool caches, redirected temp and attributable fixture trees. Reclaimed at least **219,053,995 bytes (208.91 MiB)**; opaque dummy-credential contents were not enumerated or sized. Failed removals: **0**. Only `.tmp/rf1/reports/` is retained and cited. Main evidence, configurations, canonical environment, models, real credentials and ledgers were untouched. See `cleanup.json`.

Candidate source/test/task hashes are frozen in `.tmp/rf1/reports/candidate-manifest.json`; this includes the final task record. No independent reviewer has reviewed this candidate yet. Branch is `rf1-20261002`; HEAD remains `84bd13d7a99cc4afa60178821ca7a61268f6e77c`. Commit/push: not_run by instruction.

## PM acceptance (2026-10-02)

- **Reviews:** a fresh Sol 6.1 found READY with no finding. A fresh Opus 5.5 found READY with one P3 (F1: the `already_cancelled` branch, reached when `close()` cancels a timed-out queued call, had no test, and the mutant `if True:` survived) and nine notes.
- **PM fix:** the PM added `test_close_cancelling_a_timed_out_queued_call_is_not_a_deadline_rejection`. That test kills the surviving mutant. A fresh Sol 6.1 delta review passed it, with one timing P3, which the PM fixed by freezing the scheduler clock. Result: `test_concurrency.py` 23 passed; ruff and flake8 clean.
- **Accepted.** The docs were updated once: `docs/gpu-execution.md` and `implementation-notes.md`.
- **Queued residuals, for the P3 bundle:**
  - Opus N2: a processor `TimeoutError` subclass, including `WorkerStartupTimeoutError`, reaches the caller as a generic deadline with `work_continues=True`, which loses `startup_timed_out`. This behavior is unchanged from main.
  - Opus N5: the served-route `failed_check` tests are Windows-only.
  - Opus N6: one test module imports a helper from another test module.
- **Stale evidence:** 11 of 13 dev reports, as in the table above. The final GPU batch (decisions 121 and 122) requalifies the SDXL service, SDXL served, FLUX service, FLUX HTTP and FLUX served reports; the six Qwen reports stay stale until a later batch.
- **The worktree's `test_windows_venv_launcher_and_real_child_share_the_owned_job` failure is environmental:** the worktree has no `.venv`.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini Ledger Linux Cold-Start CI Repair

## Task brief

- **Task name:** Gemini ledger concurrent cold-start repair.
- **Responsible role:** Developer and focused QA.
- **Task difficulty and assigned model:** Hard, GPT-6 Sol.
- **Reasoning effort and reason:** High, because the failure involves cross-process SQLite initialization and the paid-call hard ceiling.
- **Objective:** Make simultaneous fresh ledger construction and reservation reliable on Windows and Linux without allowing more than the configured hard ceiling.
- **Current status:** Inconclusive after diagnostic CI. Ubuntu Actions run 35831053681 had five reservations and two opaque worker errors, while diagnostic run 35832024076 passed the ledger test. Runtime repair is deferred until the error can be identified.
- **What was already done:** Read project rules, entrypoint documentation, task template, ledger code, configuration and focused tests. Confirmed the worker currently discards exception details.
- **Scope and affected files:** `src/image_correction/gemini_call_ledger.py`, `tests/unit/test_gemini_call_ledger.py`, this brief and a scoped research note if needed. The PM owns shared plan/status files.
- **Expected output:** Evidence-backed root cause, a bounded initialization fix, diagnostic cross-process tests, focused local checks and a row-by-row configuration audit.
- **Acceptance criteria:** Seven cold-start spawned callers yield five reservations and two budget-exhausted outcomes, zero other errors; a restart observes exactly five durable reservations; explicit lock-failure and non-default timeout paths remain fail-closed; no cloud call, secret or GPU use. These remain prospective repair criteria, not claims that a runtime defect has been fixed.
- **Constraints and security cautions:** Keep database and test artifacts below project storage. Do not expose logical call IDs or request payloads in diagnostics. Do not raise the five-call ceiling, silently retry an ambiguous outbound transport, or weaken file identity checks.
- **What must not be repeated:** The PM handles the separate FLUX Linux runner fixture failures. No changes to FLUX files, shared profile files or cloud qualification.

### Configuration impact

- `RequirementPlannerSettings.gemini_ledger_busy_timeout_ms` in `src/image_correction/config.py` is the validated source of truth (`1..60000` ms); `GeminiCallLedger.busy_timeout_ms` consumes it. The relevant dev, Linux H200 and R1 evaluation profiles explicitly set `5000` ms. The fix must respect this configured lock-wait deadline without adding an embedded deployment timeout or retry count. A non-default `321` ms setting is already tested; add a failure or contention test for the changed path.
- Ledger path remains `RequirementPlannerSettings.gemini_call_ledger_path`, validated below the project root and profiled under `.tmp/`; the fix must not change path semantics.
- Image-edit and planner ceilings remain immutable project safety limits of five and three, respectively, with validated downward overrides for test or deployment restriction. Do not change them.
- No model/provider/device/inference-quality/cache/lifecycle settings change; this is durable local accounting before provider dispatch.

## Detailed implementation plan

1. Preserve the worker's exception class and bounded message in test outcomes and rerun the seven-process cold-start test. Inspect the exception before selecting the repair. **Done:** the diagnostic worker reports `error:<exception class>:<bounded message>`; the next Ubuntu run did not reproduce the error.
2. If the fault recurs, constrain any startup contention handling to the configured SQLite busy timeout and make database initialization atomic across processes. Keep identity, generation and hard-ceiling checks intact. **Pending actual error evidence.**
3. Add a deterministic regression for the observed startup fault and a configured short-timeout failure path. Keep synthetic tests CPU-only and project-local. **Pending actual error evidence.**
4. Run focused ledger tests repeatedly on Windows, then Ruff/format, Flake8 and mypy. The PM validates Ubuntu CI separately. **Windows cold-start test passed 50/50 repetitions; no runtime or configuration code changed, so static checks are delegated to the PM's aggregate gate.**
5. Review runtime literals and deliver the Configuration audit, exact test results, and remaining Linux evidence limit to the PM. **Done for the test-only diagnostic.**

## Diagnostic evidence

- Actions run [35831053681](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35831053681) on Ubuntu Python 3.12 reported five `reserved` and two opaque `error` worker outcomes, with no exception class or cause. This established that the test was unreliable in that run, not why.
- The test worker caught `BaseException` and collapsed every exception into `error`. The diagnostic commit `acb662f` retains a bounded exception class/message in the synthetic worker result and prints all outcomes upon an assertion failure. It does not alter production accounting.
- Actions run [35832024076](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35832024076) on Ubuntu Python 3.12 passed the ledger cold-start test. The overall Ubuntu job failed its 85% coverage gate after unrelated platform-specific FLUX test skips; the PM owns that coverage issue. Windows local focused cold-start test passed 50 consecutive fresh runs with `.venv/Scripts/python.exe` and repository-local `TEMP`/`TMP`.
- SQLite's [WAL documentation](https://www.sqlite.org/wal.html) says a query can return `SQLITE_BUSY` during WAL cleanup or recovery, and its [busy-timeout reference](https://sqlite.org/c3ref/busy_timeout.html) defines bounded lock waiting. A WAL transition race is a plausible hypothesis here, **not** an observed exception or confirmed root cause. The project already validates and profiles `gemini_ledger_busy_timeout_ms`; increasing the timeout or adding blind retries would be speculative.

## Completion report

- **Work completed:** Added bounded exception diagnostics to the spawned test worker and assertions. No ledger runtime code was changed.
- **Result and evidence:** Diagnostic Ubuntu run 35832024076 passed this test; 50 local Windows repetitions passed. These results do not explain the original two errors or prove that the race is gone.
- **Important changes and reasons:** The worker no longer discards the exception information needed to choose a safe, scoped repair.
- **Problems, risks and remaining work:** The original Ubuntu exception remains unknown. Reproduce under diagnostic instrumentation, inspect the class/cause, add a deterministic failure regression, then implement only a proven bounded fix. The PM owns the unrelated Linux coverage gate.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No changed runtime operational value; diagnostic worker outcome only | Not applicable; runtime configuration untouched | Existing `RequirementPlannerSettings.gemini_ledger_busy_timeout_ms` remains `1..60000` ms and is forwarded to the ledger | Existing dev, Linux H200 and R1 profiles use `5000` ms | Existing `test_ledger_consumes_nondefault_busy_timeout` covers `321` ms and invalid `0`; no new startup behavior exists to override-test yet | Test-only string formatting and 200-character diagnostic bound |

## Handoff

- **Current status:** Diagnostic test delivered; runtime issue remains unconfirmed and unfixed.
- **What was already done:** Read project and target files, inspected both CI runs, added diagnostic worker output, and passed 50 local Windows cold-start repetitions. The PM pushed diagnostic commit `acb662f`; Ubuntu diagnostic CI passed this test.
- **What the next agent must do:** Capture a recurrence with the diagnostic exception, identify the failing operation, then add a deterministic regression and bounded repair. Keep the hard ceiling and project-local storage. PM integrates plan/status and fixes unrelated Linux coverage.
- **What must not be repeated:** Do not infer that `SQLITE_BUSY` occurred, raise the paid-call ceiling, spend a Gemini call, use GPU, or edit the FLUX fixture from this task.

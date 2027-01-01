> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Editor CPU Child CI Deadline Fixture Repair

## Task brief

- **Task name:** R1-EDITOR-CI-DEADLINE-FIX.
- **Responsible role:** PM / QA.
- **Objective:** Keep the real CPU subprocess lifecycle test deterministic under loaded Windows CI without relaxing production editor deadlines.
- **Current status:** Commit `774765f` Actions run `35832747831` passed Ubuntu Python and both frontend jobs, but Windows Python failed one `test_transient_process_reaps_each_generation_and_recovers` when its test-owned child exceeded the five-second fixture deadline; 2,285 other tests passed and coverage was 85.07%.
- **What was already done:** Inspected the test and `EditorProcessAdapter` failure trace. The case launches a fresh Python child twice to assert generation turnover and reaping; it is not a deadline-policy test. Other short-deadline/hung-child tests remain separate.
- **Scope and affected files:** Only `tests/unit/test_editor_process.py`, this task brief and the test report. No runtime editor code, model or configuration changes.
- **Expected output:** Give the normal two-generation real-child fixture a bounded CI test-only deadline while keeping exact result, generation and process-reaping assertions. Run the process test file and focused repeats, then a fresh Windows/Ubuntu CI matrix.
- **Acceptance criteria:** No changed production timeout, worker or lifecycle setting; both generations still complete and reap; explicit deadline/hang tests remain short; full CI reaches unchanged 85% branch coverage.
- **Constraints and security cautions:** Project-local `.venv`/cache/temp only; no model, GPU, secret or paid cloud.
- **What must not be repeated:** Do not interpret a fixture startup delay as model inference failure or increase application budgets.

### Configuration impact

None: only a test-owned fixture timeout changes; no runtime schema, profile, default or user-controlled value. The literal is test-bound.

## Completion report

- **Work completed:** Only the normal two-generation test overrides its test-owned process deadline to 12 seconds; short timeout/hang tests and production editor configuration remain unchanged.
- **Result and evidence:** Full `tests/unit/test_editor_process.py` passed 12/12 locally. The affected case passed ten additional isolated repetitions (10/10). Ruff check/format and Flake8 passed on the touched test file. Fresh CI pending.
- **Important changes and reasons:** Windows Actions `35832747831` timed out one ordinary test-owned fresh Python child at five seconds, while 2,285 other tests and 85.07% coverage passed. A dedicated CI fixture deadline keeps its intended result/generation/reaping assertions while leaving deadline-policy tests separate.
- **Problems, risks and remaining work:** Only a fresh Windows/Ubuntu CI matrix can prove the loaded-runner timing issue is resolved; no hardware/model evidence is implied.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime operational value changed | Not applicable; test-owned deadline only | Runtime code/config untouched | Not applicable | Process module 12/12; affected case ten additional repeats; CI pending | Test-only |

## Handoff

- **Current status:** Scoped local fixture repair verified; CI pending.
- **What was already done:** Exact CI failure localized to normal two-generation child test; module and ten repeats pass.
- **What the next agent must do:** Verify focused result and cross-platform CI before accepting.
- **What must not be repeated:** No heavy model/GPU/cloud or blanket runtime timeout increase.

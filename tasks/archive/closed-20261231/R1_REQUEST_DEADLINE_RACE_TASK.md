> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Request Deadline Admission Race

## Task brief

- **Task name:** R1-Deadline-Race fail closed before scheduling expired request operations.
- **Responsible role:** PM / Developer direct bounded fix.
- **Task difficulty and assigned model:** Medium bounded; PM direct, no delegated model.
- **Reasoning effort and reason:** High for the causal check because a timed-out review import can mutate durable authorization state; implementation is small once event order is established.
- **Objective:** Make an already-expired request operation impossible to schedule, while retaining physical ownership/drain of work that started before the deadline. Stabilize the CI test to distinguish those two valid outcomes.
- **Current status:** Commit `f5082d3` is pushed. Actions run `35807603069` passed Ubuntu Python and both frontend jobs but failed Windows Python only at `test_api_request_deadline_wraps_the_complete_endpoint`: response was the expected HTTP 408, but the test's unconditional `finished.is_set()` was false. Coverage still reached 85.07%. The current `operations.run` creates the task before checking `remaining <= 0`, leaving a late-start side-effect window.
- **What was already done:** `_OwnedRequestOperations` owns a bounded task set and drains it during app shutdown. Existing test uses a 100 ms endpoint deadline and a 300 ms slow importer. Under CI load, earlier endpoint work may exhaust the deadline before importer admission.
- **Scope and affected files:** `src/image_correction/correction_jobs_api.py`, `tests/unit/test_correction_jobs_api.py`, this brief, PM status/test report/implementation notes. Do not alter provider/model or candidate routing.
- **Expected output:** Check deadline and close the unstarted coroutine before `asyncio.create_task`; an operation admitted before deadline remains owned until physical completion or shutdown drain. The endpoint test accepts no-start + no-side-effect, or started + drained, without weakening HTTP 408/latency assertions. Add a direct expired-deadline no-start regression.
- **Acceptance criteria:** Focused test repeated on Windows, full Python/coverage gate and static checks pass; observe fresh Windows/Ubuntu Actions. No orphan coroutine warning, background mutation after no-start, leaked task or increase in configured request capacity.
- **Constraints and security cautions:** No `.secrets`, model/GPU/cloud/private image or global artifacts. Use project `.venv` and project-local temp. Do not change the request deadline value merely to make CI pass.
- **What must not be repeated:** C06 paid calls, embedding v9, unrelated editor refactors and frontend browser suite.

### Configuration impact

The existing `correction.service.request_timeout_seconds`/`shutdown_timeout_seconds` remain source-of-truth settings in `src/image_correction/config.py` and dev/Linux profiles; this fix changes admission ordering but introduces no new operational value or hidden default. Tests already override request deadline to 0.1 seconds; add an expired-deadline failure test and preserve the 0.3-second test-owned importer delay as test-only. No schema/profile edit is needed. The task handoff must audit both values/behaviors.

## Completion report

- **Work completed:** `_OwnedRequestOperations.run` now checks the existing deadline before creating an owned task and closes the unstarted coroutine on expiry. The direct expired-deadline test now requires no side effect; the HTTP test tracks whether the importer actually started and requires physical completion only in that case.
- **Result and evidence:** The correction-jobs API suite passed 39 tests; the two deadline regressions passed ten sequential repetitions (20 test passes). The final Windows full suite passed 2,210 tests/13 expected skips/85.07% branch coverage, with separate threshold exit zero. Full Ruff/format, Flake8, strict mypy, compileall, pip check and `git diff --check` passed. Fresh Windows/Ubuntu CI remains.
- **Important changes and reasons:** The prior code created a task before checking `remaining <= 0`, making an expired request capable of late side effects. The old HTTP test conflated no-start with abandoned work, which is why Windows CI could fail despite the correct 408 response. The new assertions distinguish the two semantics without increasing the deadline.
- **Problems, risks and remaining work:** A started non-abandonable thread still finishes after the HTTP 408 and is owned until app shutdown; this is intentional and must remain bounded by existing shutdown policy. Fresh cross-platform CI is required to confirm the race is closed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Request-operation admission deadline | `correction.service.request_timeout_seconds` | Existing positive finite config; runtime computes monotonic deadline and checks before task creation | `configs/dev.yaml`, `configs/linux-h200.yaml` | `test_owned_request_expired_deadline_does_not_start_operation` uses a past deadline; `test_api_request_deadline_wraps_the_complete_endpoint` overrides to 0.1 seconds and verifies 408/no-start or started-and-drained | Configurable deadline; no-start-before-expiry safety-bound |
| Owned task drain/shutdown | `correction.service.shutdown_timeout_seconds`, existing operation capacity | Existing positive config and `_OwnedRequestOperations.close` retain physical ownership | dev/Linux correction profiles | Existing capacity/close test and the ten repeated endpoint/deadline tests; no new operational value | Configurable lifecycle; ownership safety-bound |
| Test-owned slow importer duration | Not runtime configuration | Only synthetic CI fixture uses 0.3 seconds | `tests/unit/test_correction_jobs_api.py` | 408 and elapsed <0.2 remain enforced; started importer must be finished after lifespan close | Test-only |

## Handoff

- **Current status:** Scoped runtime/test fix, focused repetitions and full Windows/static gates pass; fresh cross-platform CI pending.
- **What was already done:** Exact CI event-order cause, pre-edit Configuration impact, no-start fix and row-by-row audit are recorded.
- **What the next agent must do:** PM commits/pushes the hotfix and observes Windows/Ubuntu CI.
- **What must not be repeated:** No provider/model/cost work or timeout loosening.

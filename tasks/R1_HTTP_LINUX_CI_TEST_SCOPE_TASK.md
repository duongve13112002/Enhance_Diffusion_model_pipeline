# R1 Private HTTP Linux CI Test Scope

## Task brief

- **Task name:** R1-HTTP-LINUX-CI-TEST-SCOPE.
- **Responsible role:** PM / QA.
- **Objective:** Align runner-failure injection tests with the Linux live path's intentionally earlier fail-closed process-containment gate without weakening that gate.
- **Current status:** Commit `f038fa0` Actions run `35831053681` passed Ubuntu mypy; Ubuntu CPU suite failed 16 private HTTP tests because the Windows owned-runner injection assertions expect a later `qualification failed` branch, while Linux correctly returns `cross-session process containment` before starting a child/GPU.
- **What was already done:** `tests/unit/test_flux2_private_http.py::test_linux_http_live_qualification_is_unsupported_before_gpu` explicitly covers the Linux fail-closed contract. The failing parameterized runner tests use a test-owned Windows Job and child fake and cannot reach their later stage on Linux by design.
- **Scope and affected files:** Only `tests/unit/test_flux2_private_http.py`, test report and status notes. No runtime, configuration or profile edits.
- **Expected output:** Mark the Windows owned-runner failure injection and late preflight assertions as Windows-only; retain Linux fail-closed contract and Linux process identity tests. Run Windows focused tests and obtain Linux CI.
- **Acceptance criteria:** All Windows injection cases still assert exact cleanup/failure; Linux explicit fail-closed test remains; no Linux model/GPU/startup path is enabled; fresh CI distinguishes skips from passing live qualification.
- **Constraints and security cautions:** Project-local test environment only; no model, GPU, secret or cloud.
- **What must not be repeated:** Do not simulate a passing Linux live service by monkeypatching away the containment gate or call these Windows-only fakes cross-platform coverage.

### Configuration impact

None: only test selection changes. No operational value or runtime path changes. The skip reason is test-bound; Linux's intentional fail-closed safety behavior remains unchanged.

## Completion report

- **Work completed:** Scoped the 15 Windows owned-runner injection cases and one late preflight fixture to Windows; Linux's dedicated fail-closed and process-tracker tests remain enabled.
- **Result and evidence:** Local Windows project `.venv` focused suite passed 18/18 (`test_injected_http_runner_failure_reaps_child_without_live_report` and late preflight); full private HTTP module passed 36 tests with three expected Linux-only skips. Ruff check/format and Flake8 passed on the touched test file. Fresh Linux CI pending.
- **Important changes and reasons:** The Linux gate executes before the fake Windows child stage by design; asserting a later error on Linux was a test expectation defect, not proof the safety gate failed.
- **Problems, risks and remaining work:** Linux private HTTP live qualification still unsupported pending actual cross-session process containment; no GPU inference claim.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime operational value changed | Not applicable; tests only | Linux fail-closed runtime untouched | Not applicable | Windows injection/preflight 18/18; full module 36/36 with three expected Linux-only skips; CI pending | Test-only |

## Handoff

- **Current status:** Test selection fixed locally; CI pending.
- **What was already done:** Exact Linux failures tied to earlier safety gate; Windows-only fakes scoped appropriately.
- **What the next agent must do:** Verify Windows injection and Linux fail-closed tests in fresh CI.
- **What must not be repeated:** Do not bypass Linux containment gate or claim live Linux FLUX support.

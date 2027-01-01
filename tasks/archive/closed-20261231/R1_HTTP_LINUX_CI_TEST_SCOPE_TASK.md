> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Private HTTP Linux CI Test Scope

## Task brief

- **Task name:** R1-HTTP-LINUX-CI-TEST-SCOPE.
- **Responsible role:** PM / QA.
- **Objective:** Exercise fake Windows runner failure branches in the Linux CPU matrix without weakening Linux's earlier live fail-closed process-containment gate.
- **Current status:** Commit `f038fa0` Actions run `35831053681` passed Ubuntu mypy but 16 Windows-runner fixture expectations failed behind the Linux live preflight. The first repair skipped them, but `acb662f` Actions run `35832024076` then measured only 84.75% Linux branch coverage against the unchanged 85% gate. No ledger error recurred in that run.
- **What was already done:** `tests/unit/test_flux2_private_http.py::test_linux_http_live_qualification_is_unsupported_before_gpu` explicitly covers the Linux fail-closed contract. The failing parameterized runner tests use a test-owned Windows Job and child fake and cannot reach their later stage on Linux by design.
- **Scope and affected files:** Only `tests/unit/test_flux2_private_http.py`, test report and status notes. No runtime, configuration or profile edits.
- **Expected output:** In the two fake-runner tests only, replace the module-local platform reference with a test-owned `win32` surrogate on Linux, allowing the already mocked Windows Job/process branches to execute. Retain the separate real-platform Linux fail-closed contract and process-identity tests. Run Windows focused tests and obtain Linux CI.
- **Acceptance criteria:** All fake runner cases still assert exact cleanup/failure on Windows and Linux CPU matrices; the Linux explicit fail-closed test remains; no Linux model/GPU/startup path is enabled; coverage remains at least 85% without relaxing the threshold.
- **Constraints and security cautions:** Project-local test environment only; no model, GPU, secret or cloud.
- **What must not be repeated:** Do not simulate a passing Linux live service or call test-owned Windows control flow a live Linux qualification.

### Configuration impact

None: only test-owned platform simulation changes. No operational value or runtime path changes. Linux's intentional fail-closed safety behavior remains unchanged and has a separate real-platform regression.

## Completion report

- **Work completed:** The first repair scoped 15 Windows owned-runner injection cases and one preflight fixture away from the Linux live path, but its Linux coverage was insufficient. The current repair uses a module-local test-owned `win32` surrogate only inside those fake-runner tests; dedicated Linux fail-closed/process-tracker tests remain unchanged.
- **Result and evidence:** First repair local Windows focused suite passed 18/18 and full private HTTP module passed 36 tests with three expected Linux-only skips. `acb662f` Ubuntu CPU passed 2,267 tests but failed only 84.75% coverage. Current simulation revision needs Windows focused/static and fresh Ubuntu CI.
- **Important changes and reasons:** The Linux gate executes before the fake Windows child stage by design. Module-local simulation tests the mocked owned-runner failure handling on both CPU matrices without mutating the global platform, enabling live Linux service behavior, or lowering coverage policy.
- **Problems, risks and remaining work:** Linux private HTTP live qualification still unsupported pending actual cross-session process containment; no GPU inference claim.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime operational value changed | Not applicable; tests only | Linux fail-closed runtime untouched | Not applicable | Previous Windows injection/preflight 18/18; module-local surrogate plus real Linux fail-closed CI pending | Test-only |

## Handoff

- **Current status:** Module-local fake Windows runner simulation added; CI pending.
- **What was already done:** Exact Linux failures tied to earlier safety gate; initial skip repair proved coverage insufficient, so test-owned simulation now runs the fake runner branches on Linux without changing runtime.
- **What the next agent must do:** Verify Windows injection, Linux fake-branch simulation, real Linux fail-closed and branch coverage in fresh CI.
- **What must not be repeated:** Do not bypass Linux containment gate or claim live Linux FLUX support.

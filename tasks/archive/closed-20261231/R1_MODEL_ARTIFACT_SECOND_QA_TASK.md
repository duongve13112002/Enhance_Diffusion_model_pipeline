> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 model artifact acquisition and identity QA follow-up

## Task brief

- **Task name:** R1 model artifact acquisition/identity follow-up QA.
- **Responsible role:** Independent QA / Developer.
- **Task difficulty and assigned model:** Medium; GPT-6 Luna.
- **Reasoning effort and reason:** Medium; pinned manifest state and fail-closed acquisition are concrete but have interacting edge conditions.
- **Objective:** Extend the prior model-artifact QA with substantive local-source/acquisition-policy, interrupted staging, path/symlink, unexpected file or variant/format identity cases from uncovered `model_artifacts.py` paths. Use mocks only for external acquisition; never download.
- **Current status:** Stable integrated Windows Python run passes 2,098 tests, exact branch-aware coverage 84.555666%, below required 85.0% exact.
- **What was already done:** Prior Luna task added same-size tampering and repository/revision marker mismatch; 39 focused tests pass. Do not repeat those tests.
- **Scope and affected files:** Test-only `tests/unit/test_model_artifacts.py` or a dedicated new artifact test. Inspect `src/image_correction/model_artifacts.py` and existing tests. No runtime edit without separate PM-reviewed Configuration impact.
- **Expected output:** Focused safety/identity tests, Ruff/Flake8/pytest evidence, observed defect or none, concise handoff.
- **Acceptance criteria:** Asserts fail-closed behavior and artifact ownership; no real network, model, cloud, GPU or secrets. No trivial coverage-only probes.
- **Constraints and security cautions:** `.venv`, project-local temp/cache/coverage, preserve user files and stop owned processes.
- **What must not be repeated:** Do not rerun embedding v9, C06, frontend E2E or full aggregate. Do not edit correction-job, config, editor-smoke, resource-envelope or safe-artifact tests.

### Configuration impact

None: test-only QA of existing artifact settings/contract. Escalate any runtime defect for a separate configuration-gated task.

## Completion report

- **Work completed:** Added a fail-closed acquisition regression in `tests/unit/test_model_artifacts.py` for a downloader that returns a path other than the requested staging destination.
- **Result and evidence:** `.venv\Scripts\python.exe -m pytest tests/unit/test_model_artifacts.py -q` passed (40 tests); Ruff and Flake8 passed; `git diff --check` passed. The new fake downloader writes the requested artifact but returns another project-local path; bootstrap raises `ArtifactBootstrapError` and does not promote the manifest destination. No real network, model, cloud, GPU, or secret access occurred. This is focused evidence only; aggregate validation was not run per scope.
- **Important changes and reasons:** The assertion covers the `_download_request` return-path ownership check and verifies cleanup/no promotion after mismatch, complementing existing tests for hash/size, interrupted downloads, disabled download policy, and path escape behavior.
- **Problems, risks and remaining work:** No runtime defect was demonstrated. Aggregate branch coverage remains the PM's responsibility. No runtime code or other owners' tests were changed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No operational values changed | Not applicable | Existing runtime unchanged | Existing profiles unchanged | New acquisition/identity failure tests to be reported | Test-only |

## Handoff

- **Current status:** Focused test-only follow-up complete; ready for integration with R1 QA.
- **What was already done:** Added the unexpected downloader-return-path test; the full focused model artifact test module (including prior assigned cases) passes 40 tests, and both linters pass.
- **What the next agent must do:** Integrate this test with the other R1 QA changes and run the authorized aggregate validation once; report final coverage against the exact 85.0% gate.
- **What must not be repeated:** Do not rerun embedding v9, C06, frontend E2E, or the full aggregate from this follow-up. Do not edit correction-job, config, editor-smoke, resource-envelope, or safe-artifact tests.

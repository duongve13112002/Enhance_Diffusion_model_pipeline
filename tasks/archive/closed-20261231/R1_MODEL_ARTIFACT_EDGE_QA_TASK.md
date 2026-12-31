> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 model artifact boundary QA task

## Task brief

- **Task name:** R1 model artifact and manifest safety QA.
- **Responsible role:** Independent QA / Developer.
- **Task difficulty and assigned model:** Medium; GPT-6 Luna.
- **Reasoning effort and reason:** Medium; bounded file validation requires careful negative cases but no architecture change.
- **Objective:** Add meaningful missing tests for configured model artifact identity, containment, manifest/hash/size checks, and fail-closed acquisition choices across the existing artifact modules. Prefer one cohesive module or manifest pathway; do not add trivial coverage filler.
- **Current status:** R1 integrated Python suite passes 2,075 tests but 84.41% total branch coverage fails the unchanged 85% gate.
- **What was already done:** P1 dispatcher and P2 knowledge build fixes focused-tested. PM owns safe_artifact_io tests; another agent owns correction job API tests.
- **Scope and affected files:** Test-only changes to `tests/unit/test_model_artifacts.py` or a new dedicated test file after inspecting `src/image_correction/model_artifacts.py` and existing tests. Do not edit runtime code without a separate PM-reviewed Configuration impact and explicit handoff.
- **Expected output:** Focused tests, Ruff/Flake8/focused pytest evidence, observed defects if any, concise handoff.
- **Acceptance criteria:** Tests assert meaningful identity/security/failure behavior; no network/model downloads; no external temp/cache; no `.secrets` access.
- **Constraints and security cautions:** Use `.venv` only; keep all temp/coverage under repo; preserve ongoing work. Stop processes started by the task.
- **What must not be repeated:** Do not rerun Qwen embedding v9, C06, frontend E2E, or use isolated coverage as aggregate proof. Do not edit `tests/unit/test_safe_artifact_io.py`, `tests/unit/test_config_r1_edges.py`, or correction jobs API tests.

### Configuration impact

None: test-only QA of existing artifact configuration/contract. If a runtime defect needs correction, report it and request a new scoped assignment before editing runtime code.

## Completion report

- **Work completed:** Added same-size payload tampering coverage and repository/revision identity binding coverage in `tests/unit/test_model_artifacts.py`.
- **Result and evidence:** `.venv\Scripts\python.exe -m pytest tests/unit/test_model_artifacts.py -q` passed (39 tests); `.venv\Scripts\python.exe -m ruff check tests/unit/test_model_artifacts.py` passed; `.venv\Scripts\python.exe -m flake8 tests/unit/test_model_artifacts.py` passed. The focused file now verifies that an unchanged size does not bypass SHA-256 validation and that a marker for identical bytes cannot be verified under a different repository or revision. Existing focused tests also cover outside-staging/cache escapes, immutable revisions, disabled-download behavior, invalid configured destinations, and size mismatches. This is isolated test evidence, not aggregate suite or coverage evidence.
- **Important changes and reasons:** The new tampering case changes one byte without changing file length, so the assertion specifically reaches digest validation. The identity cases retain the expected file list and hashes while changing only repository or revision, so they specifically exercise marker identity binding.
- **Problems, risks and remaining work:** No runtime defect was demonstrated. Do not infer aggregate branch coverage from this test file; the PM should run the authorized aggregate suite and coverage workflow. No network, model acquisition, or `.secrets` access was performed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No operational value changes; test-only task | Not applicable | Existing runtime validation unchanged | Existing profiles unchanged | New negative/override tests to be reported | Test-only |

## Handoff

- **Current status:** Pending.
- **What was already done:** Pending.
- **What was already done:** Inspected `src/image_correction/model_artifacts.py` and the existing artifact tests; added two targeted regressions; focused pytest, Ruff, and Flake8 all passed in `.venv`.
- **What the next agent must do:** Integrate the test-only change with the other R1 QA work, run the approved aggregate validation once, and update the overall release report with total coverage and remaining status.
- **What must not be repeated:** Do not rerun Qwen embedding v9, C06, frontend E2E, or treat this isolated result as aggregate coverage. Do not modify the PM-owned `tests/unit/test_safe_artifact_io.py`, `tests/unit/test_config_r1_edges.py`, or correction jobs API tests as part of this handoff.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 editor report and capability evidence QA

## Task brief

- **Task name:** R1 editor report evidence boundary QA.
- **Responsible role:** Independent QA / Developer.
- **Task difficulty and assigned model:** Medium; GPT-6 Luna.
- **Reasoning effort and reason:** Medium; typed evidence contracts are explicit but adversarial validation needs care.
- **Objective:** Add meaningful CPU-only negative tests for SDXL editor live-report schema, capability minting, file identity and resource-return evidence. Choose under-covered branches from `editor_smoke.py`; no live backend or GPU.
- **Current status:** Stable integrated Windows Python run passes 2,098 tests, exact branch-aware coverage 84.555666% (display rounds to 85%), below the required 85.0% exact.
- **What was already done:** Existing editor-smoke tests cover normal qualification, partial/stale evidence and several path races. PM owns safe-artifact/resource-probe tests; another Luna owns model-artifact tests.
- **Scope and affected files:** Test-only `tests/unit/test_editor_smoke.py` or new dedicated report-validation test. Read `src/image_correction/editor_smoke.py` and the existing test fixtures. No runtime edit without a separate PM-reviewed Configuration impact.
- **Expected output:** Assertive CPU-only tests, Ruff/Flake8/focused pytest evidence, defect list or none, and concise handoff.
- **Acceptance criteria:** Reject forged/incomplete evidence without capability minting; no real model, paid provider, hardware, secret or network call. Do not add superficial coverage probes.
- **Constraints and security cautions:** `.venv` only and project-local temp/cache; preserve existing data; stop owned processes.
- **What must not be repeated:** Do not rerun C06, embedding v9, frontend E2E or full aggregate. Do not edit correction-job, model-artifact, config, resource-envelope or safe-artifact tests.

### Configuration impact

None: tests only; no model/resource/provider setting changes. Runtime defects need a separate configuration-gated assignment.

## Completion report

- **Work completed:** Added eight CPU-only report/capability boundary cases in `tests/unit/test_editor_smoke_report_edges.py`.
- **Result and evidence:** Focused pytest 8/8, Ruff, Flake8 and `git diff --check` pass; no runtime defect observed. Isolated module coverage is not aggregate evidence.
- **Important changes and reasons:** Invalid configuration/implementation identity, replaced source bytes, false resource-return/GPU identity, forged model revision and wrong runtime all reject before capability minting.
- **Problems, risks and remaining work:** Integrate these tests into the full Python suite and measure exact branch-aware coverage against 85.0%; no live editor or GPU qualification was run by this task.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No operational values changed | Not applicable | Existing runtime unchanged | Existing profiles unchanged | New report/identity failure tests to be reported | Test-only |

## Handoff

- **Current status:** Test-only editor report QA complete; aggregate R1 gate remains open.
- **What was already done:** Eight adversarial report cases pass focused without runtime edits.
- **What the next agent must do:** Include them in stable aggregate/CI and review exact coverage and capability behavior.
- **What must not be repeated:** Do not treat isolated coverage as aggregate proof or rerun C06, embedding v9 or frontend E2E.

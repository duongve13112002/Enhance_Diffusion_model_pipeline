> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 correction job API edge-case QA task

## Task brief

- **Task name:** R1 correction job API negative-path QA.
- **Responsible role:** Independent QA / Developer.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; durable state, ETag, concurrency, and API ownership interact.
- **Objective:** Add meaningful missing tests for `correction_jobs_api.py` and its request/durable-state boundaries, prioritizing authorization, stale requests, cancellation, overload, malformed payloads, and state transitions. Identify actual defects; do not write coverage filler.
- **Current status:** R1 integrated Python suite passes 2,075 tests but 84.41% total branch coverage fails the unchanged 85% gate.
- **What was already done:** P1 dispatcher handoff race and knowledge index event-loop blocking P2 were fixed and focused-tested. Managed embedding v9 and C06 evidence already exist.
- **Scope and affected files:** Test-only changes in `tests/unit/test_correction_jobs_api.py` or a new dedicated test file; inspect `src/image_correction/correction_jobs_api.py`, related contracts and existing tests. Do not edit runtime code without a separate PM-reviewed Configuration impact and explicit handoff.
- **Expected output:** Focused tests, Ruff/Flake8/focused pytest evidence, observed defects if any, concise handoff.
- **Acceptance criteria:** Tests assert meaningful externally observable safety/state behavior; no test weakens expectations, no external model/cloud calls, no project artifact escape.
- **Constraints and security cautions:** Use `.venv` only; keep all temp/coverage under repo; do not open `.secrets`; preserve ongoing work. Stop processes started by the task.
- **What must not be repeated:** Do not rerun Qwen embedding v9, C06, frontend E2E, or use isolated coverage as aggregate proof. Do not edit `tests/unit/test_safe_artifact_io.py` or `tests/unit/test_config_r1_edges.py`.

### Configuration impact

None: test-only QA of existing runtime configuration and API contract. If a runtime defect needs correction, report it and request a new scoped assignment before editing runtime code.

## Completion report

- **Work completed:** Added seven test cases in `tests/unit/test_correction_jobs_api.py`: one cross-actor ownership test across submission, status, bundle, import, plan review, candidate review, and cancellation; one stale-ETag transition test; and five malformed multipart/JSON submission cases.
- **Result and evidence:** The focused correction jobs API module passed 39 tests with the project `.venv` (`python -m pytest -q -o cache_dir=.cache/pytest tests/unit/test_correction_jobs_api.py`). Ruff and Flake8 passed on the changed test file. `TEMP`, `TMP`, and `PIP_CACHE_DIR` were set under the project root for pytest. Tests use synthetic source bytes and test-owned authorizations; no model, cloud, or credential call was made. No defect was observed in these paths.
- **Important changes and reasons:** The tests assert HTTP status/error codes and unchanged durable job state after denied or stale operations. Malformed submissions also assert no persisted job and no planning invocation, so rejection is checked beyond its status code.
- **Problems, risks and remaining work:** This is isolated test evidence, not the aggregate 85% branch-coverage gate or cross-platform/live-service qualification. Full suite, aggregate coverage, and integration checks remain with the PM. No runtime code or operational configuration changed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No operational value changes; test-only task | Not applicable | Existing runtime validation unchanged | Existing profiles unchanged | Cross-actor 403, stale-ETag 409, malformed-submission 422 failure tests passed | Test-only |

## Handoff

- **Current status:** Focused QA completed; aggregate release gate remains open.
- **What was already done:** Added and passed seven negative-path test cases, plus Ruff and Flake8 checks on the changed test file. No runtime defect was confirmed.
- **What the next agent must do:** Integrate this test-only change with the other R1 work, run the complete project checks and unchanged aggregate branch-coverage gate, and assess any remaining release blockers.
- **What must not be repeated:** Do not rerun Qwen embedding v9, C06, or frontend E2E for this scoped QA result. Do not count focused module results as the aggregate coverage gate.

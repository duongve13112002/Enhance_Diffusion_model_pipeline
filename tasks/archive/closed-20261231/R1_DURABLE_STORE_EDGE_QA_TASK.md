> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 durable correction store edge QA

## Task brief

- **Task name:** R1 durable correction store adversarial QA.
- **Responsible role:** Independent QA / Developer.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; state transitions, optimistic concurrency, retention and artifact ownership interact.
- **Objective:** Add meaningful missing tests in `correction_jobs.py` for restart/recovery, stage transitions, ETag/idempotency, cancellation, orphan prevention or artifact integrity, selected by inspecting current uncovered paths. Report runtime defects instead of masking them.
- **Current status:** Stable integrated Windows Python run passes 2,098 tests and reports 84.555666% exact branch-aware coverage (display rounds to 85%). Project requirement is at least 85.0% exact; more safety tests are needed.
- **What was already done:** Dispatcher P1 and knowledge P2 fixes pass focused/integrated functional tests. A prior Sol task covered correction_jobs_api actor isolation, stale ETag and malformed payloads; do not repeat those API cases.
- **Scope and affected files:** Test-only `tests/unit/test_correction_jobs.py` or a dedicated new store test file. Inspect `src/image_correction/correction_jobs.py` and existing tests. Runtime edit only after new PM-reviewed Configuration impact and separate scope.
- **Expected output:** Focused tests with assertive state/security outcomes, Ruff/Flake8/pytest evidence, defect list or none, and handoff.
- **Acceptance criteria:** No empty coverage probes or changed thresholds/omit rules; tests must distinguish correct durable behavior from a false pass. Keep all fixtures project-local; no model/cloud calls.
- **Constraints and security cautions:** `.venv` only, `.tmp` for temp/coverage, no `.secrets` reads, no user-data deletion, stop owned processes.
- **What must not be repeated:** Do not rerun embedding v9, C06, frontend E2E or aggregate coverage independently; PM owns aggregate. Do not edit model-artifact, config, editor-smoke, resource-envelope or safe-artifact tests.

### Configuration impact

None: tests only, against existing durable-store configuration and protocol invariants. Report a runtime defect for a separate configuration-gated task rather than editing runtime here.

## Completion report

- **Work completed:** Added nine test cases in `tests/unit/test_correction_jobs.py`: four malformed immutable-request recovery variants; interrupted candidate and cancel-requested queue recovery; illegal/terminal transition journal preservation; cross-job candidate artifact binding; authorization owner/request/payload/idempotency binding; and same-size artifact tamper rejection.
- **Result and evidence:** `.venv/Scripts/python.exe -m pytest -q -o cache_dir=.cache/pytest tests/unit/test_correction_jobs.py` passed 27 tests with one existing skip in 2.26 seconds. `.venv/Scripts/python.exe -m ruff check tests/unit/test_correction_jobs.py` and `.venv/Scripts/python.exe -m flake8 tests/unit/test_correction_jobs.py` passed. The skipped directory-link test reports that directory links are unavailable on this host. Pytest used project-local `TEMP`, `TMP`, and `PIP_CACHE_DIR`; no model, cloud, or credential access was used.
- **Important changes and reasons:** New assertions check durable state, job versions, journal rows, runnable work, empty candidate records, immutable authorization lookup, and rejected artifact reads. These distinguish a safe rejection from a success-shaped status or a partial write.
- **Problems, risks and remaining work:** No runtime defect was confirmed in the new cases. The existing directory-link skip requires a capable host for that path. Focused results do not establish the unchanged aggregate 85% exact branch-coverage gate, Linux behavior, or live service qualification; those remain PM-owned.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No operational values changed | Not applicable | Existing runtime unchanged | Existing profiles unchanged | Recovery, state, ownership, idempotency, and artifact failure tests passed | Test-only |

## Handoff

- **Current status:** Focused durable-store QA completed; aggregate release gate remains open.
- **What was already done:** Added and passed nine meaningful store test cases, with one pre-existing platform skip; Ruff and Flake8 passed. No runtime code or operational configuration changed.
- **What the next agent must do:** Integrate these tests with the other R1 work and run the complete project checks and exact aggregate branch-coverage gate. Run the directory-link path on a host that permits it if needed for release evidence.
- **What must not be repeated:** Do not rerun embedding v9, C06, frontend E2E, or the earlier correction jobs API edge cases for this scoped store result. Do not count this focused suite as aggregate coverage proof.

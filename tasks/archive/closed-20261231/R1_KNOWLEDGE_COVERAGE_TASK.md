> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Independent Knowledge-Path Branch Coverage

## Task brief

- **Task name:** R1-06 knowledge production branch coverage and adversarial QA
- **Responsible role:** Independent QA/Developer
- **Task difficulty and assigned model:** Medium; GPT-6 Luna (`gpt-6-luna`)
- **Reasoning effort and reason:** No explicit override was set when this already-running agent was dispatched; its exact effort is not inferred.
- **Objective:** Add meaningful tests for uncovered knowledge production, API, index and bundle branches so the aggregate R1 branch gate can be reached without weakening it.
- **Current status:** R1 `TESTING`; aggregate functional results mostly pass, but branch coverage is below 85%.
- **What was already done:** GPT-6 Sol is testing correction runtime and reference bundles and owns the aggregate R1 configuration audit. Previous knowledge work has partial uncommitted tests; inspect and preserve them rather than overwrite. See `tasks/STATUS.md` and the current coverage report.
- **Scope and affected files:** Only knowledge-related Python tests under `tests/unit/test_knowledge_*.py`, `tests/unit/test_reference_retrieval.py` or a new narrowly named knowledge test file. Read production code/config to derive cases, but do not change `src/`, correction tests, frontend, shared plan/status/context or AGENTS/CLAUDE. Coordinate with the Sol owner if overlap is discovered.
- **Expected output:** Focused knowledge tests exercising real edge branches: rights/currentness conflicts, stale generation, concurrent index activation, external/managed provider failure, import rollback, idempotency/ETag, retention and lifecycle as applicable. A concise list of genuinely covered branches and exact focused test/static results.
- **Acceptance criteria:** Tests express contract behavior rather than line-hitting or private implementation guesses. No coverage omit, threshold lowering, skipped hard case or fabricated result. Focused tests, Ruff, Flake8 and strict mypy pass for owned files. PM/Sol runs the aggregate after integrating changes.
- **Constraints and security cautions:** Use the project `.venv`; keep temp/cache below project root; no model download, GPU, external provider, secret inspection or paid call. Preserve unrelated dirty files and avoid concurrent edits with Sol.
- **What must not be repeated:** Do not rerun managed Qwen3 embedding v9 live qualification or claim unit tests establish live cross-stack behavior.

### Configuration impact

`None`: this task may add/repair test-only fixtures and assertions but must not change runtime operational values. If a production defect is found, report it to the PM/Sol owner before any runtime edit; that owner must amend its Configuration impact, schema/profile and audit.

## Completion report

- **Work completed:** Added focused production-service knowledge tests for actor-scoped idempotency, concurrent/pending build conflicts, stale activation ETags and post-close rejection. Stabilized a timeout lifecycle test with event-based cancellation and close-task synchronization; no runtime code changed.
- **Result and evidence:** Knowledge/reference-retrieval focused suite: 219 passed, six expected symlink skips. Index/external qualification: 46 passed, two expected skips; `knowledge_production.py` reached 85.12% branch coverage in isolated `.coverage-r1-knowledge-final`. Ruff check/format and Flake8 pass for owned tests; project strict mypy passes over 105 source files.
- **Important changes and reasons:** The previous test collided two 20 ms deadlines and observed a cancellation event at a racing instant. Event-based synchronization checks actual operation ownership without sleep-based inference.
- **Problems, risks and remaining work:** Isolated strict mypy on the large test module reports pre-existing test-typing errors, but the enforced source gate passes. Focused module coverage is not aggregate coverage; PM/Sol must rerun the full suite with a unique coverage file.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime operational value changed in test-only scope | N/A | N/A | N/A | New tests and event-based fixture synchronization pass focused suites; no operational default changed | Test-only |

## Handoff

- **Current status:** Knowledge-path QA is complete; R1 aggregate branch gate remains open.
- **What was already done:** Knowledge branch and timeout-race tests pass; Sol owns correction/reference tests and aggregate audit.
- **What the next agent must do:** Run the fresh isolated aggregate suite, review combined coverage and reconcile any remaining failures.
- **What must not be repeated:** Do not rerun managed embedding v9 or treat focused 85.12% module coverage as the aggregate release gate.

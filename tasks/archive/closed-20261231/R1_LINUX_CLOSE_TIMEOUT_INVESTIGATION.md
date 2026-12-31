> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Linux external-embedding close-timeout investigation

## Task brief

- **Task name:** R1-Linux-01 owned-transport close timeout investigation.
- **Responsible role:** Independent QA / Developer.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; async cancellation, timeout ownership and Linux scheduler timing can hide a lifecycle defect.
- **Objective:** Diagnose why `test_external_close_timeout_waits_for_owned_transport_exit` in `tests/unit/test_knowledge_index.py` failed `DID NOT RAISE KnowledgeApiError` in Ubuntu CI run `35802237758` while Windows passed. Distinguish scheduling race in the test from a real early-release lifecycle defect, then produce a deterministic portable regression. Preserve physical owned-transport drain semantics.
- **Current status:** R1 commit `a903ce3` is pushed. Ubuntu Python job failed four tests; this is the only failure with possible lifecycle semantics. Ubuntu reached 85.01% coverage; frontend jobs passed. Windows Python job outcome is pending at assignment.
- **What was already done:** PM inspected CI failed job via `gh api`: the close-timeout test at line 1428 expected `KnowledgeApiError` but did not see one. Existing knowledge P2 off-loop worker fix and focused Windows tests passed.
- **Scope and affected files:** Inspect `tests/unit/test_knowledge_index.py` close-timeout case and `src/image_correction/knowledge_production.py`/external embedding close path. Edit test-only code if proven timing issue. Do not edit runtime without a new Configuration impact amendment and PM coordination; report any confirmed runtime defect immediately.
- **Expected output:** Root-cause evidence, deterministic test fix or confirmed defect, focused repeated tests, Ruff/Flake8 and handoff with CI implications.
- **Acceptance criteria:** Test must prove close does not release ownership before transport physically exits, not merely assert an error message. No broad sleeps or weakened lifecycle check. No real network/model/provider or secrets.
- **Constraints and security cautions:** Use project `.venv` and project-local temp/cache; Linux may be unavailable locally, so use deterministic event barriers rather than Windows-only timing assumptions. Avoid overlaps with PM-owned symlink/staging tests. Stop owned processes.
- **What must not be repeated:** Do not rerun Qwen embedding v9, C06, frontend E2E or the whole aggregate. Do not assume an Ubuntu failure is test-only before inspecting source and event order.

### Configuration impact

None for the authorized test-only diagnosis/stabilization. `close_timeout_seconds` remains existing validated configuration and must be overridden in the test. A runtime fix requires a separate explicit Configuration impact naming schema, profile, consumption and override/failure test before source edits.

## Completion report

- **Work completed:** Inspected the external runtime and concrete OpenAI embedding client close paths, then stabilized the one close-timeout regression without changing runtime code or configuration.
- **Root cause:** The old test waited only until `client._close_task` existed. That task is created as soon as close starts, before `_ExternalEmbeddingRuntime.close()` reaches its configured `0.01` second deadline. Releasing the blocked transport at that point let the client close normally on a fast scheduler, so Ubuntu could correctly produce no `KnowledgeApiError`. The runtime still waits for the owned client close task to drain after deadline cancellation; no early-release runtime defect was established.
- **Result and evidence:** The test subclass observes `_drain_close_task` entry, asserts the owned close task is cancelled and pending, and signals an event before the test releases the transport. The test then verifies the close caller remains pending until physical transport exit, the detached operation is drained, both close tasks finish, the transport closes, and the configured timeout error is raised. One initial focused run and 20 consecutive focused repeats passed on Windows. Ruff, Flake8, `git diff --check`, and `AGENTS.md`/`CLAUDE.md` hash parity passed. Ubuntu rerun is still required; Windows repetition does not establish Ubuntu success.
- **Important changes and reasons:** `tests/unit/test_knowledge_index.py` replaces a 20-turn `asyncio.sleep(0)` scheduling poll with an `asyncio.Event` barrier at the actual timeout/drain boundary. The `1.0` second event wait is a test-only failure bound, not an operational timeout. Existing PM-owned symlink-test changes in the same file were left untouched.
- **Problems, risks and remaining work:** Direct `mypy --strict` on this individual test file failed because the installed package is untyped to that invocation and there are pre-existing test-file typing errors; it is not a meaningful focused CI gate. Run the Ubuntu Python CI job against the combined changes. No Linux environment was used locally. No commit or push was made by this assignee.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| External close deadline | `ExternalEmbeddingRuntime.close_timeout_seconds` (existing) | Existing runtime model validation | Existing external embedding profiles unchanged | Test overrides to `0.01` second and waits for timeout/drain event before transport release | Configurable; `0.01` is test-only |
| Event wait failure bound | Not applicable; test-only `asyncio.wait_for` bound | A stalled timeout/drain phase fails the test after `1.0` second | Not applicable | Focused regression passed 21 times | Test-only |

## Handoff

- **Current status:** Test-only fix complete locally; Ubuntu CI validation remains open.
- **What was already done:** Runtime cancellation ownership was inspected; the event-barrier test was implemented and passed 21 focused Windows runs, Ruff, Flake8 and whitespace checks.
- **What the next agent must do:** Review the exact test diff alongside PM-owned edits, run the Ubuntu Python CI job, and report whether the same test passes under Linux. Preserve the row-by-row configuration audit and mark Linux evidence separately.
- **What must not be repeated:** Do not rerun Qwen embedding v9, C06, frontend E2E or the aggregate locally. Do not release the test transport merely because `client._close_task` exists; that event precedes the close deadline.

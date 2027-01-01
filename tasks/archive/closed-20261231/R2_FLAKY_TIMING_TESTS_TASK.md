> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 flaky timing tests investigation

## Task brief

- **Task name:** R2-FLAKY-TIMING-TESTS.
- **Responsible role:** Developer/QA (delegated implementer), with an independent QA review afterwards.
- **Task difficulty and assigned model:**
  - Difficulty: hard. A flake in a concurrency test can hide a real race in production cancellation or batching.
  - Host and model: Claude Code, Claude Opus 5.5, agent definition `.claude/agents/opus-implementer-high.md`.
  - Dispatch: through the general-purpose agent with `model: opus`. The definition is not loaded as an agent type in this PM session, so the host does not enforce effort.
- **Reasoning effort and reason:** `high`. Deciding whether a flake is a test-timing assumption or a production race means reading the coordinator and service scheduling code, and reproducing the flake under load.
- **Preloaded skills:** `config-audit`, `handoff-report`. Read `.claude/skills/<name>/SKILL.md` first.
- **Objective:** find the root cause of each flaky test below, fix it at that cause, and prove the fix by repeated runs.
  - If the cause is a production race, fix the production code and add a deterministic regression test.
  - If the cause is only a test-timing assumption, make the test deterministic without weakening what it proves.
- **Current status:** `IMPLEMENTING` once dispatched.
- **What was already done:** CI observations. Both tests passed on the other OS and on rerun.
  1. `tests/unit/test_candidate_coordinator.py::test_request_scoped_cancel_does_not_stop_same_service_sibling`
     - Failed on ubuntu-24.04 in CI run `36124887757` (commit `cfca8a0`) at `assert not second_task.done()`: the sibling task had already finished after the first job's request-scoped cancel.
     - Neither the test nor `candidate_coordinator.py` has changed since `1682129`, which passed CI.
  2. `tests/unit/test_private_flux_evaluation.py::test_flux_service_has_two_caller_raw_candidates_and_unloads`
     - Failed on windows-latest in the CI run for commit `5e1ad73`, which changed only documentation. It asserted `(200, 200)` but got `(200, 422)`.
  3. Related history, for context only:
     - `tests/unit/test_editor_service.py` overlap[2], `test_gemini_smoke` unsuccessful outcomes, and the `test_qwen_requirement_provider` deadline each flaked once earlier and passed alone.
     - WP4 QA found a real 10 ms batch-window race in HTTP qualification. That item is open as P2-A in `tasks/STATUS.md` and is not in this task's scope.
- **Scope and affected files:**
  - The two tests above and the production modules they exercise: `candidate_coordinator.py`, and the services behind the FLUX evaluation test, for example `editor_service.py`, `concurrency.py` and `private_flux_evaluation.py`.
  - Hard rule on evidence-hashed files: `editor_service.py`, `editor_process.py`, `flux2_*`, `qwen21_*`, `config.py` and `cli.py` are in FLUX/SDXL/Qwen evidence hash scopes.
    - Do not edit them unless the root cause is proven to be a production defect there.
    - If it is, stop before editing and report the finding, the proposed fix and the evidence cost to the PM.
    - Test-only fixes and fixes in modules outside every hash scope may proceed. Check each module against the hash scopes in `flux2_smoke.py`, `flux2_private_http.py`, `qwen21_qualification.py` and the SDXL smoke/concurrency harnesses.
- **Expected output:**
  - For each test: the root cause with evidence (code path, timeline, a reproduction under CPU stress or repeated runs), the fix, and proof. The proof is at least 200 repeated runs of each fixed test on Windows (`pytest -p no:cacheprovider --count` is not installed, so loop in a bounded script), plus runs under synthetic CPU load.
  - A regression test for any production race.
  - A `tasks/LESSONS_LEARNED.md` entry if the pattern recurs.
- **Acceptance criteria:**
  - No fix weakens the property the test asserts. Do not raise sleeps or timeouts as the fix unless the root cause is a legitimately slow bound, and then derive the bound.
  - Full gates pass:
    - `ruff check` and `ruff format --check` on src, tests and scripts;
    - `flake8` on src and tests;
    - `python -m mypy`, as CI runs it;
    - full `pytest -q --cov=image_correction --cov-fail-under=85`, with TEMP and TMP set to `<project_root>/.tmp`;
    - `compileall -q src tests`;
    - `cmp AGENTS.md CLAUDE.md`.
- **Constraints and security cautions:**
  - No GPU work, downloads or network calls.
  - Never touch `.secrets/`.
  - LF line endings only.
  - Bound every loop, and stop every process you start.
  - Do not commit or push.
- **What must not be repeated:**
  - Rerunning until green and calling it fixed.
  - Editing evidence-hashed files without PM approval.
  - Running `python -m image_correction.cli doctor`, which exits silently.

### Configuration impact

None expected. The work is test determinism and possibly a race fix inside existing behavior, with no new operational setting. If a real fix needs a new or changed timing value (for example a batch window or a cancellation grace period), it must become validated configuration with profile entries and an override test under `CLAUDE.md` section 5. Report that to the PM before editing any evidence-hashed file.

## Completion report

Delegated implementer: Claude Opus 5.5 through the general-purpose agent. The `opus-implementer-high` definition was adopted by reading it, so the host did not enforce its effort. Windows 11, Python 3.12.10, project `.venv`. Nothing is committed or pushed.

- **Work completed:**
  - `src/image_correction/correction_jobs.py`: production race fix for flake 1. Outside every evidence hash scope.
  - `tests/unit/test_correction_jobs.py`: new deterministic regression test `test_read_snapshot_older_than_a_concurrent_commit_is_not_a_rollback`.
  - `tests/unit/test_editor_service.py`: new deterministic strict-xfail regression test `test_asgi_same_tick_deadline_rounding_is_not_an_invalid_request` for flake 2. It pins the open production defect, which is **not fixed** because the fix belongs in evidence-hashed `editor_service.py`.
  - `tasks/LESSONS_LEARNED.md`, `tasks/STATUS.md`, `implementation-notes.md` and this file.
  - Neither flaky test was changed.
- **Result and evidence:**
  - **Flake 1: `test_request_scoped_cancel_does_not_stop_same_service_sibling`. Root cause: a production race in `CorrectionJobStore`.**
    - `_validate_open_database` reads `commit_generation`, and `_observe_generation` then compares it with the in-process high-water mark. A thread that commits and records a newer generation between those two steps makes a legitimately older read snapshot look like a database rollback, so the read raises `CorrectionJobStoreError("correction database generation moved backwards")`.
    - In the test, the sibling's `execute` thread polls `context.cancel_requested()`, which calls `store.get_job` every 2 ms, while the event loop commits the first job's cancel. The sibling's executor then raises, and the coordinator records `needs_review / candidate_outcome_ambiguous` before the first task finishes. That is the CI assertion `assert not second_task.done()` at line 1115.
    - Production impact: any concurrent store read, including an HTTP handler or a candidate poller, can spuriously fail during another thread's write. A running candidate can then end as ambiguous.
    - Reproduction:
      - `.tmp/r2flaky/stress_store.py` (2 readers and 1 writer for 10 s) raised 5 spurious rollback errors before the fix and 0 after.
      - The unchanged test, run 50 times with the read-to-check window widened by 5 ms through a test double, failed 35 of 50 before the fix. Every failure was the CI assertion, and the sibling outcome was `needs_review / candidate_outcome_ambiguous`. After the fix it passed 50 of 50 with the same widening.
      - Before the fix, two 200-run loops of the unchanged test under 20 CPU burners each logged natural, unwidened store errors in 2 runs. The first loop also failed twice: once on the 1.0 s `started` wait, and once with a message the truncated summary lost.
    - Fix: capture the high-water floor before the read statement starts, reject only `generation < floor`, and update the high-water mark with `max`. A generation recorded before the statement starts was committed before it, so the WAL snapshot must include it. A lower value therefore still proves a rollback.
    - The new regression test pauses a reader between its read and its check while another thread commits. It failed before the fix with the exact error and passes after it.
  - **Flake 2: `test_flux_service_has_two_caller_raw_candidates_and_unloads`. Root cause: a production defect in evidence-hashed `editor_service.py` (not fixed; PM decision needed).**
    - `/v1/edit` computes `deadline = loop.time() + E`, then `remaining = deadline - loop.time()`, and passes `remaining` to `EditorManagedService.edit`. That method rejects `remaining > E` with `ValueError("editor remaining timeout is invalid")`, which the handler maps to 422 `invalid_request`. Here `E` is `end_to_end_deadline_seconds`, 5.0 in the test.
    - On CPython 3.12 for Windows, `time.monotonic()` is `GetTickCount64()` with a 15.625 ms resolution. Locally, 57 of 60 wire requests read the same tick twice, so `remaining` was exactly `E`.
    - When the clock reading `t` lies in the 5 s just below a power of two seconds of host uptime, `(t + 5.0) - t` rounds to `5.0 + 1 ulp` for about 25% of readings. The request is then rejected. Linux is not affected, because its clock has nanosecond resolution.
    - Reproduction with the unchanged test, run 200 times per case, where only the event-loop clock origin moved and the CPython millisecond-to-float representation and resolution were kept:
      - Uptime 2,043 s: 27 of 200 failed with 422 `invalid_request`, including the exact CI signature `(200, 422)` 3 times, plus `(422, 200)` once and `(422, 422)` 23 times.
      - Uptime 2,040 s: 0 of 200 failed.
      - Real clock (uptime about 1.54 M s): 0 of 200 failed.
      - The same 2,043 s case against a scratch copy of the package with the proposed clamp: 0 of 200 failed.
    - The new strict-xfail test freezes the loop clock at a reading that rounds up. It fails with 422 `invalid_request` in 200 of 200 runs, and in the scratch fix copy it reports XPASS(strict).
  - **Repeated runs of both unchanged tests on Windows after the flake-1 fix** (scratch harness `.tmp/r2flaky/repeat/`, which calls the real test functions):
    - No load: 200 + 200 passed.
    - 16 CPU burners (one per logical CPU): 200 + 200 passed.
    - 20 CPU burners: 200 + 200 passed.
    - Coordinator test only, 20 burners: 1 failure in 1,000 runs (details under Problems).
    - Both new regression tests: 200 passed each.
    - The FLUX test's clean runs on this host do not prove a fix for flake 2, because this host's uptime is not in a rounding window.
  - **Gates (unit and mock_contract):**
    - `ruff check src tests scripts`: passed.
    - `ruff format --check src tests scripts`: 273 files formatted.
    - `flake8 src tests`: passed.
    - `python -m mypy`: no issues in 124 files.
    - `compileall -q src tests`: passed.
    - `cmp AGENTS.md CLAUDE.md`: identical.
    - Full `pytest -q --cov=image_correction --cov-fail-under=85` with TEMP and TMP set to `<root>/.tmp`:
      - Run 1: 1 failed, 2,981 passed. The failure was the out-of-scope `test_api_request_deadline_cancels_slow_async_body` (see below).
      - Run 2: 2,982 passed, 17 skipped, 1 xfailed, 85.68% coverage.
    - The `runs/` count (160) and the `models/editors/` count (4) are unchanged.
  - GPU live, cloud live, replay, quality and performance runs: `not_run`, because none apply.
- **Important changes and reasons:**
  - The store fix changes the comparison basis, not the invariant. A rollback that races a concurrent commit is detected one read later: the next read's floor includes the concurrent commit. An older read snapshot cannot be told apart from a rollback within a single statement.
  - Flake 2 was not fixed. The brief forbids editing `editor_service.py` without PM approval. Pinning the loop clock in the FLUX test would hide a real production defect, so the test was not changed either.
    - A strict xfail records the defect deterministically.
    - When the fix lands, the xfail reports XPASS and fails CI, which forces the marker's removal.
  - Rejected: raising the test's 1.0 s start waits or its 5.0 s candidate timeout. Neither was the CI root cause, and the brief forbids that as a fix without a derived bound.
- **Problems, risks and remaining work:**
  - **Open defect, PM decision required.** Proposed fix: in the `/v1/edit` handler, pass `timeout_seconds=min(remaining, service.config.end_to_end_deadline_seconds)`. It is one line and checked in a scratch copy only.
    - Evidence cost: `editor_service.py` is in the hash scopes of `editor_concurrency_smoke.py` (SDXL service concurrency), `flux2_service_concurrency_smoke.py`, `flux2_private_http.py` and `qwen21_qualification.py`. Every bound report from those scopes must be regenerated live on GPU.
    - Suggested batching: the P2-A batch-window fix and P3-8, which already need an `editor_service.py` edit.
    - After the fix, remove the xfail marker.
  - Under 20 CPU burners on 16 logical CPUs (oversubscription), the coordinator test failed once in 1,000 runs after the fix, at line 1118. The sibling was `timed_out / candidate_deadline_exceeded`: event-loop starvation pushed it past its 4.5 s test work deadline.
    - This path is separate from the store race. It is a test-host speed assumption, not a production defect.
    - It could, in principle, also produce the CI assertion at line 1115. The CI log does not include the sibling's state, so that CI instance is attributed to the store race by mechanism and reproduction, not by direct observation.
    - With 16 burners it did not recur in 200 runs. Before the fix, one run under 20 burners also hit the 1.0 s `started` wait. Neither bound was changed.
  - A new out-of-scope flake appeared in full-suite run 1: `tests/unit/test_correction_jobs_api.py::test_api_request_deadline_cancels_slow_async_body` asserted `elapsed < 0.15` and measured 0.318 s, although the status was the expected 408. It passed 100 of 100 times in isolation and in full run 2. It is a wall-clock assertion, not yet root-caused, and needs its own task.
  - Linux CPU CI for this change set: `not_run` (not pushed).

### Configuration audit

No operational value was added or changed. The store fix changes an internal comparison, the proposed editor fix reuses the configured `end_to_end_deadline_seconds`, and the tests add only test-only literals.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Store rollback check compares a read with the high-water floor captured before the read | None; internal integrity invariant, no value | Existing rollback detection remains | None | `test_read_snapshot_older_than_a_concurrent_commit_is_not_a_rollback` (fails before the fix); `test_same_inode_same_instance_snapshot_rollback_is_rejected`; `test_concurrent_commits_may_observe_own_generations_out_of_order` | safety-bound |
| Editor `/v1/edit` remaining budget (proposed clamp, **not applied**) | `editor.local.service.request_deadline_seconds` + `worker_startup_timeout_seconds` (existing `EditorServiceConfig.end_to_end_deadline_seconds`) | Existing `EditorServiceConfig` bounds | All editor profiles, unchanged | `test_asgi_same_tick_deadline_rounding_is_not_an_invalid_request` (strict xfail until the fix) | defect (open; awaits PM) |
| Rounding-reading search range `2_043_000..2_048_000` ms, and 5 s waits in the new tests | None | None | None | Not applicable | test-only |

Literal scan: `git diff -U0 -- src/ | grep -E '^\+' | grep -E '[0-9]|"[^"]+"'` returns only `self._observe_generation(int(row[2]), floor=floor)`, the existing row index. No new runtime literal was added.

## Handoff

- **Current status:** `REVIEWING` for the store race fix. `BLOCKED` on a PM decision for the editor deadline-rounding defect.
- **What was already done:**
  - Both CI flakes were root-caused with deterministic reproductions (see Completion report).
  - Flake 1 is fixed in `correction_jobs.py`, which is outside every hash scope, and has a regression test.
  - Flake 2 is pinned by a strict-xfail regression test, and its one-line fix is proposed.
  - Full gates are green on Windows. All scratch artifacts are under `.tmp/r2flaky/`, which is ignored, and no CPU burner or test process is left running.
- **What the next agent must do:**
  - The PM decides whether to apply the `editor_service.py` clamp now or batch it with P2-A and P3-8. When it is applied: remove the xfail marker, then re-qualify the SDXL service concurrency, FLUX service concurrency and HTTP, and Qwen-Image-2.1 evidence that hashes `editor_service.py`.
  - Independent QA of the store fix.
  - Open a task for the new `test_api_request_deadline_cancels_slow_async_body` wall-clock flake.
  - Then WP7.
- **What must not be repeated:**
  - Rerunning either CI test until green.
  - Emulating the Windows clock with `base + (monotonic() - origin)`. That preserves resolution but not the float representation, so it cannot reproduce flake 2; emulate `ms * 1_000_000 / 1e9` instead.
  - Pinning or offsetting the loop clock inside the FLUX test to make it pass, because that would hide the production defect.
  - Raising the coordinator test's 1.0 s or 5.0 s bounds without a derived bound.

## Independent QA (agent review under user delegation, Claude Opus 5.5)

- **First review: APPROVE WITH FIXES.**
  - The store fix is correct.
  - P1-A and P1-B: the same race exists in the Gemini ledger and the knowledge store.
  - Four P3 items.
- **Re-check after the follow-up below: APPROVE.**
  - Old code failed 30 of 30; fixed code passed 200 of 200, and 100 of 100 under 16 burners.
  - Lock ordering is unchanged.
  - Gates are green: 2,984 passed, 17 skipped, 1 xfailed, 85.68%.
  - No evidence-hashed file changed.
  - The remaining P3-a (xfail control request) and P3-b (process-wide `sqlite3.connect` patch in a test) are tracked in `tasks/STATUS.md`.

## Follow-up: sibling store races (P1-A, P1-B, P3-1..P3-4)

Delegated implementer: Claude Code, Claude Opus 5.5 (`opus`), definition `opus-implementer-high` adopted by reading it (the host does not enforce effort per call). Difficulty hard, effort high, skills `config-audit` and `handoff-report`. Windows 11, Python 3.12.10, project `.venv`, TEMP and TMP under `<root>/.tmp`. Source: independent Opus QA findings on the store race fix. Nothing is committed or pushed.

### Work completed

- **P1-A, `src/image_correction/gemini_call_ledger.py`:**
  - `_validate_open_database` now captures the floor (`_generation_floor()`) before the meta SELECT.
  - `_observe_generation(generation, *, floor)` rejects only `generation < floor` and raises the high-water mark with `max`, mirroring `CorrectionJobStore`.
- **P1-B, `src/image_correction/knowledge_store.py`:**
  - `_validate_database_binding` now reads `_max_seen_generation` under `_identity_lock` before the schema and identity SELECTs.
  - The `opening or baseline is None` branch compares against that floor. The per-connection baseline branch is unchanged: only the owning thread writes a connection's baseline.
  - A new docstring states the invariant and the limitation.
- **P3-1 (document only):** the generation-reuse limitation is now in the docstrings of all three checks (`CorrectionJobStore._observe_generation`, `GeminiCallLedger._observe_generation`, `KnowledgeStore._validate_database_binding`) and in `implementation-notes.md`. No per-commit token was implemented.
- **P3-2 and P3-3, `tests/unit/test_editor_service.py`:**
  - Added the test-local `_SameTickDeadlineRoundingError`. It is raised only when the response is exactly 422 with error code `invalid_request`. The marker keeps `strict=True` and now sets `raises=_SameTickDeadlineRoundingError`. Any other outcome goes through `assert response.status_code == 200, response.text`.
  - The clock freeze is now `monkeypatch.setattr(asyncio.get_running_loop(), "time", lambda: reading)` inside the request coroutine, replacing the process-wide `BaseEventLoop.time` patch.
  - `editor_service.py` is unchanged.
- **P3-4, `implementation-notes.md`:**
  - New top entry "2026-09-25: R2 sibling store generation races" covers what changed in all three stores, why it is sound, the impact before the fix, the limitation and the xfail hardening.
  - A clearly marked "**Correction (2026-09-25):**" paragraph was inserted after the 2026-09-20 decision paragraph. The original text is not rewritten.
- **New regression tests:**
  - `tests/unit/test_gemini_call_ledger.py::test_claim_validation_older_than_a_concurrent_commit_is_not_a_rollback`:
    - It runs the public `claim_transport_attempt` in a thread and pauses inside its second `_observe_generation` call. That is the post-COMMIT validation, after `dispatch_started` is durable.
    - While it is paused, another thread's `reserve` commits and records a newer generation.
    - It asserts the claim returns `True`, `attempts_used == 1` and `used == 2`.
    - Pausing uses thread-local marking and Events. Every wait and join has a 5 s bound.
  - `tests/unit/test_knowledge_store.py::test_opening_read_older_than_a_concurrent_commit_does_not_poison_store`:
    - A test-only `_IdentityReadPausingConnection` proxy is returned from a patched `sqlite3.connect`, only to the thread named `knowledge-reader`. It pauses after the opening identity SELECT has fetched its rows and before the rollback check.
    - While it is paused, the main thread's `create_version` commits and records a newer generation.
    - It asserts the reader returns the first record and the store is not poisoned (`list_current` returns both records). All waits have a 5 s bound.

### Sweep of `src/` for read-then-compare generation patterns

| Site | Verdict |
|---|---|
| `correction_jobs.py` `_validate_open_database` / `_observe_generation` | Fixed earlier in this change set (floor captured before the read); docstring now records P3-1. |
| `correction_jobs.py` `_record_committed_generation` | Safe: post-COMMIT `max`, no comparison. |
| `gemini_call_ledger.py` `_validate_open_database` / `_observe_generation` | **Was racy (P1-A); fixed.** |
| `gemini_call_ledger.py` `_record_committed_generation` | Safe: post-COMMIT `max`, no comparison. |
| `knowledge_store.py` `_validate_database_binding`, `opening or baseline is None` branch | **Was racy (P1-B); fixed.** |
| `knowledge_store.py` `_validate_database_binding`, per-connection baseline branch | Safe: a connection's reads are monotonic, and only its owning thread (sqlite3 `check_same_thread`) writes its baseline. |
| `knowledge_store.py` `_initialize` (`_max_seen_generation = commit_generation`) | Safe: runs in the constructor before any other thread can use the instance. |
| `concurrency.py` `max_active_batches` / `max_batch_size` high-water counters | Not applicable: in-memory statistics under one condition lock; no durable read. |
| `editor_*`, `sam3_*` worker `generation` | Not applicable: process-generation equality checks on a private pipe, not snapshot comparisons. |
| `reference_retrieval.py` SQLite | Not applicable: no generation or high-water state. |

### Result and evidence (all unit/mock_contract, Windows only)

- **Old code fails deterministically:**
  - Scratch copy `.tmp/r2sibling/old/src`: the current package with `gemini_call_ledger.py` and `knowledge_store.py` restored from `HEAD`. It was loaded through `-o pythonpath=...`, and a scratch plugin header confirmed which package loaded.
  - Ledger test: 200 of 200 failed with `GeminiCallLedgerError('Gemini call ledger generation moved backwards')`.
  - Knowledge test: 200 of 200 failed with `KnowledgeStoreError('knowledge database commit generation rolled back')`.
  - P1-A impact on the old code, via a scratch script using the same hooks:
    - The claim raised.
    - `attempts_used` was 1.
    - A second `claim_transport_attempt(max_attempts=2)` returned `False`.
    - So the attempt was consumed durably without a dispatch and could not be retried.
- **Fixed code, 200 repeats each** (scratch `-p` plugin that parametrizes a repeat index; final code): `600 passed, 200 xfailed in 33.62s`. These are the ledger, knowledge and correction-store regressions, plus the editor strict xfail.
- **Editor xfail, 200 repeats per variant:**
  - Current code: 200 xfailed with the exact 422 `invalid_request`.
  - Scratch copy with `timeout_seconds=min(remaining, service.config.end_to_end_deadline_seconds)`: 200 of 200 `[XPASS(strict)]` failures.
  - Scratch copy with the clamp plus a `RuntimeError` after the edit: 200 of 200 failed with `AssertionError` on `runtime_failed`, not xfail. So `raises=` makes any other failure fail loudly.
- **Module suites:** `test_gemini_call_ledger.py`, `test_knowledge_store.py` and `test_correction_jobs.py` together: 91 passed, 4 skipped.
- **Gates:**
  - `ruff check src tests scripts`: all checks passed. The first run flagged N818 on the exception name, which was renamed to `...Error`.
  - `ruff format --check src tests scripts`: 273 files already formatted.
  - `flake8 src tests`: passed.
  - `python -m mypy`: no issues in 124 source files.
  - `python -m compileall -q src tests`: passed.
  - `cmp AGENTS.md CLAUDE.md`: identical.
  - Full `pytest -q --cov=image_correction --cov-fail-under=85`: 2,984 passed, 17 skipped, 1 xfailed, 1 warning (a third-party Starlette deprecation) in 201.36 s, with 85.68% coverage.
- **Hygiene:**
  - Every changed file has 0 CR bytes.
  - The `runs/` count (160) and the `models/editors/` count (4) are unchanged.
  - `.tmp/r2sibling/` (scratch package copies, the repeat plugin and logs) was deleted.
  - No project Python process is left running.
- GPU live, cloud live, replay, quality and performance: `not_run`, because none apply. Linux CPU CI: `not_run` (not pushed).

### Important changes and reasons

- The knowledge store floor is read under `_identity_lock` just before the SELECTs. The baseline is still read after them, because only the owning thread changes it.
  - Rejected alternative: holding `_identity_lock` across the SQLite read. It would serialize all store I/O and still compare a snapshot with a later observation.
- The ledger regression pauses on the post-COMMIT validation, not the connection-open validation, because the post-COMMIT path is where the durable `dispatch_started` claim is lost. It drives the public async API instead of private sync methods.
- The knowledge regression intercepts at the connection level (a proxy returned by a patched `sqlite3.connect`), not with a lock-call counter. The fix adds one lock acquisition, so a counter would pause at different points in the old and new code.

### Problems, risks and remaining work

- **P3-1 remains a known limitation.** Generation reuse can hide a lost commit if the file is restored to a generation that is not below the floor (for example one back, during a concurrent commit or observation), and later writes reach that number again. This existed before the change. It needs a per-commit token (for example a random commit nonce stored with the generation and compared on read), which is PM scope.
- The editor deadline-rounding defect is still open and still awaits the PM decision on `editor_service.py`, as recorded above.
- `docs/note/README.md` and `docs/note/N034-external-images-edit-data-boundary.md` appeared modified or untracked during this task. They were not touched here and are presumably WP7 work by another agent.
- A first attempt to append this section with a Bash heredoc failed on nested quoting before writing anything. This is the known "generated patch scripts" lesson; the section was then written with the Edit tool.

### Configuration audit

No operational value was added or changed. The runtime changes alter only when an internal integrity invariant reads its comparison basis.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Gemini ledger rollback check compares a read with the high-water floor captured before the read | None; storage-protocol integrity invariant, no value | Existing rollback detection is kept | None | `test_claim_validation_older_than_a_concurrent_commit_is_not_a_rollback` (200/200 fail before the fix); `test_same_inode_same_instance_ledger_snapshot_rollback_is_rejected`; `test_concurrent_commits_may_record_own_generations_out_of_order` | safety-bound |
| Knowledge store opening rollback check compares a read with the floor captured before the identity read | None; storage-protocol integrity invariant, no value | Existing rollback and poison behavior is kept | None | `test_opening_read_older_than_a_concurrent_commit_does_not_poison_store` (200/200 fail before the fix); `test_store_rejects_same_inode_same_instance_snapshot_rollback`; `test_store_accepts_monotonic_generation_from_concurrent_instances` | safety-bound |
| Generation-reuse limitation (P3-1), documentation only | None | Not applicable | None | Not applicable; documented in three docstrings and `implementation-notes.md` | safety-bound |
| 5 s Event/join bounds, the `gemini-claimer`/`knowledge-reader` thread names and the 422 `invalid_request` signature in tests | None | None | None | Not applicable | test-only |

Literal scan: `git diff -U0` on `gemini_call_ledger.py` and `knowledge_store.py`, keeping added non-comment lines that contain a digit or a quoted string, returns only `self._observe_generation(int(row[2]), floor=floor)`, the existing row index. No new runtime literal was added.

### Handoff

- **Current status:** `REVIEWING` for P1-A, P1-B and P3-2..P3-4. P3-1 is documented and open as a design limitation. The editor rounding defect is still `BLOCKED` on the PM decision.
- **What was already done:**
  - Both sibling races are fixed with the same floor-before-read rule as `CorrectionJobStore`.
  - Each fix has a deterministic regression test. Each test failed 200 of 200 on the old code and passes 200 of 200 on the fixed code.
  - The editor strict xfail is narrowed to the exact 422 `invalid_request` signature and to the running loop only. It was re-verified: xfail on current code, XPASS(strict) with the clamp, and a loud failure on any other error.
  - The `src/` sweep is complete; see the table above.
  - All gates are green on Windows. Scratch is deleted and no processes are left.
- **What the next agent must do:**
  - Independent QA of the two store fixes and the tests.
  - The PM records P3-1 (per-commit token) as a tracked item in `tasks/STATUS.md` if wanted, and updates `STATUS.md`, `LESSONS_LEARNED.md` and `PROJECT_CONTEXT.md`, which this task did not touch.
  - Linux CPU CI on push.
  - The PM's pending decision on the `editor_service.py` clamp; remove the xfail marker when it lands.
- **What must not be repeated:**
  - Rerunning store tests until green.
  - Holding the identity or generation lock across SQLite I/O as a race fix.
  - Hooking lock-acquisition counts to pause a reader, because the fix changes the count.
  - Patching `BaseEventLoop.time` process-wide.
  - Applying the clamp to `editor_service.py` without PM approval.
- **Lessons learned (for the PM to consider):**
  - Symptom: the same read-then-compare race existed in three stores that had been written from one design, and the first fix covered only the store the flake exposed.
  - Root cause: the pattern was copied without a shared helper, and the fix was scoped to the failing test's store.
  - Prevention: when fixing a concurrency defect in a pattern, grep every sibling implementation of that pattern in the same change set and give each one its own regression test.

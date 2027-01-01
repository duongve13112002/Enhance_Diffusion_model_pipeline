> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 Decision-62 Task: Deterministic Timing Tests

## Task brief

- **Task name:** R2 decision-62 flaky tests.
- **Responsible role:** Developer (QA-oriented test hardening).
- **Task difficulty and assigned model:** medium-hard. Host: Codex through the Claude Code `codex` plugin (`task --write`), model `gpt-6-sol`. This is a Codex pilot task under user decisions 65, 68 and 74. Claude runs an independent Opus QA and re-runs every gate afterwards.
- **Reasoning effort and reason:** `high`. The work is concurrency reasoning, and each fix must be proven not to mask a real race.
- **Preloaded skills:** none (Codex host). The handoff must still follow the sections of this template.
- **Objective:** make the timing-sensitive tests below deterministic. Use events, barriers, conditions or injected clocks instead of wall-clock sleeps and tight timeouts, while keeping each test's ability to detect the defect it guards.
- **Current status:** the tests pass alone but fail intermittently in full-suite runs under load (CI and local).
- **What was already done:** the flakes are recorded in `tasks/STATUS.md` decision 62, WP12-B2b QA P3-8 and WP12-B2c QA P3-6. No fix has been attempted.
- **Scope and affected files:**
  - `tests/unit/test_managed_embeddings.py`
  - `tests/unit/test_editor_process.py`
  - `tests/unit/test_gemini_smoke.py`
  - `tests/unit/test_sam3_process.py::test_transient_child_releases_allocation_and_next_batch_starts_clean_generation`
  - `tests/unit/test_knowledge_index.py::test_close_cancels_build_and_drains_embedding_within_configured_bound`
  - `tests/unit/test_qwen_requirement_provider.py::test_planner_deadline_cancels_qwen_and_exits_context_before_returning`. It failed once with `exited.is_set()` false and `cleanup_timeout_seconds=0.002`.
  - First find which tests in the first three files are wall-clock sensitive, and change only those.
- **Expected output:**
  - Test-file edits in this worktree.
  - The completed "Completion report", "Configuration audit" and "Handoff" sections of this file.
  - For each changed test, a mutation proof: remove or break the guarded behaviour in a temporary copy, and show that the test fails.
- **Acceptance criteria:**
  - Each changed test passes 20 of 20 consecutive runs alone.
  - The six files pass together 5 of 5 times with `-p no:randomly` if that plugin is installed.
  - Each mutation proof fails as expected.
  - No production source file changes. If a flake is caused by a real product race, stop and report it with evidence instead of patching `src/`.
- **Constraints and security cautions:**
  - Do not edit anything under `src/`, `configs/`, `scripts/`, `contracts/` or `prompts/`. Source files are evidence-hashed, and any edit makes bound live evidence stale.
  - Do not touch `.secrets/`; access is denied to the sandbox anyway.
  - Keep every temporary file under this worktree's `.tmp/`. Before every Python command, set `TMP` and `TEMP` to this worktree's `.tmp/codex-tmp`. `pytest` already uses `--basetemp=.tmp/pytest` from `pyproject.toml`.
  - Use only the main project interpreter `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`. Never install packages; there is no network.
  - CPU only. No model downloads, no GPU, no live services.
  - Do not run `git commit`, `git push` or any history change.
  - Mutation proofs use temporary copies under `.tmp/`, never edits left in tracked files.
  - Do not widen a timeout as the fix. A larger bound is acceptable only when the test also uses a synchronization point, so the bound becomes a hang guard instead of a race window.
- **What must not be repeated:** do not re-run the full 4,500-test suite (Claude runs it afterwards). Do not re-investigate the evidence-hash or FLUX work.

### Configuration impact

None. The task changes test files only. Test-local timeouts and bounds are test-only literals and must be classified as such in the audit. No runtime model, provider, path, device, resource, concurrency, timeout or lifecycle setting changes. If a fix appears to need a runtime setting change, stop and report it.

## Completion report

- **Work completed:** Five scoped test files contain the deterministic timing edits from the earlier worktree. The SAM test remains unchanged: its success path uses child ready/result frames and checks cleanup after each batch, without an elapsed-time assertion or sleep. No production source, configuration, contract, prompt, or script was changed.
- **Result and evidence:** The 14 previously changed non-child tests passed 20/20 consecutive isolated pytest processes each in the earlier worktree and 14/14 in one confirmation on this main checkout at `ac2ada1`. The two changed editor tests and unchanged SAM test each passed 20/20 separate processes here. The six target files passed 5/5 grouped runs with `-p no:randomly`; every run had 182 passed and 2 skipped because directory symlinks are unavailable on this Windows host. Ruff check, Ruff format check, and `git diff --check` passed on the scoped test files. The earlier 15 and current 3 copied-source mutants failed their selected guards with import origin verified. These are CPU fixture/contract results, not live model inference.
- **Important changes and reasons:** Managed-embedding tests wait for admitted requests, backend entry, and worker teardown instead of short sleeps. The device-slot test verifies original worker ownership during blocked cleanup. Gemini overlap uses a logical monotonic clock and provider-entry barrier. Knowledge close coordinates cancellation cleanup with events. Qwen waits for client entry and checks context exit. Editor hang uses the post-readiness request budget; RAM watchdog checks startup classification without elapsed time.
- **Problems, risks and remaining work:** The earlier worktree lacked a local `.venv`, so its first six-file attempt had 51 passes and 14 child-launch failures. This checkout has the required local environment and the editor/SAM gates are complete. The SAM fixture retains its existing finite 8 s request budget; no real wall-clock assertion or sleep was found in the selected test, and 20/20 repetitions passed. Two knowledge symlink cases remain skipped on this host. No product race was demonstrated. The full suite, independent PM QA, live inference, commit, and push were not run here, as instructed.

### Review fixes

The independent read-only Sol review at `.tmp/codex-reviews/d62-sol-review.txt` found five weakened guards. The follow-up changed only the three affected test files:

1. **Device slot after backend-close interval:** `test_blocking_backend_close_retains_device_slot_before_reuse` now waits for a bounded event-loop timer covering the configured 0.02 s interval after physical close starts. It then asserts that slot 0 still maps to the original worker before releasing cleanup. Idle cleanup does not call the service-level backend-close timeout, so the timer establishes elapsed time for this ownership test without claiming to observe a runtime timeout callback. A copied-source mutant that removes slot ownership at that interval fails the worker-identity assertion.
2. **Repeated cancellation after backend-close interval:** `test_repeated_close_cancellation_still_joins_blocking_backend_cleanup` waits for a bounded event-loop timer covering 0.02 s after the second cancellation while backend cleanup remains blocked. Cancellation can bypass `asyncio.wait_for`'s timeout callback; the timer establishes elapsed time without a sleep. A copied-source mutant that returns from worker cancellation without joining cleanup fails `assert not close_task.done()`.
3. **Knowledge close bound:** the test measures from close-task creation through return and requires at most the configured 1.0 s plus 0.5 s fixed scheduler slack. A copied-source 1.6 s late-return mutant fails this elapsed bound.
4. **Planner deadline:** the test measures from plan-task creation through return and requires at most the configured 0.5 s plus 0.25 s fixed scheduler/result-assembly slack. A copied-source 0.8 s late-return mutant fails this elapsed bound.
5. **Finite test-side waits:** the two managed pending-request waits and the knowledge embedding-start wait now use `asyncio.wait_for(..., timeout=5.0)` so failure of the expected signal or timeout terminates the test.

Each of the six distinct changed tests passed **20/20 separate pytest processes** after these fixes. The six decision-62 files passed **3/3 grouped runs**, each with **182 passed and 2 Windows symlink skips**. All four copied-source mutant runs had exactly one expected guard failure and one passing import-origin check; logs are under `.tmp/d62-review-mutants/<mutant>/result.log`. The repeat log is `.tmp/d62-review-mutants/repeat-gates.log`. Ruff check, Ruff format check and `git diff --check` passed for the three follow-up test files. Commands used the project `.venv`, `-p no:randomly`, `-p no:cacheprovider`, and set `TMP` and `TEMP` to `.tmp/codex-tmp` before every Python invocation. No production source, configuration, script, contract or prompt file was edited; copied source and proof scripts stayed under ignored `.tmp/`.

### Repeat runs and mutation proofs

| Changed test or group | Isolated repeats | Copied-source mutation rejected |
|---|---:|---|
| Managed: compatible microbatch and idle unload | 20/20 earlier | Batch request metric forced to zero: failed at batch-count assertion. |
| Managed: two-device overlap and unload | 20/20 earlier | One-worker cap and disabled idle exit: each failed at overlap or unload guard. |
| Managed: overload and cancellation | 20/20 earlier | Capacity rejection removed: failed before inspecting exploding input. |
| Managed: close deadline fails pending work | 20/20 earlier | Close-timeout failure changed to cancellation: failed at required error code. |
| Managed: timed-out call retains device | 20/20 earlier | Backend-operation drain removed: failed because backend closed before release. |
| Managed: queued request times out | 20/20 earlier | Deadline failure changed to cancellation: failed at required error code. |
| Managed: close timeout retains backend | 20/20 earlier | Cancelled backend-operation drain removed: failed because backend closed before release. |
| Managed: repeated close cancellation joins cleanup | 20/20 earlier | Backend-close join returned early: failed while cleanup was blocked. |
| Managed: idle cleanup failure poisons service | 20/20 earlier | Cleanup error recording removed: failed at missing error code. |
| Managed: backend close retains device slot | 20/20 earlier | Backend-close join returned early: failed because original worker was no longer owned. |
| Managed: startup deadline skips inference | 20/20 earlier | Deadline failure changed to cancellation: failed at required error code. |
| Gemini: two-call overlap qualification | 20/20 earlier | Provider end timestamp collapsed to start: failed because overlap evidence was absent. |
| Knowledge: close cancels index build | 20/20 earlier | Build-task cancellation removed: failed waiting for cancellation cleanup. |
| Qwen: deadline exits client context | 20/20 earlier | Async exit-stack cleanup removed: failed because context exit was not observed. |
| Editor: hang recovery | 20/20 here | Skipping failed-batch `_stop` left the child alive and unreaped; import-origin check passed. |
| Editor: RAM watchdog during startup | 20/20 here | Changing watchdog exit reason to `runtime_failed` failed the required `resource_limited` snapshot; import-origin check passed. |
| SAM: transient child generation/reaping (unchanged) | 20/20 here | Skipping successful-batch `_stop` left the child alive and unreaped; import-origin check passed. |

The 14 earlier changed tests also passed together 14/14 once in this checkout. Earlier mutation evidence was kept under the prior worktree `.tmp/d62-mutants/`; its 15 valid mutants each had one expected failure and one passing copied-package import-origin check. Two initial mutants were strengthened and rerun before counting. Current logs are under ignored `.tmp/d62-final/`; each of the three new mutants had one expected test failure and one passing copied-package import-origin check. The current mutation runs used `-o pythonpath=.tmp/d62-final/mutant/src`. Every Python command set `TMP` and `TEMP` to `.tmp/codex-tmp` first and used `.venv/Scripts/python.exe`.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Managed embedding test request/close/idle deadlines, 0.02 s post-close event-loop interval and 5 s event/state hang guards | None: test settings only | `ManagedEmbeddingSettings` validation; affected close and slot tests passed 20/20 in review reruns | `tests/unit/test_managed_embeddings.py::settings` | Non-default 0.5/5.0 s request and 0.02 s backend close; copied-source early slot release and early cancel-return mutants failed | test-only |
| Editor 0.5 s post-readiness hang budget and watchdog check | None: test fixture only | `EditorProcessConfig` validation; both changed child tests passed 20/20 | `tests/unit/test_editor_process.py::FixtureProcess` | Non-default 0.5 s request; cleanup and watchdog exit-reason mutants failed | test-only |
| Gemini logical ticks and 10 s provider-entry hang guard | None: test-injected clock only | 20/20 earlier and 1/1 here; overlap mutant failed | `tests/unit/test_gemini_smoke.py::BarrierInteractions` | End-time collapse removed overlap and failed | test-only |
| Knowledge close 1.0 s bound, 0.5 s fixed elapsed-check slack and event-controlled cleanup | None: local test runtime override only | Runtime fixture validation; affected test passed 20/20 in review reruns | `tests/unit/test_knowledge_index.py::_production_runtime` | Copied-source 1.6 s late return failed elapsed check; earlier build-cancellation mutant failed | test-only |
| Qwen planner 0.5 s deadline, 0.2 s cleanup reserve, 0.25 s fixed elapsed-check slack and 5 s entry guard | None: local test constructor only | Constructor validation; affected test passed 20/20 in review reruns | `tests/unit/test_qwen_requirement_provider.py` | Copied-source 0.8 s late return failed elapsed check; earlier exit-stack mutant failed | test-only |
| Existing SAM 8 s request budget and ready/result protocol | None: unchanged test fixture only | `Sam3ProcessConfig` validation; 20/20 here | `tests/unit/test_sam3_process.py::FixtureAdapter` | Successful-cleanup mutant failed child ownership assertion; no setting changed | test-only |

## Handoff

- **Current status:** Local D62 verification complete in the main checkout on `ac2ada1`; independent PM QA and larger project gates remain with the PM.
- **What was already done:** Five scoped test files were edited in the earlier worktree. Fourteen non-child changed tests passed 20/20 individually there and 14/14 again here. Both changed editor tests and the unchanged SAM test passed 20/20 here; three new copied-source mutants failed with import origin verified. All six target files passed 5/5 with 182 passed and 2 Windows symlink skips each time. Ruff check, Ruff format check, and `git diff --check` passed. The SAM test needs no edit because ready/result events already synchronize its success path.
- **What the next agent must do:** Review the scoped test diff and this report, then run independent QA and the project gates owned by the PM. Keep the two symlink skips distinct from passes. Decide Git delivery outside this no-commit/no-push task.
- **What must not be repeated:** Do not repeat the old worktree `.venv` diagnosis or mutate tracked source. Do not weaken retention, overlap, cancellation, or process-reaping assertions. Do not infer live model behavior from these CPU fixture tests.

### Review fixes

- **Current status:** All five independent Sol review findings are addressed. Six changed tests passed 20/20 separate processes each, and the six files passed 3/3 grouped runs at 182 passed and 2 Windows symlink skips per run.
- **What was already done:** Deadline interval events and worker identity restore the managed cleanup guards; the knowledge and Qwen tests restore elapsed bounds with fixed slack; all three identified unbounded waits now have 5 s test-side guards. Four copied-source mutants failed their intended assertions with import origin confirmed. Mutation and repeat logs are under `.tmp/d62-review-mutants/`.
- **What the next agent must do:** Review this narrow follow-up diff and decide any broader PM-owned gates or Git delivery outside this no-commit/no-push task. Treat the two symlink skips and unrun live/full-suite work separately from passes.
- **What must not be repeated:** Do not use an early `done()` check before the configured interval, treat a 5 s outer hang guard as the 1.0/0.5 s runtime bound, or run the full suite for this scoped review fix.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Delta Review: R3-INT Attempt 2 (Windows Handle Ownership)

**Reviewer:** Gemini (Independent Cross-Family Delta Reviewer)  
**Author / Model Under Review:** GPT-6.1 Sol (Integration Developer, Tier 2)  
**Target:** R3 Integration Attempt 2 — Fixes for 22 Windows `WinError 32` teardown errors in [`tests/unit/test_embedding_server.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_embedding_server.py), [`tests/unit/test_knowledge_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_knowledge_api.py), [`tests/unit/test_knowledge_store.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_knowledge_store.py), [`tests/unit/test_correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_correction_jobs.py), and new regression suite [`tests/unit/test_r3_handle_ownership.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_r3_handle_ownership.py).  
**Baseline Commits:** `594149a`, `6a2273e`.  
**Review Scope:** In-workspace verification of [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/TASK_AND_REPORT.md), [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/diff.patch), and post-change files under `files/`. No shell commands executed; no external paths accessed.

---

## 1. Executive Summary & Audit Assessment

In Attempt 1, R3 integration ran into 22 Windows `WinError 32` (`PermissionError`) teardown errors during strict R3-RESID cleanup (`_remove_project_tmp` / `shutil.rmtree` on the test temporary directory):
- **10 SQLite files** held open by raw test connections in `test_knowledge_store.py` (8 tests) and `test_knowledge_api.py` (2 tests).
- **10 SQLite files** held open by raw test connections in `test_correction_jobs.py` (10 tests).
- **2 GPU lease lock files** (`gpu-0.lock`, `gpu-1.lock`) intentionally stranded by synthetic failed-unload tests in `test_embedding_server.py`.

In Attempt 2, GPT-6.1 Sol repaired these 22 teardown failures by:
1. Wrapping all 45 raw test-owned SQLite connections with `contextlib.closing(sqlite3.connect(...)) as connection, connection:` to guarantee that connection handle closure accompanies transaction commit/rollback.
2. Introducing an opt-in fixture `stranded_lease_owner` in `test_embedding_server.py` that intercepts `GpuLeaseManager._try`, captures test-acquired synthetic leases, and explicitly releases them in fixture teardown *after* the test assertions have verified the fail-closed stranded state, but *before* `project_tmp` teardown deletes the filesystem tree.
3. Adding a new dedicated regression test module `test_r3_handle_ownership.py` proving that leaked SQLite and lease handles still fail strict Windows deletion with exact `WinError 32`, and verify cleanup upon handle release.

The implementation was examined against the six bug classes specified for this adversarial review. **Zero P0–P2 blocking defects were identified.** All 22 original teardown failures are resolved by their legitimate test owners; strict teardown is completely intact; no production code was modified; no assertions were weakened or bypassed; and the new regression tests are sensitive and non-tautological.

---

## 2. Adversarial Bug Class Audit

### Bug Class 1: Handle Ownership and Lifecycle Closure
- **Requirement:** Each handle must be closed by its real owner or released in that test's own teardown.
- **Audit Findings:**
  - **SQLite Handles (45 sites):** In Python, `sqlite3.Connection.__exit__` only performs `commit` or `rollback`; it does *not* close the underlying file handle (`sqlite3.Connection.close()`). The author wrapped each raw connection site with `closing(sqlite3.connect(...)) as connection, connection:`. Because context manager `__exit__` execution is LIFO (reverse of `__enter__`), `connection.__exit__` executes first (preserving transaction commit/rollback semantics on normal and exceptional exits), followed immediately by `closing.__exit__` which executes `connection.close()`. In helper functions such as `_copy_knowledge_database` and `_backup`, nested `closing(...)` ensures that if opening the second database fails, the first database connection is closed safely.
  - **GPU Lease Handles (2 sites):** In `test_embedding_server.py`, the two tests (`test_failed_unload_strands_the_lease_and_marks_the_service_unhealthy` and `test_stranded_factory_refuses_a_cuda_load_at_once`) test synthetic unload failure where production fail-closed behavior intentionally retains the lease. The author introduced the test-scoped `stranded_lease_owner` fixture. It records leases acquired via `GpuLeaseManager._try`. The test asserts that the lease remains held throughout service execution. In `stranded_lease_owner`'s `finally:` block, `lease.release()` is called. Because `stranded_lease_owner` requests `project_tmp`, pytest fixture teardown ordering guarantees that `stranded_lease_owner` tears down *before* `project_tmp` tears down.
  - **Result:** Fully compliant. All handles are closed by their real test-level owners.

### Bug Class 2: Strict Teardown Integrity (No Weakening, Bypasses, or Smells)
- **Requirement:** No change weakens strict teardown, adds blanket retries, sleeps, swallowed errors, or `gc.collect()` hiding a reachable handle.
- **Audit Findings:**
  - `tests/conftest.py` is byte-identical to baseline `6a2273e` (verified via `summary.json:strict_conftest_unchanged: true` and diff audit). `_remove_project_tmp` and `_project_tmp_scope` were not modified.
  - No `shutil.rmtree(..., ignore_errors=True)` or custom error handlers were introduced.
  - No `gc.collect()` was added anywhere in the patch.
  - No retry loops, timeouts, or artificial `time.sleep()` calls were added to await file unlock.
  - `contextlib.closing` does not suppress exceptions; any operational exception propagates directly out of the test block.
  - **Result:** Fully compliant. Teardown remains strict, fail-closed, and unweakened.

### Bug Class 3: Production Source Scope Isolation
- **Requirement:** No production source code changed.
- **Audit Findings:**
  - Inspection of [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/diff.patch) confirms that zero files under `src/` were touched.
  - Production `knowledge_store.py`, `correction_jobs.py`, and `gpu_lease.py` were verified unchanged from baseline.
  - The delta is 100% test-only and report/documentation-only.
  - **Result:** Fully compliant.

### Bug Class 4: Test Assertion Integrity and State Observation
- **Requirement:** No test lost an assertion, became vacuous, or stopped observing the stranded or failure state it checked before releasing it.
- **Audit Findings:**
  - In `test_failed_unload_strands_the_lease_and_marks_the_service_unhealthy`: All assertions verifying that the lease remains held (`held_gpu_ids == [0]`), that `/health` returns 503 `gpu_lease_stranded`, and that subsequent load requests are rejected with 503 remain completely unchanged and execute while the lease is still actively locked.
  - In `test_stranded_factory_refuses_a_cuda_load_at_once`: Assertions verifying `GpuLeaseStrandedError` and `held_gpu_ids == [1]` remain completely intact and execute while the lease is locked.
  - In all 45 SQLite tests: All schema migration assertions, transaction rollback verifications, `IntegrityError` tests, and row count checks are identical.
  - **Result:** Fully compliant. Zero assertions were dropped or made vacuous.

### Bug Class 5: Regression Test Sensitivity and Non-Tautology
- **Requirement:** Leak regressions in [`tests/unit/test_r3_handle_ownership.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_r3_handle_ownership.py) would really fail if a handle leaked and are not tautological.
- **Audit Findings:**
  - The test directly exercises `_project_tmp_scope(project_root, ...)` with an intentionally unclosed `sqlite3.Connection` or unreleased `GpuLease`.
  - When `_project_tmp_scope` exits, `_remove_project_tmp` attempts `shutil.rmtree(path)`. On Windows, the open file handle causes `os.unlink` to raise `PermissionError` with `winerror == 32`.
  - The test specifically catches `PermissionError` and asserts:
    1. `assert caught.value.winerror == 32`
    2. `assert path is not None and path.exists()`
  - If teardown were weakened (e.g., `ignore_errors=True`), `_remove_project_tmp` would succeed, `pytest.raises(PermissionError)` would fail (`DID NOT RAISE`), and the test would fail.
  - If SQLite closed automatically on transaction exit, the directory would be unlinked, and the test would fail.
  - In `finally:`, the test closes the handle, invokes `_remove_project_tmp(path)`, and asserts `assert not path.exists()`, proving that closure enables clean deletion.
  - Parametrized across `["sqlite", "lease"]`, skipping on non-Windows (`sys.platform != "win32"`), where POSIX file deletion semantics do not lock open handles.
  - **Result:** Fully compliant. Tests are sensitive, realistic, and non-tautological.

### Bug Class 6: Sibling Sweep Across All Test Modules
- **Requirement:** Sibling sweep of other tests and shared fixtures in these files that open the same handle classes.
- **Audit Findings:**
  - [`tests/unit/test_embedding_server.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_embedding_server.py): Checked all 675 lines. Only three tests touch `GpuLeaseManager`. `test_dedicated_gpu_conflict_is_a_documented_503` already released its lease inside `finally:`. The two synthetic failure tests are both equipped with `stranded_lease_owner`. Zero unmanaged lease or SQLite handles remain.
  - [`tests/unit/test_knowledge_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_knowledge_api.py): Checked all 2,473 lines. Only two tests directly opened `sqlite3.connect(store.database_path)`. Both are wrapped in `closing(...)`. All other tests use the high-level `KnowledgeStore` API or HTTP client.
  - [`tests/unit/test_knowledge_store.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_knowledge_store.py): Checked all 1,427 lines. Every single raw `sqlite3.connect` call (25 sites across tests and test helpers) is wrapped in `closing(...)`.
  - [`tests/unit/test_correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_correction_jobs.py): Checked all 1,117 lines. Every single raw `sqlite3.connect` call (18 sites across tests and test helpers) is wrapped in `closing(...)`.
  - **Result:** Fully compliant. Sweep is complete and exhaustive.

---

## 3. Targeted Mutation Evidence Analysis

The author ran three targeted mutants on the changed handle ownership logic:
1. **M1 (`M1-sqlite-store`):** Replaced `with closing(sqlite3.connect(store.database_path)) as connection, connection:` with `with sqlite3.connect(store.database_path) as connection:` in `test_store_enables_wal_and_persists_append_only_versions_and_audit`.
   - *Outcome:* Test body passed, but strict fixture teardown raised `PermissionError: [WinError 32] ... knowledge.sqlite3`. Mutant successfully killed.
2. **M2 (`M2-stranded-lease`):** Removed `lease.release()` from `stranded_lease_owner` teardown for `test_stranded_factory_refuses_a_cuda_load_at_once`.
   - *Outcome:* Test body passed, but strict fixture teardown raised `PermissionError: [WinError 32] ... leases\gpu-1.lock`. Mutant successfully killed.
3. **M3 (`M3-sqlite-jobs`):** Replaced `closing(sqlite3.connect(job_store.database_path)) as connection, connection:` with `sqlite3.connect(job_store.database_path) as connection:` in `test_wal_idempotency_etag_and_append_only_artifacts`.
   - *Outcome:* Test body passed, but strict fixture teardown raised `PermissionError: [WinError 32] ... jobs.sqlite3`. Mutant successfully killed.

All mutants were executed on isolated copied sources using the canonical read-only interpreter and origin guard. All three mutants produced the exact expected `WinError 32` teardown failures and were cleanly killed.

---

## 4. Static Typing and Linter Verification

- **Mypy Gate:** As stipulated by project rules, the configured mypy gate enforces strict typing on `src/`. The test files have 130 legacy typing diagnostics dating back to baseline `6a2273e`.
- Verification of [`mypy-comparison.json`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tasks__reports__r3-integration-attempt2__mypy-comparison.json):
  ```json
  {
    "baseline_commit": "6a2273e",
    "baseline_errors": 130,
    "current_errors": 130,
    "added": [],
    "removed": [],
    "new_test_errors": 0
  }
  ```
  The delta introduced **0** new mypy errors and removed **0**. [`test_r3_handle_ownership.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_r3_handle_ownership.py) passed strict mypy with zero diagnostics.
- An intermediate alias collision between SQLite connection and file stream variables (`source` / `destination`) in `test_store_rejects_same_inode_same_instance_snapshot_rollback` was correctly identified by the author during development and resolved by renaming to `source_connection` and `destination_connection`.
- **Ruff / Flake8:** All checks passed across all five modified files (`ruff.log`, `format.log`, `flake8.log`).

---

## 5. Non-Blocking Notes (Style & Operational Cleanliness)

No P0–P3 blocking defects were found. The following non-blocking notes are recorded for PM awareness:

### Note 1: Redundant `connection.close()` after `with closing(...)`
- **Severity:** Non-blocking note (Hygiene / Style)
- **File and line:** [`tests/unit/test_correction_jobs.py:371, 377`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_correction_jobs.py#L371-L377) and [`tests/unit/test_knowledge_store.py:2167`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_knowledge_store.py#L2167)
- **Steps to observe:** Inspect `test_unknown_schema_is_refused_before_any_ddl` in `test_correction_jobs.py` and `test_concurrent_openers_migrate_a_schema_two_store_exactly_once` in `test_knowledge_store.py`.
- **Observed vs. Expected:** `connection.close()` is called explicitly after the `with closing(...)` block exits. Because `closing` already invokes `connection.close()`, this trailing line is redundant.
- **Why it matters:** In Python `sqlite3`, calling `.close()` on a closed connection is idempotent and safe, but the explicit statement is dead code left over from pre-delta tests.
- **Minimal fix:** Remove the redundant trailing `connection.close()` call when these files are next touched.
- **Bug class:** Resource lifecycle hygiene / dead code.
- **Sibling sweep:** Swept all other 43 sites; no other redundant `connection.close()` calls were found.

### Note 2: Policy-Blocked `.ruff_cache` Directory Removal
- **Severity:** Non-blocking note (Operational Handoff)
- **File and line:** [`tasks/reports/r3-integration-attempt2/cleanup.json:10`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tasks__reports__r3-integration-attempt2__cleanup.json#L10) and [`TASK_AND_REPORT.md:57`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/TASK_AND_REPORT.md#L57)
- **Steps to observe:** Inspect the attempt cleanup report.
- **Observed vs. Expected:** All 55,508,385 bytes of test scratch and mutant residue were reclaimed, but `.ruff_cache` was retained because automatic approval review rejected native PowerShell removal as blocked by policy.
- **Why it matters:** Documented cleanly by the author; requires PM removal during final worktree staging or freeze.
- **Minimal fix:** PM can remove `.ruff_cache` when preparing the final merge commit.
- **Bug class:** Temporary artifact cleanup.

---

## 6. Coverage Table

| Target File | Scope / Role | Original Teardown Blockers | Delta Changes Applied | Sibling Sweep Status | Verification Result |
|---|---|---|---|---|---|
| [`tests/unit/test_embedding_server.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_embedding_server.py) | Managed embedding service & GPU lease tests | 2 (`test_failed_unload...`, `test_stranded_factory...`) | Added opt-in `stranded_lease_owner` fixture capturing `GpuLeaseManager._try` and releasing in fixture teardown | 675 lines swept; 1 existing test already had clean `finally` release; 0 unmanaged leases | 15 passed, 0 teardown errors; M2 killed by `WinError 32` |
| [`tests/unit/test_knowledge_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_knowledge_api.py) | Knowledge HTTP API endpoint tests | 2 (`test_jsonl_deep...`, `test_conflict_mid_transaction...`) | Wrapped 2 direct `sqlite3.connect` assertions in `closing(...)` | 2,473 lines swept; no other direct database connection sites | 77 passed, 0 teardown errors |
| [`tests/unit/test_knowledge_store.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_knowledge_store.py) | Durable knowledge store, WAL & snapshot tests | 8 tests (migration, rollback, identity, token immutability) | Wrapped 25 connection sites in `closing(...)`; resolved `source_connection` / `destination_connection` alias collision | 1,427 lines swept; all 25 sites closed; 0 unmanaged connections | 44 passed, 2 skipped (unprivileged symlinks), 0 teardown errors; M1 killed by `WinError 32` |
| [`tests/unit/test_correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_correction_jobs.py) | Durable correction job store & lifecycle tests | 10 tests (WAL idempotency, schema migration, rollback, ABA) | Wrapped 18 connection sites in `closing(...)` across tests and `_backup` / `_downgrade_to_schema_five` helpers | 1,117 lines swept; all 18 sites closed; 0 unmanaged connections | 54 passed, 1 skipped (unprivileged symlinks), 0 teardown errors; M3 killed by `WinError 32` |
| [`tests/unit/test_r3_handle_ownership.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tests__unit__test_r3_handle_ownership.py) | Dedicated Windows leak & strict teardown regression suite | N/A (new test module) | Parametrized test (`sqlite`, `lease`) asserting strict `WinError 32` on unclosed handles, then releasing in `finally:` | Clean import from `tests.conftest`; 0 mypy diagnostics; skips on non-Windows | 2 passed, 0 teardown errors |
| **Totals** | **5 test modules** | **22 teardown errors** | **45 SQLite sites closed, 2 synthetic leases managed, 1 new regression suite** | **Fully exhausted** | **192 passed, 3 skipped, 0 teardown errors; 3/3 mutants killed** |

---

## Current status
READY. All 22 Windows `WinError 32` teardown blockers across the four test modules are resolved at their legitimate test owners. Teardown remains strict and unweakened. No production source files or `tests/conftest.py` were modified. The new regression suite proves leak sensitivity and is non-tautological.

## What was already done
1. Wrapped all 45 raw SQLite connection sites with `closing(sqlite3.connect(...)) as connection, connection:` across `test_knowledge_api.py`, `test_knowledge_store.py`, and `test_correction_jobs.py`.
2. Created `stranded_lease_owner` fixture in `test_embedding_server.py` to capture and tear down intentionally stranded synthetic leases after assertions and before `project_tmp` deletion.
3. Created `tests/unit/test_r3_handle_ownership.py` to verify that open SQLite and GPU lease handles continue to trigger strict Windows `WinError 32` deletion errors.
4. Validated with 192 passed tests, 3 skipped symlink tests, 0 teardown errors, 0 added mypy diagnostics, clean Ruff/Flake8 linter runs, and 3/3 killed targeted mutants.

## What the next agent must do
1. Stage and commit the 5 test files, `tasks/R3_INTEGRATION_TASK.md`, and the 23 exact report paths enumerated in [`commit-paths.json`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-a2-g/files/tasks__reports__r3-integration-attempt2__commit-paths.json) as a single follow-up commit.
2. Remove `.ruff_cache` as part of permitted PM cleanup during worktree finalization.
3. Keep the 18 owned-venv checks and I3 WeeLLM environment prerequisite in their PM-scheduled requalification batches.

## What must not be repeated
1. Never weaken `tests/conftest.py` teardown (`_remove_project_tmp`) with `ignore_errors=True`, retry loops, sleeps, or `gc.collect()`.
2. Never rely on SQLite transaction contexts (`with sqlite3.connect(...) as connection:`) to close underlying OS file handles on Windows.
3. Never release real production leases; only synthetic test leases in opted-in test fixtures may be released in fixture teardown.
4. Never modify production code or drop assertions to satisfy teardown gates.

VERDICT: READY

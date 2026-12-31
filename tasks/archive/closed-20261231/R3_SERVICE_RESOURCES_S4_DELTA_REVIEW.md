> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES delta review: fix round 2 (`28440724` against `1777a838`)

Reviewer: Claude Opus 5.5, fresh (did not build this). Review round 2 of 2, delta only (rule 112(4)). Read-only except for this file. Decisions 364, 366, 371, 315, 112, 130; R-254, R-255.

## Step 0 (read-only role: stated here, then continued)

- Unknowns: (1) whether every hold reuse checks that the lock is still valid; (2) whether the correction `close()` sibling fix can release while work still runs; (3) whether the re-entrant registry lock can drop a live share; (4) whether `capacity_poll_seconds` is already a profile key. No user question: all four can be answered from the code.
- Plan: read the delta of the 7 `src` modules and the implementer's per-finding record. Run the 4 changed test files once. Probe (1)-(3) on a scratch copy. Run at most 3 mutants. Report.
- Finish line: a per-finding status table, new findings with evidence, and a verdict.

## Verdict: **RETURN**

One new P2 blocks (N1). The sibling fix (d), "correction `close()` releases a hold taken again after an earlier close", releases the store lock without draining the work that the second `recover()` started. Another process can then take the lock and recover over this process's live jobs. That is the F1 data-loss class, so F1 is fixed only for the lock acquisition, not for the lock's lifetime. Every other finding is fixed as a class.

## Per-finding status

| Finding | Status | Evidence |
|---|---|---|
| F1 P2 restart recovers without the lock | **Fixed for acquisition. Lifetime regressed: N1.** | `ensure_store_instance` runs before both `recover_interrupted` callers (`generation_pipeline.py:1255`, `correction_jobs_api.py:492`; grep finds no other caller in `src`/`scripts`). `held` = finalizer alive **and** key registered. Mutant R2 (drop the finalizer term) is killed. |
| F2 P2 refusal held until expiry | Fixed | `_usable_from` returns `max(start, read_at + min(poll, ttl))` (`service_dispatch.py:242`). Every refusal kind goes through `admits()`. `retry_at` comes only from changes later than `now`, or the deadline, so there is no busy loop. `now >= deadline` gives up first. The wake-up contract adds "a new `/ready` reading arrives". Mutant R3 (drop the `ttl` cap) is killed. |
| F3 P2 Linux denylist | Fixed | An exact-match allowlist (`store_instance.py:49-51`) with the proc_pid_mountinfo(5) `type[.subtype]` citation. Every `fuse.*` type, `fuseblk`, case variants and suffixes are refused. Parse and read errors fail closed. Choice (b), refusing `fuseblk`, is fail-closed: accept. |
| F4 P2 idle CUDA contexts | Fixed | Each phase is `need(phase) + idle(others) <= total` (`resource_admission.py:229-248`). The Opus input (8 GiB, 7+1 / 6+1) gives `9 > 8`, so it is refused. `claim_from_resources` covers all 4 `unload` x `release_proof` combinations (`resource_settings.py:32-33`). Choice (a), charging a warm member its full need, is conservative (it may refuse a set that fits, never admits one that does not): accept. Premise reasoned; GPU measurement `not_run`. |
| F5 P3 `HealthBody` | Fixed | 200 requires `service` and `protocol_version`. A reason is given exactly when the status is unavailable, and an empty reason is refused. `wire()` = `model_dump(exclude_none=True)`. Choice (c): accept. |
| F6 P3 idempotent re-send | Fixed | At most one ambiguous re-send, `resend_other_endpoint`, then `stop_unknown_outcome` (`service_dispatch.py:82-90`). |
| F7 P3 wording | Fixed | One wording in the task file step 3, the audit note and the module docstring. |
| F8 P3 failed-startup release | Fixed | Both lifespans close the service on a startup failure. Generation `aclose` releases in a `finally` after its gathers. |
| F9 P3 R1 had no killer | Fixed | `test_the_lock_is_taken_again_after_the_last_release_in_one_process` |
| F10 P3 fraction base | Fixed | `allocator_fraction(..., device_total_bytes=...)` validated, budget + reserve must fit the base used. |
| Gemini P1 (P3) symlinked database | Fixed | `Path(database_path).resolve(strict=False)` before the parent and the lock name (`store_instance.py:113-116`). |
| Gemini P2 A (P3) `\\?\` stripped | Fixed | The prefix is kept for `GetVolumePathNameW`. |
| Gemini P2 B `\\?\UNC/` | Fixed (pinned) | Separators are normalised. The first component `UNC` is refused case-insensitively. Every other `\\` prefix is refused. |
| Choice: re-entrant registry lock | Accept, with a test gap (N2) | `RLock`, with the share counted before any allocation. Only `_release` re-enters, and only on a key whose count stays positive while a new share is being taken (the count rises first). So two holders cannot share one OS lock unknowingly, and no release is skipped. |
| Choice: `capacity_poll_seconds` required | Accept | Required argument, finite and `> 0` (`service_dispatch.py:193-195`). No source default and no ceiling. Not in any profile yet: `choose_endpoint` has no caller in `src`/`scripts`. `dispatch.capacity_poll_seconds` is listed among the S3 future profile keys (task file, Configuration impact), next to `capacity_ttl_seconds`, which is not a profile key either. Decision 315 is satisfied at this stage. S3 must add the key to every committed profile with a refusal test. |

## New findings

### N1 P2 (blocks: data loss): a second correction `close()` releases the lock while the restarted recovery's jobs still run
- **Where:** `src/image_correction/correction_jobs_api.py:581-587` (sibling fix (d)), together with `recover()` (`:485-573`). `recover()` never checks `_closing`, and `_start_locked` (`:727`) / `_start_planning_locked` (`:661`) start tasks on a closed dispatcher.
- **Root cause:** the lock's lifetime is tied to the cached first `_close_task`, not to this process's work. After close → `recover()` → `close()`, the cached task is already done. The new `finally` releases at once and drains nothing. The comment "the drain has ended" is false for the jobs the second `recover()` started.
- **Exact input (reproduced):** scratch probe `test_probe_second_close_releases_while_a_restarted_job_runs`.
  - Setup: a store double whose recovery succeeds. The second `runnable_jobs()` returns one automatic `CANDIDATE_QUEUED` job. The runtime's `run_candidates` blocks on an event.
  - Steps: `recover()`, `close()`, `recover()`; wait until the job task runs; `close()`.
- **Observed:** after the second `close()`, the job task is still running. A child process `hold_store_instance(...)` reports `held`: another process can take the lock and run `recover_interrupted` over this process's live job.
- **Expected:** while any task of this dispatcher can still write the store, the lock stays held, or the restart is refused.
- **Reachability:** the same as F1, the in-process restart of the same app or dispatcher object that this round chose to support. With the real runtime it is worse: `runtime.close()` already ran, so `execute_planning` raises "runtime is closed" (`correction_runtime.py:965`). Each queued job recovered by the restart is then recorded as a background failure, a durable `failed`.
- **Minimal fix:** a closed dispatcher refuses `recover()` (`if self._closing: raise CorrectionRuntimeAdmissionError(...)`) before taking the lock, and `close()` returns to the single cached drain. Or: `close()` re-drains when tasks exist and releases only after that drain. The first option is simpler and also stops the closed-runtime failures.
- **Regression test:** the probe sequence at the correction seam. Generation is not affected: its `aclose` cancels and gathers every runner on each call before releasing (`generation_pipeline.py:1338-1372`).
- **Bug class:** a capability released by a stale completion signal (lifecycle).
- **Siblings:** a `recover()` that waits on `_lock` while the first `close()` drains. It reuses the not-yet-released hold, and then `_close_owned`'s `finally` releases it under the running recovery. Reasoned, not run. The same fix (refuse when `_closing`) covers it.

### N2 P3: no test kills "share counted after allocation" in `hold_store_instance`
- **Where:** `src/image_correction/store_instance.py:123-133`.
- **Observed (reproduced):** reviewer mutant R1 moves `held.holders += 1` after `StoreInstanceHold(key)`. It **survived** `test_store_instance.py` (107 passed, 1 skipped). The scratch probe `test_probe_collection_during_a_new_share_keeps_the_lock` kills it:
  - a dropped hold kept alive only by a reference cycle;
  - `StoreInstanceHold` patched so that its `__init__` runs `gc.collect()` first;
  - under the mutant the new hold is not `held`, and a child process takes the lock;
  - on the real code the probe passes.
- **Impact:** the code is correct. Only the ordering that makes the `RLock` safe has no regression test.
- **Minimal fix:** track that probe.

### N3 P3: a reused hold skips the replaced-file check that every new share performs
- **Where:** `src/image_correction/store_instance.py:99-100` versus `:127-129`.
- **Observed (reasoned, Linux only):** a second `start()` / `recover()` without a close returns the existing hold after `held`, which reads only process state. A new share checks `gpu_lease._same_file(held.descriptor, lock_path)` and refuses a replaced file. If the lock file was replaced, a reused hold proceeds to `recover_interrupted`. A second process may already hold the new file.
- **Impact:** requires an external replacement of a file the module documents as never deleted. On Windows the open file cannot be replaced.
- **Minimal fix:** `ensure_store_instance` also checks `_same_file` for a held hold, or `held` does.

## Evidence

- **Environment:** `.venv` Python 3.12.10. `image_correction` imported from the worktree `src`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TEMP`/`TMP` and basetemps under `<worktree>/.tmp/r3-review/svcres2/`. Every pytest ran through `test_slot.py`.
- **Changed tests, once (worktree cwd):**
  - Command: `pytest -q -n 2 tests/unit/test_resource_admission.py tests/unit/test_service_dispatch.py tests/unit/test_service_signals.py tests/unit/test_store_instance.py`
  - Result: **318 passed, 1 skipped** (Windows replaced-file case).
- **Probes** (scratch copy `tests/unit/test_review2_probes.py`, deleted):
  - N1 reproduced: assertion "lock released while a job task of this process still runs";
  - N2: the ordering probe fails under R1 and passes on the real code.
- **Reviewer mutants** (scratch copy, focused file, sequential; each restore verified by file hash):

| Mutant | Target | Result |
|---|---|---|
| R1 | share counted after the hold object is allocated | **survived** `test_store_instance.py` (N2); killed by the probe |
| R2 | `held` ignores the finalizer (`key in _HELD` only) | killed (2 tests) |
| R3 | `_usable_from` drops the `ttl` cap on the poll | killed (`test_a_fresh_refusal_outliving_the_cooldown_holds_until_its_poll_or_expiry`) |

- **Mutant not run:** `RLock` back to `Lock`. It can hang the worker thread; the implementer skipped it for the same reason, and the brief bars a hang without a timeout.
- **not_run:**
  - Ruff, mypy: author-run, no concrete suspicion (decision 111).
  - `--hypothesis-profile=explore`: author-run on the 6 changed properties.
  - Seam files: author-run, 472 passed.
  - Linux mountinfo and `flock` paths: Ubuntu CI.
  - Full suite: worktree rule.
  - GPU: out of scope.

## Coverage (delta)

| Dimension | Result |
|---|---|
| Lock validity before every `recover_interrupted` | Clean (2 callers, `ensure` each time) |
| Lock held for the lifetime of the work after a restart | **N1** (correction); generation clean |
| Re-entrancy: two holders, skipped release | Clean by reasoning and probe; test gap N2 |
| Hold reuse validity (replaced file) | N3 (P3) |
| Failed-startup release, failed-close release | Clean |
| Dispatch: next poll, deadline, no busy loop | Clean (R3 killed) |
| Linux allowlist fail-closed, cited | Clean |
| Windows prefix and UNC forms | Clean |
| `time_shared` / `budgeted` versus `admit_free` | Clean (Opus input refused; all lifecycle combinations mapped) |
| Decision 315 (`capacity_poll_seconds`, `idle_residency` derived, `device_total_bytes` runtime-read) | Clean at this stage; the S3 profile key is an obligation |
| Docs (F7, audit note) | Clean |
| Secrets, network, GPU | Not touched |

## Cleanup

The scratch tree `<worktree>/.tmp/r3-review/svcres2/` (copy, probes, mutants, basetemps) is deleted after this report. No process is left running.

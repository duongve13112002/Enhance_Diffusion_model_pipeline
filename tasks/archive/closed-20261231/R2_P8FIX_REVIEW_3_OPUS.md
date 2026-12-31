> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2-P8FIX attempt 3 review: Opus 5.5 (final candidate f8fe922)

Reviewer: Claude Opus 5.5, agent definition `opus-qa-high`, fresh. Delta `6e63a6b..f8fe922`. Recorded by the PM from the agent's returned report (the agent wrote no file).

**Verdict: READY** (no P0-P2). Both round-2 defects fixed; both invariant halves hold in all three files.

## Findings (non-blocking)

**P3-1. Failed `Thread.start()` is retained as running work forever (reproduced; fail-closed).** `concurrency.py:336-348` (`_ensure_workers_locked`, `_prune_workers_locked`) and `sam3_service.py:486-510` (`_cleanup_operations`) register the owner before `Thread.start()`; a never-started thread never sets its completion event.
- Scheduler probe (patch `threading.Thread.start` to raise `RuntimeError("can't start new thread")` once, submit twice): at f8fe922 `worker_count` stays 1, the next `submit` raises `ServiceDeadlineError` after 0.5 s, and `close()` raises `RuntimeError("service worker cleanup failed")` from `["cannot join thread before it is started", "...did not stop before the deadline"]`. At 6e63a6b the second submit returns 2 and `close()` succeeds: a regression; one transient start failure disables a SAM or editor service until restart.
- SAM probe: three `close(timeout_seconds=0.5)` calls each fail after about 0.50 s; `('close', 0)` is never retried; each later close re-adds the old `start_error` (a KeyboardInterrupt during `start()` would be re-raised on a later close).
- Sibling sweep: WP8 starts no threads; the SAM adapter-cleanup thread is the same class.
- Minimal fix: wrap `start()`, catch only `RuntimeError` (native start failure), drop the record and report the error; keep the record for an interrupt raised while `start()` waits. One regression per site.

**P3-2. `concurrency.py:92-93` (`others.insert(0, interrupt.__cause__)`) has no killing test (reproduced, mutant R1 survived 70/70).** Probe: inner `raise_cleanup_failures([OSError, KI])`, outer `raise_cleanup_failures([KI, ValueError])`; real code keeps the inner `OSError`, the mutant loses it. Tracked doubles re-raise the same object each pass, hiding chain loss. Fix: a tracked two-level test with fresh exception objects.

## Notes (not findings)

- `service_stop_timeout_seconds` is now one whole-session budget, not per child; neither `wp8.example.yaml` nor `wp8_contracts.py` says so. After exhaustion on Windows `OwnedProjectChild.stop(0)` returns False and a 0 s probe cannot see a refused port, so later children are reported unverified (fail-closed). The native-helper test's probe double hides this. PM documentation note.
- Unchanged `owned_services` (`wp8_live_runtime.py:1040`) turns a Ctrl-C in the `with` body into `InfrastructureStopError` when `stop()` fails; run still ends `OWNED_CLEANUP_UNVERIFIED`. Residual.
- `_unverified_workers` mirrors `_workers` after any prune (misleading name, no behaviour change). SAM cleanup threads are non-daemon (intended). A second `GpuLease.release()` after a failed first returns quietly (inherited idempotence).
- Inherited residuals unchanged: `editor_service.py:510`, `local_editor.py:157`, `qwen_service.py:652` aggregate from `errors[0]`.

## Coverage

| Dimension | Method | Result |
|---|---|---|
| Release only on completion evidence | Code read; real-CPython join injection; mutant R3 (trust `is_alive()`) | Holds; R3 killed by 4 tests |
| Shared deadline, interrupt precedence | `raise_cleanup_failures` and every loop; explore profile 2000 examples x2; cause probe | Holds; gap P3-2 |
| Hang, deadlock, double release | Every lock and wait path | Caller waits bounded; no lock-order cycle |
| Failure and edge paths | Start-failure probes; WP8 exhausted budget trace | P3-1; Windows zero-budget note |
| Snapshot and accounting | `snapshot`, `wait_until_idle`, SAM unverified check | Honest |
| Attempt 1 unchanged | Diff stat | OK |
| Configuration audit | config-audit checklist | Complete; wording note |
| Research evidence | Attempt 3 tables | Present |
| Security and secrets | Diff | No issue |
| Tests | Delta tests; 3 own mutants | R2, R3 killed; R1 survived |

Commands: `pytest -q -p no:cacheprovider -n 2` on `test_multi_owner_cleanup.py`, `test_concurrency.py`, `test_sam3_service.py`, `test_wp8_live_runtime.py`: 176 passed, 24.8 s. Explore profile `-k ordered`: 2 passed, 50.8 s. Mutants: R1 survived; R2 (drop retention of children whose port probe failed, `wp8_live_runtime.py:1009`) killed (4); R3 killed (4). Environment: canonical `.venv` Python 3.12.10, user site and bytecode disabled, `CUDA_VISIBLE_DEVICES=-1`, origin guard plugin. `not_run`: ruff, mypy, full suite, unchanged editor/managed-server/WP8-process/correction-API files, implementer mutant replay, real OS signals, native process or GPU lifecycle, Git writes. Reviewer scratch deleted (17,171,681 bytes, 665 files).

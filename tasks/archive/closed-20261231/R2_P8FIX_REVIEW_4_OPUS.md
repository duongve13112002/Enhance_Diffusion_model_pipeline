> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# R2-P8FIX attempt 4 review: Opus 5.5 (95b9a9a..9893587)

Reviewer: Claude Opus 5.5, `opus-qa-high`, fresh. Recorded by the PM from the agent's returned report.

**Verdict: READY** (no P0-P2). Rows A3-S1, A3-S2 and O-P3-2 fixed as classes; the submit withdrawal, the starting-call ownership of the SAM start error and the `_run_worker` notify are correct.

- **F1 (P3, reproduced, probe P1):** `ident is None` cannot tell a native start failure from a launched but not yet bootstrapped thread (`concurrency.py:380-388`, `sam3_service.py:494-502`). Raising `MemoryError` from `_started.wait()` after a real launch dropped the record: two callbacks ran with `worker_count=1` and `close()` returned success at 0.00 s while request 3 still ran. Fix: keep the record unless never-launched is positively proven.
- **F2 (P3):** mutants MA (`concurrency.py:385` `if True`), MB (`sam3_service.py:495` same) and MC (`_run_worker` notify not in `finally`) each survived 94 tests.
- **Notes:** N1 `raise_cleanup_failures` inside an active handler overwrites the chosen interrupt's `__context__` (attach it like `__cause__` at `concurrency.py:115`); N2 walking `__context__` can re-raise an interrupt the caller already handled if cleanup runs inside `except KeyboardInterrupt:` (no project call site does); N3 an interrupt before native start keeps a never-started record forever (fail closed); N4 SAM construction errors are appended before start-wait interrupts (pre-existing order inversion).
- **Runs:** 94 passed (three delta files, `-n 2`, ci profile); probes P1, P2; mutants MA, MB, MC survived. `not_run`: full suite, editor and managed-server tests, WP8 tests, ruff, mypy, flake8, explore profile, implementer mutants, OS signals, native or GPU lifecycle. Scratch removed (17,165,686 bytes).

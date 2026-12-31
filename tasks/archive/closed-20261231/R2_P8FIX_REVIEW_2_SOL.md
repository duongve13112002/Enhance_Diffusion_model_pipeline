> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿Attempt 2 fixes the original WP8 cleanup interruption, but **two P2 defects block acceptance**.

**A2-R1 — P2, reproduced: SAM discards later interrupts**

Locations: [sam3_service.py:440](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r2-p8fix/src/image_correction/sam3_service.py:440), aggregation at lines 445 and 328.

- **Steps:** Register two dirty adapter doubles. Make the first unload raise `OSError`, and the second raise `KeyboardInterrupt` or `SystemExit`. Call `_unload_all()`, then separately test public `close()`.
- **Observed:** Both adapters are attempted and retained, but the returned exception chain contains only `RuntimeError` and the first `OSError`. The interrupt disappears entirely.
- **Expected:** After all attempts, propagate the first interrupt or an aggregate containing it.
- **Delta evidence:** All four mixed-unload probes pass at `6e63a6b` and fail at `c5dbbb6`.
- **Bug class:** Catch-all cleanup collects failures but reports only `errors[0]`, losing later control exceptions.
- **Minimal fix:** Preserve interrupt precedence through both nested and outer aggregation, or aggregate every failure using `BaseExceptionGroup`.
- **Sibling sweep:** The changed optional-close lookup path also loses a later interrupt after an earlier ordinary failure—reproduced for both interrupt types. WP8 and scheduler join aggregation correctly select the first interrupt. Unchanged editor/registry/Qwen aggregators contain the same first-error pattern; those are reasoned inherited residuals, outside this delta’s failure criteria.

**A2-R2 — P2, reproduced: scheduler retry falsely confirms interrupted-thread cleanup**

Location: [concurrency.py:286](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r2-p8fix/src/image_correction/concurrency.py:286), followed by pruning at line 288.

- **Steps:** Block an actual scheduler worker inside its CPU callback. Inject an acquisition interrupt into its real CPython `Thread.join()` boundary. CPython’s exception handler marks the thread stopped although its callback remains blocked. Call `close(timeout_seconds=0.1)` twice.
- **Observed:** The first call propagates the original interrupt and retains the worker. The second join returns immediately; `close()` clears unknown ownership and returns success. Snapshot reports **one active batch, zero workers**, while the callback remains blocked.
- **Expected:** Unknown ownership stays retained, and cleanup remains unverified until independent completion evidence exists.
- **Bug class:** A subsequent join is treated as proof despite already-corrupted thread bookkeeping.
- **Minimal fix:** Require completion evidence independent of `join()`/`is_alive()` before clearing an interrupted worker, with bounded waiting; otherwise retain it and fail closed.
- **Sibling sweep:** Snapshot pruning reproduces the false worker count. Editor and SAM share this scheduler. Their active-batch checks provide an additional refusal, but do not repair the scheduler’s lost ownership record. WP8 retained sessions passed their retry checks.
- **Evidence scope:** Deterministic fault injection into real CPython 3.12.10 thread handling—not an OS-signal qualification. The worker was released and joined during teardown.

| Coverage dimension | Result |
|---|---|
| Original WP8 finding | Fixed: remaining children and probes attempted |
| Interrupt precedence | WP8/scheduler pass; SAM mixed failures fail |
| Ownership retention | Initial retention passes; scheduler retry fails |
| Bounded cleanup | Shared deadline probe passes, including zero-time remaining join |
| Attempt 1 behavior | Runtime files unchanged; 41 focused regressions pass |
| Security/platform | No secrets access, installs, provider calls, or new platform-specific runtime logic |
| Evidence | Three base/current source hashes match checks JSON; historical evidence not rebound |
| Research/docs | Required tables and sibling inventory present; retention/error-preservation claims need correction |
| Native/live acceptance | Windows/Linux native lifecycle, GPU/cloud, quality, performance and CI `not_run` |

The configuration audit was checked row by row:

| Handoff audit row | Review result |
|---|---|
| WP8 stop/release bound | 17.25 s override verified |
| Release polling interval | 0.25 s override verified |
| Shared join deadline | Override, validation and decreasing remaining budget verified |
| SAM lifecycle/held slots | Retention passes; mixed-interrupt reporting fails |
| WP8 unknown ownership | Retention and explicit later cleanup pass |
| Worker unknown ownership | Initial retention passes; retry proof fails |
| Failure precedence/sentinels | SAM defect above blocks this row |
| Fixed error messages | Redacted vocabulary preserved |
| Clamp/booleans/empty collections | Deadline clamp verified; no new material default |
| Fixture literals | Labelled test-only values |

Validation used canonical read-only `.venv`, disabled user-site/bytecode writes, asserted source origins, project-local basetemps and `pytest -n 2`:

- **121 tracked tests passed:** 80 delta/directly affected tests plus 41 attempt 1 regressions.
- Reviewer probes: **seven distinct failing cases**, one passing deadline case. Scheduler reproduction was strengthened using the actual scheduler callback.
- Base comparison: **four SAM probes passed**.
- **Three reviewer mutants killed:** wrong port-release timeout, renewed per-worker join budget, and dropped failed SAM slot.
- Author mutant records sampled; lint/type checks were not redundantly replayed.

Scratch was deleted: **22,842,431 bytes reclaimed**. Git status is clean on `r2-p8fix-20261007` at `c5dbbb630454d48eafbcc6038c59e49483a809c4`. No tracked files changed; no commit or push performed.

VERDICT: FAIL


Codex session ID: 01a1169c-52f7-7341-bb6e-10dc547646c4
Resume in Codex: codex resume 01a1169c-52f7-7341-bb6e-10dc547646c4


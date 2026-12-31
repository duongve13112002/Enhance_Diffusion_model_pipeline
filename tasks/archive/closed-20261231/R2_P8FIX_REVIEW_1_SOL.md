> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿F1 and F2 are fixed in `450e2b3..172fbfd`. I found no blocking regression in the delta. The sibling sweep reproduced one **P2 residual in unchanged code**, documented below; AGENTS.md §13’s re-review rule keeps it outside this attempt’s failure criteria.

The **Research evidence** and **Configuration audit** tables were checked first. Both are present. Installed Python 3.12.10/Pydantic 2.13.5 behavior supports the implementation’s thread and validation claims.

**Fix verification**

| Item | Independently verified result |
|---|---|
| F1: wire deadline | [correction_api.py:142](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r2-p8fix/src/image_correction/correction_api.py:142) accepts positive finite deadlines through 86,400 s. |
| Configured admission | A 4,800 s request reaches the runner with approximately 4,800 s remaining. Above-policy requests return `execution_deadline_exceeds_api_policy` before resolution or consumption. |
| Default behavior | Standalone API remains 3,600 s. Development/example profiles remain 2,400 s; H200 remains 4,800 s. No configuration files changed. |
| F2: operator cleanup | [wp8_live_process.py:590](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r2-p8fix/src/image_correction/wp8_live_process.py:590) protects pipe access, reader construction/start, clock, polling and sleeping with cleanup. |
| Exception preservation | Verified stop/join preserves the original exception object, including `KeyboardInterrupt` and `SystemExit`. Unstarted readers are not joined. |
| Unverified ownership | False or interrupted/raising stop retains ownership. Stop failure takes precedence when join also fails. No success-shaped result is returned. |
| Mypy baseline claim | Independently rerun: **23 errors at both commits, identical normalized file/message/error-code signatures**. Strict mypy passes both runtime files. |

**Finding R1 — P2, reproduced; inherited residual**

Location: [wp8_live_runtime.py:984](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r2-p8fix/src/image_correction/wp8_live_runtime.py:984), also line 987.

- **Bug class/root cause:** multi-owner cleanup stops processing remaining owners when cleanup is interrupted. `ServiceSession.stop()` catches only `Exception` around child stop and leaves the port-release probe unguarded. Either can propagate `KeyboardInterrupt` before the next child is stopped.
- **Exact reproduction:** use the existing `run_session`, `Launcher`, `Readiness` and `Ports` helpers with two `OwnedProjectChild` instances wrapping labelled `Process` doubles. Supply HTTP 200 readiness for editor `/health` and correction `/health/live`. Separately inject `KeyboardInterrupt` into the correction process’s `stop(timeout)` and into `Ports.released()` for the correction origin. Exit the session normally.
- **Observed:** both probes fail the remaining-child cleanup assertion: correction stop is attempted once with 60 s; editor stop is never called. Retained-owner count remains unchanged.
- **Expected:** attempt bounded cleanup of every remaining child, retain any owner whose teardown is unknown, then propagate the appropriate failure.
- **Why it matters:** interruption during teardown can leave another successfully launched service running; interruption inside stop also bypasses that owner’s normal retention logic.
- **Minimal fix:** isolate each child’s stop and release probe under `BaseException` handling, retain unknown ownership, continue the cleanup loop, and report the accumulated failure afterward.
- **Sibling sweep:** tested both stop interruption and port-probe interruption. The repaired operator handles interruption correctly. Service startup records ownership before readiness checks and has an enclosing `finally`; the residual is inside that final cleanup loop.
- **Disposition:** `wp8_live_runtime.py` is byte-identical to `450e2b3`. This is an unchanged P2 review miss and separate task under §13, not an attempt-budget failure.

**Class-level sweep**

| Class | Coverage and conclusion |
|---|---|
| Fixed wire deadline bounds | Enumerated timeout/deadline fields across project Python source. Checked correction factory wiring, SAM, editor/worker, knowledge and service metadata contracts. SAM’s 600 s ceiling has a matching configuration invariant; knowledge’s 120,000 ms public ceiling matches configuration. No additional contradictory wire cap found. |
| Post-spawn ownership | Inspected WP8, B3, Qwen, editor/SAM workers, qualification/acquisition, prerequisite/build probes and native ownership adapters. Sites use cleanup guards or explicit ownership transfer. R1 is the reproduced residual; this sweep does not establish universal native lifecycle qualification. |
| Evidence binding | Current/base hashes for all four changed Python files match the checks record. Astra report hash matches. Import-closure tests pass; historical evidence was not rebound. |

**Configuration audit review**

| Handoff row | Result |
|---|---|
| Wire timeout maximum | Shared protocol ceiling and generated validation tested. |
| Effective API timeout | Default, override, exact boundary and refusal tested. |
| Stop/join bound | Non-default 17 s tracked tests and 17.25 s reviewer probes exercised. |
| Poll interval/operator deadline | Existing timeout paths and injected polling failures covered. |
| Cleanup proof/retention | False, raising and interrupted stop covered. |
| Reader marker/exit sentinel | Unstarted-reader avoidance and incomplete-result refusal covered. |
| HTTP/error vocabulary | Explicit redacted refusal and cleanup precedence verified. |
| Existing output/argv limits | Preserved; affected bounded-result tests pass. |
| Test literals | Labelled test-only values; no new material deployment default. |

**Coverage**

| Dimension | Result |
|---|---|
| Correctness | F1/F2 verified; no delta blocker. |
| Edge and failure paths | Boundaries, invalid floats, startup, polling, stop and join faults covered. |
| Security and secrets | No `.secrets/` access, installation or provider calls. |
| Evidence binding | Hashes and closure coverage verified; qualification remains separate. |
| Configuration audit | Every handoff row reviewed; profiles unchanged. |
| Lifecycle and cleanup | Operator fixed; inherited R1 reproduced. |
| Concurrency | Existing affected tests pass; no new throughput qualification. |
| Platform neutrality | Shared delta contains no new OS-specific behavior; Linux native execution `not_run`. |
| Tests | Focused tests, exploratory properties, independent probes and three mutants. |
| Docs | Required tables and handoff present; claims remain scoped. |

Validation used the canonical interpreter with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree-source `PYTHONPATH`, explicit import-origin assertions and project-local temporary storage.

- Focused pytest: **83 passed**, including five independent probes and `--hypothesis-profile=explore`.
- Additional sibling probes: **2 failed**, reproducing R1’s two paths.
- Reviewer mutants: **3/3 killed**—rejecting exact-cap requests, skipping cleanup before reader construction, and replacing the primary stop exception with the join exception.
- Runtime strict mypy: passed. Four-file mypy: the same 23 inherited errors at both commits.
- Full suite, native lifecycle, GPU/cloud, quality, performance and CI: `not_run`.

All reviewer scratch was deleted after containment/link checks: **566,609,545 file bytes reclaimed**. Tracked files remain unchanged; Git status is clean on `r2-p8fix-20261007` at `172fbfda6cab2e7ebd3c01e3b2d0857b8d6f1908`. No commit or push was performed.

VERDICT: READY

Codex session ID: 01a11669-d257-7b50-979b-6c96ab215a11
Resume in Codex: codex resume 01a11669-d257-7b50-979b-6c96ab215a11

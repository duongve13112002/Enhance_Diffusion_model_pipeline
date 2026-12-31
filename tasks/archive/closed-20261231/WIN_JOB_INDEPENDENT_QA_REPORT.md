> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Windows Atomic Job Independent QA

## Task brief

- **Task name:** WIN-JOB-INDEPENDENT-QA.
- **Responsible role:** Independent QA.
- **Objective:** Review the helper and six migrated launch sites for creation-time ownership, cleanup and platform behavior.
- **Current status:** `REVIEWING`; one P2 finding was routed to the owner by PM.
- **Scope:** `sam3_process_ownership.py`, `sam3_process.py`, `editor_process.py`, `editor_smoke.py`, `flux2_smoke.py`, `flux2_reference_smoke.py`, `flux2_private_http.py` and focused no-model tests.
- **Expected output:** Ranked findings with reproducible evidence and a concise handoff.
- **Acceptance criteria:** No model, GPU, network or secret use; inspect Windows and Linux branches and configured cleanup bounds; use a project-local isolated test temp.

### Configuration impact

None: this was read-only QA. No runtime setting, profile, default or lifecycle behavior was changed.

## Findings

**P2 — SDXL qualification cleanup skips independent resources after a child-close error.** In `src/image_correction/editor_smoke.py` `SubprocessQualificationRunner.close()`, `process.close()` or a wait may raise before the later `Job.close()` and log close. The method is called once from `run()`'s `finally`; the caller receives a failure while the Job and log handles remain open. A CPU fake replacing `WindowsOwnedProcess.close()` with an injected `RuntimeError` reproduced `job_closed=False`, `log_closed=False`, `runner_closed=False`. Restore independent cleanup attempts in a `finally`, retain retryable ownership state after failure, and add a fault test. PM routed this finding to the owner. No P0 or P1 finding was identified.

The helper source uses `CreateProcessW` with a Job-list attribute and `CREATE_SUSPENDED`, checks `IsProcessInJob`, then calls `ResumeThread`. The six reviewed Windows call sites use `spawn_project_python`; their remaining `Popen` branches are Linux-only. SAM/editor worker and FLUX cleanup paths retain the owned process and Job on unverified cleanup, or independently attempt closure. Existing caller settings supply the helper cleanup bounds. This source review and CPU suite do not replace Linux CI or live model/resource evidence.

## Verification

`.venv/Scripts/python.exe -m pytest tests/unit/test_windows_atomic_job_launch.py tests/unit/test_sam3_process.py tests/unit/test_editor_process.py tests/unit/test_editor_smoke.py tests/unit/test_flux2_smoke.py tests/unit/test_flux2_reference_smoke.py tests/unit/test_flux2_private_http.py -q -k 'windows or atomic or job or ownership or spawn' --basetemp=.tmp/pytest-win-job-independent`: **65 passed, 138 deselected** on native Windows. The ignored legacy `runs/r1-flux-reference-http-tools/probe.py` was not executed because it still uses the old launcher. No model, GPU, network or secret was accessed.

### Configuration audit

| Operational value or behavior | Configuration path | Validation | Profile | Override or failure evidence | Literal class |
|---|---|---|---|---|---|
| No value changed by QA | None: read-only inspection | Existing tests and source review only | Not applicable | Existing non-default cleanup tests were inspected; QA did not modify configuration | Not applicable |

## Handoff

- **Current status:** One P2 finding is awaiting the owner's fix; read-only QA is complete.
- **What was already done:** Helper and six call sites reviewed; 65 focused no-model tests passed; deterministic CPU fake reproduced the SDXL cleanup gap.
- **What the next agent must do:** Fix independent Job/log closure and add a failure test, then rerun focused tests and PM's integrated gate.
- **What must not be repeated:** Do not execute the ignored old FLUX probe or promote no-model ownership checks into live GPU or service qualification.

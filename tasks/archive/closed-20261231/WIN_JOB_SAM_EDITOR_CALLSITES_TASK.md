> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# WIN-JOB Phase 2B: SAM and Editor Call Sites

## Task brief

- **Task name:** WIN-JOB-SAM-EDITOR-CALLSITES Phase 2B.
- **Responsible role:** Developer/DevOps.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; cross-platform process ownership, error teardown and evidence-bound launch paths require careful failure verification.
- **Objective:** Replace delayed Windows `Popen`-then-Job assignment at the SAM worker, editor worker and SDXL qualification child with the independently reviewed atomic Job helper. Linux keeps its current `Popen`/session path.
- **Current status:** `IMPLEMENTING`; helper Phase 2A focused QA passed. The three call sites still contain delayed assignment and their existing evidence is not qualified by the helper alone.
- **What was already done:** Phase 2A supplied `WindowsJob.spawn_project_python` and `WindowsOwnedProcess` with creation-time Job-list assignment, suspended membership check, explicit std-handle allowlist, bounded cleanup and one-child-per-Job admission. Independent QA passed its focused no-model checks.
- **Scope and affected files:** Only `src/image_correction/sam3_process.py`, `editor_process.py`, `editor_smoke.py`, focused tests for them, and this task brief. No helper, FLUX call-site, Gemini/config, Qwen mapping or model changes.
- **Expected output:** Each Windows launch owns a fresh Job and calls `spawn_project_python` with its existing validated project root, argv, cwd, environment, stdio mode, creation flags and kill bound. No fallback to unowned `Popen`. Teardown closes owned process handle/streams before the Job and preserves retryable unhealthy state on failure. Linux behavior is unchanged.
- **Acceptance criteria:** Real no-model Windows project-venv launcher/interpreter/grandchild ownership and reaping; injected creation/assignment, timeout, cancellation and cleanup failure tests; platform-neutral branch fakes for Linux CI; focused Ruff/Flake8/strict mypy and tests pass. No live model/GPU claim.
- **Constraints and security cautions:** No model inference, GPU, network or secrets. All test files and basetemp remain under the project root. Do not edit shared helper or any FLUX-owned source. Preserve evidence hashes; PM will requalify any stale reports after integration.
- **What must not be repeated:** Do not launch Windows children before Job association, call `assign` after `Popen`, silently fall back, close Job before the owned process, or report mock/no-model tests as live service qualification.

### Configuration impact

No new operational setting is introduced. SAM `Sam3ProcessConfig` already validates `project_root`, `request_timeout_seconds`, `shutdown_seconds` and `kill_seconds`; managed service wiring in `sam3_service.py` maps profile `sam3.worker_shutdown_seconds` and `sam3.worker_kill_seconds` into the process config. Editor `EditorProcessConfig` has the same validated fields; `editor_service.py` and `editor_smoke.py` map the selected local editor service profile's `worker_shutdown_seconds` and `worker_kill_seconds`. Phase 2B passes each existing `kill_seconds` as the helper's required `cleanup_timeout_seconds`; no hidden fixed bound is allowed. Command, cwd, environment and project-local stderr log retain their current caller-controlled values and validation. Windows `CREATE_NO_WINDOW`, atomic Job-list association, std-handle allowlisting and one-child Job reservation are safety/protocol invariants; Linux keeps existing `start_new_session`/parent-death behavior. Existing profiles and schema are unchanged. Tests must verify non-default kill bounds reach the helper, invalid/unavailable Windows helper fails without `Popen`, each stdio variant works, and Linux remains on the existing path. No model/provider/device/RAM/VRAM/concurrency/inference/quality choice changes.

QA amendment: `SubprocessQualificationRunner.close()` must independently attempt owned-process, Job and log cleanup even if an earlier close raises, preserve the first exception and keep teardown state unverified/retryable. This changes only error-path safety behavior; it introduces no setting, source default or profile change. Existing configured `kill_seconds` remains the only cleanup wait bound. Fault-injection tests must demonstrate Job/log close attempts, retained process ownership and an unsuppressed primary error.

## Completion report

Implementation completed in the three scoped call sites. Windows launches now use a fresh `WindowsJob.spawn_project_python` instead of `Popen` followed by `assign`. The owned process closes its process handle/streams before Job closure. The Linux `Popen`/session launch path remains. The SAM and editor allowlisted environments now deduplicate Windows-equivalent variable names because the atomic helper rejects a `SystemRoot`/`SYSTEMROOT` collision; values remain opaque and are not logged.

### Configuration audit

| Changed value or behavior | Configuration source and validation | Profile/example | Non-default or failure test | Literal classification |
| --- | --- | --- | --- | --- |
| SAM cleanup bound passed to Windows atomic launcher | `sam3.worker_kill_seconds` -> `Sam3ProcessConfig.kill_seconds`, positive finite config validation | Existing managed SAM profiles | `test_sam_windows_spawn_failure_never_falls_back_to_popen` overrides to 0.73 seconds | Configurable; no new literal in runtime |
| Editor worker cleanup bound passed to Windows atomic launcher | `editor.local.worker_kill_seconds` -> `EditorProcessConfig.kill_seconds`, positive finite config validation | Existing local-editor profiles | `test_editor_windows_spawn_failure_never_falls_back_to_popen` overrides to 0.73 seconds | Configurable; no new literal in runtime |
| Qualification child cleanup bound passed to Windows atomic launcher | Same local-editor process config, assembled by qualification setup | Existing local-editor profiles | `test_qualification_windows_spawn_failure_has_no_unowned_fallback` uses 0.7 seconds | Configurable; no new literal in runtime |
| Project root, child argv, cwd, project-local log, allowlisted environment and stdio | Existing process configs, `project_python`/`project_editor_python`, environment builders and project path validation; atomic helper additionally validates executable/containment and std-handle shape | Existing managed SAM and local-editor profiles | Windows real launcher/interpreter/grandchild tests for SAM/editor; failure fakes for all three sites; existing environment/path validation suite | Configurable path plus protocol-bound child arguments/std-handle modes |
| Windows Job creation-time ownership; no unowned fallback; fresh Job per child | Required invariant, enforced by `WindowsJob.spawn_project_python`; failure raises | No deployment setting | Three branch fakes reject `Popen` fallback; two native Windows descendant tests verify whole-tree membership/reap | Safety invariant |
| Windows hidden process flags; Linux session path | Existing `_worker_creation_flags`/`_creation_flags` and `start_new_session`; no user choice | No deployment setting | Existing flag failure tests and focused Windows/Linux process tests | OS/protocol-bound |
| Windows environment key casefold deduplication | Allowlist in `project_worker_environment` / `project_editor_environment`; atomic helper rejects duplicate casefold keys | No deployment setting | Focused real Windows SAM/editor tests previously failed on duplicate `SystemRoot`/`SYSTEMROOT`, now pass | OS safety invariant |
| Qualification teardown after an owned-process close failure | Existing `EditorProcessConfig.kill_seconds` bounds process wait; independent Job/log close has no new wait or setting | Existing local-editor profiles | `test_qualification_close_failure_still_attempts_job_and_log_cleanup` injects process close failure, verifies Job/log cleanup, primary error and retryable state | Safety invariant; no retained material literal |

### Verification and limitations

- Focused five-file suite: 95 passed on native Windows after the 0.73-second override assertions, using only project `.venv`, no models/GPU/network. It includes native launcher/interpreter/grandchild ownership, existing timeout/cancellation/cleanup tests, and platform-neutral spawn-failure fakes.
- Scoped Ruff, Flake8 and strict mypy passed for the three runtime files and edited tests (after formatting correction; the two 0.73-second test-only overrides do not affect source typing).
- Full integrated suite, branch coverage, Linux CI, model live inference and existing evidence requalification were not run by this assignee; PM owns those gates. The SDXL qualification child has a cross-platform fake no-fallback test, but no native no-model qualification run because the actual child invokes the live editor; the native Job descendant/stdio behavior is covered by the shared helper and SAM/editor tests.
- Independent QA found that qualification teardown stopped after a Windows owned-process close failure. The scoped repair attempts Job and log cleanup independently, leaves `_closed=False` and process ownership retained, and re-raises the original error. The 39-test smoke subset, scoped Ruff, Flake8, strict mypy and diff check passed after this repair; PM integrated gate is separate.

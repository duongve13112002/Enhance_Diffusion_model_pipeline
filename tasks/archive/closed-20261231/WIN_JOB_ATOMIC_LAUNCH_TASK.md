> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# WIN-JOB-ATOMIC-LAUNCH: Phase 2A helper

## Task brief

- **Task name:** WIN-JOB-ATOMIC-LAUNCH Phase 2A.
- **Responsible role:** DevOps/Developer.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; native process creation, inherited handles, and crash-safe ownership are security/lifecycle-critical.
- **Objective:** Add a reusable Windows helper that starts the project-venv Python inside a kill-on-close Job at process creation, before the venv launcher can spawn the real interpreter.
- **Current status:** `IMPLEMENTING` QA-fix pass after independent review; six existing call sites still use `Popen` then `WindowsJob.assign` and remain out of this phase.
- **What was already done:** N019 documents the race and official Windows API candidate. Read-only inspection confirmed Python 3.12 `Popen` closes the primary thread handle and does not expose a supported Job-list attribute.
- **Scope and affected files:** `sam3_process_ownership.py` (or a narrow Windows-only helper module), focused unit tests, and this task brief only. No call-site, FLUX runtime, profile, model, GPU, cloud, or secret changes.
- **Expected output:** Popen-like owned-process object with `pid`, `stdin`, `stdout`, `poll`, `wait(timeout)`, `terminate`, `kill`, and `close`; a Job method to spawn it atomically.
- **Acceptance criteria:** No process exists after injected pre-creation failure; real project-venv launch and descendant join the Job; assignment/creation failure cannot run an unowned descendant; only explicit standard handles are inheritable; timeout/cancellation cleanup reaps the process tree; Windows-specific live CPU tests and platform-neutral validation/fake tests pass.
- **Constraints and security cautions:** Windows 10+ Job-list API only; no `CREATE_BREAKAWAY_FROM_JOB` fallback; unsupported or incompatible parent Job fails closed. Linux remains unchanged. No model/network/secret access. Child executable must be the validated project `.venv/Scripts/python.exe`; command arguments, cwd and environment are validated. All test artifacts remain under the project root.
- **What must not be repeated:** No more speculative venv-launcher cleanup claims and no direct `Popen` plus delayed `assign` at integration time.

### Configuration impact

No new user-controlled configuration is introduced in Phase 2A. The executable and cwd derive from the existing validated project root and isolated `.venv` contract; command arguments and environment are supplied by the existing caller configuration. The `STARTUPINFOEX` Job-list and handle-list attributes, no-breakaway rule and kill-on-close are fixed safety/protocol invariants, not deployment defaults. Existing caller startup, shutdown and kill deadlines remain their validated configuration source; this helper accepts a caller-provided timeout for waits and does not embed an operational deadline. Example profiles therefore remain unchanged in Phase 2A. The later six-site integration must carry each caller's existing configuration impact and rerun hash-bound evidence.

### QA-fix Configuration impact (before runtime edits)

Independent QA found release-blocking cleanup failures: `WindowsOwnedProcess.close()` can leave streams and process handle open on termination/wait exceptions; post-creation rollback ignores termination/reap outcomes and may skip later closes; primary-thread `CloseHandle` is unchecked; and concurrent spawns can both reserve one Job. This fix changes no model/provider/path/device/resource/concurrency user choice and adds no new profile setting. The existing required `cleanup_timeout_seconds` remains the validated, caller-supplied upper bound for termination/reap attempts; Win32 Job ownership and one-child-per-Job reservation are fixed safety invariants. The helper must explicitly report unreaped/cleanup failure if Win32 denies control, retain a live process handle when needed for further recovery, but close all pipe streams reliably. Tests must cover non-default cleanup timeout, injected `TerminateJobObject`, `TerminateProcess`, `WaitForSingleObject`, `CloseHandle(hThread)` failures, and overlapping same-Job admission. Example profiles remain unchanged until call-site integration; those sites still source `worker_kill_seconds`/`kill_seconds` from validated service profiles.

### Second QA-fix Configuration impact (before runtime edits)

Independent QA reproduced three remaining P2 failures: a `BaseException` such as `KeyboardInterrupt` during `WindowsOwnedProcess.close()` escapes before process-handle recovery; `_finish` caches return code before `CloseHandle` confirms release; and a `BaseException` during spawn rollback can bypass later independent handle/descriptor cleanup. This pass introduces no new operational value or profile setting. Existing caller-supplied `cleanup_timeout_seconds` remains the only wait/reap bound; interrupt preservation and retryable handle-release state are safety invariants. Tests must inject `KeyboardInterrupt` at job termination and rollback, and a first-fail/second-success process-handle close, proving that no success-shaped cached exit masks the retained handle. No model/provider/path/device/resource/concurrency/inference/default change is authorized.

## Design and handle ownership

| Resource | Parent ownership | Child inheritance | Failure cleanup |
|---|---|---|---|
| Kill-on-close Job | `WindowsJob` | Never | Close Job; terminate any created child |
| Attribute-list buffer | One spawn call | Never | `DeleteProcThreadAttributeList` after initialization |
| Child standard handles | Temporary owned duplicate/pipe end | Only three handles in `HANDLE_LIST` | Close temporary child ends |
| Parent pipe ends | Returned owned process | Never | Close on failure or process close |
| Process handle | Returned owned process | Never | Terminate Job/process, wait, close on post-creation failure |
| Primary thread handle | Spawn call | Never | Close immediately after creation |

Use `CreateProcessW` with explicit application path, UTF-16 command line/environment, `EXTENDED_STARTUPINFO_PRESENT`, `CREATE_UNICODE_ENVIRONMENT`, `STARTF_USESTDHANDLES`, `PROC_THREAD_ATTRIBUTE_JOB_LIST` and `PROC_THREAD_ATTRIBUTE_HANDLE_LIST`. Also use `CREATE_SUSPENDED`, verify `IsProcessInJob` against the owned Job before `ResumeThread`, and terminate the suspended process on verification or resume failure. The Job-list attribute assigns the child at creation; suspension is a second fail-closed gate. Reject unavailable APIs or incompatible nested Job behavior before returning; never retry without Job membership. An extended `\\?\` drive alias is accepted only after project containment and `samefile()` identity against the isolated venv executable. Only canonical `=C:`-style Windows drive pseudo-environment keys are allowed to contain `=`.

## Planned tests

- Cross-platform argument/environment/path validation and fake WinAPI failures before `CreateProcessW`.
- Windows CPU live: project-venv launcher plus real interpreter and spawned descendant all remain Job-owned; Job close or termination reaps them.
- Windows CPU fault: invalid Job attribute or injected `CreateProcessW` failure yields no launched PID/marker/descendant; post-create wrapper failure terminates the Job tree.
- Windows handle inheritance: only intended std handles transfer; Job handle never transfers; stdin/stdout binary protocol, stderr log and DEVNULL modes work.
- Windows parent already in a Job: compatible nested case works or fails closed; never break away.
- No GPU, model, paid service or network used.

## Completion report

- **Work completed:** Added `WindowsJob.spawn_project_python` and `WindowsOwnedProcess` in `sam3_process_ownership.py`; added `test_windows_atomic_job_launch.py` with real no-model Windows children and cross-platform native-API doubles. Six call sites were not changed.
- **Result and evidence:** Before independent QA, Windows CPU suite passed with 2,368 passed, 17 skipped and branch-aware coverage 85.13%; that result predates the QA fixes and is historical only. After the second QA fix, focused ownership tests passed 65/65 in isolated project-local `.tmp/pytest-helper-p2b`; scoped Ruff, Flake8 and strict mypy passed. Full mypy passed. Full Ruff/Flake8 currently fail on two line-length violations in concurrently edited `tests/unit/test_gemini_call_ledger.py`, not in this scoped slice. A previous concurrent full-suite run failed (2,227 passed, 152 failed, 15 skipped; coverage 80.55%); the source was not proven, so the full gate remains **failed/pending PM integrated rerun**. No model, GPU, cloud, network or secret access.
- **Important changes and reasons:** Creation-time Job-list association removes the `Popen`-then-assign execution window. Explicit standard-handle allowlisting prevents inheriting the Job handle or unrelated handles. A suspended primary thread is checked for Job membership before execution. `WindowsOwnedProcess.close()` terminates an active owned Job within the caller-provided cleanup bound, unlike `Popen` handle-only cleanup.
- **Problems, risks and remaining work:** Independent QA found cleanup and concurrent-admission blockers in the first helper revision and three further P2s in its first QA fix. The second fix preserves `BaseException` after bounded cleanup, prevents cached exit status before process-handle closure, and continues independent spawn cleanup after rollback interruption. Independent QA re-review remains necessary. All six call sites still use delayed assignment; Phase 2A alone does not close their P1 race. Compatible nested parent Jobs were not separately live-certified. Linux CI has not been run locally. Whole-project Windows coverage is **not currently accepted** after the failed integrated run; do not lower its 85% threshold. Updating this helper invalidates the current FLUX HTTP implementation hash; changing `flux2_smoke.py`/`editor_process.py` later invalidates base/service/HTTP reports as applicable. No release or GPU qualification is claimed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Project root and isolated interpreter | Existing caller `project_root` and `project_root/.venv/Scripts/python.exe` | Root containment, existing `pyvenv.cfg`, `include-system-site-packages=false`, absolute argv executable, `samefile()` identity; no external path | Existing service profiles resolve one project root and `.venv`; no new Phase 2A setting | Synthetic non-default project root; wrong executable, relative executable, non-isolated venv and real extended-drive alias tests | Configurable path plus safety-bound venv identity |
| Command arguments, cwd and environment | Existing caller command/environment; no helper default | Nonempty text, no NUL, project-contained cwd, Windows 32,767 UTF-16-unit command/environment bounds, case-folded environment uniqueness, canonical `=C:` exception | Existing SAM/editor/FLUX launch profiles; no new Phase 2A setting | Malformed argument/key/value, duplicate key, empty/oversized environment and long command failure tests; non-default pseudo-key test | Configurable caller inputs; protocol-bound Windows encoding/size |
| Stdin/stdout/stderr mode and inherited handles | Existing caller stream contract | PIPE/DEVNULL for stdin/stdout; project-local writable log or DEVNULL for stderr; only three child standard handles in `HANDLE_LIST`; parent pipe ends and Job handle not inherited | Existing service worker/smoke modes; no new Phase 2A setting | Real PIPE+project log, DEVNULL, and fake handle-list inspection; invalid stream failure gate | Protocol-bound process I/O; safety-bound inheritance |
| Creation flags and Job association | Required explicit `creationflags` input; no new profile choice | Only zero or `CREATE_NO_WINDOW`; `JOB_LIST`, `CREATE_SUSPENDED`, membership check and no breakaway are mandatory | Existing Windows callers already choose `CREATE_NO_WINDOW`; no new Phase 2A setting | Real Windows launch with non-default `CREATE_NO_WINDOW`; unsupported flags fail; fake fault matrix including Job-list/handle-list/create/association/resume and primary-thread `CloseHandle` failure | Safety-bound Win32 protocol |
| Failure cleanup and wait deadline | Required `cleanup_timeout_seconds` from existing caller `kill_seconds` / `worker_kill_seconds` | Finite positive configured cleanup bound; wait timeout finite nonnegative or explicit `None` preserving Popen semantics; Win32 DWORD wait cap; unreaped handle retained with explicit failure for recovery; original `BaseException` preserved after cleanup | `configs/r1-private-flux-evaluation.example.yaml` `worker_kill_seconds`; SAM/editor caller profiles retain their own validated bounds | Live non-default 5-second cleanup and wait(0)/cancel; 0/infinite bound failures; extreme finite timeout; injected terminate failure, wait timeout, Job close failure, rollback API failures/recovery and `KeyboardInterrupt` tests | Configurable caller deadline; safety-bound fail-closed cleanup |
| One child per Windows Job | No user configuration; Job-instance ownership invariant | `RLock` serializes creation; one-shot reservation rejects a second or overlapping spawn even after first failure | No profile value; fixed safety invariant | Overlapping fake-thread test proves one native spawn and explicit rejection of the second | Safety-bound concurrency invariant |
| Exit status publication and process-handle release | No user configuration; Win32 process-handle lifecycle | `returncode` is cached only after successful `CloseHandle`; a failed close leaves the handle and retry path visible | No profile value; fixed safety invariant | First-failed/second-success `CloseHandle` fake test verifies first `poll()` raises and second actually retries rather than returning cached success | Safety-bound lifecycle invariant |

### Handoff

- **Current status:** Phase 2A second QA fix and no-model tests are implemented for independent re-review; full integrated coverage/static gate is not yet green; project launch sites remain unsafe until Phase 2B integration.
- **What was already done:** Native `CreateProcessW`/`STARTUPINFOEX` Job-list + handle-list + suspended membership gate; QA cleanup, one-child reservation and three second-pass P2 fixes; 65 focused Windows tests and scoped static/type gates passed. One integrated Windows suite failed as reported above.
- **What the next agent must do:** Independent QA re-review of Win32 structures/handles, retained recovery state and lifecycle. PM should run one stable integrated Windows/Ubuntu 85% coverage gate after concurrent shared edits freeze. Only then integrate assigned call sites with configured `kill_seconds`, preserve Linux `Popen`, update implementation-hash source lists if necessary, add caller-specific failure tests and rerun stale FLUX evidence.
- **What must not be repeated:** Do not use `Popen(CREATE_SUSPENDED)` without a retained thread handle, `Popen`-then-assign, untested `lpAttributeList={"job_list": ...}` or fallback outside the Job. Do not claim live GPU or full correction qualification from these no-model tests.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Review: R3-PRECFIX Attempt 1

**Reviewer Role:** Cross-family reviewer (high risk: process lifecycle and evidence binding)  
**Review Target:** R3-PRECFIX attempt 1 (`notes/src.diff`, `notes/R3_PRECFIX_TASK.md`)  
**Verdict:** **PASS**

---

## 1. Executive Summary & Verdict

The fix in R3-PRECFIX attempt 1 resolves the live qualification failure on Windows where the Python virtual environment launcher executable (`.venv/Scripts/python.exe`) executes as an intermediate launcher process with a distinct PID from the actual Python interpreter writing the precision marker.

Previously (under R3-PREC a2 commit `41fe018`), `editor_smoke.py` and `flux2_smoke.py` required strict equality `precision_owner["process_id"] == Popen.pid`. On Windows, this caused genuine qualification runs to be refused with `Flux2QualificationError` because the interpreter PID (`49212`) differed from the launcher PID (`68208`).

The new implementation introduces `resources.precision_owner_in_tree(observed, owned_process_ids)`, which validates that the marker's `process_id` is an exact `int` belonging to the allowlist of process IDs observed by the parent in its owned tree while the child ran:
- On Windows: the Popen PID plus all members returned by `self._job.process_ids()` (Windows Job Object).
- On Linux: the Popen PID plus all members returned by `linux_process_group_ids(child_pid)` (procfs scan for matching process group and session).

All 7 concrete edge cases trace to secure, fail-closed outcomes, and a sweep of `src/` identified no unaddressed sites with this bug class. The change introduces no new configuration settings, adhering strictly to the safety-bound configuration audit.

**Final Verdict: PASS** (0 blocking P0–P2 findings).

---

## 2. Concrete Input Traces

### Trace 1: Marker PID of a process outside the job
- **Concrete Input:**
  - `child_pid = 100` (Popen launcher PID).
  - During polling, `self._job.process_ids()` yields `(100, 200)`.
  - Parent sets `observed_process_ids = {100, 200}`.
  - Child evidence report contains foreign marker: `fragment.precision_owner = {"schema_version": "torch-owned-cudnn-v1", "process_id": 9999, "policy": False, "owner_id": "0123456789abcdef0123456789abcdef", "entrypoint": "editor_smoke"}` where PID `9999` belongs to an external system process.
- **Trace:**
  1. `validate_precision_owner(fragment.precision_owner, ...)` in [src/image_correction/resources.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/resources.py#L446-L462) verifies structure, closed keys, valid hex `owner_id`, valid entrypoint, and `type(process_id) is int and process_id > 0`.
  2. In `precision_owner_in_tree(fragment.precision_owner, observed_process_ids)` ([src/image_correction/resources.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/resources.py#L465-L475)):
     - `process_id = 9999`.
     - `type(process_id) is int` evaluates to `True`.
     - `9999 in {100, 200}` evaluates to `False`.
     - Returns `False`.
  3. Parent runner checks:
     - In [src/image_correction/editor_smoke.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/editor_smoke.py#L443-L446): `if not precision_owner_in_tree(...): raise EditorLiveSmokeError("SDXL ownership belongs to a process outside the child tree")`.
     - In [src/image_correction/flux2_smoke.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/flux2_smoke.py#L506-L509): `if not precision_owner_in_tree(...): raise Flux2QualificationError("FLUX ownership belongs to a process outside the child tree")`.
- **Observed:** Refused with explicit error `"outside the child tree"`.
- **Expected:** Refused (fail closed).

---

### Trace 2: PID that joins the tree only after the last poll
- **Concrete Input:**
  - `child_pid = 100`.
  - While `self._process.poll() is None`, the loop observes `observed_process_ids = {100}`.
  - After the final poll inside `while self._process.poll() is None:`, the child process exits (`poll()` returns `0`).
  - An untracked or late process with PID `250` was never observed during any poll tick while `poll() is None`.
  - The evidence report reports `process_id = 250`.
- **Trace:**
  1. The polling loop terminates because `self._process.poll()` evaluates to `0`.
  2. No post-exit polling of `self._job.process_ids()` occurs.
  3. `observed_process_ids` contains only `{100}`.
  4. Parent executes `precision_owner_in_tree({"process_id": 250}, {100})`.
  5. `250 in {100}` evaluates to `False`.
  6. Parent raises `EditorLiveSmokeError` / `Flux2QualificationError` (`"outside the child tree"`).
- **Observed:** Refused.
- **Expected:** Refused (fail closed). Per [notes/R3_PRECFIX_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/notes/R3_PRECFIX_TASK.md#L14): *"A PID that was never observed is refused, even one that joined the tree later or after exit."*

---

### Trace 3: Child that exits before the first poll
- **Concrete Input:**
  - `child_pid = 100`.
  - `observed_process_ids` is initialized to `{child_pid}` (`{100}`) before entering the loop.
  - The child exits instantaneously before the first evaluation of `while self._process.poll() is None:`.
  - On the first check, `self._process.poll()` returns `0`.
  - Inside the child, interpreter PID was `200`, and written report has `process_id = 200`.
- **Trace:**
  1. The while loop condition `self._process.poll() is None` evaluates to `False` on the very first iteration.
  2. The loop body is never entered; `self._job.process_ids()` / `linux_process_group_ids` is never queried.
  3. `observed_process_ids` remains `{100}` (the Popen PID).
  4. Parent checks `precision_owner_in_tree({"process_id": 200}, {100})`.
  5. `200 in {100}` is `False`.
  6. Parent raises `EditorLiveSmokeError` / `Flux2QualificationError` (`"outside the child tree"`).
- **Observed:** Refused if reported PID is `200`; accepted only if reported PID is `100` (`POPEN_PID`).
- **Expected:** Refused. This exact case is specified in [notes/R3_PRECFIX_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/notes/R3_PRECFIX_TASK.md#L36) and asserted in [tests/unit/test_precision_owner_tree.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/tests/unit/test_precision_owner_tree.py#L284-L298) (`test_child_exiting_before_first_poll_binds_only_the_popen_pid`). In real runs, qualification takes multiple seconds/minutes to load Diffusers/PyTorch and execute diffusion steps, so `poll() is None` runs across multiple 0.2s iterations. If a child exited before the first poll, the parent cannot verify what happened and fails closed.

---

### Trace 4: PID reuse after a child exits
- **Concrete Input:**
  - Child runs under launcher `100` and interpreter `200`.
  - Parent observes `observed_process_ids = {100, 200}` across poll iterations.
  - Child completes inference, writes `fragment.precision_owner` with `process_id = 200`, and exits.
  - Subsequently, process `200` is reaped. The OS kernel reassigns PID `200` to a new, unrelated process on the system.
  - Parent then calls `self._process.wait()`, reads the child report from `output_directory`, and validates ownership.
- **Trace:**
  1. The report file (`qualification-child.json` or `flux2-generation-*.json`) was created and fsynced inside the runner's isolated project directory (`output_directory`) by the genuine child before exit.
  2. The external process assigned recycled PID `200` has no write access or handles to the parent's closed files or private memory.
  3. Parent calls `precision_owner_in_tree(report.precision_owner, {100, 200})`:
     - `report.precision_owner["process_id"] == 200`.
     - `200 in {100, 200}` is `True`.
  4. Validation passes because the parent legitimately witnessed PID `200` inside its Job Object during the run.
  5. Furthermore, upon exit, `self.close()` ensures all handles in the Job Object are closed, and `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` ensures no orphaned child survived.
- **Observed:** Child evidence accepted. External process cannot forge evidence or hijack verification.
- **Expected:** Correctly accepted with no vulnerability to PID reuse.

---

### Trace 5: Linux grandchild that calls `setsid`
- **Concrete Input:**
  - On Linux, parent spawns child leader with PID `100` (`start_new_session=True`).
  - Child leader forks grandchild with PID `200`.
  - Grandchild invokes `os.setsid()` (creating a new session and process group `200`).
  - Grandchild writes precision marker with `process_id = 200`.
- **Trace:**
  1. In the parent polling loop ([src/image_correction/editor_smoke.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/editor_smoke.py#L423-L427)), on Linux `self._job is None`, so it calls `linux_process_group_ids(100)`.
  2. In `linux_process_group_ids(leader_pid=100)` ([src/image_correction/sam3_process_ownership.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/sam3_process_ownership.py#L109-L135)):
     - Iterates `/proc/{pid}/stat`.
     - Parses `fields[2]` (pgrp) and `fields[3]` (session).
     - Checks `if int(fields[2]) == leader_pid and int(fields[3]) == leader_pid: members.add(int(entry.name))`.
  3. For grandchild `200`, both `fields[2]` (pgrp) and `fields[3]` (session) equal `200 != 100`.
  4. The condition evaluates to `False`. Grandchild `200` is NOT added to `members`.
  5. `linux_process_group_ids(100)` returns `(100,)`.
  6. `observed_process_ids` contains `{100}`.
  7. Parent checks `precision_owner_in_tree({"process_id": 200}, {100})`.
  8. `200 in {100}` is `False`.
  9. Parent raises `EditorLiveSmokeError("SDXL ownership belongs to a process outside the child tree")`.
- **Observed:** Refused.
- **Expected:** Refused (fail closed). A process that calls `setsid()` escapes the session/process group boundary and can no longer be reaped by `os.killpg(child_pid, ...)`. Refusing it preserves safety invariants.

---

### Trace 6: A bool, float or string PID
- **Concrete Input:**
  - Case A: `{"process_id": True}`
  - Case B: `{"process_id": 200.0}`
  - Case C: `{"process_id": "200"}`
  - Case D: `{"process_id": None}`
- **Trace:**
  1. Pre-validation in `validate_precision_owner` ([src/image_correction/resources.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/resources.py#L453-L454)):
     - Checks `type(observed["process_id"]) is not int or observed["process_id"] <= 0`.
     - In Python, `type(True) is bool` (not `int`). Raises `ValueError("Precision ownership is inconsistent")`.
     - `type(200.0) is float` (not `int`). Raises `ValueError`.
     - `type("200") is str` (not `int`). Raises `ValueError`.
     - `type(None) is NoneType` (not `int`). Raises `ValueError`.
  2. Direct evaluation in `precision_owner_in_tree` ([src/image_correction/resources.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/resources.py#L474)):
     - `process_id = observed.get("process_id")`
     - Evaluates `type(process_id) is int and process_id in owned_process_ids`.
     - For `True`: `type(True) is int` -> `False` (even though `isinstance(True, int)` is `True`, `type()` rejects bools).
     - For `200.0`: `type(200.0) is int` -> `False`.
     - For `"200"`: `type("200") is int` -> `False`.
     - For `None`: `type(None) is int` -> `False`.
- **Observed:** Returns `False` in `precision_owner_in_tree` and raises `ValueError` in `validate_precision_owner`.
- **Expected:** Refused. Explicitly tested in `test_precision_owner_tree_requires_exact_int_member`.

---

### Trace 7: `job.process_ids()` raising or overflowing inside polling loop and cleanup execution
- **Concrete Input:**
  - Inside the while loop in `editor_smoke.py`, `self._job.process_ids()` raises `ProcessOwnershipError("Windows job process count exceeded its bound")` (e.g. from Win32 `ERROR_MORE_DATA` / 234 when assigned process count exceeds `MAX_OWNED_PROCESSES = 4096`).
- **Trace:**
  1. In [src/image_correction/editor_smoke.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/editor_smoke.py#L378-L448):
     ```python
     try:
         ...
         while self._process.poll() is None:
             ...
             observed_process_ids.update(self._job.process_ids() ...)
             ...
     finally:
         self.close()
     ```
  2. The `ProcessOwnershipError` is raised on line 424.
  3. The while loop terminates abruptly and execution enters the `finally:` block: `self.close()`.
  4. In `self.close()` ([src/image_correction/editor_smoke.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/editor_smoke.py#L473-L525)):
     - Checks `if isinstance(process, WindowsOwnedProcess): process.close()`.
     - `WindowsOwnedProcess.close()` ([src/image_correction/sam3_process_ownership.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/sam3_process_ownership.py#L465-L547)):
       - Calls `self._job.terminate()`.
       - Reaps the process with `self.wait(...)`.
       - Closes stdin/stdout pipes.
       - Closes the process handle with `CloseHandle`.
     - Next in `editor_smoke.py`: `if self._job is not None: self._job.close()`.
     - `WindowsJob.close()` ([src/image_correction/sam3_process_ownership.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/sam3_process_ownership.py#L339-L386)):
       - Closes the Win32 Job Object handle (`CloseHandle`).
       - Because `LimitFlags = 0x2000` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) was set at creation, Windows kernel terminates any remaining processes assigned to the Job.
     - Closes `self._log` stream.
     - Sets `self._closed = True`, `self._process = None`.
  5. In caller `run_sdxl_editor_live_smoke` ([src/image_correction/editor_smoke.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/editor_smoke.py#L598-L625)):
     - Catches the exception in `except BaseException as error: failure = error`.
     - Executes `runner.close()` in `finally:`.
     - Writes failure evidence to `sdxl-editor-qualification-failure.json` with `process_teardown_complete: True` and `passed: False`.
     - Re-raises the original `ProcessOwnershipError`.
- **Observed:**
  - Exception is propagated truthfully.
  - No qualification capability or evidence is minted.
  - All processes in the Job are terminated and reaped.
  - All Windows handles and log files are closed.
  - Teardown completes cleanly; nothing is left running.
- **Expected:** Complete cleanup and failure propagation.

---

## 3. Sweep of `src/` for Child-Reported PID Comparisons

Every file in `src/` was swept for comparisons between child-reported PIDs and parent `Popen` / expected PIDs (the same bug class).

| File : Line | Description of Comparison | Bug Class Status | Notes / Resolution |
|---|---|---|---|
| [src/image_correction/editor_smoke.py:443](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/editor_smoke.py#L443) | `if not precision_owner_in_tree(fragment.precision_owner, observed_process_ids):` | **Fixed** (was wrong in R3-PREC a2) | Previously checked `fragment.precision_owner["process_id"] != child_pid`. Changed to check membership in `observed_process_ids`. Now correctly accommodates Windows venv launcher child. |
| [src/image_correction/flux2_smoke.py:506](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/flux2_smoke.py#L506) | `if not precision_owner_in_tree(generation.precision_owner, observed_process_ids):` | **Fixed** (was wrong in R3-PREC a2) | Previously checked `generation.precision_owner["process_id"] != pid`. Changed to check membership in `observed_process_ids`. Now correctly accommodates Windows venv launcher child. |
| [src/image_correction/resources.py:474](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/resources.py#L474) | `type(process_id) is int and process_id in owned_process_ids` | **Correct** | Helper function `precision_owner_in_tree`. Enforces exact integer type and membership in parent-observed tree. |
| [src/image_correction/resources.py:481](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/resources.py#L481) | `owner.process_id != os.getpid()` | **Correct** | Inside child process in `torch_precision_ownership`. Verifies in-process singleton was initialized by current process (`os.getpid()`). Not a parent-child comparison. |
| [src/image_correction/sam3_process_ownership.py:147](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/sam3_process_ownership.py#L147) | `os.getppid() != expected_parent` | **Correct** | In Linux child inside `establish_linux_parent_death`. Verifies parent PID against expected parent before setting `prctl(PR_SET_PDEATHSIG, SIGKILL)`. |
| [src/image_correction/linux_process_ownership.py:926](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/linux_process_ownership.py#L926) | `os.getppid() != parent_pid` | **Correct** | In Linux guardian subreaper process. Verifies guardian's parent matches caller before establishing custody root. |
| [src/image_correction/sam3_process.py:248](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/sam3_process.py#L248) | `return self._process.pid` | **Correct** | Private resource sampling only. Child worker communicates via framed protocol over pipes; no PID is reported in responses or compared by parent. |
| [src/image_correction/editor_process.py:596-603](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/editor_process.py#L596-L603) | `return self._job.process_ids()` | **Correct** | Queries owned process IDs for RSS memory enforcement. Worker communicates via framed protocol (`read_generation_frames`); no child PID is reported or compared. |
| [src/image_correction/flux2_reference_smoke.py:282](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/flux2_reference_smoke.py#L282) | `_digest(data) != child_report["raw_output_sha256"]` | **Correct** | Verifies candidate output digest against child report. Child does not report precision marker or PID. |
| [src/image_correction/qwen_smoke.py:257](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/precfix-review-g/src/image_correction/qwen_smoke.py#L257) | `[item.owned_pid for item in pool.supervisors if item.owned_pid is not None]` | **Correct** | Queries supervisor `owned_pid` property (Popen PID of `llama-server`) for RSS sampling. `llama-server` is a native C++ binary, not a python venv launcher, and writes no Python precision marker. |

**Sweep Summary:** No other sites in `src/` compare a child-reported PID against a Popen PID. The only two sites were in `editor_smoke.py` and `flux2_smoke.py`, both of which are addressed by this fix.

---

## 4. Findings Table

| ID | Severity | File : Line | Bug Class | Concrete Input | Observed vs Expected | Minimal Fix |
|---|---|---|---|---|---|---|
| - | - | - | - | - | - | - |

*No P0, P1, or P2 findings identified.*  
*All 7 edge cases fail closed as designed, and the venv launcher PID discrepancy is correctly resolved.*

---

## 5. Coverage Table

| Component / Requirement | Traced In Review | Unit Test Coverage | Status |
|---|---|---|---|
| Launcher vs Interpreter PID acceptance on Win32 | Yes (Section 2, Traces 1 & 4) | `test_precision_owner_tree.py::test_owner_inside_owned_tree_is_accepted` (win32, POPEN_PID & LAUNCHED_INTERPRETER_PID) | Covered |
| Launcher vs Interpreter PID acceptance on Linux | Yes (Section 2, Traces 1 & 4) | `test_precision_owner_tree.py::test_owner_inside_owned_tree_is_accepted` (linux, POPEN_PID & LAUNCHED_INTERPRETER_PID) | Covered |
| Foreign PID outside tree rejected (SDXL runner) | Yes (Section 2, Trace 1) | `test_precision_owner_tree.py::test_owner_outside_owned_tree_fails_closed` (editor runner) | Covered |
| Foreign PID outside tree rejected (FLUX runner) | Yes (Section 2, Trace 1) | `test_precision_owner_tree.py::test_owner_outside_owned_tree_fails_closed` (flux runner) | Covered |
| Child exit before first poll binds Popen PID only | Yes (Section 2, Trace 3) | `test_precision_owner_tree.py::test_child_exiting_before_first_poll_binds_only_the_popen_pid` | Covered |
| Exact integer type required (reject bool, float, str, None) | Yes (Section 2, Trace 6) | `test_precision_owner_tree.py::test_precision_owner_in_tree_requires_exact_int_member` | Covered |
| Late PID joining after polling loop exits | Yes (Section 2, Trace 2) | Handled by monotonic loop polling; verified in Trace 2 | Covered |
| Linux grandchild calling `setsid` escapes group and is refused | Yes (Section 2, Trace 5) | Verified by `linux_process_group_ids` procfs pgrp/session check in Trace 5 | Covered |
| Job enumeration exception / overflow cleanup | Yes (Section 2, Trace 7) | Verified by `try...finally: self.close()` & `_reap_active_child()` in Trace 7 | Covered |
| Delta test suite passing without regression | N/A (Inspected task results) | `tests/unit/test_precision_owner_tree.py` (22 passed) | Verified |

---

## 6. Audit & Assumptions Disclosure

1. **Live GPU Execution:** Live GPU qualification was marked `not_run` in this CPU review session per review instructions ("run no commands unless the task says so; default to CPU"). Live GPU requalification on the 8 GB runner is scheduled for the next READY-8GB step following merge.
2. **Assumption Label (Win32 Job Object membership):** It is assumed based on documented Win32 Job Object behavior (`CreateJobObjectW`, `AssignProcessToJobObject`) that all child processes spawned by a process within the Job inherit Job membership unless explicitly created with `CREATE_BREAKAWAY_FROM_JOB` (which is not permitted in the launcher flags).
3. **Assumption Label (Linux procfs structure):** It is assumed that the target Linux deployment mounts standard `/proc` conforming to the Linux kernel format where `/proc/[pid]/stat` field 3 is process group ID and field 4 is session ID after the command name.

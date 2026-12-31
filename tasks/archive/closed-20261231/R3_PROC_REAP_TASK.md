> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Exited child still reads as running on Windows: reap checks fail (R-261)

Branch `r3-proc-reap` from 367e01ba. Blocks the demo 656 FLUX requalification (step 04).

## Evidence (worker s-demo, `.tmp/demo656/R3_DEMO_656_RUN_TASK.md`, 15:31)

| Item | Value |
|---|---|
| Failure | `flux2-live-qualification` ended `ResourceReturnError` twice (404.6 s, 401 s); all 4 case groups ran; VRAM back to 0 MiB each time |
| Check | `src/image_correction/flux2_smoke.py:540` `reaped = pid is not None and _process_rss_bytes(pid) is None`, refused at `:707-709`; `_resources_returned` was True |
| Measured | an in-memory diagnostic wrapper logged `_process_rss_bytes(pid)` = 32768 for all four exited child PIDs |
| History | last passing base report `runs/r3-gpu4/smoke517-requal-1031f/flux-base/flux2-qualification.json` (2026-11-04); `qwen_smoke.py` has no diff since bf703a84; OS now Windows 11 10.0.26300 (whether it changed since 11-04: unmeasured) |

## PM reading (code, not run)

`qwen_smoke.py:796-840` `_process_rss_bytes` on Windows: `OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ)` then `GetProcessMemoryInfo`; it never asks whether the process has terminated. A terminated process object stays openable while any handle to it is open (suspect: the parent's `subprocess.Popen` handle), so the helper can return a residual working set. Callers that treat "RSS is None" as "process gone": `flux2_smoke.py:540`, `flux2_private_http.py:2458`, `images_edit_qualification.py:4172`, `editor_smoke.py:436, 476`, `sam3_smoke.py:632`, `editor_process.py:1311`, `qwen_smoke.py:787`.

## Step 0

### Measured (Windows 11 10.0.26300, Python 3.12.10, project `.venv`, scripts `.tmp/reap/repro.py`, `probe2.py`, `probe3.py`)

| Case | `_process_rss_bytes(pid)` | exit state (`WaitForSingleObject(SYNCHRONIZE,0)`, `GetExitCodeProcess`) |
|---|---|---|
| running venv child (`Popen` alive) | 4,374,528 / 4,378,624 | wait 0x102 (timeout), code 259 |
| running base-python child | 10,403,840 | wait 0x102, code 259 |
| killed + waited, `Popen` object alive | 28,672 | wait 0x0 (signalled), code 1 |
| same, after `Popen._handle.Close()` and `del`+`gc` | 28,672 | not read |
| naturally exited, never polled / after `poll()` | 32,768 / 32,768 | not read |
| killed, +0 s / +1 / +5 / +15 s, `Popen` handle closed (venv and base python) | 32,768 at every point | wait 0x0, code 1 at every point |
| raw `CreateProcessW` child, both returned handles closed, +0/+30/+60 s | 32,768 at every point | not read |
| pid that never existed (4000001) | None | n/a |

Reading: the PM suspect (the parent's `Popen` handle) is **not** the cause. With every handle of this process closed, the exited process object stays openable for at least 60 s, so another holder outside this process keeps it (unidentified: no handle tool used; why 2026-11-04 passed is `unmeasured`). The exit state is the reliable signal in every row (wait signalled, code != 259), independent of who holds the object. Exit code 259 can also be a real exit value, so the wait, not the code alone, decides.

### Callers of `_process_rss_bytes` ("None" read as "gone") and proposed disposition

| Caller | Use | Disposition |
|---|---|---|
| `flux2_smoke.py:540` | reaped = rss is None | fixed by the helper |
| `flux2_private_http.py:2458` | all children None | fixed by the helper |
| `images_edit_qualification.py:4172` | all pids None | fixed by the helper |
| `editor_smoke.py:436, 476` | sample while running / rss after exit | fixed by the helper |
| `sam3_smoke.py:632` | child rss list | fixed by the helper |
| `editor_process.py:1311` | drop None readings | fixed by the helper |
| `qwen_smoke.py:787` | `process_running = rss is not None` | fixed by the helper |

### Other liveness probes in `src/`, `tools/` (class sweep, code read, not run)

| Probe | Reads exit state? | Disposition |
|---|---|---|
| `ocr_supervisor.py:61` Windows | yes (wait 0) | correct; POSIX `os.kill(pid,0)` counts a zombie as alive (unmeasured, no Linux here) |
| `gemini_reference_smoke.py:1714` Windows | exit code == 259 only | correct unless a process exits with code 259; POSIX zombie as above |
| `vast_host.py:2618` `_pid_alive` | POSIX, treats `/proc` state Z as gone | correct; the model for the POSIX branch |
| `cli_worker.py:541`, `test_slot.py:43` (PM tools) | exit code == 259 | outside `src/` scope; report only |
| `sam3_process_ownership.py` | wait + exit code on owned handles | correct; not a liveness-by-open probe |
| `scripts/r3_ocr/ocr_live_round.py:764` `psutil.pid_exists` | psutil (Windows: OpenProcess then exit-code check) | not read in the installed psutil yet; check in the fix step |

### Unknowns and questions (ranked)

1. Which process holds the exited object (unmeasured; cannot change the fix, but explains why 11-04 passed). Plan: leave it, record as unmeasured. Ask the PM only if wanted measured with a handle tool (none installed; I will not install one).
2. Is `OpenProcess(0x400|0x10|0x100000)` (adds SYNCHRONIZE) granted for every child the callers probe (same user, same session)? Measured yes for my own children; a pid of another user would be refused and read None (same as today).
3. POSIX zombie reading of `/proc/<pid>/status` VmRSS: a zombie has no `VmRSS:` line, so the current branch likely already returns None (`unmeasured`: WSL is not installed). Plan: add a `State: Z` check anyway and test it with a labelled double (fake status text through a path-reading seam), CI Ubuntu is the live check.
4. Shared helper placement: keep `_process_rss_bytes` in `qwen_smoke.py` (name and import sites unchanged), no new module.
5. Whether to also harden `ocr_supervisor`/`gemini_reference_smoke` POSIX zombie handling: out of this task unless PM says so (report only).

### Plan (checkable finish line)

1. `qwen_smoke._process_rss_bytes` Windows: open with `0x400|0x10|0x100000`; `WaitForSingleObject(handle, 0) != WAIT_TIMEOUT (0x102)` returns None before `GetProcessMemoryInfo`; wait failure (0xFFFFFFFF) returns None (fail closed for "running"? no: unknown state returns None only if the call itself failed, consistent with the existing failed-read path). POSIX: parse `State:` and return None for `Z`/`X`.
2. Config impact: None, behavioural fix of an observation helper, no user-selectable value; OS constants (`PROCESS_QUERY_INFORMATION`, `PROCESS_VM_READ`, `SYNCHRONIZE`, `WAIT_TIMEOUT`) are protocol-bound.
3. Tests (new file `tests/test_process_rss_reap.py`): real child running reads > 0; killed child with its `Popen` alive reads None; never-existed pid reads None (Windows and POSIX); labelled double for the Windows wait-signalled case with a still-openable handle, and for the POSIX `State: Z` text; a regression test that fails on the current code (killed child, Popen alive).
4. Mutants (3-6) on the changed lines on a scratch copy: drop the wait check; invert the wait comparison; drop SYNCHRONIZE; drop the Z check; run through `test_slot.py`.
5. Run the listed suites as one foreground pytest through `test_slot.py`, `-n 2`, `-p no:cacheprovider`, basetemp `.tmp/reap/bt`; Ruff, `ruff format --check`, mypy on changed files; remove `.tmp/reap` scratch.

## Result (fix done; PM rulings applied: fail closed, None only on WAIT_OBJECT_0)

Change: `src/image_correction/qwen_smoke.py` `_process_rss_bytes`: Windows opens with `QUERY_INFORMATION|VM_READ|SYNCHRONIZE`, returns None only when `WaitForSingleObject(h, 0) == WAIT_OBJECT_0`; any other wait result (incl. WAIT_FAILED) goes on to the memory read as before; POSIX branch uses new `_rss_from_proc_status` (State Z/X reads None). New tests `tests/unit/test_process_rss_reap.py` (15 passed, 1 POSIX-only skipped on Windows). Configuration impact: None (observation helper; constants protocol-bound).

Before/after `_process_rss_bytes` (same repro script): killed child, Popen alive 28672 -> None; +1 s 28672 -> None; Popen handle closed / del+gc 28672 -> None; naturally exited 32768 -> None; running child 4,374,528 -> 4,395,008 (positive); never existed None -> None.

Mutants (scratch copy, focused file via test_slot): M0 HEAD code, M1 drop wait, M2 invert, M3 failed wait reads gone, M4 drop SYNCHRONIZE, M5 drop Z, M6 ignore State, M7 timeout 1 ms: 8 of 8 killed (control 15 passed, 1 skipped).

Suites (one command, `-n 2`): 507 passed, 19 skipped (editor_process live tests need the root .venv, absent in a worktree), 4 failed: `test_editor_smoke::test_capability_loader_refuses_each_changed_profile_criterion[fixture_plan]`, three `test_images_edit_qualification` (OpenAIImagesEditConfig missing required fields). The same 4 fail identically with the HEAD `qwen_smoke.py` (run on a scratch copy: 4 failed, 4 passed), so they pre-exist and are unrelated. `not_run`: `config_profiles`, `digest_pins`, `changed_module_importers` (no tracked test file of that name, same finding as R3_INT_LMF_TASK.md:123); POSIX zombie live check (no Linux/WSL here: Ubuntu CI).
Ruff check: All checks passed. `ruff format --check`: "2 files already formatted". mypy: "Success: no issues found in 2 source files".

Callers (all fixed by the one helper): flux2_smoke.py:540, flux2_private_http.py:2458, images_edit_qualification.py:4172, editor_smoke.py:436/476, sam3_smoke.py:632, editor_process.py:1311, qwen_smoke.py:787.
Report-only: `scripts/r3_ocr/ocr_live_round.py:764` `psutil.pid_exists` (psutil 7.2.2, C-implemented on Windows, measured: running True; killed + Popen alive False; never existed False) is correct. POSIX `os.kill(pid, 0)` in `ocr_supervisor.py:77` and `gemini_reference_smoke.py:1739` counts a zombie alive (unmeasured); `gemini_reference_smoke.py` Windows trusts exit code 259 alone; `cli_worker.py:541`, `test_slot.py:43` PM tools same exit-code form. Holder of the exited object stays `unmeasured` (PM ruling 1).

Process note: the three repro probes were run directly with the project `.venv` interpreter, not through `test_slot.py` (they were single-process scripts, not pytest); every started child was waited/killed by its recorded handle, nothing left running. Tool calls used for Step 0: 10.


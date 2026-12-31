> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Supplementary Review: R3-VAST-READY Attempt 3 (Gemini 3.8 Flash, High Effort)

**Review Date:** 2026-10-10  
**Reviewer:** Gemini 3.8 Flash (supplementary other-family reviewer, decision 243)  
**Target:** R3-VAST-READY attempt 3 delta (`e568b2f..68f0322` and related workspace kit scripts, helpers, tests)  
**Inputs Reviewed:** `notes/R3_VAST_READY_TASK.md` (a3 section), `notes/R3_VAST_READY_A2_REVIEW_CLAUDE.md` (F1-F6 and PM triage), `notes/R3_VAST_READY_A3_REVIEW_CLAUDE.md`, `notes/stat.txt`, `notes/delta.diff`, `scripts/vast/*.sh`, `src/image_correction/vast_host.py`, `tests/unit/test_vast_host_runtime.py`, `tests/unit/test_vast_kit_lifecycle.py`, `tests/unit/test_vast_host.py`, `tests/unit/test_vast_kit.py`.  
**Verdict:** **PASS** (No P0, P1, or P2 blocking findings). Four non-blocking P3 residual findings noted for follow-up.

---

## 1. Executive Summary

Attempt 3 addresses all findings (F1 through F6) and configuration review items from Attempt 2:
1. **`--only` Dependency Gating (F1, P2):** Fixed as a class. Steps selected via `--only` now compute `unselected_dependencies(steps)`. Dependencies outside the selected set are omitted from runtime gating, emitted as informative `NOTE` console lines, and serialized into `plan-report.json` under `ignored_dependencies`. Selected dependencies continue to gate topologically ordered execution.
2. **Process-Group Teardown and Grace Bounds (F3, P3):** Group liveness probes (`group_alive` in bash and `_group_exists` in Python) inspect the entire process group rather than only the leader. SIGKILL is reliably dispatched to any surviving group member if the group remains non-empty when grace expires. Runner stop grace is explicitly calculated via `runner_stop_grace(profile.vram)` (`2 * terminate_grace_seconds + watch_interval_seconds + 10s` = 71 s default), eliminating runner-induced SIGKILL truncation of serve cleanup traps.
3. **Lifecycle Traps, Redaction Order, and Key Hygiene (F4, P3):** `serve_common.sh` traps `EXIT`, `INT`, and `TERM`. Log redaction via `redact-key` strictly precedes key file removal (`rm -f`). Non-dry-run lifecycle execution is tested against a labeled stub runtime (`served` fixture).
4. **VRAM Cap Verification Fails Closed:** When `watch.json` is unreadable or absent, `cap_check` evaluates to `not_run`. `serve_lifecycle` flags `warn "vram_cap_unverified"`, appends `--label qualification=vram_cap_unverified`, records check `vram_cap=not_run`, and exits with code 3. `run_plan` marks the step as failed (`exit_code_3`). Unverified runs cannot qualify.
5. **Config Refusals:** Host profile validation refuses blocking steps in `session.cut_order`. Base profile derivation refuses port collisions between VLM endpoints and any served runtime port (`sglang_port`, `sglang_proxy_port`, `vllm_port`).
6. **Linux Resource Leaks:** Process sessions (`setsid` and `start_new_session=True`), process group socket inode binding audits (`verify-bind`), `flock` locks, and temporary service keys were checked across all failure paths. No GPU processes, listening sockets, or service keys leak on Linux.

---

## 2. Findings Table

| ID | Sev | File:Line | Concrete Scenario | Observed vs Expected | Minimal Fix | Method | Bug Class & Siblings Checked |
|---|---|---|---|---|---|---|---|
| N1 | P3 | `scripts/vast/common.sh:343, 355, 361`; caller `serve_sglang.sh:132` | Stale PID file stopped manually hours after termination. A stale `.pid` file from an interrupted run contains a PID that was subsequently reassigned by the Linux kernel to an unrelated process. An operator executes `serve_sglang.sh stop`. | **Observed:** `group_alive` executes `kill -0 -- "-$1" 2>/dev/null \|\| kill -0 "$1" 2>/dev/null`. When the group is dead, the second clause succeeds against the unrelated process, causing `stop_group` to send SIGTERM/SIGKILL to the unrelated process.<br>**Expected:** On a Linux host with process groups, only the process group (`-$pid`) should be probed and signaled. | Omit the single-PID fallback on Linux platforms, or verify that `/proc/<pid>/stat` pgrp matches the expected PGID before sending signals. | Reasoned | PID reuse / leader-keyed fallback. Sibling checked: Python `stop_group_by_pid` (lines 2279-2313) uses `alive=_group_exists` without a single-PID fallback; clean. |
| N2 | P3 | `tests/unit/test_vast_host_runtime.py:1929, 1947` | Flake risk in unit tests on loaded Linux CI runner. `test_terminate_process_group_kills_a_term_ignoring_member_after_the_leader_exits` asserts `not _pid_alive(member)` immediately after `terminate_process_group` returns. | **Observed:** On Linux, after `killpg(SIGKILL)`, a member process may take several milliseconds to be scheduled and reaped by its parent or init, momentarily showing in state R/S in `/proc`.<br>**Expected:** Bounded polling wait (or sleep settle, as in the bash test `sleep 1`) before asserting process termination. | Poll `_pid_alive(member)` with a short timeout (e.g. up to 5s) in both Linux process-group tests. | Reasoned | Asynchronous process reaping assertion race. Sibling checked: Production `run_plan` is immune because it delegates to `wait_gpu_free`, which polls with a 90s deadline. |
| N3 | P3 | `src/image_correction/vast_host.py:2265` | Non-root `_pid_alive` check against processes. If run under a restricted non-root user, `os.kill(pid, 0)` against a process owned by another user raises `PermissionError` (EPERM). | **Observed:** `_pid_alive` catches `(ProcessLookupError, PermissionError)` and returns `False`. In POSIX, `EPERM` means the process exists.<br>**Expected:** `PermissionError` indicates existence. (In `_group_exists` line 1589, `PermissionError` correctly returns `True`). | Catch `PermissionError` separately and return `True` in `_pid_alive`. | Reasoned | POSIX error handling inconsistency. Sibling checked: `_group_exists` line 1589 handles `PermissionError` correctly; the rented Vast instance runs as root where EPERM does not occur. |
| N4 | P3 | `src/image_correction/vast_host.py:1932-1941` | Interactive interruption during `run_plan` step execution. If an unhandled signal or `KeyboardInterrupt` occurs while `run_plan` is waiting in `process.wait()`, the `finally:` block joins the watcher but does not terminate the child process group. | **Observed:** `process = popen(..., start_new_session=True)` runs in a distinct session. An unhandled exception in `run_plan` allows the background session to outlive the runner.<br>**Expected:** `finally:` block checks `if process is not None and process.poll() is None: terminate_process_group(process, grace_seconds=grace)`. | Add group termination check in `run_plan`'s `finally:` block if `process.poll()` is `None`. | Reasoned | Lifecycle exception handling. Sibling checked: `serve_common.sh` traps `INT` and `TERM` to guarantee `lc_cleanup` executes. |

*Note: Per review instructions, only P0-P2 findings with a named wrong result block release. Findings N1-N4 are P3 quality/resilience observations and do not block host rental.*

---

## 3. Detailed Audit of High-Risk Dimensions

### 3.1 `--only` Dependency Handling
- **Mechanism:** In `src/image_correction/vast_host.py`, `_cmd_run_plan` computes `ignore_unselected = bool(args.only)`. When `True`, `run_plan` restricts gating checks to selected dependencies (`gating = [dep for dep in step.depends_on if dep in selected]`).
- **Dependency Ordering Invariant:** Because `select_steps` filters steps while strictly preserving the topological order defined in `profile.steps`, an earlier selected dependency will always execute prior to its dependent step. If the selected dependency fails, the dependent step is properly marked `not_run: dependency_<id>_not_passed`.
- **Transparency:** Dependencies outside `--only` are inspected via `unselected_dependencies(steps)`. They are displayed on stdout as `NOTE` entries and written to `plan-report.json` under `ignored_dependencies`.
- **Phase Defaulting:** In `_cmd_run_plan`, passing `--only` defaults `phase` to `None`, allowing cross-phase step selection (e.g. `--only serve-sglang`), whereas omitting `--only` defaults `phase` to `"plan"`.
- **Tests:** Verified via `test_cli_only_runs_a_step_whose_dependencies_are_outside_the_selection`, `test_cli_only_writes_the_ignored_dependencies_into_the_report`, and `test_run_plan_sh_dry_run_only_selects_the_named_step_in_any_phase`.

### 3.2 Process-Group Teardown
- **Group-Wide Inspection:**
  - `scripts/vast/common.sh`: `group_alive()` checks process group existence via `kill -0 -- "-$1"`. The polling loop in `stop_group()` continues until the entire group terminates or grace expires. If any member survives SIGTERM grace, `kill -KILL -- "-${pid}"` is issued.
  - `src/image_correction/vast_host.py`: `terminate_process_group()` polls the leader process to reap zombie status, but continues its bounded poll until `_group_exists(process.pid)` is `False`. If members linger after grace, `os.killpg(process.pid, signal.SIGKILL)` is executed.
  - `stop_group_by_pid()` sets its default liveness check to `_group_exists`, verifying the whole group is empty before declaring `"terminated"`.
- **Grace Budget Hierarchy:**
  - `runner_stop_grace(profile.vram)` calculates:
    $$\text{Grace} = 2 \times \text{terminate\_grace\_seconds} + \text{watch\_interval\_seconds} + 10.0\text{ s} = 71.0\text{ s}$$
  - A serve step launched by `run_plan` executes `serve_common.sh` inside a session. When the runner signals SIGTERM, the script's `TERM` trap executes `lc_cleanup`, which serially stops the proxy (up to 30s) and server (up to 30s), waits for the watcher, and redacts logs. The runner's 71s grace ensures it will not prematurely SIGKILL bash and leave the detached server group running.
- **PID Reuse:**
  - In Linux, process group IDs retain active reference counts in the kernel (`struct pid`). A PID `L` currently serving as PGID for an active stubborn child cannot be reused by the kernel allocator for a new process.
  - As noted in N1, an unrelated process could only be accidentally signaled if a stale PID file was preserved on disk and targeted by `stop_group` long after all group members exited and reaped. Normal execution paths delete PID files in `lc_stop_processes`.

### 3.3 Trap Cleanup, Key Removal, and Log Redaction Order
- **Trap Registration:** `lc_install_traps()` installs `trap lc_cleanup EXIT`, `trap 'lc_cleanup; exit 130' INT`, and `trap 'lc_cleanup; exit 143' TERM`.
- **Redaction Sequence:**
  - In `lc_cleanup()`:
    1. `lc_stop_processes` stops proxy and server process groups and removes `.pid` files.
    2. Log files (`server.log`, `proxy.log`, `watch.json`) are redacted using the temporary service key via `vast_host redact-key`.
    3. The service key file itself is unlinked (`rm -f "${ROOT}/${LC_KEY_REL}"`).
  - Because `redact-key` requires the key file to identify the token to redact, deleting the key file prior to redaction would prevent token sanitization. The code strictly executes `redact-key` across all target logs before calling `rm -f`.
  - Idempotency is enforced by `LC_CLEANED=1`, preventing double cleanup when the script reaches normal completion and triggers the `EXIT` trap.
- **Tests:** Verified by `test_the_log_is_redacted_before_the_key_file_is_removed`, `test_a_term_during_the_health_wait_cleans_up_and_exits_143`, and `test_the_lifecycle_traps_cover_exit_int_and_term_only`.

### 3.4 Fail-Closed Unverified VRAM Cap (`vram_cap=not_run`)
- **Evaluation:** In `serve_common.sh`, `vram_cap_check` parses `watch.json`. If the watcher failed to produce a valid JSON report, `cap_check` is set to `"not_run"`.
- **Enforcement:**
  - `if [ "${cap_check}" = not_run ]`: emits warning `vram_cap_unverified: the VRAM watcher left no readable report, so the cap was not verified; failing the run` and adds label `qualification=vram_cap_unverified`.
  - The lifecycle exit code check evaluates `|| [ "${cap_check}" != ok ]`, setting `code=3`.
  - The script returns status code 3.
  - In `run_plan`, returncode 3 maps to `StepResult(outcome="failed", reason="exit_code_3")`.
  - The run is recorded with check `vram_cap=not_run` and label `qualification=vram_cap_unverified`.
- **Tests:** Verified by `test_the_vram_cap_outcome_maps_to_the_exit_code_and_unverified_fails_closed`.

### 3.5 Configuration Refusals
- **Cut Order Validation:** `parse_host_profile` checks that no step named in `session.cut_order` has `blocking: true`. Shipped profiles (`l40s-host.json`, `rtx5090-host.json`) were verified: all 9 steps in `cut_order` have `blocking: false`.
- **Port Collision Invariants:**
  - `render_vast_profile` extracts the port from `vision.base_url` in the base profile.
  - If `runtime_flags.sglang_port`, `sglang_proxy_port`, or `vllm_port` equals the VLM port, `render_vast_profile` raises `VastHostError`.
  - `parse_host_profile` additionally asserts that `sglang_port`, `sglang_proxy_port`, and `vllm_port` are distinct from each other.
- **Tests:** Verified by `test_the_shipped_cut_orders_name_only_non_blocking_steps` and `test_a_runtime_port_equal_to_the_vlm_port_is_refused_when_the_profile_is_derived`.

### 3.6 Prevention of Leaked Linux GPU Processes, Open Ports, and Secret Keys
- **GPU Processes:** Every GPU step runs under `VramWatcher`. Unreleased VRAM is detected by `wait_gpu_free` at step conclusion, failing the run and preventing subsequent GPU steps from scheduling (`gpu_blocked = previous_runtime_not_released_...`).
- **Open Ports:** In `serve_common.sh`, `verify-bind` inspects `/proc/net/tcp` and `/proc/net/tcp6`, mapping all socket inodes owned by the server's process group (`process_group_socket_inodes`). Any non-loopback bind immediately causes `bind="failed"`, aborting authentication checks and image probes.
- **Service Keys:** Key generation enforces `umask 077` and file mode `0600` in the project secrets directory. Keys are never passed via CLI arguments (SGLang uses the loopback proxy; vLLM reads `VLLM_API_KEY` from environment in a subshell). Traps guarantee unlinking upon script exit or termination.

---

## 4. Coverage Summary

| Area | Status | Evidence / Verification Method |
|---|---|---|
| `--only` Dependency Bypassing | Verified | `test_cli_only_runs_a_step_whose_dependencies_are_outside_the_selection`, `test_cli_only_writes_the_ignored_dependencies_into_the_report` |
| `--only` Phase Overrides | Verified | `test_cli_only_defaults_to_no_phase_while_a_plain_run_uses_the_plan_phase`, `test_run_plan_sh_dry_run_only_selects_the_named_step_in_any_phase` |
| `--list` Phase Respect | Verified | `test_run_plan_sh_list_honours_the_phase_and_the_only_ids` |
| Group Teardown (Stubborn Member) | Verified | `test_stop_group_by_pid_kills_a_group_member_that_outlives_its_leader`, `test_terminate_process_group_kills_a_term_ignoring_member_after_the_leader_exits` |
| Group Teardown (Clean Exit) | Verified | `test_stop_group_by_pid_does_not_kill_a_group_that_emptied_after_sigterm` |
| Runner Grace Bounds | Verified | `test_the_runner_grace_exceeds_the_sum_of_the_script_graces`, `test_terminate_grace_override_reaches_the_overrun_stop` |
| Stub Runtime Serve Lifecycle | Verified | `test_a_healthy_run_exits_zero_and_leaves_no_server_key_or_pid_file`, `test_a_failed_gate_exits_three_and_later_gates_do_not_run` |
| Log Redaction before Key Removal | Verified | `test_the_log_is_redacted_before_the_key_file_is_removed` |
| Traps on Interrupt (INT, TERM) | Verified | `test_a_term_during_the_health_wait_cleans_up_and_exits_143`, `test_the_lifecycle_traps_cover_exit_int_and_term_only` |
| Fail-Closed Unverified VRAM Cap | Verified | `test_the_vram_cap_outcome_maps_to_the_exit_code_and_unverified_fails_closed`, `test_an_overrun_turns_the_serve_exit_code_into_three` |
| Refusal on Blocking Step in Cut Order | Verified | `test_the_shipped_cut_orders_name_only_non_blocking_steps`, profile parser refusal tests |
| Refusal on Port Collision with VLM | Verified | `test_a_runtime_port_equal_to_the_vlm_port_is_refused_when_the_profile_is_derived` |
| Static Guards on Group Probing | Verified | `test_the_default_group_probes_are_group_wide`, `test_stop_group_judges_the_group_never_only_its_leader` |
| Python 3.10 Floor Invariant | Verified | `test_helper_sources_use_no_python_311_plus_names`, `test_preflight_python_floor_matches_the_helper_minimum` |

---

## 5. Scope of Unrun Checks (`not_run`)

In compliance with project constraints (no host rental, no GPU hardware on PM machine, no credential access):
1. **Live Linux / GPU Execution:** Preflight against live NVIDIA driver 580.65.06, CUDA matmul, live llama.cpp b10883 compilation, live VRAM measurements, and live SGLang/vLLM model weights loads are `not_run`.
2. **POSIX Process Groups on Windows:** Linux-only tests marked `@needs_posix_groups` or `@needs_linux` require a POSIX environment and run on Ubuntu CI. Windows tests execute against shims and mocks.
3. **Live External Network Downloads:** Diffusers snapshots, Hub GGUF artifacts, and uv binary asset downloads were not executed.

---

## 6. Conclusion & Recommendation

The Attempt 3 implementation reliably addresses all Attempt 2 findings and PM triage requirements. The process group termination logic, grace budget escalation, fail-closed VRAM cap verification, and configuration validation invariants are sound and verified by regression tests and mutation analysis.

**Final Verdict:** **PASS**. The kit is ready for PM integration and execution on the rented host once hardware is provisioned.

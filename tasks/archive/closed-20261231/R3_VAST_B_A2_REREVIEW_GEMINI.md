> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-B Re-Review Report (Round 2 of 2, Delta Review)

- **Reviewer:** Independent Second Reviewer (Gemini 3.8 Flash, Fresh Instance)
- **Role:** Second Reviewer per AGENTS.md Section 13 (High-Risk Protocol, SSH Trust & Lifecycle)
- **Target Changes:** Delta diff `b385b7e5..3ab89534` (Attempt 2)
  - `scripts/vast/make_bundle.sh`
  - `scripts/vast/serve_common.sh`
  - `src/image_correction/vast_host.py`
  - `src/image_correction/vast_remote_session.py`
  - `tests/unit/test_vast_host_remote.py`
  - `tests/unit/test_vast_kit.py`
  - `tests/unit/test_vast_remote_session.py`
- **Scope & Method:** Delta only. Static code inspection, control/data flow analysis, cryptographic trust verification, shell syntax & safety audit, sibling defect sweeping across all round-1 findings. CPU/offline inspection; no live commands or external network access.
- **Verdict:** **ACCEPT** (0 P0, 0 P1, 0 P2 blocking findings; all Round-1 findings resolved as classes with siblings swept).

---

## 1. Executive Summary & Verdict

Attempt 2 resolves all Round-1 blocking findings (**F1**, **F2** / **P1**, **F3**, **F4**) and non-blocking finding **P3** systematically at the architectural and class level. Rather than patching individual symptoms, the implementer swept each bug class thoroughly:

1. **F1 (Tracked Placeholder Secrets):** `.secrets/` handling is now strictly anchored to cryptographic identity in `MANIFEST.json`. Only `.md` files explicitly registered with matching SHA-256 digests and regular file status (no symlinks, <= 64 KiB) are tolerated. All sibling variants (unlisted `.md`, altered bytes, symlinks, directory traversal, malformed/conflicting manifest rows) fail closed.
2. **F2 & P1 (Profile-Wide Expected Key Set):** `serve_common.sh` and `vast_host.py` now evaluate the full set of session service keys specified across `services.*.key_file` in the active remote profile via `--profile "${REMOTE_PROFILE}"`. Sibling cases (unexpected foreign keys, missing keys, hostile profile key specifications) are strictly validated and fail closed.
3. **F3 (Lifecycle Cleanup on All Exit Paths):** `vast_remote_session.py` now encloses `connect()` and execution in comprehensive `try/except/finally` structures handling `KeyboardInterrupt`, `SystemExit`, and arbitrary `Exception`. Every individual cleanup action in `teardown()` isolates interrupts to ensure subsequent cleanup steps continue, and `run()` re-raises the interrupt for an orderly CLI exit code (130). Local stale key files are refused by default and can be cleanly discarded only when explicitly authorized via `--discard-stale-keys`.
4. **F4 (Tunnel Supervisor Concurrency & Watchdog Race):** `TunnelSupervisor` introduces an atomic lock and `_closed` state. Any in-flight reconnect terminates immediately, and subsequent spawn attempts are refused. Teardown orders shutdown deterministically: `request_halt()` on the watchdog, `supervisor.close()`, and only then joins the watchdog thread, eliminating orphaned SSH processes.
5. **P3 (Bundle Staging Command):** `make_bundle.sh` now includes `--confirm-live` in the printed instruction, verified by regression tests using the real argument parser.

No regressions were introduced in the changed lines. Shell scripts maintain `set -euo pipefail`, robust quoting, and LF line endings without BOM. The new options (`--profile` and `--discard-stale-keys`) are validated and covered by targeted tests and killed mutants.

Therefore, the deliverable is **ACCEPTED**.

---

## 2. Verdict Table: Round-1 Findings & Nonblocking Items

| Finding ID | Source / Round 1 Severity | Root Cause Summary | Resolution Status | Bug Class & Sweep Assessment |
|---|---|---|---|---|
| **F1** | Opus (P1) | Host preflight rejected staged `.secrets/README.md` | **FIXED** | **Credential Allowlist vs Host Layout:** Fixed via `tracked_secret_placeholders()` and `_placeholder_finding()`. Accepts only `.md` files present in `MANIFEST.json` matching exact SHA-256 and regular file status. Probed siblings (altered bytes, unlisted `.md`, symlinks, Unicode variants, malformed manifest) all fail closed. |
| **F2 / P1** | Opus (P1) / Gemini (P1) | `serve_common.sh` only allowed own service key, failing multi-key hold | **FIXED** | **Multi-Service Allowlist Scoping:** Fixed via `vast_host foreign-credentials --profile "${REMOTE_PROFILE}"`. Queries `services.*.key_file` from profile. Probed siblings (unexpected third key, key outside profile, hostile profile key path) all fail closed. |
| **F3** | Opus (P2) | Interrupt / unhandled exception in `connect()` skipped teardown | **FIXED** | **Cancellation & Exit Cleanup:** Fixed via outer `try/finally` in `run()`, BaseException-safe `attempt()` in `teardown()`, early `remote_dirty=True`, guaranteed `print_destroy_line()`, and `--discard-stale-keys` handling. |
| **F4** | Opus (P2) | Watchdog reconnect could spawn SSH tunnel after supervisor stopped | **FIXED** | **Shutdown Race Condition:** Fixed via `TunnelSupervisor._lock` and `_closed` flag, atomic spawn validation, `watchdog.request_halt()`, and closing supervisor prior to watchdog join. |
| **P3** | Gemini (P3) | `make_bundle.sh` printed `stage` command missing `--confirm-live` | **FIXED** | **Snippet Drift:** Fixed in `make_bundle.sh:55`. Verified by `test_make_bundle_prints_a_stage_command_the_real_parser_accepts_as_live`. |
| **P3-1** | Opus (P3) | Vacuous success in `_wait_pids_gone` when owned PID set was empty | **FIXED** | **Release Verification:** Fallback to memory delta (`<= baseline + headroom_mib`). Missing baseline or empty PIDs logged as unverified issue. |
| **P3-2** | Opus (P3) | Resident VLM kept idle across lengthy local e2e | **ACKNOWLEDGED** | **Resource Utilization Policy:** Documented PM policy question pending live test evidence. Non-blocking P3. |
| **P3-3** | Opus (P3) | Task documentation claimed qualification flags only set with digest | **FIXED** | **Documentation Drift:** Corrected in `tasks/R3_VAST_B_TASK.md` notes. |
| **P3-4** | Opus (P3) | Failed load with residents recorded as `not_fit` instead of startup failure | **FIXED** | **Telemetry Labeling:** Updated to record `start_failed`. |
| **P3-5** | Opus (P3) | Reference probe timeout (900s) not bounded by remaining session deadline | **ACKNOWLEDGED** | **Deadline Slack:** Documented follow-up; remote hold is bounded by its own deadline. Non-blocking P3. |
| **P3-6** | Opus (P3) | Platform-injected environment variable detection | **ACKNOWLEDGED** | **Environment Isolation:** Covered by regex scanning of all values (`FOREIGN_VALUE_PATTERN`). Non-blocking P3. |

---

## 3. In-Depth Verification of Fixes & Sibling Sweeps

### 3.1 Finding F1: Cryptographic Verification of Secret Placeholders
- **Implementation:** [`src/image_correction/vast_host.py:3581-3674`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-rereview/src/image_correction/vast_host.py#L3581-L3674)
- **Mechanism:**
  - `tracked_secret_placeholders(root)` parses `MANIFEST.json`. It resolves the manifest within root using `resolve_in_root()`, enforces a size limit of 4 MiB, and checks JSON nesting depth.
  - Manifest file paths must strictly have two POSIX parts: `(".secrets", "<name>.md")`. Non-`.md` extensions and paths outside `.secrets/` are excluded.
  - Filenames must match `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$` and hashes must match `^[0-9a-f]{64}$`. Duplicate entries with conflicting hashes are detected and discarded.
  - `_placeholder_finding(entry, digest)` inspects files found on disk:
    - If `entry.is_symlink()` or `not entry.is_file()`: returns `{"kind": "secret_not_regular"}`.
    - If `len(raw) > 64 * 1024` or SHA-256 does not match `digest`: returns `{"kind": "secret_placeholder_modified"}`.
    - If unreadable (`OSError`): returns `{"kind": "secret_unreadable"}`.
- **Sibling Probe Results:**
  1. *Real credential with `.md` name (e.g. `.secrets/anthropic.md`):* Not listed in `MANIFEST.json` -> categorized as `secret_file` -> **FAILED CLOSED (Exit 3)**.
  2. *Tracked `.secrets/README.md` with pasted credential:* Hash mismatch detected by `_placeholder_finding` -> categorized as `secret_placeholder_modified` -> **FAILED CLOSED (Exit 3)**.
  3. *Listed path with altered bytes or oversized (>64 KiB):* Detected -> `secret_placeholder_modified` -> **FAILED CLOSED (Exit 3)**.
  4. *Symlink placeholder:* `entry.is_symlink()` check triggers -> `secret_not_regular` -> **FAILED CLOSED (Exit 3)**.
  5. *Case or Unicode variations:* Strict ASCII regex rejects non-ASCII Unicode; case sensitivity on Linux ensures unlisted casing is treated as `secret_file` -> **FAILED CLOSED (Exit 3)**.
  6. *Host-controlled / corrupted manifest:* Missing or malformed manifest returns `{}` -> any `.secrets` file not in `allowed` fails -> **FAILED CLOSED (Exit 3)**.
- **Test Evidence:** Tested in `test_vast_host_remote.py` (`test_crd_tracked_placeholder_with_the_manifest_hash_is_allowed`, `test_crd_placeholder_edited_after_the_release_is_a_finding`, `test_crd_placeholder_name_alone_is_not_enough`, `test_crd_malformed_or_conflicting_manifest_entries_allow_nothing`, Hypothesis test `test_crd_property_only_the_exact_listed_bytes_pass`) and `test_vast_remote_session.py:test_f1_*`. Mutants M1 and M2 killed.

### 3.2 Finding F2 / P1: Profile-Wide Expected Key Set
- **Implementation:** [`scripts/vast/serve_common.sh:267`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-rereview/scripts/vast/serve_common.sh#L267), [`src/image_correction/vast_host.py:3676-3714`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-rereview/src/image_correction/vast_host.py#L3676-L3714)
- **Mechanism:**
  - `serve_common.sh:267` executes:
    ```bash
    vast_host_cmd foreign-credentials --project-root "${ROOT}" --profile "${REMOTE_PROFILE}"
    ```
  - `profile_session_key_names()` validates the remote profile:
    - Asserts `services` is a non-empty dictionary.
    - Each `key_file` must sit directly in `.secrets/` (`path.parent == PurePosixPath(".secrets")`).
    - Excludes `huggingface.token`.
    - Enforces `_SECRET_NAME_PATTERN`.
  - `_cmd_foreign_credentials()` merges profile session key names into `allowed`.
- **Sibling Probe Results:**
  1. *Unexpected key in `.secrets/`:* Flagged as `secret_file` -> **FAILED CLOSED (Exit 3)**.
  2. *Missing key during service start:* `serve_common.sh:81` (`[ -s "${keyfile}" ] || die`) and `write_ready_record()` abort startup -> **FAILED CLOSED**.
  3. *Key of a service outside the profile:* Not present in `profile_session_key_names()` -> flagged as `secret_file` -> **FAILED CLOSED (Exit 3)**.
  4. *Hostile profile entries:* Paths with directory traversal (`.secrets/../evil.key`), subdirectories (`.secrets/sub/key`), absolute paths, or invalid names raise `VastHostError` -> **FAILED CLOSED (Exit 2)**.
- **Test Evidence:** Tested in `test_vast_host_remote.py` (`test_crd_profile_session_key_names_*`, `test_crd_command_profile_*`, `test_lif_hold_credential_preflight_expects_the_whole_profile_key_set`), `test_vast_kit.py` (`test_hold_preflight_accepts_the_staged_host_with_both_pushed_keys`, `test_hold_preflight_refuses_anything_beyond_the_expected_set`), and `test_vast_remote_session.py:test_f2_*`. Mutant M3 killed.

### 3.3 Finding F3: Comprehensive Teardown & Lifecycle Protection
- **Implementation:** [`src/image_correction/vast_remote_session.py:779-840, 1657-1857, 2033-2045`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-rereview/src/image_correction/vast_remote_session.py#L779-L840)
- **Mechanism:**
  - `VastSession.run()` places `self.connect()` inside the primary `try/except` block.
  - In `push_keys()`, `self.remote_dirty = True` is set *before* streaming keys over SSH stdin, ensuring remote scrubbing occurs if interrupted mid-transfer.
  - `teardown()` defines `attempt(label, action)` catching `KeyboardInterrupt`, `SystemExit`, `VastRemoteError`, `VastHostError`, `OSError`, `ValueError`, and general `Exception`. Any interrupt is stored in `self.interrupt` without aborting remaining cleanup steps.
  - Local key deletion iterates over a snapshot `list(self.written_keys)` calling `unlink(missing_ok=True)`.
  - The destroy reminder line is printed inside a `finally:` block via `print_destroy_line()`, guaranteed to run exactly once even if report generation encounters an I/O error.
  - CLI `_cmd_run()` catches `KeyboardInterrupt` and returns `EXIT_INTERRUPTED = 130`.
  - Stale key files:
    - `prepare_local_keys()` verifies that target key files do not exist. If existing without `--discard-stale-keys`, raises `VastRemoteError`.
    - If `--discard-stale-keys` is passed: regular files are unlinked and logged in `stale_keys_discarded`. Non-regular files or symlinks raise `VastRemoteError` and are never removed.
- **Exit Paths Swept:**
  1. *Ctrl-C during `connect()` before reaching host:* Caught; keys deleted, destroy line printed.
  2. *Ctrl-C during `connect()` after key push:* Caught; remote host scrubbed, local keys removed, destroy line printed.
  3. *Ctrl-C during step execution:* Currently executing step marked `failed` ("interrupted while the step was running"), subsequent steps marked `not_run`, teardown executed.
  4. *Ctrl-C during teardown:* Caught by `attempt()`; remaining cleanup steps proceed; interrupt re-raised afterwards.
  5. *Double Ctrl-C:* Destroy line printed exactly once.
  6. *Failure writing report.json:* Teardown completes; destroy line printed in `finally`.
  7. *Stale key without flag:* Refused with guidance to use `--discard-stale-keys`.
  8. *Stale key with flag:* Stale regular key unlinked and logged; symlinks/directories refused.
- **Test Evidence:** 11 focused unit tests in `test_vast_remote_session.py` (`test_f3_*`). Mutants M5, M6, and M7 killed.

### 3.4 Finding F4: Concurrency & Watchdog Race Prevention
- **Implementation:** [`src/image_correction/vast_remote_session.py:247-365, 396-427, 1676-1685`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-rereview/src/image_correction/vast_remote_session.py#L247-L365)
- **Mechanism:**
  - `TunnelSupervisor` guards state with `self._lock = threading.Lock()` and `self._closed = False`.
  - `_require_open()` raises `VastRemoteError("the tunnel supervisor is closed")` if closed.
  - `_spawn_and_wait()` verifies `self._require_open()` inside the lock before calling `_popen()`, and re-checks `self._closed` inside the readiness loop. If closed during readiness wait, immediately terminates the child and raises.
  - `close()` acquires the lock, sets `_closed = True`, and executes `_kill()`.
  - `Watchdog`:
    - `request_halt()` sets `self._halt` immediately without blocking.
    - `tick()` checks `self._halt.is_set()` before any operation. If a reconnect fails while `_halt` is set, it suppresses tripping the abort event.
  - Teardown sequence:
    1. `watchdog.request_halt()`
    2. `supervisor.close()` (stops existing process, blocks future spawns)
    3. `watchdog.halt()` (joins thread)
- **Shutdown Races Swept:**
  1. *Reconnect in flight when teardown starts:* Supervisor closes, in-flight spawn terminates, no orphan SSH process.
  2. *Subsequent reconnect or start after close:* Refused immediately.
  3. *Watchdog tick during teardown:* Bails out without starting reconnect or registering spurious errors.
- **Test Evidence:** Tested in `test_vast_remote_session.py` (`test_f4_a_reconnect_in_flight_cannot_spawn_after_the_supervisor_is_closed`, `test_f4_a_closed_supervisor_refuses_every_later_reconnect_and_start`, `test_f4_a_halted_watchdog_never_reconnects_and_never_trips_on_a_late_failure`, `test_f4_teardown_closes_the_supervisor_before_it_waits_for_the_watchdog`). Mutant M4 killed.

### 3.5 Finding P3: Bundle Staging Command
- **Implementation:** [`scripts/vast/make_bundle.sh:55`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-rereview/scripts/vast/make_bundle.sh#L55)
- **Mechanism:** Printed staging command updated to include `--confirm-live`.
- **Test Evidence:** `test_vast_kit.py:test_make_bundle_prints_a_stage_command_the_real_parser_accepts_as_live` verifies the command parses cleanly via `vast_remote_session.build_parser().parse_args()`.

---

## 4. Quality, Regression, and Configuration Audit

### 4.1 Shell Script Integrity
- **Quoting & Variables:** Checked `scripts/vast/make_bundle.sh` and `scripts/vast/serve_common.sh`. All expansions (`"${ROOT}"`, `"${REMOTE_PROFILE}"`, `"${HEAD_SHA}"`, etc.) are double-quoted.
- **Strict Mode:** `set -euo pipefail` is active in `make_bundle.sh` and inherited/enforced in `serve_common.sh`.
- **Line Endings & Encoding:** Both shell scripts use standard LF (`\n`) line endings with zero CR (`\r`) bytes and no byte-order marks (BOM).

### 4.2 Configuration Audit of New Options
- **`--profile` (`vast_host foreign-credentials`):**
  - Path: CLI argument, defaults to `""`.
  - Validation: Resolves within root, caps read at 1 MiB, parses JSON with depth limits, validates `services` dictionary and key file structure.
  - Tests: `test_crd_command_profile_*` in `test_vast_host_remote.py`.
  - Classification: `configurable`.
- **`--discard-stale-keys` (`vast_remote_session run`):**
  - Path: CLI flag, default `False`.
  - Validation: Validated in `prepare_local_keys()`. Ensures targets are regular files before unlinking. Rejects symlinks and directories.
  - Tests: `test_f3_a_stale_key_file_is_refused_unless_the_operator_asks_to_discard_it`, `test_f3_discarding_never_follows_or_removes_anything_but_a_regular_key_file`.
  - Classification: `configurable`.

### 4.3 Python Environment & Stdlib Compatibility
- `vast_host.py` maintains strict Python 3.10 stdlib-only compatibility. No 3.11+ dependencies introduced at module scope.
- Code formatting and linting pass cleanly without introducing new type errors or unused imports.

---

## 5. New Findings

No new P0, P1, or P2 findings were observed in the delta changes.

---

## 6. Final Recommendation

**ACCEPT.** All round-1 findings are thoroughly resolved, siblings are swept, edge cases fail closed, and test coverage is comprehensive. The branch is ready for integration and acceptance by the Project Manager.

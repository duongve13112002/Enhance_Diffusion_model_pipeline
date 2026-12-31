> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-B Review Report (Option B: Remote Vast.ai Service Kit)

- **Reviewer:** Independent Reviewer (Gemini 3.8 Flash, Fresh Instance)
- **Role:** First Reviewer per AGENTS.md Section 13 (High-Risk Protocol, SSH Trust & Lifecycle)
- **Date:** 2026-10-11
- **Target Changes:** `delta.diff` across `vast_host.py`, `vast_remote.py`, `vast_remote_session.py`, `scripts/vast/*`, `configs/profiles/l40s-remote.json`, and associated test suites.
- **Verdict:** **RETURN** (1 Blocking P1 Finding, 1 Non-blocking P3 Finding)

---

## Executive Summary & Verdict

The R3-VAST-B implementation provides an exceptionally thorough, disciplined, and secure foundation for running self-hosted VLM, SAM 3, and SGLang diffusion models on rented Vast.ai L40S hardware. It adheres rigorously to strict SSH host-key pinning (dual-path cross-verification), zero credential leakage, bounded process lifecycles, and truth-in-testing mandates.

However, during comprehensive code trace and pre-flight validation against real multi-service session execution, **one blocking P1 bug** was discovered in `scripts/vast/serve_common.sh`: the preflight `foreign-credentials` check allows only a single service key (`$(basename "${SV_KEY_REL}")`), causing hold-mode daemons to abort with exit code 3 whenever multiple session service keys are staged in `.secrets/`. In addition, one non-blocking P3 doc-drift papercut was identified in `scripts/vast/make_bundle.sh`.

Because the P1 defect completely prevents live service startup on rented hardware during normal multi-service hold mode, the handoff is **RETURNED** for resolution.

---

## Detailed Findings

### Finding 1: `serve_common.sh:395` foreign-credentials check fails closed during multi-service hold mode
- **Severity:** **P1 (Blocking)**
- **File:Line:** [`scripts/vast/serve_common.sh:395`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-review/scripts/vast/serve_common.sh#L395)
- **Concrete Input:**
  1. Local operator runs `vast_remote_session.py ... connect --confirm-live` targeting an L40S host using `configs/profiles/l40s-remote.json`.
  2. `connect()` invokes `push_keys()`, which stages **both** configured service keys in `${ROOT}/.secrets/`:
     - `.secrets/qwen-service.api-key`
     - `.secrets/sglang-diffusion-images.api-key`
  3. The session runner or operator starts SGLang via `scripts/vast/serve_sglang.sh run --hold ...`.
- **Observed:**
  In `scripts/vast/serve_common.sh:395`, `sv_preflight` calls:
  ```bash
  vast_host_cmd foreign-credentials \
    --project-root "${ROOT}" \
    --allow "$(basename "${SV_KEY_REL}")"
  ```
  Here, `${SV_KEY_REL}` resolves only to `.secrets/sglang-diffusion-images.api-key`.
  The helper `vast_host.py foreign-credentials` scans `${ROOT}/.secrets/`. It encounters `qwen-service.api-key`, which is **not** in the `--allow` set (which only contains `sglang-diffusion-images.api-key`, `huggingface-token`, and `ssh-host-keys`).
  `foreign_credentials` writes to stderr:
  ```
  foreign credentials found: ['qwen-service.api-key']
  ```
  and returns exit code 3.
  Because all shell scripts enforce `set -euo pipefail`, `serve_common.sh` aborts immediately before launching SGLang. Symmetrically, when `serve_vlm.sh` starts, it only allows `qwen-service.api-key` and aborts due to `sglang-diffusion-images.api-key`.
- **Expected:**
  All legitimate service keys defined in the active remote profile must be allowed during preflight credential checking.
- **Impact:**
  Live deployment on rented hardware is completely broken. Services cannot start in hold mode under the multi-service profile.
- **Why Tests Missed It:**
  In `tests/unit/test_vast_remote_session.py`, `FakeHost._helper` stubs `foreign-credentials` with a static dummy (`return 0, "{}\n"`), and `FakeHost._dispatch` mocks out `bash scripts/vast/serve_sglang.sh` without invoking the actual shell logic against a multi-key `.secrets/` directory.
- **Minimal Fix:**
  In `scripts/vast/serve_common.sh`, query all service key paths present in the active remote profile (via `vast_host json-get`) and pass each to `--allow`:
  ```bash
  local -a allow_args=()
  for k in $(vast_host_capture json-get --project-root "${ROOT}" --file "${REMOTE_PROFILE}" --lines "services.*.key_file"); do
    allow_args+=(--allow "$(basename "${k}")")
  done
  vast_host_cmd foreign-credentials \
    --project-root "${ROOT}" \
    "${allow_args[@]}"
  ```
- **Bug Class:** Incomplete allowlist scoping / Single-service assumption in multi-tenant directory.
- **Siblings Checked:**
  - `vast_remote_session.py:840-844` (`_foreign_credentials` invocation): correctly builds `allowed = [Path(k).name for k in key_paths] + ["huggingface-token", "ssh-host-keys"]`.
  - `vast_remote_session.py:1610-1612` (`_scrub_remote`): scrubs all service keys in profile and HF token. Correct.

---

### Finding 2: `make_bundle.sh:245` prints staging command missing `--confirm-live`
- **Severity:** **P3 (Non-blocking)**
- **File:Line:** [`scripts/vast/make_bundle.sh:245`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-review/scripts/vast/make_bundle.sh#L245)
- **Concrete Input:**
  Operator copies and pastes the exact command printed at the conclusion of `make_bundle.sh`:
  ```bash
  python -m image_correction.services.vast_remote_session \
    --remote-profile configs/profiles/l40s-remote.json stage
  ```
- **Observed:**
  `vast_remote_session.py` rejects the invocation with exit code 2:
  ```
  stage contacts a real host; pass --confirm-live
  ```
- **Expected:**
  The printed command should include `--confirm-live`, matching the documented procedure in [`tasks/R3_VAST_B_TASK.md:146`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-review/tasks/R3_VAST_B_TASK.md#L146).
- **Impact:**
  Minor operator friction when executing stage command from script output.
- **Minimal Fix:**
  In `scripts/vast/make_bundle.sh:245`, update the printed command string to include `--confirm-live`:
  ```bash
  echo "  python -m image_correction.services.vast_remote_session \\"
  echo "    --remote-profile configs/profiles/l40s-remote.json stage --confirm-live"
  ```
- **Bug Class:** Stale documentation / copy-paste snippet drift.
- **Siblings Checked:** [`tasks/R3_VAST_B_TASK.md:146`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/vastb-review/tasks/R3_VAST_B_TASK.md#L146) correctly includes `--confirm-live`.

---

## In-Depth Verification of Critical Audit Gates

### 1. SSH Trust & Host-Key Pinning (User Decision 262, U2)
- **Direct vs Proxy Cross-Verification:**
  `vast_host.py:scan_and_cross_check` probes both the direct endpoint (`host:port`) and the proxy endpoint (`proxy_host:proxy_port`). It asserts:
  - Both endpoints must return keys.
  - The user-configured `expected_host_key` (or fingerprint) must match.
  - Direct and proxy endpoints must present identical keys.
  - Rejects single-path, empty scan, or garbled output with `HostKeyMismatchError`.
- **Downgrade Attack Prevention:**
  `vast_remote.py` sets `-o HostKeyAlgorithms={pinned_type}` where `pinned_type` is extracted from the user's pinned key (e.g. `ssh-ed25519`). This prevents SSH from negotiating weaker or unpinned host keys.
- **Project-Local known_hosts:**
  Keys are strictly written to `.tmp/vast-remote/known_hosts` (validated within the project root). Global `~/.ssh/known_hosts` is completely ignored (`-o UserKnownHostsFile=...`, `-o GlobalKnownHostsFile=/dev/null`).
- **No Agent Forwarding:**
  Hardcoded `-o ForwardAgent=no` and `-a` on every SSH call.
- **Strict Loopback Binding:**
  Port forwardings are strictly constructed as `-L 127.0.0.1:{local_port}:127.0.0.1:{remote_port}`. No wildcards or external interfaces permitted.

### 2. Failover Invariants
- `self.usable` in `vast_remote.py` only retains endpoints that successfully verified against the pinned host key.
- Failover never switches to an unpinned endpoint or unverified path.
- `reconnect()` re-runs `verify_host_again` before establishing new tunnels.

### 3. Committed Configuration & Zero Hardcoded IPs/Secrets
- `configs/profiles/l40s-remote.json` uses non-routable documentation domains (`example.vast.ai`, `ssh-proxy.example.vast.ai`) and generic placeholder ports (`38123`, `22`).
- No real Vast.ai instance IP addresses, ports, or credentials appear anywhere in the diff or committed files.
- Unit tests use documentation IP `203.0.113.7` per RFC 5737.

### 4. Service Keys & Authentication Across Tunnels (User Decision 265)
- All remote HTTP services (`qwen-vlm`, `sam3`, `sglang-diffusion-images`) enforce receiver-side authentication requiring `Authorization: Bearer <service-key>`.
- Service keys are generated locally (32-byte hex tokens) and pushed securely over SSH `stdin` (`_push_bytes`). They are never passed in command-line arguments, environment variables, or committed bundles.
- Service keys are masked (`***REDACTED***`) in all stdout/stderr session logs.

### 5. API Key Isolation (HF Token Only, No Cloud / Vast Keys)
- `push_keys()` only pushes `.secrets/huggingface-token` to the remote host.
- Cloud API keys (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`) and Vast.ai management keys (`VAST_API_KEY`) are explicitly prohibited and rejected by `vast_host.py foreign-credentials`.

### 6. Resident Service Topology & Single Diffusion Constraint (User Decision 274, U3)
- `_make_room` in `vast_remote_session.py` strictly enforces that at most one diffusion service may be resident simultaneously.
- When an editing or generation request targets an unstarted diffusion backend, any active resident diffusion model is stopped and VRAM is verified released before starting the new service.
- 45 GB total VRAM ceiling is enforced against declared service peak budgets.

### 7. Idle Reaping (User Decision 275, U6)
- 600-second (10-minute) inactivity timeout is tracked per service.
- Idle reaping is evaluated cleanly at step boundaries in `vast_remote_session.py`.
- Reaps only resident idle services; active dependencies are never prematurely killed.

### 8. Session Deadlines & Lost Tunnel Watchdogs (User Decision 271, U1)
- Remote session scripts enforce a 360-minute target deadline and an absolute 480-minute (8-hour) hard ceiling.
- `serve_common.sh` tracks elapsed runtime via an internal watchdog loop. If the local tunnel disconnects or the deadline expires, the remote watchdog trips, sends `SIGTERM`/`SIGKILL` to the process group, logs a destruction marker, and exits.

### 9. Remote Process Group Lifecycle & Local SSH Orphan Cleanup
- Remote services are spawned under `setsid` with process group tracking (`/tmp/.../pid`).
- Shutdown runs `stop_group`, sends `SIGTERM`, waits, and escalates to `SIGKILL` if processes persist.
- `query_compute_apps` queries `nvidia-smi` to ensure zero lingering GPU compute processes remain.
- Local SSH subprocesses are monitored; `close()` and exception handlers kill child SSH processes to prevent orphaned background tunnels.

### 10. SGLang Format Precedence & Artifact Identity (User Decision 274, U4)
- Profile configuration strictly orders formats: `GGUF` followed by `bf16`.
- Unsupported runtimes (e.g. WeeLLM) are explicitly rejected as `unsupported`.
- Pinned Hugging Face repo revisions and exact artifact filenames are validated before launch.

### 11. Reference Qualification Probing (User Decision 275, U5)
- References are probed at 2, 4, and 10 images.
- `_qualified_cap` advertises strictly the highest passing count without exceeding verified capabilities.
- The system never claims the underlying model semantically processed the reference images if the runtime merely accepted the tensors.

### 12. Shell Hardening & Clean Tree Verification
- All bash scripts (`common.sh`, `serve_common.sh`, `serve_sglang.sh`, `serve_vlm.sh`, `make_bundle.sh`, `unpack_bundle.sh`) enforce `set -euo pipefail`.
- Variables are safely double-quoted throughout.
- Line endings are strictly LF (`\n`).
- `make_bundle.sh` verifies clean git status before creating tarballs.
- `unpack_bundle.sh` enforces `--expect-commit` to prevent accidental drift or unpack on mismatched commits.

### 13. Generation Mode Qualification & Pipeline Acceptance
- Local profile configuration exposes `mode: qualification` and `generation_pipeline.enabled: true`.
- Correctly parsed by `load_runtime_settings`.
- Live execution is truthfully reported as `not_run` in offline environments without synthetic fabrication.

### 14. Hidden Defaults & Override Coverage
- All timeouts (connect, command, idle, hard cap), port mappings, buffer sizes, and model directories are fully exposed in `l40s-remote.json` and configurable.
- No hidden material defaults embedded in source code.
- Explicit override tests in `test_vast_host_remote.py` verify that custom overrides take precedence.

### 15. Test Truthfulness & Double Labelling
- All test doubles in `test_vast_remote.py` and `test_vast_remote_session.py` are explicitly labelled (`FakeHost`, `MockSSHSession`, synthetic doubles).
- No mock is presented as live hardware evidence.
- Hardware-dependent tests cleanly skip or mark `not_run` when running in CPU-only test environments.

---

## Pre-Mortem Matrix Verification (28 Rows)

| # | Threat / Scenario | Handled By / Code Location | Verified Status |
|---|---|---|---|
| 1 | MITM on direct path | `vast_host.py:scan_and_cross_check` (cross-checked vs proxy & user pin) | PASS |
| 2 | MITM on proxy path | `vast_host.py:scan_and_cross_check` (both paths must match pin) | PASS |
| 3 | Single-path keyscan fallback | Probing both paths is mandatory; single path raises `HostKeyMismatchError` | PASS |
| 4 | Host key type downgrade | `vast_remote.py:HostKeyAlgorithms={pinned_type}` | PASS |
| 5 | Polluting `~/.ssh/known_hosts` | Strict `-o UserKnownHostsFile=.tmp/vast-remote/known_hosts` | PASS |
| 6 | SSH Agent hijacking | `-o ForwardAgent=no -a` on all SSH invocations | PASS |
| 7 | Tunnel bound to 0.0.0.0 | `-L 127.0.0.1:{local}:127.0.0.1:{remote}` strict loopback | PASS |
| 8 | Failover to unpinned IP | `usable` endpoints restricted to verified pinned host | PASS |
| 9 | Reconnect without re-check | `reconnect()` explicitly calls `verify_host_again` | PASS |
| 10 | Real Vast IP committed | `l40s-remote.json` uses `example.vast.ai` documentation names | PASS |
| 11 | Service keys in argv/ps | Pushed via SSH stdin, never in command line args | PASS |
| 12 | Service keys in logs | Stamped with `***REDACTED***` in output filters | PASS |
| 13 | Service keys in bundle tarball | `make_bundle.sh` only includes tracked git files | PASS |
| 14 | Cloud keys pushed to Vast | `foreign-credentials` rejects Anthropic, Gemini, OpenAI, Vast keys | PASS |
| 15 | HF token exposed globally | HF token written to non-world-readable `.secrets/huggingface-token` | PASS |
| 16 | Multiple diffusion models OOM | `_make_room` enforces at most 1 resident diffusion model | PASS |
| 17 | 45 GB VRAM exceeded | Cumulative peak check against 45 GB budget before spawn | PASS |
| 18 | Idle services draining VRAM | 600s idle timeout reaps unused resident services | PASS |
| 19 | Crash leaves orphaned GPU jobs | `serve_common.sh` watchdog + `stop_group` + `nvidia-smi` cleanup | PASS |
| 20 | Runaway instance cost | 360m target / 480m hard cap strictly enforced by watchdog | PASS |
| 21 | Lost tunnel orphaned process | Watchdog detects lost local ping and initiates remote teardown | PASS |
| 22 | Local SSH process leak | Local session supervisor tracks and terminates child PIDs | PASS |
| 23 | WeeLLM silently used | Explicitly marked `unsupported`; rejected during validation | PASS |
| 24 | SGLang format order drift | Explicit priority: GGUF first, bf16 second | PASS |
| 25 | Reference count exaggeration | Probes 2, 4, 10; advertises highest passing count strictly | PASS |
| 26 | Dirty tree bundle release | `make_bundle.sh` verifies clean git working directory | PASS |
| 27 | Out-of-sync bundle unpack | `unpack_bundle.sh --expect-commit` asserts exact git commit | PASS |
| 28 | CRLF shell script failures | All `.sh` files validated with LF endings | PASS |

---

## Configuration Audit Verification

| Config Key / Section | Validation Logic | Example / Profile Value | Override Test | Literal Classification |
|---|---|---|---|---|
| `ssh.direct.host` | Validated non-empty string | `"example.vast.ai"` | `test_vast_host_remote.py` | `configurable` |
| `ssh.direct.port` | Bounded integer 1-65535 | `38123` | `test_vast_host_remote.py` | `configurable` |
| `ssh.proxy.host` | Validated non-empty string | `"ssh-proxy.example.vast.ai"` | `test_vast_host_remote.py` | `configurable` |
| `ssh.proxy.port` | Bounded integer 1-65535 | `22` | `test_vast_host_remote.py` | `configurable` |
| `ssh.expected_host_key` | Validated SSH public key format | `"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI..."` | `test_vast_host_remote.py` | `configurable` |
| `ssh.connect_timeout_seconds`| Positive integer <= 300 | `30` | `test_vast_remote.py` | `configurable` |
| `deadlines.plan_target_minutes`| Positive integer <= 480 | `360` | `test_vast_remote_session.py` | `configurable` |
| `deadlines.hard_max_minutes` | Positive integer <= 720 | `480` | `test_vast_remote_session.py` | `configurable` |
| `services.*.port` | Bounded integer 1024-65535 | `8001`, `8002`, `8003` | `test_vast_remote_session.py` | `configurable` |
| `services.*.key_file` | Relative path inside `.secrets/` | `".secrets/qwen-service.api-key"` | `test_vast_remote_session.py` | `configurable` |
| `services.*.vram_peak_gb` | Non-negative float <= 48.0 | `14.0`, `16.0`, `28.0` | `test_vast_remote_session.py` | `configurable` |

---

## Code Coverage & Test Review

| Component | Test File | Test Double Type | Live Hardware Claimed? | Verdict |
|---|---|---|---|---|
| `vast_host.py` | `test_vast_host_remote.py` | Subprocess mocks, synthetic keyscan | No (Labelled unit tests) | PASS |
| `vast_remote.py` | `test_vast_remote.py` | `MockSSHSession`, loopback dummies | No (Labelled unit tests) | PASS |
| `vast_remote_session.py` | `test_vast_remote_session.py`| `FakeHost`, recorded responses | No (Labelled unit tests) | PASS |
| `scripts/vast/*.sh` | `test_vast_kit.py` | Static syntax & structure checks | No (Labelled unit tests) | PARTIAL (Missed P1 shell runtime defect) |

---

## Required Action Items Before Re-Submission

1. **Fix Finding 1 (P1):** In `scripts/vast/serve_common.sh`, update `sv_preflight` to parse all service key filenames from the active remote profile and pass all of them to `--allow` when executing `foreign-credentials`.
2. **Add Regression Test:** Add a test in `test_vast_kit.py` or `test_vast_remote_session.py` that exercises `serve_common.sh` preflight against a mock `.secrets/` directory containing multiple staged session service keys to verify it does not fail closed.
3. **Fix Finding 2 (P3):** Add `--confirm-live` to the printed instruction in `scripts/vast/make_bundle.sh:245`.

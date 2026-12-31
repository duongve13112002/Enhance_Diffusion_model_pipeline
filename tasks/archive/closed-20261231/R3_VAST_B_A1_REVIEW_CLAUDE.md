> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-B attempt 1 review (opus-review-vastb, Claude Opus 5.5, effort high)

Reviewed: `75d8091b..b385b7e5` (17 files). Single pass (decision 112). Requirements exercised: R-130 (independent deployment, keys on every hop), R-133 (unload when drained), R-196, R-197, R-201, R-202, R-210, R-213, R-216, R-236, R-237 (task file list). Configuration impact of this review: None (read-only).

**Verdict: RETURN.** Blocking findings: F1, F2 (P1) and F3, F4 (P2). All four were reproduced by scratch probes.

## Checks run

| Check | Result |
|---|---|
| Import origin | `.../r3-vastb/src/image_correction/__init__.py`, `no_user_site=1` |
| Focused suite, once via `test_slot.py`, `-n 2` | `test_vast_host_remote`, `test_vast_kit`, `test_vast_kit_lifecycle`, `test_vast_remote`, `test_vast_remote_session`, `test_vast_host`: **694 passed, 6 skipped** (Linux setsid and Windows symlink skips) in 194 s |
| Probes (scratch, via limiter) | 5 probes; all reproduce the defects below |
| Mutants (scratch, load-checked) | R1 `len(paths) < 2` → `< 1` (single-path pin) **killed**; R2 `verify_host_again` skips the pinned-key test **killed**; R3 ready record without `key_sha256` binding **killed** |

## Findings

### F1 (P1): the connect credential check rejects every cloned host
- **Location:** `src/image_correction/vast_host.py:3591-3593`, called from `vast_remote_session.py:840-846`.
- **Bug class:** credential allowlist vs real host layout.
- **Input:** a host staged by `stage`/`unpack_bundle.sh`. A bundle clone carries every tracked file, and `.secrets/README.md` is tracked (`MANIFEST.json:131`; `.gitignore:10` `!.secrets/README.md`).
- **Probe:** `foreign_credential_findings(root, {}, [both service key names])` with the README, the HF token and no other file.
- **Observed:** `[{'kind': 'secret_file', 'name': 'README.md'}]`, exit 3, so `connect()` stops at "the credential check".
- **Expected:** a cleanly staged host passes.
- **Impact:** every live session ends with all steps `not_run`. This fails closed, but the deliverable cannot run.
- **Minimal fix:** accept the tracked README only by exact name and the MANIFEST hash, never by name alone. The alternative is for `unpack_bundle.sh` to remove it after verifying its hash.
- **Siblings probed:** the HF token (allowed), the scrub `--secret` names (complete), and other tracked `.secrets/*` files (none in MANIFEST).
- **Test gap:** `FakeHost._helper` returns 0 for `foreign-credentials` (`tests/unit/test_vast_remote_session.py:419-440`), so the real helper never runs against a cloned layout.

### F2 (P1): every hold fails its own credential check after `push_keys`
- **Location:** `scripts/vast/serve_common.sh:263`, which passes `--allow "$(basename "${SV_KEY_REL}")"` (one key only).
- **Cause:** `vast_remote_session.py:764-782,862` pushes **both** service keys during `connect()`, before any step.
- **Probe:** a post-push layout with `qwen-service.api-key` and `sglang-diffusion-images.api-key`, allowing only the SGLang key.
- **Observed:** `[{'kind': 'secret_file', 'name': 'qwen-service.api-key'}]`. In the script, exit 3 under `set -e` dies before the hold.
- **Expected:** the `sglang-solo` hold starts beside the pushed VLM key.
- **Impact:** every `hold` step fails (`sglang-solo`, `vlm-hold`, `sglang-combo`), and the references and e2e do not run.
- **Minimal fix:** allow every session key named in the remote profile, via `remote_get services.<name>.key_file` for each service, or pass the list from the orchestrator. Add a script-level test of the allow list and a helper test with the post-push layout.
- **Bug class:** same as F1. The doubles never execute the hold scripts' credential check (`test_vast_host_remote.py:626` only checks command order).

### F3 (P2): Ctrl-C or an unlisted exception during `connect()` skips teardown
- **Location:** `vast_remote_session.py:1635-1640`. `connect()` sits outside the `try/finally` (lines 1641-1660), and only `HostKeyMismatchError`, `VastRemoteError`, `VastHostError` and `OSError` are caught.
- **Probe:** `start_tunnel` raises `KeyboardInterrupt`, i.e. after `push_keys`.
- **Observed:** `LOCAL_KEYS_LEFT ['qwen-service.api-key', 'sglang-diffusion-images.api-key'] REMOTE_SCRUBS 0`. No report and no "destroy the instance" line.
- **Expected:** keys are deleted locally and scrubbed remotely, any tunnel is stopped, and the destroy line is printed (task file line 14, cancellation per CLAUDE.md §8).
- **Impact:**
  - session keys are left on the rented host and in the local `.secrets/`;
  - the next run refuses to start, because `prepare_local_keys` uses O_EXCL;
  - the operator gets no destroy reminder.
- **Sibling (reasoned):** a Ctrl-C during teardown's stop loop (up to `stop_wait_seconds` per service) also skips the tunnel stop and key deletion. `attempt()` catches only the listed exceptions (lines 1585-1589).
- **Minimal fix:**
  1. Run `connect()` inside the same `try/finally`.
  2. In teardown, continue past `BaseException` for each action and re-raise `KeyboardInterrupt` afterwards.
  3. Print the destroy line in a `finally`.

### F4 (P2): a watchdog reconnect can spawn an ssh tunnel after teardown stopped the supervisor
- **Location:** `vast_remote_session.py:381-384`. `halt()` joins with timeout `poll*4+5`.
- **Cause:** `TunnelSupervisor.reconnect` (lines 299-317) and `_spawn_and_wait` (lines 262-279) never check a closed or halt state, and `_process` is shared without a lock.
- **Teardown order:** lines 1591-1617 run `halt`, then the stops and scrub, then `supervisor.stop()`.
- **Probe:** the tunnel is lost and the reconnect is held in a slow `verify_host`; then `halt()`, then `supervisor.stop()`, then the reconnect completes.
- **Observed:** `HALT_RETURNED_AFTER 5.05 alive True`, then `SPAWNED 2 ORPHANS_AFTER_STOP 1`.
- **Expected:** no tunnel child survives `stop()`.
- **Why it happens with profile defaults:** `halt` waits at most 25 s. One reconnect can take far longer: backoff of 5/10/15 s, plus two keyscans of up to 20 s each, plus `tunnel_ready_seconds` of 30. A tunnel that drops near the end of a run therefore leaves an ssh child running after the CLI exits.
- **Impact:** an orphaned local ssh session to the rented host, which breaks "leave nothing running" and lifecycle (R-133).
- **Minimal fix:**
  1. Give the supervisor a `closed` flag under a lock. `stop()` sets it and kills.
  2. `_spawn_and_wait` refuses to spawn when closed, and kills a child spawned during a race.
  3. Make the backoff sleep halt-aware.
  4. Teardown re-stops the supervisor after the join if the watchdog is still alive.
- **Siblings:** `reverify_services` running after the keys were deleted. This is reasoned and only causes thread-exit noise.

### Nonblocking (P3)
- **P3-1:** `_wait_pids_gone` (`vast_remote_session.py:1117-1125`) passes vacuously when `owned` is an empty set (`after[1] - before[1]` at line 1235).
  - Compute PIDs can be hidden inside containers. This is an assumption, not verified on Vast.
  - The current plan is backstopped: the last stop gets the full `gpu-free` check.
  - It would matter when switching diffusion services beside residents.
  - Fix: treat an empty set as unverified, or check the memory delta.
- **P3-2:** `keep_for(local_e2e)` (lines 1512-1513) keeps every holder through e2e (120-240 min). Per the task file (lines 107, 196) and the renderer docstring, enhancement and verification are `off`, so the VLM may sit idle far beyond `idle_timeout_seconds` (decision 275). I could not prove the e2e makes no VLM call (the vision block is rendered). PM to confirm; if it makes none, keep only `requires_services`.
- **P3-3:** the task file (lines 108, 197) says the flags "flip only when the evidence digest is supplied". `render_local_profile` always writes `generation_pipeline.enabled: true` and `mode: qualification`, and requires evidence only for `qualified`. The claim needs correcting; the behaviour is acceptable (see the PM doubt below).
- **P3-4:** `run_hold` records `not_fit` after any load failure with residents present, including failures that are not about VRAM. The label is wrong but it fails closed.
- **P3-5:** the reference probe timeout (`timeout_seconds` 900) is not capped by the remaining deadline. The remote hold still stops at its deadline, so the local overrun is at most about 15 min.
- **P3-6 (assumption, unverified):** a platform-injected instance credential, such as a Vast container API key variable, would not match `FOREIGN_ENV_PREFIXES` (`vast_host.py:3552-3562`).

## PM doubt: does the live pipeline accept generation mode `qualification` for a full e2e?

**Yes, at the configuration and e2e-gate level.**
- **Reproduced:** the rendered profile, loaded through `config.load_runtime_settings`, gives `generation_pipeline.enabled == True`.
- **Reasoned (code paths):**
  - `image_generation.py:189` allows `qualification`;
  - `generation_registry.py:211` treats any mode other than `disabled` as enabled;
  - `scripts/r3_e2e/run_generation_e2e.py:951-952` requires only `pipeline.enabled`;
  - evidence is required only for `qualified` (`image_generation.py:238,644,732`).
- **Not verified:** the service start (`generation_service_from_runtime`) is `not_run`, because it loads model stacks.
- **Consequence:** results are qualification-mode runs, not qualified-route evidence.

## Coverage table

| Dimension | Result |
|---|---|
| SSH trust: cross-path pin, fingerprint, TOFU/MITM, type downgrade, `known_hosts` project-local, `StrictHostKeyChecking=yes`, no agent or X11, `-F none` | Clean. The R1 and R2 mutants were killed; the argv audit allowlist was read in full. |
| Endpoints: direct then proxy, only pinned endpoints usable, no real IPs or ports | Clean. `configs/vast/l40s-remote.json` holds only loopback and placeholder ports; the test IPs are 203.0.113.x, 10.x and loopback. |
| Service keys: every hop, no argv, logs or bundle; only the HF token on Vast; no Vast API key | Key handling is clean (stdin push, redaction, `child_env`, R3 killed). **F1 and F2** are in the host credential check. |
| Lifecycle: one diffusion service, idle 600 s, 6 h/8 h, crash, Ctrl-C, tunnel loss, process groups, leases | **F3, F4**; P3-1, P3-2, P3-5. The deadline-bounded remote holds are correct (`serve_common.sh` `hold_budget_seconds`, stop file, group checks). |
| Model loading: GGUF then bf16, no WeeLLM, exact identity | Clean (`run_hold` format loop, `unsupported` WeeLLM row, ready-record identity plus `/v1/models` plus keyless and wrong-key refusal) |
| Reference qualification: 2/4/10, highest passing count, accepted ≠ used | Clean. The cap needs all lower counts passed; "accepted" is endpoint acceptance (disclosed as open finding 17). |
| Scripts: `--expect-commit` mandatory, dirty-tree refusal, LF, quoting, `set -euo pipefail` | Clean (no CR in changed files; `%q` dry runs). F2 is the exception. |
| Configuration audit: no hidden defaults, overrides tested | Clean. Ports, timeouts, idle, deadline and format overrides are tested; hold limits have no default. |
| Tests vs claims | Doubles overclaim on the host side: `FakeHost` never runs the real credential check or the hold scripts (F1/F2 slipped through). Other claims are backed. |
| Docs: N079 and the docs untouched until acceptance | As expected (lean delivery). P3-3 is a claim in the task file. |
| Secrets hygiene of this review | `.secrets/` never opened; the README evidence comes from `MANIFEST.json` and `.gitignore` only |

## not_run
- `ruff`, `mypy` and `flake8`: run by the author; a reviewer reruns only on suspicion (decision 111).
- Linux-only tests: `setsid` process groups and symlinks were skipped on this Windows host; Ubuntu CI is canonical.
- Hypothesis `explore` profile: not run, because the review budget went to the probes.
- Live ssh, Vast, GPU, and the generation service start: forbidden or out of scope.
